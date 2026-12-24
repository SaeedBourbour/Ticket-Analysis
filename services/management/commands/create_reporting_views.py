# -*- coding: utf-8 -*-
"""Create / refresh SQL Server reporting views used for dashboards."""
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = (
        "Create or alter dbo.vw_rpt_* reporting views from services/sql/reporting_views.sql. "
        "Views are LIVE (standard SQL Server views, not snapshots)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--list",
            action="store_true",
            help="Only list reporting views currently in the database",
        )

    def handle(self, *args, **options):
        if options.get("list"):
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT TABLE_SCHEMA, TABLE_NAME
                    FROM INFORMATION_SCHEMA.VIEWS
                    WHERE TABLE_NAME LIKE 'vw_rpt_%'
                    ORDER BY TABLE_NAME
                    """
                )
                rows = cursor.fetchall()
            if not rows:
                self.stdout.write(self.style.WARNING("No vw_rpt_* views found."))
                return
            for schema, name in rows:
                self.stdout.write(f"  {schema}.{name}")
            return

        sql_path = Path(__file__).resolve().parents[2] / "sql" / "reporting_views.sql"
        if not sql_path.exists():
            self.stderr.write(self.style.ERROR(f"SQL file not found: {sql_path}"))
            return

        raw = sql_path.read_text(encoding="utf-8")
        batches = []
        current = []
        for line in raw.splitlines():
            if line.strip().upper() == "GO":
                batch = "\n".join(current).strip()
                if batch:
                    batches.append(batch)
                current = []
            else:
                current.append(line)
        tail = "\n".join(current).strip()
        if tail:
            batches.append(tail)

        ok = 0
        with connection.cursor() as cursor:
            for i, batch in enumerate(batches, start=1):
                try:
                    cursor.execute(batch)
                    ok += 1
                except Exception as exc:
                    self.stderr.write(self.style.ERROR(f"Batch {i} failed: {exc}"))
                    raise

        self.stdout.write(self.style.SUCCESS(
            f"Applied {ok} SQL batch(es) from {sql_path.name}"
        ))
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT TABLE_NAME FROM INFORMATION_SCHEMA.VIEWS
                WHERE TABLE_NAME LIKE 'vw_rpt_%'
                ORDER BY TABLE_NAME
                """
            )
            names = [r[0] for r in cursor.fetchall()]
        self.stdout.write("Views ready:")
        for name in names:
            self.stdout.write(f"  - dbo.{name}")