"""Smoke: coverage + latency for VW_TAN_WORKFLOW_STEPS."""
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


def timed(sql, label):
    t0 = time.perf_counter()
    with connection.cursor() as c:
        c.execute(sql)
        rows = c.fetchall()
    dt = time.perf_counter() - t0
    print(f'{label}: {dt:.2f}s -> {rows}', flush=True)
    return dt, rows


def main():
    timed(
        '''
        SELECT
            (SELECT COUNT_BIG(*) FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK)) AS src_steps,
            (SELECT COUNT_BIG(*) FROM dbo.tan_workflow_steps_report WITH (NOLOCK)) AS report_steps,
            (SELECT COUNT(DISTINCT [Ticket ID]) FROM dbo.tan_workflow_steps_report WITH (NOLOCK)) AS report_tickets,
            (SELECT COUNT_BIG(*) FROM dbo.tan_ticket_descriptions_live WITH (NOLOCK)) AS desc_rows,
            (SELECT COUNT(DISTINCT process_id) FROM dbo.tan_ticket_descriptions_live WITH (NOLOCK)
             WHERE NULLIF(description, N'') IS NOT NULL) AS desc_nonempty
        ''',
        'coverage',
    )
    timed(
        '''
        SELECT
            COUNT_BIG(*) AS steps,
            SUM(CASE WHEN NULLIF([Description], N'') IS NOT NULL THEN 1 ELSE 0 END) AS with_desc,
            SUM(CASE WHEN NULLIF([Description], N'') IS NULL THEN 1 ELSE 0 END) AS empty_desc,
            MAX(DATALENGTH([Description])) AS max_desc_bytes
        FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)
        ''',
        'view full scan',
    )
    timed(
        '''
        SELECT TOP 1 t.name, c.name, ty.name, c.max_length
        FROM sys.columns c
        JOIN sys.tables t ON t.object_id = c.object_id
        JOIN sys.types ty ON ty.user_type_id = c.user_type_id
        WHERE t.name = 'tan_workflow_steps_report' AND c.name = 'Description'
        ''',
        'desc column type',
    )
    timed(
        '''
        SELECT COUNT_BIG(*)
        FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)
        WHERE [End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
        ''',
        'last 3m count',
    )
    timed(
        '''
        SELECT COUNT(*) FROM (
            SELECT TOP 100000 [Ticket ID], [Description]
            FROM dbo.VW_TAN_WORKFLOW_STEPS WITH (NOLOCK)
            ORDER BY [End Time] DESC
        ) x
        ''',
        'top 100k read',
    )
    # tickets in report missing description join
    timed(
        '''
        SELECT COUNT(DISTINCT r.[PROCESSID])
        FROM dbo.tan_workflow_steps_report r WITH (NOLOCK)
        WHERE NULLIF(r.[Description], N'') IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM dbo.tan_ticket_descriptions_live d WITH (NOLOCK)
              WHERE d.process_id = CONVERT(nvarchar(256), r.[PROCESSID])
                AND NULLIF(d.description, N'') IS NOT NULL
          )
        ''',
        'pids empty desc (no live)',
    )


if __name__ == '__main__':
    main()
