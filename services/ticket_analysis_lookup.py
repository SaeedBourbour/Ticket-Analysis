"""Reliable Ticket Analysis record lookup (SQL Server / bulk-import safe)."""
import logging
import re
import unicodedata

from django.core.cache import cache
from django.db import connection

from .models import TicketAnalysis
from .ticket_analysis_constants import field_storage_key, normalize_field_values

logger = logging.getLogger(__name__)

_LOOKUP_CACHE_PREFIX = 'ta:tid_lookup:v2:'
_LOOKUP_HIT_TTL = 600
_LOOKUP_MISS_TTL = 120
_LOOKUP_MISS = '__miss__'

TICKET_ID_STORAGE_KEY = field_storage_key('operational_layer', 'context', 'ticket_id')
LEGACY_TICKET_ID_KEYS = (
    TICKET_ID_STORAGE_KEY,
    'general.ticket_id',
    'operational_layer.context.ticket_id',
)


def normalize_ticket_id(value):
    """Normalize pasted ticket ids (unicode dashes, NBSP, extra spaces)."""
    s = unicodedata.normalize('NFKC', (value or '').strip())
    replacements = {
        '\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '-',
        '\u2014': '-', '\u2212': '-', '\u00a0': ' ', '\u200b': '', '\ufeff': '',
    }
    for src, dst in replacements.items():
        s = s.replace(src, dst)
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def ticket_id_from_record(record):
    """Best ticket id for a record from column + JSON (+ legacy keys)."""
    if not record:
        return ''
    col = normalize_ticket_id(record.ticket_id)
    if col:
        return col
    fv = normalize_field_values(record.field_values or {})
    for key in LEGACY_TICKET_ID_KEYS:
        val = normalize_ticket_id(fv.get(key))
        if val:
            return val
    return normalize_ticket_id(record.code_project)


def sync_ticket_id_column(record, ticket_id=''):
    """Persist ticket_id column from lookup / JSON when missing or mismatched."""
    if not record or not record.pk:
        return
    tid = normalize_ticket_id(ticket_id) or ticket_id_from_record(record)
    if not tid:
        return
    current = normalize_ticket_id(record.ticket_id)
    if current.lower() == tid.lower():
        return
    record.ticket_id = tid
    record.save(update_fields=['ticket_id'])


def _record_matches_ticket(record, normalized_needle):
    if not record or not normalized_needle:
        return False
    candidates = [
        normalize_ticket_id(record.ticket_id),
        normalize_ticket_id(record.code_project),
    ]
    fv = normalize_field_values(record.field_values or {})
    for key in LEGACY_TICKET_ID_KEYS:
        candidates.append(normalize_ticket_id(fv.get(key)))
    needle = normalized_needle.lower()
    return any(c and c.lower() == needle for c in candidates)


def _find_by_column(normalized_id):
    return (
        TicketAnalysis.objects.filter(ticket_id__iexact=normalized_id)
        .order_by('-updated_at')
        .first()
    )


def _find_by_json_orm(normalized_id):
    try:
        return (
            TicketAnalysis.objects.filter(
                **{f'field_values__{TICKET_ID_STORAGE_KEY}__iexact': normalized_id},
            )
            .order_by('-updated_at')
            .first()
        )
    except Exception as exc:
        logger.debug('JSON ORM ticket lookup failed: %s', exc)
        return None


def _find_by_sql_server_json(normalized_id):
    if connection.vendor != 'microsoft':
        return None
    json_key = TICKET_ID_STORAGE_KEY.replace('"', '""')
    sql = f"""
        SELECT TOP 1 id
        FROM ticket_analysis
        WHERE LOWER(LTRIM(RTRIM(ISNULL(ticket_id, '')))) = LOWER(%s)
           OR LOWER(LTRIM(RTRIM(ISNULL(code_project, '')))) = LOWER(%s)
           OR LOWER(LTRIM(RTRIM(ISNULL(
                JSON_VALUE(CAST(field_values AS NVARCHAR(MAX)), '$."{json_key}"'),
                '')))) = LOWER(%s)
        ORDER BY updated_at DESC
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, [normalized_id, normalized_id, normalized_id])
            row = cursor.fetchone()
        if not row:
            return None
        return TicketAnalysis.objects.filter(pk=row[0]).first()
    except Exception as exc:
        logger.warning('SQL JSON ticket lookup failed for %r: %s', normalized_id, exc)
        return None


def _lookup_cache_key(normalized_id: str) -> str:
    return f'{_LOOKUP_CACHE_PREFIX}{normalized_id.lower()}'


def _record_from_cache_pk(pk) -> TicketAnalysis | None:
    try:
        return TicketAnalysis.objects.filter(pk=int(pk)).first()
    except (TypeError, ValueError):
        return None


def lookup_ta_record_ids_map(ticket_ids: list[str]) -> dict[str, int]:
    """Batch lookup TicketAnalysis pk by ticket_id column (no JSON scan)."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in ticket_ids or []:
        tid = normalize_ticket_id(raw)
        if tid and tid not in seen:
            seen.add(tid)
            normalized.append(tid)
    if not normalized:
        return {}

    out: dict[str, int] = {}
    chunk_size = 200
    for start in range(0, len(normalized), chunk_size):
        chunk = normalized[start:start + chunk_size]
        for tid_col, pk in TicketAnalysis.objects.filter(ticket_id__in=chunk).values_list('ticket_id', 'pk'):
            tid = normalize_ticket_id(tid_col)
            if tid and tid not in out:
                out[tid] = int(pk)

    for tid in normalized:
        if tid in out:
            continue
        pk = (
            TicketAnalysis.objects.filter(ticket_id__iexact=tid)
            .order_by('-updated_at')
            .values_list('pk', flat=True)
            .first()
        )
        if pk:
            out[tid] = int(pk)
    return out


def find_ticket_analysis_record(ticket_id):
    """
    Find TicketAnalysis by ticket id using indexed column / JSON lookups.
    Returns None when not found. Full-table scan removed for performance.
    """
    normalized = normalize_ticket_id(ticket_id)
    if not normalized:
        return None

    cache_key = _lookup_cache_key(normalized)
    cached = cache.get(cache_key)
    if cached == _LOOKUP_MISS:
        return None
    if cached:
        record = _record_from_cache_pk(cached)
        if record and _record_matches_ticket(record, normalized):
            return record
        cache.delete(cache_key)

    strategies = (
        _find_by_column,
        _find_by_json_orm,
        _find_by_sql_server_json,
    )
    seen_ids = set()
    for strategy in strategies:
        record = strategy(normalized)
        if not record or record.pk in seen_ids:
            continue
        seen_ids.add(record.pk)
        if _record_matches_ticket(record, normalized):
            sync_ticket_id_column(record, normalized)
            cache.set(cache_key, record.pk, timeout=_LOOKUP_HIT_TTL)
            return record

    cache.set(cache_key, _LOOKUP_MISS, timeout=_LOOKUP_MISS_TTL)
    logger.debug('Ticket Analysis record not found for ticket_id=%r', normalized)
    return None


def invalidate_ticket_lookup_cache(ticket_id: str = '') -> None:
    normalized = normalize_ticket_id(ticket_id)
    if normalized:
        cache.delete(_lookup_cache_key(normalized))
        return
    # Best-effort bust when ticket id unknown (save/import paths).
    try:
        if hasattr(cache, 'delete_pattern'):
            cache.delete_pattern(f'{_LOOKUP_CACHE_PREFIX}*')
    except Exception:
        pass


def _ticket_search_hit(record, ticket_id=''):
    from .ticket_analysis_constants import (
        TICKET_TYPE_STORAGE_KEY,
        normalize_field_values,
        parse_ticket_type_from_ticket_id,
    )

    tid = normalize_ticket_id(ticket_id) or ticket_id_from_record(record)
    if not tid:
        return None
    fv = normalize_field_values(record.field_values or {})
    title = (fv.get('operational_layer.context.ticket_title') or '').strip()
    ticket_type = (
        parse_ticket_type_from_ticket_id(tid)
        or (fv.get(TICKET_TYPE_STORAGE_KEY) or '').strip().upper()
    )
    return {
        'record_id': record.pk,
        'ticket_id': tid,
        'ticket_type': ticket_type or 'Other',
        'ticket_title': title,
        'code_project': (record.code_project or '').strip(),
        'updated_at': record.updated_at.isoformat() if record.updated_at else '',
    }


def search_ticket_analysis_by_ticket_id(query, limit=40):
    """Partial ticket-id search for Open-by-Ticket-ID picker."""
    normalized = normalize_ticket_id(query)
    if not normalized or len(normalized) < 2:
        return []

    needle = normalized.lower()
    seen = set()
    hits = []
    cap = max(int(limit or 40), 1)

    def _append(record, tid=''):
        hit = _ticket_search_hit(record, tid)
        if not hit:
            return
        key = hit['ticket_id'].lower()
        if key in seen or needle not in key:
            return
        seen.add(key)
        hits.append(hit)

    column_qs = (
        TicketAnalysis.objects.filter(ticket_id__icontains=normalized)
        .exclude(ticket_id='')
        .order_by('-updated_at')[: cap * 2]
    )
    for record in column_qs:
        _append(record)
        if len(hits) >= cap:
            return hits[:cap]

    exclude_ids = [hit['record_id'] for hit in hits]
    json_qs = (
        TicketAnalysis.objects.filter(field_values__icontains=normalized)
        .exclude(pk__in=exclude_ids)
        .order_by('-updated_at')[: cap * 2]
    )
    for record in json_qs:
        _append(record, ticket_id_from_record(record))
        if len(hits) >= cap:
            break

    return hits[:cap]


def search_ticket_analysis_recent_ticket_ids(limit=20):
    """Recent saved analyses that have a ticket id (empty search suggestions)."""
    cap = max(int(limit or 20), 1)
    hits = []
    seen = set()
    qs = (
        TicketAnalysis.objects.exclude(ticket_id='')
        .order_by('-updated_at')[: cap * 3]
    )
    for record in qs:
        hit = _ticket_search_hit(record)
        if not hit:
            continue
        key = hit['ticket_id'].lower()
        if key in seen:
            continue
        seen.add(key)
        hits.append(hit)
        if len(hits) >= cap:
            break
    return hits


def ticket_id_conflict_record(ticket_id, exclude_pk=None):
    """
    Return an existing record if ticket_id is already used by another row.
    exclude_pk: allow same record when updating in place.
    """
    found = find_ticket_analysis_record(ticket_id)
    if not found:
        return None
    if exclude_pk is not None and found.pk == exclude_pk:
        return None
    return found
