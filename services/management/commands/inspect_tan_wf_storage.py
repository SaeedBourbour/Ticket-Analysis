"""List dbo tables/views used by Ticket Analysis SFTP deploy (ops diagnostics)."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_combined_sql import (
    CORE_SFTP_SOURCES,
    deploy_prerequisites_report,
    discover_existing_tan_sftp_tables,
)
from services.ticket_analysis_new_import import SOURCE_ORDER
from services.ticket_analysis_new_relational import (
    _storage_candidates,
    existing_storage_table,
    list_wf_tan_storage_objects,
    table_prefix,
)


class Command(BaseCommand):
    help = 'Show which WF dbo objects TAN deploy will use (native vs tan_sftp_ prefix).'

    def handle(self, *args, **options):
        prefix = table_prefix()
        self.stdout.write(f'TAN_SFTP_TABLE_PREFIX={prefix!r}')
        self.stdout.write('WF dbo catalog (sample):')
        for name in list_wf_tan_storage_objects():
            self.stdout.write(f'  {name}')
        self.stdout.write('')
        self.stdout.write('Resolved storage per CSV:')
        for csv_name in SOURCE_ORDER:
            resolved = existing_storage_table(csv_name)
            tried = ' | '.join(_storage_candidates(csv_name))
            mark = resolved or 'MISSING'
            self.stdout.write(f'  {csv_name}: {mark}  (candidates: {tried})')
        existing = discover_existing_tan_sftp_tables()
        report = deploy_prerequisites_report(existing=existing)
        self.stdout.write('')
        self.stdout.write(
            f"Deploy ready: core_ok={not report['missing_core']} "
            f"datasource={len(report['present_datasource'])} "
            f"process_fallback={report.get('process_fallback')}"
        )
        if report['missing_core']:
            self.stdout.write('Missing core: ' + ', '.join(report['missing_core']))
