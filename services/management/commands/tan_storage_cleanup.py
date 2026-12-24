"""
Remove orphan TAN SFTP batches and old import history (ops).

Dry-run (default):
  python manage.py tan_storage_cleanup

Execute:
  python manage.py tan_storage_cleanup --execute

Keep last N successful run rows (metadata only):
  python manage.py tan_storage_cleanup --execute --keep-runs 5
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import (
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportRun,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewRawRow,
    TicketAnalysisNewWorkflowEvent,
)
from services.ticket_analysis_new_import import _purge_batch_data


def _chunk_delete_raw_not_in(keep_batch_id: str, chunk: int = 5000) -> int:
    total = 0
    while True:
        qs = TicketAnalysisNewRawRow.objects.all()
        if keep_batch_id:
            qs = qs.exclude(batch_id=keep_batch_id)
        ids = list(qs.values_list('pk', flat=True)[:chunk])
        if not ids:
            break
        deleted, _ = TicketAnalysisNewRawRow.objects.filter(pk__in=ids).delete()
        total += deleted
    return total


class Command(BaseCommand):
    help = 'Purge orphan TAN SFTP batch data and trim import run history.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--execute',
            action='store_true',
            help='Actually delete (default is dry-run counts only).',
        )
        parser.add_argument(
            '--keep-runs',
            type=int,
            default=10,
            help='Keep this many newest import_run rows (excluding running). Default 10.',
        )
        parser.add_argument(
            '--active-batch',
            default='',
            help='Override active batch to keep (default: ticket_analysis_new_config.active_batch_id).',
        )

    def handle(self, *args, **options):
        execute = options['execute']
        keep_runs = max(1, int(options['keep_runs']))
        cfg = TicketAnalysisNewConfig.objects.first()
        active = (options['active_batch'] or (cfg.active_batch_id if cfg else '') or '').strip()

        orphan_batches = set(
            TicketAnalysisNewRawRow.objects.values_list('batch_id', flat=True).distinct()
        )
        if active:
            orphan_batches.discard(active)
        else:
            self.stdout.write(self.style.WARNING(
                'No active_batch_id — all raw batches look orphan. '
                'Set --active-batch=<uuid> if you know the good batch.'
            ))

        raw_orphan_rows = (
            TicketAnalysisNewRawRow.objects.exclude(batch_id=active).count()
            if active
            else TicketAnalysisNewRawRow.objects.count()
        )
        ticket_orphan = (
            TicketAnalysisNewImportedTicket.objects.exclude(batch_id=active).count()
            if active
            else TicketAnalysisNewImportedTicket.objects.count()
        )
        wf_orphan = (
            TicketAnalysisNewWorkflowEvent.objects.exclude(batch_id=active).count()
            if active
            else TicketAnalysisNewWorkflowEvent.objects.count()
        )

        run_qs = TicketAnalysisNewImportRun.objects.exclude(status='running').order_by('-started_at')
        keep_ids = list(run_qs.values_list('pk', flat=True)[:keep_runs])
        runs_to_drop = TicketAnalysisNewImportRun.objects.exclude(status='running')
        if keep_ids:
            runs_to_drop = runs_to_drop.exclude(pk__in=keep_ids)
        if active:
            runs_to_drop = runs_to_drop.exclude(batch_id=active)
        run_drop_count = runs_to_drop.count()

        self.stdout.write(f'Keep batch: {active or "(none)"}')
        self.stdout.write(f'Orphan batch_id count (raw): {len(orphan_batches)}')
        self.stdout.write(f'Rows to remove: raw={raw_orphan_rows:,} tickets={ticket_orphan:,} events={wf_orphan:,}')
        self.stdout.write(f'import_run rows to remove (history): {run_drop_count:,} (keep {keep_runs} newest)')

        if not execute:
            self.stdout.write(self.style.WARNING('Dry-run only. Re-run with --execute to apply.'))
            return

        if not active:
            raise SystemExit('Refusing --execute without active_batch_id or --active-batch.')

        with transaction.atomic():
            for bid in orphan_batches:
                if bid:
                    _purge_batch_data(bid)
            deleted_runs, _ = runs_to_drop.delete()

        # Chunk raw cleanup again if projections missed any stray batch_id
        extra_raw = _chunk_delete_raw_not_in(active)

        self.stdout.write(self.style.SUCCESS(
            f'Done. import_run deleted={deleted_runs}, extra raw row deletes={extra_raw}. '
            'Run BACKUP LOG + DBCC SHRINKFILE on SQL Server to reclaim .ldf space.'
        ))
