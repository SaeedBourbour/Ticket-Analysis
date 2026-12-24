"""QA ticket classification: status, ticket type (datasource), Type of Request."""
from __future__ import annotations

import re
from typing import Any

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_form_options import get_form_option_labels, _is_option_id
from .ticket_analysis_sdm_import import _cell

QA_TICKET_STATUSES = ('Running', 'Completed', 'Aborted')

# Datasource table stem → ticket type (QA display)
SOURCE_TABLE_TO_TICKET_TYPE: dict[str, str] = {
    'TBL_WFNR_DATASOURCE': 'NR',
    'TBL_WFNSI_DATASOURCE': 'NSI',
    'TBL_WFVDI_DATASOURCE': 'VDI',
    'TBL_WFVMR_DATASOURCE': 'VMR',
    'TBL_WFPMR_DATASOURCE': 'PMR',
    'TBL_WFPSR_DATASOURCE': 'PSR',
    'TBL_WFOSR_DATASOURCE': 'OSR',
    'TBL_WFOPS_DATASOURCE': 'OPS',
}

QA_TYPE_OF_REQUEST_BY_TICKET_TYPE: dict[str, tuple[str, ...]] = {
    'NR': (
        'Create Or Remove Network Access From Server To Server',
        'Create Or Remove Network Access From Tarigh',
        'Create Or Remove Local Publish',
        'Create Or Remove Internet Publish',
        'Add or Release Zoning',
        'Default Policy',
        'Outbound Access',
    ),
    'VMR': (
        'VM Allocation',
        'VM Release',
        'VM Modification',
        'VM OS Upgrade',
    ),
    'PSR': (
        'Rack Reservation_Colocation',
        'Physical Server',
        'Physical Server Modification',
        'Power Off And Release Server_Dismantle',
        'Installing Network Equipment Or Portplan Modification',
        'Network Equipment Power Off And Reinstallation',
        'Device Transfer',
        'Increase Physical Storage',
    ),
}

# (canonical label, substring aliases in normalized raw text)
_REQUEST_TYPE_ALIASES: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    'NR': [
        (
            'Create Or Remove Network Access From Server To Server',
            ('server to server', 'server-to-server', 'network access from server'),
        ),
        (
            'Create Or Remove Network Access From Tarigh',
            ('tarigh', 'dongle', 'network access from dongle'),
        ),
        ('Create Or Remove Local Publish', ('local publish',)),
        ('Create Or Remove Internet Publish', ('internet publish',)),
        ('Add or Release Zoning', ('zoning', 'release zoning', 'add or release zoning')),
        ('Default Policy', ('default policy',)),
        ('Outbound Access', ('outbound access', 'outbound')),
    ],
    'VMR': [
        ('VM Allocation', ('vm allocation', 'allocation')),
        ('VM Release', ('vm release', 'release vm', 'vm relase')),
        ('VM Modification', ('vm modification', 'modification', 'vm modi')),
        ('VM OS Upgrade', ('os upgrade', 'vm os upgrade', 'operating system upgrade')),
    ],
    'PSR': [
        ('Rack Reservation_Colocation', ('rack reservation', 'colocation', 'rack reservation_colocation')),
        ('Physical Server', ('physical server',)),
        ('Physical Server Modification', ('physical server modification',)),
        (
            'Power Off And Release Server_Dismantle',
            ('power off', 'release server', 'dismantle', 'power off and release'),
        ),
        (
            'Installing Network Equipment Or Portplan Modification',
            ('installing network equipment', 'portplan modification', 'port plan'),
        ),
        (
            'Network Equipment Power Off And Reinstallation',
            ('network equipment power off', 'reinstallation'),
        ),
        ('Device Transfer', ('device transfer',)),
        ('Increase Physical Storage', ('increase physical storage', 'physical storage')),
    ],
}

_NORM_RE = re.compile(r'[^a-z0-9]+')


def _normalize_match_text(value: str) -> str:
    text = _cell(value).casefold()
    return _NORM_RE.sub(' ', text).strip()


def ticket_type_from_source(*, source_table: str = '', ticket_id: str = '', fallback: str = '') -> str:
    from .ticket_analysis_new_datasource_registry import ticket_type_from_source_table

    table = (source_table or '').strip().upper()
    for stem, ttype in SOURCE_TABLE_TO_TICKET_TYPE.items():
        if stem in table:
            return ttype
    dynamic = ticket_type_from_source_table(source_table, ticket_id=ticket_id, fallback=fallback)
    if dynamic:
        return dynamic
    parts = normalize_ticket_id(ticket_id).split('-')
    if len(parts) > 2:
        code = parts[1].upper()
        return 'OPS' if code == 'OCP' else code
    return (fallback or '').strip().upper()


def resolve_request_raw_label(raw: Any, form_options: dict[str, str] | None) -> str:
    text = _cell(raw)
    if not text:
        return ''
    options = form_options or {}
    if text in options:
        return options[text]
    if _is_option_id(text) and text in options:
        return options[text]
    return text


def classify_type_of_request(
    ticket_type: str,
    raw_request: Any,
    *,
    form_options: dict[str, str] | None = None,
) -> str:
    """Map imported request cell to QA Type of Request label for NR / VMR / PSR."""
    ttype = (ticket_type or '').strip().upper()
    allowed = QA_TYPE_OF_REQUEST_BY_TICKET_TYPE.get(ttype)
    if not allowed:
        label = resolve_request_raw_label(raw_request, form_options)
        return label or '—'

    resolved = resolve_request_raw_label(raw_request, form_options)
    if not resolved:
        return '—'

    norm = _normalize_match_text(resolved)
    allowed_norm = {_normalize_match_text(c): c for c in allowed}

    if norm in allowed_norm:
        return allowed_norm[norm]

    for canonical, aliases in _REQUEST_TYPE_ALIASES.get(ttype, []):
        if _normalize_match_text(canonical) == norm:
            return canonical
        for alias in aliases:
            if alias in norm or norm in alias:
                return canonical

    for canonical in allowed:
        cn = _normalize_match_text(canonical)
        if cn in norm or norm in cn:
            return canonical

    return resolved


def qa_filter_options() -> dict[str, Any]:
    return {
        'statuses': list(QA_TICKET_STATUSES),
        'ticket_types': sorted(QA_TYPE_OF_REQUEST_BY_TICKET_TYPE.keys()),
        'type_of_request_by_ticket_type': {
            k: list(v) for k, v in QA_TYPE_OF_REQUEST_BY_TICKET_TYPE.items()
        },
    }
