from django.core.management.base import BaseCommand

from services.dashboard_propagation import run_propagation_test


class Command(BaseCommand):
    help = (
        'Create a test Ticket Analysis record (all layers) and verify it appears '
        'in TA Dashboard, CTIO, ISM, and Excel exports.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--keep',
            action='store_true',
            help='Keep the test record after the run (default: delete).',
        )

    def handle(self, *args, **options):
        all_ok, checks, record = run_propagation_test(cleanup=not options['keep'])
        for check in checks:
            status = self.style.SUCCESS('PASS') if check['ok'] else self.style.ERROR('FAIL')
            detail = f" — {check['detail']}" if check.get('detail') else ''
            self.stdout.write(f'[{status}] {check["name"]}{detail}')

        if all_ok:
            self.stdout.write(self.style.SUCCESS('\nAll dashboard propagation checks passed.'))
        else:
            self.stdout.write(self.style.ERROR('\nSome checks failed — see details above.'))
            raise SystemExit(1)

        if options['keep'] and record:
            self.stdout.write(f'Test record kept: {record.ticket_id} (pk={record.pk})')
