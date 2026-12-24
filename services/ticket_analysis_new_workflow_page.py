"""
Workflow Tickets page over tan_sftp_*.

The list is one page of tickets (15) for a date window, starting with today.
Workflow names and the step path are loaded only for the rows on screen, or
for the single ticket the user opens. VW_TAN_WORKFLOW_TICKETS stays current
with the SFTP tables for the same columns.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import connection
from django.utils import timezone

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_combined_sql import _qident, _sql_table
from .ticket_analysis_new_relational import existing_storage_table
from .ticket_analysis_new_type_views import (
    NR_DEFAULT_POLICY_COLUMN,
    WORKFLOW_OPTION_COLUMN,
    _form_option_table,
    _physical_column,
)
from .ticket_analysis_new_workflow import _format_duration

logger = logging.getLogger(__name__)

VIEW_NAME = 'VW_TAN_WORKFLOW_TICKETS'
PAGE_SIZE = 15

_EXTRA_WORKFLOW_OPTIONS = {
    'VDI': [
        'Internal VDI Request',
        'VDI Account Reset Pass',
        'VDI Tools Issue',
        'Create VDI Account',
        'Access From VDI Source',
        'Enable VDI Account',
        'VDI Connection Problem',
        'Temporary VM',
    ],
    'PMP': [
        'Add Server to PMP',
        'PMP Issues',
        'Access Users to Servers in PMP',
        'Add DB to ArcSight',
        'PAM Issues',
    ],
    'DBR': [
        'Kill Session',
        'Shrink Datafile',
        'Create DB User',
        'Grant Privilege',
        'Table Space',
        'DB General Request',
        'Create DB Link',
    ],
    'DR': [
        'Dongle Activation - Deactivation',
        'Keyhan Binding',
        'APN Activation',
        'Dongle Dual Access',
        'Edit Dongle Configuration',
    ],
    'IGM': [
        'Windows',
        'Dongle Activation - Deactivation',
        'OS server security',
        'Keyhan MAC Binding',
        'Linux General Request',
        'Linux_Open Shift',
        'Network General Request',
        'Help Desk',
    ],
    'ZBX': [
        'Add or Remove Item or Trigger',
        'Contact List Notification',
        'Create User and Access Management',
        'Add Service Log Monitoring',
    ],
}


def workflow_ticket_types() -> list[str]:
    from .ticket_analysis_new_datasource_registry import datasource_specs_for_deploy
    from .ticket_analysis_new_combined_sql import discover_existing_tan_sftp_tables

    tables = discover_existing_tan_sftp_tables()
    specs = datasource_specs_for_deploy(existing_tables=tables) if tables else ()
    codes = sorted({(code or '').upper() for _stem, code, _cols in specs if code})
    return codes


def workflow_request_options(base: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    merged = {key: list(values) for key, values in (base or {}).items()}
    for code, labels in _EXTRA_WORKFLOW_OPTIONS.items():
        current = merged.get(code) or []
        seen = {item.casefold() for item in current}
        for label in labels:
            if label.casefold() not in seen:
                current.append(label)
                seen.add(label.casefold())
        merged[code] = current
    return merged


def _process_table() -> str:
    return existing_storage_table('NF_SYS_PROCESS.csv') or _sql_table('NF_SYS_PROCESS.csv')


def _record_table() -> str:
    return existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or _sql_table('NF_SYS_PROCESS_RECORD.csv')


def _datasource_table(ticket_type: str) -> str:
    code = (ticket_type or '').upper()
    return existing_storage_table(f'TBL_WF{code}_DATASOURCE.csv') or _sql_table(f'TBL_WF{code}_DATASOURCE.csv')


def _as_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if not settings.USE_TZ:
        if timezone.is_aware(value):
            return timezone.make_naive(value, timezone.get_current_timezone())
        return value
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_current_timezone())
    return timezone.localtime(value)


def _local_day(value: datetime | None = None):
    return _as_local(value or timezone.now()).date()


def date_window(preset: str, date_from: str = '', date_to: str = '') -> tuple[str, str, str]:
    """Inclusive start and exclusive end as ISO strings, plus the preset name."""
    name = (preset or 'today').strip().lower() or 'today'
    today = _local_day()
    if name == 'all':
        return '', '', 'all'
    if name == 'custom':
        start = _parse_day(date_from) or today
        end = _parse_day(date_to) or start
        if end < start:
            start, end = end, start
        return _iso(start), _iso(end + timedelta(days=1)), 'custom'
    if name in ('last_week', 'this_week', 'week'):
        # Iran week starts on Saturday.
        start = today - timedelta(days=(today.weekday() - 5) % 7)
        if name == 'last_week':
            end = start
            start = start - timedelta(days=7)
            return _iso(start), _iso(end), 'last_week'
        return _iso(start), _iso(today + timedelta(days=1)), 'this_week'
    if name == 'last_month':
        start = today.replace(day=1)
        previous_end = start
        previous_start = (start - timedelta(days=1)).replace(day=1)
        return _iso(previous_start), _iso(previous_end), 'last_month'
    tomorrow = today + timedelta(days=1)
    return _iso(today), _iso(tomorrow), 'today'


def _parse_day(text: str):
    raw = (text or '').strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _iso(day) -> str:
    return day.strftime('%Y-%m-%d 00:00:00')


def _status_sql(alias: str = 'p') -> str:
    return f"""
CASE
    WHEN LOWER(LTRIM(RTRIM({alias}.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
        THEN N'Complete'
    WHEN LOWER(LTRIM(RTRIM({alias}.PROCESSSTATUS))) IN (
        N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
    ) THEN N'Aborted'
    ELSE N'Running'
END
""".strip()


def _status_predicate(statuses: list[str] | None) -> tuple[str, list]:
    wanted = []
    for item in statuses or []:
        key = (item or '').strip().casefold()
        if key in ('complete', 'completed'):
            wanted.append('Complete')
        elif key == 'aborted':
            wanted.append('Aborted')
        elif key == 'running':
            wanted.append('Running')
    wanted = list(dict.fromkeys(wanted))
    if not wanted or len(wanted) >= 3:
        return '', []
    marks = ', '.join(['%s'] * len(wanted))
    return f' AND ({_status_sql()}) IN ({marks})', wanted


def _tag_sql(tag_filters: list[dict] | None) -> tuple[str, list]:
    parts = []
    params: list = []
    for item in tag_filters or []:
        clauses = ['tg.ticket_id = p.ORDERID']
        major_id = item.get('major_id')
        minor_id = item.get('minor_id')
        comment = (item.get('comment') or '').strip()
        if major_id is not None:
            clauses.append('tg.major_option_id = %s')
            params.append(int(major_id))
        if minor_id is not None:
            clauses.append('tg.minor_option_id = %s')
            params.append(int(minor_id))
        if comment:
            clauses.append('CHARINDEX(%s, tg.comment) > 0')
            params.append(comment)
        parts.append(
            'EXISTS (SELECT 1 FROM dbo.tag_tickets AS tg WITH (NOLOCK) WHERE '
            + ' AND '.join(clauses)
            + ')'
        )
    if not parts:
        return '', []
    return ' AND ' + ' AND '.join(parts), params


def _workflow_exists_sql(ticket_types: list[str], workflow_name: str) -> tuple[str, list]:
    label = (workflow_name or '').strip()
    if not label:
        return '', []
    form_table = _form_option_table()
    branches = []
    params: list = []
    types = ticket_types or list(WORKFLOW_OPTION_COLUMN)
    for code in types:
        code = code.upper()
        column = WORKFLOW_OPTION_COLUMN.get(code)
        if not column:
            continue
        table = _datasource_table(code)
        phys = _physical_column(table, column)
        if not phys:
            continue
        branches.append(
            f"""
EXISTS (
    SELECT 1
    FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
    INNER JOIN dbo.{_qident(form_table)} AS f WITH (NOLOCK)
        ON f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(phys)})))
    WHERE d.PROCESSID = p.PROCESSID
      AND f.OPTIONLABEL = %s
)
""".strip()
        )
        params.append(label)
        if code == 'NR':
            policy = _physical_column(table, NR_DEFAULT_POLICY_COLUMN)
            if policy:
                branches.append(
                    f"""
EXISTS (
    SELECT 1
    FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
    INNER JOIN dbo.{_qident(form_table)} AS f WITH (NOLOCK)
        ON f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(policy)})))
    WHERE d.PROCESSID = p.PROCESSID
      AND f.OPTIONLABEL = %s
)
""".strip()
                )
                params.append(label)
    if not branches:
        return ' AND 1 = 0', []
    return ' AND (' + ' OR '.join(branches) + ')', params


def _list_where(
    *,
    start: str,
    end: str,
    ticket_types: list[str] | None,
    statuses: list[str] | None,
    search: str,
    workflow_name: str,
    tag_filters: list[dict] | None,
) -> tuple[str, list]:
    sql = ["p.ORDERID LIKE %s"]
    params: list = ['MCI-%']
    if start and end:
        sql.append('p.CREATETIME >= %s AND p.CREATETIME < %s')
        params.extend([start, end])
    types = [item.upper() for item in (ticket_types or []) if item]
    if types:
        prefixes = [f'MCI-{code}-%' for code in types]
        if 'OPS' in types:
            prefixes.append('MCI-OCP-%')
        marks = ' OR '.join(['p.ORDERID LIKE %s'] * len(prefixes))
        sql.append(f'({marks})')
        params.extend(prefixes)
    status_sql, status_params = _status_predicate(statuses)
    tag_sql, tag_params = _tag_sql(tag_filters)
    flow_sql, flow_params = _workflow_exists_sql(types, workflow_name)
    text = (search or '').strip()
    search_sql = ''
    search_params: list = []
    if text:
        # Ticket-id shaped searches can seek ORDERID; free text still uses CHARINDEX.
        upper = text.upper()
        if upper.startswith('MCI-'):
            search_sql = ' AND p.ORDERID LIKE %s'
            search_params = [f'{text}%']
        elif re.fullmatch(r'[A-Z0-9-]{6,}', upper):
            search_sql = ' AND p.ORDERID LIKE %s'
            search_params = [f'%{text}%']
        else:
            search_sql = ' AND (CHARINDEX(%s, p.ORDERID) > 0 OR CHARINDEX(%s, p.TITLE) > 0)'
            search_params = [text, text]
    where = 'WHERE ' + ' AND '.join(sql) + status_sql + tag_sql + flow_sql + search_sql
    return where, params + status_params + tag_params + flow_params + search_params


def _ticket_type_from_order(order_id: str) -> str:
    parts = (order_id or '').split('-')
    if len(parts) >= 2 and parts[0].upper() == 'MCI':
        code = parts[1].upper()
        return 'OPS' if code == 'OCP' else code
    return ''


def _age_level(seconds: int, closed: bool) -> str:
    if closed:
        return 'neutral'
    if seconds <= 86400:
        return 'green'
    if seconds <= 259200:
        return 'yellow'
    return 'red'


def _workflow_names(rows: list[dict]) -> dict[str, str]:
    by_type: dict[str, list[str]] = {}
    for row in rows:
        code = row.get('ticket_type') or ''
        process_id = row.get('process_id') or ''
        if code and process_id:
            by_type.setdefault(code, []).append(process_id)
    found: dict[str, str] = {}
    if not by_type or connection.vendor != 'microsoft':
        return found
    form_table = existing_storage_table('TBL_FORMCONF_OPTIONS.csv')
    if not form_table or not all(_physical_column(form_table, col) for col in ('_csv_ID', 'OPTIONLABEL')):
        return found
    with connection.cursor() as cur:
        for code, process_ids in by_type.items():
            column = WORKFLOW_OPTION_COLUMN.get(code)
            table = _datasource_table(code)
            phys = _physical_column(table, column) if column else ''
            if not phys:
                continue
            marks = ', '.join(['%s'] * len(process_ids))
            policy_sql = 'CAST(NULL AS nvarchar(200))'
            joins = ''
            if code == 'NR':
                policy = _physical_column(table, NR_DEFAULT_POLICY_COLUMN)
                if policy:
                    policy_sql = 'policy_opt.option_label'
                    joins = f"""
OUTER APPLY (
    SELECT TOP (1) NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N'') AS option_label
    FROM dbo.{_qident(form_table)} AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(policy)})))
      AND f.OPTIONLABEL = N'Default Policy'
) AS policy_opt
"""
            cur.execute(
                f"""
                SELECT d.PROCESSID,
                    COALESCE(
                        NULLIF(type_opt.option_label, N'None'),
                        {policy_sql}
                    ) AS workflow_name
                FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
                OUTER APPLY (
                    SELECT TOP (1) NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N'') AS option_label
                    FROM dbo.{_qident(form_table)} AS f WITH (NOLOCK)
                    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(phys)})))
                ) AS type_opt
                {joins}
                WHERE d.PROCESSID IN ({marks})
                """,
                process_ids,
            )
            for process_id, workflow_name in cur.fetchall():
                if workflow_name:
                    found[str(process_id)] = str(workflow_name)
    return found


def _row_payload(raw: tuple, workflow_name: str) -> dict[str, Any]:
    order_id, title, process_id, created_raw, end_raw, status = raw
    created = _as_local(_parse_stored_dt(created_raw))
    ended = _as_local(_parse_stored_dt(end_raw)) if status == 'Complete' else None
    now = _as_local(timezone.now())
    finish = ended or now
    seconds = int((finish - created).total_seconds()) if created else 0
    closed = status in ('Complete', 'Aborted')
    return {
        'ticket_id': order_id,
        'title': title or '',
        'ticket_type': _ticket_type_from_order(order_id),
        'process_id': process_id or '',
        'status': status,
        'request_type': workflow_name or '',
        'workflow': workflow_name or '',
        'created_at_display': created.strftime('%Y-%m-%d %H:%M') if created else '—',
        'closed_at_display': ended.strftime('%Y-%m-%d %H:%M') if ended else '—',
        'ticket_age_seconds': max(0, seconds),
        'ticket_age_display': _format_duration(seconds) if created else '—',
        'age_mode': 'closed' if closed else 'open',
        'age_level': _age_level(max(0, seconds), closed),
        'step_count': None,
        'description': '',
    }


def _attach_list_descriptions(tickets: list[dict[str, Any]]) -> None:
    """Fill list Description from tan_ticket_descriptions_live (preferred DESC column)."""
    if connection.vendor != 'microsoft' or not tickets:
        return
    try:
        from .ticket_analysis_new_descriptions import DESC_LIVE_TABLE
    except ImportError:
        return

    pids = sorted({
        str(t.get('process_id') or '').strip()
        for t in tickets
        if str(t.get('process_id') or '').strip()
    })
    if not pids:
        return
    with connection.cursor() as cur:
        cur.execute(
            "SELECT OBJECT_ID(%s, N'U')",
            [f'dbo.{DESC_LIVE_TABLE}'],
        )
        if not (cur.fetchone() or (None,))[0]:
            return
        marks = ','.join(['%s'] * len(pids))
        cur.execute(
            f"""
            SELECT [process_id], [description]
            FROM dbo.[{DESC_LIVE_TABLE}] WITH (NOLOCK)
            WHERE [process_id] IN ({marks})
            """,
            pids,
        )
        by_pid = {str(pid): (desc or '').strip() for pid, desc in cur.fetchall()}
    for ticket in tickets:
        ticket['description'] = by_pid.get(str(ticket.get('process_id') or '').strip(), '')


def _parse_stored_dt(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace('T', ' ')
    for fmt, size in (('%Y-%m-%d %H:%M:%S', 19), ('%Y-%m-%d %H:%M', 16), ('%Y-%m-%d', 10)):
        try:
            return datetime.strptime(text[:size], fmt)
        except ValueError:
            continue
    return None


TAN_WORKFLOW_TICKET_TYPES = ('VMR', 'PMR', 'PSR', 'OPS')
TAN_WORKFLOW_OUTCOMES = ('accept', 'reject', 'technical_inquiry')


def _handoff_outcomes_sql(outcomes):
    from .models import TicketAnalysis

    analysis_table = _qident(TicketAnalysis._meta.db_table)
    placeholders = ', '.join(['%s'] * len(outcomes))
    return f"""EXISTS (
        SELECT 1 FROM {analysis_table} AS analysis
        WHERE UPPER(LTRIM(RTRIM(analysis.ticket_id))) = UPPER(LTRIM(RTRIM(p.ORDERID)))
          AND JSON_VALUE(
              CASE WHEN ISJSON(analysis.field_values) = 1 THEN analysis.field_values END,
              '$.tan_workflow_outcome'
          ) IN ({placeholders})
    )"""


def current_handoff_ticket_types():
    source = _done_workflow_source()
    with connection.cursor() as cursor:
        cursor.execute(
            f"""SELECT DISTINCT LEFT(p.ORDERID, NULLIF(CHARINDEX('-', p.ORDERID, 5), 0) - 1)
                FROM {source}
                WHERE CHARINDEX('-', p.ORDERID, 5) > 0""",
            [],
        )
        present = {_ticket_type_from_order(row[0]) for row in cursor.fetchall()}
    return [code for code in TAN_WORKFLOW_TICKET_TYPES if code in present]


def current_handoff_request_options():
    source = _done_workflow_source()
    with connection.cursor() as cursor:
        cursor.execute(
            f"""SELECT DISTINCT LEFT(p.ORDERID, NULLIF(CHARINDEX('-', p.ORDERID, 5), 0) - 1),
                       p.request_type
                FROM {source}
                WHERE p.request_type IS NOT NULL
                ORDER BY p.request_type""",
            [],
        )
        options = {}
        for prefix, label in cursor.fetchall():
            values = options.setdefault(_ticket_type_from_order(prefix), [])
            if label not in values:
                values.append(label)
    return options


def _done_workflow_source(ticket_type: str = '') -> str:
    from .ticket_analysis_new_workflow_snapshot import WORKFLOW_SNAPSHOT

    table = _qident(WORKFLOW_SNAPSHOT)
    type_filter = ''
    if ticket_type in TAN_WORKFLOW_TICKET_TYPES:
        type_filter = f"AND (src.ORDERID LIKE N'MCI-{ticket_type}-%%'"
        if ticket_type == 'OPS':
            type_filter += " OR src.ORDERID LIKE N'MCI-OCP-%%'"
        type_filter += ')'
    return f"""(
        SELECT src.ORDERID, src.TITLE, src.PROCESSID, src.CREATETIME, src.ENDTIME,
               src.PROCESSSTATUS, src.request_type
        FROM dbo.{table} AS src
        WHERE LOWER(LTRIM(RTRIM(src.PROCESSSTATUS))) = N'running'
          {type_filter}
    ) AS p"""


def _latest_create_day(where: str, params: list, source: str) -> str:
    with connection.cursor() as cur:
        cur.execute(
            f'SELECT MAX(p.CREATETIME) FROM {source} {where}',
            params,
        )
        row = cur.fetchone()
    text = str((row[0] if row else '') or '').strip()
    if len(text) >= 10 and text[4] == '-' and text[7] == '-':
        return text[:10]
    return ''


def _query_ticket_page(where: str, params: list, offset: int, source: str) -> tuple[int, list]:
    status_expr = _status_sql()
    # Fetch one extra row to know whether another page exists without a full COUNT
    # on the huge process table when the caller is on page 1.
    fetch_n = PAGE_SIZE + 1
    page_sql = f"""
SELECT p.ORDERID, p.TITLE, p.PROCESSID, p.CREATETIME, p.ENDTIME, {status_expr} AS ticket_status
FROM {source}
{where}
ORDER BY p.CREATETIME DESC, p.ORDERID DESC
OFFSET {offset} ROWS FETCH NEXT {fetch_n} ROWS ONLY
"""
    with connection.cursor() as cur:
        cur.execute(page_sql, params)
        rows = list(cur.fetchall())
        has_more = len(rows) > PAGE_SIZE
        page_rows = rows[:PAGE_SIZE]
        if offset == 0 and not has_more:
            return len(page_rows), page_rows
        count_sql = f'SELECT COUNT(*) FROM {source} {where}'
        cur.execute(count_sql, params)
        total = int(cur.fetchone()[0] or 0)
        return total, page_rows


def _attach_latest_process_record(tickets):
    from .ticket_analysis_new_workflow_snapshot import WORKFLOW_SNAPSHOT

    if not tickets:
        return
    ids = [ticket['ticket_id'] for ticket in tickets]
    placeholders = ', '.join(['%s'] * len(ids))
    with connection.cursor() as cursor:
        cursor.execute(
            f"""SELECT ORDERID, request_type, assignee, recorded_at, operator, creator, manager
                FROM dbo.{_qident(WORKFLOW_SNAPSHOT)} WHERE ORDERID IN ({placeholders})""",
            ids,
        )
        records = {row[0]: row[1:] for row in cursor.fetchall()}
    for ticket in tickets:
        record = records.get(ticket['ticket_id'])
        if record:
            request_type, assignee, recorded_at, operator, creator, manager = record
            ticket.update(request_type=request_type or '', workflow=request_type or '')
            ticket['latest_record'] = dict(
                assignee=assignee, recorded_at=recorded_at, operator=operator,
                creator=creator, manager=manager,
            )


def fetch_workflow_page(
    *,
    search: str = '',
    ticket_types: list[str] | None = None,
    request_type: str = '',
    status_buckets: list[str] | None = None,
    date_preset: str = 'today',
    date_from: str = '',
    date_to: str = '',
    tag_filters: list[dict] | None = None,
    page: int = 1,
    done_only: bool = False,
    outcome: str = 'all',
) -> dict[str, Any]:
    from time import perf_counter

    started = perf_counter()
    if done_only:
        selected_type = next((code for code in (ticket_types or []) if code in TAN_WORKFLOW_TICKET_TYPES), '')
        ticket_types = [selected_type] if selected_type else []
        source = _done_workflow_source(selected_type)
    else:
        source = f"dbo.{_qident(_process_table())} AS p WITH (NOLOCK)"
    start, end, preset = date_window(date_preset, date_from, date_to)
    page_no = max(1, int(page or 1))
    offset = (page_no - 1) * PAGE_SIZE
    filters = dict(
        ticket_types=ticket_types,
        statuses=status_buckets,
        search=search,
        workflow_name='' if done_only else request_type,
        tag_filters=tag_filters,
    )
    outcome = (outcome or 'all').strip().lower()
    if outcome not in ('accept', 'reject', 'technical_inquiry', 'all'):
        outcome = 'all'

    def workflow_where(start, end):
        where, params = _list_where(start=start, end=end, **filters)
        if done_only:
            if outcome != 'all':
                where += ' AND ' + _handoff_outcomes_sql((outcome,))
                params.append(outcome)
            if request_type:
                where += ' AND p.request_type = %s'
                params.append(request_type)
        return where, params

    where, params = workflow_where(start, end)
    total, raw_rows = _query_ticket_page(where, params, offset, source)
    notice = ''
    if total == 0 and preset == 'today':
        open_where, open_params = workflow_where('', '')
        latest = _latest_create_day(open_where, open_params, source)
        latest_day = _parse_day(latest)
        if latest_day and latest != (start or '')[:10]:
            start = _iso(latest_day)
            end = _iso(latest_day + timedelta(days=1))
            where, params = workflow_where(start, end)
            total, raw_rows = _query_ticket_page(where, params, offset, source)
            if total:
                notice = f'No tickets were created today. Showing {total} from {latest}.'
    list_ready = perf_counter()
    staged = []
    for order_id, title, process_id, created_raw, end_raw, status in raw_rows:
        staged.append({
            'ticket_type': _ticket_type_from_order(order_id),
            'process_id': process_id,
            'raw': (order_id, title, process_id, created_raw, end_raw, status),
        })
    names = {} if done_only else _workflow_names(staged)
    tickets = [
        _row_payload(item['raw'], names.get(item['process_id'], ''))
        for item in staged
    ]
    _attach_list_descriptions(tickets)
    descriptions_ready = perf_counter()
    if done_only:
        _attach_latest_process_record(tickets)
        records_ready = perf_counter()
        logger.info(
            'Workflow timing: list_and_count_ms=%.0f names_and_descriptions_ms=%.0f latest_records_ms=%.0f rows=%d',
            (list_ready - started) * 1000,
            (descriptions_ready - list_ready) * 1000,
            (records_ready - descriptions_ready) * 1000,
            len(tickets),
        )
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE) if total else 1
    return {
        'success': True,
        'mode': 'list',
        'tickets': tickets,
        'total': total,
        'returned': len(tickets),
        'page': page_no,
        'page_size': PAGE_SIZE,
        'pages': pages,
        'preset': preset,
        'date_from': (start or '')[:10],
        'date_to': (end or '')[:10],
        'notice': notice,
        'truncated': False,
    }


def _description_text(value: str) -> str:
    text = (value or '').strip()
    if len(text) < 8:
        return ''
    lowered = text.casefold()
    if lowered.startswith('user:') or lowered.startswith('group:'):
        return ''
    if lowered.startswith('http://') or lowered.startswith('https://') or lowered.startswith('sftp://'):
        return ''
    if text.replace('.', '', 1).isdigit():
        return ''
    return text


_DESC_COLUMN_CACHE: dict[str, tuple[str, ...]] = {}


def _is_description_column(name: str) -> bool:
    """True for SDM form description fields (*DESC*, *DESCRIP*, typo *DECRIPT*)."""
    key = (name or '').casefold()
    if not key or key.startswith('tan_') or key in {
        'natural_key', 'row_hash', 'imported_at', 'processid', 'orderid',
    }:
        return False
    return 'desc' in key or 'decript' in key


def _description_field_label(column: str) -> str:
    raw = (column or '').strip().rstrip('_')
    return raw or column or 'Description'


def _datasource_description_columns(table: str) -> tuple[str, ...]:
    key = (table or '').strip()
    if not key:
        return ()
    cached = _DESC_COLUMN_CACHE.get(key)
    if cached is not None:
        return cached
    if connection.vendor != 'microsoft':
        _DESC_COLUMN_CACHE[key] = ()
        return ()
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON t.object_id = c.object_id
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name = %s
            ORDER BY c.column_id
            """,
            [key],
        )
        cols = tuple(name for (name,) in cur.fetchall() if _is_description_column(str(name)))
    _DESC_COLUMN_CACHE[key] = cols
    return cols


def _fetch_datasource_descriptions(process_id: str, ticket_type: str) -> list[dict[str, str]]:
    """
    All non-empty Description fields from TBL_WF{type}_DATASOURCE joined on PROCESSID.

    Every filled *DESC* column is kept (even when texts are identical across fields).
    """
    pid = (process_id or '').strip()
    code = (ticket_type or '').strip().upper()
    if not pid or not code:
        return []
    table = existing_storage_table(f'TBL_WF{code}_DATASOURCE.csv') or ''
    if not table:
        return []
    columns = _datasource_description_columns(table)
    if not columns:
        return []
    select_list = ', '.join(f'd.{_qident(col)}' for col in columns)
    with connection.cursor() as cur:
        cur.execute(
            f"""
            SELECT TOP (1) {select_list}
            FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
            WHERE LTRIM(RTRIM(d.PROCESSID)) = LTRIM(RTRIM(%s))
            """,
            [pid],
        )
        row = cur.fetchone()
    if not row:
        return []
    items: list[dict[str, str]] = []
    seen_fields: set[str] = set()
    for column, value in zip(columns, row):
        text = ('' if value is None else str(value)).strip()
        if not text:
            continue
        field_key = (column or '').casefold()
        if field_key in seen_fields:
            continue
        seen_fields.add(field_key)
        items.append({
            'field': column,
            'label': _description_field_label(column),
            'text': text,
            'source': 'datasource',
        })
    return items


def _compact_ident(value: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', (value or '').casefold())


_DESC_TYPE_SUFFIXES = tuple(
    sorted(
        {
            *(code.casefold() for code in WORKFLOW_OPTION_COLUMN.keys() if code),
            'nr', 'dr', 'vmr', 'pmr', 'psr', 'osr', 'nsi', 'vdi', 'ops',
            'igm', 'dbr', 'zbx', 'ocp', 'pmp', 'cda',
        },
        key=len,
        reverse=True,
    )
)


def _description_field_stem(field: str) -> str:
    """Strip DESC/DESCRIP suffixes and trailing ticket-type code from a column name."""
    stem = _compact_ident(field)
    for suffix in (
        'description', 'descriptiaon', 'descrip', 'descript',
        'decription', 'decript', 'desc',
    ):
        if stem.endswith(suffix) and len(stem) > len(suffix):
            stem = stem[: -len(suffix)]
            break
    for token in _DESC_TYPE_SUFFIXES:
        # Keep acronyms like ANR/PNR (do not reduce them to a single letter).
        if token and stem.endswith(token) and (len(stem) - len(token)) >= 2:
            stem = stem[: -len(token)]
            break
    return stem


def _is_creator_description_field(field: str) -> bool:
    stem = _description_field_stem(field)
    raw = _compact_ident(field)
    if not stem:
        return False
    if stem in {'c', 'create', 'creator', 'cnr', 'cdr', 'cvmr', 'cpmr', 'cpsr'}:
        return True
    # CNRDESCRIPTION / CDRDESCRIPTION → leading C + short stem, not Confirm/Config.
    if stem.startswith('c') and not any(
        stem.startswith(prefix)
        for prefix in ('conf', 'confirm', 'cross', 'check', 'config')
    ):
        return len(stem) <= 6
    if raw.startswith(('cnrdescription', 'cdrdescription', 'cvmrdescription', 'cpmrdescription')):
        return True
    return False


def _score_description_to_method(field: str, method: str) -> int:
    """Heuristic score linking a datasource Description column to PERFORMMETHOD."""
    stem = _description_field_stem(field)
    method_c = _compact_ident(method)
    if not stem or not method_c:
        return 0
    score = 0

    def hit(*needles: str, weight: int = 5) -> None:
        nonlocal score
        if any(n and n in method_c for n in needles):
            score += weight

    if stem.startswith('pre') or 'preconfirm' in stem:
        hit('preconfirm', 'preconfirmation', weight=10)
        hit('pre', weight=4)
    if 'confirm' in stem or stem.startswith('conf'):
        hit('confirm', weight=8)
        if 'rej' in stem or 'reject' in stem:
            hit('reject', weight=6)
    if 'security' in stem or stem.startswith('sec') or stem in {'se', 'sed'}:
        hit('security', weight=8)
    if 'techinquir' in stem or ('tech' in stem and 'inquir' in stem):
        hit('technicalinquiry', 'techinquiry', 'inquiry', weight=10)
    elif stem.startswith('tech'):
        hit('technical', 'tech', weight=5)
    if 'anadeci' in stem or 'decision' in stem:
        hit('decision', weight=10)
        hit('analyze', weight=3)
    if 'assign' in stem:
        hit('assign', weight=7)
    if 'two' in stem or stem.endswith('2'):
        hit('two', '2', weight=4)
    if 'three' in stem or stem.endswith('3'):
        hit('three', '3', weight=4)
    if 'four' in stem or stem.endswith('4'):
        hit('four', '4', weight=4)
    if 'analyze' in stem or stem.startswith('anr') or stem.startswith('ana'):
        if 'anadeci' not in stem:
            hit('analyze', weight=6)
    if 'manager' in stem or stem.startswith('man') or stem.startswith('mng'):
        hit('manager', weight=8)
    if 'service' in stem or stem.startswith('serv'):
        hit('service', weight=8)
    if 'approv' in stem or stem in {'ap', 'apd'}:
        hit('approv', weight=8)
    if 'process' in stem or stem.startswith('pnr') or (
        stem.startswith('p') and not stem.startswith('pre') and stem not in {'ap', 'apd'}
    ):
        hit('process', weight=5)
    if 'owner' in stem:
        hit('owner', weight=6)
    if 'reject' in stem or 'rej' in stem:
        hit('reject', weight=6)
    if stem == 'end' or stem.endswith('end'):
        hit('end', weight=4)
    return score


def _attach_descriptions_to_steps(
    steps: list[dict[str, Any]],
    descriptions: list[dict[str, str]],
) -> None:
    """
    Place each Description under the matching PERFORMMETHOD step card.
    Creator fields go on the oldest step; unmatched fields stay on Current
    so nothing is dropped from the UI.
    """
    if not steps:
        return
    current = next((step for step in steps if step.get('is_current')), steps[0])
    oldest = steps[-1]
    for step in steps:
        kept = [
            item for item in (step.get('descriptions') or [])
            if isinstance(item, dict) and (item.get('source') or '') == 'process_record'
        ]
        step['descriptions'] = kept

    for item in descriptions:
        if not isinstance(item, dict):
            continue
        source = (item.get('source') or '').strip()
        if source == 'process_record':
            continue
        field = item.get('field') or ''
        if _is_creator_description_field(field):
            target = oldest
        else:
            best_idx = -1
            best_score = 0
            for idx, step in enumerate(steps):
                score = _score_description_to_method(field, str(step.get('step') or ''))
                if score > best_score:
                    best_score = score
                    best_idx = idx
            if best_idx >= 0 and best_score >= 4:
                target = steps[best_idx]
            else:
                target = current
        bucket = target.setdefault('descriptions', [])
        bucket.append(item)

    for step in steps:
        items = step.get('descriptions') or []
        if items and not (step.get('description') or '').strip():
            step['description'] = items[0].get('text') or ''


def _datastore_people(process_id: str) -> list[str]:
    """Names stored on the ticket in DATASTORE as user: or group: tokens."""
    store = existing_storage_table('TBL_DATASTORE.csv') or ''
    user_table = existing_storage_table('TBL_UM_USER.csv') or ''
    group_table = existing_storage_table('TBL_UM_GROUP.csv') or ''
    if not store or not process_id:
        return []
    names: list[str] = []
    with connection.cursor() as cur:
        if user_table:
            cur.execute(
                f"""
                SELECT DISTINCT NULLIF(LTRIM(RTRIM(u.FULLNAME)), N'')
                FROM dbo.{_qident(store)} AS s WITH (NOLOCK)
                INNER JOIN dbo.{_qident(user_table)} AS u WITH (NOLOCK)
                    ON u.PROCESSID = s.PROCESSID
                   AND TRY_CONVERT(bigint, u.USER_ID) = TRY_CONVERT(bigint, REPLACE(
                        SUBSTRING(LTRIM(CONVERT(nvarchar(80), s.STRINGVALUE)), 6, 40),
                        N';',
                        N''
                   ))
                   AND TRY_CONVERT(bigint, REPLACE(
                        SUBSTRING(LTRIM(CONVERT(nvarchar(80), s.STRINGVALUE)), 6, 40),
                        N';',
                        N''
                   )) IS NOT NULL
                WHERE s.PROCESSID = %s
                  AND LOWER(LEFT(LTRIM(CONVERT(nvarchar(40), s.STRINGVALUE)), 5)) = N'user:'
                """,
                [process_id],
            )
            names.extend(row[0] for row in cur.fetchall() if row and row[0])
        if group_table:
            cur.execute(
                f"""
                SELECT DISTINCT COALESCE(
                    NULLIF(LTRIM(RTRIM(g.GROUP_NAME)), N''),
                    NULLIF(LTRIM(RTRIM(g.FULLNAME)), N'')
                )
                FROM dbo.{_qident(store)} AS s WITH (NOLOCK)
                INNER JOIN dbo.{_qident(group_table)} AS g WITH (NOLOCK)
                    ON g.PROCESSID = s.PROCESSID
                   AND TRY_CONVERT(bigint, g.GROUP_ID) = TRY_CONVERT(bigint, REPLACE(
                        SUBSTRING(LTRIM(CONVERT(nvarchar(80), s.STRINGVALUE)), 7, 40),
                        N';',
                        N''
                   ))
                   AND TRY_CONVERT(bigint, REPLACE(
                        SUBSTRING(LTRIM(CONVERT(nvarchar(80), s.STRINGVALUE)), 7, 40),
                        N';',
                        N''
                   )) IS NOT NULL
                WHERE s.PROCESSID = %s
                  AND LOWER(LEFT(LTRIM(CONVERT(nvarchar(40), s.STRINGVALUE)), 6)) = N'group:'
                """,
                [process_id],
            )
            names.extend(row[0] for row in cur.fetchall() if row and row[0])
    return names


def fetch_workflow_path(
    ticket_id: str, *, user=None, all_users: bool = False, include_done_fallback: bool = False, handoff_steps_only: bool = False,
) -> dict[str, Any]:
    order_id = normalize_ticket_id(ticket_id)
    table = _qident(_process_table())
    rec = _qident(_record_table())
    where = 'p.ORDERID = %s'
    order = ''
    if include_done_fallback:
        where = 'UPPER(LTRIM(RTRIM(p.ORDERID))) = UPPER(%s)'
        order = 'ORDER BY TRY_CONVERT(datetime2, p.LASTUPDATETIME) DESC, p.tan_row_id DESC'
    with connection.cursor() as cur:
        cur.execute(
            f"""
            SELECT TOP (1) p.ORDERID, p.TITLE, p.PROCESSID, p.CREATETIME, p.ENDTIME, {_status_sql()}
            FROM dbo.{table} AS p WITH (NOLOCK)
            WHERE {where}
            {order}
            """,
            [order_id],
        )
        header = cur.fetchone()
        if not header and include_done_fallback:
            from .models import TicketAnalysisNewPickup

            done = TicketAnalysisNewPickup.objects.filter(
                ticket_id__iexact=order_id, status=TicketAnalysisNewPickup.STATUS_WORKFLOW,
            ).order_by('-released_at', '-pk').first()
            if done:
                header = (done.ticket_id, done.title_snapshot, None, None, None, '')
        if not header:
            return {'success': True, 'mode': 'detail', 'ticket': None}
        process_id = header[2]
        cur.execute(
            f"""
            SELECT
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS operated_at,
                NULLIF(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS perform_method,
                NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS operator_name,
                NULLIF(LTRIM(RTRIM(r.MEMO)), N'') AS memo,
                NULLIF(LTRIM(RTRIM(r.ASSIGNTO)), N'') AS assign_to,
                NULLIF(LTRIM(RTRIM(r.WORKITEMNAME)), N'') AS work_item
            FROM dbo.{rec} AS r WITH (NOLOCK)
            WHERE r.PROCESSID = %s
            ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC, r.tan_row_id DESC
            """,
            [process_id],
        )
        steps_raw = cur.fetchall()
        if handoff_steps_only:
            def step_key(value):
                return re.sub(r'[^a-z0-9]', '', (value or '').lower())

            during_handoff = None
            for event in reversed(steps_raw):
                labels = [step_key(event[1]), step_key(event[5])]
                assignment = (event[4] or '').strip().lower().rstrip(';')
                if assignment == 'group:8658' or any(
                    'requestanalyze' in label or 'analyzerequest' in label for label in labels
                ):
                    during_handoff = []
                elif any('preconfirm' in label for label in labels):
                    break
                elif during_handoff is not None:
                    during_handoff.append(event)
            steps_raw = list(reversed(during_handoff or []))
        notes_raw = []
        store = existing_storage_table('TBL_DATASTORE.csv')
        if store:
            cur.execute(
                f"""
                SELECT NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), STRINGVALUE))), N'') AS note,
                       NULLIF(LTRIM(RTRIM(CREATE_DATE)), N'') AS created_at
                FROM dbo.{_qident(store)} AS s WITH (NOLOCK)
                WHERE s.PROCESSID = %s
                """,
                [process_id],
            )
            notes_raw = cur.fetchall()
    names = _workflow_names([{
        'ticket_type': _ticket_type_from_order(header[0]),
        'process_id': process_id,
    }])
    ticket = _row_payload(header, names.get(process_id, ''))
    users = []
    seen_users = set()

    def remember_user(name: str) -> None:
        cleaned = (name or '').strip()
        if not cleaned or cleaned.casefold() in seen_users:
            return
        seen_users.add(cleaned.casefold())
        users.append(cleaned)

    parsed_steps = []
    for operated_at, method, operator, memo, _assign_to, _work_item in steps_raw:
        when = _as_local(operated_at if isinstance(operated_at, datetime) else _parse_stored_dt(operated_at))
        parsed_steps.append((when, method, operator, memo))
    now = _as_local(timezone.now())
    closed_at = _as_local(_parse_stored_dt(header[4])) if ticket['status'] in ('Complete', 'Aborted') else None
    steps = []
    descriptions: list[dict[str, str]] = []
    seen_desc_keys: set[str] = set()

    def remember_description(
        text: str,
        *,
        field: str = '',
        label: str = '',
        source: str = '',
    ) -> dict[str, str] | None:
        cleaned = (text or '').strip()
        if not cleaned:
            return None
        # Keep every distinct field; only skip exact field+source duplicates.
        key = f'{(source or "").casefold()}|{(field or label or cleaned).casefold()}'
        if key in seen_desc_keys:
            return None
        seen_desc_keys.add(key)
        item = {
            'field': field or '',
            'label': label or field or 'Description',
            'text': cleaned,
            'source': source or '',
        }
        descriptions.append(item)
        return item

    # Primary source: all *DESC* columns on TBL_WF{type}_DATASOURCE via PROCESSID.
    for item in _fetch_datasource_descriptions(process_id, ticket.get('ticket_type') or ''):
        remember_description(
            item.get('text') or '',
            field=item.get('field') or '',
            label=item.get('label') or '',
            source=item.get('source') or 'datasource',
        )

    for index, (when, method, operator, memo) in enumerate(parsed_steps, start=1):
        remember_user(operator or '')
        description = (memo or '').strip()
        step_descriptions: list[dict[str, str]] = []
        if description:
            memo_item = remember_description(
                description,
                field=f'MEMO#{index}',
                label='MEMO',
                source='process_record',
            )
            if memo_item:
                step_descriptions.append(memo_item)
        newer = parsed_steps[index - 2][0] if index > 1 else (closed_at or now)
        duration = ''
        if when and newer and newer >= when:
            duration = _format_duration(int((newer - when).total_seconds()))
        steps.append({
            'seq_no': index,
            'step': method or '—',
            'description': description,
            'descriptions': step_descriptions,
            'operator': (operator or '').strip() or '—',
            'operation_time_display': when.strftime('%Y-%m-%d %H:%M:%S') if when else '—',
            'is_current': index == 1,
            'step_age_display': duration,
        })
    for person in _datastore_people(process_id):
        remember_user(person)
    notes = []
    for note, created_at in notes_raw:
        text = _description_text(note or '')
        if not text:
            continue
        notes.append((str(created_at or ''), text))
    notes.sort(key=lambda item: item[0], reverse=True)
    for note_idx, (_created, text) in enumerate(notes, start=1):
        remember_description(
            text,
            field=f'STRINGVALUE#{note_idx}',
            label='DATASTORE',
            source='datastore',
        )

    if user is not None:
        from .ticket_analysis_new_metrics import build_user_ticket_itsm_metrics

        metrics = build_user_ticket_itsm_metrics(
            order_id, user,
            all_users=all_users,
            meta={
                'title': ticket['title'],
                'process_id': process_id,
                'status': 'Completed' if ticket['status'] == 'Complete' else ticket['status'],
                'created_at': _parse_stored_dt(header[3]),
                'closed_at': _parse_stored_dt(header[4]),
            },
            steps_raw=[{'operation_time': step[0]} for step in parsed_steps],
        )
        for field in (
            'mtta_display', 'mttr_display', 'mttr_label', 'assignment_window_display',
            'pickup_response_display', 'handling_display', 'post_handoff_display',
            'picked_at_display', 'released_at_display', 'first_action_display',
            'last_action_display', 'assignment_status', 'user_action_count', 'assignments_count',
        ):
            ticket[field] = metrics.get(field)

    # Put each Description inside the matching step card (below PERFORMMETHOD).
    _attach_descriptions_to_steps(steps, descriptions)

    ticket.update({
        'steps': steps,
        'records': [
            {
                'seq_no': step['seq_no'],
                'processed_time_display': step['operation_time_display'],
                'processor': step['operator'],
                'phase': step['step'],
                'status': ticket['status'],
                'running_activity': step['description'] or '—',
            }
            for step in steps
        ],
        'step_count': len(steps),
        'record_count': len(steps),
        'users': users,
        'descriptions': descriptions,
        'detail_loaded': True,
    })
    return {'success': True, 'mode': 'detail', 'ticket': ticket}


def build_vw_tan_workflow_tickets_sql() -> str:
    table = _qident(_process_table())
    cases = []
    for code in workflow_ticket_types() or list(WORKFLOW_OPTION_COLUMN):
        cases.append(f"WHEN p.ORDERID LIKE N'MCI-{code}-%' THEN N'{code}'")
    type_sql = 'CASE ' + ' '.join(cases) + " ELSE N'' END" if cases else "N''"
    return f"""
SELECT
    p.ORDERID AS [Ticket ID],
    NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS [Title],
    {type_sql} AS [Ticket Type],
    DATEDIFF_BIG(
        SECOND,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')),
        COALESCE(
            CASE
                WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                    THEN TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N''))
                ELSE NULL
            END,
            SYSDATETIME()
        )
    ) AS [LifeSpan],
    {_status_sql()} AS [Status],
    p.CREATETIME AS [Create Time],
    p.PROCESSID AS [Process ID]
FROM dbo.{table} AS p WITH (NOLOCK)
WHERE p.ORDERID LIKE N'MCI-%'
""".strip()


def _ensure_index(table: str, index_name: str, column: str) -> None:
    if not table.replace('_', '').isalnum():
        return
    if not index_name.replace('_', '').isalnum() or not column.replace('_', '').isalnum():
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF COL_LENGTH(N'dbo.{table}', N'{column}') BETWEEN 1 AND 900
               AND NOT EXISTS (
                    SELECT 1
                    FROM sys.indexes AS i
                    INNER JOIN sys.tables AS t ON t.object_id = i.object_id
                    WHERE t.name = N'{table}'
                      AND i.name = N'{index_name}'
               )
                CREATE NONCLUSTERED INDEX [{index_name}]
                    ON dbo.[{table}] ([{column}])
            """
        )


def _ensure_workflow_indexes() -> None:
    process = _process_table()
    record = _record_table()
    store = existing_storage_table('TBL_DATASTORE.csv') or ''
    _ensure_index(process, 'IX_tan_process_createtime', 'CREATETIME')
    _ensure_index(process, 'IX_tan_process_orderid', 'ORDERID')
    _ensure_index(record, 'IX_tan_record_process', 'PROCESSID')
    if store:
        _ensure_index(store, 'IX_tan_datastore_process', 'PROCESSID')
    # Covering index for the Workflow list page (ORDERID LIKE 'MCI-%' + date sort).
    if process and re.fullmatch(r'[A-Za-z0-9_]+', process):
        with connection.cursor() as cur:
            cur.execute(
                f"""
                IF COL_LENGTH(N'dbo.{process}', N'CREATETIME') IS NOT NULL
                   AND NOT EXISTS (
                        SELECT 1 FROM sys.indexes
                        WHERE object_id = OBJECT_ID(N'dbo.{process}')
                          AND name = N'IX_tan_process_order_create_cover'
                   )
                BEGIN
                    BEGIN TRY
                        CREATE NONCLUSTERED INDEX IX_tan_process_order_create_cover
                            ON dbo.[{process}] ([ORDERID], [CREATETIME] DESC)
                            INCLUDE ([PROCESSID], [TITLE], [ENDTIME], [PROCESSSTATUS])
                            WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                    END TRY
                    BEGIN CATCH
                    END CATCH
                END
                """
            )


def deploy_vw_tan_workflow_tickets() -> str:
    if connection.vendor != 'microsoft':
        return ''
    _ensure_workflow_indexes()
    sql = build_vw_tan_workflow_tickets_sql()
    with connection.cursor() as cur:
        cur.execute(f'CREATE OR ALTER VIEW dbo.{VIEW_NAME}\nAS\n{sql}')
    logger.info('Deployed %s', VIEW_NAME)
    return VIEW_NAME
