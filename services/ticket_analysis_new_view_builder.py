"""Management UI and AJAX for the SFTP data-view / join wizard."""
from __future__ import annotations

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .dashboard_excel_export import build_workbook_bytes, make_export_filename

from .models import TicketAnalysisNewDataView
from .permissions import can_manage_tan_sftp_data_views
from .ticket_analysis_new_view_engine import (
    PAGE_COLUMN_SLOTS,
    execute_view_definition,
    get_batch_schema,
    join_view_column_catalog,
    list_csv_sources,
    normalize_source_name,
    source_display_name,
    sanitize_join_definitions,
    validate_join_definitions,
    validate_projection_columns,
)
from .ticket_analysis_new_view_filters import (
    discover_request_type_options,
    list_ticket_types_for_batch,
)
from .ticket_analysis_new_view_suggest import SEMANTIC_GOALS, suggest_view_definition


def _access_test(user):
    return can_manage_tan_sftp_data_views(user)


def _user_can_access_view(user, view: TicketAnalysisNewDataView) -> bool:
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    return view.created_by_id == user.id


def _views_queryset_for_user(user):
    qs = TicketAnalysisNewDataView.objects.select_related('created_by').order_by('-updated_at')
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return qs[:100]
    return qs.filter(created_by=user)[:100]


@login_required
@user_passes_test(_access_test)
@require_http_methods(['GET'])
def tan_view_builder_home(request):
    views = _views_queryset_for_user(request.user)
    schema = get_batch_schema()
    return render(request, 'services/ticket_analysis_new_view_builder.html', {
        'views': views,
        'page_slots': PAGE_COLUMN_SLOTS,
        'csv_sources': list_csv_sources(),
        'batch_schema': schema,
        'semantic_goals': SEMANTIC_GOALS,
        'ticket_types_batch': list_ticket_types_for_batch(schema),
    })


@login_required
@user_passes_test(_access_test)
@require_GET
def ajax_tan_view_builder_schema(request):
    payload = get_batch_schema()
    payload['success'] = True
    payload['sources_list'] = list_csv_sources()
    return JsonResponse(payload)


@login_required
@user_passes_test(_access_test)
@require_GET
def ajax_tan_view_builder_detail(request, view_id: int):
    view = get_object_or_404(TicketAnalysisNewDataView, pk=view_id)
    if not _user_can_access_view(request.user, view):
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    return JsonResponse({
        'success': True,
        'view': {
            'id': view.id,
            'page_key': view.page_key,
            'name': view.name,
            'is_published': view.is_published,
            'definition': view.definition,
            'notes': view.notes,
            'updated_at': view.updated_at.isoformat() if view.updated_at else '',
        },
        'page_slots': PAGE_COLUMN_SLOTS.get(view.page_key, []),
    })


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_save(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)

    view_id = body.get('id')
    page_key = (body.get('page_key') or '').strip()
    name = (body.get('name') or '').strip()
    definition = body.get('definition') or {}
    notes = (body.get('notes') or '').strip()
    publish = bool(body.get('publish'))

    if page_key not in dict(TicketAnalysisNewDataView.PAGE_CHOICES):
        return JsonResponse({'success': False, 'message': 'Invalid page.'}, status=400)
    if not name:
        return JsonResponse({'success': False, 'message': 'Name is required.'}, status=400)
    if not isinstance(definition, dict):
        return JsonResponse({'success': False, 'message': 'Definition must be an object.'}, status=400)

    try:
        joins = definition.get('joins') or []
        needs_join = any(
            (j.get('source') or '').strip()
            and (j.get('left_key') or '').strip()
            and (j.get('right_key') or '').strip()
            for j in joins
        )
        validate_projection_columns(definition, require_join=needs_join)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    base = normalize_source_name(definition.get('base_source') or '')
    if not base:
        return JsonResponse({'success': False, 'message': 'Select a base CSV table.'}, status=400)

    definition['base_source'] = source_display_name(base)

    if view_id:
        view = get_object_or_404(TicketAnalysisNewDataView, pk=int(view_id))
        if not _user_can_access_view(request.user, view):
            return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    else:
        view = TicketAnalysisNewDataView(created_by=request.user)

    view.page_key = page_key
    view.name = name
    view.definition = definition
    view.notes = notes
    view.updated_by = request.user
    if publish:
        if page_key not in TicketAnalysisNewDataView.OVERLAY_PAGE_KEYS:
            return JsonResponse(
                {
                    'success': False,
                    'message': (
                        'Publish applies only to All Tickets, Actions & Logs, or Workflow. '
                        'Use Custom report for Excel export (step 5).'
                    ),
                },
                status=400,
            )
        TicketAnalysisNewDataView.objects.filter(page_key=page_key, is_published=True).exclude(
            pk=view.pk or 0,
        ).update(is_published=False)
        view.is_published = True
    elif page_key == TicketAnalysisNewDataView.PAGE_CUSTOM_REPORT:
        view.is_published = False
    view.save()

    return JsonResponse({
        'success': True,
        'id': view.id,
        'is_published': view.is_published,
        'message': 'Published.' if view.is_published else 'Saved.',
    })


def _definition_needs_join(definition: dict) -> bool:
    joins = definition.get('joins') or []
    return any(
        (j.get('source') or '').strip()
        and (j.get('left_key') or '').strip()
        and (j.get('right_key') or '').strip()
        for j in joins
    )


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_suggest(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)

    wanted = body.get('wanted') or []
    if not isinstance(wanted, list):
        return JsonResponse({'success': False, 'message': 'wanted must be a list of goal ids.'}, status=400)
    page_key = (body.get('page_key') or 'all_tickets').strip()
    base_source = (body.get('base_source') or '').strip() or None
    ticket_types = body.get('ticket_types') or []
    if not isinstance(ticket_types, list):
        ticket_types = []
    try:
        result = suggest_view_definition(
            wanted=[str(w) for w in wanted],
            page_key=page_key,
            base_source=base_source or 'NF_SYS_PROCESS.csv',
            ticket_types=[str(t) for t in ticket_types],
        )
        definition = result['definition']
        if _definition_needs_join(definition):
            validate_join_definitions(definition.get('joins') or [], require_at_least_one=True)
        return JsonResponse(
            {'success': True, **result},
            json_dumps_params={'ensure_ascii': False},
        )
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_filter_options(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)

    ticket_types = body.get('ticket_types') or []
    if not isinstance(ticket_types, list):
        return JsonResponse({'success': False, 'message': 'ticket_types must be a list.'}, status=400)
    schema = get_batch_schema()
    batch_id = (schema.get('batch_id') or '').strip()
    if not batch_id:
        return JsonResponse(
            {'success': False, 'message': 'No active SFTP batch — run sync and refresh schema.'},
            status=400,
        )
    available = list_ticket_types_for_batch(schema)
    request_options = discover_request_type_options(
        batch_id=batch_id,
        ticket_types=[str(t) for t in ticket_types],
        schema=schema,
    )
    return JsonResponse(
        {
            'success': True,
            'batch_id': batch_id,
            'ticket_types': available,
            'request_options': request_options,
        },
        json_dumps_params={'ensure_ascii': False},
    )


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_join_columns(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)
    definition = body.get('definition') or {}
    try:
        columns = join_view_column_catalog(
            definition,
            require_join=_definition_needs_join(definition),
        )
        return JsonResponse({'success': True, 'columns': columns}, json_dumps_params={'ensure_ascii': False})
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_preview(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)

    definition = body.get('definition') or {}
    if isinstance(definition, dict):
        definition = {**definition, 'joins': sanitize_join_definitions(definition.get('joins'))}
    # Hard caps: dashboard design should stay interactive (~1000 rows), not full-table.
    limit = min(int(body.get('limit') or 50), 1_000)
    join_preview = bool(body.get('join_preview'))
    if join_preview:
        all_fields = True
    else:
        all_fields = bool(body.get('all_fields', False))
    report_limit = min(int(body.get('report_limit') or 200), 1_000)
    max_base_scan = None
    if body.get('report_mode'):
        limit = report_limit
        all_fields = bool(body.get('all_fields', True))
        from .ticket_analysis_new_view_filters import effective_ticket_type_filter, normalize_view_filters

        norm_filters = normalize_view_filters(definition.get('filters'))
        scoped = bool(
            effective_ticket_type_filter(norm_filters)
            or norm_filters.get('request_by_type')
            or body.get('last_modified_from')
            or body.get('last_modified_to')
        )
        # Unscoped scans of NF_SYS_* / RawRow previously ran 30+ minutes.
        default_scan = 12_000 if scoped else 2_500
        max_base_scan = min(int(body.get('max_base_scan') or default_scan), 25_000)
    try:
        result = execute_view_definition(
            definition,
            limit=limit,
            include_all_merged_fields=bool(all_fields),
            join_preview=join_preview,
            last_modified_from=body.get('last_modified_from'),
            last_modified_to=body.get('last_modified_to'),
            max_base_scan=max_base_scan,
        )
        if not result.get('batch_id'):
            return JsonResponse(
                {
                    'success': False,
                    'message': (
                        'No active SFTP batch. Run SFTP sync first, then refresh schema in this wizard.'
                    ),
                },
                status=400,
            )
        result['preview_mode'] = 'join' if join_preview else 'view'
        return JsonResponse(
            {'success': True, 'all_fields': bool(all_fields), 'join_preview': join_preview, **result},
            json_dumps_params={'ensure_ascii': False},
        )
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_export_excel(request):
    try:
        body = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'message': 'Invalid JSON.'}, status=400)

    definition = body.get('definition') or {}
    if isinstance(definition, dict):
        definition = {**definition, 'joins': sanitize_join_definitions(definition.get('joins'))}
    view_name = (body.get('name') or 'tan_report').strip() or 'tan_report'
    try:
        joins = definition.get('joins') or []
        needs_join = any(
            (j.get('source') or '').strip()
            and (j.get('left_key') or '').strip()
            and (j.get('right_key') or '').strip()
            for j in joins
        )
        validate_projection_columns(definition, require_join=needs_join)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    try:
        from .ticket_analysis_new_view_filters import effective_ticket_type_filter, normalize_view_filters

        norm_filters = normalize_view_filters(definition.get('filters'))
        scoped = bool(
            effective_ticket_type_filter(norm_filters)
            or norm_filters.get('request_by_type')
            or body.get('last_modified_from')
            or body.get('last_modified_to')
        )
        # Never unlimited: unscoped Join Wizard export was the 30+ min path.
        max_scan = min(
            int(body.get('max_base_scan') or (20_000 if scoped else 3_000)),
            40_000 if scoped else 8_000,
        )
        export_limit = min(int(body.get('export_limit') or 1_000), 10_000)
        export_all_fields = bool(body.get('all_fields', True))
        result = execute_view_definition(
            definition,
            limit=export_limit,
            include_all_merged_fields=export_all_fields,
            last_modified_from=body.get('last_modified_from'),
            last_modified_to=body.get('last_modified_to'),
            max_base_scan=max_scan,
        )
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    if not result.get('batch_id'):
        return JsonResponse(
            {'success': False, 'message': 'No active SFTP batch.'},
            status=400,
        )

    columns = result.get('columns') or []
    headers = [c.get('label') or c.get('key') for c in columns]
    keys = [c.get('key') for c in columns]
    data_rows = []
    for row in result.get('rows') or []:
        data_rows.append([row.get(k, '') for k in keys])

    try:
        content = build_workbook_bytes([
            {
                'title': 'Report',
                'headers': headers,
                'rows': data_rows,
            },
        ])
    except RuntimeError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)

    filename = make_export_filename(view_name.replace(' ', '_')[:40])
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
@user_passes_test(_access_test)
@require_POST
def ajax_tan_view_builder_unpublish(request, view_id: int):
    view = get_object_or_404(TicketAnalysisNewDataView, pk=view_id)
    if not _user_can_access_view(request.user, view):
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)
    view.is_published = False
    view.updated_by = request.user
    view.save(update_fields=['is_published', 'updated_by', 'updated_at'])
    return JsonResponse({'success': True, 'message': 'Unpublished.'})


@login_required
@user_passes_test(_access_test)
@require_POST
def tan_view_builder_delete(request, view_id: int):
    view = get_object_or_404(TicketAnalysisNewDataView, pk=view_id)
    if not _user_can_access_view(request.user, view):
        messages.error(request, 'Access denied.')
        return redirect('tan_view_builder_home')
    view.delete()
    messages.success(request, f'Deleted view "{view.name}".')
    return redirect('tan_view_builder_home')
