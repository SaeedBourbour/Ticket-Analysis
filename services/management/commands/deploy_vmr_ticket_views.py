"""Deploy ticket detail views (all types; VMR wrappers included).

  python manage.py deploy_vmr_ticket_views --skip-checks
  Prefer: python manage.py deploy_ticket_detail_views --skip-checks
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        'Rebuild all-type ticket detail dims/views '
        '(VW_tan_Ticket_* + VW_tan_VMR_Ticket_* wrappers).'
    )

    def handle(self, *args, **options):
        from services.ticket_analysis_new_ticket_detail_views import deploy_ticket_detail_views

        result = deploy_ticket_detail_views()
        self.stdout.write(self.style.SUCCESS(
            f"basic_tickets={result.get('basic_tickets')} steps={result.get('step_labels')} "
            f"users={result.get('um_users')} groups={result.get('um_groups')}"
        ))
        self.stdout.write('Views: ' + ', '.join(result.get('views') or []))
