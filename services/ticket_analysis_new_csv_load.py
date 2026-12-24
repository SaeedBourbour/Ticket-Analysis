"""Load every local SDM CSV into dbo.tan_sftp_* (schema first, then upsert)."""
from __future__ import annotations

import csv
import hashlib
import json
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from django.conf import settings

from .ticket_analysis_new_encoding import normalize_csv_column_name
from .ticket_analysis_new_relational import (
    canonical_source_csv,
    count_rows,
    ensure_source_schemas,
    register_source_metadata,
    register_source_schema,
    source_table_name,
    upsert_rows,
)

logger = logging.getLogger(__name__)

ProgressFn = Callable[[str], None]


@contextmanager
def quiet_sql_logging():
    """DEBUG SQL logging dumps every executemany payload and stalls bulk load."""
    names = ('django.db.backends', 'django.db.backends.schema')
    previous = {name: logging.getLogger(name).level for name in names}
    for name in names:
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        yield
    finally:
        for name, level in previous.items():
            logging.getLogger(name).setLevel(level)


def default_sdm_data_dir() -> Path:
    """Default local CSV folder: config.local_dest_path or <BASE_DIR>/services/SDM_Data."""
    try:
        from .ticket_analysis_new_source import get_or_create_ta_new_config

        cfg = get_or_create_ta_new_config()
        custom = (getattr(cfg, 'local_dest_path', '') or '').strip()
        if custom:
            return Path(custom).expanduser().resolve()
    except Exception:
        # Config table / migration may be unavailable during early bootstrap.
        pass
    return (Path(settings.BASE_DIR) / 'services' / 'SDM_Data').resolve()


def discover_local_csv_files(folder: Path) -> list[Path]:
    """Prefer plain ``*.csv``; include ``*.csv.gz`` only when the plain file is absent.

    Encoding-suffix copies (``*_utf8.csv``) are skipped, same as the SFTP import.
    """
    from .ticket_analysis_new_datasource_registry import is_encoding_variant_csv

    found: dict[str, Path] = {}
    for path in folder.glob('*.csv'):
        if path.is_file() and '.part.' not in path.name and not is_encoding_variant_csv(path.name):
            found[path.name.casefold()] = path
    for path in folder.glob('*.csv.gz'):
        if not path.is_file() or '.part.' in path.name:
            continue
        plain_name = path.name[:-3]  # strip .gz
        if is_encoding_variant_csv(plain_name):
            continue
        if plain_name.casefold() not in found:
            found[plain_name.casefold()] = path
    return sorted(found.values(), key=lambda p: p.name.casefold())


def read_csv_headers(path: Path) -> list[str]:
    from .ticket_analysis_new_sftp import open_sdm_csv_text

    with open_sdm_csv_text(path, encoding='utf-8-sig', newline='') as stream:
        headers = [
            normalize_csv_column_name(value)
            for value in (next(csv.reader(stream), []) or [])
            if normalize_csv_column_name(value)
        ]
    if not headers:
        raise ValueError(f'Empty CSV header: {path.name}')
    return headers


def bootstrap_tables_from_folder(folder: Path) -> dict[str, dict[str, Any]]:
    paths = discover_local_csv_files(folder)
    if not paths:
        raise FileNotFoundError(f'No CSV files found in: {folder}')
    schemas: list[tuple[str, list[str]]] = []
    for path in paths:
        headers = read_csv_headers(path)
        schemas.append((canonical_source_csv(path.name), headers))
    results = ensure_source_schemas(schemas)
    for filename, headers in schemas:
        register_source_schema(filename, headers)
    return results


def _iter_upsert_entries(path: Path, filename: str):
    from .ticket_analysis_new_import import _natural_key, _read_csv_rows

    for row_number, row in _read_csv_rows(path):
        serialized = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        yield (
            _natural_key(filename, row, row_number),
            hashlib.sha256(serialized.encode('utf-8')).hexdigest(),
            row,
        )


def load_csv_file(
    path: Path,
    *,
    chunk_size: int = 2500,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    filename = canonical_source_csv(path.name)
    headers = read_csv_headers(path)
    ensure_source_schemas([(filename, headers)])
    register_source_schema(filename, headers)
    table = source_table_name(filename)
    inserted = 0
    skipped = 0
    seen = 0
    buffer: list[tuple[str, str, dict[str, str]]] = []
    wide = len(headers) >= 200
    upsert_chunk = 50 if wide else 250
    last_reported = 0

    def flush() -> None:
        nonlocal inserted, skipped, buffer, last_reported
        if not buffer:
            return
        ins, skip = upsert_rows(filename, headers, buffer, chunk_size=upsert_chunk)
        inserted += ins
        skipped += skip
        buffer.clear()
        if progress and (seen - last_reported) >= 10000:
            last_reported = seen
            progress(f'{filename}: {seen} rows read, {inserted} upserted, {skipped} unchanged')

    for entry in _iter_upsert_entries(path, filename):
        buffer.append(entry)
        seen += 1
        if len(buffer) >= chunk_size:
            flush()
    flush()
    register_source_metadata(filename, headers, count_rows(filename))
    result = {
        'file': filename,
        'table': table,
        'columns': len(headers),
        'read': seen,
        'upserted': inserted,
        'unchanged': skipped,
        'rows_in_table': count_rows(filename),
    }
    logger.info('Loaded %s -> dbo.%s (%s rows in table)', filename, table, result['rows_in_table'])
    return result


def load_folder(
    folder: Path,
    *,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    folder = folder.resolve()
    if not folder.is_dir():
        raise FileNotFoundError(f'CSV directory not found: {folder}')
    paths = discover_local_csv_files(folder)
    if not paths:
        raise FileNotFoundError(f'No CSV files found in: {folder}')
    schema = bootstrap_tables_from_folder(folder)
    files: list[dict[str, Any]] = []
    with quiet_sql_logging():
        for path in paths:
            if progress:
                progress(f'Loading {path.name} ({path.stat().st_size} bytes)…')
            files.append(load_csv_file(path, progress=progress))
            if progress:
                last = files[-1]
                progress(
                    f"Finished {last['file']} -> dbo.{last['table']} "
                    f"table_rows={last['rows_in_table']}"
                )
    return {
        'folder': str(folder),
        'schema': schema,
        'files': files,
        'tables': len(files),
        'rows_read': sum(item['read'] for item in files),
        'rows_upserted': sum(item['upserted'] for item in files),
    }
