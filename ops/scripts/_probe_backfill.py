# -*- coding: utf-8 -*-
import os, sys
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()
from django.db import connection

with connection.cursor() as c:
    c.execute(
        """
        SELECT TOP 3 id, batch_id, status, files_discovered, rows_read, rows_imported,
               tickets_published, workflow_events_published, started_at, finished_at,
               LEFT(CAST(ISNULL(error_summary,N'') AS nvarchar(max)), 120)
        FROM ticket_analysis_new_import_run
        ORDER BY started_at DESC
        """
    )
    print("=== recent runs ===")
    for r in c.fetchall():
        print(r)

    c.execute(
        """
        SELECT s.session_id, s.host_process_id, r.command, r.total_elapsed_time/1000,
               LEFT(REPLACE(REPLACE(ISNULL(t.text,''),CHAR(10),' '),CHAR(13),' '),300)
        FROM sys.dm_exec_sessions s
        JOIN sys.dm_exec_requests r ON r.session_id=s.session_id
        OUTER APPLY sys.dm_exec_sql_text(r.sql_handle) t
        WHERE s.host_process_id=6372
        """
    )
    print("=== active sql ===")
    for r in c.fetchall():
        print(r)

    # Extract batch from running SQL params is hard; check both latest batches
    c.execute(
        """
        SELECT batch_id, status FROM ticket_analysis_new_import_run
        WHERE started_at >= DATEADD(hour, -8, GETDATE())
        ORDER BY started_at DESC
        """
    )
    batches = c.fetchall()
    for bid, st in batches:
        c.execute(
            """
            SELECT
              SUM(CASE WHEN NULLIF(ticket_id, N'') IS NULL THEN 1 ELSE 0 END),
              SUM(CASE WHEN NULLIF(ticket_id, N'') IS NOT NULL THEN 1 ELSE 0 END),
              COUNT_BIG(*)
            FROM ticket_analysis_new_workflow_event WITH (NOLOCK)
            WHERE batch_id=%s
            """,
            [bid],
        )
        empty, filled, total = c.fetchone()
        c.execute(
            """
            SELECT COUNT(*) FROM ticket_analysis_new_imported_ticket WITH (NOLOCK)
            WHERE batch_id=%s
            """,
            [bid],
        )
        tickets = c.fetchone()[0]
        c.execute(
            """
            SELECT status, COUNT(*) FROM ticket_analysis_new_source_file
            WHERE run_id=(SELECT id FROM ticket_analysis_new_import_run WHERE batch_id=%s)
            GROUP BY status
            """,
            [bid],
        )
        fstat = dict(c.fetchall())
        print(f"batch {bid} status={st} events empty={empty} filled={filled} total={total} tickets={tickets} files={fstat}")

    # How many processes still need ticket_id fill for latest running
    c.execute(
        """
        SELECT TOP 1 batch_id FROM ticket_analysis_new_import_run
        WHERE status='running' ORDER BY started_at DESC
        """
    )
    row = c.fetchone()
    if row:
        bid = row[0]
        c.execute(
            """
            SELECT COUNT(DISTINCT process_id)
            FROM ticket_analysis_new_workflow_event WITH (NOLOCK)
            WHERE batch_id=%s AND NULLIF(ticket_id, N'') IS NULL
            """,
            [bid],
        )
        print("running_batch empty_process_ids:", c.fetchone()[0])
        c.execute(
            """
            SELECT COUNT(DISTINCT process_id)
            FROM ticket_analysis_new_workflow_event WITH (NOLOCK)
            WHERE batch_id=%s AND NULLIF(ticket_id, N'') IS NOT NULL
            """,
            [bid],
        )
        print("running_batch filled_process_ids:", c.fetchone()[0])
