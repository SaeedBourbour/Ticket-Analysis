"""
Diagnose and repair Ticket Analysis New All Tickets 500 + session-refresh loop.

  cd C:\\NewProject\\ServiceManager\\ServiceManager
  C:\\NewProject\\WF\\Scripts\\python.exe manage.py fix_tan_page_errors_now

Does not start a Full SFTP sync. Rebuilds tan_all_tickets_live from imported data
when the UI read path fails or the live table is empty.
"""
from __future__ import annotations

import traceback

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.urls import resolve


class Command(BaseCommand):
    help = 'Fix TAN All Tickets 500 and confirm session-refresh slash routes.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--skip-refresh',
            action='store_true',
            help='Diagnose only; do not rebuild the live table.',
        )

    def _say(self, msg: str) -> None:
        self.stdout.write(f'[fix_tan_page_errors_now] {msg}')
        try:
            self.stdout.flush()
        except Exception:
            pass

    def _check_routes(self) -> bool:
        ok = True
        for path in (
            '/services/ajax/session-refresh/',
            '/services/ajax/session-refresh',
            '/services/ajax/ticket-analysis-new/tickets/',
            '/services/ajax/ticket-analysis-new/tickets',
        ):
            try:
                match = resolve(path)
                self._say(f'route OK {path} -> {match.func.__name__}')
            except Exception as exc:
                ok = False
                self._say(f'route MISSING {path}: {exc}')
        return ok

    def _live_columns(self) -> None:
        if connection.vendor != 'microsoft':
            self._say('skip column check: not SQL Server')
            return
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT c.name, t.name
                FROM sys.columns AS c
                INNER JOIN sys.types AS t ON t.user_type_id = c.user_type_id
                WHERE c.object_id = OBJECT_ID(N'dbo.tan_all_tickets_live')
                ORDER BY c.column_id
                """
            )
            rows = list(cur.fetchall())
        if not rows:
            self._say('tan_all_tickets_live is missing')
            return
        self._say('tan_all_tickets_live columns: ' + ', '.join(f'{n}:{typ}' for n, typ in rows))

    def _try_read(self) -> tuple[bool, str]:
        from services.ticket_analysis_new_all_tickets_live import read_all_tickets_live

        try:
            payload = read_all_tickets_live(page=1, page_size=5)
        except Exception as exc:
            self._say(f'read_all_tickets_live FAILED: {type(exc).__name__}: {exc}')
            self._say(traceback.format_exc())
            return False, str(exc)
        if payload is None:
            self._say('read_all_tickets_live returned None (live table not ready)')
            return False, 'live_missing'
        self._say(
            f"read OK total={payload.get('total')} rows={len(payload.get('rows') or [])}"
        )
        return True, ''

    def handle(self, *args, **options):
        self._say('START')
        routes_ok = self._check_routes()
        self._live_columns()
        read_ok, reason = self._try_read()

        if not read_ok and not options.get('skip_refresh'):
            self._say(f'rebuilding live table because read failed ({reason})')
            try:
                call_command('refresh_all_tickets_live_now', verbosity=1)
            except Exception as exc:
                self._say(f'live refresh failed: {exc}')
            self._live_columns()
            read_ok, reason = self._try_read()

        if read_ok and routes_ok:
            self._say('DONE — restart Waitress, then Ctrl+F5 Ticket Analysis New')
            return
        self._say(
            'DONE WITH ERRORS — copy updated urls/middleware/views/live modules, '
            'restart Waitress, then rerun this command'
        )
        raise SystemExit(1)
