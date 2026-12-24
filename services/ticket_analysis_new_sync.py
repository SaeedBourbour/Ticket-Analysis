"""SDM snapshot sync — full load once, then incremental new/changed rows only."""
from __future__ import annotations

import logging
import threading
from typing import Any

from django.db import connection, transaction
from django.utils import timezone

from .models import TicketAnalysisNewConfig, TicketAnalysisNewSdmSnapshot
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_pickup import active_pickup_ticket_ids
from .ticket_analysis_new_sdm import (
    SDM_TICKET_TYPES,
    fetch_modified_running_tickets,
    fetch_pickup_queue_tickets,
    fetch_table_max_last_modified,
    fetch_tickets_by_ids,
    _running_basic_refs,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config, get_ta_new_source_info

logger = logging.getLogger(__name__)

SYNC_MIN_INTERVAL_SECONDS = 120
# Same action as #tanRefreshSdmBtn — full SDM pickup sync, every 3 hours.
AUTO_SYNC_INTERVAL_SECONDS = 3 * 60 * 60
SYNC_LOCK_KEY = 'ta_new:sdm_sync_lock'
SYNC_STATUS_CACHE_KEY = 'ta_new:sync_status'
SYNC_SCHEDULER_STARTED = False
SYNC_SCHEDULER_LOCK = threading.Lock()
_SCHEDULER_TICK_FALLBACK_LOCK = threading.Lock()
SYNC_META_KEY = '_tan_sync_meta'
SNAPSHOT_UPSERT_FIELDS = (
    'process_id',
    'title',
    'assignee',
    'manager',
    'creator',
    'project_name',
    'ticket_type',
    'status_bucket',
    'source_table',
    'last_modified',
    'queue_eligible',
    'sdm_fetched_at',
)


def _read_sync_meta(cfg: TicketAnalysisNewConfig) -> dict[str, Any]:
    raw = cfg.watermark_json or {}
    meta = raw.get(SYNC_META_KEY)
    return dict(meta) if isinstance(meta, dict) else {}


def _write_watermarks(cfg: TicketAnalysisNewConfig, watermarks: dict[str, str]) -> None:
    payload = {str(k): str(v) for k, v in watermarks.items() if v}
    meta = _read_sync_meta(cfg)
    if meta:
        payload[SYNC_META_KEY] = meta
    cfg.watermark_json = payload


def _set_sync_meta(cfg: TicketAnalysisNewConfig, **updates: Any) -> None:
    meta = _read_sync_meta(cfg)
    for key, value in updates.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    watermarks = _config_watermarks(cfg)
    payload = dict(watermarks)
    if meta:
        payload[SYNC_META_KEY] = meta
    cfg.watermark_json = payload


def _config_watermarks(cfg: TicketAnalysisNewConfig) -> dict[str, str]:
    raw = cfg.watermark_json or {}
    return {
        str(k): str(v)
        for k, v in raw.items()
        if v and str(k) != SYNC_META_KEY
    }


def _seed_missing_watermarks(cfg: TicketAnalysisNewConfig, db_alias: str) -> None:
    """Ensure every Running BasicInfo table has a watermark after full sync."""
    watermarks = _config_watermarks(cfg)
    for ref in _running_basic_refs(db_alias, list(SDM_TICKET_TYPES)):
        if ref.table_name in watermarks:
            continue
        wm = fetch_table_max_last_modified(db_alias, ref.table_name)
        if wm:
            watermarks[ref.table_name] = wm
    _write_watermarks(cfg, watermarks)


def _update_watermarks_from_rows(cfg: TicketAnalysisNewConfig, rows: list[dict[str, Any]]) -> None:
    watermarks = _config_watermarks(cfg)
    for row in rows:
        table = (row.get('source_table') or '').strip()
        last_mod = (row.get('last_modified') or '').strip()
        if not table or not last_mod:
            continue
        prev = watermarks.get(table) or ''
        if not prev or last_mod > prev:
            watermarks[table] = last_mod
    _write_watermarks(cfg, watermarks)


def _row_to_snapshot_defaults(row: dict[str, Any], *, queue_eligible: bool) -> dict[str, Any]:
    tid = normalize_ticket_id(row.get('ticket_id') or '')
    return {
        'ticket_id': tid,
        'process_id': (row.get('process_id') or '')[:256],
        'title': (row.get('title') or '')[:500],
        'assignee': (row.get('assignee') or '')[:500],
        'manager': (row.get('manager') or '').replace('—', '')[:256],
        'creator': (row.get('creator') or '').replace('—', '')[:256],
        'project_name': (row.get('project_name') or '').replace('—', '')[:256],
        'ticket_type': (row.get('ticket_type') or '')[:32],
        'status_bucket': (row.get('status_bucket') or 'Running')[:32],
        'source_table': (row.get('source_table') or '')[:128],
        'last_modified': (row.get('last_modified') or '')[:64],
        'queue_eligible': queue_eligible,
        'sdm_fetched_at': timezone.now(),
    }


@transaction.atomic
def upsert_snapshot_rows(rows: list[dict[str, Any]], *, queue_eligible: bool) -> int:
    prepared: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        defaults = _row_to_snapshot_defaults(row, queue_eligible=queue_eligible)
        tid = defaults.get('ticket_id')
        if tid:
            prepared.append((tid, defaults))
    if not prepared:
        return 0

    ticket_ids = [tid for tid, _ in prepared]
    existing_map = {
        snap.ticket_id: snap
        for snap in TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id__in=ticket_ids)
    }
    to_create: list[TicketAnalysisNewSdmSnapshot] = []
    to_update: list[TicketAnalysisNewSdmSnapshot] = []

    preserve_if_blank = ('manager', 'creator', 'project_name', 'assignee', 'title')
    for tid, defaults in prepared:
        existing = existing_map.get(tid)
        if existing:
            for field in preserve_if_blank:
                new_val = (defaults.get(field) or '').strip()
                old_val = (getattr(existing, field, '') or '').strip()
                if not new_val and old_val:
                    defaults[field] = getattr(existing, field)
            for field, value in defaults.items():
                setattr(existing, field, value)
            to_update.append(existing)
        else:
            to_create.append(TicketAnalysisNewSdmSnapshot(**defaults))

    if to_create:
        TicketAnalysisNewSdmSnapshot.objects.bulk_create(to_create, batch_size=200)
    if to_update:
        TicketAnalysisNewSdmSnapshot.objects.bulk_update(
            to_update,
            SNAPSHOT_UPSERT_FIELDS,
            batch_size=200,
        )
    return len(prepared)


def _backfill_empty_people_fields_from_import(
    *,
    limit: int = 120,
    force_all: bool = False,
) -> int:
    """Fill empty snapshot people/project fields from the active SFTP import batch."""
    from django.db.models import Q

    from .models import TicketAnalysisNewImportedTicket
    from .ticket_analysis_new_form_options import display_project_name

    cfg = get_or_create_ta_new_config()
    batch_id = cfg.active_batch_id
    if not batch_id:
        return 0

    qs = TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True)
    if not force_all:
        qs = qs.filter(
            Q(manager='') | Q(creator='') | Q(project_name='') | Q(project_name='—')
        )
        snaps = list(qs.order_by('-updated_at')[:limit])
    else:
        snaps = list(qs.order_by('-last_modified', '-ticket_id'))
    if not snaps:
        return 0

    imported = {
        item.ticket_id: item
        for item in TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id,
            ticket_id__in=[s.ticket_id for s in snaps],
        ).only('ticket_id', 'manager', 'creator', 'project_name', 'title')
    }
    updates: list[TicketAnalysisNewSdmSnapshot] = []
    for snap in snaps:
        ticket = imported.get(snap.ticket_id)
        if not ticket:
            continue
        changed = False
        if not (snap.manager or '').strip() and ticket.manager:
            snap.manager = ticket.manager[:256]
            changed = True
        if not (snap.creator or '').strip() and ticket.creator:
            snap.creator = ticket.creator[:256]
            changed = True
        resolved_project = display_project_name(
            ticket.project_name or snap.project_name,
            title=snap.title or ticket.title,
            batch_id=batch_id,
        ).replace('—', '')[:256]
        if resolved_project and resolved_project != (snap.project_name or '').replace('—', ''):
            snap.project_name = resolved_project
            changed = True
        if changed:
            updates.append(snap)

    if updates:
        TicketAnalysisNewSdmSnapshot.objects.bulk_update(
            updates, ['manager', 'creator', 'project_name'], batch_size=100,
        )
    return len(updates)


def _backfill_empty_people_fields(
    db_alias: str,
    *,
    limit: int = 120,
    force_all: bool = False,
) -> int:
    """Enrich manager/creator/project for cached queue rows — runs during sync only."""
    from django.db.models import Q

    from .ticket_analysis_new_source import tan_sftp_only_enabled

    if tan_sftp_only_enabled():
        return _backfill_empty_people_fields_from_import(limit=limit, force_all=force_all)

    cfg = get_or_create_ta_new_config()
    if cfg.active_batch_id:
        return _backfill_empty_people_fields_from_import(limit=limit, force_all=force_all)

    from .ticket_analysis_new_people import enrich_manager_creator
    from .ticket_analysis_new_project import enrich_project_names, normalize_project_display
    from .views import _md_get_connection

    qs = TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True)
    if not force_all:
        qs = qs.filter(
            Q(manager='') | Q(creator='') | Q(project_name='') | Q(project_name='—')
        )
        snaps = list(qs.order_by('-updated_at')[:limit])
    else:
        snaps = list(qs.order_by('-last_modified', '-ticket_id'))
    if not snaps:
        return 0

    conn = _md_get_connection(db_alias)
    rows = [snap.to_row_dict() for snap in snaps]
    enrich_project_names(conn, rows)
    enrich_manager_creator(conn, db_alias, rows)

    snap_by_tid = {snap.ticket_id: snap for snap in snaps}
    updates: list[TicketAnalysisNewSdmSnapshot] = []
    for row in rows:
        snap = snap_by_tid.get(row.get('ticket_id') or '')
        if not snap:
            continue
        manager = (row.get('manager') or '').replace('—', '')[:256]
        creator = (row.get('creator') or '').replace('—', '')[:256]
        project_name = normalize_project_display(
            row.get('project_name'),
            row.get('title') or snap.title,
        ).replace('—', '')[:256]
        changed = False
        if manager != snap.manager:
            snap.manager = manager
            changed = True
        if creator != snap.creator:
            snap.creator = creator
            changed = True
        if project_name != snap.project_name:
            snap.project_name = project_name
            changed = True
        if changed:
            updates.append(snap)

    if updates:
        TicketAnalysisNewSdmSnapshot.objects.bulk_update(
            updates, ['manager', 'creator', 'project_name'], batch_size=100,
        )
    return len(updates)


def recover_queue_after_failed_full_sync() -> int:
    """Restore cached rows when a failed full sync cleared queue_eligible."""
    cfg = get_or_create_ta_new_config()
    if TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True).exists():
        if _read_sync_meta(cfg).get('failed_full_sync_wipe'):
            _set_sync_meta(cfg, failed_full_sync_wipe=None)
            cfg.save(update_fields=['watermark_json', 'updated_at'])
        return 0

    should_recover = bool(_read_sync_meta(cfg).get('failed_full_sync_wipe'))
    if not should_recover:
        cached_count = TicketAnalysisNewSdmSnapshot.objects.exclude(source_table='').count()
        should_recover = cached_count >= 10 and bool(cfg.last_full_sync_at)
    if not should_recover:
        return 0

    assigned_ids = active_pickup_ticket_ids()
    qs = TicketAnalysisNewSdmSnapshot.objects.filter(
        queue_eligible=False,
    ).exclude(source_table='')
    if assigned_ids:
        qs = qs.exclude(ticket_id__in=assigned_ids)
    restored = qs.update(queue_eligible=True)
    if restored:
        logger.warning('Recovered %s cached queue rows after failed full sync', restored)
    _set_sync_meta(cfg, failed_full_sync_wipe=None)
    cfg.save(update_fields=['watermark_json', 'updated_at'])
    return restored


def mark_ticket_not_queue_eligible(ticket_id: str) -> None:
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        return
    TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id=tid).update(queue_eligible=False)


# ---------------------------------------------------------------------------
# SFTP scheduler/import implementation (public API compatible with old sync).

def _acquire_db_lease(cfg: TicketAnalysisNewConfig) -> str:
    import uuid
    from datetime import timedelta
    from django.db.models import Q

    token = str(uuid.uuid4())
    now = timezone.now()
    # 3h lease (was 12h) — hung workers unblock sooner; refresh_db_lease extends while alive.
    acquired = TicketAnalysisNewConfig.objects.filter(pk=cfg.pk).filter(
        Q(lease_token='') | Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lt=now)
    ).update(lease_token=token, lease_expires_at=now + timedelta(hours=3))
    return token if acquired else ''


def refresh_db_lease(cfg: TicketAnalysisNewConfig) -> None:
    """Extend worker lease during long SFTP download / SQL import."""
    from datetime import timedelta

    token = (cfg.lease_token or '').strip()
    if not token:
        return
    cfg.lease_expires_at = timezone.now() + timedelta(hours=3)
    cfg.save(update_fields=['lease_expires_at', 'updated_at'])


def _release_db_lease(cfg_id: int, token: str) -> None:
    TicketAnalysisNewConfig.objects.filter(pk=cfg_id, lease_token=token).update(
        lease_token='',
        lease_expires_at=None,
    )


def sync_pickup_queue(
    *,
    force_full: bool = False,
    force: bool = False,
    _lock_held: bool = False,
    dry_run: bool = False,
    local_source_dir: str | None = None,
    trigger: str = 'manual',
    user=None,
) -> dict[str, Any]:
    del _lock_held
    from .ticket_analysis_new_import import import_csv_bundle
    from .ticket_analysis_new_import_guard import reclaim_stuck_running_imports

    reclaim_stuck_running_imports(stuck_minutes=20)

    cfg = get_or_create_ta_new_config()
    if not force and not dry_run and cfg.last_sync_at:
        elapsed = (timezone.now() - cfg.last_sync_at).total_seconds()
        if elapsed < max(SYNC_MIN_INTERVAL_SECONDS, int(cfg.sync_interval_minutes) * 60):
            return {
                'skipped': True,
                'reason': 'recent_sync',
                'last_sync_at': cfg.last_sync_at.isoformat(),
            }

    # Fail before lease / ImportRun when password is missing — otherwise Task
    # Scheduler creates running→reclaim→failed noise with files_discovered=0.
    if not local_source_dir and not dry_run:
        from .ticket_analysis_new_sftp import sftp_password_configured

        if not sftp_password_configured(cfg):
            msg = (
                'SFTP password is required (save it in Management or set TAN_SFTP_PASSWORD).'
            )
            logger.warning('TA New SFTP sync skipped: %s', msg)
            return {
                'skipped': True,
                'reason': 'sftp_password_required',
                'error': msg,
                'last_sync_at': cfg.last_sync_at.isoformat() if cfg.last_sync_at else None,
            }

    token = _acquire_db_lease(cfg)
    if not token:
        return {
            'skipped': True,
            'reason': 'sync_in_progress',
            'last_sync_at': cfg.last_sync_at.isoformat() if cfg.last_sync_at else None,
        }
    try:
        return import_csv_bundle(
            cfg,
            local_source_dir=local_source_dir,
            dry_run=dry_run,
            full_sync=force_full,
            trigger=trigger,
            user=user,
        )
    finally:
        _release_db_lease(cfg.pk, token)


def _sftp_schedule_due(
    *,
    now,
    last_sync_at,
    interval_minutes: int,
    anchor_hour: int = 5,
    anchor_minute: int = 30,
) -> bool:
    """
    True when a clock-aligned slot has passed since last_sync.

    Default anchor 05:30 local + interval 360 min → 05:30 / 11:30 / 17:30 / 23:30.
    First run (no last_sync_at) is always due.
    """
    if last_sync_at is None:
        return True
    interval_minutes = max(60, int(interval_minutes or 360))

    def _as_local(dt):
        if dt is None:
            return None
        if timezone.is_naive(dt):
            return dt
        return timezone.localtime(dt)

    local_now = _as_local(now)
    last_local = _as_local(last_sync_at)
    # Walk slots from today's anchor backward/forward within a 3-interval window.
    from datetime import timedelta

    anchor = local_now.replace(
        hour=anchor_hour, minute=anchor_minute, second=0, microsecond=0,
    )
    step = timedelta(minutes=interval_minutes)
    # Align anchor into the past relative to now
    while anchor > local_now:
        anchor -= step
    # Collect recent slots <= now
    slots = []
    t = anchor
    for _ in range(8):
        if t <= local_now:
            slots.append(t)
        t -= step
    for slot in slots:
        if last_local < slot <= local_now:
            return True
    # Fallback: plain interval if clock drift / first deploy misaligned
    return (local_now - last_local).total_seconds() >= interval_minutes * 60


def run_scheduled_pickup_sync() -> None:
    try:
        cfg = get_or_create_ta_new_config()
    except Exception as exc:
        logger.warning('TA New SFTP sync skipped: default DB unavailable (%s)', exc)
        return
    if not cfg.sync_enabled:
        return
    from .ticket_analysis_new_sftp import sftp_password_configured

    # Avoid reclaim→retry→traceback loops when SFTP password was never saved.
    if not sftp_password_configured(cfg):
        logger.warning(
            'TA New SFTP scheduled sync skipped: password not configured '
            '(save in Management or set TAN_SFTP_PASSWORD).'
        )
        return
    from .ticket_analysis_new_import_guard import scheduled_sync_blocked_by_running_import

    if scheduled_sync_blocked_by_running_import():
        return
    interval = max(60, int(cfg.sync_interval_minutes or 360))
    if not _sftp_schedule_due(
        now=timezone.now(),
        last_sync_at=cfg.last_sync_at,
        interval_minutes=interval,
        anchor_hour=5,
        anchor_minute=30,
    ):
        return
    from .models import TicketAnalysisNewImportRun
    from .ticket_analysis_new_import_guard import fail_cooldown_active

    blocked, why = fail_cooldown_active()
    if blocked:
        logger.info('TA New SFTP scheduled sync skipped: %s', why)
        return

    latest_attempt = TicketAnalysisNewImportRun.objects.order_by('-started_at').first()
    if latest_attempt:
        age = (timezone.now() - latest_attempt.started_at).total_seconds()
        # After a failed/stuck attempt, wait at least 90 minutes before auto-retry
        # (prevents reclaim→spawn storm that filled D: and crashed Waitress).
        min_gap = 90 * 60 if (latest_attempt.status or '') in {'failed', 'skipped'} else 5 * 60
        if age < min_gap:
            return
    logger.info(
        'TA New SFTP scheduled sync due (interval=%sm, last_sync=%s)',
        interval,
        cfg.last_sync_at,
    )
    start_background_sync(force_full=False, trigger='scheduled')


def _inapp_heavy_jobs_enabled() -> bool:
    """Heavy live rebuild / DATASTORE chunks inside Waitress starve HTTP → 502."""
    import os

    raw = (os.environ.get('TAN_INAPP_HEAVY_JOBS') or '0').strip().lower()
    return raw in {'1', 'true', 'yes', 'on'}


def _try_scheduler_tick_lock(ttl_seconds: int = 90) -> bool:
    """
    Cross-worker tick lock via Django cache (or process lock fallback).
    Prevents every Waitress thread from stacking refresh + DATASTORE work.
    """
    try:
        from django.core.cache import cache

        return bool(cache.add('ta_new:scheduler_tick_lock', '1', timeout=max(30, ttl_seconds)))
    except Exception:
        return _SCHEDULER_TICK_FALLBACK_LOCK.acquire(blocking=False)


def _release_scheduler_tick_lock() -> None:
    try:
        from django.core.cache import cache

        cache.delete('ta_new:scheduler_tick_lock')
    except Exception:
        pass
    try:
        if _SCHEDULER_TICK_FALLBACK_LOCK.locked():
            _SCHEDULER_TICK_FALLBACK_LOCK.release()
    except RuntimeError:
        pass


def start_ta_new_sdm_sync_scheduler() -> None:
    """Start one lightweight due-checker; the database lease protects multi-worker deployments."""
    global SYNC_SCHEDULER_STARTED
    with SYNC_SCHEDULER_LOCK:
        if SYNC_SCHEDULER_STARTED:
            return

        def _loop() -> None:
            import time
            from django.db import connection as db_connection

            time.sleep(30)
            while True:
                acquired = False
                try:
                    acquired = _try_scheduler_tick_lock(ttl_seconds=120)
                    if acquired:
                        # Cheap due-check only — never block HTTP workers with materialization.
                        run_scheduled_pickup_sync()
                        from .ticket_analysis_new_queue_refresh import (
                            run_scheduled_all_tickets_refresh,
                        )

                        run_scheduled_all_tickets_refresh()
                        # DATASTORE chunk upserts are off by default in the HTTP process.
                        if _inapp_heavy_jobs_enabled():
                            try:
                                from .models import TicketAnalysisNewImportRun
                                from .ticket_analysis_new_pipeline import process_datastore_chunk
                                from .ticket_analysis_new_source import get_or_create_ta_new_config

                                cfg_now = get_or_create_ta_new_config()
                                lease_busy = bool(
                                    (cfg_now.lease_token or '').strip()
                                    and cfg_now.lease_expires_at
                                    and cfg_now.lease_expires_at > timezone.now()
                                )
                                import_busy = TicketAnalysisNewImportRun.objects.filter(
                                    status='running'
                                ).exists()
                                if lease_busy or import_busy:
                                    logger.info(
                                        'TA New DATASTORE chunk skipped '
                                        '(SFTP import in progress)'
                                    )
                                else:
                                    process_datastore_chunk(max_rows=2000)
                            except Exception:
                                logger.exception('TA New DATASTORE pipeline tick failed')
                except Exception:
                    logger.exception('TA New scheduled SFTP sync failed')
                finally:
                    if acquired:
                        _release_scheduler_tick_lock()
                    db_connection.close()
                time.sleep(120)

        threading.Thread(
            target=_loop,
            daemon=True,
            name='ta-new-sftp-auto-sync',
        ).start()
        SYNC_SCHEDULER_STARTED = True


def _use_sync_subprocess() -> bool:
    """Prefer a separate manage.py process so Waitress HTTP threads stay free."""
    import os

    raw = (os.environ.get('TAN_SFTP_SYNC_SUBPROCESS') or '1').strip().lower()
    return raw in {'1', 'true', 'yes', 'on'}


def _spawn_sync_subprocess(
    *,
    force_full: bool = False,
    dry_run: bool = False,
    local_source_dir: str | None = None,
) -> None:
    """Detach ``manage.py sync_ticket_analysis_new_sftp`` from the Waitress process."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    manage = Path(__file__).resolve().parents[1] / 'manage.py'
    if not manage.is_file():
        raise FileNotFoundError(f'manage.py not found at {manage}')
    cmd = [sys.executable, str(manage), 'sync_ticket_analysis_new_sftp']
    if force_full:
        cmd.append('--full')
    if dry_run:
        cmd.append('--dry-run')
    if local_source_dir:
        cmd.extend(['--local-dir', str(local_source_dir)])
    env = os.environ.copy()
    # Child must not start another in-app scheduler on top of Waitress.
    env['TAN_DISABLE_INAPP_SCHEDULER'] = '1'
    log_dir = Path(manage.parent) / 'ops' / 'logs'
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path(manage.parent)
    stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    log_path = log_dir / f'tan_sftp_subprocess_{stamp}.log'
    log_fh = open(log_path, 'a', encoding='utf-8', errors='replace')
    popen_kwargs: dict[str, Any] = {
        'cwd': str(manage.parent),
        'env': env,
        'stdin': subprocess.DEVNULL,
        'stdout': log_fh,
        'stderr': subprocess.STDOUT,
        'close_fds': True,
    }
    if os.name == 'nt':
        # New console-less process group; survives parent worker churn better than a thread.
        popen_kwargs['creationflags'] = (
            getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        )
    else:
        popen_kwargs['start_new_session'] = True
    subprocess.Popen(cmd, **popen_kwargs)
    logger.info('TA New SFTP sync spawned as subprocess: %s', ' '.join(cmd))


def start_background_sync(
    *,
    force_full: bool = False,
    dry_run: bool = False,
    local_source_dir: str | None = None,
    trigger: str = 'manual',
    user=None,
) -> dict[str, Any]:
    from .models import TicketAnalysisNewImportRun
    from .ticket_analysis_new_import_guard import (
        force_fail_running_imports,
        reclaim_stuck_running_imports,
    )
    from .ticket_analysis_new_sftp import SftpConfigurationError, sftp_password_configured

    reclaim_stuck_running_imports(stuck_minutes=20)

    cfg = get_or_create_ta_new_config()
    if (
        not local_source_dir
        and not dry_run
        and not sftp_password_configured(cfg)
    ):
        msg = (
            'SFTP password is required (save it in Management or set TAN_SFTP_PASSWORD).'
        )
        logger.warning('TA New SFTP sync skipped: %s', msg)
        return {
            'success': False,
            'skipped': True,
            'reason': 'sftp_password_required',
            'error': msg,
            'sync_status': get_sync_status_light(),
        }

    # Orphan lease / 0-row hang: lease blocks new sync forever while UI shows "running" 0/37.
    lease_held = bool(
        cfg.lease_token and cfg.lease_expires_at and cfg.lease_expires_at > timezone.now()
    )
    running = list(TicketAnalysisNewImportRun.objects.filter(status='running')[:3])
    if lease_held:
        if not running:
            force_fail_running_imports(reason='Cleared orphan sync lease (no running import).')
            cfg = get_or_create_ta_new_config()
        else:
            stuck_zero = any(int(r.rows_read or 0) <= 0 for r in running)
            oldest = min((r.started_at for r in running), default=None)
            age_min = (
                (timezone.now() - oldest).total_seconds() / 60.0 if oldest else 0.0
            )
            # Heartbeat: import refreshes config.updated_at + lease while alive.
            hb_age_min = (
                (timezone.now() - cfg.updated_at).total_seconds() / 60.0
                if cfg.updated_at
                else 999.0
            )
            worker_alive = hb_age_min < 12
            if not worker_alive:
                try:
                    from .ticket_analysis_new_sftp import import_worker_alive

                    worker_alive = import_worker_alive()
                except Exception:
                    worker_alive = False
            if worker_alive:
                return {
                    'success': True,
                    'skipped': True,
                    'reason': 'sync_in_progress',
                    'sync_status': get_sync_status_light(),
                }
            if stuck_zero and age_min >= 25:
                force_fail_running_imports(
                    reason=(
                        'Force-cleared 0-row import with stale heartbeat '
                        f'({age_min:.0f} min, heartbeat {hb_age_min:.0f}m). '
                        'Run Full sync again after log shrink if needed.'
                    )
                )
                cfg = get_or_create_ta_new_config()
            elif not stuck_zero and age_min < 180:
                return {
                    'success': True,
                    'skipped': True,
                    'reason': 'sync_in_progress',
                    'sync_status': get_sync_status_light(),
                }
            elif age_min >= 180:
                force_fail_running_imports(
                    reason=f'Force-cleared import running {age_min:.0f}+ minutes without finish.'
                )
                cfg = get_or_create_ta_new_config()

    cfg.refresh_from_db()
    if cfg.lease_token and cfg.lease_expires_at and cfg.lease_expires_at > timezone.now():
        return {
            'success': True,
            'skipped': True,
            'reason': 'sync_in_progress',
            'sync_status': get_sync_status_light(),
        }

    # Prefer out-of-process sync so long SFTP/SQL work does not starve Waitress
    # (GIL, DB pool, logging) and cause page loading / reverse-proxy 502.
    if _use_sync_subprocess() and not dry_run:
        try:
            _spawn_sync_subprocess(
                force_full=force_full,
                dry_run=dry_run,
                local_source_dir=local_source_dir,
            )
            return {
                'success': True,
                'skipped': True,
                'reason': 'sync_started',
                'sync_mode': 'subprocess',
                'sync_status': get_sync_status_light(),
            }
        except Exception:
            logger.exception(
                'Failed to spawn SFTP sync subprocess; falling back to in-process thread'
            )

    def _worker() -> None:
        try:
            sync_pickup_queue(
                force=True,
                force_full=force_full,
                dry_run=dry_run,
                local_source_dir=local_source_dir,
                trigger=trigger,
                user=user,
            )
        except SftpConfigurationError as exc:
            logger.warning('Background Ticket Analysis New SFTP sync skipped: %s', exc)
        except Exception:
            logger.exception('Background Ticket Analysis New SFTP sync failed')
        finally:
            connection.close()

    threading.Thread(target=_worker, daemon=True, name='ta-new-sftp-sync').start()
    return {
        'success': True,
        'skipped': True,
        'reason': 'sync_started',
        'sync_mode': 'thread',
        'sync_status': get_sync_status_light(),
    }


def ensure_ticket_snapshots(ticket_ids: list[str]) -> int:
    del ticket_ids
    # A successful SFTP publish refreshes the complete legacy snapshot atomically.
    return 0


def clear_all_snapshots() -> None:
    TicketAnalysisNewSdmSnapshot.objects.all().delete()
    cfg = get_or_create_ta_new_config()
    cfg.active_batch_id = ''
    cfg.last_sync_at = None
    cfg.last_full_sync_at = None
    cfg.last_sync_status = 'never'
    cfg.last_sync_message = ''
    cfg.save(update_fields=[
        'active_batch_id', 'last_sync_at', 'last_full_sync_at',
        'last_sync_status', 'last_sync_message', 'updated_at',
    ])


def get_sync_status_light() -> dict[str, Any]:
    cfg = get_or_create_ta_new_config()
    in_progress = bool(
        cfg.lease_token and cfg.lease_expires_at and cfg.lease_expires_at > timezone.now()
    )
    return {
        'source_db_alias': 'sftp',
        'active_batch_id': cfg.active_batch_id,
        'last_sync_at': cfg.last_sync_at.isoformat() if cfg.last_sync_at else None,
        'last_full_sync_at': cfg.last_full_sync_at.isoformat() if cfg.last_full_sync_at else None,
        'last_sync_status': cfg.last_sync_status,
        'last_sync_message': cfg.last_sync_message,
        'sync_in_progress': in_progress,
        'sync_interval_minutes': cfg.sync_interval_minutes,
        'all_tickets_refresh_minutes': getattr(cfg, 'all_tickets_refresh_minutes', 300) or 300,
        'last_all_tickets_refresh_at': (
            cfg.last_all_tickets_refresh_at.isoformat()
            if getattr(cfg, 'last_all_tickets_refresh_at', None)
            else None
        ),
    }


def get_sync_status() -> dict[str, Any]:
    from .models import (
        TicketAnalysisNewImportedTicket,
        TicketAnalysisNewImportRun,
        TicketAnalysisNewWorkflowEvent,
    )

    cfg = get_or_create_ta_new_config()
    batch = cfg.active_batch_id
    latest_run = TicketAnalysisNewImportRun.objects.order_by('-started_at').first()
    return {
        **get_sync_status_light(),
        'queue_snapshot_count': TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch, queue_eligible=True,
        ).count() if batch else 0,
        'total_snapshot_count': TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch,
        ).count() if batch else 0,
        'workflow_event_count': TicketAnalysisNewWorkflowEvent.objects.filter(
            batch_id=batch,
        ).count() if batch else 0,
        'latest_run_id': latest_run.pk if latest_run else None,
        'latest_run_status': latest_run.status if latest_run else None,
    }
