"""Views for Ticket Analysis module."""
import logging
from functools import wraps

from django.contrib.auth.decorators import login_required
from datetime import datetime

from django.db import IntegrityError
from django.db.models import Count, Max, Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from .models import CodeProj, TicketAnalysis, TicketAnalysisInteractionLog, TicketAnalysisOption, TicketAnalysisRevision
from .ta_page_cache import (
    ensure_ta_defaults_once,
    get_cached_dashboard_context,
    get_cached_options_map,
    get_cached_tag_options,
    invalidate_dashboard_cache,
    invalidate_options_map,
    invalidate_tag_options_cache,
)
from .permissions import (
    TICKET_ANALYSIS_PAGE_NAME,
    can_manage_ticket_analysis_combo_options,
    can_manage_ticket_analysis_tagging_system,
    can_use_ticket_analysis_engagement_fab,
    can_view_ticket_analysis_activity_users,
    check_page_permission,
    require_page_permission,
)
from .ticket_analysis_tagging import (
    build_tag_cascade_map,
    build_tag_options_payload,
    create_tag_ticket,
    delete_major_option,
    delete_minor_option,
    ensure_default_tag_options,
    list_tags_for_ticket,
    save_major_option,
    save_minor_option,
    update_tag_ticket,
)
from .ticket_analysis_activity import (
    ACTIVITY_USER_ALL,
    build_activity_api_response,
    build_admin_engagement_log_groups,
    build_all_activity_api_response,
    can_view_other_users_activity,
    display_attachment_filename,
    list_activity_users,
    log_activity_interaction,
    parse_activity_tag_filters,
    resolve_activity_date_range,
    resolve_activity_target_user,
)
from .ticket_analysis_constants import (
    TICKET_ANALYSIS_ACTIVITY_ICON_STATIC,
    TICKET_ANALYSIS_ACTIVITY_NAV_ICON_STATIC,
    TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT,
    TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_INITIAL_LIMIT,
    TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_FILTER_LIMIT,
    TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_INITIAL_LIMIT,
    TICKET_ANALYSIS_CLEAR_FILTER_ICON_STATIC,
    TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET,
    TICKET_ANALYSIS_INTERACTION_TYPES,
)
from .sdm_links import get_sdm_ticket_portal_base_url
from .timezone_utils import parse_app_date, format_jalali_datetime
from .ticket_analysis_lookup import (
    find_ticket_analysis_record,
    normalize_ticket_id,
    search_ticket_analysis_by_ticket_id,
    search_ticket_analysis_recent_ticket_ids,
    ticket_id_conflict_record,
    ticket_id_from_record,
)
from .ticket_analysis_collaboration import (
    build_admin_log_history_groups,
    build_ticket_contributor_breakdown,
    merge_field_values_scoped,
)
from .ticket_analysis_dashboard import (
    build_dashboard_context,
    build_drilldown_api_response,
    empty_dashboard_context,
)
from .ticket_analysis_constants import (
    TICKET_ANALYSIS_ACTIVITY_NAV,
    TICKET_ANALYSIS_DASHBOARD_ICON_STATIC,
    TICKET_ANALYSIS_DASHBOARD_NAV,
    TICKET_ANALYSIS_LAYER_ICON_STATIC,
    CONTEXT_LAYOUT_SECTIONS,
    ISM_ACTION_DESCRIPTION_STORAGE_KEY,
    ISM_ACTION_STORAGE_KEY,
    ROOT_CAUSE_TYPE_CASCADE,
    TICKET_ANALYSIS_LAYERS,
    build_layout_sections,
    code_project_from_field_values,
    field_form_name,
    field_storage_key,
    get_field_definition,
    inject_record_code_project_into_field_values,
    iter_ticket_analysis_fields,
    mandatory_save_fields_for_client,
    missing_mandatory_save_field_labels,
    normalize_field_values,
    operational_layer_fill_pct,
    operational_layer_fill_stats,
    option_category_key,
    prepare_ticket_analysis_field_values,
    OPERATIONAL_PROGRESS_SUBTABS,
    process_action_entries_on_save,
    process_root_cause_entries_on_save,
    resolve_active_layer_label,
    ticket_id_from_field_values,
    REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
    TICKET_ANALYSIS_ACTION_OPTIONS,
)

logger = logging.getLogger(__name__)

ACTIVE_LAYER_LABELS = {
    'operational_layer': 'Operational Layer',
    'tagging_system_layer': 'Tagging System',
    'rca_layer': 'RCA Layer',
    'improvement_layer': 'Improvement Layer',
}


def _user_display(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_authenticated:
        return '—'
    return (user.get_full_name() or '').strip() or user.get_username() or '—'


def _merge_field_values(existing, incoming):
    """Keep prior saves; apply only non-empty fields from this save."""
    merged = dict(existing or {})
    for key, val in (incoming or {}).items():
        if val is not None and str(val).strip() != '':
            merged[key] = str(val).strip()
    return normalize_field_values(merged)


def is_ticket_analysis_page_admin(user):
    """Staff/superuser or explicit Ticket Analysis admin field permissions."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    return (
        can_view_ticket_analysis_activity_users(user)
        or can_manage_ticket_analysis_combo_options(user)
        or can_manage_ticket_analysis_tagging_system(user)
    )


def _last_changed_field_label(prev_field_values, curr_field_values):
    prev = normalize_field_values(prev_field_values or {})
    curr = normalize_field_values(curr_field_values or {})
    last_label = '—'
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        key = field_storage_key(layer_key, subtab_key, fld['key'])
        prev_val = str(prev.get(key, '')).strip()
        curr_val = str(curr.get(key, '')).strip()
        if prev_val != curr_val and curr_val:
            last_label = fld.get('label') or fld['key']
    return last_label


def _revision_to_dict(rev, prev_field_values=None):
    field_values = rev.field_values or {}
    op_stats = operational_layer_fill_stats(field_values)
    return {
        'id': rev.id,
        'revision_number': rev.revision_number,
        'saved_at': rev.saved_at.isoformat() if rev.saved_at else '',
        'saved_by': _user_display(rev.saved_by),
        'active_layer': rev.active_layer or '',
        'active_layer_label': resolve_active_layer_label(rev.active_layer, field_values),
        'last_changed_field': _last_changed_field_label(prev_field_values, field_values),
        'operational_fill_pct': op_stats['pct'],
        'operational_filled': op_stats['filled'],
        'operational_total': op_stats['total'],
    }


def _revisions_for_record(record, limit=25):
    if not record or not record.pk:
        return []
    revs_desc = list(
        record.revisions.select_related('saved_by').order_by('-revision_number')[:limit],
    )
    if not revs_desc:
        return []
    prev_nums = [r.revision_number - 1 for r in revs_desc if r.revision_number > 1]
    prev_by_num = {}
    if prev_nums:
        prev_by_num = {
            r.revision_number: r
            for r in record.revisions.filter(revision_number__in=prev_nums).only(
                'revision_number', 'field_values',
            )
        }
    rows = []
    for rev in revs_desc:
        prev_rev = prev_by_num.get(rev.revision_number - 1)
        prev_fv = prev_rev.field_values if prev_rev else {}
        rows.append(_revision_to_dict(rev, prev_fv))
    return rows


def _log_history_row_from_revision(rev, prev_field_values=None):
    fv = rev.field_values or {}
    prev_fv = prev_field_values or {}
    analysis = rev.analysis
    tid = (
        ticket_id_from_record(analysis) if analysis
        else ticket_id_from_field_values(fv) or '—'
    )
    norm_fv = normalize_field_values(fv)
    ticket_title = (
        norm_fv.get('operational_layer.context.ticket_title') or ''
    ).strip() or '—'
    project_name = (
        norm_fv.get('operational_layer.context.project_name') or ''
    ).strip() or '—'
    op_stats = operational_layer_fill_stats(fv)
    layer_key = rev.active_layer or ''
    return {
        'record_id': analysis.id if analysis else rev.analysis_id,
        'revision_number': rev.revision_number,
        'ticket_id': tid,
        'ticket_title': ticket_title,
        'project_name': project_name,
        'saved_at': format_jalali_datetime(rev.saved_at) if rev.saved_at else '—',
        'saved_at_iso': rev.saved_at.isoformat() if rev.saved_at else '',
        'saved_by': _user_display(rev.saved_by),
        'active_layer_label': resolve_active_layer_label(layer_key, fv),
        'last_changed_field': _last_changed_field_label(prev_fv, fv),
        'operational_fill_pct': op_stats['pct'],
        'operational_filled': op_stats['filled'],
        'operational_total': op_stats['total'],
    }


def build_log_history_rows(
    saved_by_user=None,
    preset='today',
    date_from='',
    date_to='',
    ticket_id='',
    limit=None,
):
    """Log history rows (one per ticket, latest save in range). Default range: today."""
    preset = (preset or 'today').strip()
    ticket_id = normalize_ticket_id((ticket_id or '').strip())
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(
        preset, date_from, date_to,
    )
    if limit is None:
        limit = TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT

    qs = (
        TicketAnalysisRevision.objects.filter(
            saved_at__gte=start_dt,
            saved_at__lte=end_dt,
        )
        .select_related('analysis', 'saved_by')
        .order_by('-saved_at')
    )
    if saved_by_user:
        qs = qs.filter(saved_by=saved_by_user)

    if ticket_id:
        qs = qs.filter(
            Q(analysis__ticket_id__icontains=ticket_id)
            | Q(analysis__field_values__icontains=ticket_id),
        )

    revisions = list(qs[: max(limit * 12, limit)])
    seen_analysis = set()
    rows = []
    for rev in revisions:
        aid = rev.analysis_id
        if aid in seen_analysis:
            continue
        seen_analysis.add(aid)

        prev_rev = (
            TicketAnalysisRevision.objects.filter(
                analysis_id=aid,
                revision_number__lt=rev.revision_number,
            )
            .order_by('-revision_number')
            .only('field_values')
            .first()
        )
        prev_fv = prev_rev.field_values if prev_rev else {}
        rows.append(_log_history_row_from_revision(rev, prev_fv))
        if len(rows) >= limit:
            break

    return rows, resolved_preset, start_dt, end_dt


def build_admin_save_history_rows(
    limit=None,
    date_from='',
    date_to='',
    ticket_id='',
    preset='today',
):
    """Admin log history — all users' saves in date range."""
    rows, _, _, _ = build_log_history_rows(
        saved_by_user=None,
        preset=preset or 'today',
        date_from=date_from,
        date_to=date_to,
        ticket_id=ticket_id,
        limit=limit,
    )
    return rows


def _find_record_by_ticket_id(ticket_id):
    return find_ticket_analysis_record(ticket_id)


def _record_to_json(record, include_revisions=True):
    payload = {
        'id': record.id,
        'code_project': record.code_project,
        'ticket_id': record.ticket_id,
        'field_values': prepare_ticket_analysis_field_values(
            record.field_values or {},
            code_project=record.code_project,
        ),
        'updated_at': record.updated_at.isoformat() if record.updated_at else '',
        'updated_by': _user_display(record.updated_by),
        'created_by': _user_display(record.created_by),
        'revision_count': record.revisions.count() if record.pk else 0,
    }
    if include_revisions:
        payload['revisions'] = _revisions_for_record(record)
    payload['collaboration'] = build_ticket_contributor_breakdown(record)
    return payload


def _build_options_map():
    """layer.subtab.field_key -> list of option strings."""
    opts = {}
    for row in TicketAnalysisOption.objects.filter(is_active=True).order_by('sort_order', 'value'):
        key = f"{row.category}.{row.field_key}"
        opts.setdefault(key, []).append(row.value)
    return opts


def _field_options_for_form(layer_key, subtab_key, field_def, options_map):
    cat = option_category_key(layer_key, subtab_key)
    key = f"{cat}.{field_def['key']}"
    db_opts = options_map.get(key, [])
    defaults = field_def.get('default_options') or []
    merged = []
    seen = set()
    for v in db_opts + defaults:
        s = str(v).strip()
        if not s or s.lower() in seen:
            continue
        seen.add(s.lower())
        merged.append(s)
    return merged


def _subtab_input_count(fields, ism_compose_fields=None):
    n = 0
    for f in fields:
        if f.get('skip_layout') or f.get('request_spec') or f.get('ism_compose'):
            continue
        n += 2 if f.get('input_type') == 'cascade_select' else 1
    for f in ism_compose_fields or []:
        n += 1
    return n


def _build_layers_for_template(options_map, can_add_combo_options=False):
    layers = []
    for layer in TICKET_ANALYSIS_LAYERS:
        subtabs = []
        layer_field_count = 0
        for subtab in layer['subtabs']:
            fields = []
            request_spec_fields = []
            ism_compose_fields = []
            for fld in subtab['fields']:
                if fld.get('input_type') == 'cascade_select':
                    fcopy = dict(fld)
                    pk, ck = fld['parent_key'], fld['child_key']
                    fcopy['parent_form_name'] = field_form_name(layer['key'], subtab['key'], pk)
                    fcopy['child_form_name'] = field_form_name(layer['key'], subtab['key'], ck)
                    fcopy['parent_storage_key'] = field_storage_key(layer['key'], subtab['key'], pk)
                    fcopy['child_storage_key'] = field_storage_key(layer['key'], subtab['key'], ck)
                    fcopy['option_category'] = option_category_key(layer['key'], subtab['key'])
                    fields.append(fcopy)
                    continue
                fcopy = dict(fld)
                fcopy['form_name'] = field_form_name(layer['key'], subtab['key'], fld['key'])
                fcopy['storage_key'] = field_storage_key(layer['key'], subtab['key'], fld['key'])
                fcopy['option_category'] = option_category_key(layer['key'], subtab['key'])
                if fld.get('request_spec'):
                    if fld.get('input_type') == 'select':
                        fcopy['options'] = []
                        fcopy['allow_add_option'] = False
                    request_spec_fields.append(fcopy)
                    continue
                if fld.get('ism_compose'):
                    if fld.get('input_type') == 'select':
                        fcopy['options'] = _field_options_for_form(
                            layer['key'], subtab['key'], fld, options_map,
                        )
                        fcopy['allow_add_option'] = False
                    ism_compose_fields.append(fcopy)
                    continue
                if fld.get('input_type') == 'select':
                    fcopy['options'] = _field_options_for_form(
                        layer['key'], subtab['key'], fld, options_map,
                    )
                    if fld.get('allow_add_option') is False:
                        fcopy['allow_add_option'] = False
                    else:
                        fcopy['allow_add_option'] = can_add_combo_options
                fields.append(fcopy)
            if layer['key'] == 'tagging_system_layer':
                input_count = int(layer.get('compose_field_count') or 4)
            else:
                input_count = _subtab_input_count(fields, ism_compose_fields)
            layer_field_count += input_count
            layout_sections = None
            if layer['key'] == 'operational_layer' and subtab['key'] == 'context':
                layout_sections = build_layout_sections(CONTEXT_LAYOUT_SECTIONS, fields)
            subtabs.append({
                'key': subtab['key'],
                'label': subtab['label'],
                'icon': subtab.get('icon', 'fa-folder'),
                'description': subtab.get('description', ''),
                'field_count': input_count,
                'fields': fields,
                'layout_sections': layout_sections,
                'request_spec_fields': request_spec_fields,
                'ism_compose_fields': ism_compose_fields,
            })
        layers.append({
            'key': layer['key'],
            'label': layer['label'],
            'subtitle': layer.get('subtitle', ''),
            'icon': layer.get('icon', 'fa-layer-group'),
            'description': layer.get('description', ''),
            'field_count': layer_field_count,
            'has_subtabs': len(subtabs) > 0,
            'subtabs': subtabs,
        })
    return layers


def _build_layer_nav(layers):
    """Page-level nav: Operational → RCA → Improvement → Dashboard."""
    nav = []
    for layer in layers:
        nav.append({
            'key': layer['key'],
            'label': layer['label'],
            'subtitle': layer.get('subtitle', ''),
            'has_subtabs': layer['has_subtabs'],
            'icon_static': TICKET_ANALYSIS_LAYER_ICON_STATIC.get(layer['key'], ''),
            'icon': layer.get('icon', 'fa-layer-group'),
            'is_dashboard': False,
            'is_activity': False,
        })
    nav.append({
        'key': TICKET_ANALYSIS_ACTIVITY_NAV['key'],
        'label': TICKET_ANALYSIS_ACTIVITY_NAV['label'],
        'subtitle': TICKET_ANALYSIS_ACTIVITY_NAV.get('subtitle', ''),
        'has_subtabs': False,
        'icon_static': TICKET_ANALYSIS_ACTIVITY_NAV.get('icon_static', ''),
        'icon': 'fa-history',
        'is_dashboard': False,
        'is_activity': True,
    })
    nav.append({
        'key': TICKET_ANALYSIS_DASHBOARD_NAV['key'],
        'label': TICKET_ANALYSIS_DASHBOARD_NAV['label'],
        'subtitle': TICKET_ANALYSIS_DASHBOARD_NAV.get('subtitle', ''),
        'has_subtabs': False,
        'icon_static': TICKET_ANALYSIS_DASHBOARD_ICON_STATIC,
        'icon': 'fa-chart-pie',
        'is_dashboard': True,
        'is_activity': False,
    })
    return nav


def _deny_ticket_analysis_json(request, message='شما دسترسی به Ticket Analysis را ندارید.'):
    return JsonResponse({'success': False, 'message': message}, status=403)


def _require_ticket_analysis_ajax(view_func):
    """AJAX endpoints: page access required."""
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _deny_ticket_analysis_json(request, 'برای دسترسی باید وارد شوید.')
        if not check_page_permission(request.user, TICKET_ANALYSIS_PAGE_NAME):
            return _deny_ticket_analysis_json(request)
        return view_func(request, *args, **kwargs)
    return wrapper


EMPTY_TAG_OPTIONS = {'majors': [], 'cascade_map': {}, 'tag_comments': []}


@login_required
@require_page_permission(TICKET_ANALYSIS_PAGE_NAME)
def ticket_analysis_view(request):
    """Ticket Analysis page with Operational Layer subtabs."""
    ensure_ta_defaults_once(
        option_count_fn=lambda: TicketAnalysisOption.objects.exists(),
        ensure_options_fn=ensure_ticket_analysis_default_options,
        ensure_tags_fn=ensure_default_tag_options,
    )
    can_add_combo = can_manage_ticket_analysis_combo_options(request.user)
    can_use_engagement_fab = can_use_ticket_analysis_engagement_fab(request.user)
    options_map = get_cached_options_map(_build_options_map)
    layers = _build_layers_for_template(options_map, can_add_combo_options=can_add_combo)
    layer_nav = _build_layer_nav(layers)

    record = None
    record_id = request.GET.get('id', '').strip()
    code_project = request.GET.get('code_project', '').strip()
    ticket_id_param = normalize_ticket_id(request.GET.get('ticket_id', ''))
    deeplink_layer = (request.GET.get('layer') or '').strip()
    deeplink_subtab = (request.GET.get('subtab') or 'context').strip() or 'context'
    record_qs = TicketAnalysis.objects.select_related(
        'created_by', 'updated_by',
    ).annotate(
        revision_count=Count('revisions'),
    )
    record = None
    if ticket_id_param:
        record = _find_record_by_ticket_id(ticket_id_param)
        if record:
            record = record_qs.filter(pk=record.pk).first()
    elif record_id:
        try:
            record = record_qs.filter(pk=int(record_id)).first()
        except (TypeError, ValueError):
            record = None
    elif code_project:
        record = record_qs.filter(code_project=code_project).order_by('-updated_at').first()

    field_values = prepare_ticket_analysis_field_values(
        (record.field_values if record else {}) or {},
        code_project=record.code_project if record else None,
    )

    ta_page_admin = is_ticket_analysis_page_admin(request.user)
    ta_activity_allow_all = can_view_other_users_activity(request.user)

    return render(request, 'services/ticket_analysis.html', {
        'layers': layers,
        'layer_nav': layer_nav,
        'record': record,
        'field_values': field_values,
        'recent_records': [],
        'rca_cascade_map': ROOT_CAUSE_TYPE_CASCADE,
        'dashboard': empty_dashboard_context(),
        'ta_can_add_combo_options': can_add_combo,
        'can_use_ticket_analysis_engagement_fab': can_use_engagement_fab,
        'ta_activity_users': [],
        'ta_activity_allow_all_users': ta_activity_allow_all,
        'ta_can_pick_activity_user': True,
        'ta_activity_self_user_id': request.user.pk,
        'ta_activity_icons': TICKET_ANALYSIS_ACTIVITY_ICON_STATIC,
        'ta_activity_nav_icon': TICKET_ANALYSIS_ACTIVITY_NAV_ICON_STATIC,
        'ta_interaction_types': TICKET_ANALYSIS_INTERACTION_TYPES,
        'ta_interaction_progress_target': TICKET_ANALYSIS_INTERACTION_PROGRESS_TARGET,
        'ta_sdm_ticket_portal_base_url': get_sdm_ticket_portal_base_url(),
        'ta_is_ticket_analysis_admin': ta_page_admin,
        'ta_clear_filter_icon': TICKET_ANALYSIS_CLEAR_FILTER_ICON_STATIC,
        'ta_required_save_fields': mandatory_save_fields_for_client(options_map),
        'initial_collaboration': build_ticket_contributor_breakdown(record) if record else None,
        'ta_action_options': TICKET_ANALYSIS_ACTION_OPTIONS,
        'ta_request_type_options': REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE,
        'tag_cascade_map': {},
        'tag_options': EMPTY_TAG_OPTIONS,
        'deeplink_ticket_id': ticket_id_param,
        'deeplink_layer': deeplink_layer,
        'deeplink_subtab': deeplink_subtab,
    })


def _ticket_id_search_groups(hits):
    groups_map = {}
    order = []
    for hit in hits:
        category = (hit.get('ticket_type') or 'Other').strip() or 'Other'
        if category not in groups_map:
            groups_map[category] = []
            order.append(category)
        label = hit['ticket_id']
        extra = []
        if hit.get('ticket_title'):
            extra.append(hit['ticket_title'][:72])
        if hit.get('code_project'):
            extra.append(hit['code_project'])
        if extra:
            label = f"{hit['ticket_id']} — {' · '.join(extra)}"
        groups_map[category].append({
            'id': hit['ticket_id'],
            'text': label,
            'record_id': hit['record_id'],
        })

    def _sort_key(name):
        return (name == 'Other', name)

    groups = []
    for category in sorted(order, key=_sort_key):
        children = groups_map.get(category) or []
        groups.append({
            'text': f'{category} ({len(children)})',
            'children': children,
        })
    return groups


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_search_ticket_ids(request):
    """Grouped ticket-id suggestions for Record tab Open-by-Ticket-ID search."""
    q = normalize_ticket_id(request.GET.get('q', ''))
    try:
        limit = min(int(request.GET.get('limit', 40)), 60)
    except (TypeError, ValueError):
        limit = 40

    if q and len(q) < 2:
        groups = []
    elif not q:
        hits = search_ticket_analysis_recent_ticket_ids(limit=min(limit, 20))
        groups = _ticket_id_search_groups(hits)
    else:
        hits = search_ticket_analysis_by_ticket_id(q, limit=limit)
        groups = _ticket_id_search_groups(hits)

    return JsonResponse({'success': True, 'groups': groups, 'results': groups})


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_check_ticket_id(request):
    """Check whether a Ticket ID is available (no duplicate)."""
    tid = normalize_ticket_id(request.GET.get('ticket_id', ''))
    if not tid:
        return JsonResponse({'success': True, 'available': True, 'ticket_id': ''})
    exclude_pk = None
    raw_rid = (request.GET.get('record_id') or '').strip()
    if raw_rid:
        try:
            exclude_pk = int(raw_rid)
        except (TypeError, ValueError):
            exclude_pk = None
    conflict = ticket_id_conflict_record(tid, exclude_pk=exclude_pk)
    if conflict:
        display_tid = ticket_id_from_record(conflict) or tid
        return JsonResponse({
            'success': True,
            'available': False,
            'ticket_id': tid,
            'existing_record_id': conflict.pk,
            'existing_ticket_id': display_tid,
            'message': (
                f'Ticket ID "{display_tid}" already exists (record #{conflict.pk}).'
            ),
        })
    return JsonResponse({
        'success': True,
        'available': True,
        'ticket_id': tid,
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_admin_save_history(request):
    """Log history — admin sees all saves; normal users see their own."""
    preset = (request.GET.get('preset') or 'today').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    ticket_id = request.GET.get('ticket_id', '').strip()
    is_admin = is_ticket_analysis_page_admin(request.user)
    if is_admin:
        groups, resolved_preset, start_dt, end_dt = build_admin_log_history_groups(
            preset=preset,
            date_from=date_from,
            date_to=date_to,
            ticket_id=ticket_id,
        )
        return JsonResponse({
            'success': True,
            'groups': groups,
            'rows': [],
            'total': len(groups),
            'has_filter': True,
            'is_admin': True,
            'preset': resolved_preset,
            'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
            'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
            'initial_limit': TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT,
        })
    saved_by = request.user
    rows, resolved_preset, start_dt, end_dt = build_log_history_rows(
        saved_by_user=saved_by,
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        ticket_id=ticket_id,
    )
    return JsonResponse({
        'success': True,
        'rows': rows,
        'groups': [],
        'total': len(rows),
        'has_filter': True,
        'is_admin': False,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        'initial_limit': TICKET_ANALYSIS_ADMIN_SAVE_HISTORY_FILTER_LIMIT,
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_admin_engagement_logs(request):
    """Filtered admin list of user engagement logs (description + attachments)."""
    if not is_ticket_analysis_page_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    groups = build_admin_engagement_log_groups(
        preset=(request.GET.get('preset') or 'today').strip(),
        date_from=request.GET.get('date_from', '').strip(),
        date_to=request.GET.get('date_to', '').strip(),
        ticket_id=request.GET.get('ticket_id', '').strip(),
        user_id=request.GET.get('user_id', '').strip(),
        interaction_type=request.GET.get('interaction_type', '').strip(),
    )
    preset = (request.GET.get('preset') or 'today').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    start_dt, end_dt, resolved_preset = resolve_activity_date_range(preset, date_from, date_to)
    has_extra = bool(
        request.GET.get('ticket_id', '').strip()
        or request.GET.get('user_id', '').strip()
        or request.GET.get('interaction_type', '').strip()
    )
    total_logs = sum(g.get('log_count', 0) for g in groups)
    return JsonResponse({
        'success': True,
        'groups': groups,
        'total': len(groups),
        'total_logs': total_logs,
        'has_filter': True,
        'preset': resolved_preset,
        'date_from': start_dt.strftime('%Y-%m-%d') if start_dt else '',
        'date_to': end_dt.strftime('%Y-%m-%d') if end_dt else '',
        'has_extra_filter': has_extra,
        'initial_limit': TICKET_ANALYSIS_ADMIN_ENGAGEMENT_LOG_FILTER_LIMIT,
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_engagement_log_attachment(request, log_id):
    """Download attachment from an engagement log (admin only)."""
    if not is_ticket_analysis_page_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
    log = TicketAnalysisInteractionLog.objects.filter(pk=log_id).first()
    if not log or not log.attachment:
        return JsonResponse({'success': False, 'message': 'Attachment not found.'}, status=404)
    filename = display_attachment_filename(log.attachment.name) or 'attachment'
    try:
        return FileResponse(
            log.attachment.open('rb'),
            as_attachment=True,
            filename=filename,
        )
    except FileNotFoundError:
        return JsonResponse({'success': False, 'message': 'File missing on server.'}, status=404)


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_activity_list(request):
    """Filtered list of tickets the user entered or saved work on."""
    user_id_param = request.GET.get('user_id', '').strip()
    tag_major_id = request.GET.get('tag_major_id', '').strip()
    tag_minor_id = request.GET.get('tag_minor_id', '').strip()
    tag_comment = request.GET.get('tag_comment', '').strip()
    tag_filters = parse_activity_tag_filters(
        request.GET.get('tag_filters', '').strip(),
        tag_major_id,
        tag_minor_id,
        tag_comment,
    )
    if user_id_param.lower() == ACTIVITY_USER_ALL:
        if not can_view_other_users_activity(request.user):
            return JsonResponse({'success': False, 'message': 'Not allowed.'}, status=403)
        payload = build_all_activity_api_response(
            preset=request.GET.get('preset', '').strip(),
            date_from=request.GET.get('date_from', '').strip(),
            date_to=request.GET.get('date_to', '').strip(),
            tag_filters=tag_filters,
        )
        return JsonResponse(payload)

    target = resolve_activity_target_user(request.user, user_id_param)
    if not target:
        return JsonResponse({'success': False, 'message': 'User not found.'}, status=400)
    payload = build_activity_api_response(
        target,
        preset=request.GET.get('preset', '').strip(),
        date_from=request.GET.get('date_from', '').strip(),
        date_to=request.GET.get('date_to', '').strip(),
        tag_filters=tag_filters,
    )
    return JsonResponse(payload)


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_activity_interaction(request):
    """Log phone / email / meeting engagement with description and optional attachment."""
    target = request.user

    try:
        record_id = int(request.POST.get('record_id', '').strip())
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Invalid record.'}, status=400)

    interaction_type = (request.POST.get('interaction_type', '') or '').strip().lower()
    if interaction_type not in TICKET_ANALYSIS_INTERACTION_TYPES:
        return JsonResponse({'success': False, 'message': 'Invalid interaction type.'}, status=400)

    description = (request.POST.get('description', '') or '').strip()
    escalate_to = (request.POST.get('escalate_to', '') or '').strip()
    attachment = request.FILES.get('attachment')

    result = log_activity_interaction(
        target, record_id, interaction_type,
        description=description,
        attachment=attachment,
        escalate_to=escalate_to,
    )
    if not result:
        return JsonResponse({'success': False, 'message': 'Record not found.'}, status=404)
    if result.get('error'):
        return JsonResponse({'success': False, 'message': result['error']}, status=400)

    return JsonResponse({
        'success': True,
        'record_id': record_id,
        'user_id': target.pk,
        **{k: v for k, v in result.items() if k != 'error'},
    })


def _recent_code_projects(limit=20):
    seen = set()
    out = []
    qs = TicketAnalysis.objects.exclude(
        code_project='',
    ).only('code_project').order_by('-updated_at')
    for code in qs.values_list('code_project', flat=True)[: limit * 3]:
        code = (code or '').strip()
        if not code or code in seen:
            continue
        seen.add(code)
        out.append(code)
        if len(out) >= limit:
            break
    return out


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_page_bootstrap(request):
    """Deferred data for Ticket Analysis (after first paint)."""
    admin = is_ticket_analysis_page_admin(request.user)
    tag_options = get_cached_tag_options(
        request.user.pk,
        admin,
        lambda: build_tag_options_payload(request.user, include_comments=False),
    )
    return JsonResponse({
        'success': True,
        'recent_code_projects': _recent_code_projects(),
        'tag_options': tag_options,
        'activity_users': list_activity_users(request.user),
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_dashboard_data(request):
    """Load full dashboard aggregates on demand (not on initial page GET)."""
    return JsonResponse({
        'success': True,
        'dashboard': get_cached_dashboard_context(build_dashboard_context),
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_dashboard_drilldown(request):
    """Hierarchical heatmap drill-down + interpretation."""
    from .ticket_analysis_dashboard import ORG_DRILL_KEYS, build_drilldown_api_response

    category = (request.GET.get('category') or '').strip()
    risk = (request.GET.get('risk') or '').strip()
    org_kwargs = {
        key: (request.GET.get(f'org_{key}') or '').strip()
        for key in ORG_DRILL_KEYS
    }
    return JsonResponse(build_drilldown_api_response(category, risk, **org_kwargs))


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_load(request):
    """Load saved record by ticket_id, database id, or code_project."""
    ticket_id = normalize_ticket_id(request.GET.get('ticket_id', ''))
    record_id = request.GET.get('id', '').strip()
    code_project = request.GET.get('code_project', '').strip()
    record = None
    if ticket_id:
        record = _find_record_by_ticket_id(ticket_id)
    elif record_id:
        try:
            record = TicketAnalysis.objects.filter(pk=int(record_id)).first()
        except (TypeError, ValueError):
            pass
    elif code_project:
        record = TicketAnalysis.objects.filter(code_project=code_project).order_by('-updated_at').first()
    if not record:
        return JsonResponse({
            'success': False,
            'message': 'Record not found. Check Ticket ID (e.g. MCI-PMR-20241005-00003).',
        })
    return JsonResponse({
        'success': True,
        'record': _record_to_json(record),
    })


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_add_option(request):
    """Add new ComboBox option for a Ticket Analysis field (admin permission only)."""
    if not can_manage_ticket_analysis_combo_options(request.user):
        return JsonResponse({
            'success': False,
            'message': 'فقط کاربران ادمین Ticket Analysis می‌توانند گزینه جدید به لیست اضافه کنند.',
        }, status=403)
    category = (request.POST.get('category') or '').strip()
    field_key = (request.POST.get('field_key') or '').strip()
    value = (request.POST.get('value') or '').strip()
    if not category or not field_key or not value:
        return JsonResponse({'success': False, 'message': 'Category, field and value are required.'})
    fld_def = get_field_definition(category, field_key)
    if not fld_def:
        return JsonResponse({'success': False, 'message': 'Invalid field.'})
    input_type = fld_def.get('input_type')
    if input_type == 'cascade_select':
        if field_key != fld_def.get('child_key'):
            return JsonResponse({
                'success': False,
                'message': 'Only the second Root Cause Type list accepts new values.',
            })
        input_type = 'select'
    if input_type != 'select':
        return JsonResponse({'success': False, 'message': 'This field is not a ComboBox.'})

    existing = TicketAnalysisOption.objects.filter(
        category=category, field_key=field_key, value__iexact=value,
    ).first()
    if existing:
        return JsonResponse({
            'success': True,
            'message': 'Option already exists.',
            'value': existing.value,
            'exists': True,
        })

    max_order = TicketAnalysisOption.objects.filter(
        category=category, field_key=field_key,
    ).count()
    opt = TicketAnalysisOption.objects.create(
        category=category,
        field_key=field_key,
        value=value,
        sort_order=max_order,
        created_by=request.user if request.user.is_authenticated else None,
    )
    invalidate_options_map()
    return JsonResponse({
        'success': True,
        'message': 'Option added.',
        'value': opt.value,
        'exists': False,
    })


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_options(request):
    ensure_ta_defaults_once(
        option_count_fn=lambda: TicketAnalysisOption.objects.exists(),
        ensure_options_fn=ensure_ticket_analysis_default_options,
        ensure_tags_fn=ensure_default_tag_options,
    )
    admin = is_ticket_analysis_page_admin(request.user)
    payload = get_cached_tag_options(
        request.user.pk,
        admin,
        lambda: build_tag_options_payload(request.user),
    )
    payload['success'] = True
    return JsonResponse(payload)


@login_required
@require_GET
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_list(request):
    rows = list_tags_for_ticket(
        ticket_id=request.GET.get('ticket_id', '').strip(),
        analysis_id=request.GET.get('analysis_id', '').strip(),
    )
    return JsonResponse({'success': True, 'tags': rows})


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_submit(request):
    row, err = create_tag_ticket(
        ticket_id=request.POST.get('ticket_id', '').strip(),
        major_option_id=request.POST.get('major_option_id', '').strip(),
        minor_option_id=request.POST.get('minor_option_id', '').strip(),
        analysis_id=request.POST.get('analysis_id', '').strip(),
        score=request.POST.get('score', '').strip(),
        comment=request.POST.get('comment', '').strip(),
        user=request.user,
    )
    if err:
        return JsonResponse({'success': False, 'message': err}, status=400)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'message': 'Tag saved.', 'tag': row})


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_major_save(request):
    row, err = save_major_option(
        request.user,
        option_id=request.POST.get('option_id', '').strip() or None,
        name=request.POST.get('name', '').strip(),
        sort_order=int(request.POST.get('sort_order', 0) or 0),
        is_active=(request.POST.get('is_active', '1').strip() not in ('0', 'false', 'False')),
        selection_mode=request.POST.get('selection_mode', '').strip() or 'single',
    )
    if err:
        return JsonResponse({'success': False, 'message': err}, status=403 if 'Admin' in err else 400)
    invalidate_tag_options_cache()
    return JsonResponse({
        'success': True,
        'major': row,
        'options': build_tag_options_payload(request.user),
    })


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_major_delete(request):
    err = delete_major_option(request.user, request.POST.get('option_id', '').strip())
    if err:
        return JsonResponse({'success': False, 'message': err}, status=403 if 'Admin' in err else 400)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'options': build_tag_options_payload(request.user)})


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_minor_save(request):
    wg_raw = request.POST.get('work_group_ids', '').strip()
    row, err = save_minor_option(
        request.user,
        option_id=request.POST.get('option_id', '').strip() or None,
        major_id=request.POST.get('major_id', '').strip(),
        name=request.POST.get('name', '').strip(),
        sort_order=int(request.POST.get('sort_order', 0) or 0),
        is_active=(request.POST.get('is_active', '1').strip() not in ('0', 'false', 'False')),
        default_score=request.POST.get('default_score', '').strip(),
        default_score_provided=('default_score' in request.POST),
        work_group_ids=[x.strip() for x in wg_raw.split(',') if x.strip()] if wg_raw or 'work_group_ids' in request.POST else None,
        selection_mode=request.POST.get('selection_mode', '').strip() or 'single',
    )
    if err:
        return JsonResponse({'success': False, 'message': err}, status=403 if 'Admin' in err else 400)
    invalidate_tag_options_cache()
    return JsonResponse({
        'success': True,
        'minor': row,
        'options': build_tag_options_payload(request.user),
    })


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_update(request):
    row, err = update_tag_ticket(
        tag_id=request.POST.get('tag_id', '').strip(),
        user=request.user,
        minor_option_id=request.POST.get('minor_option_id', '').strip() or None,
        score=request.POST.get('score', '').strip(),
        comment=request.POST.get('comment', '').strip(),
        score_provided=('score' in request.POST),
        comment_provided=('comment' in request.POST),
    )
    if err:
        return JsonResponse({'success': False, 'message': err}, status=403 if 'Admin' in err else 400)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'message': 'Tag updated.', 'tag': row})


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_tag_minor_delete(request):
    err = delete_minor_option(request.user, request.POST.get('option_id', '').strip())
    if err:
        return JsonResponse({'success': False, 'message': err}, status=403 if 'Admin' in err else 400)
    invalidate_tag_options_cache()
    return JsonResponse({'success': True, 'options': build_tag_options_payload(request.user)})


def _collect_field_values_from_post(post_data):
    values = {}
    legacy_form_aliases = {
        'field_operational_layer_context_action': ISM_ACTION_STORAGE_KEY,
        'field_operational_layer_context_action_description': ISM_ACTION_DESCRIPTION_STORAGE_KEY,
    }
    for form_name, storage_key in legacy_form_aliases.items():
        val = (post_data.get(form_name) or '').strip()
        if val and storage_key not in values:
            values[storage_key] = val
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        name = field_form_name(layer_key, subtab_key, fld['key'])
        val = (post_data.get(name) or '').strip()
        if val:
            values[field_storage_key(layer_key, subtab_key, fld['key'])] = val
    return values


@login_required
@require_POST
@_require_ticket_analysis_ajax
def ajax_ticket_analysis_save(request):
    """Merge partial field updates; append revision log per Save analysis."""
    record_id = (request.POST.get('record_id') or '').strip()
    active_layer = (request.POST.get('active_layer') or '').strip()
    active_subtab = (request.POST.get('active_subtab') or '').strip()
    if active_subtab and active_subtab not in OPERATIONAL_PROGRESS_SUBTABS:
        active_subtab = ''
    if active_layer not in ACTIVE_LAYER_LABELS:
        active_layer = ''

    incoming_values = _collect_field_values_from_post(request.POST)
    code_project = code_project_from_field_values(incoming_values)
    if not code_project:
        code_project = (request.POST.get('code_project') or '').strip()

    ticket_id = ticket_id_from_field_values(incoming_values)

    try:
        record = None
        if record_id:
            record = TicketAnalysis.objects.filter(pk=int(record_id)).first()
            if not record:
                return JsonResponse({'success': False, 'message': 'Record not found.'})
            if not code_project:
                code_project = record.code_project
            if not ticket_id:
                ticket_id = record.ticket_id
        else:
            norm_tid = normalize_ticket_id(
                ticket_id or ticket_id_from_field_values(incoming_values),
            )
            if norm_tid:
                conflict = ticket_id_conflict_record(norm_tid, exclude_pk=None)
                if conflict:
                    display_tid = ticket_id_from_record(conflict) or norm_tid
                    return JsonResponse({
                        'success': False,
                        'duplicate': True,
                        'existing_record_id': conflict.pk,
                        'existing_ticket_id': display_tid,
                        'message': (
                            f'Ticket ID "{display_tid}" already exists '
                            f'(record #{conflict.pk}). Open that record instead.'
                        ),
                    })
            elif code_project:
                record = TicketAnalysis.objects.filter(
                    code_project=code_project,
                ).order_by('-updated_at').first()

        if code_project and not str(code_project).startswith('DRAFT-'):
            if not CodeProj.objects.filter(final_code=code_project, is_deleted=False).exists():
                if not (record and record.pk and record.code_project == code_project):
                    return JsonResponse({
                        'success': False,
                        'message': f'CodeProject "{code_project}" not found in active projects.',
                    })

        if not record:
            record = TicketAnalysis(code_project=code_project, ticket_id=ticket_id)

        existing_values = normalize_field_values(record.field_values or {})
        merged_values = merge_field_values_scoped(
            existing_values,
            incoming_values,
            active_layer=active_layer,
            active_subtab=active_subtab if active_layer == 'operational_layer' else '',
        )
        replace_actions = (request.POST.get('action_entries_replace') or '').strip()
        pending_actions = (request.POST.get('action_entries_pending') or '').strip()
        merged_values = process_action_entries_on_save(
            merged_values,
            incoming_values=incoming_values,
            user=request.user,
            replace_json=replace_actions or None,
            pending_json=None if replace_actions else (pending_actions or None),
        )
        replace_root_causes = (request.POST.get('root_cause_entries_replace') or '').strip()
        merged_values = process_root_cause_entries_on_save(
            merged_values,
            incoming_values=incoming_values,
            user=request.user,
            replace_json=replace_root_causes or None,
        )
        merged_values = prepare_ticket_analysis_field_values(
            merged_values,
            code_project=code_project_from_field_values(merged_values) or code_project,
        )
        merged_ticket_id = normalize_ticket_id(
            ticket_id_from_field_values(merged_values) or ticket_id or record.ticket_id,
        )
        merged_code = code_project_from_field_values(merged_values) or code_project

        missing_required = missing_mandatory_save_field_labels(merged_values)
        if missing_required:
            return JsonResponse({
                'success': False,
                'message': 'Required fields missing: ' + ', '.join(missing_required),
                'missing_fields': missing_required,
            })

        if merged_ticket_id:
            conflict = ticket_id_conflict_record(merged_ticket_id, exclude_pk=record.pk)
            if conflict:
                display_tid = ticket_id_from_record(conflict) or merged_ticket_id
                return JsonResponse({
                    'success': False,
                    'duplicate': True,
                    'existing_record_id': conflict.pk,
                    'existing_ticket_id': display_tid,
                    'message': (
                        f'Ticket ID "{display_tid}" already exists '
                        f'(record #{conflict.pk}). Open that record instead.'
                    ),
                })

        record.code_project = merged_code
        record.ticket_id = merged_ticket_id
        record.field_values = merged_values
        if not record.pk:
            record.created_by = request.user if request.user.is_authenticated else None
        record.updated_by = request.user if request.user.is_authenticated else None
        try:
            record.save()
        except IntegrityError:
            if merged_ticket_id:
                conflict = find_ticket_analysis_record(merged_ticket_id)
                if conflict:
                    display_tid = ticket_id_from_record(conflict) or merged_ticket_id
                    return JsonResponse({
                        'success': False,
                        'duplicate': True,
                        'existing_record_id': conflict.pk,
                        'existing_ticket_id': display_tid,
                        'message': (
                            f'Ticket ID "{display_tid}" already exists '
                            f'(record #{conflict.pk}).'
                        ),
                    })
            raise

        last_rev = record.revisions.aggregate(m=Max('revision_number'))['m'] or 0
        revision_number = last_rev + 1
        revision = TicketAnalysisRevision.objects.create(
            analysis=record,
            revision_number=revision_number,
            field_values=merged_values,
            active_layer=active_layer,
            saved_by=request.user if request.user.is_authenticated else None,
        )

        try:
            from .views import log_activity
            layer_note = ACTIVE_LAYER_LABELS.get(active_layer, 'partial')
            log_activity(
                'ticket_analysis',
                f'Ticket Analysis #{record.id} rev {revision_number} ({layer_note}) '
                f'by {_user_display(request.user)} — {merged_code}',
                request,
            )
        except Exception:
            logger.debug('log_activity skipped for ticket_analysis')

        invalidate_dashboard_cache()
        from .ticket_analysis_lookup import invalidate_ticket_lookup_cache
        invalidate_ticket_lookup_cache(merged_ticket_id)

        payload = {
            'success': True,
            'message': 'Analysis saved. You can continue other layers later.',
            'record_id': record.id,
            'code_project': record.code_project,
            'revision': _revision_to_dict(revision, existing_values),
            'record': _record_to_json(record),
            'collaboration': build_ticket_contributor_breakdown(record),
        }
        return JsonResponse(payload)
    except Exception as e:
        logger.exception('ajax_ticket_analysis_save')
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_GET
def sdm_open_ticket_url_ajax(request):
    """
    JSON: {success, url, kind, process_id, workitem_index, portal_url}

    url → WorkflowFormAll (ticket + tabs, image 1)
    portal_url → process_view (optional SPA shell entry)
    """
    from .sdm_links import (
        build_sdm_quick_search_url,
        build_sdm_ticket_shell_url,
        build_sdm_workflow_form_url,
        ensure_sdm_absolute_url,
        get_stored_sdm_process_refs,
    )
    from .ticket_analysis_lookup import normalize_ticket_id

    tid = normalize_ticket_id(request.GET.get('ticket_id') or '')
    if not tid:
        return JsonResponse({'success': False, 'message': 'ticket_id required'}, status=400)

    refs = get_stored_sdm_process_refs(tid)

    if refs and refs.get('process_id'):
        pid = refs['process_id']
        wi = refs.get('workitem_index') or ''
        form_url = ensure_sdm_absolute_url(build_sdm_workflow_form_url(pid))
        shell_url = ensure_sdm_absolute_url(build_sdm_ticket_shell_url(pid, wi))
        return JsonResponse({
            'success': True,
            'url': form_url,
            'portal_url': shell_url,
            'kind': 'detail',
            'process_id': pid,
            'workitem_index': wi,
        })

    search = ensure_sdm_absolute_url(build_sdm_quick_search_url(tid))
    return JsonResponse({'success': True, 'url': search, 'portal_url': '', 'kind': 'search'})


@login_required
@require_GET
def sdm_open_ticket_view(request):
    """
    Open SDM ticket on https://sdm.mci.ir via HTML bridge (not HTTP 302).

    Loads WorkflowFormAll (full ticket + tabs). Optional ?shell=1 uses process_view.
    """
    from .sdm_links import (
        build_sdm_ticket_shell_url,
        build_sdm_workflow_form_url,
        ensure_sdm_absolute_url,
        get_stored_sdm_process_refs,
        resolve_sdm_ticket_open_url,
    )
    from .ticket_analysis_lookup import normalize_ticket_id

    tid = normalize_ticket_id(request.GET.get('ticket_id') or '')
    if not tid:
        return JsonResponse({'success': False, 'message': 'ticket_id required'}, status=400)

    use_shell = (request.GET.get('shell') or '').strip() in ('1', 'true', 'yes')
    refs = get_stored_sdm_process_refs(tid)
    if not refs or not refs.get('process_id'):
        resolve_sdm_ticket_open_url(tid)
        refs = get_stored_sdm_process_refs(tid)

    if refs and refs.get('process_id'):
        if use_shell:
            target = build_sdm_ticket_shell_url(refs['process_id'], refs.get('workitem_index') or '')
        else:
            target = build_sdm_workflow_form_url(refs['process_id'])
    else:
        target = resolve_sdm_ticket_open_url(tid)

    target = ensure_sdm_absolute_url(target)
    if not target or not target.startswith('https://sdm.mci.ir/'):
        return JsonResponse({'success': False, 'message': 'Unable to build absolute SDM URL on sdm.mci.ir'}, status=400)

    return render(request, 'services/sdm_open_redirect.html', {
        'target_url': target,
    })


def _seed_options_for_field(category, field_key, values, start_order=0):
    created = 0
    for idx, val in enumerate(values):
        v = str(val).strip()
        if not v:
            continue
        _, was_created = TicketAnalysisOption.objects.get_or_create(
            category=category,
            field_key=field_key,
            value=v,
            defaults={'sort_order': start_order + idx, 'is_active': True},
        )
        if was_created:
            created += 1
    return created


def ensure_ticket_analysis_default_options():
    """Seed default ComboBox options from constants (idempotent)."""
    created = 0
    for layer in TICKET_ANALYSIS_LAYERS:
        for subtab in layer['subtabs']:
            cat = option_category_key(layer['key'], subtab['key'])
            for fld in subtab['fields']:
                if fld.get('input_type') == 'select':
                    created += _seed_options_for_field(
                        cat, fld['key'], fld.get('default_options') or [],
                    )
                elif fld.get('input_type') == 'cascade_select':
                    created += _seed_options_for_field(
                        cat, fld['parent_key'], fld.get('parent_options') or [],
                    )
                    child_vals = []
                    for opts in (fld.get('cascade_options') or {}).values():
                        child_vals.extend(opts)
                    created += _seed_options_for_field(
                        cat, fld['child_key'], child_vals,
                    )
    return created
