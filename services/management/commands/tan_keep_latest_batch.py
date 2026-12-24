"""
Keep only the latest TAN SFTP batch; store one retention report (row counts per table).

Dry-run (shows which batch is kept and what would be deleted):
  python manage.py tan_keep_latest_batch

Execute (disable sync, save report, delete other batches, keep one import_run):
  python manage.py tan_keep_latest_batch --execute

Force batch to keep (usually same as active_batch_id in config):
  python manage.py tan_keep_latest_batch --execute --keep-batch 9f22e9df-7a9b-4cd9-878c-4e50c093f993

Print saved report JSON:
  python manage.py tan_keep_latest_batch --show-report
"""
import json

from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import (
    TicketAnalysisNewBatchRetentionReport,
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewWorkflowEvent,
)
from services.tan_batch_retention import (
    TAN_BATCH_TABLES,
    build_retention_report,
    resolve_keep_batch_id,
)
from services.ticket_analysis_new_import import _delete_raw_rows_batch


class Command(BaseCommand):
    help = 'Keep one TAN SFTP batch; archive removed batch row counts in a single DB report.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--execute',
            action='store_true',
            help='Apply deletes (default: dry-run only).',
        )
        parser.add_argument(
            '--keep-batch',
            default='',
            help='UUID of batch to keep (default: config.active_batch_id or newest successful import_run).',
        )
        parser.add_argument(
            '--chunk',
            type=int,
            default=5000,
            help='Raw row delete chunk size (SQL Server log). Default 5000.',
        )
        parser.add_argument(
            '--no-disable-sync',
            action='store_true',
            help='On --execute, leave sync_enabled unchanged (default: turn sync off during cleanup).',
        )
        parser.add_argument(
            '--show-report',
            action='store_true',
            help='Print ticket_analysis_new_batch_retention_report JSON and exit.',
        )

    def handle(self, *args, **options):
        if options['show_report']:
            row = TicketAnalysisNewBatchRetentionReport.objects.filter(pk=1).first()
            if not row:
                self.stdout.write('No retention report saved yet.')
                return
            self.stdout.write(json.dumps(row.report_json, indent=2, ensure_ascii=False))
            return

        keep = resolve_keep_batch_id(override=options['keep_batch'])
        if not keep:
            raise SystemExit(
                'Cannot determine batch to keep. Set --keep-batch=<uuid> or active_batch_id in config.'
            )

        report = build_retention_report(keep)
        self.stdout.write(f'Batch to KEEP: {keep}')
        self.stdout.write('Tables tracked: ' + ', '.join(TAN_BATCH_TABLES))
        self.stdout.write('\nKept batch counts:')
        for name, c in report['kept']['tables'].items():
            self.stdout.write(f'  {name}: {c:,}')

        self.stdout.write('\nBatches to REMOVE (counts before delete):')
        for item in report['removed_batches']:
            meta = item.get('import_run') or {}
            st = meta.get('status') or '?'
            started = meta.get('started_at') or ''
            self.stdout.write(f"  {item['batch_id']} (import_run status={st}, started={started}):")
            for name, c in item['tables'].items():
                self.stdout.write(f'    {name}: {c:,}')

        zombie = [
            item for item in report['removed_batches']
            if (item.get('import_run') or {}).get('status') == 'running'
        ]
        if zombie:
            self.stdout.write(self.style.WARNING(
                f'\n{len(zombie)} batch(es) are stuck import_run=running (partial imports). '
                'They are NOT published; safe to delete. '
                'KEEP uses active_batch_id / success publish, not newest started_at.'
            ))

        if not options['execute']:
            self.stdout.write(self.style.WARNING(
                '\nDry-run. Re-run with --execute to save report, delete other batches, '
                'and keep only one import_run for the kept batch.'
            ))
            return

        cfg = TicketAnalysisNewConfig.objects.first()
        if cfg and not options['no_disable_sync'] and cfg.sync_enabled:
            cfg.sync_enabled = False
            cfg.save(update_fields=['sync_enabled', 'updated_at'])
            self.stdout.write(self.style.WARNING('sync_enabled set to False on ticket_analysis_new_config.'))

        with transaction.atomic():
            TicketAnalysisNewBatchRetentionReport.objects.update_or_create(
                pk=1,
                defaults={
                    'kept_batch_id': keep,
                    'report_json': report,
                },
            )

        removed_ids = [item['batch_id'] for item in report['removed_batches']]
        chunk = max(500, int(options['chunk']))
        total_raw = 0
        for bid in removed_ids:
            self.stdout.write(f'Deleting batch {bid} …')
            total_raw += _delete_raw_rows_batch(bid, chunk_size=chunk)
            TicketAnalysisNewImportedTicket.objects.filter(batch_id=bid).delete()
            TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=bid).delete()

        runs_deleted = 0
        with transaction.atomic():
            qs = TicketAnalysisNewImportRun.objects.exclude(batch_id=keep)
            runs_deleted, _ = qs.delete()

        if cfg:
            if cfg.active_batch_id != keep:
                cfg.active_batch_id = keep
                cfg.save(update_fields=['active_batch_id', 'updated_at'])

        self.stdout.write(self.style.SUCCESS(
            f'\nDone. Removed {len(removed_ids)} batch(es); '
            f'raw rows deleted (chunked): {total_raw:,}; import_run rows deleted: {runs_deleted}. '
            'Retention report: ticket_analysis_new_batch_retention_report (id=1). '
            'Run: python manage.py tan_keep_latest_batch --show-report'
        ))
        self.stdout.write(
            'Re-enable sync in TAN SFTP management UI after DBCC SHRINK / log backup if needed.'
        )
