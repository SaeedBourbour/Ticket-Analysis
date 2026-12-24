"""Management UI for Data Cleansing (CSV/Excel preprocess + DuckDB query)."""
from __future__ import annotations

import json
import logging

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from services.data_cleansing.columns import match_pattern
from services.data_cleansing.io import (
    assert_readonly_sql,
    export_selected_columns,
    file_key_for,
    file_overview,
    list_data_files,
    null_blank_stats,
    preview_rows,
    run_sql,
    table_name_for,
)
from services.data_cleansing.paths import cleansing_root, resolve_file_key, scan_locations, sftp_inbox_dir
from services.data_cleansing.serialize import dataframe_to_records
from services.models import TicketAnalysisNewSqlView
from services.data_cleansing.relational_load import (
    load_cleansing_file_key,
    load_cleansing_folder,
    publish_tan_pages,
    relational_table_status,
    resolve_source_file_from_name,
)
from services.ticket_analysis_new_relational import source_table_name
from services.ticket_analysis_new_source import get_or_create_ta_new_config
from services.ticket_analysis_new_sql_views import deploy_view, preview_sql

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


def build_browse_file_rows() -> tuple[list[dict], list[dict], str]:
    """Server-side file list for Browse (works even if static JS is stale)."""
    rows: list[dict] = []
    for path in list_data_files(include_processed=True, include_sftp_inbox=True, include_active_staging=True):
        src = resolve_source_file_from_name(path.name)
        try:
            key = file_key_for(path)
        except ValueError:
            continue
        folder = path.parent.name
        if key.startswith('staging/'):
            folder = f'staging/{path.parent.name}'
        rows.append({
            'file_key': key,
            'folder': folder,
            'name': path.name,
            'table': table_name_for(path),
            'size_mb': round(path.stat().st_size / (1024 * 1024), 2),
            'tan_source': src or '',
            'tan_table': source_table_name(src or path.name),
        })
    locations = scan_locations()
    hint = ''
    if not rows:
        hint = (
            'No CSV on disk. Upload CSV below, or complete SFTP sync on Ticket Analysis New-SFTP, '
            'then Publish → DataCleansing inbox. '
            f'Root: {cleansing_root()} | Inbox: {sftp_inbox_dir()}'
        )
    return rows, locations, hint


def build_data_cleansing_client_config(request) -> dict:
    del request
    return {
        'rootPath': str(cleansing_root()),
        'urls': {
            'files': reverse('ajax_data_cleansing_files'),
            'overview': reverse('ajax_data_cleansing_overview'),
            'preview': reverse('ajax_data_cleansing_preview'),
            'nullStats': reverse('ajax_data_cleansing_null_stats'),
            'pattern': reverse('ajax_data_cleansing_pattern'),
            'export': reverse('ajax_data_cleansing_export'),
            'query': reverse('ajax_data_cleansing_query'),
            'sqlViewsList': reverse('ajax_tan_sql_views_list'),
            'sqlViewSave': reverse('ajax_tan_sql_view_save'),
            'sqlViewPreview': reverse('ajax_tan_sql_view_preview'),
            'sqlViewDeploy': reverse('ajax_tan_sql_view_deploy'),
            'relationalStatus': reverse('ajax_data_cleansing_relational_status'),
            'relationalLoad': reverse('ajax_data_cleansing_relational_load'),
            'publishTanPages': reverse('ajax_data_cleansing_publish_tan_pages'),
            'upload': reverse('ajax_data_cleansing_upload'),
        },
    }


@login_required
@user_passes_test(_is_admin)
@require_http_methods(['GET'])
def data_cleansing_management(request):
    browse_files, scan_locs, browse_hint = build_browse_file_rows()
    return render(request, 'services/data_cleansing_management.html', {
        'mgmt_nav_active': '',
        'data_cleansing_client_config': build_data_cleansing_client_config(request),
        'cleansing_root': cleansing_root(),
        'cleansing_inbox': sftp_inbox_dir(),
        'browse_files': browse_files,
        'scan_locations': scan_locs,
        'browse_hint': browse_hint,
    })


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_upload(request):
    from services.data_cleansing.upload import save_uploaded_csv
    from services.data_cleansing.relational_load import load_cleansing_file_key

    target = (request.POST.get('target') or 'uploads').strip().lower()
    overwrite = (request.POST.get('overwrite') or '').lower() in ('1', 'true', 'yes')
    load_to_db = (request.POST.get('load_to_db') or '').lower() in ('1', 'true', 'yes')
    uploads = request.FILES.getlist('files') or []
    if not uploads and request.FILES.get('file'):
        uploads = [request.FILES['file']]
    if not uploads:
        return JsonResponse({'ok': False, 'error': 'No CSV file(s) in request'}, status=400)

    saved: list[dict] = []
    errors: list[str] = []
    for uploaded in uploads:
        try:
            meta = save_uploaded_csv(uploaded, target=target, overwrite=overwrite)
            entry = dict(meta)
            if load_to_db:
                load_result = load_cleansing_file_key(meta['file_key'])
                entry['load'] = load_result
            saved.append(entry)
        except ValueError as exc:
            errors.append(str(exc))
        except Exception as exc:
            logger.exception('data cleansing upload failed')
            errors.append(str(exc)[:300])

    if not saved and errors:
        return JsonResponse({'ok': False, 'error': '; '.join(errors)}, status=400)
    return JsonResponse({
        'ok': True,
        'saved': saved,
        'errors': errors,
    })


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_data_cleansing_files(request):
    try:
        rows, locations, hint = build_browse_file_rows()
        return JsonResponse({
            'ok': True,
            'files': rows,
            'root': str(cleansing_root()),
            'inbox': str(sftp_inbox_dir()),
            'locations': locations,
            'hint': hint,
        })
    except Exception as exc:
        logger.exception('data cleansing file list failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_data_cleansing_overview(request):
    file_key = (request.GET.get('file_key') or '').strip()
    try:
        path = resolve_file_key(file_key)
        meta = file_overview(path)
        return JsonResponse({'ok': True, 'overview': meta})
    except FileNotFoundError:
        return JsonResponse({'ok': False, 'error': 'File not found'}, status=404)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('data cleansing overview failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_data_cleansing_preview(request):
    file_key = (request.GET.get('file_key') or '').strip()
    try:
        limit = min(int(request.GET.get('limit') or 50), 500)
    except (TypeError, ValueError):
        limit = 50
    cols_raw = (request.GET.get('columns') or '').strip()
    columns = [c for c in cols_raw.split('\n') if c] if cols_raw else None
    try:
        path = resolve_file_key(file_key)
        df = preview_rows(path, limit=limit, columns=columns)
        return JsonResponse({'ok': True, 'rows': dataframe_to_records(df), 'count': len(df)})
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('data cleansing preview failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_null_stats(request):
    try:
        body = _json_body(request)
        path = resolve_file_key(body.get('file_key', ''))
        stats_df = null_blank_stats(path)
        return JsonResponse({
            'ok': True,
            'stats': dataframe_to_records(stats_df),
            'total_rows': int(stats_df['total_rows'].iloc[0]) if not stats_df.empty else 0,
        })
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('data cleansing null stats failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_pattern(request):
    try:
        body = _json_body(request)
        path = resolve_file_key(body.get('file_key', ''))
        meta = file_overview(path)
        hits = match_pattern(meta['columns'], body.get('pattern', ''), body.get('mode', 'prefix'))
        return JsonResponse({'ok': True, 'columns': hits, 'count': len(hits)})
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_export(request):
    try:
        body = _json_body(request)
        path = resolve_file_key(body.get('file_key', ''))
        keep = body.get('keep_columns') or []
        if not isinstance(keep, list):
            raise ValueError('keep_columns must be a list')
        out = export_selected_columns(
            path,
            [str(c) for c in keep],
            output_name=body.get('output_name') or None,
        )
        return JsonResponse({
            'ok': True,
            'output_key': file_key_for(out),
            'path': str(out),
            'size_mb': round(out.stat().st_size / (1024 * 1024), 2),
        })
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except OSError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
    except Exception as exc:
        logger.exception('data cleansing export failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_query(request):
    try:
        body = _json_body(request)
        sql = (body.get('sql') or '').strip()
        if not sql:
            raise ValueError('SQL is empty')
        assert_readonly_sql(sql)
        df = run_sql(sql)
        limit = 50_000
        truncated = len(df) > limit
        if truncated:
            df = df.head(limit)
        return JsonResponse({
            'ok': True,
            'rows': dataframe_to_records(df),
            'count': len(df),
            'truncated': truncated,
        })
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('data cleansing query failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_tan_sql_views_list(request):
    views = list(
        TicketAnalysisNewSqlView.objects.all().values(
            'id', 'name', 'title', 'db_object_name', 'is_published', 'updated_at',
        )
    )
    return JsonResponse({'ok': True, 'views': views})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sql_view_save(request):
    try:
        body = _json_body(request)
        name = (body.get('name') or '').strip()
        if not name:
            raise ValueError('name is required')
        obj, _ = TicketAnalysisNewSqlView.objects.update_or_create(
            name=name,
            defaults={
                'title': (body.get('title') or name)[:255],
                'sql_body': body.get('sql_body') or '',
                'db_object_name': (body.get('db_object_name') or name)[:128],
                'notes': body.get('notes') or '',
            },
        )
        return JsonResponse({'ok': True, 'id': obj.id, 'name': obj.name})
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sql_view_preview(request):
    try:
        body = _json_body(request)
        rows = preview_sql(body.get('sql_body') or '', limit=int(body.get('limit') or 100))
        return JsonResponse({'ok': True, 'rows': rows, 'count': len(rows)})
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('sql view preview failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sql_view_deploy(request):
    try:
        body = _json_body(request)
        view_id = int(body.get('id') or 0)
        view = TicketAnalysisNewSqlView.objects.get(pk=view_id)
        obj_name = deploy_view(view)
        return JsonResponse({'ok': True, 'db_object_name': obj_name})
    except TicketAnalysisNewSqlView.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'View not found'}, status=404)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('sql view deploy failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_data_cleansing_relational_status(request):
    del request
    cfg = get_or_create_ta_new_config()
    try:
        tables = relational_table_status()
        from services.ticket_analysis_new_combined_sql import (
            deploy_prerequisites_report,
            discover_existing_tan_sftp_tables,
        )

        existing = discover_existing_tan_sftp_tables()
        prereq = deploy_prerequisites_report(existing=existing)
        return JsonResponse({
            'ok': True,
            'active_batch_id': cfg.active_batch_id or '',
            'tables': tables,
            'prerequisites': prereq,
            'wf_objects_sample': sorted(existing)[:40],
        })
    except Exception as exc:
        logger.exception('relational status failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_relational_load(request):
    try:
        body = _json_body(request)
        file_key = (body.get('file_key') or '').strip()
        if file_key:
            result = load_cleansing_file_key(file_key)
        else:
            file_keys = body.get('file_keys')
            if file_keys is not None and not isinstance(file_keys, list):
                raise ValueError('file_keys must be a list')
            result = load_cleansing_folder(
                include_processed=bool(body.get('include_processed', True)),
                include_sftp_inbox=bool(body.get('include_sftp_inbox', True)),
                include_data=bool(body.get('include_data', False)),
                file_keys=file_keys,
            )
        status = 200 if result.get('ok') else 400
        return JsonResponse({'ok': bool(result.get('ok')), **result}, status=status)
    except ValueError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        logger.exception('relational load failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_data_cleansing_publish_tan_pages(request):
    try:
        body = _json_body(request)
        cfg = get_or_create_ta_new_config()
        batch_id = (body.get('batch_id') or cfg.active_batch_id or '').strip()
        result = publish_tan_pages(
            batch_id=batch_id,
            skip_views=bool(body.get('skip_views', False)),
        )
        status = 200 if result.get('ok') else 400
        return JsonResponse(result, status=status)
    except Exception as exc:
        logger.exception('publish tan pages failed')
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)

