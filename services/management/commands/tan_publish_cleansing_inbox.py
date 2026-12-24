"""Copy staged SFTP CSVs into DataCleansing Data/sftp_inbox/."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_pipeline import cleansing_inbox_dir, publish_inbox_for_cleansing
from services.ticket_analysis_new_source import get_or_create_ta_new_config


class Command(BaseCommand):
    help = 'Publish active (or given) SFTP batch files to DataCleansing sftp_inbox.'

    def add_arguments(self, parser):
        parser.add_argument('--batch-id', default='', help='Import batch UUID (default: active batch).')

    def handle(self, *args, **options):
        batch_id = (options['batch_id'] or '').strip()
        if not batch_id:
            batch_id = (get_or_create_ta_new_config().active_batch_id or '').strip()
        if not batch_id:
            self.stderr.write('No active batch. Run SFTP import first.')
            return
        self.stdout.write(f'Inbox target: {cleansing_inbox_dir()}')
        result = publish_inbox_for_cleansing(batch_id)
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(str(result.get('error') or result)))
            return
        self.stdout.write(self.style.SUCCESS(
            f"Published {result.get('file_count', 0)} file(s) to {result.get('inbox')}"
        ))
