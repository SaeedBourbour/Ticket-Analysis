"""Print WF dbo tables/views owned by Ticket Analysis New."""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = 'List TAN live tables and VW_TAN_* views on the WF database.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--all-bi-periods',
            action='store_true',
            help='Document every BI period pair since 2017 (not only current).',
        )
        parser.add_argument(
            '--existing-only',
            action='store_true',
            help='Show only objects that currently exist on WF.',
        )

    def handle(self, *args, **options):
        from services.ticket_analysis_new_wf_catalog import (
            format_catalog_text,
            list_existing_tan_objects,
        )

        if options.get('existing_only'):
            if connection.vendor != 'microsoft':
                self.stderr.write(self.style.ERROR('SQL Server required.'))
                raise SystemExit(1)
            found = list_existing_tan_objects()
            self.stdout.write('EXISTING TABLES:')
            for name in found['tables']:
                self.stdout.write(f'  dbo.{name}')
            self.stdout.write('EXISTING VIEWS:')
            for name in found['views']:
                self.stdout.write(f'  dbo.{name}')
            return

        text = format_catalog_text(
            include_bi_periods=True,
            bi_current_only=not bool(options.get('all_bi_periods')),
        )
        self.stdout.write(text)
        if connection.vendor == 'microsoft':
            found = list_existing_tan_objects()
            self.stdout.write('')
            self.stdout.write('Currently on this WF connection:')
            self.stdout.write(f"  tables: {', '.join(found['tables']) or '(none)'}")
            self.stdout.write(f"  views:  {', '.join(found['views']) or '(none)'}")
