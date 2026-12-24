"""Print the FAST SQL objects Power BI / dashboards must use.

  python manage.py list_tan_powerbi_sources
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = 'List fast Ticket Analysis New objects for Power BI (and what to avoid).'

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        from services.ticket_analysis_new_bi_periods import _ensure_current_period_views
        from services.ticket_analysis_new_wf_catalog import DASHBOARD_READ_OBJECTS

        try:
            _ensure_current_period_views()
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'CURRENT view ensure skipped: {exc}'))

        self.stdout.write(self.style.MIGRATE_HEADING('Power BI — USE THESE (fast)'))
        with connection.cursor() as cur:
            for kind, name, note in DASHBOARD_READ_OBJECTS:
                cur.execute('SELECT OBJECT_ID(%s)', [f'dbo.{name}'])
                exists = bool(cur.fetchone()[0])
                mark = 'OK  ' if exists else 'MISS'
                self.stdout.write(f'  [{mark}] {kind:5} dbo.{name}')
                self.stdout.write(f'         {note}')
                if exists and kind in ('VIEW', 'TABLE'):
                    try:
                        cur.execute(
                            f'SELECT COUNT_BIG(*) FROM dbo.[{name}] WITH (NOLOCK)'
                        )
                        self.stdout.write(f'         rows ≈ {cur.fetchone()[0]}')
                    except Exception:
                        pass

        self.stdout.write('')
        self.stdout.write(self.style.WARNING('Never use in Power BI / dashboard design:'))
        for name in (
            'VW_TAN_ALL_TICKETS',
            'VW_TAN_BI_TICKET_STEPS',
            'VW_TAN_BI_CAPACITY',
        ):
            self.stdout.write(f'  dbo.{name}')

        self.stdout.write('')
        self.stdout.write('SSMS smoke tests:')
        self.stdout.write('  SELECT TOP (1000) * FROM dbo.VW_TAN_DASHBOARD_SAMPLE WITH (NOLOCK);')
        self.stdout.write('  SELECT TOP (1000) * FROM dbo.VW_TAN_ALL_TICKETS_LIVE WITH (NOLOCK);')
        self.stdout.write('  SELECT TOP (1000) * FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT WITH (NOLOCK);')
        self.stdout.write('  SELECT TOP (1000) * FROM dbo.VW_TAN_PBI_DELIVERY_CURRENT WITH (NOLOCK);')
        self.stdout.write('  SELECT TOP (1000) * FROM dbo.VW_TAN_PBI_CAPACITY_CURRENT WITH (NOLOCK);')
        self.stdout.write('')
        self.stdout.write('Power BI Desktop: Get Data > SQL Server > Database WF')
        self.stdout.write('  Import (not DirectQuery for design) the VW_TAN_PBI_*_CURRENT views.')
        self.stdout.write('  Target: each Import under 3 minutes (CURRENT period only).')
