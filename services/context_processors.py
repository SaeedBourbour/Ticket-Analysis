# services/context_processors.py
from .models import UserActivityLog, UserRole
import logging
import time

logger = logging.getLogger(__name__)
_USER_ROLES_TABLE_EXISTS = None
_LAST_ACTIVITY_TTL = 60.0
_LAST_ACTIVITY_BY_USER = {}


def _safe_page_permission(user, page_name):
    """Never raise — used by nav context so one failure does not hide all links."""
    try:
        from .permissions import check_page_permission
        return check_page_permission(user, page_name)
    except Exception as exc:
        logger.warning(
            'check_page_permission failed in context (page=%s, user=%s): %s',
            page_name, getattr(user, 'pk', None), exc,
        )
        return False


def _safe_dashboard_hub(user):
    try:
        from .dashboard_hub import can_access_dashboard_hub
        return can_access_dashboard_hub(user)
    except Exception as exc:
        logger.warning('can_access_dashboard_hub failed in context: %s', exc)
        return False


def _safe_ticket_analysis_activity(user):
    try:
        from .dashboard_hub import can_access_ticket_analysis_activity
        return can_access_ticket_analysis_activity(user)
    except Exception as exc:
        logger.warning('can_access_ticket_analysis_activity failed in context: %s', exc)
        return False


def _safe_ta_bulk_import_admin(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    try:
        from .ticket_analysis_views import is_ticket_analysis_page_admin
        return is_ticket_analysis_page_admin(user)
    except Exception as exc:
        logger.warning(
            'is_ticket_analysis_page_admin failed (user=%s): %s',
            getattr(user, 'pk', None), exc,
        )
        return False


def _safe_combo_admin(user):
    try:
        from .permissions import can_manage_ticket_analysis_combo_options
        return can_manage_ticket_analysis_combo_options(user)
    except Exception as exc:
        logger.warning(
            'can_manage_ticket_analysis_combo_options failed (user=%s): %s',
            getattr(user, 'pk', None), exc,
        )
        return False


def _safe_ta_new_admin(user):
    try:
        from .permissions import is_ticket_analysis_new_admin
        return is_ticket_analysis_new_admin(user)
    except Exception as exc:
        logger.warning(
            'is_ticket_analysis_new_admin failed (user=%s): %s',
            getattr(user, 'pk', None), exc,
        )
        return False


def _safe_tan_sftp_view_builder(user):
    try:
        from .permissions import can_manage_tan_sftp_data_views
        return can_manage_tan_sftp_data_views(user)
    except Exception as exc:
        logger.warning(
            'can_manage_tan_sftp_data_views failed (user=%s): %s',
            getattr(user, 'pk', None), exc,
        )
        return False


def _safe_ticket_analysis_engagement_fab(user):
    try:
        from .permissions import can_use_ticket_analysis_engagement_fab
        return can_use_ticket_analysis_engagement_fab(user)
    except Exception as exc:
        logger.warning(
            'can_use_ticket_analysis_engagement_fab failed (user=%s): %s',
            getattr(user, 'pk', None), exc,
        )
        return False


def is_normal_user(user):
    """بررسی اینکه کاربر عادی است یا نه"""
    if not user or not user.is_authenticated:
        return False
    try:
        global _USER_ROLES_TABLE_EXISTS
        if _USER_ROLES_TABLE_EXISTS is None:
            from django.db import connection
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'user_roles'"
                    )
                    _USER_ROLES_TABLE_EXISTS = cursor.fetchone()[0] > 0
            except Exception:
                _USER_ROLES_TABLE_EXISTS = False

        if not _USER_ROLES_TABLE_EXISTS:
            return not (user.is_staff or user.is_superuser)

        user_role = user.user_role
        return user_role.role_type == 'normal'
    except (UserRole.DoesNotExist, AttributeError):
        return not (user.is_staff or user.is_superuser)
    except Exception as e:
        logger.error(f"Error checking if user is normal: {e}")
        return not (user.is_staff or user.is_superuser)

def last_activity(request):
    """Context processor برای نمایش آخرین فعالیت کاربر در فوتر"""
    if request.user.is_authenticated:
        try:
            uid = getattr(request.user, 'pk', None)
            cached = _LAST_ACTIVITY_BY_USER.get(uid) if uid else None
            if cached and (time.time() - cached[0]) < _LAST_ACTIVITY_TTL:
                return {'last_activity': cached[1]}

            # دریافت آخرین فعالیت کاربر
            last_activity_obj = UserActivityLog.objects.filter(
                user=request.user
            ).only('activity_id', 'user_id', 'activity_type', 'description', 'created_at').order_by('-created_at').first()
            
            if last_activity_obj:
                # اگر description خالی است یا None است، از activity_type استفاده کن
                if not last_activity_obj.description or not str(last_activity_obj.description).strip():
                    try:
                        display_text = last_activity_obj.get_activity_type_display()
                        last_activity_obj.display_description = display_text
                    except Exception as e:
                        logger.debug(f"Error getting activity type display: {e}")
                        last_activity_obj.display_description = last_activity_obj.activity_type or 'فعالیت'
                else:
                    last_activity_obj.display_description = last_activity_obj.description
                
                if uid:
                    _LAST_ACTIVITY_BY_USER[uid] = (time.time(), last_activity_obj)
                return {
                    'last_activity': last_activity_obj
                }
            else:
                # اگر هیچ فعالیتی وجود نداشت، از UserLoginLog استفاده کن
                try:
                    from .models import UserLoginLog
                    last_login = UserLoginLog.objects.filter(
                        user=request.user
                    ).only('login_time').order_by('-login_time').first()
                    
                    if last_login:
                        # ایجاد یک شیء mock برای نمایش
                        class MockActivity:
                            def __init__(self, login_time):
                                self.description = 'ورود به سیستم'
                                self.display_description = 'ورود به سیستم'
                                self.created_at = login_time
                                self.activity_type = 'login'
                            
                            def get_activity_type_display(self):
                                return 'ورود به سیستم'
                        
                        mock_activity = MockActivity(last_login.login_time)
                        logger.debug(f"Using login log as last activity for user {request.user.username}: {last_login.login_time}")
                        if uid:
                            _LAST_ACTIVITY_BY_USER[uid] = (time.time(), mock_activity)
                        return {
                            'last_activity': mock_activity
                        }
                    else:
                        logger.debug(f"No activity or login log found for user {request.user.username}")
                except Exception as e:
                    logger.debug(f"Error getting login log for user {request.user.username}: {e}")
        except Exception as e:
            logger.error(f"Error getting last activity for user {request.user.username if hasattr(request.user, 'username') else 'unknown'}: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    return {
        'last_activity': None
    }

def user_permissions(request):
    """Context processor برای دسترسی‌های کاربر (برای منو و لینک‌ها)"""
    defaults = {
        'is_normal_user': False,
        'can_access_new_service': False,
        'can_access_my_projects': False,
        'can_access_service_tree': False,
        'can_access_service_delivery': False,
        'can_access_edit_catalog': False,
        'can_access_dashboard': False,
        'can_access_manage_departments': False,
        'can_access_ticket_analysis': False,
        'can_access_ticket_analysis_new': False,
        'is_ticket_analysis_new_admin': False,
        'can_manage_ticket_analysis_combo_options': False,
        'can_use_ticket_analysis_engagement_fab': False,
        'can_ticket_analysis_bulk_import': False,
        'can_access_executive_dashboard': False,
        'can_access_dashboard_hub': False,
        'can_access_user_activity_dashboard': False,
        'can_access_ticket_analysis_activity': False,
        'can_access_service_delivery_activity': False,
        'can_access_log_work_activity': False,
        'can_access_user_logs': False,
        'can_access_todo_list': False,
        'can_tan_sftp_view_builder': False,
    }
    try:
        if request.user and request.user.is_authenticated:
            user = request.user
            return {
                'is_normal_user': is_normal_user(user),
                'can_access_new_service': _safe_page_permission(user, 'new_service'),
                'can_access_my_projects': _safe_page_permission(user, 'my_projects'),
                'can_access_service_tree': _safe_page_permission(user, 'service_tree'),
                'can_access_service_delivery': _safe_page_permission(user, 'service_delivery'),
                'can_access_edit_catalog': _safe_page_permission(user, 'edit_catalog'),
                'can_access_dashboard': _safe_page_permission(user, 'dashboard'),
                'can_access_manage_departments': _safe_page_permission(user, 'manage_departments'),
                'can_access_ticket_analysis': _safe_page_permission(user, 'ticket_analysis'),
                'can_access_ticket_analysis_new': _safe_page_permission(user, 'ticket_analysis_new'),
                'is_ticket_analysis_new_admin': _safe_ta_new_admin(user),
                'can_manage_ticket_analysis_combo_options': _safe_combo_admin(user),
                'can_use_ticket_analysis_engagement_fab': _safe_ticket_analysis_engagement_fab(user),
                'can_ticket_analysis_bulk_import': _safe_ta_bulk_import_admin(user),
                'can_access_executive_dashboard': _safe_page_permission(user, 'executive_dashboard'),
                'can_access_dashboard_hub': _safe_dashboard_hub(user),
                'can_access_user_activity_dashboard': _safe_page_permission(user, 'user_activity_dashboard'),
                'can_access_ticket_analysis_activity': _safe_ticket_analysis_activity(user),
                'can_access_service_delivery_activity': _safe_page_permission(user, 'service_delivery_activity'),
                'can_access_log_work_activity': _safe_page_permission(user, 'log_work_activity'),
                'can_access_user_logs': _safe_page_permission(user, 'user_logs'),
                'can_access_todo_list': _safe_page_permission(user, 'todo_list'),
                'can_tan_sftp_view_builder': _safe_tan_sftp_view_builder(user),
            }
    except Exception as e:
        logger.error(f"Error in user_permissions context processor: {e}")
    return defaults


def app_datetime(request):
    """Expose server application clock (Asia/Tehran) to templates / client JS."""
    from django.conf import settings
    from .timezone_utils import app_now, coerce_to_app_local, format_jalali_date_dmy, jalali_dmy_parts
    now = coerce_to_app_local(app_now())
    if getattr(settings, 'USE_TZ', False) and now is not None and now.tzinfo is not None:
        iso = now.isoformat(timespec='seconds')
    else:
        iso = now.strftime('%Y-%m-%dT%H:%M:%S') if now else ''
    jparts = jalali_dmy_parts(now.date() if now else None)
    return {
        'app_now': now,
        'app_now_iso': iso,
        'app_today': now.strftime('%Y-%m-%d') if now else '',
        'app_today_jalali_dmy': format_jalali_date_dmy(now.date() if now else None),
        'app_today_jalali_day': jparts['day'],
        'app_today_jalali_month': jparts['month'],
        'app_today_jalali_year': jparts['year'],
    }


def session_keepalive(request):
    """Expose keep-alive interval for authenticated session refresh script."""
    from django.conf import settings
    return {
        'session_keepalive_interval_seconds': int(
            getattr(settings, 'SESSION_KEEPALIVE_INTERVAL_SECONDS', 600)
        ),
        'session_idle_timeout_seconds': int(
            getattr(settings, 'SESSION_IDLE_TIMEOUT_SECONDS', 3600)
        ),
    }

