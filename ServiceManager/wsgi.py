"""
WSGI config for ServiceManager project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')

_django_app = get_wsgi_application()

# Public URL prefix used by IIS Landing → Waitress reverse-proxy.
# FORCE_SCRIPT_NAME=/app rebuilds URLs; path matching still uses PATH_INFO.
# Waitress often receives PATH_INFO=/app/services/... — strip the prefix so
# urlpatterns (services/, login/, …) resolve. Without this, /app/* 404s or
# confuses proxy/clients into opaque HTTP 400 responses.
_SCRIPT_PREFIX = os.environ.get('FORCE_SCRIPT_NAME', '/app').rstrip('/') or '/app'


def application(environ, start_response):
    path = environ.get('PATH_INFO') or '/'
    if path == _SCRIPT_PREFIX or path.startswith(_SCRIPT_PREFIX + '/'):
        environ = environ.copy()
        stripped = path[len(_SCRIPT_PREFIX):] or '/'
        if not stripped.startswith('/'):
            stripped = '/' + stripped
        environ['PATH_INFO'] = stripped
        # Let Django FORCE_SCRIPT_NAME own SCRIPT_NAME; do not double-prefix.
    return _django_app(environ, start_response)
