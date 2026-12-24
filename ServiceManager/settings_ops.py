"""
Django settings for ServiceManager — OPS / production (correct connections).

IMPORTANT — on the server replace the WHOLE file:
  FROM (this repo):  ServiceManager/settings_ops.py
  TO:   C:\\NewProject\\ServiceManager\\ServiceManager\\ServiceManager\\settings.py

Do NOT use the local-dev settings.py (HOST=DESKTOP-...) on ops — that causes
  "TCP Provider: No such host is known".

Ops topology (Landing + mcatalog):
  Landing  :80   (IIS / ICS Portal)  →  http://ics-reports.mci.ir/
  mCatalog /app  proxied by IIS :80  →  Waitress 127.0.0.1:8090
  FORCE_SCRIPT_NAME=/app  and  STATIC_URL=/app/static/

Default SQL (override with env if needed):
  DB_HOST=10.19.159.82  PORT=1433
  DB_NAME=WF | MagicData | SDM_Moj
  DB_USER / DB_PASSWORD  (defaults below; prefer env on ops)

After copy: restart Waitress, then optionally:
  python manage.py check_db

Optional env:
  DATA_CLEANSING_ROOT=C:\\NewProject\\DataCleansing
  TAN_PIPELINE_STAGING_ROOT=C:\\NewProject\\DataCleansing\\pipeline_staging
  TAN_DATA_CLEANSING_INBOX=C:\\NewProject\\DataCleansing\\Data\\sftp_inbox
  TAN_SFTP_PASSWORD=<sftp password>
"""

from pathlib import Path
import os
import sys
import mimetypes

# Windows may serve .js as text/plain; browsers refuse to execute those scripts.
mimetypes.init()
for _ext, _ctype in {
    '.js': 'application/javascript',
    '.mjs': 'application/javascript',
    '.css': 'text/css',
    '.json': 'application/json',
    '.svg': 'image/svg+xml',
    '.woff2': 'font/woff2',
    '.woff': 'font/woff',
}.items():
    mimetypes.types_map[_ext] = _ctype

BASE_DIR = Path(__file__).resolve().parent.parent

# Offline vendored Python deps (jdatetime / jalali_core — no pip on prod required)
_offline_python_deps = BASE_DIR / 'o_package' / 'python_deps'
if not _offline_python_deps.is_dir():
    _offline_python_deps = BASE_DIR / 'offline_packages' / 'python_deps'
if _offline_python_deps.is_dir():
    _deps_path = str(_offline_python_deps)
    if _deps_path not in sys.path:
        sys.path.insert(0, _deps_path)

from services.log_formatters import DetailedFormatter, ErrorDetailFormatter  # noqa: E402

SECRET_KEY = os.environ.get(
    'DJANGO_SECRET_KEY',
    'change-me-set-DJANGO_SECRET_KEY',
)

DEBUG = False

# Behind IIS ARR, Host / X-Forwarded-Host can be odd; keep a permissive list.
# Env override example: ALLOWED_HOSTS=ics-reports.mci.ir,10.19.159.81,127.0.0.1
_allowed = os.environ.get('ALLOWED_HOSTS', '').strip()
if _allowed:
    ALLOWED_HOSTS = [h.strip() for h in _allowed.split(',') if h.strip()]
else:
    ALLOWED_HOSTS = [
        '*',
        'ics-reports.mci.ir',
        '10.19.159.81',
        'infra-ics01',
        'localhost',
        '127.0.0.1',
    ]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'services',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'services.middleware.UserAgentValidationMiddleware',
    'services.middleware.IPBlockingMiddleware',
    'services.middleware.RateLimitMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'services.middleware.AjaxTrailingSlashMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'services.session_security.SessionIdleTimeoutMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'services.middleware.SecurityHeadersMiddleware',
]

ROOT_URLCONF = 'ServiceManager.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'services.context_processors.last_activity',
                'services.context_processors.user_permissions',
                'services.context_processors.app_datetime',
                'services.context_processors.session_keepalive',
            ],
        },
    },
]

WSGI_APPLICATION = 'ServiceManager.wsgi.application'

# --- Database (SQL Server via ODBC Driver 17) ---
_db_odbc_options = {
    'driver': 'ODBC Driver 17 for SQL Server',
    'unicode_results': True,
    'connection_timeout': int(os.environ.get('DB_LOGIN_TIMEOUT', '8')),
    'connection_retries': int(os.environ.get('DB_CONNECT_RETRIES', '1')),
    'connection_retry_backoff_time': 1,
    'extra_params': os.environ.get(
        'DB_EXTRA_PARAMS',
        'TrustServerCertificate=yes;Encrypt=no',
    ),
}

_ops_db_host = os.environ.get('DB_HOST', '10.19.159.82')
_ops_db_port = os.environ.get('DB_PORT', '1433')
_ops_db_user = os.environ.get('DB_USER', 'admin')
_ops_db_password = os.environ.get('DB_PASSWORD', '')

_CONN_MAX_AGE = int(os.environ.get('DB_CONN_MAX_AGE', '600'))

_default_db = {
    'ENGINE': 'mssql',
    'NAME': os.environ.get('DB_NAME', 'WF'),
    'USER': _ops_db_user,
    'PASSWORD': _ops_db_password,
    'HOST': _ops_db_host,
    'PORT': _ops_db_port,
    'CONN_MAX_AGE': _CONN_MAX_AGE,
    'OPTIONS': dict(_db_odbc_options),
}

DATABASES = {
    'default': _default_db,
    'magicdata': {
        'ENGINE': 'mssql',
        'NAME': os.environ.get('MAGICDATA_DB_NAME', 'MagicData'),
        'USER': os.environ.get('MAGICDATA_DB_USER', _ops_db_user),
        'PASSWORD': os.environ.get('MAGICDATA_DB_PASSWORD', _ops_db_password),
        'HOST': os.environ.get('MAGICDATA_DB_HOST', _ops_db_host),
        'PORT': os.environ.get('MAGICDATA_DB_PORT', _ops_db_port),
        'CONN_MAX_AGE': _CONN_MAX_AGE,
        'OPTIONS': dict(_db_odbc_options),
    },
    'sdm_moj': {
        'ENGINE': 'mssql',
        'NAME': os.environ.get('SDM_MOJ_DB_NAME', 'SDM_Moj'),
        'USER': os.environ.get('SDM_MOJ_DB_USER', _ops_db_user),
        'PASSWORD': os.environ.get('SDM_MOJ_DB_PASSWORD', _ops_db_password),
        'HOST': os.environ.get('SDM_MOJ_DB_HOST', _ops_db_host),
        'PORT': os.environ.get('SDM_MOJ_DB_PORT', _ops_db_port),
        'CONN_MAX_AGE': _CONN_MAX_AGE,
        'OPTIONS': dict(_db_odbc_options),
    },
}

SDM_MOJ_DB_ALIAS = os.environ.get('SDM_MOJ_DB_ALIAS', 'sdm_moj')
TAN_SFTP_ONLY = os.environ.get('TAN_SFTP_ONLY', '1').strip().lower() in ('1', 'true', 'yes', 'on')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'services.validators.ComplexPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]

LANGUAGE_CODE = 'fa-ir'
TIME_ZONE = 'Asia/Tehran'
USE_I18N = True
USE_TZ = False  # SQL Server — naive local times (Tehran)

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

STATIC_URL = '/app/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static'),
    os.path.join(BASE_DIR, 'services', 'static'),
]
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFileStorage'

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'unique-snowflake',
        'TIMEOUT': 300,
        'OPTIONS': {'MAX_ENTRIES': 10000},
    }
}

CSRF_COOKIE_PATH = '/'
SESSION_COOKIE_PATH = '/'
CSRF_COOKIE_NAME = 'csrftoken'
CSRF_TRUSTED_ORIGINS = [
    'http://localhost',
    'http://10.19.159.81',
    'http://ics-reports.mci.ir',
    'http://localhost:8081',
    'http://10.19.159.81:8081',
    'http://ics-reports.mci.ir:8081',
    'http://localhost:8090',
    'http://10.19.159.81:8090',
    'http://ics-reports.mci.ir:8090',
    'https://localhost',
    'https://10.19.159.81',
    'https://ics-reports.mci.ir',
]
_extra_csrf = os.environ.get('CSRF_TRUSTED_ORIGINS', '').strip()
if _extra_csrf:
    CSRF_TRUSTED_ORIGINS.extend(
        o.strip() for o in _extra_csrf.split(',') if o.strip()
    )

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
# Site is HTTP on the LAN (no TLS terminator guaranteeing https) — HSTS causes client pain.
SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '0'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'

SESSION_COOKIE_SECURE = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = 3600
SESSION_COOKIE_DOMAIN = None
# False: only write django_session when something actually changed (major TTFB win).
SESSION_SAVE_EVERY_REQUEST = False
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_IDLE_TIMEOUT_SECONDS = int(os.environ.get('SESSION_IDLE_TIMEOUT_SECONDS', '3600'))
SESSION_KEEPALIVE_INTERVAL_SECONDS = int(os.environ.get('SESSION_KEEPALIVE_INTERVAL_SECONDS', '600'))

SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ARR often sends Host=127.0.0.1:8081 and a messy X-Forwarded-Host.
# Default OFF avoids Django HTTP 400 (Invalid HTTP_HOST) behind IIS proxy.
# Turn on only if ARR "Preserve client host header" is enabled AND headers are clean:
#   set USE_X_FORWARDED_HOST=1
USE_X_FORWARDED_HOST = os.environ.get('USE_X_FORWARDED_HOST', '0').strip().lower() in (
    '1', 'true', 'yes', 'on',
)
USE_X_FORWARDED_PORT = os.environ.get('USE_X_FORWARDED_PORT', '0').strip().lower() in (
    '1', 'true', 'yes', 'on',
)
# Only honor this when the proxy actually sets X-Forwarded-Proto.
SECURE_PROXY_SSL_HEADER = None
if os.environ.get('TRUST_X_FORWARDED_PROTO', '0').strip().lower() in ('1', 'true', 'yes', 'on'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

FORCE_SCRIPT_NAME = '/app'

LOGIN_URL = '/app/login/'
LOGIN_REDIRECT_URL = '/app/services/'
LOGOUT_REDIRECT_URL = '/app/login/'

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{levelname}] {asctime} | {name} | {module} | {funcName} | Line {lineno} | {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
        'detailed': {
            '()': 'services.log_formatters.DetailedFormatter',
            'format': '[{levelname}] {asctime} | {name} | {module} | {funcName} | Line {lineno} | {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
        'simple': {
            'format': '[{levelname}] {asctime} | {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
        'error_detail': {
            '()': 'services.log_formatters.ErrorDetailFormatter',
            'format': '[{levelname}] {asctime} | {name} | {module} | {funcName} | Line {lineno} | {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
    },
    'filters': {
        'require_debug_false': {
            '()': 'django.utils.log.RequireDebugFalse',
        },
    },
    'handlers': {
        'error_file': {
            'level': 'ERROR',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'error.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 10,
            'formatter': 'error_detail',
            'encoding': 'utf-8',
            'delay': True,
        },
        'warning_file': {
            'level': 'WARNING',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'warning.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 10,
            'formatter': 'detailed',
            'encoding': 'utf-8',
            'delay': True,
        },
        'info_file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'info.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 10,
            'formatter': 'detailed',
            'encoding': 'utf-8',
            'delay': True,
        },
        'debug_file': {
            'level': 'DEBUG',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'debug.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 5,
            'formatter': 'verbose',
            'encoding': 'utf-8',
            'delay': True,
        },
        'security_file': {
            'level': 'WARNING',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'security.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 20,
            'formatter': 'detailed',
            'encoding': 'utf-8',
            'delay': True,
        },
        'activity_file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'activity.log'),
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 15,
            'formatter': 'detailed',
            'encoding': 'utf-8',
            'delay': True,
        },
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
    },
    'loggers': {
        'services': {
            'handlers': ['error_file', 'warning_file', 'info_file', 'activity_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'services.views': {
            'handlers': ['error_file', 'warning_file', 'info_file', 'activity_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'services.middleware': {
            'handlers': ['security_file', 'warning_file', 'console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django': {
            'handlers': ['error_file', 'warning_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['error_file', 'security_file', 'console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.server': {
            'handlers': ['error_file', 'console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.template': {
            'handlers': ['error_file', 'console'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.db.backends': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'waitress.queue': {
            'handlers': ['error_file'],
            'level': 'ERROR',
            'propagate': False,
        },
        'waitress': {
            'handlers': ['info_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
    'root': {
        'handlers': ['error_file', 'warning_file', 'info_file', 'console'],
        'level': 'INFO',
    },
}

LOGS_DIR = os.path.join(BASE_DIR, 'logs')
if not os.path.exists(LOGS_DIR):
    os.makedirs(LOGS_DIR)

# --- Data Cleansing + TAN SFTP pipeline (Browse / Publish inbox / relational tables) ---
_DATA_CLEANSING_ROOT = os.environ.get('DATA_CLEANSING_ROOT', '').strip()
if _DATA_CLEANSING_ROOT:
    DATA_CLEANSING_ROOT = Path(_DATA_CLEANSING_ROOT)
else:
    # Prefer the tree that actually has sftp_inbox CSVs or pipeline_staging (not an empty folder).
    _dc_candidates = (
        BASE_DIR.parent / 'DataCleansing',
        BASE_DIR.parent.parent / 'DataCleansing',
    )

    def _data_cleansing_root_score(path: Path) -> int:
        if not path.is_dir():
            return -1
        score = 0
        inbox = path / 'Data' / 'sftp_inbox'
        if inbox.is_dir():
            score += sum(1 for _ in inbox.glob('*.csv')) * 3
        staging_runs = path / 'pipeline_staging' / 'runs'
        if staging_runs.is_dir():
            score += 15
            score += sum(1 for _ in staging_runs.glob('*/*.csv'))
        if (path / 'pipeline_staging').is_dir():
            score += 5
        return score

    _scored = [(p.resolve(), _data_cleansing_root_score(p.resolve())) for p in _dc_candidates]
    _best = max(_scored, key=lambda item: item[1])
    if _best[1] >= 0:
        DATA_CLEANSING_ROOT = _best[0]
    else:
        # Legacy ops default (same as before): C:\NewProject\DataCleansing
        DATA_CLEANSING_ROOT = (BASE_DIR.parent.parent / 'DataCleansing').resolve()

TAN_SFTP_USE_RELATIONAL_TABLES = os.environ.get('TAN_SFTP_USE_RELATIONAL_TABLES', '1') == '1'
TAN_SFTP_KEEP_RAW_JSON = os.environ.get('TAN_SFTP_KEEP_RAW_JSON', '0') == '1'
TAN_SFTP_TABLE_PREFIX = os.environ.get('TAN_SFTP_TABLE_PREFIX', 'tan_sftp_')

# Prefer an explicit ops path; otherwise pipeline uses BASE_DIR/var/tan_pipeline_staging.
TAN_PIPELINE_STAGING_ROOT = os.environ.get('TAN_PIPELINE_STAGING_ROOT', '').strip() or None
TAN_DATA_CLEANSING_INBOX = os.environ.get('TAN_DATA_CLEANSING_INBOX', '').strip() or None
TAN_PIPELINE_DATASTORE_MODE = os.environ.get('TAN_PIPELINE_DATASTORE_MODE', 'chunked_sql')
TAN_PIPELINE_DATASTORE_CHUNK_ROWS = int(os.environ.get('TAN_PIPELINE_DATASTORE_CHUNK_ROWS', '25000'))
TAN_PIPELINE_DEFER_SIZE_MB = int(os.environ.get('TAN_PIPELINE_DEFER_SIZE_MB', '512'))
TAN_SFTP_ALLOW_LOCAL_SOURCE = os.environ.get('TAN_SFTP_ALLOW_LOCAL_SOURCE', '0').strip().lower() in (
    '1', 'true', 'yes', 'on',
)

# SQL Server log maintenance — path on the SQL Server host (10.19.159.82, DB WF).
# Prefer F:\BackupWF (create this folder on host 82). Avoid F:\Backup\WF (often missing)
# and D:\MSSQL\Data (often full — OS error 112).
WF_LOG_BACKUP_DISK_PATH = os.environ.get(
    'WF_LOG_BACKUP_DISK_PATH',
    r'F:\BackupWF\WF_log_emergency.trn',
)
WF_LOG_LOGICAL_NAME = os.environ.get('WF_LOG_LOGICAL_NAME', '').strip()

WF_DATA_BACKUP_DISK_PATH = os.environ.get(
    'WF_DATA_BACKUP_DISK_PATH',
    r'F:\BackupWF\WF_full_backup.bak',
)
WF_DATA_LOGICAL_NAME = os.environ.get('WF_DATA_LOGICAL_NAME', '').strip()
