"""Materialize dbo.tan_workflow_steps_report + VW_TAN_WORKFLOW_STEPS (offline-safe).

  python manage.py refresh_tan_workflow_steps_report --skip-checks

If dbo.tan_pbi_workflow_steps_all is missing, this command builds it first
(via deploy_tan_pbi_workflow_steps_all_fast) unless --no-build-source is set.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import connection


def _table_exists(name: str) -> bool:
    with connection.cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', 'U'])
        row = cur.fetchone()
        return bool(row and row[0])


class Command(BaseCommand):
    help = 'Refresh ticket descriptions + materialize VW_TAN_WORKFLOW_STEPS report table.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--skip-descriptions',
            action='store_true',
            help='Skip tan_ticket_descriptions_live refresh',
        )
        parser.add_argument(
            '--no-build-source',
            action='store_true',
            help='Do not auto-run PBI ALL FAST when tan_pbi_workflow_steps_all is missing',
        )

    def handle(self, *args, **options):
        if not options.get('skip_descriptions'):
            self.stdout.write('Refreshing tan_ticket_descriptions_live ...')
            from services.ticket_analysis_new_descriptions import refresh_ticket_descriptions_live

            desc = refresh_ticket_descriptions_live()
            self.stdout.write(self.style.SUCCESS(
                f"  descriptions: rows={desc.get('rows')} tables={desc.get('tables')}"
            ))

        source_ok = (
            _table_exists('tan_pbi_workflow_steps_all')
            or _table_exists('tan_pbi_workflow_steps_2026')
        )
        if not source_ok and not options.get('no_build_source'):
            self.stdout.write(self.style.WARNING(
                'Source tan_pbi_workflow_steps_all missing - running PBI ALL FAST first ...'
            ))
            from services.ticket_analysis_new_pbi_workflow_all_fast import (
                deploy_pbi_workflow_steps_all_fast,
            )

            deploy = deploy_pbi_workflow_steps_all_fast()
            if not deploy.get('ok'):
                self.stderr.write(self.style.ERROR(
                    f"PBI ALL FAST failed: {deploy.get('error') or deploy}"
                ))
                raise SystemExit(1)
            self.stdout.write(self.style.SUCCESS(
                f"  PBI ALL FAST OK in {deploy.get('seconds')}s "
                f"rows={deploy.get('rows')} tickets={deploy.get('tickets')}"
            ))
        elif not source_ok:
            self.stderr.write(self.style.ERROR(
                'dbo.tan_pbi_workflow_steps_all missing. '
                'Run: python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks'
            ))
            raise SystemExit(1)

        self.stdout.write('Materializing tan_workflow_steps_report ...')
        from services.ticket_analysis_new_workflow_report import refresh_workflow_steps_report

        result = refresh_workflow_steps_report()
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(str(result)))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(
            f"OK in {result.get('seconds')}s - rows={result.get('rows')} "
            f"tickets={result.get('tickets')} with_desc={result.get('rows_with_description')} "
            f"view={result.get('view')}"
        ))
