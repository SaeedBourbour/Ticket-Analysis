# -*- coding: utf-8 -*-
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()

from django.db import connection

objs = [
    "tan_ticket_descriptions_live",
    "tan_qa_tickets_live",
    "VW_TAN_QA_TICKETS",
    "VW_TAN_BI_TICKET_STEPS_CURRENT",
    "VW_TAN_BI_CAPACITY_CURRENT",
    "VW_TAN_PBI_WORKFLOW_STEPS_CURRENT",
    "VW_TAN_PBI_DELIVERY_CURRENT",
    "VW_TAN_PBI_CAPACITY_CURRENT",
    "tan_bi_ticket_steps_2025_2026",
    "tan_bi_capacity_2025_2026",
]

with connection.cursor() as c:
    for name in objs:
        c.execute("SELECT OBJECT_ID(%s)", [f"dbo.{name}"])
        if not (c.fetchone() or [None])[0]:
            print(f"{name}: MISSING")
            continue
        c.execute(f"SELECT COUNT_BIG(*) FROM dbo.[{name}] WITH (NOLOCK)")
        n = c.fetchone()[0]
        extra = ""
        try:
            if name == "tan_qa_tickets_live":
                c.execute(
                    """
                    SELECT SUM(CASE WHEN NULLIF(description, N'') IS NOT NULL THEN 1 ELSE 0 END)
                    FROM dbo.tan_qa_tickets_live WITH (NOLOCK)
                    """
                )
                extra = f" desc_filled={c.fetchone()[0]}"
            elif name == "VW_TAN_QA_TICKETS":
                c.execute(
                    """
                    SELECT SUM(CASE WHEN NULLIF([Description], N'') IS NOT NULL THEN 1 ELSE 0 END)
                    FROM dbo.VW_TAN_QA_TICKETS WITH (NOLOCK)
                    """
                )
                extra = f" desc_filled={c.fetchone()[0]}"
            elif name == "tan_ticket_descriptions_live":
                c.execute(
                    """
                    SELECT TOP 1 LEFT(description, 60), source_column, source_table
                    FROM dbo.tan_ticket_descriptions_live WITH (NOLOCK)
                    WHERE NULLIF(description, N'') IS NOT NULL
                    """
                )
                sample = c.fetchone()
                if sample:
                    extra = f" sample={sample!r}"
        except Exception as exc:
            extra = f" err={exc}"
        print(f"{name}: {n:,}{extra}")
