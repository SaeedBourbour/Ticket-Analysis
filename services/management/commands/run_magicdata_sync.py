"""Run Magic Data source sync manually or for all due schedules."""
from django.core.management.base import BaseCommand

from services.magicdata_sync import run_due_magicdata_syncs, run_magicdata_source_sync_safe
from services.models import MagicDataDatabaseSource


class Command(BaseCommand):
    help = 'Run Magic Data incremental sync (manual or due scheduled sources).'

    def add_arguments(self, parser):
        parser.add_argument('--source-id', type=int, help='Sync a single source by ID')
        parser.add_argument('--due-only', action='store_true', help='Only run sources that are due')

    def handle(self, *args, **options):
        if options.get('due_only'):
            run_due_magicdata_syncs()
            self.stdout.write(self.style.SUCCESS('Due Magic Data syncs processed.'))
            return

        source_id = options.get('source_id')
        if source_id:
            source = MagicDataDatabaseSource.objects.get(pk=source_id)
            result = run_magicdata_source_sync_safe(source, triggered_by='command')
            self.stdout.write(result.get('message', ''))
            if not result.get('success'):
                self.stderr.write(self.style.ERROR('Sync failed.'))
            return

        for source in MagicDataDatabaseSource.objects.filter(is_active=True):
            result = run_magicdata_source_sync_safe(source, triggered_by='command')
            self.stdout.write(f"{source.alias}: {result.get('message', '')}")