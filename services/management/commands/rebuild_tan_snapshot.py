from django.core.management.base import BaseCommand

from services.ticket_analysis_new_import import rebuild_tan_snapshot_from_batch
from services.ticket_analysis_new_queue_refresh import refresh_all_tickets_from_workflow


class Command(BaseCommand):
    help = 'Rebuild All Tickets snapshot from the active SFTP import batch.'

    def handle(self, *args, **options):
        count = rebuild_tan_snapshot_from_batch()
        refresh = refresh_all_tickets_from_workflow()
        self.stdout.write(
            self.style.SUCCESS(
                f'Queue-eligible snapshot rows: {count}; workflow refresh: {refresh}',
            )
        )
