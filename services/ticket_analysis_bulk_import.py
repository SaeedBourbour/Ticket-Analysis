"""Ticket Analysis bulk import — Excel template, parse, and incremental merge by Ticket ID."""
from __future__ import annotations

import csv
import io
import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import transaction
from django.db.models import Max

from .models import TicketAnalysis, TicketAnalysisOption, TicketAnalysisRevision
from .ticket_analysis_constants import (
    ACTION_DESCRIPTION_STORAGE_KEY,
    ACTION_ENTRIES_STORAGE_KEY,
    ACTION_STORAGE_KEY,
    ISM_ACTIONER_STORAGE_KEY,
    ISM_ACTION_TIME_STORAGE_KEY,
    ROOT_CAUSE_ENTRIES_STORAGE_KEY,
    ROOT_CAUSE_TIER1_STORAGE_KEY,
    ROOT_CAUSE_TIER2_STORAGE_KEY,
    TICKET_ANALYSIS_LAYERS,
    _normalize_action_entry_item,
    field_storage_key,
    iter_ticket_analysis_fields,
    normalize_field_values,
    option_category_key,
    parse_action_entries,
    parse_root_cause_entries,
    prepare_ticket_analysis_field_values,
    latest_ism_action_label,
    serialize_action_entries,
    serialize_root_cause_entries,
    _normalize_root_cause_entry_item,
    _root_cause_entry_duplicate,
    _sync_root_cause_flat_fields,
)
from .ticket_analysis_lookup import find_ticket_analysis_record, normalize_ticket_id

LAYER = 'operational_layer'
SUBTAB = 'context'

MERGE_FILL_EMPTY = 'fill_empty'
MERGE_APPEND_ACTION = 'append_action'
MERGE_APPEND_ROOT_CAUSE = 'append_root_cause'


@dataclass(frozen=True)
class BulkImportColumn:
    field_key: str
    label: str
    layer_key: str
    subtab_key: str
    merge_mode: str = MERGE_FILL_EMPTY

    @property
    def storage_key(self):
        return field_storage_key(self.layer_key, self.subtab_key, self.field_key)

    @property
    def option_category(self):
        return option_category_key(self.layer_key, self.subtab_key)


def build_bulk_import_columns():
    """Standard import columns — same order as Excel template."""
    cols = [
        BulkImportColumn('ticket_id', 'Ticket ID', LAYER, SUBTAB, MERGE_FILL_EMPTY),
        BulkImportColumn('code_project', 'CodeProject', LAYER, SUBTAB, MERGE_FILL_EMPTY),
    ]
    seen = {'ticket_id', 'code_project'}
    for layer in TICKET_ANALYSIS_LAYERS:
        for subtab in layer['subtabs']:
            for fld in subtab['fields']:
                if fld.get('input_type') == 'cascade_select':
                    continue
                if fld.get('input_type') == 'computed_total':
                    continue
                key = fld['key']
                if key in seen:
                    continue
                seen.add(key)
                if key in (
                    'ism_action', 'ism_action_description', 'action', 'action_description',
                    'ism_action_time', 'ism_actioner',
                ):
                    merge = MERGE_APPEND_ACTION
                else:
                    merge = MERGE_FILL_EMPTY
                cols.append(BulkImportColumn(
                    key,
                    fld.get('label') or key,
                    layer['key'],
                    subtab['key'],
                    merge,
                ))
    for key, label in (
        ('root_cause_type_tier1', 'Root Cause Category'),
        ('root_cause_type_tier2', 'Root Cause Specific'),
    ):
        if key not in seen:
            cols.append(BulkImportColumn(
                key, label, 'rca_layer', 'rca', MERGE_APPEND_ROOT_CAUSE,
            ))
    return cols


BULK_IMPORT_COLUMNS = build_bulk_import_columns()


def _normalize_label(value):
    return re.sub(r'\s+', ' ', (value or '').strip().lower())


LABEL_TO_FIELD_KEY = {}
HEADER_ALIASES = {
    'ticket id': 'ticket_id',
    'code project': 'code_project',
    'codeproject': 'code_project',
    'domain category': 'infra_domain_category',
    'infra domain category': 'infra_domain_category',
    'project name': 'project_name',
    'ism action description': 'ism_action_description',
    'action description': 'ism_action_description',
    'ism action': 'ism_action',
    'action': 'ism_action',
    'ism action time': 'ism_action_time',
    'ism actioner': 'ism_actioner',
    'ticket stage': 'ticket_stage',
    'last modified date': 'last_modified_date',
    'last update (ticket description)': 'last_update_ticket_description',
    'originator general office': 'originator_general_office',
    'originator manager': 'originator_manager',
    'provider general office': 'provider_general_office',
    'assigned team': 'assigned_team',
    'ticket title': 'ticket_title',
    'status': 'ticket_status',
    'ticket status': 'ticket_status',
    'ticket type category': 'ticket_type_category',
    'ticket type': 'ticket_type',
    'request type': 'request_type',
    'vm count': 'vm_count',
    'ram count': 'ram_count',
    'ram capacity (gb)': 'ram_capacity_gb',
    'ram capacity': 'ram_capacity_gb',
    'ram request (gb)': 'ram_request_gb',
    'cpu count': 'cpu_count',
    'cpu capacity (core)': 'cpu_capacity_core',
    'cpu capacity': 'cpu_capacity_core',
    'cpu request (core)': 'cpu_request_core',
    'hdd count': 'hdd_count',
    'hdd capacity (tb)': 'hdd_capacity_tb',
    'hdd capacity': 'hdd_capacity_tb',
    'hard request (tb)': 'hdd_request_tb',
    'general office': 'originator_general_office',
    'originator general office': 'originator_general_office',
    'manager': 'originator_manager',
    'originator manager': 'originator_manager',
    'main department': 'provider_general_office',
    'provider general office': 'provider_general_office',
    'department': 'assigned_team',
    'assigned team': 'assigned_team',
    'current phase': 'current_phase',
    'current processor': 'current_processor',
    'curent processor': 'current_processor',
    'create date (miladi)': 'create_date',
    'create date': 'create_date',
    'step age group (day)': 'step_age_group_day',
    'aging bucket': 'aging_bucket',
    'priority ctio': 'priority_ctio',
    'first aging detection date': 'first_aging_detection_date',
    'aging status': 'aging_status',
    'aging reason category': 'aging_reason_category',
    'aging reason detail': 'aging_reason_detail',
    'aging owner': 'aging_owner',
    'ola breach': 'ola_breach',
    'escalation level': 'escalation_level',
    'jump count': 'jump_count',
    'park count': 'park_count',
    'technical inquiry count': 'technical_inquiry_count',
    'total park duration (hour)': 'total_park_duration_hour',
    'total technical inquiry duration (hour)': 'total_technical_inquiry_duration_hour',
    'first aging trigger': 'first_aging_trigger',
    'root cause category': 'root_cause_type_tier1',
    'root cause specific': 'root_cause_type_tier2',
    'root cause type tier1': 'root_cause_type_tier1',
    'root cause type tier2': 'root_cause_type_tier2',
    'ticket risk level': 'ticket_risk_level',
    'resolution type': 'resolution_type',
    'resolution category': 'resolution_category',
    'resolution effectiveness': 'resolution_effectiveness',
    'resolution ownership': 'resolution_ownership',
    'final blocking cause': 'final_blocking_cause',
    'type of service': 'type_of_service',
    # SDM / process-history export (e.g. services/data/Data.xlsx)
    'orderid': 'ticket_id',
    'order id': 'ticket_id',
    'actionraw': 'ism_action',
    'action raw': 'ism_action',
    'stepcomment': 'ism_action_description',
    'step comment': 'ism_action_description',
    'operatorname': 'ism_actioner',
    'operator name': 'ism_actioner',
    'commenttime': 'ism_action_time',
    'comment time': 'ism_action_time',
    'commentlabel': 'current_phase',
    'comment label': 'current_phase',
    'tickettitle': 'ticket_title',
    'lastticketstatus': 'ticket_status',
    'last ticket status': 'ticket_status',
    'tickettype': 'ticket_type',
    'ticketcreatetime': 'create_date',
    'ticket create time': 'create_date',
    'lastupdatetime': 'last_modified_date',
    'last update time': 'last_modified_date',
    'commentseq': 'comment_seq',
    'comment seq': 'comment_seq',
}

for col in BULK_IMPORT_COLUMNS:
    LABEL_TO_FIELD_KEY[_normalize_label(col.label)] = col.field_key
    LABEL_TO_FIELD_KEY[col.field_key] = col.field_key


def _normalize_header(cell):
    return _normalize_label(cell)


def _clean_cell(value):
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    s = str(value).replace('\r\n', '\n').replace('\r', '\n')
    if s.strip().upper() == 'NULL':
        return ''
    s = re.sub(r'\n+', ' ', s).strip()
    s = re.sub(r'^["\']+|["\']+$', '', s).strip()
    return s


def _parse_date_miladi(value):
    value = _clean_cell(value)
    if not value:
        return ''
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', value)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f'{y:04d}-{mo:02d}-{d:02d}'
    return value


def _header_to_field_key(header_cell):
    h = _normalize_header(header_cell)
    if not h:
        return ''
    if h in HEADER_ALIASES:
        return HEADER_ALIASES[h]
    if h in LABEL_TO_FIELD_KEY:
        return LABEL_TO_FIELD_KEY[h]
    return h.replace(' ', '_')


def _row_dict_from_cells(headers, cells):
    row = {}
    for i, field_key in enumerate(headers):
        if not field_key:
            continue
        val = cells[i] if i < len(cells) else ''
        row[field_key] = _clean_cell(val)
    tid = normalize_ticket_id(row.get('ticket_id', ''))
    if not tid or tid.lower() in ('ticket_id', 'ticket id'):
        return None
    row['ticket_id'] = tid
    if row.get('create_date'):
        row['create_date'] = _parse_date_miladi(row['create_date'])
    return row


def _parse_table_rows(header_cells, data_rows):
    field_keys = [_header_to_field_key(c) for c in header_cells]
    if 'ticket_id' not in field_keys:
        return []
    out = []
    for raw in data_rows:
        if not raw or not any(str(c or '').strip() for c in raw):
            continue
        cells = list(raw)
        while len(cells) < len(field_keys):
            cells.append('')
        parsed = _row_dict_from_cells(field_keys, cells)
        if parsed:
            out.append(parsed)
    return out


def parse_tsv_text(text):
    reader = csv.reader(io.StringIO(text), delimiter='\t', quotechar='"')
    rows = list(reader)
    if not rows:
        return []
    return _parse_table_rows(rows[0], rows[1:])


def _is_sdm_history_header(header_cells):
    keys = {_normalize_header(c) for c in (header_cells or []) if c is not None and str(c).strip()}
    return 'orderid' in keys or ('actionraw' in keys and 'stepcomment' in keys)


def _enrich_sdm_history_row(row):
    """Ensure SDM history rows always carry an ISM Action for history append."""
    if not row:
        return row
    action = (row.get('ism_action') or '').strip()
    phase = (row.get('current_phase') or '').strip()
    if not action and phase:
        row['ism_action'] = phase
    if row.get('ism_action') and not (row.get('ism_action_description') or '').strip():
        row['ism_action_description'] = '—'
    status = (row.get('ticket_status') or '').strip()
    if status:
        row['ticket_status'] = status[:1].upper() + status[1:]
    return row


def parse_excel_bytes(file_bytes):
    try:
        import openpyxl
    except ImportError as exc:
        raise RuntimeError(
            'openpyxl is required. Install with: pip install openpyxl',
        ) from exc
    workbook = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = workbook.active
    all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
    workbook.close()
    if not all_rows:
        return []

    # Prefer dedicated SDM history loader when file matches Data.xlsx shape
    if _is_sdm_history_header(all_rows[0]):
        from .ticket_analysis_process_catalog import _row_from_sdm_cells, _cell_str

        headers = [(_cell_str(c) if c is not None else '') for c in all_rows[0]]
        parsed = []
        for raw in all_rows[1:]:
            if not raw or not any(c is not None and str(c).strip() for c in raw):
                continue
            row = _row_from_sdm_cells(headers, list(raw))
            if row:
                parsed.append(row)

        def _seq_key(r):
            seq = r.get('comment_seq')
            try:
                return float(seq)
            except (TypeError, ValueError):
                return 10 ** 9

        parsed.sort(key=lambda r: (r.get('ticket_id') or '', _seq_key(r), r.get('ism_action_time') or ''))
        for row in parsed:
            row.pop('comment_seq', None)
        return parsed

    rows = _parse_table_rows(all_rows[0], all_rows[1:])
    if any('comment_seq' in r for r in rows):
        def _seq_key(r):
            seq = r.get('comment_seq')
            try:
                return float(seq)
            except (TypeError, ValueError):
                return 10 ** 9

        rows = sorted(rows, key=lambda r: (r.get('ticket_id') or '', _seq_key(r)))
        for r in rows:
            _enrich_sdm_history_row(r)
            r.pop('comment_seq', None)
    return rows


def _incoming_field_values(row_dict):
    """Map flat import row to storage-key dict (non-empty only)."""
    by_key = {c.field_key: c for c in BULK_IMPORT_COLUMNS}
    fv = {}
    for field_key, val in row_dict.items():
        if field_key == 'ticket_id':
            continue
        cleaned = _clean_cell(val)
        if not cleaned:
            continue
        col = by_key.get(field_key)
        if col:
            fv[col.storage_key] = cleaned
        elif field_key in ('root_cause_type_tier1', 'root_cause_type_tier2'):
            sk = field_storage_key('rca_layer', 'rca', field_key)
            fv[sk] = cleaned
    tid = normalize_ticket_id(row_dict.get('ticket_id', ''))
    if tid:
        fv[field_storage_key(LAYER, SUBTAB, 'ticket_id')] = tid
    return fv


def _merge_fill_empty(existing, incoming):
    merged = dict(existing or {})
    changed = []
    for col in BULK_IMPORT_COLUMNS:
        if col.merge_mode != MERGE_FILL_EMPTY:
            continue
        if col.field_key == 'ticket_id':
            continue
        new_val = (incoming.get(col.storage_key) or '').strip()
        if not new_val:
            continue
        old_val = (merged.get(col.storage_key) or '').strip()
        if not old_val:
            merged[col.storage_key] = new_val
            changed.append(col.label)
    return merged, changed


def _action_text(value):
    return re.sub(r'\s+', ' ', (value or '').strip())


def _action_match_key(action, description):
    return (
        _action_text(action).casefold(),
        _action_text(description).casefold(),
    )


def _entry_action_parts(item):
    action = _action_text(item.get('ism_action') or item.get('action'))
    description = _action_text(
        item.get('ism_action_description')
        or item.get('description')
        or item.get('action_description'),
    )
    return action, description


def _action_entry_exists(entries, action, description):
    needle = _action_match_key(action, description)
    for item in entries:
        if _action_match_key(*_entry_action_parts(item)) == needle:
            return True
    return False


def _mirror_latest_action_fields(merged, entries):
    """Keep flat action fields in sync with the newest history entry."""
    if not entries:
        return merged
    latest = entries[-1]
    merged[ACTION_STORAGE_KEY] = latest.get('ism_action', '') or latest.get('action', '')
    merged[ACTION_DESCRIPTION_STORAGE_KEY] = (
        latest.get('ism_action_description', '') or latest.get('description', '')
    )
    merged[ISM_ACTION_TIME_STORAGE_KEY] = (
        latest.get('ism_action_time', '') or latest.get('saved_at', '')
    )
    merged[ISM_ACTIONER_STORAGE_KEY] = (
        latest.get('ism_actioner', '') or latest.get('saved_by', '')
    )
    return merged


def _merge_append_action(existing, incoming, user):
    """
    Append one ISM Action from an import row into action history.

    - Ticket ID may repeat across Excel rows; each distinct Action is kept.
    - Duplicate = same action + description (case/whitespace insensitive).
    - Description may be empty in Excel; a placeholder is used so the Action
      is still imported instead of being dropped.
    """
    merged = dict(existing or {})
    stats = {'actions_appended': 0, 'actions_skipped_duplicate': 0}
    action = _action_text(incoming.get(ACTION_STORAGE_KEY))
    description = _action_text(incoming.get(ACTION_DESCRIPTION_STORAGE_KEY))
    action_time = _action_text(incoming.get(ISM_ACTION_TIME_STORAGE_KEY))
    actioner = _action_text(incoming.get(ISM_ACTIONER_STORAGE_KEY))

    if not action:
        return merged, stats
    if not description:
        description = '—'

    entries = parse_action_entries(merged)
    if _action_entry_exists(entries, action, description):
        stats['actions_skipped_duplicate'] = 1
        return merged, stats

    norm = _normalize_action_entry_item({
        'ism_action': action,
        'ism_action_description': description,
        'ism_action_time': action_time,
        'ism_actioner': actioner,
    }, user=user)
    if not norm:
        return merged, stats

    entries.append(norm)
    merged[ACTION_ENTRIES_STORAGE_KEY] = serialize_action_entries(entries)
    merged = _mirror_latest_action_fields(merged, entries)
    stats['actions_appended'] = 1
    return merged, stats


def _merge_append_root_cause(existing, incoming, user):
    merged = dict(existing or {})
    stats = {'root_causes_appended': 0}
    tier1 = (incoming.get(ROOT_CAUSE_TIER1_STORAGE_KEY) or '').strip()
    tier2 = (incoming.get(ROOT_CAUSE_TIER2_STORAGE_KEY) or '').strip()
    if not tier1 or not tier2:
        return merged, stats
    entries = parse_root_cause_entries(merged)
    if _root_cause_entry_duplicate(entries, tier1, tier2):
        return merged, stats
    norm = _normalize_root_cause_entry_item({
        'category': tier1,
        'specific_cause': tier2,
    }, user=user)
    if norm:
        entries.append(norm)
        merged[ROOT_CAUSE_ENTRIES_STORAGE_KEY] = serialize_root_cause_entries(entries)
        merged = _sync_root_cause_flat_fields(merged, entries)
        stats['root_causes_appended'] = 1
    return merged, stats


def merge_import_row_into_field_values(existing_fv, row_dict, user, *, is_new_record):
    """Merge one import row — fill empty scalars; append actions / root causes."""
    incoming = _incoming_field_values(row_dict)
    if is_new_record:
        merged = dict(incoming)
        # Do not let the legacy flat action fields become an anonymous entry.
        # The action helper below will recreate/mirror them with the chosen user.
        merged.pop(ACTION_STORAGE_KEY, None)
        merged.pop(ACTION_DESCRIPTION_STORAGE_KEY, None)
        merged.pop(ISM_ACTION_TIME_STORAGE_KEY, None)
        merged.pop(ISM_ACTIONER_STORAGE_KEY, None)
        # Same rule for Root Cause: avoid an anonymous legacy entry generated
        # from the two flat fields before the attributed entry is appended.
        merged.pop(ROOT_CAUSE_TIER1_STORAGE_KEY, None)
        merged.pop(ROOT_CAUSE_TIER2_STORAGE_KEY, None)
        merged, action_stats = _merge_append_action(merged, incoming, user)
        merged, rc_stats = _merge_append_root_cause(merged, incoming, user)
        filled = [c.label for c in BULK_IMPORT_COLUMNS if (merged.get(c.storage_key) or '').strip()]
        return merged, {
            'fields_filled': filled,
            'actions_appended': action_stats['actions_appended'],
            'actions_skipped_duplicate': action_stats.get('actions_skipped_duplicate', 0),
            'root_causes_appended': rc_stats['root_causes_appended'],
        }

    merged, filled = _merge_fill_empty(existing_fv, incoming)
    merged, action_stats = _merge_append_action(merged, incoming, user)
    merged, rc_stats = _merge_append_root_cause(merged, incoming, user)
    return merged, {
        'fields_filled': filled,
        'actions_appended': action_stats['actions_appended'],
        'actions_skipped_duplicate': action_stats.get('actions_skipped_duplicate', 0),
        'root_causes_appended': rc_stats['root_causes_appended'],
    }


def _seed_select_options_from_rows(rows, user=None):
    created = 0
    col_by_key = {c.field_key: c for c in BULK_IMPORT_COLUMNS}
    field_defs = {}
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if fld.get('input_type') != 'select':
            continue
        field_defs[(layer_key, subtab_key, fld['key'])] = fld

    values_by_option = {}
    for row in rows:
        for field_key, val in row.items():
            cleaned = _clean_cell(val)
            if not cleaned:
                continue
            col = col_by_key.get(field_key)
            if not col:
                continue
            fd = field_defs.get((col.layer_key, col.subtab_key, col.field_key))
            if not fd:
                continue
            cat = col.option_category
            values_by_option.setdefault((cat, col.field_key), set()).add(cleaned)

    for (category, field_key), values in values_by_option.items():
        for idx, val in enumerate(sorted(values, key=lambda x: x.lower())):
            _, was_created = TicketAnalysisOption.objects.get_or_create(
                category=category,
                field_key=field_key,
                value=val,
                defaults={
                    'sort_order': 200 + idx,
                    'is_active': True,
                    'created_by': user,
                },
            )
            if was_created:
                created += 1
    return created


def _group_rows_by_ticket(rows):
    grouped = OrderedDict()
    for row in rows:
        tid = normalize_ticket_id(row.get('ticket_id', ''))
        if not tid:
            continue
        grouped.setdefault(tid, []).append(row)
    return grouped


def _user_display(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'bulk-import'
    return (user.get_full_name() or '').strip() or user.get_username() or 'bulk-import'


def _revision_active_layer_for_import(merged_fv):
    """
    Store the last imported ISM Action on the revision so Last layer worked
    shows that action — never the technical 'bulk_import' token.
    """
    action = latest_ism_action_label(merged_fv)
    if action:
        return action[:64]
    return 'operational_layer'


def _prepared_import_snapshot(field_values, code_project, ticket_id):
    snapshot = prepare_ticket_analysis_field_values(
        normalize_field_values(field_values or {}),
        code_project=code_project or '',
    )
    snapshot[field_storage_key(LAYER, SUBTAB, 'ticket_id')] = ticket_id
    return snapshot


def run_ticket_analysis_bulk_import(rows, user=None):
    """
    Import rows with Ticket-ID merge:
    - one DB record per Ticket ID (repeated Excel rows never create duplicate tickets)
    - every distinct Action / Action Description on those rows is appended to history
    - existing records: fill empty fields + append new actions/root causes
    """
    from .ticket_analysis_views import ensure_ticket_analysis_default_options

    ensure_ticket_analysis_default_options()
    grouped = _group_rows_by_ticket(rows)
    if not grouped:
        return {
            'success': False,
            'message': 'No valid rows with Ticket ID found.',
            'created': 0,
            'updated': 0,
            'rows_processed': 0,
            'actions_appended': 0,
            'actions_skipped_duplicate': 0,
            'fields_filled_count': 0,
            'errors': [],
            'details': [],
        }

    options_created = _seed_select_options_from_rows(rows, user=user)
    created = 0
    updated = 0
    rows_processed = 0
    actions_appended = 0
    actions_skipped_duplicate = 0
    root_causes_appended = 0
    fields_filled_count = 0
    unchanged = 0
    errors = []
    details = []

    for ticket_id, ticket_rows in grouped.items():
        try:
            # One short transaction per ticket. A single import-wide transaction
            # locks ticket_analysis for the whole run and freezes page requests.
            with transaction.atomic():
                record = find_ticket_analysis_record(ticket_id)
                merged_fv = normalize_field_values(record.field_values or {}) if record else {}
                row_notes = []

                for row_idx, row in enumerate(ticket_rows):
                    rows_processed += 1
                    merged_fv, row_stats = merge_import_row_into_field_values(
                        merged_fv,
                        row,
                        user,
                        is_new_record=(record is None and row_idx == 0),
                    )
                    actions_appended += row_stats.get('actions_appended', 0)
                    actions_skipped_duplicate += row_stats.get('actions_skipped_duplicate', 0)
                    root_causes_appended += row_stats.get('root_causes_appended', 0)
                    n_filled = len(row_stats.get('fields_filled') or [])
                    fields_filled_count += n_filled
                    if (
                        n_filled
                        or row_stats.get('actions_appended')
                        or row_stats.get('actions_skipped_duplicate')
                        or row_stats.get('root_causes_appended')
                    ):
                        row_notes.append({
                            'ticket_id': ticket_id,
                            'fields_filled': row_stats.get('fields_filled') or [],
                            'actions_appended': row_stats.get('actions_appended', 0),
                            'actions_skipped_duplicate': row_stats.get('actions_skipped_duplicate', 0),
                            'root_causes_appended': row_stats.get('root_causes_appended', 0),
                        })

                code_project = (
                    _clean_cell(ticket_rows[-1].get('code_project', ''))
                    or (merged_fv.get(field_storage_key(LAYER, SUBTAB, 'code_project')) or '').strip()
                )
                if record and not code_project:
                    code_project = record.code_project

                merged_fv = prepare_ticket_analysis_field_values(merged_fv, code_project=code_project)
                merged_fv[field_storage_key(LAYER, SUBTAB, 'ticket_id')] = ticket_id
                revision_layer = _revision_active_layer_for_import(merged_fv)

                if record is None:
                    record = TicketAnalysis(
                        code_project=code_project or '',
                        ticket_id=ticket_id,
                        field_values=merged_fv,
                        created_by=user,
                        updated_by=user,
                    )
                    record.save()
                    TicketAnalysisRevision.objects.create(
                        analysis=record,
                        revision_number=1,
                        field_values=merged_fv,
                        active_layer=revision_layer,
                        saved_by=user,
                    )
                    created += 1
                    details.append({
                        'ticket_id': ticket_id,
                        'status': 'created',
                        'record_id': record.pk,
                        'row_count': len(ticket_rows),
                        'notes': row_notes,
                    })
                elif (
                    _prepared_import_snapshot(record.field_values, record.code_project, ticket_id) == merged_fv
                    and (code_project or record.code_project or '') == (record.code_project or '')
                ):
                    unchanged += 1
                else:
                    record.code_project = code_project or record.code_project
                    record.ticket_id = ticket_id
                    record.field_values = merged_fv
                    record.updated_by = user
                    record.save(update_fields=['code_project', 'ticket_id', 'field_values', 'updated_at', 'updated_by'])
                    updated += 1

                    last_rev = record.revisions.aggregate(m=Max('revision_number'))['m'] or 0
                    TicketAnalysisRevision.objects.create(
                        analysis=record,
                        revision_number=last_rev + 1,
                        field_values=merged_fv,
                        active_layer=revision_layer,
                        saved_by=user,
                    )
                    details.append({
                        'ticket_id': ticket_id,
                        'status': 'updated',
                        'record_id': record.pk,
                        'row_count': len(ticket_rows),
                        'notes': row_notes,
                    })

        except Exception as exc:
            errors.append({'ticket_id': ticket_id, 'error': str(exc)})

    return {
        'success': not errors,
        'message': (
            f'Import complete: {created} created, {updated} updated, '
            f'{unchanged} unchanged, {actions_appended} action(s) appended, {len(errors)} error(s).'
        ),
        'created': created,
        'updated': updated,
        'unchanged': unchanged,
        'rows_processed': rows_processed,
        'unique_tickets': len(grouped),
        'actions_appended': actions_appended,
        'actions_skipped_duplicate': actions_skipped_duplicate,
        'root_causes_appended': root_causes_appended,
        'fields_filled_count': fields_filled_count,
        'options_created': options_created,
        'errors': errors,
        'details': details[:50],
    }


def build_excel_template_bytes():
    """Generate standard .xlsx template with Data + Guide + Process Paths sheets."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from .ticket_analysis_process_catalog import (
        PROCESS_PATHS_BY_TICKET_TYPE,
        SAMPLE_TICKET_ID,
        sample_history_bulk_rows,
    )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Data'

    header_fill = PatternFill('solid', fgColor='0F766E')
    header_font = Font(bold=True, color='FFFFFF', size=11)
    key_font = Font(italic=True, color='666666', size=9)

    for col_idx, col in enumerate(BULK_IMPORT_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col.label)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        key_cell = ws.cell(row=2, column=col_idx, value=col.field_key)
        key_cell.font = key_font
        ws.column_dimensions[get_column_letter(col_idx)].width = max(14, min(28, len(col.label) + 4))

    # Multi-row history sample (same Ticket ID → one record + Action history)
    history_rows = sample_history_bulk_rows()
    if not history_rows:
        history_rows = [{
            'ticket_id': SAMPLE_TICKET_ID,
            'ticket_title': 'Sample ticket title',
            'ticket_type': 'VMR',
            'project_name': 'Sample project',
            'ism_action': 'Technical Inquiry',
            'ism_action_description': 'Initial bulk import ISM action note',
            'request_type': 'VM Allocation',
            'vm_count': '2',
            'ram_count': '2',
            'ram_capacity_gb': '16',
            'cpu_count': '2',
            'cpu_capacity_core': '4',
            'hdd_count': '1',
            'hdd_capacity_tb': '2',
        }]

    for row_offset, example in enumerate(history_rows):
        excel_row = 3 + row_offset
        for col_idx, col in enumerate(BULK_IMPORT_COLUMNS, start=1):
            value = example.get(col.field_key, '')
            if not value and col.field_key == 'ism_action':
                value = example.get('action', '')
            ws.cell(row=excel_row, column=col_idx, value=value)

    ws.freeze_panes = 'A4'

    guide = wb.create_sheet('Guide')
    guide.column_dimensions['A'].width = 22
    guide.column_dimensions['B'].width = 18
    guide.column_dimensions['C'].width = 70
    guide.append(['Column', 'Field key', 'Import rule'])
    for cell in guide[1]:
        cell.font = Font(bold=True)
    for col in BULK_IMPORT_COLUMNS:
        if col.merge_mode == MERGE_APPEND_ACTION:
            if col.field_key in ('ism_action_time', 'ism_actioner'):
                rule = (
                    'Stored on each Action history entry for that Excel row '
                    '(not as a standalone field overwrite).'
                )
            else:
                rule = (
                    'Appended to Action history. Same Ticket ID may appear on many rows; '
                    'each distinct Action + Description is kept. Empty Description becomes "—".'
                )
        elif col.merge_mode == MERGE_APPEND_ROOT_CAUSE:
            rule = 'Append to Root cause history if pair is new.'
        elif col.field_key == 'ticket_id':
            rule = 'Required. One record per Ticket ID; duplicate rows merge into the same ticket.'
        else:
            rule = 'Fill only when the field is empty on the existing record.'
        guide.append([col.label, col.field_key, rule])
    guide.append([])
    guide.append(['Notes', '', (
        'Repeated Ticket IDs are expected when a ticket has multiple Actions / process steps. '
        'The importer creates/updates exactly one Ticket Analysis record per Ticket ID and '
        'appends every distinct Action into that ticket history. '
        f'Data sheet example is seeded from {SAMPLE_TICKET_ID} process history. '
        'You can also upload an SDM history export (OrderId / ActionRaw / StepComment / …). '
        'Ticket Type is inferred from Ticket ID when empty. RAM/CPU/HDD requests are recalculated on save.'
    )])

    # Process Paths sheet — full ordered steps for template authors
    paths = wb.create_sheet('Process Paths')
    path_fill = PatternFill('solid', fgColor='263367')
    for col_idx, title in enumerate(
        ['Ticket Type', 'Seq', 'ISM Action (ActionRaw)', 'Phase (CommentLabel)', 'Notes'],
        start=1,
    ):
        cell = paths.cell(1, col_idx, title)
        cell.fill = path_fill
        cell.font = header_font
    r_i = 2
    for ticket_type, steps in PROCESS_PATHS_BY_TICKET_TYPE.items():
        for step in steps:
            paths.cell(r_i, 1, ticket_type)
            paths.cell(r_i, 2, step.seq)
            paths.cell(r_i, 3, step.action_raw)
            paths.cell(r_i, 4, step.comment_label)
            paths.cell(r_i, 5, step.notes)
            r_i += 1
    for i, w in enumerate([14, 8, 32, 34, 40], start=1):
        paths.column_dimensions[get_column_letter(i)].width = w
    paths.freeze_panes = 'A2'

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
