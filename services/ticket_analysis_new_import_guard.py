"""Block overlapping SFTP imports and reclaim abandoned running runs."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from services.models import TicketAnalysisNewImportRun
from services.ticket_analysis_new_import import _purge_batch_data

logger = logging.getLogger(__name__)

# Absolute cutoff for any running import (hours). Soft reclaim is much earlier.
DEFAULT_STALE_HOURS = 6
# After reclaim / repeated failure, do NOT auto-spawn again immediately
# (ops crash pattern: reclaim → spawn → hang → reclaim → FD exhaustion).
# 45m is enough to stop reclaim→spawn storms; 6h left ops unable to self-heal
# across the 05:30/11:30/17:30/23:30 cycle slots.
FAIL_COOLDOWN_SECONDS = 45 * 60
FAIL_COOLDOWN_META_KEY = 'sftp_fail_cooldown_until'
RECENT_FAIL_WINDOW_SECONDS = 3 * 60 * 60
RECENT_FAIL_LIMIT = 2


def _clear_config_lease() -> None:
    from services.ticket_analysis_new_source import get_or_create_ta_new_config

    cfg = get_or_create_ta_new_config()
    cfg.lease_token = ''
    cfg.lease_expires_at = None
    cfg.save(update_fields=['lease_token', 'lease_expires_at', 'updated_at'])


_SYNC_META_KEY = '_tan_sync_meta'


def _read_watermark_meta(cfg) -> dict[str, Any]:
    raw = (getattr(cfg, 'watermark_json', None) or {}) if cfg else {}
    meta = raw.get(_SYNC_META_KEY) if isinstance(raw, dict) else None
    return dict(meta) if isinstance(meta, dict) else {}


def _write_watermark_meta(cfg, updates: dict[str, Any]) -> None:
    """Merge keys into watermark_json[_tan_sync_meta] without importing sync module."""
    payload = dict(cfg.watermark_json or {}) if isinstance(cfg.watermark_json, dict) else {}
    meta = dict(payload.get(_SYNC_META_KEY) or {}) if isinstance(payload.get(_SYNC_META_KEY), dict) else {}
    for key, value in updates.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    if meta:
        payload[_SYNC_META_KEY] = meta
    else:
        payload.pop(_SYNC_META_KEY, None)
    cfg.watermark_json = payload


def _set_fail_cooldown(*, seconds: int = FAIL_COOLDOWN_SECONDS, reason: str = '') -> None:
    """Block scheduled auto-sync until now+seconds (manual Full sync still allowed)."""
    from services.ticket_analysis_new_source import get_or_create_ta_new_config
    from services.timezone_utils import app_now, coerce_to_app_local

    cfg = get_or_create_ta_new_config()
    until = coerce_to_app_local(app_now()) + timedelta(seconds=max(60, int(seconds)))
    _write_watermark_meta(
        cfg,
        {
            FAIL_COOLDOWN_META_KEY: until.isoformat(),
            'sftp_fail_cooldown_reason': (reason or 'stuck_import_reclaimed')[:500],
        },
    )
    # Keep a prior successful publish visible — cooldown must not paint the whole
    # dashboard as "failed" when dbo.tan_sftp_* data from the last good run is fine.
    had_success = (cfg.last_sync_status or '') == 'success' and bool(cfg.last_sync_at)
    pause_msg = (
        f'Auto SFTP sync paused until {until.isoformat(timespec="minutes")} '
        f'({reason or "after stuck/failed import"}). '
        'Free disk on D:, run reclaim_disk_tan_sdm.ps1, then Full sync from Management.'
    )
    if had_success:
        cfg.last_sync_message = (
            f'{pause_msg} Last successful sync at {cfg.last_sync_at} is still active.'
        )[:4000]
        cfg.save(update_fields=['watermark_json', 'last_sync_message', 'updated_at'])
    else:
        cfg.last_sync_status = 'failed'
        cfg.last_sync_message = pause_msg[:4000]
        cfg.save(update_fields=['watermark_json', 'last_sync_status', 'last_sync_message', 'updated_at'])
    logger.warning(
        'TA New SFTP auto-sync cooldown until %s (%s)',
        until.isoformat(timespec='minutes'),
        reason or 'stuck',
    )


def clear_fail_cooldown() -> None:
    """Clear auto-sync pause (call after successful manual Full sync / disk reclaim)."""
    from services.ticket_analysis_new_source import get_or_create_ta_new_config

    cfg = get_or_create_ta_new_config()
    _write_watermark_meta(
        cfg,
        {FAIL_COOLDOWN_META_KEY: None, 'sftp_fail_cooldown_reason': None},
    )
    cfg.save(update_fields=['watermark_json', 'updated_at'])


def fail_cooldown_active() -> tuple[bool, str]:
    """Return (blocked, message) when scheduled sync must wait after failures."""
    from services.ticket_analysis_new_source import get_or_create_ta_new_config
    from services.timezone_utils import app_now, coerce_to_app_local

    try:
        cfg = get_or_create_ta_new_config()
    except Exception:
        return False, ''
    meta = _read_watermark_meta(cfg)
    raw = (meta.get(FAIL_COOLDOWN_META_KEY) or '').strip()
    now = coerce_to_app_local(app_now())
    if not raw:
        cutoff = now - timedelta(seconds=RECENT_FAIL_WINDOW_SECONDS)
        recent_fails = TicketAnalysisNewImportRun.objects.filter(
            status='failed',
            finished_at__gte=cutoff,
        ).count()
        if recent_fails >= RECENT_FAIL_LIMIT:
            return True, (
                f'{recent_fails} failed imports in the last '
                f'{RECENT_FAIL_WINDOW_SECONDS // 3600}h — auto-sync paused'
            )
        return False, ''
    try:
        until = coerce_to_app_local(datetime.fromisoformat(raw))
    except ValueError:
        return False, ''
    if until is None:
        return False, ''
    if until > now:
        return True, f'auto-sync cooldown until {until.isoformat(timespec="minutes")}'
    return False, ''


def reclaim_stuck_running_imports(*, stuck_minutes: int = 20) -> int:
    """
    Mark abandoned ``running`` imports as failed so the scheduler can start again.

    Ops pattern that blocked Ticket Analysis New for hours/days:
      files_discovered > 0, rows_read == 0, status=running  → hung after list,
      scheduled sync keeps skipping until long stale reclaim (was 14h).

    Rules — never kill a live worker that is still heartbeating the lease:
      - active lease + config.updated_at within 12m → keep alive (SFTP may sit at
        files_discovered=0 for a long time; do NOT reclaim at 15m)
      - hard ceiling while still heartbeating: 2h with 0 files, 6h with progress
      - 0 rows + lease expired / no heartbeat for 25m → reclaim
      - 0 rows + no lease for 10m → reclaim (orphaned after restart)
      - some rows but unfinished: reclaim after max(stuck_minutes, 180)m
    """
    from services.models import TicketAnalysisNewConfig
    from services.timezone_utils import app_now, coerce_to_app_local, elapsed_since

    now = coerce_to_app_local(app_now())
    stuck_minutes = max(1, stuck_minutes)
    cfg = TicketAnalysisNewConfig.objects.first()
    lease_exp = coerce_to_app_local(cfg.lease_expires_at) if cfg else None
    lease_active = bool(
        cfg
        and (cfg.lease_token or '').strip()
        and lease_exp
        and lease_exp > now
    )
    # Heartbeat: import refreshes lease + last_sync_message frequently.
    heartbeat_age_sec = None
    if cfg and cfg.updated_at:
        delta = elapsed_since(cfg.updated_at, now=now)
        heartbeat_age_sec = delta.total_seconds() if delta is not None else None
    worker_alive = bool(
        lease_active
        and heartbeat_age_sec is not None
        and heartbeat_age_sec < 12 * 60
    )
    if not worker_alive:
        # A large SFTP file can run longer than the heartbeat gap used above.
        # If the download lock still belongs to a live PID, the import is not stuck.
        try:
            from services.ticket_analysis_new_sftp import import_worker_alive

            worker_alive = import_worker_alive()
        except Exception:
            logger.debug('SFTP download-lock liveness check failed', exc_info=True)

    reclaimed = 0
    for run in TicketAnalysisNewImportRun.objects.filter(status='running'):
        started = coerce_to_app_local(run.started_at) or now
        age_sec = (now - started).total_seconds()
        rows = int(run.rows_read or 0)
        files = int(run.files_discovered or 0)
        zero_rows = rows <= 0

        reason = ''
        # Heartbeating worker first — large SFTP downloads often stay at
        # files_discovered=0 for well over 15 minutes; killing them left the UI
        # stuck on "failed" while CSV tables from the previous success still looked fine.
        if worker_alive:
            hard_limit_sec = (2 * 3600) if (zero_rows and files <= 0) else (6 * 3600)
            if age_sec < hard_limit_sec:
                continue
            reason = (
                f'Import exceeded hard limit ({int(hard_limit_sec // 60)}+ min) '
                f'while still heartbeating (files={files}, rows={rows}). '
                'Cleared so a new sync can start.'
            )
        elif zero_rows and files <= 0 and age_sec >= 12 * 60:
            reason = (
                f'Import stuck before discovering any SFTP files for 12+ minutes '
                f'(files_discovered=0, lease_active={lease_active}, '
                f'heartbeat_age_s={int(heartbeat_age_sec or -1)}). '
                'Cleared so a new sync can start. '
                'Check SFTP password/connectivity, remove SDM_Data/.tan_sftp_download.lock '
                'if stale, run BACKUP LOG + shrink if WF log is huge, then Full sync.'
            )
        elif zero_rows and age_sec >= 25 * 60:
            reason = (
                f'Import stuck with 0 rows for 25+ minutes '
                f'(files_discovered={files}, lease_active={lease_active}, '
                f'heartbeat_age_s={int(heartbeat_age_sec or -1)}). '
                'Cleared so a new sync can start. '
                'If WF transaction log is full, run BACKUP LOG + shrink first.'
            )
        elif zero_rows and age_sec >= 10 * 60 and not lease_active:
            reason = (
                'Import made no progress for 10+ minutes (no active worker lease — '
                'app may have restarted). Run Full sync again.'
            )
        elif (not zero_rows) and age_sec >= max(stuck_minutes, 180) * 60:
            reason = (
                f'Import exceeded {max(stuck_minutes, 180)} minutes without finishing '
                f'(rows={rows}, files={files}). Clear history / Full sync.'
            )
        else:
            continue

        run.status = 'failed'
        run.finished_at = now
        run.error_summary = reason[:4000]
        run.save(update_fields=['status', 'finished_at', 'error_summary'])
        reclaimed += 1
        logger.warning('Reclaimed stuck TAN SFTP import batch_id=%s', run.batch_id)

    if reclaimed:
        _clear_config_lease()
        # Critical: do NOT let the 60s scheduler immediately spawn another sync —
        # that loop filled D: and crashed Waitress (too many file descriptors).
        _set_fail_cooldown(
            seconds=FAIL_COOLDOWN_SECONDS,
            reason=f'reclaimed_{reclaimed}_stuck_import(s)',
        )
    return reclaimed


def force_fail_running_imports(*, reason: str) -> int:
    now = timezone.now()
    qs = TicketAnalysisNewImportRun.objects.filter(status='running')
    count = qs.count()
    if not count:
        # Still clear a stale lease even if no running row (ops often left lease orphaned).
        from services.models import TicketAnalysisNewConfig

        cfg = TicketAnalysisNewConfig.objects.first()
        if cfg and (
            (cfg.lease_token or '').strip()
            or (cfg.last_sync_status or '') == 'running'
        ):
            _clear_config_lease()
            if (cfg.last_sync_status or '') == 'running':
                cfg.last_sync_status = 'failed'
                cfg.last_sync_message = (reason or 'Lease cleared; no running import row.')[:4000]
                cfg.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
            return 0
        return 0

    qs.update(
        status='failed',
        finished_at=now,
        error_summary=(reason or 'Cancelled by administrator.')[:4000],
    )
    _clear_config_lease()
    from services.models import TicketAnalysisNewConfig

    cfg = TicketAnalysisNewConfig.objects.first()
    if cfg and (cfg.last_sync_status or '') == 'running':
        cfg.last_sync_status = 'failed'
        cfg.last_sync_message = (reason or 'Cancelled by administrator.')[:4000]
        cfg.save(update_fields=['last_sync_status', 'last_sync_message', 'updated_at'])
    return count


def reclaim_stale_running_imports(*, stale_hours: int = DEFAULT_STALE_HOURS) -> int:
    """Mark long-running imports failed and purge their partial batch data."""
    cutoff = timezone.now() - timedelta(hours=max(1, stale_hours))
    reclaimed = 0
    for run in TicketAnalysisNewImportRun.objects.filter(status='running', started_at__lt=cutoff):
        if run.batch_id:
            try:
                _purge_batch_data(run.batch_id)
            except Exception:
                logger.exception('Purge failed for batch_id=%s', run.batch_id)
        run.status = 'failed'
        run.finished_at = timezone.now()
        run.error_summary = (
            f'Import abandoned after {stale_hours}h in running state (automatic reclaim).'
        )[:4000]
        run.save(update_fields=['status', 'finished_at', 'error_summary'])
        reclaimed += 1
        logger.warning('Reclaimed stale TAN SFTP import run batch_id=%s', run.batch_id)
    if reclaimed:
        _clear_config_lease()
        _set_fail_cooldown(
            seconds=FAIL_COOLDOWN_SECONDS,
            reason=f'reclaimed_{reclaimed}_stale_import(s)',
        )
    return reclaimed


def restore_last_sync_from_success() -> bool:
    """Keep last_sync_at aligned with the last successful import so the scheduler
    does not treat a days-old watermark as 'due' and spawn hanging syncs."""
    from services.ticket_analysis_new_source import get_or_create_ta_new_config

    try:
        cfg = get_or_create_ta_new_config()
    except Exception:
        return False
    last_ok = (
        TicketAnalysisNewImportRun.objects.filter(status__in=('success', 'skipped'))
        .exclude(finished_at__isnull=True)
        .order_by('-finished_at')
        .first()
    )
    if not last_ok or not last_ok.finished_at:
        return False
    if cfg.last_sync_at and last_ok.finished_at <= cfg.last_sync_at:
        return False
    cfg.last_sync_at = last_ok.finished_at
    cfg.last_sync_status = 'success'
    cfg.last_sync_message = (
        f'Restored last_sync_at from successful import {last_ok.batch_id}.'
    )[:4000]
    fields = ['last_sync_at', 'last_sync_status', 'last_sync_message', 'updated_at']
    if last_ok.full_sync:
        cfg.last_full_sync_at = last_ok.finished_at
        fields.append('last_full_sync_at')
    cfg.save(update_fields=fields)
    logger.info(
        'TA New last_sync_at restored to %s from batch %s',
        cfg.last_sync_at,
        last_ok.batch_id,
    )
    return True


def scheduled_sync_blocked_by_running_import(*, stale_hours: int = DEFAULT_STALE_HOURS) -> bool:
    """
    True when the scheduler must NOT start another sync.

    Soft-reclaims zero-row hangs, then blocks on: still-running import OR fail cooldown.
    """
    try:
        restore_last_sync_from_success()
    except Exception:
        logger.exception('TA New last_sync_at restore failed')
    reclaimed = reclaim_stuck_running_imports(stuck_minutes=20)
    stale = reclaim_stale_running_imports(stale_hours=stale_hours)
    if reclaimed or stale:
        # Cooldown already set by reclaim_stuck; keep this tick blocked.
        logger.info('TA New SFTP scheduled sync blocked: reclaimed stuck import')
        return True
    blocked, why = fail_cooldown_active()
    if blocked:
        logger.info('TA New SFTP scheduled sync blocked: %s', why)
        return True
    if TicketAnalysisNewImportRun.objects.filter(status='running').exists():
        logger.info('TA New SFTP scheduled sync blocked: another import is running')
        return True
    return False
