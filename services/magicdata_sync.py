"""Incremental sync: external Magic Data sources -> local magicdata database."""
import logging
import re
from datetime import timedelta

from django.utils import timezone

from .magicdata_constants import (
    MAGICDATA_STANDARD_COLUMNS,
    SOURCE_KEY_CANDIDATES,
    SYNC_TRACKING_COLUMN,
)
from .models import MagicDataDatabaseSource, MagicDataTable

logger = logging.getLogger(__name__)

SYNC_INSERT_BATCH_SIZE = 200
SYNC_FETCH_BATCH_SIZE = 500


def _get_sql_database_name(db_alias):
    """Resolve SQL Server database NAME for cross-database queries."""
    from django.conf import settings as dj_settings
    cfg = dj_settings.DATABASES.get(db_alias)
    if cfg and cfg.get('NAME'):
        return str(cfg['NAME']).strip()
    src = MagicDataDatabaseSource.objects.filter(alias=db_alias).first()
    if src and src.db_name:
        return str(src.db_name).strip()
    return db_alias


def _import_md_helpers():
    from . import views as md_views
    return md_views._md_get_connection, md_views._md_get_table_columns


def _table_exists(cursor, schema, table):
    cursor.execute(
        "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
        [schema, table],
    )
    return cursor.fetchone()[0] > 0


def _table_row_count(cursor, schema, table):
    cursor.execute(f"SELECT COUNT(*) FROM [{schema}].[{table}]")
    return int(cursor.fetchone()[0] or 0)


def _columns_info(cursor, schema, table):
    cursor.execute(
        """
        SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, IS_NULLABLE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
        ORDER BY ORDINAL_POSITION
        """,
        [schema, table],
    )
    out = []
    for name, data_type, char_len, nullable in cursor.fetchall():
        out.append({
            "name": name,
            "type": (data_type or "NVARCHAR").upper(),
            "char_len": char_len,
            "nullable": (nullable or "YES").upper() == "YES",
        })
    return out


def _columns_ci_map(columns_info):
    """Map lowercase column name -> actual column name."""
    out = {}
    for col in columns_info:
        name = col["name"] if isinstance(col, dict) else col
        out[str(name).lower()] = name
    return out


def _resolve_ci(name, ci_map):
    if not name:
        return None
    return ci_map.get(str(name).lower())


def _detect_key_column(cursor, schema, table, preferred=None):
    pref = (preferred or "").strip()
    cols_info = _columns_info(cursor, schema, table)
    cols_ci = _columns_ci_map(cols_info)
    if pref:
        resolved = _resolve_ci(pref, cols_ci)
        if resolved:
            return resolved
    cursor.execute(
        """
        SELECT ku.COLUMN_NAME
        FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
        JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE ku
          ON tc.CONSTRAINT_NAME = ku.CONSTRAINT_NAME
         AND tc.TABLE_SCHEMA = ku.TABLE_SCHEMA
         AND tc.TABLE_NAME = ku.TABLE_NAME
        WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
          AND tc.TABLE_SCHEMA = %s AND tc.TABLE_NAME = %s
        ORDER BY ku.ORDINAL_POSITION
        """,
        [schema, table],
    )
    row = cursor.fetchone()
    if row and row[0]:
        resolved = _resolve_ci(row[0], cols_ci)
        if resolved:
            return resolved
    for cand in SOURCE_KEY_CANDIDATES:
        resolved = _resolve_ci(cand, cols_ci)
        if resolved:
            return resolved
    return None


def _sql_type_colspec(col):
    t = col["type"]
    if t in ("NVARCHAR", "VARCHAR", "NCHAR", "CHAR"):
        length = col["char_len"] if col["char_len"] and col["char_len"] > 0 else "MAX"
        null_sql = " NULL" if col["nullable"] else " NOT NULL"
        return f"[{col['name']}] {t}({length}){null_sql}"
    null_sql = " NULL" if col["nullable"] else " NOT NULL"
    return f"[{col['name']}] {t}{null_sql}"


def _sql_type_simple(data_type, nullable=True):
    null_sql = " NULL" if nullable else " NOT NULL"
    return f"{data_type}{null_sql}"


def _ensure_dest_table(dest_conn, schema, table, source_columns_info):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            parts = [_sql_type_colspec(c) for c in source_columns_info]
            existing_ci = _columns_ci_map(source_columns_info)
            for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
                if not _resolve_ci(col_name, existing_ci):
                    parts.append(f"[{col_name}] {_sql_type_simple(col_type, nullable)}")
            ddl = f"CREATE TABLE [{schema}].[{table}] ({', '.join(parts)})"
            cursor.execute(ddl)
            return

        existing_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        row_count = _table_row_count(cursor, schema, table)
        for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
            if _resolve_ci(col_name, existing_ci):
                continue
            add_nullable = row_count > 0 or nullable
            cursor.execute(
                f"ALTER TABLE [{schema}].[{table}] ADD [{col_name}] "
                f"{_sql_type_simple(col_type, add_nullable)}"
            )
            existing_ci[col_name.lower()] = col_name
        # ستون‌های business منبع که روی مقصد نیستند (علت اصلی خالی بودن فیلدها)
        for col in source_columns_info:
            name = col["name"]
            if _resolve_ci(name, existing_ci):
                continue
            col_def = dict(col)
            if row_count > 0:
                col_def["nullable"] = True
            cursor.execute(
                f"ALTER TABLE [{schema}].[{table}] ADD {_sql_type_colspec(col_def)}"
            )
            existing_ci[name.lower()] = name


def _connection_host(db_alias):
    from django.conf import settings as dj_settings
    cfg = dj_settings.DATABASES.get(db_alias) or {}
    host = (cfg.get('HOST') or '').strip().lower()
    if host in ('', '.', '(local)', 'localhost', '127.0.0.1'):
        host = 'localhost'
    src = MagicDataDatabaseSource.objects.filter(alias=db_alias).first()
    if src:
        sh = (src.host or '').strip().lower()
        if sh in ('', '.', '(local)', 'localhost', '127.0.0.1'):
            sh = 'localhost'
        return sh
    return host


def _can_use_cross_db_sync(source_alias, dest_alias):
    """Cross-db SQL فقط وقتی منبع و مقصد روی یک SQL Server هستند."""
    if _connection_host(source_alias) != _connection_host(dest_alias):
        return False
    source_db = _get_sql_database_name(source_alias)
    dest_db = _get_sql_database_name(dest_alias)
    return bool(source_db and dest_db and source_db != dest_db)


def _auto_register_table_fields(table, column_names):
    """پس از sync، ستون‌های منبع را در magicdata_table_fields ثبت کن."""
    from .models import MagicDataTableField
    skip = {c[0].lower() for c in MAGICDATA_STANDARD_COLUMNS}
    skip.add(SYNC_TRACKING_COLUMN.lower())
    business = [n for n in column_names if str(n).lower() not in skip]
    if not business:
        return 0
    existing = {f.field_name.lower(): f for f in table.fields.all()}
    order = table.fields.count()
    created = 0
    for name in business:
        if name.lower() in existing:
            continue
        MagicDataTableField.objects.create(
            table=table,
            field_name=name,
            sort_order=order,
        )
        order += 1
        created += 1
    return created


def _ensure_id_main_is_int(dest_conn, schema, table):
    """Promote ID_Main from SMALLINT/TINYINT so sync can assign IDs above 32767."""
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        cols_info = _columns_info(cursor, schema, table)
        cols_ci = _columns_ci_map(cols_info)
        id_main_col = _resolve_ci("ID_Main", cols_ci)
        if not id_main_col:
            return
        col_type = next(
            (c["type"] for c in cols_info if c["name"] == id_main_col),
            "",
        )
        if col_type in ("SMALLINT", "TINYINT"):
            cursor.execute(
                f"ALTER TABLE [{schema}].[{table}] ALTER COLUMN [{id_main_col}] INT NULL"
            )


def _backfill_source_keys(dest_conn, schema, table, natural_key_col):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        cols_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        tracking_col = _resolve_ci(SYNC_TRACKING_COLUMN, cols_ci)
        key_col = _resolve_ci(natural_key_col, cols_ci)
        if not tracking_col or not key_col:
            return
        cursor.execute(
            f"""
            UPDATE [{schema}].[{table}]
            SET [{tracking_col}] = CAST([{key_col}] AS NVARCHAR(450))
            WHERE [{tracking_col}] IS NULL AND [{key_col}] IS NOT NULL
            """
        )


def _backfill_id_main(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        cols_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        id_main_col = _resolve_ci("ID_Main", cols_ci)
        if not id_main_col:
            return
        cursor.execute(
            f"SELECT COUNT(*) FROM [{schema}].[{table}] WHERE [{id_main_col}] IS NULL"
        )
        if int(cursor.fetchone()[0] or 0) == 0:
            return
        cursor.execute(
            f"""
            DECLARE @max_id INT;
            SELECT @max_id = ISNULL(MAX([{id_main_col}]), 0) FROM [{schema}].[{table}];
            ;WITH numbered AS (
                SELECT [{id_main_col}], ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS rn
                FROM [{schema}].[{table}]
                WHERE [{id_main_col}] IS NULL
            )
            UPDATE numbered
            SET [{id_main_col}] = @max_id + numbered.rn
            """
        )


def _fetch_existing_source_keys(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        cols_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        tracking_col = _resolve_ci(SYNC_TRACKING_COLUMN, cols_ci)
        if not tracking_col:
            return set()
        cursor.execute(
            f"SELECT [{tracking_col}] FROM [{schema}].[{table}] WHERE [{tracking_col}] IS NOT NULL"
        )
        return {str(row[0]) for row in cursor.fetchall() if row[0] is not None}


def _fetch_used_id_mains(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        cols_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        id_main_col = _resolve_ci("ID_Main", cols_ci)
        if not id_main_col:
            return set()
        cursor.execute(
            f"SELECT [{id_main_col}] FROM [{schema}].[{table}] WHERE [{id_main_col}] IS NOT NULL"
        )
        return {row[0] for row in cursor.fetchall()}


def _next_id_main(dest_conn, schema, table, used_ids):
    with dest_conn.cursor() as cursor:
        cols_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        id_main_col = _resolve_ci("ID_Main", cols_ci) or "ID_Main"
        cursor.execute(f"SELECT ISNULL(MAX([{id_main_col}]), 0) FROM [{schema}].[{table}]")
        n = int(cursor.fetchone()[0] or 0) + 1
    while n in used_ids:
        n += 1
    return n


def _init_id_main_counter(dest_conn, schema, table, used_ids):
    return [_next_id_main(dest_conn, schema, table, used_ids)]


def _allocate_id_main(row, column_names, used_ids, id_counter):
    cols_ci = _columns_ci_map([{"name": n} for n in column_names])
    id_main_name = _resolve_ci("ID_Main", cols_ci)
    if id_main_name and id_main_name in column_names:
        idx = column_names.index(id_main_name)
        if idx < len(row) and row[idx] is not None:
            try:
                candidate = int(row[idx])
            except (TypeError, ValueError):
                candidate = None
            if candidate is not None and candidate not in used_ids:
                used_ids.add(candidate)
                return candidate
    n = id_counter[0]
    while n in used_ids:
        n += 1
    id_counter[0] = n + 1
    used_ids.add(n)
    return n


def _build_row_values(row, column_names, dest_cols_ci, insert_cols, id_main_dest, tracking_dest,
                      id_main, source_key):
    values_map = {}
    for i, name in enumerate(column_names):
        dest_name = _resolve_ci(name, dest_cols_ci)
        if i < len(row) and dest_name:
            values_map[dest_name] = row[i]
    if id_main_dest:
        values_map[id_main_dest] = id_main
    if tracking_dest:
        values_map[tracking_dest] = source_key
    for std_col, _, _ in MAGICDATA_STANDARD_COLUMNS:
        dest_name = _resolve_ci(std_col, dest_cols_ci)
        if dest_name:
            values_map.setdefault(dest_name, None)
    return [values_map.get(c) for c in insert_cols]


def _iter_new_rows_cross_db(cursor, source_db, dest_db, schema, table, column_names, key_col, tracking_col):
    """SQL Server: only rows in source that are not yet in destination (_SourceRowKey)."""
    col_list = ", ".join(f"s.[{c}]" for c in column_names)
    sql = f"""
        SELECT {col_list}
        FROM [{source_db}].[{schema}].[{table}] AS s
        WHERE s.[{key_col}] IS NOT NULL
          AND LTRIM(RTRIM(CAST(s.[{key_col}] AS NVARCHAR(450)))) <> ''
          AND NOT EXISTS (
              SELECT 1 FROM [{dest_db}].[{schema}].[{table}] AS d
              WHERE d.[{tracking_col}] = CAST(s.[{key_col}] AS NVARCHAR(450))
          )
    """
    cursor.execute(sql)
    while True:
        chunk = cursor.fetchmany(SYNC_FETCH_BATCH_SIZE)
        if not chunk:
            break
        yield chunk


def _iter_new_rows_fallback(source_conn, schema, table, column_names, key_col, existing_source_keys):
    """Fallback when cross-database query is unavailable."""
    col_list = ", ".join(f"[{c}]" for c in column_names)
    key_index = column_names.index(key_col)
    with source_conn.cursor() as sc:
        sc.execute(
            f"SELECT {col_list} FROM [{schema}].[{table}] WHERE [{key_col}] IS NOT NULL"
        )
        while True:
            chunk = sc.fetchmany(SYNC_FETCH_BATCH_SIZE)
            if not chunk:
                break
            new_rows = []
            for row in chunk:
                if key_index >= len(row):
                    continue
                key_val = row[key_index]
                if key_val is None:
                    continue
                source_key = str(key_val).strip()
                if source_key and source_key not in existing_source_keys:
                    new_rows.append(row)
            if new_rows:
                yield new_rows


def _refresh_existing_rows_from_source(
    dest_conn,
    source_alias,
    dest_db_alias,
    schema,
    table_name,
    column_names,
    key_col_resolved,
    dest_cols_ci,
):
    """UPDATE business columns on destination rows from source (matched by _SourceRowKey)."""
    tracking_dest = _resolve_ci(SYNC_TRACKING_COLUMN, dest_cols_ci)
    if not tracking_dest:
        return 0
    skip = {c[0].lower() for c in MAGICDATA_STANDARD_COLUMNS}
    skip.add(SYNC_TRACKING_COLUMN.lower())
    skip.add('id_main')
    business_cols = []
    for name in column_names:
        dest_name = _resolve_ci(name, dest_cols_ci)
        if not dest_name or dest_name.lower() in skip:
            continue
        if dest_name not in business_cols:
            business_cols.append(dest_name)
    if not business_cols:
        return 0

    source_db = _get_sql_database_name(source_alias)
    dest_db = _get_sql_database_name(dest_db_alias)
    if not _can_use_cross_db_sync(source_alias, dest_db_alias):
        return 0

    set_parts = [f'd.[{col}] = s.[{col}]' for col in business_cols]
    col_list_s = ', '.join(f's.[{c}]' for c in column_names)
    sql = f"""
        UPDATE d
        SET {', '.join(set_parts)}
        FROM [{dest_db}].[{schema}].[{table_name}] AS d
        INNER JOIN [{source_db}].[{schema}].[{table_name}] AS s
          ON d.[{tracking_dest}] = CAST(s.[{key_col_resolved}] AS NVARCHAR(450))
    """
    with dest_conn.cursor() as dc:
        dc.execute(sql)
        return dc.rowcount if dc.rowcount is not None else 0


def sync_magicdata_table(table, dest_db_alias="magicdata", key_column=None, sync_mode="incremental"):
    md_get_connection, md_get_columns = _import_md_helpers()
    schema = (table.schema_name or "dbo").strip() or "dbo"
    table_name = table.table_name
    if not re.match(r"^[a-zA-Z0-9_]+$", table_name) or not re.match(r"^[a-zA-Z0-9_]+$", schema):
        raise ValueError(f"Invalid table or schema name: {schema}.{table_name}")

    source_alias = (table.source_db_alias or table.db_alias or "").strip()
    if not source_alias:
        raise ValueError(f"No source database alias for table {table_name}.")
    if source_alias == dest_db_alias:
        return {"table": table_name, "inserted": 0, "skipped": "source equals destination"}

    source_conn = md_get_connection(source_alias)
    dest_conn = md_get_connection(dest_db_alias)
    columns_meta = md_get_columns(source_alias, table_name, schema)
    if not columns_meta:
        raise ValueError(f"Source table {schema}.{table_name} has no columns.")

    column_names = [c["name"] for c in columns_meta]
    cols_ci = _columns_ci_map(columns_meta)
    key_col = (key_column or table.source_key_column or "").strip() or None
    with source_conn.cursor() as cursor:
        if not key_col:
            key_col = _detect_key_column(cursor, schema, table_name)
        source_columns_full = _columns_info(cursor, schema, table_name)
    if not key_col:
        raise ValueError(
            f"Could not detect key column for {schema}.{table_name}. Set source_key_column on the table."
        )
    key_col_resolved = _resolve_ci(key_col, cols_ci) or key_col
    if key_col_resolved not in column_names:
        raise ValueError(
            f"Could not detect key column for {schema}.{table_name}. Set source_key_column on the table."
        )

    _ensure_dest_table(dest_conn, schema, table_name, source_columns_full)
    _ensure_id_main_is_int(dest_conn, schema, table_name)
    _backfill_source_keys(dest_conn, schema, table_name, key_col_resolved)
    _backfill_id_main(dest_conn, schema, table_name)
    existing_source_keys = _fetch_existing_source_keys(dest_conn, schema, table_name)
    used_id_mains = _fetch_used_id_mains(dest_conn, schema, table_name)
    key_index = column_names.index(key_col_resolved)

    with dest_conn.cursor() as dc:
        dest_cols_ci = _columns_ci_map(_columns_info(dc, schema, table_name))

    insert_cols = []
    for name in column_names:
        dest_name = _resolve_ci(name, dest_cols_ci)
        if dest_name and dest_name not in insert_cols:
            insert_cols.append(dest_name)
    for col_name, _, _ in MAGICDATA_STANDARD_COLUMNS:
        dest_name = _resolve_ci(col_name, dest_cols_ci)
        if dest_name and dest_name not in insert_cols:
            insert_cols.append(dest_name)

    if not insert_cols:
        raise ValueError(
            f"هیچ ستون مشترکی بین منبع و مقصد برای {schema}.{table_name} یافت نشد."
        )

    col_list = ", ".join(f"[{c}]" for c in insert_cols)
    placeholders = ", ".join(["%s"] * len(insert_cols))
    insert_sql = f"INSERT INTO [{schema}].[{table_name}] ({col_list}) VALUES ({placeholders})"

    tracking_dest = _resolve_ci(SYNC_TRACKING_COLUMN, dest_cols_ci)
    id_main_dest = _resolve_ci("ID_Main", dest_cols_ci)
    if not tracking_dest:
        raise ValueError(f"Destination table {schema}.{table_name} is missing {SYNC_TRACKING_COLUMN}.")

    id_counter = _init_id_main_counter(dest_conn, schema, table_name, used_id_mains)
    source_db = _get_sql_database_name(source_alias)
    dest_db = _get_sql_database_name(dest_db_alias)

    inserted = 0
    skipped_existing = 0
    use_cross_db = _can_use_cross_db_sync(source_alias, dest_db_alias)

    def _process_rows(rows, dc, insert_sql, insert_cols):
        nonlocal inserted, skipped_existing
        batch = []
        for row in rows:
            if key_index >= len(row):
                continue
            key_val = row[key_index]
            if key_val is None:
                continue
            source_key = str(key_val).strip()
            if not source_key:
                continue
            if source_key in existing_source_keys:
                skipped_existing += 1
                continue

            id_main = _allocate_id_main(row, column_names, used_id_mains, id_counter)
            batch.append(_build_row_values(
                row, column_names, dest_cols_ci, insert_cols,
                id_main_dest, tracking_dest, id_main, source_key,
            ))
            existing_source_keys.add(source_key)

            if len(batch) >= SYNC_INSERT_BATCH_SIZE:
                dc.executemany(insert_sql, batch)
                inserted += len(batch)
                batch = []
        if batch:
            dc.executemany(insert_sql, batch)
            inserted += len(batch)

    with dest_conn.cursor() as dc:
        if use_cross_db:
            try:
                for rows in _iter_new_rows_cross_db(
                    dc, source_db, dest_db, schema, table_name,
                    column_names, key_col_resolved, tracking_dest,
                ):
                    _process_rows(rows, dc, insert_sql, insert_cols)
            except Exception as e:
                logger.warning(
                    "Cross-db incremental sync failed for %s.%s, falling back: %s",
                    schema, table_name, e,
                )
                use_cross_db = False
                inserted = 0
                existing_source_keys = _fetch_existing_source_keys(dest_conn, schema, table_name)
                used_id_mains = _fetch_used_id_mains(dest_conn, schema, table_name)
                id_counter = _init_id_main_counter(dest_conn, schema, table_name, used_id_mains)

        if not use_cross_db:
            for rows in _iter_new_rows_fallback(
                source_conn, schema, table_name, column_names,
                key_col_resolved, existing_source_keys,
            ):
                _process_rows(rows, dc, insert_sql, insert_cols)

    fields_registered = _auto_register_table_fields(table, column_names)

    updated = 0
    if sync_mode in ('refresh', 'full') and use_cross_db:
        try:
            updated = _refresh_existing_rows_from_source(
                dest_conn, source_alias, dest_db_alias, schema, table_name,
                column_names, key_col_resolved, dest_cols_ci,
            )
        except Exception as e:
            logger.warning(
                "Refresh existing rows failed for %s.%s: %s",
                schema, table_name, e,
            )

    return {
        "table": table_name,
        "inserted": inserted,
        "updated": updated,
        "skipped_existing": skipped_existing,
        "key_column": key_col_resolved,
        "mode": "cross_db" if use_cross_db else "fallback",
        "fields_registered": fields_registered,
        "dest_columns": len(insert_cols),
        "sync_mode": sync_mode,
    }


def run_magicdata_source_sync(source, triggered_by="manual"):
    if not source.is_active:
        raise ValueError(f"Data source {source.alias!r} is inactive.")
    dest_alias = (source.sync_target_db_alias or "magicdata").strip() or "magicdata"
    if source.alias == dest_alias:
        raise ValueError("Source and destination database are the same; nothing to sync.")

    from .magicdata_helpers import tables_for_source_alias

    tables = tables_for_source_alias(source.alias)
    if not tables.exists():
        raise ValueError(
            f"برای منبع «{source.alias}» هیچ جدولی ثبت نشده است. "
            f"از دکمه «افزودن جدول»، منبع «{source.alias}» را انتخاب کنید و جداول موردنظر را اضافه کنید، "
            f"سپس دوباره همگام‌سازی را اجرا کنید."
        )

    details = []
    total_inserted = 0
    total_updated = 0
    key_col = (source.sync_key_column or "").strip() or None
    sync_mode = (getattr(source, '_sync_mode_override', None) or 'incremental').strip().lower()
    for tbl in tables:
        try:
            result = sync_magicdata_table(
                tbl, dest_db_alias=dest_alias, key_column=key_col, sync_mode=sync_mode,
            )
            total_inserted += result.get("inserted", 0)
            total_updated += result.get("updated", 0)
            details.append(result)
        except Exception as e:
            logger.exception("magicdata sync table %s", tbl.table_name)
            details.append({"table": tbl.table_name, "error": str(e)})

    errors = [d for d in details if d.get("error")]
    trigger_label = {
        "manual": "دستی",
        "hourly": "ساعتی",
        "daily": "روزانه",
        "custom": "زمان‌بندی سفارشی",
        "initial": "اولیه",
        "refresh": "بروزرسانی",
    }.get(triggered_by, triggered_by)
    msg = f"همگام‌سازی ({trigger_label}): {total_inserted} ردیف جدید"
    if total_updated:
        msg += f"، {total_updated} ردیف بروزرسانی"
    msg += f" در {len(details)} جدول."
    if errors:
        msg += f" {len(errors)} جدول با خطا مواجه شد."
        err_detail = "; ".join(f"{d['table']}: {d['error']}" for d in errors[:5])
        if err_detail:
            msg += f" جزئیات: {err_detail}"

    source.last_sync_at = timezone.now()
    if errors and total_inserted == 0:
        source.last_sync_status = "error"
    elif errors:
        source.last_sync_status = "partial"
    else:
        source.last_sync_status = "success"
    source.last_sync_message = msg[:2000]
    source.last_sync_rows_inserted = total_inserted
    source.save(update_fields=[
        "last_sync_at", "last_sync_status", "last_sync_message", "last_sync_rows_inserted",
    ])
    return {"success": not errors or total_inserted > 0, "message": msg, "inserted": total_inserted, "details": details, "status": source.last_sync_status}


def run_magicdata_table_sync(table, triggered_by="manual", sync_mode="incremental"):
    """Sync a single registered MagicData table from its external source."""
    source_alias = (table.source_db_alias or "").strip()
    if not source_alias:
        db_alias = (table.db_alias or '').strip()
        if db_alias and db_alias not in ('magicdata', 'default'):
            table.source_db_alias = db_alias
            table.db_alias = 'magicdata'
            table.save(update_fields=['source_db_alias', 'db_alias'])
            source_alias = db_alias
    if not source_alias:
        raise ValueError(
            f"جدول «{table.table_name}» منبع خارجی ندارد؛ فقط جداول ثبت‌شده از منبع سفارشی قابل همگام‌سازی هستند."
        )
    dest_alias = "magicdata"
    key_col = (table.source_key_column or "").strip() or None
    source = MagicDataDatabaseSource.objects.filter(alias=source_alias, is_active=True).first()
    if source:
        dest_alias = (source.sync_target_db_alias or "magicdata").strip() or "magicdata"
        if not key_col:
            key_col = (source.sync_key_column or "").strip() or None

    if triggered_by == 'refresh':
        sync_mode = 'refresh'

    result = sync_magicdata_table(
        table, dest_db_alias=dest_alias, key_column=key_col, sync_mode=sync_mode,
    )
    inserted = result.get("inserted", 0)
    updated = result.get("updated", 0)
    mode = result.get("mode", "")
    fields_reg = result.get("fields_registered", 0)
    msg = f"همگام‌سازی جدول «{table.table_name}»: {inserted} ردیف جدید"
    if updated:
        msg += f"، {updated} ردیف بروزرسانی"
    msg += '.'
    if fields_reg:
        msg += f" {fields_reg} فیلد در اپ ثبت شد."
    if mode:
        msg += f" (حالت: {mode})"
    skipped = result.get("skipped_existing", 0)
    if inserted == 0 and skipped > 0:
        msg += f" ({skipped} ردیف از قبل موجود بود؛ برای پر شدن داده‌های خالی، ردیف‌های قبلی را از magicdata حذف و دوباره sync کنید.)"

    if source:
        source.last_sync_at = timezone.now()
        source.last_sync_status = "success" if inserted >= 0 else "error"
        source.last_sync_message = msg[:2000]
        source.last_sync_rows_inserted = inserted
        source.save(update_fields=[
            "last_sync_at", "last_sync_status", "last_sync_message", "last_sync_rows_inserted",
        ])

    return {
        "success": True,
        "status": "success",
        "message": msg,
        "inserted": inserted,
        "details": [result],
        "table_name": table.table_name,
    }


def run_magicdata_table_sync_safe(table, triggered_by="manual"):
    try:
        return run_magicdata_table_sync(table, triggered_by=triggered_by)
    except Exception as e:
        logger.exception("magicdata table sync failed: %s", table.table_name)
        source_alias = (table.source_db_alias or "").strip()
        source = MagicDataDatabaseSource.objects.filter(alias=source_alias).first()
        if source:
            source.last_sync_at = timezone.now()
            source.last_sync_status = "error"
            source.last_sync_message = str(e)[:2000]
            source.save(update_fields=["last_sync_at", "last_sync_status", "last_sync_message"])
        return {
            "success": False,
            "status": "error",
            "message": str(e),
            "inserted": 0,
            "details": [{"table": table.table_name, "error": str(e)}],
            "table_name": table.table_name,
        }


def run_magicdata_source_sync_safe(source, triggered_by="manual"):
    try:
        return run_magicdata_source_sync(source, triggered_by=triggered_by)
    except Exception as e:
        from .destination_sync_views import _is_db_connectivity_error, _reset_db_connections
        if _is_db_connectivity_error(e):
            logger.warning("magicdata source sync connectivity error (%s): %s", triggered_by, e)
            _reset_db_connections()
        else:
            logger.exception("magicdata source sync failed")
        try:
            source.last_sync_at = timezone.now()
            source.last_sync_status = "error"
            source.last_sync_message = str(e)[:2000]
            source.save(update_fields=["last_sync_at", "last_sync_status", "last_sync_message"])
        except Exception as save_err:
            logger.warning("could not persist magicdata sync error status: %s", save_err)
            _reset_db_connections()
        return {"success": False, "message": str(e), "status": "error", "inserted": 0, "details": []}


def run_due_magicdata_syncs():
    from .timezone_utils import elapsed_since
    from .destination_sync_views import _is_db_connectivity_error, _reset_db_connections

    _reset_db_connections()
    try:
        qs = list(
            MagicDataDatabaseSource.objects.filter(is_active=True, sync_enabled=True).exclude(
                sync_schedule_mode=MagicDataDatabaseSource.SYNC_SCHEDULE_MANUAL
            )
        )
    except Exception as e:
        if _is_db_connectivity_error(e):
            logger.warning("magicdata scheduler skipped: default DB unreachable (%s)", e)
        else:
            logger.exception("magicdata scheduler failed loading sources")
        _reset_db_connections()
        return

    for src in qs:
        try:
            due = False
            if not src.last_sync_at:
                due = True
            elif src.sync_schedule_mode == MagicDataDatabaseSource.SYNC_SCHEDULE_HOURLY:
                due = elapsed_since(src.last_sync_at) >= timedelta(hours=1)
            elif src.sync_schedule_mode == MagicDataDatabaseSource.SYNC_SCHEDULE_DAILY:
                due = elapsed_since(src.last_sync_at) >= timedelta(days=1)
            elif src.sync_schedule_mode == MagicDataDatabaseSource.SYNC_SCHEDULE_CUSTOM:
                minutes = max(5, int(src.sync_interval_minutes or 60))
                due = elapsed_since(src.last_sync_at) >= timedelta(minutes=minutes)
            if due:
                run_magicdata_source_sync_safe(src, triggered_by=src.sync_schedule_mode)
        except Exception:
            logger.exception("magicdata scheduler source id=%s", getattr(src, "pk", None))
            _reset_db_connections()
