"""Profile tan_sftp_* tables: null density + inferred relationships."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from django.db import connection, transaction

from .catalog import list_source_columns, list_source_tables
from .security import quote_ident, quote_table

logger = logging.getLogger(__name__)

KEY_NAME_RE = re.compile(
    r'(?:^ID$|_ID$|_KEY$|_CODE$|_FK$|^PK_|_PK$|PROCESS_ID|RECORD_ID|USER_ID|GROUP_ID|TICKET)',
    re.IGNORECASE,
)
COMPATIBLE_TYPES = {
    'int': {'int', 'bigint', 'smallint', 'tinyint', 'decimal', 'numeric', 'float', 'real'},
    'bigint': {'int', 'bigint', 'smallint', 'tinyint', 'decimal', 'numeric'},
    'nvarchar': {'nvarchar', 'varchar', 'nchar', 'char', 'text', 'ntext'},
    'varchar': {'nvarchar', 'varchar', 'nchar', 'char', 'text', 'ntext'},
    'uniqueidentifier': {'uniqueidentifier', 'nvarchar', 'varchar'},
    'datetime': {'datetime', 'datetime2', 'date', 'smalldatetime'},
    'datetime2': {'datetime', 'datetime2', 'date', 'smalldatetime'},
    'date': {'datetime', 'datetime2', 'date'},
}

# Tables larger than this use a TOP sample for null% (flagged as approximate).
LARGE_TABLE_ROWS = 500_000
SAMPLE_ROWS = 100_000


def _type_family(data_type: str) -> str:
    return (data_type or '').lower().split('(')[0].strip()


def _types_compatible(a: str, b: str) -> bool:
    fa, fb = _type_family(a), _type_family(b)
    if fa == fb:
        return True
    return fb in COMPATIBLE_TYPES.get(fa, set()) or fa in COMPATIBLE_TYPES.get(fb, set())


def _table_row_count(schema: str, table: str) -> int:
    fq = quote_table(schema or 'dbo', table)
    with connection.cursor() as cur:
        cur.execute(f'SELECT COUNT_BIG(*) FROM {fq}')
        row = cur.fetchone()
    return int(row[0] or 0) if row else 0


def null_stats_for_table(
    schema: str,
    table: str,
    *,
    force_full: bool = False,
) -> dict[str, Any]:
    """Return per-column null stats; sample huge tables unless force_full."""
    cols = list_source_columns(schema, table)
    if not cols:
        return {'schema': schema, 'table': table, 'total_rows': 0, 'approximate': False, 'columns': []}

    total_full = _table_row_count(schema, table)
    approximate = (not force_full) and total_full > LARGE_TABLE_ROWS
    fq = quote_table(schema or 'dbo', table)

    parts = []
    for c in cols:
        q = quote_ident(c['name'])
        # Treat blank strings as null-ish for cleansing
        if _type_family(c['data_type']) in {'nvarchar', 'varchar', 'nchar', 'char', 'text', 'ntext'}:
            parts.append(
                f'SUM(CASE WHEN {q} IS NULL OR LTRIM(RTRIM(CAST({q} AS NVARCHAR(MAX)))) = N\'\' '
                f'THEN 1 ELSE 0 END) AS {quote_ident("n_" + c["name"])}'
            )
        else:
            parts.append(
                f'SUM(CASE WHEN {q} IS NULL THEN 1 ELSE 0 END) AS {quote_ident("n_" + c["name"])}'
            )

    if approximate:
        # Deterministic-ish sample without ORDER BY full scan cost.
        sql = (
            f'SELECT COUNT(*) AS _total, {", ".join(parts)} FROM ('
            f'SELECT TOP ({SAMPLE_ROWS}) * FROM {fq}'
            f') AS _sample'
        )
    else:
        sql = f'SELECT COUNT(*) AS _total, {", ".join(parts)} FROM {fq}'

    with connection.cursor() as cur:
        cur.execute(sql)
        row = cur.fetchone()
    scanned = int(row[0] or 0) if row else 0
    out_cols = []
    for i, c in enumerate(cols):
        nulls = int(row[i + 1] or 0) if row else 0
        pct = round((100.0 * nulls / scanned), 2) if scanned else 0.0
        out_cols.append({
            'name': c['name'],
            'data_type': c['data_type'],
            'type_label': c['type_label'],
            'nullable': c['nullable'],
            'null_count': nulls,
            'scanned_rows': scanned,
            'table_rows': total_full,
            'null_pct': pct,
            'is_key_like': bool(KEY_NAME_RE.search(c['name'] or '')),
        })
    return {
        'schema': schema,
        'table': table,
        'full_name': f'{schema}.{table}',
        'total_rows': total_full,
        'scanned_rows': scanned,
        'approximate': approximate,
        'columns': out_cols,
    }


def detect_relationships(table_columns: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """
    Infer relationships from shared column names + compatible types.

    table_columns: { 'dbo.tan_sftp_X': [ {name, data_type, ...}, ... ] }
    """
    # index: upper(column_name) -> [(full_table, col_meta), ...]
    by_name: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for full, cols in table_columns.items():
        for c in cols:
            by_name[(c.get('name') or '').upper()].append((full, c))

    rels: list[dict[str, Any]] = []
    seen = set()
    for col_upper, occurrences in by_name.items():
        if len(occurrences) < 2:
            continue
        key_like = bool(KEY_NAME_RE.search(col_upper))
        # Pairwise edges between tables sharing the column
        for i in range(len(occurrences)):
            for j in range(i + 1, len(occurrences)):
                left_t, left_c = occurrences[i]
                right_t, right_c = occurrences[j]
                if left_t == right_t:
                    continue
                if not _types_compatible(left_c.get('data_type', ''), right_c.get('data_type', '')):
                    continue
                a, b = sorted([left_t, right_t])
                edge_key = (a, b, col_upper)
                if edge_key in seen:
                    continue
                seen.add(edge_key)
                confidence = 0.55
                if key_like:
                    confidence += 0.30
                # Prefer when one side looks like PK (name ends with table stem)
                left_stem = left_t.split('.')[-1].replace('tan_sftp_', '').upper()
                right_stem = right_t.split('.')[-1].replace('tan_sftp_', '').upper()
                if col_upper in {left_stem + '_ID', right_stem + '_ID', 'ID', left_stem, right_stem}:
                    confidence += 0.10
                confidence = min(0.95, confidence)
                rels.append({
                    'column': col_upper,
                    'left_table': left_t,
                    'right_table': right_t,
                    'left_type': left_c.get('type_label') or left_c.get('data_type'),
                    'right_type': right_c.get('type_label') or right_c.get('data_type'),
                    'key_like': key_like,
                    'confidence': round(confidence, 2),
                    'kind': 'shared_key_candidate' if key_like else 'shared_column',
                })

    rels.sort(key=lambda r: (-r['confidence'], r['column'], r['left_table']))
    return rels


def profile_all_sources(
    *,
    prefix: str = 'tan_sftp_',
    null_threshold: float = 50.0,
    force_full: bool = False,
    skip_tables: list[str] | None = None,
) -> dict[str, Any]:
    """Scan all matching tables for null% and relationships."""
    skip = {(t or '').lower() for t in (skip_tables or [])}
    tables = list_source_tables(prefix=prefix)
    profiles = []
    table_cols: dict[str, list[dict[str, Any]]] = {}
    drop_candidates = []

    for t in tables:
        name = (t.get('table') or '')
        if name.lower() in skip:
            continue
        # Skip deferred mega-store by default unless forced — too expensive / often empty CSV
        if (not force_full) and 'DATASTORE' in name.upper():
            profiles.append({
                'schema': t['schema'],
                'table': name,
                'full_name': t['full_name'],
                'skipped': True,
                'skip_reason': 'Deferred mega-table (DATASTORE). Pass force_full or analyze separately.',
                'columns': [],
            })
            continue
        try:
            stats = null_stats_for_table(t['schema'], name, force_full=force_full)
        except Exception as exc:
            logger.exception('null stats failed for %s', name)
            profiles.append({
                'schema': t['schema'],
                'table': name,
                'full_name': t['full_name'],
                'error': str(exc)[:500],
                'columns': [],
            })
            continue
        profiles.append(stats)
        table_cols[stats['full_name']] = stats.get('columns') or []
        for c in stats.get('columns') or []:
            if float(c.get('null_pct') or 0) > float(null_threshold):
                drop_candidates.append({
                    'schema': t['schema'],
                    'table': name,
                    'full_name': stats['full_name'],
                    'column': c['name'],
                    'null_pct': c['null_pct'],
                    'null_count': c['null_count'],
                    'scanned_rows': c['scanned_rows'],
                    'table_rows': c['table_rows'],
                    'approximate': stats.get('approximate', False),
                    'is_key_like': c.get('is_key_like', False),
                    'type_label': c.get('type_label'),
                })

    relationships = detect_relationships(table_cols)

    # Mark drop candidates that participate in high-confidence relationships
    rel_cols = {
        (r['left_table'], r['column'].upper()) for r in relationships if r['confidence'] >= 0.7
    } | {
        (r['right_table'], r['column'].upper()) for r in relationships if r['confidence'] >= 0.7
    }
    for d in drop_candidates:
        key = (d['full_name'], (d['column'] or '').upper())
        d['in_relationship'] = key in rel_cols
        # Still droppable per user rule (>50% null) — flag for UI awareness
        d['drop_recommended'] = True

    drop_candidates.sort(key=lambda x: (-x['null_pct'], x['full_name'], x['column']))

    return {
        'null_threshold': null_threshold,
        'table_count': len(profiles),
        'drop_candidate_count': len(drop_candidates),
        'relationship_count': len(relationships),
        'tables': profiles,
        'drop_candidates': drop_candidates,
        'relationships': relationships,
    }


def drop_columns(
    columns: list[dict[str, str]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    DROP COLUMN on source WF tables.

    columns: [ {schema, table, column}, ... ]
    """
    results = []
    for item in columns or []:
        schema = (item.get('schema') or 'dbo').strip()
        table = (item.get('table') or '').strip()
        col = (item.get('column') or '').strip()
        if not table or not col:
            results.append({'ok': False, 'error': 'table/column required', 'item': item})
            continue
        try:
            fq = quote_table(schema, table)
            qc = quote_ident(col)
        except ValueError as exc:
            results.append({'ok': False, 'error': str(exc), 'table': table, 'column': col})
            continue
        ddl = f'ALTER TABLE {fq} DROP COLUMN {qc}'
        entry = {
            'schema': schema,
            'table': table,
            'column': col,
            'ddl': ddl,
            'dry_run': dry_run,
        }
        if dry_run:
            entry['ok'] = True
            entry['dropped'] = False
            results.append(entry)
            continue
        try:
            with transaction.atomic():
                with connection.cursor() as cur:
                    # Drop default constraint if present (SQL Server blocks DROP COLUMN otherwise).
                    cur.execute(
                        """
                        SELECT dc.name
                        FROM sys.default_constraints dc
                        INNER JOIN sys.columns c
                          ON c.default_object_id = dc.object_id
                        INNER JOIN sys.tables t ON t.object_id = c.object_id
                        INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
                        WHERE s.name = %s AND t.name = %s AND c.name = %s
                        """,
                        [schema, table, col],
                    )
                    dc_row = cur.fetchone()
                    if dc_row and dc_row[0]:
                        dc_name = quote_ident(dc_row[0])
                        cur.execute(f'ALTER TABLE {fq} DROP CONSTRAINT {dc_name}')
                        entry['dropped_default'] = dc_row[0]
                    cur.execute(ddl)
            entry['ok'] = True
            entry['dropped'] = True
        except Exception as exc:
            logger.warning('DROP COLUMN failed %s.%s.%s: %s', schema, table, col, exc)
            entry['ok'] = False
            entry['dropped'] = False
            entry['error'] = str(exc)[:500]
        results.append(entry)

    dropped = sum(1 for r in results if r.get('dropped'))
    failed = sum(1 for r in results if not r.get('ok'))
    return {
        'dry_run': dry_run,
        'requested': len(columns or []),
        'dropped': dropped,
        'failed': failed,
        'results': results,
    }
