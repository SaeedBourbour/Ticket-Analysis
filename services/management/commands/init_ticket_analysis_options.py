from django.core.management.base import BaseCommand

from services.ticket_analysis_views import ensure_ticket_analysis_default_options


class Command(BaseCommand):
    help = 'Seed default Ticket Analysis ComboBox options from field definitions.'

    def handle(self, *args, **options):
        n = ensure_ticket_analysis_default_options()
        self.stdout.write(self.style.SUCCESS(f'Done. New options created: {n}'))
