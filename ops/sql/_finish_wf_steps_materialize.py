"""Finish materialize: index __bld, rename, recreate thin views, smoke-test."""
from __future__ import annotations

import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
import django

django.setup()
from django.db import connection


def run(sql: str, label: str):
    t0 = time.perf_counter()
    print(f'>> {label} ...', flush=True)
    with connection.cursor() as c:
        c.execute(sql)
        try:
            rows = c.fetchall()
        except Exception:
            rows = None
    dt = time.perf_counter() - t0
    print(f'   done {dt:.1f}s  result={rows}', flush=True)
    return rows, dt


def fetch(sql: str):
    with connection.cursor() as c:
        c.execute(sql)
        return c.fetchall()


def main():
    print('STATE:', fetch(
        """
        SELECT name FROM sys.tables
        WHERE name IN (
            'tan_workflow_steps_report__bld',
            'tan_workflow_steps_report',
            'tan_pbi_workflow_steps_all'
        )
        ORDER BY name
        """
    ))
    print('INDEXES on __bld:', fetch(
        """
        SELECT i.name FROM sys.indexes i
        JOIN sys.tables t ON t.object_id = i.object_id
        WHERE t.name = 'tan_workflow_steps_report__bld' AND i.name IS NOT NULL
        """
    ))

    bld = fetch(
        "SELECT COUNT_BIG(*) FROM dbo.tan_workflow_steps_report__bld WITH (NOLOCK)"
    )
    src = fetch(
        "SELECT COUNT_BIG(*) FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK)"
    )
    print('BLD/SRC counts:', bld, src)
    if not bld or bld[0][0] != src[0][0]:
        raise SystemExit(f'Build row mismatch BLD={bld} SRC={src}')

    existing = {
        r[0]
        for r in fetch(
            """
            SELECT i.name FROM sys.indexes i
            JOIN sys.tables t ON t.object_id = i.object_id
            WHERE t.name = 'tan_workflow_steps_report__bld' AND i.name IS NOT NULL
            """
        )
    }

    def ensure_index(name: str, ddl: str, label: str):
        if name in existing:
            print(f'>> skip {label} (exists)', flush=True)
            return
        run(ddl, label)

    ensure_index(
        'IX_tan_wf_steps_report_end',
        '''
        CREATE CLUSTERED INDEX IX_tan_wf_steps_report_end
            ON dbo.tan_workflow_steps_report__bld ([End Time], [Ticket ID])
            WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4)
        ''',
        'CI End Time',
    )
    ensure_index(
        'IX_tan_wf_steps_report_ticket',
        '''
        CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_ticket
            ON dbo.tan_workflow_steps_report__bld ([Ticket ID], [End Time])
            INCLUDE ([Action], [Phase], [Assign To], [Ticket Type], [Last Step Flag])
            WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4)
        ''',
        'NCI Ticket',
    )
    ensure_index(
        'IX_tan_wf_steps_report_type_action',
        '''
        CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_type_action
            ON dbo.tan_workflow_steps_report__bld ([Ticket Type], [End Time])
            INCLUDE ([Ticket ID], [Phase], [Assign To], [Action])
            WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4)
        ''',
        'NCI Type/EndTime',
    )
    ensure_index(
        'IX_tan_wf_steps_report_pid',
        '''
        CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_pid
            ON dbo.tan_workflow_steps_report__bld ([PROCESSID])
            WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4)
        ''',
        'NCI PROCESSID',
    )
    run(
        "IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL "
        'DROP TABLE dbo.tan_workflow_steps_report',
        'drop old report',
    )
    run(
        "EXEC sp_rename N'dbo.tan_workflow_steps_report__bld', N'tan_workflow_steps_report'",
        'rename bld->report',
    )

    views = [
        (
            'VW_TAN_WORKFLOW_STEPS',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_WORKFLOW_STEPS
            AS
            SELECT
                [Ticket ID], [PROCESSID], [OpenInSDM], [Title], [Service Catalog], [Workflow Name],
                [Ticket Type], [Project Name], [Create Time], [Create Year], [Create Period Start Year],
                [Create Period], [Current Status], [Current Assignee], [Creator], [Action],
                [Phase], [Phase Id], [Status], [Next Phase], [Next Phase Id],
                [Assign To], [Operator], [Operator ID], [Running Activity], [Description], [Manager],
                [Start Time], [End Time], [Last Step Time], [Last Step Flag], [Finish Time], [Step Age], [Age]
            FROM dbo.tan_workflow_steps_report WITH (NOLOCK)
            ''',
        ),
        (
            'VW_TAN_PBI_WORKFLOW_STEPS',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS
            AS
            SELECT * FROM dbo.VW_TAN_WORKFLOW_STEPS
            ''',
        ),
        (
            'VW_TAN_PBI_WORKFLOW_STEPS_ALL',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL
            AS
            SELECT * FROM dbo.tan_workflow_steps_report WITH (NOLOCK)
            ''',
        ),
        (
            'VW_TAN_WORKFLOW_STEPS_LAST_3M',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_WORKFLOW_STEPS_LAST_3M
            AS
            SELECT *
            FROM dbo.tan_workflow_steps_report WITH (NOLOCK)
            WHERE [End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
            ''',
        ),
        (
            'VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN
            AS
            SELECT
                v.*,
                CASE
                    WHEN v.[Phase] LIKE N'%Security Check%'
                      OR v.[Phase] LIKE N'%Security Approver%'
                      OR UPPER(REPLACE(ISNULL(v.[Assign To], N''), N'_', N'-')) LIKE N'%MCI-SECURITY-APPROVER%'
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
            FROM dbo.tan_workflow_steps_report AS v WITH (NOLOCK)
            WHERE v.[Action] LIKE N'Reject%'
              AND v.[Ticket Type] IN (N'NR', N'VMR', N'PMR', N'PSR', N'OCP', N'OSR', N'PRJ')
              AND v.[End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
              AND (
                    v.[Phase] LIKE N'%Security Check%'
                 OR v.[Phase] LIKE N'%Security Approver%'
                 OR v.[Phase] LIKE N'%Herasat%'
                 OR v.[Phase] LIKE N'%ایمنی%'
                 OR v.[Phase] LIKE N'%Request Analyze%'
                 OR v.[Phase] LIKE N'%RequestAnalyze%'
                 OR v.[Phase] LIKE N'%Analyze 1%'
                 OR v.[Phase] LIKE N'%Analyze1%'
                 OR v.[Phase] LIKE N'%Analyze One%'
                 OR v.[Phase] LIKE N'%Analyze Two%'
                 OR v.[Phase] LIKE N'%Analyze and Process%'
                 OR UPPER(REPLACE(REPLACE(ISNULL(v.[Assign To], N''), N'_', N'-'), N' ', N''))
                    LIKE N'%ICS-SM-REQUESTANALYZE%'
                 OR UPPER(REPLACE(ISNULL(v.[Assign To], N''), N'_', N'-')) LIKE N'%MCI-SECURITY-APPROVER%'
                 OR UPPER(ISNULL(v.[Assign To], N'')) LIKE N'%HERASAT%'
                 OR ISNULL(v.[Assign To], N'') LIKE N'%ایمنی شبکه%'
              )
            ''',
        ),
        (
            'VW_TAN_REJECT_BY_TARGET_TEAMS_PBI',
            '''
            CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI
            AS
            SELECT * FROM dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN
            WHERE [Rejecting Team] IS NOT NULL
            ''',
        ),
    ]
    for name, sql in views:
        run(sql, f'view {name}')

    t0 = time.perf_counter()
    stats = fetch(
        '''
        SELECT
            COUNT_BIG(*) AS row_count,
            COUNT(DISTINCT [Ticket ID]) AS distinct_tickets,
            SUM(CASE WHEN NULLIF([Description], N'') IS NOT NULL THEN 1 ELSE 0 END) AS rows_with_description,
            MAX(LEN([Description])) AS max_desc_len
        FROM dbo.tan_workflow_steps_report WITH (NOLOCK)
        '''
    )
    print(f'STATS ({time.perf_counter()-t0:.1f}s):', stats)

    t0 = time.perf_counter()
    sample = fetch(
        '''
        SELECT TOP 3 [Ticket ID], [Action], [Phase],
               LEFT([Description], 80) AS desc_preview, LEN([Description]) AS desc_len
        FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)
        WHERE NULLIF([Description], N'') IS NOT NULL
        ORDER BY [End Time] DESC
        '''
    )
    print(f'SAMPLE ({time.perf_counter()-t0:.1f}s):', sample)

    t0 = time.perf_counter()
    view_count = fetch('SELECT COUNT_BIG(*) FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)')
    print(f'VIEW COUNT ({time.perf_counter()-t0:.1f}s):', view_count)
    print('OK')


if __name__ == '__main__':
    main()
