"""Backfill WF tan_sftp_* / native tables from staged SFTP CSV folder."""
from django.core.management.base import BaseCommand

from services.ticket_analysis_new_relational_backfill import backfill_relational_from_staging
from services.ticket_analysis_new_source import get_or_create_ta_new_config


class Command(BaseCommand):
    help = (
        'Import staged SFTP CSVs into WF relational tables (NF_SYS_PROCESS, datasources, …). '
        'Run after sync when deploy_tan_combined_views reports missing tables.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-id',
            default='',
            help='Import run batch UUID (default: active SFTP batch).',
        )
        parser.add_argument(
            '--only',
            action='append',
            default=[],
            metavar='CSV',
            help='Backfill one CSV only (repeatable), e.g. --only NF_SYS_PROCESS_RECORD.csv',
        )
        parser.add_argument(
            '--deploy-views',
            action='store_true',
            help='Run deploy_tan_combined_views after core tables are present on WF.',
        )

    def handle(self, *args, **options):
        cfg = get_or_create_ta_new_config()
        batch_id = (options.get('batch_id') or cfg.active_batch_id or '').strip()
        if not batch_id:
            self.stderr.write(self.style.ERROR('No batch id — set --batch-id or run SFTP sync first.'))
            raise SystemExit(1)

        only = [str(x).strip() for x in (options.get('only') or []) if str(x).strip()]
        result = backfill_relational_from_staging(batch_id, sources=only or None)
        if result.get('staging_dir'):
            self.stdout.write(f"Staging: {result['staging_dir']}")
        if result.get('missing_in_staging'):
            self.stderr.write(self.style.ERROR(
                'Missing in staging: ' + ', '.join(result['missing_in_staging']),
            ))

        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(str(result.get('error') or result)))
            if result.get('hint'):
                self.stderr.write(result['hint'])
            if result.get('missing_on_wf_after'):
                self.stderr.write(self.style.ERROR(
                    'Still missing on WF after backfill: '
                    + ', '.join(result['missing_on_wf_after']),
                ))
            for name, detail in (result.get('results') or {}).items():
                if not detail.get('ok'):
                    self.stderr.write(f'  {name}: {detail.get("error", detail)}')
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            f"Backfill from {result.get('staging_dir')}: "
            f"{result.get('files_ok')}/{result.get('files_total')} files OK."
        ))
        for name, detail in sorted((result.get('results') or {}).items()):
            if detail.get('ok'):
                self.stdout.write(
                    f"  {name}: rows={detail.get('rows_read')} "
                    f"table_rows={detail.get('table_rows')}"
                )
        if result.get('missing_on_wf_after'):
            self.stderr.write(self.style.WARNING(
                'Partial backfill — still missing on WF: '
                + ', '.join(result['missing_on_wf_after']),
            ))

        if options.get('deploy_views'):
            from services.ticket_analysis_new_combined_sql import deploy_combined_views

            try:
                deployed = deploy_combined_views(publish=True)
                self.stdout.write(self.style.SUCCESS(f'Deployed views: {len(deployed)}'))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f'deploy_combined_views failed: {exc}'))
                raise SystemExit(1) from exc
