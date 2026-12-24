"""
Refill All Tickets live table from already-imported SFTP data.

Use when SFTP sync succeeded (rows/tickets > 0) but All Tickets UI is stale
because live swap failed (closed connection / error 3998).

  cd C:\\NewProject\\ServiceManager\\ServiceManager
  C:\\NewProject\\WF\\Scripts\\python.exe manage.py refresh_all_tickets_live_now
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = 'Reconnect DB and rebuild tan_all_tickets_live (no SFTP re-download).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--redeploy',
            action='store_true',
            help='Also CREATE OR ALTER VW_TAN_ALL_TICKETS (slower).',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        from services.ticket_analysis_new_all_tickets_live import (
            freshness_report,
            reconnect_default_db,
            refresh_all_tickets_live,
        )

        self.stdout.write('Reconnecting DB…')
        reconnect_default_db()

        try:
            before = freshness_report()
            self.stdout.write(f"BEFORE live_rows={before.get('live_rows')} "
                              f"live_max={before.get('live_max_create_time')} "
                              f"src_max={before.get('src_running_max_createtime')}")
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f'Freshness BEFORE skipped: {exc}'))
            reconnect_default_db()

        redeploy = bool(options.get('redeploy'))
        last_exc = None
        count = 0
        for attempt in (1, 2):
            try:
                reconnect_default_db()
                self.stdout.write(
                    f'All Tickets live refresh attempt {attempt} '
                    f'(redeploy={redeploy})… may take several minutes.'
                )
                self.stdout.flush()
                count = refresh_all_tickets_live(redeploy_definition=redeploy)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                self.stderr.write(self.style.WARNING(f'Attempt {attempt} failed: {exc}'))
                reconnect_default_db()
                redeploy = False

        if last_exc is not None:
            self.stderr.write(self.style.ERROR(f'All Tickets live refresh FAILED: {last_exc}'))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(f'tan_all_tickets_live = {count} row(s)'))
        try:
            reconnect_default_db()
            after = freshness_report()
            self.stdout.write(f"AFTER live_rows={after.get('live_rows')} "
                              f"live_max={after.get('live_max_create_time')} "
                              f"src_max={after.get('src_running_max_createtime')}")
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f'Freshness AFTER skipped: {exc}'))

        try:
            from services.ticket_analysis_new_qa_page import refresh_qa_tickets_live

            reconnect_default_db()
            qa = refresh_qa_tickets_live()
            self.stdout.write(self.style.SUCCESS(f'tan_qa_tickets_live = {qa} row(s)'))
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f'QA refresh skipped: {exc}'))

        self.stdout.write(self.style.SUCCESS('DONE — hard-refresh All Tickets (Ctrl+F5).'))
