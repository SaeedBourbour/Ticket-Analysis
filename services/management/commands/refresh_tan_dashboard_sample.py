"""Build a small ~1000-row table for fast dashboard design.

  python manage.py refresh_tan_dashboard_sample
  python manage.py refresh_tan_dashboard_sample --rows 1000

Reads dbo.tan_all_tickets_live only (never the heavy VW_TAN_ALL_TICKETS).
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = 'Refresh dbo.tan_dashboard_sample (~1000 newest live queue rows).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--rows',
            type=int,
            default=1000,
            help='Max rows to copy from tan_all_tickets_live (default 1000).',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        from services.ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

        result = refresh_dashboard_sample(row_cap=int(options.get('rows') or 1000))
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(result.get('error') or 'failed'))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            f"{result['table']} = {result['rows']} row(s) "
            f"(cap={result['row_cap']}, source={result['source']})"
        ))
        self.stdout.write('')
        self.stdout.write('Use these for dashboard / query design (seconds, not minutes):')
        self.stdout.write(f"  SELECT TOP (1000) * FROM dbo.{result['table']}")
        self.stdout.write(f"  SELECT TOP (1000) * FROM dbo.{result['view']}")
        self.stdout.write('')
        self.stdout.write(self.style.WARNING(
            'Do NOT SELECT from dbo.VW_TAN_ALL_TICKETS — that view is for refill only.'
        ))
