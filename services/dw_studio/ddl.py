"""CREATE TABLE helpers for Dimension / Fact destinations."""
from __future__ import annotations

from typing import Any

from .connections import get_dw_connection
from .security import quote_ident, quote_table, safe_column_list, validate_sql_type
from .transform_sql import resolve_output_columns, select_sql_for_source


def table_exists(profile, schema: str, table: str) -> bool:
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1 FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND TABLE_TYPE = 'BASE TABLE'
            """,
            [schema or 'dbo', table],
        )
        return cur.fetchone() is not None


def _col_defs_from_outputs(outputs: list[dict[str, str]], include_names: list[str]) -> list[str]:
    wanted = set(safe_column_list(include_names))
    by_name = {o['name']: o for o in outputs}
    defs = []
    for name in include_names:
        o = by_name.get(name)
        if not o:
            raise ValueError(f'Column {name!r} not in transform output')
        sql_type = validate_sql_type(o.get('sql_type') or 'NVARCHAR(255)')
        defs.append(f'{quote_ident(name)} {sql_type} NULL')
    missing = wanted - set(by_name)
    if missing:
        raise ValueError(f'Unknown columns: {sorted(missing)}')
    return defs


def build_dimension_ddl(
    *,
    definition: dict,
    dim: dict,
) -> str:
    source_id = dim.get('from_source') or ''
    _, outputs, _ = select_sql_for_source(definition, source_id, top=None)
    schema = dim.get('dest_schema') or 'dbo'
    table = dim.get('dest_table') or ''
    if not table:
        raise ValueError('Dimension dest_table is required')
    keys = safe_column_list(list(dim.get('business_keys') or []))
    attrs = safe_column_list(list(dim.get('attributes') or []))
    if not keys:
        raise ValueError('Dimension business_keys required')
    cols = []
    seen = set()
    for name in keys + attrs:
        if name in seen:
            continue
        seen.add(name)
        cols.append(name)
    col_sql = _col_defs_from_outputs(outputs, cols)
    sk = quote_ident('DW_SK')
    fq = quote_table(schema, table)
    return (
        f'CREATE TABLE {fq} (\n'
        f'  {sk} BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,\n'
        f'  {", ".join(col_sql)},\n'
        f'  [DW_LOADED_AT] DATETIME2 NOT NULL CONSTRAINT '
        f'[DF_{table}_loaded] DEFAULT SYSUTCDATETIME()\n'
        f')'
    )


def build_fact_ddl(
    *,
    definition: dict,
    fact: dict,
) -> str:
    source_id = fact.get('from_source') or ''
    _, outputs, _ = select_sql_for_source(definition, source_id, top=None)
    schema = fact.get('dest_schema') or 'dbo'
    table = fact.get('dest_table') or ''
    if not table:
        raise ValueError('Fact dest_table is required')
    grain = safe_column_list(list(fact.get('grain') or []))
    measures = fact.get('measures') or []
    dim_links = fact.get('dim_links') or []
    col_parts = []
    for g in grain:
        o = next((x for x in outputs if x['name'] == g), None)
        sql_type = validate_sql_type((o or {}).get('sql_type') or 'NVARCHAR(255)')
        col_parts.append(f'{quote_ident(g)} {sql_type} NULL')
    for link in dim_links:
        if not isinstance(link, dict):
            continue
        sk = (link.get('sk_column') or 'DimSK').strip()
        safe_column_list([sk])
        col_parts.append(f'{quote_ident(sk)} BIGINT NULL')
    for m in measures:
        if not isinstance(m, dict):
            continue
        as_name = (m.get('as') or m.get('column') or '').strip()
        safe_column_list([as_name])
        sql_type = validate_sql_type(m.get('sql_type') or 'FLOAT')
        col_parts.append(f'{quote_ident(as_name)} {sql_type} NULL')
    if not col_parts:
        raise ValueError('Fact has no columns')
    fq = quote_table(schema, table)
    return (
        f'CREATE TABLE {fq} (\n'
        f'  {quote_ident("DW_FACT_ID")} BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,\n'
        f'  {", ".join(col_parts)},\n'
        f'  [DW_LOADED_AT] DATETIME2 NOT NULL CONSTRAINT '
        f'[DF_{table}_loaded] DEFAULT SYSUTCDATETIME()\n'
        f')'
    )


def ensure_dimension_table(profile, definition: dict, dim: dict) -> dict[str, Any]:
    schema = dim.get('dest_schema') or 'dbo'
    table = dim.get('dest_table') or ''
    if table_exists(profile, schema, table):
        return {'created': False, 'schema': schema, 'table': table}
    ddl = build_dimension_ddl(definition=definition, dim=dim)
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(ddl)
    return {'created': True, 'schema': schema, 'table': table, 'ddl': ddl}


def ensure_fact_table(profile, definition: dict, fact: dict) -> dict[str, Any]:
    schema = fact.get('dest_schema') or 'dbo'
    table = fact.get('dest_table') or ''
    if table_exists(profile, schema, table):
        return {'created': False, 'schema': schema, 'table': table}
    ddl = build_fact_ddl(definition=definition, fact=fact)
    conn = get_dw_connection(profile)
    with conn.cursor() as cur:
        cur.execute(ddl)
    return {'created': True, 'schema': schema, 'table': table, 'ddl': ddl}


def create_missing_tables(profile, definition: dict) -> dict[str, Any]:
    dims = []
    facts = []
    for dim in definition.get('dimensions') or []:
        if isinstance(dim, dict):
            dims.append(ensure_dimension_table(profile, definition, dim))
    for fact in definition.get('facts') or []:
        if isinstance(fact, dict):
            facts.append(ensure_fact_table(profile, definition, fact))
    return {'dimensions': dims, 'facts': facts}
