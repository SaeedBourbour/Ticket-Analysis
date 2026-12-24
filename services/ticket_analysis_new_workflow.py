"""Workflow Tickets — SDM WorkFlow steps and ticket/step age."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from django.conf import settings
from django.utils import timezone

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_sdm import SDM_ALL_STATUSES, search_ticket_family_tickets
from .ticket_analysis_new_source import (
    discover_workspace_rpt_tables,
    get_ta_new_source_info,
    get_workspace_table_columns,
)
from .ticket_analysis_sdm_import import SDM_TICKET_TYPES, _cell, _col_expr, _resolve_column_name

logger = logging.getLogger(__name__)

CREATED_AT_CANDIDATES = (
    'Created',
    'CreateTime',
    'Create Time',
    'Submit Time',
    'Start Time',
    'CreatedTime',
    'Creation Time',
)
CLOSED_AT_CANDIDATES = (
    'LastModified',
    'Close Time',
    'Completed Time',
    'End Time',
    'Finish Time',
    'Closed',
    'Closed Time',
)
STATUS_PRIORITY = {'Completed': 3, 'Aborted': 2, 'Running': 1}

# Running ticket age thresholds (seconds) — SLA hooks later.
AGE_GREEN_MAX_SECONDS = 86400       # 1 day
AGE_YELLOW_MAX_SECONDS = 259200     # 3 days

WORKFLOW_LIST_MAX_TOTAL = 10_000
WORKFLOW_CATALOG_LIMIT_PER_TABLE = 2000
WORKFLOW_SQL_IN_CHUNK = 80


def _normalize_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if settings.USE_TZ:
        if timezone.is_naive(dt):
            return timezone.make_aware(dt, timezone.get_current_timezone())
        return timezone.localtime(dt)
    if timezone.is_aware(dt):
        return timezone.make_naive(dt, timezone.get_current_timezone())
    return dt


def _parse_sdm_datetime(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return _normalize_dt(raw)
    text = _cell(raw)
    if not text:
        return None
    normalized = text.replace('T', ' ').strip()
    dt = None
    for fmt, size in (
        ('%Y-%m-%d %H:%M:%S.%f', 26),
        ('%Y-%m-%d %H:%M:%S', 19),
        ('%Y-%m-%d', 10),
        ('%d/%m/%Y %H:%M:%S', 19),
        ('%d/%m/%Y', 10),
    ):
        try:
            dt = datetime.strptime(normalized[:size], fmt)
            break
        except ValueError:
            continue
    if dt is None:
        try:
            dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        except ValueError:
            return None
    return _normalize_dt(dt)


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f'{days}d {hours}h'
    if hours:
        return f'{hours}h {minutes}m'
    if minutes:
        return f'{minutes}m'
    return f'{secs}s'


def _dt_to_iso(dt: datetime | None) -> str:
    if not dt:
        return ''
    normalized = _normalize_dt(dt)
    return normalized.isoformat() if normalized else ''


def _dt_to_display(dt: datetime | None) -> str:
    if not dt:
        return '—'
    normalized = _normalize_dt(dt)
    return normalized.strftime('%Y-%m-%d %H:%M') if normalized else '—'


def _resolve_first_col(cols: set[str], candidates: tuple[str, ...]) -> str | None:
    for name in candidates:
        resolved = _resolve_column_name(cols, name)
        if resolved:
            return resolved
    return None


def _col_expr_max(columns: set[str], name: str, alias: str | None = None) -> str:
    """NVARCHAR(MAX) cast for long workflow text (Description, Steps, etc.)."""
    out = alias or name
    resolved = _resolve_column_name(columns, name)
    if resolved:
        return f'CAST([{resolved}] AS NVARCHAR(MAX)) AS [{out}]'
    return f'CAST(NULL AS NVARCHAR(MAX)) AS [{out}]'


def _normalize_workflow_step_text(step: str, description: str) -> tuple[str, str]:
    step_text = (step or '').strip()
    desc_text = (description or '').strip()
    for junk in ('—', '-', 'NULL', 'null'):
        if step_text == junk:
            step_text = ''
        if desc_text == junk:
            desc_text = ''

    if not step_text and not desc_text:
        return '', ''

    if not step_text:
        first_line = desc_text.split('\n', 1)[0].strip()
        step_text = first_line if first_line else desc_text[:120]

    if not desc_text:
        desc_text = step_text

    return step_text, desc_text


def _seq_sort_key(raw: Any) -> tuple[int, str]:
    text = _cell(raw)
    if not text:
        return (999999, '')
    try:
        return (int(float(text)), text)
    except (TypeError, ValueError):
        return (999999, text)


def _workflow_table_name(basic_table: str) -> str:
    return basic_table.replace('_BasicInfo', '_WorkFlow')


def _basic_refs_all_statuses(db_alias: str) -> list:
    type_set = set(SDM_TICKET_TYPES)
    status_set = set(SDM_ALL_STATUSES)
    return [
        ref for ref in discover_workspace_rpt_tables(db_alias)
        if ref.kind == 'BasicInfo'
        and ref.status in status_set
        and ref.ticket_type in type_set
    ]


def _merge_ticket_meta(existing: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    if not existing:
        return new
    ep = STATUS_PRIORITY.get(existing.get('status') or '', 0)
    np = STATUS_PRIORITY.get(new.get('status') or '', 0)
    if np > ep:
        return new
    if np == ep:
        ex_lm = existing.get('last_modified_dt')
        nw_lm = new.get('last_modified_dt')
        if nw_lm and (not ex_lm or nw_lm > ex_lm):
            return new
    return existing


def _running_age_level(seconds: int) -> str:
    if seconds <= AGE_GREEN_MAX_SECONDS:
        return 'green'
    if seconds <= AGE_YELLOW_MAX_SECONDS:
        return 'yellow'
    return 'red'


def _chunked(items: list[str], size: int = WORKFLOW_SQL_IN_CHUNK) -> list[list[str]]:
    if not items:
        return []
    return [items[i:i + size] for i in range(0, len(items), size)]


def _fetch_ticket_meta_map(
    db_alias: str,
    ticket_ids: set[str],
) -> dict[str, dict[str, Any]]:
    if not ticket_ids:
        return {}
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    out: dict[str, dict[str, Any]] = {}
    remaining = set(ticket_ids)

    for ref in _basic_refs_all_statuses(db_alias):
        if not remaining:
            break
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _resolve_column_name(cols, 'TicketID')
        if not ticket_col:
            continue
        created_col = _resolve_first_col(cols, CREATED_AT_CANDIDATES)
        closed_col = _resolve_first_col(cols, CLOSED_AT_CANDIDATES)
        last_mod_col = _resolve_column_name(cols, 'LastModified')
        status_col = _resolve_column_name(cols, 'Status')
        title_col = _resolve_column_name(cols, 'Title')
        process_col = _resolve_column_name(cols, 'ProcessID')

        created_expr = f'[{created_col}]' if created_col else 'NULL'
        closed_expr = f'[{closed_col}]' if closed_col else 'NULL'
        last_mod_expr = f'[{last_mod_col}]' if last_mod_col else 'NULL'
        status_expr = f'[{status_col}]' if status_col else f"N'{ref.status}'"
        title_expr = f'[{title_col}]' if title_col else 'NULL'
        process_expr = f'[{process_col}]' if process_col else 'NULL'

        sql_base = (
            f'SELECT LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) AS ticket_id, '
            f'{created_expr} AS created_at, {closed_expr} AS closed_at, '
            f'{last_mod_expr} AS last_modified, {status_expr} AS ticket_status, '
            f'{title_expr} AS title, {process_expr} AS process_id '
            f'FROM {ref.qualified} '
            f'WHERE LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) IN ({{placeholders}})'
        )
        with conn.cursor() as cursor:
            try:
                for chunk in _chunked(sorted(remaining)):
                    placeholders = ','.join(['%s'] * len(chunk))
                    sql = sql_base.format(placeholders=placeholders)
                    cursor.execute(sql, chunk)
                    for row in cursor.fetchall():
                        tid = _cell(row[0])
                        if not tid:
                            continue
                        created_at = _parse_sdm_datetime(row[1])
                        closed_at = _parse_sdm_datetime(row[2])
                        last_modified_dt = _parse_sdm_datetime(row[3])
                        status_raw = _cell(row[4]) or ref.status
                        status = status_raw if status_raw in STATUS_PRIORITY else ref.status
                        if status == 'Running':
                            closed_at = None
                        elif not closed_at:
                            closed_at = last_modified_dt

                        meta = {
                            'ticket_id': tid,
                            'created_at': created_at,
                            'closed_at': closed_at,
                            'last_modified_dt': last_modified_dt,
                            'status': status,
                            'title': _cell(row[5]) or '',
                            'process_id': _cell(row[6]) or '',
                            'source_table': ref.table_name,
                            'ticket_type': ref.ticket_type,
                        }
                        out[tid] = _merge_ticket_meta(out.get(tid), meta)
                        if tid in remaining and out[tid] is meta:
                            remaining.discard(tid)
            except Exception as exc:
                logger.warning('TA New ticket meta lookup failed for %s: %s', ref.table_name, exc)
    return out


def _is_transition_step_label(label: str) -> bool:
    text = (label or '').strip().lower().replace('\xa0', ' ')
    if not text:
        return True
    return text.startswith('to ') or text.startswith('reject')


def _clean_status_label(raw: Any) -> str:
    text = _cell(raw).replace('\xa0', ' ').strip()
    return text or '—'


def _parse_assignee_refs(raw: Any) -> list[tuple[str, str]]:
    text = _cell(raw)
    if not text:
        return []
    out: list[tuple[str, str]] = []
    for part in text.replace(',', ';').split(';'):
        token = part.strip()
        if not token or ':' not in token:
            continue
        kind, _, value = token.partition(':')
        kind = kind.strip().lower()
        value = value.strip()
        if kind in {'user', 'group'} and value:
            out.append((kind, value))
    return out


def _resolve_assignee_labels(conn, assign_raw_values: list[str]) -> dict[str, str]:
    """Map ASSIGNTO tokens like user:123 / group:8656 to display names."""
    user_ids: set[str] = set()
    group_ids: set[str] = set()
    for raw in assign_raw_values:
        for kind, value in _parse_assignee_refs(raw):
            if kind == 'user':
                user_ids.add(value)
            else:
                group_ids.add(value)

    user_map: dict[str, str] = {}
    group_map: dict[str, str] = {}
    with conn.cursor() as cursor:
        if user_ids:
            ordered = sorted(user_ids)
            for table, id_col, name_col in (
                ('VW_TBL_UM_USER_LOOKUP', 'USER_ID', 'FULLNAME'),
                ('TBL_UM_USER', 'USER_ID', 'FULLNAME'),
            ):
                missing = [uid for uid in ordered if uid not in user_map]
                if not missing:
                    break
                placeholders = ', '.join(['%s'] * len(missing))
                try:
                    cursor.execute(
                        f'SELECT CAST([{id_col}] AS NVARCHAR(50)), [{name_col}] '
                        f'FROM [dbo].[{table}] WITH (NOLOCK) '
                        f'WHERE CAST([{id_col}] AS NVARCHAR(50)) IN ({placeholders})',
                        missing,
                    )
                    for uid, name in cursor.fetchall():
                        if uid and name:
                            user_map[str(uid)] = _cell(name)
                except Exception as exc:
                    logger.warning('Assign To user lookup failed on %s: %s', table, exc)
        if group_ids:
            ordered = sorted(group_ids)
            placeholders = ', '.join(['%s'] * len(ordered))
            try:
                cursor.execute(
                    f'SELECT CAST([GROUP_ID] AS NVARCHAR(50)), [GROUP_NAME] '
                    f'FROM [dbo].[TBL_UM_GROUP] WITH (NOLOCK) '
                    f'WHERE CAST([GROUP_ID] AS NVARCHAR(50)) IN ({placeholders})',
                    ordered,
                )
                for gid, name in cursor.fetchall():
                    if gid and name and str(gid) not in group_map:
                        group_map[str(gid)] = _cell(name)
            except Exception as exc:
                logger.warning('Assign To group lookup failed: %s', exc)

    resolved: dict[str, str] = {}
    for raw in assign_raw_values:
        labels: list[str] = []
        for kind, value in _parse_assignee_refs(raw):
            if kind == 'user':
                labels.append(user_map.get(value) or f'User {value}')
            else:
                labels.append(group_map.get(value) or f'Group {value}')
        if labels:
            resolved[raw] = ', '.join(dict.fromkeys(labels))
        elif _cell(raw):
            resolved[raw] = _cell(raw)
    return resolved


def _build_workitem_name_map(
    steps_raw: list[dict[str, Any]],
    process_rows: list[dict[str, Any]],
) -> dict[str, str]:
    """Best-effort WORKITEMNAME/NEXTSTEP id → phase label using RPT Steps + transitions."""
    by_key: dict[tuple[str, str], list[str]] = {}
    for step in steps_raw:
        label = _cell(step.get('step'))
        if not label or _is_transition_step_label(label):
            continue
        op = _cell(step.get('operator')).casefold()
        ts = _dt_to_display(_normalize_dt(step.get('operation_time')))
        by_key.setdefault((op, ts), []).append(label)

    mapping: dict[str, str] = {}
    for row in process_rows:
        wid = _cell(row.get('workitem_id'))
        if wid and wid not in mapping:
            op = _cell(row.get('processor')).casefold()
            ts = _dt_to_display(_normalize_dt(row.get('processed_at')))
            labels = by_key.get((op, ts)) or []
            if labels:
                mapping[wid] = labels[0]

    # Infer next-step names from "to …" transition labels (oldest → newest).
    chronological = sorted(
        process_rows,
        key=lambda r: (_normalize_dt(r.get('processed_at')) or datetime.min, _cell(r.get('workitem_id'))),
    )
    for row in chronological:
        nxt = _cell(row.get('next_step_id'))
        if not nxt or nxt in mapping:
            continue
        for candidate in (row.get('status'), row.get('running_activity')):
            text = _clean_status_label(candidate)
            if text == '—' or not _is_transition_step_label(text):
                continue
            cleaned = text
            for prefix in ('to ', 'To ', 'TO '):
                if cleaned.lower().startswith(prefix.lower()):
                    cleaned = cleaned[len(prefix):].strip()
                    break
            if cleaned:
                mapping[nxt] = cleaned
                break
    return mapping


def _fetch_process_records(
    db_alias: str,
    ticket_id: str,
    process_id: str = '',
    steps_raw: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    SDM Records rows from NF_SYS_PROCESS_RECORD (joined via NF_SYS_PROCESS.ORDERID).
    Columns mirror SDM UI: Processed Time, Processor, Phase, Status, Next Phase, Assign To, Running Activity.
    """
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return []
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    pid0 = ''
    if process_id:
        pid0 = str(process_id).split(';')[0].strip()

    sql = """
        SELECT
            r.OPERATETIME,
            r.OPERATORNAME,
            CAST(r.WORKITEMNAME AS NVARCHAR(100)),
            REPLACE(CAST(ISNULL(r.BUSINESSSTATUS, N'') AS NVARCHAR(300)), NCHAR(160), N' '),
            CAST(r.NEXTSTEP AS NVARCHAR(100)),
            CAST(r.ASSIGNTO AS NVARCHAR(300)),
            CAST(ISNULL(r.PERFORMMETHOD, N'') AS NVARCHAR(300))
        FROM [dbo].[NF_SYS_PROCESS_RECORD] r WITH (NOLOCK)
        INNER JOIN [dbo].[NF_SYS_PROCESS] p WITH (NOLOCK) ON p.PROCESSID = r.PROCESSID
        WHERE p.ORDERID = %s
    """
    params: list[str] = [tid]
    if pid0:
        sql += ' OR r.PROCESSID = %s'
        params.append(pid0)
    sql += ' ORDER BY r.OPERATETIME DESC'

    raw_rows: list[dict[str, Any]] = []
    with conn.cursor() as cursor:
        try:
            cursor.execute(sql, params)
            for row in cursor.fetchall():
                assign_raw = _cell(row[5])
                raw_rows.append({
                    'processed_at': _parse_sdm_datetime(row[0]),
                    'processor': _cell(row[1]) or '—',
                    'workitem_id': _cell(row[2]),
                    'status': _clean_status_label(row[3]),
                    'next_step_id': _cell(row[4]),
                    'assign_to_raw': assign_raw,
                    'running_activity': _clean_status_label(row[6]),
                })
        except Exception as exc:
            logger.warning('TA New process records fetch failed for %s: %s', tid, exc)
            return []

    if not raw_rows:
        return []

    assign_map = _resolve_assignee_labels(
        conn, [r['assign_to_raw'] for r in raw_rows if r.get('assign_to_raw')],
    )
    workitem_map = _build_workitem_name_map(steps_raw or [], raw_rows)

    records: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_rows, start=1):
        phase = workitem_map.get(row['workitem_id'] or '') or '—'
        next_phase = workitem_map.get(row['next_step_id'] or '') or '—'
        # If phase still unknown, fall back to non-transition RPT step near this time.
        if phase == '—' and steps_raw:
            ts = row['processed_at']
            op = (row['processor'] or '').casefold()
            for step in steps_raw:
                if _cell(step.get('operator')).casefold() != op:
                    continue
                if _normalize_dt(step.get('operation_time')) != _normalize_dt(ts):
                    continue
                label = _cell(step.get('step'))
                if label and not _is_transition_step_label(label):
                    phase = label
                    break
        if next_phase == '—' and row.get('status') and not _is_transition_step_label(row['status']):
            next_phase = row['status']
        assign_display = assign_map.get(row.get('assign_to_raw') or '') or (row.get('assign_to_raw') or '—')
        if assign_display in {'—', '-', ''}:
            assign_display = '—'
        records.append({
            'seq_no': idx,
            'processed_time_iso': _dt_to_iso(row['processed_at']),
            'processed_time_display': _dt_to_display(row['processed_at']),
            'processor': row['processor'] or '—',
            'phase': phase,
            'status': row['status'] if row['status'] != '—' else (row['running_activity'] or '—'),
            'next_phase': next_phase,
            'assign_to': assign_display,
            'running_activity': row['running_activity'] or '—',
        })
    return records


def _records_from_workflow_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fallback Records rows when NF_SYS_PROCESS_RECORD is unavailable."""
    records: list[dict[str, Any]] = []
    n = len(steps)
    for idx in range(n - 1, -1, -1):
        step = steps[idx]
        label = _cell(step.get('step')) or '—'
        next_phase = '—'
        if idx + 1 < n:
            nxt = _cell(steps[idx + 1].get('step'))
            if nxt and not _is_transition_step_label(nxt):
                next_phase = nxt
            elif nxt:
                next_phase = nxt
        status = label if _is_transition_step_label(label) else '—'
        phase = label if not _is_transition_step_label(label) else '—'
        if phase == '—' and idx > 0:
            prev = _cell(steps[idx - 1].get('step'))
            if prev and not _is_transition_step_label(prev):
                phase = prev
        records.append({
            'seq_no': n - idx,
            'processed_time_iso': step.get('operation_time_iso') or '',
            'processed_time_display': step.get('operation_time_display') or '—',
            'processor': step.get('operator') or '—',
            'phase': phase,
            'status': status if status != '—' else (step.get('description') or '—'),
            'next_phase': next_phase,
            'assign_to': '—',
            'running_activity': status if status != '—' else '—',
        })
    return records


def _fetch_workflow_rows(
    db_alias: str,
    ticket_ids: set[str],
    meta_map: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    if not ticket_ids:
        return {}
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    grouped: dict[str, list[dict[str, Any]]] = {tid: [] for tid in ticket_ids}

    by_source: dict[str, set[str]] = {}
    fallback_ids: set[str] = set()
    for tid in ticket_ids:
        src = (meta_map.get(tid) or {}).get('source_table') or ''
        if src:
            by_source.setdefault(src, set()).add(tid)
        else:
            fallback_ids.add(tid)

    def _load_from_wf_table(source_basic_table: str, ids: set[str]) -> None:
        if not ids:
            return
        wf_table = _workflow_table_name(source_basic_table)
        cols = get_workspace_table_columns(db_alias, wf_table)
        ticket_col = _resolve_column_name(cols, 'TicketID')
        if not ticket_col:
            return
        select_parts = [
            _col_expr(cols, 'TicketID', 'ticket_id'),
            _col_expr_max(cols, 'Steps', 'step'),
            _col_expr_max(cols, 'Description', 'description'),
            _col_expr_max(cols, 'Operator Name', 'operator'),
            _col_expr(cols, 'Operation Time', 'operation_time'),
        ]
        seq_col = _resolve_column_name(cols, '#')
        op_time_col = _resolve_column_name(cols, 'Operation Time')
        if seq_col:
            select_parts.append(f'[{seq_col}] AS seq_no')
        else:
            select_parts.append('CAST(NULL AS NVARCHAR(50)) AS seq_no')

        order_parts: list[str] = []
        if seq_col:
            order_parts.append(f'Try_CAST([{seq_col}] AS INT)')
        if op_time_col:
            order_parts.append(f'[{op_time_col}]')
        order_sql = f' ORDER BY {", ".join(order_parts)}' if order_parts else ''

        sql_base = (
            f'SELECT {", ".join(select_parts)} '
            f'FROM [dbo].[{wf_table}] '
            f'WHERE LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) IN ({{placeholders}})'
            f'{order_sql}'
        )
        with conn.cursor() as cursor:
            try:
                for chunk in _chunked(sorted(ids)):
                    placeholders = ','.join(['%s'] * len(chunk))
                    sql = sql_base.format(placeholders=placeholders)
                    cursor.execute(sql, chunk)
                    col_names = [d[0] for d in cursor.description]
                    for raw_tuple in cursor.fetchall():
                        raw = dict(zip(col_names, raw_tuple))
                        tid = _cell(raw.get('ticket_id'))
                        if not tid or tid not in grouped:
                            continue
                        step_raw = _cell(raw.get('step'))
                        desc_raw = _cell(raw.get('description'))
                        step_text, desc_text = _normalize_workflow_step_text(step_raw, desc_raw)
                        if not step_text and not desc_text:
                            continue
                        grouped[tid].append({
                            'seq_no': _cell(raw.get('seq_no')),
                            'step': step_text or '—',
                            'description': desc_text or '—',
                            'operator': _cell(raw.get('operator')) or '—',
                            'operation_time': _parse_sdm_datetime(raw.get('operation_time')),
                        })
            except Exception as exc:
                logger.warning('TA New workflow fetch failed for %s: %s', wf_table, exc)

    for source_table, ids in by_source.items():
        _load_from_wf_table(source_table, ids)

    if fallback_ids:
        for ref in _basic_refs_all_statuses(db_alias):
            if not fallback_ids:
                break
            still = fallback_ids - {t for t in fallback_ids if grouped.get(t)}
            if not still:
                break
            if ref.table_name.endswith('_BasicInfo'):
                _load_from_wf_table(ref.table_name, still)

    sort_fallback = _normalize_dt(datetime.min) or timezone.now()
    for tid, rows in grouped.items():
        rows.sort(key=lambda r: (
            r.get('operation_time') or sort_fallback,
            _seq_sort_key(r.get('seq_no')),
        ))
    return grouped


def _compute_step_ages(
    steps: list[dict[str, Any]],
    *,
    end_anchor: datetime,
    is_running: bool,
    created_at: datetime | None = None,
) -> list[dict[str, Any]]:
    from .ticket_analysis_new_metrics import format_smart_age

    out: list[dict[str, Any]] = []
    end_anchor = _normalize_dt(end_anchor) or timezone.now()
    created_at = _normalize_dt(created_at)
    for idx, row in enumerate(steps):
        start = _normalize_dt(row.get('operation_time'))
        end = end_anchor
        if idx + 1 < len(steps):
            nxt = _normalize_dt(steps[idx + 1].get('operation_time'))
            if nxt:
                end = nxt
        age_seconds = 0
        if start:
            age_seconds = max(0, int((end - start).total_seconds()))
        is_current = is_running and idx == len(steps) - 1
        step_level = _running_age_level(age_seconds) if is_current else 'neutral'

        mtta_to_step_seconds = None
        cumulative_seconds = None
        if created_at and start:
            mtta_to_step_seconds = max(0, int((start - created_at).total_seconds()))
        if created_at:
            cumulative_seconds = max(0, int((end - created_at).total_seconds()))

        out.append({
            'seq_no': row.get('seq_no'),
            'step': row.get('step'),
            'description': row.get('description'),
            'operator': row.get('operator'),
            'operation_time_iso': _dt_to_iso(start),
            'operation_time_display': _dt_to_display(start),
            'step_age_seconds': age_seconds,
            'step_age_display': _format_duration(age_seconds),
            'mtta_to_step_seconds': mtta_to_step_seconds,
            'mtta_to_step_display': format_smart_age(mtta_to_step_seconds),
            'cumulative_seconds': cumulative_seconds,
            'cumulative_display': format_smart_age(cumulative_seconds),
            'is_current': is_current,
            'age_level': step_level,
        })
    return out


def _resolve_closed_at(meta: dict[str, Any], steps_raw: list[dict[str, Any]]) -> datetime | None:
    closed_at = _normalize_dt(meta.get('closed_at'))
    if closed_at:
        return closed_at
    if steps_raw:
        last = _normalize_dt(steps_raw[-1].get('operation_time'))
        if last:
            return last
    return _normalize_dt(meta.get('last_modified_dt'))


def fetch_workflow_tickets(
    *,
    pickup_ticket_id: str = '',
    search: str = '',
) -> dict[str, Any]:
    """Family tickets with ticket age, workflow steps, and per-step age."""
    family = search_ticket_family_tickets(search=search, pickup_ticket_id=pickup_ticket_id)
    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    pickup = normalize_ticket_id(pickup_ticket_id)
    now = _normalize_dt(timezone.now()) or timezone.now()

    rows = family.get('rows') or []
    ticket_ids = {normalize_ticket_id(r.get('ticket_id') or '') for r in rows}
    ticket_ids.discard('')

    meta_map = _fetch_ticket_meta_map(db_alias, ticket_ids)
    workflow_map = _fetch_workflow_rows(db_alias, ticket_ids, meta_map)

    tickets: list[dict[str, Any]] = []
    for row in rows:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if not tid:
            continue
        meta = meta_map.get(tid) or {}
        status = meta.get('status') or row.get('status_bucket') or 'Running'
        is_running = status == 'Running'
        steps_raw = workflow_map.get(tid) or []

        created_at = _normalize_dt(meta.get('created_at'))
        if not created_at and steps_raw:
            created_at = _normalize_dt(steps_raw[0].get('operation_time'))

        closed_at = None
        end_anchor = now
        age_mode = 'live'
        if is_running:
            end_anchor = now
        else:
            closed_at = _resolve_closed_at(meta, steps_raw)
            end_anchor = closed_at or now
            age_mode = 'closed'

        steps = _compute_step_ages(
            steps_raw,
            end_anchor=end_anchor,
            is_running=is_running,
            created_at=created_at,
        )

        ticket_age_seconds = 0
        if created_at:
            ticket_age_seconds = int((end_anchor - created_at).total_seconds())

        age_level = _running_age_level(ticket_age_seconds) if is_running else 'neutral'

        tickets.append({
            'ticket_id': tid,
            'title': meta.get('title') or row.get('title') or '—',
            'process_id': meta.get('process_id') or row.get('process_id') or '',
            'status': status,
            'created_at_iso': _dt_to_iso(created_at),
            'created_at_display': _dt_to_display(created_at),
            'closed_at_iso': _dt_to_iso(closed_at),
            'closed_at_display': _dt_to_display(closed_at),
            'ticket_age_seconds': ticket_age_seconds,
            'ticket_age_display': _format_duration(ticket_age_seconds),
            'age_mode': age_mode,
            'age_level': age_level,
            'sla_breached': age_level == 'red' and is_running,
            'is_pickup': tid == pickup,
            'steps': steps,
            'step_count': len(steps),
        })

    tickets.sort(key=lambda t: (0 if t.get('is_pickup') else 1, t.get('ticket_id') or ''))

    return {
        'tickets': tickets,
        'total': len(tickets),
        'pickup_ticket_id': pickup,
        'family_title': family.get('family_title') or '',
        'search': family.get('search') or '',
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'server_now_iso': now.isoformat(),
        'age_thresholds': {
            'green_hours': AGE_GREEN_MAX_SECONDS // 3600,
            'yellow_hours': AGE_YELLOW_MAX_SECONDS // 3600,
        },
        'errors': family.get('errors') or [],
    }


def _list_age_from_row(row: dict[str, Any], now: datetime) -> tuple[str, str, str, int]:
    from .ticket_analysis_new_metrics import format_smart_age

    status = row.get('status_bucket') or 'Running'
    is_running = status == 'Running'
    lm = _parse_sdm_datetime(row.get('last_modified'))
    if not lm:
        return '—', 'live' if is_running else 'closed', 'neutral', 0
    seconds = max(0, int((now - lm).total_seconds()))
    age_level = _running_age_level(seconds) if is_running else 'neutral'
    return format_smart_age(seconds), 'live' if is_running else 'closed', age_level, seconds


def _workflow_list_item(
    row: dict[str, Any],
    *,
    record_map: dict[str, int],
    pickup: str,
    now: datetime,
) -> dict[str, Any]:
    tid = normalize_ticket_id(row.get('ticket_id') or '')
    status = row.get('status_bucket') or 'Running'
    age_display, age_mode, age_level, age_seconds = _list_age_from_row(row, now)
    item = {
        'ticket_id': tid,
        'record_id': record_map.get(tid) or row.get('record_id'),
        'title': row.get('title') or '—',
        'project_name': row.get('project_name') or '—',
        'process_id': row.get('process_id') or '',
        'ticket_type': row.get('ticket_type') or '',
        'request_type': row.get('request_type') or '—',
        'status': status,
        'last_modified': row.get('last_modified') or '',
        'created_at_iso': '',
        'created_at_display': '—',
        'closed_at_iso': '',
        'closed_at_display': '—',
        'ticket_age_seconds': age_seconds,
        'ticket_age_display': age_display,
        'age_mode': age_mode,
        'age_level': age_level,
        'sla_breached': age_level == 'red' and status == 'Running',
        'is_pickup': tid == pickup,
        'steps': [],
        'step_count': None,
        'detail_loaded': False,
        'mtta_display': '—',
        'mttr_display': '—',
        'mttr_label': 'MTTR',
        'assignment_window_display': '—',
        'handling_display': '—',
    }
    if row.get('sftp_full'):
        item['sftp_full'] = row['sftp_full']
    return item


def _build_workflow_ticket_detail(
    user,
    tid: str,
    *,
    catalog_row: dict[str, Any] | None,
    pickup: str,
    db_alias: str,
    now: datetime,
) -> dict[str, Any]:
    from .models import TicketAnalysisNewSdmSnapshot
    from .ticket_analysis_lookup import lookup_ta_record_ids_map
    from .ticket_analysis_new_metrics import build_user_ticket_itsm_metrics, _resolve_ticket_created_at
    from .ticket_analysis_new_pickup import get_user_portfolio_pickups

    catalog_row = catalog_row or {}
    snap = TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id=tid).first()
    pickup_map = get_user_portfolio_pickups(user)
    record_map = lookup_ta_record_ids_map([tid])

    meta_map = _fetch_ticket_meta_map(db_alias, {tid})
    meta = meta_map.get(tid) or {}
    if not meta and catalog_row:
        meta = {
            'title': catalog_row.get('title') or '',
            'process_id': catalog_row.get('process_id') or '',
            'status': catalog_row.get('status_bucket') or 'Running',
            'source_table': catalog_row.get('source_table') or '',
        }
    if not meta and snap:
        meta = {
            'title': snap.title,
            'process_id': snap.process_id,
            'status': snap.status_bucket or 'Running',
            'source_table': snap.source_table,
        }

    status = meta.get('status') or catalog_row.get('status_bucket') or (snap.status_bucket if snap else 'Running') or 'Running'
    is_running = status == 'Running'
    steps_raw = (_fetch_workflow_rows(db_alias, {tid}, meta_map) or {}).get(tid) or []

    created_at = _normalize_dt(meta.get('created_at'))
    if not created_at:
        created_at = _resolve_ticket_created_at(db_alias, tid, meta, steps_raw, snap)

    closed_at = None
    end_anchor = now
    age_mode = 'live'
    if is_running:
        end_anchor = now
    else:
        closed_at = _resolve_closed_at(meta, steps_raw)
        end_anchor = closed_at or now
        age_mode = 'closed'

    steps = _compute_step_ages(
        steps_raw,
        end_anchor=end_anchor,
        is_running=is_running,
        created_at=created_at,
    )

    itsm = build_user_ticket_itsm_metrics(
        tid,
        user,
        pickup=pickup_map.get(tid),
        meta=meta,
        steps_raw=steps_raw,
        snap=snap,
        db_alias=db_alias,
        now=now,
    )

    ticket_age_seconds = itsm.get('ticket_age_seconds') or 0
    age_level = _running_age_level(ticket_age_seconds) if is_running else 'neutral'

    process_id = (
        itsm.get('process_id')
        or meta.get('process_id')
        or (snap.process_id if snap else '')
        or ''
    )
    records = _fetch_process_records(
        db_alias,
        tid,
        process_id=process_id,
        steps_raw=steps_raw,
    )
    if not records:
        records = _records_from_workflow_steps(steps)

    from .ticket_analysis_new_full_sftp import full_sftp_bundle_for_ticket

    ticket = {
        'ticket_id': tid,
        'record_id': record_map.get(tid) or catalog_row.get('record_id'),
        'title': itsm.get('title') or meta.get('title') or (snap.title if snap else '') or '—',
        'project_name': (
            catalog_row.get('project_name')
            or (snap.project_name if snap else '')
            or '—'
        ),
        'process_id': process_id,
        'ticket_type': catalog_row.get('ticket_type') or meta.get('ticket_type') or (snap.ticket_type if snap else '') or '',
        'request_type': catalog_row.get('request_type') or '—',
        'status': status,
        'created_at_iso': _dt_to_iso(created_at),
        'created_at_display': _dt_to_display(created_at),
        'closed_at_iso': _dt_to_iso(closed_at),
        'closed_at_display': _dt_to_display(closed_at),
        'ticket_age_seconds': ticket_age_seconds,
        'ticket_age_display': itsm.get('ticket_age_display') or _format_duration(ticket_age_seconds),
        'age_mode': age_mode,
        'age_level': age_level,
        'sla_breached': age_level == 'red' and is_running,
        'is_pickup': tid == pickup,
        'steps': steps,
        'step_count': len(steps),
        'records': records,
        'record_count': len(records),
        'detail_loaded': True,
        'mtta_display': itsm.get('mtta_display') or '—',
        'mttr_display': itsm.get('mttr_display') or '—',
        'mttr_label': itsm.get('mttr_label') or 'MTTR',
        'assignment_window_display': itsm.get('assignment_window_display') or '—',
        'handling_display': itsm.get('handling_display') or '—',
        'pickup_response_display': itsm.get('pickup_response_display') or '—',
        'post_handoff_display': itsm.get('post_handoff_display') or '—',
        'picked_at_display': itsm.get('picked_at_display') or '—',
        'released_at_display': itsm.get('released_at_display') or '—',
        'first_action_display': itsm.get('first_action_display') or '—',
        'last_action_display': itsm.get('last_action_display') or '—',
        'assignment_status': itsm.get('assignment_status') or '—',
        'user_action_count': itsm.get('user_action_count') or 0,
        'assignments_count': itsm.get('assignments_count') or 0,
        'itsm': itsm,
        'sftp_full': catalog_row.get('sftp_full') or full_sftp_bundle_for_ticket(tid),
    }
    return ticket


def fetch_workflow_ticket_list(
    user,
    *,
    search: str = '',
    pickup_ticket_id: str = '',
    ticket_types: list[str] | None = None,
    request_type: str = '',
    status_buckets: list[str] | None = None,
    date_preset: str = '',
    date_from: str = '',
    date_to: str = '',
    tag_filters: list | None = None,
) -> dict[str, Any]:
    """Fast ticket catalog for Workflow grid — detail loaded on row click."""
    from django.contrib.auth.models import AbstractBaseUser

    from .ticket_analysis_lookup import lookup_ta_record_ids_map
    from .ticket_analysis_new_sdm import fetch_all_status_tickets

    if not user or not isinstance(user, AbstractBaseUser) or not user.is_authenticated:
        return {
            'tickets': [],
            'total': 0,
            'pickup_ticket_id': '',
            'search': (search or '').strip(),
            'errors': ['Authentication required.'],
        }

    source_info = get_ta_new_source_info()
    pickup = normalize_ticket_id(pickup_ticket_id)
    now = _normalize_dt(timezone.now()) or timezone.now()

    catalog = fetch_all_status_tickets(
        search=search,
        ticket_types=ticket_types,
        request_type=request_type,
        status_buckets=status_buckets,
        date_preset=date_preset,
        date_from=date_from,
        date_to=date_to,
        limit_per_table=WORKFLOW_CATALOG_LIMIT_PER_TABLE,
        max_total=WORKFLOW_LIST_MAX_TOTAL,
        tag_filters=tag_filters,
    )
    catalog_rows = catalog.get('rows') or []
    errors = list(catalog.get('errors') or [])

    if pickup and not any(r.get('ticket_id') == pickup for r in catalog_rows):
        from .ticket_analysis_new_sdm import fetch_tickets_by_ids

        extra = fetch_tickets_by_ids([pickup], search='')
        for row in extra.get('rows') or []:
            if row.get('ticket_id') == pickup:
                catalog_rows.insert(0, row)
                break

    from .models import TicketAnalysisNewDataView
    from .ticket_analysis_new_cache import enrich_tan_list_rows

    enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_WORKFLOW, catalog_rows)

    record_map = lookup_ta_record_ids_map([r.get('ticket_id') or '' for r in catalog_rows])
    tickets = [
        _workflow_list_item(row, record_map=record_map, pickup=pickup, now=now)
        for row in catalog_rows
        if normalize_ticket_id(row.get('ticket_id') or '')
    ]

    tickets.sort(
        key=lambda t: (
            0 if t.get('is_pickup') else 1,
            0 if t.get('status') == 'Running' else 1,
            -(t.get('ticket_age_seconds') or 0),
            t.get('ticket_id') or '',
        )
    )

    return {
        'tickets': tickets,
        'total': catalog.get('total') if catalog.get('total') is not None else len(tickets),
        'returned': len(tickets),
        'truncated': bool(catalog.get('truncated')),
        'pickup_ticket_id': pickup,
        'search': (search or '').strip(),
        'catalog_total': catalog.get('total') or len(tickets),
        'ticket_types': catalog.get('ticket_types') or [],
        'request_type': catalog.get('request_type') or '',
        'status_buckets': catalog.get('status_buckets') or [],
        'preset': catalog.get('preset') or '',
        'date_from': catalog.get('date_from') or '',
        'date_to': catalog.get('date_to') or '',
        'tag_filters': tag_filters or [],
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'server_now_iso': now.isoformat(),
        'age_thresholds': {
            'green_hours': AGE_GREEN_MAX_SECONDS // 3600,
            'yellow_hours': AGE_YELLOW_MAX_SECONDS // 3600,
        },
        'errors': errors,
        'mode': 'list',
    }


def fetch_workflow_ticket_detail(
    user,
    ticket_id: str,
    *,
    pickup_ticket_id: str = '',
) -> dict[str, Any]:
    """Full workflow + ITSM detail for one ticket."""
    from django.contrib.auth.models import AbstractBaseUser

    from .ticket_analysis_new_sdm import fetch_tickets_by_ids

    if not user or not isinstance(user, AbstractBaseUser) or not user.is_authenticated:
        return {'success': False, 'message': 'Authentication required.'}

    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return {'success': False, 'message': 'Invalid ticket id.'}

    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    pickup = normalize_ticket_id(pickup_ticket_id)
    now = _normalize_dt(timezone.now()) or timezone.now()

    catalog_row: dict[str, Any] = {}
    payload = fetch_tickets_by_ids([tid], search='')
    for row in payload.get('rows') or []:
        if normalize_ticket_id(row.get('ticket_id') or '') == tid:
            catalog_row = row
            break

    ticket = _build_workflow_ticket_detail(
        user,
        tid,
        catalog_row=catalog_row,
        pickup=pickup,
        db_alias=db_alias,
        now=now,
    )
    return {
        'success': True,
        'ticket': ticket,
        'mode': 'detail',
        **source_info,
    }


def fetch_all_workflow_tickets(
    user,
    *,
    search: str = '',
    pickup_ticket_id: str = '',
    ticket_types: list[str] | None = None,
    request_type: str = '',
    status_buckets: list[str] | None = None,
    date_preset: str = '',
    date_from: str = '',
    date_to: str = '',
    detail_ticket_id: str = '',
    tag_filters: list | None = None,
) -> dict[str, Any]:
    if normalize_ticket_id(detail_ticket_id):
        return fetch_workflow_ticket_detail(
            user,
            detail_ticket_id,
            pickup_ticket_id=pickup_ticket_id,
        )
    return fetch_workflow_ticket_list(
        user,
        search=search,
        pickup_ticket_id=pickup_ticket_id,
        ticket_types=ticket_types,
        request_type=request_type,
        status_buckets=status_buckets,
        date_preset=date_preset,
        date_from=date_from,
        date_to=date_to,
        tag_filters=tag_filters,
    )


fetch_user_workflow_tickets = fetch_all_workflow_tickets


# Local SFTP materialized workflow readers.  High-level functions above call
# these names at runtime, so no SQL connection is used after an SFTP publish.

def _active_batch_id() -> str:
    from .ticket_analysis_new_source import get_or_create_ta_new_config
    return get_or_create_ta_new_config().active_batch_id


def _fetch_ticket_meta_map(
    db_alias: str,
    ticket_ids: set[str],
) -> dict[str, dict[str, Any]]:
    del db_alias
    from .models import TicketAnalysisNewImportedTicket

    batch = _active_batch_id()
    if not batch or not ticket_ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in TicketAnalysisNewImportedTicket.objects.filter(
        batch_id=batch,
        ticket_id__in=ticket_ids,
    ):
        out[item.ticket_id] = {
            'ticket_id': item.ticket_id,
            'created_at': item.created_at_source,
            'closed_at': item.closed_at_source,
            'last_modified_dt': item.last_modified_at,
            'status': item.status_bucket,
            'title': item.title,
            'process_id': item.process_id,
            'source_table': item.source_table,
            'ticket_type': item.ticket_type,
        }
    return out


def _fetch_workflow_rows(
    db_alias: str,
    ticket_ids: set[str],
    meta_map: dict[str, dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    del db_alias, meta_map
    from .models import TicketAnalysisNewWorkflowEvent

    grouped: dict[str, list[dict[str, Any]]] = {tid: [] for tid in ticket_ids}
    batch = _active_batch_id()
    if not batch or not ticket_ids:
        return grouped
    events = TicketAnalysisNewWorkflowEvent.objects.filter(
        batch_id=batch,
        ticket_id__in=ticket_ids,
    ).order_by('operation_time', 'id')
    for event in events.iterator(chunk_size=1000):
        step, description = _normalize_workflow_step_text(
            event.workitem_name or event.business_status or event.perform_method,
            event.memo or event.business_status or event.perform_method,
        )
        grouped.setdefault(event.ticket_id, []).append({
            'seq_no': event.pk,
            'step': step or '—',
            'description': description or '—',
            'operator': event.operator_name or '—',
            'operation_time': event.operation_time,
        })
    return grouped


def _fetch_process_records(
    db_alias: str,
    ticket_id: str,
    process_id: str = '',
    steps_raw: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    del db_alias, steps_raw
    from django.db.models import Q
    from .models import TicketAnalysisNewWorkflowEvent

    tid = normalize_ticket_id(ticket_id)
    batch = _active_batch_id()
    if not tid or not batch:
        return []
    criteria = Q(ticket_id=tid)
    if process_id:
        criteria |= Q(process_id=str(process_id).split(';')[0].strip())
    events = TicketAnalysisNewWorkflowEvent.objects.filter(
        criteria,
        batch_id=batch,
    ).order_by('-operation_time', '-id')
    records: list[dict[str, Any]] = []
    for index, event in enumerate(events, start=1):
        status = event.business_status or event.perform_method or '—'
        records.append({
            'seq_no': index,
            'processed_time_iso': _dt_to_iso(event.operation_time),
            'processed_time_display': _dt_to_display(event.operation_time),
            'processor': event.operator_name or '—',
            'phase': event.workitem_name or event.step_id or '—',
            'status': status,
            'next_phase': event.next_step or '—',
            'assign_to': event.assign_to_display or event.assign_to_raw or '—',
            'running_activity': event.perform_method or status,
        })
    return records
