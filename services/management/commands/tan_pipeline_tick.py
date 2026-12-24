"""Process one DATASTORE pipeline chunk (chunked_sql mode only)."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_pipeline import process_datastore_chunk


class Command(BaseCommand):
    help = 'Run one TAN DATASTORE pipeline chunk (when TAN_PIPELINE_DATASTORE_MODE=chunked_sql).'

    def add_arguments(self, parser):
        parser.add_argument('--rows', type=int, default=0, help='Override chunk row count.')
        parser.add_argument(
            '--until-done',
            action='store_true',
            help='Process consecutive chunks until TBL_DATASTORE is fully ingested.',
        )

    def handle(self, *args, **options):
        max_rows = options['rows'] or None
        while True:
            result = process_datastore_chunk(max_rows=max_rows)
            self.stdout.write(str(result))
            self.stdout.flush()
            if not options.get('until_done') or result.get('done') or result.get('skipped'):
                break
            if not result.get('ok'):
                raise RuntimeError(result.get('error') or 'TAN DATASTORE chunk failed')
