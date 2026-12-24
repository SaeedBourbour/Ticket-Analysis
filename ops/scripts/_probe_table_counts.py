# -*- coding: utf-8 -*-
import os, sys
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()
from django.db import connection

tables = [
    "tan_sftp_cr",
    "tan_sftp_chg",
    "tan_sftp_iss",
    "tan_sftp_pr",
    "tan_sftp_workflow",
    "tan_sftp_work_audit",
    "tan_all_tickets",
    "tan_workflow_tickets",
    "tan_work_audit",
]
with connection.cursor() as c:
    for t in tables:
        try:
            c.execute(f"SELECT COUNT_BIG(*) FROM [{t}]")
            print(f"{t}: {c.fetchone()[0]}")
        except Exception as e:
            print(f"{t}: ERR {e}")
    c.execute(
        """
        SELECT TOP 1 batch_id, status, files_discovered, rows_read, rows_upserted,
               started_at, finished_at
        FROM ticket_analysis_new_import_run
        ORDER BY started_at DESC
        """
    )
    print("latest_run:", c.fetchone())
