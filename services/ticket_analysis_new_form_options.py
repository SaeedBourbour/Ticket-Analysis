"""Resolve SDM dropdown option IDs to labels for Ticket Analysis New."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from django.core.cache import cache

from .ticket_analysis_new_project import normalize_project_display
from .ticket_analysis_sdm_import import _cell

SDM_ERROR_MARKERS = ('SDM Internal Error', 'No node is selected')
_OPTION_ID_RE = re.compile(r'^\d{4,}$')


def _is_option_id(value: str) -> bool:
    text = _cell(value)
    return bool(text and _OPTION_ID_RE.match(text))


def _looks_like_bad_project_raw(value: str) -> bool:
    text = _cell(value)
    if not text:
        return True
    if any(marker in text for marker in SDM_ERROR_MARKERS):
        return True
    if text.startswith('"') and text.endswith('"') and 'Error' in text:
        return True
    return False


def clear_form_option_cache(batch_id: str = '') -> None:
    if batch_id:
        cache.delete(f'tan:form_options:{batch_id}')
    cache.delete('tan:form_options:active')


@lru_cache(maxsize=4)
def _load_form_options_from_db(batch_id: str) -> dict[str, str]:
    from .models import TicketAnalysisNewRawRow
    from .ticket_analysis_new_relational import iter_payloads, use_relational_storage

    options: dict[str, str] = {}
    if not batch_id:
        return options
    if use_relational_storage():
        try:
            for payload in iter_payloads('TBL_FORMCONF_OPTIONS'):
                option_id = _cell(payload.get('ID'))
                label = _cell(payload.get('OPTIONLABEL'))
                if option_id and label:
                    options[option_id] = label
            if options:
                return options
        except Exception:
            pass
    qs = TicketAnalysisNewRawRow.objects.filter(
        batch_id=batch_id,
        source_name='TBL_FORMCONF_OPTIONS',
    ).only('payload')
    for row in qs.iterator(chunk_size=2000):
        payload = row.payload or {}
        option_id = _cell(payload.get('ID'))
        label = _cell(payload.get('OPTIONLABEL'))
        if option_id and label:
            options[option_id] = label
    return options


def get_form_option_labels(*, batch_id: str | None = None) -> dict[str, str]:
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    batch = (batch_id or get_or_create_ta_new_config().active_batch_id or '').strip()
    if not batch:
        return {}
    cache_key = f'tan:form_options:{batch}'
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached
    options = _load_form_options_from_db(batch)
    cache.set(cache_key, options, timeout=6 * 3600)
    return options


def resolve_project_raw_value(
    raw: Any,
    form_options: dict[str, str] | None,
    *,
    title: str = '',
) -> str:
    """Turn WF project cell (free text or option id) into a display-ready project name."""
    text = _cell(raw)
    if not text or _looks_like_bad_project_raw(text):
        return ''
    if form_options and text in form_options:
        text = form_options[text]
    elif _is_option_id(text):
        mapped = (form_options or {}).get(text, '')
        if not mapped:
            return ''
        text = mapped
    display = normalize_project_display(text, title)
    return '' if display == '—' else display


def pick_project_from_wf_row(
    row: dict[str, str],
    column_names: tuple[str, ...],
    form_options: dict[str, str],
    *,
    title: str = '',
) -> str:
    for name in column_names:
        resolved = resolve_project_raw_value(row.get(name), form_options, title=title)
        if resolved:
            return resolved[:500]
    return ''


def display_project_name(
    project_name: str | None,
    *,
    title: str = '',
    batch_id: str | None = None,
) -> str:
    """UI read path — map stored option ids and normalize display."""
    raw = _cell(project_name)
    if not raw:
        return '—'
    options = get_form_option_labels(batch_id=batch_id)
    resolved = resolve_project_raw_value(raw, options, title=title)
    return resolved or '—'
