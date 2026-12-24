"""Ticket Description materialization from TBL_WF*_DATASOURCE *DESC* columns.

All Tickets / QA / Workflow lists join dbo.tan_ticket_descriptions_live
(PROCESSID -> one preferred description text). Workflow detail still uses the
full multi-field path in ticket_analysis_new_workflow_page.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from django.db import connection

logger = logging.getLogger(__name__)

DESC_LIVE_TABLE = 'tan_ticket_descriptions_live'
DESC_LIVE_VIEW = 'VW_TAN_TICKET_DESCRIPTIONS_LIVE'


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def _is_description_column(name: str) -> bool:
    key = (name or '').casefold()
    if not key or key.startswith('tan_') or key in {
        'natural_key', 'row_hash', 'imported_at', 'processid', 'orderid',
    }:
        return False
    return 'desc' in key or 'decript' in key


def _score_description_column(name: str) -> int:
    """Higher = better default list Description (creator / main form text)."""
    u = (name or '').upper()
    score = 0
    if u.endswith('DESCRIPTION_') or u.endswith('DESCRIP_'):
        score += 40
    if u.endswith('DESC_'):
        score += 25
    if u.startswith('C') and 'DESC' in u:
        score += 30  # CNRDESCRIPTION_, CAIDESC_, …
    if u in {'CNRDESCRIPTION_', 'CAIDESC_', 'CDRDESCRIPTION_', 'CVMRDESCRIPTION_'}:
        score += 20
    if 'REJECT' in u or 'REASON' in u or 'ATTACH' in u:
        score -= 40
    if 'FILE' in u or 'ASSIGN' in u:
        score -= 20
    return score


def discover_wf_datasource_tables() -> list[str]:
    """All dbo tan_sftp_TBL_WF*_DATASOURCE / TBL_WF*_DATASOURCE tables."""
    if connection.vendor != 'microsoft':
        return []
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT t.name
            FROM sys.tables t
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo'
              AND (
                    t.name LIKE N'tan_sftp_TBL_WF%_DATASOURCE'
                 OR t.name LIKE N'TBL_WF%_DATASOURCE'
              )
            ORDER BY t.name
            """
        )
        return [str(row[0]) for row in cur.fetchall()]


def _table_columns(table: str) -> list[str]:
    if not re.fullmatch(r'[A-Za-z0-9_]+', table or ''):
        return []
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT c.name
            FROM sys.columns c
            INNER JOIN sys.tables t ON t.object_id = c.object_id
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name = %s
            ORDER BY c.column_id
            """,
            [table],
        )
        return [str(row[0]) for row in cur.fetchall()]


def preferred_description_column(table: str) -> str | None:
    cols = [c for c in _table_columns(table) if _is_description_column(c)]
    if not cols:
        return None
    cols.sort(key=lambda c: (-_score_description_column(c), c.casefold()))
    return cols[0]


def ensure_descriptions_live_table() -> None:
    if connection.vendor != 'microsoft':
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{DESC_LIVE_TABLE}', N'U') IS NULL
            CREATE TABLE dbo.{_q(DESC_LIVE_TABLE)} (
                [process_id] NVARCHAR(256) NOT NULL,
                [ticket_type] NVARCHAR(32) NOT NULL,
                [description] NVARCHAR(MAX) NOT NULL,
                [source_table] NVARCHAR(256) NOT NULL,
                [source_column] NVARCHAR(256) NOT NULL,
                [refreshed_at] DATETIME2 NOT NULL,
                CONSTRAINT [PK_{DESC_LIVE_TABLE}] PRIMARY KEY CLUSTERED ([process_id])
            ) WITH (DATA_COMPRESSION = PAGE)
            """
        )
        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.{_q(DESC_LIVE_VIEW)} AS
            SELECT
                [process_id] AS [Process ID],
                [ticket_type] AS [Ticket Type],
                [description] AS [Description],
                [source_table] AS [Source Table],
                [source_column] AS [Source Column],
                [refreshed_at] AS [Refreshed At]
            FROM dbo.{_q(DESC_LIVE_TABLE)} WITH (NOLOCK)
            """
        )


def _ticket_type_from_table(table: str) -> str:
    m = re.search(r'TBL_WF([A-Za-z0-9]+)_DATASOURCE$', table or '', re.I)
    if not m:
        return ''
    code = m.group(1).upper()
    return 'OPS' if code == 'OCP' else code


def refresh_ticket_descriptions_live() -> dict[str, Any]:
    """Rebuild process_id -> preferred Description from every WF datasource table."""
    if connection.vendor != 'microsoft':
        return {'ok': False, 'rows': 0, 'tables': 0}
    ensure_descriptions_live_table()
    tables = discover_wf_datasource_tables()
    parts: list[str] = []
    used: list[tuple[str, str, str]] = []
    for table in tables:
        if not re.fullmatch(r'[A-Za-z0-9_]+', table):
            continue
        cols = _table_columns(table)
        if 'PROCESSID' not in {c.upper() for c in cols}:
            continue
        col = preferred_description_column(table)
        if not col or not re.fullmatch(r'[A-Za-z0-9_]+', col):
            continue
        ttype = _ticket_type_from_table(table).replace("'", "''")
        parts.append(
            f"""
            SELECT
                CAST(LEFT(LTRIM(RTRIM(d.PROCESSID)), 256) AS NVARCHAR(256)) AS [process_id],
                N'{ttype}' AS [ticket_type],
                CAST(LTRIM(RTRIM(CAST(d.{_q(col)} AS NVARCHAR(MAX)))) AS NVARCHAR(MAX)) AS [description],
                N'{table}' AS [source_table],
                N'{col}' AS [source_column]
            FROM dbo.{_q(table)} AS d WITH (NOLOCK)
            WHERE NULLIF(LTRIM(RTRIM(d.PROCESSID)), N'') IS NOT NULL
              AND NULLIF(LTRIM(RTRIM(CAST(d.{_q(col)} AS NVARCHAR(MAX)))), N'') IS NOT NULL
              AND LEN(LTRIM(RTRIM(CAST(d.{_q(col)} AS NVARCHAR(MAX))))) >= 8
            """
        )
        used.append((table, col, ttype))
    stg = f'{DESC_LIVE_TABLE}__bld'
    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 600000')
        except Exception:
            pass
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stg}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(stg)}'
        )
        if not parts:
            cur.execute(f'TRUNCATE TABLE dbo.{_q(DESC_LIVE_TABLE)}')
            logger.warning('No datasource description columns found')
            return {'ok': True, 'rows': 0, 'tables': 0, 'used': []}
        union_sql = '\nUNION ALL\n'.join(parts)
        # One description per process: prefer longer text, then first table order.
        cur.execute(
            f"""
            SELECT
                process_id,
                ticket_type,
                description,
                source_table,
                source_column,
                SYSUTCDATETIME() AS refreshed_at
            INTO dbo.{_q(stg)}
            FROM (
                SELECT
                    u.*,
                    ROW_NUMBER() OVER (
                        PARTITION BY u.process_id
                        ORDER BY LEN(u.description) DESC, u.source_table
                    ) AS rn
                FROM (
                    {union_sql}
                ) AS u
            ) AS ranked
            WHERE rn = 1
            """
        )
        cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(stg)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0])
        cur.execute(f'TRUNCATE TABLE dbo.{_q(DESC_LIVE_TABLE)}')
        cur.execute(
            f"""
            INSERT INTO dbo.{_q(DESC_LIVE_TABLE)} (
                [process_id], [ticket_type], [description],
                [source_table], [source_column], [refreshed_at]
            )
            SELECT
                [process_id], [ticket_type], [description],
                [source_table], [source_column], [refreshed_at]
            FROM dbo.{_q(stg)} WITH (NOLOCK)
            """
        )
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stg}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(stg)}'
        )
    logger.info(
        'Ticket descriptions live refreshed: %s row(s) from %s table(s)',
        count,
        len(used),
    )
    return {'ok': True, 'rows': count, 'tables': len(used), 'used': used}
