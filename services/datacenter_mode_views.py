"""AJAX handlers for Service DataCenter & Mode Info on catalog pages."""
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .permissions import can_manage_sdc_cluster, can_view_sdc_cluster
from .models import (
    CodeProj,
    DataCenter,
    DataCenterServiceMode,
    ServiceAvailability,
    ServiceDataCenterMode,
    ServiceName,
)
import logging

logger = logging.getLogger(__name__)


def _service_display_name(service_code, code_proj=None):
    try:
        sn = ServiceName.objects.filter(code_project=service_code).first()
        if sn and sn.service_name:
            return sn.service_name
    except Exception:
        pass
    if code_proj is None:
        try:
            code_proj = CodeProj.objects.get(
                final_code=service_code, is_deleted=False, deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            return service_code
    try:
        return f'{code_proj.service.service_name} - {code_proj.subservice.subservice_name}'
    except Exception:
        return service_code


def _get_active_code_proj(service_code):
    return CodeProj.objects.get(
        final_code=service_code, is_deleted=False, deleted_at__isnull=True
    )


def _lookup_payload_availability(obj):
    return {'id': obj.availability_id, 'name': obj.availability_name}


def _resolve_availability(availability_id, availability_name, user):
    availability = None
    if availability_id:
        availability = ServiceAvailability.objects.filter(
            availability_id=availability_id
        ).first()
    if not availability and availability_name:
        availability = ServiceAvailability.objects.filter(
            availability_name__iexact=availability_name
        ).first()
        if not availability:
            availability = ServiceAvailability.objects.create(
                availability_name=availability_name,
                created_by=user,
            )
    return availability


def _parse_cluster(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        val = int(s)
    except (TypeError, ValueError):
        return 'invalid'
    if val < 1 or val > 99:
        return 'invalid'
    return val


def _cluster_for_request(request, cluster_raw, existing_cluster=None):
    """Return cluster value from POST if user may manage clusters; else preserve/None."""
    if not can_manage_sdc_cluster(request.user):
        return existing_cluster
    parsed = _parse_cluster(cluster_raw)
    if parsed == 'invalid':
        return 'invalid'
    return parsed


def _assignment_payload(row, include_cluster=False):
    avail = row.availability
    payload = {
        'id': row.id,
        'datacenter_id': row.datacenter_id,
        'datacenter_name': row.datacenter.name,
        'mode_id': row.mode_id,
        'mode_name': row.mode.mode_name,
        'availability_id': avail.availability_id if avail else None,
        'availability_name': avail.availability_name if avail else '',
    }
    if include_cluster:
        payload['cluster'] = row.cluster
    return payload


def _lookup_payload_dc(obj):
    return {'id': obj.datacenter_id, 'name': obj.name}


def _lookup_payload_mode(obj):
    return {'id': obj.mode_id, 'name': obj.mode_name}


def _assignment_exists(service_code, datacenter, mode, availability, exclude_id=None):
    qs = ServiceDataCenterMode.objects.filter(
        service_code=service_code,
        datacenter=datacenter,
        mode=mode,
        availability=availability,
        is_deleted=False,
    )
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs.exists()


def _find_revived_assignment(service_code, datacenter, mode, availability):
    return ServiceDataCenterMode.objects.filter(
        service_code=service_code,
        datacenter=datacenter,
        mode=mode,
        availability=availability,
        is_deleted=True,
    ).first()


@login_required
def get_service_dc_modes_list_ajax(request):
    service_code = request.GET.get('service_code', '').strip()
    if not service_code:
        return JsonResponse({'success': False, 'message': 'service code required'})
    rows = (
        ServiceDataCenterMode.objects.filter(service_code=service_code, is_deleted=False)
        .select_related('datacenter', 'mode', 'availability')
        .order_by('datacenter__name', 'mode__mode_name', '-id')
    )
    include_cluster = can_view_sdc_cluster(request.user)
    return JsonResponse({
        'success': True,
        'items': [_assignment_payload(r, include_cluster=include_cluster) for r in rows],
        'can_view_cluster': include_cluster,
        'can_manage_cluster': can_manage_sdc_cluster(request.user),
    })


@login_required
@require_POST
def add_service_dc_mode_ajax(request):
    try:
        service_code = request.POST.get('service_code', '').strip()
        datacenter_id = request.POST.get('datacenter_id', '').strip()
        datacenter_name = request.POST.get('datacenter_name', '').strip()
        mode_id = request.POST.get('mode_id', '').strip()
        mode_name = request.POST.get('mode_name', '').strip()
        availability_id = request.POST.get('availability_id', '').strip()
        availability_name = request.POST.get('availability_name', '').strip()
        cluster_raw = request.POST.get('cluster', '')

        if not service_code:
            return JsonResponse({'success': False, 'message': 'service code required'})

        try:
            code_proj = _get_active_code_proj(service_code)
        except CodeProj.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'project not found'})

        datacenter = None
        if datacenter_id:
            datacenter = DataCenter.objects.filter(datacenter_id=datacenter_id).first()
        if not datacenter and datacenter_name:
            datacenter = DataCenter.objects.filter(name__iexact=datacenter_name).first()
            if not datacenter:
                datacenter = DataCenter.objects.create(
                    name=datacenter_name, created_by=request.user
                )

        mode = None
        if mode_id:
            mode = DataCenterServiceMode.objects.filter(mode_id=mode_id).first()
        if not mode and mode_name:
            mode = DataCenterServiceMode.objects.filter(mode_name__iexact=mode_name).first()
            if not mode:
                mode = DataCenterServiceMode.objects.create(
                    mode_name=mode_name, created_by=request.user
                )

        availability = _resolve_availability(
            availability_id, availability_name, request.user
        )

        if not datacenter:
            return JsonResponse({'success': False, 'message': 'DataCenter Name is required'})
        if not mode:
            return JsonResponse({'success': False, 'message': 'ServiceMode is required'})
        if not availability:
            return JsonResponse({'success': False, 'message': 'Service Availability is required'})

        cluster = _cluster_for_request(request, cluster_raw)
        if cluster == 'invalid':
            return JsonResponse({'success': False, 'message': 'Cluster must be an integer between 1 and 99'})

        if _assignment_exists(service_code, datacenter, mode, availability):
            return JsonResponse({
                'success': False,
                'message': 'This DataCenter + ServiceMode + Availability combination already exists',
            })

        revived = _find_revived_assignment(service_code, datacenter, mode, availability)
        if revived:
            revived.is_deleted = False
            revived.deleted_at = None
            revived.service_name = _service_display_name(service_code, code_proj)
            revived.availability = availability
            revived.cluster = cluster
            revived.save(update_fields=[
                'is_deleted', 'deleted_at', 'service_name', 'availability', 'cluster', 'updated_at',
            ])
            row = revived
        else:
            try:
                row = ServiceDataCenterMode.objects.create(
                    service_code=service_code,
                    service_name=_service_display_name(service_code, code_proj),
                    datacenter=datacenter,
                    mode=mode,
                    availability=availability,
                    cluster=cluster,
                    created_by=request.user,
                )
            except IntegrityError:
                return JsonResponse({
                    'success': False,
                    'message': 'This DataCenter + ServiceMode + Availability combination already exists',
                })

        row.refresh_from_db()
        return JsonResponse({
            'success': True,
            'message': 'DataCenter / Mode / Availability saved',
            'item': _assignment_payload(row, include_cluster=can_view_sdc_cluster(request.user)),
            'datacenter': _lookup_payload_dc(datacenter),
            'mode': _lookup_payload_mode(mode),
            'availability': _lookup_payload_availability(availability),
        })
    except Exception as e:
        logger.error(f'add_service_dc_mode_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})


@login_required
@require_POST
def edit_service_dc_mode_ajax(request):
    try:
        row_id = request.POST.get('id', '').strip()
        datacenter_id = request.POST.get('datacenter_id', '').strip()
        datacenter_name = request.POST.get('datacenter_name', '').strip()
        mode_id = request.POST.get('mode_id', '').strip()
        mode_name = request.POST.get('mode_name', '').strip()
        availability_id = request.POST.get('availability_id', '').strip()
        availability_name = request.POST.get('availability_name', '').strip()
        cluster_raw = request.POST.get('cluster', '')

        if not row_id:
            return JsonResponse({'success': False, 'message': 'id required'})

        try:
            row = ServiceDataCenterMode.objects.select_related(
                'datacenter', 'mode', 'availability'
            ).get(id=row_id, is_deleted=False)
        except ServiceDataCenterMode.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'record not found'})

        datacenter = None
        if datacenter_id:
            datacenter = DataCenter.objects.filter(datacenter_id=datacenter_id).first()
        if not datacenter and datacenter_name:
            existing = DataCenter.objects.filter(name__iexact=datacenter_name).first()
            datacenter = existing or DataCenter.objects.create(
                name=datacenter_name, created_by=request.user
            )

        mode = None
        if mode_id:
            mode = DataCenterServiceMode.objects.filter(mode_id=mode_id).first()
        if not mode and mode_name:
            existing = DataCenterServiceMode.objects.filter(mode_name__iexact=mode_name).first()
            mode = existing or DataCenterServiceMode.objects.create(
                mode_name=mode_name, created_by=request.user
            )

        availability = _resolve_availability(
            availability_id, availability_name, request.user
        )

        if not datacenter or not mode:
            return JsonResponse({'success': False, 'message': 'DataCenter and ServiceMode are required'})
        if not availability:
            return JsonResponse({'success': False, 'message': 'Service Availability is required'})

        cluster = _cluster_for_request(request, cluster_raw, existing_cluster=row.cluster)
        if cluster == 'invalid':
            return JsonResponse({'success': False, 'message': 'Cluster must be an integer between 1 and 99'})

        if _assignment_exists(row.service_code, datacenter, mode, availability, exclude_id=row.id):
            return JsonResponse({
                'success': False,
                'message': 'This DataCenter + ServiceMode + Availability combination already exists',
            })

        row.datacenter = datacenter
        row.mode = mode
        row.availability = availability
        row.cluster = cluster
        row.save(update_fields=['datacenter', 'mode', 'availability', 'cluster', 'updated_at'])

        row.refresh_from_db()
        return JsonResponse({
            'success': True,
            'message': 'record updated',
            'item': _assignment_payload(row, include_cluster=can_view_sdc_cluster(request.user)),
            'datacenter': _lookup_payload_dc(datacenter),
            'mode': _lookup_payload_mode(mode),
            'availability': _lookup_payload_availability(availability),
        })
    except Exception as e:
        logger.error(f'edit_service_dc_mode_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})


@login_required
@require_POST
def delete_service_dc_mode_ajax(request):
    try:
        row_id = request.POST.get('id', '').strip()
        if not row_id:
            return JsonResponse({'success': False, 'message': 'id required'})
        try:
            row = ServiceDataCenterMode.objects.get(id=row_id, is_deleted=False)
        except ServiceDataCenterMode.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'record not found'})
        row.is_deleted = True
        row.deleted_at = timezone.now()
        row.save(update_fields=['is_deleted', 'deleted_at', 'updated_at'])
        return JsonResponse({'success': True, 'message': 'removed from service form'})
    except Exception as e:
        logger.error(f'delete_service_dc_mode_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})


@login_required
@require_POST
def save_datacenter_lookup_ajax(request):
    try:
        datacenter_id = request.POST.get('datacenter_id', '').strip()
        name = request.POST.get('name', '').strip()
        if not name:
            return JsonResponse({'success': False, 'message': 'DataCenter name required'})

        other = DataCenter.objects.filter(name__iexact=name)
        if datacenter_id:
            other = other.exclude(datacenter_id=datacenter_id)
        if other.exists():
            return JsonResponse({'success': False, 'message': 'DataCenter name already exists'})

        if datacenter_id:
            obj = DataCenter.objects.filter(datacenter_id=datacenter_id).first()
            if not obj:
                return JsonResponse({'success': False, 'message': 'DataCenter not found'})
            obj.name = name
            obj.save(update_fields=['name'])
            created = False
        else:
            obj = DataCenter.objects.create(name=name, created_by=request.user)
            created = True

        return JsonResponse({
            'success': True,
            'created': created,
            'item': _lookup_payload_dc(obj),
            'message': 'DataCenter saved',
        })
    except Exception as e:
        logger.error(f'save_datacenter_lookup_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})


@login_required
@require_POST
def save_dc_service_mode_lookup_ajax(request):
    try:
        mode_id = request.POST.get('mode_id', '').strip()
        name = request.POST.get('name', '').strip()
        if not name:
            return JsonResponse({'success': False, 'message': 'ServiceMode name required'})

        other = DataCenterServiceMode.objects.filter(mode_name__iexact=name)
        if mode_id:
            other = other.exclude(mode_id=mode_id)
        if other.exists():
            return JsonResponse({'success': False, 'message': 'ServiceMode already exists'})

        if mode_id:
            obj = DataCenterServiceMode.objects.filter(mode_id=mode_id).first()
            if not obj:
                return JsonResponse({'success': False, 'message': 'ServiceMode not found'})
            obj.mode_name = name
            obj.save(update_fields=['mode_name'])
            created = False
        else:
            obj = DataCenterServiceMode.objects.create(mode_name=name, created_by=request.user)
            created = True

        return JsonResponse({
            'success': True,
            'created': created,
            'item': _lookup_payload_mode(obj),
            'message': 'ServiceMode saved',
        })
    except Exception as e:
        logger.error(f'save_dc_service_mode_lookup_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})


@login_required
@require_POST
def save_availability_lookup_ajax(request):
    try:
        availability_id = request.POST.get('availability_id', '').strip()
        name = request.POST.get('name', '').strip()
        if not name:
            return JsonResponse({'success': False, 'message': 'Service Availability name required'})

        other = ServiceAvailability.objects.filter(availability_name__iexact=name)
        if availability_id:
            other = other.exclude(availability_id=availability_id)
        if other.exists():
            return JsonResponse({'success': False, 'message': 'Service Availability already exists'})

        if availability_id:
            obj = ServiceAvailability.objects.filter(availability_id=availability_id).first()
            if not obj:
                return JsonResponse({'success': False, 'message': 'Service Availability not found'})
            obj.availability_name = name
            obj.save(update_fields=['availability_name'])
            created = False
        else:
            obj = ServiceAvailability.objects.create(
                availability_name=name,
                created_by=request.user,
            )
            created = True

        return JsonResponse({
            'success': True,
            'created': created,
            'item': _lookup_payload_availability(obj),
            'message': 'Service Availability saved',
        })
    except Exception as e:
        logger.error(f'save_availability_lookup_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'error: {e}'})
