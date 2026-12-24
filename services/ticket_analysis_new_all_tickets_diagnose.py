"""Diagnostics for All Tickets read path (ops / manage.py diagnose_tan_all_tickets)."""
from __future__ import annotations

import re
from datetime import datetime, timezone as dt_timezone
from typing import Any

from django.db import connection
from django.utils import timezone

from .models import (
    TicketAnalysisNewImportRun,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewSdmSnapshot,
    TicketAnalysisNewSourceFile,
    TicketAnalysisNewWorkflowEvent,
)
from .ticket_analysis_new_combined_sql import (
    CORE_SFTP_SOURCES,
    deploy_prerequisites_report,
    discover_existing_tan_sftp_tables,
)
from .ticket_analysis_new_page_materialize import (
    MAT_ALL_TICKETS,
    VIEW_ALL_QUEUE,
    VIEW_WORKFLOW_ALL,
    _view_exists,
    materialized_all_tickets_meta,
)
from .ticket_analysis_new_relational import (
    count_rows,
    existing_storage_table,
    list_wf_tan_storage_objects,
    normalize_source_key,
    table_prefix,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config


def summarize_all_tickets_diagnose(report: dict[str, Any]) -> dict[str, Any]:
    """Plain-language verdict + copy-paste next steps for ops."""
    cfg = report.get('config') or {}
    wf = report.get('wf_storage') or {}
    db = report.get('django_batch') or {}
    sim = report.get('read_path_simulation') or {}
    chosen = sim.get('chosen_payload') or {}

    queue_exists = bool(wf.get('queue_view_exists'))
    workflow_exists = bool(wf.get('workflow_view_exists'))
    queue_rows = wf.get('queue_view_row_count')
    queue_err = wf.get('queue_view_row_count_error')

    if chosen.get('error'):
        ui_rows = 0
    else:
        ui_rows = int(chosen.get('total') or 0)

    if chosen.get('from_queue_sql_view'):
        ui_source = 'Live SQL queue view (VW_TAN_ALL_TICKETS_QUEUE)'
    elif chosen.get('from_import_batch'):
        ui_source = (
            f"Django SFTP batch queue_eligible (batch {cfg.get('active_batch_id') or '?'})"
        )
    elif chosen.get('from_materialized'):
        ui_source = 'Materialized TAN_MAT_ALL_TICKETS'
    elif db.get('snapshot_queue_eligible'):
        ui_source = (
            f"Legacy SDM snapshot (~{db.get('snapshot_latest_last_modified') or 'unknown date'})"
        )
    else:
        ui_source = 'None / empty'

    import_q = (sim.get('import_queue_eligible') or {}).get('total')
    steps: list[str] = []

    if not queue_exists:
        status = 'blocked_no_queue_view'
        headline = 'All Tickets is NOT on live WF queue — queue SQL view missing or deploy never finished.'
        steps.append(
            'Fast deploy (no materialize, ~5–30 min): '
            'python manage.py shell -c "from services.ticket_analysis_new_combined_sql import '
            'deploy_combined_views; print(deploy_combined_views(publish=True, '
            'materialize_batch_id=None, skip_type_views=True))"'
        )
    elif queue_err:
        status = 'queue_view_error'
        headline = f'Queue view exists but SELECT failed: {queue_err[:120]}'
        steps.append('Re-run deploy with latest ticket_analysis_new_combined_sql.py from dev.')
    elif queue_rows == 0 and (import_q or db.get('queue_eligible_tickets')):
        status = 'queue_view_empty_fallback'
        headline = (
            'Queue view returns 0 rows; UI falls back to Django import batch '
            f'({import_q or db.get("queue_eligible_tickets")} tickets — often Oct 6–7 dates).'
        )
        steps.append('Copy latest combined_sql.py + all_tickets_queue.py from dev, redeploy with --no-materialize.')
        steps.append('python manage.py diagnose_tan_all_tickets  (check queue_view_row_count > 0)')
    elif cfg.get('last_sync_status') == 'running':
        status = 'import_stuck_running'
        headline = 'SFTP import stuck on "running"; active_batch_id stays on old batch.'
        steps.append('Stop app scheduler; run: python manage.py sync_ticket_analysis_new_sftp --full')
    elif ui_rows > 0 and chosen.get('from_import_batch') and not chosen.get('from_queue_sql_view'):
        status = 'ok_fallback_not_live'
        headline = f'UI shows {ui_rows} tickets from import batch, NOT live WF queue view.'
        steps.append('Fix queue view row count, then refresh browser (hard refresh).')
    elif queue_rows and int(queue_rows) > 0:
        status = 'ok_live_queue'
        headline = f'WF queue view has {queue_rows} rows — UI should use live queue when cache.py is current.'
    elif ui_rows > 0:
        status = 'ok_some_source'
        headline = f'UI would show {ui_rows} ticket(s) from: {ui_source}'
    else:
        status = 'empty'
        headline = 'No All Tickets rows from any source (queue, import, mat, snapshot).'

    if queue_exists and workflow_exists and status not in ('ok_live_queue',):
        if not steps:
            steps.append(
                'python manage.py refresh_tan_all_tickets  '
                '(recompute queue_eligible on active batch)'
            )

    steps.append('python manage.py diagnose_tan_all_tickets --quick  (after each step)')

    return {
        'status': status,
        'headline': headline,
        'ui_row_count': ui_rows,
        'ui_data_source': ui_source,
        'queue_view_exists': queue_exists,
        'workflow_view_exists': workflow_exists,
        'queue_view_row_count': queue_rows,
        'queue_view_row_count_error': queue_err,
        'import_queue_eligible': import_q if import_q is not None else db.get('queue_eligible_tickets'),
        'next_steps': steps,
    }


def _iso(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, datetime):
        if timezone.is_naive(value):
            value = timezone.make_aware(value, dt_timezone.utc)
        return value.isoformat()
    return str(value)


def diagnose_all_tickets(*, simulate_read: bool = True) -> dict[str, Any]:
    cfg = get_or_create_ta_new_config()
    batch_id = (cfg.active_batch_id or '').strip()
    report: dict[str, Any] = {
        'config': {
            'active_batch_id': batch_id,
            'last_sync_status': cfg.last_sync_status,
            'last_sync_at': _iso(cfg.last_sync_at),
            'last_full_sync_at': _iso(getattr(cfg, 'last_full_sync_at', None)),
            'last_sync_message': (cfg.last_sync_message or '')[:500],
        },
        'join_wizard': {
            'used_for_all_tickets_list': False,
            'note': (
                'All Tickets list uses VW_TAN_ALL_TICKETS_QUEUE → import batch → '
                'TAN_MAT (only when view exists). Join Wizard / published views are not used.'
            ),
        },
        'wf_storage': {},
        'django_batch': {},
        'read_path_simulation': {},
        'recommendations': [],
    }

    prefix = table_prefix()
    report['wf_storage']['table_prefix'] = prefix
    report['wf_storage']['catalog_sample'] = list_wf_tan_storage_objects(limit=40)
    existing = discover_existing_tan_sftp_tables()
    report['wf_storage']['deploy_report'] = deploy_prerequisites_report(existing=existing)

    core_status: dict[str, Any] = {}
    for csv_name in CORE_SFTP_SOURCES:
        resolved = existing_storage_table(csv_name)
        row_count = count_rows(normalize_source_key(csv_name)) if resolved else 0
        core_status[csv_name] = {'table': resolved or '', 'row_count': row_count}
    report['wf_storage']['core_tables'] = core_status

    record_table = core_status.get('NF_SYS_PROCESS_RECORD.csv', {}).get('table')
    if not record_table:
        report['recommendations'].append(
            'CRITICAL: NF_SYS_PROCESS_RECORD is missing on WF. '
            'Run: python manage.py backfill_tan_sftp_relational_from_staging '
            '(needs NF_SYS_PROCESS_RECORD.csv in staging). Then deploy_tan_combined_views.'
        )

    report['wf_storage']['queue_view_exists'] = _view_exists(VIEW_ALL_QUEUE)
    report['wf_storage']['workflow_view_exists'] = _view_exists(VIEW_WORKFLOW_ALL)
    if report['wf_storage']['queue_view_exists'] and connection.vendor == 'microsoft':
        try:
            with connection.cursor() as cur:
                cur.execute(
                    f'SELECT COUNT(*) FROM dbo.[{VIEW_ALL_QUEUE}] WITH (NOLOCK)',
                )
                report['wf_storage']['queue_view_row_count'] = int(cur.fetchone()[0])
        except Exception as exc:
            report['wf_storage']['queue_view_row_count_error'] = str(exc)[:200]
    if not report['wf_storage']['queue_view_exists']:
        if record_table:
            report['recommendations'].append(
                'Core WF tables are present — run: python manage.py deploy_tan_combined_views '
                'then refresh_tan_page_materialization.'
            )
        else:
            report['recommendations'].append(
                'VW_TAN_ALL_TICKETS_QUEUE is not deployed — backfill NF_SYS_PROCESS_RECORD first, '
                'then deploy_tan_combined_views.'
            )

    msg = (cfg.last_sync_message or '')
    in_progress = re.search(
        r'Import\s+([0-9a-f-]{36})',
        msg,
        flags=re.IGNORECASE,
    )
    in_progress_id = (in_progress.group(1) if in_progress else '').lower()
    if cfg.last_sync_status == 'running':
        report['config']['import_in_progress_batch_id'] = in_progress_id
        report['recommendations'].append(
            'SFTP import status is still "running" — wait for Full sync to finish, or stop Waitress '
            'and run: python manage.py sync_ticket_analysis_new_sftp --full (do not refresh SFTP UI '
            'during download). Until import succeeds, active_batch_id stays on the old batch (~Oct 6–7).'
        )
    if in_progress_id and batch_id and in_progress_id != batch_id.lower():
        report['config']['batch_mismatch'] = {
            'active_batch_id': batch_id,
            'message_import_batch_id': in_progress_id,
        }
        report['recommendations'].append(
            f'WF SQL was backfilled from staging batch {in_progress_id}, but active_batch_id is '
            f'{batch_id}. Finish/publish the newer import so Django tickets match WF tables.'
        )

    mat_meta = materialized_all_tickets_meta(batch_id) if batch_id else {'row_count': 0}
    report['wf_storage']['materialized'] = {
        'table': MAT_ALL_TICKETS,
        'batch_id': batch_id,
        **mat_meta,
        'trusted_without_view': False,
    }
    if mat_meta.get('row_count') and not report['wf_storage']['queue_view_exists']:
        report['recommendations'].append(
            f'TAN_MAT_ALL_TICKETS has {mat_meta["row_count"]} rows but queue view is missing — '
            'UI will ignore materialized data (fixed in latest cache.py).'
        )

    if batch_id:
        run = TicketAnalysisNewImportRun.objects.filter(batch_id=batch_id).first()
        report['django_batch']['import_run'] = {
            'status': run.status if run else 'missing',
            'finished_at': _iso(run.finished_at) if run else '',
            'full_sync': bool(run.full_sync) if run else False,
            'tickets_published': run.tickets_published if run else 0,
            'rows_read': run.rows_read if run else 0,
        }
        files = list(
            TicketAnalysisNewSourceFile.objects.filter(run__batch_id=batch_id).values(
                'filename', 'status', 'row_count', 'message',
            )[:40],
        )
        report['django_batch']['source_files'] = files
        rec_file = next(
            (f for f in files if f.get('filename') == 'NF_SYS_PROCESS_RECORD.csv'),
            None,
        )
        if rec_file and rec_file.get('status') not in ('imported', 'validated'):
            report['recommendations'].append(
                f"NF_SYS_PROCESS_RECORD.csv import status={rec_file.get('status')!r} — "
                f"{(rec_file.get('message') or '')[:200]}"
            )

        ticket_count = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).count()
        queue_count = TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id,
            queue_eligible=True,
        ).count()
        wf_events = TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=batch_id).count()
        report['django_batch']['imported_tickets'] = ticket_count
        report['django_batch']['queue_eligible_tickets'] = queue_count
        report['django_batch']['workflow_events'] = wf_events
        if ticket_count and not wf_events:
            report['recommendations'].append(
                'Active batch has tickets but zero workflow events — NF_SYS_PROCESS_RECORD '
                'was likely not imported; queue_eligible will stay false.'
            )
        if ticket_count and wf_events and not queue_count:
            report['recommendations'].append(
                'Workflow events exist but queue_eligible=0 for all tickets. '
                'Run: python manage.py refresh_tan_all_tickets'
            )

    snap_qs = TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True)
    snap_count = snap_qs.count()
    latest_snap = snap_qs.order_by('-last_modified').values_list('last_modified', flat=True).first()
    report['django_batch']['snapshot_queue_eligible'] = snap_count
    report['django_batch']['snapshot_latest_last_modified'] = _iso(latest_snap)
    if snap_count and batch_id and cfg.last_sync_at:
        report['recommendations'].append(
            'If All Tickets still looks old, the UI may have fallen back to TicketAnalysisNewSdmSnapshot '
            f'({snap_count} rows, latest last_modified={_iso(latest_snap)}). '
            'Fix WF tables + full sync to use live queue.'
        )

    if simulate_read:
        from .ticket_analysis_new_cache import (
            _materialized_all_tickets_trustworthy,
            read_all_tickets_from_imported,
            read_all_tickets_from_materialized,
            read_all_tickets_from_queue_sql_view,
            read_pickup_queue_from_snapshot,
        )

        sim: dict[str, Any] = {}
        for label, fn in (
            ('queue_sql_view', lambda: read_all_tickets_from_queue_sql_view()),
            ('import_queue_eligible', lambda: read_all_tickets_from_imported(queue_eligible_only=True)),
            ('import_all_tickets', lambda: read_all_tickets_from_imported(queue_eligible_only=False)),
            ('materialized', lambda: read_all_tickets_from_materialized()),
        ):
            try:
                payload = fn()
                sim[label] = {
                    'total': (payload or {}).get('total', 0),
                    'source_flag': next(
                        (
                            payload.get(k)
                            for k in (
                                'from_queue_sql_view',
                                'from_import_batch',
                                'from_materialized',
                                'from_cache',
                            )
                            if payload and payload.get(k)
                        ),
                        None,
                    ),
                }
            except Exception as exc:
                sim[label] = {'error': str(exc)[:300]}

        if batch_id:
            ok, reason = _materialized_all_tickets_trustworthy(batch_id)
            sim['materialized_trust'] = {'ok': ok, 'reason': reason}

        try:
            chosen = read_pickup_queue_from_snapshot()
            sim['chosen_payload'] = {
                'total': chosen.get('total', 0),
                'from_cache': chosen.get('from_cache'),
                'from_queue_sql_view': chosen.get('from_queue_sql_view'),
                'from_import_batch': chosen.get('from_import_batch'),
                'from_materialized': chosen.get('from_materialized'),
                'from_stale_snapshot': chosen.get('from_stale_snapshot'),
                'warning': chosen.get('all_tickets_warning'),
            }
            if chosen.get('rows'):
                first = chosen['rows'][0]
                sim['chosen_sample_ticket'] = first.get('ticket_id')
                sim['chosen_sample_created'] = first.get('created_at_display')
        except Exception as exc:
            sim['chosen_payload'] = {'error': str(exc)[:300]}

        report['read_path_simulation'] = sim
    else:
        report['read_path_simulation'] = {}

    report['summary'] = summarize_all_tickets_diagnose(report)

    if not report['recommendations']:
        report['recommendations'].append(
            'No blocking issues detected — if UI still wrong, run Full SFTP sync and '
            'refresh_tan_page_materialization after deploy.'
        )

    return report
