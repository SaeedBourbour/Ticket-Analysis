"""CSV-to-database materializer for the Ticket Analysis New SFTP source."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import (
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewImportRun,
    TicketAnalysisNewRawRow,
    TicketAnalysisNewSdmSnapshot,
    TicketAnalysisNewSourceFile,
    TicketAnalysisNewWorkflowEvent,
)
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_form_options import (
    _load_form_options_from_db,
    clear_form_option_cache,
    pick_project_from_wf_row,
    resolve_project_raw_value,
)
from .ticket_analysis_new_pickup import active_pickup_ticket_ids
from .ticket_analysis_new_encoding import normalize_csv_column_name, normalize_display_text
from .ticket_analysis_new_relational import canonical_source_csv
from .ticket_analysis_new_datasource_registry import (
    effective_source_order,
    get_type_source_spec,
)
from .ticket_analysis_new_sftp import (
    DownloadedCsv,
    OPTIONAL_CSV_FILES,
    download_csv_bundle,
    local_csv_bundle,
    open_sdm_csv_text,
)

logger = logging.getLogger(__name__)
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

SOURCE_ORDER = (
    'TBL_UM_USER.csv',
    'TBL_UM_GROUP.csv',
    'TBL_FORMCONF_OPTIONS.csv',
    'NF_SYS_PROCESS.csv',
    'TBL_WFNR_DATASOURCE.csv',
    'TBL_WFNSI_DATASOURCE.csv',
    'TBL_WFVDI_DATASOURCE.csv',
    'TBL_WFVMR_DATASOURCE.csv',
    'TBL_WFPMR_DATASOURCE.csv',
    'TBL_WFPSR_DATASOURCE.csv',
    'TBL_WFOSR_DATASOURCE.csv',
    'TBL_WFOPS_DATASOURCE.csv',
    'NF_SYS_PROCESS_RECORD.csv',
    'TBL_DATASTORE.csv',
    'TBL_WF_TABLECOMPONENT_INFO.csv',
)

REQUIRED_HEADERS = {
    'TBL_UM_USER.csv': {'USER_ID', 'USERNAME', 'FULLNAME'},
    'TBL_UM_GROUP.csv': {'GROUP_ID', 'GROUP_NAME'},
    'NF_SYS_PROCESS.csv': {
        'PROCESSID', 'ORDERID', 'TITLE', 'CREATORID', 'CREATETIME',
        'PROCESSSTATUS', 'LASTUPDATETIME', 'PARTICIPANT',
    },
    'NF_SYS_PROCESS_RECORD.csv': {
        'ID', 'PROCESSID', 'OPERATETIME', 'OPERATORID', 'OPERATORNAME',
        'WORKITEMID', 'WORKITEMNAME', 'NEXTSTEP', 'ASSIGNTO',
    },
    'TBL_DATASTORE.csv': {'ID', 'PROCESSID', 'FIELDID'},
    'TBL_FORMCONF_OPTIONS.csv': {'ID', 'OPTIONLABEL'},
    'TBL_WF_TABLECOMPONENT_INFO.csv': {'ID', 'DATASTORE_ID', 'VALUE'},
}

TYPE_SOURCES = {
    'TBL_WFNR_DATASOURCE.csv': {
        'type': 'NR',
        'title': ('CNRTITLE_',),
        'project': ('CNRPROJECTNAME_', 'CNRPROJECTLIST_', 'CNRPROJECTCUSTOM_'),
        'request': ('CNRREQUESTACCESS_',),
    },
    'TBL_WFNSI_DATASOURCE.csv': {
        'type': 'NSI',
        'title': ('CNSITITLE_', 'CNSIDESCRIPTION_'),
        'project': ('CNSIPROJECTNAME_', 'CNSIOTHERPROJECT'),
        'request': ('CNSIREQUESTTYPE_',),
    },
    'TBL_WFVDI_DATASOURCE.csv': {
        'type': 'VDI',
        'title': ('CVDITITLE_', 'CVDIDECRIPTION_', 'CVDIDESCRIPTION_'),
        'project': ('CVDIPROJECTNAME_',),
        'request': ('CVDIREQUESTTYPE_',),
    },
    'TBL_WFVMR_DATASOURCE.csv': {
        'type': 'VMR',
        'title': ('CVMTITLE_', 'CVMRDECRIPTION_'),
        'project': ('CVMRPROJECTNAME_', 'CVMRMAINPROJECT_', 'VMRPROJECTNAMEMULTITWO_'),
        'request': ('CVMREQUESTTYPE_', 'CVMRREQUESTMODI_'),
    },
    'TBL_WFPMR_DATASOURCE.csv': {
        'type': 'PMR',
        'title': ('CPMRTITLE_', 'CPMRTITLEPOWEROFF_'),
        'project': ('CPMRPROJECTNAME_',),
        'request': ('CPMRREQUESTTYPE_', 'CPMRTYPEOFREQUEST_', 'CPMRPOWEROFREQUESTYP_'),
    },
    'TBL_WFPSR_DATASOURCE.csv': {
        'type': 'PSR',
        'title': ('BWTITLE_',),
        'project': ('CPSRPROJECTCUSTOM_',),
        'request': ('CRREQUESTTYPECREATE_',),
    },
    'TBL_WFOSR_DATASOURCE.csv': {
        'type': 'OSR',
        'title': ('COSRTITLE_',),
        'project': ('COSRRELATEDPROJECT_',),
        'request': ('COSRREQUESTTYPE_', 'CORREQUESTFOR_'),
    },
    'TBL_WFOPS_DATASOURCE.csv': {
        'type': 'OPS',
        'title': ('COPSHIFTRTITLE_',),
        'project': ('COPCPROJECTNAME_', 'CROCPPROJECTNAME_', 'COPCOTHERPROJECTNAME_'),
        'request': ('OPENSHIFTRREQUESTTYPE_', 'COCPTYPEOFREQUEST_', 'CROCPUSERREQUESTTYPE_'),
    },
}

QUEUE_GROUP_NAMES = {
    'ism-sm-requestanalyze',
    'ism_sm_requestanalyze',
    'ics-sm-requestanalyze',
    'ics_sm_requestanalyze',
}


def _clean(value: Any) -> str:
    return normalize_display_text(value)


def _first(row: dict[str, str], names: Iterable[str]) -> str:
    for name in names:
        value = _clean(row.get(name))
        if value and value.casefold() not in {'null', 'none', 'nan'}:
            return value
    return ''


def _resolve_user(users: dict[str, str], user_id: Any) -> str:
    """Map CREATORID / MANAGER_USER_* to display name with tolerant id matching."""
    uid = _clean(user_id)
    if not uid:
        return ''
    if uid in users:
        return users[uid]
    if uid.isdigit():
        stripped = uid.lstrip('0') or '0'
        for candidate in (stripped, str(int(uid))):
            if candidate in users:
                return users[candidate]
    return uid


def _merge_draft(draft: dict[str, Any], updates: dict[str, Any]) -> None:
    """Apply updates without blanking fields already set from an earlier CSV row."""
    for key, value in updates.items():
        if key == 'last_modified_at':
            if value and (not draft.get(key) or value > draft.get(key)):
                draft[key] = value
            continue
        if key == 'last_modified':
            if _clean(value):
                draft[key] = _clean(value)[:64]
            continue
        if key == 'raw_data' and isinstance(value, dict):
            merged = dict(draft.get('raw_data') or {})
            merged.update({k: v for k, v in value.items() if _clean(v)})
            draft['raw_data'] = merged
            continue
        if isinstance(value, str):
            if value.strip():
                draft[key] = value
        elif value is not None:
            draft[key] = value


def _parse_dt(value: Any) -> datetime | None:
    text = _clean(value)
    if not text:
        return None
    parsed = parse_datetime(text.replace('Z', '+00:00'))
    if parsed is None:
        for fmt, width in (
            ('%Y-%m-%d %H:%M:%S.%f', 26),
            ('%Y-%m-%d %H:%M:%S', 19),
            ('%Y-%m-%d', 10),
        ):
            try:
                parsed = datetime.strptime(text[:width], fmt)
                break
            except ValueError:
                continue
    if parsed and settings.USE_TZ and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _status_bucket(value: Any) -> str:
    status = _clean(value).casefold()
    if status in {'completed', 'complete', 'closed', 'done'}:
        return 'Completed'
    if status in {'abort', 'aborted', 'deleted', 'cancelled', 'canceled'}:
        return 'Aborted'
    return 'Running'


def _ticket_type(ticket_id: str, fallback: str = '') -> str:
    parts = normalize_ticket_id(ticket_id).split('-')
    value = parts[1].upper() if len(parts) > 2 else fallback.upper()
    return 'OPS' if value == 'OCP' else value


def _principal_tokens(value: Any) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for token in _clean(value).replace(',', ';').split(';'):
        kind, sep, ident = token.strip().partition(':')
        if sep and kind.casefold() in {'user', 'group'} and ident.strip():
            result.append((kind.casefold(), ident.strip()))
    return result


def _principal_display(value: Any, users: dict[str, str], groups: dict[str, str]) -> str:
    labels: list[str] = []
    for kind, ident in _principal_tokens(value):
        labels.append(
            (users if kind == 'user' else groups).get(ident)
            or f'{kind.title()} {ident}'
        )
    return ', '.join(dict.fromkeys(labels)) or _clean(value)


def _is_queue_principal(value: Any, groups: dict[str, str]) -> bool:
    raw = _clean(value).casefold()
    if any(name in raw for name in QUEUE_GROUP_NAMES):
        return True
    for kind, ident in _principal_tokens(value):
        if kind == 'group' and (groups.get(ident) or '').casefold() in QUEUE_GROUP_NAMES:
            return True
    return False


def _create_step_label(ticket_type: str) -> str:
    ttype = (ticket_type or '').strip().upper()
    return f'Create {ttype}' if ttype else 'Create'


def _workflow_step_text(row: dict[str, str]) -> str:
    return ' '.join(
        _clean(row.get(name))
        for name in ('WORKITEMNAME', 'NEXTSTEP', 'BUSINESSSTATUS', 'MEMO', 'STEPID')
    ).casefold()


def _workflow_perform_method(row: dict[str, str]) -> str:
    return _clean(row.get('PERFORMMETHOD')).casefold()


def _creator_step_completed(events: list[dict[str, str]], ticket_type: str) -> bool:
    """Creator passed: workflow step Create {TYPE} with Operation Mode = Create."""
    create_label = _create_step_label(ticket_type).casefold()
    for row in events:
        step = _workflow_step_text(row)
        if create_label not in step and step.strip() != create_label:
            continue
        method = _workflow_perform_method(row)
        if method in ('', 'create'):
            return True
    return False


def _manager_approve_accepted(events: list[dict[str, str]]) -> bool:
    """Manager Approve step completed with Accept."""
    for row in events:
        step = _workflow_step_text(row).replace('to ', ' ')
        if 'manager approve' not in step:
            continue
        method = _workflow_perform_method(row)
        status = _clean(row.get('BUSINESSSTATUS')).casefold()
        if method == 'accept' or status in ('accept', 'accepted'):
            return True
    return False


def _workflow_assigned_to_requestanalyze(
    events: list[dict[str, str]],
    *,
    principal: str,
    groups: dict[str, str],
) -> bool:
    """Assign To / participant must be ICS-SM-REQUESTANALYZE (or ISM alias)."""
    if _is_queue_principal(principal, groups):
        return True
    for row in events:
        assign = row.get('ASSIGNTO') or ''
        if _is_queue_principal(assign, groups):
            return True
        for field in ('OPERATORNAME', 'WORKITEMNAME', 'NEXTSTEP', 'MEMO'):
            text = _clean(row.get(field)).casefold()
            if any(name in text for name in QUEUE_GROUP_NAMES):
                return True
    return False


def _is_all_tickets_queue_eligible(
    draft: dict[str, Any],
    workflow_events: list[dict[str, str]],
    *,
    principal: str,
    groups: dict[str, str],
) -> bool:
    """
    Running tickets waiting at ICS-SM-REQUESTANALYZE:
    history includes To Manager Approve + To Analyze 1, and queue assignment on participant/steps.
    """
    from .ticket_analysis_new_all_tickets_queue import workflow_events_match_all_tickets_queue

    if draft.get('status_bucket') != 'Running':
        return False
    if not workflow_events_match_all_tickets_queue(workflow_events):
        return False
    return _workflow_assigned_to_requestanalyze(
        workflow_events,
        principal=principal,
        groups=groups,
    )


def _natural_key(source_name: str, row: dict[str, str], row_number: int) -> str:
    source_name = canonical_source_csv(source_name)
    candidates = {
        'NF_SYS_PROCESS.csv': ('PROCESSID', 'ORDERID'),
        'NF_SYS_PROCESS_RECORD.csv': ('ID', 'PROCESSID'),
        # USER_ID/GROUP_ID are process-scoped in the SDM export.
        'TBL_UM_USER.csv': ('PROCESSID', 'USER_ID'),
        'TBL_UM_GROUP.csv': ('PROCESSID', 'GROUP_ID'),
        'TBL_FORMCONF_OPTIONS.csv': ('ID',),
        'TBL_WF_TABLECOMPONENT_INFO.csv': ('ID',),
    }.get(source_name)

    if source_name == 'TBL_DATASTORE.csv':
        # ID is exported in scientific notation and is not unique. Preserve
        # distinct field values while deduping identical snapshots.
        fields = (
            'PROCESSID', 'WORKITEMINDEX', 'FORMID', 'FIELDID',
            'BUSINESSMODELID', 'STRINGVALUE', 'NUMBERVALUE',
            'DATEVALUE', 'FIELDTYPE', 'CREATE_DATE',
        )
        identity = '\x1f'.join(_clean(row.get(name)) for name in fields)
        return 'datastore:' + hashlib.sha256(identity.encode('utf-8')).hexdigest()

    if candidates is None:
        # Dynamic WF datasource tables share these columns. Unknown lookup
        # files fall back to a stable content hash instead of row_number,
        # which would create duplicates whenever SFTP order changes.
        candidates = ('PROCESSID', 'ORDERID', 'WORKITEMINDEX')
    key = '|'.join(_clean(row.get(name)) for name in candidates)
    if key.strip('|'):
        return key[:512]

    serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return 'row:' + hashlib.sha256(serialized.encode('utf-8')).hexdigest()


def _raw_object(batch_id: str, source_name: str, row_number: int, row: dict[str, str]):
    serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return TicketAnalysisNewRawRow(
        batch_id=batch_id,
        source_name=source_name.removesuffix('.csv'),
        row_number=row_number,
        natural_key=_natural_key(source_name, row, row_number),
        row_hash=hashlib.sha256(serialized.encode('utf-8')).hexdigest(),
        payload=row,
    )


def _normalize_header_key(name: object) -> str:
    """Strip BOM/whitespace and uppercase so ProcessId / PROCESSID match."""
    text = normalize_csv_column_name(name)
    return text.upper() if text else ''


def _read_csv_rows(path: Path):
    from .ticket_analysis_new_sftp import open_sdm_csv_text

    stream = open_sdm_csv_text(path, encoding='utf-8-sig', newline='')
    reader = csv.DictReader(stream)
    headers = [_normalize_header_key(h) for h in (reader.fieldnames or [])]
    if not headers or not any(headers):
        stream.close()
        raise ValueError(f'{path.name}: CSV header is empty.')
    try:
        for number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f'{path.name}:{number}: row has more values than header columns.')
            normalized: dict[str, str] = {}
            for k, v in row.items():
                key = _normalize_header_key(k)
                if not key:
                    continue
                # Prefer first occurrence; PROCESS_ID → PROCESSID alias
                if key == 'PROCESS_ID':
                    key = 'PROCESSID'
                elif key == 'ORDER_ID':
                    key = 'ORDERID'
                if key not in normalized:
                    normalized[key] = _clean(v)
            yield number, normalized
    finally:
        stream.close()


def _validate_headers(source_name: str, headers: list[str]) -> None:
    from .ticket_analysis_new_datasource_registry import is_wf_datasource_csv
    from .ticket_analysis_new_relational import canonical_source_csv

    # Normalize filename (_utf8.csv → .csv) so WF*_DATASOURCE rules apply.
    canonical = canonical_source_csv(source_name)
    required = REQUIRED_HEADERS.get(canonical) or REQUIRED_HEADERS.get(source_name)
    if required is None:
        required = {'PROCESSID', 'ORDERID'} if is_wf_datasource_csv(canonical) else set()
    # Case-insensitive header match (CSV may ship ProcessId / processid / PROCESSID).
    present = {
        normalize_csv_column_name(h).upper()
        for h in (headers or [])
        if normalize_csv_column_name(h)
    }
    # Common aliases for process/order ids from SDM exports
    alias_map = {
        'PROCESS_ID': 'PROCESSID',
        'PROCESSID': 'PROCESSID',
        'ORDER_ID': 'ORDERID',
        'ORDERID': 'ORDERID',
    }
    normalized_present = {alias_map.get(h, h) for h in present}
    missing = sorted(
        req for req in required
        if req.upper() not in present and req.upper() not in normalized_present
    )
    if missing:
        raise ValueError(f'{source_name}: missing required columns: {", ".join(missing)}')


_CRITICAL_SFTP_FILES = frozenset({
    'NF_SYS_PROCESS.csv',
    'NF_SYS_PROCESS_RECORD.csv',
})


def _bundle_unchanged(bundle: list[DownloadedCsv]) -> bool:
    """True only when every file hash matches the last success AND none are fallbacks.

    Fallback reuse (WinError / locked finalize) keeps the *old* local dump; treating
    that as unchanged was skipping SQL upsert and leaving All Tickets stale while
    upstream SDM already had newer tickets.
    """
    if any(getattr(item, 'from_fallback', False) for item in bundle):
        return False
    latest = (
        TicketAnalysisNewImportRun.objects
        .filter(status='success')
        .order_by('-finished_at')
        .prefetch_related('source_files')
        .first()
    )
    if not latest:
        return False
    old = {item.filename: item.sha256 for item in latest.source_files.all()}
    if not old:
        return False
    # New critical file in bundle that was missing last run → not unchanged.
    for item in bundle:
        if item.filename in _CRITICAL_SFTP_FILES and item.filename not in old:
            return False
        if old.get(item.filename) != item.sha256:
            return False
    # Bundle missing a critical file that we previously imported → reprocess.
    for name in _CRITICAL_SFTP_FILES:
        if name in old and name not in {i.filename for i in bundle}:
            return False
    return True


def _force_reload_critical_sftp_tables() -> dict[str, Any]:
    """Upsert PROCESS/RECORD (+ UM group) from local SDM_Data into tan_sftp_*."""
    from .ticket_analysis_new_csv_load import default_sdm_data_dir, load_csv_file
    from .ticket_analysis_new_sftp import resolve_sdm_csv_path

    folder = default_sdm_data_dir()
    names = (
        'NF_SYS_PROCESS.csv',
        'NF_SYS_PROCESS_RECORD.csv',
        'TBL_UM_GROUP.csv',
        'TBL_UM_USER.csv',
    )
    out: dict[str, Any] = {}
    for name in names:
        path = resolve_sdm_csv_path(folder / name)
        if not path.is_file():
            out[name] = {'skipped': True, 'reason': 'missing'}
            continue
        try:
            out[name] = load_csv_file(path)
        except Exception as exc:
            logger.exception('Critical table reload failed for %s', name)
            out[name] = {'skipped': True, 'reason': str(exc)[:300]}
    return out


def _deploy_reject_tickets_view_quiet() -> None:
    """Rebuild Reject live table + thin SSMS views (never leave heavy views as the UI surface)."""
    try:
        from .ticket_analysis_new_reject_tickets import refresh_reject_tickets_live

        n = refresh_reject_tickets_live(redeploy_definition=True)
        logger.info('Reject tickets live refreshed: %s row(s)', n)
    except Exception:
        logger.exception('Reject tickets live refresh failed')


def _new_draft(ticket_id: str, process_id: str = '') -> dict[str, Any]:
    return {
        'ticket_id': normalize_ticket_id(ticket_id),
        'process_id': process_id,
        'title': '',
        'assignee': '',
        'manager': '',
        'creator': '',
        'project_name': '',
        'request_type': '',
        'ticket_type': _ticket_type(ticket_id),
        'status_bucket': 'Running',
        'source_table': '',
        'created_at_source': None,
        'closed_at_source': None,
        'last_modified_at': None,
        'last_modified': '',
        'queue_eligible': False,
        'raw_data': {},
        '_principal': '',
    }


def _flush_raw(buffer: list[TicketAnalysisNewRawRow]) -> int:
    if not buffer:
        return 0
    TicketAnalysisNewRawRow.objects.bulk_create(buffer, batch_size=250)
    count = len(buffer)
    buffer.clear()
    return count


def _stage_raw_row(
    store: dict[str, TicketAnalysisNewRawRow],
    *,
    batch_id: str,
    source_name: str,
    row_number: int,
    row: dict[str, str],
) -> tuple[bool, bool]:
    """
    Upsert one CSV row into the per-file store keyed by natural_key.
    Returns (stored, skipped_identical_duplicate).
    """
    nk = _natural_key(source_name, row, row_number)
    obj = _raw_object(batch_id, source_name, row_number, row)
    previous = store.get(nk)
    if previous is None:
        store[nk] = obj
        return True, False
    if previous.row_hash == obj.row_hash:
        return False, True
    store[nk] = obj
    return True, False


def _relational_flush_row_interval() -> int:
    return max(500, int(getattr(settings, 'TAN_RELATIONAL_FLUSH_ROWS', 2500)))


def _publish_current_ticket_steps_quiet() -> bool:
    from django.core.management import call_command

    try:
        call_command('publish_tan_pickup_phase')
    except Exception:
        logger.exception('Source import finished but Ticket Analysis publication failed')
        return False
    return True


def _reconnect_default_db() -> None:
    try:
        from .ticket_analysis_new_all_tickets_live import reconnect_default_db

        reconnect_default_db()
    except Exception:
        from django.db import close_old_connections, connection

        try:
            close_old_connections()
        except Exception:
            pass
        try:
            connection.close()
        except Exception:
            pass
        try:
            connection.ensure_connection()
        except Exception:
            logger.exception('DB reconnect failed')


def _refresh_all_tickets_live_quiet(*, include_descriptions=True) -> None:
    """Rebuild descriptions + All Tickets / QA live tables. Does not lock the UI."""
    try:
        from .ticket_analysis_new_descriptions import refresh_ticket_descriptions_live

        if include_descriptions:
            refresh_ticket_descriptions_live()
    except Exception:
        logger.exception('Ticket descriptions live refresh failed')
        _reconnect_default_db()
    try:
        from .ticket_analysis_new_all_tickets_live import refresh_all_tickets_live

        _reconnect_default_db()
        refresh_all_tickets_live()
    except Exception:
        logger.exception('All Tickets live queue refresh failed')
        _reconnect_default_db()
        try:
            from .ticket_analysis_new_all_tickets_live import refresh_all_tickets_live

            refresh_all_tickets_live(redeploy_definition=False)
        except Exception:
            logger.exception('All Tickets live retry also failed')
            _reconnect_default_db()
    try:
        from .ticket_analysis_new_qa_page import refresh_qa_tickets_live

        _reconnect_default_db()
        refresh_qa_tickets_live()
    except Exception:
        logger.exception('QA live refresh failed')
        _reconnect_default_db()
    try:
        from .ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

        _reconnect_default_db()
        refresh_dashboard_sample(row_cap=1000)
    except Exception:
        logger.exception('Dashboard sample refresh failed')
        _reconnect_default_db()


def _deploy_bi_view_quiet(*, materialize: bool = True) -> None:
    """Keep CURRENT BI aliases + FAST PBI views wired after each SFTP sync.

    ``materialize=False`` only rewires thin CURRENT aliases (no SELECT INTO).
    """
    try:
        from .ticket_analysis_new_bi_periods import _ensure_current_period_views

        _ensure_current_period_views()
    except Exception:
        logger.exception('BI CURRENT view ensure failed')
    if not materialize:
        return
    try:
        from .ticket_analysis_new_bi_view import deploy_vw_tan_bi_ticket_steps

        # Sync refreshes the current CreateDate period (2025-2026); full history
        # is rebuilt by deploy_tan_sftp_views.
        deploy_vw_tan_bi_ticket_steps(current_only=True)
    except Exception:
        logger.exception('BI ticket-step view deploy failed')
    try:
        from .ticket_analysis_new_bi_capacity import deploy_vw_tan_bi_capacity

        deploy_vw_tan_bi_capacity(current_only=True)
    except Exception:
        logger.exception('BI capacity view deploy failed')
    try:
        from .ticket_analysis_new_workflow_page import deploy_vw_tan_workflow_tickets

        deploy_vw_tan_workflow_tickets()
    except Exception:
        logger.exception('Workflow tickets view deploy failed')
    try:
        from .ticket_analysis_new_pbi_views import deploy_pbi_report_views

        deploy_pbi_report_views(refresh_delivery=True, materialize_delivery=False, fast=True)
    except Exception:
        logger.exception('FAST Power BI report views deploy failed')
    try:
        from .ticket_analysis_new_qa_page import refresh_qa_tickets_live

        refresh_qa_tickets_live()
    except Exception:
        logger.exception('QA live queue refresh failed')
    # Do NOT materialize tan_workflow_steps_report / full description rebuild here.
    # Those take minutes, hold SQL locks, and starve Waitress workers (IIS → HTTP 502).
    # Ops: python manage.py refresh_tan_workflow_steps_report --skip-checks


def _flush_relational_raw_store(
    source_name: str,
    file_headers: list[str],
    raw_store: dict[str, TicketAnalysisNewRawRow],
) -> tuple[int, int]:
    import time as _time

    from django.db import DatabaseError, OperationalError, close_old_connections

    from .ticket_analysis_new_relational import skip_relational_upsert, upsert_rows, use_relational_storage

    if not use_relational_storage() or skip_relational_upsert(source_name) or not raw_store:
        return 0, 0
    entries = [(o.natural_key, o.row_hash, o.payload) for o in raw_store.values()]
    raw_store.clear()
    chunk_size = 40 if len(file_headers) >= 200 else 100
    last_exc: Exception | None = None
    max_attempts = 8
    for attempt in range(1, max_attempts + 1):
        try:
            return upsert_rows(source_name, file_headers, entries, chunk_size=chunk_size)
        except (OperationalError, DatabaseError) as exc:
            last_exc = exc
            if not _is_transient_sql_error(exc) or attempt >= max_attempts:
                raise
            logger.warning(
                'Relational upsert transient SQL retry %s/%s for %s: %s',
                attempt,
                max_attempts,
                source_name,
                exc,
            )
            try:
                close_old_connections()
            except Exception:
                pass
            # TCP 10060 / link flaps need longer backoff than deadlocks.
            _time.sleep(min(3.0 * attempt, 45.0))
    assert last_exc is not None
    raise last_exc


def _is_transient_sql_error(exc: BaseException) -> bool:
    msg = str(exc).casefold()
    return any(
        token in msg
        for token in (
            '1205',  # deadlock
            'deadlock',
            '40001',
            '1222',  # lock request timeout
            'lock request time out',
            '08s01',  # communication link failure
            '10060',  # TCP timeout
            '10054',  # connection reset
            '10053',  # software caused connection abort
            'hy000',
            'tcp provider',
            'communication link failure',
            'connection is busy',
            'broken pipe',
            'server closed the connection',
            'login timeout',
            'connection timed out',
            'forcibly closed',
        )
    )


def _bulk_create_with_deadlock_retry(model_manager, rows, *, batch_size: int = 100, attempts: int = 6):
    """Retry SQL Server deadlocks / lock timeouts / dropped connections on bulk_create."""
    import time as _time

    from django.db import OperationalError, DatabaseError, close_old_connections

    last_exc: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            model_manager.bulk_create(rows, batch_size=batch_size)
            return
        except (OperationalError, DatabaseError) as exc:
            last_exc = exc
            if not _is_transient_sql_error(exc):
                raise
            if attempt >= attempts:
                raise
            logger.warning(
                'bulk_create transient SQL retry %s/%s (%s rows): %s',
                attempt,
                attempts,
                len(rows),
                exc,
            )
            try:
                close_old_connections()
            except Exception:
                pass
            _time.sleep(min(1.5 * attempt, 12.0))
    if last_exc:
        raise last_exc


def _flush_workflow_event_store(event_store: dict[str, TicketAnalysisNewWorkflowEvent]) -> int:
    if not event_store:
        return 0
    events = list(event_store.values())
    event_store.clear()
    for offset in range(0, len(events), 100):
        _bulk_create_with_deadlock_retry(
            TicketAnalysisNewWorkflowEvent.objects,
            events[offset : offset + 100],
            batch_size=100,
        )
    return len(events)


def _backfill_workflow_event_ticket_ids(
    batch_id: str,
    process_to_ticket: dict[str, str],
) -> int:
    """Fill empty workflow_event.ticket_id from process→ticket map (set-based).

    django-mssql's cursor.executemany expects ``%s`` placeholders (not ``?``);
    ``?`` triggers TypeError during format_sql.
    """
    if not process_to_ticket:
        return 0
    from django.db import connection as db_connection

    mapping_rows = [
        (batch_id, str(pid)[:256], str(tid)[:128])
        for pid, tid in process_to_ticket.items()
        if pid and tid
    ]
    if not mapping_rows:
        return 0

    with db_connection.cursor() as cur:
        cur.execute(
            """
            IF OBJECT_ID('tempdb..#tan_process_ticket_map') IS NOT NULL
                DROP TABLE #tan_process_ticket_map;
            CREATE TABLE #tan_process_ticket_map (
                batch_id NVARCHAR(64) NOT NULL,
                process_id NVARCHAR(256) NOT NULL,
                ticket_id NVARCHAR(128) NOT NULL
            );
            CREATE CLUSTERED INDEX IX_tan_ptm_pid
                ON #tan_process_ticket_map (batch_id, process_id);
            """
        )
        # Chunked multi-row INSERT with %s (mssql backend-safe).
        chunk_size = 200
        for offset in range(0, len(mapping_rows), chunk_size):
            chunk = mapping_rows[offset : offset + chunk_size]
            placeholders = ','.join(['(%s, %s, %s)'] * len(chunk))
            params: list[str] = []
            for row in chunk:
                params.extend(row)
            cur.execute(
                f"""
                INSERT INTO #tan_process_ticket_map (batch_id, process_id, ticket_id)
                VALUES {placeholders}
                """,
                params,
            )
        cur.execute(
            """
            UPDATE e
            SET e.ticket_id = m.ticket_id
            FROM dbo.ticket_analysis_new_workflow_event AS e
            INNER JOIN #tan_process_ticket_map AS m
              ON m.batch_id = e.batch_id
             AND m.process_id = e.process_id
            WHERE NULLIF(e.ticket_id, N'') IS NULL
            """
        )
        updated = int(getattr(cur, 'rowcount', 0) or 0)
        cur.execute('DROP TABLE #tan_process_ticket_map')
    return updated


def _record_import_table_history(
    run,
    *,
    batch_id: str,
    source_files: dict,
    stats: dict,
) -> int:
    """Persist per-CSV/table row counts for this import (historical 5h snapshots)."""
    from .models import TicketAnalysisNewTableHistory
    from .ticket_analysis_new_relational import (
        count_rows,
        normalize_source_key,
        source_table_name,
        use_relational_storage,
    )

    rel = (stats or {}).get('_relational') or {}
    rows_out: list[TicketAnalysisNewTableHistory] = []
    now = timezone.now()
    for filename, file_record in source_files.items():
        key = normalize_source_key(filename)
        bucket = rel.get(filename) or rel.get(key) or {}
        table_name = ''
        table_count = 0
        if use_relational_storage():
            try:
                table_name = source_table_name(filename)
                table_count = int(count_rows(key) or 0)
            except Exception:
                logger.exception('table history count failed for %s', filename)
        rows_out.append(
            TicketAnalysisNewTableHistory(
                run=run,
                batch_id=batch_id,
                filename=filename,
                sql_table_name=table_name[:128],
                csv_row_count=int(getattr(file_record, 'row_count', 0) or 0),
                table_row_count=table_count,
                rows_upserted=int(bucket.get('upserted') or 0),
                rows_unchanged=int(bucket.get('unchanged') or 0),
                status=str(getattr(file_record, 'status', '') or '')[:32],
                captured_at=now,
            )
        )
    if not rows_out:
        return 0
    TicketAnalysisNewTableHistory.objects.bulk_create(rows_out, batch_size=100)
    return len(rows_out)


def _bulk_create_raw_rows(rows: list[TicketAnalysisNewRawRow]) -> int:
    if not rows:
        return 0
    for offset in range(0, len(rows), 250):
        _bulk_create_with_deadlock_retry(
            TicketAnalysisNewRawRow.objects,
            rows[offset : offset + 250],
            batch_size=250,
        )
    return len(rows)


def _workflow_event_key(row: dict[str, str], *, row_number: int) -> str:
    record_id = _clean(row.get('ID'))
    if record_id:
        return f'id:{record_id}'
    process_id = _clean(row.get('PROCESSID'))
    workitem = _clean(row.get('WORKITEMID'))
    operate = _clean(row.get('OPERATETIME'))
    return f'synthetic:{process_id}|{workitem}|{operate}|{row_number}'


def _delete_raw_rows_batch(batch_id: str, chunk_size: int = 5000) -> int:
    """Delete raw rows in chunks to limit SQL Server transaction log growth."""
    total = 0
    while True:
        ids = list(
            TicketAnalysisNewRawRow.objects.filter(batch_id=batch_id)
            .values_list('pk', flat=True)[:chunk_size]
        )
        if not ids:
            break
        deleted, _ = TicketAnalysisNewRawRow.objects.filter(pk__in=ids).delete()
        total += deleted
    return total


def _purge_batch_data(batch_id: str) -> None:
    """Remove partial/failed import rows so nothing duplicates the next successful run."""
    if not batch_id:
        return
    _delete_raw_rows_batch(batch_id)
    TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).delete()
    TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=batch_id).delete()


def _store_snapshot(batch_id: str) -> None:
    """Keep the legacy snapshot populated for pickup/action code during migration."""
    assigned = active_pickup_ticket_ids()
    source = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id)
    snapshots: list[TicketAnalysisNewSdmSnapshot] = []
    for ticket in source.iterator(chunk_size=1000):
        snapshots.append(TicketAnalysisNewSdmSnapshot(
            ticket_id=ticket.ticket_id,
            process_id=ticket.process_id,
            title=ticket.title,
            assignee=ticket.assignee,
            manager=ticket.manager,
            creator=ticket.creator,
            project_name=ticket.project_name,
            ticket_type=ticket.ticket_type,
            status_bucket=ticket.status_bucket,
            source_table=ticket.source_table,
            last_modified=ticket.last_modified,
            queue_eligible=ticket.queue_eligible and ticket.ticket_id not in assigned,
            sdm_fetched_at=timezone.now(),
        ))
        if len(snapshots) >= 100:
            TicketAnalysisNewSdmSnapshot.objects.bulk_create(snapshots, batch_size=100)
            snapshots.clear()
    if snapshots:
        TicketAnalysisNewSdmSnapshot.objects.bulk_create(snapshots, batch_size=100)


def rebuild_tan_snapshot_from_batch(batch_id: str | None = None) -> int:
    """Rebuild TicketAnalysisNewSdmSnapshot from imported tickets (fixes empty All Tickets)."""
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    batch_id = (batch_id or get_or_create_ta_new_config().active_batch_id or '').strip()
    if not batch_id:
        return 0
    with transaction.atomic():
        TicketAnalysisNewSdmSnapshot.objects.all().delete()
        _store_snapshot(batch_id)
    return TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True).count()


def _publish_batch(config: TicketAnalysisNewConfig, run: TicketAnalysisNewImportRun) -> None:
    with transaction.atomic():
        clear_form_option_cache(run.batch_id)
        _load_form_options_from_db.cache_clear()
        TicketAnalysisNewSdmSnapshot.objects.all().delete()
        _store_snapshot(run.batch_id)
        try:
            from .ticket_analysis_new_queue_refresh import refresh_all_tickets_from_workflow

            refresh_all_tickets_from_workflow(batch_id=run.batch_id, groups=None)
        except Exception:
            logger.exception('Post-publish All Tickets workflow refresh failed')
        now = timezone.now()
        config.active_batch_id = run.batch_id
        config.last_sync_at = now
        config.last_full_sync_at = now
        config.last_sync_status = 'success'
        config.last_sync_message = (
            f'{run.tickets_published} tickets and '
            f'{run.workflow_events_published} workflow events published.'
        )
        config.save(update_fields=[
            'active_batch_id', 'last_sync_at', 'last_full_sync_at',
            'last_sync_status', 'last_sync_message', 'updated_at',
        ])


def _cleanup_old_batches(active_batch_id: str) -> None:
    """Keep only the published batch — no duplicate ticket/raw copies in the database."""
    if not active_batch_id:
        return
    from .ticket_analysis_new_relational import keep_raw_json_storage

    if not keep_raw_json_storage():
        TicketAnalysisNewImportedTicket.objects.exclude(batch_id=active_batch_id).delete()
        TicketAnalysisNewWorkflowEvent.objects.exclude(batch_id=active_batch_id).delete()
        failed_batch_ids = list(
            TicketAnalysisNewImportRun.objects.filter(status='failed').values_list('batch_id', flat=True)
        )
        for failed_id in failed_batch_ids:
            if failed_id and failed_id != active_batch_id:
                TicketAnalysisNewImportedTicket.objects.filter(batch_id=failed_id).delete()
                TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=failed_id).delete()
        return
    orphan_ids = list(
        TicketAnalysisNewRawRow.objects.exclude(batch_id=active_batch_id)
        .values_list('batch_id', flat=True)
        .distinct()
    )
    for bid in orphan_ids:
        if bid:
            _delete_raw_rows_batch(bid)
    TicketAnalysisNewImportedTicket.objects.exclude(batch_id=active_batch_id).delete()
    TicketAnalysisNewWorkflowEvent.objects.exclude(batch_id=active_batch_id).delete()
    failed_batch_ids = list(
        TicketAnalysisNewImportRun.objects.filter(status='failed').values_list('batch_id', flat=True)
    )
    for failed_id in failed_batch_ids:
        if failed_id and failed_id != active_batch_id:
            _purge_batch_data(failed_id)


def _assert_sql_can_accept_import() -> None:
    """Refuse a multi-million-row load when the WF log cannot take more writes."""
    from django.db import connection

    if connection.vendor != 'microsoft':
        return
    from .sql_server_log_maintenance import collect_diagnostics

    diag = collect_diagnostics()
    size = float(diag.get('log_size_mb') or 0)
    used = float(diag.get('log_used_mb') or 0)
    pct = (used / size) if size > 0 else 0.0
    wait = str(diag.get('log_reuse_wait') or '').upper()
    recovery = str(diag.get('recovery_model') or '')
    if pct >= 0.90 or (pct >= 0.80 and wait == 'LOG_BACKUP'):
        raise RuntimeError(
            'WF transaction log cannot accept an SFTP import '
            f'(used {used:.0f} MB of {size:.0f} MB, {pct:.0%}, '
            f'reuse_wait={wait or "?"}, recovery={recovery or "?"}). '
            'Run BACKUP LOG + shrink. If the backup path is missing or the disk is full, '
            'use Emergency SIMPLE, take a FULL backup after, then run the SFTP cycle again.'
        )


def _persist_import_progress(config, run, message: str) -> None:
    """Keep rows_read and the worker heartbeat visible while a long import runs.

    Reclaim reads rows_read from SQL. Leaving it at 0 until the end made every
    healthy import look stuck after 25 minutes.
    """
    from .ticket_analysis_new_sftp import write_import_heartbeat
    from .ticket_analysis_new_sync import refresh_db_lease

    write_import_heartbeat(message)
    try:
        run.save(update_fields=['rows_read', 'rows_imported', 'files_discovered', 'files_imported'])
    except Exception:
        logger.warning('Could not persist SFTP import row progress', exc_info=True)
    try:
        config.last_sync_message = (message or '')[:4000]
        config.save(update_fields=['last_sync_message', 'updated_at'])
        refresh_db_lease(config)
    except Exception:
        logger.warning('Could not refresh SFTP import SQL heartbeat', exc_info=True)


def _assert_remote_sftp_source(local_source_dir: str | Path | None) -> None:
    """Ops must pull from SFTP. Local folders are only for tests / explicit override."""
    if not local_source_dir:
        return
    if bool(getattr(settings, 'TAN_SFTP_ALLOW_LOCAL_SOURCE', False)):
        return
    if any(arg == 'test' or arg.endswith('pytest') for arg in sys.argv):
        return
    raise RuntimeError(
        'Local CSV folders such as services/SDM_Data are disabled on this server. '
        'Ticket Analysis New loads CSV files only from the configured SFTP host '
        '(default 10.19.159.84). Set TAN_SFTP_ALLOW_LOCAL_SOURCE=1 only for offline tests.'
    )


def import_csv_bundle(
    config: TicketAnalysisNewConfig,
    *,
    local_source_dir: str | Path | None = None,
    dry_run: bool = False,
    full_sync: bool = False,
    trigger: str = 'manual',
    user=None,
) -> dict[str, Any]:
    """Download CSV from SFTP and publish dbo.tan_sftp_* plus reporting views."""
    _assert_remote_sftp_source(local_source_dir)
    batch_id = str(uuid.uuid4())
    run = TicketAnalysisNewImportRun.objects.create(
        batch_id=batch_id,
        status='running',
        trigger=trigger,
        full_sync=full_sync,
        dry_run=dry_run,
        created_by=user if getattr(user, 'is_authenticated', False) else None,
    )
    config.last_sync_status = 'running'
    config.last_sync_message = f'Import {batch_id} started (connecting to SFTP…).'
    config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
    from .ticket_analysis_new_sftp import write_import_heartbeat

    write_import_heartbeat(f'Import {batch_id} started')
    run.stats_json = {'_worker': {'pid': os.getpid()}}
    run.save(update_fields=['stats_json'])

    # Track how far we got so failure cleanup does not kick off heavy BI SELECT INTO
    # (that was starving SQL + leaving "another import is running" for hours on ops).
    import_phase = 'start'
    try:
        if not dry_run:
            try:
                _assert_sql_can_accept_import()
            except RuntimeError:
                raise
            except Exception:
                logger.warning('WF log preflight skipped', exc_info=True)
        if local_source_dir:
            bundle = local_csv_bundle(Path(local_source_dir))
            import_phase = 'downloaded'
        else:
            from .ticket_analysis_new_sftp import local_sdm_cache_dir

            cache_dir = local_sdm_cache_dir()
            config.last_sync_message = (
                f'Import {batch_id}: downloading CSV from SFTP into {cache_dir} '
                f'(replace same filenames)…'
            )[:4000]
            config.save(update_fields=['last_sync_message', 'updated_at'])

            def _sftp_download_progress(filename: str) -> None:
                _persist_import_progress(
                    config,
                    run,
                    f'Import {batch_id}: downloading {filename} from SFTP → {cache_dir}…',
                )

            def _sftp_files_listed(count: int) -> None:
                # Discovery happens before the large CSV downloads. Leaving
                # files_discovered=0 until every file finishes made reclaim treat
                # a live download as a stuck import after 12 minutes.
                run.files_discovered = max(0, int(count or 0))
                run.save(update_fields=['files_discovered'])

            import_phase = 'download'
            # Remote sync must load the files just downloaded from SFTP.
            # Falling back to an older SDM_Data cache published stale PROCESS_RECORD counts.
            bundle = download_csv_bundle(
                config,
                cache_dir,
                progress=_sftp_download_progress,
                on_listed=_sftp_files_listed,
            )
            import_phase = 'downloaded'
        from .ticket_analysis_new_datasource_registry import is_encoding_variant_csv

        # Drop encoding-suffix duplicates (*_utf8.csv) if a local cache still has them.
        bundle = [item for item in bundle if not is_encoding_variant_csv(item.filename)]
        bundle_map = {item.filename: item for item in bundle}
        run.files_discovered = len(bundle)
        run.save(update_fields=['files_discovered'])
        import_phase = 'processing'
        config.last_sync_message = f'Import {batch_id}: downloaded {len(bundle)} file(s), processing…'
        config.save(update_fields=['last_sync_message', 'updated_at'])

        source_files: dict[str, TicketAnalysisNewSourceFile] = {}
        bundle_headers: dict[str, list[str]] = {}
        for item in bundle:
            # Prefer plain CSV; fall back to *.csv.gz after post-import compress.
            with open_sdm_csv_text(item.local_path, encoding='utf-8-sig', newline='') as header_stream:
                headers = []
                for x in (next(csv.reader(header_stream), []) or []):
                    key = _normalize_header_key(x)
                    if key == 'PROCESS_ID':
                        key = 'PROCESSID'
                    elif key == 'ORDER_ID':
                        key = 'ORDERID'
                    if key:
                        headers.append(key)
            _validate_headers(item.filename, headers)
            bundle_headers[item.filename] = headers
            source_files[item.filename] = TicketAnalysisNewSourceFile.objects.create(
                run=run,
                filename=item.filename,
                remote_size=item.size,
                remote_mtime=item.modified_at,
                sha256=item.sha256,
                status='validated',
                header_json=headers,
            )

        # Schema is a prerequisite, not a side-effect of loading rows. This
        # guarantees a WF table for new, unchanged and deferred CSV files.
        schema_results: dict[str, dict[str, Any]] = {}
        if not dry_run:
            from .ticket_analysis_new_relational import (
                ensure_source_schemas,
                repair_legacy_identity_header_tables,
                register_source_schema,
                use_relational_storage,
            )

            if use_relational_storage():
                repair_legacy_identity_header_tables()
                schema_results = ensure_source_schemas(bundle_headers.items())
                for filename, headers in bundle_headers.items():
                    register_source_schema(filename, headers)
                run.stats_json = {'_schema_bootstrap': schema_results}
                run.save(update_fields=['stats_json'])

        fallback_files = [
            item.filename for item in bundle if getattr(item, 'from_fallback', False)
        ]
        critical_fallback = [f for f in fallback_files if f in _CRITICAL_SFTP_FILES]

        if not full_sync and not dry_run and _bundle_unchanged(bundle):
            run.status = 'skipped'
            run.files_skipped = len(bundle)
            run.finished_at = timezone.now()
            run.error_summary = 'All source checksums are unchanged.'
            run.save()
            for file_record in source_files.values():
                file_record.status = 'unchanged'
                file_record.message = 'Checksum unchanged; relational schema verified.'
                file_record.save(update_fields=['status', 'message'])
            # Still re-upsert PROCESS/RECORD from disk so All Tickets cannot drift
            # when checksum bookkeeping and physical tables disagree.
            critical_reload = {}
            try:
                critical_reload = _force_reload_critical_sftp_tables()
            except Exception:
                logger.exception('Critical SFTP table reload on unchanged-skip failed')
            config.last_sync_at = run.finished_at
            config.last_sync_status = 'success'
            from .ticket_analysis_new_sftp import local_sdm_cache_dir

            cache_note = Path(local_source_dir) if local_source_dir else local_sdm_cache_dir()
            config.last_sync_message = (
                f'CSV cache overwritten in {cache_note}; '
                'checksums unchanged — forced PROCESS/RECORD reload + live refresh. '
                f'reload={ {k: (v.get("upserted") if isinstance(v, dict) else v) for k, v in (critical_reload or {}).items()} }'
            )[:4000]
            config.save(update_fields=[
                'last_sync_at', 'last_sync_status', 'last_sync_message', 'updated_at',
            ])
            _refresh_all_tickets_live_quiet()
            reloaded = all(
                critical_reload.get(name, {}).get('read', 0) > 0
                for name in _CRITICAL_SFTP_FILES
            )
            if critical_fallback or not reloaded or not _publish_current_ticket_steps_quiet():
                config.last_sync_status = 'warning'
                config.last_sync_message = (
                    'Ticket Analysis publication did not complete after the source reload. Check the import log.'
                )
                config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
            _deploy_bi_view_quiet()
            _deploy_reject_tickets_view_quiet()
            try:
                from .ticket_analysis_new_import_guard import clear_fail_cooldown

                clear_fail_cooldown()
            except Exception:
                logger.exception('Could not clear SFTP fail cooldown after unchanged skip')
            return {
                'skipped': True,
                'reason': 'unchanged',
                'batch_id': batch_id,
                'critical_reload': critical_reload,
            }

        if critical_fallback and not dry_run:
            # Stale local dump used for queue-critical files — keep going so live
            # refresh still runs, but mark warning so ops re-runs after clearing locks.
            logger.error(
                'Critical SFTP files fell back to local cache (All Tickets may stay stale): %s',
                ', '.join(critical_fallback),
            )
            config.last_sync_status = 'warning'
            config.last_sync_message = (
                f'CRITICAL fallback (locked/failed finalize) for: '
                f'{", ".join(critical_fallback)}. '
                'Clear SDM_Data locks / AV hold, then: '
                'powershell -File ops\\scripts\\fix_all_tickets_live.ps1'
            )[:4000]
            config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])

        users: dict[str, str] = {}
        groups: dict[str, str] = {}
        form_options: dict[str, str] = {}
        process_to_ticket: dict[str, str] = {}
        drafts: dict[str, dict[str, Any]] = {}
        process_workflow_events: dict[str, list[dict[str, str]]] = defaultdict(list)
        stats: dict[str, Any] = {}
        if schema_results:
            stats['_schema_bootstrap'] = schema_results
        rows_deduped = 0
        last_progress_at = time.monotonic()

        if not dry_run:
            from .ticket_analysis_new_pipeline import stage_import_bundle

            try:
                staged = stage_import_bundle(run, bundle)
                if staged.get('skipped'):
                    logger.warning(
                        'SFTP staging skipped for batch %s: %s',
                        batch_id,
                        staged.get('reason') or 'unknown',
                    )
                    stats.setdefault('_pipeline', {})['staging_skipped'] = staged.get('reason')
                else:
                    stats.setdefault('_pipeline', {})['staging_root'] = staged.get('staging_root')
            except Exception as stage_exc:
                # Relational load into dbo.tan_sftp_* must continue on ops even when
                # DataCleansing staging is unavailable.
                logger.exception('SFTP staging failed; continuing relational import')
                stats.setdefault('_pipeline', {})['staging_error'] = str(stage_exc)[:500]

        for source_name in effective_source_order(bundle_map.keys()):
            if source_name not in bundle_map:
                if source_name in OPTIONAL_CSV_FILES:
                    msg = 'Not present on SFTP; optional datasource skipped.'
                    logger.info('SFTP bundle missing optional %s; continuing import.', source_name)
                    if not dry_run:
                        TicketAnalysisNewSourceFile.objects.create(
                            run=run,
                            filename=source_name,
                            status='skipped',
                            message=msg,
                        )
                    stats[source_name] = {'missing_on_sftp': True, 'rows': 0}
                    continue
                raise FileNotFoundError(
                    f'Required CSV missing from bundle: {source_name}. '
                    f'Downloaded: {", ".join(sorted(bundle_map))}.'
                )
            item = bundle_map[source_name]
            from .ticket_analysis_new_pipeline import is_deferred_source

            if not dry_run and is_deferred_source(item.filename, item.size):
                file_record = source_files[source_name]
                # Keep ≤16 chars so older DBs (status nvarchar(16)) still accept it.
                file_record.status = 'deferred'
                file_record.message = (
                    'Deferred to SFTP pipeline (file-first for DataCleansing; '
                    'no full SQL row scan during import).'
                )[:4000]
                file_record.save(update_fields=['status', 'message'])
                stats[source_name] = {
                    'pipeline_deferred': True,
                    'size_bytes': item.size,
                }
                continue

            file_rows = 0
            rejected = 0
            raw_store: dict[str, TicketAnalysisNewRawRow] = {}
            event_store: dict[str, TicketAnalysisNewWorkflowEvent] = {}
            file_headers = [
                normalize_csv_column_name(h)
                for h in (source_files[source_name].header_json or [])
                if normalize_csv_column_name(h)
            ]
            rel_flush_every = (
                200 if len(file_headers) >= 200 else _relational_flush_row_interval()
            )
            for row_number, row in _read_csv_rows(item.local_path):
                file_rows += 1
                run.rows_read += 1
                if time.monotonic() - last_progress_at >= 15:
                    last_progress_at = time.monotonic()
                    _persist_import_progress(
                        config,
                        run,
                        f'Import {batch_id}: loading {source_name} '
                        f'({run.rows_read} rows read)…',
                    )
                if not dry_run:
                    _stored, skipped_dup = _stage_raw_row(
                        raw_store,
                        batch_id=batch_id,
                        source_name=source_name,
                        row_number=row_number,
                        row=row,
                    )
                    if skipped_dup:
                        rows_deduped += 1

                if source_name == 'TBL_UM_USER.csv':
                    user_id = _clean(row.get('USER_ID'))
                    if user_id:
                        users[user_id] = _first(row, ('FULLNAME', 'USERNAME')) or user_id
                elif source_name == 'TBL_UM_GROUP.csv':
                    group_id = _clean(row.get('GROUP_ID'))
                    if group_id:
                        groups[group_id] = _first(row, ('GROUP_NAME', 'FULLNAME')) or group_id
                elif source_name == 'TBL_FORMCONF_OPTIONS.csv':
                    option_id = _clean(row.get('ID'))
                    label = _first(row, ('OPTIONLABEL',))
                    if option_id and label:
                        form_options[option_id] = label
                elif source_name == 'NF_SYS_PROCESS.csv':
                    ticket_id = normalize_ticket_id(row.get('ORDERID') or '')
                    process_id = _clean(row.get('PROCESSID'))
                    if not ticket_id or not ticket_id.upper().startswith('MCI-'):
                        rejected += 1
                        continue
                    process_to_ticket[process_id] = ticket_id
                    draft = drafts.setdefault(ticket_id, _new_draft(ticket_id, process_id))
                    participant = _clean(row.get('PARTICIPANT'))
                    _merge_draft(draft, {
                        'process_id': process_id,
                        'title': _clean(row.get('TITLE'))[:500],
                        'creator': _resolve_user(users, row.get('CREATORID'))[:256],
                        'ticket_type': _ticket_type(ticket_id),
                        'status_bucket': _status_bucket(row.get('PROCESSSTATUS')),
                        'created_at_source': _parse_dt(row.get('CREATETIME')),
                        'closed_at_source': _parse_dt(row.get('ENDTIME')),
                        'last_modified_at': _parse_dt(row.get('LASTUPDATETIME')),
                        'last_modified': _clean(row.get('LASTUPDATETIME'))[:64],
                        'source_table': 'NF_SYS_PROCESS',
                        '_principal': participant,
                    })
                    if _is_queue_principal(participant, groups):
                        draft['_queue_hint'] = True
                    if participant:
                        draft['assignee'] = _principal_display(participant, users, groups)[:500]
                elif (spec := get_type_source_spec(source_name, file_headers)):
                    process_id = _clean(row.get('PROCESSID'))
                    ticket_id = (
                        process_to_ticket.get(process_id)
                        or normalize_ticket_id(row.get('ORDERID') or row.get('CUSTOMORDERID') or '')
                    )
                    if not ticket_id.upper().startswith('MCI-'):
                        continue
                    process_to_ticket.setdefault(process_id, ticket_id)
                    draft = drafts.setdefault(ticket_id, _new_draft(ticket_id, process_id))
                    principal = _clean(row.get('NEXTPRINCIPAL')) or draft.get('_principal') or ''
                    manager_id = next(
                        (
                            _clean(value)
                            for key, value in row.items()
                            if key.startswith('MANAGER_USER_') and _clean(value)
                        ),
                        '',
                    )
                    created = _parse_dt(row.get('CREATE_DATE'))
                    last_modified = created or draft.get('last_modified_at')
                    if _is_queue_principal(principal, groups):
                        draft['_queue_hint'] = True
                    assignee = _principal_display(principal, users, groups)[:500]
                    row_title = (_first(row, spec['title']) or draft.get('title') or '')
                    _merge_draft(draft, {
                        'process_id': process_id or draft.get('process_id') or '',
                        'title': row_title[:500],
                        'assignee': assignee,
                        'manager': _resolve_user(users, manager_id)[:256],
                        'project_name': pick_project_from_wf_row(
                            row,
                            spec['project'],
                            form_options,
                            title=row_title,
                        ),
                        'request_type': _first(row, spec['request'])[:500],
                        'ticket_type': spec['type'],
                        'status_bucket': _status_bucket(row.get('PROCESSSTATUS')),
                        'source_table': source_name.removesuffix('.csv'),
                        'last_modified_at': last_modified,
                        'last_modified': (
                            last_modified.isoformat() if last_modified else draft.get('last_modified') or ''
                        )[:64],
                        '_principal': principal or draft.get('_principal') or '',
                        'raw_data': {
                            'workflow_source': source_name,
                            'process_definition_id': _clean(row.get('PROCESSDEFINITIONID')),
                            'current_step_id': _clean(row.get('CURSTEPID')),
                            'next_step_id': _clean(row.get('NEXTSTEPID')),
                        },
                    })
                elif source_name == 'NF_SYS_PROCESS_RECORD.csv':
                    process_id = _clean(row.get('PROCESSID'))
                    if process_id:
                        process_workflow_events[process_id].append(row)
                    if dry_run:
                        continue
                    ticket_id = process_to_ticket.get(process_id, '')
                    assign_raw = _clean(row.get('ASSIGNTO'))
                    event_key = _workflow_event_key(row, row_number=row_number)
                    event_store[event_key] = TicketAnalysisNewWorkflowEvent(
                        batch_id=batch_id,
                        source_record_id=_clean(row.get('ID'))[:256],
                        process_id=process_id[:256],
                        ticket_id=ticket_id[:128],
                        operation_time=_parse_dt(row.get('OPERATETIME')),
                        operator_id=_clean(row.get('OPERATORID'))[:128],
                        operator_name=(
                            _clean(row.get('OPERATORNAME'))
                            or users.get(_clean(row.get('OPERATORID')), '')
                        )[:500],
                        perform_method=_clean(row.get('PERFORMMETHOD'))[:500],
                        workitem_id=_clean(row.get('WORKITEMID'))[:256],
                        workitem_name=_clean(row.get('WORKITEMNAME'))[:500],
                        next_step=_clean(row.get('NEXTSTEP'))[:500],
                        assign_to_raw=assign_raw[:1000],
                        assign_to_display=_principal_display(assign_raw, users, groups)[:1000],
                        memo=_clean(row.get('MEMO')),
                        business_status=_clean(row.get('BUSINESSSTATUS'))[:500],
                        step_id=_clean(row.get('STEPID'))[:256],
                        raw_data={
                            'transition_id': _clean(row.get('TRANSITIONID')),
                            'inactive': _clean(row.get('INACTIVE')),
                            'jumped': _clean(row.get('JUMPED')),
                        },
                    )

                if not dry_run and file_rows % rel_flush_every == 0:
                    from .ticket_analysis_new_relational import (
                        skip_relational_upsert,
                        use_relational_storage,
                    )

                    if use_relational_storage() and not skip_relational_upsert(source_name):
                        rel_w, rel_s = _flush_relational_raw_store(
                            source_name,
                            file_headers,
                            raw_store,
                        )
                        run.rows_imported += rel_w
                        bucket = stats.setdefault('_relational', {}).setdefault(source_name, {
                            'upserted': 0,
                            'unchanged': 0,
                        })
                        bucket['upserted'] += rel_w
                        bucket['unchanged'] += rel_s
                    if source_name == 'NF_SYS_PROCESS_RECORD.csv' and event_store:
                        _flush_workflow_event_store(event_store)

            if not dry_run:
                stored_rows = list(raw_store.values())
                from .ticket_analysis_new_relational import (
                    count_rows,
                    keep_raw_json_storage,
                    normalize_source_key,
                    register_source_metadata,
                    skip_relational_upsert,
                    use_relational_storage,
                )

                if use_relational_storage() and not skip_relational_upsert(source_name):
                    rel_written, rel_skipped = _flush_relational_raw_store(
                        source_name,
                        file_headers,
                        raw_store,
                    )
                    register_source_metadata(
                        source_name,
                        file_headers,
                        count_rows(normalize_source_key(source_name)),
                    )
                    run.rows_imported += rel_written
                    bucket = stats.setdefault('_relational', {}).setdefault(source_name, {
                        'upserted': 0,
                        'unchanged': 0,
                    })
                    bucket['upserted'] += rel_written
                    bucket['unchanged'] += rel_skipped
                if keep_raw_json_storage():
                    run.rows_imported += _bulk_create_raw_rows(stored_rows)
                if event_store:
                    _flush_workflow_event_store(event_store)
            file_record = source_files[source_name]
            file_record.status = 'validated' if dry_run else 'imported'
            file_record.row_count = file_rows
            file_record.rejected_count = rejected
            file_record.save(update_fields=['status', 'row_count', 'rejected_count'])
            run.rows_rejected += rejected
            stats[source_name] = {
                'rows': file_rows,
                'rejected': rejected,
                'stored_unique': len(raw_store) if not dry_run else file_rows,
            }

        if rows_deduped:
            stats['_dedupe'] = {'duplicate_csv_rows_skipped': rows_deduped}

        if dry_run:
            stats['_summary'] = {
                'candidate_tickets': len(drafts),
                'resolved_users': len(users),
                'resolved_groups': len(groups),
            }
            run.status = 'dry_run'
            run.files_imported = len(bundle)
            run.finished_at = timezone.now()
            run.stats_json = stats
            run.save()
            config.last_sync_status = 'dry_run'
            config.last_sync_message = f'Dry run validated {run.rows_read} rows.'
            config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
            return {
                'skipped': False,
                'dry_run': True,
                'batch_id': batch_id,
                'rows_read': run.rows_read,
                'candidate_tickets': len(drafts),
                'stats': stats,
            }

        if form_options:
            cache.set(
                f'tan:form_options:{batch_id}',
                form_options,
                timeout=86400 * 30,
            )

        with transaction.atomic():
            ticket_objects: list[TicketAnalysisNewImportedTicket] = []
            for draft in drafts.values():
                title = draft.get('title') or ''
                draft['project_name'] = resolve_project_raw_value(
                    draft.get('project_name'),
                    form_options,
                    title=title,
                )[:500]
                principal = draft.pop('_principal', '')
                draft.pop('_queue_hint', None)
                process_id = _clean(draft.get('process_id'))
                wf_events = process_workflow_events.get(process_id, [])
                from .ticket_analysis_new_workflow_roles import apply_workflow_roles_to_draft

                apply_workflow_roles_to_draft(draft, wf_events, overwrite=True)
                draft['queue_eligible'] = _is_all_tickets_queue_eligible(
                    draft,
                    wf_events,
                    principal=principal,
                    groups=groups,
                )
                ticket_objects.append(TicketAnalysisNewImportedTicket(batch_id=batch_id, **draft))
                if len(ticket_objects) >= 100:
                    TicketAnalysisNewImportedTicket.objects.bulk_create(ticket_objects, batch_size=100)
                    ticket_objects.clear()
            if ticket_objects:
                TicketAnalysisNewImportedTicket.objects.bulk_create(ticket_objects, batch_size=100)

            # Set-based backfill (avoids N×UPDATE per process_id — was multi-hour).
            _backfill_workflow_event_ticket_ids(batch_id, process_to_ticket)


            run.files_imported = len(bundle)
            run.tickets_published = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).count()
            run.workflow_events_published = TicketAnalysisNewWorkflowEvent.objects.filter(
                batch_id=batch_id,
            ).count()
            if run.tickets_published == 0:
                raise ValueError('Import produced zero tickets; the batch was not published.')
            run.status = 'success'
            run.finished_at = timezone.now()
            run.stats_json = stats
            run.save()
            try:
                hist_n = _record_import_table_history(
                    run,
                    batch_id=batch_id,
                    source_files=source_files,
                    stats=stats,
                )
                stats.setdefault('_history', {})['table_snapshots'] = hist_n
                run.stats_json = stats
                run.save(update_fields=['stats_json'])
            except Exception:
                logger.exception('Import table history snapshot failed')
            _publish_batch(config, run)
            _cleanup_old_batches(batch_id)
            from .ticket_analysis_new_pipeline import publish_inbox_for_cleansing

            pub = publish_inbox_for_cleansing(batch_id)
            if not pub.get('ok'):
                logger.error('DataCleansing inbox publish failed: %s', pub)
                stats.setdefault('_pipeline', {})['cleansing_publish_error'] = pub.get('error')
            else:
                stats.setdefault('_pipeline', {})['cleansing_inbox'] = pub.get('inbox')
                stats['_pipeline']['cleansing_files'] = pub.get('file_count', 0)
            try:
                from .ticket_analysis_new_sql_views import retire_tan_reporting_views

                # The old VW_TAN_* set is gone. Do not rebuild it on the
                # 5-hour cycle; that rebuild was what locked the database.
                retire_tan_reporting_views()
            except Exception:
                logger.exception('Retiring old TAN reporting views after import failed')
            _refresh_all_tickets_live_quiet()
            empty_critical_files = sorted(
                name for name in _CRITICAL_SFTP_FILES if not stats.get(name, {}).get('rows')
            )
            if empty_critical_files:
                logger.warning('Ticket Analysis publication skipped: no rows read from %s', ', '.join(empty_critical_files))
            published = (
                not critical_fallback and not empty_critical_files
                and _publish_current_ticket_steps_quiet()
            )
            _deploy_bi_view_quiet()
            _deploy_reject_tickets_view_quiet()
            try:
                from .ticket_analysis_new_import_guard import clear_fail_cooldown

                clear_fail_cooldown()
            except Exception:
                logger.exception('Could not clear SFTP fail cooldown after successful import')
            if not published:
                config.last_sync_status = 'warning'
                if critical_fallback:
                    detail = 'critical CSV fallback; publication skipped'
                elif empty_critical_files:
                    detail = 'empty critical CSV; publication skipped'
                else:
                    detail = 'Ticket Analysis publication did not complete; check the import log'
                config.last_sync_message = f'{config.last_sync_message or ""} | WARNING: {detail}'[:4000]
                config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
            if critical_fallback:
                config.last_sync_status = 'warning'
                config.last_sync_message = (
                    (config.last_sync_message or '')
                    + ' | WARNING: critical CSV fallback — re-run fix_all_tickets_live.ps1'
                )[:4000]
                config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])

        if not dry_run and not local_source_dir:
            try:
                from .ticket_analysis_new_pipeline import cleanup_pipeline_staging_runs
                from .ticket_analysis_new_sftp import compress_sdm_cache_csvs

                compress_stats = compress_sdm_cache_csvs()
                logger.info('SDM_Data post-import compress: %s', compress_stats)
                removed_runs = cleanup_pipeline_staging_runs(keep_batch_id=batch_id, keep_latest=0)
                if removed_runs:
                    logger.info('Removed %s old TAN staging run folder(s)', removed_runs)
            except Exception:
                logger.warning('SDM_Data compress / staging cleanup after import failed', exc_info=True)

        return {
            'skipped': False,
            'dry_run': False,
            'batch_id': batch_id,
            'files': len(bundle),
            'rows_read': run.rows_read,
            'rows_imported': run.rows_imported,
            'rows_rejected': run.rows_rejected,
            'rows_deduped': rows_deduped,
            'tickets': run.tickets_published,
            'workflow_events': run.workflow_events_published,
        }
    except Exception as exc:
        from .ticket_analysis_new_sftp import SftpDownloadBusyError

        busy = isinstance(exc, SftpDownloadBusyError) or 'SFTP download already in progress' in str(exc)
        if busy:
            logger.warning('Ticket Analysis New SFTP import skipped — download lock busy: %s', exc)
            run.status = 'skipped'
            run.finished_at = timezone.now()
            run.error_summary = str(exc)[:4000]
            run.save(update_fields=['status', 'finished_at', 'error_summary'])
            config.last_sync_status = 'skipped'
            config.last_sync_message = str(exc)[:4000]
            config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
            # Do NOT purge / refresh live tables — another sync owns the DB work.
            return {
                'skipped': True,
                'reason': 'download_busy',
                'batch_id': batch_id,
                'message': str(exc)[:500],
            }

        logger.exception('Ticket Analysis New SFTP import failed')
        if not dry_run:
            _purge_batch_data(batch_id)
        run.status = 'failed'
        run.finished_at = timezone.now()
        run.error_summary = str(exc)[:4000]
        run.save(update_fields=['status', 'finished_at', 'error_summary'])
        config.last_sync_status = 'failed'
        config.last_sync_message = str(exc)[:4000]
        config.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
        # Download / early failures must NOT trigger heavy BI materialize (SELECT INTO
        # 30–180+ min) or QA TRUNCATE — that caused lock 1222 + TCP 10060 storms and
        # left scheduled sync skipped for hours while "another import is running".
        early_fail = import_phase in {'start', 'download'}
        download_lock_fail = (
            'Cannot finalize' in str(exc)
            or 'Access is denied' in str(exc)
            or 'file locked' in str(exc).casefold()
        )
        if not dry_run and not early_fail and not download_lock_fail:
            try:
                _refresh_all_tickets_live_quiet()
            except Exception:
                logger.exception('All Tickets live refresh after failed import also failed')
            # Views only — never re-materialize period tables on a failed sync.
            try:
                from .ticket_analysis_new_bi_periods import _ensure_current_period_views

                _ensure_current_period_views()
            except Exception:
                logger.exception('BI CURRENT view ensure after failed import also failed')
        else:
            logger.warning(
                'Skipping live/BI refresh after failed import (phase=%s): %s',
                import_phase,
                str(exc)[:300],
            )
        # Do not gzip on failure — a half-imported cache may still be needed for
        # retry / pipeline staging, and concurrent ticks race on plain vs .gz.
        return {
            'success': False,
            'failed': True,
            'skipped': False,
            'batch_id': batch_id,
            'error': str(exc),
            'rows_read': int(getattr(run, 'rows_read', 0) or 0),
            'tickets': 0,
            'workflow_events': 0,
        }