from pathlib import Path

TARGET = Path(__file__).with_name('magicdata_sync.py')
t = TARGET.read_text(encoding='utf-8-sig')

HELPERS = '''

def _columns_ci_map(columns_info):
    return {c["name"].lower(): c["name"] for c in columns_info}


def _resolve_ci(ci_map, name):
    if not name:
        return None
    return ci_map.get(str(name).lower())


def _table_row_count(cursor, schema, table):
    cursor.execute(f"SELECT COUNT(*) FROM [{schema}].[{table}]")
    return int(cursor.fetchone()[0] or 0)

'''

if '_columns_ci_map' not in t:
    t = t.replace(
        '\ndef _detect_key_column(cursor, schema, table, preferred=None):',
        HELPERS + '\ndef _detect_key_column(cursor, schema, table, preferred=None):',
    )

OLD_ENSURE = '''def _ensure_dest_table(dest_conn, schema, table, source_columns_info):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            parts = [_sql_type_colspec(c) for c in source_columns_info]
            existing = {c["name"] for c in source_columns_info}
            for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
                if col_name not in existing:
                    parts.append(f"[{col_name}] {_sql_type_simple(col_type, nullable)}")
            ddl = f"CREATE TABLE [{schema}].[{table}] ({', '.join(parts)})"
            cursor.execute(ddl)
            return
        existing = {c["name"] for c in _columns_info(cursor, schema, table)}
        for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
            if col_name not in existing:
                cursor.execute(
                    f"ALTER TABLE [{schema}].[{table}] ADD [{col_name}] {_sql_type_simple(col_type, nullable)}"
                )

'''

NEW_ENSURE = '''def _ensure_dest_table(dest_conn, schema, table, source_columns_info):
    with dest_conn.cursor() as cursor:
        source_ci = _columns_ci_map(source_columns_info)
        if not _table_exists(cursor, schema, table):
            parts = [_sql_type_colspec(c) for c in source_columns_info]
            for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
                if col_name.lower() not in source_ci:
                    parts.append(f"[{col_name}] {_sql_type_simple(col_type, nullable)}")
            ddl = f"CREATE TABLE [{schema}].[{table}] ({', '.join(parts)})"
            cursor.execute(ddl)
            return
        existing_ci = _columns_ci_map(_columns_info(cursor, schema, table))
        has_rows = _table_row_count(cursor, schema, table) > 0
        for col_name, col_type, nullable in MAGICDATA_STANDARD_COLUMNS:
            if col_name.lower() in existing_ci:
                continue
            add_nullable = True if has_rows else nullable
            cursor.execute(
                f"ALTER TABLE [{schema}].[{table}] ADD [{col_name}] {_sql_type_simple(col_type, add_nullable)}"
            )

'''

OLD_BACKFILL = '''def _backfill_source_keys(dest_conn, schema, table, natural_key_col):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        cols = {c["name"] for c in _columns_info(cursor, schema, table)}
        if SYNC_TRACKING_COLUMN not in cols or natural_key_col not in cols:
            return
        cursor.execute(
            f"""
            UPDATE [{schema}].[{table}]
            SET [{SYNC_TRACKING_COLUMN}] = CAST([{natural_key_col}] AS NVARCHAR(450))
            WHERE [{SYNC_TRACKING_COLUMN}] IS NULL AND [{natural_key_col}] IS NOT NULL
            """
        )

'''

NEW_BACKFILL = '''def _backfill_source_keys(dest_conn, schema, table, natural_key_col):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        ci = _columns_ci_map(_columns_info(cursor, schema, table))
        track_col = _resolve_ci(ci, SYNC_TRACKING_COLUMN)
        key_col = _resolve_ci(ci, natural_key_col)
        if not track_col or not key_col:
            return
        cursor.execute(
            f"""
            UPDATE [{schema}].[{table}]
            SET [{track_col}] = CAST([{key_col}] AS NVARCHAR(450))
            WHERE [{track_col}] IS NULL AND [{key_col}] IS NOT NULL
            """
        )


def _backfill_id_main(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return
        ci = _columns_ci_map(_columns_info(cursor, schema, table))
        id_col = _resolve_ci(ci, "ID_Main")
        if not id_col:
            return
        cursor.execute(f"SELECT COUNT(*) FROM [{schema}].[{table}] WHERE [{id_col}] IS NULL")
        if cursor.fetchone()[0] == 0:
            return
        cursor.execute(
            f"SELECT ISNULL(MAX([{id_col}]), 0) FROM [{schema}].[{table}] WHERE [{id_col}] IS NOT NULL"
        )
        max_id = int(cursor.fetchone()[0] or 0)
        cursor.execute(
            f"""
            WITH numbered AS (
                SELECT [{id_col}], ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) AS rn
                FROM [{schema}].[{table}]
                WHERE [{id_col}] IS NULL
            )
            UPDATE numbered SET [{id_col}] = rn + %s
            """,
            [max_id],
        )

'''

OLD_FETCH_KEYS = '''def _fetch_existing_source_keys(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        cols = {c["name"] for c in _columns_info(cursor, schema, table)}
        if SYNC_TRACKING_COLUMN not in cols:
            return set()
        cursor.execute(
            f"SELECT [{SYNC_TRACKING_COLUMN}] FROM [{schema}].[{table}] WHERE [{SYNC_TRACKING_COLUMN}] IS NOT NULL"
        )
        return {str(row[0]) for row in cursor.fetchall() if row[0] is not None}

'''

NEW_FETCH_KEYS = '''def _fetch_existing_source_keys(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        ci = _columns_ci_map(_columns_info(cursor, schema, table))
        track_col = _resolve_ci(ci, SYNC_TRACKING_COLUMN)
        if not track_col:
            return set()
        cursor.execute(
            f"SELECT [{track_col}] FROM [{schema}].[{table}] WHERE [{track_col}] IS NOT NULL"
        )
        return {str(row[0]) for row in cursor.fetchall() if row[0] is not None}

'''

OLD_FETCH_IDS = '''def _fetch_used_id_mains(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        cols = {c["name"] for c in _columns_info(cursor, schema, table)}
        if "ID_Main" not in cols:
            return set()
        cursor.execute(f"SELECT [ID_Main] FROM [{schema}].[{table}] WHERE [ID_Main] IS NOT NULL")
        return {row[0] for row in cursor.fetchall()}

'''

NEW_FETCH_IDS = '''def _fetch_used_id_mains(dest_conn, schema, table):
    with dest_conn.cursor() as cursor:
        if not _table_exists(cursor, schema, table):
            return set()
        ci = _columns_ci_map(_columns_info(cursor, schema, table))
        id_col = _resolve_ci(ci, "ID_Main")
        if not id_col:
            return set()
        cursor.execute(f"SELECT [{id_col}] FROM [{schema}].[{table}] WHERE [{id_col}] IS NOT NULL")
        return {row[0] for row in cursor.fetchall()}

'''

OLD_NEXT = '''def _next_id_main(dest_conn, schema, table, used_ids):
    with dest_conn.cursor() as cursor:
        cursor.execute(f"SELECT ISNULL(MAX([ID_Main]), 0) FROM [{schema}].[{table}]")
        n = int(cursor.fetchone()[0] or 0) + 1
        while n in used_ids:
            n += 1
        return n

'''

NEW_NEXT = '''def _next_id_main(dest_conn, schema, table, used_ids, id_col="ID_Main"):
    with dest_conn.cursor() as cursor:
        cursor.execute(f"SELECT ISNULL(MAX([{id_col}]), 0) FROM [{schema}].[{table}]")
        n = int(cursor.fetchone()[0] or 0) + 1
        while n in used_ids:
            n += 1
        return n

'''

OLD_ASSIGN = '''def _assign_id_main(row, column_names, used_ids, dest_conn, schema, table):
    if "ID_Main" in column_names:
        idx = column_names.index("ID_Main")
        if idx < len(row) and row[idx] is not None:
            try:
                candidate = int(row[idx])
            except (TypeError, ValueError):
                candidate = None
            if candidate is not None and candidate not in used_ids:
                return candidate
    return _next_id_main(dest_conn, schema, table, used_ids)

'''

NEW_ASSIGN = '''def _assign_id_main(row, column_names, used_ids, dest_conn, schema, table, id_col="ID_Main"):
    ci_src = {c.lower(): c for c in column_names}
    src_id_col = _resolve_ci(ci_src, "ID_Main")
    if src_id_col and src_id_col in column_names:
        idx = column_names.index(src_id_col)
        if idx < len(row) and row[idx] is not None:
            try:
                candidate = int(row[idx])
            except (TypeError, ValueError):
                candidate = None
            if candidate is not None and candidate not in used_ids:
                return candidate
    return _next_id_main(dest_conn, schema, table, used_ids, id_col=id_col)


def _map_source_to_dest_columns(source_names, dest_ci):
    mapping = {}
    for name in source_names:
        dest_name = _resolve_ci(dest_ci, name)
        if dest_name:
            mapping[name] = dest_name
    return mapping

'''

replacements = [
    (OLD_ENSURE, NEW_ENSURE),
    (OLD_BACKFILL, NEW_BACKFILL),
    (OLD_FETCH_KEYS, NEW_FETCH_KEYS),
    (OLD_FETCH_IDS, NEW_FETCH_IDS),
    (OLD_NEXT, NEW_NEXT),
    (OLD_ASSIGN, NEW_ASSIGN),
]
for old, new in replacements:
    if old not in t:
        raise SystemExit(f'missing block: {old[:40]!r}...')
    t = t.replace(old, new)

OLD_SYNC_CHUNK = '''    if not key_col or key_col not in column_names:
        raise ValueError(
            f"Could not detect key column for {schema}.{table_name}. Set source_key_column on the table."
        )

    _ensure_dest_table(dest_conn, schema, table_name, source_columns_full)
    _backfill_source_keys(dest_conn, schema, table_name, key_col)
    existing_source_keys = _fetch_existing_source_keys(dest_conn, schema, table_name)
    used_id_mains = _fetch_used_id_mains(dest_conn, schema, table_name)
    key_index = column_names.index(key_col)

    with dest_conn.cursor() as dc:
        dest_cols = {c["name"] for c in _columns_info(dc, schema, table_name)}

    insert_cols = []
    for name in column_names:
        if name in dest_cols and name not in insert_cols:
            insert_cols.append(name)
    for col_name, _, _ in MAGICDATA_STANDARD_COLUMNS:
        if col_name in dest_cols and col_name not in insert_cols:
            insert_cols.append(col_name)
'''

NEW_SYNC_CHUNK = '''    if not key_col or key_col not in column_names:
        ci_names = {n.lower(): n for n in column_names}
        if key_col and key_col.lower() in ci_names:
            key_col = ci_names[key_col.lower()]
        else:
            raise ValueError(
                f"Could not detect key column for {schema}.{table_name}. Set source_key_column on the table."
            )

    _ensure_dest_table(dest_conn, schema, table_name, source_columns_full)
    _backfill_source_keys(dest_conn, schema, table_name, key_col)
    _backfill_id_main(dest_conn, schema, table_name)
    existing_source_keys = _fetch_existing_source_keys(dest_conn, schema, table_name)
    used_id_mains = _fetch_used_id_mains(dest_conn, schema, table_name)
    key_index = column_names.index(key_col)

    with dest_conn.cursor() as dc:
        dest_cols_info = _columns_info(dc, schema, table_name)
    dest_ci = _columns_ci_map(dest_cols_info)
    col_map = _map_source_to_dest_columns(column_names, dest_ci)
    id_col = _resolve_ci(dest_ci, "ID_Main") or "ID_Main"
    track_col = _resolve_ci(dest_ci, SYNC_TRACKING_COLUMN) or SYNC_TRACKING_COLUMN

    insert_cols = []
    for src_name, dest_name in col_map.items():
        if dest_name not in insert_cols:
            insert_cols.append(dest_name)
    for col_name, _, _ in MAGICDATA_STANDARD_COLUMNS:
        resolved = _resolve_ci(dest_ci, col_name)
        if resolved and resolved not in insert_cols:
            insert_cols.append(resolved)
'''

if OLD_SYNC_CHUNK not in t:
    raise SystemExit('sync chunk missing')
t = t.replace(OLD_SYNC_CHUNK, NEW_SYNC_CHUNK)

OLD_INSERT = '''                id_main = _assign_id_main(row, column_names, used_id_mains, dest_conn, schema, table_name)
                values_map = {}
                for i, name in enumerate(column_names):
                    if i < len(row) and name in dest_cols:
                        values_map[name] = row[i]
                values_map["ID_Main"] = id_main
                values_map[SYNC_TRACKING_COLUMN] = source_key
                for std_col, _, _ in MAGICDATA_STANDARD_COLUMNS:
                    values_map.setdefault(std_col, None)
'''

NEW_INSERT = '''                id_main = _assign_id_main(row, column_names, used_id_mains, dest_conn, schema, table_name, id_col=id_col)
                values_map = {}
                for i, src_name in enumerate(column_names):
                    if i < len(row):
                        dest_name = col_map.get(src_name)
                        if dest_name:
                            values_map[dest_name] = row[i]
                values_map[id_col] = id_main
                values_map[track_col] = source_key
                for std_col, _, _ in MAGICDATA_STANDARD_COLUMNS:
                    resolved = _resolve_ci(dest_ci, std_col)
                    if resolved:
                        values_map.setdefault(resolved, None)
'''

if OLD_INSERT not in t:
    raise SystemExit('insert chunk missing')
t = t.replace(OLD_INSERT, NEW_INSERT)

OLD_MSG = '''    if errors:
        msg += f" {len(errors)} table(s) failed."
'''

NEW_MSG = '''    if errors:
        msg += f" {len(errors)} table(s) failed."
        for err in errors:
            msg += f" [{err.get('table')}: {err.get('error')}]"
'''

if OLD_MSG in t:
    t = t.replace(OLD_MSG, NEW_MSG)

TARGET.write_text(t, encoding='utf-8', newline='\n')
print('patched ok')
