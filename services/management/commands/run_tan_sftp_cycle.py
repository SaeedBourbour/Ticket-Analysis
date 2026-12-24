"""One SFTP → SDM_Data → live views cycle (ops / Windows Task Scheduler).

  python manage.py run_tan_sftp_cycle --skip-checks
  python manage.py run_tan_sftp_cycle --full --skip-checks

Designed for 05:30 / 11:30 / 17:30 / 23:30 slots (every 6 hours).
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone


class Command(BaseCommand):
    help = 'SFTP pickup + All Tickets / Reject live refresh (6-hour cycle).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--full',
            action='store_true',
            help='Force full SFTP re-download (ignore checksum skip).',
        )
        parser.add_argument(
            '--skip-sync',
            action='store_true',
            help='Only refresh live tables from current SQL (no SFTP).',
        )
        parser.add_argument(
            '--with-descriptions',
            action='store_true',
            help='Also refresh ticket descriptions (slower).',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        started = time.monotonic()

        def step(msg: str) -> None:
            self.stdout.write(f'[{int(time.monotonic() - started):>5}s] {msg}')
            self.stdout.flush()

        # Ensure scheduler config matches ops expectation (6h from 05:30).
        cfg = None
        try:
            from services.ticket_analysis_new_source import get_or_create_ta_new_config

            cfg = get_or_create_ta_new_config()
            dirty = []
            if not cfg.sync_enabled:
                cfg.sync_enabled = True
                dirty.append('sync_enabled')
            if int(cfg.sync_interval_minutes or 0) != 360:
                cfg.sync_interval_minutes = 360
                dirty.append('sync_interval_minutes')
            if int(cfg.all_tickets_refresh_minutes or 0) > 360:
                cfg.all_tickets_refresh_minutes = 360
                dirty.append('all_tickets_refresh_minutes')
            if dirty:
                cfg.save(update_fields=[*dirty, 'updated_at'])
                step(f'Config normalized: {", ".join(dirty)}')
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'Config normalize skipped: {exc}'))

        # Soft-reclaim abandoned runs only. Never force-fail a live heartbeating
        # sync — that painted every 11:30/17:30 cycle as "failed" while the
        # previous successful CSV batch was still what the dashboard showed.
        live_import = False
        try:
            from django.core.management import call_command
            from services.models import TicketAnalysisNewImportRun
            from services.ticket_analysis_new_import_guard import force_fail_running_imports
            from services.ticket_analysis_new_sftp import import_worker_alive
            from services.ticket_analysis_new_source import get_or_create_ta_new_config
            from services.timezone_utils import app_now, coerce_to_app_local, elapsed_since

            step('Reclaim stuck import (soft) …')
            call_command('clear_tan_stuck_import', verbosity=0)
            cfg_chk = get_or_create_ta_new_config()
            now = coerce_to_app_local(app_now())
            lease_exp = coerce_to_app_local(cfg_chk.lease_expires_at)
            lease_active = bool(
                (cfg_chk.lease_token or '').strip()
                and lease_exp
                and lease_exp > now
            )
            hb_age = None
            if cfg_chk.updated_at:
                delta = elapsed_since(cfg_chk.updated_at, now=now)
                hb_age = delta.total_seconds() if delta is not None else None
            worker_alive = bool(
                (lease_active and hb_age is not None and hb_age < 12 * 60)
                or import_worker_alive()
            )
            still_running = TicketAnalysisNewImportRun.objects.filter(status='running').exists()
            live_import = bool(still_running and worker_alive)
            if still_running and not worker_alive:
                step('Force-clear stale running import (no live worker) …')
                force_fail_running_imports(
                    reason='Cleared by run_tan_sftp_cycle (stale, no live worker).',
                )
                live_import = False
            elif live_import:
                step('Live import still running — leaving it alone')
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'clear stuck: {exc}'))
            live_import = False

        try:
            from services.ticket_analysis_new_sftp import cleanup_sdm_cache_dir, local_sdm_cache_dir

            stats = cleanup_sdm_cache_dir(local_sdm_cache_dir())
            step(f'SDM leftovers cleaned: {stats}')
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'SDM cleanup: {exc}'))

        if live_import:
            step('SkipSync — another import is already running with a live heartbeat')
        elif not options.get('skip_sync'):
            skip_sync = False
            try:
                from services.ticket_analysis_new_import_guard import fail_cooldown_active
                from services.ticket_analysis_new_sftp import import_worker_alive, sftp_password_configured
                from services.ticket_analysis_new_source import get_or_create_ta_new_config

                cfg_pre = get_or_create_ta_new_config()
                if not sftp_password_configured(cfg_pre):
                    self.stderr.write(self.style.ERROR(
                        'SFTP password missing (save in Management or set TAN_SFTP_PASSWORD)'
                    ))
                    raise SystemExit(1)
                blocked, why = fail_cooldown_active()
                if blocked and not options.get('full'):
                    self.stderr.write(self.style.ERROR(f'SFTP cycle blocked: {why}'))
                    raise SystemExit(1)
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f'preflight: {exc}'))

            if not skip_sync:
                step('SFTP sync starting …')
                from django.core.management import call_command
                from services.models import TicketAnalysisNewImportRun
                from services.ticket_analysis_new_source import get_or_create_ta_new_config

                call_command(
                    'sync_ticket_analysis_new_sftp',
                    full=bool(options.get('full')),
                    verbosity=1,
                )
                cfg_after = get_or_create_ta_new_config()
                latest = TicketAnalysisNewImportRun.objects.order_by('-started_at').first()
                status = (getattr(latest, 'status', '') or '')
                if status not in {'success', 'skipped'} or (cfg_after.last_sync_status or '') not in {
                    'success', 'warning',
                }:
                    detail = (
                        (getattr(latest, 'error_summary', '') or '')
                        or (cfg_after.last_sync_message or '')
                        or status
                        or 'unknown'
                    )
                    self.stderr.write(self.style.ERROR(f'SFTP sync did not finish: {detail}'))
                    raise SystemExit(1)
                step('SFTP sync finished')
                step('Verify PROCESS_RECORD against downloaded CSV …')
                from services.ticket_analysis_new_cycle_verify import verify_process_record_loaded

                verify = verify_process_record_loaded()
                step(
                    'PROCESS_RECORD csv_ids={csv_ids} table_rows={table_rows} '
                    'ticket_VMR_20261027_00002={ticket_rows}'.format(**verify)
                )
                if not verify.get('ok'):
                    self.stderr.write(self.style.ERROR(verify.get('error') or 'PROCESS_RECORD mismatch'))
                    raise SystemExit(1)
        else:
            step('SkipSync — refreshing from current SQL only')

        # Live surfaces (fast paths)
        step('All Tickets live refresh …')
        try:
            from services.ticket_analysis_new_import import _refresh_all_tickets_live_quiet

            _refresh_all_tickets_live_quiet(
                include_descriptions=bool(options.get('with_descriptions')),
            )
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f'All Tickets refresh failed: {exc}'))
            raise SystemExit(1) from exc

        step('Reject live refresh (fast) …')
        try:
            from services.ticket_analysis_new_reject_tickets import refresh_reject_tickets_live

            n = refresh_reject_tickets_live(
                redeploy_definition=False,
                ensure_indexes=False,
                use_fast=True,
            )
            self.stdout.write(self.style.SUCCESS(f'  tan_reject_tickets_live = {n}'))
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'Reject refresh: {exc}'))

        if cfg is not None:
            try:
                from services.models import TicketAnalysisNewConfig

                TicketAnalysisNewConfig.objects.filter(pk=cfg.pk).update(
                    last_all_tickets_refresh_at=timezone.now(),
                )
            except Exception:
                pass

        step('Freshness report …')
        try:
            from django.core.management import call_command

            call_command('refresh_tan_dashboard_data', report_only=True, verbosity=1)
        except Exception as exc:
            self.stderr.write(self.style.WARNING(f'report: {exc}'))

        self.stdout.write(self.style.SUCCESS(
            f'DONE in {int(time.monotonic() - started)}s'
        ))
