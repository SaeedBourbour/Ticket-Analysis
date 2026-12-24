from django.core.management.base import BaseCommand

from services.ticket_analysis_new_combined_sql import deploy_combined_views
from services.ticket_analysis_new_queue_refresh import refresh_all_tickets_from_workflow


class Command(BaseCommand):
    help = 'Refresh All Tickets Creator/Manager/queue_eligible from workflow records.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--deploy-views',
            action='store_true',
            help='Redeploy combined SQL views before refresh.',
        )

    def handle(self, *args, **options):
        if options.get('deploy_views'):
            deploy_combined_views(publish=True)
        result = refresh_all_tickets_from_workflow()
        if not result.get('ok'):
            self.stderr.write(str(result))
            return
        self.stdout.write(
            self.style.SUCCESS(
                f"Refreshed batch {result.get('batch_id')}: {result.get('updated')} ticket(s) updated.",
            )
        )
