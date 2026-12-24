# -*- coding: utf-8 -*-
"""Create dbo.vw_sdm_ticket_analysis_import_preview on WF database."""
from django.core.management.base import BaseCommand
from django.db import connection

from services.ticket_analysis_sdm_import import (
    apply_preview_view,
    discover_sdm_rpt_tables,
    resolve_sdm_db_name,
)


class Command(BaseCommand):
    help = 'Create/refresh SDM → Ticket Analysis preview SQL view'

    def handle(self, *args, **options):
        db_name = resolve_sdm_db_name()
        tables = discover_sdm_rpt_tables()
        self.stdout.write(f'Discovered {len(tables)} RPT tables in {db_name}')
        apply_preview_view()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) FROM INFORMATION_SCHEMA.VIEWS
                WHERE TABLE_NAME = 'vw_sdm_ticket_analysis_import_preview'
                """
            )
            exists = cursor.fetchone()[0] > 0
        if exists:
            self.stdout.write(self.style.SUCCESS(
                'View dbo.vw_sdm_ticket_analysis_import_preview is ready.'
            ))
        else:
            self.stdout.write(self.style.ERROR('View was not created.'))
