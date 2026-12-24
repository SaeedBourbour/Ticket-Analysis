"""AJAX views for Magic Data source incremental sync."""
import logging

from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from .magicdata_sync import run_magicdata_source_sync_safe, run_magicdata_table_sync_safe
from .models import MagicDataDatabaseSource, MagicDataTable

logger = logging.getLogger(__name__)


def _staff_required(user):
    return user.is_authenticated and (user.is_superuser or user.is_staff)


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_save_magicdata_sync_settings(request):
    source_id = (request.POST.get('source_id') or '').strip()
    if not source_id:
        return JsonResponse({'success': False, 'message': 'Source not specified.'})

    source = get_object_or_404(MagicDataDatabaseSource, pk=source_id)
    sync_enabled = request.POST.get('sync_enabled') in ('1', 'true', 'on', 'yes')
    schedule_mode = (request.POST.get('sync_schedule_mode') or MagicDataDatabaseSource.SYNC_SCHEDULE_MANUAL).strip()
    valid_modes = {c[0] for c in MagicDataDatabaseSource.SYNC_SCHEDULE_CHOICES}
    if schedule_mode not in valid_modes:
        schedule_mode = MagicDataDatabaseSource.SYNC_SCHEDULE_MANUAL

    try:
        interval = int((request.POST.get('sync_interval_minutes') or '60').strip() or 60)
    except (TypeError, ValueError):
        interval = 60
    interval = max(5, interval)

    sync_target = (request.POST.get('sync_target_db_alias') or 'magicdata').strip() or 'magicdata'
    sync_key = (request.POST.get('sync_key_column') or '').strip()

    source.sync_enabled = sync_enabled
    source.sync_schedule_mode = schedule_mode
    source.sync_interval_minutes = interval
    source.sync_target_db_alias = sync_target
    source.sync_key_column = sync_key
    source.save(update_fields=[
        'sync_enabled', 'sync_schedule_mode', 'sync_interval_minutes',
        'sync_target_db_alias', 'sync_key_column',
    ])
    return JsonResponse({'success': True, 'message': 'Sync settings saved.'})


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_run_magicdata_sync(request):
    source_id = (request.POST.get('source_id') or '').strip()
    if not source_id:
        return JsonResponse({'success': False, 'message': 'Source not specified.'})

    source = get_object_or_404(MagicDataDatabaseSource, pk=source_id)
    sync_mode = (request.POST.get('sync_mode') or 'incremental').strip().lower()
    if sync_mode == 'refresh':
        source._sync_mode_override = 'refresh'
    result = run_magicdata_source_sync_safe(source, triggered_by='refresh' if sync_mode == 'refresh' else 'manual')
    source.refresh_from_db()
    last_sync_at = ''
    if source.last_sync_at:
        last_sync_at = source.last_sync_at.strftime('%Y-%m-%d %H:%M')
    return JsonResponse({
        'success': bool(result.get('success')),
        'status': result.get('status') or source.last_sync_status or ('success' if result.get('success') else 'error'),
        'message': result.get('message', ''),
        'inserted': result.get('inserted', 0),
        'details': result.get('details', []),
        'last_sync_at': last_sync_at,
        'last_sync_rows_inserted': source.last_sync_rows_inserted or 0,
    })


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_run_magicdata_table_sync(request):
    """همگام‌سازی یک جدول ثبت‌شده (فقط ردیف‌های جدید)."""
    table_id = (request.POST.get('table_id') or '').strip()
    if not table_id:
        return JsonResponse({'success': False, 'message': 'شناسه جدول مشخص نشده است.'})
    table = get_object_or_404(MagicDataTable, pk=table_id)
    if not (table.source_db_alias or '').strip():
        db_alias = (table.db_alias or '').strip()
        if db_alias and db_alias not in ('magicdata', 'default'):
            table.source_db_alias = db_alias
            table.db_alias = 'magicdata'
            table.save(update_fields=['source_db_alias', 'db_alias'])
    if not (table.source_db_alias or '').strip():
        return JsonResponse({
            'success': False,
            'message': 'این جدول منبع خارجی ندارد؛ همگام‌سازی فقط برای جداول ثبت‌شده از منبع سفارشی است.',
        })
    sync_mode = (request.POST.get('sync_mode') or 'incremental').strip().lower()
    triggered_by = 'refresh' if sync_mode == 'refresh' else 'manual'
    result = run_magicdata_table_sync_safe(table, triggered_by=triggered_by)
    last_sync_at = ''
    source = MagicDataDatabaseSource.objects.filter(alias=table.source_db_alias).first()
    if source and source.last_sync_at:
        last_sync_at = source.last_sync_at.strftime('%Y-%m-%d %H:%M')
    return JsonResponse({
        'success': bool(result.get('success')),
        'status': result.get('status') or ('success' if result.get('success') else 'error'),
        'message': result.get('message', ''),
        'inserted': result.get('inserted', 0),
        'details': result.get('details', []),
        'table_name': result.get('table_name') or table.table_name,
        'source_id': source.pk if source else None,
        'last_sync_at': last_sync_at,
        'last_sync_rows_inserted': source.last_sync_rows_inserted if source else result.get('inserted', 0),
    })