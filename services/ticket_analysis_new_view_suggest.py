"""Heuristic join/column suggestions for the SFTP Data View wizard."""

from __future__ import annotations



from typing import Any



from .ticket_analysis_new_encoding import normalize_csv_column_name
from .ticket_analysis_new_import import TYPE_SOURCES

from .ticket_analysis_new_view_engine import (

    get_batch_schema,

    join_column_prefixes,

    normalize_source_name,

    source_display_name,

)



DEFAULT_BASE = 'NF_SYS_PROCESS.csv'



SEMANTIC_GOALS: list[dict[str, Any]] = [

    {'id': 'ticket_id', 'label': 'Ticket ID', 'hint': 'ORDERID on NF_SYS_PROCESS'},

    {'id': 'title', 'label': 'Title', 'hint': 'TITLE (+ type-specific title on WF datasources)'},

    {'id': 'create_date', 'label': 'Create date', 'hint': 'CREATETIME'},

    {'id': 'process_id', 'label': 'Process ID', 'hint': 'PROCESSID'},

    {'id': 'last_modified', 'label': 'Last modified', 'hint': 'LASTUPDATETIME'},

    {'id': 'status', 'label': 'Status', 'hint': 'PROCESSSTATUS'},

    {'id': 'creator', 'label': 'Creator (display name)', 'hint': 'CREATORID → TBL_UM_USER'},

    {'id': 'creator_id', 'label': 'Creator ID', 'hint': 'CREATORID'},

    {'id': 'manager', 'label': 'Manager (display name)', 'hint': 'MANAGER_USER_* on WF row → user name'},

    {'id': 'assignee', 'label': 'Assignee / participant', 'hint': 'PARTICIPANT on process'},

    {'id': 'project_name', 'label': 'Project name', 'hint': 'Project columns on NR/VMR/PMR/… datasources'},

    {'id': 'request_type', 'label': 'Request type', 'hint': 'Request columns on WF datasources'},

    {'id': 'ticket_type', 'label': 'Ticket type (NR/VMR/…)', 'hint': 'Derived from ORDERID (MCI-NR-…, MCI-VMR-…)'},

]





def _headers(schema: dict[str, Any], source_file: str) -> set[str]:

    sources = schema.get('sources') or {}

    return set(sources.get(source_file) or sources.get(normalize_source_name(source_file)) or [])





def _pick_header(headers: set[str], *candidates: str) -> str:
    if not headers:
        return ''
    by_canonical: dict[str, str] = {}
    for header in headers:
        canon = normalize_csv_column_name(header).upper()
        if canon and canon not in by_canonical:
            by_canonical[canon] = header
    for name in candidates:
        if name in headers:
            return name
        canon = normalize_csv_column_name(name).upper()
        if canon in by_canonical:
            return by_canonical[canon]
    return ''





def _join_spec(source: str, left_key: str, right_key: str, join_type: str = 'left') -> dict[str, str]:

    return {

        'source': source_display_name(source),

        'left_key': left_key,

        'right_key': right_key,

        'join_type': join_type,

    }





def _proj(key: str, column: str, label: str) -> dict[str, str]:

    return {'key': key, 'column': column, 'label': label, 'source': DEFAULT_BASE}





def _find_manager_column(headers: set[str]) -> str:
    for name in sorted(headers):
        if name.upper().startswith('MANAGER_USER_'):
            return name
    return ''


def _wf_tables_in_schema(schema: dict[str, Any], base_h: set[str]) -> list[tuple[str, set[str], dict[str, Any]]]:

    """All ticket-type datasource CSVs present in batch (NR, VMR, PMR, …)."""

    left = _pick_header(base_h, 'PROCESSID')

    if not left:

        return []

    out: list[tuple[str, set[str], dict[str, Any]]] = []

    for table in TYPE_SOURCES:

        headers = _headers(schema, table)

        if not headers:

            continue

        if not _pick_header(headers, 'PROCESSID'):

            continue

        out.append((table, headers, dict(TYPE_SOURCES[table])))

    return out





def suggest_view_definition(

    *,

    wanted: list[str],

    page_key: str = 'all_tickets',

    base_source: str = DEFAULT_BASE,

    batch_id: str | None = None,

    ticket_types: list[str] | None = None,

) -> dict[str, Any]:

    want = {w.strip() for w in wanted if (w or '').strip()}

    if not want:

        raise ValueError('Select at least one field you need (Ticket ID, Creator, …).')



    schema = get_batch_schema(batch_id)

    if not (schema.get('batch_id') or '').strip():

        raise ValueError(

            'No active SFTP import batch. Open SFTP sync, run a successful import, '

            'then click Refresh schema here.',

        )



    base = normalize_source_name(base_source or DEFAULT_BASE)

    base_file = source_display_name(base)

    base_h = _headers(schema, base_file)

    if not base_h:

        raise ValueError(

            f'No column headers for {base_file} in batch {schema.get("batch_id")}. '

            'Run SFTP sync and Refresh schema.',

        )



    joins: list[dict[str, str]] = []

    projections: list[dict[str, str]] = []

    page_bindings: dict[str, str] = {}

    notes: list[str] = []



    joined_keys: set[tuple[str, str, str]] = set()



    def find_join_index(source_csv: str, left_key: str, right_key: str) -> int | None:

        src = normalize_source_name(source_csv)

        for idx, join in enumerate(joins):

            if (

                normalize_source_name(join.get('source') or '') == src

                and (join.get('left_key') or '').strip() == left_key

                and (join.get('right_key') or '').strip() == right_key

            ):

                return idx

        return None



    def add_join(source_csv: str, left_key: str, right_key: str) -> int | None:

        src = normalize_source_name(source_csv)

        key = (src, left_key, right_key)

        if not left_key or not right_key:

            return None

        existing = find_join_index(source_csv, left_key, right_key)

        if existing is not None:

            return existing

        if key in joined_keys:

            return find_join_index(source_csv, left_key, right_key)

        joins.append(_join_spec(source_csv, left_key, right_key))

        joined_keys.add(key)

        return len(joins) - 1



    def join_col(join_index: int | None, header: str) -> str:

        if join_index is None or not header:

            return ''

        tags = join_column_prefixes(joins)

        if join_index < 0 or join_index >= len(tags) or not tags[join_index]:

            return ''

        return f'{tags[join_index]}.{header}'



    um_h = _headers(schema, 'TBL_UM_USER.csv')

    wf_tables = _wf_tables_in_schema(schema, base_h)

    scope_types = {str(t).strip().upper() for t in (ticket_types or []) if str(t).strip()}

    if scope_types:

        wf_tables = [

            item for item in wf_tables

            if (item[2].get('type') or '').upper() in scope_types

        ]

    process_left = _pick_header(base_h, 'PROCESSID')



    base_map = {

        'ticket_id': ('ORDERID', 'Ticket ID', 'ticket_id'),

        'title': ('TITLE', 'Title', 'title'),

        'create_date': ('CREATETIME', 'Create date', 'create_date'),

        'process_id': ('PROCESSID', 'Process ID', 'process_id'),

        'last_modified': ('LASTUPDATETIME', 'Last modified', 'last_modified'),

        'status': ('PROCESSSTATUS', 'Status', 'status'),

        'creator_id': ('CREATORID', 'Creator ID', 'creator_id'),

        'assignee': ('PARTICIPANT', 'Assignee', 'assignee'),

        'ticket_type': ('ORDERID', 'Ticket type', 'ticket_type'),

    }

    for sem, (col_candidates, label, bind) in base_map.items():

        if sem not in want:

            continue

        col = _pick_header(base_h, col_candidates)

        if not col:

            notes.append(f'{label}: column {col_candidates} not found on {base_file}.')

            continue

        projections.append(_proj(bind, col, label))

        if bind in {'ticket_id', 'title', 'manager', 'creator', 'project_name', 'assignee', 'last_modified'}:

            page_bindings[bind] = bind



    if 'creator' in want and um_h:

        left = _pick_header(base_h, 'CREATORID')

        right = _pick_header(um_h, 'USER_ID', 'USERID')

        if left and right:

            jidx = add_join('TBL_UM_USER.csv', left, right)

            disp = _pick_header(um_h, 'FULLNAME', 'USERNAME', 'DISPLAYNAME')

            if disp:

                col_id = join_col(jidx, disp)

                projections.append(_proj('creator', col_id, 'Creator'))

                page_bindings['creator'] = 'creator'

                notes.append(f'Creator: {base_file}.{left} → TBL_UM_USER.{right}, display {col_id}.')

            else:

                notes.append('Creator: TBL_UM_USER has no FULLNAME/USERNAME column.')

        else:

            notes.append('Creator: could not match CREATORID to TBL_UM_USER (USER_ID).')



    needs_wf = {'manager', 'project_name', 'request_type', 'title'} & want

    if needs_wf and not wf_tables:

        notes.append(

            'WF datasource: no NR/VMR/PMR/… table with PROCESSID in this batch.',

        )



    if wf_tables and process_left:

        first_wf_idx: int | None = None

        for table, headers, spec in wf_tables:

            right = _pick_header(headers, 'PROCESSID')

            idx = add_join(table, process_left, right)

            if idx is not None and first_wf_idx is None:

                first_wf_idx = idx

            notes.append(

                f'Workflow: {base_file}.{process_left} → {source_display_name(table)}.{right} (LEFT).',

            )



        tags = join_column_prefixes(joins)

        if first_wf_idx is not None:

            tag0 = tags[first_wf_idx]

            table0, headers0, spec0 = wf_tables[0]



            if 'manager' in want:

                projections.append(_proj('manager', f'{tag0}.ORDERID', 'Manager'))

                page_bindings['manager'] = 'manager'

                notes.append(

                    'Manager: resolved at runtime from MANAGER_USER_* on any joined WF row '

                    '(no extra user join — avoids Join 3 base-key errors).',

                )



            if 'project_name' in want:

                proj_cols = tuple(spec0.get('project') or ())

                pick = _pick_header(headers0, *proj_cols) if proj_cols else ''

                col = join_col(first_wf_idx, pick) if pick else f'{tag0}.ORDERID'

                projections.append(_proj('project_name', col, 'Project'))

                page_bindings['project_name'] = 'project_name'

                notes.append(

                    f'Project: runtime coalesce across all WF types ({proj_cols or "project columns"}).',

                )



            if 'request_type' in want:

                req_cols = tuple(spec0.get('request') or ())

                pick = _pick_header(headers0, *req_cols) if req_cols else ''

                col = join_col(first_wf_idx, pick) if pick else f'{tag0}.ORDERID'

                projections.append(_proj('request_type', col, 'Request type'))

                notes.append(

                    f'Request type: coalesce + option labels from TBL_FORMCONF_OPTIONS.',

                )



            if 'title' in want:

                title_cols = tuple(spec0.get('title') or ())

                title_col = _pick_header(headers0, *title_cols) if title_cols else ''

                if title_col and not any(p['key'] == 'title' for p in projections):

                    projections.append(_proj('title', f'{tag0}.{title_col}', 'Title'))

                    page_bindings['title'] = 'title'



    if not projections:

        raise ValueError(

            'No columns could be mapped from the selected fields and current batch schema. '

            'Try Refresh schema after SFTP sync, or pick different fields.',

        )



    filters: dict[str, Any] = {}

    if scope_types:

        filters['ticket_types'] = sorted(scope_types)

    definition = {

        'base_source': base_file,

        'joins': joins,

        'projections': projections,

        'page_bindings': page_bindings,

        'filters': filters,

    }



    return {

        'definition': definition,

        'notes': notes,

        'semantic_goals': [g for g in SEMANTIC_GOALS if g['id'] in want],

        'page_key': page_key,

        'batch_id': schema.get('batch_id') or '',

    }


