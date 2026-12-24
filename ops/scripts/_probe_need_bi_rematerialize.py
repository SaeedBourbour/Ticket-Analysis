# -*- coding: utf-8 -*-
import os, sys
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()
from django.db import connection

need = False
with connection.cursor() as c:
    for t in ["tan_bi_ticket_steps_2025_2026", "tan_bi_capacity_2025_2026"]:
        c.execute("SELECT OBJECT_ID(%s)", [f"dbo.{t}"])
        if not (c.fetchone() or [None])[0]:
            need = True
            break
        c.execute(f"SELECT COUNT_BIG(*) FROM dbo.[{t}] WITH (NOLOCK)")
        if int(c.fetchone()[0] or 0) == 0:
            need = True
            break
print("1" if need else "0")
