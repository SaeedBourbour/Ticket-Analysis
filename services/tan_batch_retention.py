"""Resolve latest TAN SFTP batch and count rows per table (ops retention)."""
from __future__ import annotations

from typing import Any

from django.utils import timezone

from services.models import (
    TicketAnalysisNewConfig,
    TicketAnalysisNewImportRun,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewRawRow,
    TicketAnalysisNewSourceFile,
    TicketAnalysisNewWorkflowEvent,
)

TAN_BATCH_TABLES = (
    'ticket_analysis_new_raw_row',
    'ticket_analysis_new_imported_ticket',
    'ticket_analysis_new_workflow_event',
    'ticket_analysis_new_import_run',
    'ticket_analysis_new_source_file',
)


def resolve_keep_batch_id(*, override: str = '') -> str:
    """Batch to keep: explicit override, then config.active_batch_id, then newest successful run."""
    keep = (override or '').strip()
    if keep:
        return keep
    cfg = TicketAnalysisNewConfig.objects.first()
    if cfg and (cfg.active_batch_id or '').strip():
        return cfg.active_batch_id.strip()
    run = (
        TicketAnalysisNewImportRun.objects.filter(status__in=('success', 'skipped'))
        .order_by('-started_at')
        .first()
    )
    if run:
        return run.batch_id
    run = TicketAnalysisNewImportRun.objects.order_by('-started_at').first()
    return run.batch_id if run else ''


def distinct_batch_ids() -> set[str]:
    ids: set[str] = set()
    for bid in TicketAnalysisNewRawRow.objects.values_list('batch_id', flat=True).distinct():
        if bid:
            ids.add(bid)
    for bid in TicketAnalysisNewImportRun.objects.values_list('batch_id', flat=True).distinct():
        if bid:
            ids.add(bid)
    return ids


def count_rows_for_batch(batch_id: str) -> dict[str, int]:
    if not batch_id:
        return {name: 0 for name in TAN_BATCH_TABLES}
    return {
        'ticket_analysis_new_raw_row': TicketAnalysisNewRawRow.objects.filter(batch_id=batch_id).count(),
        'ticket_analysis_new_imported_ticket': TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id
        ).count(),
        'ticket_analysis_new_workflow_event': TicketAnalysisNewWorkflowEvent.objects.filter(
            batch_id=batch_id
        ).count(),
        'ticket_analysis_new_import_run': TicketAnalysisNewImportRun.objects.filter(batch_id=batch_id).count(),
        'ticket_analysis_new_source_file': TicketAnalysisNewSourceFile.objects.filter(
            run__batch_id=batch_id
        ).count(),
    }


def import_run_meta(batch_id: str) -> dict[str, Any]:
    run = TicketAnalysisNewImportRun.objects.filter(batch_id=batch_id).order_by('-started_at').first()
    if not run:
        return {}
    return {
        'status': run.status,
        'started_at': run.started_at.isoformat() if run.started_at else '',
        'finished_at': run.finished_at.isoformat() if run.finished_at else '',
        'rows_imported': run.rows_imported,
        'tickets_published': run.tickets_published,
    }


def build_retention_report(keep_batch_id: str) -> dict[str, Any]:
    all_batches = sorted(distinct_batch_ids())
    removed = []
    for bid in all_batches:
        if bid == keep_batch_id:
            continue
        removed.append({
            'batch_id': bid,
            'import_run': import_run_meta(bid),
            'tables': count_rows_for_batch(bid),
        })
    return {
        'generated_at': timezone.now().isoformat(),
        'kept_batch_id': keep_batch_id,
        'kept': {
            'import_run': import_run_meta(keep_batch_id),
            'tables': count_rows_for_batch(keep_batch_id),
        },
        'removed_batches': removed,
        'note': (
            'Counts recorded before delete. sdm_snapshot is global (rebuilt on publish), '
            'not stored per batch.'
        ),
    }
