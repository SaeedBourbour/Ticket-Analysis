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
        SELECT filename, status, row_count, rejected_count,
               LEFT(CAST(ISNULL(message,N'') AS nvarchar(max)), 200)
        FROM ticket_analysis_new_source_file
        WHERE run_id=41621
        ORDER BY CASE WHEN status='imported' THEN 1 ELSE 0 END, filename
        """
    )
    print("=== run 41621 files ===")
    for r in c.fetchall():
        if r[1] != "imported":
            print("!", r)
        else:
            print("ok", r[0], "rows", r[2])

    # Compare PROCESS_RECORD csv-ish vs table
    c.execute("SELECT COUNT_BIG(*) FROM tan_sftp_NF_SYS_PROCESS_RECORD WITH (NOLOCK)")
    print("tan_sftp PROCESS_RECORD", c.fetchone()[0])
    c.execute("SELECT COUNT_BIG(*) FROM tan_sftp_NF_SYS_PROCESS WITH (NOLOCK)")
    print("tan_sftp PROCESS", c.fetchone()[0])
    c.execute("SELECT COUNT_BIG(*) FROM tan_sftp_TBL_DATASTORE WITH (NOLOCK)")
    print("tan_sftp DATASTORE", c.fetchone()[0])

    # open transactions / session from 6372
    c.execute(
        """
        SELECT s.session_id, s.open_transaction_count, s.status,
               r.command, r.wait_type, r.total_elapsed_time/1000
        FROM sys.dm_exec_sessions s
        LEFT JOIN sys.dm_exec_requests r ON r.session_id=s.session_id
        WHERE s.host_process_id=6372
        """
    )
    print("=== sess 6372 ===")
    for r in c.fetchall():
        print(r)
