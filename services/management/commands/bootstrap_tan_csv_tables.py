"""Create/extend WF relational tables for every CSV without loading row data."""
from __future__ import annotations

import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from services.ticket_analysis_new_encoding import normalize_csv_column_name
from services.ticket_analysis_new_relational import (
    ensure_source_schemas,
    register_source_schema,
)


class Command(BaseCommand):
    help = (
        'Create/extend dbo.tan_sftp_* tables for every CSV in a local SDM_Data '
        'folder. Reads headers only; row import remains a separate pipeline step.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--local-dir',
            default='',
            help='CSV folder (default: services/SDM_Data under BASE_DIR).',
        )
        parser.add_argument(
            '--deploy-views',
            action='store_true',
            help='Deploy current-batch reporting views after table bootstrap.',
        )

    def handle(self, *args, **options):
        folder = (
            Path(options.get('local_dir')).resolve()
            if options.get('local_dir')
            else (Path(settings.BASE_DIR) / 'services' / 'SDM_Data').resolve()
        )
        if not folder.is_dir():
            raise CommandError(f'CSV directory not found: {folder}')

        from services.ticket_analysis_new_sftp import open_sdm_csv_text, resolve_sdm_csv_path

        by_name: dict[str, Path] = {p.name: p for p in folder.glob('*.csv') if p.is_file()}
        for gz in folder.glob('*.csv.gz'):
            if gz.is_file():
                by_name.setdefault(gz.name[:-3], gz)
        if not by_name:
            raise CommandError(f'No CSV files found in: {folder}')

        schemas: list[tuple[str, list[str]]] = []
        for filename, path in sorted(by_name.items(), key=lambda item: item[0].casefold()):
            resolved = resolve_sdm_csv_path(path)
            with open_sdm_csv_text(resolved, encoding='utf-8-sig', newline='') as stream:
                headers = [
                    normalize_csv_column_name(value)
                    for value in (next(csv.reader(stream), []) or [])
                    if normalize_csv_column_name(value)
                ]
            if not headers:
                raise CommandError(f'Empty CSV header: {filename}')
            schemas.append((filename, headers))
            self.stdout.write(f'Discovered {filename}: {len(headers)} column(s)')

        results = ensure_source_schemas(schemas)
        for filename, headers in schemas:
            register_source_schema(filename, headers)
            item = results[filename]
            self.stdout.write(
                self.style.SUCCESS(
                    f"{filename} -> dbo.{item['table']} ({item['columns']} columns)"
                )
            )

        if options.get('deploy_views'):
            from services.ticket_analysis_new_combined_sql import deploy_combined_views

            deployed = deploy_combined_views(
                publish=True,
                materialize_batch_id=None,
                skip_type_views=False,
            )
            self.stdout.write(f'Deployed views: {deployed}')

        self.stdout.write(
            self.style.SUCCESS(
                f'WF schema bootstrap complete: {len(results)} table(s) from {folder}'
            )
        )
