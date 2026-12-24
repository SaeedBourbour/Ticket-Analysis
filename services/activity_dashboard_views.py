"""Activity dashboards — Managerial hub, Ticket Analysis, Service Delivery, Log Work."""
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .dashboard_hub import (
    LOG_WORK_ACTIVITY_PAGE,
    SERVICE_DELIVERY_ACTIVITY_PAGE,
    TICKET_ANALYSIS_ACTIVITY_PAGE,
    USER_ACTIVITY_DASHBOARD_PAGE,
    can_access_managerial_dashboards,
    managerial_dashboard_tile_flags,
)
from .executive_dashboard_data import (
    build_user_activity_date_filter_options,
    build_user_activity_trend,
    parse_filter_params,
)
from .permissions import require_any_page_permission, require_page_permission
from .service_delivery_activity_data import (
    build_service_delivery_activity_payload,
    build_sda_jalali_filter_options,
)
from .ticket_analysis_activity import list_user_activity_trend_users

logger = logging.getLogger(__name__)


@login_required
def managerial_dashboards_hub(request):
    if not can_access_managerial_dashboards(request.user):
        from django.contrib import messages
        from django.shortcuts import redirect
        messages.error(request, 'شما دسترسی به Managerial Dashboards را ندارید')
        return redirect('executive_dashboard_hub')
    return render(request, 'services/managerial_dashboards_hub.html', {
        'page_title': 'Managerial Dashboards',
        'tiles': managerial_dashboard_tile_flags(request.user),
    })


@login_required
@require_any_page_permission(TICKET_ANALYSIS_ACTIVITY_PAGE, USER_ACTIVITY_DASHBOARD_PAGE)
def ticket_analysis_activity_view(request):
    options = build_user_activity_date_filter_options()
    default_year = str(options['years'][0]) if options.get('years') else ''
    return render(request, 'services/ticket_analysis_activity_dashboard.html', {
        'page_title': 'Ticket Analysis Activity',
        'filter_options': options,
        'default_year': default_year,
        'ta_activity_users': list_user_activity_trend_users(request.user),
    })


@login_required
@require_any_page_permission(TICKET_ANALYSIS_ACTIVITY_PAGE, USER_ACTIVITY_DASHBOARD_PAGE)
@require_GET
def ajax_ticket_analysis_activity_trend(request):
    try:
        flt = parse_filter_params(request.GET)
        payload = build_user_activity_trend(flt)
        return JsonResponse(payload)
    except Exception as exc:
        logger.exception('Ticket analysis activity trend failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@require_page_permission(SERVICE_DELIVERY_ACTIVITY_PAGE)
def service_delivery_activity_view(request):
    options = build_sda_jalali_filter_options()
    default_year = str(options.get('default_year', options['years'][0] if options.get('years') else ''))
    return render(request, 'services/service_delivery_activity_dashboard.html', {
        'page_title': 'Service Delivery Activity',
        'filter_options': options,
        'default_year': default_year,
        'default_season': options.get('default_season', 'summer'),
        'default_month': options.get('default_month', '1'),
        'default_day': options.get('default_day', '1'),
    })


@login_required
@require_page_permission(SERVICE_DELIVERY_ACTIVITY_PAGE)
@require_GET
def ajax_service_delivery_activity_data(request):
    try:
        flt = parse_filter_params(request.GET)
        payload = build_service_delivery_activity_payload(
            service_name=(request.GET.get('service_name') or '').strip(),
            chart_flt=flt,
        )
        return JsonResponse(payload)
    except Exception as exc:
        logger.exception('Service delivery activity failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@require_page_permission(LOG_WORK_ACTIVITY_PAGE)
def log_work_activity_view(request):
    return render(request, 'services/log_work_activity_dashboard.html', {
        'page_title': 'Log Work Activity',
    })
