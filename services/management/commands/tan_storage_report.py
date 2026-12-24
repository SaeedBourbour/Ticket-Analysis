"""Report Ticket Analysis New SFTP table sizes (ops)."""
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Count

from services.models import (
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportRun,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewRawRow,
    TicketAnalysisNewSdmSnapshot,
    TicketAnalysisNewSourceFile,
    TicketAnalysisNewWorkflowEvent,
)


class Command(BaseCommand):
    help = 'Row counts / batch breakdown for TAN SFTP tables (find DB growth).'

    def handle(self, *args, **options):
        cfg = TicketAnalysisNewConfig.objects.first()
        active = (cfg.active_batch_id or '').strip() if cfg else ''
        self.stdout.write(f'active_batch_id: {active or "(empty)"}')

        models = [
            ('ticket_analysis_new_raw_row', TicketAnalysisNewRawRow),
            ('ticket_analysis_new_imported_ticket', TicketAnalysisNewImportedTicket),
            ('ticket_analysis_new_workflow_event', TicketAnalysisNewWorkflowEvent),
            ('ticket_analysis_new_sdm_snapshot', TicketAnalysisNewSdmSnapshot),
            ('ticket_analysis_new_import_run', TicketAnalysisNewImportRun),
            ('ticket_analysis_new_source_file', TicketAnalysisNewSourceFile),
        ]
        for label, model in models:
            self.stdout.write(f'  {label}: {model.objects.count():,} rows')

        batches = (
            TicketAnalysisNewRawRow.objects.values('batch_id')
            .annotate(c=Count('id'))
            .order_by('-c')[:20]
        )
        self.stdout.write('\nTop batch_id by raw_row count:')
        for row in batches:
            bid = row['batch_id']
            mark = ' <-- ACTIVE' if bid == active else ''
            self.stdout.write(f"  {bid}: {row['c']:,}{mark}")

        if connection.vendor == 'microsoft':
            self.stdout.write('\nSQL Server file sizes (MB):')
            with connection.cursor() as cur:
                cur.execute(
                    """
                    SELECT DB_NAME() AS db_name,
                           type_desc,
                           name,
                           CAST(size * 8.0 / 1024 AS DECIMAL(18,2)) AS size_mb
                    FROM sys.database_files
                    ORDER BY size DESC
                    """
                )
                for db_name, type_desc, name, size_mb in cur.fetchall():
                    self.stdout.write(f'  {db_name} {type_desc} {name}: {size_mb} MB')
