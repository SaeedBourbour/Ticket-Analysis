from django.core.management.base import BaseCommand

from services.destination_sync_views import run_destination_sync_safe, run_due_scheduled_syncs
from services.models import DestinationDbSyncConfig


class Command(BaseCommand):
    help = 'Run destination DB sync (all due scheduled configs, or one config by --id)'

    def add_arguments(self, parser):
        parser.add_argument('--id', type=int, help='Run only this DestinationDbSyncConfig id')
        parser.add_argument('--scheduled-only', action='store_true', help='Run only configs due by schedule')

    def handle(self, *args, **options):
        config_id = options.get('id')
        if config_id:
            config = DestinationDbSyncConfig.objects.get(pk=config_id)
            result = run_destination_sync_safe(config, triggered_by='command')
            self.stdout.write(str(result))
            return
        if options.get('scheduled_only'):
            run_due_scheduled_syncs()
            self.stdout.write(self.style.SUCCESS('Scheduled destination syncs processed.'))
            return
        for config in DestinationDbSyncConfig.objects.filter(is_enabled=True):
            result = run_destination_sync_safe(config, triggered_by='command')
            self.stdout.write(f'{config.name}: {result.get("message", result)}')
