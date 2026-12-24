"""Filesystem roots for Data Cleansing (CSV/Excel under Data/ and Processed/)."""

from __future__ import annotations



from pathlib import Path



from django.conf import settings





def cleansing_root() -> Path:

    custom = getattr(settings, 'DATA_CLEANSING_ROOT', None)

    if custom:

        return Path(custom).resolve()

    # Fallback when settings block missing (tests / legacy)

    base = Path(settings.BASE_DIR).resolve()

    for candidate in (base.parent / 'DataCleansing', base.parent.parent / 'DataCleansing'):

        if candidate.is_dir():

            return candidate.resolve()

    return (base.parent.parent / 'DataCleansing').resolve()





def staging_root() -> Path:

    custom = getattr(settings, 'TAN_PIPELINE_STAGING_ROOT', None)

    if custom:

        return Path(custom).resolve()

    return (cleansing_root() / 'pipeline_staging').resolve()





def sftp_inbox_dir() -> Path:

    """Same path SFTP publish uses (must match ticket_analysis_new_pipeline)."""

    custom = getattr(settings, 'TAN_DATA_CLEANSING_INBOX', None)

    if custom:

        return Path(custom).resolve()

    root = getattr(settings, 'DATA_CLEANSING_ROOT', None)

    if root:

        return (Path(root) / 'Data' / 'sftp_inbox').resolve()

    return (staging_root().parent / 'Data' / 'sftp_inbox').resolve()





def data_dir() -> Path:

    return cleansing_root() / 'Data'





def processed_dir() -> Path:

    return cleansing_root() / 'Processed'





def uploads_dir() -> Path:

    return cleansing_root() / 'Uploads'





def active_staging_batch_dir() -> Path | None:

    """Latest SFTP staged CSV folder (runs/<batch_id>)."""

    active_file = staging_root() / 'active' / 'batch_id.txt'

    batch_id = ''

    if active_file.is_file():

        batch_id = active_file.read_text(encoding='utf-8').strip()

    if not batch_id:

        runs = staging_root() / 'runs'

        if runs.is_dir():

            candidates = sorted(

                (p for p in runs.iterdir() if p.is_dir()),

                key=lambda p: p.stat().st_mtime,

                reverse=True,

            )

            if candidates:

                batch_id = candidates[0].name

    if not batch_id:

        return None

    run_dir = staging_root() / 'runs' / batch_id

    return run_dir if run_dir.is_dir() else None





def scan_locations() -> list[dict]:

    """Diagnostics for Browse — which folders exist and how many files."""

    locs: list[dict] = []



    def add(label: str, folder: Path) -> None:

        count = 0

        exists = folder.is_dir()

        if exists:

            count = sum(

                1 for p in folder.iterdir()

                if p.is_file() and p.suffix.lower() in {'.csv', '.xlsx', '.xls', '.xlsm'}

            )

        locs.append({

            'label': label,

            'path': str(folder.resolve()),

            'exists': exists,

            'file_count': count,

        })



    add('Data', data_dir())

    add('Processed', processed_dir())

    add('Uploads', uploads_dir())

    add('sftp_inbox', sftp_inbox_dir())

    staging = active_staging_batch_dir()

    if staging:

        add(f'staging ({staging.name})', staging)

    else:

        add('staging (active batch)', staging_root() / 'runs' / '(none)')

    return locs





def resolve_file_key(file_key: str) -> Path:

    """Safe path for Data/name, Processed/name, sftp_inbox/name, or staging/batch/name."""

    key = (file_key or '').strip().replace('\\', '/')

    parts = [p for p in key.split('/') if p]

    if len(parts) == 2:

        folder, name = parts[0], Path(parts[1]).name

        if folder not in ('Data', 'Processed', 'Uploads', 'sftp_inbox'):

            raise ValueError('folder must be Data, Processed, Uploads, or sftp_inbox')

        if folder == 'sftp_inbox':

            base = sftp_inbox_dir().resolve()

        elif folder == 'Data':

            base = data_dir().resolve()

        elif folder == 'Uploads':

            base = uploads_dir().resolve()

        else:

            base = processed_dir().resolve()

    elif len(parts) == 3 and parts[0] == 'staging':

        batch_id = parts[1].strip()

        name = Path(parts[2]).name

        if not batch_id or not name:

            raise ValueError('invalid staging file_key')

        if not batch_id.replace('-', '').isalnum():

            raise ValueError('invalid batch id')

        base = (staging_root() / 'runs' / batch_id).resolve()

    else:

        raise ValueError(
            'file_key must be Data/name, Processed/name, Uploads/name, '
            'sftp_inbox/name, or staging/batch/name'
        )

    if not name:

        raise ValueError('missing file name')

    path = (base / name).resolve()

    try:

        path.relative_to(base)

    except ValueError as exc:

        raise ValueError('invalid path') from exc

    if not path.is_file():

        raise FileNotFoundError(name)

    return path


