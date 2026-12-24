"""Build SELECT projections for cleanse / convert steps."""
from __future__ import annotations

from typing import Any

from django.db import connection

from .security import (
    quote_ident,
    quote_table,
    safe_column_list,
    validate_derived_expr,
    validate_sql_type,
)


def _transform_for_source(definition: dict, source_id: str) -> dict:
    for t in definition.get('transforms') or []:
        if isinstance(t, dict) and (t.get('source_id') or '') == source_id:
            return t
    return {}


def resolve_output_columns(
    source_columns: list[str],
    transform: dict,
) -> list[dict[str, str]]:
    """Return ordered output columns after drop/rename/cast/derived."""
    drop = set(safe_column_list(list(transform.get('drop_columns') or [])))
    rename = transform.get('rename') or {}
    if not isinstance(rename, dict):
        rename = {}
    casts = {
        (c.get('column') or ''): validate_sql_type(c.get('sql_type') or 'NVARCHAR(255)')
        for c in (transform.get('casts') or [])
        if isinstance(c, dict) and (c.get('column') or '').strip()
    }
    out: list[dict[str, str]] = []
    for col in source_columns:
        if col in drop:
            continue
        new_name = (rename.get(col) or col).strip()
        if not new_name:
            new_name = col
        safe_column_list([new_name])
        sql_type = casts.get(col) or casts.get(new_name) or 'NVARCHAR(255)'
        out.append({'source': col, 'name': new_name, 'sql_type': sql_type, 'kind': 'mapped'})
    for d in transform.get('derived') or []:
        if not isinstance(d, dict):
            continue
        name = (d.get('name') or '').strip()
        expr = validate_derived_expr(d.get('expr') or '')
        safe_column_list([name])
        sql_type = validate_sql_type(d.get('sql_type') or 'NVARCHAR(255)')
        out.append({'source': '', 'name': name, 'sql_type': sql_type, 'kind': 'derived', 'expr': expr})
    return out


def build_select_sql(
    *,
    schema: str,
    table: str,
    source_columns: list[str],
    transform: dict,
    top: int | None = None,
) -> tuple[str, list[dict[str, str]]]:
    outs = resolve_output_columns(source_columns, transform)
    if not outs:
        raise ValueError('No output columns after transform (all dropped?)')
    select_parts = []
    for o in outs:
        if o['kind'] == 'derived':
            select_parts.append(f"{o['expr']} AS {quote_ident(o['name'])}")
        else:
            src = quote_ident(o['source'])
            cast_t = o['sql_type']
            expr = f'CAST({src} AS {cast_t})'
            if o['name'] != o['source']:
                select_parts.append(f"{expr} AS {quote_ident(o['name'])}")
            else:
                select_parts.append(f"{expr} AS {quote_ident(o['name'])}")
    fq = quote_table(schema or 'dbo', table)
    top_clause = f'TOP ({int(top)}) ' if top and int(top) > 0 else ''
    sql = f"SELECT {top_clause}{', '.join(select_parts)} FROM {fq}"
    return sql, outs


def preview_transform(
    *,
    schema: str,
    table: str,
    transform: dict,
    top: int = 50,
) -> dict[str, Any]:
    from .catalog import list_source_columns

    cols = [c['name'] for c in list_source_columns(schema, table)]
    sql, outs = build_select_sql(
        schema=schema,
        table=table,
        source_columns=cols,
        transform=transform,
        top=min(max(1, int(top or 50)), 200),
    )
    with connection.cursor() as cur:
        cur.execute(sql)
        colnames = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall()
    records = []
    for row in rows:
        records.append({colnames[i]: row[i] for i in range(len(colnames))})
    return {
        'sql': sql,
        'columns': outs,
        'rows': records,
        'row_count': len(records),
    }


def get_source_def(definition: dict, source_id: str) -> dict:
    for s in definition.get('sources') or []:
        if isinstance(s, dict) and (s.get('id') or '') == source_id:
            return s
    raise ValueError(f'Source id not found: {source_id}')


def select_sql_for_source(definition: dict, source_id: str, *, top: int | None = None) -> tuple[str, list[dict[str, str]], dict]:
    from .catalog import list_source_columns

    src = get_source_def(definition, source_id)
    schema = src.get('schema') or 'dbo'
    table = src.get('table') or ''
    if not table:
        raise ValueError('Source table is required')
    transform = _transform_for_source(definition, source_id)
    cols = [c['name'] for c in list_source_columns(schema, table)]
    sql, outs = build_select_sql(
        schema=schema,
        table=table,
        source_columns=cols,
        transform=transform,
        top=top,
    )
    return sql, outs, src
