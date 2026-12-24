"""Pickup queue — Running SDM tickets awaiting ISM assignment."""
from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth.models import AbstractBaseUser

from .ticket_analysis_lookup import lookup_ta_record_ids_map, normalize_ticket_id
from .ticket_analysis_new_source import (
    WorkspaceTableRef,
    discover_workspace_rpt_tables,
    get_ta_new_source_info,
    get_workspace_table_columns,
)
from .ticket_analysis_new_people import enrich_manager_creator
from .ticket_analysis_new_project import enrich_project_names, normalize_project_display
from .ticket_analysis_sdm_import import SDM_TICKET_TYPES, _cell, _col_expr, _resolve_column_name, _row_get

logger = logging.getLogger(__name__)

REQUESTANALYZE_ASSIGNMENT_PATTERNS = (
    'ISM-SM-REQUESTANALYZE',
    'ISM_SM_REQUESTANALYZE',
    'ICS-SM-REQUESTANALYZE',
    'ICS_SM_REQUESTANALYZE',
)

# Escaped for raw SQL passed to cursor.execute (Django treats % as param markers).
MANAGER_APPROVE_STEP_PATTERN = '%%Manager Approve%%'
SDM_ALL_STATUSES = ('Running', 'Completed', 'Aborted')
PICKUP_QUEUE_LIMIT_PER_TABLE = 500
PICKUP_QUEUE_FULL_SYNC_LIMIT_PER_TABLE = 5000


def user_display_name(user) -> str:
    if not user or not getattr(user, 'is_authenticated', False):
        return ''
    full = f'{getattr(user, "first_name", "") or ""} {getattr(user, "last_name", "") or ""}'.strip()
    return full or getattr(user, 'username', '') or ''


def _normalize_types(ticket_types: list[str] | None) -> list[str]:
    allowed = set(SDM_TICKET_TYPES)
    out = [str(t).strip().upper() for t in (ticket_types or []) if str(t).strip()]
    out = [t for t in out if t in allowed]
    return out or list(SDM_TICKET_TYPES)


def _basic_refs(
    db_alias: str,
    ticket_types: list[str],
    *,
    statuses: tuple[str, ...] = ('Running',),
) -> list[WorkspaceTableRef]:
    type_set = set(ticket_types)
    status_set = set(statuses)
    return [
        ref for ref in discover_workspace_rpt_tables(db_alias)
        if ref.kind == 'BasicInfo'
        and ref.status in status_set
        and ref.ticket_type in type_set
    ]


def _running_basic_refs(db_alias: str, ticket_types: list[str]) -> list[WorkspaceTableRef]:
    return _basic_refs(db_alias, ticket_types, statuses=('Running',))


def _workflow_table_name(basic_table: str) -> str:
    return basic_table.replace('_BasicInfo', '_WorkFlow')


def _bracket_col(cols: set[str], logical_name: str) -> str | None:
    resolved = _resolve_column_name(cols, logical_name)
    if not resolved:
        return None
    return f'[{resolved}]'


def _search_where(cols: set[str], search: str) -> tuple[str, list[str]]:
    q = (search or '').strip()
    if not q:
        return '', []
    like = f'%{q}%'
    parts: list[str] = []
    params: list[str] = []
    for name in ('TicketID', 'Title'):
        col = _bracket_col(cols, name)
        if col:
            cast = 'NVARCHAR(200)' if name == 'TicketID' else 'NVARCHAR(MAX)'
            parts.append(f'LTRIM(RTRIM(CAST(b.{col} AS {cast}))) LIKE %s')
            params.append(like)
    if not parts:
        return '', []
    return f' AND ({" OR ".join(parts)})', params


def _assignee_is_requestanalyze_sql(cols: set[str]) -> str:
    """BasicInfo Assignee / Assign To must be ICS-SM-REQUESTANALYZE (queue)."""
    assignee_col = _bracket_col(cols, 'Assignee')
    if not assignee_col:
        return ''
    checks = [
        f"CAST(b.{assignee_col} AS NVARCHAR(500)) LIKE N'%%{pattern}%%'"
        for pattern in REQUESTANALYZE_ASSIGNMENT_PATTERNS
    ]
    return f' AND ({" OR ".join(checks)})'


def _create_step_label(ticket_type: str) -> str:
    ttype = (ticket_type or '').strip().upper()
    return f'Create {ttype}' if ttype else 'Create'


def _create_step_completed_sql(
    basic_table: str,
    wf_table: str,
    cols: set[str],
    wf_cols: set[str],
    *,
    ticket_type: str,
) -> str:
    """Require Creator step completed: workflow Steps = Create {TYPE}, Operation Mode = Create."""
    del basic_table
    ticket_col_b = _bracket_col(cols, 'TicketID')
    ticket_col_w = _bracket_col(wf_cols, 'TicketID')
    steps_col = _bracket_col(wf_cols, 'Steps')
    op_mode_col = _bracket_col(wf_cols, 'Operation Mode')
    if not ticket_col_b or not ticket_col_w or not steps_col:
        return ''

    create_label = _create_step_label(ticket_type)
    wf_match = (
        f'LTRIM(RTRIM(CAST(w.{ticket_col_w} AS NVARCHAR(200)))) = '
        f'LTRIM(RTRIM(CAST(b.{ticket_col_b} AS NVARCHAR(200)))) '
        f"AND LTRIM(RTRIM(CAST(w.{steps_col} AS NVARCHAR(500)))) = N'{create_label}'"
    )
    if op_mode_col:
        mode_clause = f" AND LTRIM(RTRIM(CAST(w.{op_mode_col} AS NVARCHAR(100)))) = N'Create'"
    else:
        mode_clause = ''
    return (
        f' AND EXISTS (SELECT 1 FROM [dbo].[{wf_table}] w WHERE {wf_match}{mode_clause})'
    )


def _manager_approve_accepted_sql(basic_table: str, wf_table: str, cols: set[str], wf_cols: set[str]) -> str:
    ticket_col_b = _bracket_col(cols, 'TicketID')
    ticket_col_w = _bracket_col(wf_cols, 'TicketID')
    steps_col = _bracket_col(wf_cols, 'Steps')
    op_mode_col = _bracket_col(wf_cols, 'Operation Mode')
    manager_col = _bracket_col(cols, 'Manager Approval')
    if not ticket_col_b or not ticket_col_w or not steps_col:
        return ''

    wf_match = (
        f'LTRIM(RTRIM(CAST(w.{ticket_col_w} AS NVARCHAR(200)))) = '
        f'LTRIM(RTRIM(CAST(b.{ticket_col_b} AS NVARCHAR(200)))) '
        f'AND CAST(w.{steps_col} AS NVARCHAR(500)) LIKE N\'{MANAGER_APPROVE_STEP_PATTERN}\''
    )
    if op_mode_col:
        wf_accept = (
            f'EXISTS (SELECT 1 FROM [dbo].[{wf_table}] w WHERE {wf_match} '
            f"AND LTRIM(RTRIM(CAST(w.{op_mode_col} AS NVARCHAR(100)))) = N'Accept')"
        )
    else:
        wf_accept = (
            f'EXISTS (SELECT 1 FROM [dbo].[{wf_table}] w WHERE {wf_match})'
        )

    if manager_col:
        return (
            f' AND ('
            f"LTRIM(RTRIM(CAST(b.{manager_col} AS NVARCHAR(100)))) = N'Accept'"
            f' OR {wf_accept}'
            f')'
        )
    return f' AND {wf_accept}'


def _workflow_assigned_requestanalyze_sql(wf_table: str, cols: set[str], wf_cols: set[str]) -> str:
    """
    Workflow Assign To / current operator must include ICS-SM-REQUESTANALYZE.
    Falls back across Operator Name, Description, and Steps (RPT WorkFlow has no Assign To col).
    """
    ticket_col_b = _bracket_col(cols, 'TicketID')
    ticket_col_w = _bracket_col(wf_cols, 'TicketID')
    if not ticket_col_b or not ticket_col_w:
        return ''

    # Prefer Operator Name (Assign To in SDM workflow UI), then Description / Steps.
    wf_text_cols = []
    for logical in ('Operator Name', 'Description', 'Steps'):
        col = _bracket_col(wf_cols, logical)
        if col:
            wf_text_cols.append(col)
    if not wf_text_cols:
        return ''

    match_ticket = (
        f'LTRIM(RTRIM(CAST(w.{ticket_col_w} AS NVARCHAR(200)))) = '
        f'LTRIM(RTRIM(CAST(b.{ticket_col_b} AS NVARCHAR(200))))'
    )
    pattern_checks = []
    for pattern in REQUESTANALYZE_ASSIGNMENT_PATTERNS:
        col_checks = [
            f"CAST(w.{col} AS NVARCHAR(MAX)) LIKE N'%%{pattern}%%'"
            for col in wf_text_cols
        ]
        pattern_checks.append(f'({" OR ".join(col_checks)})')
    assigned_expr = ' OR '.join(pattern_checks)
    return (
        f' AND EXISTS ('
        f'SELECT 1 FROM [dbo].[{wf_table}] w '
        f'WHERE {match_ticket} AND ({assigned_expr})'
        f')'
    )


def _exclude_ticket_ids_sql(cols: set[str], exclude_ids: set[str]) -> tuple[str, list[str]]:
    if not exclude_ids:
        return '', []
    ticket_col = _bracket_col(cols, 'TicketID')
    if not ticket_col:
        return '', []
    placeholders = ', '.join(['%s'] * len(exclude_ids))
    return (
        f' AND LTRIM(RTRIM(CAST(b.{ticket_col} AS NVARCHAR(200)))) NOT IN ({placeholders})',
        sorted(exclude_ids),
    )


def _modified_since_clause(cols: set[str], modified_since: str | None) -> tuple[str, list[str]]:
    if not modified_since:
        return '', []
    last_mod_col = _bracket_col(cols, 'LastModified')
    if not last_mod_col:
        return '', []
    return (
        f' AND CAST(b.{last_mod_col} AS NVARCHAR(64)) > %s',
        [modified_since],
    )


def fetch_pickup_queue_tickets(
    *,
    user: AbstractBaseUser | None,
    search: str = '',
    ticket_types: list[str] | None = None,
    limit_per_table: int | None = None,
    for_sync: bool = False,
    modified_since_by_table: dict[str, str] | None = None,
    exclude_assigned_pickups: bool = True,
    full_sync: bool = False,
) -> dict[str, Any]:
    """Running tickets: Creator passed + Manager Approve Accept + Assign To = ICS-SM-REQUESTANALYZE."""
    del user  # all permitted users see the same queue
    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    types = _normalize_types(ticket_types)
    refs = _running_basic_refs(db_alias, types)
    exclude_ids = active_pickup_ticket_ids() if exclude_assigned_pickups else set()
    if limit_per_table is None:
        limit_per_table = (
            PICKUP_QUEUE_FULL_SYNC_LIMIT_PER_TABLE
            if full_sync or (for_sync and not modified_since_by_table)
            else PICKUP_QUEUE_LIMIT_PER_TABLE
        )

    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    by_ticket: dict[str, dict[str, str]] = {}
    errors: list[str] = []

    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        wf_table = _workflow_table_name(ref.table_name)
        wf_cols = get_workspace_table_columns(db_alias, wf_table)

        ticket_expr = _col_expr(cols, 'TicketID', 'ticket_id')
        process_expr = _col_expr(cols, 'ProcessID', 'process_id')
        title_expr = _col_expr(cols, 'Title', 'title')
        assignee_expr = _col_expr(cols, 'Assignee', 'assignee')
        creator_expr = _col_expr(cols, 'General Office', 'creator')
        project_expr = _col_expr(cols, 'Project Name', 'project_name')
        last_mod_expr = _col_expr(cols, 'LastModified', 'last_modified')

        # Assign To in SDM = BasicInfo Assignee (must be ICS-SM-REQUESTANALYZE).
        assignee_clause = _assignee_is_requestanalyze_sql(cols)
        create_clause = _create_step_completed_sql(
            ref.table_name, wf_table, cols, wf_cols, ticket_type=ref.ticket_type,
        )
        manager_clause = _manager_approve_accepted_sql(ref.table_name, wf_table, cols, wf_cols)
        search_clause, search_params = ('', []) if for_sync else _search_where(cols, search)
        exclude_clause, exclude_params = _exclude_ticket_ids_sql(cols, exclude_ids)
        since_val = (modified_since_by_table or {}).get(ref.table_name) if for_sync else None
        since_clause, since_params = _modified_since_clause(cols, since_val if for_sync else None)

        if not create_clause or not manager_clause or not assignee_clause:
            missing = []
            if not create_clause:
                missing.append('Creator/Create step')
            if not manager_clause:
                missing.append('Manager Approve')
            if not assignee_clause:
                missing.append('Assign To (Assignee)')
            errors.append(
                f'{ref.table_name}: missing columns for {", ".join(missing)}'
            )
            continue

        sql = (
            f'SELECT TOP ({int(limit_per_table)}) '
            f'{ticket_expr}, {process_expr}, {title_expr}, {assignee_expr}, {creator_expr}, {project_expr}, {last_mod_expr} '
            f'FROM {ref.qualified} b '
            f'WHERE LTRIM(RTRIM(CAST(b.{_bracket_col(cols, "TicketID") or "[TicketID]"} AS NVARCHAR(200)))) <> N\'\''
            f'{create_clause}{manager_clause}{assignee_clause}{exclude_clause}{since_clause}{search_clause}'
        )
        params = exclude_params + since_params + search_params

        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, params)
                col_names = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(col_names, raw_tuple))
                    ticket_id = _row_get(raw, 'ticket_id', 'TicketID', 'TICKETID')
                    if not ticket_id:
                        continue
                    title = _row_get(raw, 'title', 'Title', 'TITLE')
                    row = {
                        'ticket_id': ticket_id,
                        'process_id': _row_get(raw, 'process_id', 'ProcessID', 'PROCESSID'),
                        'title': title,
                        'assignee': _row_get(raw, 'assignee', 'Assignee', 'ASSIGNEE'),
                        'manager': '',
                        'creator': '',
                        'general_office': _row_get(raw, 'creator', 'General Office', 'GeneralOffice'),
                        'project_name': normalize_project_display(
                            _row_get(raw, 'project_name', 'Project Name', 'ProjectName', 'Project'),
                            title,
                        ),
                        'last_modified': _row_get(raw, 'last_modified', 'LastModified', 'Last Modified'),
                        'ticket_type': ref.ticket_type,
                        'source_table': ref.table_name,
                    }
                    existing = by_ticket.get(ticket_id)
                    if not existing or (row.get('last_modified') or '') > (existing.get('last_modified') or ''):
                        by_ticket[ticket_id] = row
            except Exception as exc:
                logger.warning('TA New pickup queue query failed for %s: %s', ref.table_name, exc)
                errors.append(f'{ref.table_name}: {exc}')

    rows = sorted(by_ticket.values(), key=lambda r: (r.get('last_modified') or '', r.get('ticket_id') or ''), reverse=True)
    if rows:
        enrich_project_names(conn, rows)
        if not for_sync:
            enrich_manager_creator(conn, db_alias, rows)

    return {
        'rows': rows,
        'total': len(rows),
        'ticket_types': types,
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': errors,
    }


def _fetch_title_for_ticket(db_alias: str, ticket_id: str) -> str:
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return ''
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    refs = _basic_refs(db_alias, list(SDM_TICKET_TYPES), statuses=SDM_ALL_STATUSES)
    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _resolve_column_name(cols, 'TicketID')
        title_col = _resolve_column_name(cols, 'Title')
        if not ticket_col or not title_col:
            continue
        sql = (
            f'SELECT TOP 1 [{title_col}] FROM {ref.qualified} '
            f'WHERE LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) = %s'
        )
        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, [tid])
                row = cursor.fetchone()
                if row and _cell(row[0]):
                    return _cell(row[0])
            except Exception as exc:
                logger.warning('TA New title lookup failed for %s: %s', ref.table_name, exc)
    return ''


def search_ticket_family_tickets(
    *,
    search: str = '',
    pickup_ticket_id: str = '',
    limit_per_table: int = 300,
) -> dict[str, Any]:
    """Find tickets (Running/Completed/Aborted) by title family and/or include the picked-up ticket."""
    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    pickup = normalize_ticket_id(pickup_ticket_id)
    needle = (search or '').strip()
    if not needle and pickup:
        needle = _fetch_title_for_ticket(db_alias, pickup)
    if not needle and not pickup:
        return {
            'rows': [],
            'total': 0,
            'search': '',
            'pickup_ticket_id': pickup,
            'family_title': '',
            **source_info,
            'errors': [],
        }

    like = f'%{needle}%'
    refs = _basic_refs(db_alias, list(SDM_TICKET_TYPES), statuses=SDM_ALL_STATUSES)
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    by_ticket: dict[str, dict[str, str]] = {}
    errors: list[str] = []

    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _resolve_column_name(cols, 'TicketID')
        if not ticket_col:
            continue
        select_sql = ', '.join([
            _col_expr(cols, 'TicketID', 'ticket_id'),
            _col_expr(cols, 'ProcessID', 'process_id'),
            _col_expr(cols, 'Title', 'title'),
            _col_expr(cols, 'Assignee', 'assignee'),
            _col_expr(cols, 'LastModified', 'last_modified'),
        ])
        title_col = _resolve_column_name(cols, 'Title')
        parts = []
        params: list[str] = []
        if needle and title_col:
            parts.append(f'LTRIM(RTRIM(CAST([{title_col}] AS NVARCHAR(MAX)))) LIKE %s')
            params.append(like)
        if pickup:
            parts.append(f'LTRIM(RTRIM(CAST([{ticket_col}] AS NVARCHAR(200)))) = %s')
            params.append(pickup)
        if not parts:
            continue
        sql = (
            f'SELECT TOP ({int(limit_per_table)}) {select_sql} '
            f'FROM {ref.qualified} '
            f'WHERE ({" OR ".join(parts)})'
        )
        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, params)
                col_names = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(col_names, raw_tuple))
                    ticket_id = _cell(raw.get('ticket_id'))
                    if not ticket_id:
                        continue
                    row = {
                        'ticket_id': ticket_id,
                        'process_id': _cell(
                            raw.get('process_id') or raw.get('ProcessID') or raw.get('PROCESSID')
                        ),
                        'title': _cell(raw.get('title')),
                        'assignee': _cell(raw.get('assignee')),
                        'last_modified': _cell(raw.get('last_modified')),
                        'ticket_type': ref.ticket_type,
                        'status_bucket': ref.status,
                        'source_table': ref.table_name,
                    }
                    existing = by_ticket.get(ticket_id)
                    if not existing or (row.get('last_modified') or '') > (existing.get('last_modified') or ''):
                        by_ticket[ticket_id] = row
            except Exception as exc:
                logger.warning('TA New family search failed for %s: %s', ref.table_name, exc)
                errors.append(f'{ref.table_name}: {exc}')

    rows = sorted(by_ticket.values(), key=lambda r: (r.get('last_modified') or '', r.get('ticket_id') or ''), reverse=True)
    return {
        'rows': rows,
        'total': len(rows),
        'search': needle,
        'pickup_ticket_id': pickup,
        'family_title': needle,
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': errors,
    }


def _request_type_col_expr(cols: set[str]) -> str:
    col = _resolve_column_name(cols, 'Request Type') or _resolve_column_name(cols, 'Request Type VM Modification')
    if col:
        return f'CAST([{col}] AS NVARCHAR(MAX)) AS [request_type]'
    return 'CAST(NULL AS NVARCHAR(MAX)) AS [request_type]'


def _request_type_where(cols: set[str], request_type: str) -> tuple[str, list[str]]:
    needle = (request_type or '').strip()
    if not needle:
        return '', []
    col = _resolve_column_name(cols, 'Request Type') or _resolve_column_name(cols, 'Request Type VM Modification')
    if not col:
        return '', []
    return (
        f' AND LTRIM(RTRIM(CAST(b.[{col}] AS NVARCHAR(MAX)))) = %s',
        [needle],
    )


def _parse_last_modified_dt(raw: str):
    from datetime import datetime

    from django.utils.dateparse import parse_datetime

    text = (raw or '').strip()
    if not text:
        return None
    dt = parse_datetime(text.replace('Z', '+00:00'))
    if dt:
        return dt
    for fmt, size in (
        ('%Y-%m-%d %H:%M:%S.%f', 26),
        ('%Y-%m-%d %H:%M:%S', 19),
        ('%Y-%m-%d', 10),
    ):
        try:
            return datetime.strptime(text[:size], fmt)
        except ValueError:
            continue
    return None


def _row_in_date_range(row: dict[str, str], start_dt, end_dt) -> bool:
    if not start_dt or not end_dt:
        return True
    lm = _parse_last_modified_dt(row.get('last_modified') or '')
    if not lm:
        return True
    if lm.tzinfo and start_dt.tzinfo is None:
        lm = lm.replace(tzinfo=None)
    elif lm.tzinfo is None and start_dt.tzinfo:
        start_cmp = start_dt.replace(tzinfo=None)
        end_cmp = end_dt.replace(tzinfo=None)
        return start_cmp <= lm <= end_cmp
    return start_dt <= lm <= end_dt


def fetch_all_status_tickets(
    *,
    search: str = '',
    ticket_types: list[str] | None = None,
    request_type: str = '',
    date_preset: str = '',
    date_from: str = '',
    date_to: str = '',
    limit_per_table: int = 2000,
    max_total: int | None = None,
) -> dict[str, Any]:
    """All SDM tickets across Running, Completed, and Aborted BasicInfo tables."""
    from .ticket_analysis_activity import resolve_activity_date_range

    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    types_filter_active = bool(ticket_types)
    types = _normalize_types(ticket_types) if types_filter_active else list(SDM_TICKET_TYPES)
    refs = _basic_refs(db_alias, types, statuses=SDM_ALL_STATUSES)
    req_type = (request_type or '').strip()
    if req_type and not types_filter_active:
        req_type = ''
    from .views import _md_get_connection

    start_dt, end_dt, resolved_preset = resolve_activity_date_range(date_preset, date_from, date_to)

    conn = _md_get_connection(db_alias)
    by_ticket: dict[str, dict[str, str]] = {}
    errors: list[str] = []

    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _bracket_col(cols, 'TicketID')
        if not ticket_col:
            continue

        select_sql = ', '.join([
            _col_expr(cols, 'TicketID', 'ticket_id'),
            _col_expr(cols, 'ProcessID', 'process_id'),
            _col_expr(cols, 'Title', 'title'),
            _col_expr(cols, 'Assignee', 'assignee'),
            _col_expr(cols, 'Project Name', 'project_name'),
            _col_expr(cols, 'LastModified', 'last_modified'),
            _request_type_col_expr(cols),
        ])
        search_clause, search_params = _search_where(cols, search)
        request_clause, request_params = _request_type_where(cols, req_type)
        order_col = _bracket_col(cols, 'LastModified') or ticket_col
        sql = (
            f'SELECT TOP ({int(limit_per_table)}) {select_sql} '
            f'FROM {ref.qualified} b '
            f'WHERE LTRIM(RTRIM(CAST(b.{ticket_col} AS NVARCHAR(200)))) <> N\'\''
            f'{search_clause}{request_clause} '
            f'ORDER BY b.{order_col} DESC'
        )
        params = search_params + request_params
        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, params)
                col_names = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(col_names, raw_tuple))
                    ticket_id = _cell(raw.get('ticket_id'))
                    if not ticket_id:
                        continue
                    row = {
                        'ticket_id': ticket_id,
                        'process_id': _cell(
                            raw.get('process_id') or raw.get('ProcessID') or raw.get('PROCESSID')
                        ),
                        'title': _cell(raw.get('title')),
                        'assignee': _cell(raw.get('assignee')),
                        'project_name': _cell(raw.get('project_name')),
                        'last_modified': _cell(raw.get('last_modified')),
                        'request_type': _cell(raw.get('request_type')),
                        'ticket_type': ref.ticket_type,
                        'status_bucket': ref.status,
                        'source_table': ref.table_name,
                    }
                    if not _row_in_date_range(row, start_dt, end_dt):
                        continue
                    existing = by_ticket.get(ticket_id)
                    if not existing or (row.get('last_modified') or '') > (existing.get('last_modified') or ''):
                        by_ticket[ticket_id] = row
            except Exception as exc:
                logger.warning('TA New all-status ticket query failed for %s: %s', ref.table_name, exc)
                errors.append(f'{ref.table_name}: {exc}')

    rows = sorted(
        by_ticket.values(),
        key=lambda r: (r.get('last_modified') or '', r.get('ticket_id') or ''),
        reverse=True,
    )
    if max_total is not None and max_total > 0:
        rows = rows[: int(max_total)]
    if rows:
        record_map = lookup_ta_record_ids_map([r.get('ticket_id') or '' for r in rows])
        for row in rows:
            tid = normalize_ticket_id(row.get('ticket_id') or '')
            row['record_id'] = record_map.get(tid)

    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'ticket_types': types if types_filter_active else [],
        'ticket_types_filter_active': types_filter_active,
        'request_type': req_type,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        **source_info,
        'errors': errors,
    }


def fetch_tickets_by_ids(
    ticket_ids: list[str],
    *,
    search: str = '',
    limit_per_table: int = 500,
) -> dict[str, Any]:
    """Load BasicInfo rows for explicit ticket IDs (all status buckets)."""
    ids = sorted({normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)})
    if not ids:
        source_info = get_ta_new_source_info()
        return {
            'rows': [],
            'total': 0,
            'ticket_ids': [],
            **source_info,
            'errors': [],
        }

    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    refs = _basic_refs(db_alias, list(SDM_TICKET_TYPES), statuses=SDM_ALL_STATUSES)
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    by_ticket: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    q = (search or '').strip()
    search_params_global: list[str] = [f'%{q}%', f'%{q}%'] if q else []

    id_chunks = [ids[i:i + 80] for i in range(0, len(ids), 80)]

    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _bracket_col(cols, 'TicketID')
        if not ticket_col:
            continue

        title_col = _bracket_col(cols, 'Title')
        search_clause = ''
        search_params: list[str] = []
        if q and title_col:
            search_clause = (
                f' AND (LTRIM(RTRIM(CAST(b.{ticket_col} AS NVARCHAR(200)))) LIKE %s'
                f' OR LTRIM(RTRIM(CAST(b.{title_col} AS NVARCHAR(MAX)))) LIKE %s)'
            )
            search_params = list(search_params_global)

        ticket_expr = _col_expr(cols, 'TicketID', 'ticket_id')
        process_expr = _col_expr(cols, 'ProcessID', 'process_id')
        title_expr = _col_expr(cols, 'Title', 'title')
        assignee_expr = _col_expr(cols, 'Assignee', 'assignee')
        creator_expr = _col_expr(cols, 'General Office', 'creator')
        project_expr = _col_expr(cols, 'Project Name', 'project_name')
        last_mod_expr = _col_expr(cols, 'LastModified', 'last_modified')

        for chunk in id_chunks:
            placeholders = ', '.join(['%s'] * len(chunk))
            sql = (
                f'SELECT TOP ({int(limit_per_table)}) '
                f'{ticket_expr}, {process_expr}, {title_expr}, {assignee_expr}, '
                f'{creator_expr}, {project_expr}, {last_mod_expr} '
                f'FROM {ref.qualified} b '
                f'WHERE LTRIM(RTRIM(CAST(b.{ticket_col} AS NVARCHAR(200)))) IN ({placeholders})'
                f'{search_clause}'
            )
            params = list(chunk) + search_params
            with conn.cursor() as cursor:
                try:
                    cursor.execute(sql, params)
                    col_names = [d[0] for d in cursor.description]
                    for raw_tuple in cursor.fetchall():
                        raw = dict(zip(col_names, raw_tuple))
                        ticket_id = _row_get(raw, 'ticket_id', 'TicketID', 'TICKETID')
                        if not ticket_id:
                            continue
                        title = _row_get(raw, 'title', 'Title', 'TITLE')
                        row = {
                            'ticket_id': ticket_id,
                            'process_id': _row_get(raw, 'process_id', 'ProcessID', 'PROCESSID'),
                            'title': title,
                            'assignee': _row_get(raw, 'assignee', 'Assignee', 'ASSIGNEE'),
                            'creator': '',
                            'general_office': _row_get(raw, 'creator', 'General Office', 'GeneralOffice'),
                            'project_name': normalize_project_display(
                                _row_get(raw, 'project_name', 'Project Name', 'ProjectName', 'Project'),
                                title,
                            ),
                            'manager': '',
                            'last_modified': _row_get(raw, 'last_modified', 'LastModified', 'Last Modified'),
                            'ticket_type': ref.ticket_type,
                            'status_bucket': ref.status,
                            'source_table': ref.table_name,
                        }
                        existing = by_ticket.get(ticket_id)
                        if not existing or (row.get('last_modified') or '') > (existing.get('last_modified') or ''):
                            by_ticket[ticket_id] = row
                except Exception as exc:
                    logger.warning('TA New ticket-by-id query failed for %s: %s', ref.table_name, exc)
                    errors.append(f'{ref.table_name}: {exc}')

    rows = [by_ticket[tid] for tid in ids if tid in by_ticket]
    if rows:
        enrich_project_names(conn, rows)
        enrich_manager_creator(conn, db_alias, rows)

    return {
        'rows': rows,
        'total': len(rows),
        'ticket_ids': ids,
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': errors,
    }


def fetch_table_max_last_modified(db_alias: str, table_name: str) -> str:
    """Latest LastModified in a BasicInfo table (for watermark seeding)."""
    cols = get_workspace_table_columns(db_alias, table_name)
    last_mod_col = _bracket_col(cols, 'LastModified')
    if not last_mod_col:
        return ''
    refs = discover_workspace_rpt_tables(db_alias)
    qualified = next((r.qualified for r in refs if r.table_name == table_name), None)
    if not qualified:
        return ''
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    sql = f'SELECT MAX(CAST(b.{last_mod_col} AS NVARCHAR(64))) FROM {qualified} b'
    with conn.cursor() as cursor:
        try:
            cursor.execute(sql)
            row = cursor.fetchone()
            return _cell(row[0]) if row else ''
        except Exception as exc:
            logger.warning('TA New max LastModified failed for %s: %s', table_name, exc)
            return ''


def fetch_modified_running_tickets(
    *,
    modified_since_by_table: dict[str, str] | None = None,
    limit_per_table: int = 500,
) -> dict[str, Any]:
    """Running BasicInfo rows changed since watermark — no queue eligibility filters."""
    source_info = get_ta_new_source_info()
    db_alias = source_info['source_db_alias']
    refs = _running_basic_refs(db_alias, list(SDM_TICKET_TYPES))
    from .views import _md_get_connection

    conn = _md_get_connection(db_alias)
    by_ticket: dict[str, dict[str, str]] = {}
    errors: list[str] = []

    for ref in refs:
        cols = get_workspace_table_columns(db_alias, ref.table_name)
        ticket_col = _bracket_col(cols, 'TicketID')
        if not ticket_col:
            continue

        since_val = (modified_since_by_table or {}).get(ref.table_name)
        since_clause, since_params = _modified_since_clause(cols, since_val)

        ticket_expr = _col_expr(cols, 'TicketID', 'ticket_id')
        last_mod_expr = _col_expr(cols, 'LastModified', 'last_modified')

        sql = (
            f'SELECT TOP ({int(limit_per_table)}) '
            f'{ticket_expr}, {last_mod_expr} '
            f'FROM {ref.qualified} b '
            f'WHERE LTRIM(RTRIM(CAST(b.{ticket_col} AS NVARCHAR(200)))) <> N\'\''
            f'{since_clause}'
        )
        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, since_params)
                col_names = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(col_names, raw_tuple))
                    ticket_id = _cell(raw.get('ticket_id'))
                    if not ticket_id:
                        continue
                    row = {
                        'ticket_id': ticket_id,
                        'last_modified': _cell(raw.get('last_modified')),
                        'source_table': ref.table_name,
                    }
                    existing = by_ticket.get(ticket_id)
                    if not existing or (row.get('last_modified') or '') > (existing.get('last_modified') or ''):
                        by_ticket[ticket_id] = row
            except Exception as exc:
                logger.warning('TA New modified-running query failed for %s: %s', ref.table_name, exc)
                errors.append(f'{ref.table_name}: {exc}')

    return {
        'rows': list(by_ticket.values()),
        'total': len(by_ticket),
        'source_db_alias': source_info['source_db_alias'],
        'errors': errors,
    }


# Backward-compatible alias for any stale imports
fetch_sdm_workspace_tickets = fetch_pickup_queue_tickets


# ---------------------------------------------------------------------------
# SFTP materialized read model
# These definitions intentionally replace the legacy RPT_* implementations
# above while preserving the public API used by views and workflow services.

def _active_imported_tickets():
    from .models import TicketAnalysisNewImportedTicket
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    batch_id = get_or_create_ta_new_config().active_batch_id
    return TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id) if batch_id else (
        TicketAnalysisNewImportedTicket.objects.none()
    )


def _imported_ticket_row(ticket) -> dict[str, Any]:
    row = ticket.to_row_dict()
    row['request_type'] = ticket.request_type
    return row


def _apply_imported_request_type_filter(qs, batch_id: str, request_type: str):
    """Match request label or form option id stored in imported_ticket.request_type."""
    from django.db.models import Q

    from .ticket_analysis_new_form_options import get_form_option_labels

    req = (request_type or '').strip()
    if not req:
        return qs
    clause = Q(request_type__iexact=req) | Q(request_type__icontains=req)
    labels = get_form_option_labels(batch_id=batch_id) if batch_id else {}
    req_cf = req.casefold()
    for opt_id, label in labels.items():
        lbl = (label or '').strip()
        if not lbl and not opt_id:
            continue
        if opt_id == req or lbl.casefold() == req_cf:
            clause |= Q(request_type__iexact=opt_id) | Q(request_type__iexact=lbl)
    return qs.filter(clause)


def fetch_pickup_queue_tickets(
    *,
    user: AbstractBaseUser | None,
    search: str = '',
    ticket_types: list[str] | None = None,
    limit_per_table: int | None = None,
    for_sync: bool = False,
    modified_since_by_table: dict[str, str] | None = None,
    exclude_assigned_pickups: bool = True,
    full_sync: bool = False,
) -> dict[str, Any]:
    del user, for_sync, modified_since_by_table, full_sync
    from django.db.models import Q
    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    source_info = get_ta_new_source_info()
    qs = _active_imported_tickets().filter(queue_eligible=True)
    types = _normalize_types(ticket_types)
    if ticket_types:
        qs = qs.filter(ticket_type__in=types)
    needle = (search or '').strip()
    if needle:
        qs = qs.filter(Q(ticket_id__icontains=needle) | Q(title__icontains=needle))
    if exclude_assigned_pickups:
        assigned = active_pickup_ticket_ids()
        if assigned:
            qs = qs.exclude(ticket_id__in=assigned)
    limit = int(limit_per_table or PICKUP_QUEUE_FULL_SYNC_LIMIT_PER_TABLE)
    rows = [_imported_ticket_row(item) for item in qs.order_by('-last_modified_at', '-ticket_id')[:limit]]
    return {
        'rows': rows,
        'total': len(rows),
        'ticket_types': types,
        **source_info,
        'sdm_db': source_info['catalog_name'],
        'errors': [],
    }


def search_ticket_family_tickets(
    *,
    search: str = '',
    pickup_ticket_id: str = '',
    limit_per_table: int = 300,
) -> dict[str, Any]:
    from django.db.models import Q

    source_info = get_ta_new_source_info()
    pickup = normalize_ticket_id(pickup_ticket_id)
    needle = (search or '').strip()
    qs = _active_imported_tickets()
    if not needle and pickup:
        picked = qs.filter(ticket_id=pickup).first()
        needle = picked.title if picked else ''
    if needle:
        qs = qs.filter(Q(title__icontains=needle) | Q(ticket_id__iexact=pickup))
    elif pickup:
        qs = qs.filter(ticket_id=pickup)
    else:
        qs = qs.none()
    rows = [
        _imported_ticket_row(item)
        for item in qs.order_by('-last_modified_at', '-ticket_id')[: int(limit_per_table)]
    ]
    return {
        'rows': rows,
        'total': len(rows),
        'search': needle,
        'pickup_ticket_id': pickup,
        'family_title': needle,
        **source_info,
        'sdm_db': source_info['catalog_name'],
        'errors': [],
    }


def _normalize_status_buckets(status_buckets: list[str] | None) -> list[str]:
    allowed = {s.casefold(): s for s in SDM_ALL_STATUSES}
    if not status_buckets:
        return list(SDM_ALL_STATUSES)
    out: list[str] = []
    for raw in status_buckets:
        key = (raw or '').strip().casefold()
        if key in allowed and allowed[key] not in out:
            out.append(allowed[key])
    return out or list(SDM_ALL_STATUSES)


def fetch_all_status_tickets(
    *,
    search: str = '',
    ticket_types: list[str] | None = None,
    request_type: str = '',
    status_buckets: list[str] | None = None,
    date_preset: str = '',
    date_from: str = '',
    date_to: str = '',
    limit_per_table: int = 2000,
    max_total: int | None = None,
    tag_filters: list | None = None,
) -> dict[str, Any]:
    from django.db.models import Q
    from .ticket_analysis_activity import apply_tag_filters_to_imported_qs, resolve_activity_date_range
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    source_info = get_ta_new_source_info()
    batch_id = get_or_create_ta_new_config().active_batch_id or ''
    use_mat = batch_id and not (request_type or '').strip() and not tag_filters
    use_mat = use_mat and not (date_preset or date_from or date_to)
    if use_mat:
        try:
            from .ticket_analysis_new_page_materialize import (
                MAT_WORKFLOW,
                materialized_workflow_rows,
            )

            mat_rows = materialized_workflow_rows(
                batch_id,
                search=search,
                ticket_types=ticket_types if ticket_types else None,
                status_buckets=status_buckets,
                limit=int(max_total if max_total is not None else (limit_per_table * 8)),
            )
            if mat_rows:
                rows = []
                for raw in mat_rows:
                    tid = normalize_ticket_id(raw.get('ticket_id') or '')
                    if not tid:
                        continue
                    rows.append({
                        'ticket_id': tid,
                        'process_id': (raw.get('process_id') or '').strip(),
                        'title': (raw.get('title') or '').strip(),
                        'manager': (raw.get('manager') or '—').strip() or '—',
                        'creator': (raw.get('creator') or '—').strip() or '—',
                        'project_name': '',
                        'assignee': (raw.get('current_participant') or '').strip(),
                        'ticket_type': (raw.get('ticket_type') or '').strip(),
                        'status_bucket': (raw.get('status_bucket') or 'Running').strip(),
                        'source_table': (raw.get('source_table') or '').strip(),
                        'request_type': '',
                        'last_modified': (raw.get('create_date_text') or '').strip(),
                        'last_modified_at': raw.get('create_date_gregorian'),
                    })
                if rows:
                    record_map = lookup_ta_record_ids_map([r['ticket_id'] for r in rows])
                    for row in rows:
                        row['record_id'] = record_map.get(normalize_ticket_id(row['ticket_id']))
                    return {
                        'rows': rows,
                        'total': len(rows),
                        'returned': len(rows),
                        'truncated': False,
                        'search': (search or '').strip(),
                        'ticket_types': list(ticket_types or []),
                        'ticket_types_filter_active': bool(ticket_types),
                        'request_type': (request_type or '').strip(),
                        'status_buckets': _normalize_status_buckets(status_buckets),
                        'preset': date_preset,
                        'date_from': date_from,
                        'date_to': date_to,
                        **source_info,
                        'errors': [],
                        'from_materialized': True,
                        'materialized_table': MAT_WORKFLOW,
                    }
        except Exception:
            logger.exception('Workflow materialized read failed; using imported tickets')

    qs = _active_imported_tickets()
    types_filter_active = bool(ticket_types)
    types = _normalize_types(ticket_types) if types_filter_active else list(SDM_TICKET_TYPES)
    if types_filter_active:
        qs = qs.filter(ticket_type__in=types)
    statuses = _normalize_status_buckets(status_buckets)
    qs = qs.filter(status_bucket__in=statuses)
    needle = (search or '').strip()
    if needle:
        qs = qs.filter(Q(ticket_id__icontains=needle) | Q(title__icontains=needle))
    req_type = (request_type or '').strip()
    if req_type:
        qs = _apply_imported_request_type_filter(qs, batch_id, req_type)
    qs = apply_tag_filters_to_imported_qs(qs, tag_filters)
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(date_preset, date_from, date_to)
    if start_dt or end_dt:
        from django.db.models.functions import Coalesce

        qs = qs.annotate(
            _effective_last_modified=Coalesce(
                'last_modified_at',
                'created_at_source',
                'closed_at_source',
            ),
        )
        if start_dt:
            qs = qs.filter(_effective_last_modified__gte=start_dt)
        if end_dt:
            qs = qs.filter(_effective_last_modified__lte=end_dt)
    cap = int(max_total if max_total is not None else (limit_per_table * max(1, len(types))))
    cap = max(cap, 1)
    ordered = qs.order_by('-last_modified_at', '-ticket_id')
    materialized = list(ordered[: cap + 1])
    truncated = len(materialized) > cap
    if truncated:
        materialized = materialized[:cap]
    rows = [_imported_ticket_row(item) for item in materialized]
    if rows:
        record_map = lookup_ta_record_ids_map([r['ticket_id'] for r in rows])
        for row in rows:
            row['record_id'] = record_map.get(normalize_ticket_id(row['ticket_id']))
    if not truncated:
        total_out = len(rows)
    else:
        # Avoid full-table COUNT on large SFTP batches (common source of gateway 502).
        total_out = cap + 1
    return {
        'rows': rows,
        'total': total_out,
        'returned': len(rows),
        'truncated': bool(truncated),
        'search': needle,
        'ticket_types': types if types_filter_active else [],
        'ticket_types_filter_active': types_filter_active,
        'request_type': req_type,
        'status_buckets': statuses,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        **source_info,
        'errors': [],
    }


def fetch_tickets_by_ids(
    ticket_ids: list[str],
    *,
    search: str = '',
    limit_per_table: int = 500,
) -> dict[str, Any]:
    from django.db.models import Q

    ids = [normalize_ticket_id(value) for value in ticket_ids if normalize_ticket_id(value)]
    source_info = get_ta_new_source_info()
    qs = _active_imported_tickets().filter(ticket_id__in=ids)
    needle = (search or '').strip()
    if needle:
        qs = qs.filter(Q(ticket_id__icontains=needle) | Q(title__icontains=needle))
    by_id = {item.ticket_id: _imported_ticket_row(item) for item in qs[: int(limit_per_table)]}
    rows = [by_id[ticket_id] for ticket_id in ids if ticket_id in by_id]
    return {
        'rows': rows,
        'total': len(rows),
        'ticket_ids': ids,
        **source_info,
        'sdm_db': source_info['catalog_name'],
        'errors': [],
    }


def fetch_modified_running_tickets(
    *,
    modified_since_by_table: dict[str, str] | None = None,
    limit_per_table: int = 500,
) -> dict[str, Any]:
    del modified_since_by_table
    rows = [
        {
            'ticket_id': item.ticket_id,
            'last_modified': item.last_modified,
            'source_table': item.source_table,
        }
        for item in _active_imported_tickets().filter(
            status_bucket='Running',
        ).order_by('-last_modified_at')[: int(limit_per_table)]
    ]
    return {'rows': rows, 'total': len(rows), **get_ta_new_source_info(), 'errors': []}


def fetch_table_max_last_modified(db_alias: str, table_name: str) -> str:
    del db_alias
    item = _active_imported_tickets().filter(
        source_table=table_name,
    ).order_by('-last_modified_at').only('last_modified').first()
    return item.last_modified if item else ''


fetch_sdm_workspace_tickets = fetch_pickup_queue_tickets
