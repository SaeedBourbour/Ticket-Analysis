"""QA dashboards for Ticket Analysis New — tagged ticket metrics."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Min, Q

from .models import (
    TagTicket,
    TicketAnalysis,
    TicketAnalysisNewPickup,
    TicketAnalysisNewSdmSnapshot,
)
from .ticket_analysis_constants import context_field_value, field_storage_key
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_sdm import user_display_name
from .ticket_analysis_new_qa_classification import (
    QA_TICKET_STATUSES,
    classify_type_of_request,
    qa_filter_options,
    ticket_type_from_source,
)
from .ticket_analysis_new_form_options import get_form_option_labels
from .ticket_analysis_new_qa_workflow import (
    ticket_passes_qa_pool_gate,
    ticket_passes_qa_workflow_gate,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config, get_ta_new_source_info
from .ticket_analysis_sdm_import import _resolve_column_name, _row_get
from .timezone_utils import app_now, app_today, coerce_to_app_local, day_end, day_start

QA_SUBTABS = (
    {'key': 'tagged', 'label': 'QA Dashboard', 'enabled': True},
    {'key': 'review', 'label': 'QA Review', 'enabled': False},
    {'key': 'reports', 'label': 'Reports', 'enabled': False},
)

QA_EXCEL_COLUMNS = [
    ('ticket_id', 'Ticket ID'),
    ('title', 'Title'),
    ('major_tag', 'Major Tag'),
    ('minor_tag', 'Minor Tag'),
    ('tag_identify', 'Tag Identify'),
    ('assignee', 'Assignee'),
    ('ticket_created_at', 'Ticket Created'),
    ('assigned_at', 'Assigned At'),
    ('tagged_at', 'Tagged At'),
    ('work_duration', 'Work Duration (Assign → Tag)'),
    ('total_duration', 'Total Duration (Create → Tag)'),
    ('work_duration_hours', 'Work Duration (hours)'),
    ('total_duration_hours', 'Total Duration (hours)'),
    ('score', 'Score'),
    ('tagged_by', 'Tagged By'),
    ('comment', 'Comment'),
    ('project_name', 'Project'),
    ('ticket_type', 'Ticket Type'),
    ('status', 'Status'),
    ('type_of_request', 'Type of Request'),
    ('source_table', 'Source Table'),
    ('qa_perform_method', 'QA Perform Method'),
]


def _sk(layer: str, subtab: str, field: str) -> str:
    return field_storage_key(layer, subtab, field)


def _parse_dt(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            return None
        dt = None
        for fmt in (
            '%Y-%m-%dT%H:%M:%S.%f',
            '%Y-%m-%dT%H:%M:%S',
            '%Y-%m-%d %H:%M:%S',
            '%Y-%m-%d %H:%M',
            '%Y-%m-%d',
            '%Y/%m/%d %H:%M:%S',
            '%Y/%m/%d',
        ):
            try:
                dt = datetime.strptime(text[:26], fmt)
                break
            except ValueError:
                continue
        if dt is None:
            try:
                dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
            except ValueError:
                return None
    return coerce_to_app_local(dt)


def _app_local(dt: datetime) -> datetime:
    """Normalize to app local clock (aware when USE_TZ=True, naive Tehran when False)."""
    loc = coerce_to_app_local(dt)
    return loc if isinstance(loc, datetime) else dt


def _ticket_created_datetime(info: dict[str, Any], analysis_create: dict[str, str], tid: str) -> datetime | None:
    raw = info.get('created_at_source')
    if raw is None:
        return _parse_dt(analysis_create.get(tid, ''))
    if isinstance(raw, datetime):
        return _app_local(raw)
    return _parse_dt(raw)


def _start_of_local_today() -> datetime:
    return day_start(app_today())


def _end_of_local_today() -> datetime:
    return day_end(app_today())


def _end_of_day(dt: datetime) -> datetime:
    loc = _app_local(dt)
    return loc.replace(hour=23, minute=59, second=59, microsecond=999999)


def _resolve_qa_ticket_period(
    period_preset: str,
    ticket_date_from: str,
    ticket_date_to: str,
) -> tuple[datetime | None, datetime | None, str, dict[str, str]]:
    """
    Ticket create window for the SFTP QA pool.
    Presets: all | today | last_week | custom
    """
    preset = (period_preset or 'all').strip().lower()
    meta = {'period_preset': preset, 'period_label': ''}
    if preset == 'custom':
        dt_from = _parse_dt(ticket_date_from)
        dt_to = _parse_dt(ticket_date_to)
        if dt_to and dt_to.hour == 0 and dt_to.minute == 0:
            dt_to = _end_of_day(dt_to)
        meta['period_label'] = 'Custom ticket create range'
        return dt_from, dt_to, preset, meta
    if preset == 'today':
        meta['period_label'] = 'Tickets created today'
        return _start_of_local_today(), _end_of_local_today(), preset, meta
    if preset in ('last_week', 'week', '7d'):
        now = coerce_to_app_local(app_now())
        start_day = (now - timedelta(days=6)).date() if isinstance(now, datetime) else app_today()
        start = day_start(start_day)
        meta['period_label'] = 'Tickets created in the last 7 days'
        return start, _end_of_local_today(), 'last_week', meta
    meta['period_label'] = 'All SFTP tickets through today'
    return None, _end_of_local_today(), 'all', meta


def _ticket_ids_in_created_range(
    batch_id: str,
    *,
    dt_from: datetime | None,
    dt_to: datetime | None,
    limit: int = 50000,
) -> set[str]:
    if not batch_id or (not dt_from and not dt_to):
        return set()
    from .models import TicketAnalysisNewImportedTicket

    qs = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id)
    if dt_from:
        qs = qs.filter(created_at_source__gte=dt_from)
    if dt_to:
        qs = qs.filter(created_at_source__lte=dt_to)
    return {
        normalize_ticket_id(tid)
        for tid in qs.values_list('ticket_id', flat=True)[:limit]
        if normalize_ticket_id(tid)
    }


def _fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return '—'
    local = coerce_to_app_local(dt)
    if not isinstance(local, datetime):
        return '—'
    return local.strftime('%Y-%m-%d %H:%M')


def _duration_between(start: datetime | None, end: datetime | None) -> tuple[str, float | None]:
    if not start or not end:
        return '—', None
    start = _app_local(start)
    end = _app_local(end)
    if end < start:
        return '—', None
    delta: timedelta = end - start
    total_seconds = int(delta.total_seconds())
    hours = total_seconds / 3600.0
    days, rem = divmod(total_seconds, 86400)
    hrs, mins = divmod(rem, 3600)
    mins //= 60
    parts = []
    if days:
        parts.append(f'{days}d')
    if hrs or (days and mins):
        parts.append(f'{hrs}h')
    if mins and days == 0:
        parts.append(f'{mins}m')
    if not parts:
        parts.append('<1m')
    return ' '.join(parts), round(hours, 2)


def _bracket_col(cols: set[str], logical_name: str) -> str | None:
    resolved = _resolve_column_name(cols, logical_name)
    if not resolved:
        return None
    return f'[{resolved}]'


def fetch_sdm_create_dates(db_alias: str, ticket_ids_by_table: dict[str, list[str]]) -> dict[str, str]:
    """Read ticket create timestamps from the active SFTP materialized batch."""
    del db_alias
    from .models import TicketAnalysisNewImportedTicket
    from .ticket_analysis_new_source import get_or_create_ta_new_config
    if not ticket_ids_by_table:
        return {}
    ids = {
        normalize_ticket_id(ticket_id)
        for ticket_ids in ticket_ids_by_table.values()
        for ticket_id in ticket_ids
        if normalize_ticket_id(ticket_id)
    }
    batch = get_or_create_ta_new_config().active_batch_id
    if not ids or not batch:
        return {}
    return {
        ticket_id: value.isoformat()
        for ticket_id, value in TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch,
            ticket_id__in=ids,
            created_at_source__isnull=False,
        ).values_list('ticket_id', 'created_at_source')
    }



def _analysis_create_dates(ticket_ids: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    if not ticket_ids:
        return out
    qs = TicketAnalysis.objects.filter(ticket_id__in=ticket_ids).only('ticket_id', 'field_values')
    for rec in qs:
        tid = normalize_ticket_id(rec.ticket_id or '')
        if not tid:
            continue
        val = context_field_value(rec.field_values, 'create_date', '')
        if not val:
            val = (rec.field_values or {}).get(_sk('operational_layer', 'context', 'create_date'), '')
        if val:
            out[tid] = str(val).strip()
    return out


def _pickup_times(ticket_ids: list[str]) -> dict[str, datetime]:
    """Earliest pickup time per ticket."""
    out: dict[str, datetime] = {}
    if not ticket_ids:
        return out
    rows = (
        TicketAnalysisNewPickup.objects.filter(ticket_id__in=ticket_ids)
        .values('ticket_id')
        .annotate(first_pick=Min('picked_at'))
    )
    for row in rows:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if tid and row.get('first_pick'):
            out[tid] = row['first_pick']
    return out


def _pickup_assignees(ticket_ids: list[str]) -> dict[str, str]:
    """Active assignee per ticket, else most recent pickup."""
    out: dict[str, str] = {}
    if not ticket_ids:
        return out
    active = (
        TicketAnalysisNewPickup.objects.filter(
            ticket_id__in=ticket_ids,
            status=TicketAnalysisNewPickup.STATUS_ACTIVE,
        )
        .select_related('assigned_user')
    )
    for pickup in active:
        tid = normalize_ticket_id(pickup.ticket_id or '')
        if tid:
            out[tid] = user_display_name(pickup.assigned_user)
    missing = [tid for tid in ticket_ids if tid not in out]
    if missing:
        pickups = (
            TicketAnalysisNewPickup.objects.filter(ticket_id__in=missing)
            .select_related('assigned_user')
            .order_by('ticket_id', '-picked_at')
        )
        seen: set[str] = set()
        for pickup in pickups:
            tid = normalize_ticket_id(pickup.ticket_id or '')
            if tid and tid not in seen:
                seen.add(tid)
                out[tid] = user_display_name(pickup.assigned_user)
    return out


def _parse_status_list(raw: str) -> list[str]:
    allowed = {s.casefold(): s for s in QA_TICKET_STATUSES}
    if not (raw or '').strip():
        return []
    out: list[str] = []
    for part in raw.replace(';', ',').split(','):
        key = part.strip().casefold()
        if key in allowed and allowed[key] not in out:
            out.append(allowed[key])
    return out


def _workflow_events_by_process(
    batch_id: str,
    process_ids: set[str] | None = None,
) -> dict[str, list[dict[str, str]]]:
    from .models import TicketAnalysisNewWorkflowEvent

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    if not batch_id:
        return grouped
    qs = TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=batch_id).only(
        'process_id',
        'perform_method',
        'operation_time',
        'workitem_name',
        'next_step',
        'assign_to_raw',
        'assign_to_display',
        'operator_name',
        'memo',
    )

    def _event_row(ev: TicketAnalysisNewWorkflowEvent) -> dict[str, str]:
        return {
            'PERFORMMETHOD': ev.perform_method or '',
            'OPERATETIME': ev.operation_time.isoformat() if ev.operation_time else '',
            'WORKITEMNAME': ev.workitem_name or '',
            'NEXTSTEP': ev.next_step or '',
            'ASSIGNTO': ev.assign_to_raw or '',
            'assign_to_display': ev.assign_to_display or '',
            'OPERATORNAME': ev.operator_name or '',
            'MEMO': ev.memo or '',
        }
    if process_ids is not None:
        if not process_ids:
            return grouped
        pid_list = list(process_ids)
        chunk = 4000
        for start in range(0, len(pid_list), chunk):
            part = pid_list[start:start + chunk]
            for ev in qs.filter(process_id__in=part).iterator(chunk_size=1000):
                pid = (ev.process_id or '').strip()
                if not pid:
                    continue
                grouped[pid].append(_event_row(ev))
        return grouped
    for ev in qs.iterator(chunk_size=1000):
        pid = (ev.process_id or '').strip()
        if not pid:
            continue
        grouped[pid].append(_event_row(ev))
    return grouped


def _build_qa_eligible_tickets(
    batch_id: str,
    events_by_process: dict[str, list[dict[str, str]]],
    *,
    ticket_qs,
) -> dict[str, dict[str, Any]]:
    """SFTP-imported tickets in the QA pool (Completed or Running past REQUESTANALYZE)."""
    form_options = get_form_option_labels(batch_id=batch_id)
    eligible: dict[str, dict[str, Any]] = {}
    if not batch_id:
        return eligible

    for ticket in ticket_qs.iterator(chunk_size=500):
        tid = normalize_ticket_id(ticket.ticket_id)
        if not tid:
            continue
        pid = (ticket.process_id or '').strip()
        wf_events = events_by_process.get(pid, []) if pid else []
        if not ticket_passes_qa_pool_gate(ticket.status_bucket or 'Running', wf_events):
            continue
        ttype = ticket_type_from_source(
            source_table=ticket.source_table,
            ticket_id=tid,
            fallback=ticket.ticket_type,
        )
        is_pmr = ttype == 'PMR' or 'TBL_WFPMR_DATASOURCE' in (ticket.source_table or '').upper()
        perform_disp = ''
        if is_pmr:
            ok, perform_disp = ticket_passes_qa_workflow_gate(
                ticket_type=ttype,
                source_table=ticket.source_table,
                process_id=ticket.process_id,
                events_by_process=events_by_process,
            )
            if not ok:
                continue

        eligible[tid] = {
            'ticket_id': tid,
            'process_id': ticket.process_id,
            'title': ticket.title,
            'project_name': ticket.project_name,
            'ticket_type': ttype,
            'status': ticket.status_bucket or 'Running',
            'type_of_request': classify_type_of_request(
                ttype, ticket.request_type, form_options=form_options,
            ),
            'source_table': ticket.source_table or '',
            'qa_perform_method': perform_disp,
            'created_at_source': ticket.created_at_source,
        }
    return eligible


def _load_imported_meta(ticket_ids: list[str]) -> dict[str, dict[str, Any]]:
    from .models import TicketAnalysisNewImportedTicket

    batch = get_or_create_ta_new_config().active_batch_id or ''
    if not batch or not ticket_ids:
        return {}
    form_options = get_form_option_labels(batch_id=batch)
    out: dict[str, dict[str, Any]] = {}
    for item in TicketAnalysisNewImportedTicket.objects.filter(
        batch_id=batch,
        ticket_id__in=ticket_ids,
    ).only('ticket_id', 'ticket_type', 'status_bucket', 'request_type', 'source_table'):
        ttype = ticket_type_from_source(
            source_table=item.source_table,
            ticket_id=item.ticket_id,
            fallback=item.ticket_type,
        )
        out[item.ticket_id] = {
            'ticket_type': ttype,
            'status': item.status_bucket or 'Running',
            'type_of_request': classify_type_of_request(
                ttype,
                item.request_type,
                form_options=form_options,
            ),
            'source_table': item.source_table or '',
        }
    return out


def build_tagged_tickets_dashboard(
    *,
    search: str = '',
    ticket_id: str = '',
    major_option_id: str = '',
    minor_option_id: str = '',
    date_from: str = '',
    date_to: str = '',
    ticket_date_from: str = '',
    ticket_date_to: str = '',
    period_preset: str = 'all',
    status: str = '',
    ticket_type: str = '',
    type_of_request: str = '',
) -> dict[str, Any]:
    qs = TagTicket.objects.select_related('major_option', 'minor_option', 'created_by').order_by('-created_at')
    tid_exact = normalize_ticket_id(ticket_id or '')
    if tid_exact:
        from .ticket_analysis_lookup import find_ticket_analysis_record

        match = Q(ticket_id__iexact=tid_exact)
        analysis = find_ticket_analysis_record(tid_exact)
        if analysis is not None:
            match |= Q(analysis_id=analysis.pk, ticket_id="")
        qs = qs.filter(match)
    needle = (search or '').strip()
    if needle and not tid_exact:
        qs = qs.filter(
            Q(ticket_id__icontains=needle)
            | Q(major_tag__icontains=needle)
            | Q(minor_tag__icontains=needle)
            | Q(comment__icontains=needle)
            | Q(tag_identify__icontains=needle)
        )
    if major_option_id:
        try:
            qs = qs.filter(major_option_id=int(major_option_id))
        except (TypeError, ValueError):
            pass
    if minor_option_id:
        try:
            qs = qs.filter(minor_option_id=int(minor_option_id))
        except (TypeError, ValueError):
            pass

    dt_from = _parse_dt(date_from)
    dt_to = _parse_dt(date_to)
    if dt_to and dt_to.hour == 0 and dt_to.minute == 0:
        dt_to = _end_of_day(dt_to)

    if tid_exact:
        # Workflow tags are filtered by tag date, even without an imported creation date.
        ticket_dt_from = ticket_dt_to = None
        period_key = 'all'
        period_meta = {'period_preset': 'all', 'period_label': 'Ticket tags'}
    else:
        ticket_dt_from, ticket_dt_to, period_key, period_meta = _resolve_qa_ticket_period(
            period_preset,
            ticket_date_from,
            ticket_date_to,
        )

    if dt_from:
        qs = qs.filter(created_at__gte=dt_from)
    if dt_to:
        qs = qs.filter(created_at__lte=dt_to)

    tags = list(qs[:3000])
    has_tag_type_filter = bool(major_option_id or minor_option_id)
    if tid_exact:
        # Workflow Tag Details shows saved tags regardless of QA phase eligibility.
        eligible = {tid_exact: {}} if tags else {}
    else:
        batch_id = get_or_create_ta_new_config().active_batch_id or ''
        tag_ticket_ids = {
            normalize_ticket_id(tag.ticket_id or '')
            for tag in tags
            if normalize_ticket_id(tag.ticket_id or '')
        }
        tag_date_filter = bool(dt_from or dt_to)

        from .models import TicketAnalysisNewImportedTicket

        imported_qs = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id)
        if ticket_dt_from:
            imported_qs = imported_qs.filter(created_at_source__gte=ticket_dt_from)
        if ticket_dt_to:
            imported_qs = imported_qs.filter(
                Q(created_at_source__lte=ticket_dt_to) | Q(created_at_source__isnull=True),
            )
        if needle:
            ticket_needle = Q(ticket_id__icontains=needle) | Q(title__icontains=needle)
            if tag_ticket_ids:
                ticket_needle = ticket_needle | Q(ticket_id__in=list(tag_ticket_ids)[:50000])
            imported_qs = imported_qs.filter(ticket_needle)
        process_ids = {
            (t.process_id or '').strip()
            for t in imported_qs.only('process_id').iterator(chunk_size=2000)
            if (t.process_id or '').strip()
        }
        events_by_process = _workflow_events_by_process(batch_id, process_ids)
        eligible = _build_qa_eligible_tickets(
            batch_id,
            events_by_process,
            ticket_qs=imported_qs,
        )

    eligible_ids = sorted(eligible.keys())
    pickup_times = _pickup_times(eligible_ids)
    pickup_assignees = _pickup_assignees(eligible_ids)
    analysis_create = _analysis_create_dates(eligible_ids)

    tags_by_ticket: dict[str, list] = defaultdict(list)
    for tag in tags:
        tid = tid_exact or normalize_ticket_id(tag.ticket_id or '')
        if tid in eligible:
            tags_by_ticket[tid].append(tag)

    status_filter = _parse_status_list(status)
    ticket_type_filter = (ticket_type or '').strip().upper()
    type_of_request_filter = (type_of_request or '').strip()

    rows: list[dict[str, Any]] = []
    work_hours: list[float] = []
    total_hours: list[float] = []

    def _append_row(*, tid: str, info: dict[str, Any], tag) -> None:
        row_ticket_type = info.get('ticket_type') or '—'
        row_status = info.get('status') or 'Running'
        row_type_of_request = info.get('type_of_request') or '—'
        row_source_table = info.get('source_table') or ''
        ticket_created_dt = _ticket_created_datetime(info, analysis_create, tid)
        if ticket_dt_from:
            if not ticket_created_dt or _app_local(ticket_created_dt) < _app_local(ticket_dt_from):
                return
        if ticket_dt_to:
            if not ticket_created_dt or _app_local(ticket_created_dt) > _app_local(ticket_dt_to):
                return
        if status_filter and row_status not in status_filter:
            return
        if ticket_type_filter and row_ticket_type.upper() != ticket_type_filter:
            return
        if type_of_request_filter and row_type_of_request != type_of_request_filter:
            return
        assigned_dt = pickup_times.get(tid)
        tagged_dt = tag.created_at if tag else None
        work_label, work_h = _duration_between(assigned_dt, tagged_dt)
        total_label, total_h = _duration_between(
            _app_local(ticket_created_dt) if ticket_created_dt else None,
            tagged_dt,
        )
        if tag and work_h is not None:
            work_hours.append(work_h)
        if tag and total_h is not None:
            total_hours.append(total_h)
        rows.append({
            'tag_id': tag.tag_id if tag else '',
            'tag_identify': tag.tag_identify if tag else '',
            'ticket_id': tid,
            'title': info.get('title') or '—',
            'major_tag': tag.major_tag if tag else '—',
            'minor_tag': tag.minor_tag if tag else '—',
            'major_option_id': tag.major_option_id if tag else '',
            'minor_option_id': tag.minor_option_id if tag else '',
            'assignee': pickup_assignees.get(tid, '—'),
            'ticket_created_at': _fmt_dt(ticket_created_dt),
            'ticket_created_at_iso': ticket_created_dt.isoformat() if ticket_created_dt else '',
            'assigned_at': _fmt_dt(assigned_dt),
            'assigned_at_iso': assigned_dt.isoformat() if assigned_dt else '',
            'tagged_at': _fmt_dt(tagged_dt) if tag else '—',
            'tagged_at_iso': tagged_dt.isoformat() if tagged_dt else '',
            'work_duration': work_label if tag else '—',
            'total_duration': total_label if tag else '—',
            'work_duration_hours': work_h if tag and work_h is not None else '',
            'total_duration_hours': total_h if tag and total_h is not None else '',
            'score': tag.score if tag and tag.score is not None else '',
            'tagged_by': user_display_name(tag.created_by) if tag and tag.created_by else '—',
            'comment': tag.comment if tag else '',
            'project_name': info.get('project_name') or '—',
            'ticket_type': row_ticket_type,
            'status': row_status,
            'type_of_request': row_type_of_request,
            'source_table': row_source_table,
            'qa_perform_method': info.get('qa_perform_method') or '—',
        })

    for tid, info in eligible.items():
        ticket_tags = tags_by_ticket.get(tid, [])
        if ticket_tags:
            for tag in ticket_tags:
                if dt_from and tag.created_at < dt_from:
                    continue
                if dt_to and tag.created_at > dt_to:
                    continue
                _append_row(tid=tid, info=info, tag=tag)
        if not ticket_tags and not has_tag_type_filter:
            _append_row(tid=tid, info=info, tag=None)

    def _avg(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 2) if values else None

    rows_with_tag = sum(1 for row in rows if row.get('tag_id'))
    unique_row_tickets = len({row['ticket_id'] for row in rows})

    return {
        'rows': rows,
        'total': len(rows),
        'summary': {
            'row_count': len(rows),
            'tagged_count': rows_with_tag,
            'untagged_rows': len(rows) - rows_with_tag,
            'unique_tickets': unique_row_tickets,
            'qa_eligible_tickets': len(eligible_ids),
            'avg_work_hours': _avg(work_hours),
            'avg_total_hours': _avg(total_hours),
        },
        'period': {
            **period_meta,
            'ticket_date_from': ticket_dt_from.isoformat() if ticket_dt_from else '',
            'ticket_date_to': ticket_dt_to.isoformat() if ticket_dt_to else '',
        },
        'search': needle,
        'ticket_id': tid_exact,
        'major_option_id': major_option_id,
        'minor_option_id': minor_option_id,
        'date_from': date_from,
        'date_to': date_to,
        'ticket_date_from': ticket_date_from,
        'ticket_date_to': ticket_date_to,
        'period_preset': period_key,
        'status': status,
        'ticket_type': ticket_type,
        'type_of_request': type_of_request,
        'filter_options': {} if tid_exact else qa_filter_options(),
    }


def build_tagged_tickets_excel_bytes(rows: list[dict[str, Any]]) -> bytes:
    from .dashboard_excel_export import build_workbook_bytes

    sheet_rows = []
    for row in rows:
        sheet_rows.append([row.get(key, '') for key, _label in QA_EXCEL_COLUMNS])
    headers = [label for _key, label in QA_EXCEL_COLUMNS]
    return build_workbook_bytes([
        {
            'title': 'Tagged Tickets QA',
            'headers': headers,
            'rows': sheet_rows,
        },
    ])
