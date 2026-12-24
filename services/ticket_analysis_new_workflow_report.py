"""Materialize dbo.tan_workflow_steps_report + thin VW_TAN_WORKFLOW_STEPS.

All workflow step rows (no Reject-only filter), with full ticket Description and
resolved Phase/Next Phase names. Designed for multi-million-row Power BI /
SSMS reporting with PAGE compression and covering indexes.
"""
from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

LIVE_TABLE = 'tan_workflow_steps_report'
STG_TABLE = 'tan_workflow_steps_report__bld'
OLD_TABLE = 'tan_workflow_steps_report__old'
VIEW_MAIN = 'VW_TAN_WORKFLOW_STEPS'


def _connection():
    try:
        from .ticket_analysis_new_dest_db import get_tan_data_connection

        return get_tan_data_connection()
    except Exception:
        from django.db import connection as django_connection

        return django_connection


def _q(name: str) -> str:
    return '[' + str(name).replace(']', ']]') + ']'


def _exists(cur, name: str, kind: str = 'U') -> bool:
    cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
    row = cur.fetchone()
    return bool(row and row[0])


def _drop(cur, name: str, kind: str = 'U') -> None:
    if kind == 'V':
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{name}\', N\'V\') IS NOT NULL DROP VIEW dbo.{_q(name)}'
        )
    else:
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{name}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(name)}'
        )


def _resolve_source_table(cur, preferred: str) -> str | None:
    """Pick a usable denormalized steps table (ops may only have 2026 slice)."""
    for name in (
        preferred,
        'tan_pbi_workflow_steps_all',
        'tan_pbi_workflow_steps_2026',
        'tan_workflow_steps_report',  # last good report (rebuild in place)
    ):
        if name and _exists(cur, name, 'U'):
            return name
    return None


def refresh_workflow_steps_report(
    *,
    source_table: str = 'tan_pbi_workflow_steps_all',
    ensure_publish: bool = True,
) -> dict[str, Any]:
    """Rebuild material report table and wire thin views. Returns timing/row stats."""
    t0 = time.perf_counter()
    conn = _connection()
    with conn.cursor() as cur:
        resolved = _resolve_source_table(cur, source_table)

    if resolved is None and ensure_publish:
        with conn.cursor() as cur:
            has_fact = _exists(cur, 'tan_fact_workflow_step', 'U')
            has_dim = _exists(cur, 'tan_dim_ticket', 'U')
        if has_fact and has_dim:
            logger.info(
                'Workflow report: publish table missing but Fact/Dim present - publishing'
            )
            from .ticket_analysis_new_pbi_workflow_all_fast import publish_denormalized_table

            pub = publish_denormalized_table()
            logger.info('Workflow report: publish_denormalized_table -> %s', pub)
            with conn.cursor() as cur:
                resolved = _resolve_source_table(cur, source_table)

    with conn.cursor() as cur:
        if resolved is None:
            raise RuntimeError(
                'dbo.tan_pbi_workflow_steps_all missing. '
                'Run first: python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks'
            )
        # Never SELECT INTO from the live report into its own __bld while also
        # treating the live report as the only source after a failed PBI publish.
        if resolved == LIVE_TABLE and not _exists(cur, 'tan_pbi_workflow_steps_all', 'U'):
            # Allow rebuild-from-self only when no better source exists.
            pass
        source_table = resolved
        logger.info('Workflow report: using source dbo.%s', source_table)
        has_wi = _exists(cur, 'PBI_WorkitemName', 'U')
        has_desc = _exists(cur, 'tan_ticket_descriptions_live', 'U')

        # Fixed-length casts: source columns are often nvarchar(max) and cannot be
        # index keys. Description stays nvarchar(max) and is never indexed.
        phase = (
            "CONVERT(nvarchar(400), COALESCE(ph.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Phase]))), N''), CONVERT(nvarchar(200), s.[Action])))"
            if has_wi
            else "CONVERT(nvarchar(400), COALESCE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Phase]))), N''), CONVERT(nvarchar(200), s.[Action])))"
        )
        nxt = (
            "CONVERT(nvarchar(400), COALESCE(nx.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Next Phase]))), N'')))"
            if has_wi
            else "CONVERT(nvarchar(400), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Next Phase]))), N''))"
        )
        status = (
            "CONVERT(nvarchar(400), COALESCE(st.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Status]))), N''), CONVERT(nvarchar(200), s.[Action])))"
            if has_wi
            else "CONVERT(nvarchar(400), COALESCE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Status]))), N''), CONVERT(nvarchar(200), s.[Action])))"
        )
        desc_col = (
            "CAST(ISNULL(d.[description], N'') AS nvarchar(max))"
            if has_desc
            else "CAST(N'' AS nvarchar(max))"
        )
        wi_joins = ''
        if has_wi:
            wi_joins = """
            LEFT JOIN dbo.[PBI_WorkitemName] AS ph WITH (NOLOCK)
                ON ph.StepId = CONVERT(nvarchar(80), s.[Phase])
            LEFT JOIN dbo.[PBI_WorkitemName] AS nx WITH (NOLOCK)
                ON nx.StepId = CONVERT(nvarchar(80), s.[Next Phase])
            LEFT JOIN dbo.[PBI_WorkitemName] AS st WITH (NOLOCK)
                ON st.StepId = CONVERT(nvarchar(80), s.[Status])
            """
        desc_join = ''
        if has_desc:
            desc_join = """
            LEFT JOIN dbo.[tan_ticket_descriptions_live] AS d WITH (NOLOCK)
                ON d.process_id = CONVERT(nvarchar(256), s.[PROCESSID])
            """

        _drop(cur, STG_TABLE, 'U')
        logger.info('Workflow report: materializing %s from %s …', STG_TABLE, source_table)
        cur.execute(
            f"""
            SELECT
                CONVERT(nvarchar(256), s.[Ticket ID]) AS [Ticket ID],
                CONVERT(nvarchar(160), s.[PROCESSID]) AS [PROCESSID],
                s.[OpenInSDM],
                CONVERT(nvarchar(1000), s.[Title]) AS [Title],
                {desc_col} AS [Description],
                CONVERT(nvarchar(400), s.[Service Catalog]) AS [Service Catalog],
                CONVERT(nvarchar(400), s.[Workflow Name]) AS [Workflow Name],
                CONVERT(nvarchar(40), s.[Ticket Type]) AS [Ticket Type],
                CONVERT(nvarchar(400), s.[Project Name]) AS [Project Name],
                s.[Create Time],
                s.[Create Year],
                s.[Create Period Start Year],
                s.[Create Period],
                CONVERT(nvarchar(400), s.[Current Status]) AS [Current Status],
                CONVERT(nvarchar(400), s.[Current Assignee]) AS [Current Assignee],
                CONVERT(nvarchar(400), s.[Creator]) AS [Creator],
                CONVERT(nvarchar(200), s.[Action]) AS [Action],
                {phase} AS [Phase],
                CONVERT(nvarchar(80), s.[Phase]) AS [Phase Id],
                {status} AS [Status],
                {nxt} AS [Next Phase],
                CONVERT(nvarchar(80), s.[Next Phase]) AS [Next Phase Id],
                CONVERT(nvarchar(400), s.[Assign To]) AS [Assign To],
                CONVERT(nvarchar(400), s.[Operator]) AS [Operator],
                CONVERT(nvarchar(120), s.[Operator ID]) AS [Operator ID],
                CONVERT(nvarchar(400), s.[Running Activity]) AS [Running Activity],
                CAST(NULL AS nvarchar(max)) AS [Step Memo],
                CONVERT(nvarchar(400), s.[Manager]) AS [Manager],
                s.[Start Time],
                s.[End Time],
                s.[Last Step Time],
                CAST(CASE WHEN s.[Last Step Flag] = 1 THEN 1 ELSE 0 END AS bit) AS [Last Step Flag],
                s.[Finish Time],
                s.[Step Age],
                s.[Age]
            INTO dbo.{_q(STG_TABLE)}
            FROM dbo.{_q(source_table)} AS s WITH (NOLOCK)
            {wi_joins}
            {desc_join}
            OPTION (HASH JOIN, MAXDOP 4)
            """
        )

        logger.info('Workflow report: creating PAGE-compressed indexes …')
        # Action/Title/Phase are fixed-length above so they are valid index keys/includes.
        # Description (nvarchar(max)) is intentionally excluded from all indexes.
        # One DDL per execute — pyodbc/Django will not run multi-statement batches reliably.
        for ddl in (
            f"""
            CREATE CLUSTERED INDEX IX_{LIVE_TABLE}_create
                ON dbo.{_q(STG_TABLE)} ([Create Time], [Ticket ID])
                WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4, SORT_IN_TEMPDB = ON)
            """,
            f"""
            CREATE NONCLUSTERED INDEX IX_{LIVE_TABLE}_ticket
                ON dbo.{_q(STG_TABLE)} ([Ticket ID])
                INCLUDE ([PROCESSID], [Action], [Phase], [End Time])
                WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4, SORT_IN_TEMPDB = ON)
            """,
            f"""
            CREATE NONCLUSTERED INDEX IX_{LIVE_TABLE}_end
                ON dbo.{_q(STG_TABLE)} ([End Time], [Ticket Type], [Action])
                INCLUDE ([Ticket ID], [Phase], [Assign To], [Operator])
                WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4, SORT_IN_TEMPDB = ON)
            """,
            f"""
            CREATE NONCLUSTERED INDEX IX_{LIVE_TABLE}_type
                ON dbo.{_q(STG_TABLE)} ([Ticket Type], [Create Time])
                INCLUDE ([Ticket ID], [Title], [Action], [Phase])
                WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4, SORT_IN_TEMPDB = ON)
            """,
            f"""
            CREATE NONCLUSTERED INDEX IX_{LIVE_TABLE}_process
                ON dbo.{_q(STG_TABLE)} ([PROCESSID])
                INCLUDE ([Ticket ID], [End Time])
                WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4, SORT_IN_TEMPDB = ON)
            """,
        ):
            cur.execute(ddl)

        for v in (
            VIEW_MAIN,
            'VW_TAN_PBI_WORKFLOW_STEPS',
            'VW_TAN_PBI_WORKFLOW_STEPS_ALL',
            'VW_TAN_REJECT_BY_TARGET_TEAMS_PBI',
            'VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN',
        ):
            _drop(cur, v, 'V')

        _drop(cur, OLD_TABLE, 'U')
        if _exists(cur, LIVE_TABLE, 'U'):
            cur.execute(f"EXEC sp_rename N'dbo.{LIVE_TABLE}', N'{OLD_TABLE}'")
        cur.execute(f"EXEC sp_rename N'dbo.{STG_TABLE}', N'{LIVE_TABLE}'")
        _drop(cur, OLD_TABLE, 'U')

        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.{_q(VIEW_MAIN)}
            AS
            SELECT * FROM dbo.{_q(LIVE_TABLE)} WITH (NOLOCK)
            """
        )
        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.[VW_TAN_PBI_WORKFLOW_STEPS]
            AS
            SELECT * FROM dbo.{_q(VIEW_MAIN)}
            """
        )
        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.[VW_TAN_PBI_WORKFLOW_STEPS_ALL]
            AS
            SELECT * FROM dbo.{_q(LIVE_TABLE)} WITH (NOLOCK)
            """
        )
        cur.execute(
            """
            CREATE OR ALTER VIEW dbo.[VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN]
            AS
            SELECT
                v.*,
                CASE
                    WHEN v.[Phase] LIKE N'%Security Check%'
                      OR v.[Phase] LIKE N'%Security Approver%'
                      OR UPPER(REPLACE(ISNULL(v.[Assign To], N''), N'_', N'-'))
                         LIKE N'%MCI-SECURITY-APPROVER%'
                        THEN N'MCI-Security-Approver'
                    WHEN v.[Phase] LIKE N'%Herasat%'
                      OR v.[Phase] LIKE N'%ایمنی%'
                      OR UPPER(ISNULL(v.[Assign To], N'')) LIKE N'%HERASAT%'
                      OR ISNULL(v.[Assign To], N'') LIKE N'%ایمنی شبکه%'
                        THEN N'اداره کل ایمنی شبکه'
                    WHEN v.[Phase] LIKE N'%Request Analyze%'
                      OR v.[Phase] LIKE N'%RequestAnalyze%'
                      OR v.[Phase] LIKE N'%Analyze 1%'
                      OR v.[Phase] LIKE N'%Analyze1%'
                      OR v.[Phase] LIKE N'%Analyze One%'
                      OR v.[Phase] LIKE N'%Analyze Two%'
                      OR v.[Phase] LIKE N'%Analyze and Process%'
                      OR UPPER(REPLACE(REPLACE(ISNULL(v.[Assign To], N''), N'_', N'-'), N' ', N''))
                         LIKE N'%ICS-SM-REQUESTANALYZE%'
                        THEN N'ICS-SM-RequestAnalyze'
                    ELSE NULL
                END AS [Rejecting Team]
            FROM dbo.[VW_TAN_WORKFLOW_STEPS] AS v
            WHERE v.[Action] LIKE N'Reject%'
              AND v.[Ticket Type] IN (N'NR', N'VMR', N'PMR', N'PSR', N'OCP', N'OSR', N'PRJ')
              AND v.[End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
            """
        )
        cur.execute(
            """
            CREATE OR ALTER VIEW dbo.[VW_TAN_REJECT_BY_TARGET_TEAMS_PBI]
            AS
            SELECT *
            FROM dbo.[VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN]
            WHERE [Rejecting Team] IS NOT NULL
            """
        )

        cur.execute(
            f"""
            SELECT COUNT_BIG(*), COUNT(DISTINCT [Ticket ID]),
                   SUM(CASE WHEN [Description] IS NOT NULL AND LEN([Description]) > 0 THEN 1 ELSE 0 END)
            FROM dbo.{_q(LIVE_TABLE)} WITH (NOLOCK)
            """
        )
        rows, tickets, with_desc = cur.fetchone()

    elapsed = round(time.perf_counter() - t0, 1)
    result = {
        'ok': True,
        'seconds': elapsed,
        'rows': int(rows or 0),
        'tickets': int(tickets or 0),
        'rows_with_description': int(with_desc or 0),
        'table': LIVE_TABLE,
        'view': VIEW_MAIN,
        'under_5_minutes': elapsed <= 300,
    }
    logger.info('Workflow report ready: %s', result)
    return result
