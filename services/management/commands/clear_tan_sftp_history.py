"""Clear Ticket Analysis New — SFTP run history (same as UI «Clear history»).

Does NOT delete imported ticket / tan_sftp_* data.

  python manage.py clear_tan_sftp_history
  python manage.py clear_tan_sftp_history --force-stuck
  python manage.py clear_tan_sftp_history --delete-active-batch
"""
from django.core.management.base import BaseCommand, CommandError

from services.models import TicketAnalysisNewImportRun
from services.ticket_analysis_new_import_guard import (
    force_fail_running_imports,
    reclaim_stuck_running_imports,
)
from services.ticket_analysis_new_source import get_or_create_ta_new_config


class Command(BaseCommand):
    help = (
        'Clear TAN SFTP import run history rows (UI Clear history). '
        'Keeps active batch by default; never deletes ticket data.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--force-stuck',
            action='store_true',
            help='Force-fail any runs still marked running before clearing history.',
        )
        parser.add_argument(
            '--stuck-minutes',
            type=int,
            default=20,
            help='Soft reclaim age when not using --force-stuck (default 20).',
        )
        parser.add_argument(
            '--delete-active-batch',
            action='store_true',
            help='Also delete the active_batch_id run row (default: keep it).',
        )

    def handle(self, *args, **options):
        if options['force_stuck']:
            n = force_fail_running_imports(
                reason='Cancelled via manage.py clear_tan_sftp_history --force-stuck',
            )
            self.stdout.write(self.style.WARNING(f'Force-failed running imports: {n}'))
        else:
            n = reclaim_stuck_running_imports(stuck_minutes=options['stuck_minutes'])
            self.stdout.write(f'Reclaimed stuck imports: {n}')

        if TicketAnalysisNewImportRun.objects.filter(status='running').exists():
            raise CommandError(
                'An import is still marked running. Re-run with --force-stuck '
                '(imported data is kept).'
            )

        config = get_or_create_ta_new_config()
        active_batch = (config.active_batch_id or '').strip()
        keep_active = not options['delete_active_batch']

        qs = TicketAnalysisNewImportRun.objects.exclude(status='running')
        if keep_active and active_batch:
            qs = qs.exclude(batch_id=active_batch)

        if not qs.exists():
            self.stdout.write(self.style.SUCCESS('No run history to clear.'))
            return

        deleted, _detail = qs.delete()
        self.stdout.write(
            self.style.SUCCESS(
                f'Cleared {deleted} run history record(s). '
                f'kept_active_batch={keep_active and bool(active_batch)}. '
                'Imported SFTP/ticket data was NOT deleted.'
            )
        )
