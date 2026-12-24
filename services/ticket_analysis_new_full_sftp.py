"""Full SFTP source payloads for Ticket Analysis New (all CSV columns + related rows)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from django.db.models import Q

from .models import TicketAnalysisNewRawRow
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_source import get_or_create_ta_new_config
from .ticket_analysis_new_view_engine import (
    _active_batch_id,
    execute_view_definition,
    get_batch_schema,
    normalize_source_name,
    source_display_name,
)
from .ticket_analysis_new_view_suggest import (
    DEFAULT_BASE,
    _headers,
    _join_spec,
    _pick_header,
    _wf_tables_in_schema,
)

# One-to-many SFTP tables keyed by PROCESSID (included under sftp_full.tables).
PROCESS_SCOPED_SOURCES = (
    'NF_SYS_PROCESS_RECORD.csv',
    'TBL_DATASTORE.csv',
)

TABLECOMPONENT_SOURCE = 'TBL_WF_TABLECOMPONENT_INFO.csv'

# Inline list payloads larger than this use on-demand API (ajax_tan_sftp_full) only.
MAX_INLINE_SFTP_ATTACH_ROWS = 350


def build_full_sftp_definition(*, batch_id: str | None = None) -> dict[str, Any]:
    """
    Join NF_SYS_PROCESS to every WF datasource in the batch (+ creator user).
    Used with include_all_merged_fields=True for lossless column output.
    """
    schema = get_batch_schema(batch_id)
    base_file = source_display_name(normalize_source_name(DEFAULT_BASE))
    base_h = _headers(schema, base_file)
    if not base_h:
        raise ValueError('NF_SYS_PROCESS is missing from the active SFTP batch.')

    joins: list[dict[str, str]] = []
    process_left = _pick_header(base_h, 'PROCESSID')

    um_h = _headers(schema, 'TBL_UM_USER.csv')
    if um_h:
        left = _pick_header(base_h, 'CREATORID')
        right = _pick_header(um_h, 'USER_ID', 'USERID')
        if left and right:
            joins.append(_join_spec('TBL_UM_USER.csv', left, right))

    if process_left:
        for table, headers, _spec in _wf_tables_in_schema(schema, base_h):
            right = _pick_header(headers, 'PROCESSID')
            if right:
                joins.append(_join_spec(table, process_left, right))

    order_col = _pick_header(base_h, 'ORDERID')
    projections: list[dict[str, str]] = []
    if order_col:
        projections.append(
            {
                'key': 'ticket_id',
                'column': order_col,
                'label': 'Ticket ID',
                'source': base_file,
            },
        )

    return {
        'base_source': base_file,
        'joins': joins,
        'projections': projections,
        'page_bindings': {},
        'filters': {},
    }


def _cell_text(value: Any) -> str:
    if value is None:
        return ''
    return str(value).strip()


def _fetch_process_scoped_tables(
    batch_id: str,
    process_ids: set[str],
) -> dict[str, dict[str, list[dict[str, str]]]]:
    """process_id -> { source_name: [payload, …] }."""
    out: dict[str, dict[str, list[dict[str, str]]]] = defaultdict(lambda: defaultdict(list))
    if not batch_id or not process_ids:
        return out

    pid_list = [p for p in process_ids if p]
    chunk = 400
    for source in PROCESS_SCOPED_SOURCES:
        src = normalize_source_name(source)
        for offset in range(0, len(pid_list), chunk):
            slice_ids = pid_list[offset : offset + chunk]
            q = Q()
            for pid in slice_ids:
                q |= Q(payload__PROCESSID=pid) | Q(payload__PROCESSID__iexact=pid)
            for payload in (
                TicketAnalysisNewRawRow.objects.filter(batch_id=batch_id, source_name=src)
                .filter(q)
                .values_list('payload', flat=True)
                .iterator(chunk_size=500)
            ):
                if not isinstance(payload, dict):
                    continue
                pid = _cell_text(payload.get('PROCESSID'))
                if not pid:
                    continue
                row = {str(k): _cell_text(v) for k, v in payload.items()}
                out[pid][src].append(row)

    datastore_ids: set[str] = set()
    for pid in process_ids:
        for row in out.get(pid, {}).get(normalize_source_name('TBL_DATASTORE.csv'), []):
            ds_id = _cell_text(row.get('ID'))
            if ds_id:
                datastore_ids.add(ds_id)

    if datastore_ids:
        tc_src = normalize_source_name(TABLECOMPONENT_SOURCE)
        ds_list = list(datastore_ids)
        for offset in range(0, len(ds_list), chunk):
            slice_ids = ds_list[offset : offset + chunk]
            q = Q()
            for ds_id in slice_ids:
                q |= Q(payload__DATASTORE_ID=ds_id) | Q(payload__DATASTORE_ID__iexact=ds_id)
            for payload in (
                TicketAnalysisNewRawRow.objects.filter(batch_id=batch_id, source_name=tc_src)
                .filter(q)
                .values_list('payload', flat=True)
                .iterator(chunk_size=500)
            ):
                if not isinstance(payload, dict):
                    continue
                ds_id = _cell_text(payload.get('DATASTORE_ID'))
                if not ds_id:
                    continue
                row = {str(k): _cell_text(v) for k, v in payload.items()}
                for pid in process_ids:
                    for ds_row in out.get(pid, {}).get(normalize_source_name('TBL_DATASTORE.csv'), []):
                        if _cell_text(ds_row.get('ID')) == ds_id:
                            out[pid][tc_src].append(row)
                            break

    return out


def fetch_full_sftp_by_ticket_ids(
    ticket_ids: list[str],
    *,
    batch_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Return ticket_id -> sftp_full bundle:
      merged: flat join columns (base + prefixed WF/user fields)
      tables: ancillary one-to-many CSV rows by source name
      process_id: matched PROCESSID when known
    """
    ids = [normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)]
    if not ids:
        return {}

    batch = (batch_id or _active_batch_id() or '').strip()
    if not batch:
        return {}

    defn = build_full_sftp_definition(batch_id=batch)
    executed = execute_view_definition(
        defn,
        batch_id=batch,
        limit=0,
        ticket_id_filter=ids,
        include_all_merged_fields=True,
    )
    merged_by_tid: dict[str, dict[str, Any]] = {}
    process_by_tid: dict[str, str] = {}
    for row in executed.get('rows') or []:
        tid = normalize_ticket_id(row.get('ticket_id') or row.get('ORDERID') or '')
        if not tid:
            continue
        merged_by_tid[tid] = dict(row)
        pid = _cell_text(row.get('PROCESSID'))
        if pid:
            process_by_tid[tid] = pid

    process_ids = {p for p in process_by_tid.values() if p}
    scoped = _fetch_process_scoped_tables(batch, process_ids)

    out: dict[str, dict[str, Any]] = {}
    for tid in ids:
        merged = merged_by_tid.get(tid) or {}
        pid = process_by_tid.get(tid) or _cell_text(merged.get('PROCESSID'))
        tables = dict(scoped.get(pid, {})) if pid else {}
        out[tid] = {
            'merged': merged,
            'tables': tables,
            'process_id': pid,
            'batch_id': batch,
        }
    return out


def attach_full_sftp_to_rows(
    rows: list[dict[str, Any]],
    *,
    batch_id: str | None = None,
    ticket_id_key: str = 'ticket_id',
) -> None:
    """Mutates rows in place, adding sftp_full when batch data exists."""
    if not rows:
        return
    batch = (batch_id or get_or_create_ta_new_config().active_batch_id or '').strip()
    if not batch:
        return
    ticket_ids = [
        normalize_ticket_id(r.get(ticket_id_key) or '')
        for r in rows
        if normalize_ticket_id(r.get(ticket_id_key) or '')
    ]
    if not ticket_ids:
        return
    if len(ticket_ids) > MAX_INLINE_SFTP_ATTACH_ROWS:
        return
    by_tid = fetch_full_sftp_by_ticket_ids(ticket_ids, batch_id=batch)
    for row in rows:
        tid = normalize_ticket_id(row.get(ticket_id_key) or '')
        bundle = by_tid.get(tid)
        if bundle:
            row['sftp_full'] = bundle


def full_sftp_bundle_for_ticket(ticket_id: str, *, batch_id: str | None = None) -> dict[str, Any]:
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return {}
    return fetch_full_sftp_by_ticket_ids([tid], batch_id=batch_id).get(tid) or {}
