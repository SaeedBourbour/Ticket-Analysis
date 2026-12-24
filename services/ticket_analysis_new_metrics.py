"""ITSM timing metrics for Ticket Analysis New workbench and workflow portfolio."""

from __future__ import annotations



import logging

from datetime import datetime

from typing import Any



from django.contrib.auth.models import AbstractBaseUser

from django.utils import timezone



from .models import TicketAnalysisInteractionLog, TicketAnalysisNewPickup, TicketAnalysisNewSdmSnapshot

from .ticket_analysis_constants import parse_action_entries

from .ticket_analysis_lookup import find_ticket_analysis_record, normalize_ticket_id

from .ticket_analysis_new_pickup import (

    get_user_pickups_for_ticket,

    get_user_workbench_pickups,

)

from .ticket_analysis_new_sdm import user_display_name

from .ticket_analysis_new_source import discover_workspace_rpt_tables, get_ta_new_source_info, get_workspace_table_columns

from .ticket_analysis_new_workflow import (

    CREATED_AT_CANDIDATES,

    _fetch_ticket_meta_map,

    _fetch_workflow_rows,

    _format_duration,

    _normalize_dt,

    _parse_sdm_datetime,

    _resolve_closed_at,

    _resolve_first_col,

)

from .ticket_analysis_sdm_import import _cell, _resolve_column_name

from .timezone_utils import format_jalali_datetime



logger = logging.getLogger(__name__)



EXTRA_CREATED_CANDIDATES = (

    'Open Date',

    'Request Date',

    'Request Submit Time',

    'Application Date',

    'Initiated',

    'Initiated Time',

)





def format_smart_age(seconds: int | None) -> str:

    """Human age: hours/minutes under 24h, days up to 31d, then months."""

    if seconds is None:

        return '—'

    seconds = max(0, int(seconds or 0))

    if seconds < 86400:

        return _format_duration(seconds)

    days = seconds // 86400

    if days < 32:

        return f'{days} day{"s" if days != 1 else ""}'

    months = days // 30

    rem_days = days % 30

    if rem_days:

        return f'{months} month{"s" if months != 1 else ""} {rem_days} day{"s" if rem_days != 1 else ""}'

    return f'{months} month{"s" if months != 1 else ""}'





def _parse_any_datetime(raw: Any) -> datetime | None:

    if isinstance(raw, datetime):

        return _normalize_dt(raw)

    text = str(raw or '').strip()

    if not text:

        return None

    parsed = _parse_sdm_datetime(text)

    if parsed:

        return parsed

    from django.utils.dateparse import parse_date, parse_datetime



    dt = parse_datetime(text.replace('Z', '+00:00'))

    if dt:

        return _normalize_dt(dt)

    d = parse_date(text[:10])

    if d:

        return _normalize_dt(datetime.combine(d, datetime.min.time()))

    return None





def _user_matches_label(label: str, user: AbstractBaseUser) -> bool:

    needle = (label or '').strip().lower()

    if not needle:

        return False

    full = (user.get_full_name() or '').strip().lower()

    username = (user.get_username() or '').strip().lower()

    if needle in {full, username}:

        return True

    if full and (needle in full or full in needle):

        return True

    return False





def _created_col(cols: set[str]) -> str | None:

    col = _resolve_first_col(cols, CREATED_AT_CANDIDATES)

    if col:

        return col

    return _resolve_first_col(cols, EXTRA_CREATED_CANDIDATES)





def _fetch_created_from_basic_table(db_alias: str, ticket_id: str, table_name: str) -> datetime | None:
    del db_alias, table_name
    from .models import TicketAnalysisNewImportedTicket
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    batch = get_or_create_ta_new_config().active_batch_id
    if not batch:
        return None
    return TicketAnalysisNewImportedTicket.objects.filter(
        batch_id=batch,
        ticket_id=normalize_ticket_id(ticket_id),
    ).values_list('created_at_source', flat=True).first()





def _resolve_ticket_created_at(

    db_alias: str,

    ticket_id: str,

    meta: dict[str, Any],

    steps_raw: list[dict[str, Any]],

    snap: TicketAnalysisNewSdmSnapshot | None,

) -> datetime | None:

    created_at = _normalize_dt(meta.get('created_at'))

    if created_at:

        return created_at



    if snap and snap.source_table:

        created_at = _fetch_created_from_basic_table(db_alias, ticket_id, snap.source_table)

        if created_at:

            return created_at



    if steps_raw:

        step_times = [_normalize_dt(s.get('operation_time')) for s in steps_raw]

        step_times = [t for t in step_times if t]

        if step_times:

            return min(step_times)



    if snap and snap.last_modified:

        parsed = _parse_any_datetime(snap.last_modified)

        if parsed:

            return parsed



    return None





def _collect_user_action_times(record, user: AbstractBaseUser, *, all_users: bool = False) -> list[datetime]:

    times: list[datetime] = []

    if not record:

        return times



    for entry in parse_action_entries(record.field_values or {}):

        actor = (entry.get('ism_actioner') or entry.get('saved_by') or '').strip()

        dt = _parse_any_datetime(entry.get('ism_action_time') or entry.get('saved_at'))

        if not dt:

            continue

        if all_users or not actor or _user_matches_label(actor, user):

            times.append(dt)



    logs = TicketAnalysisInteractionLog.objects.filter(analysis=record)

    if not all_users:
        logs = logs.filter(user=user)

    for log in logs:

        if log.created_at:

            times.append(_normalize_dt(log.created_at))



    times = [t for t in times if t]

    times.sort()

    return times





def _sum_assignment_window_seconds(

    pickups: list[TicketAnalysisNewPickup],

    *,

    now: datetime,

    last_action: datetime | None,

) -> int:

    total = 0

    for pickup in pickups:

        start = _normalize_dt(pickup.picked_at)

        if not start:

            continue

        end = _normalize_dt(pickup.released_at)

        if not end and pickup.status == TicketAnalysisNewPickup.STATUS_ACTIVE:

            end = now

        elif not end:

            end = last_action or start

        if end and end >= start:

            total += max(0, int((end - start).total_seconds()))

    return total





def build_user_ticket_itsm_metrics(

    ticket_id: str,

    user: AbstractBaseUser,

    *,

    pickup: TicketAnalysisNewPickup | None = None,

    meta: dict[str, Any] | None = None,

    steps_raw: list[dict[str, Any]] | None = None,

    snap: TicketAnalysisNewSdmSnapshot | None = None,

    db_alias: str | None = None,

    now: datetime | None = None,
    all_users: bool = False,

) -> dict[str, Any]:

    """ITSM metrics for one ticket scoped to the assigned user."""

    tid = normalize_ticket_id(ticket_id)

    if not tid:

        return {'success': False, 'message': 'Invalid ticket id.'}



    source_info = get_ta_new_source_info()

    db_alias = db_alias or source_info['source_db_alias']

    now = _normalize_dt(now or timezone.now()) or timezone.now()



    if snap is None:

        snap = TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id=tid).first()



    if meta is None:

        meta_map = _fetch_ticket_meta_map(db_alias, {tid})

        meta = meta_map.get(tid) or {}

    if not meta and snap:

        meta = {

            'title': snap.title,

            'process_id': snap.process_id,

            'status': snap.status_bucket or 'Running',

            'source_table': snap.source_table,

        }



    if steps_raw is None:

        steps_raw = (_fetch_workflow_rows(db_alias, {tid}, {tid: meta}) or {}).get(tid) or []



    status = meta.get('status') or (snap.status_bucket if snap else 'Running') or 'Running'

    is_running = status == 'Running'

    is_resolved = status in {'Completed', 'Aborted'}



    created_at = _resolve_ticket_created_at(db_alias, tid, meta, steps_raw, snap)



    closed_at = None

    end_anchor = now

    if is_running:

        end_anchor = now

    else:

        closed_at = _resolve_closed_at(meta, steps_raw)

        end_anchor = closed_at or now



    if all_users:
        all_pickups = list(TicketAnalysisNewPickup.objects.filter(ticket_id=tid).order_by('-picked_at', '-id'))
        pickup = all_pickups[0] if all_pickups else None
    else:
        all_pickups = get_user_pickups_for_ticket(user, tid)
        if pickup is None:
            pickup = max(all_pickups, key=lambda item: (item.picked_at, item.pk), default=None)

    record = find_ticket_analysis_record(tid)
    user_action_times = _collect_user_action_times(record, user, all_users=all_users)

    first_action = user_action_times[0] if user_action_times else None

    last_action = user_action_times[-1] if user_action_times else None



    picked_at = _normalize_dt(pickup.picked_at) if pickup else None

    released_at = _normalize_dt(pickup.released_at) if pickup and pickup.released_at else None

    is_active = bool(pickup and pickup.status == TicketAnalysisNewPickup.STATUS_ACTIVE)



    ticket_age_seconds = None

    if created_at:

        ticket_age_seconds = max(0, int((end_anchor - created_at).total_seconds()))



    mtta_seconds = None

    if created_at and first_action:

        mtta_seconds = max(0, int((first_action - created_at).total_seconds()))



    pickup_response_seconds = None

    response_pickup_at = _normalize_dt(all_pickups[-1].picked_at) if all_users and all_pickups else picked_at

    if response_pickup_at and first_action:

        pickup_response_seconds = max(0, int((first_action - response_pickup_at).total_seconds()))



    handling_seconds = None

    if first_action and last_action and len(user_action_times) > 1:

        handling_seconds = max(0, int((last_action - first_action).total_seconds()))

    elif first_action and last_action and len(user_action_times) == 1:

        handling_seconds = 0



    assignment_window_seconds = _sum_assignment_window_seconds(

        all_pickups,

        now=now,

        last_action=last_action,

    )



    post_handoff_seconds = None

    post_handoff_label = '—'

    if not is_active:

        handoff_start = released_at or last_action

        if handoff_start:

            post_handoff_seconds = max(0, int((end_anchor - handoff_start).total_seconds()))

            post_handoff_label = format_smart_age(post_handoff_seconds)

    else:

        post_handoff_label = 'Still in your queue'



    mttr_seconds = ticket_age_seconds

    mttr_label = 'MTTR (resolved)' if is_resolved else 'MTTR (open)'



    return {

        'success': True,

        'ticket_id': tid,

        'title': meta.get('title') or (snap.title if snap else '') or (pickup.title_snapshot if pickup else '') or '—',

        'process_id': meta.get('process_id') or (snap.process_id if snap else '') or '',

        'status': status,

        'is_resolved': is_resolved,

        'is_active_pickup': is_active,

        'assignment_status': 'Active' if is_active else 'Released',

        'assigned_to': user_display_name(pickup.assigned_user) if pickup and pickup.assigned_user_id else '',

        'picked_at_display': format_jalali_datetime(picked_at) if picked_at else '—',

        'released_at_display': format_jalali_datetime(released_at) if released_at else '—',

        'created_at_display': format_jalali_datetime(created_at) if created_at else '—',

        'created_at_iso': created_at.isoformat() if created_at else '',

        'closed_at_display': format_jalali_datetime(closed_at) if closed_at else '—',

        'closed_at_iso': closed_at.isoformat() if closed_at else '',

        'first_action_display': format_jalali_datetime(first_action) if first_action else '—',

        'last_action_display': format_jalali_datetime(last_action) if last_action else '—',

        'ticket_age_seconds': ticket_age_seconds,

        'ticket_age_display': format_smart_age(ticket_age_seconds),

        'mtta_seconds': mtta_seconds,

        'mtta_display': format_smart_age(mtta_seconds),

        'mttr_seconds': mttr_seconds,

        'mttr_display': format_smart_age(mttr_seconds),

        'mttr_label': mttr_label,

        'time_to_first_action_seconds': mtta_seconds,

        'time_to_first_action_display': format_smart_age(mtta_seconds),

        'pickup_response_seconds': pickup_response_seconds,

        'pickup_response_display': format_smart_age(pickup_response_seconds),

        'assignment_window_seconds': assignment_window_seconds,

        'assignment_window_display': format_smart_age(assignment_window_seconds),

        'handling_seconds': handling_seconds,

        'handling_display': format_smart_age(handling_seconds) if handling_seconds is not None else '—',

        'post_handoff_seconds': post_handoff_seconds,

        'post_handoff_display': post_handoff_label,

        'user_action_count': len(user_action_times),

        'assignments_count': len(all_pickups),

        'actor': user_display_name(user),

        'source_db_alias': source_info['source_db_alias'],

    }





def fetch_ticket_workbench_insights(

    ticket_id: str,

    user: AbstractBaseUser,

) -> dict[str, Any]:

    tid = normalize_ticket_id(ticket_id)

    if not tid:

        return {'success': False, 'message': 'Invalid ticket id.'}



    pickup = get_user_workbench_pickups(user).get(tid)

    if not pickup:
        from .permissions import is_ticket_analysis_new_admin
        from .ticket_analysis_new_pickup import get_all_active_workbench_pickups
        if is_ticket_analysis_new_admin(user):
            pickup = get_all_active_workbench_pickups().get(tid)

    if not pickup:

        return {'success': False, 'message': 'This ticket is not in your workbench.'}



    payload = build_user_ticket_itsm_metrics(tid, user, pickup=pickup)

    if payload.get('success'):

        payload['process_id'] = payload.get('process_id') or ''

    return payload

