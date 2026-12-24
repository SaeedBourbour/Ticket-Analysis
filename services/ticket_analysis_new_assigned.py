"""Assigned ticket queue for Actions & Logs step."""
from __future__ import annotations

from typing import Any

from django.contrib.auth.models import AbstractBaseUser

from .permissions import is_ticket_analysis_new_admin
from .ticket_analysis_new_workbench import _row_matches_search, fetch_user_workbench_tickets


def fetch_assigned_tickets_for_user(
    user: AbstractBaseUser,
    *,
    search: str = '',
    tag_filters: list | None = None,
    status_buckets: list[str] | None = None,
    assignee_id: int | None = None,
    pending: bool = False,
) -> dict[str, Any]:
    from .ticket_analysis_activity import filter_activity_rows_by_tag_filters

    from django.db.models.functions import Trim, Upper
    from .models import TagTicket, TicketAnalysis, TicketAnalysisNewPickup
    from .ticket_analysis_new_actions import build_ism_action_history_for_record
    from .ticket_analysis_new_unassign import fetch_pending_unassign_queue
    from .timezone_utils import app_now, coerce_to_app_local, day_start
    from datetime import timedelta

    admin_view = is_ticket_analysis_new_admin(user)
    scope = assignee_id if admin_view else user.pk
    inbox = fetch_user_workbench_tickets(
        user, admin_view=admin_view, assignee_id=scope,
    )
    assignments = TicketAnalysisNewPickup.objects.all()
    if scope is not None:
        assignments = assignments.filter(assigned_user_id=scope)
    assignments = assignments.annotate(normalized_id=Upper(Trim('ticket_id')))
    ticket_ids = assignments.values('normalized_id').distinct()
    today = coerce_to_app_local(app_now()).date()
    today_ids = set(assignments.filter(
        picked_at__gte=day_start(today), picked_at__lt=day_start(today + timedelta(days=1)),
    ).values_list(
        'normalized_id', flat=True,
    ).distinct())
    inbox_ids = {row['ticket_id'].upper() for row in inbox['rows']}
    active_today_ids = set(assignments.filter(
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        picked_at__gte=day_start(today), picked_at__lt=day_start(today + timedelta(days=1)),
    ).values_list('normalized_id', flat=True).distinct())
    tags = TagTicket.objects.annotate(normalized_id=Upper(Trim('ticket_id')))
    analysis = TicketAnalysis.objects.annotate(normalized_id=Upper(Trim('ticket_id')))
    cards = {
        'assigned_today': len(today_ids),
        'active_today': len(active_today_ids & inbox_ids),
        'tagged': tags.filter(normalized_id__in=ticket_ids).values('normalized_id').distinct().count(),
        'ism_action': len({
            record.normalized_id
            for record in analysis.filter(normalized_id__in=ticket_ids)
            .only('ticket_id', 'field_values').iterator()
            if build_ism_action_history_for_record(record)
        }),
        'current_inbox': len(inbox_ids),
    }
    pending_rows = fetch_pending_unassign_queue(assignee_id=scope)
    if pending:
        payload = fetch_pending_unassign_queue(search=search, assignee_id=scope) if search else pending_rows.copy()
        payload.update(admin_view=admin_view, cards=cards, pending_count=pending_rows['total'])
        return payload
    payload = inbox
    if search:
        payload['rows'] = [row for row in inbox['rows'] if _row_matches_search(row, search.lower())]
        payload['total'] = len(payload['rows'])
        payload['search'] = search
    if tag_filters:
        rows = filter_activity_rows_by_tag_filters(payload.get('rows') or [], tag_filters)
        payload['rows'] = rows
        payload['total'] = len(rows)
    payload.update(cards=cards, pending_count=pending_rows['total'])
    payload['tag_filters'] = tag_filters or []
    payload['status_buckets'] = payload.get('status_buckets') or []
    return payload
