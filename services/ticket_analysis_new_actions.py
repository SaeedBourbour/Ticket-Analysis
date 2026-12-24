"""Actions & Logs helpers for Ticket Analysis New."""
from __future__ import annotations

import logging

from django.contrib.auth.models import AbstractBaseUser
from django.db import IntegrityError

from .models import TicketAnalysis, TicketAnalysisInteractionLog
from django.urls import reverse

from .ticket_analysis_activity import (
    INTERACTION_TYPE_LABELS,
    display_attachment_filename,
    log_activity_interaction,
)
from .ticket_analysis_constants import (
    ISM_ACTION_DESCRIPTION_STORAGE_KEY,
    ISM_ACTION_STORAGE_KEY,
    ISM_ACTION_TIME_STORAGE_KEY,
    ISM_ACTIONER_STORAGE_KEY,
    ROOT_CAUSE_TIER1_STORAGE_KEY,
    ROOT_CAUSE_TIER2_STORAGE_KEY,
    parse_action_entries,
    process_action_entries_on_save,
    process_root_cause_entries_on_save,
)
from .timezone_utils import format_jalali_datetime
from .ticket_analysis_lookup import (
    TICKET_ID_STORAGE_KEY,
    find_ticket_analysis_record,
    normalize_ticket_id,
    sync_ticket_id_column,
)
from .ticket_analysis_tagging import create_tag_ticket

logger = logging.getLogger(__name__)


def ensure_ta_record(
    ticket_id: str,
    user: AbstractBaseUser | None,
    *,
    title: str = '',
    ticket_type: str = '',
) -> TicketAnalysis:
    tid = normalize_ticket_id(ticket_id)
    if not tid:
        raise ValueError('Ticket ID is required.')
    existing = find_ticket_analysis_record(tid)
    if existing:
        sync_ticket_id_column(existing, tid)
        return existing

    column_hit = (
        TicketAnalysis.objects.filter(ticket_id__iexact=tid)
        .order_by('-updated_at')
        .first()
    )
    if column_hit:
        sync_ticket_id_column(column_hit, tid)
        return column_hit

    field_values = {TICKET_ID_STORAGE_KEY: tid}
    if title:
        field_values['operational_layer.context.ticket_title'] = title.strip()
    if ticket_type:
        field_values['operational_layer.context.ticket_type'] = ticket_type.strip().upper()

    try:
        record = TicketAnalysis.objects.create(
            ticket_id=tid,
            field_values=field_values,
            created_by=user if user and user.is_authenticated else None,
            updated_by=user if user and user.is_authenticated else None,
        )
        return record
    except IntegrityError:
        existing = (
            TicketAnalysis.objects.filter(ticket_id__iexact=tid)
            .order_by('-updated_at')
            .first()
        )
        if existing:
            sync_ticket_id_column(existing, tid)
            return existing
        retry = find_ticket_analysis_record(tid)
        if retry:
            sync_ticket_id_column(retry, tid)
            return retry
        raise


def ensure_ta_records_map(
    user: AbstractBaseUser,
    rows: list[dict],
) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if not tid:
            continue
        rec = ensure_ta_record(
            tid,
            user,
            title=row.get('title') or '',
            ticket_type=row.get('ticket_type') or '',
        )
        out[tid] = rec.pk
    return out


def append_root_cause_to_record(
    record: TicketAnalysis,
    user: AbstractBaseUser,
    category: str,
    specific_cause: str,
) -> TicketAnalysis:
    category = (category or '').strip()
    specific_cause = (specific_cause or '').strip()
    if not category or not specific_cause:
        raise ValueError('Category and specific cause are required.')

    merged = process_root_cause_entries_on_save(
        record.field_values or {},
        incoming_values={
            ROOT_CAUSE_TIER1_STORAGE_KEY: category,
            ROOT_CAUSE_TIER2_STORAGE_KEY: specific_cause,
        },
        user=user,
    )
    record.field_values = merged
    record.updated_by = user
    record.save(update_fields=['field_values', 'updated_by', 'updated_at'])
    return record


def submit_tag_for_ticket(
    user: AbstractBaseUser,
    *,
    ticket_id: str,
    major_option_id: str,
    minor_option_id: str,
    comment: str = '',
    analysis_id: str = '',
) -> tuple[dict | None, str | None]:
    row, err = create_tag_ticket(
        ticket_id=ticket_id,
        major_option_id=major_option_id,
        minor_option_id=minor_option_id,
        analysis_id=analysis_id,
        score='',
        comment=comment,
        user=user,
    )
    if err:
        return None, err
    return row, None


def log_interaction_for_record(
    user: AbstractBaseUser,
    record_id: int,
    interaction_type: str,
    *,
    description: str = '',
    escalate_to: str = '',
    attachment=None,
) -> dict | None:
    return log_activity_interaction(
        user,
        record_id,
        interaction_type,
        description=description,
        attachment=attachment,
        escalate_to=escalate_to,
    )


def _user_label(user: AbstractBaseUser | None) -> str:
    if not user or not getattr(user, 'is_authenticated', False):
        return ''
    return (user.get_full_name() or '').strip() or user.get_username() or ''


def append_ism_action_to_record(
    record: TicketAnalysis,
    user: AbstractBaseUser,
    *,
    ism_action: str,
    description: str,
    action_time: str = '',
) -> TicketAnalysis:
    action = (ism_action or '').strip()
    desc = (description or '').strip()
    if not action or not desc:
        raise ValueError('ISM Action and description are required.')

    merged = process_action_entries_on_save(
        record.field_values or {},
        incoming_values={
            ISM_ACTION_STORAGE_KEY: action,
            ISM_ACTION_DESCRIPTION_STORAGE_KEY: desc,
            ISM_ACTION_TIME_STORAGE_KEY: (action_time or '').strip(),
            ISM_ACTIONER_STORAGE_KEY: _user_label(user),
        },
        user=user,
    )
    record.field_values = merged
    record.updated_by = user
    record.save(update_fields=['field_values', 'updated_by', 'updated_at'])
    return record


def _format_history_timestamp(raw: str) -> str:
    text = (raw or '').strip()
    if not text:
        return '—'
    try:
        from django.utils.dateparse import parse_datetime
        dt = parse_datetime(text.replace('Z', '+00:00'))
        if dt:
            return format_jalali_datetime(dt) or text
    except Exception:
        pass
    return text


def build_operation_history_for_record(record: TicketAnalysis) -> list[dict]:
    items: list[dict] = []
    ticket_id = record.ticket_id or ''

    for entry in parse_action_entries(record.field_values or {}):
        items.append({
            'kind': 'ism_action',
            'ticket_id': ticket_id,
            'title': 'ISM Action',
            'label': entry.get('ism_action') or entry.get('action') or '—',
            'description': entry.get('ism_action_description') or entry.get('description') or '—',
            'actor': entry.get('ism_actioner') or entry.get('saved_by') or '—',
            'at': entry.get('ism_action_time') or entry.get('saved_at') or '',
            'at_display': _format_history_timestamp(
                entry.get('ism_action_time') or entry.get('saved_at') or ''
            ),
            'sort_key': entry.get('ism_action_time') or entry.get('saved_at') or '',
        })

    logs = (
        TicketAnalysisInteractionLog.objects.filter(analysis=record)
        .select_related('user')
        .order_by('-created_at')
    )
    for log in logs:
        actor = _user_label(log.user)
        attachment_name = ''
        attachment_url = ''
        if log.attachment:
            attachment_name = display_attachment_filename(log.attachment.name)
            try:
                attachment_url = reverse('ajax_tan_engagement_attachment', args=[log.pk])
            except Exception:
                attachment_url = ''
        items.append({
            'kind': 'interaction',
            'ticket_id': ticket_id,
            'title': INTERACTION_TYPE_LABELS.get(log.interaction_type, log.interaction_type),
            'label': INTERACTION_TYPE_LABELS.get(log.interaction_type, log.interaction_type),
            'description': (log.description or '').strip() or '—',
            'actor': actor or '—',
            'at': log.created_at.isoformat() if log.created_at else '',
            'at_display': format_jalali_datetime(log.created_at) if log.created_at else '—',
            'escalate_to': log.escalate_to or '',
            'has_attachment': bool(log.attachment),
            'attachment_name': attachment_name,
            'attachment_url': attachment_url,
            'sort_key': log.created_at.isoformat() if log.created_at else '',
        })

    items.sort(key=lambda x: x.get('sort_key') or '', reverse=True)
    return items


def build_operation_history_for_records(records: list[TicketAnalysis]) -> list[dict]:
    combined: list[dict] = []
    for record in records:
        combined.extend(build_operation_history_for_record(record))
    combined.sort(key=lambda x: (x.get('sort_key') or '', x.get('ticket_id') or ''), reverse=True)
    return combined


def build_ism_action_history_for_record(record: TicketAnalysis) -> list[dict]:
    items: list[dict] = []
    ticket_id = record.ticket_id or ''
    for entry in parse_action_entries(record.field_values or {}):
        items.append({
            'kind': 'ism_action',
            'ticket_id': ticket_id,
            'label': entry.get('ism_action') or entry.get('action') or '—',
            'description': entry.get('ism_action_description') or entry.get('description') or '—',
            'actor': entry.get('ism_actioner') or entry.get('saved_by') or '—',
            'at': entry.get('ism_action_time') or entry.get('saved_at') or '',
            'at_display': _format_history_timestamp(
                entry.get('ism_action_time') or entry.get('saved_at') or ''
            ),
            'sort_key': entry.get('ism_action_time') or entry.get('saved_at') or '',
        })
    items.sort(key=lambda x: x.get('sort_key') or '', reverse=True)
    return items


def build_ism_action_history_for_records(records: list[TicketAnalysis]) -> list[dict]:
    combined: list[dict] = []
    for record in records:
        combined.extend(build_ism_action_history_for_record(record))
    combined.sort(key=lambda x: (x.get('sort_key') or '', x.get('ticket_id') or ''), reverse=True)
    return combined
