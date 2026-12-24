"""Run due SDM → Ticket Analysis imports outside the web process."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_sdm_import import run_due_sdm_ticket_analysis_imports


class Command(BaseCommand):
    help = 'Import due SDM Ticket Analysis rows without blocking page requests.'

    def handle(self, *args, **options):
        results = run_due_sdm_ticket_analysis_imports()
        if not results:
            self.stdout.write('No SDM Ticket Analysis import was due.')
            return
        for item in results:
            self.stdout.write(str(item.get('message') or item))
