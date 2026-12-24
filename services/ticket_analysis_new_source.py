"""Dynamic repository resolution for Ticket Analysis New (MagicData sources)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from .ticket_analysis_sdm_import import RPT_TABLE_RE, SDM_DB_ALIAS

logger = logging.getLogger(__name__)

TAN_SFTP_SOURCE_ALIAS = 'sftp'


def tan_sftp_only_enabled() -> bool:
    return getattr(settings, 'TAN_SFTP_ONLY', True)


def normalize_ta_new_repository_alias(alias: str) -> str:
    """Return the configured read alias; SFTP-only mode always uses the local import."""
    if tan_sftp_only_enabled():
        return TAN_SFTP_SOURCE_ALIAS
    return (alias or '').strip() or TAN_SFTP_SOURCE_ALIAS

SDM_TABLES_CACHE_TTL = 3600
SDM_COLUMNS_CACHE_TTL = 3600


def _sdm_tables_cache_key(db_alias: str) -> str:
    return f'ta_new:sdm_tables:{db_alias}'


def _sdm_columns_cache_key(db_alias: str, table_name: str) -> str:
    return f'ta_new:sdm_cols:{db_alias}:{table_name}'


def invalidate_ta_new_sdm_metadata_cache(db_alias: str) -> None:
    alias = (db_alias or '').strip()
    if not alias:
        return
    cache.delete(_sdm_tables_cache_key(alias))


@dataclass(frozen=True)
class WorkspaceTableRef:
    table_name: str
    ticket_type: str
    status: str
    kind: str
    db_alias: str
    db_name: str

    @property
    def qualified(self) -> str:
        return f'[dbo].[{self.table_name}]'


def _md_helpers():
    from .views import _md_get_connection, _md_get_db_label, _md_validate_db_alias
    return _md_get_connection, _md_get_db_label, _md_validate_db_alias


def resolve_catalog_name(db_alias: str) -> str:
    alias = (db_alias or '').strip()
    if not alias:
        raise ValueError('Database alias is required.')
    if alias in settings.DATABASES:
        return str(settings.DATABASES[alias].get('NAME') or alias)
    from .models import MagicDataDatabaseSource
    src = MagicDataDatabaseSource.objects.filter(alias=alias, is_active=True).first()
    if src and (src.db_name or '').strip():
        return src.db_name.strip()
    raise ValueError(f"Database alias '{alias}' is not configured.")


def get_or_create_ta_new_config():
    from .models import TicketAnalysisNewConfig
    cfg = TicketAnalysisNewConfig.objects.order_by('-updated_at').first()
    if cfg:
        if tan_sftp_only_enabled() and cfg.source_db_alias != TAN_SFTP_SOURCE_ALIAS:
            cfg.source_db_alias = TAN_SFTP_SOURCE_ALIAS
            cfg.save(update_fields=['source_db_alias', 'updated_at'])
        return cfg
    return TicketAnalysisNewConfig.objects.create(
        source_db_alias=TAN_SFTP_SOURCE_ALIAS if tan_sftp_only_enabled() else (
            getattr(settings, 'SDM_MOJ_DB_ALIAS', SDM_DB_ALIAS)
        ),
    )


def resolve_ta_new_source_alias() -> str:
    if tan_sftp_only_enabled():
        return TAN_SFTP_SOURCE_ALIAS
    cfg = get_or_create_ta_new_config()
    alias = (cfg.source_db_alias or '').strip()
    _, _, validate = _md_helpers()
    if alias and validate(alias):
        return alias
    fallback = getattr(settings, 'SDM_MOJ_DB_ALIAS', SDM_DB_ALIAS)
    if validate(fallback):
        return fallback
    from .views import _md_get_all_database_choices
    all_choices = _md_get_all_database_choices()
    if all_choices:
        return all_choices[0]['alias']
    return fallback


def get_ta_new_source_info() -> dict[str, str]:
    cfg = get_or_create_ta_new_config()
    endpoint = f'{cfg.sftp_host}:{cfg.sftp_port}'
    return {
        # Field names are retained because the existing UI/API consumes them.
        'source_db_alias': 'sftp',
        'source_label': f'SFTP {endpoint}',
        'catalog_name': cfg.sftp_remote_path,
        'source_type': 'sftp',
        'active_batch_id': cfg.active_batch_id,
        'sync_interval_minutes': cfg.sync_interval_minutes,
        'all_tickets_refresh_minutes': getattr(cfg, 'all_tickets_refresh_minutes', 300) or 300,
        'last_all_tickets_refresh_at': (
            cfg.last_all_tickets_refresh_at.isoformat()
            if getattr(cfg, 'last_all_tickets_refresh_at', None)
            else None
        ),
    }


def discover_workspace_rpt_tables(db_alias: str | None = None) -> list[WorkspaceTableRef]:
    if tan_sftp_only_enabled():
        return []
    alias = (db_alias or resolve_ta_new_source_alias()).strip()
    _, _, validate = _md_helpers()
    if not validate(alias):
        return []

    cache_key = _sdm_tables_cache_key(alias)
    cached = cache.get(cache_key)
    if cached is not None:
        db_name = resolve_catalog_name(alias)
        return [
            WorkspaceTableRef(
                table_name=item['table_name'],
                ticket_type=item['ticket_type'],
                status=item['status'],
                kind=item['kind'],
                db_alias=alias,
                db_name=db_name,
            )
            for item in cached
        ]

    db_name = resolve_catalog_name(alias)
    get_conn, _, _ = _md_helpers()
    conn = get_conn(alias)
    refs: list[WorkspaceTableRef] = []
    serializable: list[dict[str, str]] = []
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT TABLE_NAME
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo'
              AND TABLE_NAME LIKE 'RPT[_]%'
            ORDER BY TABLE_NAME
            """
        )
        for (name,) in cursor.fetchall():
            match = RPT_TABLE_RE.match(name or '')
            if match:
                refs.append(WorkspaceTableRef(
                    table_name=name,
                    ticket_type=match.group('ticket_type'),
                    status=match.group('status'),
                    kind=match.group('kind'),
                    db_alias=alias,
                    db_name=db_name,
                ))
                serializable.append({
                    'table_name': name,
                    'ticket_type': match.group('ticket_type'),
                    'status': match.group('status'),
                    'kind': match.group('kind'),
                })
    cache.set(cache_key, serializable, timeout=SDM_TABLES_CACHE_TTL)
    return refs


def get_workspace_table_columns(db_alias: str, table_name: str) -> set[str]:
    if tan_sftp_only_enabled():
        return set()
    get_conn, _, validate = _md_helpers()
    if not validate(db_alias):
        return set()

    cache_key = _sdm_columns_cache_key(db_alias, table_name)
    cached = cache.get(cache_key)
    if cached is not None:
        return set(cached)

    conn = get_conn(db_alias)
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
            """,
            [table_name],
        )
        cols = {str(row[0]) for row in cursor.fetchall()}
    cache.set(cache_key, sorted(cols), timeout=SDM_COLUMNS_CACHE_TTL)
    return cols


def save_ta_new_source_alias(source_db_alias: str, user=None):
    if tan_sftp_only_enabled():
        raise ValueError(
            'Ticket Analysis New فقط از SFTP و batch محلی استفاده می‌کند؛ '
            'اتصال به SDM_Moj غیرفعال است.'
        )
    alias = (source_db_alias or '').strip()
    _, _, validate = _md_helpers()
    if not alias or not validate(alias):
        raise ValueError('منبع دیتابیس انتخاب‌شده معتبر نیست.')
    cfg = get_or_create_ta_new_config()
    cfg.source_db_alias = alias
    cfg.watermark_json = {}
    cfg.last_sync_at = None
    cfg.last_full_sync_at = None
    if user and getattr(user, 'is_authenticated', False):
        cfg.updated_by = user
    cfg.save(update_fields=[
        'source_db_alias', 'watermark_json', 'last_sync_at', 'last_full_sync_at',
        'updated_by', 'updated_at',
    ])
    invalidate_ta_new_sdm_metadata_cache(alias)
    from .ticket_analysis_new_sync import clear_all_snapshots
    clear_all_snapshots()
    return cfg
