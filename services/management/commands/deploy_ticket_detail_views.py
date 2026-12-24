"""Deploy all-type ticket BasicInfo / Workflow / Records views.

  python manage.py deploy_ticket_detail_views --skip-checks

OPS-safe by default (no ALTER on huge SFTP tables, no full RECORD scan).
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        'Rebuild tan_dim_* + tan_ticket_basic_map and deploy '
        'VW_tan_Ticket_{BasicInfo,Workflow,Records} for all ticket types.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--refresh-last-modified',
            action='store_true',
            help='Slow: scan PROCESS_RECORD once to set LastModified = max(OPERATETIME).',
        )
        parser.add_argument(
            '--skip-indexes',
            action='store_true',
            help='Skip optional support indexes entirely.',
        )

    def handle(self, *args, **options):
        from services.ticket_analysis_new_ticket_detail_views import deploy_ticket_detail_views

        def progress(msg: str) -> None:
            self.stdout.write(msg)
            self.stdout.flush()

        result = deploy_ticket_detail_views(
            refresh_last_modified=bool(options.get('refresh_last_modified')),
            ensure_indexes=not bool(options.get('skip_indexes')),
            progress=progress,
        )
        self.stdout.write(self.style.SUCCESS(
            f"basic_tickets={result.get('basic_tickets')} "
            f"steps={result.get('step_labels')} "
            f"users={result.get('um_users')} groups={result.get('um_groups')} "
            f"elapsed={result.get('elapsed_sec')}s"
        ))
        self.stdout.write('Views: ' + ', '.join(result.get('views') or []))
        self.stdout.write(
            "Sample: SELECT * FROM dbo.VW_tan_Ticket_BasicInfo "
            "WHERE TicketId = N'MCI-VMR-20260801-00004'"
        )
