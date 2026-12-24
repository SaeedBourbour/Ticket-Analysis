"""Optional SQL destination for Ticket Analysis New SFTP upserts.

When TicketAnalysisNewConfig.dest_db_* is filled, relational upserts use the
``tan_dest`` Django DB alias. When empty, Django DATABASES['default'] is used
(typical ops: same WF catalog as the app).
"""
from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.db import connections

logger = logging.getLogger(__name__)

TAN_DEST_ALIAS = 'tan_dest'


def dest_db_configured(config) -> bool:
    host = (getattr(config, 'dest_db_host', '') or '').strip()
    name = (getattr(config, 'dest_db_name', '') or '').strip()
    user = (getattr(config, 'dest_db_user', '') or '').strip()
    return bool(host and name and user)


def _odbc_options() -> dict[str, Any]:
    default_opts = dict(settings.DATABASES.get('default', {}).get('OPTIONS') or {})
    default_opts.setdefault('driver', 'ODBC Driver 17 for SQL Server')
    default_opts.setdefault('unicode_results', True)
    return default_opts


def build_dest_db_settings(config) -> dict[str, Any]:
    port = int(getattr(config, 'dest_db_port', 0) or 1433)
    password = (getattr(config, 'dest_db_password', '') or '').strip()
    # Django rejects a non-None per-DB TIME_ZONE when USE_TZ is False
    # (ops/settings.py keep USE_TZ=False for naive Tehran SQL times).
    time_zone = getattr(settings, 'TIME_ZONE', None) if getattr(settings, 'USE_TZ', False) else None
    return {
        'ENGINE': 'mssql',
        'NAME': (getattr(config, 'dest_db_name', '') or 'WF').strip(),
        'USER': (getattr(config, 'dest_db_user', '') or '').strip(),
        'PASSWORD': password,
        'HOST': (getattr(config, 'dest_db_host', '') or '').strip(),
        'PORT': str(port) if port else '',
        'OPTIONS': _odbc_options(),
        'CONN_MAX_AGE': 0,
        'AUTOCOMMIT': True,
        'ATOMIC_REQUESTS': False,
        'TIME_ZONE': time_zone,
        'CONN_HEALTH_CHECKS': False,
    }


def ensure_tan_dest_db(config=None) -> str:
    """Register/refresh ``tan_dest`` when config has destination credentials.

    Returns the alias to use for data writes: ``tan_dest`` or ``default``.
    """
    if config is None:
        from .ticket_analysis_new_source import get_or_create_ta_new_config

        config = get_or_create_ta_new_config()
    if not dest_db_configured(config):
        return 'default'
    if not (getattr(config, 'dest_db_password', '') or '').strip():
        # Username/host set but password cleared and never saved — fall back.
        logger.warning('TAN dest DB user/host set but password empty; using default DB')
        return 'default'
    settings_dict = build_dest_db_settings(config)
    connections.databases[TAN_DEST_ALIAS] = settings_dict
    # Drop cached connection so new credentials take effect immediately.
    try:
        connections[TAN_DEST_ALIAS].close()
    except Exception:
        pass
    return TAN_DEST_ALIAS


def get_tan_data_connection(config=None):
    """Connection used for tan_sftp_* DDL/DML (and optional view deploy)."""
    alias = ensure_tan_dest_db(config)
    return connections[alias]


def test_dest_db_connection(config) -> dict[str, Any]:
    """Open dest SQL and run a trivial query. Does not persist anything."""
    if not dest_db_configured(config):
        # Report default DB identity for transparency.
        conn = connections['default']
        with conn.cursor() as cur:
            cur.execute('SELECT DB_NAME(), @@SERVERNAME')
            db_name, server = cur.fetchone()
        return {
            'success': True,
            'using_default': True,
            'message': f'Using app default SQL: server={server} database={db_name}',
            'server': server,
            'database': db_name,
        }
    if not (getattr(config, 'dest_db_password', '') or '').strip():
        raise ValueError('Destination DB password is required to test the connection.')
    alias = ensure_tan_dest_db(config)
    conn = connections[alias]
    with conn.cursor() as cur:
        cur.execute('SELECT DB_NAME(), @@SERVERNAME, SUSER_SNAME()')
        db_name, server, login = cur.fetchone()
    return {
        'success': True,
        'using_default': False,
        'message': f'Connected as {login} to {server} / {db_name}',
        'server': server,
        'database': db_name,
        'login': login,
    }
