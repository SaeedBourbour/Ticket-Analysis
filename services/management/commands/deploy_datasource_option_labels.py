"""Deploy FORMCONF option-label views for all tan_sftp_TBL_*_DATASOURCE tables.

  python manage.py deploy_datasource_option_labels --skip-checks
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = (
        'Build tan_dim_formconf_option and VW_*_DATASOURCE_labeled views '
        'mapping column option ids → OPTIONLABEL / DATASOURCEID.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--no-rebuild-dim',
            action='store_true',
            help='Reuse existing tan_dim_formconf_option if present.',
        )

    def handle(self, *args, **options):
        from services.dw_studio.datasource_option_labels import (
            deploy_all_datasource_label_views,
        )

        result = deploy_all_datasource_label_views(
            rebuild_dim=not options.get('no_rebuild_dim'),
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Dim rows={result.get('dim', {}).get('row_count')} | "
                f"views={result['views_created']} skipped={result['skipped']} "
                f"failed={result['failed']} | mapped fields={len(result.get('field_mapping') or [])}"
            )
        )
        for row in (result.get('field_mapping') or [])[:40]:
            self.stdout.write(
                f"  {row['table']}.{row['column']} → OPTIONLABEL "
                f"(DATASOURCEID={row.get('DATASOURCEID') or '?'}, hit={row.get('hit_ratio')})"
            )
        if len(result.get('field_mapping') or []) > 40:
            self.stdout.write(f"  … +{len(result['field_mapping']) - 40} more")
        for r in result.get('results') or []:
            if not r.get('ok'):
                self.stderr.write(self.style.ERROR(f"FAIL {r.get('table')}: {r.get('error')}"))
