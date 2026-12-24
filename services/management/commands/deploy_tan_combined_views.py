from django.core.management.base import BaseCommand

from services.ticket_analysis_new_combined_sql import (
    TanCombinedViewsNotReadyError,
    deploy_combined_views,
    deploy_prerequisites_report,
    discover_existing_tan_sftp_tables,
    ensure_sql_view_records,
)


class Command(BaseCommand):
    help = (
        'Deploy fast current-batch workflow, All Tickets, QA, and optional '
        'VW_TAN_*_TICKET_ANALYSIS views on SQL Server (WF).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-id',
            default='',
            help='After deploy, materialize page tables for this SFTP batch (default: active).',
        )
        parser.add_argument(
            '--seed-only',
            action='store_true',
            help='Update TicketAnalysisNewSqlView records without CREATE VIEW on SQL Server.',
        )
        parser.add_argument(
            '--skip-type-views',
            action='store_true',
            help='Deploy only VW_TAN_TICKET_WORKFLOW_ALL and VW_TAN_ALL_TICKETS_QUEUE.',
        )
        parser.add_argument(
            '--no-materialize',
            action='store_true',
            help='Deprecated compatibility flag; deploy is views-only by default.',
        )
        parser.add_argument(
            '--materialize',
            action='store_true',
            help='Also rebuild TAN_MAT_* after deploy (slow; normally run separately).',
        )

    def handle(self, *args, **options):
        existing = discover_existing_tan_sftp_tables()
        report = deploy_prerequisites_report(existing=existing)
        self.stdout.write(
            f"tan_sftp tables on WF: {report['existing_count']} "
            f"(datasource present: {len(report['present_datasource'])})"
        )
        if report['present_datasource']:
            for name in report['present_datasource']:
                self.stdout.write(f"  + {name}")
        if report['missing_datasource']:
            self.stdout.write('Skipped (not imported yet):')
            for name in report['missing_datasource']:
                self.stdout.write(f"  - {name}")
        if report.get('process_fallback'):
            self.stdout.write(
                self.style.WARNING(
                    'No TBL_WF*_DATASOURCE on WF — SQL views will list tickets from '
                    f"dbo.{report.get('process_table') or 'NF_SYS_PROCESS'} only."
                )
            )

        ensure_sql_view_records(existing_tables=existing or None)
        if options.get('seed_only'):
            self.stdout.write(self.style.SUCCESS('SQL view definitions saved (not deployed).'))
            return
        do_materialize = bool(options.get('materialize')) and not bool(
            options.get('no_materialize')
        )
        batch_id = (options.get('batch_id') or '').strip()
        try:
            from services.ticket_analysis_new_source import get_or_create_ta_new_config

            if do_materialize and not batch_id:
                batch_id = (get_or_create_ta_new_config().active_batch_id or '').strip()
            if do_materialize:
                self.stdout.write(
                    'Deploying SQL views on WF (then materialization — may take 10–45+ min)…'
                )
            else:
                batch_id = ''
                self.stdout.write('Deploying SQL views only (TAN_MAT rebuild is separate)…')
            self.stdout.flush()
            deployed = deploy_combined_views(
                publish=True,
                materialize_batch_id=batch_id or None,
                skip_type_views=bool(options.get('skip_type_views')),
            )
        except TanCombinedViewsNotReadyError as exc:
            self.stderr.write(self.style.ERROR(str(exc)))
            raise SystemExit(1) from exc
        for name, obj in deployed.items():
            if name.startswith('_'):
                if name == '_type_views_error':
                    self.stderr.write(self.style.WARNING(f'Type views: {obj}'))
                else:
                    self.stdout.write(f'{name}: {obj}')
                continue
            self.stdout.write(f'{name} -> dbo.{obj}')
        if deployed.get('_type_views_error'):
            self.stderr.write(
                self.style.WARNING(
                    'Core queue views may still be OK. Re-run after copying latest '
                    'ticket_analysis_new_combined_sql.py and ticket_analysis_new_type_views.py, '
                    'or use --skip-type-views for All Tickets only.'
                )
            )
        else:
            self.stdout.write(self.style.SUCCESS('Combined Ticket Analysis views deployed.'))
