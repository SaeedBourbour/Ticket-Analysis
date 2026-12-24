"""Periodic All Tickets refresh from workflow-ranked Creator/Manager (no SFTP re-import)."""
from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from .models import (
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewSdmSnapshot,
    TicketAnalysisNewWorkflowEvent,
)
from .ticket_analysis_new_import import _is_all_tickets_queue_eligible
from .ticket_analysis_new_pickup import active_pickup_ticket_ids
from .ticket_analysis_new_source import get_or_create_ta_new_config
from .ticket_analysis_new_workflow_roles import apply_workflow_roles_to_draft

logger = logging.getLogger(__name__)


def _spawn_all_tickets_refresh_subprocess() -> None:
    """Detach dashboard live refresh so Waitress HTTP threads stay free."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    manage = Path(__file__).resolve().parents[1] / 'manage.py'
    if not manage.is_file():
        raise FileNotFoundError(f'manage.py not found at {manage}')
    cmd = [
        sys.executable,
        str(manage),
        'refresh_tan_dashboard_data',
        '--fast',
    ]
    env = os.environ.copy()
    env['TAN_DISABLE_INAPP_SCHEDULER'] = '1'
    log_dir = Path(manage.parent) / 'ops' / 'logs'
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path(manage.parent)
    stamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    log_path = log_dir / f'tan_all_tickets_refresh_{stamp}.log'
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
        popen_kwargs['creationflags'] = (
            getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        )
    else:
        popen_kwargs['start_new_session'] = True
    subprocess.Popen(cmd, **popen_kwargs)
    logger.info('All Tickets refresh spawned: %s', ' '.join(cmd))


def _load_um_groups() -> dict[str, str]:
    groups: dict[str, str] = {}
    try:
        from .ticket_analysis_new_relational import iter_payloads

        for row in iter_payloads('TBL_UM_GROUP'):
            gid = (row.get('GROUP_ID') or '').strip()
            if not gid:
                continue
            groups[gid] = (row.get('GROUP_NAME') or row.get('FULLNAME') or gid).strip() or gid
    except Exception:
        logger.debug('UM group load skipped', exc_info=True)
    return groups


def _workflow_events_by_process(batch_id: str) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    qs = TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=batch_id).order_by(
        'operation_time', 'id',
    )
    for ev in qs.iterator(chunk_size=2000):
        payload = {
            'ID': ev.source_record_id,
            'PROCESSID': ev.process_id,
            'OPERATETIME': ev.operation_time.isoformat() if ev.operation_time else '',
            'OPERATORNAME': ev.operator_name,
            'WORKITEMNAME': ev.workitem_name,
            'NEXTSTEP': ev.next_step,
            'BUSINESSSTATUS': ev.business_status,
            'PERFORMMETHOD': ev.perform_method,
            'ASSIGNTO': ev.assign_to_raw,
            'MEMO': ev.memo,
            'STEPID': ev.step_id,
        }
        grouped.setdefault(ev.process_id, []).append(payload)
    return grouped


def refresh_all_tickets_from_workflow(
    *,
    batch_id: str | None = None,
    groups: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Recompute creator/manager/create time and queue_eligible for the active SFTP batch.
    Updates imported tickets and the legacy snapshot used by All Tickets UI.
    """
    cfg = get_or_create_ta_new_config()
    batch_id = batch_id or cfg.active_batch_id
    if not batch_id:
        return {'ok': False, 'error': 'no_active_batch', 'updated': 0}

    groups = groups if groups is not None else _load_um_groups()
    events_by_process = _workflow_events_by_process(batch_id)
    assigned = active_pickup_ticket_ids()

    ticket_updates: list[TicketAnalysisNewImportedTicket] = []
    snap_updates: list[TicketAnalysisNewSdmSnapshot] = []
    snap_map = {
        s.ticket_id: s
        for s in TicketAnalysisNewSdmSnapshot.objects.all().only(
            'ticket_id', 'manager', 'creator', 'queue_eligible', 'project_name', 'title',
        )
    }

    updated = 0
    for ticket in TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).iterator(
        chunk_size=500,
    ):
        draft = {
            'creator': ticket.creator,
            'manager': ticket.manager,
            'created_at_source': ticket.created_at_source,
            'last_modified_at': ticket.last_modified_at,
            'last_modified': ticket.last_modified,
            'status_bucket': ticket.status_bucket,
            'ticket_type': ticket.ticket_type,
            'ticket_id': ticket.ticket_id,
        }
        wf = events_by_process.get(ticket.process_id, [])
        apply_workflow_roles_to_draft(draft, wf, overwrite=True)
        principal = ticket.assignee or ''
        queue_eligible = _is_all_tickets_queue_eligible(
            draft,
            wf,
            principal=principal,
            groups=groups,
        )
        changed = False
        if ticket.creator != draft.get('creator', ''):
            ticket.creator = (draft.get('creator') or '')[:256]
            changed = True
        if ticket.manager != draft.get('manager', ''):
            ticket.manager = (draft.get('manager') or '')[:256]
            changed = True
        if draft.get('created_at_source') and ticket.created_at_source != draft['created_at_source']:
            ticket.created_at_source = draft['created_at_source']
            changed = True
        if ticket.queue_eligible != queue_eligible:
            ticket.queue_eligible = queue_eligible
            changed = True
        if changed:
            ticket_updates.append(ticket)
            updated += 1

        snap = snap_map.get(ticket.ticket_id)
        if snap:
            snap_changed = False
            if snap.creator != ticket.creator:
                snap.creator = ticket.creator
                snap_changed = True
            if snap.manager != ticket.manager:
                snap.manager = ticket.manager
                snap_changed = True
            eligible = queue_eligible and ticket.ticket_id not in assigned
            if snap.queue_eligible != eligible:
                snap.queue_eligible = eligible
                snap_changed = True
            if snap_changed:
                snap_updates.append(snap)

    with transaction.atomic():
        if ticket_updates:
            TicketAnalysisNewImportedTicket.objects.bulk_update(
                ticket_updates,
                ['creator', 'manager', 'created_at_source', 'queue_eligible'],
                batch_size=200,
            )
        if snap_updates:
            TicketAnalysisNewSdmSnapshot.objects.bulk_update(
                snap_updates,
                ['creator', 'manager', 'queue_eligible'],
                batch_size=200,
            )
        TicketAnalysisNewConfig.objects.filter(pk=cfg.pk).update(
            last_all_tickets_refresh_at=timezone.now(),
        )

    return {'ok': True, 'batch_id': batch_id, 'updated': updated}


def run_scheduled_all_tickets_refresh() -> None:
    try:
        cfg = get_or_create_ta_new_config()
    except Exception as exc:
        logger.warning('All Tickets refresh skipped: %s', exc)
        return
    if not cfg.active_batch_id:
        return
    # Never stack live-table rebuild / workflow refresh on top of an SFTP import —
    # that saturates SQL + Waitress and surfaces as UI loading / HTTP 502.
    try:
        from .models import TicketAnalysisNewImportRun

        lease_busy = bool(
            (cfg.lease_token or '').strip()
            and cfg.lease_expires_at
            and cfg.lease_expires_at > timezone.now()
        )
        import_busy = TicketAnalysisNewImportRun.objects.filter(status='running').exists()
        if lease_busy or import_busy:
            logger.info(
                'All Tickets refresh skipped (SFTP import / sync lease in progress)'
            )
            return
    except Exception:
        logger.exception('All Tickets refresh busy-check failed; continuing cautiously')
    minutes = max(5, int(cfg.all_tickets_refresh_minutes or 360))
    last = cfg.last_all_tickets_refresh_at
    if last and (timezone.now() - last).total_seconds() < minutes * 60:
        return
    import os

    # Heavy SELECT INTO / reject rebuild must NOT run inside Waitress — it saturates
    # SQL + GIL and users see HTTP 502. Prefer out-of-process refresh; in-app only
    # when TAN_INAPP_HEAVY_JOBS=1 (ops maintenance windows).
    heavy = (os.environ.get('TAN_INAPP_HEAVY_JOBS') or '0').strip().lower() in {
        '1', 'true', 'yes', 'on',
    }
    if not heavy:
        try:
            _spawn_all_tickets_refresh_subprocess()
            TicketAnalysisNewConfig.objects.filter(pk=cfg.pk).update(
                last_all_tickets_refresh_at=timezone.now(),
            )
            logger.info(
                'All Tickets refresh deferred to subprocess '
                '(set TAN_INAPP_HEAVY_JOBS=1 to run inline)'
            )
        except Exception:
            logger.exception(
                'Failed to spawn All Tickets refresh subprocess; '
                'skipping this cycle to protect HTTP workers'
            )
        return

    # 1) Workflow roles on imported tickets / snapshot
    result = refresh_all_tickets_from_workflow()
    logger.info('All Tickets workflow refresh: %s', result)
    # 2) Rebuild SQL live tables so UI / SSMS see latest SFTP data without opening heavy views
    try:
        from .ticket_analysis_new_all_tickets_live import refresh_all_tickets_live

        n = refresh_all_tickets_live(redeploy_definition=False)
        logger.info('All Tickets SQL live refresh: %s row(s)', n)
    except Exception:
        logger.exception('Scheduled All Tickets SQL live refresh failed')
    try:
        from .ticket_analysis_new_reject_tickets import refresh_reject_tickets_live

        n = refresh_reject_tickets_live(
            redeploy_definition=False,
            ensure_indexes=False,
            use_fast=True,
        )
        logger.info('Reject SQL live refresh: %s row(s)', n)
    except Exception:
        logger.exception('Scheduled Reject SQL live refresh failed')
