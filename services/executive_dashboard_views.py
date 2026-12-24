"""Executive Dashboard views — hub, CTIO, ISM."""
import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .executive_dashboard_data import (
    build_ctio_api_payload,
    build_filter_options,
    build_ism_api_payload,
    build_ism_filter_options,
    load_executive_rows,
    load_ism_rows,
    parse_filter_params,
)
from django.contrib import messages
from django.shortcuts import redirect

from .dashboard_excel_export import build_workbook_bytes, make_export_filename
from .dashboard_hub import can_access_dashboard_hub, dashboard_hub_tile_flags
from .service_info_dashboard import load_service_info_workbook
from .permissions import require_page_permission

logger = logging.getLogger(__name__)

EXECUTIVE_DASHBOARD_PAGE = 'executive_dashboard'


@login_required
def executive_dashboard_hub(request):
    if not can_access_dashboard_hub(request.user):
        messages.error(request, 'شما دسترسی به داشبورد را ندارید')
        return redirect('my_projects')
    return render(request, 'services/executive_dashboard_hub.html', {
        'page_title': 'Dashboard',
        'tiles': dashboard_hub_tile_flags(request.user),
    })


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
def ctio_dashboard_view(request):
    rows = load_executive_rows()
    options = build_filter_options(rows)
    default_year = str(options['years'][0]) if options['years'] else ''
    return render(request, 'services/ctio_dashboard.html', {
        'page_title': 'CTIO Dashboard',
        'filter_options': options,
        'default_year': default_year,
        'initial_total': len(rows),
    })


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
def ism_dashboard_view(request):
    rows = load_ism_rows()
    options = build_ism_filter_options(rows)
    default_year = str(options['years'][0]) if options['years'] else ''
    return render(request, 'services/ism_dashboard.html', {
        'page_title': 'ISM Dashboard',
        'filter_options': options,
        'default_year': default_year,
        'initial_total': len(rows),
    })


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
@require_GET
def ajax_ctio_dashboard_data(request):
    try:
        rows = load_executive_rows()
        flt = parse_filter_params(request.GET)
        payload = build_ctio_api_payload(rows, flt)
        return JsonResponse(payload)
    except Exception as exc:
        logger.exception('CTIO dashboard data failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
@require_GET
def ajax_ism_dashboard_data(request):
    try:
        rows = load_ism_rows()
        flt = parse_filter_params(request.GET)
        payload = build_ism_api_payload(rows, flt)
        return JsonResponse(payload)
    except Exception as exc:
        logger.exception('ISM dashboard data failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
def service_info_dashboard_view(request):
    payload = load_service_info_workbook()
    return render(request, 'services/service_info_dashboard.html', {
        'page_title': 'Service Info',
        'workbook': payload,
    })


@login_required
@require_page_permission(EXECUTIVE_DASHBOARD_PAGE)
def service_info_workbook_download(request):
    """Download Service Info as Excel built from the live dashboard data."""
    try:
        payload = load_service_info_workbook()
        sheet = (payload.get('sheets') or [None])[0]
        if not sheet:
            return JsonResponse({'success': False, 'message': 'No Service Info data.'}, status=404)
        headers = [c.get('label') or '' for c in (sheet.get('columns') or [])]
        rows = [list(r.get('values') or []) for r in (sheet.get('rows') or [])]
        content = build_workbook_bytes([{
            'title': 'Service Info',
            'headers': headers,
            'rows': rows,
        }])
        filename = make_export_filename('Service_Info')
        response = HttpResponse(
            content,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    except Exception as exc:
        logger.exception('Service Info Excel download failed')
        if isinstance(exc, RuntimeError):
            return JsonResponse({'success': False, 'message': str(exc)}, status=500)
        return JsonResponse({'success': False, 'message': 'Export failed.'}, status=500)
