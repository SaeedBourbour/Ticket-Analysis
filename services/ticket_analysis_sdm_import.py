"""
Import Ticket Analysis data from SDM RPT_* tables (catalog name from settings).

Tables follow: RPT_{TicketType}_{Status}_BasicInfo | WorkFlow
Compatible with Bulk Import field keys and merge rules.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from django.conf import settings
from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

SDM_DB_ALIAS = 'sdm_moj'
SDM_TICKET_TYPES = ('NR', 'NSI', 'OPS', 'OSR', 'PMR', 'PSR', 'VDI', 'VMR')
SDM_STATUSES = ('Running', 'Completed', 'Aborted')


def resolve_sdm_db_alias(db_alias: str | None = None) -> str:
    """Django DATABASES key for the SDM source (default: settings.SDM_MOJ_DB_ALIAS)."""
    if db_alias:
        return db_alias
    return getattr(settings, 'SDM_MOJ_DB_ALIAS', SDM_DB_ALIAS)


def resolve_sdm_db_name(db_alias: str | None = None) -> str:
    """SQL Server catalog name from DATABASES[alias]['NAME'] — not hardcoded."""
    alias = resolve_sdm_db_alias(db_alias)
    try:
        return settings.DATABASES[alias]['NAME']
    except KeyError as exc:
        raise ValueError(
            f"SDM source database alias '{alias}' is not configured in DATABASES"
        ) from exc

RPT_TABLE_RE = re.compile(
    r'^RPT_(?P<ticket_type>[A-Z0-9]+)_(?P<status>Running|Completed|Aborted)_(?P<kind>BasicInfo|WorkFlow)$'
)


@dataclass(frozen=True)
class SdmTableRef:
    table_name: str
    ticket_type: str
    status: str
    kind: str  # BasicInfo | WorkFlow
    db_name: str

    @property
    def qualified(self) -> str:
        return f'[{self.db_name}].[dbo].[{self.table_name}]'


def _cell(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    text = str(value).replace('\r\n', '\n').replace('\r', '\n').strip()
    return '' if text.upper() == 'NULL' else text


def discover_sdm_rpt_tables(db_alias: str | None = None) -> list[SdmTableRef]:
    """List RPT_* BasicInfo / WorkFlow tables in the configured SDM catalog."""
    db_name = resolve_sdm_db_name(db_alias)
    refs: list[SdmTableRef] = []
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT TABLE_NAME
            FROM [{db_name}].INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo'
              AND TABLE_NAME LIKE 'RPT[_]%'
            ORDER BY TABLE_NAME
            """
        )
        for (name,) in cursor.fetchall():
            m = RPT_TABLE_RE.match(name or '')
            if m:
                refs.append(SdmTableRef(
                    table_name=name,
                    ticket_type=m.group('ticket_type'),
                    status=m.group('status'),
                    kind=m.group('kind'),
                    db_name=db_name,
                ))
    return refs


def _table_columns(table_name: str, db_name: str | None = None) -> set[str]:
    catalog = db_name or resolve_sdm_db_name()
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT COLUMN_NAME
            FROM [{catalog}].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
            """,
            [table_name],
        )
        return {str(r[0]) for r in cursor.fetchall()}


SDM_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    'Project Name': ('Project Name', 'ProjectName', 'Project'),
    'General Office': ('General Office', 'GeneralOffice', 'Originator General Office'),
    'Manager Approval': ('Manager Approval', 'ManagerApproval'),
    'TicketID': ('TicketID', 'Ticket Id', 'Ticket_ID'),
    'ProcessID': ('ProcessID', 'Process Id', 'Process_ID'),
    'LastModified': ('LastModified', 'Last Modified', 'Last_Modified'),
    'Operator Name': ('Operator Name', 'OperatorName'),
    'Operation Mode': ('Operation Mode', 'OperationMode'),
}


def _resolve_column_name(columns: set[str], name: str) -> str | None:
    """Match SDM column names case-insensitively (exact + known aliases)."""
    if name in columns:
        return name
    target = (name or '').lower()
    for col in columns:
        if col.lower() == target:
            return col
    for candidate in SDM_COLUMN_ALIASES.get(name, ()):
        if candidate in columns:
            return candidate
        cand_lower = candidate.lower()
        for col in columns:
            if col.lower() == cand_lower:
                return col
    normalized_target = target.replace('_', ' ').replace('-', ' ')
    for col in columns:
        col_norm = col.lower().replace('_', ' ').replace('-', ' ')
        if col_norm == normalized_target:
            return col
    return None


def _row_get(raw: dict[str, Any], *keys: str) -> str:
    """Read a cell from a cursor row dict trying alias + driver column names."""
    for key in keys:
        if not key:
            continue
        val = raw.get(key)
        if val is not None and str(val).strip() != '':
            return _cell(val)
    return ''


def _col_expr(columns: set[str], name: str, alias: str | None = None) -> str:
    out = alias or name
    resolved = _resolve_column_name(columns, name)
    if resolved:
        return f'[{resolved}] AS [{out}]'
    return f'CAST(NULL AS NVARCHAR(MAX)) AS [{out}]'


def map_basic_info_row(ref: SdmTableRef, raw: dict[str, Any]) -> dict[str, str]:
    """Map one BasicInfo row to Bulk Import field keys (fill_empty)."""
    ticket_id = _cell(raw.get('TicketID'))
    if not ticket_id:
        return {}

    vm_count = _cell(raw.get('Quantity VM') or raw.get('VM Details'))
    ram = _cell(raw.get('Requested RAM Per Gb'))
    disk = _cell(raw.get('Requested Disk Per Gb'))
    last_mod = _cell(raw.get('LastModified'))

    return {
        'ticket_id': ticket_id,
        'ticket_title': _cell(raw.get('Title')),
        'ticket_type': _cell(raw.get('TicketType')) or ref.ticket_type,
        'request_type': _cell(raw.get('Request Type') or raw.get('Request Type VM Modification')),
        'project_name': _cell(raw.get('Project Name')),
        'ticket_status': _cell(raw.get('Status')) or ref.status,
        'last_modified_date': last_mod[:10] if last_mod else '',
        'current_processor': _cell(raw.get('Assignee')),
        'originator_general_office': _cell(raw.get('General Office')),
        'last_update_ticket_description': _cell(raw.get('Description')),
        'vm_count': vm_count,
        'ram_capacity_gb': ram,
        'hdd_capacity_gb': disk,
        '_source_table': ref.table_name,
        '_row_kind': 'basic',
        '_ticket_type': ref.ticket_type,
        '_status_bucket': ref.status,
    }


def map_workflow_row(ref: SdmTableRef, raw: dict[str, Any]) -> dict[str, str]:
    """Map one WorkFlow row to Bulk Import field keys (append_action)."""
    ticket_id = _cell(raw.get('TicketID'))
    if not ticket_id:
        return {}

    step = _cell(raw.get('Steps'))
    description = _cell(raw.get('Description'))
    if not step and not description:
        return {}

    action_time = _cell(raw.get('Operation Time'))

    return {
        'ticket_id': ticket_id,
        'ticket_type': ref.ticket_type,
        'ism_action': step or description,
        'ism_action_description': description or '—',
        'ism_actioner': _cell(raw.get('Operator Name')),
        'ism_action_time': action_time,
        'current_phase': step,
        'comment_seq': raw.get('#'),
        '_source_table': ref.table_name,
        '_row_kind': 'workflow',
        '_ticket_type': ref.ticket_type,
        '_status_bucket': ref.status,
    }


def _selected_ticket_types(config) -> list[str]:
    selected = (getattr(config, 'selected_ticket_type', None) or '').strip().upper()
    if selected:
        return [selected]
    return [
        str(x).strip().upper()
        for x in (config.enabled_ticket_types or [])
        if str(x).strip()
    ]


def get_selected_ticket_type(config) -> str:
    types = _selected_ticket_types(config)
    return types[0] if types else ''


def has_ticket_type_selection(config) -> bool:
    return bool(_selected_ticket_types(config))


def _config_filters(config, *, require_types: bool = False) -> tuple[set[str], set[str]]:
    types = set(_selected_ticket_types(config))
    statuses = {str(x).strip() for x in (config.enabled_statuses or []) if str(x).strip()}
    if require_types and not types:
        return set(), statuses or set(SDM_STATUSES)
    if not types:
        types = set(SDM_TICKET_TYPES)
    if not statuses:
        statuses = set(SDM_STATUSES)
    return types, statuses


def invalidate_sdm_import_approvals(config, *, reset_selection: bool = False) -> None:
    """Reset wizard approvals when selection or mapping changes."""
    config.preview_approved = False
    config.preview_approved_at = None
    config.preview_approved_by = None
    config.is_approved = False
    config.approved_at = None
    config.approved_by = None
    config.sync_enabled = False
    if reset_selection:
        config.selection_confirmed = False
        config.selection_confirmed_at = None
        config.selected_ticket_type = ''
        config.enabled_ticket_types = []


def _filtered_tables(config, *, require_types: bool = False) -> list[SdmTableRef]:
    types, statuses = _config_filters(config, require_types=require_types)
    if require_types and not types:
        return []
    refs = discover_sdm_rpt_tables(config.source_db_alias)
    out = []
    for ref in refs:
        if ref.ticket_type not in types or ref.status not in statuses:
            continue
        if ref.kind == 'BasicInfo' and not config.include_basic_info:
            continue
        if ref.kind == 'WorkFlow' and not config.include_workflow:
            continue
        out.append(ref)
    return out


def consolidate_sdm_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """
    Merge duplicate BasicInfo rows for the same ticket_id (fill empty only).
    WorkFlow rows are kept for append_action merge during bulk import.
    """
    basic_by_tid: dict[str, dict[str, str]] = {}
    workflow_rows: list[dict[str, str]] = []

    for row in rows:
        if row.get('_row_kind') == 'workflow':
            workflow_rows.append(row)
            continue
        tid = (row.get('ticket_id') or '').strip()
        if not tid:
            continue
        if tid not in basic_by_tid:
            basic_by_tid[tid] = dict(row)
            continue
        existing = basic_by_tid[tid]
        for key, value in row.items():
            if key.startswith('_'):
                continue
            old_val = (existing.get(key) or '').strip()
            new_val = (value or '').strip()
            if not old_val and new_val:
                existing[key] = new_val

    consolidated = list(basic_by_tid.values()) + workflow_rows
    consolidated.sort(key=lambda r: (
        r.get('ticket_id') or '',
        0 if r.get('_row_kind') == 'basic' else 1,
        r.get('comment_seq') if isinstance(r.get('comment_seq'), (int, float)) else 10**9,
        r.get('ism_action_time') or '',
    ))
    return consolidated


def build_import_safety_summary(config) -> dict[str, Any]:
    """How SDM ticket_ids relate to existing Ticket Analysis records (no duplicates)."""
    from .models import TicketAnalysis
    from .ticket_analysis_lookup import normalize_ticket_id

    tables = _filtered_tables(config, require_types=True)
    if not tables:
        return {
            'unique_ticket_ids': 0,
            'existing_in_ta': 0,
            'new_tickets': 0,
            'duplicate_policy': (
                'Each ticket_id maps to exactly one Ticket Analysis record. '
                'If a record already exists, only empty fields are filled and '
                'WorkFlow actions are appended without duplicates.'
            ),
        }

    ticket_ids: set[str] = set()
    parts = []
    for ref in tables:
        parts.append(
            f"SELECT LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) AS tid "
            f"FROM {ref.qualified} "
            f"WHERE LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N''"
        )
    sql = f"SELECT DISTINCT tid FROM ({' UNION ALL '.join(parts)}) AS src"
    with connection.cursor() as cursor:
        try:
            cursor.execute(sql)
            for (tid,) in cursor.fetchall():
                normalized = normalize_ticket_id(tid)
                if normalized:
                    ticket_ids.add(normalized)
        except Exception as exc:
            logger.warning('SDM safety summary failed: %s', exc)
            rows = fetch_sdm_rows(config, limit_per_table=200)
            for row in rows:
                normalized = normalize_ticket_id(row.get('ticket_id', ''))
                if normalized:
                    ticket_ids.add(normalized)

    existing_count = 0
    if ticket_ids:
        existing_count = TicketAnalysis.objects.filter(
            ticket_id__in=list(ticket_ids),
        ).count()

    unique_count = len(ticket_ids)
    return {
        'unique_ticket_ids': unique_count,
        'existing_in_ta': existing_count,
        'new_tickets': max(0, unique_count - existing_count),
        'duplicate_policy': (
            'Each ticket_id maps to exactly one Ticket Analysis record. '
            'If a record already exists, only empty fields are filled and '
            'WorkFlow actions are appended without duplicates.'
        ),
    }


def get_wizard_step(config) -> int:
    """1=select type, 2=preview, 3=step1 approve, 4=step2 approve, 5=ready."""
    if not has_ticket_type_selection(config) or not config.selection_confirmed:
        return 1
    if not config.preview_approved:
        return 2
    if not config.is_approved:
        return 3
    return 4


def fetch_sdm_rows(config, limit_per_table: int | None = None) -> list[dict[str, str]]:
    """Fetch and map all enabled SDM rows for bulk import."""
    rows: list[dict[str, str]] = []
    for ref in _filtered_tables(config, require_types=True):
        top = f'TOP ({int(limit_per_table)}) ' if limit_per_table else ''
        sql = f'SELECT {top} * FROM {ref.qualified}'
        with connection.cursor() as cursor:
            try:
                cursor.execute(sql)
                cols = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(cols, raw_tuple))
                    if ref.kind == 'BasicInfo':
                        mapped = map_basic_info_row(ref, raw)
                    else:
                        mapped = map_workflow_row(ref, raw)
                    if mapped:
                        rows.append(mapped)
            except Exception as exc:
                logger.warning('SDM fetch failed for %s: %s', ref.table_name, exc)
    rows.sort(key=lambda r: (
        r.get('ticket_id') or '',
        0 if r.get('_row_kind') == 'basic' else 1,
        r.get('comment_seq') if isinstance(r.get('comment_seq'), (int, float)) else 10**9,
        r.get('ism_action_time') or '',
    ))
    return consolidate_sdm_rows(rows)


BASIC_INFO_SOURCE_FIELDS = (
    ('TicketID', 'ticket_id'),
    ('Title', 'ticket_title'),
    ('TicketType', 'ticket_type'),
    ('Request Type', 'request_type'),
    ('Project Name', 'project_name'),
    ('Status', 'ticket_status'),
    ('LastModified', 'last_modified_date'),
    ('Assignee', 'current_processor'),
    ('General Office', 'originator_general_office'),
    ('Description', 'last_update_ticket_description'),
    ('Quantity VM', 'vm_count'),
    ('Requested RAM Per Gb', 'ram_capacity_gb'),
    ('Requested Disk Per Gb', 'hdd_capacity_gb'),
)

WORKFLOW_SOURCE_FIELDS = (
    ('TicketID', 'ticket_id'),
    ('Steps', 'ism_action'),
    ('Description', 'ism_action_description'),
    ('Operator Name', 'ism_actioner'),
    ('Operation Time', 'ism_action_time'),
)


def _fetch_sample_rows(config, kind: str, limit: int = 5) -> list[dict[str, Any]]:
    """Fetch mapped samples with SDM source + Ticket Analysis target side by side."""
    samples: list[dict[str, Any]] = []
    field_pairs = BASIC_INFO_SOURCE_FIELDS if kind == 'BasicInfo' else WORKFLOW_SOURCE_FIELDS

    for ref in _filtered_tables(config, require_types=True):
        if ref.kind != kind or len(samples) >= limit:
            if len(samples) >= limit:
                break
            continue

        sql = f'SELECT TOP (50) * FROM {ref.qualified}'
        with connection.cursor() as cursor:
            try:
                cursor.execute(sql)
                cols = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    if len(samples) >= limit:
                        break
                    raw = dict(zip(cols, raw_tuple))
                    if kind == 'BasicInfo':
                        mapped = map_basic_info_row(ref, raw)
                    else:
                        mapped = map_workflow_row(ref, raw)
                    if not mapped:
                        continue

                    pairs = []
                    for src_col, tgt_key in field_pairs:
                        src_val = _cell(raw.get(src_col))
                        if src_col == 'Request Type' and not src_val:
                            src_val = _cell(raw.get('Request Type VM Modification'))
                        if src_col == 'Quantity VM' and not src_val:
                            src_val = _cell(raw.get('VM Details'))
                        tgt_val = mapped.get(tgt_key, '')
                        if src_val or tgt_val:
                            pairs.append({
                                'source_column': src_col,
                                'source_value': src_val,
                                'target_field': tgt_key,
                                'target_value': tgt_val,
                            })

                    samples.append({
                        'source_table': ref.table_name,
                        'ticket_type': ref.ticket_type,
                        'status': ref.status,
                        'row_kind': mapped.get('_row_kind'),
                        'ticket_id': mapped.get('ticket_id'),
                        'pairs': pairs,
                        'mapped': {k: v for k, v in mapped.items() if not k.startswith('_')},
                    })
            except Exception as exc:
                logger.warning('SDM sample fetch failed for %s: %s', ref.table_name, exc)
    return samples


def build_approval_samples(config, limit_per_kind: int = 5) -> dict[str, Any]:
    """Sample rows for user approval — SDM source columns → Ticket Analysis fields."""
    if not config.selection_confirmed or not has_ticket_type_selection(config):
        return {
            'basic_info_samples': [],
            'workflow_samples': [],
            'basic_info_count': 0,
            'workflow_count': 0,
        }
    basic = _fetch_sample_rows(config, 'BasicInfo', limit_per_kind)
    workflow = _fetch_sample_rows(config, 'WorkFlow', limit_per_kind)
    return {
        'basic_info_samples': basic,
        'workflow_samples': workflow,
        'basic_info_count': len(basic),
        'workflow_count': len(workflow),
    }


def build_preview_summary(config, sample_limit: int = 5) -> dict[str, Any]:
    """Compatibility summary before import (for UI + SQL view validation)."""
    source_db = resolve_sdm_db_name(config.source_db_alias)
    source_alias = resolve_sdm_db_alias(config.source_db_alias)
    if not config.selection_confirmed or not has_ticket_type_selection(config):
        return {
            'source_db': source_db,
            'source_alias': source_alias,
            'table_count': 0,
            'tables': [],
            'total_rows_sampled': 0,
            'total_with_ticket_id': 0,
            'total_compatible_rows': 0,
            'selected_ticket_types': _selected_ticket_types(config),
            'selection_required': True,
        }

    tables = _filtered_tables(config, require_types=True)
    table_stats = []
    total_rows = 0
    total_with_ticket = 0
    total_compatible = 0

    for ref in tables[:100]:
        stat = {
            'table_name': ref.table_name,
            'ticket_type': ref.ticket_type,
            'status': ref.status,
            'kind': ref.kind,
            'row_count': 0,
            'rows_with_ticket_id': 0,
            'compatible_rows': 0,
            'sample_rows': [],
        }
        sql = f'SELECT TOP (500) * FROM {ref.qualified}'
        with connection.cursor() as cursor:
            try:
                cursor.execute(sql)
                cols = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = dict(zip(cols, raw_tuple))
                    stat['row_count'] += 1
                    tid = _cell(raw.get('TicketID'))
                    if tid:
                        stat['rows_with_ticket_id'] += 1
                    if ref.kind == 'BasicInfo':
                        mapped = map_basic_info_row(ref, raw)
                    else:
                        mapped = map_workflow_row(ref, raw)
                    if mapped:
                        stat['compatible_rows'] += 1
                        if len(stat['sample_rows']) < sample_limit:
                            stat['sample_rows'].append({
                                'ticket_id': mapped.get('ticket_id'),
                                'row_kind': mapped.get('_row_kind'),
                                'preview': {k: v for k, v in mapped.items() if not k.startswith('_')},
                            })
            except Exception as exc:
                stat['error'] = str(exc)
        total_rows += stat['row_count']
        total_with_ticket += stat['rows_with_ticket_id']
        total_compatible += stat['compatible_rows']
        table_stats.append(stat)

    return {
        'source_db': source_db,
        'source_alias': source_alias,
        'table_count': len(tables),
        'tables': table_stats,
        'total_rows_sampled': total_rows,
        'total_with_ticket_id': total_with_ticket,
        'total_compatible_rows': total_compatible,
        'is_approved': bool(config.is_approved),
        'sync_enabled': bool(config.sync_enabled),
        'schedule_mode': config.schedule_mode,
        'sync_interval_minutes': config.sync_interval_minutes,
        'selected_ticket_types': _selected_ticket_types(config),
        'selection_required': False,
    }


def build_bulk_import_excel_bytes(config) -> bytes:
    """Build Excel file in Bulk Import format from SDM_Moj."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from .ticket_analysis_bulk_import import BULK_IMPORT_COLUMNS

    rows = fetch_sdm_rows(config)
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
        ws.cell(row=2, column=col_idx, value=col.field_key).font = key_font
        ws.column_dimensions[get_column_letter(col_idx)].width = max(14, min(28, len(col.label) + 4))

    for row_idx, row in enumerate(rows, start=3):
        for col_idx, col in enumerate(BULK_IMPORT_COLUMNS, start=1):
            ws.cell(row=row_idx, column=col_idx, value=row.get(col.field_key, ''))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def run_sdm_import(config, user) -> dict[str, Any]:
    """Import mapped SDM rows into TicketAnalysis using bulk import merge rules."""
    from .ticket_analysis_bulk_import import run_ticket_analysis_bulk_import
    from .ticket_analysis_views import ensure_ticket_analysis_default_options

    if not config.selection_confirmed or not has_ticket_type_selection(config):
        return {
            'success': False,
            'message': 'Please select a Ticket Type and review the preview first.',
        }
    if not config.preview_approved:
        return {
            'success': False,
            'message': 'Preview approval (Step 1) is required.',
        }
    if not config.is_approved:
        return {
            'success': False,
            'message': 'Final import approval (Step 2) is required.',
        }

    ensure_ticket_analysis_default_options()
    rows = fetch_sdm_rows(config)
    clean_rows = []
    for row in rows:
        clean_rows.append({k: v for k, v in row.items() if not k.startswith('_')})

    result = run_ticket_analysis_bulk_import(clean_rows, user)
    result['duplicate_policy'] = (
        'No duplicate ticket_id records were created — existing records received empty fields only.'
    )
    config.last_sync_at = timezone.now()
    config.last_sync_status = 'success' if result.get('success') else 'error'
    config.last_sync_message = result.get('message') or ''
    config.last_sync_rows_fetched = len(clean_rows)
    config.last_sync_tickets_created = result.get('created') or 0
    config.last_sync_tickets_updated = result.get('updated') or 0
    config.save(update_fields=[
        'last_sync_at', 'last_sync_status', 'last_sync_message',
        'last_sync_rows_fetched', 'last_sync_tickets_created',
        'last_sync_tickets_updated', 'updated_at',
    ])
    return result


def run_sdm_import_safe(config, user, triggered_by: str = 'manual') -> dict[str, Any]:
    try:
        result = run_sdm_import(config, user)
        result['triggered_by'] = triggered_by
        return result
    except Exception as exc:
        logger.exception('SDM Ticket Analysis import failed')
        config.last_sync_at = timezone.now()
        config.last_sync_status = 'error'
        config.last_sync_message = str(exc)
        config.save(update_fields=['last_sync_at', 'last_sync_status', 'last_sync_message', 'updated_at'])
        return {'success': False, 'message': str(exc), 'triggered_by': triggered_by}


def _schedule_due(config, now) -> bool:
    if not config.sync_enabled or not config.is_approved or not config.preview_approved:
        return False
    if config.schedule_mode == 'manual':
        return False
    if not config.last_sync_at:
        return True
    delta = now - config.last_sync_at
    if config.schedule_mode == 'hourly':
        return delta >= timedelta(hours=1)
    if config.schedule_mode == 'daily':
        return delta >= timedelta(days=1)
    if config.schedule_mode == 'custom':
        mins = max(5, int(config.sync_interval_minutes or 60))
        return delta >= timedelta(minutes=mins)
    return False


def _sdm_import_schema_ready() -> bool:
    """True when TicketAnalysisSdmImportConfig table and wizard columns exist."""
    from django.db.utils import ProgrammingError

    from .models import TicketAnalysisSdmImportConfig

    try:
        TicketAnalysisSdmImportConfig.objects.filter(
            selection_confirmed=False,
            preview_approved=False,
        ).exists()
        return True
    except ProgrammingError as exc:
        msg = str(exc)
        if (
            'ticket_analysis_sdm_import_config' in msg
            or 'preview_approved' in msg
            or 'selection_confirmed' in msg
        ):
            logger.warning(
                'SDM Ticket Analysis import schema not ready — run: python manage.py migrate services'
            )
            return False
        raise


_sdm_import_proc = None


def spawn_due_sdm_ticket_analysis_imports():
    """Run the due SDM import outside the web process so page requests stay responsive."""
    global _sdm_import_proc
    import os
    import subprocess
    import sys
    from pathlib import Path

    if _sdm_import_proc is not None and _sdm_import_proc.poll() is None:
        return
    if not _sdm_import_schema_ready():
        return

    manage = Path(__file__).resolve().parents[1] / 'manage.py'
    if not manage.is_file():
        run_due_sdm_ticket_analysis_imports()
        return

    cmd = [sys.executable, str(manage), 'run_due_sdm_ticket_analysis_import']
    env = os.environ.copy()
    env['TAN_DISABLE_INAPP_SCHEDULER'] = '1'
    log_dir = Path(manage.parent) / 'ops' / 'logs'
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path(manage.parent)
    stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    log_path = log_dir / f'sdm_ticket_analysis_import_{stamp}.log'
    log_fh = open(log_path, 'a', encoding='utf-8', errors='replace')
    popen_kwargs = {
        'cwd': str(manage.parent),
        'env': env,
        'stdin': subprocess.DEVNULL,
        'stdout': log_fh,
        'stderr': subprocess.STDOUT,
        'close_fds': True,
    }
    if os.name == 'nt':
        popen_kwargs['creationflags'] = (
            getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        )
    else:
        popen_kwargs['start_new_session'] = True
    _sdm_import_proc = subprocess.Popen(cmd, **popen_kwargs)
    logger.info('SDM Ticket Analysis import spawned: %s', ' '.join(cmd))


def run_due_sdm_ticket_analysis_imports():
    """Called from background scheduler — import when interval is due."""
    from django.contrib.auth import get_user_model
    from django.db.utils import ProgrammingError

    from .models import TicketAnalysisSdmImportConfig

    if not _sdm_import_schema_ready():
        return []

    User = get_user_model()
    system_user = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
    if not system_user:
        return []

    now = timezone.now()
    results = []
    try:
        configs = TicketAnalysisSdmImportConfig.objects.filter(
            sync_enabled=True,
            is_approved=True,
            preview_approved=True,
            selection_confirmed=True,
        )
    except ProgrammingError as exc:
        if 'preview_approved' in str(exc) or 'selection_confirmed' in str(exc):
            logger.warning(
                'SDM Ticket Analysis import schema not ready — run: python manage.py migrate services'
            )
            return []
        raise

    for config in configs:
        if not _schedule_due(config, now):
            continue
        results.append(run_sdm_import_safe(config, system_user, triggered_by='scheduler'))
    return results


def build_preview_view_sql() -> str:
    """Generate LIVE SQL view for SDM → Ticket Analysis mapping preview."""
    parts: list[str] = []
    refs = discover_sdm_rpt_tables()

    for ref in refs:
        cols = _table_columns(ref.table_name, ref.db_name)
        if ref.kind == 'WorkFlow':
            select_cols = ', '.join([
                _col_expr(cols, 'TicketID'),
                _col_expr(cols, 'Steps'),
                _col_expr(cols, 'Operator Name', 'OperatorName'),
                _col_expr(cols, 'Operation Time', 'OperationTime'),
                _col_expr(cols, 'Description'),
                _col_expr(cols, '#', 'StepSeq'),
            ])
            parts.append(f"""
SELECT
    N'{ref.table_name}' AS source_table,
    N'{ref.ticket_type}' AS ticket_type,
    N'{ref.status}' AS status_bucket,
    N'workflow' AS row_kind,
    LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) AS ticket_id,
    [{ 'Steps' if 'Steps' in cols else 'Description' }] AS ism_action,
    [{ 'Description' if 'Description' in cols else 'Steps' }] AS ism_action_description,
    [{ 'Operator Name' if 'Operator Name' in cols else 'TicketID' }] AS ism_actioner,
    [{ 'Operation Time' if 'Operation Time' in cols else 'TicketID' }] AS ism_action_time,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS has_ticket_id,
    CASE
        WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N''
         AND (
              LTRIM(RTRIM(CAST([{ 'Steps' if 'Steps' in cols else 'Description' }] AS NVARCHAR(MAX)))) <> N''
              OR LTRIM(RTRIM(CAST([{ 'Description' if 'Description' in cols else 'Steps' }] AS NVARCHAR(MAX)))) <> N''
         )
        THEN 1 ELSE 0
    END AS is_compatible
FROM {ref.qualified}
""")
        else:
            parts.append(f"""
SELECT
    N'{ref.table_name}' AS source_table,
    N'{ref.ticket_type}' AS ticket_type,
    N'{ref.status}' AS status_bucket,
    N'basic' AS row_kind,
    LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) AS ticket_id,
    [{ 'Title' if 'Title' in cols else 'TicketID' }] AS ticket_title,
    [{ 'TicketType' if 'TicketType' in cols else 'TicketID' }] AS ticket_type_value,
    [{ 'Request Type' if 'Request Type' in cols else 'TicketID' }] AS request_type,
    [{ 'Project Name' if 'Project Name' in cols else 'TicketID' }] AS project_name,
    [{ 'Status' if 'Status' in cols else 'TicketID' }] AS ticket_status,
    [{ 'LastModified' if 'LastModified' in cols else 'TicketID' }] AS last_modified,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS has_ticket_id,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS is_compatible
FROM {ref.qualified}
""")

    if not parts:
        return """
CREATE OR ALTER VIEW dbo.vw_sdm_ticket_analysis_import_preview
AS
SELECT
    CAST(NULL AS NVARCHAR(128)) AS source_table,
    CAST(NULL AS NVARCHAR(16)) AS ticket_type,
    CAST(NULL AS NVARCHAR(16)) AS status_bucket,
    CAST(NULL AS NVARCHAR(16)) AS row_kind,
    CAST(NULL AS NVARCHAR(200)) AS ticket_id,
    CAST(NULL AS NVARCHAR(MAX)) AS ticket_title,
    CAST(NULL AS NVARCHAR(16)) AS ticket_type_value,
    CAST(NULL AS NVARCHAR(MAX)) AS request_type,
    CAST(NULL AS NVARCHAR(MAX)) AS project_name,
    CAST(NULL AS NVARCHAR(64)) AS ticket_status,
    CAST(NULL AS NVARCHAR(64)) AS last_modified,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_action,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_action_description,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_actioner,
    CAST(NULL AS NVARCHAR(64)) AS ism_action_time,
    CAST(0 AS BIT) AS has_ticket_id,
    CAST(0 AS BIT) AS is_compatible
WHERE 1 = 0;
"""

    # Normalize column lists - workflow and basic have different shapes; use unified outer view
    workflow_parts = []
    basic_parts = []
    for ref in refs:
        cols = _table_columns(ref.table_name, ref.db_name)
        if ref.kind == 'WorkFlow':
            workflow_parts.append(f"""
SELECT
    N'{ref.table_name}' AS source_table,
    N'{ref.ticket_type}' AS ticket_type,
    N'{ref.status}' AS status_bucket,
    N'workflow' AS row_kind,
    LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) AS ticket_id,
    CAST(NULL AS NVARCHAR(MAX)) AS ticket_title,
    N'{ref.ticket_type}' AS ticket_type_value,
    CAST(NULL AS NVARCHAR(MAX)) AS request_type,
    CAST(NULL AS NVARCHAR(MAX)) AS project_name,
    CAST(NULL AS NVARCHAR(64)) AS ticket_status,
    CAST(NULL AS NVARCHAR(64)) AS last_modified,
    {('[' + 'Steps' + ']') if 'Steps' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS ism_action,
    {('[' + 'Description' + ']') if 'Description' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS ism_action_description,
    {('[' + 'Operator Name' + ']') if 'Operator Name' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS ism_actioner,
    {('[' + 'Operation Time' + ']') if 'Operation Time' in cols else 'CAST(NULL AS NVARCHAR(64))'} AS ism_action_time,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS has_ticket_id,
    CASE
        WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N''
         AND (
              {("LTRIM(RTRIM(CAST([" + 'Steps' + "] AS NVARCHAR(MAX)))) <> N''") if 'Steps' in cols else '0=1'}
              OR {("LTRIM(RTRIM(CAST([" + 'Description' + "] AS NVARCHAR(MAX)))) <> N''") if 'Description' in cols else '0=1'}
         )
        THEN 1 ELSE 0
    END AS is_compatible
FROM {ref.qualified}
""")
        else:
            basic_parts.append(f"""
SELECT
    N'{ref.table_name}' AS source_table,
    N'{ref.ticket_type}' AS ticket_type,
    N'{ref.status}' AS status_bucket,
    N'basic' AS row_kind,
    LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) AS ticket_id,
    {('[' + 'Title' + ']') if 'Title' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS ticket_title,
    {('[' + 'TicketType' + ']') if 'TicketType' in cols else 'N\'' + ref.ticket_type + '\''} AS ticket_type_value,
    {('[' + 'Request Type' + ']') if 'Request Type' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS request_type,
    {('[' + 'Project Name' + ']') if 'Project Name' in cols else 'CAST(NULL AS NVARCHAR(MAX))'} AS project_name,
    {('[' + 'Status' + ']') if 'Status' in cols else 'N\'' + ref.status + '\''} AS ticket_status,
    {('[' + 'LastModified' + ']') if 'LastModified' in cols else 'CAST(NULL AS NVARCHAR(64))'} AS last_modified,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_action,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_action_description,
    CAST(NULL AS NVARCHAR(MAX)) AS ism_actioner,
    CAST(NULL AS NVARCHAR(64)) AS ism_action_time,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS has_ticket_id,
    CASE WHEN LTRIM(RTRIM(CAST([TicketID] AS NVARCHAR(200)))) <> N'' THEN 1 ELSE 0 END AS is_compatible
FROM {ref.qualified}
""")

    union_sql = '\nUNION ALL\n'.join(basic_parts + workflow_parts)
    return f"""
CREATE OR ALTER VIEW dbo.vw_sdm_ticket_analysis_import_preview
AS
{union_sql};
"""


def apply_preview_view():
    """Create/refresh dbo.vw_sdm_ticket_analysis_import_preview on WF database."""
    sql = build_preview_view_sql()
    with connection.cursor() as cursor:
        cursor.execute(sql)
    return True
