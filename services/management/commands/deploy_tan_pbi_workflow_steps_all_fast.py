"""Deploy FAST Fact/Dim VW_TAN_PBI_WORKFLOW_STEPS_ALL (no Jalali).

Usage (ops):
  python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from services.ticket_analysis_new_pbi_workflow_all_fast import deploy_pbi_workflow_steps_all_fast


class Command(BaseCommand):
    help = (
        'Materialize VW_TAN_PBI_WORKFLOW_STEPS_ALL via Fact/Dim tables '
        '(fast, no Jalali columns, all ticket types).'
    )

    def handle(self, *args, **options):
        self.stdout.write('Deploying FAST PBI workflow steps ALL (Fact/Dim)…')
        result = deploy_pbi_workflow_steps_all_fast()
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(result.get('error') or 'failed'))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(
            f"OK in {result.get('seconds')}s — "
            f"rows={result.get('rows')} tickets={result.get('tickets')} "
            f"datasources={result.get('datasource_count')} "
            f"table={result.get('table')} view={result.get('view')}"
        ))
        stems = result.get('datasource_stems') or []
        if stems:
            self.stdout.write('  stems: ' + ', '.join(stems))
        missing = result.get('missing_required_stems') or []
        if missing:
            self.stdout.write(self.style.WARNING(
                '  missing required (not on DB yet): ' + ', '.join(missing)
            ))
        for name, stage in (result.get('stages') or {}).items():
            self.stdout.write(f"  {name}: {stage.get('seconds')}s")
