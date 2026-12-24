"""Ticket type / request-type filters for SFTP data views and reports."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from django.db.models import Q

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_form_options import get_form_option_labels
from .ticket_analysis_new_datasource_registry import get_type_source_spec
from .ticket_analysis_new_import import TYPE_SOURCES, _ticket_type
from .ticket_analysis_new_view_engine import normalize_source_name, source_display_name

# Well-known VMR request labels (form option DATASOURCEID 1015330 in typical SDM exports).
VMR_REQUEST_LABEL_HINTS = ('VM Modification', 'VM Allocation')


def list_ticket_types_for_batch(schema: dict[str, Any]) -> list[dict[str, str]]:
    """Ticket types whose WF datasource CSV exists in the active batch schema."""
    sources = schema.get('sources') or {}
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for table, spec in TYPE_SOURCES.items():
        ttype = (spec.get('type') or '').upper()
        if not ttype or ttype in seen:
            continue
        file_name = source_display_name(normalize_source_name(table))
        if file_name in sources or normalize_source_name(table) in sources:
            seen.add(ttype)
            out.append({
                'id': ttype,
                'label': ttype,
                'table': file_name,
            })
    return sorted(out, key=lambda x: x['id'])


def _table_for_ticket_type(ttype: str) -> str | None:
    want = (ttype or '').upper()
    for table, spec in TYPE_SOURCES.items():
        if (spec.get('type') or '').upper() == want:
            return normalize_source_name(table)
    return None


def _request_values_from_row(payload: dict[str, Any], request_cols: tuple[str, ...]) -> list[str]:
    values: list[str] = []
    for col in request_cols:
        raw = payload.get(col)
        if raw is None:
            continue
        text = str(raw).strip()
        if text:
            values.append(text)
    return values


def discover_request_type_options(
    *,
    batch_id: str,
    ticket_types: list[str],
    schema: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, str]]]:
    """
    Request-type choices per ticket type from batch WF rows + form option labels.
    Returns { 'VMR': [{'id': '61585850', 'label': 'VM Allocation'}, ...], ... }.
    """
    from .ticket_analysis_new_view_engine import get_batch_schema

    if not batch_id:
        return {}
    if schema is None:
        schema = get_batch_schema(batch_id)
    form_options = get_form_option_labels(batch_id=batch_id)
    label_to_ids: dict[str, list[str]] = defaultdict(list)
    for opt_id, label in form_options.items():
        label_to_ids[label.strip()].append(opt_id)

    selected = [(t or '').upper() for t in ticket_types if (t or '').strip()]
    if not selected:
        selected = [item['id'] for item in list_ticket_types_for_batch(schema)]

    result: dict[str, list[dict[str, str]]] = {}
    for ttype in selected:
        table = _table_for_ticket_type(ttype)
        if not table:
            continue
        spec = get_type_source_spec(source_display_name(table)) or {}
        request_cols = tuple(spec.get('request') or ())
        if not request_cols:
            continue

        seen_ids: set[str] = set()
        options: list[dict[str, str]] = []

        def add_option(opt_id: str, label: str) -> None:
            oid = (opt_id or '').strip()
            lbl = (label or '').strip()
            if not lbl and oid and oid in form_options:
                lbl = form_options[oid]
            if not lbl and not oid:
                return
            key = oid or lbl
            if key in seen_ids:
                return
            seen_ids.add(key)
            options.append({'id': oid or lbl, 'label': lbl or oid})

        if ttype == 'VMR':
            for hint in VMR_REQUEST_LABEL_HINTS:
                for oid in label_to_ids.get(hint, []):
                    add_option(oid, hint)
                if hint not in {o['label'] for o in options}:
                    add_option(hint, hint)

        from .ticket_analysis_new_row_store import iter_source_payloads

        value_counts: dict[str, int] = defaultdict(int)
        for payload in iter_source_payloads(batch_id, table):
            for val in _request_values_from_row(payload, request_cols):
                value_counts[val] += 1

        for val, _count in sorted(value_counts.items(), key=lambda x: (-x[1], x[0])):
            if val in form_options:
                add_option(val, form_options[val])
            else:
                add_option(val, val)

        options.sort(key=lambda o: (o['label'].casefold(), o['id']))
        result[ttype] = options
    return result


def normalize_view_filters(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {
            'ticket_types': [],
            'request_by_type': {},
            'last_modified_from': '',
            'last_modified_to': '',
        }
    ticket_types = [
        str(t).strip().upper()
        for t in (raw.get('ticket_types') or [])
        if str(t).strip()
    ]
    request_by_type: dict[str, list[str]] = {}
    rbt = raw.get('request_by_type')
    if isinstance(rbt, dict):
        for key, vals in rbt.items():
            tkey = str(key).strip().upper()
            if not tkey:
                continue
            ids = [str(v).strip() for v in (vals or []) if str(v).strip()]
            if ids:
                request_by_type[tkey] = ids
    lm_from = str(raw.get('last_modified_from') or '').strip()[:10]
    lm_to = str(raw.get('last_modified_to') or '').strip()[:10]
    return {
        'ticket_types': ticket_types,
        'request_by_type': request_by_type,
        'last_modified_from': lm_from,
        'last_modified_to': lm_to,
    }


def effective_ticket_type_filter(normalized: dict[str, Any]) -> set[str]:
    types = set(normalized.get('ticket_types') or [])
    for ttype, reqs in (normalized.get('request_by_type') or {}).items():
        if reqs:
            types.add(str(ttype).strip().upper())
    return {t for t in types if t}


def _request_value_matches(
    value: str,
    selected: list[str],
    form_options: dict[str, str],
) -> bool:
    text = (value or '').strip()
    if not text:
        return False
    tokens = {text, text.casefold()}
    if text in form_options:
        lbl = form_options[text]
        tokens.add(lbl)
        tokens.add(lbl.casefold())
    for req in selected:
        req = (req or '').strip()
        if not req:
            continue
        if req in tokens or req.casefold() in tokens:
            return True
        if req in form_options:
            lbl = form_options[req]
            if lbl in tokens or lbl.casefold() in tokens:
                return True
        if form_options.get(text, '').casefold() == req.casefold():
            return True
    return False


def compute_join_scope_process_ids(
    batch_id: str,
    base_source: str,
    *,
    filter_ids: set[str] | None,
    effective_types: set[str],
    request_pids_by_type: dict[str, set[str]],
    max_scan: int = 300_000,
) -> set[str] | None:
    """
    When report/view filters narrow ticket types or requests, restrict join indexes
    to matching PROCESSIDs instead of loading every WF row (prevents HTTP 502/timeouts).
    Returns None when no scope restriction applies.
    """
    from .ticket_analysis_new_import import _ticket_type
    from .ticket_analysis_new_view_engine import (
        _iter_view_base_payloads,
        join_lookup_keys,
        normalize_source_name,
    )

    if not (effective_types or filter_ids or request_pids_by_type):
        return None

    base = normalize_source_name(base_source)
    pids: set[str] = set()
    scanned = 0

    for payload in _iter_view_base_payloads(
        batch_id,
        base,
        filter_ids=filter_ids,
        effective_types=effective_types,
    ):
        scanned += 1
        if scanned > max_scan:
            break
        order_id = str(payload.get('ORDERID') or '').strip()
        tid = normalize_ticket_id(order_id)
        row_type = _ticket_type(tid)
        if effective_types and row_type not in effective_types:
            continue
        pid = str(payload.get('PROCESSID') or '').strip()
        if not pid:
            continue
        if row_type in request_pids_by_type:
            if not process_id_in_allowed(pid, request_pids_by_type[row_type]):
                continue
        for key in join_lookup_keys(pid):
            pids.add(key)
    return pids


def build_request_filter_process_ids(
    batch_id: str,
    request_by_type: dict[str, list[str]],
) -> dict[str, set[str]]:
    from .ticket_analysis_new_row_store import iter_source_payloads
    from .ticket_analysis_new_view_engine import join_lookup_keys

    if not (batch_id or '').strip() or not request_by_type:
        return {}
    form_options = get_form_option_labels(batch_id=batch_id)
    out: dict[str, set[str]] = {}
    for ttype, selected in request_by_type.items():
        if not selected:
            continue
        tkey = str(ttype).strip().upper()
        table = _table_for_ticket_type(tkey)
        if not table:
            continue
        spec = get_type_source_spec(source_display_name(table)) or {}
        request_cols = tuple(spec.get('request') or ())
        if not request_cols:
            continue
        pids: set[str] = set()
        for payload in iter_source_payloads(batch_id, table):
            pid = str(payload.get('PROCESSID') or '').strip()
            if not pid:
                continue
            matched = False
            for val in _request_values_from_row(payload, request_cols):
                if _request_value_matches(val, selected, form_options):
                    matched = True
                    break
            if matched:
                for key in join_lookup_keys(pid):
                    pids.add(key)
        out[tkey] = pids
    return out


def join_applies_to_ticket_type(source_name: str, ticket_type: str) -> bool:
    src = normalize_source_name(source_name)
    if src == 'TBL_UM_USER':
        return True
    spec = get_type_source_spec(source_display_name(src)) or {}
    if not spec:
        return True
    return (spec.get('type') or '').upper() == (ticket_type or '').upper()


def process_id_in_allowed(process_id: str, allowed: set[str]) -> bool:
    if not allowed:
        return True
    from .ticket_analysis_new_view_engine import join_lookup_keys

    for key in join_lookup_keys(process_id):
        if key in allowed:
            return True
    return False


def row_request_match_values(
    *,
    defn: dict[str, Any],
    join_tags: list[str],
    joined_row: dict[str, str],
    merged: dict[str, Any],
    batch_id: str,
) -> set[str]:
    """Option ids and labels (casefold) present on this row for request-type filtering."""
    from .ticket_analysis_new_view_engine import _coalesce_request_from_joins

    form_options = get_form_option_labels(batch_id=batch_id) if (batch_id or '').strip() else {}
    tokens: set[str] = set()

    def add_token(text: str) -> None:
        t = (text or '').strip()
        if not t:
            return
        tokens.add(t)
        tokens.add(t.casefold())
        if t in form_options:
            lbl = form_options[t]
            tokens.add(lbl)
            tokens.add(lbl.casefold())

    coalesced = ''
    if (batch_id or '').strip():
        coalesced = _coalesce_request_from_joins(
            defn, join_tags, joined_row, merged, batch_id=batch_id,
        )
    if coalesced:
        add_token(coalesced)

    for join_index, join in enumerate(defn.get('joins') or []):
        src = normalize_source_name(join.get('source') or '')
        spec = get_type_source_spec(source_display_name(src)) or {}
        request_cols = tuple(spec.get('request') or ())
        if not request_cols:
            continue
        tag = join_tags[join_index] if join_index < len(join_tags) else src
        for col in request_cols:
            for raw in (
                joined_row.get(f'{tag}.{col}'),
                merged.get(col),
            ):
                if raw is None:
                    continue
                text = str(raw).strip()
                if text:
                    add_token(text)
                    if text in form_options:
                        add_token(form_options[text])

    return tokens


def row_passes_view_filters(
    *,
    defn: dict[str, Any],
    join_tags: list[str],
    joined_row: dict[str, str],
    merged: dict[str, Any],
    batch_id: str,
    filters: dict[str, Any],
) -> bool:
    normalized = normalize_view_filters(filters)
    type_filter = effective_ticket_type_filter(normalized)
    request_by_type = normalized['request_by_type']

    order_id = joined_row.get('ORDERID') or str(merged.get('ORDERID') or '')
    ttype = _ticket_type(order_id)

    if type_filter and ttype not in type_filter:
        return False

    selected_requests = request_by_type.get(ttype) or []
    if not selected_requests:
        return True

    row_tokens = row_request_match_values(
        defn=defn,
        join_tags=join_tags,
        joined_row=joined_row,
        merged=merged,
        batch_id=batch_id,
    )
    form_options = get_form_option_labels(batch_id=batch_id) if (batch_id or '').strip() else {}
    for req in selected_requests:
        req = req.strip()
        if not req:
            continue
        if req in row_tokens or req.casefold() in row_tokens:
            return True
        if req in form_options:
            lbl = form_options[req]
            if lbl in row_tokens or lbl.casefold() in row_tokens:
                return True
        for opt_id, lbl in form_options.items():
            if lbl.casefold() == req.casefold() and (
                opt_id in row_tokens or opt_id.casefold() in row_tokens
                or lbl in row_tokens or lbl.casefold() in row_tokens
            ):
                return True
    return False
