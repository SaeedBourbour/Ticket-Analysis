"""QA eligibility from NF_SYS_PROCESS_RECORD (PERFORMMETHOD) by ticket type."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .ticket_analysis_new_encoding import normalize_display_text
from .ticket_analysis_new_sdm import REQUESTANALYZE_ASSIGNMENT_PATTERNS

PMR_SOURCE_TABLE = 'TBL_WFPMR_DATASOURCE'

# Business labels shown in QA export
PMR_QA_PERFORM_LABELS = (
    'User Confirmation',
    'Process Ten PMR',
)


def _norm_perform(value: Any) -> str:
    return normalize_display_text(value).casefold().replace('_', ' ')


def _norm_stage_text(value: Any) -> str:
    return normalize_display_text(value).casefold().replace('_', ' ')


def _text_references_requestanalyze(value: Any) -> bool:
    text = _norm_stage_text(value).replace(' ', '')
    if not text:
        return False
    for pattern in REQUESTANALYZE_ASSIGNMENT_PATTERNS:
        key = pattern.casefold().replace('_', '').replace('-', '')
        if key and key in text.replace('-', ''):
            return True
    return False


def _event_touches_requestanalyze_stage(row: dict[str, Any]) -> bool:
    for field in (
        'ASSIGNTO', 'assign_to_raw', 'assign_to_display',
        'WORKITEMNAME', 'workitem_name', 'NEXTSTEP', 'next_step',
        'PERFORMMETHOD', 'perform_method', 'MEMO', 'OPERATORNAME', 'operator_name',
    ):
        if _text_references_requestanalyze(row.get(field)):
            return True
    return False


def _event_sort_key(row: dict[str, Any]) -> tuple[int, str]:
    raw = row.get('OPERATETIME') or row.get('operation_time') or ''
    text = str(raw).strip()
    if not text:
        return (1, '')
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            dt = datetime.strptime(text[:26], fmt)
            return (0, dt.isoformat())
        except ValueError:
            continue
    return (0, text)


def running_ticket_has_steps_after_requestanalyze(events: list[dict[str, Any]]) -> bool:
    """
    Running tickets in QA must have workflow activity after ICS-SM-REQUESTANALYZE
    (not still waiting with only queue-stage rows).
    """
    if not events:
        return False
    ordered = sorted(events, key=_event_sort_key)
    last_queue_idx = -1
    for idx, row in enumerate(ordered):
        if _event_touches_requestanalyze_stage(row):
            last_queue_idx = idx
    if last_queue_idx < 0:
        return False
    return last_queue_idx < len(ordered) - 1


def ticket_passes_qa_pool_gate(status_bucket: str, events: list[dict[str, Any]]) -> bool:
    """
    QA ticket pool (SFTP batch):
    - Completed → include
    - Running → include only if there are steps after REQUESTANALYZE stage
    - Aborted / other → exclude
    """
    status = (status_bucket or 'Running').strip().casefold()
    if status == 'completed':
        return True
    if status != 'running':
        return False
    return running_ticket_has_steps_after_requestanalyze(events)


def classify_pmr_perform_method(raw: Any) -> str | None:
    """
    Map SDM PERFORMMETHOD to QA bucket for PMR tickets.
    Accepts e.g. 'Accept to User Conf', 'to Process Ten', 'User Confirmation'.
    """
    text = _norm_perform(raw)
    if not text:
        return None
    if 'user conf' in text or text == 'user confirmation':
        return PMR_QA_PERFORM_LABELS[0]
    if 'process ten' in text or 'process ten pmr' in text:
        return PMR_QA_PERFORM_LABELS[1]
    return None


def pmr_qa_perform_methods_for_process(
    events: list[dict[str, Any]],
) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for row in events:
        label = classify_pmr_perform_method(
            row.get('PERFORMMETHOD') or row.get('perform_method') or '',
        )
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def ticket_passes_qa_workflow_gate(
    *,
    ticket_type: str,
    source_table: str,
    process_id: str,
    events_by_process: dict[str, list[dict[str, Any]]],
) -> tuple[bool, str]:
    """
    Returns (eligible, perform_methods_display).
    PMR (TBL_WFPMR_DATASOURCE): must have User Confirmation and/or Process Ten PMR step.
    Other types: no workflow gate (True) — filtered elsewhere by tags/status.
    """
    ttype = (ticket_type or '').strip().upper()
    table = (source_table or '').upper()
    is_pmr = ttype == 'PMR' or PMR_SOURCE_TABLE in table
    if not is_pmr:
        return True, ''

    pid = (process_id or '').strip()
    if not pid:
        return False, ''

    labels = pmr_qa_perform_methods_for_process(events_by_process.get(pid, []))
    if not labels:
        return False, ''
    return True, ', '.join(labels)
