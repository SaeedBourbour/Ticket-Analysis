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
        SELECT t.name, SUM(p.rows) AS approx_rows
        FROM sys.tables t
        JOIN sys.partitions p ON p.object_id=t.object_id AND p.index_id IN (0,1)
        WHERE t.name LIKE 'tan_sftp_%'
           OR t.name LIKE 'tan_%ticket%'
           OR t.name LIKE 'tan_work%'
           OR t.name LIKE 'vw_tan%'
           OR t.name LIKE 'pbi_%'
           OR t.name LIKE 'ticket_analysis_new_%'
        GROUP BY t.name
        ORDER BY SUM(p.rows) DESC, t.name
        """
    )
    rows = c.fetchall()
    print("=== tables with rows ===")
    for name, n in rows:
        if n and n > 0:
            print(f"  {name}: {n:,}")
    print("=== zero-ish key tables ===")
    for name, n in rows:
        if "sftp" in name.lower() or name.startswith("tan_") or name.startswith("pbi_"):
            if not n:
                print(f"  {name}: {n}")

    c.execute(
        """
        SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME='ticket_analysis_new_source_file'
        ORDER BY ORDINAL_POSITION
        """
    )
    cols = [r[0] for r in c.fetchall()]
    print("source_file_cols:", cols)

    # dynamic select of useful cols
    wanted = [x for x in cols if x.lower() in {
        "filename", "status", "rows_imported", "rows_read", "row_count",
        "error_summary", "error_message", "bytes_read", "imported_at", "id"
    }]
    sel = ", ".join(f"[{x}]" for x in wanted) if wanted else " *"
    c.execute(
        f"""
        SELECT {sel}
        FROM ticket_analysis_new_source_file
        WHERE run_id = 41622
        ORDER BY id
        """
    )
    print("=== source files run 41622 ===")
    for r in c.fetchall():
        print(" ", r)

    c.execute(
        """
        SELECT s.session_id, s.status, s.host_process_id, r.command, r.wait_type,
               r.wait_time, r.cpu_time, r.total_elapsed_time/1000 AS elapsed_s,
               r.reads, r.writes, r.logical_reads,
               LEFT(REPLACE(REPLACE(ISNULL(t.text,''),CHAR(10),' '),CHAR(13),' '),200)
        FROM sys.dm_exec_sessions s
        LEFT JOIN sys.dm_exec_requests r ON r.session_id=s.session_id
        OUTER APPLY sys.dm_exec_sql_text(r.sql_handle) t
        WHERE s.is_user_process=1 AND s.host_process_id=6372
        """
    )
    print("=== sql for pid 6372 ===")
    for r in c.fetchall():
        print(r)

    c.execute("SELECT COUNT_BIG(*) FROM ticket_analysis_new_workflow_event WITH (NOLOCK)")
    print("workflow_event_count:", c.fetchone()[0])
    c.execute("SELECT COUNT_BIG(*) FROM ticket_analysis_new_ticket WITH (NOLOCK)")
    print("ticket_count:", c.fetchone()[0])
