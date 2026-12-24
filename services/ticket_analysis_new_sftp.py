"""Secure SFTP transport for Ticket Analysis New CSV imports."""
from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import logging
import os
import posixpath
import shutil
import sys
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from typing import Callable, TextIO

from .ticket_analysis_new_encoding import (
    SftpCsvEncodingError,
    normalize_csv_column_name,
    normalize_display_text,
)

logger = logging.getLogger(__name__)

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

_insecure_sftp_host_key_logged = False

# Above this size, preview reads only a sample + estimates row count (avoids HTTP timeout).
PREVIEW_LARGE_FILE_BYTES = 50 * 1024 * 1024
PREVIEW_LARGE_SAMPLE_ROWS = 3000

EXPECTED_CSV_FILES = (
    'NF_SYS_PROCESS.csv',
    'NF_SYS_PROCESS_RECORD.csv',
    'TBL_DATASTORE.csv',
    'TBL_FORMCONF_OPTIONS.csv',
    'TBL_UM_GROUP.csv',
    'TBL_UM_USER.csv',
    'TBL_WFNR_DATASOURCE.csv',
    'TBL_WFOPS_DATASOURCE.csv',
    'TBL_WFOSR_DATASOURCE.csv',
    'TBL_WFPMR_DATASOURCE.csv',
    'TBL_WFPSR_DATASOURCE.csv',
    'TBL_WFVMR_DATASOURCE.csv',
    'TBL_WF_TABLECOMPONENT_INFO.csv',
)

# Present on some SDM exports only; import continues when absent on SFTP.
OPTIONAL_CSV_FILES = (
    'TBL_WFNSI_DATASOURCE.csv',
    'TBL_WFVDI_DATASOURCE.csv',
)


class SftpConfigurationError(RuntimeError):
    pass


class SftpHostKeyError(RuntimeError):
    pass


class SftpDownloadBusyError(RuntimeError):
    """Another live process holds the SDM_Data download lock."""


@dataclass(frozen=True)
class DownloadedCsv:
    filename: str
    local_path: Path
    size: int
    modified_at: datetime | None
    sha256: str
    # True when SFTP finalize failed and we reused a prior local .csv/.gz/.swap.
    # Import must NOT treat these as a clean "checksum unchanged" success.
    from_fallback: bool = False


def resolve_sdm_csv_path(path: Path | str) -> Path:
    """Prefer plain CSV; fall back to ``*.csv.gz`` when the plain file was compressed."""
    p = Path(path)
    if p.exists():
        return p
    name = p.name
    if name.lower().endswith('.csv') and not name.lower().endswith('.csv.gz'):
        gz = p.with_name(name + '.gz')
        if gz.exists():
            return gz
    if name.lower().endswith('.csv.gz'):
        plain = p.with_name(name[:-3])
        if plain.exists():
            return plain
    return p


def _win_open_binary_share_delete(path: Path, *, write: bool = False):
    """Open a file on Windows with FILE_SHARE_DELETE so SFTP replace can rename it.

    Waitress / antivirus often keep SDM_Data CSVs open; without SHARE_DELETE,
    ``os.replace(.part, .csv)`` fails with WinError 5 (Access is denied).
    """
    import ctypes
    from ctypes import wintypes
    from msvcrt import open_osfhandle

    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    FILE_SHARE_DELETE = 0x00000004
    OPEN_EXISTING = 3
    CREATE_ALWAYS = 2
    FILE_ATTRIBUTE_NORMAL = 0x80
    INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

    kernel32 = ctypes.windll.kernel32
    CreateFileW = kernel32.CreateFileW
    CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    CreateFileW.restype = wintypes.HANDLE

    access = (GENERIC_READ | GENERIC_WRITE) if write else GENERIC_READ
    share = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    disposition = CREATE_ALWAYS if write else OPEN_EXISTING
    handle = CreateFileW(
        str(path),
        access,
        share,
        None,
        disposition,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle == INVALID_HANDLE_VALUE or handle is None:
        err = int(kernel32.GetLastError())
        raise OSError(err, f'CreateFileW failed for {path} (winerror={err})')
    flags = os.O_RDWR if write else os.O_RDONLY
    if hasattr(os, 'O_BINARY'):
        flags |= os.O_BINARY
    fd = open_osfhandle(int(handle), flags)
    return os.fdopen(fd, 'wb' if write else 'rb')


def open_sdm_csv_text(
    path: Path | str,
    *,
    encoding: str = 'utf-8-sig',
    newline: str = '',
) -> TextIO:
    """Open a SDM cache CSV for text reading (plain or gzip-compressed)."""
    resolved = resolve_sdm_csv_path(path)
    if not resolved.exists():
        hint = Path(path)
        gz_hint = hint.with_name(hint.name + '.gz') if hint.name.lower().endswith('.csv') else None
        raise FileNotFoundError(
            f'No such file or directory: {hint}'
            + (f' (also missing {gz_hint.name})' if gz_hint is not None else '')
        )
    if resolved.suffix.lower() == '.gz' or resolved.name.lower().endswith('.csv.gz'):
        if os.name == 'nt':
            try:
                raw_bin = _win_open_binary_share_delete(resolved, write=False)
                raw = gzip.GzipFile(fileobj=raw_bin, mode='rb')
                return io.TextIOWrapper(raw, encoding=encoding, newline=newline)
            except OSError:
                pass
        raw = gzip.open(resolved, 'rb')
        return io.TextIOWrapper(raw, encoding=encoding, newline=newline)
    if os.name == 'nt':
        try:
            raw_bin = _win_open_binary_share_delete(resolved, write=False)
            return io.TextIOWrapper(raw_bin, encoding=encoding, newline=newline)
        except OSError:
            pass
    return resolved.open('r', encoding=encoding, newline=newline)


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if handle:
                kernel32.CloseHandle(handle)
                return True
            # Access denied usually means the process exists but we cannot open it.
            return int(kernel32.GetLastError()) == 5
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _read_download_lock_meta(lock_path: Path) -> tuple[int | None, float | None]:
    pid: int | None = None
    started: float | None = None
    try:
        text = lock_path.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return None, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('pid='):
            try:
                pid = int(line.split('=', 1)[1].strip())
            except ValueError:
                pid = None
        elif line.startswith('started='):
            try:
                started = float(line.split('=', 1)[1].strip())
            except ValueError:
                started = None
    return pid, started


def ensure_ntfs_folder_compression(folder: Path) -> bool:
    """Enable NTFS compression on the SDM cache folder (Windows ops C: relief)."""
    if os.name != 'nt':
        return False
    try:
        import subprocess

        result = subprocess.run(
            ['compact.exe', '/C', '/I', '/Q', str(folder)],
            check=False,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode not in (0, 1):
            logger.warning(
                'NTFS compact returned %s for %s: %s',
                result.returncode,
                folder,
                (result.stderr or result.stdout or '')[:300],
            )
            return False
        return True
    except Exception:
        logger.warning('NTFS compact skipped for %s', folder, exc_info=True)
        return False


def compress_sdm_cache_csvs(destination: Path | None = None) -> dict[str, int | float]:
    """Gzip plain ``*.csv`` under SDM_Data and delete the uncompressed originals.

    Keeps disk use low between SFTP syncs. Next download recreates plain CSVs;
    readers transparently open ``*.csv.gz`` via :func:`open_sdm_csv_text`.
    """
    dest = Path(destination) if destination else local_sdm_cache_dir()
    dest.mkdir(parents=True, exist_ok=True)
    ensure_ntfs_folder_compression(dest)

    stats: dict[str, int | float] = {
        'compressed': 0,
        'bytes_before': 0,
        'bytes_after': 0,
        'errors': 0,
        'parts_removed': 0,
    }

    for leftover in list(dest.glob('*.csv.part*')) + list(dest.glob('*.csv.gz.part*')):
        try:
            leftover.unlink()
            stats['parts_removed'] = int(stats['parts_removed']) + 1
        except OSError:
            pass

    for csv_path in sorted(dest.glob('*.csv')):
        if not csv_path.is_file() or '.part.' in csv_path.name:
            continue
        gz_path = Path(str(csv_path) + '.gz')
        tmp_path = Path(str(gz_path) + f'.part.{os.getpid()}')
        try:
            before = csv_path.stat().st_size
            with csv_path.open('rb') as src, gzip.open(tmp_path, 'wb', compresslevel=6) as out:
                shutil.copyfileobj(src, out, length=1024 * 1024)
            os.replace(tmp_path, gz_path)
            after = gz_path.stat().st_size
            csv_path.unlink(missing_ok=True)
            stats['compressed'] = int(stats['compressed']) + 1
            stats['bytes_before'] = int(stats['bytes_before']) + before
            stats['bytes_after'] = int(stats['bytes_after']) + after
            logger.info(
                'SDM_Data compressed %s: %s → %s bytes (%.0f%%)',
                csv_path.name,
                before,
                after,
                (100.0 * after / before) if before else 0.0,
            )
        except Exception:
            stats['errors'] = int(stats['errors']) + 1
            logger.warning('SDM_Data compress failed for %s', csv_path.name, exc_info=True)
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    saved = int(stats['bytes_before']) - int(stats['bytes_after'])
    if stats['compressed']:
        logger.info(
            'SDM_Data gzip done: %s file(s), saved ~%.2f GB',
            stats['compressed'],
            saved / (1024 ** 3),
        )
    return stats


def cleanup_sdm_cache_dir(destination: Path | None = None) -> dict[str, int]:
    """Remove stuck download leftovers (``.part`` / stale lock when PID is dead)."""
    dest = Path(destination) if destination else local_sdm_cache_dir()
    removed = 0
    patterns = (
        '*.csv.part*',
        '*.csv.gz.part*',
        '*.csv.bak.*',
        '*.csv.new.*',
        '*.csv.swap.*',
        '*.csv.ready.*',
    )
    now = time.time()
    scan_dirs = [dest]
    incoming = dest / '_incoming'
    if incoming.is_dir():
        scan_dirs.append(incoming)
    for folder in scan_dirs:
        for pattern in patterns:
            for leftover in list(folder.glob(pattern)):
                try:
                    # Keep very recent swap/sidecar files — an in-flight import may still read them.
                    if '.swap.' in leftover.name or '.ready.' in leftover.name:
                        age = now - leftover.stat().st_mtime
                        if age < 2 * 60 * 60:
                            continue
                    leftover.unlink()
                    removed += 1
                except OSError:
                    pass
        # Drop orphaned staging parts older than 6h (safe after crashed sync).
        if folder == incoming:
            for leftover in list(folder.glob('*')):
                if not leftover.is_file():
                    continue
                try:
                    if now - leftover.stat().st_mtime < 6 * 60 * 60:
                        continue
                    leftover.unlink()
                    removed += 1
                except OSError:
                    pass
    lock_path = dest / '.tan_sftp_download.lock'
    if lock_path.exists():
        pid, _started = _read_download_lock_meta(lock_path)
        if pid is None or not _pid_is_alive(pid):
            try:
                lock_path.unlink(missing_ok=True)
                removed += 1
                logger.warning('Removed stuck SFTP download lock (pid=%s): %s', pid, lock_path)
            except OSError:
                pass
    return {'removed': removed}


def _expected_fingerprint(config) -> str:
    return (
        os.environ.get('TAN_SFTP_HOST_KEY', '').strip()
        or (config.sftp_host_key_fingerprint or '').strip()
    )


def _resolve_sftp_password(config) -> str:
    return (
        os.environ.get('TAN_SFTP_PASSWORD', '').strip()
        or (getattr(config, 'sftp_password', '') or '').strip()
    )


def sftp_password_configured(config) -> bool:
    return bool(_resolve_sftp_password(config))


def _key_fingerprints(key) -> tuple[str, str]:
    raw = key.asbytes()
    sha = 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode('ascii').rstrip('=')
    md5 = ':'.join(f'{b:02x}' for b in key.get_fingerprint())
    return sha, md5


def _fingerprint_matches(expected: str, key) -> bool:
    value = (expected or '').strip()
    sha, md5 = _key_fingerprints(key)
    return value.casefold() in {sha.casefold(), md5.casefold(), f'MD5:{md5}'.casefold()}


def _build_client(config):
    try:
        import paramiko
    except ImportError as exc:
        raise SftpConfigurationError(
            'Paramiko is not installed. Install the offline dependency bundle first.'
        ) from exc

    expected = _expected_fingerprint(config)
    password = _resolve_sftp_password(config)
    if not password:
        raise SftpConfigurationError(
            'SFTP password is required (save it in Management or set TAN_SFTP_PASSWORD).'
        )

    class FingerprintPolicy(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            if not _fingerprint_matches(expected, key):
                sha, _ = _key_fingerprints(key)
                raise SftpHostKeyError(
                    f'SFTP host key mismatch for {hostname}; received {sha}.'
                )
            client.get_host_keys().add(hostname, key.get_name(), key)

    client = paramiko.SSHClient()
    client.load_system_host_keys()
    if expected:
        client.set_missing_host_key_policy(FingerprintPolicy())
    else:
        global _insecure_sftp_host_key_logged
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        if not _insecure_sftp_host_key_logged:
            _insecure_sftp_host_key_logged = True
            logger.warning(
                'SFTP host-key fingerprint is not configured; accepting host key for %s:%s '
                '(set TAN_SFTP_HOST_KEY or sftp_host_key_fingerprint to silence and pin the key)',
                config.sftp_host,
                config.sftp_port,
            )
    client.connect(
        hostname=config.sftp_host,
        port=int(config.sftp_port),
        username=config.sftp_username,
        password=password,
        timeout=20,
        banner_timeout=20,
        auth_timeout=20,
        look_for_keys=False,
        allow_agent=False,
    )
    transport = client.get_transport()
    if transport is not None:
        # connect() timeout does not cover later listdir/get — without this,
        # a stalled SFTP channel leaves ImportRun at files_discovered=0 until reclaim.
        try:
            transport.set_keepalive(30)
        except Exception:
            pass
        try:
            sock = transport.sock
            if sock is not None:
                sock.settimeout(60)
        except Exception:
            pass
    if transport and expected:
        remote_key = transport.get_remote_server_key()
        if not _fingerprint_matches(expected, remote_key):
            client.close()
            raise SftpHostKeyError('Connected SFTP host key does not match the configured fingerprint.')
    return client


def observed_server_fingerprint(config) -> str:
    """Return SHA256 fingerprint of the remote host key (for optional pinning)."""
    client = _build_client(config)
    try:
        transport = client.get_transport()
        if not transport:
            return ''
        sha, _ = _key_fingerprints(transport.get_remote_server_key())
        return sha
    finally:
        client.close()


def test_sftp_connection(config) -> dict:
    client = _build_client(config)
    try:
        transport = client.get_transport()
        server_fingerprint = ''
        if transport:
            server_fingerprint, _ = _key_fingerprints(transport.get_remote_server_key())
        with client.open_sftp() as sftp:
            names = set(sftp.listdir(config.sftp_remote_path))
            found = [name for name in EXPECTED_CSV_FILES if name in names]
            missing = [name for name in EXPECTED_CSV_FILES if name not in names]
            from .ticket_analysis_new_datasource_registry import discover_wf_datasource_csvs

            optional_found = [
                name
                for name in discover_wf_datasource_csvs(names)
                if name not in EXPECTED_CSV_FILES
            ]
            return {
                'success': not missing,
                'found': found,
                'missing': missing,
                'optional_found': optional_found,
                'server_fingerprint': server_fingerprint,
                'host_key_verified': bool(_expected_fingerprint(config)),
            }
    finally:
        client.close()


def list_sftp_csv_files(config) -> list[dict]:
    """List every CSV in the configured directory, not only required import files."""
    client = _build_client(config)
    try:
        with client.open_sftp() as sftp:
            files = []
            for attr in sftp.listdir_attr(config.sftp_remote_path):
                filename = str(attr.filename or '')
                if not filename.lower().endswith('.csv'):
                    continue
                files.append({
                    'filename': filename,
                    'size': int(getattr(attr, 'st_size', 0) or 0),
                    'mtime': int(getattr(attr, 'st_mtime', 0) or 0),
                })
            return sorted(files, key=lambda item: item['filename'].casefold())
    finally:
        client.close()


def summarize_csv_stream(stream, *, filename: str = '', limit: int = 10) -> dict:
    """Return header, first/last rows, and exact data-row count from a text stream."""
    reader = csv.reader(stream)
    headers = [normalize_csv_column_name(value) for value in next(reader, [])]
    if not headers:
        raise ValueError(f'{filename or "CSV"}: header is empty.')
    first_rows: list[list[str]] = []
    last_rows: deque[list[str]] = deque(maxlen=max(1, int(limit)))
    total = 0
    max_columns = len(headers)
    for row in reader:
        values = [normalize_display_text(value) for value in row]
        total += 1
        max_columns = max(max_columns, len(values))
        if len(first_rows) < limit:
            first_rows.append(values)
        last_rows.append(values)
    if max_columns > len(headers):
        headers.extend(
            f'__extra_{index}'
            for index in range(1, max_columns - len(headers) + 1)
        )

    def normalize(rows):
        return [
            row[:max_columns] + [''] * max(0, max_columns - len(row))
            for row in rows
        ]

    return {
        'filename': filename,
        'headers': headers,
        'first_rows': normalize(first_rows),
        'last_rows': normalize(list(last_rows)),
        'total_rows': total,
        'total_rows_exact': True,
        'preview_mode': 'full',
    }


def summarize_large_remote_csv(
    binary,
    *,
    filename: str,
    limit: int,
    file_size: int,
) -> dict:
    """
    Large SFTP CSV preview: stream UTF-8, first rows only, estimate total rows from byte sample.
    Avoids loading multi-GB files into memory or scanning every row in one HTTP request.
    """
    wrapper = io.TextIOWrapper(binary, encoding='utf-8-sig', newline='')
    try:
        reader = csv.reader(wrapper)
        headers = [normalize_csv_column_name(value) for value in next(reader, [])]
        if not headers:
            raise ValueError(f'{filename}: header is empty.')
        first_rows: list[list[str]] = []
        sampled = 0
        max_columns = len(headers)
        for row in reader:
            sampled += 1
            values = [normalize_display_text(value) for value in row]
            max_columns = max(max_columns, len(values))
            if len(first_rows) < limit:
                first_rows.append(values)
            if sampled >= PREVIEW_LARGE_SAMPLE_ROWS:
                break
        try:
            bytes_read = int(binary.tell())
        except (OSError, AttributeError):
            bytes_read = 0
    finally:
        wrapper.detach()

    if max_columns > len(headers):
        headers.extend(
            f'__extra_{index}'
            for index in range(1, max_columns - len(headers) + 1)
        )

    def normalize(rows: list[list[str]]) -> list[list[str]]:
        return [
            row[:max_columns] + [''] * max(0, max_columns - len(row))
            for row in rows
        ]

    estimated_total = sampled
    note = ''
    if file_size > 0 and bytes_read > 0 and sampled > 0:
        avg_bytes = bytes_read / sampled
        if avg_bytes > 0:
            estimated_total = max(sampled, int(file_size / avg_bytes) - 1)
            note = (
                f'Estimated {estimated_total:,} data row(s) from {file_size / (1024 * 1024):.1f} MB file '
                f'(sampled {sampled:,} row(s); full scan skipped).'
            )
    else:
        note = 'Large file: showing first rows only; exact row count unavailable.'

    return {
        'filename': filename,
        'headers': headers,
        'first_rows': normalize(first_rows),
        'last_rows': [],
        'total_rows': estimated_total,
        'total_rows_exact': False,
        'total_rows_note': note,
        'preview_mode': 'large_file',
    }


def preview_sftp_csv(config, filename: str, *, limit: int = 10) -> dict:
    """Stream one remote CSV once to calculate an exact preview and row count."""
    safe_name = str(filename or '').strip()
    if (
        not safe_name
        or safe_name != posixpath.basename(safe_name)
        or not safe_name.lower().endswith('.csv')
    ):
        raise ValueError('Invalid CSV filename.')
    client = _build_client(config)
    try:
        with client.open_sftp() as sftp:
            available = {
                str(attr.filename): attr
                for attr in sftp.listdir_attr(config.sftp_remote_path)
                if str(attr.filename or '').lower().endswith('.csv')
            }
            if safe_name not in available:
                raise FileNotFoundError(f'{safe_name} does not exist in the configured SFTP path.')
            remote_path = posixpath.join(config.sftp_remote_path.rstrip('/'), safe_name)
            attr = available[safe_name]
            file_size = int(getattr(attr, 'st_size', 0) or 0)
            with sftp.open(remote_path, 'rb') as binary:
                if file_size > PREVIEW_LARGE_FILE_BYTES:
                    result = summarize_large_remote_csv(
                        binary,
                        filename=safe_name,
                        limit=limit,
                        file_size=file_size,
                    )
                else:
                    wrapper = io.TextIOWrapper(binary, encoding='utf-8-sig', newline='')
                    try:
                        result = summarize_csv_stream(
                            wrapper,
                            filename=safe_name,
                            limit=limit,
                        )
                    except UnicodeDecodeError as exc:
                        raise SftpCsvEncodingError(
                            f'{safe_name}: file must be UTF-8 (with or without BOM).',
                        ) from exc
                    finally:
                        wrapper.detach()
                result['encoding'] = 'utf-8'
            result['size'] = file_size
            result['mtime'] = int(getattr(attr, 'st_mtime', 0) or 0)
            return result
    finally:
        client.close()


def sftp_download_worker_alive(*, max_age_seconds: int = 6 * 60 * 60) -> bool:
    """True when SDM_Data download lock belongs to a live process.

    A full bundle download can exceed 90 minutes. Age alone must not mark a
    live PID as dead, or reclaim kills the download and the next cycle starts
    on top of it.
    """
    try:
        lock_path = local_sdm_cache_dir() / '.tan_sftp_download.lock'
    except Exception:
        return False
    if not lock_path.is_file():
        return False
    pid, started = _read_download_lock_meta(lock_path)
    if pid is None or not _pid_is_alive(pid):
        return False
    try:
        age = time.time() - (started or lock_path.stat().st_mtime)
    except OSError:
        return True
    return age <= max_age_seconds


def write_import_heartbeat(message: str = '') -> None:
    """Local liveness file. Survives a SQL heartbeat failure while the worker is alive."""
    try:
        path = local_sdm_cache_dir() / '.tan_sftp_import.heartbeat'
        path.write_text(
            f'pid={os.getpid()}\nstarted={time.time()}\nmsg={(message or "")[:200]}\n',
            encoding='utf-8',
        )
    except OSError:
        logger.debug('Could not write SFTP import heartbeat', exc_info=True)


def import_worker_alive(*, max_age_seconds: int = 20 * 60) -> bool:
    """True when the SFTP download or import process is still running."""
    if sftp_download_worker_alive():
        return True
    try:
        path = local_sdm_cache_dir() / '.tan_sftp_import.heartbeat'
    except Exception:
        return False
    if not path.is_file():
        return False
    pid, started = _read_download_lock_meta(path)
    if pid is None or not _pid_is_alive(pid):
        return False
    try:
        age = time.time() - (started or path.stat().st_mtime)
    except OSError:
        return True
    return age <= max_age_seconds


def _download_one_remote_csv(
    config,
    *,
    remote_path: str,
    local_path: Path,
    expected_size: int | None = None,
    retries: int = 3,
    progress: Callable[[str], None] | None = None,
    label: str = '',
) -> str:
    """Download one SFTP file with fresh connections and retries (large CSV / flaky links)."""
    last_exc: Exception | None = None
    heartbeat_every = 20.0
    for attempt in range(1, max(1, retries) + 1):
        client = _build_client(config)
        try:
            with client.open_sftp() as sftp:
                digest = hashlib.sha256()
                received = 0
                last_beat = time.monotonic()
                with sftp.open(remote_path, 'rb') as source, local_path.open('wb') as target:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        target.write(chunk)
                        digest.update(chunk)
                        received += len(chunk)
                        if progress and (time.monotonic() - last_beat) >= heartbeat_every:
                            last_beat = time.monotonic()
                            name = label or local_path.name
                            progress(
                                f'{name} ({received} bytes'
                                + (f'/{expected_size}' if expected_size else '')
                                + f', attempt {attempt}/{retries})'
                            )
                    target.flush()
                    try:
                        os.fsync(target.fileno())
                    except OSError:
                        pass
            # Let AV / Indexer release the just-written .part before finalize.
            time.sleep(0.2)
            size = local_path.stat().st_size
            if expected_size is not None and expected_size > 0:
                if size < expected_size:
                    # Truncated transfer — retry.
                    raise OSError(
                        f'Incomplete download for {local_path.name}: '
                        f'got {size} bytes, expected {expected_size}',
                    )
                if size > expected_size:
                    # Remote file often grows between listdir and get; listing
                    # st_size was stale. Accept the larger complete download
                    # (ops saw fail-loops on TBL_DATASTORE.csv for hours).
                    logger.warning(
                        'SFTP size grew during download %s: got %s > listed %s — accepting',
                        local_path.name,
                        size,
                        expected_size,
                    )
            return digest.hexdigest()
        except Exception as exc:
            last_exc = exc
            # Keep partial only for true incomplete (smaller); always clean on retry.
            try:
                local_path.unlink(missing_ok=True)
            except OSError:
                pass
            logger.warning(
                'SFTP download attempt %s/%s failed for %s: %s',
                attempt,
                retries,
                remote_path,
                exc,
            )
            if attempt < retries:
                time.sleep(min(5 * attempt, 20))
        finally:
            client.close()
    assert last_exc is not None
    raise last_exc


def local_sdm_cache_dir() -> Path:
    """Stable local cache of SFTP CSVs (same filenames, overwritten each sync).

    Honours TicketAnalysisNewConfig.local_dest_path when set; otherwise
    ``<BASE_DIR>/services/SDM_Data``.
    """
    from .ticket_analysis_new_csv_load import default_sdm_data_dir

    path = default_sdm_data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _is_windows_file_busy(exc: BaseException) -> bool:
    """WinError 32 (in use) / 5 (access denied) during replace on locked CSVs."""
    winerr = getattr(exc, 'winerror', None)
    if winerr in (5, 32):
        return True
    errno = getattr(exc, 'errno', None)
    # EACCES / EBUSY / EPERM
    if errno in (13, 16, 1):
        return True
    msg = str(exc).casefold()
    return (
        'being used by another process' in msg
        or 'access is denied' in msg
        or 'permission denied' in msg
    )


def _copy_file_bytes(src: Path, dst: Path) -> None:
    """Copy file bytes; on Windows prefer share-delete handles so locks don't stick."""
    if os.name == 'nt':
        try:
            with _win_open_binary_share_delete(src, write=False) as s, \
                    _win_open_binary_share_delete(dst, write=True) as d:
                shutil.copyfileobj(s, d, length=1024 * 1024)
                d.flush()
            return
        except OSError:
            pass
    with src.open('rb') as s, dst.open('wb') as d:
        shutil.copyfileobj(s, d, length=1024 * 1024)
        d.flush()


def _replace_downloaded_csv(part_path: Path, final_path: Path, *, retries: int = 6) -> Path:
    """Promote .part → final CSV with Windows lock-aware retries.

    Never consumes the only copy of ``part_path`` until ``final_path`` is
    confirmed. Ops antivirus / Explorer / Waitress often hold the canonical CSV;
    when replace cannot win quickly, returns a usable sidecar so import continues
    with the fresh download (instead of burning minutes on 24 long retries).
    """
    if not part_path.is_file():
        raise FileNotFoundError(f'Part missing before finalize: {part_path}')

    last_exc: Exception | None = None
    token = f'{os.getpid()}.{int(time.time())}'
    # Sidecar lives next to the canonical CSV so import/readers find it easily.
    sidecar = final_path.with_name(f'{final_path.name}.swap.{token}')

    def _cleanup(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    # Brief cool-down: AV realtime scanners often lock a just-written .part.
    time.sleep(0.35)

    max_attempts = max(1, retries)
    for attempt in range(1, max_attempts + 1):
        if not part_path.is_file():
            if final_path.is_file() and final_path.stat().st_size > 0:
                return final_path
            break
        try:
            os.replace(part_path, final_path)
            _cleanup(sidecar)
            return final_path
        except OSError as exc:
            last_exc = exc
            if not _is_windows_file_busy(exc) and getattr(exc, 'winerror', None) != 2:
                if attempt >= 2:
                    break

            logger.warning(
                'CSV replace busy (%s/%s) %s -> %s: %s',
                attempt,
                max_attempts,
                part_path.name,
                final_path.name,
                exc,
            )
            time.sleep(min(0.8 * attempt, 4.0))

            # Keep part intact: copy to sidecar, then try to swap sidecar into place.
            try:
                _copy_file_bytes(part_path, sidecar)
            except OSError as copy_exc:
                last_exc = copy_exc
                continue

            bak = final_path.with_name(f'{final_path.name}.bak.{token}.{attempt}')
            try:
                if final_path.exists():
                    try:
                        final_path.replace(bak)
                    except OSError:
                        try:
                            final_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                os.replace(sidecar, final_path)
                _cleanup(part_path)
                _cleanup(bak)
                return final_path
            except OSError as exc2:
                last_exc = exc2
                try:
                    if bak.exists() and not final_path.exists():
                        bak.replace(final_path)
                except OSError:
                    pass

            # Overwrite destination bytes in place (rename locked, write allowed).
            try:
                _copy_file_bytes(part_path, final_path)
                _cleanup(part_path)
                _cleanup(sidecar)
                _cleanup(bak)
                return final_path
            except OSError as exc3:
                last_exc = exc3

            # After a couple busy rounds, stop hammering and use the sidecar.
            if attempt >= min(3, max_attempts):
                break

    # Last resort: import from sidecar (fresh bytes) without waiting on AV/Waitress.
    if part_path.is_file():
        try:
            if not sidecar.is_file() or sidecar.stat().st_size != part_path.stat().st_size:
                _copy_file_bytes(part_path, sidecar)
            # Drop the part when possible; sidecar is the durable fresh copy.
            _cleanup(part_path)
            logger.warning(
                'CSV finalize deferred for %s — using %s for this import (last error: %s)',
                final_path.name,
                sidecar.name,
                last_exc,
            )
            return sidecar
        except OSError as exc4:
            last_exc = exc4

    if final_path.is_file() and final_path.stat().st_size > 0:
        logger.warning(
            'CSV finalize failed for %s; keeping previous file (%s bytes). Last error: %s',
            final_path.name,
            final_path.stat().st_size,
            last_exc,
        )
        return final_path

    raise OSError(
        f'Cannot finalize {final_path.name} from {part_path.name} '
        f'(file locked or access denied). Exclude SDM_Data from antivirus, '
        f'close Explorer on that folder, stop Waitress during sync, clear '
        f'*.part* / *.bak.* / *.swap.* leftovers, then retry. Last error: {last_exc}'
    ) from last_exc


def _acquire_sdm_download_lock(
    dest: Path,
    *,
    heartbeat: Callable[[str], None] | None = None,
) -> Path:
    """Exclusive lock file so scheduled+manual syncs do not race on .part files.

    Reclaims the lock when the owning PID is dead or the lock is older than
    ``stale_seconds``. Waits only a few minutes (not 15+) and heartbeats while
    waiting so reclaim does not mark a live waiter as ``files_discovered=0`` failed.
    """
    lock_path = dest / '.tan_sftp_download.lock'
    stale_seconds = 90 * 60  # 90 minutes — was 6h and left ops stuck for hours
    # ~3 minutes max wait. Longer waits used to produce the UI pattern:
    # "Import stuck before discovering any SFTP files for 15+ minutes".
    max_attempts = 24
    for attempt in range(1, max_attempts + 1):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(f'pid={os.getpid()}\nstarted={time.time()}\n')
            return lock_path
        except FileExistsError:
            pid, started = _read_download_lock_meta(lock_path)
            try:
                age = time.time() - (started or lock_path.stat().st_mtime)
            except OSError:
                age = 0
            dead = pid is not None and not _pid_is_alive(pid)
            stale = age > stale_seconds
            if dead or stale:
                logger.warning(
                    'Removing stuck SFTP download lock (pid=%s alive=%s age=%ss): %s',
                    pid,
                    (not dead) if pid is not None else 'unknown',
                    int(age),
                    lock_path,
                )
                try:
                    lock_path.unlink(missing_ok=True)
                    continue
                except OSError:
                    pass
            if heartbeat and (attempt == 1 or attempt % 3 == 0):
                try:
                    heartbeat(
                        f'waiting for SFTP download lock '
                        f'(attempt {attempt}/{max_attempts}, peer_pid={pid}, age_s={int(age)})'
                    )
                except Exception:
                    logger.debug('download-lock heartbeat failed', exc_info=True)
            if attempt >= max_attempts:
                raise SftpDownloadBusyError(
                    f'SFTP download already in progress (lock: {lock_path}, pid={pid}). '
                    'Wait for the other sync to finish, or delete the lock if stuck.'
                )
            time.sleep(8 if attempt > 6 else 2)
    raise SftpDownloadBusyError(f'Could not acquire SFTP download lock: {lock_path}')


def download_csv_bundle(
    config,
    destination: Path | None = None,
    *,
    progress: Callable[[str], None] | None = None,
    on_listed: Callable[[int], None] | None = None,
) -> list[DownloadedCsv]:
    """Download CSVs into SDM_Data, replacing same filenames (never dated copies).

    First sync creates the files. Later syncs overwrite NF_SYS_PROCESS.csv etc.
    in place via a unique .part + lock-aware replace so a failed download leaves
    the previous file and concurrent syncs do not collide.
    """
    from .ticket_analysis_new_datasource_registry import sftp_files_to_download

    dest = Path(destination) if destination else local_sdm_cache_dir()
    dest.mkdir(parents=True, exist_ok=True)
    # Stage downloads away from the canonical CSV folder so Waitress / Explorer
    # rarely open the in-flight .part files that then block os.replace.
    incoming = dest / '_incoming'
    incoming.mkdir(parents=True, exist_ok=True)
    ensure_ntfs_folder_compression(dest)
    cleanup_sdm_cache_dir(dest)

    def _lock_heartbeat(msg: str) -> None:
        if progress:
            progress(msg)

    lock_path = _acquire_sdm_download_lock(dest, heartbeat=_lock_heartbeat)
    try:
        # Clean leftovers from crashed downloads (ignore busy leftovers).
        for folder in (dest, incoming):
            for leftover in list(folder.glob('*.csv.part*')) + list(folder.glob('*.csv.gz.part*')):
                try:
                    leftover.unlink()
                except OSError:
                    pass

        if progress:
            progress('connecting to SFTP / listing remote CSV files…')
        client = _build_client(config)
        try:
            with client.open_sftp() as sftp:
                attrs = {
                    attr.filename: attr
                    for attr in sftp.listdir_attr(config.sftp_remote_path)
                }
                filenames = sftp_files_to_download(attrs)
            if on_listed:
                on_listed(len(filenames))
            if progress:
                progress(f'listed {len(filenames)} remote CSV file(s); starting downloads…')
        finally:
            client.close()

        downloaded: list[DownloadedCsv] = []
        token = f'{os.getpid()}.{int(time.time())}'
        download_warnings: list[str] = []

        def _bundle_from_existing(filename: str, reason: str) -> DownloadedCsv | None:
            """Reuse plain CSV / .csv.gz / .swap when a fresh download cannot finalize."""
            candidates = [
                dest / filename,
                Path(str(dest / filename) + '.gz'),
                *sorted(dest.glob(f'{filename}.swap.*'), key=lambda p: p.stat().st_mtime, reverse=True),
            ]
            for path in candidates:
                if not path.is_file() or path.stat().st_size <= 0:
                    continue
                digest = hashlib.sha256()
                opener = gzip.open(path, 'rb') if path.name.lower().endswith('.gz') else path.open('rb')
                with opener as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(chunk)
                stat = path.stat()
                logger.warning(
                    'SFTP download fallback for %s -> %s (%s)',
                    filename,
                    path.name,
                    reason,
                )
                download_warnings.append(f'{filename}: reused {path.name} ({reason})')
                return DownloadedCsv(
                    filename=filename,
                    local_path=path,
                    size=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc),
                    sha256=digest.hexdigest(),
                    from_fallback=True,
                )
            return None

        for filename in filenames:
            if progress:
                progress(filename)
            remote_path = posixpath.join(config.sftp_remote_path.rstrip('/'), filename)
            final_path = dest / filename
            old_gz = Path(str(final_path) + '.gz')
            # Unique part under _incoming avoids Waitress/AV holding the final name.
            part_path = incoming / f'{filename}.part.{token}'
            attr = attrs[filename]
            expected_size = int(getattr(attr, 'st_size', 0) or 0)
            try:
                digest_hex = _download_one_remote_csv(
                    config,
                    remote_path=remote_path,
                    local_path=part_path,
                    expected_size=expected_size or None,
                    progress=progress,
                    label=filename,
                )
                local_path = _replace_downloaded_csv(part_path, final_path)
                # Only drop the prior gzip after a readable plain CSV is in place so a
                # failed download cannot leave the cache with neither .csv nor .csv.gz.
                if local_path.is_file():
                    try:
                        # Keep .gz only when we could not promote the canonical name.
                        if local_path.resolve() == final_path.resolve():
                            old_gz.unlink(missing_ok=True)
                    except OSError:
                        pass
                size = local_path.stat().st_size
                modified_at = (
                    datetime.fromtimestamp(attr.st_mtime, tz=dt_timezone.utc)
                    if getattr(attr, 'st_mtime', None)
                    else None
                )
                downloaded.append(DownloadedCsv(
                    filename=filename,
                    local_path=local_path,
                    size=expected_size or size,
                    modified_at=modified_at,
                    sha256=digest_hex,
                ))
            except Exception as exc:
                try:
                    part_path.unlink(missing_ok=True)
                except OSError:
                    pass
                # A stale local CSV must not replace a failed SFTP download.
                # Reusing yesterday's NF_SYS_PROCESS_RECORD.csv left ops short
                # (40 rows) while the remote file already had the newer records.
                if filename in {'NF_SYS_PROCESS.csv', 'NF_SYS_PROCESS_RECORD.csv'}:
                    raise
                reused = _bundle_from_existing(filename, str(exc)[:200])
                if reused is not None:
                    downloaded.append(reused)
                    continue
                raise
        if download_warnings:
            logger.warning(
                'SFTP bundle completed with %s fallback file(s): %s',
                len(download_warnings),
                '; '.join(download_warnings[:8]),
            )
        return downloaded
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            logger.warning('Could not remove SFTP download lock: %s', lock_path)


def local_csv_bundle(source_dir: Path) -> list[DownloadedCsv]:
    """Build a bundle from local fixtures; used by dry-runs and automated tests."""
    from .ticket_analysis_new_datasource_registry import sftp_files_to_download

    local_names: set[str] = set()
    for p in source_dir.iterdir():
        if not p.is_file():
            continue
        name = p.name
        if name.lower().endswith('.csv.gz'):
            local_names.add(name[:-3])
        elif name.lower().endswith('.csv'):
            local_names.add(name)
    filenames = sftp_files_to_download(local_names)
    missing = [
        name for name in filenames
        if not (source_dir / name).is_file() and not (source_dir / f'{name}.gz').is_file()
    ]
    if missing:
        raise FileNotFoundError('Required local CSV files are missing: ' + ', '.join(missing))
    out: list[DownloadedCsv] = []
    for filename in filenames:
        path = resolve_sdm_csv_path(source_dir / filename)
        digest = hashlib.sha256()
        stream_ctx = gzip.open(path, 'rb') if path.suffix.lower() == '.gz' else path.open('rb')
        with stream_ctx as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        stat = path.stat()
        out.append(DownloadedCsv(
            filename=filename,
            local_path=path,
            size=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc),
            sha256=digest.hexdigest(),
        ))
    return out
