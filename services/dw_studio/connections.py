"""Dynamic DW destination connection profiles."""
from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.db import connections
from django.utils import timezone

from services.models import DwConnectionProfile

logger = logging.getLogger(__name__)

DW_ALIAS_PREFIX = 'dw_studio_'


def _odbc_options(extra: dict | None = None) -> dict[str, Any]:
    default_opts = dict(settings.DATABASES.get('default', {}).get('OPTIONS') or {})
    default_opts.setdefault('driver', 'ODBC Driver 17 for SQL Server')
    default_opts.setdefault('unicode_results', True)
    if extra:
        default_opts.update(extra)
    return default_opts


def build_settings(profile: DwConnectionProfile) -> dict[str, Any]:
    port = int(profile.port or 1433)
    time_zone = getattr(settings, 'TIME_ZONE', None) if getattr(settings, 'USE_TZ', False) else None
    extra = profile.options_json if isinstance(profile.options_json, dict) else {}
    return {
        'ENGINE': 'mssql',
        'NAME': (profile.database or '').strip(),
        'USER': (profile.username or '').strip(),
        'PASSWORD': (profile.password or '').strip(),
        'HOST': (profile.host or '').strip(),
        'PORT': str(port) if port else '',
        'OPTIONS': _odbc_options(extra.get('odbc') if isinstance(extra.get('odbc'), dict) else None),
        'CONN_MAX_AGE': 0,
        'AUTOCOMMIT': True,
        'ATOMIC_REQUESTS': False,
        'TIME_ZONE': time_zone,
        'CONN_HEALTH_CHECKS': False,
    }


def alias_for(profile: DwConnectionProfile) -> str:
    return f'{DW_ALIAS_PREFIX}{int(profile.pk)}'


def ensure_dw_connection(profile: DwConnectionProfile) -> str:
    if not (profile.password or '').strip():
        raise ValueError('DW password is required to connect.')
    alias = alias_for(profile)
    connections.databases[alias] = build_settings(profile)
    try:
        connections[alias].close()
    except Exception:
        pass
    return alias


def get_dw_connection(profile: DwConnectionProfile):
    alias = ensure_dw_connection(profile)
    return connections[alias]


def test_profile_connection(profile: DwConnectionProfile) -> dict[str, Any]:
    if not (profile.host or '').strip() or not (profile.database or '').strip():
        raise ValueError('Host and database are required.')
    if not (profile.username or '').strip():
        raise ValueError('Username is required.')
    if not (profile.password or '').strip():
        raise ValueError('Password is required to test the connection.')
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute('SELECT DB_NAME(), @@SERVERNAME, SUSER_SNAME()')
        db_name, server, login = cur.fetchone()
    msg = f'Connected as {login} to {server} / {db_name}'
    profile.last_test_ok = True
    profile.last_test_message = msg[:1000]
    profile.last_tested_at = timezone.now()
    profile.save(update_fields=['last_test_ok', 'last_test_message', 'last_tested_at', 'updated_at'])
    return {
        'success': True,
        'message': msg,
        'server': server,
        'database': db_name,
        'login': login,
    }


def serialize_profile(p: DwConnectionProfile, *, include_secret_hint: bool = True) -> dict[str, Any]:
    return {
        'id': p.pk,
        'name': p.name,
        'host': p.host,
        'port': p.port,
        'database': p.database,
        'username': p.username,
        'password_set': bool((p.password or '').strip()),
        'password_hint': ('••••••••' if include_secret_hint and (p.password or '').strip() else ''),
        'is_default': bool(p.is_default),
        'last_test_ok': p.last_test_ok,
        'last_test_message': p.last_test_message or '',
        'last_tested_at': p.last_tested_at.isoformat(timespec='minutes') if p.last_tested_at else '',
        'updated_at': p.updated_at.isoformat(timespec='minutes') if p.updated_at else '',
    }


def list_dest_schemas(profile: DwConnectionProfile) -> list[str]:
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT TABLE_SCHEMA
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE'
            ORDER BY TABLE_SCHEMA
            """
        )
        rows = [r[0] for r in cur.fetchall()]
    return rows or ['dbo']


def list_dest_tables(profile: DwConnectionProfile, schema: str = 'dbo') -> list[dict[str, str]]:
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT TABLE_SCHEMA, TABLE_NAME
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME
            """,
            [schema or 'dbo'],
        )
        return [{'schema': r[0], 'table': r[1]} for r in cur.fetchall()]


def list_dest_columns(profile: DwConnectionProfile, schema: str, table: str) -> list[dict[str, Any]]:
    from .security import quote_ident  # noqa: F401 — validate via query params

    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH,
                   NUMERIC_PRECISION, NUMERIC_SCALE, IS_NULLABLE, ORDINAL_POSITION
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            [schema or 'dbo', table],
        )
        out = []
        for name, dtype, char_len, prec, scale, nullable, ord_pos in cur.fetchall():
            type_label = dtype
            if char_len and dtype and dtype.upper() in {'NVARCHAR', 'VARCHAR', 'CHAR', 'NCHAR'}:
                type_label = f'{dtype}({char_len})'
            elif prec is not None and dtype and dtype.upper() in {'DECIMAL', 'NUMERIC'}:
                type_label = f'{dtype}({prec},{scale or 0})'
            out.append({
                'name': name,
                'data_type': dtype,
                'type_label': type_label,
                'nullable': (nullable or '').upper() == 'YES',
                'ordinal': ord_pos,
            })
        return out
