"""Audit + repair TAN live tables / views for ops.

  python manage.py ensure_tan_ops_ready
  python manage.py ensure_tan_ops_ready --refresh-live
  python manage.py ensure_tan_ops_ready --with-bi
  python manage.py ensure_tan_ops_ready --report-only
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


REQUIRED_TABLES = (
    'tan_sftp_NF_SYS_PROCESS',
    'tan_sftp_NF_SYS_PROCESS_RECORD',
)

LIVE_OBJECTS = (
    ('U', 'tan_all_tickets_live'),
    ('U', 'tan_qa_tickets_live'),
    ('U', 'tan_dashboard_sample'),
    ('U', 'tan_ticket_descriptions_live'),
    ('V', 'VW_TAN_ALL_TICKETS_LIVE'),
    ('V', 'VW_TAN_QA_TICKETS'),
    ('V', 'VW_TAN_DASHBOARD_SAMPLE'),
    ('V', 'VW_TAN_TICKET_DESCRIPTIONS_LIVE'),
    ('V', 'VW_TAN_WORKFLOW_TICKETS'),
)

BI_OBJECTS = (
    ('V', 'VW_TAN_BI_TICKET_STEPS_CURRENT'),
    ('V', 'VW_TAN_BI_CAPACITY_CURRENT'),
)

HEAVY_AVOID = (
    'VW_TAN_ALL_TICKETS',  # definition only — OK to exist
    'VW_TAN_BI_TICKET_STEPS',
    'VW_TAN_BI_CAPACITY',
)


class Command(BaseCommand):
    help = 'Check and repair Ticket Analysis New live tables/views for ops.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--report-only',
            action='store_true',
            help='Print inventory only; do not create/refresh.',
        )
        parser.add_argument(
            '--refresh-live',
            action='store_true',
            help='Refill descriptions + All Tickets + QA + sample (can take minutes).',
        )
        parser.add_argument(
            '--with-bi',
            action='store_true',
            help='Also materialize current BI period + CURRENT views.',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        self.stdout.write(self.style.MIGRATE_HEADING('=== TAN ops inventory ==='))
        missing_core = []
        for name in REQUIRED_TABLES:
            ok = self._exists(name, 'U')
            self._line(ok, f'TABLE {name}')
            if not ok:
                missing_core.append(name)

        ds = self._list_like('tan_sftp_TBL_WF%_DATASOURCE')
        self.stdout.write(f'Datasource tables: {len(ds)}')
        for name in ds[:40]:
            self.stdout.write(f'  - {name}')
        if len(ds) > 40:
            self.stdout.write(f'  ... +{len(ds) - 40} more')

        for kind, name in LIVE_OBJECTS:
            self._line(self._exists(name, kind), f'{kind} {name}')

        for kind, name in BI_OBJECTS:
            self._line(self._exists(name, kind), f'{kind} {name} (optional BI)')

        self.stdout.write('')
        self.stdout.write(self.style.WARNING('Do NOT query these in dashboards (heavy):'))
        for name in HEAVY_AVOID:
            exists = self._exists(name, 'V')
            mark = 'present' if exists else 'absent'
            self.stdout.write(f'  {name} [{mark}]')

        if missing_core:
            self.stderr.write(self.style.ERROR(
                'Core SFTP tables missing. Load SDM first:\n'
                '  python manage.py import_tan_sdm_folder --local-dir .\\services\\SDM_Data\n'
                'or: python manage.py sync_ticket_analysis_new_sftp --full'
            ))
            if options.get('report_only'):
                return
            raise SystemExit(2)

        if options.get('report_only'):
            return

        self.stdout.write('')
        self.stdout.write(self.style.MIGRATE_HEADING('=== Deploy / ensure objects ==='))

        # Descriptions table + view
        try:
            from services.ticket_analysis_new_descriptions import (
                ensure_descriptions_live_table,
                refresh_ticket_descriptions_live,
            )

            ensure_descriptions_live_table()
            self.stdout.write(self.style.SUCCESS('  tan_ticket_descriptions_live ensured'))
            if options.get('refresh_live'):
                self.stdout.write('  Refreshing descriptions …')
                self.stdout.flush()
                desc = refresh_ticket_descriptions_live()
                self.stdout.write(self.style.SUCCESS(
                    f"  descriptions rows={desc.get('rows')} tables={desc.get('tables')}"
                ))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  descriptions: {exc}'))

        # All Tickets definition + LIVE view shell
        try:
            from services.ticket_analysis_new_all_tickets_live import (
                deploy_vw_tan_all_tickets,
                ensure_all_tickets_live_table,
                refresh_all_tickets_live,
            )

            ensure_all_tickets_live_table()
            deploy_vw_tan_all_tickets()
            self.stdout.write(self.style.SUCCESS('  VW_TAN_ALL_TICKETS / LIVE ensured'))
            if options.get('refresh_live'):
                self.stdout.write('  Refreshing All Tickets live (heavy) …')
                self.stdout.flush()
                n = refresh_all_tickets_live(redeploy_definition=True)
                self.stdout.write(self.style.SUCCESS(f'  tan_all_tickets_live = {n}'))
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f'  All Tickets: {exc}'))
            raise SystemExit(1) from exc

        # Workflow thin view
        try:
            from services.ticket_analysis_new_workflow_page import deploy_vw_tan_workflow_tickets

            deploy_vw_tan_workflow_tickets()
            self.stdout.write(self.style.SUCCESS('  VW_TAN_WORKFLOW_TICKETS ensured'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  Workflow: {exc}'))

        # Reject tickets — thin views only by default (seconds).
        # Full live refill only with --refresh-live (uses FAST 3-month SQL).
        try:
            from services.ticket_analysis_new_reject_tickets import (
                count_reject_tickets,
                deploy_vw_reject_tickets,
                refresh_reject_tickets_live,
            )

            deploy_vw_reject_tickets(ensure_base=False, materialize=False, fast=True)
            if options.get('refresh_live'):
                self.stdout.write('  Refreshing Reject live (fast 3-month SQL) …')
                self.stdout.flush()
                n = refresh_reject_tickets_live(
                    redeploy_definition=False,
                    ensure_indexes=False,
                    use_fast=True,
                )
                self.stdout.write(self.style.SUCCESS(f'  VW_RejectTickets live = {n}'))
            else:
                n = count_reject_tickets()
                self.stdout.write(self.style.SUCCESS(
                    f'  VW_RejectTickets thin views OK (live rows≈{n}; '
                    f'use --refresh-live to refill)'
                ))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  VW_RejectTickets: {exc}'))

        # QA
        try:
            from services.ticket_analysis_new_qa_page import (
                deploy_vw_tan_qa_tickets,
                ensure_qa_tickets_live_table,
                refresh_qa_tickets_live,
            )

            ensure_qa_tickets_live_table()
            deploy_vw_tan_qa_tickets()
            self.stdout.write(self.style.SUCCESS('  VW_TAN_QA_TICKETS ensured'))
            if options.get('refresh_live'):
                self.stdout.write('  Refreshing QA live …')
                self.stdout.flush()
                n = refresh_qa_tickets_live()
                self.stdout.write(self.style.SUCCESS(f'  tan_qa_tickets_live = {n}'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  QA: {exc}'))

        # Sample
        try:
            from services.ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

            sample = refresh_dashboard_sample(row_cap=1000)
            if sample.get('ok'):
                self.stdout.write(self.style.SUCCESS(
                    f"  tan_dashboard_sample = {sample['rows']}"
                ))
            else:
                self.stderr.write(self.style.WARNING(f"  sample: {sample.get('error')}"))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  sample: {exc}'))

        # Always wire CURRENT aliases when period tables already exist (cheap).
        try:
            from services.ticket_analysis_new_bi_periods import _ensure_current_period_views

            _ensure_current_period_views()
            self.stdout.write(self.style.SUCCESS(
                '  VW_TAN_BI_*_CURRENT ensured (from existing period tables)'
            ))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  BI CURRENT views: {exc}'))

        if options.get('with_bi'):
            self.stdout.write('  BI current period rematerialize …')
            self.stdout.flush()
            try:
                from services.ticket_analysis_new_bi_periods import refresh_all_bi_periods

                bi = refresh_all_bi_periods(current_only=True)
                self.stdout.write(self.style.SUCCESS(f'  BI: {bi}'))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f'  BI failed: {exc}'))
                self.stderr.write('  Retry: python manage.py refresh_tan_dashboard_data --bi-only')

        # Power BI report presentation views (Jalali titles + delivery table).
        try:
            from services.ticket_analysis_new_pbi_views import deploy_pbi_report_views

            pbi = deploy_pbi_report_views(refresh_delivery=True, materialize_delivery=False)
            if pbi.get('ok'):
                self.stdout.write(self.style.SUCCESS(f'  PBI report views: {pbi.get("views")}'))
            else:
                self.stderr.write(self.style.WARNING(f'  PBI views: {pbi.get("error")}'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  PBI views: {exc}'))

        self.stdout.write('')
        self.stdout.write(self.style.NOTICE('Point dashboards / Power BI at (FAST):'))
        self.stdout.write('  dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT')
        self.stdout.write('  dbo.VW_TAN_PBI_DELIVERY_CURRENT')
        self.stdout.write('  dbo.VW_TAN_PBI_CAPACITY_CURRENT')
        self.stdout.write('  dbo.VW_TAN_DASHBOARD_SAMPLE          (~1000 design rows)')
        self.stdout.write('  dbo.VW_TAN_ALL_TICKETS_LIVE')
        self.stdout.write(self.style.WARNING('Never use dbo.VW_TAN_ALL_TICKETS / full BI UNION in Power BI'))

    def _exists(self, name: str, kind: str) -> bool:
        with connection.cursor() as cur:
            cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
            row = cur.fetchone()
        return bool(row and row[0])

    def _list_like(self, pattern: str) -> list[str]:
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT t.name
                FROM sys.tables t
                INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
                WHERE s.name = N'dbo' AND t.name LIKE %s
                ORDER BY t.name
                """,
                [pattern],
            )
            return [str(r[0]) for r in cur.fetchall()]

    def _line(self, ok: bool, label: str) -> None:
        if ok:
            self.stdout.write(self.style.SUCCESS(f'  OK   {label}'))
        else:
            self.stdout.write(self.style.WARNING(f'  MISS {label}'))
