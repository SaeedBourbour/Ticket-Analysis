"""Pickup assignment — Ticket Analysis work group users and ticket ownership."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import TicketAnalysisNewPickup, WorkGroup, WorkGroupUser
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_sdm import user_display_name

User = get_user_model()

TICKET_ANALYSIS_WORK_GROUP_NAMES = ('Ticket Analysis_User', 'Ticket Analysis')
ISM_ADMIN_WORK_GROUP_NAMES = ('ISM_Admin',)


def resolve_ticket_analysis_work_group():
    for name in TICKET_ANALYSIS_WORK_GROUP_NAMES:
        group = WorkGroup.objects.filter(is_active=True, group_name__iexact=name).first()
        if group:
            return group
    return None


def get_ism_work_group_users() -> list[dict]:
    group = resolve_ticket_analysis_work_group()
    if not group:
        return []
    user_ids = (
        WorkGroupUser.objects.filter(work_group=group, user__is_active=True)
        .values_list('user_id', flat=True)
        .distinct()
    )
    users = User.objects.filter(id__in=user_ids, is_active=True).order_by('first_name', 'last_name', 'username')
    return [
        {
            'id': u.id,
            'username': u.username,
            'name': user_display_name(u),
        }
        for u in users
    ]


def resolve_ism_admin_work_group():
    for name in ISM_ADMIN_WORK_GROUP_NAMES:
        group = WorkGroup.objects.filter(is_active=True, group_name__iexact=name).first()
        if group:
            return group
    return WorkGroup.objects.filter(is_active=True, group_name__icontains='ISM_Admin').first()


def user_in_ism_admin_work_group(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    memberships = WorkGroupUser.objects.filter(user=user, user__is_active=True, work_group__is_active=True)
    if memberships.filter(work_group__group_name__iexact='Ticket Analysis_Admin').exists():
        return True
    group = resolve_ism_admin_work_group()
    return group is not None and memberships.filter(work_group=group).exists()


def user_in_ticket_analysis_work_group(user) -> bool:
    group = resolve_ticket_analysis_work_group()
    if not group or not user or not getattr(user, 'is_authenticated', False):
        return False
    return WorkGroupUser.objects.filter(work_group=group, user=user, user__is_active=True).exists()


def active_pickup_ticket_ids() -> set[str]:
    from django.core.cache import cache

    cache_key = 'ta_new:active_pickup_ids'
    cached = cache.get(cache_key)
    if cached is not None:
        return set(cached)

    ids = sorted(
        normalize_ticket_id(tid)
        for tid in TicketAnalysisNewPickup.objects.filter(status=TicketAnalysisNewPickup.STATUS_ACTIVE)
        .values_list('ticket_id', flat=True)
        if normalize_ticket_id(tid)
    )
    cache.set(cache_key, ids, 20)
    return set(ids)


def invalidate_active_pickup_cache() -> None:
    from django.core.cache import cache

    cache.delete('ta_new:active_pickup_ids')


def get_user_workbench_pickups(user) -> dict[str, TicketAnalysisNewPickup]:
    """Active pickup records for this user (Actions & Logs workbench)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    rows = (
        TicketAnalysisNewPickup.objects.filter(
            assigned_user=user,
            status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        )
        .select_related('assigned_by', 'assigned_user')
        .order_by('-picked_at', '-id')
    )
    return {
        normalize_ticket_id(p.ticket_id): p
        for p in rows
        if normalize_ticket_id(p.ticket_id)
    }


def get_all_active_workbench_pickups() -> dict[str, TicketAnalysisNewPickup]:
    """All active pickups (ISM_Admin Actions & Logs view)."""
    rows = (
        TicketAnalysisNewPickup.objects.filter(
            status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        )
        .select_related('assigned_by', 'assigned_user')
        .order_by('-picked_at', '-id')
    )
    out: dict[str, TicketAnalysisNewPickup] = {}
    for pickup in rows:
        tid = normalize_ticket_id(pickup.ticket_id)
        if tid and tid not in out:
            out[tid] = pickup
    return out


def get_user_workbench_ticket_ids(user) -> set[str]:
    return set(get_user_workbench_pickups(user).keys())


def get_user_portfolio_ticket_ids(user) -> list[str]:
    """All tickets ever assigned to this user (active + released), newest first."""
    if not user or not getattr(user, 'is_authenticated', False):
        return []
    rows = (
        TicketAnalysisNewPickup.objects.filter(assigned_user=user)
        .order_by('-picked_at', '-id')
        .values_list('ticket_id', flat=True)
    )
    seen: set[str] = set()
    ordered: list[str] = []
    for tid in rows:
        norm = normalize_ticket_id(tid)
        if norm and norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return ordered


def get_user_portfolio_pickups(user) -> dict[str, TicketAnalysisNewPickup]:
    """Latest pickup record per ticket for this user."""
    if not user or not getattr(user, 'is_authenticated', False):
        return {}
    out: dict[str, TicketAnalysisNewPickup] = {}
    rows = (
        TicketAnalysisNewPickup.objects.filter(assigned_user=user)
        .select_related('assigned_by')
        .order_by('-picked_at', '-id')
    )
    for pickup in rows:
        tid = normalize_ticket_id(pickup.ticket_id)
        if tid and tid not in out:
            out[tid] = pickup
    return out


def get_user_pickups_for_ticket(user, ticket_id: str) -> list[TicketAnalysisNewPickup]:
    tid = normalize_ticket_id(ticket_id)
    if not tid or not user or not getattr(user, 'is_authenticated', False):
        return []
    return list(
        TicketAnalysisNewPickup.objects.filter(assigned_user=user, ticket_id=tid)
        .order_by('picked_at', 'id')
    )


def get_user_active_pickups(user) -> list[dict]:
    if not user or not getattr(user, 'is_authenticated', False):
        return []
    rows = (
        TicketAnalysisNewPickup.objects.filter(
            assigned_user=user,
            status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        )
        .select_related('assigned_by')
        .order_by('-picked_at')
    )
    return [
        {
            'ticket_id': p.ticket_id,
            'title': p.title_snapshot or '',
            'picked_at': p.picked_at.isoformat() if p.picked_at else '',
            'assigned_by': user_display_name(p.assigned_by) if p.assigned_by else '',
        }
        for p in rows
    ]


def get_active_pickup_for_user(ticket_id: str, user):
    tid = normalize_ticket_id(ticket_id)
    if not tid or not user or not getattr(user, 'is_authenticated', False):
        return None
    return TicketAnalysisNewPickup.objects.filter(
        ticket_id=tid,
        assigned_user=user,
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
    ).first()


@transaction.atomic
def assign_ticket_pickups_bulk(
    *,
    ticket_ids: list[str],
    assignee_user_id: int,
    assigned_by,
    titles: dict[str, str] | None = None,
) -> tuple[list[TicketAnalysisNewPickup], list[str]]:
    titles = titles or {}
    saved: list[TicketAnalysisNewPickup] = []
    errors: list[str] = []
    seen: set[str] = set()
    for ticket_id in ticket_ids:
        tid = normalize_ticket_id(ticket_id)
        if not tid or tid in seen:
            continue
        seen.add(tid)
        try:
            saved.append(_assign_ticket_pickup_record(
                ticket_id=tid,
                assignee_user_id=assignee_user_id,
                assigned_by=assigned_by,
                title=titles.get(tid, titles.get(ticket_id, '')),
            ))
        except ValueError as exc:
            errors.append(f'{tid}: {exc}')
    return saved, errors


def lock_pickup_transition(ticket_id: str) -> None:
    """Serialize changes for a ticket within the caller's transaction."""
    from django.db import connection

    if connection.vendor == 'microsoft':
        with connection.cursor() as cursor:
            cursor.execute(
                """DECLARE @result int;
                   EXEC @result = sys.sp_getapplock @Resource=%s,
                       @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=5000;
                   SELECT @result;""",
                ['tan:assign:' + ticket_id.casefold()],
            )
            if cursor.fetchone()[0] < 0:
                raise ValueError('Ticket is busy. Please try again.')

@transaction.atomic
def _assign_ticket_pickup_record(
    *,
    ticket_id: str,
    assignee_user_id: int,
    assigned_by,
    title: str = '',
) -> TicketAnalysisNewPickup:
    tid = normalize_ticket_id(ticket_id).upper()
    if not tid:
        raise ValueError('Invalid ticket id.')

    try:
        assignee = User.objects.get(id=int(assignee_user_id), is_active=True)
    except (User.DoesNotExist, TypeError, ValueError) as exc:
        raise ValueError('Selected user not found.') from exc

    if not user_in_ticket_analysis_work_group(assignee):
        raise ValueError('Assignee must belong to the Ticket Analysis work group.')

    from .ticket_analysis_new_all_tickets_live import read_published_running_tickets

    lock_pickup_transition(tid)
    if TicketAnalysisNewPickup.objects.filter(
        ticket_id__iexact=tid,
        status__in=[TicketAnalysisNewPickup.STATUS_ACTIVE, TicketAnalysisNewPickup.STATUS_WORKFLOW],
    ).exists():
        raise ValueError('Ticket is no longer available for assignment.')
    published = read_published_running_tickets([tid]).get(tid.casefold())
    if published is None:
        raise ValueError('Ticket is no longer eligible for All Tickets.')
    title = published.get('title') or title

    pickup = TicketAnalysisNewPickup.objects.create(
        ticket_id=tid,
        assigned_user=assignee,
        assigned_by=assigned_by if getattr(assigned_by, 'is_authenticated', False) else None,
        title_snapshot=(title or '')[:500],
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
    )
    from .ticket_analysis_new_sync import mark_ticket_not_queue_eligible
    mark_ticket_not_queue_eligible(tid)
    invalidate_active_pickup_cache()
    return pickup


@transaction.atomic
def assign_ticket_pickup(*, ticket_id: str, assignee_user_id: int, assigned_by, title: str = '') -> TicketAnalysisNewPickup:
    pickup = _assign_ticket_pickup_record(
        ticket_id=ticket_id,
        assignee_user_id=assignee_user_id,
        assigned_by=assigned_by,
        title=title,
    )
    return pickup


def release_pickup_to_all_tickets_queue(
    *,
    pickup: TicketAnalysisNewPickup,
    refresh_from_sdm: bool = False,
) -> TicketAnalysisNewPickup:
    """Release an active pickup and mark the local snapshot eligible for All Tickets."""
    from .models import TicketAnalysisNewSdmSnapshot

    if pickup.status != TicketAnalysisNewPickup.STATUS_ACTIVE:
        raise ValueError('Pickup is no longer active.')

    tid = normalize_ticket_id(pickup.ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')

    now = timezone.now()
    pickup.status = TicketAnalysisNewPickup.STATUS_RELEASED
    pickup.released_at = now
    pickup.save(update_fields=['status', 'released_at'])

    if refresh_from_sdm:
        from .ticket_analysis_new_sync import upsert_snapshot_rows
        from .ticket_analysis_new_sdm import fetch_tickets_by_ids

        payload = fetch_tickets_by_ids([tid], search='')
        rows = payload.get('rows') or []
        if rows:
            upsert_snapshot_rows(rows, queue_eligible=True)
        else:
            TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id=tid).update(queue_eligible=True)
    else:
        updated = TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id=tid).update(queue_eligible=True)
        if not updated:
            TicketAnalysisNewSdmSnapshot.objects.update_or_create(
                ticket_id=tid,
                defaults={
                    'title': (pickup.title_snapshot or '')[:500],
                    'status_bucket': 'Running',
                    'queue_eligible': True,
                },
            )

    invalidate_active_pickup_cache()
    return pickup


@transaction.atomic
def release_pickup_to_workflow(*, pickup: TicketAnalysisNewPickup) -> TicketAnalysisNewPickup:
    """
    Soft-release an active pickup out of Actions & Logs without returning it to All Tickets.
    Ticket remains searchable on Workflow Tickets (SDM catalog).
    """
    from .models import TicketAnalysisNewUnassignRequest

    if pickup.status != TicketAnalysisNewPickup.STATUS_ACTIVE:
        raise ValueError('Pickup is no longer active.')

    tid = normalize_ticket_id(pickup.ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')

    now = timezone.now()
    pickup.status = TicketAnalysisNewPickup.STATUS_WORKFLOW
    pickup.released_at = now
    pickup.save(update_fields=['status', 'released_at'])

    # Keep queue_eligible=False so the ticket does NOT reappear in All Tickets.
    TicketAnalysisNewUnassignRequest.objects.filter(
        pickup=pickup,
        status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
    ).update(
        status=TicketAnalysisNewUnassignRequest.STATUS_REJECTED,
        reviewed_at=now,
        note='Auto-closed: ticket moved to Workflow by Done action.',
    )

    invalidate_active_pickup_cache()
    return pickup


@transaction.atomic
def complete_ticket_to_workflow(*, ticket_id: str, user, as_admin: bool = False) -> TicketAnalysisNewPickup:
    """Release ticket from Actions inbox → Workflow (owner, or any active pickup if admin)."""
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')

    lock_pickup_transition(tid)

    qs = TicketAnalysisNewPickup.objects.filter(
        ticket_id__iexact=tid,
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
    )
    if not as_admin:
        qs = qs.filter(assigned_user=user)
    pickup = qs.select_related('assigned_user').order_by('-picked_at', '-id').first()
    if not pickup:
        raise ValueError('This ticket is not actively assigned in Actions & Logs.')

    from .models import TicketAnalysisNewUnassignRequest

    if TicketAnalysisNewUnassignRequest.objects.filter(
        pickup=pickup, status=TicketAnalysisNewUnassignRequest.STATUS_PENDING,
    ).exists():
        raise ValueError('Review the pending unassign request before moving this ticket.')
    return release_pickup_to_workflow(pickup=pickup)


@transaction.atomic
def unassign_ticket_pickup(*, ticket_id: str, user) -> TicketAnalysisNewPickup:
    """Release active pickup for the current user and return ticket to the queue snapshot."""
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        raise ValueError('Invalid ticket id.')
    pickup = TicketAnalysisNewPickup.objects.filter(
        ticket_id__iexact=tid,
        assigned_user=user,
        status=TicketAnalysisNewPickup.STATUS_ACTIVE,
    ).first()
    if not pickup:
        raise ValueError('This ticket is not actively assigned to you.')

    return release_pickup_to_all_tickets_queue(pickup=pickup, refresh_from_sdm=False)
