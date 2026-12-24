"""
Per-CSV SQL Server tables (DataCleansing-style), dedupe by natural_key + row_hash.

Avoids duplicating full batches in ticket_analysis_new_raw_row (log growth).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Iterable

from django.conf import settings
from django.db import connection as _django_default_connection, transaction
from django.utils import timezone

from .ticket_analysis_new_encoding import normalize_csv_column_name

logger = logging.getLogger(__name__)


def _connection():
    """Prefer configured TAN dest SQL; fall back to Django default."""
    try:
        from .ticket_analysis_new_dest_db import get_tan_data_connection

        return get_tan_data_connection()
    except Exception:
        return _django_default_connection


SURROGATE_ROW_ID = 'tan_row_id'
LEGACY_SURROGATE_ROW_ID = 'id'
META_COLUMNS = frozenset({SURROGATE_ROW_ID, LEGACY_SURROGATE_ROW_ID, 'natural_key', 'row_hash', 'imported_at'})

# Every SFTP CSV must have a relational mirror. Keep this hook for emergency
# exclusions, but the supported production contract has no skipped source.
RELATIONAL_UPSERT_SKIP_SOURCES: frozenset[str] = frozenset()


def skip_relational_upsert(source_file: str) -> bool:
    return source_file in RELATIONAL_UPSERT_SKIP_SOURCES


def use_relational_storage() -> bool:
    return bool(getattr(settings, 'TAN_SFTP_USE_RELATIONAL_TABLES', True))


def keep_raw_json_storage() -> bool:
    return bool(getattr(settings, 'TAN_SFTP_KEEP_RAW_JSON', False))


def table_prefix() -> str:
    return str(getattr(settings, 'TAN_SFTP_TABLE_PREFIX', 'tan_sftp_'))


def canonical_source_csv(source_file: str) -> str:
    """Single canonical name, e.g. NF_SYS_PROCESS.csv (handles .CSV and double .csv)."""
    name = Path((source_file or 'unknown').strip()).name
    stem = name
    while stem.lower().endswith('.csv'):
        stem = stem[:-4]
    # SFTP / export pipelines sometimes append encoding markers
    # (NF_SYS_PROCESS_utf8.csv → NF_SYS_PROCESS.csv).
    while True:
        lowered = stem.lower()
        stripped = False
        for suffix in ('_utf8', '_utf-8', '_utf16', '_utf-16'):
            if lowered.endswith(suffix):
                stem = stem[: -len(suffix)]
                stripped = True
                break
        if not stripped:
            break
    return f'{stem}.csv'


def _stem_table_name(source_file: str) -> str:
    stem = canonical_source_csv(source_file)[:-4]
    return re.sub(r'[^\w]+', '_', stem, flags=re.UNICODE).strip('_')


def default_source_table_name(source_file: str) -> str:
    """Auto name: NF_SYS_PROCESS.csv → tan_sftp_NF_SYS_PROCESS."""
    return f'{table_prefix()}{_stem_table_name(source_file)}'


def source_table_name(source_file: str) -> str:
    """Resolve dbo table for a CSV; honours TicketAnalysisNewConfig.csv_table_map."""
    canonical = canonical_source_csv(source_file)
    try:
        from .ticket_analysis_new_source import get_or_create_ta_new_config

        cfg = get_or_create_ta_new_config()
        mapping = getattr(cfg, 'csv_table_map', None) or {}
        if isinstance(mapping, dict):
            raw = (
                mapping.get(canonical)
                or mapping.get(canonical.casefold())
                or mapping.get(Path(canonical).name)
                or ''
            )
            override = str(raw or '').strip()
            if override:
                cleaned = (
                    override.replace('[', '')
                    .replace(']', '')
                    .replace('dbo.', '')
                    .replace('DBO.', '')
                    .strip()
                )
                safe = _validated_object_name(cleaned)
                if safe:
                    return safe
    except Exception:
        pass
    return default_source_table_name(source_file)


def _validated_object_name(name: str) -> str | None:
    """SQL Server object names we interpolate into DDL (not bind as params)."""
    text = (name or '').strip()
    if not text or not re.fullmatch(r'[A-Za-z0-9_]+', text):
        return None
    return text


_OBJECT_EXISTS_CACHE: dict[str, tuple[float, bool]] = {}
_OBJECT_EXISTS_TTL = 300.0  # seconds


def _object_exists_dbo(name: str) -> bool:
    """User table, view, or synonym on dbo (ops WF often exposes NF_SYS_* as views)."""
    import time

    safe = _validated_object_name(name)
    if not safe:
        return False
    cached = _OBJECT_EXISTS_CACHE.get(safe)
    now = time.time()
    if cached and (now - cached[0]) < _OBJECT_EXISTS_TTL:
        return cached[1]
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM sys.objects o
            INNER JOIN sys.schemas s ON s.schema_id = o.schema_id
            WHERE s.name = N'dbo'
              AND o.name = %s
              AND o.type IN (N'U', N'V', N'SN')
            """,
            [safe],
        )
        exists = cur.fetchone() is not None
    _OBJECT_EXISTS_CACHE[safe] = (now, exists)
    return exists


def _table_exists(table: str) -> bool:
    return _object_exists_dbo(table)


def _storage_candidates(source_file: str) -> list[str]:
    """Names to probe on WF: tan_sftp_* mirror first, then native SDM table name."""
    stem = _stem_table_name(source_file)
    prefix = table_prefix()
    out: list[str] = []

    def add(item: str) -> None:
        if item and item not in out:
            out.append(item)

    if prefix:
        add(f'{prefix}{stem}')
    add(stem)
    return out


def existing_storage_table(source_file: str) -> str | None:
    for candidate in _storage_candidates(source_file):
        if _object_exists_dbo(candidate):
            return candidate
    return None


def resolve_storage_table(source_file: str) -> str:
    """
    Table used for reads. Prefer configured prefix; if empty/missing, use native
    dbo.TBL_WF* / NF_SYS_PROCESS names already on WF (ops SSMS layout).
    """
    found = existing_storage_table(source_file)
    if found:
        return found
    return _storage_candidates(source_file)[0]


def list_wf_tan_storage_objects(*, limit: int = 80) -> list[str]:
    """dbo objects related to Ticket Analysis SFTP / SDM (for deploy diagnostics)."""
    if _connection().vendor != 'microsoft':
        return []
    with _connection().cursor() as cur:
        cur.execute(
            f"""
            SELECT TOP ({int(limit)}) o.name
            FROM sys.objects o
            INNER JOIN sys.schemas s ON s.schema_id = o.schema_id
            WHERE s.name = N'dbo'
              AND o.type IN (N'U', N'V', N'SN')
              AND (
                  o.name LIKE N'tan_sftp_%'
                  OR o.name LIKE N'TBL_WF%%_DATASOURCE'
                  OR o.name LIKE N'NF_SYS_PROCESS%'
              )
            ORDER BY o.name
            """,
        )
        return [str(row[0]) for row in cur.fetchall()]


def normalize_source_key(source_file: str) -> str:
    return canonical_source_csv(source_file)[:-4]


def _sanitize_sql_name(name: str) -> str:
    """Non-word chars → `_` (must match what sql_ident brackets)."""
    return re.sub(r'[^\w]', '_', (name or '').strip())[:128] or 'col'


def sql_ident(name: str) -> str:
    return f'[{_sanitize_sql_name(name)}]'


def physical_column_name(header: str) -> str:
    """
    SQL Server treats [id] and [ID] as the same column — CSV ``ID`` must not
    collide with the surrogate identity key.

    Physical names are always sanitized the same way as ``sql_ident`` so
    ``i.ID`` / ``i_ID`` collapse to one column and COL_LENGTH checks match ADD.
    """
    logical = normalize_csv_column_name(header)
    if not logical:
        return logical
    folded = logical.casefold()
    if folded == 'id':
        return '_csv_ID'
    if folded in {m.casefold() for m in META_COLUMNS}:
        return f'_csv_{_sanitize_sql_name(logical)}'
    return _sanitize_sql_name(logical)


def unique_logical_headers(headers: Iterable[str]) -> list[str]:
    """
    Keep first occurrence of each physical SQL column (casefold).

    Prevents SQL 2705 when CSV headers collide after sanitization
    (duplicate ``i_ID``, ``i.ID`` vs ``i_ID``, case twins, etc.).
    """
    seen: set[str] = set()
    out: list[str] = []
    meta_fold = {m.casefold() for m in META_COLUMNS}
    for header in headers:
        logical = normalize_csv_column_name(header)
        if not logical:
            continue
        if logical.casefold() in meta_fold:
            continue
        phys = physical_column_name(logical)
        key = (phys or '').casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(logical)
    return out


def logical_column_name(physical: str) -> str:
    if physical == '_csv_ID':
        return 'ID'
    if physical.startswith('_csv_'):
        return physical[5:]
    return physical


def _require_sql_server() -> None:
    if _connection().vendor != 'microsoft':
        raise RuntimeError('Relational SFTP storage requires SQL Server (WF database).')


def _table_surrogate_column(table: str) -> str:
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON c.object_id = t.object_id
            WHERE t.name = %s AND c.is_identity = 1
            """,
            [table],
        )
        row = cur.fetchone()
    return str(row[0]) if row else SURROGATE_ROW_ID


def _identity_column_names(table: str) -> set[str]:
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON c.object_id = t.object_id
            WHERE t.name = %s AND c.is_identity = 1
            """,
            [table],
        )
        return {str(r[0]).casefold() for r in cur.fetchall()}


def _table_column_meta(table: str) -> list[tuple[str, bool]]:
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name, c.is_identity
            FROM sys.columns c
            INNER JOIN sys.tables t ON c.object_id = t.object_id
            WHERE t.name = %s
            ORDER BY c.column_id
            """,
            [table],
        )
        return [(str(r[0]), bool(r[1])) for r in cur.fetchall()]


def _table_needs_recreate_for_surrogate(table: str) -> bool:
    """
    Legacy ops tables used IDENTITY on [ID] instead of tan_row_id + [_csv_ID].
    Inserts then fail with IDENTITY_INSERT or missing [_csv_ID].
    """
    meta = _table_column_meta(table)
    if not meta:
        return False
    names = {name.casefold(): is_id for name, is_id in meta}
    if 'natural_key' not in names or 'row_hash' not in names:
        return True
    if SURROGATE_ROW_ID.casefold() in names:
        return False
    if names.get('id') and names['id']:
        return True
    return False


def _drop_relational_table(table: str) -> None:
    safe = _validated_object_name(table)
    if not safe:
        return
    with _connection().cursor() as cur:
        cur.execute(f'DROP TABLE IF EXISTS dbo.[{safe}]')


def recreate_relational_table(source_file: str, logical_headers: list[str]) -> str:
    table = source_table_name(source_file)
    _drop_relational_table(table)
    return ensure_source_table(source_file, logical_headers)


def _ensure_csv_id_column(table: str) -> None:
    """CSV ``ID`` is stored in [_csv_ID]; add it when missing on older tables."""
    meta = _table_column_meta(table)
    if any(name == '_csv_ID' for name, _ in meta):
        return
    if not any(name.casefold() == 'id' and is_id for name, is_id in meta):
        # No identity ID — still add _csv_ID if we will map CSV ID here.
        pass
    qtable = sql_ident(table)
    with _connection().cursor() as cur:
        cur.execute(f'ALTER TABLE dbo.{qtable} ADD [_csv_ID] NVARCHAR(256) NULL')


def _payload_sql_type(logical: str) -> str:
    """Bound join/filter columns; retain MAX for free-form SDM payload fields."""
    upper = (logical or '').upper()
    if upper in {
        'PROCESSID', 'PARENTID', 'USER_ID', 'GROUP_ID', 'FIELDID',
        'FORMID', 'BUSINESSMODELID', 'WORKITEMID', 'STEPID',
        'TRANSITIONID', 'OPERATORID', 'CREATORID', 'PROJECT_ID',
        'DATASTORE_ID',
    }:
        return 'NVARCHAR(256)'
    if upper in {'ORDERID', 'CUSTOMORDERID'}:
        return 'NVARCHAR(128)'
    if upper in {
        'PROCESSSTATUS', 'BUSINESSSTATUS', 'FIELDTYPE', 'INACTIVE',
        'JUMPED', 'SAVEORSUBMIT',
    }:
        return 'NVARCHAR(128)'
    if upper.endswith('TIME') or upper.endswith('_DATE') or upper == 'CREATE_DATE':
        return 'NVARCHAR(64)'
    return 'NVARCHAR(MAX)'


def _ensure_page_compression(table: str) -> None:
    """PAGE-compress the table and its indexes once.

    Compressed rows take less disk and write less transaction log on the next
    5-hour upsert. Already compressed indexes are left untouched.
    """
    safe = _validated_object_name(table)
    if not safe:
        return
    qtable = sql_ident(safe)
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT i.index_id, i.name, p.data_compression
            FROM sys.indexes i
            INNER JOIN sys.partitions p
                ON p.object_id = i.object_id AND p.index_id = i.index_id
            WHERE i.object_id = OBJECT_ID(%s)
              AND i.index_id > 0
              AND p.data_compression <> 2
            """,
            [f'dbo.{safe}'],
        )
        pending = [(int(index_id), name) for index_id, name, _compression in cur.fetchall()]
        for index_id, name in pending:
            try:
                if index_id == 1:
                    cur.execute(
                        f'ALTER TABLE dbo.{qtable} REBUILD WITH (DATA_COMPRESSION = PAGE)'
                    )
                elif name:
                    cur.execute(
                        f'ALTER INDEX {sql_ident(str(name))} ON dbo.{qtable} '
                        f'REBUILD WITH (DATA_COMPRESSION = PAGE)'
                    )
            except Exception:
                logger.warning('PAGE compression skipped for dbo.%s', safe, exc_info=True)
                return


def _ensure_join_indexes(table: str) -> None:
    """Index bounded relational JOIN keys when the physical CSV exposes them."""
    qtable = sql_ident(table)
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name, c.max_length
            FROM sys.columns c
            INNER JOIN sys.tables t ON t.object_id = c.object_id
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name = %s
            """,
            [table],
        )
        columns = {str(name).casefold(): (str(name), int(length)) for name, length in cur.fetchall()}
        for logical, suffix in (('processid', 'process'), ('orderid', 'order')):
            item = columns.get(logical)
            if not item:
                continue
            physical, max_length = item
            # NVARCHAR(MAX) has max_length=-1 and cannot be an index key.
            if max_length < 1 or max_length > 900:
                continue
            index_name = f'IX_{table}_{suffix}'[:128]
            cur.execute(
                f"""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{table}')
                      AND name = N'{index_name}'
                )
                CREATE INDEX {sql_ident(index_name)}
                    ON dbo.{qtable} ({sql_ident(physical)})
                """
            )
        process = columns.get('processid')
        for logical, suffix in (('user_id', 'process_user'), ('group_id', 'process_group'), ('orderid', 'process_order')):
            other = columns.get(logical)
            if not process or not other:
                continue
            if process[1] < 1 or process[1] > 900 or other[1] < 1 or other[1] > 900:
                continue
            index_name = f'IX_{table}_{suffix}'[:128]
            cur.execute(
                f"""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{table}')
                      AND name = N'{index_name}'
                )
                CREATE INDEX {sql_ident(index_name)}
                    ON dbo.{qtable} ({sql_ident(process[0])}, {sql_ident(other[0])})
                """
            )


def _ensure_physical_columns(table: str, logical_headers: list[str]) -> None:
    """Add CSV columns using physical names (never bind CSV ID → identity id)."""
    qtable = sql_ident(table)
    headers = unique_logical_headers(logical_headers)
    with _connection().cursor() as cur:
        for logical in headers:
            physical = physical_column_name(logical)
            if not physical:
                continue
            sql_type = _payload_sql_type(logical)
            try:
                cur.execute(
                    f"""
                    IF COL_LENGTH(N'dbo.{table}', %s) IS NULL
                        ALTER TABLE dbo.{qtable} ADD {sql_ident(physical)} {sql_type} NULL
                    """,
                    [physical[:128]],
                )
            except Exception as exc:
                # SQL 2705 / already-exists: duplicate physical name after sanitize
                msg = str(exc)
                if '2705' in msg or 'specified more than once' in msg.casefold() or 'already an object' in msg.casefold():
                    logger.warning(
                        'Skip duplicate/existing column %s on dbo.%s: %s',
                        physical,
                        table,
                        msg[:200],
                    )
                    continue
                raise
    if any(normalize_csv_column_name(h).casefold() == 'id' for h in headers):
        _ensure_csv_id_column(table)
    _ensure_join_indexes(table)
    _ensure_page_compression(table)


def _load_required_headers() -> dict[str, set[str]]:
    from .ticket_analysis_new_import import REQUIRED_HEADERS as RH

    return RH


def repair_legacy_identity_header_tables(
    source_files: Iterable[str] | None = None,
) -> list[str]:
    _require_sql_server()
    rh = _load_required_headers()
    from .ticket_analysis_new_import import SOURCE_ORDER

    repaired: list[str] = []
    files = list(source_files or SOURCE_ORDER)
    for source_file in files:
        table = source_table_name(source_file)
        headers = sorted(rh.get(source_file, set()) or {'ID'})
        if skip_relational_upsert(source_file) and _table_exists(table):
            if _table_needs_recreate_for_surrogate(table):
                logger.info('Dropping legacy optional table dbo.%s (%s)', table, source_file)
                _drop_relational_table(table)
                repaired.append(table)
            continue
        if not _table_exists(table):
            continue
        if _table_needs_recreate_for_surrogate(table):
            recreate_relational_table(source_file, list(headers))
            repaired.append(table)
            logger.info('Recreated legacy relational table dbo.%s', table)
            continue
        before = set(_list_physical_data_columns(table))
        _ensure_physical_columns(table, list(headers))
        after = set(_list_physical_data_columns(table))
        if after != before:
            repaired.append(table)
            logger.info('Repaired TAN relational columns on dbo.%s', table)
    return repaired


def dbo_table_column_map(table: str) -> dict[str, str]:
    """Map casefold column name → physical name on dbo.{table}."""
    if not table or _connection().vendor != 'microsoft':
        return {}
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON c.object_id = t.object_id
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name = %s
            ORDER BY c.column_id
            """,
            [table],
        )
        names = [str(row[0]) for row in cur.fetchall()]
    return {name.casefold(): name for name in names}


def resolve_sql_column_names(table: str, logical_names: Iterable[str]) -> tuple[str, ...]:
    """Keep only logical/physical columns that exist on the WF table."""
    colmap = dbo_table_column_map(table)
    if not colmap:
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for logical in logical_names:
        for candidate in (logical, physical_column_name(logical)):
            key = (candidate or '').casefold()
            if key not in colmap:
                continue
            phys = colmap[key]
            if phys in seen:
                break
            out.append(phys)
            seen.add(phys)
            break
    return tuple(out)


def infer_title_columns_from_table(table: str) -> tuple[str, ...]:
    """Pick title/description columns present on dbo.{table} (ops schema drift)."""
    colmap = dbo_table_column_map(table)
    if not colmap:
        return ()
    ranked: list[tuple[int, str]] = []
    for phys in colmap.values():
        u = phys.upper()
        if u.endswith('TITLE_') or u.endswith('_TITLE'):
            ranked.append((0, phys))
        elif 'TITLE' in u and 'SUBTITLE' not in u:
            ranked.append((1, phys))
        elif 'DESCRIPTION' in u or u.endswith('DECRIPTION_') or 'DECRIPTION_' in u:
            ranked.append((2, phys))
    ranked.sort(key=lambda item: (item[0], item[1].casefold()))
    seen: set[str] = set()
    out: list[str] = []
    for _, name in ranked:
        if name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= 8:
            break
    return tuple(out)


def effective_title_columns(table: str, configured: Iterable[str]) -> tuple[str, ...]:
    resolved = resolve_sql_column_names(table, configured)
    if resolved:
        return resolved
    return infer_title_columns_from_table(table)


def _list_physical_data_columns(table: str) -> list[str]:
    with _connection().cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON c.object_id = t.object_id
            WHERE t.name = %s
              AND c.is_identity = 0
              AND c.name NOT IN ('natural_key', 'row_hash', 'imported_at')
            ORDER BY c.column_id
            """,
            [table],
        )
        return [str(r[0]) for r in cur.fetchall()]


def ensure_source_table(source_file: str, headers: list[str]) -> str:
    _require_sql_server()
    table = source_table_name(source_file)
    if not re.fullmatch(r'[A-Za-z0-9_]+', table):
        raise ValueError(f'unsafe table name: {table}')
    qtable = sql_ident(table)
    with _connection().cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NULL
            CREATE TABLE dbo.{qtable} (
                [{SURROGATE_ROW_ID}] BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
                [natural_key] NVARCHAR(512) NOT NULL,
                [row_hash] CHAR(64) NOT NULL,
                [imported_at] DATETIME2 NOT NULL CONSTRAINT DF_{table}_imp DEFAULT SYSUTCDATETIME(),
                CONSTRAINT UQ_{table}_nk UNIQUE ([natural_key])
            ) WITH (DATA_COMPRESSION = PAGE)
            """
        )
    _ensure_physical_columns(table, headers)
    return table


def ensure_source_schemas(
    sources: Iterable[tuple[str, list[str]]],
) -> dict[str, dict[str, Any]]:
    """Create/extend one relational WF table for every discovered CSV.

    This runs before checksum short-circuiting and before deferred file
    processing, so an unchanged or chunked source still has a queryable table.
    """
    _require_sql_server()
    results: dict[str, dict[str, Any]] = {}
    for source_file, headers in sources:
        canonical = canonical_source_csv(source_file)
        logical_headers = unique_logical_headers(headers)
        try:
            table = ensure_source_table(canonical, logical_headers)
            results[canonical] = {
                'ok': True,
                'table': table,
                'columns': len(logical_headers),
            }
        except Exception as exc:
            logger.exception('Could not bootstrap relational schema for %s', canonical)
            results[canonical] = {
                'ok': False,
                'table': source_table_name(canonical),
                'columns': len(logical_headers),
                'error': str(exc)[:500],
            }
    failed = {name: item for name, item in results.items() if not item.get('ok')}
    if failed:
        summary = '; '.join(f'{name}: {item.get("error")}' for name, item in failed.items())
        raise RuntimeError(f'TAN relational schema bootstrap failed: {summary}')
    return results


def upsert_rows(
    source_file: str,
    headers: list[str],
    rows: Iterable[tuple[str, str, dict[str, str]]],
    *,
    chunk_size: int = 100,
) -> tuple[int, int]:
    """
    Upsert (natural_key, row_hash, payload) rows.
    Returns (inserted_or_updated, skipped_unchanged).
    """
    _require_sql_server()
    if skip_relational_upsert(source_file):
        return 0, 0

    logical_headers = unique_logical_headers(headers)
    table_name = source_table_name(source_file)
    if _table_exists(table_name) and _table_needs_recreate_for_surrogate(table_name):
        recreate_relational_table(source_file, logical_headers)
    table = ensure_source_table(source_file, logical_headers)
    qtable = sql_ident(table)
    identity_fold = _identity_column_names(table)
    existing_phys = {c.casefold() for c in _list_physical_data_columns(table)}
    col_pairs: list[tuple[str, str]] = []
    for logical in logical_headers:
        physical = physical_column_name(logical)
        if physical.casefold() in identity_fold:
            logger.warning(
                'Skip column %s (%s) on %s — matches identity column',
                logical,
                physical,
                table,
            )
            continue
        if physical.casefold() not in existing_phys:
            _ensure_physical_columns(table, [logical])
            existing_phys = {c.casefold() for c in _list_physical_data_columns(table)}
        if physical.casefold() not in existing_phys:
            logger.warning('Skip missing column %s on dbo.%s', physical, table)
            continue
        col_pairs.append((logical, physical))
    data_cols = [sql_ident(phys) for _, phys in col_pairs]
    now = timezone.now()

    inserted = 0
    skipped = 0
    buffer: list[tuple[str, str, dict[str, str]]] = []

    def flush_batch(batch: list[tuple[str, str, dict[str, str]]]) -> None:
        nonlocal inserted, skipped
        if not batch:
            return
        # Last row wins inside one CSV chunk. This also prevents a UNIQUE
        # violation when an export repeats the same natural key.
        deduped: dict[str, tuple[str, str, dict[str, str]]] = {}
        for natural_key, row_hash, payload in batch:
            nk = natural_key[:512]
            deduped[nk] = (nk, row_hash, payload)
        items = list(deduped.values())
        with transaction.atomic():
            with _connection().cursor() as cur:
                cur.execute('SET DEADLOCK_PRIORITY LOW')
                placeholders = ','.join(['%s'] * len(items))
                cur.execute(
                    f'SELECT [natural_key], [row_hash] '
                    f'FROM dbo.{qtable} WITH (NOLOCK) '
                    f'WHERE [natural_key] IN ({placeholders})',
                    [item[0] for item in items],
                )
                existing_hashes = {str(row[0]): str(row[1]) for row in cur.fetchall()}

                update_params: list[list[Any]] = []
                insert_params: list[list[Any]] = []
                for nk, row_hash, payload in items:
                    existing_hash = existing_hashes.get(nk)
                    if existing_hash == row_hash:
                        skipped += 1
                        continue
                    vals = []
                    for logical, phys in col_pairs:
                        raw = payload.get(logical)
                        if raw is None or raw == '':
                            raw = payload.get(phys) or ''
                        vals.append(None if raw == '' else raw)
                    if existing_hash is not None:
                        update_params.append([row_hash, now, *vals, nk])
                    else:
                        insert_params.append([nk, row_hash, now, *vals])

                if update_params:
                    set_sql = ', '.join(
                        ['[row_hash] = %s', '[imported_at] = %s']
                        + [f'{col} = %s' for col in data_cols]
                    )
                    cur.executemany(
                        f'UPDATE dbo.{qtable} SET {set_sql} WHERE [natural_key] = %s',
                        update_params,
                    )
                if insert_params:
                    insert_cols = ['[natural_key]', '[row_hash]', '[imported_at]', *data_cols]
                    value_sql = ','.join(['%s'] * len(insert_cols))
                    cur.executemany(
                        f'INSERT INTO dbo.{qtable} ({",".join(insert_cols)}) VALUES ({value_sql})',
                        insert_params,
                    )
                inserted += len(update_params) + len(insert_params)

    for item in rows:
        buffer.append(item)
        if len(buffer) >= chunk_size:
            flush_batch(buffer)
            buffer.clear()
    flush_batch(buffer)
    return inserted, skipped


def count_rows(source_key: str) -> int:
    csv_name = canonical_source_csv(source_key)
    table = existing_storage_table(csv_name) or resolve_storage_table(csv_name)
    if not _table_exists(table):
        return 0
    with _connection().cursor() as cur:
        cur.execute(f'SELECT COUNT(*) FROM {sql_ident(table)} WITH (NOLOCK)')
        row = cur.fetchone()
        return int(row[0]) if row else 0


def list_headers(source_key: str) -> list[str]:
    csv_name = canonical_source_csv(source_key)
    table = resolve_storage_table(csv_name)
    return [logical_column_name(p) for p in _list_physical_data_columns(table)]


def iter_payloads(
    source_key: str,
    *,
    process_ids: set[str] | None = None,
    chunk_size: int = 2000,
) -> Iterable[dict[str, Any]]:
    """Yield CSV-shaped dicts from the relational table."""
    _require_sql_server()
    table = resolve_storage_table(canonical_source_csv(source_key))
    physical_cols = _list_physical_data_columns(table)
    if not physical_cols:
        return
    logical_cols = [logical_column_name(p) for p in physical_cols]
    qtable = sql_ident(table)
    col_sql = ', '.join(sql_ident(p) for p in physical_cols)
    sql = f'SELECT {col_sql} FROM {qtable} WITH (NOLOCK)'
    params: list[Any] = []
    if process_ids is not None:
        pid_phys = None
        for phys, logical in zip(physical_cols, logical_cols):
            if logical.upper() == 'PROCESSID':
                pid_phys = phys
                break
        if pid_phys is None:
            return
        if not process_ids:
            return
        pid_list = list(process_ids)[:2000]
        if pid_list:
            placeholders = ','.join(['%s'] * len(pid_list))
            sql += f' WHERE {sql_ident(pid_phys)} IN ({placeholders})'
            params = pid_list

    with _connection().cursor() as cur:
        cur.execute(sql, params)
        while True:
            rows = cur.fetchmany(chunk_size)
            if not rows:
                break
            for row in rows:
                yield {
                    logical_cols[i]: (row[i] if row[i] is not None else '')
                    for i in range(len(logical_cols))
                }


def register_source_metadata(source_file: str, headers: list[str], row_count: int) -> None:
    from .models import TicketAnalysisNewSourceTable

    key = normalize_source_key(source_file)
    TicketAnalysisNewSourceTable.objects.update_or_create(
        source_key=key,
        defaults={
            'sql_table_name': source_table_name(source_file),
            'header_json': headers,
            'row_count': row_count,
            'last_import_at': timezone.now(),
        },
    )


def register_source_schema(source_file: str, headers: list[str]) -> None:
    """Register discovered schema without resetting the last known row count."""
    from .models import TicketAnalysisNewSourceTable

    key = normalize_source_key(source_file)
    obj, created = TicketAnalysisNewSourceTable.objects.get_or_create(
        source_key=key,
        defaults={
            'sql_table_name': source_table_name(source_file),
            'header_json': headers,
            'row_count': 0,
            'last_import_at': None,
        },
    )
    if not created:
        obj.sql_table_name = source_table_name(source_file)
        obj.header_json = headers
        obj.save(update_fields=['sql_table_name', 'header_json', 'updated_at'])
