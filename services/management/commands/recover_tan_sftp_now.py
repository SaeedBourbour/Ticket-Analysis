"""
Unblock Ticket Analysis pages on OPS without starting another hanging Full sync.

  cd C:\\NewProject\\ServiceManager\\ServiceManager
  C:\\NewProject\\WF\\Scripts\\python.exe manage.py recover_tan_sftp_now

Full SFTP (30–90+ min) only when explicitly requested:
  ... manage.py recover_tan_sftp_now --full-sync
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone


def _safe_db_name(name: str) -> str:
    cleaned = (name or 'WF').strip().strip('[]')
    if not re.fullmatch(r'[A-Za-z0-9_]+', cleaned):
        raise ValueError(f'Unsafe database name: {name!r}')
    return cleaned


def _kill_python_open_transactions(stdout_write) -> int:
    """KILL leftover Python/ODBC sessions that still hold WF transactions.

    Do NOT kill every open WF transaction — catalog users are online.
    """
    if connection.vendor != 'microsoft':
        stdout_write('Skip KILL: not SQL Server')
        return 0

    db = _safe_db_name(str(connection.settings_dict.get('NAME') or 'WF'))
    with connection.cursor() as cur:
        cur.execute('SELECT @@SPID')
        my_spid = int(cur.fetchone()[0])
        cur.execute(
            f"""
            SELECT s.session_id,
                   ISNULL(s.program_name, ''),
                   ISNULL(s.host_name, ''),
                   ISNULL(s.login_name, '')
            FROM sys.dm_exec_sessions AS s
            WHERE s.database_id = DB_ID(N'{db}')
              AND s.open_transaction_count > 0
              AND (
                    s.program_name LIKE N'%python%'
                 OR s.program_name LIKE N'%Python%'
                 OR s.program_name LIKE N'%manage.py%'
              )
            """
        )
        rows = list(cur.fetchall())

    connection.ensure_connection()
    raw = connection.connection
    prev = bool(getattr(raw, 'autocommit', False))
    raw.autocommit = True
    killed = 0
    try:
        cur = raw.cursor()
        for sid, prog, host, login in rows:
            sid = int(sid)
            if sid == my_spid:
                continue
            try:
                cur.execute(f'KILL {sid}')
                killed += 1
                stdout_write(f'KILL {sid} ({prog}@{host} / {login})')
            except Exception as exc:
                stdout_write(f'KILL {sid} failed: {exc}')
        cur.close()
    finally:
        raw.autocommit = prev
    return killed


def restore_last_sync_from_success(stdout_write) -> bool:
    """If last_sync_at is stale, copy the last successful import timestamp."""
    from services.models import TicketAnalysisNewImportRun
    from services.ticket_analysis_new_source import get_or_create_ta_new_config

    cfg = get_or_create_ta_new_config()
    last_ok = (
        TicketAnalysisNewImportRun.objects.filter(status__in=('success', 'skipped'))
        .exclude(finished_at__isnull=True)
        .order_by('-finished_at')
        .first()
    )
    if not last_ok or not last_ok.finished_at:
        stdout_write(
            f'No successful import run found. last_sync_at={cfg.last_sync_at} '
            f'status={cfg.last_sync_status}'
        )
        return False
    stale = (not cfg.last_sync_at) or (last_ok.finished_at > cfg.last_sync_at)
    if not stale and (cfg.last_sync_status or '') == 'success':
        stdout_write(
            f'last_sync_at already current: {cfg.last_sync_at} '
            f'(run {last_ok.batch_id})'
        )
        return False
    cfg.last_sync_at = last_ok.finished_at
    cfg.last_sync_status = 'success'
    if last_ok.full_sync:
        cfg.last_full_sync_at = last_ok.finished_at
    cfg.last_sync_message = (
        f'Restored last_sync_at from successful import {last_ok.batch_id} '
        f'({last_ok.tickets_published} tickets).'
    )[:4000]
    fields = [
        'last_sync_at',
        'last_sync_status',
        'last_sync_message',
        'updated_at',
    ]
    if last_ok.full_sync:
        fields.append('last_full_sync_at')
    if last_ok.batch_id and not (cfg.active_batch_id or '').strip():
        cfg.active_batch_id = last_ok.batch_id
        fields.append('active_batch_id')
    cfg.lease_token = ''
    cfg.lease_expires_at = None
    fields.extend(['lease_token', 'lease_expires_at'])
    cfg.save(update_fields=fields)
    stdout_write(
        f'Restored last_sync_at={cfg.last_sync_at} from batch {last_ok.batch_id}'
    )
    return True


class Command(BaseCommand):
    help = (
        'Unblock TAN 502: kill python txns, clear stuck import/lease, '
        'restore last_sync, refresh All Tickets live. Full sync is opt-in.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--emergency-simple',
            action='store_true',
            help='Accepted for compatibility; shrink only runs with --shrink-log.',
        )
        parser.add_argument('--skip-log-shrink', action='store_true')
        parser.add_argument('--shrink-log', action='store_true')
        parser.add_argument('--skip-sync', action='store_true')
        parser.add_argument(
            '--full-sync',
            action='store_true',
            help='After unblock, run a full SFTP sync (long; can hang again).',
        )
        parser.add_argument('--skip-live-refresh', action='store_true')
        parser.add_argument('--target-mb', type=int, default=2048)

    def _say(self, msg: str) -> None:
        self.stdout.write(f'[recover_tan_sftp_now] {msg}')
        try:
            self.stdout.flush()
        except Exception:
            pass

    def _remove_locks(self) -> None:
        cwd = Path(os.getcwd())
        candidates = [
            cwd / 'SDM_Data' / '.tan_sftp_download.lock',
            cwd / 'media' / 'SDM_Data' / '.tan_sftp_download.lock',
            Path(r'D:\SDM_Data\.tan_sftp_download.lock'),
            Path(r'C:\SDM_Data\.tan_sftp_download.lock'),
        ]
        for path in candidates:
            if path.is_file():
                try:
                    path.unlink()
                    self._say(f'Removed {path}')
                except OSError as exc:
                    self._say(f'Lock remove failed {path}: {exc}')

    def _diagnose(self) -> None:
        from services.models import TicketAnalysisNewImportRun
        from services.ticket_analysis_new_source import get_or_create_ta_new_config

        cfg = get_or_create_ta_new_config()
        running = TicketAnalysisNewImportRun.objects.filter(status='running').count()
        last_ok = (
            TicketAnalysisNewImportRun.objects.filter(status__in=('success', 'skipped'))
            .order_by('-finished_at')
            .first()
        )
        self._say(
            f'config last_sync_at={cfg.last_sync_at} status={cfg.last_sync_status} '
            f'lease={bool((cfg.lease_token or "").strip())} running_imports={running} '
            f'active_batch={cfg.active_batch_id or "-"}'
        )
        if last_ok:
            self._say(
                f'last successful run {last_ok.batch_id} finished={last_ok.finished_at} '
                f'tickets={last_ok.tickets_published} rows={last_ok.rows_imported}'
            )
        try:
            from services.ticket_analysis_new_all_tickets_live import freshness_report

            fresh = freshness_report()
            self._say(
                f"live_ready={fresh.get('live_ready')} live_rows={fresh.get('live_rows')} "
                f"live_max={fresh.get('live_max_create_time')} "
                f"src_max={fresh.get('src_running_max_createtime')}"
            )
        except Exception as exc:
            self._say(f'live freshness skipped: {exc}')

    def handle(self, *args, **options):
        self._say('START (TAN UI first — Full sync is opt-in)')
        self._diagnose()

        self._say('1/6 KILL leftover Python open transactions…')
        n = _kill_python_open_transactions(self._say)
        self._say(f'killed={n}')

        self._say('2/6 clear_tan_stuck_import --force…')
        call_command('clear_tan_stuck_import', force=True, verbosity=1)
        try:
            from services.ticket_analysis_new_import_guard import _set_fail_cooldown

            # Keep the scheduler from immediately spawning another hanging sync
            # while operators reopen Ticket Analysis pages.
            _set_fail_cooldown(seconds=6 * 3600, reason='ops_tan_ui_recover')
            self._say('Auto-sync paused 6h so TAN pages stay free.')
        except Exception as exc:
            self._say(f'Could not set sync cooldown: {exc}')

        self._say('3/6 remove download locks…')
        self._remove_locks()

        self._say('4/6 restore last_sync_at from last successful import…')
        restore_last_sync_from_success(self._say)

        do_shrink = bool(options.get('shrink_log')) and not options.get('skip_log_shrink')
        if do_shrink:
            self._say('5/6 WF log shrink…')
            _kill_python_open_transactions(self._say)
            call_command(
                'wf_log_maintenance',
                execute=True,
                emergency_simple=True,
                target_mb=options['target_mb'],
                verbosity=1,
            )
        else:
            self._say('5/6 skip shrink (use --shrink-log --emergency-simple if WF log is huge)')

        if not options.get('skip_live_refresh'):
            self._say('6/6 refresh All Tickets live from already-imported data…')
            try:
                call_command('refresh_all_tickets_live_now', verbosity=1)
            except Exception as exc:
                self._say(f'All Tickets live refresh failed: {exc}')
                try:
                    call_command('refresh_tan_dashboard_data', fast=True, verbosity=1)
                except Exception as exc2:
                    self._say(f'dashboard --fast also failed: {exc2}')
        else:
            self._say('6/6 skip live refresh')

        if options.get('full_sync'):
            self._say('optional Full SFTP sync (30–90+ min)…')
            call_command('sync_ticket_analysis_new_sftp', full=True, verbosity=1)

        self._diagnose()
        self._say(
            f'DONE at {timezone.now().isoformat(timespec="seconds")} — '
            'open /app/services/ticket-analysis-new/ (Ctrl+F5)'
        )
