"""Small fixed working set for dashboard design (~1000 rows).

Power BI / SSMS / Join Wizard should hit this table (or the thin LIVE views),
never the heavy definition view VW_TAN_ALL_TICKETS.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from django.db import connection

logger = logging.getLogger(__name__)

SAMPLE_TABLE = 'tan_dashboard_sample'
SAMPLE_VIEW = 'VW_TAN_DASHBOARD_SAMPLE'
DEFAULT_ROW_CAP = 1000
SOURCE_LIVE = 'tan_all_tickets_live'


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def _table_exists(name: str) -> bool:
    with connection.cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, N\'U\')', [f'dbo.{name}'])
        row = cur.fetchone()
    return bool(row and row[0])


def ensure_dashboard_sample_table() -> None:
    if connection.vendor != 'microsoft':
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{SAMPLE_TABLE}', N'U') IS NULL
            CREATE TABLE dbo.{_q(SAMPLE_TABLE)} (
                [ticket_id] NVARCHAR(128) NOT NULL,
                [process_id] NVARCHAR(256) NOT NULL,
                [title] NVARCHAR(500) NOT NULL,
                [manager] NVARCHAR(256) NOT NULL,
                [creator] NVARCHAR(256) NOT NULL,
                [create_time] NVARCHAR(64) NOT NULL,
                [description] NVARCHAR(MAX) NOT NULL CONSTRAINT [DF_{SAMPLE_TABLE}_desc] DEFAULT (N''),
                [refreshed_at] DATETIME2 NOT NULL,
                CONSTRAINT [PK_{SAMPLE_TABLE}] PRIMARY KEY CLUSTERED ([ticket_id])
            ) WITH (DATA_COMPRESSION = PAGE)
            """
        )
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{SAMPLE_TABLE}', N'U') IS NOT NULL
               AND COL_LENGTH(N'dbo.{SAMPLE_TABLE}', N'description') IS NULL
            BEGIN
                ALTER TABLE dbo.{_q(SAMPLE_TABLE)}
                    ADD [description] NVARCHAR(MAX) NOT NULL
                        CONSTRAINT [DF_{SAMPLE_TABLE}_desc] DEFAULT (N'');
            END
            """
        )
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{SAMPLE_TABLE}', N'U') IS NOT NULL
               AND NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{SAMPLE_TABLE}')
                      AND name = N'IX_tan_dash_sample_create'
               )
            BEGIN
                BEGIN TRY
                    CREATE NONCLUSTERED INDEX IX_tan_dash_sample_create
                        ON dbo.{_q(SAMPLE_TABLE)} ([create_time] DESC)
                        INCLUDE ([ticket_id], [process_id], [title], [manager], [creator])
                        WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def deploy_dashboard_sample_view() -> str:
    if connection.vendor != 'microsoft':
        raise RuntimeError('SQL Server required.')
    ensure_dashboard_sample_table()
    with connection.cursor() as cur:
        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.{_q(SAMPLE_VIEW)} AS
            SELECT
                [ticket_id] AS [Ticket ID],
                [process_id] AS [Process ID],
                [title] AS [Title],
                [manager] AS [Manager],
                [creator] AS [Creator],
                [create_time] AS [Create Time],
                [description] AS [Description],
                [refreshed_at] AS [Refreshed At]
            FROM dbo.{_q(SAMPLE_TABLE)} WITH (NOLOCK)
            """
        )
    return SAMPLE_VIEW


def refresh_dashboard_sample(*, row_cap: int = DEFAULT_ROW_CAP) -> dict[str, Any]:
    """Copy newest N rows from tan_all_tickets_live into the sample table.

    Sub-second when live table exists. Does NOT touch the heavy definition view.
    """
    if connection.vendor != 'microsoft':
        return {'ok': False, 'rows': 0, 'error': 'SQL Server required'}
    cap = max(1, min(int(row_cap or DEFAULT_ROW_CAP), 50_000))
    ensure_dashboard_sample_table()
    deploy_dashboard_sample_view()
    if not _table_exists(SOURCE_LIVE):
        return {
            'ok': False,
            'rows': 0,
            'error': (
                f'{SOURCE_LIVE} missing — run: '
                'python manage.py deploy_tan_sftp_views --fast'
            ),
        }
    stg = f'{SAMPLE_TABLE}__bld'
    if not re.fullmatch(r'[A-Za-z0-9_]+', stg):
        return {'ok': False, 'rows': 0, 'error': 'bad staging name'}
    with connection.cursor() as cur:
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stg}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(stg)}'
        )
        cur.execute(
            "SELECT CASE WHEN COL_LENGTH(%s, N'description') IS NULL THEN 0 ELSE 1 END",
            [f'dbo.{SOURCE_LIVE}'],
        )
        has_desc = bool(cur.fetchone()[0])
        desc_expr = (
            "ISNULL([description], N'') AS [description]"
            if has_desc
            else "CAST(N'' AS NVARCHAR(MAX)) AS [description]"
        )
        cur.execute(
            f"""
            SELECT TOP ({cap})
                [ticket_id], [process_id], [title], [manager], [creator],
                [create_time],
                {desc_expr},
                SYSUTCDATETIME() AS [refreshed_at]
            INTO dbo.{_q(stg)}
            FROM dbo.{_q(SOURCE_LIVE)} WITH (NOLOCK)
            ORDER BY [create_time] DESC, [ticket_id] DESC
            """
        )
        cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(stg)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0])
        cur.execute(f'TRUNCATE TABLE dbo.{_q(SAMPLE_TABLE)}')
        cur.execute(
            f"""
            INSERT INTO dbo.{_q(SAMPLE_TABLE)} (
                [ticket_id], [process_id], [title], [manager], [creator],
                [create_time], [description], [refreshed_at]
            )
            SELECT
                [ticket_id], [process_id], [title], [manager], [creator],
                [create_time], ISNULL([description], N''), [refreshed_at]
            FROM dbo.{_q(stg)} WITH (NOLOCK)
            """
        )
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stg}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(stg)}'
        )
    logger.info('Dashboard sample refreshed: %s row(s) (cap=%s)', count, cap)
    return {
        'ok': True,
        'rows': count,
        'row_cap': cap,
        'table': SAMPLE_TABLE,
        'view': SAMPLE_VIEW,
        'source': SOURCE_LIVE,
    }
