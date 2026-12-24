"""User workbench — Running tickets assigned to or previously handled by the user."""

from __future__ import annotations



from typing import Any



from django.contrib.auth.models import AbstractBaseUser



from .models import TicketAnalysisNewPickup, TicketAnalysisNewSdmSnapshot

from .ticket_analysis_new_cache import _SNAPSHOT_ROW_FIELDS, _snapshot_values_to_row

from .ticket_analysis_lookup import normalize_ticket_id

from .ticket_analysis_new_actions import ensure_ta_records_map

from .ticket_analysis_new_pickup import get_all_active_workbench_pickups, get_user_workbench_pickups

from .ticket_analysis_new_unassign import pending_unassign_ticket_ids_for_user, pending_unassign_ticket_ids_global

from .ticket_analysis_new_source import get_ta_new_source_info

from .ticket_analysis_new_sdm import user_display_name

from .timezone_utils import format_jalali_datetime






def _row_matches_search(row: dict[str, Any], needle: str) -> bool:

    if not needle:

        return True

    hay = ' '.join([

        str(row.get('ticket_id') or ''),

        str(row.get('title') or ''),

        str(row.get('project_name') or ''),

        str(row.get('assigned_to') or ''),

        str(row.get('manager') or ''),

        str(row.get('creator') or ''),

    ]).lower()

    return needle in hay





def fetch_user_workbench_tickets(

    user: AbstractBaseUser,

    *,

    search: str = '',

    admin_view: bool = False,

    status_buckets: list[str] | None = None,
    assignee_id: int | None = None,

) -> dict[str, Any]:

    if admin_view:

        pickup_map = get_all_active_workbench_pickups()

        pending_unassign = pending_unassign_ticket_ids_global()

    else:

        pickup_map = get_user_workbench_pickups(user)

        pending_unassign = pending_unassign_ticket_ids_for_user(user)



    from .ticket_analysis_new_all_tickets_live import read_published_running_tickets

    if admin_view and assignee_id is not None:
        pickup_map = {
            tid: pickup for tid, pickup in pickup_map.items()
            if pickup.assigned_user_id == assignee_id
        }
    ticket_ids = [tid for tid in pickup_map if tid not in pending_unassign]
    published = read_published_running_tickets(ticket_ids)

    needle = (search or '').strip().lower()

    allowed_status = {'Running'}

    rows: list[dict[str, Any]] = []

    if ticket_ids:

        qs = TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id__in=ticket_ids)



        snap_by_tid = {

            raw['ticket_id']: _snapshot_values_to_row(raw)

            for raw in qs.values(*_SNAPSHOT_ROW_FIELDS)

        }



        for tid in ticket_ids:

            pickup = pickup_map.get(tid)

            if not pickup:

                continue

            source = published.get(tid.casefold())
            if source is None:
                continue
            row = {**(snap_by_tid.get(tid) or {}), **source}

            is_active = pickup.status == TicketAnalysisNewPickup.STATUS_ACTIVE

            row['title'] = row.get('title') or pickup.title_snapshot or ''

            row['picked_at'] = pickup.picked_at.isoformat() if pickup.picked_at else ''

            row['picked_at_display'] = format_jalali_datetime(pickup.picked_at) if pickup.picked_at else '—'

            row['released_at'] = pickup.released_at.isoformat() if pickup.released_at else ''

            row['released_at_display'] = format_jalali_datetime(pickup.released_at) if pickup.released_at else '—'

            row['assigned_by'] = user_display_name(pickup.assigned_by) if pickup.assigned_by_id else ''

            row['assigned_to'] = user_display_name(pickup.assigned_user) if pickup.assigned_user_id else '—'

            row['assigned_to_id'] = pickup.assigned_user_id

            row['is_own_pickup'] = bool(

                pickup.assigned_user_id and user and pickup.assigned_user_id == user.pk

            )

            row['project_name'] = row.get('project_name') or '—'

            row['unassign_pending'] = tid in pending_unassign

            row['is_active_pickup'] = is_active

            row['can_unassign'] = is_active and tid not in pending_unassign

            row['can_act'] = is_active

            if needle and not _row_matches_search(row, needle):

                continue

            rows.append(row)



        rows.sort(

            key=lambda r: (

                0 if r.get('is_active_pickup') else 1,

                r.get('picked_at') or '',

                r.get('ticket_id') or '',

            ),

            reverse=True,

        )



    record_map = ensure_ta_records_map(user, rows)

    for row in rows:

        tid = normalize_ticket_id(row.get('ticket_id') or '')

        if tid and tid in record_map:

            row['record_id'] = record_map[tid]



    source_info = get_ta_new_source_info()

    return {

        'rows': rows,

        'total': len(rows),

        'search': (search or '').strip(),

        'admin_view': admin_view,

        'status_buckets': sorted(allowed_status),

        'source_db_alias': source_info['source_db_alias'],

        'source_label': source_info['source_label'],

        'catalog_name': source_info['catalog_name'],

        'sdm_db': source_info['catalog_name'],

        'errors': [],

        'from_cache': True,

    }

