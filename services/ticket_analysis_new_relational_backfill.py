"""Backfill dbo.tan_sftp_* tables from staged SFTP CSVs (ops recovery)."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from .ticket_analysis_new_encoding import normalize_csv_column_name
from .ticket_analysis_new_import import (
    REQUIRED_HEADERS,
    SOURCE_ORDER,
    _natural_key,
    _read_csv_rows,
    _validate_headers,
)
from .ticket_analysis_new_pipeline import (
    ALWAYS_INLINE_RELATIONAL_SOURCES,
    staging_root,
)
from .ticket_analysis_new_relational import (
    count_rows,
    existing_storage_table,
    normalize_source_key,
    register_source_metadata,
    repair_legacy_identity_header_tables,
    skip_relational_upsert,
    upsert_rows,
    use_relational_storage,
)

BACKFILL_REQUIRED_WF_SOURCES = (
    'NF_SYS_PROCESS.csv',
    'NF_SYS_PROCESS_RECORD.csv',
)

logger = logging.getLogger(__name__)


def _staging_dir_for_batch(batch_id: str) -> Path | None:
    batch_id = (batch_id or '').strip()
    if batch_id:
        run_dir = staging_root() / 'runs' / batch_id
        if run_dir.is_dir():
            return run_dir
    active_file = staging_root() / 'active' / 'batch_id.txt'
    if active_file.is_file():
        active_batch = active_file.read_text(encoding='utf-8').strip()
        if active_batch:
            run_dir = staging_root() / 'runs' / active_batch
            if run_dir.is_dir():
                return run_dir
    return None


def ingest_staged_csv_to_relational(source_file: str, csv_path: Path) -> dict[str, Any]:
    from .ticket_analysis_new_datasource_registry import is_inline_relational_datasource

    if not use_relational_storage():
        return {'ok': False, 'error': 'TAN_SFTP_USE_RELATIONAL_TABLES is disabled'}
    if (
        source_file not in ALWAYS_INLINE_RELATIONAL_SOURCES
        and not is_inline_relational_datasource(source_file)
    ):
        return {'ok': False, 'error': f'{source_file} is not an inline relational source'}
    if skip_relational_upsert(source_file):
        return {'ok': True, 'source': source_file, 'skipped': True, 'reason': 'relational_upsert_disabled'}
    from .ticket_analysis_new_sftp import open_sdm_csv_text, resolve_sdm_csv_path

    resolved = resolve_sdm_csv_path(csv_path)
    if not resolved.is_file():
        return {'ok': False, 'error': f'file not found: {csv_path}'}

    with open_sdm_csv_text(resolved, encoding='utf-8-sig', newline='') as header_stream:
        headers = [
            normalize_csv_column_name(x)
            for x in (next(csv.reader(header_stream), []) or [])
        ]
    _validate_headers(source_file, headers)

    entries: list[tuple[str, str, dict[str, str]]] = []
    rows_read = 0
    for row_number, row in _read_csv_rows(resolved):
        rows_read += 1
        serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        entries.append((
            _natural_key(source_file, row, row_number),
            hashlib.sha256(serialized.encode('utf-8')).hexdigest(),
            row,
        ))

    upserted = 0
    unchanged = 0
    chunk = 500
    for offset in range(0, len(entries), chunk):
        slice_entries = entries[offset : offset + chunk]
        ins, skip = upsert_rows(source_file, headers, slice_entries, chunk_size=100)
        upserted += ins
        unchanged += skip

    register_source_metadata(
        source_file,
        headers,
        count_rows(normalize_source_key(source_file)),
    )
    return {
        'ok': True,
        'source': source_file,
        'rows_read': rows_read,
        'upserted': upserted,
        'unchanged': unchanged,
        'table_rows': count_rows(normalize_source_key(source_file)),
    }


def ingest_flexible_csv_to_relational(
    csv_path: Path,
    *,
    source_file: str | None = None,
) -> dict[str, Any]:
    """Load any CSV into dbo.tan_sftp_* (uploads / custom names; no SFTP header rules)."""
    if not use_relational_storage():
        return {'ok': False, 'error': 'TAN_SFTP_USE_RELATIONAL_TABLES is disabled'}
    source_file = (source_file or csv_path.name).strip()
    if source_file.lower().endswith('.csv.gz'):
        source_file = source_file[:-3]
    if not source_file.lower().endswith('.csv'):
        source_file = f'{Path(source_file).stem}.csv'
    if skip_relational_upsert(source_file):
        return {'ok': True, 'source': source_file, 'skipped': True, 'reason': 'relational_upsert_disabled'}
    from .ticket_analysis_new_sftp import open_sdm_csv_text, resolve_sdm_csv_path

    resolved = resolve_sdm_csv_path(csv_path)
    if not resolved.is_file():
        return {'ok': False, 'error': f'file not found: {csv_path}'}

    with open_sdm_csv_text(resolved, encoding='utf-8-sig', newline='') as header_stream:
        headers = [
            normalize_csv_column_name(x)
            for x in (next(csv.reader(header_stream), []) or [])
        ]
    if not headers:
        return {'ok': False, 'error': 'CSV has no header row'}

    entries: list[tuple[str, str, dict[str, str]]] = []
    rows_read = 0
    for row_number, row in _read_csv_rows(resolved):
        rows_read += 1
        serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        entries.append((
            _natural_key(source_file, row, row_number),
            hashlib.sha256(serialized.encode('utf-8')).hexdigest(),
            row,
        ))

    upserted = 0
    unchanged = 0
    chunk = 500
    for offset in range(0, len(entries), chunk):
        slice_entries = entries[offset : offset + chunk]
        ins, skip = upsert_rows(source_file, headers, slice_entries, chunk_size=100)
        upserted += ins
        unchanged += skip

    register_source_metadata(
        source_file,
        headers,
        count_rows(normalize_source_key(source_file)),
    )
    return {
        'ok': True,
        'source': source_file,
        'flexible': True,
        'rows_read': rows_read,
        'upserted': upserted,
        'unchanged': unchanged,
        'table_rows': count_rows(normalize_source_key(source_file)),
    }


def backfill_relational_from_staging(
    batch_id: str,
    *,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    """
    Load staged CSVs into WF relational tables without a full SFTP re-import.
    Use after fixing pipeline deferral or when import skipped large files.
    """
    staging_dir = _staging_dir_for_batch(batch_id)
    if not staging_dir:
        return {
            'ok': False,
            'error': 'no_staging_dir',
            'hint': (
                f'Expected CSVs under {staging_root() / "runs" / "<batch_id>"}. '
                'Run: python manage.py sync_ticket_analysis_new_sftp --full'
            ),
        }

    repair_legacy_identity_header_tables()
    from .ticket_analysis_new_datasource_registry import (
        effective_source_order,
        is_inline_relational_datasource,
    )

    staging_names = {p.name for p in staging_dir.iterdir() if p.is_file()}
    required_in_staging = list(sources) if sources else list(BACKFILL_REQUIRED_WF_SOURCES)
    missing_in_staging = [name for name in required_in_staging if name not in staging_names]
    if missing_in_staging:
        return {
            'ok': False,
            'error': 'staging_missing_core_csv',
            'staging_dir': str(staging_dir),
            'missing_in_staging': missing_in_staging,
            'hint': (
                f'Staging folder is missing: {", ".join(missing_in_staging)}. '
                'Run a successful SFTP Full sync so pipeline_staging/runs/<batch_id>/ '
                'contains the full CSV bundle (NF_SYS_PROCESS_RECORD is required for All Tickets views).'
            ),
        }
    inline_names = [
        name
        for name in effective_source_order(staging_names)
        if name in ALWAYS_INLINE_RELATIONAL_SOURCES or is_inline_relational_datasource(name)
    ]
    priority = (
        'TBL_UM_USER.csv',
        'TBL_UM_GROUP.csv',
        'TBL_FORMCONF_OPTIONS.csv',
        'NF_SYS_PROCESS.csv',
        'NF_SYS_PROCESS_RECORD.csv',
    )
    targets = sources or []
    if not targets:
        seen: set[str] = set()
        for name in (*priority, *inline_names):
            if name in staging_names and name not in seen:
                targets.append(name)
                seen.add(name)
    per_file: dict[str, Any] = {}
    for source_file in targets:
        path = staging_dir / source_file
        try:
            per_file[source_file] = ingest_staged_csv_to_relational(source_file, path)
        except Exception as exc:
            logger.exception('Backfill failed for %s', source_file)
            per_file[source_file] = {'ok': False, 'error': str(exc)[:500]}

    ok_count = sum(1 for v in per_file.values() if v.get('ok'))
    missing_on_wf = [
        name
        for name in BACKFILL_REQUIRED_WF_SOURCES
        if not existing_storage_table(name)
    ]
    if sources:
        success = ok_count > 0 and all(v.get('ok') for v in per_file.values())
    else:
        success = ok_count > 0 and not missing_on_wf
    return {
        'ok': success,
        'staging_dir': str(staging_dir),
        'files_ok': ok_count,
        'files_total': len(targets),
        'results': per_file,
        'missing_on_wf_after': missing_on_wf,
        'core_tables_ready': not missing_on_wf,
    }
