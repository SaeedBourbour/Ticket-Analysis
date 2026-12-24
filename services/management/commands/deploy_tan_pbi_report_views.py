"""Deploy the three Power BI report views (workflow / delivery / capacity).

  python manage.py deploy_tan_pbi_report_views
  python manage.py deploy_tan_pbi_report_views --skip-delivery-refresh
"""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = (
        'Deploy VW_TAN_PBI_*_CURRENT views for Power BI '
        '(workflow steps, delivery confirmation, capacity).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--skip-delivery-refresh',
            action='store_true',
            help='Only wire workflow + capacity views; skip delivery view.',
        )
        parser.add_argument(
            '--materialize-delivery',
            action='store_true',
            help='Snapshot delivery into tan_bi_delivery_* (legacy mode only).',
        )
        parser.add_argument(
            '--legacy-full-capacity',
            action='store_true',
            help='Use old heavy tan_bi_capacity_* rematerialize (can take 1h+). Default is FAST.',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        from services.ticket_analysis_new_pbi_views import (
            PBI_CAPACITY_CURRENT,
            PBI_DELIVERY_CURRENT,
            PBI_STEPS_CURRENT,
            deploy_pbi_report_views,
        )

        fast = not options.get('legacy_full_capacity')
        self.stdout.write(
            'Deploying Power BI report views '
            + ('(FAST ticket-attrs path)…' if fast else '(LEGACY full capacity)…')
        )
        result = deploy_pbi_report_views(
            refresh_delivery=not options.get('skip_delivery_refresh'),
            materialize_delivery=bool(options.get('materialize_delivery')),
            fast=fast,
        )
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(result.get('error') or 'failed'))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(json.dumps(result, indent=2, default=str)))
        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING('Power BI — Import ONLY these:'))
        for name in (PBI_STEPS_CURRENT, PBI_DELIVERY_CURRENT, PBI_CAPACITY_CURRENT):
            self.stdout.write(f'  dbo.{name}')
        self.stdout.write('')
        self.stdout.write(self.style.WARNING('Do NOT use:'))
        self.stdout.write('  dbo.VW_TAN_ALL_TICKETS')
        self.stdout.write('  dbo.VW_TAN_BI_TICKET_STEPS   (full UNION)')
        self.stdout.write('  dbo.VW_TAN_BI_CAPACITY       (full UNION)')
