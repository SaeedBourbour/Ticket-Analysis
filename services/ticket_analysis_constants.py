"""Ticket Analysis form schema — layers, subtabs, and fields."""
import json
import re
import uuid

from django.utils import timezone as django_timezone

# Layer nav icons (Flaticon free — attribution on page)
# operational-system: https://www.flaticon.com/free-icon/operational-system_7664146
# research (RCA): https://www.flaticon.com/free-icon/research_18251255
# innovation (Improvement): https://www.flaticon.com/free-icon/innovation_11670294
TICKET_ANALYSIS_LAYER_ICON_STATIC = {
    'operational_layer': 'services/icons/ticket_analysis/operational-layer.png',
    'rca_layer': 'services/icons/ticket_analysis/rca-layer.png',
    'improvement_layer': 'services/icons/ticket_analysis/improvement-layer.png',
}
TICKET_ANALYSIS_DASHBOARD_ICON_STATIC = 'services/icons/ticket_analysis/dashboard.png'
# dashboard: https://www.flaticon.com/free-icon/data_8323511

# Save history — clear filters (bundled PNG, offline)
TICKET_ANALYSIS_CLEAR_FILTER_ICON_STATIC = 'services/icons/ticket_analysis/clear-filter.png'
# clear-filter: https://www.flaticon.com/free-icon/clear-filter_6726569

TICKET_ANALYSIS_DASHBOARD_NAV = {
    'key': 'dashboard',
    'label': 'Dashboard',
    'subtitle': 'Analytics overview',
}

# My Activity tab nav icon (Flaticon free)
# account-activity: https://www.flaticon.com/free-icon/account-activity_16112415
TICKET_ANALYSIS_ACTIVITY_NAV_ICON_STATIC = 'services/icons/ticket_analysis/my-activity.png'

# External SDM portal — Ticket ID deep links (Ticket Analysis)
# Implementation: services/sdm_links.py (Quick Search → resolve processId → process_view / WorkflowFormAll)
from .sdm_links import (  # noqa: E402
    SDM_QUICK_SEARCH_PROJECT_ID,
    SDM_QUICK_SEARCH_RESULT_URL,
    SDM_TICKET_PORTAL_BASE_URL,
    build_sdm_process_view_url,
    build_sdm_quick_search_url,
    build_sdm_ticket_detail_url,
    build_sdm_ticket_url,
    build_sdm_workflow_form_url,
    resolve_sdm_ticket_open_url,
    store_sdm_process_refs,
)


TICKET_ANALYSIS_ACTIVITY_NAV = {
    'key': 'activity',
    'label': 'My Activity',
    'subtitle': 'Tickets you entered or worked on',
    'icon_static': TICKET_ANALYSIS_ACTIVITY_NAV_ICON_STATIC,
}

# Activity list — Flaticon engagement icons (used across ticket-analysis-new)
# phone: https://www.flaticon.com/free-icon/telephone_159832
# email: https://www.flaticon.com/free-icon/mail_646094
# meeting: https://www.flaticon.com/free-icon/conversation_3050431
# escalation: https://www.flaticon.com/free-icon/assign_15597693
TICKET_ANALYSIS_ACTIVITY_ICON_STATIC = {
    'phone': 'services/icons/ticket_analysis/activity/phone.png',
    'email': 'services/icons/ticket_analysis/activity/email.png',
    'meeting': 'services/icons/ticket_analysis/activity/meeting.png',
    'escalation': 'services/icons/ticket_analysis/activity/escalation.png',
}

TICKET_ANALYSIS_INTERACTION_TYPES = ('phone', 'email', 'meeting', 'escalation')

# Total interactions (phone + email + meeting) that represent 100% engagement progress.
TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET = 15

# Admin Save history — initial rows without filters; higher cap when filters applied.
TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_INITIAL_LIMIT = 5
TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT = 50

# Admin engagement logs — grouped by ticket; user descriptions + attachments.
TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_INITIAL_LIMIT = 10
TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_FILTER_LIMIT = 50

# Operational layer completion — Context + Aging Analysis + Governance only.
OPERATIONAL_PROGRESS_SUBTABS = frozenset({'context', 'aging_analysis', 'governance'})


def _field_value_is_filled(value, field_def):
    if value is None:
        return False
    s = str(value).strip()
    if not s:
        return False
    return True


def operational_layer_fill_stats(field_values):
    """Count filled vs total fields across Context, Aging Analysis, and Governance."""
    fv = normalize_field_values(field_values or {})
    total = filled = 0
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if layer_key != 'operational_layer':
            continue
        if subtab_key not in OPERATIONAL_PROGRESS_SUBTABS:
            continue
        total += 1
        key = field_storage_key(layer_key, subtab_key, fld['key'])
        if fld['key'] in ISM_ACTION_ENTRY_FIELD_KEYS and parse_action_entries(fv):
            filled += 1
            continue
        if _field_value_is_filled(fv.get(key), fld):
            filled += 1
    pct = min(100, round(100 * filled / total)) if total else 0
    return {'filled': filled, 'total': total, 'pct': pct}


def operational_layer_fill_pct(field_values):
    return operational_layer_fill_stats(field_values)['pct']


# Mandatory Save fields — display order in normal-user popup (Action uses multi-entry UI).
MANDATORY_SAVE_FIELD_ORDER = [
    'operational_layer.context.ticket_id',
    'operational_layer.context.ticket_title',
    'operational_layer.context.project_name',
]

ISM_ACTION_STORAGE_KEY = 'operational_layer.context.ism_action'
ISM_ACTION_DESCRIPTION_STORAGE_KEY = 'operational_layer.context.ism_action_description'
ISM_ACTION_TIME_STORAGE_KEY = 'operational_layer.context.ism_action_time'
ISM_ACTIONER_STORAGE_KEY = 'operational_layer.context.ism_actioner'
ISM_ACTION_ENTRIES_STORAGE_KEY = 'operational_layer.context.ism_action_entries'
ISM_ACTION_ENTRY_FIELD_KEYS = frozenset({
    'ism_action', 'ism_action_description', 'ism_action_time', 'ism_actioner',
})
# Backward-compatible aliases (legacy code paths)
ACTION_STORAGE_KEY = ISM_ACTION_STORAGE_KEY
ACTION_DESCRIPTION_STORAGE_KEY = ISM_ACTION_DESCRIPTION_STORAGE_KEY
ACTION_ENTRIES_STORAGE_KEY = ISM_ACTION_ENTRIES_STORAGE_KEY
ACTION_ENTRY_FIELD_KEYS = ISM_ACTION_ENTRY_FIELD_KEYS

CONTEXT_FIELD_LEGACY_STORAGE_MAP = {
    'operational_layer.context.action': ISM_ACTION_STORAGE_KEY,
    'operational_layer.context.action_description': ISM_ACTION_DESCRIPTION_STORAGE_KEY,
    'operational_layer.context.action_entries': ISM_ACTION_ENTRIES_STORAGE_KEY,
    'operational_layer.context.domain_category': 'operational_layer.context.infra_domain_category',
    'operational_layer.context.general_office': 'operational_layer.context.originator_general_office',
    'operational_layer.context.manager': 'operational_layer.context.originator_manager',
    'operational_layer.context.main_department': 'operational_layer.context.provider_general_office',
    'operational_layer.context.department': 'operational_layer.context.assigned_team',
}

TICKET_STATUS_OPTIONS = ['Running', 'Complete', 'Abort', 'Referenced']
TICKET_STAGE_OPTIONS = [
    'Accept', 'Reject', 'Technical Inquiry', 'Park', 'Reopen', 'Finish',
    'Abort', 'Jump', 'Out of Scope', 'Update',
]

ROOT_CAUSE_TIER1_STORAGE_KEY = 'rca_layer.rca.root_cause_type_tier1'
ROOT_CAUSE_TIER2_STORAGE_KEY = 'rca_layer.rca.root_cause_type_tier2'
ROOT_CAUSE_ENTRIES_STORAGE_KEY = 'rca_layer.rca.root_cause_entries'
ROOT_CAUSE_ENTRY_FIELD_KEYS = frozenset({'root_cause_type_tier1', 'root_cause_type_tier2'})


def mandatory_save_fields_for_client(options_map=None):
    """Mandatory fields for Save — metadata for client validation and popup."""
    options_map = options_map or {}
    rows = []
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if not fld.get('mandatory'):
            continue
        if fld['key'] in ISM_ACTION_ENTRY_FIELD_KEYS:
            continue
        if fld['key'] in ROOT_CAUSE_ENTRY_FIELD_KEYS:
            continue
        storage_key = field_storage_key(layer_key, subtab_key, fld['key'])
        row = {
            'storage_key': storage_key,
            'label': fld.get('label') or fld['key'],
            'field_key': fld['key'],
            'input_type': fld.get('input_type', 'text'),
        }
        if fld.get('input_type') == 'select':
            cat = option_category_key(layer_key, subtab_key)
            map_key = f'{cat}.{fld["key"]}'
            db_opts = options_map.get(map_key, [])
            defaults = fld.get('default_options') or []
            merged = []
            seen = set()
            for v in db_opts + defaults:
                s = str(v).strip()
                if not s or s.lower() in seen:
                    continue
                seen.add(s.lower())
                merged.append(s)
            row['options'] = merged
        rows.append(row)
    order_map = {k: i for i, k in enumerate(MANDATORY_SAVE_FIELD_ORDER)}
    rows.sort(key=lambda r: order_map.get(r['storage_key'], 999))
    return rows


def _normalize_action_entry_item(item, user=None):
    if not isinstance(item, dict):
        return None
    action = str(
        item.get('ism_action') or item.get('action') or '',
    ).strip()
    description = str(
        item.get('ism_action_description') or item.get('description')
        or item.get('action_description') or '',
    ).strip()
    if not action or not description:
        return None
    action_time = str(
        item.get('ism_action_time') or item.get('saved_at') or '',
    ).strip()
    if not action_time:
        action_time = django_timezone.now().isoformat()
    actioner = str(
        item.get('ism_actioner') or item.get('saved_by') or '',
    ).strip()
    if not actioner and user and getattr(user, 'is_authenticated', False):
        actioner = user.get_full_name() or user.get_username() or ''
    entry_id = str(item.get('id') or '').strip() or uuid.uuid4().hex[:12]
    return {
        'id': entry_id,
        'ism_action': action,
        'ism_action_description': description,
        'ism_action_time': action_time,
        'ism_actioner': actioner,
        # Legacy mirrors for export/backward compatibility
        'action': action,
        'description': description,
        'saved_at': action_time,
        'saved_by': actioner,
    }


def _normalize_action_entries_list(items):
    out = []
    for item in items or []:
        norm = _normalize_action_entry_item(item)
        if norm:
            out.append(norm)
    return out


def _legacy_action_entries_from_values(field_values):
    fv = normalize_field_values(field_values or {})
    action = (fv.get(ISM_ACTION_STORAGE_KEY) or '').strip()
    description = (fv.get(ISM_ACTION_DESCRIPTION_STORAGE_KEY) or '').strip()
    action_time = (fv.get(ISM_ACTION_TIME_STORAGE_KEY) or '').strip()
    actioner = (fv.get(ISM_ACTIONER_STORAGE_KEY) or '').strip()
    if action and description:
        return [{
            'id': uuid.uuid4().hex[:12],
            'ism_action': action,
            'ism_action_description': description,
            'ism_action_time': action_time,
            'ism_actioner': actioner,
            'action': action,
            'description': description,
            'saved_at': action_time,
            'saved_by': actioner,
        }]
    return []


def parse_action_entries(field_values):
    """Return list of action entry dicts from field_values (with legacy fallback)."""
    fv = normalize_field_values(field_values or {})
    raw = fv.get(ISM_ACTION_ENTRIES_STORAGE_KEY)
    if raw:
        if isinstance(raw, list):
            entries = _normalize_action_entries_list(raw)
            if entries:
                return entries
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                parsed = None
            if isinstance(parsed, list):
                entries = _normalize_action_entries_list(parsed)
                if entries:
                    return entries
    return _legacy_action_entries_from_values(fv)


def serialize_action_entries(entries):
    return json.dumps(_normalize_action_entries_list(entries), ensure_ascii=False)


KNOWN_ACTIVE_LAYER_LABELS = {
    'operational_layer': 'Operational Layer',
    'tagging_system_layer': 'Tagging System',
    'rca_layer': 'RCA Layer',
    'improvement_layer': 'Improvement Layer',
}


def latest_ism_action_label(field_values):
    """Return the newest ISM Action text from ticket field_values, if any."""
    entries = parse_action_entries(field_values or {})
    if not entries:
        return ''
    last = entries[-1]
    return (
        str(last.get('ism_action') or last.get('action') or '').strip()
    )


def resolve_active_layer_label(active_layer, field_values=None):
    """
    Human label for Last layer worked.

    Bulk-import revisions historically stored active_layer='bulk_import'.
    Those (and free-text action names stored on new imports) should show the
    user's last ISM Action — never the raw 'bulk_import' token.
    """
    key = (active_layer or '').strip()
    if key == 'bulk_import':
        return latest_ism_action_label(field_values) or 'Operational Layer'
    if key in KNOWN_ACTIVE_LAYER_LABELS:
        return KNOWN_ACTIVE_LAYER_LABELS[key]
    return key or '—'


def has_at_least_one_action_entry(field_values):
    if parse_action_entries(field_values):
        return True
    fv = normalize_field_values(field_values or {})
    action = (fv.get(ISM_ACTION_STORAGE_KEY) or '').strip()
    description = (fv.get(ISM_ACTION_DESCRIPTION_STORAGE_KEY) or '').strip()
    return bool(action and description)


def _action_entry_duplicate_of_last(entries, action, description):
    if not entries:
        return False
    last = entries[-1]
    return (
        (last.get('ism_action') or last.get('action') or '').strip() == action
        and (last.get('ism_action_description') or last.get('description') or '').strip() == description
    )


def process_action_entries_on_save(
    field_values,
    incoming_values=None,
    user=None,
    pending_json=None,
    replace_json=None,
):
    """
    Merge pending + draft action rows into action_entries JSON on field_values.
    When replace_json is provided, use it as the full action list (edit/remove support).
    Mirrors latest action/description on single fields for export compatibility.
    """
    fv = dict(normalize_field_values(field_values or {}))
    incoming = normalize_field_values(incoming_values or {})

    if replace_json:
        try:
            raw = json.loads(replace_json) if isinstance(replace_json, str) else replace_json
        except (json.JSONDecodeError, TypeError):
            raw = None
        if isinstance(raw, list):
            entries = []
            for item in raw:
                norm = _normalize_action_entry_item(item, user=user)
                if norm:
                    entries.append(norm)
            if not entries:
                draft_action = (incoming.get(ISM_ACTION_STORAGE_KEY) or '').strip()
                draft_description = (
                    incoming.get(ISM_ACTION_DESCRIPTION_STORAGE_KEY) or ''
                ).strip()
                draft_time = (incoming.get(ISM_ACTION_TIME_STORAGE_KEY) or '').strip()
                draft_actioner = (incoming.get(ISM_ACTIONER_STORAGE_KEY) or '').strip()
                if draft_action and draft_description:
                    norm = _normalize_action_entry_item({
                        'ism_action': draft_action,
                        'ism_action_description': draft_description,
                        'ism_action_time': draft_time,
                        'ism_actioner': draft_actioner,
                    }, user=user)
                    if norm:
                        entries.append(norm)
            fv[ISM_ACTION_ENTRIES_STORAGE_KEY] = serialize_action_entries(entries)
            if entries:
                latest = entries[-1]
                fv[ISM_ACTION_STORAGE_KEY] = latest.get('ism_action', '')
                fv[ISM_ACTION_DESCRIPTION_STORAGE_KEY] = latest.get('ism_action_description', '')
                fv[ISM_ACTION_TIME_STORAGE_KEY] = latest.get('ism_action_time', '')
                fv[ISM_ACTIONER_STORAGE_KEY] = latest.get('ism_actioner', '')
            else:
                fv[ISM_ACTION_STORAGE_KEY] = (incoming.get(ISM_ACTION_STORAGE_KEY) or '').strip()
                fv[ISM_ACTION_DESCRIPTION_STORAGE_KEY] = (
                    incoming.get(ISM_ACTION_DESCRIPTION_STORAGE_KEY) or ''
                ).strip()
                fv[ISM_ACTION_TIME_STORAGE_KEY] = (incoming.get(ISM_ACTION_TIME_STORAGE_KEY) or '').strip()
                fv[ISM_ACTIONER_STORAGE_KEY] = (incoming.get(ISM_ACTIONER_STORAGE_KEY) or '').strip()
            return fv

    entries = parse_action_entries(fv)

    if pending_json:
        try:
            pending = json.loads(pending_json) if isinstance(pending_json, str) else pending_json
        except (json.JSONDecodeError, TypeError):
            pending = None
        if isinstance(pending, list):
            for item in pending:
                norm = _normalize_action_entry_item(item, user=user)
                if norm and not _action_entry_duplicate_of_last(
                    entries, norm['ism_action'], norm['ism_action_description'],
                ):
                    entries.append(norm)

    draft_action = (incoming.get(ISM_ACTION_STORAGE_KEY) or '').strip()
    draft_description = (incoming.get(ISM_ACTION_DESCRIPTION_STORAGE_KEY) or '').strip()
    draft_time = (incoming.get(ISM_ACTION_TIME_STORAGE_KEY) or '').strip()
    draft_actioner = (incoming.get(ISM_ACTIONER_STORAGE_KEY) or '').strip()
    if draft_action and draft_description:
        if not _action_entry_duplicate_of_last(entries, draft_action, draft_description):
            entries.append(_normalize_action_entry_item({
                'ism_action': draft_action,
                'ism_action_description': draft_description,
                'ism_action_time': draft_time,
                'ism_actioner': draft_actioner,
            }, user=user))

    fv[ISM_ACTION_ENTRIES_STORAGE_KEY] = serialize_action_entries(entries)
    if entries:
        latest = entries[-1]
        fv[ISM_ACTION_STORAGE_KEY] = latest.get('ism_action', '')
        fv[ISM_ACTION_DESCRIPTION_STORAGE_KEY] = latest.get('ism_action_description', '')
        fv[ISM_ACTION_TIME_STORAGE_KEY] = latest.get('ism_action_time', '')
        fv[ISM_ACTIONER_STORAGE_KEY] = latest.get('ism_actioner', '')
    else:
        fv[ISM_ACTION_STORAGE_KEY] = draft_action
        fv[ISM_ACTION_DESCRIPTION_STORAGE_KEY] = draft_description
        fv[ISM_ACTION_TIME_STORAGE_KEY] = draft_time
        fv[ISM_ACTIONER_STORAGE_KEY] = draft_actioner
    return fv


def _normalize_root_cause_entry_item(item, user=None):
    if not isinstance(item, dict):
        return None
    category = str(
        item.get('category') or item.get('root_cause_type_tier1') or '',
    ).strip()
    specific_cause = str(
        item.get('specific_cause') or item.get('root_cause_type_tier2') or '',
    ).strip()
    if not category or not specific_cause:
        return None
    saved_at = str(item.get('saved_at') or '').strip()
    if not saved_at:
        saved_at = django_timezone.now().isoformat()
    saved_by = str(item.get('saved_by') or '').strip()
    if not saved_by and user and getattr(user, 'is_authenticated', False):
        saved_by = user.get_full_name() or user.get_username() or ''
    entry_id = str(item.get('id') or '').strip() or uuid.uuid4().hex[:12]
    return {
        'id': entry_id,
        'category': category,
        'specific_cause': specific_cause,
        'saved_at': saved_at,
        'saved_by': saved_by,
    }


def _normalize_root_cause_entries_list(items):
    out = []
    for item in items or []:
        norm = _normalize_root_cause_entry_item(item)
        if norm:
            out.append(norm)
    return out


def _legacy_root_cause_entries_from_values(field_values):
    fv = normalize_field_values(field_values or {})
    tier1 = (fv.get(ROOT_CAUSE_TIER1_STORAGE_KEY) or '').strip()
    tier2 = (fv.get(ROOT_CAUSE_TIER2_STORAGE_KEY) or '').strip()
    if tier1 and tier2:
        return [{
            'id': uuid.uuid4().hex[:12],
            'category': tier1,
            'specific_cause': tier2,
            'saved_at': '',
            'saved_by': '',
        }]
    return []


def parse_root_cause_entries(field_values):
    """Return list of root cause entry dicts from field_values (with legacy fallback)."""
    fv = normalize_field_values(field_values or {})
    raw = fv.get(ROOT_CAUSE_ENTRIES_STORAGE_KEY)
    if raw:
        if isinstance(raw, list):
            entries = _normalize_root_cause_entries_list(raw)
            if entries:
                return entries
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                parsed = None
            if isinstance(parsed, list):
                entries = _normalize_root_cause_entries_list(parsed)
                if entries:
                    return entries
    return _legacy_root_cause_entries_from_values(fv)


def serialize_root_cause_entries(entries):
    return json.dumps(_normalize_root_cause_entries_list(entries), ensure_ascii=False)


def _sync_root_cause_flat_fields(fv, entries):
    if entries:
        latest = entries[-1]
        fv[ROOT_CAUSE_TIER1_STORAGE_KEY] = latest.get('category', '')
        fv[ROOT_CAUSE_TIER2_STORAGE_KEY] = latest.get('specific_cause', '')
    return fv


def _root_cause_entry_duplicate(entries, category, specific_cause):
    return any(
        (e.get('category') or '').strip() == category
        and (e.get('specific_cause') or '').strip() == specific_cause
        for e in (entries or [])
    )


def process_root_cause_entries_on_save(
    field_values,
    incoming_values=None,
    user=None,
    replace_json=None,
):
    """
    Merge or replace root cause rows in field_values JSON.
    Mirrors latest category/specific_cause on flat fields for export/dashboard compatibility.
    """
    fv = dict(normalize_field_values(field_values or {}))
    incoming = normalize_field_values(incoming_values or {})

    if replace_json:
        try:
            raw = json.loads(replace_json) if isinstance(replace_json, str) else replace_json
        except (json.JSONDecodeError, TypeError):
            raw = None
        if isinstance(raw, list):
            entries = []
            for item in raw:
                norm = _normalize_root_cause_entry_item(item, user=user)
                if norm:
                    entries.append(norm)
            fv[ROOT_CAUSE_ENTRIES_STORAGE_KEY] = serialize_root_cause_entries(entries)
            _sync_root_cause_flat_fields(fv, entries)
            if not entries:
                draft_t1 = (incoming.get(ROOT_CAUSE_TIER1_STORAGE_KEY) or '').strip()
                draft_t2 = (incoming.get(ROOT_CAUSE_TIER2_STORAGE_KEY) or '').strip()
                fv[ROOT_CAUSE_TIER1_STORAGE_KEY] = draft_t1
                fv[ROOT_CAUSE_TIER2_STORAGE_KEY] = draft_t2
            return fv

    entries = parse_root_cause_entries(fv)
    draft_t1 = (incoming.get(ROOT_CAUSE_TIER1_STORAGE_KEY) or '').strip()
    draft_t2 = (incoming.get(ROOT_CAUSE_TIER2_STORAGE_KEY) or '').strip()
    if draft_t1 and draft_t2 and not _root_cause_entry_duplicate(entries, draft_t1, draft_t2):
        entries.append(_normalize_root_cause_entry_item({
            'category': draft_t1,
            'specific_cause': draft_t2,
        }, user=user))

    fv[ROOT_CAUSE_ENTRIES_STORAGE_KEY] = serialize_root_cause_entries(entries)
    _sync_root_cause_flat_fields(fv, entries)
    if not entries:
        fv[ROOT_CAUSE_TIER1_STORAGE_KEY] = draft_t1
        fv[ROOT_CAUSE_TIER2_STORAGE_KEY] = draft_t2
    return fv


def missing_mandatory_save_field_labels(field_values):
    """Return human-readable labels of mandatory fields that are still empty."""
    fv = normalize_field_values(field_values or {})
    missing = []
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if not fld.get('mandatory'):
            continue
        if fld['key'] in ISM_ACTION_ENTRY_FIELD_KEYS:
            continue
        if fld['key'] in ROOT_CAUSE_ENTRY_FIELD_KEYS:
            continue
        key = field_storage_key(layer_key, subtab_key, fld['key'])
        if not _field_value_is_filled(fv.get(key), fld):
            missing.append(fld.get('label') or fld['key'])
    if not has_at_least_one_action_entry(fv):
        missing.append('ISM Action (at least one)')
    return missing


RCA_FIRST_AGING_TRIGGER_OPTIONS = [
    'Waiting Customer', 'Waiting Approval', 'Wating for Action', 'Technical Inquiry',
    'Missing Requirement', 'Resource Limitation', 'Capacity Limitation', 'Change Dependency',
    'Cross Team Dependency', 'Vendor Dependency', 'Process Delay', 'Project Dependency',
    'Unknown', 'QA Challenges', 'Service Description', 'Lack Of Clarity Policy',
]

RCA_ROOT_CAUSE_CATEGORY_OPTIONS = [
    'Configuration Issue', 'Network Issue', 'Capacity Limitation', 'Process Failure',
    'Design Issue', 'Human Error', 'Security Issue', 'Vendor Dependency',
    'Business Scope Issue', 'Dependency Failure', 'Change-Induced Issue',
]

ROOT_CAUSE_TYPE_CASCADE = {
    'People': [
        'Lack of Knowledge', 'Wrong Assessment', 'No Follow-up', 'Wrong Execution',
    ],
    'Process': [
        'Undefined Workflow', 'Missing Approval Path', 'Long Approval Chain',
        'Missing OLA', 'Wrong Escalation',
    ],
    'Technology': [
        'Resource Shortage', 'Network Limitation', 'Security Restriction',
        'Infrastructure Limitation', 'System Limitation',
    ],
    'Governance': [
        'Missing Network&Security Policy', 'Missing Network&IPBB Policy', 'Policy Conflict',
        'Service Catalog Gap', 'Ownership Undefined',
    ],
}

RCA_REOCCURRENCE_OPTIONS = ['One Time', 'Occasional', 'Frequent', 'Chronic']
RCA_TICKET_RISK_LEVEL_OPTIONS = ['Low', 'Medium', 'High', 'Critical']

TICKET_ANALYSIS_ISM_ACTION_ICON_STATIC = {
    'Accept': 'services/icons/ticket_analysis/ism/accept.svg',
    'Reject': 'services/icons/ticket_analysis/ism/reject.svg',
    '_default': 'services/icons/ticket_analysis/ism/action.svg',
    '_toolbar': 'services/icons/ticket_analysis/ism/ism-log.svg',
}

TICKET_ANALYSIS_ISM_ACTION_OPTIONS = [
    'Accept',
    'Reject',
    'Technical Inquiry',
    'Park',
    'Reopen',
    'Update',
    'Finished',
    'Abort',
    'Follow-up',
]
TICKET_ANALYSIS_ACTION_OPTIONS = TICKET_ANALYSIS_ISM_ACTION_OPTIONS

TICKET_TYPE_CATEGORY_OPTIONS = [
    'Network Request',
    'Keyhan Request',
    'VM Request',
    'Internal Requests',
    'Backup-Restore',
    'PaaS Request',
    'RemoteAdministration',
    'General Request',
    'Release Resource',
    'Database',
]

# Context — Request specification / Workflow Type of Request by Ticket Type
# Canonical catalog (ops naming) lives in ticket_analysis_new_ticket_type_catalog.
from .ticket_analysis_new_ticket_type_catalog import (  # noqa: E402
    REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
)
REQUEST_SPEC_TICKET_TYPES = frozenset(REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE.keys())

_REQUEST_SPEC_INT_ATTRS = {'min': '0', 'step': '1'}
_REQUEST_SPEC_FLOAT_ATTRS = {'min': '0', 'step': 'any'}
_REQUEST_SPEC_FLOAT_CAPACITY_KEYS = frozenset({'hdd_capacity_tb'})

REQUEST_SPEC_CONTEXT_FIELDS = [
    {'key': 'request_type', 'label': 'Request Type', 'input_type': 'select', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'allow_add_option': False},
    {'key': 'vm_count', 'label': 'VM Count', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'vmr_only': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS)},
    {'key': 'ram_count', 'label': 'RAM Count', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS)},
    {'key': 'ram_capacity_gb', 'label': 'RAM Capacity', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS),
     'unit_label': 'GB'},
    {'key': 'ram_request_gb', 'label': 'RAM Request', 'input_type': 'computed_total', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'unit_label': 'GB'},
    {'key': 'cpu_count', 'label': 'CPU Count', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS)},
    {'key': 'cpu_capacity_core', 'label': 'CPU Capacity', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS),
     'unit_label': 'Core'},
    {'key': 'cpu_request_core', 'label': 'CPU Request', 'input_type': 'computed_total', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'unit_label': 'Core'},
    {'key': 'hdd_count', 'label': 'HDD Count', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_INT_ATTRS)},
    {'key': 'hdd_capacity_tb', 'label': 'HDD Capacity', 'input_type': 'number', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'input_attrs': dict(_REQUEST_SPEC_FLOAT_ATTRS),
     'unit_label': 'TB', 'value_type': 'float'},
    {'key': 'hdd_request_tb', 'label': 'Hard Request', 'input_type': 'computed_total', 'mandatory': False,
     'skip_layout': True, 'request_spec': True, 'unit_label': 'TB'},
]

REQUEST_SPEC_COMPUTED_PAIRS = (
    ('ram_count', 'ram_capacity_gb', 'ram_request_gb'),
    ('cpu_count', 'cpu_capacity_core', 'cpu_request_core'),
    ('hdd_count', 'hdd_capacity_tb', 'hdd_request_tb'),
)


def _parse_request_spec_int(val):
    try:
        n = int(str(val).strip())
        return n if n >= 0 else 0
    except (TypeError, ValueError):
        return 0


def _parse_request_spec_float(val):
    try:
        n = float(str(val).strip().replace(',', '.'))
        return n if n >= 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _format_request_spec_total(val):
    if isinstance(val, float) and val == int(val):
        return str(int(val))
    text = f'{val:.6f}'.rstrip('0').rstrip('.')
    return text or '0'


def compute_context_request_spec_totals(field_values):
    """Persist RAM/CPU/HDD request totals (count × capacity) in field_values."""
    fv = dict(normalize_field_values(field_values or {}))
    layer, subtab = 'operational_layer', 'context'
    for count_key, cap_key, total_key in REQUEST_SPEC_COMPUTED_PAIRS:
        count_sk = field_storage_key(layer, subtab, count_key)
        cap_sk = field_storage_key(layer, subtab, cap_key)
        total_sk = field_storage_key(layer, subtab, total_key)
        count_val = _parse_request_spec_int(fv.get(count_sk))
        if cap_key in _REQUEST_SPEC_FLOAT_CAPACITY_KEYS:
            cap_val = _parse_request_spec_float(fv.get(cap_sk))
        else:
            cap_val = _parse_request_spec_int(fv.get(cap_sk))
        if count_val > 0 and cap_val > 0:
            fv[total_sk] = _format_request_spec_total(count_val * cap_val)
        else:
            fv.pop(total_sk, None)
    return fv


def clear_request_spec_for_ticket_type(field_values, ticket_type):
    """Drop all request-spec values when ticket type does not use the block."""
    out = dict(normalize_field_values(field_values or {}))
    layer, subtab = 'operational_layer', 'context'
    for fld in REQUEST_SPEC_CONTEXT_FIELDS:
        out.pop(field_storage_key(layer, subtab, fld['key']), None)
    return out


def normalize_request_spec_field_values(field_values):
    """Keep request-spec values consistent with the current Ticket Type."""
    fv = dict(normalize_field_values(field_values or {}))
    tt = (fv.get(TICKET_TYPE_STORAGE_KEY) or '').strip().upper()
    if tt not in REQUEST_SPEC_TICKET_TYPES:
        return clear_request_spec_for_ticket_type(fv, tt)
    layer, subtab = 'operational_layer', 'context'
    if tt != 'VMR':
        fv.pop(field_storage_key(layer, subtab, 'vm_count'), None)
    rt = (fv.get(field_storage_key(layer, subtab, 'request_type')) or '').strip()
    allowed = REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE.get(tt, [])
    if rt and allowed and rt not in allowed:
        fv.pop(field_storage_key(layer, subtab, 'request_type'), None)
    return fv

CONTEXT_LAYOUT_SECTIONS = [
    {
        'key': 'ticket_identity',
        'title': 'Ticket Identity',
        'description': 'Ticket identifiers, type, and project linkage',
        'icon': 'fa-fingerprint',
        'fields': [
            ('ticket_id', 4),
            ('ticket_title', 8),
            ('project_name', 6),
            ('code_project', 6),
            ('ticket_type', 6),
            ('ticket_type_category', 6),
        ],
    },
    {
        'key': 'ism_operation',
        'title': 'ISM Operation',
        'description': 'Log ISM actions and track ticket status and stage',
        'icon': 'fa-bolt',
        'fields': [
            ('ticket_status', 6),
            ('ticket_stage', 6),
        ],
    },
    {
        'key': 'service_timeline',
        'title': 'Service & Timeline',
        'description': 'Service classification, dates, and current assignment',
        'icon': 'fa-server',
        'fields': [
            ('type_of_service', 12),
            ('create_date', 6),
            ('last_modified_date', 6),
            ('current_phase', 6),
            ('current_processor', 6),
            ('last_update_ticket_description', 12),
        ],
    },
    {
        'key': 'organization',
        'title': 'Organization',
        'description': 'Requester and provider ownership',
        'icon': 'fa-building',
        'subsections': [
            {
                'title': 'Requester Information',
                'fields': [
                    ('originator', 4),
                    ('originator_general_office', 4),
                    ('originator_manager', 4),
                ],
            },
            {
                'title': 'Provider Information',
                'fields': [
                    ('infra_domain_category', 4),
                    ('provider_general_office', 4),
                    ('assigned_team', 4),
                ],
            },
        ],
    },
    {
        'key': 'aging_priority',
        'title': 'Aging & Priority',
        'description': 'Age metrics and CTIO priority',
        'icon': 'fa-hourglass-half',
        'fields': [
            ('age', 3),
            ('step_age_group_day', 3),
            ('aging_bucket', 3),
            ('priority_ctio', 3),
        ],
    },
]

CLOSURE_FINAL_BLOCKING_CAUSE_OPTIONS = [
    'Waiting Customer', 'Waiting Approval', 'Technical Inquiry', 'Missing Requirement',
    'Resource Limitation', 'Capacity Limitation', 'Security Review', 'QA Rejection',
    'Change Dependency', 'Cross Team Dependency', 'Vendor Dependency', 'Policy Restriction',
    'Process Delay', 'Project Dependency', 'Unknown',
]

CLOSURE_RESOLUTION_TYPE_OPTIONS = [
    'Configuration Correction', 'Change Implemented', 'Infrastructure Repair',
    'Workaround Applied', 'Vendor Fix', 'Permission Correction', 'Service Restart',
    'Script Re-run', 'Patch Deployment',
]

CLOSURE_RESOLUTION_CATEGORY_OPTIONS = [
    'Process Improvement', 'Technical Fix', 'Capacity Expansion', 'Policy Change',
    'Escalation', 'Requirement Clarification', 'Project Closure',
]

CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS = [
    'Permanent Fix', 'Temporary Fix', 'Workaround', 'Rejected', 'Transferred',
]

CLOSURE_RESOLUTION_OWNERSHIP_OPTIONS = [
    'ISM', 'Network', 'IPBB', 'IPBH', 'OSDB', 'Security', 'Datacenter', 'Vendor', 'Customer',
]

TICKET_ANALYSIS_LAYERS = [
    {
        'key': 'operational_layer',
        'label': 'Operational Layer',
        'description': 'Operational ticket data organised by sub-sections.',
        'icon': 'fa-layer-group',  # fallback if static icon missing
        'subtabs': [
            {
                'key': 'context',
                'label': 'Context',
                'description': 'Ticket identity, ISM operation, service timeline, and organization.',
                'icon': 'fa-sitemap',
                'fields': [
                    {'key': 'code_project', 'label': 'Code Project (System Lock)', 'input_type': 'text', 'mandatory': False},
                    {'key': 'ticket_title', 'label': 'Ticket Title', 'input_type': 'text', 'mandatory': True},
                    {'key': 'ticket_id', 'label': 'Ticket ID', 'input_type': 'text', 'mandatory': True},
                    {'key': 'ticket_type', 'label': 'Ticket Type', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['NR', 'VMR', 'PMR', 'OCP']},
                    *REQUEST_SPEC_CONTEXT_FIELDS,
                    {'key': 'ticket_type_category', 'label': 'Ticket Type Category', 'input_type': 'select',
                     'mandatory': False, 'default_options': TICKET_TYPE_CATEGORY_OPTIONS},
                    {'key': 'project_name', 'label': 'Project Name', 'input_type': 'text', 'mandatory': True},
                    {'key': 'ism_action', 'label': 'ISM Action', 'input_type': 'select', 'mandatory': False,
                     'default_options': TICKET_ANALYSIS_ISM_ACTION_OPTIONS, 'allow_add_option': False,
                     'ism_compose': True, 'skip_layout': True},
                    {'key': 'ism_action_description', 'label': 'ISM Action Description', 'input_type': 'textarea',
                     'mandatory': False, 'ism_compose': True, 'skip_layout': True},
                    {'key': 'ism_action_time', 'label': 'ISM Action Time', 'input_type': 'date',
                     'mandatory': False, 'date_flexible_paste': True, 'ism_compose': True, 'skip_layout': True},
                    {'key': 'ism_actioner', 'label': 'ISM Actioner', 'input_type': 'text', 'mandatory': False,
                     'ism_compose': True, 'skip_layout': True},
                    {'key': 'ticket_status', 'label': 'Ticket Status', 'input_type': 'select', 'mandatory': False,
                     'default_options': TICKET_STATUS_OPTIONS, 'allow_add_option': False},
                    {'key': 'ticket_stage', 'label': 'Ticket Stage', 'input_type': 'select', 'mandatory': False,
                     'default_options': TICKET_STAGE_OPTIONS, 'allow_add_option': False},
                    {'key': 'type_of_service', 'label': 'Type of Service', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['New Service', 'Expansion', 'HA', 'DR', 'GDR']},
                    {'key': 'create_date', 'label': 'Create Date', 'input_type': 'date',
                     'mandatory': False, 'date_flexible_paste': True},
                    {'key': 'last_modified_date', 'label': 'Last Modified Date', 'input_type': 'date',
                     'mandatory': False, 'date_flexible_paste': True},
                    {'key': 'current_phase', 'label': 'Current Phase', 'input_type': 'text', 'mandatory': False},
                    {'key': 'last_update_ticket_description', 'label': 'Last Update (Ticket Description)',
                     'input_type': 'textarea', 'mandatory': False},
                    {'key': 'current_processor', 'label': 'Current Processor', 'input_type': 'text', 'mandatory': False},
                    {'key': 'originator', 'label': 'Originator', 'input_type': 'text', 'mandatory': False},
                    {'key': 'originator_general_office', 'label': 'Originator General Office', 'input_type': 'text',
                     'mandatory': False},
                    {'key': 'originator_manager', 'label': 'Originator Manager', 'input_type': 'text', 'mandatory': False},
                    {'key': 'infra_domain_category', 'label': 'Infra Domain Category', 'input_type': 'text',
                     'mandatory': False},
                    {'key': 'provider_general_office', 'label': 'Provider GENERAL_OFFICE', 'input_type': 'text',
                     'mandatory': False},
                    {'key': 'assigned_team', 'label': 'Assigned Team', 'input_type': 'text', 'mandatory': False},
                    {'key': 'age', 'label': 'Age', 'input_type': 'number', 'mandatory': False,
                     'input_attrs': {'min': '0', 'step': '1'}},
                    {'key': 'step_age_group_day', 'label': 'Step Age Group (Day)', 'input_type': 'number',
                     'mandatory': False, 'input_attrs': {'min': '0', 'step': '1'}},
                    {'key': 'aging_bucket', 'label': 'Aging Bucket', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['0-7', '8-15', '16-30', '>30']},
                    {'key': 'priority_ctio', 'label': 'Priority CTIO', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['1', '2', '3', '4', 'NULL']},
                ],
            },
            {
                'key': 'aging_analysis',
                'label': 'Aging Analysis',
                'description': 'First detection date, aging status, reason, and ownership.',
                'icon': 'fa-hourglass-half',
                'fields': [
                    {'key': 'first_aging_detection_date', 'label': 'First Aging Detection Date',
                     'input_type': 'date', 'mandatory': False,
                     'date_flexible_paste': True, 'auto_today_on_subtab_open': True},
                    {'key': 'aging_status', 'label': 'Aging Status', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['Open Aging', 'Under Analysis', 'Monitoring', 'Resolved', 'Closed']},
                    {'key': 'aging_reason_category', 'label': 'Aging Reason Category', 'input_type': 'select',
                     'mandatory': False,
                     'default_options': [
                         'Waiting Customer', 'Waiting Approval', 'Wating for Action', 'Technical Inquiry',
                         'Missing Requirement', 'Resource Limitation', 'Capacity Limitation', 'Change Dependency',
                         'Cross Team Dependency', 'Vendor Dependency', 'Process Delay', 'Project Dependency',
                         'Unknown', 'QA Challenges', 'Service Description', 'Lack Of Clarity Policy',
                     ]},
                    {'key': 'aging_reason_detail', 'label': 'Aging Reason Detail', 'input_type': 'text',
                     'mandatory': False},
                    {'key': 'aging_owner', 'label': 'Aging Owner', 'input_type': 'select', 'mandatory': False,
                     'default_options': [
                         'Customer', 'ISM', 'Network', 'Security', 'Datacenter', 'OSDB', 'IPBB', 'IPBH',
                         'Vendor', 'Multiple Teams',
                     ]},
                ],
            },
            {
                'key': 'governance',
                'label': 'Governance',
                'description': 'OLA breach, escalation, activity counters, and duration totals.',
                'icon': 'fa-shield-alt',
                'fields': [
                    {'key': 'ola_breach', 'label': 'OLA Breach', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['Yes', 'No'], 'allow_add_option': False},
                    {'key': 'escalation_level', 'label': 'Escalation Level', 'input_type': 'select', 'mandatory': False,
                     'default_options': ['None', 'L1', 'L2', 'L3', 'L4'], 'allow_add_option': False},
                    {'key': 'jump_count', 'label': 'Jump Count', 'input_type': 'number', 'mandatory': False,
                     'input_attrs': {'min': '0', 'step': '1'}},
                    {'key': 'park_count', 'label': 'Park Count', 'input_type': 'number', 'mandatory': False,
                     'input_attrs': {'min': '0', 'step': '1'}},
                    {'key': 'technical_inquiry_count', 'label': 'Technical Inquiry Count', 'input_type': 'number',
                     'mandatory': False, 'input_attrs': {'min': '0', 'step': '1'}},
                    {'key': 'total_park_duration_hour', 'label': 'Total Park Duration (Hour)',
                     'input_type': 'duration_hm', 'mandatory': False},
                    {'key': 'total_technical_inquiry_duration_hour',
                     'label': 'Total Technical Inquiry Duration (Hour)',
                     'input_type': 'duration_hm', 'mandatory': False},
                ],
            },
        ],
    },
    {
        'key': 'tagging_system_layer',
        'label': 'Tagging System',
        'subtitle': 'Structured ticket classification',
        'description': 'Assign major and minor tags linked to the ticket record.',
        'icon': 'fa-tags',
        'compose_field_count': 4,
        'subtabs': [
            {
                'key': 'tagging',
                'label': 'Tagging',
                'description': 'Create tags with auto-generated Tag ID and Tag Identify codes.',
                'icon': 'fa-tag',
                'fields': [],
            },
        ],
    },
    {
        'key': 'rca_layer',
        'label': 'RCA Layer',
        'subtitle': 'Executive Root Cause Analysis',
        'description': 'Executive root cause analysis.',
        'icon': 'fa-microscope',
        'subtabs': [
            {
                'key': 'rca',
                'label': 'RCA',
                'description': 'Root cause identification, classification, and risk assessment.',
                'icon': 'fa-search',
                'fields': [
                    {'key': 'first_aging_trigger', 'label': 'First Aging Trigger', 'input_type': 'select',
                     'mandatory': False, 'default_options': RCA_FIRST_AGING_TRIGGER_OPTIONS},
                    {'key': 'root_cause_category', 'label': 'Root Cause Category', 'input_type': 'select',
                     'mandatory': False, 'default_options': RCA_ROOT_CAUSE_CATEGORY_OPTIONS},
                    {
                        'key': 'root_cause_type',
                        'label': 'Root Cause Type',
                        'input_type': 'cascade_select',
                        'mandatory': False,
                        'parent_key': 'root_cause_type_tier1',
                        'child_key': 'root_cause_type_tier2',
                        'parent_options': list(ROOT_CAUSE_TYPE_CASCADE.keys()),
                        'cascade_options': ROOT_CAUSE_TYPE_CASCADE,
                    },
                    {'key': 'dominant_aging_cause', 'label': 'Dominant Aging Cause', 'input_type': 'select',
                     'mandatory': False, 'default_options': RCA_ROOT_CAUSE_CATEGORY_OPTIONS},
                    {'key': 'reoccurrence', 'label': 'Reoccurrence', 'input_type': 'select',
                     'mandatory': False, 'default_options': RCA_REOCCURRENCE_OPTIONS},
                    {'key': 'ticket_risk_level', 'label': 'Ticket Risk Level', 'input_type': 'select',
                     'mandatory': False, 'default_options': RCA_TICKET_RISK_LEVEL_OPTIONS},
                ],
            },
        ],
    },
    {
        'key': 'improvement_layer',
        'label': 'Improvement Layer',
        'subtitle': 'Continual Improvement & Governance',
        'description': 'Closure, resolution classification, and ownership.',
        'icon': 'fa-chart-line',
        'subtabs': [
            {
                'key': 'closure',
                'label': 'Closure',
                'description': 'Final blocking cause, resolution details, effectiveness, and ownership.',
                'icon': 'fa-check-circle',
                'fields': [
                    {'key': 'final_blocking_cause', 'label': 'Final Blocking Cause', 'input_type': 'select',
                     'mandatory': False, 'default_options': CLOSURE_FINAL_BLOCKING_CAUSE_OPTIONS},
                    {'key': 'resolution_type', 'label': 'Resolution Type', 'input_type': 'select',
                     'mandatory': False, 'default_options': CLOSURE_RESOLUTION_TYPE_OPTIONS},
                    {'key': 'resolution_category', 'label': 'Resolution Category', 'input_type': 'select',
                     'mandatory': False, 'default_options': CLOSURE_RESOLUTION_CATEGORY_OPTIONS},
                    {'key': 'resolution_effectiveness', 'label': 'Resolution Effectiveness',
                     'input_type': 'select', 'mandatory': False,
                     'default_options': CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS},
                    {'key': 'resolution_ownership', 'label': 'Resolution Ownership', 'input_type': 'select',
                     'mandatory': False, 'default_options': CLOSURE_RESOLUTION_OWNERSHIP_OPTIONS},
                ],
            },
        ],
    },
]

# Legacy flat categories removed (General, Infrastructure, Communication, Data, Support).

_LEGACY_FIELD_KEY_MAP = {
    'general.ticket_id': 'operational_layer.context.ticket_id',
    'general.ticket_title': 'operational_layer.context.ticket_title',
    'general.ticket_type': 'operational_layer.context.ticket_type',
}


def build_layout_sections(section_defs, prepared_fields):
    """Group prepared form fields into layout sections with grid spans."""
    by_key = {f['key']: f for f in prepared_fields}

    def _resolve_fields(field_items):
        fields = []
        for item in field_items:
            if isinstance(item, tuple):
                key, span = item[0], item[1]
            else:
                key = item['key']
                span = item.get('span', 6)
            fld = by_key.get(key)
            if not fld:
                continue
            fcopy = dict(fld)
            fcopy['grid_span'] = span
            fields.append(fcopy)
        return fields

    sections = []
    for sec in section_defs:
        subsections = []
        for sub in sec.get('subsections') or []:
            sub_fields = _resolve_fields(sub.get('fields') or [])
            if sub_fields:
                subsections.append({
                    'title': sub.get('title', ''),
                    'fields': sub_fields,
                })
        fields = _resolve_fields(sec.get('fields') or [])
        if not fields and not subsections:
            continue
        sections.append({
            'key': sec.get('key', ''),
            'title': sec['title'],
            'description': sec.get('description', ''),
            'icon': sec.get('icon', 'fa-folder'),
            'fields': fields,
            'subsections': subsections,
        })
    return sections


def option_category_key(layer_key, subtab_key):
    """DB category for TicketAnalysisOption rows."""
    return f'{layer_key}.{subtab_key}'


def field_storage_key(layer_key, subtab_key, field_key):
    return f'{layer_key}.{subtab_key}.{field_key}'


def field_form_name(layer_key, subtab_key, field_key):
    return f'field_{layer_key}_{subtab_key}_{field_key}'


def iter_ticket_analysis_fields():
    for layer in TICKET_ANALYSIS_LAYERS:
        for subtab in layer['subtabs']:
            for fld in subtab['fields']:
                if fld.get('input_type') == 'cascade_select':
                    yield layer['key'], subtab['key'], {
                        'key': fld['parent_key'], 'input_type': 'select',
                    }
                    yield layer['key'], subtab['key'], {
                        'key': fld['child_key'], 'input_type': 'select',
                    }
                else:
                    yield layer['key'], subtab['key'], fld


def get_cascade_field_definition(category_key, field_key):
    """Resolve parent/child keys for cascade_select storage."""
    for layer in TICKET_ANALYSIS_LAYERS:
        for subtab in layer['subtabs']:
            for fld in subtab['fields']:
                if fld.get('input_type') != 'cascade_select':
                    continue
                if option_category_key(layer['key'], subtab['key']) != category_key:
                    continue
                if field_key in (fld['parent_key'], fld['child_key']):
                    return fld
    return None


def get_field_definition(category_key, field_key):
    """category_key is layer.subtab (e.g. operational_layer.context)."""
    cascade = get_cascade_field_definition(category_key, field_key)
    if cascade:
        return cascade
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if option_category_key(layer_key, subtab_key) == category_key and fld['key'] == field_key:
            return fld
    return None


def normalize_field_values(field_values):
    """Map legacy general.* and renamed context keys on read."""
    if not isinstance(field_values, dict):
        return {}
    out = dict(field_values)
    for old_key, new_key in _LEGACY_FIELD_KEY_MAP.items():
        if old_key in out and new_key not in out:
            out[new_key] = out[old_key]
    for old_key, new_key in CONTEXT_FIELD_LEGACY_STORAGE_MAP.items():
        if old_key in out and new_key not in out:
            out[new_key] = out[old_key]
    return out


def context_field_value(field_values, field_key, default=''):
    """Read a context field using new storage key with legacy fallback."""
    fv = normalize_field_values(field_values or {})
    new_key = field_storage_key('operational_layer', 'context', field_key)
    val = fv.get(new_key)
    if val not in (None, ''):
        return val
    for old_key, mapped_key in CONTEXT_FIELD_LEGACY_STORAGE_MAP.items():
        if mapped_key == new_key and old_key in fv:
            return fv.get(old_key)
    return default


def ticket_id_from_field_values(field_values):
    field_values = normalize_field_values(field_values or {})
    return (field_values.get('operational_layer.context.ticket_id') or '').strip()


TICKET_TYPE_STORAGE_KEY = 'operational_layer.context.ticket_type'

# PREFIX-TYPE-YYYYMMDD-SEQ (e.g. MCI-VMR-20260530-00012, MCI-NR-20251201-00014)
TICKET_ID_TYPE_SEGMENT_RE = re.compile(
    r'^[A-Za-z0-9]+-([A-Za-z0-9]+)-\d{8}-\d+$',
)


def parse_ticket_type_from_ticket_id(ticket_id):
    """Extract Ticket Type segment when ID matches PREFIX-TYPE-DATE-SEQ."""
    from .ticket_analysis_lookup import normalize_ticket_id

    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return ''
    match = TICKET_ID_TYPE_SEGMENT_RE.match(tid)
    if not match:
        return ''
    return match.group(1).upper()


def inject_ticket_type_from_ticket_id(field_values, ticket_id=None):
    """Sync Ticket Type from Ticket ID when ID matches PREFIX-TYPE-DATE-SEQ."""
    from .ticket_analysis_lookup import normalize_ticket_id

    out = dict(field_values or {})
    tid = normalize_ticket_id(ticket_id or '') or normalize_ticket_id(ticket_id_from_field_values(out))
    inferred = parse_ticket_type_from_ticket_id(tid)
    if not inferred:
        return out
    current = (out.get(TICKET_TYPE_STORAGE_KEY) or '').strip().upper()
    if current == inferred:
        return out
    out[TICKET_TYPE_STORAGE_KEY] = inferred
    return out


def prepare_ticket_analysis_field_values(field_values, code_project=None):
    """Normalize legacy keys, backfill CodeProject, infer Ticket Type from Ticket ID."""
    out = normalize_field_values(field_values or {})
    if code_project:
        out = inject_record_code_project_into_field_values(out, code_project)
    out = inject_ticket_type_from_ticket_id(out)
    out = normalize_request_spec_field_values(out)
    out = compute_context_request_spec_totals(out)
    return out


def code_project_from_field_values(field_values):
    field_values = normalize_field_values(field_values or {})
    return (field_values.get('operational_layer.context.code_project') or '').strip()


def inject_record_code_project_into_field_values(field_values, code_project):
    """Ensure Context CodeProject field is populated from record column when missing."""
    if not code_project:
        return field_values
    out = normalize_field_values(field_values or {})
    if not (out.get('operational_layer.context.code_project') or '').strip():
        out['operational_layer.context.code_project'] = code_project.strip()
    return out
