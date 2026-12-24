"""Unassign approval queue for Ticket Analysis New (ISM_Admin)."""
from __future__ import annotations

import logging
from typing import Any

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.utils import ProgrammingError
from django.utils import timezone

logger = logging.getLogger(__name__)

from .models import TicketAnalysisNewPickup, TicketAnalysisNewSdmSnapshot, TicketAnalysisNewUnassignRequest  # noqa: F401
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_pickup import release_pickup_to_all_tickets_queue
from .ticket_analysis_new_source import get_ta_new_source_info
from .ticket_analysis_new_sdm import user_display_name
from .timezone_utils import format_jalali_datetime


def pending_unassign_ticket_ids_global() -> set[str]:
    try:
        return set(
            normalize_ticket_id(tid)
            for tid in TicketAnalysisNewUnassignRequest.objects.filter(
                status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
            ).values_list('ticket_id', flat=True)
            if normalize_ticket_id(tid)
        )
    except ProgrammingError:
        logger.warning('Unassign request table unavailable — run migrations.')
        return set()


def pending_unassign_ticket_ids_for_user(user) -> set[str]:
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    try:
        return set(
            normalize_ticket_id(tid)
            for tid in TicketAnalysisNewUnassignRequest.objects.filter(
                requested_by=user,
                status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
            ).values_list('ticket_id', flat=True)
            if normalize_ticket_id(tid)
        )
    except ProgrammingError:
        logger.warning('Unassign request table unavailable — run migrations.')
        return set()


@transaction.atomic
def request_unassign_pickup(*, ticket_id: str, user) -> TicketAnalysisNewUnassignRequest:
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')

    from .ticket_analysis_new_pickup import lock_pickup_transition

    lock_pickup_transition(tid)
    pickup = TicketAnalysisNewPickup.objects.filter(
        ticket_id__iexact=tid,
        assigned_user=user,
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
    ).first()
    if not pickup:
        raise ValueError('This ticket is not actively assigned to you.')

    existing = TicketAnalysisNewUnassignRequest.objects.filter(
        pickup=pickup,
        status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
    ).first()
    if existing:
        return existing

    return TicketAnalysisNewUnassignRequest.objects.create(
        ticket_id=tid,
        pickup=pickup,
        requested_by=user,
        status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
    )


def fetch_pending_unassign_queue(*, search: str = '', assignee_id: int | None = None) -> dict[str, Any]:
    qs = (
        TicketAnalysisNewUnassignRequest.objects.filter(
            status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
        )
        .select_related('requested_by', 'pickup__assigned_user')
        .order_by('requested_at', 'ticket_id')
    )
    if assignee_id is not None:
        qs = qs.filter(pickup__assigned_user_id=assignee_id)
    try:
        requests = list(qs)
    except ProgrammingError:
        logger.warning('Unassign request table unavailable — run migrations.')
        source_info = get_ta_new_source_info()
        return {
            'rows': [],
            'total': 0,
            'search': (search or '').strip(),
            **source_info,
            'errors': ['Admin queue table is not ready. Apply database migrations.'],
        }

    ticket_ids = sorted({normalize_ticket_id(r.ticket_id) for r in requests if normalize_ticket_id(r.ticket_id)})
    snap_map = {
        s.ticket_id: s
        for s in TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id__in=ticket_ids)
    }

    needle = (search or '').strip().lower()
    rows: list[dict[str, Any]] = []
    for req in requests:
        snap = snap_map.get(req.ticket_id)
        title = (snap.title if snap else '') or req.pickup.title_snapshot or ''
        manager = (snap.manager if snap else '') or '—'
        creator = (snap.creator if snap else '') or '—'
        project_name = (snap.project_name if snap else '') or '—'
        if needle and needle not in req.ticket_id.lower() and needle not in title.lower():
            continue
        rows.append({
            'request_id': req.id,
            'assigned_to': user_display_name(req.pickup.assigned_user),
            'ticket_id': req.ticket_id,
            'title': title or '—',
            'manager': manager or '—',
            'creator': creator or '—',
            'project_name': project_name or '—',
            'requested_by': user_display_name(req.requested_by),
            'requested_by_id': req.requested_by_id,
            'requested_at': req.requested_at.isoformat() if req.requested_at else '',
            'requested_at_display': format_jalali_datetime(req.requested_at) if req.requested_at else '—',
            'picked_at_display': format_jalali_datetime(req.pickup.picked_at) if req.pickup.picked_at else '—',
        })

    source_info = get_ta_new_source_info()
    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        **source_info,
        'errors': [],
    }


@transaction.atomic
def admin_unassign_pickup(*, ticket_id: str, admin_user) -> TicketAnalysisNewPickup:
    """ISM_Admin: immediately release any active pickup for the ticket."""
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')

    from .ticket_analysis_new_pickup import lock_pickup_transition

    lock_pickup_transition(tid)
    pickup = (
        TicketAnalysisNewPickup.objects.filter(
            ticket_id__iexact=tid,
            status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        )
        .select_related('assigned_user')
        .first()
    )
    if not pickup:
        raise ValueError('No active assignment for this ticket.')

    now = timezone.now()
    TicketAnalysisNewUnassignRequest.objects.filter(
        pickup=pickup,
        status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
    ).update(
        status=TicketAnalysisNewUnassignRequest.STATUS_APPROVED,
        reviewed_by=admin_user,
        reviewed_at=now,
    )

    return release_pickup_to_all_tickets_queue(pickup=pickup, refresh_from_sdm=False)


@transaction.atomic
def approve_unassign_request(*, request_id: int, admin_user) -> TicketAnalysisNewUnassignRequest:
    from .ticket_analysis_new_pickup import lock_pickup_transition

    ticket_id = TicketAnalysisNewUnassignRequest.objects.filter(pk=request_id).values_list(
        'ticket_id', flat=True,
    ).first()
    if not ticket_id:
        raise ValueError('Request not found.')
    lock_pickup_transition(normalize_ticket_id(ticket_id))
    req = (
        TicketAnalysisNewUnassignRequest.objects.select_related('pickup', 'requested_by')
        .filter(pk=int(request_id))
        .first()
    )
    if not req:
        raise ValueError('Request not found.')
    if req.status != TicketAnalysisNewUnassignRequest.STATUS_PENDING:
        raise ValueError('This request is no longer pending.')

    pickup = req.pickup
    if not pickup or pickup.status != TicketAnalysisNewPickup.STATUS_ACTIVE:
        raise ValueError('The linked pickup is no longer active.')
    if normalize_ticket_id(pickup.ticket_id) != normalize_ticket_id(req.ticket_id):
        raise ValueError('Pickup ticket mismatch.')

    release_pickup_to_all_tickets_queue(pickup=pickup, refresh_from_sdm=False)

    now = timezone.now()
    req.status = TicketAnalysisNewUnassignRequest.STATUS_APPROVED
    req.reviewed_by = admin_user
    req.reviewed_at = now
    req.save(update_fields=['status', 'reviewed_by', 'reviewed_at'])
    return req


@transaction.atomic
def reject_unassign_request(*, request_id: int, admin_user, note: str = '') -> TicketAnalysisNewUnassignRequest:
    from .ticket_analysis_new_pickup import lock_pickup_transition

    ticket_id = TicketAnalysisNewUnassignRequest.objects.filter(pk=request_id).values_list(
        'ticket_id', flat=True,
    ).first()
    if not ticket_id:
        raise ValueError('Request not found.')
    lock_pickup_transition(normalize_ticket_id(ticket_id))
    req = TicketAnalysisNewUnassignRequest.objects.filter(pk=int(request_id)).first()
    if not req:
        raise ValueError('Request not found.')
    if req.status != TicketAnalysisNewUnassignRequest.STATUS_PENDING:
        raise ValueError('This request is no longer pending.')

    now = timezone.now()
    req.status = TicketAnalysisNewUnassignRequest.STATUS_REJECTED
    req.reviewed_by = admin_user
    req.reviewed_at = now
    req.note = (note or '')[:500]
    req.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'note'])
    return req
