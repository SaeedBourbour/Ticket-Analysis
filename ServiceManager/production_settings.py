"""
تنظیمات Production برای Django Service Manager
این فایل برای استفاده در محیط Production طراحی شده است.
"""

from .settings import *
import os

# Security Settings
DEBUG = False
SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', 'False') == 'True'
SESSION_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', 'False') == 'True'
CSRF_COOKIE_SECURE = os.environ.get('CSRF_COOKIE_SECURE', 'False') == 'True'
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Allowed Hosts - باید آدرس‌های واقعی را اضافه کنید
# می‌توانید از متغیر محیطی ALLOWED_HOSTS استفاده کنید یا مستقیماً لیست کنید
default_hosts = ['localhost', '127.0.0.1', 'ics-reports.mci.ir']
env_hosts = os.environ.get('ALLOWED_HOSTS', '').split(',') if os.environ.get('ALLOWED_HOSTS') else []
ALLOWED_HOSTS = list(set(default_hosts + [h.strip() for h in env_hosts if h.strip()]))

# CSRF Trusted Origins - در صورت استفاده از HTTPS
CSRF_TRUSTED_ORIGINS = os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if os.environ.get('CSRF_TRUSTED_ORIGINS') else []

# Secret Key - باید از متغیر محیطی خوانده شود
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', SECRET_KEY)

# Database - می‌توانید از متغیرهای محیطی استفاده کنید
# DATABASES['default']['NAME'] = os.environ.get('DB_NAME', DATABASES['default']['NAME'])
# DATABASES['default']['USER'] = os.environ.get('DB_USER', DATABASES['default']['USER'])
# DATABASES['default']['PASSWORD'] = os.environ.get('DB_PASSWORD', DATABASES['default']['PASSWORD'])
# DATABASES['default']['HOST'] = os.environ.get('DB_HOST', DATABASES['default']['HOST'])

# Static Files
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATIC_URL = '/static/'

# Media Files (در صورت نیاز)
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')
MEDIA_URL = '/media/'

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'INFO',
            'class': 'logging.FileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'django.log'),
            'formatter': 'verbose',
        },
        'error_file': {
            'level': 'ERROR',
            'class': 'logging.FileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'django_error.log'),
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['file', 'error_file'],
            'level': 'INFO',
            'propagate': True,
        },
        'waitress.queue': {
            'handlers': ['error_file'],
            'level': 'ERROR',
            'propagate': False,
        },
        'waitress': {
            'handlers': ['file'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# ایجاد پوشه logs در صورت عدم وجود
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
if not os.path.exists(LOGS_DIR):
    os.makedirs(LOGS_DIR)

