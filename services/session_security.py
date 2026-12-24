"""Session idle timeout + lightweight keep-alive refresh for authenticated users."""
import logging
import time

from django.conf import settings
from django.contrib.auth import logout
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)

SESSION_LAST_TOUCH_KEY = '_session_last_touch'


def _session_idle_limit_seconds():
    return int(getattr(settings, 'SESSION_IDLE_TIMEOUT_SECONDS', 3600))


def _skip_session_idle_check(path):
    path = (path or '').lower()
    # FORCE_SCRIPT_NAME=/app makes request.path include the public prefix.
    if path.startswith('/app/'):
        path = path[4:] or '/'
    if path.startswith('/static/') or path.startswith('/media/'):
        return True
    if path in ('/', '/login/', '/logout/', '/robots.txt'):
        return True
    if path.startswith('/services/login'):
        return True
    return False


def _request_wants_json(request):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return True
    accept = (request.META.get('HTTP_ACCEPT') or '').lower()
    return 'application/json' in accept


def touch_session(request, *, force: bool = False, min_interval: float = 60.0):
    """
    Mark session as recently active (extends sliding idle window).

    Throttled by default so we do not force a django_session UPDATE on every
    page hit (major TTFB win when SESSION_SAVE_EVERY_REQUEST is False).
    """
    now = time.time()
    last = request.session.get(SESSION_LAST_TOUCH_KEY)
    if (
        not force
        and last is not None
        and (now - float(last)) < float(min_interval)
    ):
        return
    request.session[SESSION_LAST_TOUCH_KEY] = now
    request.session.modified = True


def session_expired_response(request):
    logout(request)
    try:
        request.session.flush()
    except Exception:
        pass
    message = 'نشست شما به دلیل عدم فعالیت منقضی شده است. لطفاً دوباره وارد شوید.'
    if _request_wants_json(request):
        return JsonResponse(
            {'success': False, 'session_expired': True, 'message': message},
            status=401,
        )
    login_url = settings.LOGIN_URL or '/login/'
    sep = '&' if '?' in login_url else '?'
    return redirect(f'{login_url}{sep}session_expired=1')


class SessionIdleTimeoutMiddleware:
    """
    End sessions that had no server contact for SESSION_IDLE_TIMEOUT_SECONDS.
    Normal page loads and the keep-alive ping reset the idle timer.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            not _skip_session_idle_check(request.path)
            and getattr(request, 'user', None)
            and request.user.is_authenticated
        ):
            now = time.time()
            last_touch = request.session.get(SESSION_LAST_TOUCH_KEY)
            idle_limit = _session_idle_limit_seconds()
            if last_touch is not None and (now - float(last_touch)) > idle_limit:
                logger.info(
                    'Session idle timeout for user %s (idle %.0fs, limit %ss)',
                    request.user.username,
                    now - float(last_touch),
                    idle_limit,
                )
                return session_expired_response(request)
            touch_session(request)

        return self.get_response(request)


@require_GET
def ajax_session_refresh(request):
    """Background session + CSRF refresh while the user keeps a tab open.

    Always JSON. A login redirect here was treated by the keep-alive script as
    idle expiry and kicked users out within seconds.
    """
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return JsonResponse(
            {
                'success': False,
                'session_expired': True,
                'message': 'نشست شما به دلیل عدم فعالیت منقضی شده است. لطفاً دوباره وارد شوید.',
            },
            status=401,
        )
    touch_session(request, force=True)
    return JsonResponse({
        'success': True,
        'session_expired': False,
        'csrf_token': get_token(request),
        'expires_in': int(getattr(settings, 'SESSION_COOKIE_AGE', 3600)),
        'idle_timeout': _session_idle_limit_seconds(),
    })
