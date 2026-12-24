"""Creator / Manager / create time from NF_SYS_PROCESS_RECORD ordering."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .ticket_analysis_new_encoding import normalize_display_text


def _clean(value: Any) -> str:
    return normalize_display_text(value)


def _parse_dt(value: Any) -> datetime | None:
    text = _clean(value)
    if not text:
        return None
    parsed = parse_datetime(text.replace('Z', '+00:00'))
    if parsed is None:
        for fmt, width in (
            ('%Y-%m-%d %H:%M:%S.%f', 26),
            ('%Y-%m-%d %H:%M:%S', 19),
            ('%Y-%m-%d', 10),
        ):
            try:
                parsed = datetime.strptime(text[:width], fmt)
                break
            except ValueError:
                continue
    if parsed and settings.USE_TZ and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _event_sort_key(row: dict[str, str]) -> tuple:
    dt = _parse_dt(row.get('OPERATETIME'))
    ts = dt.timestamp() if dt else 0.0
    record_id = _clean(row.get('ID'))
    try:
        id_num = int(record_id) if record_id.isdigit() else record_id
    except (TypeError, ValueError):
        id_num = record_id
    return (ts, id_num)


def sorted_workflow_events(events: list[dict[str, str]]) -> list[dict[str, str]]:
    """Earliest OPERATETIME first — Creator row, then Manager row."""
    if not events:
        return []
    return sorted(events, key=_event_sort_key)


def operator_display(row: dict[str, str]) -> str:
    return _clean(row.get('OPERATORNAME'))


def creator_manager_create_time(
    events: list[dict[str, str]],
) -> tuple[str, str, datetime | None]:
    ordered = sorted_workflow_events(events)
    creator = operator_display(ordered[0]) if len(ordered) >= 1 else ''
    manager = operator_display(ordered[1]) if len(ordered) >= 2 else ''
    created = _parse_dt(ordered[0].get('OPERATETIME')) if ordered else None
    return creator, manager, created


def apply_workflow_roles_to_draft(
    draft: dict[str, Any],
    events: list[dict[str, str]],
    *,
    overwrite: bool = True,
) -> None:
    creator, manager, created = creator_manager_create_time(events)
    if creator and (overwrite or not _clean(draft.get('creator'))):
        draft['creator'] = creator[:256]
    if manager and (overwrite or not _clean(draft.get('manager'))):
        draft['manager'] = manager[:256]
    if created and (overwrite or not draft.get('created_at_source')):
        draft['created_at_source'] = created
        draft['last_modified_at'] = draft.get('last_modified_at') or created
        if not _clean(draft.get('last_modified')):
            draft['last_modified'] = created.isoformat()[:64]
