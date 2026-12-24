"""Backfill operational_layer.context.ticket_type from Ticket ID pattern."""
from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import TicketAnalysis
from services.ticket_analysis_constants import (
    TICKET_TYPE_STORAGE_KEY,
    inject_ticket_type_from_ticket_id,
    normalize_field_values,
    parse_ticket_type_from_ticket_id,
    ticket_id_from_field_values,
)
from services.ticket_analysis_lookup import normalize_ticket_id


class Command(BaseCommand):
    help = (
        'Sync Ticket Type from Ticket ID (PREFIX-TYPE-YYYYMMDD-SEQ), '
        'including correcting mismatched values.'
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
            help='Process only one ticket id (optional).',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        only_tid = normalize_ticket_id(options.get('ticket_id') or '')
        qs = TicketAnalysis.objects.all().only('id', 'ticket_id', 'code_project', 'field_values')

        to_fix = []
        for rec in qs.iterator(chunk_size=200):
            fv = normalize_field_values(rec.field_values or {})
            tid = ticket_id_from_field_values(fv) or normalize_ticket_id(rec.ticket_id)
            if only_tid and tid.lower() != only_tid.lower():
                continue
            inferred = parse_ticket_type_from_ticket_id(tid)
            if not inferred:
                continue
            current = (fv.get(TICKET_TYPE_STORAGE_KEY) or '').strip().upper()
            if current == inferred:
                continue
            to_fix.append((rec.id, tid, current, inferred))

        self.stdout.write(f'Found {len(to_fix)} record(s) to update.')

        if dry_run:
            for rid, tid, current, inferred in to_fix[:20]:
                self.stdout.write(
                    f'  id={rid} ticket_id={tid!r} ticket_type={current!r} -> {inferred!r}'
                )
            return

        updated = 0
        with transaction.atomic():
            for rid, _tid, _current, _inferred in to_fix:
                rec = TicketAnalysis.objects.get(pk=rid)
                prepared = inject_ticket_type_from_ticket_id(
                    normalize_field_values(rec.field_values or {}),
                    ticket_id=rec.ticket_id,
                )
                if prepared == normalize_field_values(rec.field_values or {}):
                    continue
                rec.field_values = prepared
                rec.save(update_fields=['field_values'])
                updated += 1

        self.stdout.write(self.style.SUCCESS(f'Updated {updated} record(s).'))
