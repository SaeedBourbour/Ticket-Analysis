"""Multi-user ticket work: scoped merges and per-user contribution stats."""
from collections import OrderedDict

from .timezone_utils import format_jalali_datetime
from .ticket_analysis_constants import (
    ACTION_ENTRIES_STORAGE_KEY,
    ACTION_ENTRY_FIELD_KEYS,
    OPERATIONAL_PROGRESS_SUBTABS,
    field_storage_key,
    iter_ticket_analysis_fields,
    normalize_field_values,
    operational_layer_fill_stats,
    resolve_active_layer_label,
)

ACTIVE_LAYER_LABELS = {
    'operational_layer': 'Operational Layer',
    'tagging_system_layer': 'Tagging System',
    'rca_layer': 'RCA Layer',
    'improvement_layer': 'Improvement Layer',
}


def _user_display(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_authenticated:
        return '—'
    return (user.get_full_name() or '').strip() or user.get_username() or '—'


def _last_changed_field_label(prev_field_values, curr_field_values):
    prev = normalize_field_values(prev_field_values or {})
    curr = normalize_field_values(curr_field_values or {})
    last_label = '—'
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        key = field_storage_key(layer_key, subtab_key, fld['key'])
        prev_val = str(prev.get(key, '')).strip()
        curr_val = str(curr.get(key, '')).strip()
        if prev_val != curr_val and curr_val:
            last_label = fld.get('label') or fld['key']
    if last_label == '—':
        prev_actions = str(prev.get(ACTION_ENTRIES_STORAGE_KEY, '')).strip()
        curr_actions = str(curr.get(ACTION_ENTRIES_STORAGE_KEY, '')).strip()
        if prev_actions != curr_actions and curr_actions:
            last_label = 'Action history'
    return last_label


def _operational_storage_keys():
    keys = []
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if layer_key != 'operational_layer':
            continue
        if subtab_key not in OPERATIONAL_PROGRESS_SUBTABS:
            continue
        if fld['key'] in ACTION_ENTRY_FIELD_KEYS:
            continue
        keys.append(field_storage_key(layer_key, subtab_key, fld['key']))
    keys.append(ACTION_ENTRIES_STORAGE_KEY)
    return keys


def merge_field_values_scoped(existing, incoming, active_layer='', active_subtab=''):
    """
    Merge incoming non-empty fields, scoped to active layer (and operational subtab when set).
    Enables concurrent work on different layers/sections without overwriting other areas.
    """
    incoming = normalize_field_values(incoming or {})
    if not active_layer:
        merged = dict(existing or {})
        for key, val in incoming.items():
            if val is not None and str(val).strip() != '':
                merged[key] = str(val).strip()
        return normalize_field_values(merged)

    merged = dict(existing or {})
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        if layer_key != active_layer:
            continue
        if active_layer == 'operational_layer' and active_subtab:
            if subtab_key != active_subtab:
                continue
        key = field_storage_key(layer_key, subtab_key, fld['key'])
        if key not in incoming:
            continue
        val = incoming[key]
        if val is not None and str(val).strip() != '':
            merged[key] = str(val).strip()
    return normalize_field_values(merged)


def build_ticket_contributor_breakdown(record, revision_limit=500):
    """Per-user work log and aggregate operational completion for a ticket."""
    if not record or not record.pk:
        return {
            'ticket_operational_pct': 0,
            'ticket_operational_filled': 0,
            'ticket_operational_total': 0,
            'contributors': [],
        }

    op_keys = _operational_storage_keys()
    op_total = len(op_keys)
    ticket_op = operational_layer_fill_stats(record.field_values or {})

    revs = list(
        record.revisions.select_related('saved_by').order_by('saved_at')[:revision_limit],
    )
    if not revs:
        return {
            'ticket_operational_pct': ticket_op['pct'],
            'ticket_operational_filled': ticket_op['filled'],
            'ticket_operational_total': ticket_op['total'],
            'contributors': [],
        }

    prev_nums = sorted({
        rev.revision_number - 1
        for rev in revs
        if rev.revision_number > 1
    })
    prev_by_num = {
        r.revision_number: r.field_values or {}
        for r in record.revisions.filter(
            revision_number__in=prev_nums,
        ).only('revision_number', 'field_values')
    }

    users = OrderedDict()

    for rev in revs:
        user = rev.saved_by
        if not user:
            continue
        uid = user.pk
        if uid not in users:
            users[uid] = {
                'user_id': uid,
                'display_name': _user_display(user),
                'save_count': 0,
                'last_log': '',
                'last_log_display': '—',
                'last_layer_label': '—',
                'last_action_log': '—',
                'operational_filled': 0,
                'operational_total': op_total,
                'operational_pct': 0,
                '_touched_keys': set(),
            }

        entry = users[uid]
        entry['save_count'] += 1
        entry['last_log'] = rev.saved_at.isoformat() if rev.saved_at else ''
        entry['last_log_display'] = (
            format_jalali_datetime(rev.saved_at) if rev.saved_at else '—'
        )
        entry['last_layer_label'] = resolve_active_layer_label(
            rev.active_layer or '',
            rev.field_values,
        )

        prev_fv = prev_by_num.get(rev.revision_number - 1, {})
        curr_fv = rev.field_values or {}
        entry['last_action_log'] = _last_changed_field_label(prev_fv, curr_fv)

        prev_norm = normalize_field_values(prev_fv)
        curr_norm = normalize_field_values(curr_fv)
        for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
            key = field_storage_key(layer_key, subtab_key, fld['key'])
            prev_val = str(prev_norm.get(key, '')).strip()
            curr_val = str(curr_norm.get(key, '')).strip()
            if prev_val != curr_val and curr_val:
                entry['_touched_keys'].add(key)

        prev_actions = str(prev_norm.get(ACTION_ENTRIES_STORAGE_KEY, '')).strip()
        curr_actions = str(curr_norm.get(ACTION_ENTRIES_STORAGE_KEY, '')).strip()
        if prev_actions != curr_actions and curr_actions:
            entry['_touched_keys'].add(ACTION_ENTRIES_STORAGE_KEY)

    contributors = []
    for entry in users.values():
        touched = entry.pop('_touched_keys')
        filled = sum(1 for key in op_keys if key in touched)
        entry['operational_filled'] = filled
        entry['operational_total'] = op_total
        entry['operational_pct'] = min(100, round(100 * filled / op_total)) if op_total else 0
        contributors.append(entry)

    contributors.sort(key=lambda c: c.get('last_log') or '', reverse=True)

    return {
        'ticket_operational_pct': ticket_op['pct'],
        'ticket_operational_filled': ticket_op['filled'],
        'ticket_operational_total': ticket_op['total'],
        'contributors': contributors,
    }


def build_admin_log_history_groups(
    preset='today',
    date_from='',
    date_to='',
    ticket_id='',
    limit=None,
):
    """
    Admin log history — one expandable row per ticket; nested rows list every contributor.
    Tickets appear when they have at least one save in the date range.
    """
    from django.db.models import Q

    from .models import TicketAnalysisRevision
    from .ticket_analysis_activity import resolve_activity_date_range
    from .ticket_analysis_constants import TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT
    from .ticket_analysis_lookup import normalize_ticket_id

    preset = (preset or 'today').strip()
    ticket_id = normalize_ticket_id((ticket_id or '').strip())
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(
        preset, date_from, date_to,
    )
    if limit is None:
        limit = TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT

    qs = (
        TicketAnalysisRevision.objects.filter(
            saved_at__gte=start_dt,
            saved_at__lte=end_dt,
        )
        .select_related('analysis', 'saved_by')
        .order_by('-saved_at')
    )
    if ticket_id:
        qs = qs.filter(
            Q(analysis__ticket_id__icontains=ticket_id)
            | Q(analysis__field_values__icontains=ticket_id),
        )

    fetch_cap = max(limit * 40, 200)
    revisions = list(qs[:fetch_cap])

    groups_by_aid = OrderedDict()
    for rev in revisions:
        aid = rev.analysis_id
        if aid not in groups_by_aid:
            groups_by_aid[aid] = []
        groups_by_aid[aid].append(rev)

    groups = []
    for aid, revs_in_range in groups_by_aid.items():
        if len(groups) >= limit:
            break
        revs_in_range.sort(
            key=lambda r: r.saved_at.isoformat() if r.saved_at else '',
            reverse=True,
        )
        latest = revs_in_range[0]
        analysis = latest.analysis
        if not analysis:
            continue

        prev_rev = (
            TicketAnalysisRevision.objects.filter(
                analysis_id=aid,
                revision_number__lt=latest.revision_number,
            )
            .order_by('-revision_number')
            .only('field_values')
            .first()
        )
        prev_fv = prev_rev.field_values if prev_rev else {}
        norm_fv = normalize_field_values(latest.field_values or {})
        ticket_title = (
            norm_fv.get('operational_layer.context.ticket_title') or ''
        ).strip() or '—'
        project_name = (
            norm_fv.get('operational_layer.context.project_name') or ''
        ).strip() or '—'
        tid = (
            (analysis.ticket_id or '').strip()
            or norm_fv.get('operational_layer.context.ticket_id', '').strip()
            or '—'
        )

        collab = build_ticket_contributor_breakdown(analysis)
        contributors = collab.get('contributors') or []
        user_names = [c.get('display_name') or '' for c in contributors if c.get('display_name')]
        users_summary = ', '.join(user_names[:3])
        if len(user_names) > 3:
            users_summary += f' +{len(user_names) - 3}'

        groups.append({
            'record_id': aid,
            'ticket_id': tid,
            'ticket_title': ticket_title,
            'project_name': project_name,
            'last_log': format_jalali_datetime(latest.saved_at) if latest.saved_at else '—',
            'last_log_iso': latest.saved_at.isoformat() if latest.saved_at else '',
            'contributors_summary': users_summary or '—',
            'contributor_count': len(contributors),
            'save_count_in_range': len(revs_in_range),
            'operational_fill_pct': collab['ticket_operational_pct'],
            'operational_filled': collab['ticket_operational_filled'],
            'operational_total': collab['ticket_operational_total'],
            'contributors': contributors,
        })

    groups.sort(key=lambda g: g.get('last_log_iso') or '', reverse=True)
    return groups, resolved_preset, start_dt, end_dt
