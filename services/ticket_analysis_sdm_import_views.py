"""Admin views: SDM_Moj → Ticket Analysis wizard (select → preview → 2-step approve → import)."""

import json

import logging



from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse

from django.utils import timezone

from django.views.decorators.http import require_GET, require_POST

from django.db.utils import ProgrammingError



from .models import TicketAnalysisSdmImportConfig

from .ticket_analysis_bulk_import_views import _require_ta_bulk_import_admin

from .ticket_analysis_sdm_import import (

    SDM_STATUSES,

    SDM_TICKET_TYPES,

    apply_preview_view,

    build_approval_samples,

    build_bulk_import_excel_bytes,

    build_import_safety_summary,

    build_preview_summary,

    discover_sdm_rpt_tables,

    get_wizard_step,

    get_selected_ticket_type,

    has_ticket_type_selection,

    invalidate_sdm_import_approvals,

    resolve_sdm_db_name,

    run_sdm_import_safe,

)



logger = logging.getLogger(__name__)





def _get_or_create_config(user):

    try:

        config = TicketAnalysisSdmImportConfig.objects.order_by('-updated_at').first()

        if config:

            return config

        return TicketAnalysisSdmImportConfig.objects.create(

            name=f'{resolve_sdm_db_name()} → Ticket Analysis',

            source_db_alias='sdm_moj',

            created_by=user,

        )

    except ProgrammingError as exc:

        if 'ticket_analysis_sdm_import_config' in str(exc):

            raise RuntimeError(
                'Table ticket_analysis_sdm_import_config does not exist. '
                'Please run: python manage.py migrate services'
            ) from exc

        raise





def _parse_ticket_type(post) -> str:
    """Primary ticket type from explicit ticket_type field or legacy list."""
    ticket_type = (post.get('ticket_type') or '').strip().upper()
    if ticket_type:
        return ticket_type
    types = _parse_ticket_types(post)
    return types[-1] if types else ''


def _parse_ticket_types(post) -> list[str]:

    raw_list = post.getlist('enabled_ticket_types')

    if raw_list:

        return [str(x).strip().upper() for x in raw_list if str(x).strip()]

    raw = (post.get('enabled_ticket_types') or '').strip()

    if raw.startswith('['):

        return [str(x).strip().upper() for x in json.loads(raw) if str(x).strip()]

    return [x.strip().upper() for x in raw.split(',') if x.strip()]





def _parse_statuses(post) -> list[str]:

    raw_list = post.getlist('enabled_statuses')

    if raw_list:

        return [str(x).strip() for x in raw_list if str(x).strip()]

    raw = (post.get('enabled_statuses') or '').strip()

    if raw.startswith('['):

        return [str(x).strip() for x in json.loads(raw) if str(x).strip()]

    return [x.strip() for x in raw.split(',') if x.strip()]





def _selection_error_response(request, message: str):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': False, 'message': message})
    url = reverse('ticket_analysis_sdm_import')
    return redirect(f'{url}?selection_error={message[:120]}')


def _selection_changed(config, new_types: list[str], new_statuses: list[str]) -> bool:
    old_type = get_selected_ticket_type(config)
    new_type = new_types[0] if new_types else ''
    old_statuses = sorted(str(x) for x in (config.enabled_statuses or []))
    return old_type != new_type or old_statuses != sorted(new_statuses)





@_require_ta_bulk_import_admin

@require_GET

def ticket_analysis_sdm_import_view(request):

    config = _get_or_create_config(request.user)

    wizard_step = get_wizard_step(config)

    preview = build_preview_summary(config)

    approval_samples = build_approval_samples(config, limit_per_kind=5)

    safety = build_import_safety_summary(config) if config.selection_confirmed else None

    tables = discover_sdm_rpt_tables(config.source_db_alias)

    selected_ticket_type = get_selected_ticket_type(config)
    selected_types = [selected_ticket_type] if selected_ticket_type else []

    return render_context(
        request, config, wizard_step, preview, approval_samples, safety, tables,
        selected_types, selected_ticket_type,
    )





def render_context(
    request, config, wizard_step, preview, approval_samples, safety, tables,
    selected_types, selected_ticket_type,
):

    from django.shortcuts import render



    return render(request, 'services/ticket_analysis_sdm_import.html', {

        'config': config,

        'wizard_step': wizard_step,

        'preview': preview,

        'approval_samples': approval_samples,

        'safety': safety,

        'sdm_ticket_types': SDM_TICKET_TYPES,

        'sdm_statuses': SDM_STATUSES,

        'discovered_tables': tables,

        'selected_types': selected_types,

        'selected_ticket_type': selected_ticket_type,

        'schedule_choices': TicketAnalysisSdmImportConfig.SCHEDULE_CHOICES,

    })





@_require_ta_bulk_import_admin

@require_GET

def ticket_analysis_sdm_import_preview_ajax(request):

    config = _get_or_create_config(request.user)

    return JsonResponse({

        'success': True,

        'preview': build_preview_summary(config),

        'safety': build_import_safety_summary(config) if config.selection_confirmed else None,

        'wizard_step': get_wizard_step(config),

    })





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_save_selection(request):

    """Step 1: user selects ticket type(s), then preview becomes available."""

    config = _get_or_create_config(request.user)

    try:

        ticket_type = _parse_ticket_type(request.POST)

        if not ticket_type:
            return _selection_error_response(request, 'Please select a Ticket Type.')

        if ticket_type not in SDM_TICKET_TYPES:
            return _selection_error_response(request, f'Invalid ticket type: {ticket_type}.')

        new_types = [ticket_type]

        new_statuses = _parse_statuses(request.POST)

        changed = _selection_changed(config, new_types, new_statuses)

        config.selected_ticket_type = ticket_type
        config.enabled_ticket_types = new_types

        config.enabled_statuses = new_statuses or list(SDM_STATUSES)

        config.include_basic_info = request.POST.get('include_basic_info') in ('1', 'true', 'on', 'yes')

        config.include_workflow = request.POST.get('include_workflow') in ('1', 'true', 'on', 'yes')

        if changed:
            invalidate_sdm_import_approvals(config)

        config.selection_confirmed = True

        config.selection_confirmed_at = timezone.now()

        config.save(update_fields=[
            'selected_ticket_type',
            'enabled_ticket_types',
            'enabled_statuses',
            'include_basic_info',
            'include_workflow',
            'selection_confirmed',
            'selection_confirmed_at',
            'preview_approved',
            'preview_approved_at',
            'preview_approved_by',
            'is_approved',
            'approved_at',
            'approved_by',
            'sync_enabled',
            'updated_at',
        ])

        logger.info(
            'SDM import selection saved: ticket_type=%s user=%s',
            ticket_type,
            getattr(request.user, 'username', ''),
        )

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'message': 'Selection saved. Preview is ready.',
                'wizard_step': get_wizard_step(config),
                'selected_ticket_type': ticket_type,
            })

        url = reverse('ticket_analysis_sdm_import')
        return redirect(f'{url}?saved_ticket_type={ticket_type}')

    except Exception as exc:

        logger.exception('ticket_analysis_sdm_import_save_selection')

        return _selection_error_response(request, str(exc))





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_change_selection(request):

    """Go back to step 1 — change ticket types (resets approvals)."""

    config = _get_or_create_config(request.user)

    invalidate_sdm_import_approvals(config, reset_selection=True)

    config.save(update_fields=[
        'selection_confirmed', 'selection_confirmed_at',
        'preview_approved', 'preview_approved_at', 'preview_approved_by',
        'is_approved', 'approved_at', 'approved_by', 'sync_enabled',
        'selected_ticket_type', 'enabled_ticket_types', 'updated_at',
    ])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'message': 'You can select a new Ticket Type.'})

    return redirect('ticket_analysis_sdm_import')





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_approve_preview(request):

    """Step 2 approval: user confirms preview/mapping is correct."""

    config = _get_or_create_config(request.user)

    if not config.selection_confirmed or not has_ticket_type_selection(config):

        return JsonResponse({'success': False, 'message': 'Please select a Ticket Type first.'})

    config.preview_approved = True

    config.preview_approved_at = timezone.now()

    config.preview_approved_by = request.user

    config.save(update_fields=[

        'preview_approved', 'preview_approved_at', 'preview_approved_by', 'updated_at',

    ])

    return JsonResponse({

        'success': True,

        'message': 'Step 1 approved. Complete final import approval (Step 2) to proceed.',

        'wizard_step': get_wizard_step(config),

    })





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_approve_import(request):

    """Step 3 approval: final confirmation before import/schedule."""

    config = _get_or_create_config(request.user)

    if not config.preview_approved:

        return JsonResponse({'success': False, 'message': 'Please approve the preview (Step 1) first.'})

    config.is_approved = True

    config.approved_at = timezone.now()

    config.approved_by = request.user

    config.save(update_fields=['is_approved', 'approved_at', 'approved_by', 'updated_at'])

    return JsonResponse({

        'success': True,

        'message': 'Final approval granted. You can run the import now.',

        'wizard_step': get_wizard_step(config),

    })





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_save_settings(request):

    config = _get_or_create_config(request.user)

    if not config.is_approved:

        return JsonResponse({'success': False, 'message': 'Schedule settings can be saved only after final approval.'})

    try:

        config.schedule_mode = (request.POST.get('schedule_mode') or 'manual').strip()

        if config.schedule_mode not in dict(TicketAnalysisSdmImportConfig.SCHEDULE_CHOICES):

            config.schedule_mode = TicketAnalysisSdmImportConfig.SCHEDULE_MANUAL

        config.sync_enabled = request.POST.get('sync_enabled') in ('1', 'true', 'on', 'yes')

        try:

            config.sync_interval_minutes = max(5, int(request.POST.get('sync_interval_minutes') or 60))

        except (TypeError, ValueError):

            config.sync_interval_minutes = 60

        config.save()

        return JsonResponse({'success': True, 'message': 'Schedule settings saved.'})

    except Exception as exc:

        logger.exception('ticket_analysis_sdm_import_save_settings')

        return JsonResponse({'success': False, 'message': str(exc)})





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_revoke(request):

    config = _get_or_create_config(request.user)

    invalidate_sdm_import_approvals(config)

    config.save()

    return JsonResponse({'success': True, 'message': 'All approvals revoked.'})





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_run(request):

    config = _get_or_create_config(request.user)

    result = run_sdm_import_safe(config, request.user, triggered_by='manual')

    return JsonResponse(result)





@_require_ta_bulk_import_admin

@require_GET

def ticket_analysis_sdm_import_excel(request):

    config = _get_or_create_config(request.user)

    if not config.selection_confirmed or not has_ticket_type_selection(config):

        return JsonResponse({'success': False, 'message': 'Please select a Ticket Type first.'}, status=400)

    try:

        content = build_bulk_import_excel_bytes(config)

    except Exception as exc:

        logger.exception('SDM excel export failed')

        return JsonResponse({'success': False, 'message': str(exc)}, status=500)

    response = HttpResponse(

        content,

        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',

    )

    response['Content-Disposition'] = 'attachment; filename="sdm_moj_ticket_analysis_export.xlsx"'

    return response





@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_refresh_view(request):

    try:

        apply_preview_view()

        return JsonResponse({'success': True, 'message': 'SQL preview view refreshed.'})

    except Exception as exc:

        logger.exception('apply_preview_view failed')

        return JsonResponse({'success': False, 'message': str(exc)})





# Backward-compatible alias (old single-step approve → preview step)

@_require_ta_bulk_import_admin

@require_POST

def ticket_analysis_sdm_import_approve(request):

    return ticket_analysis_sdm_import_approve_preview(request)

