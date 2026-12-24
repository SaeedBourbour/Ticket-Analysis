"""Diagnose Ticket Analysis lookup for a ticket id (prod troubleshooting)."""
from django.core.management.base import BaseCommand, CommandError

from services.models import TicketAnalysis
from services.ticket_analysis_lookup import (
    find_ticket_analysis_record,
    normalize_ticket_id,
    ticket_id_from_record,
)


class Command(BaseCommand):
    help = 'Test Ticket Analysis open-by-ticket-id lookup and show where data lives.'

    def add_arguments(self, parser):
        parser.add_argument('ticket_id', help='Ticket ID to search, e.g. MCI-VMR-20260530-00007')

    def handle(self, *args, **options):
        raw = options['ticket_id']
        normalized = normalize_ticket_id(raw)
        self.stdout.write(f'Raw: {raw!r}')
        self.stdout.write(f'Normalized: {normalized!r}')
        self.stdout.write(f'Total records in DB: {TicketAnalysis.objects.count()}')

        col = TicketAnalysis.objects.filter(ticket_id__iexact=normalized).first()
        self.stdout.write(f'Column ticket_id match: {"YES id=" + str(col.id) if col else "NO"}')

        found = find_ticket_analysis_record(raw)
        if found:
            self.stdout.write(self.style.SUCCESS(
                f'find_ticket_analysis_record: YES id={found.id} '
                f'column={found.ticket_id!r} code_project={found.code_project!r}',
            ))
            self.stdout.write(f'Effective ticket id: {ticket_id_from_record(found)!r}')
        else:
            self.stdout.write(self.style.ERROR('find_ticket_analysis_record: NOT FOUND'))
            sample = TicketAnalysis.objects.order_by('-updated_at').first()
            if sample:
                self.stdout.write(
                    f'Sample latest record id={sample.id} ticket_id={sample.ticket_id!r}',
                )
            raise CommandError('Record not found — run import or sync_ticket_analysis_ticket_ids.')
