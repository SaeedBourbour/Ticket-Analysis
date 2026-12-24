"""Clear mistaken code_project values copied from ticket_id during bulk import."""
from django.core.management.base import BaseCommand
from django.db import transaction

from services.models import TicketAnalysis
from services.ticket_analysis_constants import field_storage_key

CODE_PROJECT_FV_KEY = field_storage_key('operational_layer', 'context', 'code_project')


class Command(BaseCommand):
    help = (
        'Reset ticket_analysis.code_project where it wrongly equals ticket_id '
        '(from early bulk import). Leaves CodeProject empty until set in the app.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show how many rows would change without saving.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        qs = TicketAnalysis.objects.all().only(
            'id', 'code_project', 'ticket_id', 'field_values',
        )
        to_fix = []
        for rec in qs.iterator(chunk_size=200):
            cp = (rec.code_project or '').strip()
            tid = (rec.ticket_id or '').strip()
            fv = dict(rec.field_values or {})
            fv_cp = (fv.get(CODE_PROJECT_FV_KEY) or '').strip()
            wrong_column = cp and tid and cp == tid
            wrong_fv = fv_cp and tid and fv_cp == tid
            if wrong_column or wrong_fv:
                to_fix.append((rec, wrong_column, wrong_fv))

        self.stdout.write(f'Found {len(to_fix)} record(s) to fix.')

        if dry_run:
            for rec, wrong_col, wrong_fv in to_fix[:5]:
                self.stdout.write(
                    f'  id={rec.id} ticket_id={rec.ticket_id} '
                    f'code_project={rec.code_project!r} fv_cp={wrong_fv}',
                )
            return

        updated = 0
        with transaction.atomic():
            for rec, wrong_col, wrong_fv in to_fix:
                fv = dict(rec.field_values or {})
                if wrong_col:
                    rec.code_project = ''
                if wrong_fv or (wrong_col and fv.get(CODE_PROJECT_FV_KEY) == rec.ticket_id):
                    fv.pop(CODE_PROJECT_FV_KEY, None)
                rec.field_values = fv
                rec.save(update_fields=['code_project', 'field_values'])
                updated += 1

        self.stdout.write(self.style.SUCCESS(f'Fixed {updated} record(s).'))
