"""
QA page over a narrow live table (tan_qa_tickets_live).

Period filter uses the Pre Confirmation event time, or terminal activity time
for tickets without a matching event. Unknown timestamps appear only in All.

Heavy PERFORMMETHOD scans run only during refresh (SFTP sync / deploy).
The UI reads the live table with indexed date filters so the page stays light.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from uuid import uuid4

from django.db import connection, transaction

from .ticket_analysis_new_combined_sql import _qident
from .ticket_analysis_new_workflow_page import (
    VIEW_NAME as _WORKFLOW_VIEW,
    _parse_stored_dt,
    _process_table,
    _record_table,
    _row_payload,
    _status_sql,
    _ticket_type_from_order,
    _workflow_names,
    date_window,
    workflow_ticket_types,
)

logger = logging.getLogger(__name__)

VIEW_NAME = 'VW_TAN_QA_TICKETS'
LIVE_TABLE = 'tan_qa_tickets_live'
CURRENT_PRECONFIRM_TABLE = 'tan_qa_current_preconfirm_live'
PAGE_SIZE = 20
EXPORT_LIMIT = 5000

QA_DEFAULT_PHASES: tuple[str, ...] = (
    'To Pre Confirmation',
)


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def qa_date_window(preset: str, date_from: str = '', date_to: str = '') -> tuple[str, str, str]:
    from datetime import datetime, timedelta

    name = (preset or 'last_week').strip().lower() or 'last_week'
    if name in ('last_week', 'last_7', '7d'):
        today_start, _today_end, _preset = date_window('today')
        today = datetime.strptime(today_start[:10], '%Y-%m-%d').date()
        window_start, window_end, _name = date_window(
            'custom',
            (today - timedelta(days=6)).strftime('%Y-%m-%d'),
            today.strftime('%Y-%m-%d'),
        )
        return window_start, window_end, 'last_week'
    if name in ('all',):
        return date_window('all')
    if name == 'custom':
        return date_window('custom', date_from, date_to)
    if name == 'today':
        return date_window('today')
    if name == 'last_month':
        return date_window('last_month')
    if name == 'this_week':
        return date_window('this_week')
    return date_window('last_week')


def _normalize_phase(value: str) -> str:
    return ' '.join((value or '').strip().casefold().replace('_', ' ').split())


def _phase_methods(perform_methods: list[str] | None) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in perform_methods or []:
        text = (item or '').strip()
        key = _normalize_phase(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(text[:200])
    if cleaned:
        return cleaned
    return list(QA_DEFAULT_PHASES)


def _phase_keys(methods: list[str]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for item in methods:
        key = _normalize_phase(item)
        if key and key not in seen:
            seen.add(key)
            keys.append(key)
    return keys


def _table_exists(name: str) -> bool:
    if connection.vendor != 'microsoft':
        return False
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(%s, N'U')", [f'dbo.{name}'])
        row = cur.fetchone()
    return bool(row and row[0])


def live_table_ready() -> bool:
    return _table_exists(LIVE_TABLE)


def ensure_qa_tickets_live_table(*, table: str = LIVE_TABLE) -> None:
    if connection.vendor != 'microsoft':
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NULL
            BEGIN
                CREATE TABLE dbo.{_q(table)} (
                    [ticket_id] NVARCHAR(128) NOT NULL,
                    [phase_key] NVARCHAR(64) NOT NULL,
                    [phase_method] NVARCHAR(200) NOT NULL,
                    [process_id] NVARCHAR(256) NOT NULL,
                    [title] NVARCHAR(500) NOT NULL,
                    [status] NVARCHAR(32) NOT NULL,
                    [ticket_type] NVARCHAR(16) NOT NULL,
                    [create_time] NVARCHAR(64) NOT NULL,
                    [phase_enter_time] DATETIME2 NOT NULL,
                    [description] NVARCHAR(MAX) NULL,
                    [refreshed_at] DATETIME2 NOT NULL,
                    CONSTRAINT PK_{table} PRIMARY KEY ([ticket_id], [phase_key])
                ) WITH (DATA_COMPRESSION = PAGE);
            END
            """
        )
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NOT NULL
               AND COL_LENGTH(N'dbo.{table}', N'description') IS NULL
            BEGIN
                ALTER TABLE dbo.{_q(table)} ADD [description] NVARCHAR(MAX) NULL;
            END
            """
        )
        cur.execute(
            f"""
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.{table}')
                  AND name = N'IX_tan_qa_live_enter'
            )
            CREATE NONCLUSTERED INDEX IX_tan_qa_live_enter
                ON dbo.{_q(table)} ([phase_enter_time] DESC, [phase_key])
                INCLUDE ([ticket_id], [process_id], [title], [status], [ticket_type], [phase_method], [create_time])
                WITH (DATA_COMPRESSION = PAGE);
            """
        )
        cur.execute(
            f"""
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.{table}')
                  AND name = N'IX_tan_qa_live_type_enter'
            )
            CREATE NONCLUSTERED INDEX IX_tan_qa_live_type_enter
                ON dbo.{_q(table)} ([ticket_type], [phase_enter_time] DESC)
                INCLUDE ([ticket_id], [phase_key], [phase_method], [status])
                WITH (DATA_COMPRESSION = PAGE);
            """
        )


def _ensure_record_phase_index() -> None:
    """Optional index to speed the offline refresh scan."""
    rec = _record_table()
    if not rec or not re.fullmatch(r'[A-Za-z0-9_]+', rec):
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF COL_LENGTH(N'dbo.{rec}', N'PERFORMMETHOD') IS NOT NULL
               AND NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{rec}')
                      AND name = N'IX_tan_record_performmethod'
               )
            BEGIN
                BEGIN TRY
                    CREATE NONCLUSTERED INDEX IX_tan_record_performmethod
                        ON dbo.[{rec}] ([PERFORMMETHOD])
                        INCLUDE ([PROCESSID], [OPERATETIME], [tan_row_id])
                        WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def build_vw_tan_qa_tickets_sql() -> str:
    """Reporting view over the live table (cheap)."""
    return f"""
SELECT
    q.[ticket_id] AS [Ticket ID],
    NULLIF(q.[title], N'') AS [Title],
    q.[ticket_type] AS [Ticket Type],
    q.[status] AS [Status],
    q.[phase_method] AS [Step],
    CASE WHEN q.[phase_key] <> N'terminal'
              AND q.[phase_enter_time] > CONVERT(datetime2, N'0001-01-01T00:00:00', 126)
         THEN q.[phase_enter_time] END AS [Phase Enter Time],
    q.[create_time] AS [Create Time],
    q.[process_id] AS [Process ID],
    q.[phase_key] AS [Phase Key],
    q.[description] AS [Description]
FROM dbo.{_q(LIVE_TABLE)} AS q WITH (NOLOCK)
""".strip()


def deploy_vw_tan_qa_tickets() -> str:
    if connection.vendor != 'microsoft':
        return ''
    if VIEW_NAME == _WORKFLOW_VIEW:
        return ''
    ensure_qa_tickets_live_table()
    sql = build_vw_tan_qa_tickets_sql()
    with connection.cursor() as cur:
        cur.execute(f'CREATE OR ALTER VIEW dbo.{VIEW_NAME}\nAS\n{sql}')
    logger.info('Deployed %s', VIEW_NAME)
    return VIEW_NAME


def refresh_qa_tickets_live(*, current_only: bool = False) -> int:
    """Rebuild tan_qa_tickets_live from SFTP record/process tables."""
    if connection.vendor != 'microsoft':
        return 0
    proc = _process_table()
    rec = _record_table()
    if not _table_exists(proc) or not _table_exists(rec):
        if current_only:
            raise RuntimeError('Current QA publication requires the process and process record tables.')
        logger.warning('QA live refresh skipped: missing %s / %s', proc, rec)
        return 0
    table = CURRENT_PRECONFIRM_TABLE if current_only else LIVE_TABLE
    target = f'{table}__bld_{uuid4().hex}' if current_only else table
    ensure_qa_tickets_live_table(table=table)
    if not current_only:
        _ensure_record_phase_index()
    status_expr = _status_sql('p')
    type_cases = []
    for code in workflow_ticket_types() or []:
        if code.isalnum():
            # %% → single % after Django/mssql percent-formatting.
            type_cases.append(f"WHEN p.ORDERID LIKE N'MCI-{code}-%%' THEN N'{code}'")
    type_sql = ('CASE ' + ' '.join(type_cases) + " ELSE N'' END") if type_cases else "N''"
    try:
        from .ticket_analysis_new_descriptions import DESC_LIVE_TABLE
    except ImportError:
        DESC_LIVE_TABLE = 'tan_ticket_descriptions_live'

    desc_select = 'CAST(NULL AS NVARCHAR(MAX))'
    desc_join = ''
    if _table_exists(DESC_LIVE_TABLE):
        desc_select = 'CAST(d.[description] AS NVARCHAR(MAX))'
        desc_join = (
            f'LEFT JOIN dbo.{_q(DESC_LIVE_TABLE)} AS d WITH (NOLOCK) '
            f'ON d.[process_id] = LTRIM(RTRIM(p.PROCESSID))'
        )
    phase_predicate = (
        "LOWER(REPLACE(REPLACE(REPLACE({alias}PERFORMMETHOD, N'_', N''), N'-', N''), N' ', N'')) "
        "LIKE N'%preconfirm%'"
    )
    record_filter = (
        "WHERE NULLIF(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') IS NOT NULL"
        if current_only else 'WHERE ' + phase_predicate.format(alias='r.')
    )
    is_preconfirm = 'pre.rn = 1'
    if current_only:
        is_preconfirm += ' AND ' + phase_predicate.format(alias='pre.')
    terminal_status = f"{status_expr} IN (N'Complete', N'Aborted')"
    membership = f"(({is_preconfirm}) OR {terminal_status})"
    phase_time = f'CASE WHEN {is_preconfirm} THEN pre.entered_at END'
    terminal_time = f"""CASE WHEN {terminal_status} THEN
        COALESCE(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')),
                 TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.LASTUPDATETIME)), N'')))
    END"""
    activity_times = (terminal_time, phase_time) if current_only else (phase_time, terminal_time)
    insert_sql = f"""
WITH processes AS (
    SELECT src.*,
           ROW_NUMBER() OVER (
               PARTITION BY UPPER(LTRIM(RTRIM(src.ORDERID)))
               ORDER BY TRY_CONVERT(datetime2, src.LASTUPDATETIME) DESC, src.tan_row_id DESC
           ) AS ticket_rank
    FROM dbo.{_qident(proc)} AS src
    WHERE NULLIF(LTRIM(RTRIM(src.ORDERID)), N'') IS NOT NULL
),
pre_confirm AS (
    SELECT r.PROCESSID, r.PERFORMMETHOD,
           TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS entered_at,
           ROW_NUMBER() OVER (
               PARTITION BY r.PROCESSID
               ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                        r.tan_row_id DESC
           ) AS rn
    FROM dbo.{_qident(rec)} AS r
    {record_filter}
)
INSERT INTO dbo.{_q(target)} (
    [ticket_id], [phase_key], [phase_method], [process_id], [title],
    [status], [ticket_type], [create_time], [phase_enter_time], [description], [refreshed_at]
)
SELECT
    LEFT(LTRIM(RTRIM(p.ORDERID)), 128),
    CASE WHEN {is_preconfirm} THEN N'to pre confirmation' ELSE N'terminal' END,
    CASE WHEN {is_preconfirm} THEN N'To Pre Confirmation' ELSE N'' END,
    LEFT(LTRIM(RTRIM(p.PROCESSID)), 256),
    LEFT(COALESCE(NULLIF(LTRIM(RTRIM(p.TITLE)), N''), N''), 500),
    LEFT({status_expr}, 32),
    LEFT({type_sql}, 16),
    LEFT(COALESCE(NULLIF(LTRIM(RTRIM(p.CREATETIME)), N''), N''), 64),
    COALESCE({', '.join(activity_times)},
        CONVERT(datetime2, N'0001-01-01T00:00:00', 126)
    ),
    {desc_select},
    SYSUTCDATETIME()
FROM processes AS p
LEFT JOIN pre_confirm AS pre ON pre.PROCESSID = p.PROCESSID AND pre.rn = 1
{desc_join}
WHERE p.ticket_rank = 1
  AND {membership}
"""
    if current_only:
        from .ticket_analysis_new_publish_delta import publish_staged_changes

        with transaction.atomic(), connection.cursor() as cur:
            cur.execute(f'SELECT TOP (0) * INTO dbo.{_q(target)} FROM dbo.{_q(table)}')
            cur.execute(insert_sql)
            cur.execute(f'SELECT COUNT_BIG(*) FROM dbo.{_q(target)}')
            count = int(cur.fetchone()[0])
        publish_staged_changes(
            live_table=table, staging_table=target, keys=('ticket_id', 'phase_key'),
            columns=(
                'ticket_id', 'phase_key', 'phase_method', 'process_id', 'title', 'status',
                'ticket_type', 'create_time', 'phase_enter_time', 'description', 'refreshed_at',
            ),
        )
        return count
    with transaction.atomic(), connection.cursor() as cur:
        # Leftover stage tables from older swap-based refreshes.
        cur.execute(
            f"IF OBJECT_ID(N'dbo.{table}__stg', N'U') IS NOT NULL "
            f"DROP TABLE dbo.{_q(table + '__stg')}"
        )
        cur.execute(f'TRUNCATE TABLE dbo.{_q(table)}')
        cur.execute(insert_sql)
        cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(table)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0] or 0)
    if not current_only:
        deploy_vw_tan_qa_tickets()
    logger.info('QA live table %s refreshed: %s row(s)', table, count)
    return count


def _format_enter_time(value: Any) -> str:
    from .ticket_analysis_new_workflow_page import _as_local

    parsed = _as_local(_parse_stored_dt(value))
    if not parsed:
        return '—'
    return parsed.strftime('%Y-%m-%d %H:%M')


def _tag_labels(ticket_ids: list[str]) -> dict[str, str]:
    ids = [item for item in ticket_ids if item]
    if not ids:
        return {}
    marks = ', '.join(['%s'] * len(ids))
    sql = f"""
SELECT ticket_id, major_tag, minor_tag
FROM dbo.tag_tickets WITH (NOLOCK)
WHERE ticket_id IN ({marks})
ORDER BY tag_id DESC
"""
    grouped: dict[str, list[str]] = {}
    with connection.cursor() as cur:
        cur.execute(sql, ids)
        for ticket_id, major, minor in cur.fetchall():
            label = ' / '.join(part for part in (major, minor) if part)
            if not label:
                continue
            bucket = grouped.setdefault(str(ticket_id), [])
            if label not in bucket:
                bucket.append(label)
    return {key: '; '.join(values) for key, values in grouped.items()}


def _live_filter_sql(
    *,
    start: str,
    end: str,
    methods: list[str],
    include_terminal: bool = False,
    search: str,
    ticket_type: str,
    status: str,
    tag_filters: list[dict] | None,
    current_only: bool = False,
) -> tuple[str, list]:
    keys = _phase_keys(methods)
    clauses = ['1 = 1']
    params: list = []
    if keys:
        marks = ', '.join(['%s'] * len(keys))
        phase_clause = f'q.phase_key IN ({marks})'
        if include_terminal:
            phase_clause = f"({phase_clause} OR q.phase_key = N'terminal')"
        clauses.append(phase_clause)
        params.extend(keys)
    if start and end:
        clauses.append('q.phase_enter_time >= %s AND q.phase_enter_time < %s')
        params.extend([start, end])
    code = (ticket_type or '').strip().upper()
    if current_only:
        from .ticket_analysis_new_workflow_page import TAN_WORKFLOW_TICKET_TYPES

        code = 'OPS' if code == 'OCP' else code
        allowed = [item for item in TAN_WORKFLOW_TICKET_TYPES if not code or code == item]
        if 'OPS' in allowed:
            allowed.append('OCP')
        clauses.append(
            '(' + ' OR '.join(['q.ticket_id LIKE %s'] * len(allowed)) + ')' if allowed else '1 = 0'
        )
        params.extend(f'MCI-{item}-%' for item in allowed)
    elif code:
        clauses.append('q.ticket_type = %s')
        params.append(code)
    status_key = (status or '').strip()
    if status_key:
        wanted = status_key if status_key in ('Running', 'Complete', 'Aborted') else ''
        if status_key.casefold() in ('complete', 'completed'):
            wanted = 'Complete'
        elif status_key.casefold() == 'aborted':
            wanted = 'Aborted'
        elif status_key.casefold() == 'running':
            wanted = 'Running'
        if wanted:
            clauses.append('q.status = %s')
            params.append(wanted)
    text = (search or '').strip()
    if text:
        upper = text.upper()
        if upper.startswith('MCI-'):
            clauses.append('q.ticket_id LIKE %s')
            params.append(f'{text}%')
        else:
            clauses.append('(CHARINDEX(%s, q.ticket_id) > 0 OR CHARINDEX(%s, q.title) > 0)')
            params.extend([text, text])
    for item in tag_filters or []:
        tag_parts = ['tg.ticket_id = q.ticket_id']
        if item.get('major_id') is not None:
            tag_parts.append('tg.major_option_id = %s')
            params.append(int(item['major_id']))
        if item.get('minor_id') is not None:
            tag_parts.append('tg.minor_option_id = %s')
            params.append(int(item['minor_id']))
        if item.get('comment'):
            tag_parts.append('CHARINDEX(%s, tg.comment) > 0')
            params.append(item['comment'])
        clauses.append(
            'EXISTS (SELECT 1 FROM dbo.tag_tickets AS tg WITH (NOLOCK) WHERE '
            + ' AND '.join(tag_parts)
            + ')'
        )
    return ' AND '.join(clauses), params


def _query_live_page(
    *,
    start: str,
    end: str,
    methods: list[str],
    include_terminal: bool = False,
    search: str,
    ticket_type: str,
    status: str,
    tag_filters: list[dict] | None,
    offset: int,
    limit: int,
    table: str = LIVE_TABLE,
) -> tuple[int, list]:
    where_sql, params = _live_filter_sql(
        start=start,
        end=end,
        methods=methods,
        include_terminal=include_terminal,
        search=search,
        ticket_type=ticket_type,
        status=status,
        tag_filters=tag_filters,
        current_only=table == CURRENT_PRECONFIRM_TABLE,
    )
    current = table == CURRENT_PRECONFIRM_TABLE
    request_type_select = ''
    request_type_join = ''
    if current:
        from .ticket_analysis_new_workflow_snapshot import WORKFLOW_SNAPSHOT

        request_type_select = ', CAST(NULL AS nvarchar(400))'
        if _table_exists(WORKFLOW_SNAPSHOT):
            request_type_select = ', details.request_type'
            request_type_join = (
                f'LEFT JOIN dbo.{_q(WORKFLOW_SNAPSHOT)} AS details '
                'ON details.ORDERID = ranked.ticket_id AND details.PROCESSID = ranked.process_id'
            )
    read_hint = '' if current else 'WITH (NOLOCK)'
    # One row per ticket: latest matching phase enter in the window.
    base = f"""
FROM (
    SELECT
        q.*,
        ROW_NUMBER() OVER (
            PARTITION BY q.ticket_id
            ORDER BY q.phase_enter_time DESC, q.phase_key
        ) AS rn
    FROM dbo.{_q(table)} AS q {read_hint}
    WHERE {where_sql}
) AS ranked
"""
    count_sql = f'SELECT COUNT(*) {base} WHERE ranked.rn = 1'
    page_sql = f"""
SELECT
    ranked.ticket_id,
    ranked.title,
    ranked.process_id,
    ranked.create_time,
    CAST(NULL AS nvarchar(64)),
    ranked.status,
    ranked.phase_method,
    CASE WHEN ranked.phase_key <> N'terminal'
              AND ranked.phase_enter_time > CONVERT(datetime2, N'0001-01-01T00:00:00', 126)
         THEN ranked.phase_enter_time END,
    ranked.ticket_type,
    ranked.description{request_type_select}
{base}
{request_type_join}
WHERE ranked.rn = 1
ORDER BY ranked.phase_enter_time DESC, ranked.ticket_id DESC
OFFSET {int(offset)} ROWS FETCH NEXT {int(limit)} ROWS ONLY
"""
    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 5000')
        except Exception:
            pass
        try:
            cur.execute(count_sql, params)
            total = int(cur.fetchone()[0] or 0)
        except Exception:
            total = -1
        cur.execute(page_sql, params)
        rows = list(cur.fetchall())
        if total < 0:
            total = offset + len(rows) + (1 if len(rows) >= limit else 0)
        return total, rows


def _rows_from_live_query(raw_rows: list) -> list[dict[str, Any]]:
    staged = []
    phase_by_process: dict[str, tuple[str, Any]] = {}
    desc_by_process: dict[str, str] = {}
    for row in raw_rows:
        order_id = row[0]
        title = row[1]
        process_id = row[2]
        created_raw = row[3]
        end_raw = row[4]
        status = row[5]
        method = str(row[6] or '').strip()
        enter_time = row[7]
        ticket_type = str(row[8] or '').strip() or _ticket_type_from_order(order_id)
        description = str(row[9] or '').strip() if len(row) > 9 else ''
        if process_id and description:
            desc_by_process[str(process_id)] = description
        staged.append({
            'ticket_type': ticket_type,
            'process_id': process_id,
            'published_request_type': row[10] or '' if len(row) > 10 else None,
            'raw': (order_id, title, process_id, created_raw, end_raw, status),
        })
        phase_by_process[str(process_id)] = (method, enter_time)
    # Request-type labels only for the current page (≤20) — keep UI light.
    legacy_rows = [item for item in staged if item['published_request_type'] is None]
    names = _workflow_names(legacy_rows) if legacy_rows else {}
    tickets = []
    seen = set()
    for item in staged:
        order_id = item['raw'][0]
        if order_id in seen:
            continue
        seen.add(order_id)
        request_type = item['published_request_type']
        if request_type is None:
            request_type = names.get(item['process_id'], '')
        payload = _row_payload(item['raw'], request_type)
        method, enter_time = phase_by_process.get(str(item['process_id']), ('', None))
        payload['step'] = method
        payload['phase_entered_at'] = enter_time
        payload['phase_entered_at_display'] = _format_enter_time(enter_time)
        payload['type_of_request'] = payload.get('workflow') or ''
        payload['description'] = desc_by_process.get(str(item['process_id']), '')
        tickets.append(payload)
    tags = _tag_labels([row['ticket_id'] for row in tickets])
    for row in tickets:
        row['tags'] = tags.get(row['ticket_id'], '')
    return tickets


def parse_qa_query(params) -> dict[str, Any]:
    import json

    raw_methods = (params.get('perform_methods') or '').strip()
    methods: list[str] = []
    if raw_methods.startswith('['):
        try:
            parsed = json.loads(raw_methods)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            methods = [str(item) for item in parsed if str(item).strip()]
    from .ticket_analysis_activity import parse_activity_tag_filters

    tag_filters = parse_activity_tag_filters(
        params.get('tag_filters') or '',
        params.get('major_option_id') or '',
        params.get('minor_option_id') or '',
    )
    try:
        page = int(params.get('page') or 1)
    except (TypeError, ValueError):
        page = 1
    return {
        'search': (params.get('search') or '').strip(),
        'ticket_type': (params.get('ticket_type') or '').strip(),
        'request_type': (params.get('type_of_request') or '').strip(),
        'status': (params.get('status') or '').strip(),
        'perform_methods': methods,
        'tag_filters': tag_filters,
        'period_preset': (params.get('period_preset') or 'last_week').strip(),
        'date_from': (params.get('ticket_date_from') or '').strip(),
        'date_to': (params.get('ticket_date_to') or '').strip(),
        'page': page,
    }


def _empty_payload(
    *,
    preset_name: str,
    start: str,
    end: str,
    methods: list[str],
    page_no: int,
    hint: str = '',
) -> dict[str, Any]:
    return {
        'success': True,
        'rows': [],
        'total': 0,
        'returned': 0,
        'page': page_no,
        'page_size': PAGE_SIZE,
        'pages': 1,
        'qa_phases': methods,
        'period': {
            'period_preset': preset_name,
            'period_label': _period_label(preset_name, start, end, methods),
            'filter_basis': 'qa_activity',
        },
        'summary': {
            'row_count': 0,
            'unique_tickets': 0,
            'tagged_count': 0,
            'page': page_no,
            'pages': 1,
        },
        'all_tickets_hint': hint,
        'message': hint,
    }


def fetch_qa_page(
    *,
    search: str = '',
    ticket_type: str = '',
    request_type: str = '',
    status: str = '',
    perform_methods: list[str] | None = None,
    tag_filters: list[dict] | None = None,
    period_preset: str = 'last_week',
    date_from: str = '',
    date_to: str = '',
    page: int = 1,
    current_only: bool = False,
) -> dict[str, Any]:
    start, end, preset_name = qa_date_window(period_preset, date_from, date_to)
    methods = _phase_methods(perform_methods)
    page_no = max(1, int(page or 1))
    offset = (page_no - 1) * PAGE_SIZE

    table = CURRENT_PRECONFIRM_TABLE if current_only else LIVE_TABLE
    if not _table_exists(table):
        return _empty_payload(
            preset_name=preset_name,
            start=start,
            end=end,
            methods=methods,
            page_no=page_no,
            hint=(
                'Current QA is awaiting publication. Run: python manage.py publish_tan_pickup_phase'
                if current_only else 'QA live table is missing. Run: python manage.py deploy_tan_sftp_views '
                '(or Full SFTP sync).'
            ),
        )

    # request_type is resolved per-page via workflow names; ignore as SQL filter
    # when live table has no request-type column (keeps reads indexed/fast).
    _ = request_type
    total, raw_rows = _query_live_page(
        start=start,
        end=end,
        methods=methods,
        include_terminal=not perform_methods,
        search=search,
        ticket_type=ticket_type,
        status=status,
        tag_filters=tag_filters,
        offset=offset,
        limit=PAGE_SIZE,
        table=table,
    )
    tickets = _rows_from_live_query(raw_rows)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else 1
    tagged = sum(1 for row in tickets if row.get('tags'))
    return {
        'success': True,
        'rows': [_public_row(row) for row in tickets],
        'total': total,
        'returned': len(tickets),
        'page': page_no,
        'page_size': PAGE_SIZE,
        'pages': pages,
        'qa_phases': methods,
        'from_qa_live': True,
        'period': {
            'period_preset': preset_name,
            'period_label': _period_label(preset_name, start, end, methods),
            'filter_basis': 'qa_activity',
        },
        'summary': {
            'row_count': len(tickets),
            'unique_tickets': total,
            'tagged_count': tagged,
            'page': page_no,
            'pages': pages,
        },
    }


def fetch_qa_export_rows(**kwargs) -> list[dict[str, Any]]:
    start, end, _preset = qa_date_window(
        kwargs.get('period_preset', 'last_week'),
        kwargs.get('date_from', ''),
        kwargs.get('date_to', ''),
    )
    methods = _phase_methods(kwargs.get('perform_methods'))
    table = CURRENT_PRECONFIRM_TABLE if kwargs.get('current_only') else LIVE_TABLE
    if not _table_exists(table):
        return []
    _total, raw_rows = _query_live_page(
        start=start,
        end=end,
        methods=methods,
        include_terminal=not kwargs.get('perform_methods'),
        search=kwargs.get('search', ''),
        ticket_type=kwargs.get('ticket_type', ''),
        status=kwargs.get('status', ''),
        tag_filters=kwargs.get('tag_filters'),
        offset=0,
        limit=EXPORT_LIMIT,
        table=table,
    )
    return [_public_row(row) for row in _rows_from_live_query(raw_rows)]


def _public_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        'ticket_id': row.get('ticket_id') or '',
        'title': row.get('title') or '',
        'status': row.get('status') or '',
        'ticket_type': row.get('ticket_type') or '',
        'type_of_request': row.get('type_of_request') or '',
        'qa_perform_method': row.get('step') or '',
        'tags': row.get('tags') or '',
        'ticket_created_at': row.get('created_at_display') or '',
        'phase_entered_at': row.get('phase_entered_at_display') or '',
    }


def _inclusive_day(value: str) -> str:
    from datetime import datetime, timedelta

    if not value:
        return ''
    return (datetime.strptime(value[:10], '%Y-%m-%d').date() - timedelta(days=1)).isoformat()


def _period_label(preset: str, start: str, end: str, methods: list[str] | None = None) -> str:
    basis = 'QA activity date'
    if preset == 'this_week':
        return f'This week — {basis} ({start[:10]} to {_inclusive_day(end)})'
    if preset == 'today':
        return f'Today — {basis}'
    if preset == 'last_week':
        return f'Last 7 days — {basis}'
    if preset == 'last_month':
        return f'Last month — {basis}'
    if preset == 'custom':
        return f'{start[:10]} to {_inclusive_day(end)} — {basis}'
    if preset == 'all':
        return 'All dates'
    return preset


def fetch_qa_steps(ticket_type: str, *, current_only: bool = False) -> list[str]:
    """Fast step list from the live table (defaults + any stored for the type)."""
    code = (ticket_type or '').strip().upper()
    if not code.isalnum() or not (2 <= len(code) <= 8):
        return list(QA_DEFAULT_PHASES)
    table = CURRENT_PRECONFIRM_TABLE if current_only else LIVE_TABLE
    if not _table_exists(table):
        return list(QA_DEFAULT_PHASES)
    sql = f"""
SELECT DISTINCT phase_method
FROM dbo.{_q(table)} WITH (NOLOCK)
WHERE ticket_type = %s
  AND NULLIF(phase_method, N'') IS NOT NULL
ORDER BY phase_method
"""
    with connection.cursor() as cur:
        cur.execute(sql, [code])
        found = [str(row[0]) for row in cur.fetchall() if row and row[0]]
    if not found:
        return list(QA_DEFAULT_PHASES)
    # Keep defaults first for UX.
    ordered: list[str] = []
    seen: set[str] = set()
    for label in list(QA_DEFAULT_PHASES) + found:
        key = _normalize_phase(label)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(label)
    return ordered


def build_qa_excel_bytes(rows: list[dict[str, Any]]) -> bytes:
    from .dashboard_excel_export import build_workbook_bytes

    headers = [
        'Ticket ID',
        'Title',
        'Status',
        'Ticket Type',
        'Request Type',
        'Step',
        'QA Activity Date',
        'Created',
        'Tags',
    ]
    sheet_rows = [
        [
            row.get('ticket_id', ''),
            row.get('title', ''),
            row.get('status', ''),
            row.get('ticket_type', ''),
            row.get('type_of_request', ''),
            row.get('qa_perform_method', ''),
            row.get('phase_entered_at', ''),
            row.get('ticket_created_at', ''),
            row.get('tags', ''),
        ]
        for row in rows
    ]
    return build_workbook_bytes([
        {'title': 'QA Tickets', 'headers': headers, 'rows': sheet_rows},
    ])
