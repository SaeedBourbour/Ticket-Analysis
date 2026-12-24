"""Management UI for the Ticket Analysis New SFTP source."""
from __future__ import annotations

import hashlib
import logging
import os

logger = logging.getLogger(__name__)

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.cache import cache
from django.core.serializers.json import DjangoJSONEncoder
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django.db.models import Count, Max
from django.db.transaction import non_atomic_requests

from .models import TicketAnalysisNewImportRun
from .ticket_analysis_new_sftp import (
    list_sftp_csv_files,
    preview_sftp_csv,
    sftp_password_configured,
    test_sftp_connection,
)
from .ticket_analysis_new_source import get_or_create_ta_new_config
from .sql_server_log_maintenance import (
    collect_diagnostics,
    run_log_maintenance,
    start_log_maintenance_background,
)
from .ticket_analysis_new_pipeline import (
    cleansing_inbox_dir,
    pipeline_status,
    process_datastore_chunk,
    publish_inbox_for_cleansing,
)
from .ticket_analysis_new_sync import get_sync_status, start_background_sync


def _is_admin(user) -> bool:
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _known_csv_filenames(config) -> list[str]:
    """CSV names shown in the mapping UI (expected + optional + local folder + saved map)."""
    from .ticket_analysis_new_relational import canonical_source_csv
    from .ticket_analysis_new_sftp import EXPECTED_CSV_FILES, OPTIONAL_CSV_FILES, local_sdm_cache_dir

    names: set[str] = set()
    for item in list(EXPECTED_CSV_FILES) + list(OPTIONAL_CSV_FILES):
        names.add(canonical_source_csv(item))
    try:
        folder = local_sdm_cache_dir()
        if folder.is_dir():
            for path in folder.glob('*.csv'):
                if '.part.' in path.name:
                    continue
                names.add(canonical_source_csv(path.name))
            for path in folder.glob('*.csv.gz'):
                if '.part.' in path.name:
                    continue
                names.add(canonical_source_csv(path.name[:-3]))
    except Exception:
        pass
    mapping = getattr(config, 'csv_table_map', None) or {}
    if isinstance(mapping, dict):
        for key in mapping.keys():
            names.add(canonical_source_csv(str(key)))
    return sorted(names, key=str.casefold)


def _build_csv_table_rows(config) -> list[dict]:
    from .ticket_analysis_new_relational import canonical_source_csv, default_source_table_name, source_table_name

    mapping = getattr(config, 'csv_table_map', None) or {}
    if not isinstance(mapping, dict):
        mapping = {}
    rows = []
    for csv_name in _known_csv_filenames(config):
        canonical = canonical_source_csv(csv_name)
        default_table = default_source_table_name(canonical)
        saved = str(mapping.get(canonical) or '').strip()
        rows.append({
            'csv': canonical,
            'default_table': default_table,
            # Show saved override, else the effective/default name so user sees exact target.
            'table': saved or source_table_name(canonical),
        })
    return rows


def _parse_csv_table_map_from_post(post) -> dict[str, str]:
    """Read csv_table__NF_SYS_PROCESS.csv → {NF_SYS_PROCESS.csv: table}."""
    import re

    from .ticket_analysis_new_relational import canonical_source_csv, default_source_table_name

    out: dict[str, str] = {}
    prefix = 'csv_table__'
    for key in post.keys():
        if not str(key).startswith(prefix):
            continue
        csv_name = canonical_source_csv(str(key)[len(prefix):])
        raw = (post.get(key) or '').strip()
        if not raw:
            continue
        cleaned = (
            raw.replace('[', '')
            .replace(']', '')
            .replace('dbo.', '')
            .replace('DBO.', '')
            .strip()
        )
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', cleaned):
            raise ValueError(
                f'Invalid SQL table name for {csv_name}: {raw!r} '
                '(use letters/digits/underscore only, e.g. tan_sftp_NF_SYS_PROCESS).'
            )
        # Skip storing pure defaults to keep JSON small — still OK if user wants explicit.
        if cleaned == default_source_table_name(csv_name):
            out[csv_name] = cleaned  # keep explicit so UI intent is preserved
        else:
            out[csv_name] = cleaned
    return out


@login_required
@user_passes_test(_is_admin)
@require_http_methods(['GET', 'POST'])
def tan_sftp_management(request):
    config = get_or_create_ta_new_config()
    if request.method == 'POST':
        try:
            port = int(request.POST.get('sftp_port') or config.sftp_port)
            # Prefer hours from the new UI; fall back to minutes for older clients.
            hours_raw = (request.POST.get('sync_interval_hours') or '').strip()
            if hours_raw:
                hours = float(hours_raw.replace(',', '.'))
                if not 0.25 <= hours <= 168:
                    raise ValueError('Sync interval must be between 0.25 and 168 hours.')
                interval = max(5, int(round(hours * 60)))
            else:
                interval = int(request.POST.get('sync_interval_minutes') or config.sync_interval_minutes)
            all_tickets_hours_raw = (request.POST.get('all_tickets_refresh_hours') or '').strip()
            if all_tickets_hours_raw:
                at_hours = float(all_tickets_hours_raw.replace(',', '.'))
                if not 0.25 <= at_hours <= 168:
                    raise ValueError('All Tickets refresh must be between 0.25 and 168 hours.')
                all_tickets_interval = max(5, int(round(at_hours * 60)))
            else:
                all_tickets_interval = int(
                    request.POST.get('all_tickets_refresh_minutes') or config.all_tickets_refresh_minutes,
                )
            if not 1 <= port <= 65535:
                raise ValueError('Port must be between 1 and 65535.')
            if not 5 <= interval <= 10080:
                raise ValueError('Interval must be between 5 minutes and 7 days.')
            if not 5 <= all_tickets_interval <= 10080:
                raise ValueError('All Tickets refresh interval must be between 5 minutes and 7 days.')

            config.sftp_host = (request.POST.get('sftp_host') or '').strip()
            config.sftp_port = port
            config.sftp_username = (request.POST.get('sftp_username') or '').strip()
            config.sftp_remote_path = (request.POST.get('sftp_remote_path') or '').strip()
            # Host-key fingerprint is no longer edited in the UI; keep existing value.
            new_password = (request.POST.get('sftp_password') or '').strip()
            if new_password:
                config.sftp_password = new_password

            local_dest = (request.POST.get('local_dest_path') or '').strip()
            config.local_dest_path = local_dest

            dest_port = int(request.POST.get('dest_db_port') or getattr(config, 'dest_db_port', 1433) or 1433)
            if not 1 <= dest_port <= 65535:
                raise ValueError('Destination DB port must be between 1 and 65535.')
            config.dest_db_host = (request.POST.get('dest_db_host') or '').strip()
            config.dest_db_port = dest_port
            config.dest_db_name = (request.POST.get('dest_db_name') or '').strip() or 'WF'
            config.dest_db_user = (request.POST.get('dest_db_user') or '').strip()
            new_dest_password = (request.POST.get('dest_db_password') or '').strip()
            if new_dest_password:
                config.dest_db_password = new_dest_password

            config.csv_table_map = _parse_csv_table_map_from_post(request.POST)

            config.sync_interval_minutes = interval
            config.all_tickets_refresh_minutes = all_tickets_interval
            config.sync_enabled = request.POST.get('sync_enabled') == 'on'
            config.updated_by = request.user
            if not config.sftp_host or not config.sftp_username or not config.sftp_remote_path:
                raise ValueError('SFTP host, username, and remote path are required.')
            if not sftp_password_configured(config):
                raise ValueError('SFTP password is required (enter it below or set TAN_SFTP_PASSWORD).')
            # If dest host/user filled, password must exist (saved or newly entered).
            if (config.dest_db_host and config.dest_db_user) and not (config.dest_db_password or '').strip():
                raise ValueError('Destination DB password is required when host and username are set.')
            if local_dest:
                from pathlib import Path as _Path
                try:
                    _Path(local_dest).expanduser().mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise ValueError(f'Cannot create local destination folder: {exc}') from exc
            config.save()
            messages.success(request, 'Ticket Analysis New SFTP settings saved.')
        except (TypeError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect('tan_sftp_management')

    runs = list(TicketAnalysisNewImportRun.objects.prefetch_related('source_files')[:20])
    sync_status = get_sync_status()
    from .models import TicketAnalysisNewTableHistory
    from .ticket_analysis_new_dest_db import dest_db_configured
    from .ticket_analysis_new_sftp import local_sdm_cache_dir
    from .ticket_analysis_new_wf_catalog import DASHBOARD_READ_OBJECTS

    latest_history_batch = (
        TicketAnalysisNewTableHistory.objects.order_by('-captured_at')
        .values_list('batch_id', flat=True)
        .first()
    )
    table_history = []
    if latest_history_batch:
        table_history = list(
            TicketAnalysisNewTableHistory.objects.filter(batch_id=latest_history_batch)
            .order_by('filename')[:80]
        )
    recent_history_batches = list(
        TicketAnalysisNewTableHistory.objects.values('batch_id')
        .annotate(captured_at=Max('captured_at'), file_count=Count('id'))
        .order_by('-captured_at')[:12]
    )

    latest_run = runs[0] if runs else None
    # Dashboard "وضعیت آخرین run" should reflect the batch that owns the CSV table
    # history when the newest ImportRun is a zero-file reclaim/fail (ops noise from
    # Task Scheduler / soft reclaim). Still expose latest_attempt for Recent runs.
    display_run = latest_run
    if (
        latest_run
        and (latest_run.status or '') == 'failed'
        and int(getattr(latest_run, 'files_discovered', 0) or 0) <= 0
        and latest_history_batch
    ):
        match = next((r for r in runs if r.batch_id == latest_history_batch), None)
        if match and (match.status or '') in {'success', 'skipped', 'warning'}:
            display_run = match
    dash_totals = {
        'files': len(table_history),
        'csv_rows': sum(int(getattr(h, 'csv_row_count', 0) or 0) for h in table_history),
        'table_rows': sum(int(getattr(h, 'table_row_count', 0) or 0) for h in table_history),
        'upserted': sum(int(getattr(h, 'rows_upserted', 0) or 0) for h in table_history),
        'unchanged': sum(int(getattr(h, 'rows_unchanged', 0) or 0) for h in table_history),
        'captured_at': table_history[0].captured_at if table_history else None,
        'batch_id': latest_history_batch or '',
    }
    sync_hours = round((int(config.sync_interval_minutes or 300) / 60.0), 2)
    all_tickets_hours = round((int(getattr(config, 'all_tickets_refresh_minutes', 300) or 300) / 60.0), 2)

    return render(request, 'services/ticket_analysis_new_sftp_management.html', {
        'config': config,
        'runs': runs,
        'latest_run': display_run,
        'latest_attempt': latest_run,
        'password_configured': sftp_password_configured(config),
        'dest_db_configured': dest_db_configured(config) and bool((config.dest_db_password or '').strip()),
        'host_key_env_configured': bool(os.environ.get('TAN_SFTP_HOST_KEY')),
        'password_from_env': bool(os.environ.get('TAN_SFTP_PASSWORD')),
        'sync_status': sync_status,
        'local_sdm_cache_dir': str(local_sdm_cache_dir()),
        'sync_interval_hours': sync_hours,
        'all_tickets_refresh_hours': all_tickets_hours,
        'wf_log_backup_disk_path': getattr(settings, 'WF_LOG_BACKUP_DISK_PATH', '') or '',
        'powerbi_sources': DASHBOARD_READ_OBJECTS,
        'table_history': table_history,
        'recent_history_batches': recent_history_batches,
        'dash_totals': dash_totals,
        'csv_table_rows': _build_csv_table_rows(config),
    })


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sftp_test(request):
    config = get_or_create_ta_new_config()
    try:
        result = test_sftp_connection(config)
        if result['success']:
            message = f"Connection successful; {len(result['found'])} required files found."
            fp = (result.get('server_fingerprint') or '').strip()
            if fp and not result.get('host_key_verified'):
                message += f' Server fingerprint (optional to save): {fp}'
            return JsonResponse({
                'success': True,
                'message': message,
                **result,
            })
        return JsonResponse({
            'success': False,
            'message': 'Connection succeeded but required files are missing.',
            **result,
        }, status=422)
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_dest_db_test(request):
    """Test destination SQL credentials (saved config, with optional POST password override)."""
    from .ticket_analysis_new_dest_db import test_dest_db_connection

    config = get_or_create_ta_new_config()
    # Allow testing values typed in the form before Save.
    host = (request.POST.get('dest_db_host') or '').strip()
    if host:
        config.dest_db_host = host
        config.dest_db_port = int(request.POST.get('dest_db_port') or config.dest_db_port or 1433)
        config.dest_db_name = (request.POST.get('dest_db_name') or config.dest_db_name or 'WF').strip()
        config.dest_db_user = (request.POST.get('dest_db_user') or config.dest_db_user or '').strip()
        posted_pw = (request.POST.get('dest_db_password') or '').strip()
        if posted_pw:
            config.dest_db_password = posted_pw
    try:
        result = test_dest_db_connection(config)
        return JsonResponse(result)
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sftp_sync(request):
    # Always download from the configured SFTP host. Never use a local SDM_Data folder.
    result = start_background_sync(
        force_full=(request.POST.get('full') or '') in {'1', 'true', 'yes'},
        dry_run=(request.POST.get('dry_run') or '') in {'1', 'true', 'yes'},
        local_source_dir=None,
        trigger='management',
        user=request.user,
    )
    return JsonResponse(result)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_tan_sftp_status(request):
    # During import, skip heavy COUNT queries (they contend with upserts → UI hang / 502).
    from .ticket_analysis_new_sync import get_sync_status_light

    light = get_sync_status_light()
    if light.get('sync_in_progress'):
        payload = {**light, 'success': True, 'status_mode': 'light'}
        return JsonResponse(payload)
    payload = get_sync_status()
    payload['success'] = True
    payload['status_mode'] = 'full'
    return JsonResponse(payload)


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sftp_clear_runs(request):
    """Remove import run history rows (optional: keep the active batch run). Does not delete ticket/raw data."""
    from .ticket_analysis_new_import_guard import (
        force_fail_running_imports,
        reclaim_stuck_running_imports,
    )

    force = (request.POST.get('force_stuck') or '').strip().lower() in {'1', 'true', 'yes'}
    if force:
        force_fail_running_imports(reason='Cancelled via Clear history (force).')
    else:
        reclaim_stuck_running_imports(stuck_minutes=20)

    if TicketAnalysisNewImportRun.objects.filter(status='running').exists():
        return JsonResponse(
            {
                'success': False,
                'message': (
                    'An import is still marked running. Wait a few minutes, retry Clear history, '
                    'or confirm again to force-fail stuck runs (imported data is kept).'
                ),
                'can_force': True,
            },
            status=409,
        )
    config = get_or_create_ta_new_config()
    active_batch = (config.active_batch_id or '').strip()
    keep_active = (request.POST.get('keep_active_batch') or '1').strip().lower() not in {
        '0',
        'false',
        'no',
    }
    qs = TicketAnalysisNewImportRun.objects.exclude(status='running')
    if keep_active and active_batch:
        qs = qs.exclude(batch_id=active_batch)
    if not qs.exists():
        return JsonResponse(
            {'success': True, 'deleted': 0, 'message': 'No run history to clear.'},
        )
    deleted, _detail = qs.delete()
    return JsonResponse(
        {
            'success': True,
            'deleted': deleted,
            'kept_active_batch': keep_active and bool(active_batch),
            'message': f'Cleared {deleted} run history record(s). Active SFTP batch data was not removed.',
        },
    )


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_tan_sftp_tables(request):
    config = get_or_create_ta_new_config()
    try:
        files = list_sftp_csv_files(config)
        return JsonResponse({'success': True, 'files': files, 'total': len(files)})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)


def _wf_json(payload: dict, *, status: int = 200) -> JsonResponse:
    return JsonResponse(payload, status=status, encoder=DjangoJSONEncoder)


@login_required
@user_passes_test(_is_admin)
@non_atomic_requests
@require_GET
def ajax_wf_log_diagnostics(request):
    try:
        return _wf_json({'success': True, 'diagnostics': collect_diagnostics()})
    except Exception as exc:
        return _wf_json({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@non_atomic_requests
@require_POST
def ajax_wf_log_maintenance(request):
    """Staff: dry-run plan. Superuser: BACKUP LOG + shrink."""
    try:
        target_mb = int(request.POST.get('target_mb') or 1024)
    except (TypeError, ValueError):
        target_mb = 1024
    backup_path = (request.POST.get('backup_path') or '').strip()
    emergency_simple = (request.POST.get('emergency_simple') or '').strip().lower() in (
        '1', 'true', 'yes', 'on',
    )
    dry_run = (request.POST.get('dry_run') or '1').strip().lower() not in ('0', 'false', 'no')
    if not dry_run and not request.user.is_superuser:
        return _wf_json(
            {'success': False, 'message': 'Only superuser can execute log shrink.'},
            status=403,
        )
    try:
        if dry_run:
            result = run_log_maintenance(
                target_mb=target_mb,
                backup_disk_path=backup_path or None,
                dry_run=True,
                emergency_simple=emergency_simple,
            )
            return _wf_json({'success': True, **result})
        job = start_log_maintenance_background(
            target_mb=target_mb,
            backup_disk_path=backup_path or None,
            emergency_simple=emergency_simple,
            auto_emergency_fallback=True,
        )
        if job.get('already_running'):
            return _wf_json({
                'success': False,
                'message': 'A log maintenance job is already running.',
                'job': job,
            }, status=409)
        return _wf_json({
            'success': True,
            'async': True,
            'job': job,
            'message': (
                'BACKUP LOG + shrink started in the background (HTTP returns immediately). '
                'Click Report to refresh log size; diagnostics includes maintenance_job status.'
            ),
        })
    except Exception as exc:
        logger.exception('WF log maintenance failed (dry_run=%s)', dry_run)
        return _wf_json({'success': False, 'message': str(exc)}, status=400)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_tan_sftp_pipeline(request):
    batch = (request.GET.get('batch_id') or '').strip()
    cfg = get_or_create_ta_new_config()
    if not batch:
        batch = (cfg.active_batch_id or '').strip()
    return JsonResponse({'success': True, 'pipeline': pipeline_status(batch or None)})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sftp_pipeline_tick(request):
    from .models import TicketAnalysisNewImportRun
    from .ticket_analysis_new_source import get_or_create_ta_new_config
    from django.utils import timezone as dj_tz

    cfg = get_or_create_ta_new_config()
    lease_busy = bool(
        (cfg.lease_token or '').strip()
        and cfg.lease_expires_at
        and cfg.lease_expires_at > dj_tz.now()
    )
    import_busy = TicketAnalysisNewImportRun.objects.filter(status='running').exists()
    if lease_busy or import_busy:
        return JsonResponse({
            'success': True,
            'skipped': True,
            'reason': 'import_in_progress',
            'message': 'DATASTORE chunk paused while SFTP import is running.',
        })
    try:
        rows = int(request.POST.get('rows') or 0)
    except (TypeError, ValueError):
        rows = 0
    result = process_datastore_chunk(max_rows=rows or None)
    return JsonResponse({'success': True, **result})


@login_required
@user_passes_test(_is_admin)
@require_POST
def ajax_tan_sftp_publish_cleansing(request):
    cfg = get_or_create_ta_new_config()
    batch_id = (request.POST.get('batch_id') or cfg.active_batch_id or '').strip()
    if not batch_id:
        return JsonResponse({'success': False, 'message': 'No active SFTP batch.'}, status=400)
    result = publish_inbox_for_cleansing(batch_id)
    result['inbox_dir'] = str(cleansing_inbox_dir())
    result['success'] = bool(result.get('ok'))
    if not result['success']:
        return JsonResponse(result, status=400)
    return JsonResponse(result)


@login_required
@user_passes_test(_is_admin)
@require_GET
def ajax_tan_sftp_table_preview(request):
    config = get_or_create_ta_new_config()
    filename = (request.GET.get('filename') or '').strip()
    identity = '|'.join([
        config.sftp_host,
        str(config.sftp_port),
        config.sftp_remote_path,
        filename,
        config.updated_at.isoformat() if config.updated_at else '',
    ])
    cache_key = 'tan:sftp-preview:' + hashlib.sha256(identity.encode('utf-8')).hexdigest()
    force_refresh = (request.GET.get('refresh') or '').strip().lower() in {'1', 'true', 'yes'}
    cached = None if force_refresh else cache.get(cache_key)
    if cached:
        return JsonResponse({'success': True, 'cached': True, **cached})
    try:
        payload = preview_sftp_csv(config, filename, limit=10)
        cache.set(cache_key, payload, timeout=15 * 60)
        return JsonResponse({'success': True, 'cached': False, **payload})
    except Exception as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
