"""Show which SQL Server / database the app uses for TAN tables (compare with SSMS).

Usage:
  python manage.py show_tan_db_info --skip-checks
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connections

from services.ticket_analysis_new_dest_db import (
    TAN_DEST_ALIAS,
    dest_db_configured,
    ensure_tan_dest_db,
)
from services.ticket_analysis_new_pbi_workflow_all_fast import print_tan_sql_target
from services.ticket_analysis_new_source import get_or_create_ta_new_config


class Command(BaseCommand):
    help = 'Print TAN SQL target (server/db/login/table counts) for SSMS troubleshooting.'

    def handle(self, *args, **options):
        config = get_or_create_ta_new_config()
        alias = ensure_tan_dest_db(config)
        self.stdout.write(self.style.NOTICE('=== Django DATABASES[default] ==='))
        d = settings.DATABASES.get('default') or {}
        self.stdout.write(
            f"  HOST={d.get('HOST')} PORT={d.get('PORT')} NAME={d.get('NAME')} USER={d.get('USER')}"
        )

        self.stdout.write(self.style.NOTICE('=== TicketAnalysisNewConfig dest_db_* ==='))
        if dest_db_configured(config):
            self.stdout.write(
                f"  configured=YES  host={config.dest_db_host} "
                f"port={config.dest_db_port} name={config.dest_db_name} "
                f"user={config.dest_db_user}  active_alias={alias}"
            )
        else:
            self.stdout.write(f'  configured=NO (using default)  active_alias={alias}')

        self.stdout.write(self.style.NOTICE('=== Live connection (used by PBI deploy / SFTP tables) ==='))
        info = print_tan_sql_target()
        self.stdout.write(
            f"  SSMS must open: Server={info['server']}  Database={info['database']}  "
            f"(login that can see objects; app login={info['login']})"
        )
        self.stdout.write(
            f"  dbo table count={info['dbo_table_count']}  "
            f"dbo view count={info['dbo_view_count']}"
        )
        if info['dbo_table_count'] == 0:
            self.stdout.write(self.style.ERROR(
                '  No dbo tables visible — wrong database, or login lacks VIEW DEFINITION / SELECT.'
            ))
            self.stdout.write(
                '  In SSMS: connect to the SAME server+database as above, then run:\n'
                '    SELECT DB_NAME(), @@SERVERNAME, SUSER_SNAME();\n'
                '    SELECT COUNT(*) FROM sys.tables;\n'
                '  Also check Object Explorer filter (right-click Tables → Filter) and that '
                'you expanded the correct database node, not master.'
            )

        # Also probe default explicitly if tan_dest differs
        if alias != 'default' and TAN_DEST_ALIAS in connections.databases:
            self.stdout.write(self.style.NOTICE('=== Also probing DATABASES[default] live ==='))
            with connections['default'].cursor() as cur:
                cur.execute('SELECT @@SERVERNAME, DB_NAME(), SUSER_SNAME()')
                s, db, login = cur.fetchone()
                cur.execute(
                    "SELECT COUNT(*) FROM sys.tables t "
                    "INNER JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE s.name=N'dbo'"
                )
                n = cur.fetchone()[0]
            self.stdout.write(f'  default live: server={s} database={db} login={login} dbo.tables={n}')
