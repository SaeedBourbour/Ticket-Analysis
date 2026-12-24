"""Deploy the current SFTP-backed Ticket Analysis New views on WF.

Creates VW_TAN_ALL_TICKETS + tan_all_tickets_live, BI / Workflow / QA views,
and drops the retired VW_TAN_* reporting names that must not be recreated.

Default BI deploy refreshes only the current 2-year period (fast on ops).
Use --bi-full for a full history rebuild (can take hours on large DBs).
"""
from __future__ import annotations

import importlib
import time

from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = (
        'Deploy VW_TAN_ALL_TICKETS / tan_all_tickets_live, BI, Workflow, and QA '
        'views; retire old VW_TAN_* reporting views.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--skip-retire',
            action='store_true',
            help='Do not DROP retired VW_TAN_* views.',
        )
        parser.add_argument(
            '--skip-refresh',
            action='store_true',
            help='Deploy view definitions only; skip live-table / BI materialize refill.',
        )
        parser.add_argument(
            '--fast',
            action='store_true',
            help=(
                'Ops-recommended: All Tickets live + Workflow + QA only. '
                'Skips BI materialization (use --with-bi / --bi-full separately).'
            ),
        )
        parser.add_argument(
            '--skip-bi',
            action='store_true',
            help='Skip BI period materialization (All Tickets / Workflow / QA still run).',
        )
        parser.add_argument(
            '--with-bi',
            action='store_true',
            help='Refresh current 2-year BI period tables (slower; for Power BI).',
        )
        parser.add_argument(
            '--bi-full',
            action='store_true',
            help=(
                'Rebuild every BI CreateDate period since 2017. '
                'Can take hours on large ops databases.'
            ),
        )
        parser.add_argument(
            '--skip-qa',
            action='store_true',
            help='Skip QA live-table refresh.',
        )
        parser.add_argument(
            '--skip-workflow',
            action='store_true',
            help='Skip VW_TAN_WORKFLOW_TICKETS deploy.',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        required = (
            'tan_sftp_NF_SYS_PROCESS',
            'tan_sftp_NF_SYS_PROCESS_RECORD',
        )
        missing = self._missing_tables(required)
        if missing:
            self.stderr.write(
                self.style.ERROR(
                    'Required SFTP tables missing on WF: '
                    + ', '.join(missing)
                    + '. Run Full SFTP sync from Ticket Analysis New → Management first.'
                )
            )
            raise SystemExit(1)

        results: list[tuple[str, str]] = []
        started = time.monotonic()

        def step(label: str) -> None:
            elapsed = int(time.monotonic() - started)
            self.stdout.write(f'[{elapsed:>5}s] {label} …')
            self.stdout.flush()

        # --- All Tickets ---
        try:
            from services.ticket_analysis_new_all_tickets_live import (
                deploy_vw_tan_all_tickets,
                refresh_all_tickets_live,
            )

            if options.get('skip_refresh'):
                step('All Tickets view (no live refresh)')
                name = deploy_vw_tan_all_tickets()
                results.append((name, 'ok'))
                results.append(('tan_all_tickets_live', 'skipped'))
            else:
                step('All Tickets live refresh (definition view + tan_all_tickets_live)')
                count = refresh_all_tickets_live()
                results.append(('VW_TAN_ALL_TICKETS / VW_TAN_ALL_TICKETS_LIVE', 'ok'))
                results.append(('tan_all_tickets_live', f'{count} row(s)'))
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f'All Tickets deploy failed: {exc}'))
            raise SystemExit(1) from exc

        # --- BI (opt-in: slow on large ops DBs) ---
        # Default / --fast / --skip-bi → skip.  --with-bi → current period.  --bi-full → all years.
        skip_bi = bool(
            options.get('skip_bi')
            or options.get('fast')
            or not (options.get('with_bi') or options.get('bi_full'))
        )
        if skip_bi:
            results.append(('VW_TAN_BI_*', 'skipped (use --with-bi or --bi-full)'))
        else:
            bi_current_only = not bool(options.get('bi_full'))
            bi_mode = 'current period only' if bi_current_only else 'FULL history (slow)'
            for label, module_path, fn_name in (
                ('VW_TAN_BI_TICKET_STEPS', 'services.ticket_analysis_new_bi_view', 'deploy_vw_tan_bi_ticket_steps'),
                ('VW_TAN_BI_CAPACITY', 'services.ticket_analysis_new_bi_capacity', 'deploy_vw_tan_bi_capacity'),
            ):
                try:
                    step(f'{label} ({bi_mode})')
                    mod = importlib.import_module(module_path)
                    fn = getattr(mod, fn_name)
                    obj = fn(current_only=bi_current_only) or label
                    results.append((str(obj), f'ok ({bi_mode})'))
                except Exception as exc:
                    self.stderr.write(self.style.WARNING(f'{label}: {exc}'))
                    results.append((label, f'failed: {exc}'))

        # --- Workflow ---
        if options.get('skip_workflow'):
            results.append(('VW_TAN_WORKFLOW_TICKETS', 'skipped'))
        else:
            try:
                step('Workflow tickets view')
                from services.ticket_analysis_new_workflow_page import deploy_vw_tan_workflow_tickets

                obj = deploy_vw_tan_workflow_tickets() or 'VW_TAN_WORKFLOW_TICKETS'
                results.append((str(obj), 'ok'))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'Workflow: {exc}'))
                results.append(('VW_TAN_WORKFLOW_TICKETS', f'failed: {exc}'))

        # --- QA ---
        if options.get('skip_qa'):
            results.append(('tan_qa_tickets_live', 'skipped'))
        else:
            try:
                from services.ticket_analysis_new_qa_page import (
                    deploy_vw_tan_qa_tickets,
                    refresh_qa_tickets_live,
                )

                if options.get('skip_refresh'):
                    step('QA view (no live refresh)')
                    deploy_vw_tan_qa_tickets()
                    results.append(('VW_TAN_QA_TICKETS', 'ok (live refresh skipped)'))
                else:
                    step('QA live refresh')
                    qa_count = refresh_qa_tickets_live()
                    results.append(('VW_TAN_QA_TICKETS / tan_qa_tickets_live', f'{qa_count} row(s)'))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'QA live: {exc}'))
                results.append(('tan_qa_tickets_live', f'failed: {exc}'))

        # --- ~1000-row design sample (fast; from live only) ---
        if options.get('skip_refresh'):
            results.append(('tan_dashboard_sample', 'skipped'))
        else:
            try:
                step('Dashboard sample (~1000 newest live rows)')
                from services.ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

                sample = refresh_dashboard_sample(row_cap=1000)
                if sample.get('ok'):
                    results.append(('tan_dashboard_sample', f"{sample['rows']} row(s)"))
                else:
                    results.append(('tan_dashboard_sample', f"skipped: {sample.get('error')}"))
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'Dashboard sample: {exc}'))
                results.append(('tan_dashboard_sample', f'failed: {exc}'))

        if not options.get('skip_retire'):
            step('Retire old VW_TAN_* reporting views')
            from services.ticket_analysis_new_sql_views import retire_tan_reporting_views

            dropped = retire_tan_reporting_views()
            self.stdout.write(f'Retired {len(dropped)} old reporting view(s).')

        for name, status in results:
            self.stdout.write(f'{name}: {status}')
        elapsed = int(time.monotonic() - started)
        self.stdout.write(self.style.SUCCESS(
            f'SFTP Ticket Analysis views deploy finished in {elapsed}s.'
        ))
        try:
            from services.ticket_analysis_new_wf_catalog import list_existing_tan_objects

            found = list_existing_tan_objects()
            self.stdout.write('WF objects now present:')
            for name in found['tables']:
                self.stdout.write(f'  TABLE dbo.{name}')
            for name in found['views']:
                self.stdout.write(f'  VIEW  dbo.{name}')
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'Could not list WF objects: {exc}'))

    def _missing_tables(self, names: tuple[str, ...]) -> list[str]:
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT t.name
                FROM sys.tables t
                INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
                WHERE s.name = N'dbo' AND t.name IN ({})
                """.format(','.join(['%s'] * len(names))),
                list(names),
            )
            found = {str(row[0]) for row in cur.fetchall()}
        return [name for name in names if name not in found]
