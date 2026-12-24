"""Dashboard hub — tile visibility and hub access."""
from .permissions import check_page_permission

TICKET_ANALYSIS_ACTIVITY_PAGE = 'ticket_analysis_activity'
SERVICE_DELIVERY_ACTIVITY_PAGE = 'service_delivery_activity'
LOG_WORK_ACTIVITY_PAGE = 'log_work_activity'
USER_ACTIVITY_DASHBOARD_PAGE = 'user_activity_dashboard'
EXECUTIVE_DASHBOARD_PAGE = 'executive_dashboard'

ACTIVITY_DASHBOARD_PAGES = (
    TICKET_ANALYSIS_ACTIVITY_PAGE,
    SERVICE_DELIVERY_ACTIVITY_PAGE,
    LOG_WORK_ACTIVITY_PAGE,
)


def can_access_ticket_analysis_activity(user):
    return (
        check_page_permission(user, TICKET_ANALYSIS_ACTIVITY_PAGE)
        or check_page_permission(user, USER_ACTIVITY_DASHBOARD_PAGE)
    )


def can_access_service_delivery_activity(user):
    return check_page_permission(user, SERVICE_DELIVERY_ACTIVITY_PAGE)


def can_access_log_work_activity(user):
    return check_page_permission(user, LOG_WORK_ACTIVITY_PAGE)


def can_access_managerial_dashboards(user):
    return (
        can_access_ticket_analysis_activity(user)
        or can_access_service_delivery_activity(user)
        or can_access_log_work_activity(user)
    )


def managerial_dashboard_tile_flags(user):
    return {
        'ticket_analysis_activity': can_access_ticket_analysis_activity(user),
        'service_delivery_activity': can_access_service_delivery_activity(user),
        'log_work_activity': can_access_log_work_activity(user),
    }


def can_access_dashboard_hub(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if check_page_permission(user, EXECUTIVE_DASHBOARD_PAGE):
        return True
    if check_page_permission(user, USER_ACTIVITY_DASHBOARD_PAGE):
        return True
    return any(check_page_permission(user, page) for page in ACTIVITY_DASHBOARD_PAGES)


def dashboard_hub_tile_flags(user):
    return {
        'executive_dashboard': check_page_permission(user, EXECUTIVE_DASHBOARD_PAGE),
        'managerial_dashboards': can_access_managerial_dashboards(user),
        'user_activity_dashboard': check_page_permission(user, USER_ACTIVITY_DASHBOARD_PAGE),
    }
