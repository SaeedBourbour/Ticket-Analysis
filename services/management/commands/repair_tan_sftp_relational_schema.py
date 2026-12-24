"""Add _csv_ID and other physical columns on legacy tan_sftp_* SQL tables (ops IDENTITY fix)."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_relational import (
    repair_legacy_identity_header_tables,
    use_relational_storage,
)


class Command(BaseCommand):
    help = (
        'Repair/recreate tan_sftp_* tables on WF (tan_row_id + _csv_ID layout). '
        'Drops legacy TBL_FORMCONF_OPTIONS table; fixes NF_SYS_PROCESS_RECORD _csv_ID errors. '
        'Run before SFTP sync when imports fail on IDENTITY or _csv_ID.'
    )

    def handle(self, *args, **options):
        if not use_relational_storage():
            self.stdout.write(self.style.WARNING('TAN_SFTP_USE_RELATIONAL_TABLES is off; nothing to do.'))
            return
        repaired = repair_legacy_identity_header_tables()
        if not repaired:
            self.stdout.write(self.style.SUCCESS('No column changes needed (or tables missing).'))
            return
        self.stdout.write(self.style.SUCCESS(f'Repaired {len(repaired)} table(s):'))
        for name in repaired:
            self.stdout.write(f'  - dbo.{name}')
