"""Create tan_sftp_* tables from CSV headers, then load SDM_Data rows."""
from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from services.ticket_analysis_new_csv_load import default_sdm_data_dir, load_folder


class Command(BaseCommand):
    help = (
        'Ensure a WF table exists for every CSV in SDM_Data, then upsert rows '
        'with natural_key dedup. Optionally deploy CSV JOIN reporting views.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--local-dir',
            default='',
            help='CSV folder (default: services/SDM_Data under BASE_DIR).',
        )
        parser.add_argument(
            '--schema-only',
            action='store_true',
            help='Create/extend tables from headers without loading row data.',
        )
        parser.add_argument(
            '--deploy-views',
            action='store_true',
            help='Deploy CSV JOIN reporting views after load.',
        )

    def handle(self, *args, **options):
        folder = (
            Path(options.get('local_dir')).resolve()
            if options.get('local_dir')
            else default_sdm_data_dir()
        )
        if not folder.is_dir():
            raise CommandError(f'CSV directory not found: {folder}')

        if options.get('schema_only'):
            from services.ticket_analysis_new_csv_load import bootstrap_tables_from_folder

            results = bootstrap_tables_from_folder(folder)
            for filename, item in results.items():
                self.stdout.write(
                    f"{filename} -> dbo.{item['table']} ({item['columns']} columns)"
                )
            self.stdout.write(self.style.SUCCESS(f'Schema ready: {len(results)} table(s)'))
        else:
            def progress(message: str) -> None:
                self.stdout.write(message)
                self.stdout.flush()

            summary = load_folder(folder, progress=progress)
            for item in summary['files']:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"{item['file']} -> dbo.{item['table']} "
                        f"read={item['read']} upserted={item['upserted']} "
                        f"unchanged={item['unchanged']} table_rows={item['rows_in_table']}"
                    )
                )
            self.stdout.write(
                self.style.SUCCESS(
                    f"Loaded {summary['tables']} CSV file(s), "
                    f"{summary['rows_read']} rows read, "
                    f"{summary['rows_upserted']} upserted from {folder}"
                )
            )

        if options.get('deploy_views'):
            from services.ticket_analysis_new_combined_sql import deploy_combined_views

            deployed = deploy_combined_views(
                publish=True,
                materialize_batch_id=None,
                skip_type_views=False,
            )
            for name, obj in deployed.items():
                self.stdout.write(f'{name} -> {obj}')

        self.stdout.write(f'BASE_DIR={settings.BASE_DIR}')
