"""HTTP views for dashboard Excel exports."""
import logging

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

from .dashboard_excel_export import (
    build_ctio_dashboard_bytes,
    build_ism_dashboard_bytes,
    build_log_work_activity_bytes,
    build_service_delivery_activity_bytes,
    build_services_dashboard_bytes,
    build_ticket_analysis_activity_bytes,
    build_ticket_analysis_dashboard_bytes,
    make_export_filename,
)
from .dashboard_hub import (
    LOG_WORK_ACTIVITY_PAGE,
    SERVICE_DELIVERY_ACTIVITY_PAGE,
    TICKET_ANALYSIS_ACTIVITY_PAGE,
    USER_ACTIVITY_DASHBOARD_PAGE,
)
from .permissions import (
    TICKET_ANALYSIS_PAGE_NAME,
    check_page_permission,
    require_any_page_permission,
    require_page_permission,
)

logger = logging.getLogger(__name__)

EXECUTIVE_DASHBOARD_PAGE = 'executive_dashboard'
EXCEL_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _excel_response(content: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(content, content_type=EXCEL_CONTENT_TYPE)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _export_error_response(exc: Exception):
    logger.exception('Dashboard Excel export failed')
    if isinstance(exc, RuntimeError):
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)
    return JsonResponse({'success': False, 'message': 'Export failed.'}, status=500)


@login_required
@require_GET
def export_ticket_analysis_dashboard_excel(request):
    if not check_page_permission(request.user, TICKET_ANALYSIS_PAGE_NAME):
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    try:
        content = build_ticket_analysis_dashboard_bytes()
        return _excel_response(content, make_export_filename('ticket_analysis_dashboard'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
@require_GET
def export_ctio_dashboard_excel(request):
    try:
        content = build_ctio_dashboard_bytes(request.GET)
        return _excel_response(content, make_export_filename('ctio_dashboard'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
@require_GET
def export_ism_dashboard_excel(request):
    try:
        content = build_ism_dashboard_bytes(request.GET)
        return _excel_response(content, make_export_filename('ism_dashboard'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_any_page_permission(TICKET_ANALYSIS_ACTIVITY_PAGE, USER_ACTIVITY_DASHBOARD_PAGE)
@require_GET
def export_ticket_analysis_activity_excel(request):
    try:
        content = build_ticket_analysis_activity_bytes(request.GET)
        return _excel_response(content, make_export_filename('ticket_analysis_activity'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_page_permission(SERVICE_DELIVERY_ACTIVITY_PAGE)
@require_GET
def export_service_delivery_activity_excel(request):
    try:
        content = build_service_delivery_activity_bytes(request.GET)
        return _excel_response(content, make_export_filename('service_delivery_activity'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_page_permission(LOG_WORK_ACTIVITY_PAGE)
@require_GET
def export_log_work_activity_excel(request):
    try:
        content = build_log_work_activity_bytes(request.GET)
        return _excel_response(content, make_export_filename('log_work_activity'))
    except Exception as exc:
        return _export_error_response(exc)


@login_required
@require_GET
def export_services_dashboard_excel(request, service_code=None):
    if not check_page_permission(request.user, 'dashboard'):
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    code = (service_code or request.GET.get('service_code') or '').strip() or None
    try:
        content = build_services_dashboard_bytes(service_code=code)
        prefix = f'services_dashboard_{code}' if code else 'services_dashboard'
        return _excel_response(content, make_export_filename(prefix))
    except Exception as exc:
        return _export_error_response(exc)
