# -*- coding: utf-8 -*-
import os, sys, time
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()
from django.db import connection

bid = "0b9c2bce-f331-48cb-9ca2-4faa6f4a5731"
for i in range(3):
    with connection.cursor() as c:
        c.execute(
            """
            SELECT
              SUM(CASE WHEN NULLIF(ticket_id, N'') IS NULL THEN 1 ELSE 0 END),
              SUM(CASE WHEN NULLIF(ticket_id, N'') IS NOT NULL THEN 1 ELSE 0 END),
              COUNT(DISTINCT CASE WHEN NULLIF(ticket_id, N'') IS NULL THEN process_id END)
            FROM ticket_analysis_new_workflow_event WITH (NOLOCK)
            WHERE batch_id=%s
            """,
            [bid],
        )
        print(f"t{i}", c.fetchone())
        c.execute(
            """
            SELECT status, tickets_published, workflow_events_published, finished_at
            FROM ticket_analysis_new_import_run WHERE batch_id=%s
            """,
            [bid],
        )
        print("  run", c.fetchone())
        c.execute(
            """
            SELECT last_sync_status,
                   LEFT(CAST(ISNULL(last_sync_message,N'') AS nvarchar(max)), 160)
            FROM ticket_analysis_new_config
            """
        )
        print("  cfg", c.fetchone())
    if i < 2:
        time.sleep(8)
