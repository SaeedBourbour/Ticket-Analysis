"""Explain why All Tickets shows stale or empty data (ops)."""

import json



from django.core.management.base import BaseCommand



from services.ticket_analysis_new_all_tickets_diagnose import diagnose_all_tickets





class Command(BaseCommand):

    help = 'Diagnose All Tickets data source (WF tables, views, import batch, snapshot fallback).'



    def add_arguments(self, parser):

        parser.add_argument(

            '--json',

            action='store_true',

            help='Print full report as JSON.',

        )

        parser.add_argument(

            '--no-simulate',

            action='store_true',

            help='Skip simulating the same read path as the UI.',

        )

        parser.add_argument(

            '--quick',

            action='store_true',

            help='Same as --no-simulate (faster; uses SQL COUNT on queue view only).',

        )



    def handle(self, *args, **options):

        simulate = not (options.get('no_simulate') or options.get('quick'))

        report = diagnose_all_tickets(simulate_read=simulate)

        if options.get('json'):

            self.stdout.write(json.dumps(report, indent=2, default=str))

            return



        summary = report.get('summary') or {}

        self.stdout.write(self.style.HTTP_INFO('=== All Tickets — VERDICT ==='))

        self.stdout.write(summary.get('headline') or '(no summary)')

        self.stdout.write('')

        self.stdout.write(f"Status code: {summary.get('status')}")

        self.stdout.write(f"UI would list: {summary.get('ui_row_count', 0)} row(s)")

        self.stdout.write(f"UI data source: {summary.get('ui_data_source')}")

        self.stdout.write(

            f"WF queue view: exists={summary.get('queue_view_exists')} "

            f"rows={summary.get('queue_view_row_count')!r}"

        )

        if summary.get('queue_view_row_count_error'):

            self.stdout.write(

                self.style.ERROR(f"Queue view query error: {summary['queue_view_row_count_error']}")

            )

        self.stdout.write(

            f"WF workflow view exists: {summary.get('workflow_view_exists')}"

        )

        self.stdout.write(

            f"Import queue_eligible (Django): {summary.get('import_queue_eligible')}"

        )



        steps = summary.get('next_steps') or []

        if steps:

            self.stdout.write('')

            self.stdout.write(self.style.HTTP_INFO('=== Do this next (in order) ==='))

            for idx, step in enumerate(steps, start=1):

                self.stdout.write(f'  {idx}. {step}')



        cfg = report['config']

        self.stdout.write('')

        self.stdout.write(self.style.HTTP_INFO('=== Details ==='))

        self.stdout.write(f"active_batch_id: {cfg.get('active_batch_id') or '(none)'}")

        self.stdout.write(f"last_sync_status: {cfg.get('last_sync_status')}")

        self.stdout.write(f"last_sync_at: {cfg.get('last_sync_at')}")

        self.stdout.write(f"last_full_sync_at: {cfg.get('last_full_sync_at')}")

        if cfg.get('last_sync_message'):

            self.stdout.write(f"last_sync_message: {cfg['last_sync_message']}")



        wf = report['wf_storage']

        self.stdout.write(

            f"VW_TAN_ALL_TICKETS_QUEUE exists: {wf.get('queue_view_exists')} "

            f"(COUNT={wf.get('queue_view_row_count', 'n/a')})"

        )

        self.stdout.write(f"VW_TAN_TICKET_WORKFLOW_ALL exists: {wf.get('workflow_view_exists')}")

        self.stdout.write('Core WF tables:')

        for csv_name, detail in (wf.get('core_tables') or {}).items():

            self.stdout.write(

                f"  {csv_name}: table={detail.get('table') or 'MISSING'} "

                f"rows={detail.get('row_count', 0)}"

            )



        mat = wf.get('materialized') or {}

        self.stdout.write(

            f"TAN_MAT_ALL_TICKETS: rows={mat.get('row_count', 0)} "

            f"latest_materialized_at={mat.get('latest_materialized_at')}"

        )



        db = report.get('django_batch') or {}

        self.stdout.write(

            f"Django batch: tickets={db.get('imported_tickets', 0)} "

            f"queue_eligible={db.get('queue_eligible_tickets', 0)} "

            f"workflow_events={db.get('workflow_events', 0)}"

        )

        self.stdout.write(

            f"SDM snapshot queue_eligible: {db.get('snapshot_queue_eligible', 0)} "

            f"(latest last_modified={db.get('snapshot_latest_last_modified')})"

        )



        sim = report.get('read_path_simulation') or {}

        if sim:

            self.stdout.write('')

            self.stdout.write('Read path simulation (same order as UI):')

            for key in (

                'queue_sql_view',

                'import_queue_eligible',

                'import_all_tickets',

                'materialized',

                'materialized_trust',

                'chosen_payload',

            ):

                if key in sim:

                    self.stdout.write(f"  {key}: {sim[key]}")

            if sim.get('chosen_sample_ticket'):

                self.stdout.write(

                    f"  sample row: {sim.get('chosen_sample_ticket')} "

                    f"created={sim.get('chosen_sample_created')}"

                )

        elif not simulate:

            self.stdout.write('')

            self.stdout.write('(Skipped UI simulation — use without --quick for full path.)')



        recs = report.get('recommendations') or []

        if recs:

            self.stdout.write('')

            self.stdout.write('More notes:')

            for line in recs:

                self.stdout.write(self.style.WARNING(f'  • {line}'))


