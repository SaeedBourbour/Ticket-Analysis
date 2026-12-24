"""Force-clear stuck TAN SFTP imports that block the scheduler and slow the UI."""
import re

from django.core.management.base import BaseCommand
from django.db import connection


def _safe_db_name(name: str) -> str:
    cleaned = (name or 'WF').strip().strip('[]')
    if not re.fullmatch(r'[A-Za-z0-9_]+', cleaned):
        raise ValueError(f'Unsafe database name: {name!r}')
    return cleaned


def _kill_open_wf_transactions(write) -> int:
    if connection.vendor != 'microsoft':
        return 0
    db = _safe_db_name(str(connection.settings_dict.get('NAME') or 'WF'))
    with connection.cursor() as cur:
        cur.execute('SELECT @@SPID')
        my_spid = int(cur.fetchone()[0])
        cur.execute(
            f"""
            SELECT session_id
            FROM sys.dm_exec_sessions
            WHERE database_id = DB_ID(N'{db}') AND open_transaction_count > 0
            """
        )
        sids = [int(r[0]) for r in cur.fetchall() if int(r[0]) != my_spid]

    connection.ensure_connection()
    raw = connection.connection
    prev = bool(getattr(raw, 'autocommit', False))
    raw.autocommit = True
    killed = 0
    try:
        cur = raw.cursor()
        for sid in sids:
            try:
                cur.execute(f'KILL {sid}')
                killed += 1
                write(f'KILL {sid}')
            except Exception as exc:
                write(f'KILL {sid} failed: {exc}')
        cur.close()
    finally:
        raw.autocommit = prev
    return killed


class Command(BaseCommand):
    help = 'Mark stuck running TAN SFTP imports as failed and clear the sync lease.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Cancel ALL running imports immediately (use when logs spam "another import is running").',
        )
        parser.add_argument(
            '--stuck-minutes',
            type=int,
            default=20,
            help='Grace period for soft reclaim when not using --force (default 20).',
        )

    def handle(self, *args, **options):
        from services.ticket_analysis_new_import_guard import (
            clear_fail_cooldown,
            force_fail_running_imports,
            reclaim_stuck_running_imports,
        )
        from services.ticket_analysis_new_source import get_or_create_ta_new_config

        if options['force']:
            try:
                n_kill = _kill_open_wf_transactions(self.stdout.write)
                self.stdout.write(f'Pre-clear KILL open transactions: {n_kill}')
            except Exception as exc:
                self.stdout.write(self.style.WARNING(f'Pre-clear KILL skipped: {exc}'))

            n = force_fail_running_imports(
                reason='Cleared via manage.py clear_tan_stuck_import --force',
            )
            clear_fail_cooldown()
            self.stdout.write(self.style.SUCCESS(f'Force-failed running imports: {n}'))
            self.stdout.write('Fail cooldown cleared.')
        else:
            n = reclaim_stuck_running_imports(stuck_minutes=options['stuck_minutes'])
            self.stdout.write(self.style.SUCCESS(f'Reclaimed stuck imports: {n}'))

        cfg = get_or_create_ta_new_config()
        from services.models import TicketAnalysisNewImportRun
        from services.ticket_analysis_new_sftp import import_worker_alive

        live = (
            not options['force']
            and TicketAnalysisNewImportRun.objects.filter(status='running').exists()
            and import_worker_alive()
        )
        if live:
            self.stdout.write('Live SFTP import still running; lease left intact.')
        elif cfg.last_sync_status == 'running':
            cfg.last_sync_status = 'failed'
            cfg.last_sync_message = 'Reset by clear_tan_stuck_import'
            cfg.lease_token = ''
            cfg.lease_expires_at = None
            cfg.save(
                update_fields=[
                    'last_sync_status',
                    'last_sync_message',
                    'lease_token',
                    'lease_expires_at',
                    'updated_at',
                ]
            )
            self.stdout.write('Config last_sync_status was running -> failed (lease cleared).')

        try:
            from services.ticket_analysis_new_import_guard import restore_last_sync_from_success

            restore_last_sync_from_success()
            cfg.refresh_from_db()
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f'last_sync restore skipped: {exc}'))

        self.stdout.write(f'Config status now: {cfg.last_sync_status}')
        self.stdout.write(f'Config last_sync_at now: {cfg.last_sync_at}')
        self.stdout.write('Next: python manage.py recover_tan_sftp_now')
        self.stdout.write('  (Full sync only if needed: recover_tan_sftp_now --full-sync)')
