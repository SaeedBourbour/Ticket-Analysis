"""Scan and query CSV / Excel via DuckDB (core from DataCleansing/lib/data_io)."""
from __future__ import annotations

import csv
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd

from .paths import (
    active_staging_batch_dir,
    data_dir,
    processed_dir,
    sftp_inbox_dir,
    staging_root,
    uploads_dir,
)

_duckdb = None
_pandas = None


def _require_duckdb():
    global _duckdb
    if _duckdb is None:
        try:
            import duckdb as _duckdb_mod
        except ImportError as exc:
            raise ImportError(
                'Data Cleansing needs duckdb. Offline install example: '
                'pip install --no-index --find-links .\\wheels -r requirements.txt'
            ) from exc
        _duckdb = _duckdb_mod
    return _duckdb


def _require_pandas():
    global _pandas
    if _pandas is None:
        try:
            import pandas as _pandas_mod
        except ImportError as exc:
            raise ImportError(
                'Data Cleansing needs pandas. Offline install example: '
                'pip install --no-index --find-links .\\wheels -r requirements.txt'
            ) from exc
        _pandas = _pandas_mod
    return _pandas

SUPPORTED_SUFFIXES = {'.csv', '.xlsx', '.xls', '.xlsm'}
UTF8_BOM = b'\xef\xbb\xbf'
CSV_ENCODING = 'utf-8'


def ensure_dirs() -> None:
    data_dir().mkdir(parents=True, exist_ok=True)
    processed_dir().mkdir(parents=True, exist_ok=True)
    uploads_dir().mkdir(parents=True, exist_ok=True)


def list_data_files(
    include_processed: bool = True,
    include_sftp_inbox: bool = True,
    include_active_staging: bool = True,
    include_uploads: bool = True,
) -> list[Path]:
    ensure_dirs()
    files: list[Path] = []
    seen: set[str] = set()
    folders = [data_dir()]
    if include_uploads:
        folders.append(uploads_dir())
    if include_processed:
        folders.append(processed_dir())
    if include_sftp_inbox:
        inbox = sftp_inbox_dir()
        inbox.mkdir(parents=True, exist_ok=True)
        folders.append(inbox)
    if include_active_staging:
        staging = active_staging_batch_dir()
        if staging:
            folders.append(staging)
    for folder in folders:
        if not folder.exists():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
                key = str(path.resolve())
                if key in seen:
                    continue
                seen.add(key)
                files.append(path)
    return files


def file_key_for(path: Path) -> str:
    root = data_dir().resolve()
    proc = processed_dir().resolve()
    upl = uploads_dir().resolve()
    inbox = sftp_inbox_dir().resolve()
    runs = (staging_root() / 'runs').resolve()
    resolved = path.resolve()
    if root in resolved.parents and resolved.parent == root:
        return f'Data/{resolved.name}'
    if proc in resolved.parents and resolved.parent == proc:
        return f'Processed/{resolved.name}'
    if upl in resolved.parents and resolved.parent == upl:
        return f'Uploads/{resolved.name}'
    if inbox in resolved.parents and resolved.parent == inbox:
        return f'sftp_inbox/{resolved.name}'
    if runs in resolved.parents:
        batch_id = resolved.parent.name
        return f'staging/{batch_id}/{resolved.name}'
    raise ValueError('file outside Data/Processed/Uploads/sftp_inbox/staging')


def table_name_for(path: Path) -> str:
    stem = path.stem
    name = re.sub(r'[^\w]+', '_', stem, flags=re.UNICODE)
    name = re.sub(r'_+', '_', name).strip('_')
    if not name or name[0].isdigit():
        name = f't_{name}'
    return name.upper()


def escape_sql_string(value: str) -> str:
    return value.replace("'", "''")


def csv_read_options(path: Path) -> str:
    return (
        f"read_csv('{escape_sql_string(str(path))}', "
        f"header=true, auto_detect=true, sample_size=20000, "
        f"ignore_errors=true, null_padding=true, parallel=false, "
        f"all_varchar=true, encoding='{CSV_ENCODING}')"
    )


def excel_read_options(path: Path, sheet: str | None = None) -> str:
    sheet_clause = f", sheet='{escape_sql_string(sheet)}'" if sheet else ''
    return (
        f"read_xlsx('{escape_sql_string(str(path))}', "
        f"header=true, all_varchar=true{sheet_clause})"
    )


def source_sql(path: Path, sheet: str | None = None) -> str:
    suffix = path.suffix.lower()
    if suffix == '.csv':
        return csv_read_options(path)
    if suffix in {'.xlsx', '.xls', '.xlsm'}:
        if suffix == '.xls':
            raise ValueError('Convert legacy .xls to CSV or XLSX first.')
        return excel_read_options(path, sheet=sheet)
    raise ValueError(f'Unsupported format: {suffix}')


def get_connection():
    con = _require_duckdb().connect(database=':memory:')
    try:
        con.execute('INSTALL excel; LOAD excel;')
    except Exception:
        pass
    return con


def file_overview(path: Path, exact_count: bool = True) -> dict:
    con = get_connection()
    try:
        src = source_sql(path)
        cols_df = con.execute(f'DESCRIBE SELECT * FROM {src}').fetchdf()
        columns = cols_df['column_name'].tolist()
        row_count = int(con.execute(f'SELECT COUNT(*) FROM {src}').fetchone()[0])
        return {
            'file_key': file_key_for(path),
            'name': path.name,
            'folder': path.parent.name,
            'table': table_name_for(path),
            'rows': row_count,
            'cols': len(columns),
            'columns': columns,
            'size_mb': round(path.stat().st_size / (1024 * 1024), 2),
        }
    finally:
        con.close()


def preview_rows(path: Path, limit: int = 50, columns: list[str] | None = None) -> 'pd.DataFrame':
    con = get_connection()
    try:
        src = source_sql(path)
        if columns:
            quoted = ', '.join(f'"{c}"' for c in columns)
            sql = f'SELECT {quoted} FROM {src} LIMIT {int(limit)}'
        else:
            sql = f'SELECT * FROM {src} LIMIT {int(limit)}'
        return con.execute(sql).fetchdf()
    finally:
        con.close()


EMPTY_VALUE_TOKENS = (
    'none', 'null', 'nan', 'nat', 'n/a', 'na', '#n/a', '-', '--',
)


def _empty_token_sql_list() -> str:
    return ', '.join(f"'{t}'" for t in EMPTY_VALUE_TOKENS)


def null_blank_stats(
    path: Path,
    columns: list[str] | None = None,
    batch_size: int = 40,
) -> 'pd.DataFrame':
    pd = _require_pandas()
    con = get_connection()
    try:
        src = source_sql(path)
        if columns is None:
            columns = [r[0] for r in con.execute(f'DESCRIBE SELECT * FROM {src}').fetchall()]
        if not columns:
            return pd.DataFrame(
                columns=[
                    'column_name', 'total_rows', 'null_count', 'blank_count',
                    'none_like_count', 'null_or_blank_count', 'filled_count', 'null_or_blank_pct',
                ]
            )

        total_rows = int(con.execute(f'SELECT COUNT(*) FROM {src}').fetchone()[0])
        tokens_sql = _empty_token_sql_list()
        records: list[dict] = []

        for i in range(0, len(columns), batch_size):
            batch = columns[i : i + batch_size]
            select_parts = []
            for col in batch:
                q = f'"{col}"'
                trimmed = f'TRIM(CAST({q} AS VARCHAR))'
                select_parts.append(
                    f"""
                    SUM(CASE WHEN {q} IS NULL THEN 1 ELSE 0 END) AS "{col}__null",
                    SUM(
                        CASE
                            WHEN {q} IS NOT NULL AND {trimmed} = ''
                            THEN 1 ELSE 0
                        END
                    ) AS "{col}__blank",
                    SUM(
                        CASE
                            WHEN {q} IS NOT NULL AND {trimmed} <> ''
                             AND LOWER({trimmed}) IN ({tokens_sql})
                            THEN 1 ELSE 0
                        END
                    ) AS "{col}__none_like"
                    """
                )
            sql = f"SELECT {', '.join(select_parts)} FROM {src}"
            row = con.execute(sql).fetchone()
            for idx, col in enumerate(batch):
                null_count = int(row[idx * 3] or 0)
                blank_count = int(row[idx * 3 + 1] or 0)
                none_like_count = int(row[idx * 3 + 2] or 0)
                null_or_blank = null_count + blank_count + none_like_count
                pct = round((null_or_blank / total_rows) * 100, 2) if total_rows else 0.0
                records.append({
                    'column_name': col,
                    'total_rows': total_rows,
                    'null_count': null_count,
                    'blank_count': blank_count,
                    'none_like_count': none_like_count,
                    'null_or_blank_count': null_or_blank,
                    'filled_count': total_rows - null_or_blank,
                    'null_or_blank_pct': pct,
                })

        return pd.DataFrame.from_records(records).sort_values(
            by=['null_or_blank_pct', 'null_or_blank_count'],
            ascending=False,
        ).reset_index(drop=True)
    finally:
        con.close()


def columns_over_null_blank_threshold(
    stats: 'pd.DataFrame',
    *,
    threshold: float,
    mode: str = 'percent',
    metric: str = 'null_or_blank',
) -> list[str]:
    pd = _require_pandas()
    if stats.empty:
        return []

    work = stats.copy()
    total = work['total_rows'].clip(lower=1)

    if metric == 'null':
        work['_metric_count'] = work['null_count']
    elif metric == 'blank':
        work['_metric_count'] = work['blank_count']
    elif metric == 'none_like':
        if 'none_like_count' not in work.columns:
            work['none_like_count'] = 0
        work['_metric_count'] = work['none_like_count']
    elif metric == 'null_or_blank':
        work['_metric_count'] = work['null_or_blank_count']
    else:
        raise ValueError(f'invalid metric: {metric}')

    work['_metric_pct'] = ((work['_metric_count'] / total) * 100).round(2)
    compare_col = '_metric_pct' if mode == 'percent' else '_metric_count'
    mask = work[compare_col] >= float(threshold)
    return work.loc[mask, 'column_name'].tolist()


def _unique_output_path(preferred: Path) -> Path:
    if not preferred.exists():
        return preferred
    stamp = time.strftime('%Y%m%d_%H%M%S')
    return preferred.with_name(f'{preferred.stem}_{stamp}{preferred.suffix}')


def _replace_file(src: Path, dest: Path) -> Path:
    import shutil

    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    candidates = [dest, _unique_output_path(dest)]

    for target in candidates:
        for _ in range(5):
            try:
                shutil.copy2(src, target)
                return target
            except (PermissionError, OSError) as exc:
                last_error = exc
                time.sleep(0.4)

    raise OSError(
        'Could not save output (file locked?). Close Excel and retry. '
        f'Detail: {last_error}'
    )


def export_selected_columns(
    path: Path,
    keep_columns: list[str],
    output_name: str | None = None,
    chunk_size: int = 20_000,
) -> Path:
    ensure_dirs()
    if not keep_columns:
        raise ValueError('Select at least one column.')

    safe_name = output_name or f'{path.stem}_cleaned.csv'
    safe_name = Path(safe_name).name
    if not safe_name.lower().endswith('.csv'):
        safe_name += '.csv'
    out_path = processed_dir() / safe_name

    tmp_dir = Path(tempfile.gettempdir())
    tmp_path = tmp_dir / f'datacleaning_{uuid.uuid4().hex}.csv'

    con = get_connection()
    try:
        src = source_sql(path)
        quoted = ', '.join(f'"{c}"' for c in keep_columns)
        result = con.execute(f'SELECT {quoted} FROM {src}')
        headers = [d[0] for d in result.description]

        with tmp_path.open('w', encoding='utf-8-sig', newline='') as fh:
            writer = csv.writer(fh)
            writer.writerow(headers)
            while True:
                rows = result.fetchmany(chunk_size)
                if not rows:
                    break
                writer.writerows(rows)
    finally:
        con.close()

    try:
        final_path = _replace_file(tmp_path, out_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return final_path


def run_sql(sql: str, available_files: list[Path] | None = None) -> 'pd.DataFrame':
    con = get_connection()
    try:
        files = available_files if available_files is not None else list_data_files()
        for path in files:
            try:
                src = source_sql(path)
            except ValueError:
                continue
            view = table_name_for(path)
            con.execute(f'CREATE OR REPLACE VIEW {view} AS SELECT * FROM {src}')
        return con.execute(sql).fetchdf()
    finally:
        con.close()


def assert_readonly_sql(sql: str) -> None:
    """Reject mutating DuckDB statements in the management SQL runner."""
    stripped = re.sub(r'--[^\n]*', '', sql)
    stripped = re.sub(r'/\*.*?\*/', '', stripped, flags=re.DOTALL)
    first = stripped.strip().split(None, 1)[0].upper() if stripped.strip() else ''
    if first not in ('SELECT', 'WITH', 'DESCRIBE', 'SHOW', 'EXPLAIN'):
        raise ValueError('Only read-only queries (SELECT / WITH / DESCRIBE / SHOW) are allowed.')
