"""Resolve Manager / Creator display names from SDM WorkFlow and user directory."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_source import get_workspace_table_columns
from .ticket_analysis_new_project import normalize_project_display
from .ticket_analysis_sdm_import import _cell, _resolve_column_name, _row_get

logger = logging.getLogger(__name__)

USER_REF_RE = re.compile(r'user:\s*(\d+)', re.I)
PERSON_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z\s\.\-']*,\s*[A-Za-z]")
MANAGER_APPROVE_STEP_SQL = '%%Manager Approve%%'
WORKFLOW_TICKET_CHUNK = 80
SDM_USER_LOOKUP_SOURCES = (
    ('VW_TBL_UM_USER_LOOKUP', 'USER_ID', 'FULLNAME'),
    ('TBL_UM_USER', 'USER_ID', 'FULLNAME'),
)


def _workflow_table_name(basic_table: str) -> str:
    return basic_table.replace('_BasicInfo', '_WorkFlow')


def _workflow_view_name(ticket_type: str, status: str = 'Running') -> str:
    ttype = (ticket_type or '').strip().upper()
    bucket = (status or 'Running').strip().title()
    if bucket not in {'Running', 'Completed', 'Aborted'}:
        bucket = 'Running'
    return f'VW_{ttype}_{bucket}_WorkFlow'


def _collect_user_ids(*values: str | None) -> set[str]:
    ids: set[str] = set()
    for raw in values:
        if not raw:
            continue
        for match in USER_REF_RE.finditer(str(raw)):
            ids.add(match.group(1))
    return ids


def _normalize_process_id(raw: str | None) -> str:
    text = _cell(raw)
    if not text:
        return ''
    return text.split(';')[0].strip()


def _seq_sort_key(raw: Any) -> tuple[int, str]:
    text = _cell(raw)
    if not text:
        return (999999, '')
    try:
        return (int(float(text)), text)
    except (TypeError, ValueError):
        return (999999, text)


def _is_valid_operator(raw: str | None) -> bool:
    op = _cell(raw)
    if not op:
        return False
    if op in {'—', '-', 'System'}:
        return False
    return True


def _looks_like_person_name(raw: str | None) -> bool:
    text = _cell(raw)
    if not text:
        return False
    return bool(PERSON_NAME_RE.match(text))


def _load_sdm_user_map(conn, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    ordered = sorted(user_ids)
    out: dict[str, str] = {}
    chunk_size = 200
    for table, id_col, name_col in SDM_USER_LOOKUP_SOURCES:
        missing = [uid for uid in ordered if uid not in out]
        if not missing:
            break
        for start in range(0, len(missing), chunk_size):
            chunk = missing[start:start + chunk_size]
            placeholders = ', '.join(['%s'] * len(chunk))
            sql = (
                f'SELECT CAST([{id_col}] AS NVARCHAR(50)), [{name_col}] '
                f'FROM [dbo].[{table}] WITH (NOLOCK) '
                f'WHERE CAST([{id_col}] AS NVARCHAR(50)) IN ({placeholders})'
            )
            with conn.cursor() as cursor:
                try:
                    cursor.execute(sql, chunk)
                    for uid_raw, name_raw in cursor.fetchall():
                        uid = _cell(uid_raw)
                        name = _cell(name_raw)
                        if uid and name:
                            out[str(uid)] = name
                except Exception as exc:
                    logger.warning('TA New SDM user lookup failed for %s: %s', table, exc)
                    break
    return out


def resolve_person_label(raw: str | None, user_map: dict[str, str]) -> str:
    text = _cell(raw)
    if not text:
        return ''
    if USER_REF_RE.search(text):
        resolved_parts: list[str] = []
        for match in USER_REF_RE.finditer(text):
            uid = match.group(1)
            resolved_parts.append(user_map.get(uid) or f'User {uid}')
        if resolved_parts:
            return ', '.join(dict.fromkeys(resolved_parts))
    return text


def _is_manager_approve_step(step: str) -> bool:
    s = (step or '').lower().replace('to ', ' ')
    return 'manager approve' in s


def _sort_workflow_steps(steps: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(
        steps,
        key=lambda s: (_seq_sort_key(s.get('seq_no')), _cell(s.get('step'))),
    )


def _requester_operator(steps: list[dict[str, str]]) -> str:
    ordered = _sort_workflow_steps(steps)
    if not ordered:
        return ''
    return _cell(ordered[0].get('operator'))


def _pick_manager(steps: list[dict[str, str]], *, general_office: str = '') -> str:
    """Manager = operator who Accepted on the Manager Approve workflow step."""
    del general_office
    ordered = _sort_workflow_steps(steps)
    requester = _requester_operator(ordered)

    mgr_steps = [s for s in ordered if _is_manager_approve_step(s.get('step') or '')]
    accept_rows = [
        s for s in mgr_steps
        if (s.get('operation_mode') or '').strip().lower() == 'accept'
    ]
    for step in reversed(accept_rows):
        op = step.get('operator') or ''
        if _is_valid_operator(op) and op.lower() != requester.lower():
            return op

    for step in reversed(mgr_steps):
        op = step.get('operator') or ''
        if _is_valid_operator(op) and op.lower() != requester.lower():
            return op

    for idx, step in enumerate(ordered):
        if not _is_manager_approve_step(step.get('step') or ''):
            continue
        if idx + 1 < len(ordered):
            op = ordered[idx + 1].get('operator') or ''
            if _is_valid_operator(op) and op.lower() != requester.lower():
                return op
        break

    return ''


def _pick_creator(steps: list[dict[str, str]], general_office: str) -> str:
    ordered = _sort_workflow_steps(steps)
    if ordered:
        first = ordered[0].get('operator') or ''
        if _is_valid_operator(first):
            return first
    go = _cell(general_office)
    if _looks_like_person_name(go):
        return go
    return ''


def _fetch_workflow_steps_by_ticket(
    conn,
    *,
    db_alias: str,
    table_name: str,
    ticket_ids: list[str],
) -> dict[str, list[dict[str, str]]]:
    ids = sorted({normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)})
    if not ids or not table_name:
        return {}

    cols = get_workspace_table_columns(db_alias, table_name)
    ticket_col = _resolve_column_name(cols, 'TicketID')
    steps_col = _resolve_column_name(cols, 'Steps')
    operator_col = _resolve_column_name(cols, 'Operator Name')
    mode_col = _resolve_column_name(cols, 'Operation Mode')
    seq_col = _resolve_column_name(cols, '#')
    if not ticket_col or not steps_col or not operator_col:
        return {}

    order_col = seq_col or steps_col
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for start in range(0, len(ids), WORKFLOW_TICKET_CHUNK):
        chunk = ids[start:start + WORKFLOW_TICKET_CHUNK]
        placeholders = ', '.join(['%s'] * len(chunk))
        sql = (
            f'SELECT LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) AS ticket_id, '
            f'[{order_col}] AS seq_no, [{steps_col}] AS step_name, [{operator_col}] AS operator_name'
            + (f', [{mode_col}] AS operation_mode' if mode_col else ', CAST(NULL AS NVARCHAR(100)) AS operation_mode')
            + f' FROM [dbo].[{table_name}] WITH (NOLOCK) '
            f'WHERE LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) IN ({placeholders}) '
            f'ORDER BY ticket_id, Try_CAST([{order_col}] AS INT), [{order_col}]'
        )
        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, chunk)
                for ticket_raw, seq_raw, step_raw, operator_raw, mode_raw in cursor.fetchall():
                    tid = normalize_ticket_id(_cell(ticket_raw))
                    if not tid:
                        continue
                    grouped[tid].append({
                        'seq_no': _cell(seq_raw),
                        'step': _cell(step_raw),
                        'operator': _cell(operator_raw),
                        'operation_mode': _cell(mode_raw),
                    })
            except Exception as exc:
                logger.warning('TA New workflow fetch failed for %s: %s', table_name, exc)
    return grouped


def _fetch_general_office_map(
    conn,
    db_alias: str,
    rows: list[dict[str, Any]],
) -> dict[str, str]:
    """Load BasicInfo General Office for tickets (never use enriched creator as manager source)."""
    by_source: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        if _cell(row.get('general_office')):
            continue
        source = row.get('source_table') or ''
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if source and tid:
            by_source[source].append(tid)

    out: dict[str, str] = {}
    for source_table, ticket_ids in by_source.items():
        cols = get_workspace_table_columns(db_alias, source_table)
        ticket_col = _resolve_column_name(cols, 'TicketID')
        go_col = _resolve_column_name(cols, 'General Office')
        if not ticket_col or not go_col:
            continue
        ids = sorted({normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)})
        for start in range(0, len(ids), WORKFLOW_TICKET_CHUNK):
            chunk = ids[start:start + WORKFLOW_TICKET_CHUNK]
            placeholders = ', '.join(['%s'] * len(chunk))
            sql = (
                f'SELECT LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) AS ticket_id, '
                f'[{go_col}] AS general_office '
                f'FROM [dbo].[{source_table}] WITH (NOLOCK) '
                f'WHERE LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) IN ({placeholders})'
            )
            with conn.cursor() as cursor:
                try:
                    cursor.execute(sql, chunk)
                    for ticket_raw, go_raw in cursor.fetchall():
                        tid = normalize_ticket_id(_cell(ticket_raw))
                        if tid:
                            out[tid] = _cell(go_raw)
                except Exception as exc:
                    logger.warning(
                        'TA New General Office lookup failed for %s: %s',
                        source_table,
                        exc,
                    )
    return out


def _merge_workflow_steps(
    primary: dict[str, list[dict[str, str]]],
    secondary: dict[str, list[dict[str, str]]],
) -> dict[str, list[dict[str, str]]]:
    out = dict(primary)
    for tid, steps in secondary.items():
        if not steps:
            continue
        existing = out.get(tid) or []
        if len(steps) > len(existing):
            out[tid] = steps
    return out


def enrich_manager_creator(conn, db_alias: str, rows: list[dict[str, Any]]) -> None:
    """Fill manager/creator using WorkFlow (RPT then VW) and SDM user directory."""
    from .ticket_analysis_new_source import tan_sftp_only_enabled
    if tan_sftp_only_enabled() or not rows:
        return

    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        source = row.get('source_table') or ''
        if source:
            by_source[source].append(row)

    raw_values: list[str] = []
    for row in rows:
        raw_values.extend([row.get('creator') or '', row.get('manager') or '', row.get('assignee') or ''])

    general_office_map = _fetch_general_office_map(conn, db_alias, rows)
    workflow_by_ticket: dict[str, list[dict[str, str]]] = {}
    for source_table, table_rows in by_source.items():
        ticket_type = (table_rows[0].get('ticket_type') or '').upper()
        ticket_ids = sorted({
            normalize_ticket_id(r.get('ticket_id') or '')
            for r in table_rows
            if normalize_ticket_id(r.get('ticket_id') or '')
        })
        if not ticket_ids:
            continue

        rpt_wf = _workflow_table_name(source_table)
        rpt_steps = _fetch_workflow_steps_by_ticket(
            conn,
            db_alias=db_alias,
            table_name=rpt_wf,
            ticket_ids=ticket_ids,
        )
        missing = [tid for tid in ticket_ids if len(rpt_steps.get(tid) or []) < 3]
        vw_steps: dict[str, list[dict[str, str]]] = {}
        if missing and ticket_type:
            vw_steps = _fetch_workflow_steps_by_ticket(
                conn,
                db_alias=db_alias,
                table_name=_workflow_view_name(ticket_type, 'Running'),
                ticket_ids=missing,
            )
        merged = _merge_workflow_steps(rpt_steps, vw_steps)
        workflow_by_ticket.update(merged)

        for row in table_rows:
            tid = normalize_ticket_id(row.get('ticket_id') or '')
            steps = workflow_by_ticket.get(tid) or []
            general_office = _cell(
                row.get('general_office') or general_office_map.get(tid) or ''
            )
            manager_raw = _pick_manager(steps, general_office=general_office)
            creator_raw = _pick_creator(steps, general_office)
            row['_manager_raw'] = manager_raw
            row['_creator_raw'] = creator_raw
            raw_values.extend([manager_raw, creator_raw, general_office])

    user_map = _load_sdm_user_map(conn, _collect_user_ids(*raw_values))
    for row in rows:
        manager = resolve_person_label(row.pop('_manager_raw', ''), user_map)
        creator = resolve_person_label(row.pop('_creator_raw', ''), user_map)
        if not creator:
            creator = resolve_person_label(row.get('creator'), user_map)
        row['manager'] = manager or '—'
        row['creator'] = creator or '—'
