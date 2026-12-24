"""User activity list for Ticket Analysis — tickets entered or worked on."""
import json
import os
import re
from collections import OrderedDict, defaultdict
from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from .models import (
    CodeProj,
    TagMajorOption,
    TagMinorOption,
    TagTicket,
    TicketAnalysis,
    TicketAnalysisInteractionCount,
    TicketAnalysisInteractionLog,
    TicketAnalysisRevision,
)
from .permissions import TICKET_ANALYSIS_PAGE_NAME, check_page_permission
from .ticket_analysis_constants import (
    TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_FILTER_LIMIT,
    TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_INITIAL_LIMIT,
    TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET,
    TICKET_ANALYSIS_INTERACTION_TYPES,
    context_field_value,
    field_storage_key,
    iter_ticket_analysis_fields,
    normalize_field_values,
    parse_action_entries,
    prepare_ticket_analysis_field_values,
    resolve_active_layer_label,
)
from .ticket_analysis_lookup import normalize_ticket_id, ticket_id_from_record
from .timezone_utils import app_now, app_today, coerce_to_app_local, format_jalali_datetime, parse_app_date

INTERACTION_TYPE_LABELS = {
    TicketAnalysisInteractionCount.INTERACTION_PHONE: 'Phone call',
    TicketAnalysisInteractionCount.INTERACTION_EMAIL: 'Email',
    TicketAnalysisInteractionCount.INTERACTION_MEETING: 'Meeting',
    TicketAnalysisInteractionCount.INTERACTION_ESCALATION: 'Scalation',
}

_FV = field_storage_key

ACTIVITY_USER_ALL = 'all'

ACTIVITY_DATE_PRESETS = (
    ('today', 'Today'),
    ('last_week', 'Last week'),
    ('last_month', 'Last month'),
    ('custom', 'Custom range'),
)

INTERACTION_ATTACHMENT_MAX_BYTES = 15 * 1024 * 1024
INTERACTION_ATTACHMENT_ALLOWED_EXTENSIONS = frozenset({
    '.pdf', '.doc', '.docx', '.xls', '.xlsx',
})

ACTIVE_LAYER_LABELS_MAP = {
    'operational_layer': 'Operational Layer',
    'rca_layer': 'RCA Layer',
    'improvement_layer': 'Improvement Layer',
    '': '—',
}


def _activity_last_layer_label(layer_key, field_values=None):
    return resolve_active_layer_label(layer_key, field_values)


def _user_display(user):
    if not user:
        return '—'
    return (user.get_full_name() or '').strip() or user.get_username() or '—'


def _identity_key(value):
    return re.sub(r'\s+', ' ', str(value or '').strip()).casefold()


def _user_identity_keys(user):
    """ISM Actioner is free text, so match on both full name and username."""
    if not user:
        return frozenset()
    keys = {
        _identity_key(user.get_full_name()),
        _identity_key(user.get_username()),
    }
    keys.discard('')
    return frozenset(keys)


def count_action_entries(record, identity_keys=None):
    """ISM action rows on a ticket — all of them, or only those of one user."""
    entries = parse_action_entries(record.field_values or {})
    if identity_keys is None:
        return len(entries)
    if not identity_keys:
        return 0
    return sum(
        1
        for entry in entries
        if _identity_key(entry.get('ism_actioner') or entry.get('saved_by')) in identity_keys
    )


def _fv(record, layer, subtab, field_key, default=''):
    vals = prepare_ticket_analysis_field_values(
        record.field_values or {},
        code_project=getattr(record, 'code_project', None),
    )
    key = _FV(layer, subtab, field_key)
    v = vals.get(key, default)
    return (str(v).strip() if v is not None else default) or default


def _total_field_count():
    n = 0
    for _lk, _sk, fld in iter_ticket_analysis_fields():
        n += 1
    return n


_TOTAL_FIELDS = None


def get_total_field_count():
    global _TOTAL_FIELDS
    if _TOTAL_FIELDS is None:
        _TOTAL_FIELDS = _total_field_count()
    return _TOTAL_FIELDS


def resolve_activity_date_range(preset='', date_from='', date_to=''):
    """Return (start_dt, end_dt) inclusive for app timezone."""
    preset = (preset or 'all').strip().lower()
    now = coerce_to_app_local(app_now())
    today = app_today()

    if preset in {'all', 'any', 'none'}:
        return None, None, 'all'
    if preset == 'today':
        start = datetime.combine(today, datetime.min.time())
        end = datetime.combine(today, datetime.max.time()).replace(microsecond=0)
    elif preset == 'last_week':
        start = now - timedelta(days=7)
        end = now
    elif preset == 'last_month':
        start = now - timedelta(days=30)
        end = now
    elif preset == 'custom':
        start = parse_app_date(date_from)
        end_raw = parse_app_date(date_to)
        if not start or not end_raw:
            start = now - timedelta(days=30)
            end = now
        else:
            end = datetime.combine(end_raw.date(), datetime.max.time()).replace(microsecond=0)
    else:
        return None, None, 'all'

    start = coerce_to_app_local(start)
    end = coerce_to_app_local(end)
    if start and end and start > end:
        start, end = end, start
    return start, end, preset


def can_view_other_users_activity(user):
    """Any user with Ticket Analysis page access may browse others' My Activity."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME)


def resolve_activity_target_user(request_user, user_id_param=''):
    """Normal users always see self; staff may pick another active user."""
    if not request_user or not request_user.is_authenticated:
        return None
    if user_id_param and can_view_other_users_activity(request_user):
        try:
            uid = int(user_id_param)
        except (TypeError, ValueError):
            uid = request_user.pk
        return User.objects.filter(pk=uid, is_active=True).first()
    return request_user


def list_activity_users(request_user):
    """Users available in activity filter dropdown."""
    if can_view_other_users_activity(request_user):
        return list(
            User.objects.filter(is_active=True).order_by('username').values(
                'id', 'username', 'first_name', 'last_name',
            ),
        )
    return [{
        'id': request_user.pk,
        'username': request_user.username,
        'first_name': request_user.first_name,
        'last_name': request_user.last_name,
    }]


def list_user_activity_trend_users(request_user):
    """Users for User Activity Dashboard trend comparison dropdown."""
    if not request_user or not getattr(request_user, 'is_authenticated', False):
        return []
    if (
        getattr(request_user, 'is_superuser', False)
        or getattr(request_user, 'is_staff', False)
        or can_view_other_users_activity(request_user)
        or check_page_permission(request_user, 'user_activity_dashboard')
        or check_page_permission(request_user, 'ticket_analysis_activity')
    ):
        return list(
            User.objects.filter(is_active=True).order_by('username').values(
                'id', 'username', 'first_name', 'last_name',
            ),
        )
    return [{
        'id': request_user.pk,
        'username': request_user.username,
        'first_name': request_user.first_name,
        'last_name': request_user.last_name,
    }]


def _completion_pct(record):
    fv = normalize_field_values(record.field_values or {})
    filled = sum(1 for v in fv.values() if str(v).strip())
    total = get_total_field_count()
    return round(100 * filled / total) if total else 0


def _empty_interaction_counts():
    return {t: 0 for t in TICKET_ANALYSIS_INTERACTION_TYPES}


def interaction_progress_pct(counts):
    """Engagement progress from sum of phone + email + meeting counts."""
    total = sum(int(counts.get(t, 0) or 0) for t in TICKET_ANALYSIS_INTERACTION_TYPES)
    target = TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET or 1
    return min(100, round(100 * total / target))


def fetch_interaction_counts_by_analysis_all_users(analysis_ids):
    """Return {analysis_id: {phone, email, meeting}} summed across all users."""
    return {
        aid: dict(data['totals'])
        for aid, data in fetch_interaction_breakdown_by_analysis(analysis_ids).items()
    }


def fetch_interaction_breakdown_by_analysis(analysis_ids):
    """
    Return {analysis_id: {totals: {type: n}, by_user: [{user_id, user_label, counts, total}, ...]}}.
    Totals are unique per user per type (summed across users for display).
    """
    result = {
        aid: {'totals': _empty_interaction_counts(), 'by_user': []}
        for aid in analysis_ids
    }
    if not analysis_ids:
        return result

    by_analysis_user = defaultdict(dict)
    user_labels = {}

    rows = (
        TicketAnalysisInteractionCount.objects.filter(analysis_id__in=analysis_ids)
        .select_related('user')
        .order_by('analysis_id', 'user__username', 'interaction_type')
    )
    for row in rows:
        aid = row.analysis_id
        if aid not in result:
            continue
        uid = row.user_id
        itype = row.interaction_type
        cnt = int(row.count or 0)
        if cnt <= 0 or itype not in result[aid]['totals']:
            continue
        user_counts = by_analysis_user[aid].setdefault(uid, _empty_interaction_counts())
        user_counts[itype] = cnt
        result[aid]['totals'][itype] += cnt
        user_labels[(aid, uid)] = _user_display(row.user)

    for aid in analysis_ids:
        users_map = by_analysis_user.get(aid, {})
        by_user = []
        for uid, counts in users_map.items():
            entry_total = sum(int(counts.get(t, 0) or 0) for t in TICKET_ANALYSIS_INTERACTION_TYPES)
            if entry_total <= 0:
                continue
            by_user.append({
                'user_id': uid,
                'user_label': user_labels.get((aid, uid), f'User #{uid}'),
                'counts': dict(counts),
                'total': entry_total,
            })
        by_user.sort(key=lambda x: (-x['total'], (x.get('user_label') or '').lower()))
        result[aid]['by_user'] = by_user

    return result


def _interaction_payload_for_analysis(analysis_id, acting_user=None):
    """Totals + per-user breakdown (+ optional acting user's counts) for one ticket."""
    breakdown = fetch_interaction_breakdown_by_analysis([analysis_id]).get(
        analysis_id,
        {'totals': _empty_interaction_counts(), 'by_user': []},
    )
    totals = breakdown['totals']
    payload = {
        'interaction_counts': totals,
        'interaction_breakdown': breakdown['by_user'],
        'interaction_total': sum(int(totals.get(t, 0) or 0) for t in TICKET_ANALYSIS_INTERACTION_TYPES),
        'interaction_progress_pct': interaction_progress_pct(totals),
    }
    if acting_user:
        payload['current_user_interaction_counts'] = fetch_interaction_counts_by_analysis(
            acting_user, [analysis_id],
        )[analysis_id]
    return payload


def fetch_interaction_counts_by_analysis(target_user, analysis_ids):
    """Return {analysis_id: {phone, email, meeting}} for target_user."""
    result = {aid: _empty_interaction_counts() for aid in analysis_ids}
    if not target_user or not analysis_ids:
        return result
    rows = TicketAnalysisInteractionCount.objects.filter(
        user=target_user,
        analysis_id__in=analysis_ids,
    ).values('analysis_id', 'interaction_type', 'count')
    for row in rows:
        aid = row['analysis_id']
        itype = row['interaction_type']
        if aid in result and itype in result[aid]:
            result[aid][itype] = int(row['count'] or 0)
    return result


def increment_interaction_count(target_user, analysis_id, interaction_type):
    """Increment one interaction counter; return updated counts + progress."""
    if interaction_type not in TICKET_ANALYSIS_INTERACTION_TYPES:
        return None
    if not TicketAnalysis.objects.filter(pk=analysis_id).exists():
        return None
    now = timezone.now()
    obj, _created = TicketAnalysisInteractionCount.objects.get_or_create(
        analysis_id=analysis_id,
        user=target_user,
        interaction_type=interaction_type,
        defaults={'count': 0, 'last_clicked_at': now},
    )
    TicketAnalysisInteractionCount.objects.filter(pk=obj.pk).update(
        count=F('count') + 1,
        last_clicked_at=now,
    )
    obj.refresh_from_db()
    payload = _interaction_payload_for_analysis(analysis_id, acting_user=target_user)
    current_user_counts = payload.get('current_user_interaction_counts') or _empty_interaction_counts()
    return {
        **payload,
        'clicked_type': interaction_type,
        'clicked_count': current_user_counts.get(interaction_type, 0),
    }


def _validate_interaction_attachment(interaction_type, uploaded_file):
    """Return error message or None if attachment is acceptable."""
    if not uploaded_file:
        return None
    if interaction_type not in ('email', 'meeting'):
        return 'Attachments are only allowed for email and meeting logs.'
    size = getattr(uploaded_file, 'size', 0) or 0
    if size > INTERACTION_ATTACHMENT_MAX_BYTES:
        return f'Attachment is too large (max {INTERACTION_ATTACHMENT_MAX_BYTES // (1024 * 1024)} MB).'
    ext = os.path.splitext(getattr(uploaded_file, 'name', '') or '')[1].lower()
    if ext and ext not in INTERACTION_ATTACHMENT_ALLOWED_EXTENSIONS:
        allowed = ', '.join(sorted(INTERACTION_ATTACHMENT_ALLOWED_EXTENSIONS))
        return f'Unsupported file type. Allowed: {allowed}'
    return None


def log_activity_interaction(
    target_user,
    analysis_id,
    interaction_type,
    description='',
    attachment=None,
    escalate_to='',
):
    """
    Save engagement description (+ optional attachment), then increment counter.
    Returns dict with counts or {'error': '...'}.
    """
    interaction_type = (interaction_type or '').strip().lower()
    escalate_to = (escalate_to or '').strip()
    if interaction_type == TicketAnalysisInteractionCount.INTERACTION_ESCALATION:
        description = _sanitize_escalation_html(description)
        if not escalate_to:
            return {'error': 'Scalate To is required for scalation.'}
        if not _plain_text_from_html(description):
            return {'error': 'Scalation reason is required.'}
    else:
        description = (description or '').strip()
        if not description:
            return {'error': 'Description is required.'}
    if interaction_type not in TICKET_ANALYSIS_INTERACTION_TYPES:
        return {'error': 'Invalid interaction type.'}
    if not TicketAnalysis.objects.filter(pk=analysis_id).exists():
        return {'error': 'Record not found.'}

    attachment_error = _validate_interaction_attachment(interaction_type, attachment)
    if attachment_error:
        return {'error': attachment_error}

    log = TicketAnalysisInteractionLog(
        analysis_id=analysis_id,
        user=target_user,
        interaction_type=interaction_type,
        description=description,
        escalate_to=escalate_to if interaction_type == TicketAnalysisInteractionCount.INTERACTION_ESCALATION else '',
    )
    if attachment:
        log.attachment = attachment
    log.save()

    result = increment_interaction_count(target_user, analysis_id, interaction_type)
    if not result:
        return {'error': 'Could not update interaction count.'}
    result['log_id'] = log.pk
    if log.attachment:
        result['attachment_name'] = display_attachment_filename(log.attachment.name)
    return result


def build_user_activity_rows(target_user, start_dt, end_dt):
    """
    One row per ticket the user created, updated, or saved a revision on
    within [start_dt, end_dt].
    """
    if not target_user:
        return []

    revs = list(
        TicketAnalysisRevision.objects.filter(
            saved_by=target_user,
            saved_at__gte=start_dt,
            saved_at__lte=end_dt,
        )
        .select_related('analysis')
        .order_by('-saved_at'),
    )

    rev_stats = defaultdict(lambda: {
        'save_count': 0,
        'first_at': None,
        'last_at': None,
        'last_layer': '',
    })
    analysis_ids = set()

    for rev in revs:
        aid = rev.analysis_id
        analysis_ids.add(aid)
        st = rev_stats[aid]
        st['save_count'] += 1
        saved = coerce_to_app_local(rev.saved_at)
        if st['first_at'] is None or saved < st['first_at']:
            st['first_at'] = saved
        if st['last_at'] is None or saved > st['last_at']:
            st['last_at'] = saved
            st['last_layer'] = rev.active_layer or ''

    touched = TicketAnalysis.objects.filter(
        Q(created_by=target_user, created_at__gte=start_dt, created_at__lte=end_dt)
        | Q(updated_by=target_user, updated_at__gte=start_dt, updated_at__lte=end_dt),
    ).values_list('id', flat=True)
    analysis_ids.update(touched)

    if not analysis_ids:
        return []

    records = {
        r.id: r
        for r in TicketAnalysis.objects.filter(pk__in=analysis_ids).select_related(
            'created_by', 'updated_by',
        )
    }
    interaction_map = fetch_interaction_breakdown_by_analysis(analysis_ids)
    code_projects = {
        (rec.code_project or '').strip()
        for rec in records.values()
        if (rec.code_project or '').strip() and not str(rec.code_project).startswith('DRAFT-')
    }
    service_name_by_code = {}
    if code_projects:
        for cp in CodeProj.objects.filter(
            final_code__in=code_projects,
            is_deleted=False,
        ).select_related('service'):
            if cp.service:
                service_name_by_code[cp.final_code] = (cp.service.service_name or '').strip()

    target_identity_keys = _user_identity_keys(target_user)

    rows = []
    for aid in analysis_ids:
        rec = records.get(aid)
        if not rec:
            continue
        st = rev_stats.get(aid, {
            'save_count': 0,
            'first_at': None,
            'last_at': None,
            'last_layer': '',
        })

        first_at = st['first_at']
        last_at = st['last_at']
        action_total = count_action_entries(rec, target_identity_keys)
        if rec.created_by_id == target_user.pk:
            created = coerce_to_app_local(rec.created_at)
            if created and (first_at is None or created < first_at):
                first_at = created
            if created and (last_at is None or created > last_at):
                last_at = created
        if rec.updated_by_id == target_user.pk:
            updated = coerce_to_app_local(rec.updated_at)
            if updated and (first_at is None or updated < first_at):
                first_at = updated
            if updated and (last_at is None or updated > last_at):
                last_at = updated

        if first_at is None and last_at is None:
            continue

        layer_key = st['last_layer'] or ''
        interaction_data = interaction_map.get(aid, {'totals': _empty_interaction_counts(), 'by_user': []})
        interaction_counts = interaction_data['totals']
        interaction_total = sum(interaction_counts.values())
        project_name = _fv(rec, 'operational_layer', 'context', 'project_name')
        if not project_name:
            cp_code = (rec.code_project or '').strip()
            if cp_code:
                project_name = service_name_by_code.get(cp_code, '')
        rows.append({
            'record_id': rec.id,
            'ticket_id': ticket_id_from_record(rec) or _fv(rec, 'operational_layer', 'context', 'ticket_id'),
            'ticket_title': _fv(rec, 'operational_layer', 'context', 'ticket_title') or '—',
            'project_name': project_name or '—',
            'domain_category': context_field_value(rec.field_values or {}, 'infra_domain_category') or _fv(rec, 'operational_layer', 'context', 'domain_category') or '—',
            'ticket_type_category': _fv(rec, 'operational_layer', 'context', 'ticket_type_category') or '—',
            'aging_bucket': _fv(rec, 'operational_layer', 'context', 'aging_bucket') or '—',
            'ticket_risk_level': _fv(rec, 'rca_layer', 'rca', 'ticket_risk_level') or '—',
            'ticket_status': _fv(rec, 'operational_layer', 'context', 'ticket_status') or '—',
            'save_count': st['save_count'],
            'first_activity_at': first_at.isoformat() if first_at else '',
            'last_activity_at': last_at.isoformat() if last_at else '',
            'last_layer': layer_key,
            'last_layer_label': _activity_last_layer_label(layer_key, rec.field_values),
            'completion_pct': _completion_pct(rec),
            'interaction_counts': interaction_counts,
            'interaction_breakdown': interaction_data.get('by_user') or [],
            'interaction_total': interaction_total,
            'interaction_progress_pct': interaction_progress_pct(interaction_counts),
            'action_total': action_total,
            'created_by': _user_display(rec.created_by),
            'updated_by': _user_display(rec.updated_by),
        })

    rows.sort(key=lambda r: r.get('last_activity_at') or '', reverse=True)
    return rows


def build_all_users_activity_rows(start_dt, end_dt):
    """
    One row per ticket with any activity (any user) within [start_dt, end_dt].
    Interaction counts and save counts are aggregated across all users.
    """
    revs = list(
        TicketAnalysisRevision.objects.filter(
            saved_at__gte=start_dt,
            saved_at__lte=end_dt,
        )
        .select_related('analysis')
        .order_by('-saved_at'),
    )

    rev_stats = defaultdict(lambda: {
        'save_count': 0,
        'first_at': None,
        'last_at': None,
        'last_layer': '',
    })
    analysis_ids = set()

    for rev in revs:
        aid = rev.analysis_id
        analysis_ids.add(aid)
        st = rev_stats[aid]
        st['save_count'] += 1
        saved = coerce_to_app_local(rev.saved_at)
        if st['first_at'] is None or saved < st['first_at']:
            st['first_at'] = saved
        if st['last_at'] is None or saved > st['last_at']:
            st['last_at'] = saved
            st['last_layer'] = rev.active_layer or ''

    touched = TicketAnalysis.objects.filter(
        Q(created_at__gte=start_dt, created_at__lte=end_dt)
        | Q(updated_at__gte=start_dt, updated_at__lte=end_dt),
    ).values_list('id', flat=True)
    analysis_ids.update(touched)

    if not analysis_ids:
        return []

    records = {
        r.id: r
        for r in TicketAnalysis.objects.filter(pk__in=analysis_ids).select_related(
            'created_by', 'updated_by',
        )
    }
    interaction_map = fetch_interaction_breakdown_by_analysis(analysis_ids)
    code_projects = {
        (rec.code_project or '').strip()
        for rec in records.values()
        if (rec.code_project or '').strip() and not str(rec.code_project).startswith('DRAFT-')
    }
    service_name_by_code = {}
    if code_projects:
        for cp in CodeProj.objects.filter(
            final_code__in=code_projects,
            is_deleted=False,
        ).select_related('service'):
            if cp.service:
                service_name_by_code[cp.final_code] = (cp.service.service_name or '').strip()

    rows = []
    for aid in analysis_ids:
        rec = records.get(aid)
        if not rec:
            continue
        st = rev_stats.get(aid, {
            'save_count': 0,
            'first_at': None,
            'last_at': None,
            'last_layer': '',
        })

        first_at = st['first_at']
        last_at = st['last_at']
        action_total = count_action_entries(rec)
        created = coerce_to_app_local(rec.created_at)
        if created and start_dt <= created <= end_dt:
            if first_at is None or created < first_at:
                first_at = created
            if last_at is None or created > last_at:
                last_at = created
        updated = coerce_to_app_local(rec.updated_at)
        if updated and start_dt <= updated <= end_dt:
            if first_at is None or updated < first_at:
                first_at = updated
            if last_at is None or updated > last_at:
                last_at = updated

        if first_at is None and last_at is None:
            continue

        layer_key = st['last_layer'] or ''
        interaction_data = interaction_map.get(aid, {'totals': _empty_interaction_counts(), 'by_user': []})
        interaction_counts = interaction_data['totals']
        interaction_total = sum(interaction_counts.values())
        project_name = _fv(rec, 'operational_layer', 'context', 'project_name')
        if not project_name:
            cp_code = (rec.code_project or '').strip()
            if cp_code:
                project_name = service_name_by_code.get(cp_code, '')
        rows.append({
            'record_id': rec.id,
            'ticket_id': ticket_id_from_record(rec) or _fv(rec, 'operational_layer', 'context', 'ticket_id'),
            'ticket_title': _fv(rec, 'operational_layer', 'context', 'ticket_title') or '—',
            'project_name': project_name or '—',
            'domain_category': context_field_value(rec.field_values or {}, 'infra_domain_category') or _fv(rec, 'operational_layer', 'context', 'domain_category') or '—',
            'ticket_type_category': _fv(rec, 'operational_layer', 'context', 'ticket_type_category') or '—',
            'aging_bucket': _fv(rec, 'operational_layer', 'context', 'aging_bucket') or '—',
            'ticket_risk_level': _fv(rec, 'rca_layer', 'rca', 'ticket_risk_level') or '—',
            'ticket_status': _fv(rec, 'operational_layer', 'context', 'ticket_status') or '—',
            'save_count': st['save_count'],
            'first_activity_at': first_at.isoformat() if first_at else '',
            'last_activity_at': last_at.isoformat() if last_at else '',
            'last_layer': layer_key,
            'last_layer_label': _activity_last_layer_label(layer_key, rec.field_values),
            'completion_pct': _completion_pct(rec),
            'interaction_counts': interaction_counts,
            'interaction_breakdown': interaction_data.get('by_user') or [],
            'interaction_total': interaction_total,
            'interaction_progress_pct': interaction_progress_pct(interaction_counts),
            'action_total': action_total,
            'created_by': _user_display(rec.created_by),
            'updated_by': _user_display(rec.updated_by),
        })

    rows.sort(key=lambda r: r.get('last_activity_at') or '', reverse=True)
    return rows


def _parse_tag_filter_option_id(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _normalize_tag_filter_item(major_option_id='', minor_option_id='', tag_comment=''):
    major_id = _parse_tag_filter_option_id(major_option_id)
    minor_id = _parse_tag_filter_option_id(minor_option_id)
    comment_q = (tag_comment or '').strip()
    if major_id is None and minor_id is None and not comment_q:
        return None
    return {
        'major_id': major_id,
        'minor_id': minor_id,
        'comment': comment_q,
    }


def _dedupe_tag_filter_items(items):
    seen = set()
    out = []
    for item in items or []:
        if not item:
            continue
        key = (item.get('major_id'), item.get('minor_id'), (item.get('comment') or '').strip())
        if key in seen:
            continue
        seen.add(key)
        out.append({
            'major_id': item.get('major_id'),
            'minor_id': item.get('minor_id'),
            'comment': (item.get('comment') or '').strip(),
        })
    return out


def parse_activity_tag_filters(tag_filters_json='', major_option_id='', minor_option_id='', tag_comment=''):
    """Parse one or more tag filter criteria from JSON array or legacy single params."""
    items = []
    if tag_filters_json:
        try:
            raw = json.loads(tag_filters_json)
        except (TypeError, ValueError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, list):
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                item = _normalize_tag_filter_item(
                    entry.get('major_id', entry.get('tag_major_id', '')),
                    entry.get('minor_id', entry.get('tag_minor_id', '')),
                    entry.get('comment', entry.get('tag_comment', '')),
                )
                if item:
                    items.append(item)
    if not items:
        item = _normalize_tag_filter_item(major_option_id, minor_option_id, tag_comment)
        if item:
            items.append(item)
    return _dedupe_tag_filter_items(items)


def _matching_ids_for_tag_filter_item(item):
    qs = TagTicket.objects.all()
    major_id = item.get('major_id')
    minor_id = item.get('minor_id')
    comment_q = (item.get('comment') or '').strip()
    if major_id is not None:
        qs = qs.filter(major_option_id=major_id)
    if minor_id is not None:
        qs = qs.filter(minor_option_id=minor_id)
    if comment_q:
        qs = qs.filter(comment=comment_q)
    analysis_ids = set(
        qs.exclude(analysis_id__isnull=True).values_list('analysis_id', flat=True),
    )
    ticket_ids = set()
    for tid in qs.values_list('ticket_id', flat=True):
        norm = normalize_ticket_id(tid or '')
        if norm:
            ticket_ids.add(norm)
    return analysis_ids, ticket_ids


def _row_matches_tag_filter_item(row, item, record_id_key='record_id'):
    analysis_ids, ticket_ids = _matching_ids_for_tag_filter_item(item)
    rid = row.get(record_id_key)
    tid = normalize_ticket_id(row.get('ticket_id') or '')
    return rid in analysis_ids or (tid and tid in ticket_ids)


def apply_tag_filters_to_imported_qs(qs, tag_filters=None, *, ticket_id_field: str = 'ticket_id'):
    """
    Narrow an ImportedTicket queryset using TagTicket (SQL EXISTS), AND across filters.
    Avoids huge ticket_id__in lists that timeout SQL Server / Waitress.
    """
    from django.db.models import Exists, OuterRef, Q

    items = _dedupe_tag_filter_items(tag_filters)
    if not items:
        return qs
    ref = OuterRef(ticket_id_field)
    for item in items:
        tag_qs = TagTicket.objects.all()
        if item.get('major_id') is not None:
            tag_qs = tag_qs.filter(major_option_id=item['major_id'])
        if item.get('minor_id') is not None:
            tag_qs = tag_qs.filter(minor_option_id=item['minor_id'])
        comment_q = (item.get('comment') or '').strip()
        if comment_q:
            tag_qs = tag_qs.filter(comment=comment_q)
        match = Q(ticket_id__iexact=ref) | Q(analysis__ticket_id__iexact=ref)
        qs = qs.filter(Exists(tag_qs.filter(match)))
    return qs


def ticket_ids_matching_tag_filters(tag_filters=None) -> set[str] | None:
    """
    Ticket IDs that satisfy ALL tag filter criteria (AND).
    Returns None when no tag filters are active.
    """
    tag_filters = _dedupe_tag_filter_items(tag_filters)
    if not tag_filters:
        return None
    allowed: set[str] | None = None
    for item in tag_filters:
        analysis_ids, ticket_ids = _matching_ids_for_tag_filter_item(item)
        match_ids = {normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)}
        if analysis_ids:
            for rec in TicketAnalysis.objects.filter(pk__in=analysis_ids).iterator(chunk_size=500):
                norm = ticket_id_from_record(rec)
                if norm:
                    match_ids.add(norm)
        if allowed is None:
            allowed = match_ids
        else:
            allowed &= match_ids
    return allowed if allowed is not None else set()


def filter_activity_rows_by_tag_filters(rows, tag_filters=None):
    """Keep rows whose ticket matches ALL of the tag filter criteria (AND)."""
    tag_filters = _dedupe_tag_filter_items(tag_filters)
    if not tag_filters:
        return rows
    if not rows:
        return []
    try:
        filtered = []
        for row in rows:
            if all(_row_matches_tag_filter_item(row, item) for item in tag_filters):
                filtered.append(row)
        return filtered
    except Exception:
        return rows


def filter_activity_rows_by_tag(
    rows,
    major_option_id='',
    minor_option_id='',
    tag_comment='',
    tag_filters=None,
):
    """Keep rows whose ticket has a matching TagTicket assignment."""
    if tag_filters is not None:
        return filter_activity_rows_by_tag_filters(rows, tag_filters)
    item = _normalize_tag_filter_item(major_option_id, minor_option_id, tag_comment)
    if not item:
        return rows
    return filter_activity_rows_by_tag_filters(rows, [item])


def _activity_tag_filter_label(major_option_id='', minor_option_id='', tag_comment=''):
    major_id = _parse_tag_filter_option_id(major_option_id)
    minor_id = _parse_tag_filter_option_id(minor_option_id)
    comment_q = (tag_comment or '').strip()
    if major_id is None and minor_id is None and not comment_q:
        return ''
    parts = []
    if major_id is not None:
        major = TagMajorOption.objects.filter(pk=major_id).values_list('name', flat=True).first()
        if major:
            parts.append(major)
    if minor_id is not None:
        minor = TagMinorOption.objects.filter(pk=minor_id).values_list('name', flat=True).first()
        if minor:
            parts.append(minor)
    if comment_q:
        preview = comment_q if len(comment_q) <= 48 else (comment_q[:45] + '…')
        parts.append(f'Comment: "{preview}"')
    return ' / '.join(parts)


def _activity_tag_filter_label_for_item(item):
    return _activity_tag_filter_label(
        item.get('major_id') or '',
        item.get('minor_id') or '',
        tag_comment=item.get('comment') or '',
    )


def _activity_tag_filters_response(tag_filters):
    tag_filters = _dedupe_tag_filter_items(tag_filters)
    labels = [_activity_tag_filter_label_for_item(item) for item in tag_filters]
    labels = [label for label in labels if label]
    return {
        'tag_filters': [
            {
                'major_id': item.get('major_id'),
                'minor_id': item.get('minor_id'),
                'comment': item.get('comment') or '',
                'label': _activity_tag_filter_label_for_item(item),
            }
            for item in tag_filters
        ],
        'tag_filter_labels': labels,
        'tag_filter_label': ' · '.join(labels),
    }


def build_activity_api_response(
    target_user,
    preset='',
    date_from='',
    date_to='',
    tag_major_id='',
    tag_minor_id='',
    tag_comment='',
    tag_filters=None,
):
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(preset, date_from, date_to)
    rows = build_user_activity_rows(target_user, start_dt, end_dt)
    if tag_filters is None:
        tag_filters = parse_activity_tag_filters('', tag_major_id, tag_minor_id, tag_comment)
    rows = filter_activity_rows_by_tag_filters(rows, tag_filters)
    total_saves = sum(r['save_count'] for r in rows)
    total_interactions = sum(r.get('interaction_total', 0) for r in rows)
    total_actions = sum(r.get('action_total', 0) for r in rows)
    tag_meta = _activity_tag_filters_response(tag_filters)
    first = tag_filters[0] if tag_filters else {}
    return {
        'success': True,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        'user_id': target_user.pk if target_user else None,
        'user_display': _user_display(target_user),
        'total_tickets': len(rows),
        'total_saves': total_saves,
        'total_interactions': total_interactions,
        'total_actions': total_actions,
        'interaction_progress_target': TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET,
        'tag_major_id': first.get('major_id'),
        'tag_minor_id': first.get('minor_id'),
        'tag_comment': first.get('comment') or '',
        **tag_meta,
        'rows': rows,
    }


def build_all_activity_api_response(
    preset='',
    date_from='',
    date_to='',
    tag_major_id='',
    tag_minor_id='',
    tag_comment='',
    tag_filters=None,
):
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(preset, date_from, date_to)
    rows = build_all_users_activity_rows(start_dt, end_dt)
    if tag_filters is None:
        tag_filters = parse_activity_tag_filters('', tag_major_id, tag_minor_id, tag_comment)
    rows = filter_activity_rows_by_tag_filters(rows, tag_filters)
    total_saves = sum(r['save_count'] for r in rows)
    total_interactions = sum(r.get('interaction_total', 0) for r in rows)
    total_actions = sum(r.get('action_total', 0) for r in rows)
    tag_meta = _activity_tag_filters_response(tag_filters)
    first = tag_filters[0] if tag_filters else {}
    return {
        'success': True,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        'user_id': ACTIVITY_USER_ALL,
        'user_display': 'All users',
        'total_tickets': len(rows),
        'total_saves': total_saves,
        'total_interactions': total_interactions,
        'total_actions': total_actions,
        'interaction_progress_target': TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET,
        'tag_major_id': first.get('major_id'),
        'tag_minor_id': first.get('minor_id'),
        'tag_comment': first.get('comment') or '',
        **tag_meta,
        'rows': rows,
    }


def _engagement_log_description_preview(text, max_len=120, log=None):
    s = re.sub(r'<[^>]+>', ' ', (text or ''))
    s = re.sub(r'\s+', ' ', s).strip()
    if log and log.interaction_type == TicketAnalysisInteractionCount.INTERACTION_ESCALATION:
        escalate_to = (getattr(log, 'escalate_to', '') or '').strip()
        if escalate_to:
            prefix = f'Scalate to: {escalate_to}'
            s = f'{prefix} — {s}' if s else prefix
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + '…'


def _sanitize_escalation_html(html):
    """Allow basic rich-text tags for escalation reasons; strip scripts/handlers."""
    s = (html or '').strip()
    if not s:
        return ''
    s = re.sub(r'(?is)<script.*?>.*?</script>', '', s)
    s = re.sub(r'(?is)<style.*?>.*?</style>', '', s)
    s = re.sub(r'(?is)\s(on\w+)\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', '', s)
    s = re.sub(r'(?is)javascript:', '', s)
    return s.strip()


def _plain_text_from_html(html):
    s = re.sub(r'<[^>]+>', ' ', (html or ''))
    return re.sub(r'\s+', ' ', s).strip()


def display_attachment_filename(stored_name):
    """Show original upload name without the storage UUID prefix."""
    base = os.path.basename((stored_name or '').replace('\\', '/'))
    if not base:
        return ''
    stripped = re.sub(r'^[0-9a-f]{32}_', '', base, flags=re.I)
    return stripped or base


def _engagement_log_to_row(log):
    """Serialize one interaction log for admin review UI."""
    logged = coerce_to_app_local(log.created_at)
    attachment_url = ''
    attachment_name = ''
    if log.attachment:
        try:
            attachment_name = display_attachment_filename(log.attachment.name)
            attachment_url = reverse(
                'ajax_ticket_analysis_engagement_log_attachment',
                args=[log.pk],
            )
        except Exception:
            attachment_name = display_attachment_filename(
                getattr(log.attachment, 'name', '') or 'file',
            )
    tid = ticket_id_from_record(log.analysis) if log.analysis_id else ''
    return {
        'log_id': log.pk,
        'record_id': log.analysis_id,
        'ticket_id': tid or '—',
        'logged_at': format_jalali_datetime(logged) if logged else '—',
        'logged_at_iso': logged.isoformat() if logged else '',
        'user_id': log.user_id,
        'user_display': _user_display(log.user),
        'interaction_type': log.interaction_type,
        'interaction_type_label': INTERACTION_TYPE_LABELS.get(
            log.interaction_type, log.interaction_type or '—',
        ),
        'escalate_to': (log.escalate_to or '').strip(),
        'description': (log.description or '').strip(),
        'description_is_html': log.interaction_type == TicketAnalysisInteractionCount.INTERACTION_ESCALATION,
        'description_preview': _engagement_log_description_preview(log.description, log=log),
        'has_attachment': bool(log.attachment),
        'attachment_name': attachment_name,
        'attachment_url': attachment_url,
    }


def build_admin_engagement_log_groups(
    limit=None,
    preset='today',
    date_from='',
    date_to='',
    ticket_id='',
    user_id='',
    interaction_type='',
):
    """Group engagement logs by ticket for admin review (newest tickets first)."""
    preset = (preset or 'today').strip()
    date_from = (date_from or '').strip()
    date_to = (date_to or '').strip()
    ticket_id = normalize_ticket_id((ticket_id or '').strip())
    interaction_type = (interaction_type or '').strip().lower()
    start_dt, end_dt, _resolved = resolve_activity_date_range(preset, date_from, date_to)
    has_extra_filter = bool(ticket_id or user_id or interaction_type)
    if limit is None:
        limit = TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_FILTER_LIMIT

    qs = (
        TicketAnalysisInteractionLog.objects.filter(
            created_at__gte=start_dt,
            created_at__lte=end_dt,
        )
        .select_related('analysis', 'user')
        .order_by('-created_at')
    )

    if user_id:
        try:
            qs = qs.filter(user_id=int(user_id))
        except (TypeError, ValueError):
            pass

    if interaction_type in TICKET_ANALYSIS_INTERACTION_TYPES:
        qs = qs.filter(interaction_type=interaction_type)

    if ticket_id:
        qs = qs.filter(
            Q(analysis__ticket_id__icontains=ticket_id)
            | Q(analysis__field_values__icontains=ticket_id),
        )

    fetch_cap = 300 if has_extra_filter else 150
    logs = list(qs[:fetch_cap])

    groups_by_key = OrderedDict()
    needle = ticket_id.lower() if ticket_id else ''
    for log in logs:
        row = _engagement_log_to_row(log)
        if needle and needle not in (row.get('ticket_id') or '').lower():
            continue
        key = (row['record_id'], row['ticket_id'])
        if key not in groups_by_key:
            groups_by_key[key] = {
                'ticket_id': row['ticket_id'],
                'record_id': row['record_id'],
                'logs': [],
            }
        groups_by_key[key]['logs'].append(row)

    groups = []
    for g in groups_by_key.values():
        if len(groups) >= limit:
            break
        logs_in_group = g['logs']
        users = []
        seen_users = set()
        for lg in logs_in_group:
            ud = lg.get('user_display') or ''
            if ud and ud not in seen_users:
                users.append(ud)
                seen_users.add(ud)
        users_summary = ', '.join(users[:3])
        if len(users) > 3:
            users_summary += f' +{len(users) - 3}'
        g['log_count'] = len(logs_in_group)
        g['last_logged_at'] = logs_in_group[0].get('logged_at') or '—'
        g['last_logged_at_iso'] = logs_in_group[0].get('logged_at_iso') or ''
        g['users_summary'] = users_summary or '—'
        groups.append(g)

    return groups


def build_admin_engagement_log_rows(
    limit=None,
    date_from='',
    date_to='',
    ticket_id='',
    user_id='',
    interaction_type='',
):
    """Flat log list (legacy) — prefer build_admin_engagement_log_groups."""
    groups = build_admin_engagement_log_groups(
        limit=limit,
        date_from=date_from,
        date_to=date_to,
        ticket_id=ticket_id,
        user_id=user_id,
        interaction_type=interaction_type,
    )
    rows = []
    for g in groups:
        rows.extend(g.get('logs') or [])
    return rows
