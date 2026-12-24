"""Load local SDM_Data CSVs into tan_sftp_* and refresh TAN live surfaces.

  python manage.py import_tan_sdm_folder
  python manage.py import_tan_sdm_folder --local-dir "H:\\...\\services\\SDM_Data"
  python manage.py import_tan_sdm_folder --schema-only
  python manage.py import_tan_sdm_folder --skip-refresh
"""
from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from services.ticket_analysis_new_csv_load import default_sdm_data_dir, load_folder


class Command(BaseCommand):
    help = (
        'Upsert every CSV under services/SDM_Data into dbo.tan_sftp_*, '
        'including new TBL_WF*_DATASOURCE types, then refresh descriptions + '
        'All Tickets / QA / sample live tables.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--local-dir',
            default='',
            help='CSV folder (default: services/SDM_Data).',
        )
        parser.add_argument(
            '--schema-only',
            action='store_true',
            help='Create/extend tables from headers only.',
        )
        parser.add_argument(
            '--skip-refresh',
            action='store_true',
            help='Load tables only; do not refresh live queues / descriptions.',
        )

    def handle(self, *args, **options):
        folder = (
            Path(options['local_dir']).resolve()
            if options.get('local_dir')
            else default_sdm_data_dir()
        )
        if not folder.is_dir():
            raise CommandError(f'CSV directory not found: {folder}')

        self.stdout.write(f'SDM folder: {folder}')
        self.stdout.flush()

        if options.get('schema_only'):
            from services.ticket_analysis_new_csv_load import bootstrap_tables_from_folder

            results = bootstrap_tables_from_folder(folder)
            for filename, item in results.items():
                self.stdout.write(
                    f"  {filename} -> dbo.{item['table']} ({item['columns']} cols)"
                )
            self.stdout.write(self.style.SUCCESS(f'Schema ready: {len(results)} table(s)'))
            return

        def progress(message: str) -> None:
            self.stdout.write(message)
            self.stdout.flush()

        summary = load_folder(folder, progress=progress)
        for item in summary['files']:
            self.stdout.write(
                self.style.SUCCESS(
                    f"  {item['file']} -> dbo.{item['table']} "
                    f"read={item['read']} upserted={item['upserted']} "
                    f"unchanged={item['unchanged']} rows={item['rows_in_table']}"
                )
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {summary['tables']} file(s), "
                f"{summary['rows_read']} read, {summary['rows_upserted']} upserted"
            )
        )

        if options.get('skip_refresh'):
            self.stdout.write('Skip refresh (--skip-refresh).')
            return

        self.stdout.write('Refreshing ticket descriptions …')
        self.stdout.flush()
        from services.ticket_analysis_new_descriptions import refresh_ticket_descriptions_live

        desc = refresh_ticket_descriptions_live()
        self.stdout.write(self.style.SUCCESS(
            f"  tan_ticket_descriptions_live = {desc.get('rows')} "
            f"(from {desc.get('tables')} datasource tables)"
        ))

        self.stdout.write('Refreshing All Tickets live (may take minutes) …')
        self.stdout.flush()
        from services.ticket_analysis_new_all_tickets_live import refresh_all_tickets_live

        all_n = refresh_all_tickets_live(redeploy_definition=True)
        self.stdout.write(self.style.SUCCESS(f'  tan_all_tickets_live = {all_n}'))

        self.stdout.write('Refreshing QA live …')
        self.stdout.flush()
        try:
            from services.ticket_analysis_new_qa_page import refresh_qa_tickets_live

            qa_n = refresh_qa_tickets_live()
            self.stdout.write(self.style.SUCCESS(f'  tan_qa_tickets_live = {qa_n}'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  QA refresh failed: {exc}'))

        try:
            from services.ticket_analysis_new_workflow_page import deploy_vw_tan_workflow_tickets

            deploy_vw_tan_workflow_tickets()
            self.stdout.write(self.style.SUCCESS('  VW_TAN_WORKFLOW_TICKETS deployed'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  Workflow view: {exc}'))

        try:
            from services.ticket_analysis_new_dashboard_sample import refresh_dashboard_sample

            sample = refresh_dashboard_sample(row_cap=1000)
            if sample.get('ok'):
                self.stdout.write(self.style.SUCCESS(
                    f"  tan_dashboard_sample = {sample['rows']}"
                ))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'  sample: {exc}'))

        self.stdout.write('')
        self.stdout.write(self.style.NOTICE('Ready for UI / SQL:'))
        self.stdout.write('  dbo.tan_all_tickets_live (+ Description)')
        self.stdout.write('  dbo.tan_qa_tickets_live (+ Description)')
        self.stdout.write('  dbo.tan_ticket_descriptions_live')
        self.stdout.write('  dbo.VW_TAN_ALL_TICKETS_LIVE / VW_TAN_QA_TICKETS')
        self.stdout.write('  Workflow list attaches Description from descriptions live')
