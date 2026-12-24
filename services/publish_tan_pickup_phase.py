from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from services.ticket_analysis_new_all_tickets_live import refresh_all_tickets_live
from services.ticket_analysis_new_qa_page import refresh_qa_tickets_live
from services.ticket_analysis_new_workflow_snapshot import refresh_workflow_snapshot


class Command(BaseCommand):
    help = 'Publish the dedicated Ticket Analysis pickup queue, Workflow snapshot and current QA data.'

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            raise CommandError('Ticket Analysis publication requires SQL Server.')
        workflow_count = refresh_workflow_snapshot()
        queue_count = refresh_all_tickets_live(pickup_queue=True)
        qa_count = refresh_qa_tickets_live(current_only=True)
        self.stdout.write(
            f'Pickup queue: {queue_count} rows. Current QA: {qa_count} rows. '
            f'Workflow snapshot: {workflow_count} rows.'
        )
