"""Execute visual join definitions over TicketAnalysisNewRawRow (active SFTP batch)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any, Iterable

from django.db.models import Q
from django.utils.dateparse import parse_datetime

from .models import TicketAnalysisNewImportRun, TicketAnalysisNewRawRow, TicketAnalysisNewSourceFile
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_import import SOURCE_ORDER, TYPE_SOURCES, _ticket_type
from .ticket_analysis_new_encoding import normalize_csv_column_name, normalize_display_text, payload_get
from .ticket_analysis_new_form_options import (
    display_project_name,
    get_form_option_labels,
    resolve_project_raw_value,
)
from .ticket_analysis_new_form_options import _is_option_id  # noqa: SLF001 — shared SDM option-id rule
from .ticket_analysis_new_source import get_or_create_ta_new_config

JOIN_INNER = 'inner'
JOIN_LEFT = 'left'

PAGE_COLUMN_SLOTS: dict[str, list[dict[str, Any]]] = {
    'all_tickets': [
        {'key': 'ticket_id', 'label': 'Ticket ID', 'required': True},
        {'key': 'title', 'label': 'Title', 'required': True},
        {'key': 'manager', 'label': 'Manager', 'required': False},
        {'key': 'creator', 'label': 'Creator', 'required': False},
        {'key': 'created_at_display', 'label': 'Create Date (Gregorian)', 'required': False},
        {'key': 'created_at_jalali', 'label': 'Create Date (Shamsi)', 'required': False},
        {'key': 'pickup', 'label': 'PickUp', 'required': False},
    ],
    'actions_logs': [
        {'key': 'ticket_id', 'label': 'Ticket ID', 'required': True},
        {'key': 'title', 'label': 'Title', 'required': True},
        {'key': 'assignee', 'label': 'Assignee', 'required': False},
        {'key': 'manager', 'label': 'Manager', 'required': False},
        {'key': 'creator', 'label': 'Creator', 'required': False},
        {'key': 'project_name', 'label': 'Project', 'required': False},
    ],
    'workflow_tickets': [
        {'key': 'ticket_id', 'label': 'Ticket ID', 'required': True},
        {'key': 'title', 'label': 'Title', 'required': True},
        {'key': 'status_bucket', 'label': 'Status', 'required': False},
        {'key': 'ticket_type', 'label': 'Type', 'required': False},
        {'key': 'last_modified', 'label': 'Last modified', 'required': False},
    ],
    'custom_report': [],
}


def _wf_spec_for_source(source_name: str) -> dict[str, Any]:
    from .ticket_analysis_new_datasource_registry import get_type_source_spec

    key = source_display_name(normalize_source_name(source_name))
    return dict(get_type_source_spec(key) or {})


def _coalesce_project_from_joins(
    defn: dict[str, Any],
    join_tags: list[str],
    joined_row: dict[str, str],
    merged: dict[str, Any],
    *,
    batch_id: str,
) -> str:
    """Same column order as SFTP import (CNRPROJECTNAME_, LIST_, CUSTOM_, …)."""
    form_options = get_form_option_labels(batch_id=batch_id)
    title = _cell_text(joined_row.get('TITLE') or merged.get('TITLE'))
    for join_index, join in enumerate(defn.get('joins') or []):
        src = normalize_source_name(join.get('source') or '')
        if not src:
            continue
        spec = _wf_spec_for_source(src)
        project_cols = tuple(spec.get('project') or ())
        if not project_cols:
            continue
        tag = join_tags[join_index] if join_index < len(join_tags) else src
        for col in project_cols:
            col_id = f'{tag}.{col}'
            raw = joined_row.get(col_id) or merged.get(col)
            resolved = resolve_project_raw_value(raw, form_options, title=title)
            if resolved:
                return resolved
    return ''


def _coalesce_request_from_joins(
    defn: dict[str, Any],
    join_tags: list[str],
    joined_row: dict[str, str],
    merged: dict[str, Any],
    *,
    batch_id: str,
) -> str:
    form_options = get_form_option_labels(batch_id=batch_id)
    for join_index, join in enumerate(defn.get('joins') or []):
        src = normalize_source_name(join.get('source') or '')
        if not src:
            continue
        spec = _wf_spec_for_source(src)
        request_cols = tuple(spec.get('request') or ())
        if not request_cols:
            continue
        tag = join_tags[join_index] if join_index < len(join_tags) else src
        for col in request_cols:
            raw = joined_row.get(f'{tag}.{col}') or merged.get(col)
            text = _cell_text(raw)
            if not text:
                continue
            if form_options and text in form_options:
                return form_options[text]
            if _is_option_id(text):
                mapped = form_options.get(text, '')
                if mapped:
                    return mapped
                continue
            return text
    return ''


def _parse_last_modified_value(text: str) -> datetime | None:
    raw = (text or '').strip()
    if not raw:
        return None
    parsed = parse_datetime(raw.replace('Z', '+00:00'))
    if parsed:
        return parsed
    for fmt, width in (
        ('%Y-%m-%d %H:%M:%S.%f', 26),
        ('%Y-%m-%d %H:%M:%S', 19),
        ('%Y-%m-%d', 10),
    ):
        try:
            return datetime.strptime(raw[:width], fmt)
        except ValueError:
            continue
    return None


def _row_last_modified(
    row_dict: dict[str, Any],
    joined_row: dict[str, str],
    merged: dict[str, Any],
) -> datetime | None:
    if row_dict.get('last_modified'):
        dt = _parse_last_modified_value(str(row_dict['last_modified']))
        if dt:
            return dt
    for key in ('LASTUPDATETIME', 'CREATE_DATE', 'CREATETIME'):
        for source in (joined_row, merged):
            dt = _parse_last_modified_value(str(source.get(key) or ''))
            if dt:
                return dt
    return None


def _parse_filter_date(value: Any, *, end_of_day: bool = False) -> datetime | None:
    if value is None or value == '':
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        dt = datetime.combine(value, datetime.max.time() if end_of_day else datetime.min.time())
        return dt.replace(microsecond=0)
    text = str(value).strip()
    if not text:
        return None
    parsed = parse_datetime(text)
    if parsed:
        return parsed
    try:
        d = datetime.strptime(text[:10], '%Y-%m-%d')
        if end_of_day:
            return d.replace(hour=23, minute=59, second=59)
        return d
    except ValueError:
        return None


def _projection_cell_value(
    proj: dict[str, str],
    *,
    joined_row: dict[str, str],
    merged: dict[str, Any],
    defn: dict[str, Any],
    join_tags: list[str],
    batch_id: str,
) -> str:
    key = proj['key']
    column = proj['column']
    raw = joined_row.get(column, _payload_value(merged, column))

    if key == 'project_name':
        coalesced = _coalesce_project_from_joins(defn, join_tags, joined_row, merged, batch_id=batch_id)
        if coalesced:
            return coalesced
        title = _cell_text(joined_row.get('TITLE') or merged.get('TITLE'))
        resolved = display_project_name(raw, title=title, batch_id=batch_id)
        return '' if resolved == '—' else resolved

    if key == 'manager':
        name = _coalesce_manager_display(joined_row, merged, batch_id=batch_id)
        if name:
            return name
        return _cell_text(raw) or '—'

    if key == 'ticket_type':
        order_id = joined_row.get('ORDERID') or _payload_value(merged, 'ORDERID')
        return _ticket_type(order_id)

    if key == 'request_type':
        coalesced = _coalesce_request_from_joins(
            defn, join_tags, joined_row, merged, batch_id=batch_id,
        )
        if coalesced:
            return coalesced
        text = _cell_text(raw)
        if text:
            form_options = get_form_option_labels(batch_id=batch_id)
            if form_options and text in form_options:
                return form_options[text]
            if _is_option_id(text):
                mapped = form_options.get(text, '')
                if mapped:
                    return mapped
        return text

    return _cell_text(raw)


def normalize_source_name(name: str) -> str:
    text = (name or '').strip()
    if text.lower().endswith('.csv'):
        return text[:-4]
    return text


def source_display_name(name: str) -> str:
    base = normalize_source_name(name)
    return f'{base}.csv'


def list_csv_sources() -> list[str]:
    return list(SOURCE_ORDER)


_RELATIONAL_LIVE_BATCH = '__relational_live__'


def _active_batch_id(explicit: str | None = None) -> str:
    batch = (explicit or get_or_create_ta_new_config().active_batch_id or '').strip()
    if batch:
        return batch
    from .ticket_analysis_new_relational import count_rows, use_relational_storage

    if use_relational_storage():
        try:
            if count_rows('NF_SYS_PROCESS') > 0:
                return _RELATIONAL_LIVE_BATCH
        except Exception:
            pass
    return ''


def get_batch_schema(batch_id: str | None = None) -> dict[str, Any]:
    """Headers per CSV source for the active (or given) import batch."""
    batch = _active_batch_id(batch_id)
    if not batch:
        return {'batch_id': '', 'sources': {}, 'message': 'No active SFTP batch.'}
    run = None
    if batch != _RELATIONAL_LIVE_BATCH:
        run = (
            TicketAnalysisNewImportRun.objects.filter(batch_id=batch, status='success')
            .order_by('-finished_at')
            .first()
        )
    sources: dict[str, list[str]] = {}
    if run:
        for sf in TicketAnalysisNewSourceFile.objects.filter(run=run).only('filename', 'header_json'):
            key = normalize_source_name(sf.filename)
            headers = [
                normalize_csv_column_name(h)
                for h in (sf.header_json or [])
                if normalize_csv_column_name(h)
            ]
            if headers:
                sources[key] = headers
    missing = [normalize_source_name(n) for n in SOURCE_ORDER if normalize_source_name(n) not in sources]
    if missing:
        from .models import TicketAnalysisNewSourceTable
        from .ticket_analysis_new_relational import list_headers, use_relational_storage

        for source_name in missing:
            if use_relational_storage():
                meta = TicketAnalysisNewSourceTable.objects.filter(source_key=source_name).first()
                if meta and meta.header_json:
                    sources[source_name] = [
                        normalize_csv_column_name(h)
                        for h in meta.header_json
                        if normalize_csv_column_name(h)
                    ]
                    continue
                headers = list_headers(source_name)
                if headers:
                    sources[source_name] = headers
                    continue
            row = (
                TicketAnalysisNewRawRow.objects.filter(batch_id=batch, source_name=source_name)
                .order_by('row_number')
                .values_list('payload', flat=True)
                .first()
            )
            if isinstance(row, dict) and row:
                sources[source_name] = [
                    normalize_csv_column_name(k)
                    for k in row.keys()
                    if normalize_csv_column_name(k)
                ]
    return {
        'batch_id': batch,
        'sources': {source_display_name(k): v for k, v in sources.items()},
    }


def _validate_definition(defn: dict[str, Any], *, require_projections: bool = True) -> dict[str, Any]:
    base = normalize_source_name(defn.get('base_source') or '')
    if not base:
        raise ValueError('Base table is required.')
    joins = defn.get('joins') or []
    if not isinstance(joins, list):
        raise ValueError('Joins must be a list.')
    projections = defn.get('projections') or []
    if not isinstance(projections, list):
        raise ValueError('projections must be a list.')
    if require_projections and not projections:
        raise ValueError('At least one output column is required.')
    page_bindings = defn.get('page_bindings') or {}
    if not isinstance(page_bindings, dict):
        raise ValueError('page_bindings must be an object.')
    from .ticket_analysis_new_view_filters import normalize_view_filters

    return {
        'base_source': base,
        'joins': joins,
        'projections': projections,
        'page_bindings': page_bindings,
        'filter_ticket_ids': defn.get('filter_ticket_ids') or [],
        'filters': normalize_view_filters(defn.get('filters')),
    }


def _payload_value(payload: dict[str, Any], column: str) -> str:
    if not payload or not column:
        return ''
    return normalize_display_text(payload_get(payload, column))


def join_lookup_keys(value: Any) -> list[str]:
    """Alternate keys for joining user ids (CREATORID, MANAGER_USER_*, user:123;)."""
    primary = normalize_display_text(value)
    keys: list[str] = []
    seen: set[str] = set()

    def add(key: str) -> None:
        text = (key or '').strip()
        if text and text not in seen:
            seen.add(text)
            keys.append(text)

    add(primary)
    lowered = primary.casefold()
    if lowered.startswith('user:'):
        add(primary.split(':', 1)[1].strip().rstrip(';'))
    if primary.isdigit():
        add(primary.lstrip('0') or '0')
        try:
            add(str(int(primary)))
        except ValueError:
            pass
    return keys


def _right_index_supports_process_scope(source: str, key_column: str) -> bool:
    src = normalize_source_name(source)
    if (key_column or '').strip().upper() == 'PROCESSID':
        return True
    wf_sources = {normalize_source_name(table) for table in TYPE_SOURCES}
    if src in wf_sources:
        return True
    if src == normalize_source_name('NF_SYS_PROCESS_RECORD.csv'):
        return True
    if src == normalize_source_name('TBL_DATASTORE.csv'):
        return True
    return False


def _iter_view_base_payloads(
    batch_id: str,
    base_source: str,
    *,
    filter_ids: set[str] | None,
    effective_types: set[str] | None,
) -> Iterable[dict[str, Any]]:
    from .ticket_analysis_new_relational import use_relational_storage
    from .ticket_analysis_new_row_store import iter_source_payloads

    if use_relational_storage():
        for payload in iter_source_payloads(batch_id, base_source):
            order_id = _payload_value(payload, 'ORDERID')
            if filter_ids:
                tid = normalize_ticket_id(order_id)
                if tid not in filter_ids:
                    continue
            row_type = _ticket_type(order_id)
            if effective_types and row_type not in effective_types:
                continue
            yield payload
        return

    base_qs = TicketAnalysisNewRawRow.objects.filter(
        batch_id=batch_id, source_name=base_source,
    ).order_by('row_number')
    if filter_ids:
        order_q = Q()
        for tid in filter_ids:
            if not tid:
                continue
            order_q |= Q(payload__ORDERID__iexact=tid) | Q(payload__ORDERID=tid)
        if order_q:
            base_qs = base_qs.filter(order_q)
    if effective_types:
        type_q = Q()
        for ttype in effective_types:
            type_q |= Q(payload__ORDERID__icontains=f'-{ttype}-')
        base_qs = base_qs.filter(type_q)
    for raw in base_qs.iterator(chunk_size=500):
        yield dict(raw.payload or {})


def _build_right_index(
    batch_id: str,
    source: str,
    key_column: str,
    *,
    scope_process_ids: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    from .ticket_analysis_new_row_store import iter_source_payloads

    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    scope = scope_process_ids if (
        scope_process_ids is not None and _right_index_supports_process_scope(source, key_column)
    ) else None
    if scope is not None and not scope:
        return {}
    for payload in iter_source_payloads(batch_id, source, process_ids=scope):
        key = _payload_value(payload, key_column)
        if not key:
            continue
        for alt in join_lookup_keys(key):
            index[alt].append(payload)
    return index


def _coalesce_manager_display(
    joined_row: dict[str, str],
    merged: dict[str, Any],
    *,
    batch_id: str,
) -> str:
    user_index = _build_right_index(batch_id, 'TBL_UM_USER', 'USER_ID')
    user_ids: list[str] = []
    for key, val in joined_row.items():
        if '.' not in key:
            continue
        col = key.split('.', 1)[1]
        if col.upper().startswith('MANAGER_USER_'):
            text = _cell_text(val)
            if text:
                user_ids.append(text)
    for key, val in (merged or {}).items():
        if str(key).upper().startswith('MANAGER_USER_'):
            text = _cell_text(val)
            if text:
                user_ids.append(text)
    for uid in user_ids:
        for lookup in join_lookup_keys(uid):
            matches = user_index.get(lookup) or []
            if not matches:
                continue
            payload = matches[0]
            return _cell_text(payload.get('FULLNAME') or payload.get('USERNAME') or uid)
    return ''


def _merge_join_row(base: dict[str, Any], joined: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(base)
    if joined:
        for k, v in joined.items():
            if k not in out or not str(out.get(k) or '').strip():
                out[k] = v
    return out


def _cell_text(value: Any) -> str:
    return normalize_display_text(value)


def join_column_prefixes(joins: list[dict[str, Any]]) -> list[str]:
    """
    Column prefix per join entry (same length as joins).
    Duplicate joins to the same CSV use TBL_X__1, TBL_X__2; a single join keeps TBL_X.
    """
    complete_counts: dict[str, int] = defaultdict(int)
    for join in joins:
        right = normalize_source_name(join.get('source') or '')
        left_key = (join.get('left_key') or '').strip()
        right_key = (join.get('right_key') or '').strip()
        if right and left_key and right_key:
            complete_counts[right] += 1
    multi = {src for src, n in complete_counts.items() if n > 1}
    occurrence: dict[str, int] = defaultdict(int)
    prefixes: list[str] = []
    for join in joins:
        right = normalize_source_name(join.get('source') or '')
        left_key = (join.get('left_key') or '').strip()
        right_key = (join.get('right_key') or '').strip()
        if not right or not left_key or not right_key:
            prefixes.append('')
            continue
        occurrence[right] += 1
        if right in multi:
            prefixes.append(f'{right}__{occurrence[right]}')
        else:
            prefixes.append(right)
    return prefixes


def _all_fields_row(
    base_payload: dict[str, Any],
    joined_tables: list[tuple[str, dict[str, Any]]],
) -> dict[str, str]:
    """Base CSV columns as-is; joined tables prefixed as TAG.COLUMN (tag from join_column_prefixes)."""
    out: dict[str, str] = {}
    for key, value in (base_payload or {}).items():
        out[str(key)] = _cell_text(value)
    for tag, payload in joined_tables:
        prefix = (tag or '').strip()
        for key, value in (payload or {}).items():
            out[f'{prefix}.{key}'] = _cell_text(value)
    return out


def sanitize_join_definitions(joins: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Drop empty / half-filled join rows (wizard noise)."""
    cleaned: list[dict[str, Any]] = []
    for join in joins or []:
        source = (join.get('source') or '').strip()
        left_key = (join.get('left_key') or '').strip()
        right_key = (join.get('right_key') or '').strip()
        if not source and not left_key and not right_key:
            continue
        if source and left_key and right_key:
            cleaned.append(dict(join))
    return cleaned


def validate_join_definitions(joins: list[dict[str, Any]], *, require_at_least_one: bool = False) -> None:
    if require_at_least_one and not joins:
        raise ValueError('Add at least one join, then choose Base key and Right key for each.')
    for index, join in enumerate(joins, start=1):
        source = normalize_source_name(join.get('source') or '')
        left_key = (join.get('left_key') or '').strip()
        right_key = (join.get('right_key') or '').strip()
        if not source:
            raise ValueError(f'Join {index}: select a right table.')
        if not left_key:
            raise ValueError(f'Join {index}: select a Base key column.')
        if not right_key:
            raise ValueError(f'Join {index}: select a Right key column.')


def join_view_column_catalog(
    definition: dict[str, Any],
    *,
    batch_id: str | None = None,
    require_join: bool = True,
) -> list[dict[str, str]]:
    """
    Column ids available after base + configured joins (same shape as join preview rows).
    Base columns use CSV names; joined tables use SOURCE.COLUMN.
    """
    defn = _validate_definition(definition, require_projections=False)
    if require_join:
        validate_join_definitions(defn['joins'], require_at_least_one=True)
    schema = get_batch_schema(batch_id)
    sources: dict[str, list[str]] = schema.get('sources') or {}
    base = defn['base_source']
    base_file = source_display_name(base)
    base_headers = sources.get(base_file) or sources.get(base) or []
    catalog: list[dict[str, str]] = []
    for header in base_headers:
        catalog.append({
            'id': header,
            'label': header,
            'group': f'Base · {base_file}',
        })
    join_tags = join_column_prefixes(defn['joins'])
    for index, join in enumerate(defn['joins'], start=1):
        right = normalize_source_name(join.get('source') or '')
        left_key = (join.get('left_key') or '').strip()
        right_key = (join.get('right_key') or '').strip()
        tag = join_tags[index - 1] if index - 1 < len(join_tags) else right
        if not right or not left_key or not right_key or not tag:
            continue
        right_file = source_display_name(right)
        for header in sources.get(right_file) or []:
            column_id = f'{tag}.{header}'
            catalog.append({
                'id': column_id,
                'label': column_id,
                'group': f'Join {index} · {right_file}',
            })
    return catalog


def validate_projection_columns(definition: dict[str, Any], *, require_join: bool = True) -> None:
    allowed = {item['id'] for item in join_view_column_catalog(definition, require_join=require_join)}
    if not allowed:
        raise ValueError('No columns available — complete Base & joins and refresh schema.')
    for index, projection in enumerate(definition.get('projections') or [], start=1):
        column = (projection.get('column') or '').strip()
        key = (projection.get('key') or '').strip()
        if not key:
            raise ValueError(f'Output column {index}: output key is required.')
        if not column:
            raise ValueError(f'Output column {index}: pick a column from the join view.')
        if column not in allowed:
            raise ValueError(f'Output column {index}: "{column}" is not in the current join view.')


def _columns_from_all_field_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    keys: set[str] = set()
    for row in rows:
        keys.update(row.keys())
    base_keys = sorted(k for k in keys if '.' not in k)
    joined_keys = sorted(k for k in keys if '.' in k)
    return [{'key': k, 'label': k} for k in base_keys + joined_keys]


def execute_view_definition(
    definition: dict[str, Any],
    *,
    batch_id: str | None = None,
    limit: int = 100,
    ticket_id_filter: Iterable[str] | None = None,
    include_all_merged_fields: bool = False,
    join_preview: bool = False,
    last_modified_from: Any = None,
    last_modified_to: Any = None,
    max_base_scan: int | None = None,
) -> dict[str, Any]:
    defn = _validate_definition(definition, require_projections=not include_all_merged_fields)
    defn = {**defn, 'joins': sanitize_join_definitions(defn.get('joins'))}
    if join_preview:
        validate_join_definitions(defn['joins'], require_at_least_one=True)
    batch = _active_batch_id(batch_id)
    if not batch:
        return {'rows': [], 'columns': [], 'total': 0, 'batch_id': '', 'truncated': False}

    base_source = defn['base_source']
    filter_ids: set[str] | None = None
    raw_filter = defn.get('filter_ticket_ids') or []
    if ticket_id_filter is not None:
        filter_ids = {normalize_ticket_id(t) for t in ticket_id_filter if normalize_ticket_id(t)}
    elif raw_filter:
        filter_ids = {normalize_ticket_id(t) for t in raw_filter if normalize_ticket_id(t)}

    from .ticket_analysis_new_view_filters import (
        build_request_filter_process_ids,
        compute_join_scope_process_ids,
        effective_ticket_type_filter,
        join_applies_to_ticket_type,
        normalize_view_filters,
        process_id_in_allowed,
        row_passes_view_filters,
    )

    norm_filters = normalize_view_filters(defn.get('filters'))
    if not last_modified_from and norm_filters.get('last_modified_from'):
        last_modified_from = norm_filters['last_modified_from']
    if not last_modified_to and norm_filters.get('last_modified_to'):
        last_modified_to = norm_filters['last_modified_to']
    lm_from = _parse_filter_date(last_modified_from, end_of_day=False)
    lm_to = _parse_filter_date(last_modified_to, end_of_day=True)

    effective_types = effective_ticket_type_filter(norm_filters)
    request_pids_by_type = build_request_filter_process_ids(batch, norm_filters['request_by_type'])
    filters_active = bool(effective_types or norm_filters['request_by_type'])
    scope_process_ids = compute_join_scope_process_ids(
        batch,
        base_source,
        filter_ids=filter_ids,
        effective_types=effective_types,
        request_pids_by_type=request_pids_by_type,
    )
    if scope_process_ids is not None and not scope_process_ids:
        return {
            'rows': [],
            'columns': [],
            'total': 0,
            'batch_id': batch,
            'truncated': False,
            'scanned_base_rows': 0,
            'applied_filters': norm_filters if filters_active else {},
            'scope_empty': True,
        }

    join_tags = join_column_prefixes(defn['joins'])
    join_indexes: list[tuple[int, dict[str, Any], dict[str, list[dict[str, Any]]]]] = []
    for join_index, join in enumerate(defn['joins']):
        right_source = normalize_source_name(join.get('source') or '')
        right_key = (join.get('right_key') or '').strip()
        left_key = (join.get('left_key') or '').strip()
        if not right_source or not right_key or not left_key:
            continue
        join_indexes.append((
            join_index,
            join,
            _build_right_index(
                batch,
                right_source,
                right_key,
                scope_process_ids=scope_process_ids,
            ),
        ))

    proj_meta = []
    for p in defn['projections']:
        key = (p.get('key') or '').strip()
        source = normalize_source_name(p.get('source') or base_source)
        column = (p.get('column') or '').strip()
        label = (p.get('label') or column or key).strip()
        if key and column:
            proj_meta.append({'key': key, 'source': source, 'column': column, 'label': label})

    columns = [{'key': p['key'], 'label': p['label']} for p in proj_meta]
    rows_out: list[dict[str, Any]] = []
    truncated = False
    found_filter_ids: set[str] = set()
    scanning_filter = filter_ids is not None and len(filter_ids) > 0
    row_limit = limit if limit > 0 else 10_000_000

    scanned_base = 0
    scan_cap = max_base_scan if max_base_scan and max_base_scan > 0 else None

    for base_payload in _iter_view_base_payloads(
        batch,
        base_source,
        filter_ids=filter_ids,
        effective_types=effective_types,
    ):
        scanned_base += 1
        if scan_cap and scanned_base > scan_cap and len(rows_out) < row_limit:
            truncated = True
            break

        base_payload = dict(base_payload or {})
        order_id = _payload_value(base_payload, 'ORDERID')
        row_type = _ticket_type(order_id)
        if effective_types and row_type not in effective_types:
            continue

        process_id = _payload_value(base_payload, 'PROCESSID')
        if row_type in request_pids_by_type:
            if not process_id_in_allowed(process_id, request_pids_by_type[row_type]):
                continue

        merged = dict(base_payload)
        joined_tables: list[tuple[str, dict[str, Any]]] = []
        skip = False
        for join_index, join, right_index in join_indexes:
            right_source = normalize_source_name(join.get('source') or '')
            if effective_types and not join_applies_to_ticket_type(right_source, row_type):
                continue
            left_key = (join.get('left_key') or '').strip()
            join_type = (join.get('join_type') or JOIN_LEFT).lower()
            tag = join_tags[join_index] if join_index < len(join_tags) else right_source
            matches: list[dict[str, Any]] = []
            for lookup in join_lookup_keys(_payload_value(merged, left_key)):
                matches = right_index.get(lookup) or []
                if matches:
                    break
            if not matches:
                if join_type == JOIN_INNER:
                    skip = True
                    break
                continue
            joined_tables.append((tag or right_source, matches[0]))
            merged = _merge_join_row(merged, matches[0])

        if skip:
            continue

        joined_row = _all_fields_row(base_payload, joined_tables)

        if filter_ids is not None:
            ticket_col = None
            for p in proj_meta:
                if p['key'] == 'ticket_id':
                    ticket_col = p
                    break
            if ticket_col:
                tid = normalize_ticket_id(
                    joined_row.get(ticket_col['column'], '')
                    or _payload_value(merged, ticket_col['column'])
                )
            else:
                tid = normalize_ticket_id(joined_row.get('ORDERID') or _payload_value(merged, 'ORDERID'))
            if tid and tid not in filter_ids:
                continue

        if filters_active and not row_passes_view_filters(
            defn=defn,
            join_tags=join_tags,
            joined_row=joined_row,
            merged=merged,
            batch_id=batch,
            filters=norm_filters,
        ):
            continue

        if lm_from or lm_to:
            lm_dt = _row_last_modified({}, joined_row, merged)
            if lm_dt is None:
                continue
            if lm_from and lm_dt < lm_from:
                continue
            if lm_to and lm_dt > lm_to:
                continue

        if include_all_merged_fields:
            row_dict = joined_row
        else:
            row_dict = {
                p['key']: _projection_cell_value(
                    p,
                    joined_row=joined_row,
                    merged=merged,
                    defn=defn,
                    join_tags=join_tags,
                    batch_id=batch,
                )
                for p in proj_meta
            }

        rows_out.append(row_dict)
        if scanning_filter:
            tid = normalize_ticket_id(
                row_dict.get('ticket_id')
                or _payload_value(merged, 'ORDERID')
                or row_dict.get('ORDERID', ''),
            )
            if tid:
                found_filter_ids.add(tid)
            if found_filter_ids >= filter_ids:
                break
            continue
        if len(rows_out) >= row_limit:
            truncated = True
            break

    if include_all_merged_fields:
        columns = _columns_from_all_field_rows(rows_out)

    return {
        'rows': rows_out,
        'columns': columns,
        'total': len(rows_out),
        'batch_id': batch,
        'truncated': truncated,
        'scanned_base_rows': scanned_base,
        'applied_filters': norm_filters if filters_active else {},
    }


def apply_page_bindings(
    page_key: str,
    definition: dict[str, Any],
    base_rows: list[dict[str, Any]],
    *,
    batch_id: str | None = None,
) -> None:
    """
    Overlay page row dicts using a published view (match on ticket_id).
    Mutates base_rows in place.
    """
    bindings = (definition or {}).get('page_bindings') or {}
    if not bindings or not base_rows:
        return
    ticket_ids = [normalize_ticket_id(r.get('ticket_id') or '') for r in base_rows]
    ticket_ids = [t for t in ticket_ids if t]
    if not ticket_ids:
        return
    executed = execute_view_definition(
        definition,
        batch_id=batch_id,
        limit=0,
        ticket_id_filter=ticket_ids,
    )
    by_tid = {
        normalize_ticket_id(row.get('ticket_id') or ''): row
        for row in executed.get('rows') or []
        if normalize_ticket_id(row.get('ticket_id') or '')
    }
    for row in base_rows:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        view_row = by_tid.get(tid)
        if not view_row:
            continue
        for page_field, proj_key in bindings.items():
            if not proj_key:
                continue
            val = view_row.get(proj_key)
            if val is None or str(val).strip() == '':
                continue
            if page_field == 'project_name':
                resolved = display_project_name(
                    val,
                    title=row.get('title') or '',
                    batch_id=batch_id or _active_batch_id(),
                )
                row[page_field] = resolved if resolved != '—' else row.get(page_field) or '—'
            elif page_field == 'manager':
                row[page_field] = str(val).strip() or row.get(page_field) or '—'
            elif page_field in ('creator', 'assignee'):
                row[page_field] = str(val).strip() or '—'
            elif page_field == 'request_type':
                row[page_field] = str(val).strip() or row.get(page_field) or ''
            else:
                row[page_field] = val


def get_published_view_for_page(page_key: str):
    from .models import TicketAnalysisNewDataView

    return (
        TicketAnalysisNewDataView.objects.filter(page_key=page_key, is_published=True)
        .order_by('-updated_at')
        .first()
    )
