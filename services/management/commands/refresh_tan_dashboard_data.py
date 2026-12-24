"""Refresh fast dashboard objects + report All Tickets freshness.

Ops recipe when All Tickets looks stuck on an old date (e.g. 20261017) or
Power BI is pointed at heavy VW_TAN_* definition / full-UNION views:

  python manage.py refresh_tan_dashboard_data --sync-full
  python manage.py refresh_tan_dashboard_data --with-bi

Retry BI only (after lock timeout 1222 on tan_shamsi):

  python manage.py refresh_tan_dashboard_data --bi-only
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = (
        'Report All Tickets freshness, optionally force SFTP --full sync, '
        'then refill tan_*_live (+ optional current BI period).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--sync-full',
            action='store_true',
            help='Run sync_ticket_analysis_new_sftp --full before live refresh.',
        )
        parser.add_argument(
            '--with-bi',
            action='store_true',
            help='Also materialize current 2-year BI period + CURRENT views.',
        )
        parser.add_argument(
            '--bi-only',
            action='store_true',
            help='Skip live/QA/sample; only materialize current BI period + CURRENT views.',
        )
        parser.add_argument(
            '--report-only',
            action='store_true',
            help='Only print freshness report; do not sync or refresh.',
        )
        parser.add_argument(
            '--fast',
            action='store_true',
            help='Skip descriptions + view redeploy (All Tickets / QA only).',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        started = time.monotonic()

        def step(msg: str) -> None:
            elapsed = int(time.monotonic() - started)
            self.stdout.write(f'[{elapsed:>5}s] {msg}')
            self.stdout.flush()

        self._print_freshness('BEFORE')

        if options.get('report_only'):
            return

        bi_only = bool(options.get('bi_only'))
        with_bi = bool(options.get('with_bi')) or bi_only

        if bi_only:
            self.stdout.write(self.style.NOTICE(
                'BI-only mode: skipping All Tickets / QA / sample refresh.'
            ))
        else:
            if options.get('sync_full'):
                step('SFTP Full Sync (ignore checksum skip) …')
                from django.core.management import call_command

                call_command('sync_ticket_analysis_new_sftp', full=True, verbosity=1)
                self._print_freshness('AFTER SYNC')

            fast = bool(options.get('fast'))
            if not fast:
                step('Ticket descriptions live (WF *_DESC* → tan_ticket_descriptions_live) …')
                try:
                    from services.ticket_analysis_new_descriptions import (
                        refresh_ticket_descriptions_live,
                    )

                    desc = refresh_ticket_descriptions_live()
                    self.stdout.write(self.style.SUCCESS(
                        f"  tan_ticket_descriptions_live = {desc.get('rows', 0)} row(s) "
                        f"from {desc.get('tables', 0)} datasource table(s)"
                    ))
                except Exception as exc:
                    self.stderr.write(self.style.WARNING(
                        f'  descriptions refresh skipped/failed: {exc}'
                    ))
            else:
                step('Skipping descriptions (--fast)')

            step('All Tickets live refresh …')
            self.stdout.write(
                '  Building staging from VW_TAN_ALL_TICKETS then swapping into live.'
            )
            self.stdout.flush()
            from services.ticket_analysis_new_all_tickets_live import refresh_all_tickets_live

            all_count = refresh_all_tickets_live(redeploy_definition=not fast)
            self.stdout.write(self.style.SUCCESS(f'  tan_all_tickets_live = {all_count} row(s)'))
            self.stdout.flush()

            step('QA live refresh …')
            try:
                from services.ticket_analysis_new_qa_page import refresh_qa_tickets_live

                qa_count = refresh_qa_tickets_live()
                self.stdout.write(self.style.SUCCESS(f'  tan_qa_tickets_live = {qa_count} row(s)'))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'  QA refresh skipped/failed: {exc}'))

            step('Dashboard sample (~1000 rows for design) …')
            try:
                from services.ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

                sample = refresh_dashboard_sample(row_cap=1000)
                if sample.get('ok'):
                    self.stdout.write(self.style.SUCCESS(
                        f"  tan_dashboard_sample = {sample['rows']} row(s)"
                    ))
                else:
                    self.stderr.write(self.style.WARNING(
                        f"  sample skipped: {sample.get('error')}"
                    ))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'  sample skipped/failed: {exc}'))

        if with_bi:
            step('BI current period materialize + CURRENT views …')
            self.stdout.write(
                '  Uses dbo.tan_shamsi if already present (avoids lock 1222). '
                'May take many minutes — do not Ctrl+C.'
            )
            self.stdout.flush()
            try:
                from services.ticket_analysis_new_bi_periods import refresh_all_bi_periods

                bi = refresh_all_bi_periods(current_only=True)
                self.stdout.write(self.style.SUCCESS(f'  BI result: {bi}'))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f'  BI failed: {exc}'))
                self.stderr.write(
                    '  Live/QA (if run) are still OK. Retry BI alone after a short wait:\n'
                    '    python manage.py refresh_tan_dashboard_data --bi-only'
                )
                if bi_only:
                    raise SystemExit(1) from exc
        else:
            # Cheap: expose CURRENT aliases over already-materialized period tables.
            step('Ensure BI CURRENT views (no rematerialize) …')
            try:
                from services.ticket_analysis_new_bi_periods import _ensure_current_period_views

                _ensure_current_period_views()
                self.stdout.write(self.style.SUCCESS('  VW_TAN_BI_*_CURRENT ready'))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'  CURRENT views skipped: {exc}'))

        step('Power BI FAST report views (workflow / delivery / capacity) …')
        try:
            from services.ticket_analysis_new_pbi_views import deploy_pbi_report_views

            pbi = deploy_pbi_report_views(
                refresh_delivery=True,
                materialize_delivery=False,
                fast=True,
            )
            if pbi.get('ok'):
                self.stdout.write(self.style.SUCCESS(
                    f"  PBI FAST ok period={pbi.get('period')} views={list((pbi.get('views') or {}).keys())}"
                ))
            else:
                self.stderr.write(self.style.WARNING(f"  PBI deploy: {pbi.get('error')}"))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  PBI FAST skipped/failed: {exc}'))

        if not bi_only:
            self._print_freshness('AFTER REFRESH')
        self.stdout.write('')
        self.stdout.write(self.style.NOTICE('Dashboard objects (FAST) — point Power BI here:'))
        self.stdout.write('  dbo.tan_dashboard_sample  /  dbo.VW_TAN_DASHBOARD_SAMPLE  (~1000 design rows)')
        self.stdout.write('  dbo.tan_all_tickets_live  /  dbo.VW_TAN_ALL_TICKETS_LIVE')
        self.stdout.write('  dbo.tan_qa_tickets_live   /  dbo.VW_TAN_QA_TICKETS')
        self.stdout.write('  dbo.VW_TAN_BI_TICKET_STEPS_CURRENT')
        self.stdout.write('  dbo.VW_TAN_BI_CAPACITY_CURRENT')
        self.stdout.write('  dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT')
        self.stdout.write('  dbo.VW_TAN_PBI_DELIVERY_CURRENT')
        self.stdout.write('  dbo.VW_TAN_PBI_CAPACITY_CURRENT')
        self.stdout.write('')
        self.stdout.write(self.style.WARNING('Do NOT use in dashboards:'))
        self.stdout.write('  dbo.VW_TAN_ALL_TICKETS          (heavy definition — ~10s+ even for TOP 50)')
        self.stdout.write('  dbo.VW_TAN_BI_TICKET_STEPS      (prefer *_CURRENT)')
        self.stdout.write('  dbo.VW_TAN_BI_CAPACITY          (prefer *_CURRENT)')

    def _print_freshness(self, label: str) -> None:
        from services.ticket_analysis_new_all_tickets_live import freshness_report

        report = freshness_report()
        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING(f'=== Freshness {label} ==='))
        for key in (
            'live_ready',
            'live_rows',
            'live_max_create_time',
            'live_refreshed_at',
            'src_running_rows',
            'src_running_max_createtime',
            'src_any_max_createtime',
            'hint',
        ):
            self.stdout.write(f'  {key}: {report.get(key)}')
