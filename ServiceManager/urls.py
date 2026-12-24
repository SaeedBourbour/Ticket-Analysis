# ServiceManager/urls.py (فایل اصلی پروژه)
import re

from django.contrib import admin
from django.contrib.staticfiles.views import serve as staticfiles_serve
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from services import views as service_views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('robots.txt', service_views.robots_txt, name='robots_txt'),
    # Network / VIP / LB probes — no login (see ops/NETWORK_HEALTHCHECK_FA.txt)
    path('healthz', service_views.health_check, name='healthz'),
    path('healthz/', service_views.health_check, name='healthz_slash'),
    path('health', service_views.health_check, name='health'),
    path('health/', service_views.health_check, name='health_slash'),
    path('readyz', service_views.health_check, name='readyz'),
    path('readyz/', service_views.health_check, name='readyz_slash'),
    path('login/', service_views.user_login_view, name='login'),
    path('logout/', service_views.user_logout_view, name='logout'),
    path('change-password/', service_views.change_password_view, name='change_password'),
    path('services/', include('services.urls')),
    path('', service_views.user_login_view, name='home'),
]


def _path_after_script_name(url: str) -> str:
    """URL patterns see the path AFTER FORCE_SCRIPT_NAME is stripped.

    Templates still emit STATIC_URL=/app/static/... but the resolver matches /static/...
    Mounting patterns on /app/static/ therefore 404s under Waitress+FORCE_SCRIPT_NAME.
    """
    script = (getattr(settings, 'FORCE_SCRIPT_NAME', None) or '').rstrip('/')
    value = url or '/'
    if script and value.startswith(script + '/'):
        value = value[len(script):]
    if not value.startswith('/'):
        value = '/' + value
    return value


# Dev / Waitress local: serve static+media (finders) on the stripped prefixes.
if settings.DEBUG:
    static_prefix = _path_after_script_name(settings.STATIC_URL).lstrip('/')
    media_prefix = _path_after_script_name(getattr(settings, 'MEDIA_URL', '/media/')).lstrip('/')
    urlpatterns += [
        re_path(
            rf'^{re.escape(static_prefix)}(?P<path>.*)$',
            staticfiles_serve,
            kwargs={'insecure': True},
        ),
    ]
    if settings.STATICFILES_DIRS:
        urlpatterns += static(
            '/' + static_prefix,
            document_root=settings.STATICFILES_DIRS[0],
        )
    urlpatterns += static('/' + media_prefix, document_root=settings.MEDIA_ROOT)
