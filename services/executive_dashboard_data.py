"""Executive Dashboard — CTIO / ISM analytics from Ticket Analysis records."""
from __future__ import annotations

import calendar
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from django.db.models import Q

from .models import (
    TagTicket,
    TicketAnalysis,
    TicketAnalysisInteractionLog,
    TicketAnalysisRevision,
)
from .ticket_analysis_activity import (
    _user_display,
    _row_matches_tag_filter_item,
    parse_activity_tag_filters,
)
from .ticket_analysis_constants import (
    REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
    ROOT_CAUSE_TIER1_STORAGE_KEY,
    ROOT_CAUSE_TIER2_STORAGE_KEY,
    field_storage_key,
    normalize_field_values,
    parse_root_cause_entries,
    prepare_ticket_analysis_field_values,
)
from .ticket_analysis_dashboard import iter_dashboard_records
from .ticket_analysis_lookup import normalize_ticket_id, ticket_id_from_record
from .ticket_analysis_tagging import build_tag_options_payload
from .timezone_utils import coerce_to_app_local, day_end, day_start

SK_TICKET_TYPE = field_storage_key('operational_layer', 'context', 'ticket_type')
SK_REQUEST_TYPE = field_storage_key('operational_layer', 'context', 'request_type')
SK_DOMAIN = field_storage_key('operational_layer', 'context', 'infra_domain_category')
SK_MANAGER = field_storage_key('operational_layer', 'context', 'originator_manager')
SK_PROJECT = field_storage_key('operational_layer', 'context', 'project_name')
SK_CREATE_DATE = field_storage_key('operational_layer', 'context', 'create_date')
SK_TICKET_ID = field_storage_key('operational_layer', 'context', 'ticket_id')
SK_TICKET_TITLE = field_storage_key('operational_layer', 'context', 'ticket_title')
SK_AGE = field_storage_key('operational_layer', 'context', 'age')
SK_PROCESSOR = field_storage_key('operational_layer', 'context', 'current_processor')
SK_RISK = field_storage_key('rca_layer', 'rca', 'ticket_risk_level')
SK_RC_CATEGORY = field_storage_key('rca_layer', 'rca', 'root_cause_category')
SK_RC_TIER1 = ROOT_CAUSE_TIER1_STORAGE_KEY
SK_RC_TIER2 = ROOT_CAUSE_TIER2_STORAGE_KEY

SUNBURST_TICKET_TYPES = ('PMR', 'VMR', 'OCP')
EMPTY_LABEL = 'Unspecified'

SEASONS = (
    ('spring', 'Spring', 3, 5),
    ('summer', 'Summer', 6, 8),
    ('fall', 'Fall', 9, 11),
    ('winter', 'Winter', 12, 2),
)

SUNBURST_BRANCH = {
    'PMR': {
        'base': '#3B82F6',
        'shades': ['#2563EB', '#60A5FA', '#93C5FD', '#BFDBFE'],
    },
    'VMR': {
        'base': '#14B8A6',
        'shades': ['#0D9488', '#2DD4BF', '#5EEAD4', '#99F6E4'],
    },
    'OCP': {
        'base': '#F97316',
        'shades': ['#EA580C', '#FB923C', '#FDBA74', '#FED7AA'],
    },
    'Other': {
        'base': '#94A3B8',
        'shades': ['#64748B', '#CBD5E1', '#E2E8F0'],
    },
}

CLOUD_LAYER_COLORS = {
    'saas': '#5DADE2',
    'paas': '#2E86C1',
    'iaas': '#1B4F72',
}

CLOUD_LAYER_AUDIENCE = {
    'saas': 'End Users',
    'paas': 'Application Developers',
    'iaas': 'Network Architects',
}


def _branch_palette(ticket_type):
    return SUNBURST_BRANCH.get(ticket_type, SUNBURST_BRANCH['Other'])


def _request_color(ticket_type, _request_type, idx=0):
    palette = _branch_palette(ticket_type)
    shades = palette['shades']
    return shades[min(idx, len(shades) - 1)]


def _parse_create_date(value):
    """Parse ticket Create Date from common stored formats."""
    value = (value or '').strip()
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if 'T' in value:
        value = value.split('T', 1)[0].strip()
    if ' ' in value and len(value) > 10:
        value = value.split(' ', 1)[0].strip()
    value = value.rstrip('Z')
    for fmt in (
        '%Y-%m-%d',
        '%Y/%m/%d',
        '%d-%m-%Y',
        '%d/%m/%Y',
        '%m/%d/%Y',
        '%d.%m.%Y',
        '%Y.%m.%d',
    ):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', value)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def _resolve_create_date(rec):
    """Ticket Create Date from operational context, with record timestamp fallback."""
    dt = _parse_create_date(_fv_from_record(rec, SK_CREATE_DATE))
    if dt:
        return dt
    raw = rec.field_values or {}
    for key in (SK_CREATE_DATE, 'create_date', 'operational_layer.context.create_date'):
        if key in raw:
            dt = _parse_create_date(raw.get(key))
            if dt:
                return dt
    normalized = prepare_ticket_analysis_field_values(
        raw,
        code_project=getattr(rec, 'code_project', None),
    )
    dt = _parse_create_date(normalized.get(SK_CREATE_DATE, ''))
    if dt:
        return dt
    created = getattr(rec, 'created_at', None)
    if created:
        loc = coerce_to_app_local(created)
        if loc is not None:
            return loc.date() if hasattr(loc, 'date') else loc
    return None


def iter_executive_dashboard_records(queryset=None):
    """
    Yield one TicketAnalysis per ticket (latest updated record wins).
    Prevents duplicate ticket rows in CTIO/ISM dashboards.
    """
    seen_ticket_ids = set()
    seen_record_ids = set()
    for rec in iter_dashboard_records(queryset):
        tid = normalize_ticket_id(
            _fv_from_record(rec, SK_TICKET_ID) or (getattr(rec, 'ticket_id', '') or ''),
        )
        if tid:
            if tid in seen_ticket_ids:
                continue
            seen_ticket_ids.add(tid)
        else:
            if rec.id in seen_record_ids:
                continue
            seen_record_ids.add(rec.id)
        yield rec


def _fv_from_record(rec, key, default=''):
    vals = prepare_ticket_analysis_field_values(
        rec.field_values or {},
        code_project=getattr(rec, 'code_project', None),
    )
    v = vals.get(key, default)
    return (str(v).strip() if v is not None else default) or default


def _resolve_ticket_type_raw(rec):
    """Actual ticket type as stored/inferred — no CTIO «Other» grouping."""
    raw = (_fv_from_record(rec, SK_TICKET_TYPE) or '').strip().upper()
    return raw or EMPTY_LABEL


def build_executive_row(rec):
    ticket_id = _fv_from_record(rec, SK_TICKET_ID) or (rec.ticket_id or '').strip()
    if not ticket_id:
        ticket_id = f'REC-{rec.id}'
    ticket_type = _fv_from_record(rec, SK_TICKET_TYPE).upper()
    if ticket_type not in SUNBURST_TICKET_TYPES:
        ticket_type_group = 'Other' if ticket_type else EMPTY_LABEL
    else:
        ticket_type_group = ticket_type
    create_dt = _resolve_create_date(rec)
    return {
        'id': rec.id,
        'ticket_id': ticket_id,
        'ticket_type': ticket_type_group,
        'ticket_type_raw': _fv_from_record(rec, SK_TICKET_TYPE) or EMPTY_LABEL,
        'request_type': _fv_from_record(rec, SK_REQUEST_TYPE) or EMPTY_LABEL,
        'domain_category': _fv_from_record(rec, SK_DOMAIN) or EMPTY_LABEL,
        'manager': _fv_from_record(rec, SK_MANAGER) or EMPTY_LABEL,
        'project_name': _fv_from_record(rec, SK_PROJECT) or EMPTY_LABEL,
        'create_date': create_dt.isoformat() if create_dt else '',
        'create_year': create_dt.year if create_dt else None,
        'create_month': create_dt.month if create_dt else None,
        'create_week': create_dt.isocalendar()[1] if create_dt else None,
        'create_season': _season_key(create_dt) if create_dt else None,
    }


def _season_key(dt):
    month = dt.month
    for key, _label, start_m, end_m in SEASONS:
        if start_m <= end_m:
            if start_m <= month <= end_m:
                return key
        elif month >= start_m or month <= end_m:
            return key
    return None


def load_executive_rows(queryset=None):
    return [build_executive_row(rec) for rec in iter_executive_dashboard_records(queryset)]


def _dashboard_tag_filter_options():
    payload = build_tag_options_payload(user=None, admin=True)
    majors = []
    for major in payload.get('majors') or []:
        majors.append({
            'id': major.get('id'),
            'name': major.get('name') or '',
            'minors': [
                {'id': minor.get('id'), 'name': minor.get('name') or ''}
                for minor in (major.get('minors') or [])
            ],
        })
    return majors


def _distinct_sorted(values):
    return sorted({v for v in values if v and v != EMPTY_LABEL}, key=lambda x: x.lower())


def build_filter_options(rows):
    years = sorted({r['create_year'] for r in rows if r['create_year']}, reverse=True)
    if not years:
        years = [date.today().year]
    return {
        'years': years,
        'months': [{'value': i, 'label': calendar.month_name[i]} for i in range(1, 13)],
        'weeks': list(range(1, 54)),
        'seasons': [{'value': k, 'label': lbl} for k, lbl, *_ in SEASONS],
        'ticket_types': list(SUNBURST_TICKET_TYPES) + ['Other'],
        'request_types': _distinct_sorted(r['request_type'] for r in rows),
        'domain_categories': _distinct_sorted(r['domain_category'] for r in rows),
        'managers': _distinct_sorted(r['manager'] for r in rows),
        'project_names': _distinct_sorted(r['project_name'] for r in rows),
        'request_types_by_ticket_type': REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
        'tag_majors': _dashboard_tag_filter_options(),
    }


def build_user_activity_date_filter_options():
    """Date filter options for User Activity Dashboard (activity date, not ticket Create Date)."""
    years = list(range(date.today().year, date.today().year - 6, -1))
    return {
        'years': years,
        'months': [{'value': i, 'label': calendar.month_name[i]} for i in range(1, 13)],
        'weeks': list(range(1, 54)),
        'seasons': [{'value': k, 'label': lbl} for k, lbl, *_ in SEASONS],
    }


def build_ism_filter_options(rows):
    options = build_filter_options(rows)
    options['ticket_types'] = _distinct_sorted(
        _resolve_ticket_type_display_value(r) for r in rows
    )
    options['root_cause_categories'] = _distinct_sorted(
        r['root_cause_category'] for r in rows if r.get('root_cause_category')
    )
    options['root_cause_types'] = _distinct_sorted(
        r['root_cause_type'] for r in rows if r.get('root_cause_type')
    )
    return options


def _resolve_ticket_type_display_value(row):
    raw = (row.get('ticket_type_raw') or row.get('ticket_type') or '').strip()
    if raw and raw not in ('Other',):
        return raw.upper()
    return raw or EMPTY_LABEL


def parse_filter_params(params):
    """Parse GET/POST filter dict from request."""
    def _get(name, default=''):
        return (params.get(name) or default).strip()

    def _list(name):
        raw = params.getlist(name) if hasattr(params, 'getlist') else []
        if not raw and params.get(name):
            raw = [params.get(name)]
        return [x.strip() for x in raw if x and str(x).strip()]

    date_mode = _get('date_mode', 'year') or 'year'
    return {
        'date_mode': date_mode,
        'year': _get('year'),
        'season': _get('season'),
        'month': _get('trend_month') or _get('month'),
        'week': _get('week'),
        'date_from': _get('date_from'),
        'date_to': _get('date_to'),
        'ticket_types': _list('ticket_type') or _list('ticket_types'),
        'request_types': _list('request_type') or _list('request_types'),
        'domain_categories': _list('domain_category') or _list('domain_categories'),
        'managers': _list('manager') or _list('managers'),
        'project_names': _list('project_name') or _list('project_names'),
        'root_cause_categories': _list('root_cause_category') or _list('root_cause_categories'),
        'root_cause_types': _list('root_cause_type') or _list('root_cause_types'),
        'chart_ticket_type': _get('chart_ticket_type'),
        'chart_request_type': _get('chart_request_type'),
        'tag_major_id': _get('tag_major_id'),
        'tag_minor_id': _get('tag_minor_id'),
        'tag_filters': parse_activity_tag_filters(
            _get('tag_filters'),
            _get('tag_major_id'),
            _get('tag_minor_id'),
            '',
        ),
        'trend_user_ids': _list('trend_user_id') or _list('trend_user_ids'),
        'deliverer_keys': _list('deliverer_key') or _list('deliverer_keys'),
        'trend_metric': (_get('trend_metric', 'analysis') or 'analysis').strip().lower(),
        'day': _get('day'),
    }


def _parse_tag_filter_option_id(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def _matching_ids_for_tag_filter(major_option_id='', minor_option_id=''):
    major_id = _parse_tag_filter_option_id(major_option_id)
    minor_id = _parse_tag_filter_option_id(minor_option_id)
    if major_id is None and minor_id is None:
        return None, None
    qs = TagTicket.objects.all()
    if major_id is not None:
        qs = qs.filter(major_option_id=major_id)
    if minor_id is not None:
        qs = qs.filter(minor_option_id=minor_id)
    analysis_ids = set(
        qs.exclude(analysis_id__isnull=True).values_list('analysis_id', flat=True),
    )
    ticket_ids = set()
    for tid in qs.values_list('ticket_id', flat=True):
        norm = normalize_ticket_id(tid or '')
        if norm:
            ticket_ids.add(norm)
    return analysis_ids, ticket_ids


def _row_matches_tag_filter(row, analysis_ids, ticket_ids):
    if analysis_ids is None and ticket_ids is None:
        return True
    rid = row.get('id')
    tid = normalize_ticket_id(row.get('ticket_id') or '')
    if rid in analysis_ids or (tid and tid in ticket_ids):
        return True
    return False


def _row_in_date_filter(row, flt):
    """Filter by ticket Create Date (operational_layer.context.create_date)."""
    dt_str = row.get('create_date') or ''
    dt = _parse_create_date(dt_str)
    mode = flt.get('date_mode') or 'year'

    if mode == 'range':
        d_from = _parse_create_date(flt.get('date_from'))
        d_to = _parse_create_date(flt.get('date_to'))
        if d_from and (not dt or dt < d_from):
            return False
        if d_to and (not dt or dt > d_to):
            return False
        return True

    if not dt:
        return False

    year = flt.get('year')
    if year:
        try:
            if dt.year != int(year):
                return False
        except ValueError:
            pass

    if mode == 'season' and flt.get('season'):
        if row.get('create_season') != flt['season']:
            return False
    elif mode == 'month' and flt.get('month'):
        try:
            if dt.month != int(flt['month']):
                return False
        except ValueError:
            pass
    elif mode == 'week' and flt.get('week'):
        try:
            if dt.isocalendar()[1] != int(flt['week']):
                return False
        except ValueError:
            pass
    return True


def _norm_filter_key(value):
    return (value or '').strip().casefold()


def _normalize_filter_list(values):
    if not values:
        return set()
    return {_norm_filter_key(v) for v in values if v is not None and str(v).strip()}


def _row_value_matches_filter(row_value, filter_values):
    """Case-insensitive membership test; empty filter set matches all."""
    if not filter_values:
        return True
    row_norm = _norm_filter_key(row_value or EMPTY_LABEL)
    if row_norm in filter_values:
        return True
    if row_norm == _norm_filter_key(EMPTY_LABEL) and 'other' in filter_values:
        return True
    return False


def _row_matches_ticket_type_filter(row, filter_values):
    """Match ticket type filters against row values (case-insensitive)."""
    if not filter_values:
        return True
    candidates = {
        row.get('ticket_type'),
        row.get('ticket_type_raw'),
    }
    for candidate in candidates:
        if candidate and _row_value_matches_filter(candidate, filter_values):
            return True
    tt_norm = _norm_filter_key(row.get('ticket_type') or '')
    if 'other' in filter_values:
        raw = _norm_filter_key(row.get('ticket_type_raw') or row.get('ticket_type') or '')
        if raw in ('', _norm_filter_key(EMPTY_LABEL)):
            return True
        if tt_norm == 'other':
            return True
        if raw and raw not in {_norm_filter_key(t) for t in SUNBURST_TICKET_TYPES}:
            return True
    return False


def _row_matches_tag_filters(row, tag_filters):
    """True when the ticket matches ALL tag filter criteria (AND)."""
    tag_filters = tag_filters or []
    if not tag_filters:
        return True
    return all(
        _row_matches_tag_filter_item(row, item, record_id_key='id')
        for item in tag_filters
    )


def apply_filters(rows, flt):
    tag_filters = flt.get('tag_filters')
    if tag_filters is None:
        tag_filters = parse_activity_tag_filters(
            '',
            flt.get('tag_major_id'),
            flt.get('tag_minor_id'),
            '',
        )
    ticket_types = _normalize_filter_list(flt.get('ticket_types'))
    request_types = _normalize_filter_list(flt.get('request_types'))
    domain_categories = _normalize_filter_list(flt.get('domain_categories'))
    managers = _normalize_filter_list(flt.get('managers'))
    project_names = _normalize_filter_list(flt.get('project_names'))
    root_cause_categories = _normalize_filter_list(flt.get('root_cause_categories'))
    root_cause_types = _normalize_filter_list(flt.get('root_cause_types'))
    chart_ticket_type = _norm_filter_key(flt.get('chart_ticket_type'))
    chart_request_type = _norm_filter_key(flt.get('chart_request_type'))

    out = []
    for row in rows:
        if not _row_in_date_filter(row, flt):
            continue
        if not _row_matches_tag_filters(row, tag_filters):
            continue
        if not _row_matches_ticket_type_filter(row, ticket_types):
            continue
        if not _row_value_matches_filter(row.get('request_type'), request_types):
            continue
        if not _row_value_matches_filter(row.get('domain_category'), domain_categories):
            continue
        if not _row_value_matches_filter(row.get('manager'), managers):
            continue
        if not _row_value_matches_filter(row.get('project_name'), project_names):
            continue
        if not _row_value_matches_filter(row.get('root_cause_category'), root_cause_categories):
            continue
        if not _row_value_matches_filter(row.get('root_cause_type'), root_cause_types):
            continue
        if chart_ticket_type:
            if not _row_matches_ticket_type_filter(row, {chart_ticket_type}):
                continue
            if chart_request_type and _norm_filter_key(row.get('request_type')) != chart_request_type:
                continue
        out.append(row)
    return out


def build_sunburst_tree(rows):
    """ECharts sunburst: center total → ticket type → request type."""
    nested = defaultdict(lambda: Counter())
    for row in rows:
        tt = row['ticket_type'] if row['ticket_type'] in SUNBURST_TICKET_TYPES + ('Other',) else 'Other'
        rt = row['request_type'] or EMPTY_LABEL
        nested[tt][rt] += 1

    order = [t for t in SUNBURST_TICKET_TYPES if t in nested]
    if 'Other' in nested:
        order.append('Other')

    children = []
    for tt in order:
        req_counter = nested[tt]
        req_children = []
        for idx, (rt, cnt) in enumerate(sorted(req_counter.items(), key=lambda x: (-x[1], x[0]))):
            req_children.append({
                'name': rt,
                'value': cnt,
                'ticket_type': tt,
                'request_type': rt,
                'itemStyle': {'color': _request_color(tt, rt, idx)},
            })
        branch = _branch_palette(tt)
        children.append({
            'name': tt,
            'value': sum(req_counter.values()),
            'ticket_type': tt,
            'request_type': '',
            'itemStyle': {'color': branch['base']},
            'children': req_children,
        })

    total = len(rows)
    return {
        'name': 'Requests',
        'value': total,
        'children': children,
    }


def build_cloud_pyramid(rows):
    """SaaS / PaaS / IaaS cloud model — maps ticket types to service layers."""
    kpis = build_kpis(rows)
    return {
        'layers': [
            {
                'key': 'saas',
                'label': 'SaaS',
                'title': 'Software as a Service',
                'audience': CLOUD_LAYER_AUDIENCE['saas'],
                'color': CLOUD_LAYER_COLORS['saas'],
                'metrics': [],
            },
            {
                'key': 'paas',
                'label': 'PaaS',
                'title': 'Platform as a Service',
                'audience': CLOUD_LAYER_AUDIENCE['paas'],
                'color': CLOUD_LAYER_COLORS['paas'],
                'metrics': [
                    {
                        'label': 'Count of OCP',
                        'value': kpis['ocp'],
                        'ticket_type': 'OCP',
                        'icon': 'fa-cubes',
                    },
                ],
            },
            {
                'key': 'iaas',
                'label': 'IaaS',
                'title': 'Infrastructure as a Service',
                'audience': CLOUD_LAYER_AUDIENCE['iaas'],
                'color': CLOUD_LAYER_COLORS['iaas'],
                'metrics': [
                    {
                        'label': 'Count of VMR',
                        'value': kpis['vmr'],
                        'ticket_type': 'VMR',
                        'icon': 'fa-cloud',
                    },
                    {
                        'label': 'Count of PMR',
                        'value': kpis['pmr'],
                        'ticket_type': 'PMR',
                        'icon': 'fa-server',
                    },
                ],
            },
        ],
    }


def build_domain_bar_chart(rows, limit=12):
    counter = Counter(r['domain_category'] for r in rows if r['domain_category'] != EMPTY_LABEL)
    items = counter.most_common(limit)
    return {
        'labels': [k for k, _ in items] or [EMPTY_LABEL],
        'values': [v for _, v in items] or [0],
    }


def build_kpis(rows):
    by_type = Counter(r['ticket_type'] for r in rows)
    return {
        'total_requests': len(rows),
        'pmr': by_type.get('PMR', 0),
        'vmr': by_type.get('VMR', 0),
        'ocp': by_type.get('OCP', 0),
        'other': by_type.get('Other', 0) + by_type.get(EMPTY_LABEL, 0),
        'unique_projects': len({r['project_name'] for r in rows if r['project_name'] != EMPTY_LABEL}),
        'unique_managers': len({r['manager'] for r in rows if r['manager'] != EMPTY_LABEL}),
    }


def build_insights(rows, flt):
    if not rows:
        return [
            'No requests match the current filters. Try widening the date range or clearing dimension filters.',
        ]
    kpis = build_kpis(rows)
    insights = []
    total = kpis['total_requests']
    dominant_type = max(
        [('PMR', kpis['pmr']), ('VMR', kpis['vmr']), ('OCP', kpis['ocp'])],
        key=lambda x: x[1],
    )
    if total and dominant_type[1]:
        pct = round(100 * dominant_type[1] / total)
        insights.append(
            f'{dominant_type[0]} accounts for {pct}% of filtered requests ({dominant_type[1]:,} of {total:,}).',
        )

    req_counter = Counter(r['request_type'] for r in rows if r['request_type'] != EMPTY_LABEL)
    if req_counter:
        top_req, top_cnt = req_counter.most_common(1)[0]
        insights.append(
            f'Top request type: «{top_req}» with {top_cnt:,} request(s).',
        )

    domain_counter = Counter(r['domain_category'] for r in rows if r['domain_category'] != EMPTY_LABEL)
    if domain_counter:
        top_dom, dom_cnt = domain_counter.most_common(1)[0]
        insights.append(
            f'Largest infra domain: «{top_dom}» ({dom_cnt:,} requests).',
        )

    if flt.get('chart_ticket_type'):
        sel = flt['chart_ticket_type']
        if flt.get('chart_request_type'):
            insights.append(
                f'Chart selection: {sel} → {flt["chart_request_type"]} ({total:,} requests).',
            )
        else:
            insights.append(f'Chart selection: all {sel} requests ({total:,}).')

    mgr_counter = Counter(r['manager'] for r in rows if r['manager'] != EMPTY_LABEL)
    if mgr_counter:
        top_mgr, mgr_cnt = mgr_counter.most_common(1)[0]
        insights.append(f'Highest volume manager: «{top_mgr}» ({mgr_cnt:,} requests).')

    return insights[:5]


def build_ctio_api_payload(rows, flt):
    filtered = apply_filters(rows, flt)
    return {
        'success': True,
        'filters': flt,
        'kpis': build_kpis(filtered),
        'sunburst': build_sunburst_tree(filtered),
        'cloud_pyramid': build_cloud_pyramid(filtered),
        'domain_chart': build_domain_bar_chart(filtered),
        'insights': build_insights(filtered, flt),
        'filtered_count': len(filtered),
        'total_records': len(rows),
    }


def _sort_group_label(label):
    return (label == EMPTY_LABEL, label.lower())


def _resolve_root_cause_labels(rec):
    """Return (category, root_cause_type) from RCA fields / entries."""
    tier1 = _fv_from_record(rec, SK_RC_TIER1)
    tier2 = _fv_from_record(rec, SK_RC_TIER2)
    rc_category = _fv_from_record(rec, SK_RC_CATEGORY)
    entries = parse_root_cause_entries(rec.field_values or {})
    if entries:
        latest = entries[-1]
        tier1 = (latest.get('category') or latest.get('root_cause_type_tier1') or tier1).strip()
        tier2 = (
            latest.get('specific_cause') or latest.get('root_cause_type_tier2') or tier2
        ).strip()
    category = rc_category or tier1 or EMPTY_LABEL
    root_type = tier2 or EMPTY_LABEL
    return category, root_type


def build_ism_row(rec):
    base = build_executive_row(rec)
    category, root_type = _resolve_root_cause_labels(rec)
    ticket_type = _resolve_ticket_type_raw(rec)
    return {
        **base,
        'ticket_type': ticket_type,
        'ticket_type_raw': ticket_type,
        'ticket_title': _fv_from_record(rec, SK_TICKET_TITLE) or '—',
        'age': _fv_from_record(rec, SK_AGE) or '—',
        'risk': _fv_from_record(rec, SK_RISK) or EMPTY_LABEL,
        'current_processor': _fv_from_record(rec, SK_PROCESSOR) or '—',
        'root_cause_category': category,
        'root_cause_type': root_type,
    }


def load_ism_rows(queryset=None):
    return [build_ism_row(rec) for rec in iter_executive_dashboard_records(queryset)]


def build_ism_grid_groups(rows):
    """Nest tickets under Root Cause Category → Root Cause Type."""
    tree = defaultdict(lambda: defaultdict(list))
    for row in rows:
        tree[row['root_cause_category']][row['root_cause_type']].append(row)

    groups = []
    for category in sorted(tree.keys(), key=_sort_group_label):
        type_blocks = []
        for root_type in sorted(tree[category].keys(), key=_sort_group_label):
            ticket_rows = sorted(tree[category][root_type], key=lambda r: r['ticket_id'].lower())
            type_blocks.append({
                'type_label': root_type,
                'count': len(ticket_rows),
                'rows': ticket_rows,
            })
        groups.append({
            'category_label': category,
            'count': sum(block['count'] for block in type_blocks),
            'types': type_blocks,
        })
    return groups


def build_ism_summary(groups, filtered_rows):
    filtered_count = len(filtered_rows)
    categories = len(groups)
    types = len({
        (r.get('root_cause_type') or EMPTY_LABEL)
        for r in filtered_rows
    })
    unspecified = sum(
        1 for r in filtered_rows
        if (r.get('root_cause_category') or EMPTY_LABEL) == EMPTY_LABEL
    )
    return {
        'filtered_count': filtered_count,
        'category_count': categories,
        'type_count': types,
        'unspecified_count': unspecified,
    }


def build_ism_api_payload(rows, flt):
    filtered = apply_filters(rows, flt)
    groups = build_ism_grid_groups(filtered)
    return {
        'success': True,
        'filters': flt,
        'summary': build_ism_summary(groups, filtered),
        'groups': groups,
        'rows': sorted(filtered, key=lambda r: r['ticket_id'].lower()),
        'filtered_count': len(filtered),
        'total_records': len(rows),
    }


def _season_label(season_key):
    for key, label, *_rest in SEASONS:
        if key == season_key:
            return label
    return season_key or '—'


def _season_date_bounds(year, season_key):
    try:
        year = int(year)
    except (TypeError, ValueError):
        year = date.today().year
    season_key = (season_key or '').strip().lower()
    for key, _label, start_m, end_m in SEASONS:
        if key != season_key:
            continue
        if start_m <= end_m:
            d_from = date(year, start_m, 1)
            d_to = date(year, end_m, calendar.monthrange(year, end_m)[1])
        else:
            d_from = date(year, start_m, 1)
            d_to = date(year + 1, end_m, calendar.monthrange(year + 1, end_m)[1])
        return d_from, d_to
    return date(year, 1, 1), date(year, 12, 31)


def _iso_week_start(iso_year, iso_week):
    jan4 = date(iso_year, 1, 4)
    week1_monday = jan4 - timedelta(days=jan4.isocalendar()[2] - 1)
    return week1_monday + timedelta(weeks=iso_week - 1)


def _iter_iso_weeks_between(d_from, d_to):
    """Sorted unique (iso_year, iso_week) keys overlapping [d_from, d_to]."""
    if not d_from or not d_to or d_from > d_to:
        return []
    cur = d_from
    while cur.weekday() != 0:
        cur -= timedelta(days=1)
    keys = []
    seen = set()
    while cur <= d_to:
        iso = cur.isocalendar()
        key = (iso[0], iso[1])
        if key not in seen:
            seen.add(key)
            keys.append(key)
        cur += timedelta(days=7)
    end_iso = d_to.isocalendar()
    end_key = (end_iso[0], end_iso[1])
    if end_key not in seen:
        keys.append(end_key)
    keys.sort()
    return keys


def resolve_dashboard_activity_range(flt):
    """Date bounds for user-activity trend (matches ISM date filter modes)."""
    mode = (flt.get('date_mode') or 'year').strip().lower()
    today = date.today()
    try:
        year = int(flt.get('year') or today.year)
    except (TypeError, ValueError):
        year = today.year

    if mode == 'range':
        d_from = _parse_create_date(flt.get('date_from'))
        d_to = _parse_create_date(flt.get('date_to'))
        if not d_from:
            d_from = date(year, 1, 1)
        if not d_to:
            d_to = today
    elif mode == 'season':
        d_from, d_to = _season_date_bounds(year, flt.get('season') or 'spring')
    elif mode == 'month':
        try:
            month = int(flt.get('month') or 1)
        except (TypeError, ValueError):
            month = 1
        month = max(1, min(12, month))
        d_from = date(year, month, 1)
        d_to = date(year, month, calendar.monthrange(year, month)[1])
    elif mode == 'week':
        try:
            week = int(flt.get('week') or 1)
        except (TypeError, ValueError):
            week = 1
        week = max(1, min(53, week))
        d_from = _iso_week_start(year, week)
        d_to = d_from + timedelta(days=6)
    elif mode == 'day':
        d = _parse_create_date(flt.get('day') or flt.get('date_from'))
        if not d:
            d = today
        d_from = d_to = d
    else:
        d_from = date(year, 1, 1)
        d_to = date(year, 12, 31)

    if d_from > d_to:
        d_from, d_to = d_to, d_from
    start_dt = day_start(d_from)
    end_dt = day_end(d_to)
    return start_dt, end_dt, d_from, d_to


def _iter_days_between(d_from, d_to):
    """Inclusive calendar days between d_from and d_to."""
    if not d_from or not d_to or d_from > d_to:
        return []
    days = []
    cur = d_from
    while cur <= d_to:
        days.append(cur)
        cur += timedelta(days=1)
    return days


# Iranian work week: Saturday → Wednesday (exclude Thursday & Friday).
_WORK_WEEKDAYS = frozenset({5, 6, 0, 1, 2})  # Mon=0 … Sat=5, Sun=6


def _is_work_day(d):
    return d.weekday() in _WORK_WEEKDAYS


def _iter_work_days_between(d_from, d_to):
    """Inclusive work days only (Sat–Wed) between d_from and d_to."""
    return [d for d in _iter_days_between(d_from, d_to) if _is_work_day(d)]


def _work_day_axis_label(d):
    names = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
    return f'{names[d.weekday()]} {d.strftime("%d %b")}'


def _ticket_id_for_analysis(analysis):
    if not analysis:
        return ''
    tid = ticket_id_from_record(analysis)
    if not tid:
        tid = getattr(analysis, 'ticket_id', '') or ''
    return normalize_ticket_id(tid)


TREND_METRIC_LABELS = {
    'analysis': 'Ticket Analysis (create / save / update)',
    'engagement': 'Engagement logs',
    'tags': 'Tagging system (tags assigned to tickets)',
}


def _collect_user_activity_daily_buckets(start_dt, end_dt, metric='analysis'):
    """
    Daily buckets: date -> {user_id: set(activity_key)} for user-activity trend.
    metric: analysis | engagement | tags
    For analysis/engagement keys are normalized ticket ids (unique touches per ticket).
    For tags keys are TagTicket primary keys (each tag assignment counts once).
    """
    from .timezone_utils import coerce_to_app_local

    buckets = defaultdict(lambda: defaultdict(set))
    user_meta = {}
    metric = (metric or 'analysis').strip().lower()
    count_tag_assignments = metric == 'tags'

    def _record_touch(user, activity_key, when):
        if not user or not user.pk or not when or activity_key is None:
            return
        if count_tag_assignments:
            key = str(activity_key)
        else:
            key = normalize_ticket_id(activity_key)
            if not key:
                return
        loc = coerce_to_app_local(when)
        if not loc or loc < start_dt or loc > end_dt:
            return
        d = loc.date() if hasattr(loc, 'date') else loc
        if not _is_work_day(d):
            return
        buckets[d][user.pk].add(key)
        user_meta[user.pk] = _user_display(user)

    if metric == 'engagement':
        log_qs = (
            TicketAnalysisInteractionLog.objects.filter(
                created_at__gte=start_dt,
                created_at__lte=end_dt,
                user__isnull=False,
            )
            .select_related('analysis', 'user')
        )
        for log in log_qs.iterator(chunk_size=500):
            tid = _ticket_id_for_analysis(log.analysis) if log.analysis_id else ''
            _record_touch(log.user, tid, log.created_at)
    elif metric == 'tags':
        tag_qs = (
            TagTicket.objects.filter(
                created_at__gte=start_dt,
                created_at__lte=end_dt,
                created_by__isnull=False,
            )
            .select_related('created_by')
        )
        for tag in tag_qs.iterator(chunk_size=500):
            _record_touch(tag.created_by, tag.pk, tag.created_at)
    else:
        rev_qs = (
            TicketAnalysisRevision.objects.filter(
                saved_at__gte=start_dt,
                saved_at__lte=end_dt,
                saved_by__isnull=False,
            )
            .select_related('analysis', 'saved_by')
        )
        for rev in rev_qs.iterator(chunk_size=500):
            if rev.analysis_id and rev.analysis:
                tid = _ticket_id_for_analysis(rev.analysis)
                _record_touch(rev.saved_by, tid, rev.saved_at)

        rec_qs = TicketAnalysis.objects.filter(
            Q(created_at__gte=start_dt, created_at__lte=end_dt)
            | Q(updated_at__gte=start_dt, updated_at__lte=end_dt),
        ).select_related('created_by', 'updated_by')
        for rec in rec_qs.iterator(chunk_size=500):
            if rec.created_by_id and rec.created_at:
                ca = coerce_to_app_local(rec.created_at)
                if ca and start_dt <= ca <= end_dt:
                    tid = _ticket_id_for_analysis(rec)
                    _record_touch(rec.created_by, tid, rec.created_at)
            if rec.updated_by_id and rec.updated_at:
                ua = coerce_to_app_local(rec.updated_at)
                if ua and start_dt <= ua <= end_dt:
                    tid = _ticket_id_for_analysis(rec)
                    _record_touch(rec.updated_by, tid, rec.updated_at)

    return buckets, user_meta


ISM_TREND_COLORS = [
    '#0d9488', '#2563eb', '#d97706', '#7c3aed', '#dc2626', '#0891b2',
    '#ca8a04', '#db2777', '#4f46e5', '#059669', '#ea580c', '#6366f1',
]

_TREND_CHILD_LEVEL = {
    'year': 'season',
    'season': 'month',
    'month': 'week',
}

_USER_TREND_CHILD_LEVEL = {
    'year': 'season',
    'season': 'month',
    'month': 'day',
}


def _month_sort_key(raw_key):
    """Support plain month numbers ('4') and composite Jalali keys ('1405-04')."""
    text = str(raw_key or '').strip()
    if not text:
        return (0, 0)
    if '-' in text:
        parts = text.split('-')
        try:
            return (int(parts[0]), int(parts[1]))
        except (TypeError, ValueError, IndexError):
            return (0, 0)
    try:
        return (0, int(text))
    except (TypeError, ValueError):
        return (0, 0)


def _sort_trend_nodes(nodes, level):
    if level == 'year':
        nodes.sort(key=lambda n: int(n['key']))
    elif level == 'season':
        season_order = {k: i for i, (k, *_rest) in enumerate(SEASONS)}
        nodes.sort(key=lambda n: season_order.get(n['key'], 99))
    elif level == 'month':
        nodes.sort(key=lambda n: _month_sort_key(n.get('key')))
    elif level == 'week':
        nodes.sort(key=lambda n: int(str(n['key']).lstrip('Ww') or 0))
    elif level == 'day':
        nodes.sort(key=lambda n: str(n.get('key') or ''))
    return nodes


def _serialize_user_trend_drill_nodes(container, level, user_id_set=None):
    if not container:
        return []
    nodes = list(container.values())
    _sort_trend_nodes(nodes, level)
    result = []
    child_level = _USER_TREND_CHILD_LEVEL.get(level)
    for node in nodes:
        user_counts = {}
        activity_total = 0
        for uid, tids in node['users'].items():
            if user_id_set is not None and uid not in user_id_set:
                continue
            cnt = len(tids)
            if cnt <= 0:
                continue
            user_counts[str(uid)] = cnt
            activity_total += cnt
        all_activity_total = sum(len(tids) for tids in node['users'].values())
        if all_activity_total <= 0:
            continue
        entry = {
            'key': node['key'],
            'label': node['label'],
            'level': node['level'],
            'counts': user_counts,
            'total': all_activity_total,
            'filtered_total': activity_total,
        }
        if node['children'] is not None and child_level:
            children = _serialize_user_trend_drill_nodes(node['children'], child_level, user_id_set)
            if children:
                entry['children'] = children
        result.append(entry)
    return result


def _build_user_activity_drill_tree(daily_buckets, d_from, d_to, user_ids):
    """Year → Season → Month → Day (work days only, Sat–Wed)."""
    user_id_set = set(user_ids) if user_ids else None
    root = {}

    def _touch_node(container, key, label, level):
        if key not in container:
            container[key] = {
                'key': key,
                'label': label,
                'level': level,
                'users': defaultdict(set),
                'children': None if level == 'day' else {},
            }
        return container[key]

    for d in _iter_work_days_between(d_from, d_to):
        season_key = _season_key(d)
        month_num = d.month
        day_key = d.isoformat()
        day_label = _work_day_axis_label(d)

        y_node = _touch_node(root, str(d.year), str(d.year), 'year')
        s_node = _touch_node(y_node['children'], season_key, _season_label(season_key), 'season')
        m_node = _touch_node(
            s_node['children'],
            str(month_num),
            calendar.month_name[month_num],
            'month',
        )
        day_node = _touch_node(m_node['children'], day_key, day_label, 'day')

        for uid, tids in daily_buckets.get(d, {}).items():
            for node in (y_node, s_node, m_node, day_node):
                node['users'][uid].update(tids)

    return _serialize_user_trend_drill_nodes(root, 'year', user_id_set)


def _serialize_trend_drill_nodes(container, level, user_id_set=None):
    if not container:
        return []
    nodes = list(container.values())
    _sort_trend_nodes(nodes, level)
    result = []
    child_level = _TREND_CHILD_LEVEL.get(level)
    for node in nodes:
        user_counts = {}
        activity_total = 0
        for uid, tids in node['users'].items():
            if user_id_set is not None and uid not in user_id_set:
                continue
            cnt = len(tids)
            if cnt <= 0:
                continue
            user_counts[str(uid)] = cnt
            activity_total += cnt
        all_activity_total = sum(len(tids) for tids in node['users'].values())
        entry = {
            'key': node['key'],
            'label': node['label'],
            'level': node['level'],
            'counts': user_counts,
            'total': all_activity_total,
            'filtered_total': activity_total,
        }
        if node['children'] is not None and child_level:
            children = _serialize_trend_drill_nodes(node['children'], child_level, user_id_set)
            if children:
                entry['children'] = children
        result.append(entry)
    return result


def _build_ism_trend_drill_tree(buckets, week_keys, user_ids):
    """Year → Season → Month → Week tree with unique ticket counts per user."""
    user_id_set = set(user_ids) if user_ids else None
    root = {}

    def _touch_node(container, key, label, level):
        if key not in container:
            container[key] = {
                'key': key,
                'label': label,
                'level': level,
                'users': defaultdict(set),
                'children': None if level == 'week' else {},
            }
        return container[key]

    for iso_year, iso_week in week_keys:
        week_start = _iso_week_start(iso_year, iso_week)
        season_key = _season_key(week_start)
        month_num = week_start.month
        week_label = f'W{iso_week:02d}'

        y_node = _touch_node(root, str(iso_year), str(iso_year), 'year')
        s_node = _touch_node(y_node['children'], season_key, _season_label(season_key), 'season')
        m_node = _touch_node(
            s_node['children'],
            str(month_num),
            calendar.month_name[month_num],
            'month',
        )
        w_node = _touch_node(m_node['children'], week_label, week_label, 'week')

        for uid, tids in buckets.get((iso_year, iso_week), {}).items():
            for node in (y_node, s_node, m_node, w_node):
                node['users'][uid].update(tids)

    return _serialize_trend_drill_nodes(root, 'year', user_id_set)


def build_user_activity_trend(flt):
    metric = (flt.get('trend_metric') or 'analysis').strip().lower()
    if metric not in TREND_METRIC_LABELS:
        metric = 'analysis'
    start_dt, end_dt, d_from, d_to = resolve_dashboard_activity_range(flt)
    daily_buckets, user_meta = _collect_user_activity_daily_buckets(
        start_dt, end_dt, metric=metric,
    )
    day_keys = _iter_work_days_between(d_from, d_to)

    user_totals = Counter()
    for d in day_keys:
        for uid, tids in daily_buckets.get(d, {}).items():
            user_totals[uid] += len(tids)

    selected_ids = []
    for raw in flt.get('trend_user_ids') or []:
        try:
            selected_ids.append(int(raw))
        except (TypeError, ValueError):
            pass
    if selected_ids:
        user_ids = selected_ids
    else:
        user_ids = [uid for uid, _cnt in user_totals.most_common(12)]

    drill_tree = _build_user_activity_drill_tree(daily_buckets, d_from, d_to, user_ids)

    series = []
    for idx, uid in enumerate(user_ids):
        label = user_meta.get(uid) or f'User #{uid}'
        series.append({
            'user_id': uid,
            'name': label,
            'color': ISM_TREND_COLORS[idx % len(ISM_TREND_COLORS)],
        })

    grand_total = sum(node.get('total', 0) for node in drill_tree)
    metric_label = TREND_METRIC_LABELS.get(metric, metric)

    return {
        'success': True,
        'date_from': d_from.isoformat(),
        'date_to': d_to.isoformat(),
        'date_mode': (flt.get('date_mode') or 'year').strip().lower(),
        'trend_metric': metric,
        'metric_label': metric_label,
        'drill_tree': drill_tree,
        'day_count': len(day_keys),
        'work_day_count': len(day_keys),
        'users': [
            {'id': uid, 'label': user_meta.get(uid) or f'User #{uid}'}
            for uid in sorted(user_meta.keys(), key=lambda u: user_meta.get(u, '').lower())
        ],
        'series': series,
        'total_series': {
            'name': 'Total Activity',
            'color': '#0f172a',
        },
        'grand_total': grand_total,
    }
