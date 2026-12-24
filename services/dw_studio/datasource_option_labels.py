"""
Link tan_sftp_TBL_*_DATASOURCE columns → FORMCONF_OPTIONS.OPTIONLABEL via option id.

Join key (as used across TAN / PBI):
  datasource.<column>  =  FORMCONF_OPTIONS._csv_ID
and each option row also carries DATASOURCEID (form-field datasource group).

Creates:
  dbo.tan_dim_formconf_option          — indexed lookup (option_id, DATASOURCEID, OPTIONLABEL)
  dbo.VW_<datasource_table>_labeled    — source columns + <COL>_OPTIONLABEL + <COL>_DATASOURCEID
"""
from __future__ import annotations

import logging
import re
from typing import Any

from django.db import connection

try:
    from .security import IDENT_RE  # type: ignore
except Exception:  # pragma: no cover - OPS may ship this module alone
    IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')

logger = logging.getLogger(__name__)

FORM_TABLE = 'tan_sftp_TBL_FORMCONF_OPTIONS'
DIM_TABLE = 'tan_dim_formconf_option'
SKIP_COLUMNS = {
    'tan_row_id', 'natural_key', 'row_hash', 'imported_at',
    'PROCESSID', 'WORKITEMINDEX', 'ORDERID', 'SAVEORSUBMIT', 'LASTSUBMIT',
    'CURSTEPID', 'NEXTSTEPID', 'PROCESSDEFINITIONID', 'CUSTOMORDERID',
    'NEXTPRINCIPAL', 'NEXTTRANSITIONID', 'PROCESSSTATUS', 'PROJECTID',
    'ETLFLAG', 'COUNTRYCODE',
}
DATASOURCE_TABLE_RE = re.compile(r'^tan_sftp_TBL_.+_DATASOURCE$', re.IGNORECASE)


def _q(name: str) -> str:
    if not IDENT_RE.match(name or ''):
        raise ValueError(f'Invalid identifier: {name!r}')
    return f'[{name}]'


def list_datasource_tables() -> list[str]:
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT TABLE_NAME
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo'
              AND TABLE_TYPE = 'BASE TABLE'
              AND TABLE_NAME LIKE N'tan_sftp_TBL_%_DATASOURCE'
            ORDER BY TABLE_NAME
            """
        )
        return [r[0] for r in cur.fetchall()]


def ensure_formconf_option_dim() -> dict[str, Any]:
    """Materialize indexed option lookup including DATASOURCEID + OPTIONLABEL."""
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{DIM_TABLE}', N'U') IS NOT NULL
                DROP TABLE dbo.{_q(DIM_TABLE)};
            """
        )
        cur.execute(
            f"""
            SELECT
                LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID))) AS option_id,
                MAX(LTRIM(RTRIM(CONVERT(nvarchar(80), DATASOURCEID)))) AS DATASOURCEID,
                MAX(NULLIF(NULLIF(LTRIM(RTRIM(OPTIONLABEL)), N''), N'None')) AS OPTIONLABEL
            INTO dbo.{_q(DIM_TABLE)}
            FROM dbo.{_q(FORM_TABLE)} WITH (NOLOCK)
            WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID))), N'') IS NOT NULL
            GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID)));
            """
        )
        cur.execute(
            f"""
            CREATE UNIQUE CLUSTERED INDEX IX_{DIM_TABLE}_option_id
                ON dbo.{_q(DIM_TABLE)}(option_id);
            """
        )
        cur.execute(
            f"""
            CREATE NONCLUSTERED INDEX IX_{DIM_TABLE}_datasourceid
                ON dbo.{_q(DIM_TABLE)}(DATASOURCEID)
                INCLUDE (option_id, OPTIONLABEL);
            """
        )
        cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(DIM_TABLE)}')
        row_count = int((cur.fetchone() or [0])[0] or 0)
    return {'dim_table': DIM_TABLE, 'row_count': row_count}


def _business_columns(table: str) -> list[str]:
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            [table],
        )
        cols = [r[0] for r in cur.fetchall()]
    return [c for c in cols if c and c not in SKIP_COLUMNS and not c.startswith('tan_')]


def discover_option_columns(
    table: str,
    *,
    sample_size: int = 800,
    min_hit_ratio: float = 0.25,
    min_hits: int = 3,
) -> list[dict[str, Any]]:
    """
    Find columns whose non-null sample values match tan_dim_formconf_option.option_id.
    """
    cols = _business_columns(table)
    found: list[dict[str, Any]] = []
    tq = _q(table)
    with connection.cursor() as cur:
        # Ensure dim exists
        cur.execute(
            f"SELECT OBJECT_ID(N'dbo.{DIM_TABLE}', N'U')"
        )
        if not cur.fetchone()[0]:
            ensure_formconf_option_dim()

        for col in cols:
            cq = _q(col)
            sql = f"""
            SELECT
                COUNT(*) AS sampled,
                SUM(CASE WHEN dim.option_id IS NOT NULL THEN 1 ELSE 0 END) AS hits,
                MAX(dim.DATASOURCEID) AS sample_datasourceid
            FROM (
                SELECT TOP ({int(sample_size)})
                    LTRIM(RTRIM(CONVERT(nvarchar(80), {cq}))) AS v
                FROM dbo.{tq} WITH (NOLOCK)
                WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), {cq}))), N'') IS NOT NULL
            ) s
            LEFT JOIN dbo.{_q(DIM_TABLE)} dim ON dim.option_id = s.v
            """
            try:
                cur.execute(sql)
                sampled, hits, dsid = cur.fetchone()
            except Exception as exc:
                logger.warning('option-column probe failed %s.%s: %s', table, col, exc)
                continue
            sampled = int(sampled or 0)
            hits = int(hits or 0)
            if sampled <= 0:
                continue
            ratio = hits / sampled
            if hits >= min_hits and ratio >= min_hit_ratio:
                found.append({
                    'table': table,
                    'column': col,
                    'sampled': sampled,
                    'hits': hits,
                    'hit_ratio': round(ratio, 3),
                    'sample_datasourceid': dsid or '',
                })
    found.sort(key=lambda x: (-x['hit_ratio'], x['column']))
    return found


def build_labeled_view_sql(table: str, option_columns: list[str]) -> str:
    """CREATE OR ALTER VIEW that adds *_OPTIONLABEL and *_DATASOURCEID per option column."""
    if not option_columns:
        raise ValueError(f'No option columns for {table}')
    view_name = f'VW_{table}_labeled'
    if not IDENT_RE.match(view_name):
        raise ValueError(f'Bad view name {view_name}')

    select_parts = [f'd.*']
    joins = []
    for i, col in enumerate(option_columns):
        alias = f'o{i}'
        select_parts.append(
            f'{alias}.OPTIONLABEL AS {_q(col + "_OPTIONLABEL")}'
        )
        select_parts.append(
            f'{alias}.DATASOURCEID AS {_q(col + "_DATASOURCEID")}'
        )
        joins.append(
            f"""
LEFT JOIN dbo.{_q(DIM_TABLE)} AS {alias}
  ON {alias}.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_q(col)})))
""".rstrip()
        )
    body = (
        f"SELECT\n  " + ',\n  '.join(select_parts) + f"\nFROM dbo.{_q(table)} AS d WITH (NOLOCK)\n"
        + '\n'.join(joins)
    )
    sql = f'CREATE OR ALTER VIEW dbo.{_q(view_name)} AS\n{body};'
    return sql


def deploy_labeled_view(table: str, option_columns: list[str] | None = None) -> dict[str, Any]:
    if option_columns is None:
        discovered = discover_option_columns(table)
        option_columns = [c['column'] for c in discovered]
    else:
        discovered = [{'column': c} for c in option_columns]
    if not option_columns:
        return {
            'table': table,
            'ok': True,
            'skipped': True,
            'reason': 'No option-valued columns detected',
            'option_columns': [],
        }
    sql = build_labeled_view_sql(table, option_columns)
    with connection.cursor() as cur:
        cur.execute(sql)
    return {
        'table': table,
        'ok': True,
        'view': f'VW_{table}_labeled',
        'option_columns': option_columns,
        'column_details': discovered,
    }


def deploy_all_datasource_label_views(
    *,
    rebuild_dim: bool = True,
) -> dict[str, Any]:
    dim_info = ensure_formconf_option_dim() if rebuild_dim else {'dim_table': DIM_TABLE}
    tables = list_datasource_tables()
    results = []
    mapping = []  # flat report: table, column, datasourceid
    for table in tables:
        try:
            discovered = discover_option_columns(table)
            cols = [c['column'] for c in discovered]
            res = deploy_labeled_view(table, cols)
            results.append(res)
            for c in discovered:
                mapping.append({
                    'table': table,
                    'column': c['column'],
                    'DATASOURCEID': c.get('sample_datasourceid') or '',
                    'hit_ratio': c.get('hit_ratio'),
                    'label_column': f"{c['column']}_OPTIONLABEL",
                    'datasourceid_column': f"{c['column']}_DATASOURCEID",
                })
        except Exception as exc:
            logger.exception('deploy labeled view failed for %s', table)
            results.append({'table': table, 'ok': False, 'error': str(exc)[:500]})
    ok_n = sum(1 for r in results if r.get('ok') and not r.get('skipped'))
    skip_n = sum(1 for r in results if r.get('skipped'))
    fail_n = sum(1 for r in results if not r.get('ok'))
    return {
        'dim': dim_info,
        'tables_total': len(tables),
        'views_created': ok_n,
        'skipped': skip_n,
        'failed': fail_n,
        'results': results,
        'field_mapping': mapping,
    }
