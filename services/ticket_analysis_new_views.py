"""Ticket Analysis New — multi-step SDM workflow."""
from __future__ import annotations

import json
import logging
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import OperationalError, DatabaseError, transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .models import (
    TicketAnalysis,
    TicketAnalysisInteractionLog,
    TicketAnalysisNewPickup,
    TicketAnalysisOption,
)
from .permissions import (
    TICKET_ANALYSIS_NEW_PAGE_NAME,
    TICKET_ANALYSIS_PAGE_NAME,
    can_assign_all_tickets,
    check_page_permission,
    is_ticket_analysis_new_admin,
    require_page_permission,
)
from .ta_page_cache import ensure_ta_defaults_once, get_cached_tag_options, invalidate_tag_options_cache
from .ticket_analysis_activity import display_attachment_filename
from .ticket_analysis_constants import (
    REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
    ROOT_CAUSE_TYPE_CASCADE,
    TICKET_ANALYSIS_ACTIVITY_ICON_STATIC,
    TICKET_ANALYSIS_INTERACTION_TYPES,
    TICKET_ANALYSIS_ISM_ACTION_ICON_STATIC,
    TICKET_ANALYSIS_ISM_ACTION_OPTIONS,
)
from .ticket_analysis_sdm_import import SDM_TICKET_TYPES
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_actions import (
    append_ism_action_to_record,
    append_root_cause_to_record,
    build_ism_action_history_for_records,
    build_operation_history_for_records,
    ensure_ta_record,
    ensure_ta_records_map,
    log_interaction_for_record,
    submit_tag_for_ticket,
)
from .ticket_analysis_new_metrics import fetch_ticket_workbench_insights
from .ticket_analysis_new_assigned import fetch_assigned_tickets_for_user
from .ticket_analysis_new_pickup import (
    assign_ticket_pickup,
    assign_ticket_pickups_bulk,
    complete_ticket_to_workflow,
    get_active_pickup_for_user,
    get_all_active_workbench_pickups,
    get_ism_work_group_users,
    get_user_active_pickups,
    get_user_workbench_ticket_ids,
    lock_pickup_transition,
)
from .ticket_analysis_new_audit import build_admin_work_audit
from .ticket_analysis_new_unassign import (
    admin_unassign_pickup,
    approve_unassign_request,
    fetch_pending_unassign_queue,
    reject_unassign_request,
    request_unassign_pickup,
)
from .ticket_analysis_new_sdm import search_ticket_family_tickets, user_display_name
from .ticket_analysis_new_sync import (
    AUTO_SYNC_INTERVAL_SECONDS,
    get_sync_status,
    get_sync_status_light,
    start_background_sync,
    sync_pickup_queue,
)
from .ticket_analysis_new_qa import QA_SUBTABS
from .ticket_analysis_new_source import get_ta_new_source_info
from .ticket_analysis_tagging import (
    build_tag_options_payload,
    create_tag_ticket,
    delete_major_option,
    delete_minor_option,
    ensure_default_tag_options,
    list_tags_for_ticket,
    save_major_option,
    save_minor_option,
    update_tag_ticket,
)
from .ticket_analysis_views import ensure_ticket_analysis_default_options, is_ticket_analysis_page_admin

logger = logging.getLogger(__name__)

_DB_UNAVAILABLE_MSG = (
    'Database unavailable. SQL Server is not reachable from this app '
    '(check DB_HOST / network / SQL service).'
)


def _json_db_error(exc: BaseException, *, context: str = '') -> JsonResponse:
    """Return a fast JSON 503 instead of hanging until a reverse-proxy 502."""
    logger.warning('TA New DB error%s: %s', f' ({context})' if context else '', exc)
    detail = str(exc)
    if re.search(r'\b08[A-Z0-9]{3}\b', detail):
        code, message, status = 'db_unavailable', _DB_UNAVAILABLE_MSG, 503
    elif re.search(r'\b(?:207|208)\b', detail):
        code = 'db_schema_missing'
        message = 'A SQL table or column required by this view is missing. Check the server deployment and import schema.'
        status = 503
    else:
        code = 'db_query_failed'
        message = 'The database request failed. Check the server log for the SQL error code.'
        status = 503
    return JsonResponse(
        {'success': False, 'error': code, 'message': message},
        status=status,
    )



WIZARD_STEP_DEFS = (
    {'key': 'all', 'label': 'All Tickets'},
    {'key': 'actions', 'label': 'Actions & Logs'},
    {'key': 'workflow', 'label': 'Workflow Tickets'},
    {'key': 'qa', 'label': 'QA and Delivery'},
)


def _wizard_steps(active_key: str, pickup_ticket_id: str = '') -> list[dict]:
    pickup = normalize_ticket_id(pickup_ticket_id)
    base = reverse('ticket_analysis_new')
    pickup_qs = f'&pickup={pickup}' if pickup else ''
    steps = []
    for step in WIZARD_STEP_DEFS:
        key = step['key']
        if key == 'all':
            url = base
        elif key == 'workflow' and pickup_qs:
            url = f'{base}?step={key}{pickup_qs}'
        else:
            url = f'{base}?step={key}'
        steps.append({
            **step,
            'number': len(steps) + 1,
            'url': url,
            'active': key == active_key,
            'enabled': True,
        })
    return steps


def _workflow_ticket_types():
    try:
        from .ticket_analysis_new_workflow_page import workflow_ticket_types

        codes = workflow_ticket_types()
        if codes:
            return codes
    except Exception:
        logger.exception('Workflow ticket type list failed')
    return SDM_TICKET_TYPES


def _workflow_request_options():
    from .ticket_analysis_new_workflow_page import workflow_request_options

    return workflow_request_options(REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE)


_TAN_HIDDEN_ISM_ACTIONS = {'Reopen', 'Park', 'Follow-up', 'Abort'}
_TAN_ISM_ACTION_OPTIONS = tuple(
    action for action in TICKET_ANALYSIS_ISM_ACTION_OPTIONS if action not in _TAN_HIDDEN_ISM_ACTIONS
)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ticket_analysis_new_view(request):
    tan_admin = is_ticket_analysis_new_admin(request.user)
    can_assign = can_assign_all_tickets(request.user)
    step = (request.GET.get('step') or 'all').strip().lower()
    parent_step = {'admin': 'all', 'audit': 'actions'}.get(step, step)
    if parent_step not in {item['key'] for item in WIZARD_STEP_DEFS}:
        parent_step = 'all'
    requested_tab = request.GET.get('tab')
    if step in ('admin', 'audit'):
        requested_tab = step
    step = parent_step
    if tan_admin:
        admin_tab = {'all': 'admin', 'actions': 'audit'}.get(parent_step)
        if admin_tab and requested_tab == admin_tab:
            step = admin_tab
    pickup_ticket_id = normalize_ticket_id(request.GET.get('pickup') or '')
    if pickup_ticket_id and step == 'workflow' and not tan_admin:
        owned = get_active_pickup_for_user(pickup_ticket_id, request.user)
        if not owned:
            # Cheap existence check — avoid scanning the full user portfolio.
            if not TicketAnalysisNewPickup.objects.filter(
                assigned_user=request.user,
                ticket_id=pickup_ticket_id,
            ).exists():
                pickup_ticket_id = ''

    qa_subtab = (request.GET.get('qa') or 'tagged').strip().lower()
    qa_subtabs = []
    for tab in QA_SUBTABS:
        item = dict(tab)
        item['active'] = step == 'qa' and item['key'] == qa_subtab
        if step == 'qa' and item['enabled']:
            item['url'] = f'{reverse("ticket_analysis_new")}?step=qa&qa={item["key"]}'
        else:
            item['url'] = ''
        qa_subtabs.append(item)
    if step == 'qa' and qa_subtab not in {t['key'] for t in QA_SUBTABS}:
        qa_subtab = 'tagged'

    source_info = get_ta_new_source_info()
    # Heavy catalog discovery only when Workflow/QA UI needs type dropdowns.
    sdm_ticket_types = []
    request_type_options = _workflow_request_options() if step == 'qa' else {}
    if step == 'qa':
        from .ticket_analysis_new_workflow_page import TAN_WORKFLOW_TICKET_TYPES

        sdm_ticket_types = list(TAN_WORKFLOW_TICKET_TYPES)
    ism_group_users = get_ism_work_group_users() if can_assign else []
    activity_icons = {
        key: static(path) for key, path in TICKET_ANALYSIS_ACTIVITY_ICON_STATIC.items()
    }
    ism_action_icons = {
        key: static(path) for key, path in TICKET_ANALYSIS_ISM_ACTION_ICON_STATIC.items()
    }
    return render(request, 'services/ticket_analysis_new.html', {
        'parent_step': parent_step,
        'display_name': user_display_name(request.user),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'tan_wizard_steps': _wizard_steps(parent_step, pickup_ticket_id),
        'current_step': step,
        'is_tan_new_admin': tan_admin,
        'tan_inbox_users': get_ism_work_group_users() if tan_admin else [],
        'can_assign_all_tickets': can_assign,
        'tan_show_all_running': getattr(settings, 'TAN_SHOW_ALL_RUNNING', False),
        'pickup_ticket_id': pickup_ticket_id,
        'ism_group_users': ism_group_users,
        'current_user_id': request.user.pk,
        'can_open_ticket_analysis': check_page_permission(request.user, TICKET_ANALYSIS_PAGE_NAME),
        'ta_activity_icons': activity_icons,
        'ta_interaction_types': TICKET_ANALYSIS_INTERACTION_TYPES,
        'rca_cascade_map': ROOT_CAUSE_TYPE_CASCADE,
        'ism_action_options': _TAN_ISM_ACTION_OPTIONS,
        'ism_action_icons': ism_action_icons,
        'sdm_ticket_types': sdm_ticket_types,
        'ta_request_type_options': request_type_options,
        'tan_auto_sync_interval_ms': int(source_info.get('sync_interval_minutes') or 180) * 60 * 1000,
        'qa_subtabs': qa_subtabs,
        'qa_subtab': qa_subtab,
        'qa_type_of_request_options': request_type_options,
    })


def _user_active_ticket_ids(user) -> set[str]:
    return {
        normalize_ticket_id(p.get('ticket_id') or '')
        for p in get_user_active_pickups(user)
        if normalize_ticket_id(p.get('ticket_id') or '')
    }


def _user_workbench_ticket_ids(user) -> set[str]:
    return get_user_workbench_ticket_ids(user)


def _parse_ticket_ids_param(request) -> list[str]:
    ticket_ids_raw = request.POST.get('ticket_ids') or request.GET.get('ticket_ids') or ''
    ticket_ids: list[str] = []
    if ticket_ids_raw:
        try:
            ticket_ids = [
                normalize_ticket_id(x)
                for x in json.loads(ticket_ids_raw)
                if normalize_ticket_id(x)
            ]
        except json.JSONDecodeError:
            ticket_ids = []
    single = normalize_ticket_id(
        request.POST.get('ticket_id') or request.GET.get('ticket_id') or ''
    )
    if single and single not in ticket_ids:
        ticket_ids.insert(0, single)
    return ticket_ids


def _filter_active_pickup_ticket_ids(user, ticket_ids: list[str]) -> list[str]:
    if is_ticket_analysis_new_admin(user):
        allowed = set(get_all_active_workbench_pickups().keys())
        return [tid for tid in ticket_ids if tid in allowed]
    owned = _user_active_ticket_ids(user)
    return [tid for tid in ticket_ids if tid in owned]


def _tan_can_manage_tagging(user) -> bool:
    return is_ticket_analysis_new_admin(user) or is_ticket_analysis_page_admin(user)


def _admin_active_assigned_ticket_ids() -> set[str]:
    return set(get_all_active_workbench_pickups().keys())


def _filter_taggable_ticket_ids(user, ticket_ids: list[str]) -> list[str]:
    if is_ticket_analysis_new_admin(user):
        allowed = _admin_active_assigned_ticket_ids()
        return [tid for tid in ticket_ids if tid in allowed]
    return _filter_active_pickup_ticket_ids(user, ticket_ids)


def _filter_workbench_ticket_ids(user, ticket_ids: list[str]) -> list[str]:
    if is_ticket_analysis_new_admin(user):
        allowed = _admin_active_assigned_ticket_ids()
        return [tid for tid in ticket_ids if tid in allowed]
    owned = _user_workbench_ticket_ids(user)
    return [tid for tid in ticket_ids if tid in owned]


def _is_workflow_action_context(request) -> bool:
    return (request.POST.get('context') or request.GET.get('context') or '').strip().lower() == 'workflow'


def _can_tag_qa_ticket(request, ticket_id):
    if (request.POST.get('context') or request.GET.get('context')) != 'qa':
        return False
    from django.db import connection
    from .ticket_analysis_new_qa_page import CURRENT_PRECONFIRM_TABLE, _table_exists
    from .ticket_analysis_new_workflow_page import TAN_WORKFLOW_TICKET_TYPES, _ticket_type_from_order

    if _ticket_type_from_order(ticket_id) not in TAN_WORKFLOW_TICKET_TYPES or not _table_exists(CURRENT_PRECONFIRM_TABLE):
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT TOP (1) 1 FROM dbo.[{CURRENT_PRECONFIRM_TABLE}] WHERE ticket_id = %s',
            [ticket_id],
        )
        return cursor.fetchone() is not None


def _parse_ticket_types_param(raw: str) -> list[str]:
    allowed = set(SDM_TICKET_TYPES)
    out = [t.strip().upper() for t in (raw or '').split(',') if t.strip()]
    return [t for t in out if t in allowed]


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_ticket_analysis_new_tickets(request):
    from .ticket_analysis_new_all_tickets_live import AllTicketsQueueBusy, read_all_tickets_live

    search = (request.GET.get('search') or '').strip()
    try:
        page = int(request.GET.get('page') or 1)
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(request.GET.get('page_size') or 75)
    except (TypeError, ValueError):
        page_size = 75
    try:
        payload = read_all_tickets_live(
            search=search,
            page=page,
            page_size=page_size,
            pickup_queue=True,
            created_bounds=_tan_date_bounds(request),
        )
    except AllTicketsQueueBusy:
        return JsonResponse({'success': False, 'code': 'all_tickets_busy'}, status=503)
    except (OperationalError, DatabaseError) as exc:
        return _json_db_error(exc, context='all_tickets')
    except Exception:
        logger.exception('Could not read the current All Tickets queue')
        return JsonResponse({'success': False, 'message': 'Could not load All Tickets.'}, status=500)
    if payload is None:
        return JsonResponse(
            {'success': False, 'code': 'all_tickets_live_missing',
             'message': 'The pickup queue is awaiting publication.'},
            status=503,
        )
    payload['success'] = True
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_all_tickets_assigned_ids(request):
    """Active Assign/pickup ids. The All Tickets page removes these without reloading."""
    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    return JsonResponse({
        'success': True,
        'ticket_ids': sorted(active_pickup_ticket_ids()),
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_sftp_full(request):
    from .ticket_analysis_new_full_sftp import full_sftp_bundle_for_ticket

    ticket_id = normalize_ticket_id(request.GET.get('ticket_id') or '')
    if not ticket_id:
        return JsonResponse({'success': False, 'message': 'ticket_id is required.'}, status=400)
    bundle = full_sftp_bundle_for_ticket(ticket_id)
    if not bundle:
        return JsonResponse(
            {
                'success': False,
                'message': 'No SFTP batch data for this ticket. Run SFTP sync first.',
            },
            status=404,
        )
    return JsonResponse(
        {'success': True, 'ticket_id': ticket_id, 'sftp_full': bundle},
        json_dumps_params={'ensure_ascii': False},
    )


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_sync_refresh(request):
    force_full = (request.POST.get('full') or '').strip() in {'1', 'true', 'yes'}
    result = start_background_sync(force_full=force_full)
    return JsonResponse(result)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_sync_status(request):
    payload = get_sync_status_light()
    payload['success'] = True
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_ism_users(request):
    return JsonResponse({'success': True, 'users': get_ism_work_group_users()})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_my_pickups(request):
    return JsonResponse({'success': True, 'rows': get_user_active_pickups(request.user)})


def _parse_status_buckets_param(raw: str) -> list[str]:
    from .ticket_analysis_new_sdm import SDM_ALL_STATUSES

    allowed = {s.casefold(): s for s in SDM_ALL_STATUSES}
    out = []
    for part in (raw or '').split(','):
        key = part.strip().casefold()
        if key in allowed:
            canonical = allowed[key]
            if canonical not in out:
                out.append(canonical)
    return out


def _tan_date_bounds(request):
    from django.utils.dateparse import parse_date

    bounds = []
    for key in ('date_from', 'date_to'):
        try:
            value = parse_date(request.GET.get(key, ''))
        except ValueError:
            value = None
        bounds.append(value.isoformat() if value else '')
    return tuple(bounds)


def _tan_rows_in_date_range(rows, field, bounds):
    from django.utils.dateparse import parse_datetime
    from .timezone_utils import coerce_to_app_local

    start, end = bounds
    if not start and not end:
        return rows

    def matches(row):
        value = parse_datetime(row.get(field) or '')
        if value is None:
            return False
        day = coerce_to_app_local(value).date().isoformat()
        return (not start or day >= start) and (not end or day <= end)

    return [row for row in rows if matches(row)]


def _paginate_tan_rows(payload, key, requested_page):
    from django.core.paginator import Paginator

    page = Paginator(payload[key], 50).get_page(requested_page or 1)
    payload[key] = list(page.object_list)
    payload.update(page=page.number, pages=page.paginator.num_pages, total=page.paginator.count)
    return payload


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_assigned_tickets(request):
    from .ticket_analysis_activity import parse_activity_tag_filters

    search = (request.GET.get('search') or '').strip()
    tag_filters = parse_activity_tag_filters(
        request.GET.get('tag_filters') or '',
        request.GET.get('tag_major_id') or '',
        request.GET.get('tag_minor_id') or '',
        request.GET.get('tag_comment') or '',
    )
    assignee_raw = (request.GET.get('assignee_id') or '').strip()
    assignee_id = None
    if assignee_raw and is_ticket_analysis_new_admin(request.user):
        try:
            assignee_id = int(assignee_raw)
        except ValueError:
            return JsonResponse({'success': False, 'message': 'Invalid assignee.'}, status=400)
    from .ticket_analysis_new_all_tickets_live import AllTicketsQueueBusy

    try:
        payload = fetch_assigned_tickets_for_user(
            request.user,
            search=search,
            tag_filters=tag_filters,
            assignee_id=assignee_id,
            pending=request.GET.get('inbox') == 'pending',
        )
    except AllTicketsQueueBusy:
        return JsonResponse({'success': False, 'code': 'all_tickets_busy'}, status=503)
    except (OperationalError, DatabaseError) as exc:
        return _json_db_error(exc, context='actions_logs')
    date_field = 'requested_at' if request.GET.get('inbox') == 'pending' else 'picked_at'
    payload['rows'] = _tan_rows_in_date_range(payload['rows'], date_field, _tan_date_bounds(request))
    payload['success'] = True
    return JsonResponse(_paginate_tan_rows(payload, 'rows', request.GET.get('page')))


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_assign_pickup(request):
    if not can_assign_all_tickets(request.user):
        return JsonResponse({
            'success': False,
            'message': 'You do not have permission to assign All Tickets.',
        }, status=403)

    assignee_raw = (request.POST.get('assignee_user_id') or '').strip()
    if not assignee_raw:
        return JsonResponse({'success': False, 'message': 'Select a Ticket Analysis user.'}, status=400)

    ticket_ids_raw = request.POST.get('ticket_ids') or ''
    ticket_ids: list[str] = []
    if ticket_ids_raw:
        try:
            ticket_ids = [
                normalize_ticket_id(x)
                for x in json.loads(ticket_ids_raw)
                if normalize_ticket_id(x)
            ]
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'message': 'Invalid ticket list.'}, status=400)
    single = normalize_ticket_id(request.POST.get('ticket_id') or '')
    if single and single not in ticket_ids:
        ticket_ids.insert(0, single)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Ticket ID is required.'}, status=400)

    titles: dict[str, str] = {}
    titles_raw = (request.POST.get('titles') or '').strip()
    if titles_raw:
        try:
            parsed = json.loads(titles_raw)
            if isinstance(parsed, dict):
                titles = {
                    normalize_ticket_id(k) or k: str(v or '')
                    for k, v in parsed.items()
                }
        except json.JSONDecodeError:
            pass
    if single and not titles.get(single):
        titles[single] = (request.POST.get('title') or '').strip()

    try:
        assignee_id = int(assignee_raw)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Invalid assignee user.'}, status=400)

    if len(ticket_ids) == 1:
        try:
            pickup = assign_ticket_pickup(
                ticket_id=ticket_ids[0],
                assignee_user_id=assignee_id,
                assigned_by=request.user,
                title=titles.get(ticket_ids[0], ''),
            )
        except ValueError as exc:
            return JsonResponse({'success': False, 'message': str(exc)}, status=400)
        except Exception as exc:
            logger.exception('ajax_tan_assign_pickup failed for %s', ticket_ids[0])
            return JsonResponse({'success': False, 'message': str(exc)}, status=500)
        return JsonResponse({
            'success': True,
            'message': f'Ticket {pickup.ticket_id} assigned to {user_display_name(pickup.assigned_user)}.',
            'pickup_id': pickup.pk,
            'ticket_id': pickup.ticket_id,
            'ticket_ids': [pickup.ticket_id],
            'assignee_user_id': pickup.assigned_user_id,
            'assignee_name': user_display_name(pickup.assigned_user),
        })

    try:
        saved, errors = assign_ticket_pickups_bulk(
            ticket_ids=ticket_ids,
            assignee_user_id=assignee_id,
            assigned_by=request.user,
            titles=titles,
        )
    except Exception as exc:
        logger.exception('ajax_tan_assign_pickup bulk failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)

    if not saved:
        return JsonResponse({
            'success': False,
            'message': errors[0] if errors else 'Assign failed.',
            'errors': errors,
        }, status=400)

    assignee_name = user_display_name(saved[0].assigned_user)
    return JsonResponse({
        'success': True,
        'message': f'{len(saved)} ticket(s) assigned to {assignee_name}.',
        'ticket_ids': [p.ticket_id for p in saved],
        'assignee_user_id': saved[0].assigned_user_id,
        'assignee_name': assignee_name,
        'errors': errors,
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_family_search(request):
    search = (request.GET.get('search') or '').strip()
    pickup = normalize_ticket_id(request.GET.get('pickup') or '')
    if pickup and not get_active_pickup_for_user(pickup, request.user):
        return JsonResponse({
            'success': False,
            'message': 'This ticket is not assigned to you.',
            'rows': [],
            'total': 0,
        }, status=403)
    payload = search_ticket_family_tickets(search=search, pickup_ticket_id=pickup)
    record_map = ensure_ta_records_map(request.user, payload.get('rows') or [])
    for row in payload.get('rows') or []:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if tid and tid in record_map:
            row['record_id'] = record_map[tid]
    payload['success'] = True
    return JsonResponse(payload)


def _workflow_filter_metadata():
    from time import perf_counter
    from django.core.cache import cache
    from .ticket_analysis_new_workflow_page import current_handoff_ticket_types, current_handoff_request_options

    metadata_key = 'tan:workflow:handoff-filter-options:v1'
    started = perf_counter()
    sdm_ticket_types, request_type_options = [], {}
    try:
        metadata = cache.get(metadata_key)
        cached = metadata is not None
        if not cached:
            ticket_types = current_handoff_ticket_types()
            types_ready = perf_counter()
            metadata = (ticket_types, current_handoff_request_options())
            cache.set(metadata_key, metadata, timeout=60)
            logger.info(
                'Workflow filters timing: ticket_types_ms=%.0f request_types_ms=%.0f',
                (types_ready - started) * 1000, (perf_counter() - types_ready) * 1000,
            )
        sdm_ticket_types, request_type_options = metadata
    except DatabaseError:
        logger.exception('Could not load current Workflow request types')
    return JsonResponse({'ticket_types': sdm_ticket_types, 'request_type_options': request_type_options})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_workflow_detail(request):
    if request.GET.get('filter_options') == '1':
        return _workflow_filter_metadata()
    search = (request.GET.get('search') or '').strip()
    pickup = normalize_ticket_id(request.GET.get('pickup') or '')
    types_raw = (request.GET.get('ticket_types') or '').strip()
    ticket_types = []
    for part in types_raw.split(','):
        code = part.strip().upper()
        if code.isalnum() and 2 <= len(code) <= 8 and code not in ticket_types:
            ticket_types.append(code)
    status_raw = (request.GET.get('status') or request.GET.get('status_buckets') or '').strip()
    status_buckets = []
    for part in status_raw.split(','):
        key = part.strip().casefold()
        if key == 'running' and 'Running' not in status_buckets:
            status_buckets.append('Running')
        elif key == 'aborted' and 'Aborted' not in status_buckets:
            status_buckets.append('Aborted')
        elif key in ('complete', 'completed') and 'Complete' not in status_buckets:
            status_buckets.append('Complete')
    from .ticket_analysis_activity import parse_activity_tag_filters

    detail_ticket_id = (request.GET.get('ticket_id') or '').strip()
    tag_filters = parse_activity_tag_filters(
        request.GET.get('tag_filters') or '',
        request.GET.get('tag_major_id') or '',
        request.GET.get('tag_minor_id') or '',
        request.GET.get('tag_comment') or '',
    )
    try:
        page = int(request.GET.get('page') or 1)
    except (TypeError, ValueError):
        page = 1
    try:
        from .ticket_analysis_new_workflow_page import fetch_workflow_page, fetch_workflow_path

        if detail_ticket_id:
            payload = fetch_workflow_path(
                detail_ticket_id, user=request.user, all_users=is_ticket_analysis_new_admin(request.user),
                include_done_fallback=True,
                handoff_steps_only=request.GET.get('outcome') is not None,
            )
        else:
            payload = fetch_workflow_page(
                search=search,
                ticket_types=ticket_types,
                request_type=(request.GET.get('request_type') or '').strip(),
                status_buckets=status_buckets,
                date_preset=(request.GET.get('preset') or request.GET.get('date_preset') or 'all').strip(),
                date_from=(request.GET.get('date_from') or '').strip(),
                date_to=(request.GET.get('date_to') or '').strip(),
                tag_filters=tag_filters,
                page=page,
                done_only=True,
                outcome=request.GET.get('outcome', 'all'),
            )
    except (OperationalError, DatabaseError) as exc:
        return _json_db_error(exc, context='workflow')
    except Exception as exc:
        logger.exception('Workflow tickets load failed')
        return JsonResponse(
            {
                'success': False,
                'message': f'Workflow load failed: {exc}',
                'tickets': [],
                'total': 0,
            },
            status=500,
        )
    if detail_ticket_id and payload.get('mode') == 'detail':
        return JsonResponse(payload)
    payload['success'] = True
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_log_interaction(request):
    record_id_raw = (request.POST.get('record_id') or '').strip()
    ticket_id = normalize_ticket_id(request.POST.get('ticket_id') or '')
    record = None
    workflow_context = _is_workflow_action_context(request)
    if record_id_raw:
        try:
            record = TicketAnalysis.objects.get(pk=int(record_id_raw))
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'message': 'Invalid record.'}, status=400)
        except TicketAnalysis.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Record not found.'}, status=404)
        ticket_id = normalize_ticket_id(record.ticket_id)
    if not ticket_id:
        return JsonResponse({'success': False, 'message': 'Invalid record.'}, status=400)

    if not workflow_context and not _filter_active_pickup_ticket_ids(request.user, [ticket_id]):
        return JsonResponse({'success': False, 'message': 'This ticket is outside your active assignment scope.'}, status=403)

    interaction_type = (request.POST.get('interaction_type') or '').strip().lower()
    if interaction_type not in TICKET_ANALYSIS_INTERACTION_TYPES:
        return JsonResponse({'success': False, 'message': 'Invalid interaction type.'}, status=400)

    if record is None:
        record = ensure_ta_record(ticket_id, request.user)
    record_id = record.pk
    result = log_interaction_for_record(
        request.user,
        record_id,
        interaction_type,
        description=(request.POST.get('description') or '').strip(),
        escalate_to=(request.POST.get('escalate_to') or '').strip(),
        attachment=request.FILES.get('attachment'),
    )
    if not result:
        return JsonResponse({'success': False, 'message': 'Record not found.'}, status=404)
    if result.get('error'):
        return JsonResponse({'success': False, 'message': result['error']}, status=400)
    return JsonResponse({'success': True, 'record_id': record_id, **{k: v for k, v in result.items() if k != 'error'}})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_engagement_attachment(request, log_id):
    """Download engagement log attachment for tickets assigned to the current user."""
    log = (
        TicketAnalysisInteractionLog.objects.filter(pk=log_id)
        .select_related('analysis')
        .first()
    )
    if not log or not log.attachment:
        return JsonResponse({'success': False, 'message': 'Attachment not found.'}, status=404)
    ticket_id = normalize_ticket_id(getattr(log.analysis, 'ticket_id', '') or '')
    if ticket_id not in _user_workbench_ticket_ids(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    filename = display_attachment_filename(log.attachment.name) or 'attachment'
    try:
        return FileResponse(
            log.attachment.open('rb'),
            as_attachment=True,
            filename=filename,
        )
    except FileNotFoundError:
        return JsonResponse({'success': False, 'message': 'File missing on server.'}, status=404)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_tag_options(request):
    ensure_ta_defaults_once(
        option_count_fn=lambda: TicketAnalysisOption.objects.exists(),
        ensure_options_fn=ensure_ticket_analysis_default_options,
        ensure_tags_fn=ensure_default_tag_options,
    )
    ta_admin = _tan_can_manage_tagging(request.user)
    payload = get_cached_tag_options(
        request.user.pk,
        ta_admin,
        lambda: build_tag_options_payload(request.user, admin=ta_admin),
    )
    payload['success'] = True
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_tag_list(request):
    """List tags for a ticket — any TAN user who may tag that ticket (not admin-only)."""
    ticket_id = normalize_ticket_id(request.GET.get('ticket_id') or '')
    analysis_id = (request.GET.get('analysis_id') or '').strip()
    if ticket_id and not _is_workflow_action_context(request):
        allowed = _filter_taggable_ticket_ids(request.user, [ticket_id])
        if not allowed and not _can_tag_qa_ticket(request, ticket_id):
            return JsonResponse({'success': False, 'message': 'Ticket not in your workbench.'}, status=403)
    rows = list_tags_for_ticket(ticket_id=ticket_id, analysis_id=analysis_id)
    return JsonResponse({'success': True, 'tags': rows})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_create(request):
    """
    Create one tag on a ticket. Users may submit multiple times (different majors /
    multiple-mode options) so a ticket can carry several tags from Actions & Logs.
    """
    ticket_id = normalize_ticket_id(request.POST.get('ticket_id') or '')
    if not ticket_id:
        return JsonResponse({'success': False, 'message': 'Ticket ID is required.'}, status=400)
    if not _is_workflow_action_context(request):
        allowed = _filter_taggable_ticket_ids(request.user, [ticket_id])
        if not allowed and not _can_tag_qa_ticket(request, ticket_id):
            return JsonResponse({'success': False, 'message': 'Ticket not in your workbench.'}, status=403)
    rec = ensure_ta_record(ticket_id, request.user)
    row, err = create_tag_ticket(
        ticket_id=ticket_id,
        major_option_id=request.POST.get('major_option_id', '').strip(),
        minor_option_id=request.POST.get('minor_option_id', '').strip(),
        analysis_id=str(rec.pk),
        score=request.POST.get('score', '').strip(),
        comment=request.POST.get('comment', '').strip(),
        user=request.user,
    )
    if err:
        return JsonResponse({'success': False, 'message': err}, status=400)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'message': 'Tag saved.', 'tag': row})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_update(request):
    if not _tan_can_manage_tagging(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    row, err = update_tag_ticket(
        tag_id=request.POST.get('tag_id', '').strip(),
        user=request.user,
        minor_option_id=request.POST.get('minor_option_id', '').strip() or None,
        score=request.POST.get('score', '').strip(),
        comment=request.POST.get('comment', '').strip(),
        score_provided=('score' in request.POST),
        comment_provided=('comment' in request.POST),
    )
    if err:
        status = 403 if 'Admin' in err else 400
        return JsonResponse({'success': False, 'message': err}, status=status)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'message': 'Tag updated.', 'tag': row})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_major_save(request):
    if not _tan_can_manage_tagging(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    row, err = save_major_option(
        request.user,
        option_id=request.POST.get('option_id', '').strip() or None,
        name=request.POST.get('name', '').strip(),
        sort_order=int(request.POST.get('sort_order', 0) or 0),
        is_active=(request.POST.get('is_active', '1').strip() not in ('0', 'false', 'False')),
        selection_mode=request.POST.get('selection_mode', '').strip() or 'single',
    )
    if err:
        status = 403 if 'Admin' in err else 400
        return JsonResponse({'success': False, 'message': err}, status=status)
    invalidate_tag_options_cache()
    return JsonResponse({
        'success': True,
        'major': row,
        'options': build_tag_options_payload(request.user, admin=True),
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_major_delete(request):
    if not _tan_can_manage_tagging(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    err = delete_major_option(request.user, request.POST.get('option_id', '').strip())
    if err:
        status = 403 if 'Admin' in err else 400
        return JsonResponse({'success': False, 'message': err}, status=status)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'options': build_tag_options_payload(request.user, admin=True)})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_minor_save(request):
    if not _tan_can_manage_tagging(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    wg_raw = request.POST.get('work_group_ids', '').strip()
    row, err = save_minor_option(
        request.user,
        option_id=request.POST.get('option_id', '').strip() or None,
        major_id=request.POST.get('major_id', '').strip(),
        name=request.POST.get('name', '').strip(),
        sort_order=int(request.POST.get('sort_order', 0) or 0),
        is_active=(request.POST.get('is_active', '1').strip() not in ('0', 'false', 'False')),
        default_score=request.POST.get('default_score', '').strip(),
        default_score_provided=('default_score' in request.POST),
        work_group_ids=[x.strip() for x in wg_raw.split(',') if x.strip()] if wg_raw or 'work_group_ids' in request.POST else None,
        selection_mode=request.POST.get('selection_mode', '').strip() or 'single',
    )
    if err:
        status = 403 if 'Admin' in err else 400
        return JsonResponse({'success': False, 'message': err}, status=status)
    invalidate_tag_options_cache()
    return JsonResponse({
        'success': True,
        'minor': row,
        'options': build_tag_options_payload(request.user, admin=True),
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_minor_delete(request):
    if not _tan_can_manage_tagging(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    err = delete_minor_option(request.user, request.POST.get('option_id', '').strip())
    if err:
        status = 403 if 'Admin' in err else 400
        return JsonResponse({'success': False, 'message': err}, status=status)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'options': build_tag_options_payload(request.user, admin=True)})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_tag_submit(request):
    """
    Apply one or more tags to selected ticket(s).
    Accepts either a single major/minor pair, or JSON `tags`:
      [{"major_option_id": "...", "minor_option_id": "...", "comment": "..."}, ...]
    """
    ticket_ids_raw = request.POST.get('ticket_ids') or '[]'
    try:
        ticket_ids = [normalize_ticket_id(x) for x in json.loads(ticket_ids_raw) if normalize_ticket_id(x)]
    except json.JSONDecodeError:
        ticket_ids = []
    single = normalize_ticket_id(request.POST.get('ticket_id') or '')
    if single and single not in ticket_ids:
        ticket_ids.insert(0, single)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)
    if not _is_workflow_action_context(request):
        ticket_ids = _filter_active_pickup_ticket_ids(request.user, ticket_ids)
        if not ticket_ids:
            return JsonResponse({'success': False, 'message': 'Selected tickets are not actively assigned to you.'}, status=403)

    tags_payload: list[dict] = []
    tags_raw = (request.POST.get('tags') or '').strip()
    if tags_raw:
        try:
            parsed = json.loads(tags_raw)
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'message': 'Invalid tags payload.'}, status=400)
        if not isinstance(parsed, list) or not parsed:
            return JsonResponse({'success': False, 'message': 'Provide at least one tag.'}, status=400)
        for item in parsed:
            if not isinstance(item, dict):
                continue
            tags_payload.append({
                'major_option_id': str(item.get('major_option_id') or '').strip(),
                'minor_option_id': str(item.get('minor_option_id') or '').strip(),
                'comment': str(item.get('comment') or '').strip(),
            })
    else:
        tags_payload.append({
            'major_option_id': (request.POST.get('major_option_id') or '').strip(),
            'minor_option_id': (request.POST.get('minor_option_id') or '').strip(),
            'comment': (request.POST.get('comment') or '').strip(),
        })
    if not tags_payload:
        return JsonResponse({'success': False, 'message': 'Provide at least one tag.'}, status=400)

    saved = []
    errors = []
    for tid in ticket_ids:
        rec = ensure_ta_record(tid, request.user)
        for tag in tags_payload:
            if not tag['major_option_id'] or not tag['minor_option_id']:
                errors.append(f'{tid}: Major and Minor tags are required.')
                continue
            row, err = submit_tag_for_ticket(
                request.user,
                ticket_id=tid,
                major_option_id=tag['major_option_id'],
                minor_option_id=tag['minor_option_id'],
                comment=tag['comment'],
                analysis_id=str(rec.pk),
            )
            if err:
                errors.append(f'{tid}: {err}')
            else:
                saved.append({'ticket_id': tid, 'tag': row})
    invalidate_tag_options_cache()
    if not saved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'Tag failed.'}, status=400)
    msg = f'{len(saved)} tag(s) applied across {len({s["ticket_id"] for s in saved})} ticket(s).'
    if errors:
        msg += f' {len(errors)} skipped.'
    return JsonResponse({
        'success': True,
        'saved': saved,
        'errors': errors,
        'message': msg,
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_ism_action_submit(request):
    ticket_ids = _parse_ticket_ids_param(request)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)
    in_workflow = _is_workflow_action_context(request)
    if not in_workflow:
        ticket_ids = _filter_active_pickup_ticket_ids(request.user, ticket_ids)
        if not ticket_ids:
            return JsonResponse({'success': False, 'message': 'Selected tickets are not actively assigned to you.'}, status=403)

    ism_action = (request.POST.get('ism_action') or '').strip()
    description = (request.POST.get('ism_action_description') or '').strip()
    action_time = (request.POST.get('ism_action_time') or '').strip()
    if not ism_action or not description:
        return JsonResponse({'success': False, 'message': 'ISM Action and description are required.'}, status=400)

    if ism_action not in _TAN_ISM_ACTION_OPTIONS:
        return JsonResponse({'success': False, 'message': 'Select an available ISM action.'}, status=400)

    outcome = ''
    if not in_workflow:
        outcome = {
            'Accept': 'accept', 'Technical Inquiry': 'technical_inquiry',
            'Reject': 'reject', 'Finished': 'finished',
        }.get(ism_action, '')
    saved = []
    errors = []
    for tid in ticket_ids:
        try:
            with transaction.atomic():
                if not in_workflow:
                    lock_pickup_transition(tid)
                    if not _filter_active_pickup_ticket_ids(request.user, [tid]):
                        raise ValueError('This ticket is no longer actively assigned.')
                rec = ensure_ta_record(tid, request.user)
                append_ism_action_to_record(
                    rec,
                    request.user,
                    ism_action=ism_action,
                    description=description,
                    action_time=action_time,
                )
                if outcome:
                    complete_ticket_to_workflow(
                        ticket_id=tid, user=request.user,
                        as_admin=is_ticket_analysis_new_admin(request.user),
                    )
                    rec.field_values['tan_workflow_outcome'] = outcome
                    rec.save(update_fields=['field_values', 'updated_at'])
            saved.append(tid)
        except ValueError as exc:
            errors.append(f'{tid}: {exc}')
        except Exception as exc:
            logger.exception('ajax_tan_ism_action_submit failed for %s', tid)
            errors.append(f'{tid}: {exc}')

    if not saved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'ISM action save failed.'}, status=400)
    return JsonResponse({
        'success': True,
        'saved': saved,
        'moved_to_workflow': saved if outcome else [],
        'errors': errors,
        'message': f'ISM action saved for {len(saved)} ticket(s).',
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_operation_history(request):
    ticket_ids = _parse_ticket_ids_param(request)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)
    if not _is_workflow_action_context(request):
        ticket_ids = _filter_workbench_ticket_ids(request.user, ticket_ids)
        if not ticket_ids:
            return JsonResponse({'success': False, 'message': 'Selected tickets are not in your workbench.'}, status=403)

    records = []
    for tid in ticket_ids:
        rec = ensure_ta_record(tid, request.user)
        records.append(rec)

    rows = build_ism_action_history_for_records(records)
    return JsonResponse({
        'success': True,
        'rows': rows,
        'total': len(rows),
        'ticket_ids': ticket_ids,
        'history_kind': 'ism_action',
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_unassign_pickup(request):
    ticket_ids = _parse_ticket_ids_param(request)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)
    ticket_ids = _filter_active_pickup_ticket_ids(request.user, ticket_ids)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'No actively assigned tickets selected.'}, status=403)

    tan_admin = is_ticket_analysis_new_admin(request.user)
    saved = []
    errors = []
    for tid in ticket_ids:
        try:
            if tan_admin:
                admin_unassign_pickup(ticket_id=tid, admin_user=request.user)
            else:
                request_unassign_pickup(ticket_id=tid, user=request.user)
            saved.append(tid)
        except ValueError as exc:
            errors.append(f'{tid}: {exc}')
        except Exception as exc:
            logger.exception('ajax_tan_unassign_pickup failed for %s', tid)
            errors.append(f'{tid}: {exc}')

    if not saved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'Unassign failed.'}, status=400)
    if tan_admin:
        message = f'{len(saved)} ticket(s) unassigned and returned to All Tickets.'
    else:
        message = f'{len(saved)} unassign request(s) sent to ISM Admin for approval.'
    return JsonResponse({
        'success': True,
        'saved': saved,
        'errors': errors,
        'message': message,
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_complete_to_workflow(request):
    """Exit Actions & Logs inbox → Workflow Tickets (soft release, no All Tickets return)."""
    ticket_ids = _parse_ticket_ids_param(request)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)
    ticket_ids = _filter_active_pickup_ticket_ids(request.user, ticket_ids)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'No actively assigned tickets selected.'}, status=403)

    tan_admin = is_ticket_analysis_new_admin(request.user)
    saved = []
    errors = []
    for tid in ticket_ids:
        try:
            complete_ticket_to_workflow(ticket_id=tid, user=request.user, as_admin=tan_admin)
            saved.append(tid)
        except ValueError as exc:
            errors.append(f'{tid}: {exc}')
        except Exception as exc:
            logger.exception('ajax_tan_complete_to_workflow failed for %s', tid)
            errors.append(f'{tid}: {exc}')

    if not saved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'Done failed.'}, status=400)
    redirect_url = reverse('ticket_analysis_new') + '?step=workflow'
    if len(saved) == 1:
        redirect_url += f'&pickup={saved[0]}'
    return JsonResponse({
        'success': True,
        'saved': saved,
        'errors': errors,
        'redirect_url': redirect_url,
        'message': f'{len(saved)} ticket(s) moved out of Actions & Logs to Workflow Tickets.',
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_admin_work_audit(request):
    if not is_ticket_analysis_new_admin(request.user):
        return JsonResponse({'success': False, 'message': 'ISM_Admin access required.'}, status=403)
    payload = build_admin_work_audit(
        user_id=(request.GET.get('user_id') or '').strip(),
        preset=(request.GET.get('preset') or 'today').strip(),
        date_from=(request.GET.get('date_from') or '').strip(),
        date_to=(request.GET.get('date_to') or '').strip(),
        search=(request.GET.get('search') or '').strip(),
        page=request.GET.get('page') or 1,
    )
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_admin_unassign_queue(request):
    if not is_ticket_analysis_new_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Admin access required.'}, status=403)
    search = (request.GET.get('search') or '').strip()
    payload = fetch_pending_unassign_queue(search=search)
    payload['rows'] = _tan_rows_in_date_range(payload['rows'], 'requested_at', _tan_date_bounds(request))
    payload['success'] = True
    return JsonResponse(_paginate_tan_rows(payload, 'rows', request.GET.get('page')))


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_admin_unassign_approve(request):
    if not is_ticket_analysis_new_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Admin access required.'}, status=403)
    request_ids_raw = (request.POST.get('request_ids') or '').strip()
    request_ids: list[int] = []
    if request_ids_raw:
        try:
            request_ids = [int(x) for x in json.loads(request_ids_raw)]
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({'success': False, 'message': 'Invalid request list.'}, status=400)
    if not request_ids:
        rid = (request.POST.get('request_id') or '').strip()
        if rid:
            try:
                request_ids = [int(rid)]
            except ValueError:
                return JsonResponse({'success': False, 'message': 'Invalid request id.'}, status=400)
    if not request_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one request.'}, status=400)

    approved = []
    errors = []
    for rid in request_ids:
        try:
            req = approve_unassign_request(request_id=rid, admin_user=request.user)
            approved.append(req.ticket_id)
        except ValueError as exc:
            errors.append(str(exc))
        except Exception as exc:
            logger.exception('ajax_tan_admin_unassign_approve failed for %s', rid)
            errors.append(str(exc))

    if not approved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'Approve failed.'}, status=400)
    return JsonResponse({
        'success': True,
        'approved': approved,
        'errors': errors,
        'message': f'{len(approved)} ticket(s) unassigned and returned to All Tickets.',
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_admin_unassign_reject(request):
    if not is_ticket_analysis_new_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Admin access required.'}, status=403)
    request_ids_raw = (request.POST.get('request_ids') or '').strip()
    note = (request.POST.get('note') or '').strip()
    request_ids: list[int] = []
    if request_ids_raw:
        try:
            request_ids = [int(x) for x in json.loads(request_ids_raw)]
        except (TypeError, ValueError, json.JSONDecodeError):
            return JsonResponse({'success': False, 'message': 'Invalid request list.'}, status=400)
    if not request_ids:
        rid = (request.POST.get('request_id') or '').strip()
        if rid:
            try:
                request_ids = [int(rid)]
            except ValueError:
                return JsonResponse({'success': False, 'message': 'Invalid request id.'}, status=400)
    if not request_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one request.'}, status=400)

    rejected = []
    errors = []
    for rid in request_ids:
        try:
            req = reject_unassign_request(request_id=rid, admin_user=request.user, note=note)
            rejected.append(req.ticket_id)
        except ValueError as exc:
            errors.append(str(exc))
        except Exception as exc:
            logger.exception('ajax_tan_admin_unassign_reject failed for %s', rid)
            errors.append(str(exc))

    if not rejected:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'Reject failed.'}, status=400)
    return JsonResponse({
        'success': True,
        'rejected': rejected,
        'errors': errors,
        'message': f'{len(rejected)} unassign request(s) rejected.',
    })


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_ticket_insights(request):
    ticket_id = normalize_ticket_id(request.GET.get('ticket_id') or '')
    if not ticket_id:
        return JsonResponse({'success': False, 'message': 'Ticket ID is required.'}, status=400)
    if is_ticket_analysis_new_admin(request.user):
        if ticket_id not in _admin_active_assigned_ticket_ids():
            return JsonResponse({'success': False, 'message': 'This ticket is not actively assigned.'}, status=403)
    elif ticket_id not in _user_workbench_ticket_ids(request.user):
        return JsonResponse({'success': False, 'message': 'This ticket is not in your workbench.'}, status=403)
    payload = fetch_ticket_workbench_insights(ticket_id, request.user)
    if not payload.get('success'):
        return JsonResponse(payload, status=404)
    return JsonResponse(payload)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_POST
def ajax_tan_rca_submit(request):
    ticket_ids_raw = request.POST.get('ticket_ids') or '[]'
    try:
        ticket_ids = [normalize_ticket_id(x) for x in json.loads(ticket_ids_raw) if normalize_ticket_id(x)]
    except json.JSONDecodeError:
        ticket_ids = []
    single = normalize_ticket_id(request.POST.get('ticket_id') or '')
    if single and single not in ticket_ids:
        ticket_ids.insert(0, single)
    if not ticket_ids:
        return JsonResponse({'success': False, 'message': 'Select at least one ticket.'}, status=400)

    category = (request.POST.get('category') or '').strip()
    specific_cause = (request.POST.get('specific_cause') or '').strip()
    if not category or not specific_cause:
        return JsonResponse({'success': False, 'message': 'Category and specific cause are required.'}, status=400)

    saved = []
    errors = []
    for tid in ticket_ids:
        try:
            rec = ensure_ta_record(tid, request.user)
            append_root_cause_to_record(rec, request.user, category, specific_cause)
            saved.append(tid)
        except ValueError as exc:
            errors.append(f'{tid}: {exc}')
        except Exception as exc:
            logger.exception('ajax_tan_rca_submit failed for %s', tid)
            errors.append(f'{tid}: {exc}')
    if not saved:
        return JsonResponse({'success': False, 'message': errors[0] if errors else 'RCA save failed.'}, status=400)
    return JsonResponse({
        'success': True,
        'saved': saved,
        'errors': errors,
        'message': f'Root cause logged for {len(saved)} ticket(s).',
    })


@login_required
@require_POST
def ajax_save_ta_new_repository(request):
    """Legacy endpoint retained so stale clients receive an explicit response."""
    if not (request.user.is_superuser or request.user.is_staff):
        return JsonResponse({'success': False, 'error': 'Permission denied.'}, status=403)
    return JsonResponse({
        'success': False,
        'error': 'SQL repository selection is disabled. Configure the SFTP source in Management.',
    }, status=410)


def _workflow_ticket_tag_report(params):
    from .ticket_analysis_new_qa import build_tagged_tickets_dashboard

    return build_tagged_tickets_dashboard(
        ticket_id=normalize_ticket_id(params.get('ticket_id') or ''),
        major_option_id=params.get('major_option_id', ''),
        minor_option_id=params.get('minor_option_id', ''),
        date_from=params.get('date_from', ''),
        date_to=params.get('date_to', ''),
    )


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_qa_tagged_dashboard(request):
    from .ticket_analysis_new_qa_page import fetch_qa_page, parse_qa_query

    try:
        if normalize_ticket_id(request.GET.get('ticket_id') or ''):
            payload = _workflow_ticket_tag_report(request.GET)
        else:
            payload = fetch_qa_page(current_only=True, **parse_qa_query(request.GET))
    except Exception as exc:
        logger.exception('QA tagged dashboard failed')
        return JsonResponse(
            {'success': False, 'message': str(exc), 'rows': [], 'total': 0, 'summary': {}},
            status=500,
        )
    payload['success'] = True
    from django.core.serializers.json import DjangoJSONEncoder

    return JsonResponse(payload, encoder=DjangoJSONEncoder)


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def ajax_tan_qa_steps(request):
    from .ticket_analysis_new_qa_page import fetch_qa_steps

    ticket_type = (request.GET.get('ticket_type') or '').strip()
    try:
        steps = fetch_qa_steps(ticket_type, current_only=True)
    except Exception as exc:
        logger.exception('QA steps failed')
        return JsonResponse({'success': False, 'message': str(exc), 'steps': []}, status=500)
    return JsonResponse({'success': True, 'steps': steps})


@login_required
@require_page_permission(TICKET_ANALYSIS_NEW_PAGE_NAME)
@require_GET
def export_tan_qa_tagged_excel(request):
    from .dashboard_excel_export import make_export_filename
    from .ticket_analysis_new_qa_page import build_qa_excel_bytes, fetch_qa_export_rows, parse_qa_query

    query = parse_qa_query(request.GET)
    query.pop('page', None)
    try:
        if normalize_ticket_id(request.GET.get('ticket_id') or ''):
            from .ticket_analysis_new_qa import build_tagged_tickets_excel_bytes

            content = build_tagged_tickets_excel_bytes(_workflow_ticket_tag_report(request.GET)['rows'])
        else:
            content = build_qa_excel_bytes(fetch_qa_export_rows(current_only=True, **query))
    except RuntimeError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)
    except Exception as exc:
        logger.exception('QA excel export failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{make_export_filename("tan_qa_tagged")}"'
    return response
