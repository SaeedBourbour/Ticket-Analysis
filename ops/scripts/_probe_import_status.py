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
        SELECT TOP 5 batch_id, status, files_discovered, rows_read, started_at,
               LEFT(CAST(ISNULL(error_summary, N'') AS nvarchar(max)), 160)
        FROM ticket_analysis_new_import_run
        ORDER BY started_at DESC
        """
    )
    print("runs:")
    for r in c.fetchall():
        print(" ", r)
    c.execute(
        """
        SELECT last_sync_status,
               LEFT(CAST(ISNULL(last_sync_message, N'') AS nvarchar(max)), 200),
               CASE WHEN lease_token IS NULL OR lease_token = N'' THEN N'' ELSE N'leased' END
        FROM ticket_analysis_new_config
        """
    )
    print("config:", c.fetchone())
