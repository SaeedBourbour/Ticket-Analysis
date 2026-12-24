"""Source catalog: WF / tan_sftp_* tables and columns."""
from __future__ import annotations

from typing import Any

from django.db import connection

from services.models import TicketAnalysisNewSourceTable


def list_source_tables(*, prefix: str = 'tan_sftp_') -> list[dict[str, Any]]:
    """List BASE TABLEs on the app default SQL (WF), preferring tan_sftp_*."""
    meta_map = {
        (t.sql_table_name or '').lower(): t
        for t in TicketAnalysisNewSourceTable.objects.all()
        if t.sql_table_name
    }
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT TABLE_SCHEMA, TABLE_NAME
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE'
              AND TABLE_SCHEMA = 'dbo'
              AND TABLE_NAME LIKE %s
            ORDER BY TABLE_NAME
            """,
            [f'{prefix}%'],
        )
        rows = cur.fetchall()
    out = []
    for schema, table in rows:
        meta = meta_map.get((table or '').lower())
        out.append({
            'schema': schema,
            'table': table,
            'full_name': f'{schema}.{table}',
            'source_file': getattr(meta, 'source_key', '') or '',
            'row_count_hint': int(getattr(meta, 'row_count', 0) or 0) if meta else None,
        })
    return out


def list_source_columns(schema: str, table: str) -> list[dict[str, Any]]:
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT c.COLUMN_NAME, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH,
                   c.NUMERIC_PRECISION, c.NUMERIC_SCALE, c.IS_NULLABLE, c.ORDINAL_POSITION
            FROM INFORMATION_SCHEMA.COLUMNS c
            WHERE c.TABLE_SCHEMA = %s AND c.TABLE_NAME = %s
            ORDER BY c.ORDINAL_POSITION
            """,
            [schema or 'dbo', table],
        )
        cols = []
        for name, dtype, char_len, prec, scale, nullable, ord_pos in cur.fetchall():
            type_label = dtype
            if char_len and dtype and dtype.upper() in {'NVARCHAR', 'VARCHAR', 'CHAR', 'NCHAR'}:
                type_label = f'{dtype}({-1 if char_len < 0 else char_len})'
            elif prec is not None and dtype and dtype.upper() in {'DECIMAL', 'NUMERIC'}:
                type_label = f'{dtype}({prec},{scale or 0})'
            cols.append({
                'name': name,
                'data_type': dtype,
                'type_label': type_label,
                'nullable': (nullable or '').upper() == 'YES',
                'ordinal': ord_pos,
            })
    return cols


def source_null_stats(schema: str, table: str, *, sample_limit: int = 0) -> list[dict[str, Any]]:
    """Approximate null counts per column (full scan — use carefully on huge tables)."""
    from .security import quote_table, quote_ident

    cols = list_source_columns(schema, table)
    if not cols:
        return []
    fq = quote_table(schema or 'dbo', table)
    parts = []
    for c in cols:
        q = quote_ident(c['name'])
        parts.append(f'SUM(CASE WHEN {q} IS NULL THEN 1 ELSE 0 END) AS {quote_ident("n_" + c["name"])}')
    sql = f'SELECT COUNT(*) AS _total, {", ".join(parts)} FROM {fq}'
    with connection.cursor() as cur:
        cur.execute(sql)
        row = cur.fetchone()
    total = int(row[0] or 0) if row else 0
    out = []
    for i, c in enumerate(cols):
        nulls = int(row[i + 1] or 0) if row else 0
        out.append({
            'name': c['name'],
            'type_label': c['type_label'],
            'null_count': nulls,
            'total': total,
            'null_pct': round((100.0 * nulls / total), 2) if total else 0.0,
        })
    return out
