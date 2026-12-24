"""DW Studio management UI + AJAX API."""
from __future__ import annotations

import json
import logging

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from services.models import DwConnectionProfile, DwEtlPackage, DwEtlRun
from services.ticket_analysis_new_source import get_or_create_ta_new_config

logger = logging.getLogger(__name__)


def _is_admin(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _json_body(request) -> dict:
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode('utf-8'))
    except json.JSONDecodeError as exc:
        raise ValueError('Invalid JSON body') from exc


def _client_config() -> dict:
    return {
        'urls': {
            'profiles': reverse('ajax_dw_profiles'),
            'profileSave': reverse('ajax_dw_profile_save'),
            'profileTest': reverse('ajax_dw_profile_test'),
            'profileDelete': reverse('ajax_dw_profile_delete'),
            'prefillSftp': reverse('ajax_dw_prefill_sftp_dest'),
            'sourceTables': reverse('ajax_dw_source_tables'),
            'sourceColumns': reverse('ajax_dw_source_columns'),
            'destSchemas': reverse('ajax_dw_dest_schemas'),
            'destTables': reverse('ajax_dw_dest_tables'),
            'destColumns': reverse('ajax_dw_dest_columns'),
            'packages': reverse('ajax_dw_packages'),
            'packageSave': reverse('ajax_dw_package_save'),
            'packageGet': reverse('ajax_dw_package_get'),
            'preview': reverse('ajax_dw_preview_transform'),
            'createTables': reverse('ajax_dw_create_tables'),
            'run': reverse('ajax_dw_run_package'),
            'runStatus': reverse('ajax_dw_run_status'),
            'runs': reverse('ajax_dw_runs'),
            'schemaProfile': reverse('ajax_dw_schema_profile'),
            'schemaDropNulls': reverse('ajax_dw_schema_drop_nulls'),
            'datasourceLabels': reverse('ajax_dw_datasource_option_labels'),
        },
        'sqlTypes': [
            'NVARCHAR(50)', 'NVARCHAR(100)', 'NVARCHAR(255)', 'NVARCHAR(500)', 'NVARCHAR(1000)',
            'INT', 'BIGINT', 'SMALLINT', 'TINYINT', 'BIT',
            'DECIMAL(18,2)', 'DECIMAL(18,4)', 'FLOAT',
            'DATE', 'DATETIME2', 'DATETIME', 'UNIQUEIDENTIFIER',
        ],
    }


@login_required
@user_passes_test(_is_admin)
@require_http_methods(['GET'])
def dw_studio_home(request):
    packages = list(DwEtlPackage.objects.select_related('connection').all()[:50])
    profiles = list(DwConnectionProfile.objects.all()[:50])
    return render(request, 'services/dw_studio.html', {
        'mgmt_nav_active': '',
        'dw_client_config': _client_config(),
        'packages': packages,
        'profiles': profiles,
        'sftp_url': reverse('tan_sftp_management'),
        'cleansing_url': reverse('data_cleansing_management'),
    })


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_profiles(request):
    from services.dw_studio.connections import serialize_profile

    rows = [serialize_profile(p) for p in DwConnectionProfile.objects.all()]
    return JsonResponse({'success': True, 'profiles': rows})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_profile_save(request):
    from services.dw_studio.connections import serialize_profile

    try:
        body = _json_body(request)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    pk = body.get('id')
    name = (body.get('name') or '').strip()
    host = (body.get('host') or '').strip()
    database = (body.get('database') or '').strip()
    username = (body.get('username') or '').strip()
    password = body.get('password')
    if password is not None:
        password = str(password)
    else:
        password = ''
    try:
        port = int(body.get('port') or 1433)
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Invalid port'}, status=400)
    if not name or not host or not database or not username:
        return JsonResponse(
            {'success': False, 'message': 'Name, host, database, and username are required.'},
            status=400,
        )
    if pk:
        profile = get_object_or_404(DwConnectionProfile, pk=pk)
    else:
        profile = DwConnectionProfile(name=name)
    if DwConnectionProfile.objects.exclude(pk=profile.pk or 0).filter(name=name).exists():
        return JsonResponse({'success': False, 'message': 'Profile name already exists.'}, status=400)

    profile.name = name
    profile.host = host
    profile.port = port
    profile.database = database
    profile.username = username
    if password.strip():
        profile.password = password.strip()
    elif not profile.pk:
        return JsonResponse({'success': False, 'message': 'Password is required for a new profile.'}, status=400)
    profile.is_default = bool(body.get('is_default'))
    profile.updated_by = request.user
    if isinstance(body.get('options_json'), dict):
        profile.options_json = body['options_json']
    profile.save()
    if profile.is_default:
        DwConnectionProfile.objects.exclude(pk=profile.pk).update(is_default=False)
    return JsonResponse({'success': True, 'profile': serialize_profile(profile)})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_profile_test(request):
    from services.dw_studio.connections import serialize_profile, test_profile_connection

    try:
        body = _json_body(request)
        pk = int(body.get('id') or 0)
    except (ValueError, TypeError) as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    profile = get_object_or_404(DwConnectionProfile, pk=pk)
    try:
        result = test_profile_connection(profile)
        result['profile'] = serialize_profile(profile)
        return JsonResponse(result)
    except Exception as exc:
        profile.last_test_ok = False
        profile.last_test_message = str(exc)[:1000]
        from django.utils import timezone
        profile.last_tested_at = timezone.now()
        profile.save(update_fields=['last_test_ok', 'last_test_message', 'last_tested_at', 'updated_at'])
        return JsonResponse({'success': False, 'message': str(exc), 'profile': serialize_profile(profile)})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_profile_delete(request):
    try:
        body = _json_body(request)
        pk = int(body.get('id') or 0)
    except (ValueError, TypeError) as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    profile = get_object_or_404(DwConnectionProfile, pk=pk)
    profile.delete()
    return JsonResponse({'success': True})


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_prefill_sftp_dest(request):
    cfg = get_or_create_ta_new_config()
    return JsonResponse({
        'success': True,
        'host': cfg.dest_db_host or '',
        'port': cfg.dest_db_port or 1433,
        'database': cfg.dest_db_name or '',
        'username': cfg.dest_db_user or '',
        'password_set': bool((cfg.dest_db_password or '').strip()),
        'note': 'Password is not copied for security — enter it again if needed.',
    })


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_source_tables(request):
    from services.dw_studio.catalog import list_source_tables

    prefix = (request.GET.get('prefix') or 'tan_sftp_').strip() or 'tan_sftp_'
    return JsonResponse({'success': True, 'tables': list_source_tables(prefix=prefix)})


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_source_columns(request):
    from services.dw_studio.catalog import list_source_columns, source_null_stats

    schema = (request.GET.get('schema') or 'dbo').strip()
    table = (request.GET.get('table') or '').strip()
    if not table:
        return JsonResponse({'success': False, 'message': 'table required'}, status=400)
    cols = list_source_columns(schema, table)
    stats = []
    if request.GET.get('null_stats') in ('1', 'true', 'yes'):
        try:
            stats = source_null_stats(schema, table)
        except Exception as exc:
            logger.warning('null stats failed: %s', exc)
    return JsonResponse({'success': True, 'columns': cols, 'null_stats': stats})


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_dest_schemas(request):
    from services.dw_studio.connections import list_dest_schemas

    pk = request.GET.get('profile_id')
    profile = get_object_or_404(DwConnectionProfile, pk=pk)
    try:
        return JsonResponse({'success': True, 'schemas': list_dest_schemas(profile)})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_dest_tables(request):
    from services.dw_studio.connections import list_dest_tables

    pk = request.GET.get('profile_id')
    schema = (request.GET.get('schema') or 'dbo').strip()
    profile = get_object_or_404(DwConnectionProfile, pk=pk)
    try:
        return JsonResponse({'success': True, 'tables': list_dest_tables(profile, schema)})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_dest_columns(request):
    from services.dw_studio.connections import list_dest_columns

    pk = request.GET.get('profile_id')
    schema = (request.GET.get('schema') or 'dbo').strip()
    table = (request.GET.get('table') or '').strip()
    profile = get_object_or_404(DwConnectionProfile, pk=pk)
    if not table:
        return JsonResponse({'success': False, 'message': 'table required'}, status=400)
    try:
        return JsonResponse({
            'success': True,
            'columns': list_dest_columns(profile, schema, table),
        })
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


def _serialize_package(p: DwEtlPackage) -> dict:
    return {
        'id': p.pk,
        'name': p.name,
        'description': p.description or '',
        'connection_id': p.connection_id,
        'connection_name': p.connection.name if p.connection_id else '',
        'definition': p.definition_json if isinstance(p.definition_json, dict) else {},
        'status': p.status,
        'updated_at': p.updated_at.isoformat(timespec='minutes') if p.updated_at else '',
    }


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_packages(request):
    rows = [_serialize_package(p) for p in DwEtlPackage.objects.select_related('connection').all()]
    return JsonResponse({'success': True, 'packages': rows})


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_package_get(request):
    pk = request.GET.get('id')
    package = get_object_or_404(DwEtlPackage.objects.select_related('connection'), pk=pk)
    return JsonResponse({'success': True, 'package': _serialize_package(package)})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_package_save(request):
    try:
        body = _json_body(request)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    name = (body.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'Package name required'}, status=400)
    pk = body.get('id')
    if pk:
        package = get_object_or_404(DwEtlPackage, pk=pk)
    else:
        package = DwEtlPackage(name=name)
    if DwEtlPackage.objects.exclude(pk=package.pk or 0).filter(name=name).exists():
        return JsonResponse({'success': False, 'message': 'Package name already exists'}, status=400)
    package.name = name
    package.description = (body.get('description') or '')[:4000]
    conn_id = body.get('connection_id')
    if conn_id:
        package.connection = get_object_or_404(DwConnectionProfile, pk=conn_id)
    elif body.get('connection_id') in (None, '', 0):
        if 'connection_id' in body:
            package.connection = None
    definition = body.get('definition')
    if definition is not None:
        if not isinstance(definition, dict):
            return JsonResponse({'success': False, 'message': 'definition must be an object'}, status=400)
        package.definition_json = definition
    status = (body.get('status') or package.status or 'draft').strip()
    if status in ('draft', 'ready'):
        package.status = status
    package.updated_by = request.user
    package.save()
    return JsonResponse({'success': True, 'package': _serialize_package(package)})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_preview_transform(request):
    from services.dw_studio.transform_sql import preview_transform

    try:
        body = _json_body(request)
        schema = (body.get('schema') or 'dbo').strip()
        table = (body.get('table') or '').strip()
        transform = body.get('transform') if isinstance(body.get('transform'), dict) else {}
        top = int(body.get('top') or 50)
    except (ValueError, TypeError) as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    if not table:
        return JsonResponse({'success': False, 'message': 'table required'}, status=400)
    try:
        result = preview_transform(schema=schema, table=table, transform=transform, top=top)
        return JsonResponse({'success': True, **result})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_create_tables(request):
    from services.dw_studio.ddl import create_missing_tables

    try:
        body = _json_body(request)
        package = get_object_or_404(DwEtlPackage, pk=body.get('package_id'))
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    if not package.connection_id:
        return JsonResponse({'success': False, 'message': 'Package needs a DW connection'}, status=400)
    definition = package.definition_json if isinstance(package.definition_json, dict) else {}
    try:
        result = create_missing_tables(package.connection, definition)
        return JsonResponse({'success': True, **result})
    except Exception as exc:
        logger.exception('create tables failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_run_package(request):
    from services.dw_studio.runner import run_package, serialize_run

    try:
        body = _json_body(request)
        package = get_object_or_404(DwEtlPackage, pk=body.get('package_id'))
        create_tables = body.get('create_tables', True)
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    if not package.connection_id:
        return JsonResponse({'success': False, 'message': 'Package needs a DW connection'}, status=400)
    run = run_package(package, user=request.user, create_tables=bool(create_tables))
    return JsonResponse({
        'success': run.status == DwEtlRun.STATUS_SUCCESS,
        'run': serialize_run(run),
        'message': run.error_summary or run.status,
    })


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_run_status(request):
    from services.dw_studio.runner import serialize_run

    run = get_object_or_404(DwEtlRun, pk=request.GET.get('id'))
    return JsonResponse({'success': True, 'run': serialize_run(run)})


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_dw_runs(request):
    from services.dw_studio.runner import serialize_run

    qs = DwEtlRun.objects.select_related('package', 'triggered_by').all()
    pkg = request.GET.get('package_id')
    if pkg:
        qs = qs.filter(package_id=pkg)
    rows = [serialize_run(r) for r in qs[:30]]
    return JsonResponse({'success': True, 'runs': rows})


@login_required
@user_passes_test(_is_admin)
@require_http_methods(['GET', 'POST'])
def ajax_dw_schema_profile(request):
    """Scan all tan_sftp_* tables: null% + inferred relationships."""
    from services.dw_studio.schema_profiler import profile_all_sources

    try:
        if request.method == 'POST':
            body = _json_body(request)
        else:
            body = {
                'null_threshold': request.GET.get('null_threshold') or 50,
                'force_full': request.GET.get('force_full'),
                'prefix': request.GET.get('prefix') or 'tan_sftp_',
            }
        threshold = float(body.get('null_threshold') if body.get('null_threshold') is not None else 50)
        force_full = str(body.get('force_full') or '').lower() in ('1', 'true', 'yes', 'on')
        prefix = (body.get('prefix') or 'tan_sftp_').strip() or 'tan_sftp_'
    except (ValueError, TypeError) as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    try:
        result = profile_all_sources(
            prefix=prefix,
            null_threshold=threshold,
            force_full=force_full,
        )
        return JsonResponse({'success': True, **result})
    except Exception as exc:
        logger.exception('schema profile failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_datasource_option_labels(request):
    """Map *_DATASOURCE column option ids → FORMCONF OPTIONLABEL via DATASOURCEID/_csv_ID."""
    from services.dw_studio.datasource_option_labels import (
        deploy_all_datasource_label_views,
        list_datasource_tables,
    )

    try:
        body = _json_body(request)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    if body.get('list_only'):
        return JsonResponse({
            'success': True,
            'tables': list_datasource_tables(),
            'join': {
                'from': 'tan_sftp_TBL_*_DATASOURCE.<column>',
                'to': 'tan_sftp_TBL_FORMCONF_OPTIONS._csv_ID',
                'label': 'OPTIONLABEL',
                'group_key': 'DATASOURCEID',
            },
        })

    try:
        result = deploy_all_datasource_label_views(
            rebuild_dim=not bool(body.get('no_rebuild_dim')),
        )
        return JsonResponse({'success': result.get('failed', 0) == 0, **result})
    except Exception as exc:
        logger.exception('datasource option label deploy failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_dw_schema_drop_nulls(request):
    """DROP columns with high null% (or an explicit column list)."""
    from services.dw_studio.schema_profiler import drop_columns, profile_all_sources

    try:
        body = _json_body(request)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)

    dry_run = bool(body.get('dry_run'))
    threshold = float(body.get('null_threshold') if body.get('null_threshold') is not None else 50)
    force_full = str(body.get('force_full') or '').lower() in ('1', 'true', 'yes', 'on')
    include_key_like = bool(body.get('include_key_like', True))
    # User rule: drop >50% null even if relationship-flagged, unless explicitly excluded
    skip_relationship_keys = bool(body.get('skip_relationship_keys', False))

    columns = body.get('columns')
    if columns is None:
        profile = profile_all_sources(
            prefix=(body.get('prefix') or 'tan_sftp_').strip() or 'tan_sftp_',
            null_threshold=threshold,
            force_full=force_full,
        )
        columns = []
        for c in profile.get('drop_candidates') or []:
            if c.get('is_key_like') and not include_key_like:
                continue
            if skip_relationship_keys and c.get('in_relationship'):
                continue
            columns.append({
                'schema': c['schema'],
                'table': c['table'],
                'column': c['column'],
            })
    elif not isinstance(columns, list):
        return JsonResponse({'success': False, 'message': 'columns must be a list'}, status=400)

    try:
        result = drop_columns(columns, dry_run=dry_run)
        return JsonResponse({'success': result.get('failed', 0) == 0, **result})
    except Exception as exc:
        logger.exception('drop null columns failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)
