"""
SFTP → staging → relational / DataCleansing inbox pipeline.

TBL_DATASTORE.csv is deferred (file-first) to avoid multi-TB SQL/log blowups.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone as dj_timezone

from .ticket_analysis_new_sftp import DownloadedCsv

logger = logging.getLogger(__name__)

DEFERRED_FILE_SOURCES = frozenset({'TBL_DATASTORE.csv'})
# Must always land in dbo.tan_sftp_* / native tables for deploy_tan_combined_views (never size-defer).
ALWAYS_INLINE_RELATIONAL_SOURCES = frozenset({
    'TBL_UM_USER.csv',
    'TBL_UM_GROUP.csv',
    'TBL_FORMCONF_OPTIONS.csv',
    'NF_SYS_PROCESS.csv',
    'TBL_WFNR_DATASOURCE.csv',
    'TBL_WFNSI_DATASOURCE.csv',
    'TBL_WFVDI_DATASOURCE.csv',
    'TBL_WFVMR_DATASOURCE.csv',
    'TBL_WFPMR_DATASOURCE.csv',
    'TBL_WFPSR_DATASOURCE.csv',
    'TBL_WFOSR_DATASOURCE.csv',
    'TBL_WFOPS_DATASOURCE.csv',
    'NF_SYS_PROCESS_RECORD.csv',
    'TBL_WF_TABLECOMPONENT_INFO.csv',
})
# DATASTORE is too large for the synchronous request/import path, but it still
# belongs in WF. A resumable chunk worker is therefore the safe default.
DEFAULT_DATASTORE_MODE = 'chunked_sql'  # chunked_sql loads DATASTORE into dbo.tan_sftp_*


def staging_root() -> Path:
    """Durable CSV staging for SFTP downloads.

    Ops must not depend on a developer folder such as services/SDM_Data.
    Prefer TAN_PIPELINE_STAGING_ROOT, then a writable tree under BASE_DIR/var.
    """
    custom = getattr(settings, 'TAN_PIPELINE_STAGING_ROOT', None)
    if custom:
        path = Path(custom).resolve()
    else:
        path = (Path(settings.BASE_DIR).resolve() / 'var' / 'tan_pipeline_staging')
    path.mkdir(parents=True, exist_ok=True)
    return path


def cleanup_pipeline_staging_runs(*, keep_batch_id: str | None = None, keep_latest: int = 1) -> int:
    """Delete old ``var/tan_pipeline_staging/runs/*`` folders to reclaim C: disk.

    Keeps ``keep_batch_id`` (when set) plus up to ``keep_latest`` newest other runs.
    """
    root = staging_root() / 'runs'
    if not root.is_dir():
        return 0
    runs = sorted(
        [p for p in root.iterdir() if p.is_dir()],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    keep_names: set[str] = set()
    if keep_batch_id:
        keep_names.add(keep_batch_id)
    for run_dir in runs:
        if len(keep_names) >= (1 if keep_batch_id else 0) + max(0, keep_latest):
            break
        if run_dir.name in keep_names:
            continue
        keep_names.add(run_dir.name)
    removed = 0
    for run_dir in runs:
        if run_dir.name in keep_names:
            continue
        try:
            shutil.rmtree(run_dir, ignore_errors=False)
            removed += 1
            logger.info('Removed old TAN staging run: %s', run_dir)
        except OSError:
            logger.warning('Could not remove staging run %s', run_dir, exc_info=True)
    return removed


def cleansing_inbox_dir() -> Path:
    from .data_cleansing.paths import sftp_inbox_dir

    return sftp_inbox_dir()


def datastore_ingest_mode() -> str:
    return (
        os.environ.get('TAN_PIPELINE_DATASTORE_MODE', '').strip()
        or getattr(settings, 'TAN_PIPELINE_DATASTORE_MODE', DEFAULT_DATASTORE_MODE)
    )


def is_deferred_source(filename: str, size_bytes: int = 0) -> bool:
    from .ticket_analysis_new_datasource_registry import is_inline_relational_datasource

    if filename in ALWAYS_INLINE_RELATIONAL_SOURCES or is_inline_relational_datasource(filename):
        return False
    if filename in DEFERRED_FILE_SOURCES:
        return True
    threshold = int(getattr(settings, 'TAN_PIPELINE_DEFER_SIZE_MB', 512)) * 1024 * 1024
    return size_bytes >= threshold > 0


def manifest_path(run_batch_id: str) -> Path:
    return staging_root() / 'runs' / run_batch_id / 'manifest.json'


def _write_manifest(run_batch_id: str, payload: dict[str, Any]) -> Path:
    run_dir = staging_root() / 'runs' / run_batch_id
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / 'manifest.json'
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')
    active_link = staging_root() / 'active'
    active_link.mkdir(parents=True, exist_ok=True)
    (staging_root() / 'active' / 'manifest.json').write_text(
        path.read_text(encoding='utf-8'), encoding='utf-8',
    )
    (staging_root() / 'active' / 'batch_id.txt').write_text(run_batch_id, encoding='utf-8')
    return path


def assert_pipeline_tables_ready() -> None:
    """Raise a clear error when ops skipped TAN pipeline migrations."""
    from django.db import connection

    if connection.vendor != 'microsoft':
        return
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(N'dbo.ticket_analysis_new_pipeline_run', N'U')")
        row = cur.fetchone()
    if not row or not row[0]:
        raise RuntimeError(
            'Database table ticket_analysis_new_pipeline_run is missing. '
            'On the app server run: python manage.py migrate services'
        )


def stage_import_bundle(import_run, bundle: list[DownloadedCsv]) -> dict[str, Any]:
    """
    Copy SFTP download into durable staging (per batch) and register pipeline files.

    Staging supports DataCleansing and chunked DATASTORE ingest. Relational
    table load must continue even when staging or pipeline ORM tables are
    unavailable on the operational host.
    """
    from .models import TicketAnalysisNewPipelineFile, TicketAnalysisNewPipelineRun

    batch_id = import_run.batch_id
    try:
        run_dir = staging_root() / 'runs' / batch_id
        run_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.exception('Could not create SFTP staging directory')
        return {'skipped': True, 'reason': f'staging_dir_failed: {exc}'}

    files_meta: list[dict[str, Any]] = []
    for item in bundle:
        src = Path(item.local_path)
        # Staged name stays logical *.csv; source may already be *.csv.gz on disk.
        dest = run_dir / item.filename
        if src.suffix.lower() == '.gz' and not dest.name.lower().endswith('.gz'):
            dest = run_dir / f'{item.filename}.gz'
        try:
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
        except OSError as exc:
            logger.exception('Could not stage %s', item.filename)
            files_meta.append({
                'filename': item.filename,
                'size': item.size,
                'sha256': item.sha256,
                'error': str(exc)[:300],
            })
            continue
        files_meta.append({
            'filename': item.filename,
            'size': item.size,
            'sha256': item.sha256,
            'staged_path': str(dest),
            'ingest_mode': (
                'staged_file' if is_deferred_source(item.filename, item.size) else 'relational_inline'
            ),
        })

    manifest = {
        'batch_id': batch_id,
        'staged_at': datetime.now(timezone.utc).isoformat(),
        'staging_root': str(run_dir),
        'cleansing_inbox': str(cleansing_inbox_dir()),
        'files': files_meta,
    }
    try:
        _write_manifest(batch_id, manifest)
    except OSError:
        logger.exception('Could not write pipeline manifest for batch %s', batch_id)

    try:
        assert_pipeline_tables_ready()
    except RuntimeError as exc:
        logger.error('Pipeline ORM staging skipped: %s', exc)
        return {**manifest, 'skipped': True, 'reason': str(exc)}

    pipeline_run, _ = TicketAnalysisNewPipelineRun.objects.get_or_create(
        import_run=import_run,
        defaults={
            'batch_id': batch_id,
            'staging_path': str(run_dir),
            'status': 'staging',
        },
    )
    pipeline_run.staging_path = str(run_dir)
    pipeline_run.status = 'staging'
    pipeline_run.save(update_fields=['staging_path', 'status', 'updated_at'])

    for item in bundle:
        dest = run_dir / item.filename
        if not dest.is_file():
            continue
        ingest_mode = 'staged_file' if is_deferred_source(item.filename, item.size) else 'relational_inline'
        ingest_status = 'pending' if ingest_mode == 'staged_file' else 'skipped'
        TicketAnalysisNewPipelineFile.objects.update_or_create(
            pipeline_run=pipeline_run,
            filename=item.filename,
            defaults={
                'staged_path': str(dest),
                'byte_size': item.size,
                'remote_sha256': item.sha256,
                'ingest_mode': ingest_mode,
                'ingest_status': ingest_status,
            },
        )

    pipeline_run.manifest_json = manifest
    pipeline_run.status = 'staged'
    pipeline_run.save(update_fields=['manifest_json', 'status', 'updated_at'])
    return manifest


def _publish_files_from_staging_dir(
    batch_id: str,
    inbox: Path,
) -> list[dict[str, Any]]:
    """Fallback when ORM pipeline rows missing (partial deploy / migration lag)."""
    run_dir = staging_root() / 'runs' / batch_id
    if not run_dir.is_dir():
        return []
    published: list[dict[str, Any]] = []
    staged = list(run_dir.glob('*.csv')) + list(run_dir.glob('*.csv.gz'))
    for src in sorted(staged, key=lambda p: p.name.casefold()):
        if not src.is_file() or '.part.' in src.name:
            continue
        dest = inbox / src.name
        if src.resolve() != dest.resolve():
            if dest.exists():
                dest.unlink()
            try:
                os.link(src, dest)
                method = 'hardlink'
            except OSError:
                shutil.copy2(src, dest)
                method = 'copy'
        else:
            method = 'inplace'
        logical = src.name[:-3] if src.name.lower().endswith('.csv.gz') else src.name
        published.append({
            'filename': logical,
            'inbox_path': str(dest),
            'method': method,
            'ingest_mode': (
                'staged_file'
                if is_deferred_source(logical, src.stat().st_size)
                else 'relational_inline'
            ),
            'byte_size': src.stat().st_size,
        })
    return published


def publish_inbox_for_cleansing(batch_id: str) -> dict[str, Any]:
    """
    Expose staged CSVs to DataCleansing inbox (copy/hardlink). DATASTORE uses file-first path.
    """
    from .models import TicketAnalysisNewPipelineFile, TicketAnalysisNewPipelineRun

    inbox = cleansing_inbox_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    data_dir = inbox.parent
    data_dir.mkdir(parents=True, exist_ok=True)
    meta_path = inbox / 'manifest.json'

    pipeline_run = None
    try:
        pipeline_run = TicketAnalysisNewPipelineRun.objects.get(batch_id=batch_id)
    except TicketAnalysisNewPipelineRun.DoesNotExist:
        logger.warning('Pipeline run missing for batch %s; trying staging folder fallback.', batch_id)

    published: list[dict[str, Any]] = []
    if pipeline_run is None:
        published = _publish_files_from_staging_dir(batch_id, inbox)
        if not published:
            return {
                'ok': False,
                'error': 'pipeline run not found and no staged CSV folder',
                'inbox': str(inbox),
                'staging_tried': str(staging_root() / 'runs' / batch_id),
            }
    for pf in (pipeline_run.files.all() if pipeline_run else []):
        src = Path(pf.staged_path)
        if not src.is_file():
            pf.ingest_status = 'failed'
            pf.error_summary = 'staged file missing'
            pf.save(update_fields=['ingest_status', 'error_summary', 'updated_at'])
            continue
        dest = inbox / src.name
        if src.resolve() != dest.resolve():
            if dest.exists():
                dest.unlink()
            try:
                os.link(src, dest)
                method = 'hardlink'
            except OSError:
                shutil.copy2(src, dest)
                method = 'copy'
        else:
            method = 'inplace'
        pf.cleansing_inbox_path = str(dest)
        pf.ingest_status = 'ready_for_cleansing'
        pf.save(update_fields=['cleansing_inbox_path', 'ingest_status', 'updated_at'])
        published.append({
            'filename': pf.filename,
            'inbox_path': str(dest),
            'method': method,
            'ingest_mode': pf.ingest_mode,
            'byte_size': pf.byte_size,
        })

    if not published and pipeline_run:
        published = _publish_files_from_staging_dir(batch_id, inbox)

    manifest = {
        'batch_id': batch_id,
        'published_at': dj_timezone.now().isoformat(),
        'inbox': str(inbox),
        'cleansing_root': str(getattr(settings, 'DATA_CLEANSING_ROOT', '')),
        'files': published,
    }
    meta_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    if pipeline_run:
        pipeline_run.status = 'ready_for_cleansing'
        pipeline_run.cleansing_published_at = dj_timezone.now()
        pipeline_run.save(update_fields=['status', 'cleansing_published_at', 'updated_at'])
    logger.info(
        'DataCleansing inbox publish batch=%s files=%s inbox=%s',
        batch_id,
        len(published),
        inbox,
    )
    return {'ok': True, 'inbox': str(inbox), 'files': published, 'file_count': len(published)}


def pipeline_status(batch_id: str | None = None) -> dict[str, Any]:
    from .models import TicketAnalysisNewPipelineRun

    qs = TicketAnalysisNewPipelineRun.objects.all().order_by('-created_at')
    if batch_id:
        qs = qs.filter(batch_id=batch_id)
    run = qs.first()
    if not run:
        return {'active': False}
    files = list(
        run.files.values(
            'filename', 'byte_size', 'ingest_mode', 'ingest_status',
            'rows_ingested', 'checkpoint_row', 'cleansing_inbox_path', 'error_summary',
        )
    )
    return {
        'active': True,
        'batch_id': run.batch_id,
        'status': run.status,
        'staging_path': run.staging_path,
        'cleansing_inbox': str(cleansing_inbox_dir()),
        'datastore_mode': datastore_ingest_mode(),
        'files': files,
    }


def process_datastore_chunk(*, max_rows: int | None = None) -> dict[str, Any]:
    """
    Optional chunked SQL ingest for DATASTORE (chunked_sql mode only).
    staged_file mode returns skipped.
    """
    if datastore_ingest_mode() != 'chunked_sql':
        return {'skipped': True, 'reason': 'datastore_mode=staged_file'}

    from django.utils import timezone

    from .models import (
        TicketAnalysisNewImportRun,
        TicketAnalysisNewPipelineFile,
        TicketAnalysisNewPipelineRun,
    )
    from .ticket_analysis_new_import import _natural_key, _read_csv_rows
    from .ticket_analysis_new_relational import upsert_rows
    from .ticket_analysis_new_source import get_or_create_ta_new_config

    # Never compete with a live SFTP import — that deadlock (1205) kills ticket publish
    # after millions of Rows, leaving Tickets/Events = 0 in Recent runs.
    try:
        cfg = get_or_create_ta_new_config()
        lease_busy = bool(
            (cfg.lease_token or '').strip()
            and cfg.lease_expires_at
            and cfg.lease_expires_at > timezone.now()
        )
        import_busy = TicketAnalysisNewImportRun.objects.filter(status='running').exists()
        if lease_busy or import_busy:
            return {
                'skipped': True,
                'reason': 'sftp_import_in_progress',
                'lease_busy': lease_busy,
                'import_busy': import_busy,
            }
    except Exception:
        logger.exception('DATASTORE chunk busy-check failed; skipping chunk to protect import')
        return {'skipped': True, 'reason': 'busy_check_failed'}

    chunk = max_rows or int(getattr(settings, 'TAN_PIPELINE_DATASTORE_CHUNK_ROWS', 25_000))
    run = TicketAnalysisNewPipelineRun.objects.filter(
        status__in=('staged', 'ingesting', 'ready_for_cleansing'),
    ).order_by('-created_at').first()
    if not run:
        return {'skipped': True, 'reason': 'no_pipeline_run'}

    pf = (
        TicketAnalysisNewPipelineFile.objects.filter(
            pipeline_run=run,
            filename='TBL_DATASTORE.csv',
            ingest_mode__in=('staged_file', 'chunked_sql'),
        )
        .first()
    )
    if not pf or pf.ingest_status == 'done':
        return {'skipped': True, 'reason': 'datastore_not_pending'}

    path = Path(pf.staged_path)
    if not path.is_file():
        pf.ingest_status = 'failed'
        pf.error_summary = 'missing staged datastore file'
        pf.save(update_fields=['ingest_status', 'error_summary', 'updated_at'])
        return {'ok': False, 'error': pf.error_summary}

    pf.ingest_mode = 'chunked_sql'
    pf.ingest_status = 'ingesting'
    run.status = 'ingesting'
    run.save(update_fields=['status', 'updated_at'])
    pf.save(update_fields=['ingest_mode', 'ingest_status', 'updated_at'])

    headers: list[str] = []
    entries: list[tuple[str, str, dict[str, str]]] = []
    import hashlib
    import json

    skipped_start = pf.checkpoint_row
    seen = 0
    for row_number, row in _read_csv_rows(path):
        seen += 1
        if seen <= skipped_start:
            continue
        if not headers:
            headers = list(row.keys())
        serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        row_hash = hashlib.sha256(serialized.encode('utf-8')).hexdigest()
        nk = _natural_key('TBL_DATASTORE.csv', row, row_number)
        entries.append((nk, row_hash, row))
        if len(entries) >= chunk:
            break

    if not entries:
        pf.ingest_status = 'done'
        pf.save(update_fields=['ingest_status', 'updated_at'])
        return {'ok': True, 'done': True, 'rows_ingested': pf.rows_ingested}

    from .ticket_analysis_new_import import _call_with_sql_retry

    written, unchanged = _call_with_sql_retry(
        lambda: upsert_rows('TBL_DATASTORE.csv', headers, entries),
        label='datastore_chunk_upsert',
        attempts=6,
    )
    pf.checkpoint_row = skipped_start + len(entries)
    pf.rows_ingested = (pf.rows_ingested or 0) + written
    pf.save(update_fields=['checkpoint_row', 'rows_ingested', 'updated_at'])

    done = len(entries) < chunk
    if done:
        pf.ingest_status = 'done'
        pf.save(update_fields=['ingest_status', 'updated_at'])
    return {
        'ok': True,
        'written': written,
        'unchanged': unchanged,
        'checkpoint_row': pf.checkpoint_row,
        'done': done,
    }
