"""Export Ticket Analysis context fields to TSV for bulk import on another server."""
import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from services.models import TicketAnalysis
from services.ticket_analysis_constants import field_storage_key

LAYER = 'operational_layer'
SUBTAB = 'context'

EXPORT_COLUMNS = [
    ('ticket_id', 'Ticket ID'),
    ('domain_category', 'Domain Category'),
    ('project_name', 'Project Name'),
    ('action', 'Action'),
    ('action_description', 'Action Description'),
    ('ticket_title', 'Ticket Title'),
    ('ticket_status', 'Ticket Status'),
    ('ticket_type_category', 'Ticket Type Category'),
    ('ticket_type', 'Ticket Type'),
    ('request_type', 'Request Type'),
    ('vm_count', 'VM Count'),
    ('ram_count', 'RAM Count'),
    ('ram_capacity_gb', 'RAM Capacity (GB)'),
    ('ram_request_gb', 'RAM Request (GB)'),
    ('cpu_count', 'CPU Count'),
    ('cpu_capacity_core', 'CPU Capacity (Core)'),
    ('cpu_request_core', 'CPU Request (Core)'),
    ('hdd_count', 'HDD Count'),
    ('hdd_capacity_tb', 'HDD Capacity (TB)'),
    ('hdd_request_tb', 'Hard Request (TB)'),
    ('originator', 'Originator'),
    ('manager', 'Manager'),
    ('general_office', 'GENERAL_OFFICE'),
    ('current_phase', 'Current Phase'),
    ('current_processor', 'Current Processor'),
    ('create_date', 'Create Date (Miladi)'),
    ('age', 'Age'),
    ('step_age_group_day', 'Step Age Group (Day)'),
]


def _fv_get(field_values, field_key):
    sk = field_storage_key(LAYER, SUBTAB, field_key)
    return (field_values or {}).get(sk, '') or ''


def _default_output_path():
    return Path(settings.BASE_DIR) / 'services' / 'data' / 'ticket_analysis_bulk.tsv'


class Command(BaseCommand):
    help = 'Export ticket_analysis records to TSV (for import_ticket_analysis_bulk on production).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output',
            type=str,
            default='',
            help='Output .tsv path (default: services/data/ticket_analysis_bulk.tsv under BASE_DIR).',
        )

    def handle(self, *args, **options):
        out_path = Path(options['output']) if options['output'] else _default_output_path()
        if not out_path.is_absolute():
            out_path = Path(settings.BASE_DIR) / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)

        records = TicketAnalysis.objects.all().order_by('ticket_id')
        count = records.count()
        if count == 0:
            self.stderr.write(self.style.ERROR('No records in ticket_analysis.'))
            return

        with out_path.open('w', encoding='utf-8', newline='') as f:
            writer = csv.writer(f, delimiter='\t', quoting=csv.QUOTE_MINIMAL)
            writer.writerow([label for _, label in EXPORT_COLUMNS])
            for rec in records.iterator():
                fv = rec.field_values or {}
                row = []
                for field_key, _ in EXPORT_COLUMNS:
                    if field_key == 'ticket_id':
                        val = rec.ticket_id or _fv_get(fv, 'ticket_id')
                    else:
                        val = _fv_get(fv, field_key)
                    row.append(val)
                writer.writerow(row)

        self.stdout.write(self.style.SUCCESS(
            f'Exported {count} row(s) to {out_path}',
        ))
