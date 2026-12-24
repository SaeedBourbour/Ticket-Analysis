"""User Activity Dashboard — ticket analysis engagement trends (standalone)."""
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .executive_dashboard_data import (
    build_user_activity_date_filter_options,
    build_user_activity_trend,
    parse_filter_params,
)
from .permissions import require_page_permission
from .ticket_analysis_activity import list_user_activity_trend_users

logger = logging.getLogger(__name__)

USER_ACTIVITY_DASHBOARD_PAGE = 'user_activity_dashboard'


@login_required
@require_page_permission(USER_ACTIVITY_DASHBOARD_PAGE)
def user_activity_dashboard_view(request):
    options = build_user_activity_date_filter_options()
    default_year = str(options['years'][0]) if options.get('years') else ''
    return render(request, 'services/user_activity_dashboard.html', {
        'page_title': 'User Activity Dashboard',
        'filter_options': options,
        'default_year': default_year,
        'ta_activity_users': list_user_activity_trend_users(request.user),
    })


@login_required
@require_page_permission(USER_ACTIVITY_DASHBOARD_PAGE)
@require_GET
def ajax_user_activity_trend(request):
    try:
        flt = parse_filter_params(request.GET)
        payload = build_user_activity_trend(flt)
        return JsonResponse(payload)
    except Exception as exc:
        logger.exception('User activity trend failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)
