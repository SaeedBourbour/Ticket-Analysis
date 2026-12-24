"""Load cleansed SFTP CSVs from DataCleansing folders into WF tan_sftp_* tables."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from django.conf import settings

from services.data_cleansing.paths import processed_dir, resolve_file_key, sftp_inbox_dir, uploads_dir
from services.ticket_analysis_new_import import SOURCE_ORDER
from services.ticket_analysis_new_pipeline import ALWAYS_INLINE_RELATIONAL_SOURCES
from services.ticket_analysis_new_relational import (
    count_rows,
    existing_storage_table,
    normalize_source_key,
    repair_legacy_identity_header_tables,
    resolve_storage_table,
    source_table_name,
    use_relational_storage,
)
from services.ticket_analysis_new_relational_backfill import (
    ingest_flexible_csv_to_relational,
    ingest_staged_csv_to_relational,
)

logger = logging.getLogger(__name__)

_KNOWN_SOURCES = {name.lower(): name for name in ALWAYS_INLINE_RELATIONAL_SOURCES}


def resolve_source_file_from_name(filename: str) -> str | None:
    """
    Map a cleansing file name to canonical SFTP source, e.g.
    NF_SYS_PROCESS_cleaned.csv → NF_SYS_PROCESS.csv
    """
    base = Path(filename or '').name.strip()
    if not base.lower().endswith('.csv'):
        return None
    if base.lower() in _KNOWN_SOURCES:
        return _KNOWN_SOURCES[base.lower()]
    stem = base[:-4]
    for suffix in ('_cleaned', '_CLEANED', '-cleaned'):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    candidate = f'{stem}.csv'
    if candidate.lower() in _KNOWN_SOURCES:
        return _KNOWN_SOURCES[candidate.lower()]
    from services.ticket_analysis_new_datasource_registry import is_wf_datasource_csv
    from services.ticket_analysis_new_relational import canonical_source_csv

    if is_wf_datasource_csv(candidate):
        return canonical_source_csv(candidate)
    return None


def relational_table_status() -> list[dict[str, Any]]:
    """Row counts for inline SFTP sources on the current WF connection."""
    rows: list[dict[str, Any]] = []
    if not use_relational_storage():
        return rows
    for source_file in sorted(ALWAYS_INLINE_RELATIONAL_SOURCES):
        table = existing_storage_table(source_file) or source_table_name(source_file)
        exists = existing_storage_table(source_file) is not None
        row_count = count_rows(normalize_source_key(source_file)) if exists else 0
        rows.append({
            'source_file': source_file,
            'table_name': table,
            'exists_on_db': exists,
            'row_count': row_count,
        })
    return rows


def load_cleansing_path_to_relational(path: Path) -> dict[str, Any]:
    source_file = resolve_source_file_from_name(path.name)
    try:
        repair_legacy_identity_header_tables()
        if source_file and source_file in ALWAYS_INLINE_RELATIONAL_SOURCES:
            result = ingest_staged_csv_to_relational(source_file, path)
        else:
            # Uploaded / custom CSV → dbo.tan_sftp_<stem> (column-driven, no SFTP header rules)
            result = ingest_flexible_csv_to_relational(path, source_file=path.name)
        result['path'] = str(path)
        sf = source_file or path.name
        result['table_name'] = resolve_storage_table(sf)
        result['source_file'] = sf
        return result
    except Exception as exc:
        logger.exception('Cleansing relational load failed for %s', path)
        return {
            'ok': False,
            'path': str(path),
            'source': source_file or path.name,
            'error': str(exc)[:500],
        }


def load_cleansing_file_key(file_key: str) -> dict[str, Any]:
    path = resolve_file_key(file_key)
    out = load_cleansing_path_to_relational(path)
    out['file_key'] = file_key
    return out


def _ordered_paths(paths: list[Path]) -> list[Path]:
    by_source: dict[str, Path] = {}
    extras: list[Path] = []
    for path in paths:
        src = resolve_source_file_from_name(path.name)
        if src:
            by_source[src] = path
        else:
            extras.append(path)
    ordered: list[Path] = []
    from services.ticket_analysis_new_datasource_registry import effective_source_order

    for src in effective_source_order(by_source.keys()):
        if src in by_source:
            ordered.append(by_source[src])
    for path in extras:
        if path not in ordered:
            ordered.append(path)
    return ordered


def load_cleansing_folder(
    *,
    include_processed: bool = True,
    include_sftp_inbox: bool = True,
    include_data: bool = False,
    include_uploads: bool = True,
    file_keys: list[str] | None = None,
) -> dict[str, Any]:
    """
    Import cleansed (or raw inbox) CSVs into dbo.tan_sftp_* in dependency-friendly order.
    """
    if not use_relational_storage():
        return {'ok': False, 'error': 'TAN_SFTP_USE_RELATIONAL_TABLES is disabled in settings'}

    paths: list[Path] = []
    if file_keys:
        for key in file_keys:
            key = (key or '').strip()
            if not key:
                continue
            try:
                paths.append(resolve_file_key(key))
            except (ValueError, FileNotFoundError) as exc:
                return {'ok': False, 'error': str(exc)}
    else:
        folders: list[Path] = []
        if include_sftp_inbox:
            folders.append(sftp_inbox_dir())
        if include_processed:
            folders.append(processed_dir())
        if include_uploads:
            folders.append(uploads_dir())
        if include_data:
            from services.data_cleansing.paths import data_dir

            folders.append(data_dir())
        seen: set[str] = set()
        for folder in folders:
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob('*.csv')):
                key = str(path.resolve())
                if key in seen:
                    continue
                seen.add(key)
                if resolve_source_file_from_name(path.name) or folder.resolve() == uploads_dir().resolve():
                    paths.append(path)

    paths = _ordered_paths(paths)
    if not paths:
        return {
            'ok': False,
            'error': 'no_importable_csv',
            'hint': (
                'Upload CSV to Uploads/, or put cleansed CSVs in Processed/ or sftp_inbox/ '
                f'under {getattr(settings, "DATA_CLEANSING_ROOT", "DataCleansing")}'
            ),
        }

    per_file: dict[str, Any] = {}
    for path in paths:
        src = resolve_source_file_from_name(path.name) or path.name
        per_file[src] = load_cleansing_path_to_relational(path)

    ok_count = sum(1 for v in per_file.values() if v.get('ok'))
    return {
        'ok': ok_count > 0,
        'files_ok': ok_count,
        'files_total': len(per_file),
        'results': per_file,
    }


def publish_tan_pages(*, batch_id: str, skip_views: bool = False) -> dict[str, Any]:
    """Deploy VW_TAN_* views and refresh TAN_MAT_* for All Tickets / Workflow / QA."""
    batch_id = (batch_id or '').strip()
    if not batch_id:
        return {'ok': False, 'error': 'active SFTP batch id is required (run SFTP sync first)'}

    from services.ticket_analysis_new_combined_sql import (
        TanCombinedViewsNotReadyError,
        deploy_combined_views,
        deploy_prerequisites_report,
        discover_existing_tan_sftp_tables,
    )
    from services.ticket_analysis_new_page_materialize import mat_row_counts, refresh_page_materialization

    existing = discover_existing_tan_sftp_tables()
    prereq = deploy_prerequisites_report(existing=existing)
    payload: dict[str, Any] = {
        'ok': False,
        'batch_id': batch_id,
        'prerequisites': prereq,
    }
    try:
        if skip_views:
            payload['materialized'] = refresh_page_materialization(batch_id)
        else:
            payload['deployed'] = deploy_combined_views(
                publish=True,
                materialize_batch_id=batch_id,
            )
        payload['mat_counts'] = mat_row_counts(batch_id)
        payload['ok'] = True
    except TanCombinedViewsNotReadyError as exc:
        payload['error'] = str(exc)
    except Exception as exc:
        logger.exception('publish_tan_pages failed')
        payload['error'] = str(exc)[:500]
    return payload
