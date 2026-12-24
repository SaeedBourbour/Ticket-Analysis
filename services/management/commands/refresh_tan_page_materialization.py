"""Rebuild TAN_MAT_* page tables from SQL views for the active (or given) SFTP batch."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_combined_sql import (
    TanCombinedViewsNotReadyError,
    deploy_combined_views,
)
from services.ticket_analysis_new_page_materialize import (
    mat_row_counts,
    refresh_page_materialization,
    refresh_page_materialization_from_import_batch,
)
from services.ticket_analysis_new_source import get_or_create_ta_new_config


class Command(BaseCommand):
    help = (
        'Deploy VW_TAN_* views and refresh TAN_MAT_ALL_TICKETS / WORKFLOW / QA '
        'for fast All Tickets, Workflow, and QA reads.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--batch-id', default='', help='SFTP batch UUID (default: active batch).')
        parser.add_argument(
            '--skip-views',
            action='store_true',
            help='Only refresh materialized tables (views must already exist).',
        )
        parser.add_argument(
            '--from-import-batch',
            action='store_true',
            help='Materialize TAN_MAT_* from Django imported tickets (no SQL views / WF CSV tables).',
        )

    def handle(self, *args, **options):
        cfg = get_or_create_ta_new_config()
        batch_id = (options.get('batch_id') or cfg.active_batch_id or '').strip()
        if not batch_id:
            self.stderr.write(self.style.ERROR('No active SFTP batch. Run SFTP sync first.'))
            raise SystemExit(1)
        if options.get('from_import_batch'):
            result = refresh_page_materialization_from_import_batch(batch_id)
            self.stdout.write(str(result))
        elif not options.get('skip_views'):
            try:
                deploy_combined_views(publish=True, materialize_batch_id=batch_id)
            except TanCombinedViewsNotReadyError as exc:
                self.stderr.write(self.style.ERROR(str(exc)))
                raise SystemExit(1) from exc
        else:
            result = refresh_page_materialization(batch_id)
            self.stdout.write(str(result))
        counts = mat_row_counts(batch_id)
        self.stdout.write(self.style.SUCCESS(f'Batch {batch_id} materialized row counts:'))
        for table, count in counts.items():
            self.stdout.write(f'  {table}: {count}')
