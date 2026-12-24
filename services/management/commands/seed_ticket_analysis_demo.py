from django.core.management.base import BaseCommand

from services.ticket_analysis_dashboard import seed_demo_records
from services.ticket_analysis_views import ensure_ticket_analysis_default_options


class Command(BaseCommand):
    help = 'Seed demo Ticket Analysis records for the dashboard (default 200).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--count', type=int, default=200,
            help='Target number of demo records (prefix DEMO-TA-).',
        )
        parser.add_argument(
            '--clear', action='store_true',
            help='Delete existing demo records (prefix DEMO-TA-) before seeding.',
        )
        parser.add_argument(
            '--clear-all', action='store_true',
            help='Delete ALL Ticket Analysis records (and revisions) before seeding.',
        )

    def handle(self, *args, **options):
        ensure_ticket_analysis_default_options()
        from services.models import TicketAnalysis
        from services.ticket_analysis_dashboard import DEMO_CODE_PREFIX

        if options['clear_all']:
            n_del = TicketAnalysis.objects.all().delete()[0]
            self.stdout.write(f'Removed all {n_del} Ticket Analysis record(s).')
        elif options['clear']:
            n_del = TicketAnalysis.objects.filter(
                code_project__startswith=DEMO_CODE_PREFIX,
            ).delete()[0]
            self.stdout.write(f'Removed {n_del} demo record(s).')
        created = seed_demo_records(
            count=options['count'],
            clear_demo=options['clear_all'] or options['clear'],
        )
        self.stdout.write(self.style.SUCCESS(
            f'Done. New demo records created: {created} (target total: {options["count"]}).',
        ))
