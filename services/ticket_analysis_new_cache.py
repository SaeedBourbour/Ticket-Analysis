"""Read path for Ticket Analysis New — local snapshot + incremental SDM sync."""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Q
from .models import (
    TicketAnalysisNewDataView,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewSdmSnapshot,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config
from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_new_actions import ensure_ta_records_map
from .ticket_analysis_new_pickup import get_user_active_pickups
from .ticket_analysis_new_source import get_ta_new_source_info
from .ticket_analysis_new_form_options import display_project_name
from .ticket_analysis_new_sync import ensure_ticket_snapshots, sync_pickup_queue
from .timezone_utils import app_today, day_end

def _imported_through_local_today(qs):
    """Exclude SFTP rows with create date after today (bad source dates)."""
    end = day_end(app_today())
    return qs.filter(Q(created_at_source__lte=end) | Q(created_at_source__isnull=True))


_ALL_TICKETS_LIST_FIELDS = (
    'ticket_id',
    'process_id',
    'title',
    'manager',
    'creator',
    'project_name',
)


def _all_tickets_list_row(raw: dict[str, Any]) -> dict[str, Any]:
    title = raw.get('title') or ''
    return {
        'ticket_id': raw['ticket_id'],
        'process_id': raw.get('process_id') or '',
        'title': title,
        'manager': raw.get('manager') or '—',
        'creator': raw.get('creator') or '—',
        'project_name': display_project_name(raw.get('project_name'), title=title),
    }


_SNAPSHOT_ROW_FIELDS = (
    'ticket_id',
    'process_id',
    'title',
    'assignee',
    'manager',
    'creator',
    'project_name',
    'ticket_type',
    'status_bucket',
    'source_table',
    'last_modified',
)


def _snapshot_values_to_row(raw: dict[str, Any]) -> dict[str, Any]:
    title = raw.get('title') or ''
    return {
        'ticket_id': raw['ticket_id'],
        'process_id': raw.get('process_id') or '',
        'title': title,
        'assignee': raw.get('assignee') or '',
        'manager': raw.get('manager') or '—',
        'creator': raw.get('creator') or '—',
        'project_name': display_project_name(raw.get('project_name'), title=title),
        'ticket_type': raw.get('ticket_type') or '',
        'status_bucket': raw.get('status_bucket') or 'Running',
        'source_table': raw.get('source_table') or '',
        'last_modified': raw.get('last_modified') or '',
    }


def _empty_person_field(value: Any) -> bool:
    text = (value or '').strip().replace('—', '')
    return not text


def _sdm_open_url_for_row(*, process_id: str, ticket_id: str) -> str:
    from .sdm_links import (
        build_sdm_ticket_detail_url,
        build_sdm_workflow_form_url,
        ensure_sdm_absolute_url,
    )

    pid = (process_id or '').strip()
    tid = normalize_ticket_id(ticket_id or '')
    if pid:
        return ensure_sdm_absolute_url(build_sdm_workflow_form_url(pid))
    if tid:
        return ensure_sdm_absolute_url(
            build_sdm_ticket_detail_url(tid, allow_network_resolve=False),
        )
    return ''


def _attach_create_and_sdm_fields(row: dict[str, Any], ticket: TicketAnalysisNewImportedTicket) -> None:
    from .timezone_utils import format_jalali_datetime

    created = ticket.created_at_source
    if created:
        row['created_at_iso'] = created.isoformat()
        row['created_at_display'] = created.strftime('%Y-%m-%d %H:%M')
        row['created_at_jalali'] = format_jalali_datetime(created) or '—'
    else:
        row['created_at_display'] = row.get('created_at_display') or '—'
        row['created_at_jalali'] = row.get('created_at_jalali') or '—'

    row['sdm_open_url'] = _sdm_open_url_for_row(
        process_id=(row.get('process_id') or ticket.process_id or ''),
        ticket_id=(row.get('ticket_id') or ticket.ticket_id or ''),
    )


# All Tickets can return thousands of rows; running the view engine (full-table join
# indexes) on that list blocks Waitress and surfaces as HTTP 502 behind the proxy.
# List APIs must stay fast; full SFTP join/overlay is loaded on row detail (ajax_tan_sftp_full).
_LITE_LIST_PAGE_KEYS = frozenset({
    TicketAnalysisNewDataView.PAGE_ALL_TICKETS,
    TicketAnalysisNewDataView.PAGE_WORKFLOW,
})
_MAX_LIST_VIEW_OVERLAY_ROWS = 250
_IMPORT_ENRICH_TICKET_ID_CHUNK = 400
_ALL_TICKETS_JOIN_VIEW_LIMIT = 25_000
_ALL_TICKETS_MAX_QUEUE_ROWS = 8000


def _format_all_tickets_create_fields(raw_value: Any) -> tuple[str, str]:
    from .ticket_analysis_new_view_engine import _parse_last_modified_value
    from .timezone_utils import format_jalali_datetime

    dt = _parse_last_modified_value(str(raw_value or ''))
    if dt:
        return dt.strftime('%Y-%m-%d %H:%M'), format_jalali_datetime(dt) or '—'
    text = str(raw_value or '').strip()
    return (text or '—'), '—'


def _unwrap_view_definition(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    if raw.get('base_source'):
        return dict(raw)
    inner = raw.get('definition')
    if isinstance(inner, dict) and inner.get('base_source'):
        return dict(inner)
    return None


def _definition_for_all_tickets_list(defn: dict[str, Any]) -> dict[str, Any]:
    """List page: use join/projections but do not apply wizard queue/type filters."""
    out = dict(defn)
    out['filters'] = {}
    out.pop('filter_ticket_ids', None)
    return out


def _resolve_all_tickets_view_definition() -> tuple[dict[str, Any] | None, str]:
    from .ticket_analysis_new_view_engine import get_published_view_for_page

    published = get_published_view_for_page(TicketAnalysisNewDataView.PAGE_ALL_TICKETS)
    if published and published.definition:
        defn = _unwrap_view_definition(dict(published.definition))
        if defn:
            return _definition_for_all_tickets_list(defn), 'published_view'
    try:
        from .ticket_analysis_new_view_suggest import suggest_view_definition

        suggested = suggest_view_definition(
            wanted=['ticket_id', 'title', 'manager', 'creator', 'create_date', 'process_id'],
            page_key=TicketAnalysisNewDataView.PAGE_ALL_TICKETS,
        )
        defn = _unwrap_view_definition(suggested)
        if defn:
            return _definition_for_all_tickets_list(defn), 'suggested_view'
    except ValueError as exc:
        logger.info('All Tickets join view unavailable: %s', exc)
    try:
        from .ticket_analysis_new_full_sftp import build_full_sftp_definition

        defn = _unwrap_view_definition(build_full_sftp_definition())
        if defn:
            base = defn.get('base_source') or 'NF_SYS_PROCESS.csv'
            projections = list(defn.get('projections') or [])
            keys = {p.get('key') for p in projections}
            from .ticket_analysis_new_view_engine import get_batch_schema, source_display_name
            from .ticket_analysis_new_view_suggest import _headers, _pick_header

            schema = get_batch_schema()
            base_file = source_display_name(base)
            base_h = _headers(schema, base_file)
            for key, cols in (
                ('title', ('TITLE',)),
                ('create_date', ('CREATETIME', 'CREATE_DATE')),
                ('process_id', ('PROCESSID',)),
            ):
                if key in keys:
                    continue
                col = _pick_header(base_h, *cols)
                if col:
                    projections.append({
                        'key': key,
                        'column': col,
                        'label': key,
                        'source': base_file,
                    })
            defn = {**defn, 'projections': projections}
            return _definition_for_all_tickets_list(defn), 'full_sftp_fallback'
    except ValueError as exc:
        logger.info('All Tickets full SFTP fallback unavailable: %s', exc)
    return None, ''


def _view_execution_row_to_all_tickets(raw: dict[str, Any]) -> dict[str, Any]:
    ticket_id = normalize_ticket_id(
        raw.get('ticket_id') or raw.get('ORDERID') or '',
    )
    title = (raw.get('title') or raw.get('TITLE') or '').strip() or '—'
    create_raw = raw.get('create_date') or raw.get('CREATETIME') or raw.get('CREATE_DATE')
    created_display, created_jalali = _format_all_tickets_create_fields(create_raw)
    row = _all_tickets_list_row({
        'ticket_id': ticket_id,
        'process_id': (raw.get('process_id') or raw.get('PROCESSID') or '').strip(),
        'title': title,
        'manager': (raw.get('manager') or '—').strip() or '—',
        'creator': (raw.get('creator') or '—').strip() or '—',
        'project_name': raw.get('project_name') or '',
    })
    row['created_at_display'] = created_display
    row['created_at_jalali'] = created_jalali
    row['sdm_open_url'] = _sdm_open_url_for_row(
        process_id=row.get('process_id') or '',
        ticket_id=ticket_id,
    )
    return row


def read_all_tickets_from_queue_sql_view(*, search: str = '') -> dict[str, Any] | None:
    """Authoritative queue: VW_TAN_ALL_TICKETS_QUEUE (2-step PERFORMMETHOD + REQUESTANALYZE)."""
    from .ticket_analysis_new_sync import get_sync_status_light
    from .ticket_analysis_new_page_materialize import (
        VIEW_ALL_QUEUE,
        all_tickets_queue_live_view_rows,
    )
    from .timezone_utils import format_jalali_datetime

    raw_rows = all_tickets_queue_live_view_rows(
        search=search,
        limit=_ALL_TICKETS_MAX_QUEUE_ROWS,
    )
    if not raw_rows:
        return None
    if len(raw_rows) >= _ALL_TICKETS_MAX_QUEUE_ROWS:
        logger.warning(
            'VW_TAN_ALL_TICKETS_QUEUE returned %s+ rows; queue filter may need review.',
            _ALL_TICKETS_MAX_QUEUE_ROWS,
        )

    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    assigned = active_pickup_ticket_ids()
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        tid = normalize_ticket_id(raw.get('ticket_id') or '')
        if not tid or tid in assigned:
            continue
        created = raw.get('create_date_gregorian')
        created_display = (raw.get('create_date_text') or '').strip()
        if not created_display and created:
            try:
                created_display = created.strftime('%Y-%m-%d %H:%M')
            except Exception:
                created_display = str(created)[:16]
        created_jalali = format_jalali_datetime(created) if created else '—'
        row = _all_tickets_list_row({
            'ticket_id': tid,
            'process_id': (raw.get('process_id') or '').strip(),
            'title': (raw.get('title') or '').strip() or '—',
            'manager': (raw.get('manager') or '—').strip() or '—',
            'creator': (raw.get('creator') or '—').strip() or '—',
            'project_name': '',
        })
        row['created_at_display'] = created_display or '—'
        row['created_at_jalali'] = created_jalali or '—'
        row['sdm_open_url'] = _sdm_open_url_for_row(
            process_id=row.get('process_id') or '',
            ticket_id=tid,
        )
        rows.append(row)

    source_info = get_ta_new_source_info()
    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'sync': {'skipped': True, 'reason': 'queue_sql_view'},
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': False,
        'from_queue_sql_view': True,
        'queue_view_name': VIEW_ALL_QUEUE,
    }


def _materialized_all_tickets_trustworthy(batch_id: str) -> tuple[bool, str]:
    """
    TAN_MAT_ALL_TICKETS without VW_TAN_ALL_TICKETS_QUEUE is often an old partial fill
    (e.g. after deploy failed) — do not serve it on All Tickets.
    """
    from .ticket_analysis_new_page_materialize import (
        VIEW_ALL_QUEUE,
        _view_exists,
        materialized_all_tickets_meta,
    )

    if not _view_exists(VIEW_ALL_QUEUE):
        return False, 'queue_sql_view_missing'
    meta = materialized_all_tickets_meta(batch_id)
    if meta.get('row_count', 0) <= 0:
        return False, 'materialized_empty'
    cfg = get_or_create_ta_new_config()
    mat_at = meta.get('latest_materialized_at')
    sync_at = getattr(cfg, 'last_full_sync_at', None) or getattr(cfg, 'last_sync_at', None)
    if mat_at and sync_at and mat_at < sync_at:
        return False, 'materialized_older_than_last_sync'
    return True, 'ok'


def read_all_tickets_from_materialized(*, search: str = '') -> dict[str, Any] | None:
    """Fast path: dbo.TAN_MAT_ALL_TICKETS filled at SFTP import."""
    from .ticket_analysis_new_sync import get_sync_status_light
    from .ticket_analysis_new_page_materialize import (
        MAT_ALL_TICKETS,
        count_materialized_all_tickets,
        materialized_all_tickets_rows,
    )
    from .timezone_utils import format_jalali_datetime

    cfg = get_or_create_ta_new_config()
    batch_id = (cfg.active_batch_id or '').strip()
    if not batch_id:
        return None
    trustworthy, trust_reason = _materialized_all_tickets_trustworthy(batch_id)
    if not trustworthy:
        logger.info(
            'Skipping TAN_MAT_ALL_TICKETS for All Tickets (batch=%s reason=%s)',
            batch_id,
            trust_reason,
        )
        return None
    mat_count = count_materialized_all_tickets(batch_id)
    if mat_count > _ALL_TICKETS_MAX_QUEUE_ROWS:
        logger.warning(
            'TAN_MAT_ALL_TICKETS has %s rows for batch %s (expected small queue); '
            'run: python manage.py refresh_tan_page_materialization',
            mat_count,
            batch_id,
        )
        return None
    raw_rows = materialized_all_tickets_rows(
        batch_id,
        search=search,
        limit=_ALL_TICKETS_MAX_QUEUE_ROWS,
    )
    if not raw_rows:
        return None

    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    assigned = active_pickup_ticket_ids()
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        tid = normalize_ticket_id(raw.get('ticket_id') or '')
        if not tid or tid in assigned:
            continue
        created = raw.get('create_date_gregorian')
        created_display = (raw.get('create_date_text') or '').strip()
        if not created_display and created:
            try:
                created_display = created.strftime('%Y-%m-%d %H:%M')
            except Exception:
                created_display = str(created)[:16]
        created_jalali = format_jalali_datetime(created) if created else '—'
        row = _all_tickets_list_row({
            'ticket_id': tid,
            'process_id': (raw.get('process_id') or '').strip(),
            'title': (raw.get('title') or '').strip() or '—',
            'manager': (raw.get('manager') or '—').strip() or '—',
            'creator': (raw.get('creator') or '—').strip() or '—',
            'project_name': '',
        })
        row['created_at_display'] = created_display or '—'
        row['created_at_jalali'] = created_jalali or '—'
        row['sdm_open_url'] = _sdm_open_url_for_row(
            process_id=row.get('process_id') or '',
            ticket_id=tid,
        )
        rows.append(row)

    source_info = get_ta_new_source_info()
    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'sync': {'skipped': True, 'reason': 'materialized_sql'},
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': False,
        'from_materialized': True,
        'materialized_table': MAT_ALL_TICKETS,
        'materialized_batch_id': batch_id,
    }


def read_all_tickets_from_join_view(*, search: str = '') -> dict[str, Any] | None:
    """
    Primary All Tickets grid: same join logic as SFTP Data View / Join Wizard
    (published view, or suggested NF_SYS_PROCESS + WF datasources join).
    """
    from .ticket_analysis_new_sync import get_sync_status_light
    from .ticket_analysis_new_view_engine import execute_view_definition

    defn, source_tag = _resolve_all_tickets_view_definition()
    if not defn:
        return None

    batch_id = get_or_create_ta_new_config().active_batch_id or None
    executed = execute_view_definition(
        defn,
        batch_id=batch_id,
        limit=_ALL_TICKETS_JOIN_VIEW_LIMIT,
    )
    if not executed.get('batch_id'):
        return None

    needle = (search or '').strip().casefold()
    rows: list[dict[str, Any]] = []
    for raw in executed.get('rows') or []:
        row = _view_execution_row_to_all_tickets(raw)
        if not row.get('ticket_id'):
            continue
        if needle:
            hay = f"{row['ticket_id']} {row.get('title') or ''}".casefold()
            if needle not in hay:
                continue
        rows.append(row)

    from .ticket_analysis_new_pickup import active_pickup_ticket_ids

    assigned = active_pickup_ticket_ids()
    if assigned:
        rows = [r for r in rows if r.get('ticket_id') not in assigned]

    rows.sort(key=lambda r: (r.get('created_at_display') or '', r.get('ticket_id') or ''), reverse=True)
    source_info = get_ta_new_source_info()
    debug = {
        'join_engine_total': executed.get('total'),
        'scope_empty': executed.get('scope_empty'),
        'scanned_base_rows': executed.get('scanned_base_rows'),
    }
    return {
        'rows': rows,
        'total': len(rows),
        'all_tickets_debug': debug,
        'search': (search or '').strip(),
        'sync': {'skipped': True, 'reason': 'join_view'},
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': False,
        'from_join_view': True,
        'join_view_source': source_tag,
        'join_view_truncated': bool(executed.get('truncated')),
        'join_view_batch_id': executed.get('batch_id') or '',
    }


def _skip_heavy_list_enrichment(page_key: str, row_count: int) -> bool:
    if page_key in _LITE_LIST_PAGE_KEYS:
        return True
    return row_count > _MAX_LIST_VIEW_OVERLAY_ROWS


def enrich_tan_list_rows(page_key: str, rows: list[dict[str, Any]]) -> None:
    """Import enrichment; optional published view overlay and inline SFTP for small lists."""
    if not rows:
        return
    _enrich_rows_from_active_import(rows)
    if _skip_heavy_list_enrichment(page_key, len(rows)):
        return
    _apply_published_sftp_view_overlay(page_key, rows)
    try:
        from .ticket_analysis_new_full_sftp import attach_full_sftp_to_rows

        attach_full_sftp_to_rows(rows, batch_id=get_or_create_ta_new_config().active_batch_id)
    except Exception as exc:
        logger.warning('Full SFTP attach failed for %s: %s', page_key, exc)


def _apply_published_sftp_view_overlay(page_key: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    try:
        from .ticket_analysis_new_view_engine import (
            apply_page_bindings,
            get_published_view_for_page,
        )

        published = get_published_view_for_page(page_key)
        if not published or not published.definition:
            return
        overlay_batch = get_or_create_ta_new_config().active_batch_id
        apply_page_bindings(
            page_key,
            published.definition,
            rows,
            batch_id=overlay_batch,
        )
    except Exception as exc:
        logger.warning('SFTP view overlay failed for %s: %s', page_key, exc)


def _enrich_rows_from_active_import(rows: list[dict[str, Any]]) -> None:
    """Fill empty snapshot fields from the published SFTP import batch."""
    batch_id = get_or_create_ta_new_config().active_batch_id
    if not batch_id or not rows:
        return
    ticket_ids = [normalize_ticket_id(r.get('ticket_id') or '') for r in rows]
    ticket_ids = [tid for tid in ticket_ids if tid]
    if not ticket_ids:
        return
    imported: dict[str, TicketAnalysisNewImportedTicket] = {}
    chunk = _IMPORT_ENRICH_TICKET_ID_CHUNK
    for offset in range(0, len(ticket_ids), chunk):
        slice_ids = ticket_ids[offset : offset + chunk]
        for item in TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id,
            ticket_id__in=slice_ids,
        ).only(
            'ticket_id', 'manager', 'creator', 'project_name', 'assignee', 'title',
            'process_id', 'created_at_source',
        ):
            imported[item.ticket_id] = item
    for row in rows:
        ticket = imported.get(normalize_ticket_id(row.get('ticket_id') or ''))
        if not ticket:
            continue
        title = row.get('title') or ticket.title or ''
        if not (row.get('process_id') or '').strip() and ticket.process_id:
            row['process_id'] = ticket.process_id
        _attach_create_and_sdm_fields(row, ticket)
        if _empty_person_field(row.get('manager')) and ticket.manager:
            row['manager'] = ticket.manager
        if _empty_person_field(row.get('creator')) and ticket.creator:
            row['creator'] = ticket.creator
        stored_project = (
            row.get('project_name')
            if not _empty_person_field(row.get('project_name'))
            else (ticket.project_name or '')
        )
        if stored_project:
            row['project_name'] = display_project_name(stored_project, title=title)
        if not (row.get('assignee') or '').strip() and ticket.assignee:
            row['assignee'] = ticket.assignee
        if not (row.get('title') or '').strip() and ticket.title:
            row['title'] = ticket.title


def read_all_tickets_from_imported(
    *,
    search: str = '',
    queue_eligible_only: bool = False,
    apply_today_cap: bool = True,
) -> dict[str, Any] | None:
    """All rows from the active SFTP import batch (optional queue filter)."""
    from .ticket_analysis_new_pickup import active_pickup_ticket_ids
    from .ticket_analysis_new_sync import get_sync_status_light

    cfg = get_or_create_ta_new_config()
    batch_id = (cfg.active_batch_id or '').strip()
    if not batch_id:
        return None
    qs = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id)
    # Ops sometimes has skewed/future CreateTime values; allow recovery fallback
    # to skip the local-today cap so queue_eligible tickets still appear.
    if apply_today_cap:
        qs = _imported_through_local_today(qs)
    if queue_eligible_only:
        qs = qs.filter(queue_eligible=True)
        eligible_count = qs.count()
        if eligible_count > _ALL_TICKETS_MAX_QUEUE_ROWS:
            logger.warning(
                'import batch has %s queue_eligible tickets (expected small queue); '
                'run: python manage.py refresh_tan_all_tickets',
                eligible_count,
            )
            return None
    qs = _apply_search(qs, search)
    assigned = active_pickup_ticket_ids()
    if assigned:
        qs = qs.exclude(ticket_id__in=assigned)
    rows: list[dict[str, Any]] = []
    for ticket in qs.order_by('-last_modified_at', '-ticket_id')[:_ALL_TICKETS_JOIN_VIEW_LIMIT]:
        title = ticket.title or ''
        row = _all_tickets_list_row({
            'ticket_id': ticket.ticket_id,
            'process_id': ticket.process_id or '',
            'title': title,
            'manager': ticket.manager or '—',
            'creator': ticket.creator or '—',
            'project_name': ticket.project_name or '',
        })
        _attach_create_and_sdm_fields(row, ticket)
        row['sdm_open_url'] = _sdm_open_url_for_row(
            process_id=row.get('process_id') or '',
            ticket_id=row.get('ticket_id') or '',
        )
        rows.append(row)
    if not rows:
        return None
    source_info = get_ta_new_source_info()
    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'sync': {'skipped': True, 'reason': 'import_batch'},
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': False,
        'from_import_batch': True,
        'import_queue_filter': queue_eligible_only,
    }


def _apply_search(qs, search: str):
    needle = (search or '').strip()
    if not needle:
        return qs
    like = needle
    return qs.filter(
        Q(ticket_id__icontains=like) | Q(title__icontains=like)
    )


def read_pickup_queue_from_snapshot(
    *,
    search: str = '',
    force_sync: bool = False,
    force_full: bool = False,
    page: int = 1,
    page_size: int = 75,
) -> dict[str, Any]:
    """All Tickets list: Join Wizard view first; snapshot/import fallback."""
    from .ticket_analysis_new_sync import get_sync_status_light

    # Preferred path: narrow live queue (VW_TAN_ALL_TICKETS → tan_all_tickets_live).
    # Do NOT query retired VW_TAN_ALL_TICKETS_QUEUE — it is slow/broken on ops and
    # causes reverse-proxy 502 timeouts when the live table is missing.
    from .ticket_analysis_new_all_tickets_live import (
        AllTicketsQueueBusy, live_table_ready, read_all_tickets_live,
    )

    try:
        payload = read_all_tickets_live(search=search, page=page, page_size=page_size)
        if payload is not None:
            live_total = int(payload.get('total') or 0)
            # Never rebuild synchronously on page load (can take minutes).
            # Admins refresh via Management / Refresh SDM button.
            if live_total > 0:
                return payload
            # Live table exists but pending queue is empty — fall through to
            # Django import batch (ops often still has queue_eligible tickets
            # while VW_TAN_ALL_TICKETS_QUEUE / live refresh is stale/missing).
            logger.info(
                'All Tickets live returned 0 pending rows; trying import-batch fallback'
            )
            try:
                import_payload = read_all_tickets_from_imported(
                    search=search,
                    queue_eligible_only=True,
                    apply_today_cap=False,
                )
                if import_payload and import_payload.get('total', 0) > 0:
                    import_payload['all_tickets_warning'] = (
                        'Showing SFTP import batch (live pending queue was empty). '
                        'Run: python manage.py deploy_tan_combined_views --skip-type-views '
                        'then python manage.py refresh_tan_dashboard_data --fast'
                    )
                    return import_payload
            except Exception:
                logger.exception('All Tickets import-batch fallback failed (live empty)')
        elif not live_table_ready():
            source_info = get_ta_new_source_info()
            from .ticket_analysis_new_sync import get_sync_status_light

            # Prefer import batch before showing a hard-empty missing-live page.
            try:
                import_payload = read_all_tickets_from_imported(
                    search=search,
                    queue_eligible_only=True,
                    apply_today_cap=False,
                )
                if import_payload and import_payload.get('total', 0) > 0:
                    import_payload['all_tickets_warning'] = (
                        'Showing SFTP import batch because tan_all_tickets_live / queue '
                        'SQL views are not ready. Run: '
                        'python manage.py deploy_tan_combined_views --skip-type-views '
                        'then python manage.py refresh_tan_dashboard_data --fast'
                    )
                    return import_payload
            except Exception:
                logger.exception('All Tickets import batch read failed (live missing)')

            return {
                'rows': [],
                'total': 0,
                'search': (search or '').strip(),
                'sync': {'skipped': True, 'reason': 'all_tickets_live_missing'},
                'sync_status': get_sync_status_light(),
                'source_db_alias': source_info['source_db_alias'],
                'source_label': source_info['source_label'],
                'catalog_name': source_info['catalog_name'],
                'sdm_db': source_info['catalog_name'],
                'errors': [],
                'from_cache': False,
                'all_tickets_hint': (
                    'All Tickets live queue is not on this database yet '
                    '(missing VW_TAN_ALL_TICKETS / tan_all_tickets_live). '
                    'Run: python manage.py deploy_tan_combined_views --skip-type-views '
                    'then python manage.py refresh_tan_dashboard_data --fast'
                ),
            }
    except AllTicketsQueueBusy:
        raise
    except Exception:
        logger.exception('All Tickets live queue read failed')

    try:
        import_payload = read_all_tickets_from_imported(
            search=search,
            queue_eligible_only=True,
        )
        if import_payload and import_payload.get('total', 0) > 0:
            return import_payload
    except Exception:
        logger.exception('All Tickets import batch read failed')

    try:
        mat_payload = read_all_tickets_from_materialized(search=search)
        if mat_payload and mat_payload.get('total', 0) > 0:
            return mat_payload
    except Exception:
        logger.exception('All Tickets materialized read failed')

    sync_info: dict[str, Any] = {'skipped': True, 'reason': 'read_only'}
    if force_sync or force_full:
        sync_info = sync_pickup_queue(force=force_sync, force_full=force_full)

    from .ticket_analysis_new_sync import recover_queue_after_failed_full_sync

    recover_queue_after_failed_full_sync()

    cfg = get_or_create_ta_new_config()
    qs = TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True)
    stale_snapshot = bool(
        cfg.active_batch_id
        and cfg.last_sync_status in ('success', 'running')
        and getattr(cfg, 'last_sync_at', None)
    )
    if stale_snapshot:
        try:
            retry_import = read_all_tickets_from_imported(
                search=search,
                queue_eligible_only=False,
            )
            if retry_import and retry_import.get('total', 0) > 0:
                retry_import['from_import_batch'] = True
                retry_import['all_tickets_warning'] = (
                    'Showing active SFTP import batch (queue filter off) because the live '
                    'queue is unavailable — run Full SFTP sync then '
                    'python manage.py deploy_tan_sftp_views.'
                )
                return retry_import
        except Exception:
            logger.exception('All Tickets import batch fallback failed')

    if not qs.exists() and cfg.active_batch_id:
        try:
            from .ticket_analysis_new_import import rebuild_tan_snapshot_from_batch

            rebuild_tan_snapshot_from_batch(cfg.active_batch_id)
            qs = TicketAnalysisNewSdmSnapshot.objects.filter(queue_eligible=True)
        except Exception:
            logger.exception('Snapshot rebuild from active batch failed')

    if not qs.exists() and cfg.active_batch_id:
        from .ticket_analysis_new_pickup import active_pickup_ticket_ids
        from .ticket_analysis_new_sdm import fetch_pickup_queue_tickets

        pickup_payload = fetch_pickup_queue_tickets(user=None, search=search)
        imported_rows = pickup_payload.get('rows') or []
        rows = [
            _all_tickets_list_row({
                'ticket_id': r.get('ticket_id'),
                'process_id': r.get('process_id') or '',
                'title': r.get('title') or '',
                'manager': r.get('manager') or '—',
                'creator': r.get('creator') or '—',
                'project_name': r.get('project_name') or '',
            })
            for r in imported_rows
        ]
        enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_ALL_TICKETS, rows)
        for row in rows:
            if not row.get('sdm_open_url'):
                row['sdm_open_url'] = _sdm_open_url_for_row(
                    process_id=row.get('process_id') or '',
                    ticket_id=row.get('ticket_id') or '',
                )
        source_info = get_ta_new_source_info()
        return {
            'rows': rows,
            'total': len(rows),
            'search': (search or '').strip(),
            'sync': sync_info,
            'sync_status': get_sync_status_light(),
            'source_db_alias': source_info['source_db_alias'],
            'source_label': source_info['source_label'],
            'catalog_name': source_info['catalog_name'],
            'sdm_db': source_info['catalog_name'],
            'errors': pickup_payload.get('errors') or [],
            'from_cache': False,
            'from_import_fallback': True,
        }

    qs = _apply_search(qs, search)
    qs = qs.order_by('-last_modified', '-ticket_id')

    rows = [_all_tickets_list_row(raw) for raw in qs.values(*_ALL_TICKETS_LIST_FIELDS)]
    enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_ALL_TICKETS, rows)
    for row in rows:
        if not row.get('sdm_open_url'):
            row['sdm_open_url'] = _sdm_open_url_for_row(
                process_id=row.get('process_id') or '',
                ticket_id=row.get('ticket_id') or '',
            )
    source_info = get_ta_new_source_info()
    payload = {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'sync': sync_info,
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': sync_info.get('errors') or [],
        'from_cache': True,
    }
    if stale_snapshot and rows:
        payload['all_tickets_warning'] = (
            'Legacy SDM snapshot — may be days old. Fix WF tables '
            '(NF_SYS_PROCESS_RECORD) and run Full SFTP sync + deploy_tan_sftp_views.'
        )
        payload['from_stale_snapshot'] = True
    return payload


def read_assigned_tickets_from_snapshot(
    user: AbstractBaseUser,
    *,
    search: str = '',
) -> dict[str, Any]:
    pickups = get_user_active_pickups(user)
    pickup_by_tid = {p['ticket_id']: p for p in pickups if p.get('ticket_id')}
    ticket_ids = list(pickup_by_tid.keys())

    if ticket_ids:
        ensure_ticket_snapshots(ticket_ids)

    rows: list[dict[str, Any]] = []
    if ticket_ids:
        qs = TicketAnalysisNewSdmSnapshot.objects.filter(ticket_id__in=ticket_ids)
        qs = _apply_search(qs, search)
        snap_by_tid = {s.ticket_id: s for s in qs}

        for tid in ticket_ids:
            if tid not in snap_by_tid and search:
                continue
            meta = pickup_by_tid.get(tid) or {}
            snap = snap_by_tid.get(tid)
            if snap:
                row = snap.to_row_dict()
            else:
                row = {
                    'ticket_id': tid,
                    'process_id': '',
                    'title': meta.get('title') or '',
                    'manager': '—',
                    'creator': '—',
                    'assignee': '',
                    'ticket_type': '',
                    'status_bucket': 'Running',
                    'source_table': '',
                    'last_modified': '',
                }
            row['title'] = row.get('title') or meta.get('title') or ''
            row['picked_at'] = meta.get('picked_at') or ''
            row['assigned_by'] = meta.get('assigned_by') or ''
            rows.append(row)

        rows.sort(
            key=lambda r: (r.get('picked_at') or '', r.get('ticket_id') or ''),
            reverse=True,
        )
        enrich_tan_list_rows(TicketAnalysisNewDataView.PAGE_ACTIONS_LOGS, rows)

    record_map = ensure_ta_records_map(user, rows)
    for row in rows:
        tid = normalize_ticket_id(row.get('ticket_id') or '')
        if tid and tid in record_map:
            row['record_id'] = record_map[tid]

    source_info = get_ta_new_source_info()
    return {
        'rows': rows,
        'total': len(rows),
        'search': (search or '').strip(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': True,
    }
