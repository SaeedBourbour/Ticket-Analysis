"""Backfill ticket_analysis.ticket_id from field_values JSON (post bulk-import fix)."""
from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import TicketAnalysis
from services.ticket_analysis_lookup import (
    normalize_ticket_id,
    sync_ticket_id_column,
    ticket_id_from_record,
)


class Command(BaseCommand):
    help = (
        'Copy operational_layer.context.ticket_id from field_values into the '
        'ticket_id column when the column is empty or mismatched.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report rows that would change without saving.',
        )
        parser.add_argument(
            '--ticket-id',
            type=str,
            default='',
            help='Sync only one ticket id (optional).',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        only_tid = normalize_ticket_id(options.get('ticket_id') or '')
        qs = TicketAnalysis.objects.all().only('id', 'ticket_id', 'code_project', 'field_values')
        if only_tid:
            qs = qs.filter(ticket_id__iexact=only_tid)

        to_fix = []
        for rec in qs.iterator(chunk_size=200):
            fv_tid = ticket_id_from_record(rec)
            col_tid = normalize_ticket_id(rec.ticket_id)
            if not fv_tid:
                continue
            if not col_tid or col_tid.lower() != fv_tid.lower():
                to_fix.append((rec.id, col_tid, fv_tid))

        self.stdout.write(f'Found {len(to_fix)} record(s) to sync.')

        if dry_run:
            for rid, old, new in to_fix[:15]:
                self.stdout.write(f'  id={rid} column={old!r} -> {new!r}')
            return

        updated = 0
        with transaction.atomic():
            for rid, _old, new in to_fix:
                rec = TicketAnalysis.objects.get(pk=rid)
                sync_ticket_id_column(rec, new)
                updated += 1

        self.stdout.write(self.style.SUCCESS(f'Synced {updated} record(s).'))
