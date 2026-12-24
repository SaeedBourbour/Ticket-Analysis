"""Deploy dbo.VW_RejectTickets (+ optional live materialize).

  # Fast (seconds) — thin views only; use existing live data
  python manage.py deploy_vw_reject_tickets --skip-checks

  # Refill live table with FAST 3-month SQL (usually under a few minutes)
  python manage.py deploy_vw_reject_tickets --refresh --skip-checks

  # Legacy heavy path (can take 20+ minutes — avoid on ops)
  python manage.py deploy_vw_reject_tickets --refresh --legacy --skip-checks
"""
from __future__ import annotations

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Deploy dbo.VW_RejectTickets (fast thin views; optional live refresh).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--count',
            action='store_true',
            help='Print row count after deploy (from live table — cheap).',
        )
        parser.add_argument(
            '--skip-base',
            action='store_true',
            help='Do not redeploy heavy base definition views (default).',
        )
        parser.add_argument(
            '--refresh',
            action='store_true',
            help='Materialize tan_reject_tickets_live (fast SQL by default).',
        )
        parser.add_argument(
            '--materialize',
            action='store_true',
            help='Alias for --refresh.',
        )
        parser.add_argument(
            '--legacy',
            action='store_true',
            help='Use old heavy VIEW scan for materialize (slow — 20+ min).',
        )
        parser.add_argument(
            '--with-base',
            action='store_true',
            help='Also redeploy heavy VW_TAN_REJECT_BY_TARGET_TEAMS definition.',
        )

    def handle(self, *args, **options):
        from services.ticket_analysis_new_reject_tickets import (
            count_reject_tickets,
            deploy_vw_reject_tickets,
        )

        do_materialize = bool(options.get('refresh') or options.get('materialize'))
        ensure_base = bool(options.get('with_base')) and not bool(options.get('skip_base'))
        # Historical --skip-base meant "alias only"; keep compatible when --with-base absent.
        if options.get('skip_base'):
            ensure_base = False

        mode = 'refresh-fast' if do_materialize and not options.get('legacy') else (
            'refresh-legacy' if do_materialize else 'thin-views-only'
        )
        self.stdout.write(f'Deploying VW_RejectTickets ({mode}) …')
        self.stdout.flush()
        name = deploy_vw_reject_tickets(
            ensure_base=ensure_base,
            materialize=do_materialize,
            fast=not bool(options.get('legacy')),
        )
        self.stdout.write(self.style.SUCCESS(f'Deployed dbo.{name}'))
        if options.get('count'):
            n = count_reject_tickets()
            self.stdout.write(self.style.SUCCESS(f'Row count (live / last 3 months) = {n}'))
