"""Deploy lean VW_TAN_PBI_WORKFLOW_STEPS_2026 (image fields, create year 2026).

Usage:
  python manage.py deploy_tan_pbi_workflow_steps_2026 --skip-checks
  python manage.py deploy_tan_pbi_workflow_steps_2026 --force-dims --skip-checks
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from services.ticket_analysis_new_pbi_workflow_2026 import deploy_pbi_workflow_steps_2026


class Command(BaseCommand):
    help = 'Materialize VW_TAN_PBI_WORKFLOW_STEPS_2026 (2026 tickets only, no Jalali).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force-dims',
            action='store_true',
            help='Rebuild UM/operator/formconf dims even if they already exist.',
        )

    def handle(self, *args, **options):
        self.stdout.write('Deploying lean PBI workflow steps 2026…')
        result = deploy_pbi_workflow_steps_2026(force_dims=bool(options.get('force_dims')))
        if not result.get('ok'):
            self.stderr.write(self.style.ERROR(result.get('error') or 'failed'))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(
            f"OK in {result.get('seconds')}s — "
            f"rows={result.get('rows')} tickets={result.get('tickets')} "
            f"view={result.get('view')}"
        ))
        for name, stage in (result.get('stages') or {}).items():
            reused = ' (reused)' if stage.get('reused') else ''
            self.stdout.write(f"  {name}: {stage.get('seconds')}s{reused}")
