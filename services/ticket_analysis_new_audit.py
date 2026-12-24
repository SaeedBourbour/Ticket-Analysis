"""ISM_Admin work audit — pickups, tags, logs, and ISM actions per user."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from django.core.paginator import Paginator
from django.db.models import Q

from .models import (
    TagTicket,
    TicketAnalysis,
    TicketAnalysisInteractionLog,
    TicketAnalysisNewPickup,
)
from .ticket_analysis_activity import INTERACTION_TYPE_LABELS, resolve_activity_date_range
from .ticket_analysis_constants import parse_action_entries
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_pickup import get_ism_work_group_users
from .ticket_analysis_new_sdm import user_display_name
from .timezone_utils import coerce_to_app_local, format_jalali_datetime
from .ticket_analysis_new_metrics import _parse_any_datetime


def _user_label(user) -> str:
    if not user:
        return '—'
    try:
        return user_display_name(user) or user.get_username() or '—'
    except Exception:
        return getattr(user, 'username', None) or '—'


def build_admin_work_audit(
    *,
    user_id: str = '',
    preset: str = 'today',
    date_from: str = '',
    date_to: str = '',
    search: str = '',
    page=1,
) -> dict[str, Any]:
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(preset, date_from, date_to)
    needle = (search or '').strip()

    pickup_qs = TicketAnalysisNewPickup.objects.select_related('assigned_user', 'assigned_by').filter(
        status=TicketAnalysisNewPickup.STATUS_WORKFLOW,
    )
    if start_dt:
        pickup_qs = pickup_qs.filter(released_at__gte=start_dt)
    if end_dt:
        pickup_qs = pickup_qs.filter(released_at__lte=end_dt)

    uid = None
    if str(user_id or '').strip():
        try:
            uid = int(user_id)
            pickup_qs = pickup_qs.filter(assigned_user_id=uid)
        except (TypeError, ValueError):
            uid = None

    if needle:
        pickup_qs = pickup_qs.filter(
            Q(ticket_id__icontains=needle) | Q(title_snapshot__icontains=needle)
        )

    result_page = Paginator(pickup_qs.order_by('-released_at', '-id'), 50).get_page(page)
    pickups = list(result_page.object_list)
    ticket_ids = sorted({normalize_ticket_id(p.ticket_id) for p in pickups if normalize_ticket_id(p.ticket_id)})

    tags_by_ticket: dict[str, list[dict]] = defaultdict(list)
    if ticket_ids:
        tag_qs = TagTicket.objects.filter(ticket_id__in=ticket_ids).select_related('created_by')
        for tag in tag_qs.order_by('-created_at', '-tag_id'):
            tid = normalize_ticket_id(tag.ticket_id)
            if not tid:
                continue
            tags_by_ticket[tid].append({
                'event_at': tag.created_at,
                'tag_id': tag.tag_id,
                'tag_identify': tag.tag_identify or '',
                'major_tag': tag.major_tag or '',
                'minor_tag': tag.minor_tag or '',
                'comment': tag.comment or '',
                'created_by': _user_label(tag.created_by),
                'created_at_display': format_jalali_datetime(tag.created_at) if tag.created_at else '—',
            })

    records = list(TicketAnalysis.objects.filter(ticket_id__in=ticket_ids)) if ticket_ids else []
    record_ids = [r.pk for r in records]

    logs_by_ticket: dict[str, list[dict]] = defaultdict(list)
    if record_ids:
        log_qs = TicketAnalysisInteractionLog.objects.filter(analysis_id__in=record_ids).select_related(
            'user', 'analysis',
        )
        for log in log_qs.order_by('-created_at'):
            tid = normalize_ticket_id(getattr(log.analysis, 'ticket_id', '') or '')
            if not tid:
                continue
            logs_by_ticket[tid].append({
                'event_at': log.created_at,
                'kind': 'interaction',
                'label': INTERACTION_TYPE_LABELS.get(log.interaction_type, log.interaction_type),
                'description': (log.description or '').strip() or '—',
                'actor': _user_label(log.user),
                'at_display': format_jalali_datetime(log.created_at) if log.created_at else '—',
            })

    actions_by_ticket: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        tid = normalize_ticket_id(record.ticket_id)
        if not tid:
            continue
        for entry in parse_action_entries(record.field_values or {}):
            actions_by_ticket[tid].append({
                'event_at': _parse_any_datetime(entry.get('saved_at') or entry.get('ism_action_time')),
                'kind': 'ism_action',
                'label': entry.get('ism_action') or entry.get('action') or '—',
                'description': entry.get('ism_action_description') or entry.get('description') or '—',
                'actor': entry.get('ism_actioner') or entry.get('saved_by') or '—',
                'at_display': entry.get('ism_action_time') or entry.get('saved_at') or '—',
            })

    user_summary_map: dict[int, dict[str, Any]] = {}
    for pickup in pickups:
        user = pickup.assigned_user
        if not user:
            continue
        bucket = user_summary_map.setdefault(user.pk, {
            'user_id': user.pk,
            'name': _user_label(user),
            'username': user.get_username(),
            'assigned_count': 0,
            'active_count': 0,
            'released_count': 0,
            'tag_count': 0,
            'ticket_ids': set(),
        })
        bucket['assigned_count'] += 1
        tid = normalize_ticket_id(pickup.ticket_id)
        if tid:
            bucket['ticket_ids'].add(tid)
        if pickup.status == TicketAnalysisNewPickup.STATUS_ACTIVE:
            bucket['active_count'] += 1
        else:
            bucket['released_count'] += 1

    for user_id_key, bucket in user_summary_map.items():
        bucket['distinct_tickets'] = len(bucket['ticket_ids'])
        bucket.pop('ticket_ids', None)

    user_summary = sorted(
        user_summary_map.values(),
        key=lambda r: (-r['assigned_count'], (r['name'] or '').casefold()),
    )

    ticket_rows = []
    for pickup in pickups:
        tid = normalize_ticket_id(pickup.ticket_id)
        if not tid:
            continue
        start = coerce_to_app_local(pickup.picked_at)
        end = coerce_to_app_local(pickup.released_at)

        def in_assignment(events):
            return [
                {key: value for key, value in event.items() if key != 'event_at'}
                for event in events
                if start and end and event['event_at']
                and start <= coerce_to_app_local(event['event_at']) <= end
            ]

        tags = in_assignment(tags_by_ticket.get(tid, []))
        logs = in_assignment(logs_by_ticket.get(tid, []))
        actions = in_assignment(actions_by_ticket.get(tid, []))
        if pickup.assigned_user_id in user_summary_map:
            user_summary_map[pickup.assigned_user_id]['tag_count'] += len(tags)
        ticket_rows.append({
            'ticket_id': tid,
            'title': pickup.title_snapshot or '—',
            'assigned_user_id': pickup.assigned_user_id,
            'assigned_to': _user_label(pickup.assigned_user),
            'assigned_by': _user_label(pickup.assigned_by),
            'status': pickup.status,
            'status_label': 'Active' if pickup.status == TicketAnalysisNewPickup.STATUS_ACTIVE else 'Released',
            'picked_at_display': format_jalali_datetime(pickup.picked_at) if pickup.picked_at else '—',
            'released_at_display': format_jalali_datetime(pickup.released_at) if pickup.released_at else '—',
            'tag_count': len(tags),
            'log_count': len(logs),
            'action_count': len(actions),
            'tags': tags,
            'logs': logs,
            'actions': actions,
        })

    return {
        'success': True,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        'user_id': uid or '',
        'search': needle,
        'users': get_ism_work_group_users(),
        'summary': {
            'assigned_pickups': result_page.paginator.count,
            'distinct_tickets': len(ticket_ids),
            'active_pickups': sum(1 for p in pickups if p.status == TicketAnalysisNewPickup.STATUS_ACTIVE),
            'released_pickups': result_page.paginator.count,
            'tags': sum(row['tag_count'] for row in ticket_rows),
            'logs': sum(row['log_count'] for row in ticket_rows),
            'actions': sum(row['action_count'] for row in ticket_rows),
        },
        'user_summary': user_summary,
        'tickets': ticket_rows,
        'total': result_page.paginator.count,
        'page': result_page.number,
        'pages': result_page.paginator.num_pages,
    }
