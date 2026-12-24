"""Dimension (SCD Type1) and Fact load into destination DW."""
from __future__ import annotations

import logging
from typing import Any

from django.db import connection as source_connection

from .connections import get_dw_connection
from .security import quote_ident, quote_table, safe_column_list
from .transform_sql import select_sql_for_source

logger = logging.getLogger(__name__)


def _fetch_source_rows(sql: str, *, batch_size: int = 5000):
    with source_connection.cursor() as cur:
        cur.execute(sql)
        colnames = [d[0] for d in cur.description] if cur.description else []
        while True:
            rows = cur.fetchmany(batch_size)
            if not rows:
                break
            yield colnames, rows


def load_dimension(
    profile,
    definition: dict,
    dim: dict,
    *,
    batch_size: int = 5000,
    log=None,
) -> dict[str, Any]:
    """MERGE distinct business keys + attributes (SCD Type1)."""
    def _log(msg: str) -> None:
        if log:
            log(msg)
        else:
            logger.info(msg)

    source_id = dim.get('from_source') or ''
    select_sql, outputs, _ = select_sql_for_source(definition, source_id, top=None)
    keys = safe_column_list(list(dim.get('business_keys') or []))
    attrs = safe_column_list(list(dim.get('attributes') or []))
    cols = []
    for c in keys + attrs:
        if c not in cols:
            cols.append(c)
    schema = dim.get('dest_schema') or 'dbo'
    table = dim.get('dest_table') or ''
    fq = quote_table(schema, table)
    dest = get_dw_connection(profile)

    # Distinct projection of needed columns from transformed source
    out_names = {o['name'] for o in outputs}
    for c in cols:
        if c not in out_names:
            raise ValueError(f'Dimension column {c!r} missing from transform output')
    proj = ', '.join(quote_ident(c) for c in cols)
    distinct_sql = f'SELECT DISTINCT {proj} FROM ({select_sql}) AS _dw_src'

    inserted = 0
    updated = 0
    read = 0
    key_join = ' AND '.join(
        f't.{quote_ident(k)} = s.{quote_ident(k)}' for k in keys
    )
    update_set = ', '.join(
        f't.{quote_ident(a)} = s.{quote_ident(a)}' for a in attrs
    ) if attrs else ''
    insert_cols = ', '.join(quote_ident(c) for c in cols)
    insert_vals = ', '.join(f's.{quote_ident(c)}' for c in cols)

    with dest.cursor() as dcur:
        for colnames, rows in _fetch_source_rows(distinct_sql, batch_size=batch_size):
            if not rows:
                continue
            # Build temp values via multi-row INSERT into table variable pattern:
            # use per-row MERGE for correctness on mssql without TVP complexity.
            idx = {n: i for i, n in enumerate(colnames)}
            for row in rows:
                read += 1
                params = []
                select_parts = []
                for c in cols:
                    select_parts.append(f'%s AS {quote_ident(c)}')
                    params.append(row[idx[c]])
                src_select = 'SELECT ' + ', '.join(select_parts)
                if update_set:
                    merge_sql = f"""
                    MERGE {fq} AS t
                    USING ({src_select}) AS s
                    ON {key_join}
                    WHEN MATCHED THEN UPDATE SET {update_set}, t.[DW_LOADED_AT] = SYSUTCDATETIME()
                    WHEN NOT MATCHED THEN INSERT ({insert_cols}) VALUES ({insert_vals});
                    """
                else:
                    merge_sql = f"""
                    MERGE {fq} AS t
                    USING ({src_select}) AS s
                    ON {key_join}
                    WHEN NOT MATCHED THEN INSERT ({insert_cols}) VALUES ({insert_vals});
                    """
                dcur.execute(merge_sql, params)
                # @@ROWCOUNT after MERGE is not insert-vs-update split; count reads.
            updated += 0  # opaque
    _log(f'Dimension {schema}.{table}: processed {read} distinct row(s)')
    return {
        'id': dim.get('id') or table,
        'table': f'{schema}.{table}',
        'rows_read': read,
        'rows_inserted': inserted,
        'rows_updated': updated,
    }


def load_fact(
    profile,
    definition: dict,
    fact: dict,
    *,
    batch_size: int = 5000,
    log=None,
) -> dict[str, Any]:
    """INSERT fact rows with optional Dim SK lookups (LEFT JOIN on dest)."""
    def _log(msg: str) -> None:
        if log:
            log(msg)
        else:
            logger.info(msg)

    source_id = fact.get('from_source') or ''
    select_sql, outputs, _ = select_sql_for_source(definition, source_id, top=None)
    grain = safe_column_list(list(fact.get('grain') or []))
    measures = [m for m in (fact.get('measures') or []) if isinstance(m, dict)]
    dim_links = [d for d in (fact.get('dim_links') or []) if isinstance(d, dict)]
    dims_by_id = {
        (d.get('id') or ''): d
        for d in (definition.get('dimensions') or [])
        if isinstance(d, dict)
    }
    schema = fact.get('dest_schema') or 'dbo'
    table = fact.get('dest_table') or ''
    fq = quote_table(schema, table)
    dest = get_dw_connection(profile)

    # Build enriched SELECT: source transform + SK lookups via OPENQUERY-style
    # two-phase: pull source batches, then resolve SKs on dest.
    out_idx_names = [o['name'] for o in outputs]
    measure_names = []
    for m in measures:
        as_name = (m.get('as') or m.get('column') or '').strip()
        col = (m.get('column') or as_name).strip()
        safe_column_list([as_name, col] if col != as_name else [as_name])
        measure_names.append((col, as_name, (m.get('agg') or 'NONE').upper()))

    mode = ((definition.get('load') or {}).get('mode') or 'merge').lower()
    inserted = 0
    read = 0

    with dest.cursor() as dcur:
        if mode == 'replace':
            dcur.execute(f'TRUNCATE TABLE {fq}')
            _log(f'Truncated {schema}.{table}')

        for colnames, rows in _fetch_source_rows(select_sql, batch_size=batch_size):
            idx = {n: i for i, n in enumerate(colnames)}
            for row in rows:
                read += 1
                sk_values = {}
                for link in dim_links:
                    dim = dims_by_id.get(link.get('dim_id') or '')
                    if not dim:
                        raise ValueError(f'Unknown dim_id {link.get("dim_id")!r}')
                    sk_col = (link.get('sk_column') or 'DimSK').strip()
                    src_keys = safe_column_list(list(link.get('source_keys') or []))
                    biz_keys = safe_column_list(list(dim.get('business_keys') or []))
                    if len(src_keys) != len(biz_keys):
                        raise ValueError(f'Dim link {sk_col}: source_keys/business_keys length mismatch')
                    dim_fq = quote_table(dim.get('dest_schema') or 'dbo', dim.get('dest_table') or '')
                    where = ' AND '.join(
                        f'{quote_ident(bk)} = %s' for bk in biz_keys
                    )
                    params = [row[idx[sk]] for sk in src_keys]
                    dcur.execute(
                        f'SELECT TOP 1 {quote_ident("DW_SK")} FROM {dim_fq} WHERE {where}',
                        params,
                    )
                    found = dcur.fetchone()
                    sk_values[sk_col] = found[0] if found else None

                insert_cols = []
                placeholders = []
                params = []
                for g in grain:
                    insert_cols.append(quote_ident(g))
                    placeholders.append('%s')
                    params.append(row[idx[g]])
                for sk_col, sk_val in sk_values.items():
                    insert_cols.append(quote_ident(sk_col))
                    placeholders.append('%s')
                    params.append(sk_val)
                for col, as_name, agg in measure_names:
                    insert_cols.append(quote_ident(as_name))
                    placeholders.append('%s')
                    # Aggregation across full set is deferred; store raw measure value.
                    params.append(row[idx[col]])

                if mode == 'merge' and grain:
                    on_clause = ' AND '.join(
                        f't.{quote_ident(g)} = s.{quote_ident(g)}' for g in grain
                    )
                    # Build USING select
                    using_parts = []
                    using_params = []
                    # Map insert_cols back to values — rebuild from grain/sk/measures
                    col_val_pairs = []
                    pi = 0
                    # Re-collect in same order
                    vals = []
                    names = []
                    for g in grain:
                        names.append(g)
                        vals.append(row[idx[g]])
                    for sk_col, sk_val in sk_values.items():
                        names.append(sk_col)
                        vals.append(sk_val)
                    for col, as_name, agg in measure_names:
                        names.append(as_name)
                        vals.append(row[idx[col]])
                    using_select = 'SELECT ' + ', '.join(
                        f'%s AS {quote_ident(n)}' for n in names
                    )
                    update_set = ', '.join(
                        f't.{quote_ident(as_name)} = s.{quote_ident(as_name)}'
                        for col, as_name, agg in measure_names
                    )
                    for sk_col in sk_values:
                        if update_set:
                            update_set += f', t.{quote_ident(sk_col)} = s.{quote_ident(sk_col)}'
                        else:
                            update_set = f't.{quote_ident(sk_col)} = s.{quote_ident(sk_col)}'
                    insert_list = ', '.join(quote_ident(n) for n in names)
                    insert_s = ', '.join(f's.{quote_ident(n)}' for n in names)
                    if update_set:
                        sql = f"""
                        MERGE {fq} AS t
                        USING ({using_select}) AS s
                        ON {on_clause}
                        WHEN MATCHED THEN UPDATE SET {update_set}, t.[DW_LOADED_AT] = SYSUTCDATETIME()
                        WHEN NOT MATCHED THEN INSERT ({insert_list}) VALUES ({insert_s});
                        """
                    else:
                        sql = f"""
                        MERGE {fq} AS t
                        USING ({using_select}) AS s
                        ON {on_clause}
                        WHEN NOT MATCHED THEN INSERT ({insert_list}) VALUES ({insert_s});
                        """
                    dcur.execute(sql, vals)
                else:
                    sql = (
                        f'INSERT INTO {fq} ({", ".join(insert_cols)}) '
                        f'VALUES ({", ".join(placeholders)})'
                    )
                    dcur.execute(sql, params)
                inserted += 1

    _log(f'Fact {schema}.{table}: loaded {inserted} row(s) from {read} source row(s)')
    return {
        'id': fact.get('id') or table,
        'table': f'{schema}.{table}',
        'rows_read': read,
        'rows_written': inserted,
    }
