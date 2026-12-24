"""Save uploaded CSV files into DataCleansing folders."""
from __future__ import annotations

import re
from pathlib import Path

from .paths import processed_dir, uploads_dir

_MAX_BYTES = 512 * 1024 * 1024  # 512 MB per file
_SAFE_NAME = re.compile(r'[^\w.\-]+', re.UNICODE)


def sanitize_csv_filename(name: str) -> str:
    base = Path(name or '').name.strip()
    if not base:
        raise ValueError('Empty file name')
    if not base.lower().endswith('.csv'):
        base = f'{Path(base).stem}.csv'
    stem = _SAFE_NAME.sub('_', Path(base).stem).strip('._') or 'upload'
    safe = f'{stem}.csv'
    if len(safe) > 200:
        safe = f'{safe[:190]}.csv'
    return safe


def _unique_path(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    if not dest.exists():
        return dest
    stem = Path(name).stem
    for i in range(1, 1000):
        candidate = folder / f'{stem}_{i}.csv'
        if not candidate.exists():
            return candidate
    raise ValueError('Too many files with the same name in target folder')


def save_uploaded_csv(
    uploaded_file,
    *,
    target: str = 'uploads',
    overwrite: bool = False,
) -> dict:
    """
    Persist one uploaded CSV. target: uploads | processed
    Returns file_key compatible with resolve_file_key.
    """
    if not uploaded_file:
        raise ValueError('No file')
    size = getattr(uploaded_file, 'size', None) or 0
    if size > _MAX_BYTES:
        raise ValueError(f'File too large (max {_MAX_BYTES // (1024 * 1024)} MB)')

    safe_name = sanitize_csv_filename(getattr(uploaded_file, 'name', '') or 'upload.csv')
    folder_key = (target or 'uploads').strip().lower()
    if folder_key == 'processed':
        folder = processed_dir()
        prefix = 'Processed'
    else:
        folder = uploads_dir()
        prefix = 'Uploads'

    if overwrite:
        dest = folder / safe_name
        folder.mkdir(parents=True, exist_ok=True)
    else:
        dest = _unique_path(folder, safe_name)

    with dest.open('wb') as out:
        for chunk in uploaded_file.chunks():
            out.write(chunk)

    return {
        'ok': True,
        'file_key': f'{prefix}/{dest.name}',
        'path': str(dest.resolve()),
        'name': dest.name,
        'size_mb': round(dest.stat().st_size / (1024 * 1024), 2),
    }
