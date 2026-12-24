"""Synchronize Ticket Analysis New from its SFTP CSV source."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_sync import get_sync_status, sync_pickup_queue


class Command(BaseCommand):
    help = 'Sync Ticket Analysis New from SFTP (supports validation and local fixtures).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--full',
            action='store_true',
            help='Ignore unchanged-file optimization and force a new complete batch.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Validate all files and mappings without publishing data.',
        )
        parser.add_argument(
            '--local-dir',
            default='',
            help='Read the 13 CSV files from a local directory instead of SFTP.',
        )
        parser.add_argument(
            '--scheduled',
            action='store_true',
            help='Honor enabled/interval settings; intended for Windows Task Scheduler.',
        )

    def handle(self, *args, **options):
        if options['scheduled']:
            from services.ticket_analysis_new_source import get_or_create_ta_new_config

            config = get_or_create_ta_new_config()
            if not config.sync_enabled:
                self.stdout.write(self.style.WARNING('Sync skipped: automatic sync is disabled.'))
                return
        result = sync_pickup_queue(
            force_full=options['full'],
            force=not options['scheduled'],
            dry_run=options['dry_run'],
            local_source_dir=options['local_dir'] or None,
            trigger='scheduled_command' if options['scheduled'] else 'command',
        ) or {}
        status = get_sync_status()
        if result.get('skipped'):
            self.stdout.write(self.style.WARNING(
                f"Sync skipped: {result.get('reason')} (last_sync_at={status.get('last_sync_at')})"
            ))
            return
        if result.get('failed') or result.get('error'):
            self.stderr.write(self.style.ERROR(
                f"TA New SFTP sync FAILED: batch={result.get('batch_id')} "
                f"error={result.get('error') or 'unknown'}"
            ))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(
            f"TA New SFTP sync: batch={result.get('batch_id')} rows={result.get('rows_read')} "
            f"tickets={result.get('tickets', 0)} workflow_events={result.get('workflow_events', 0)} "
            f"dry_run={bool(result.get('dry_run'))}"
        ))
