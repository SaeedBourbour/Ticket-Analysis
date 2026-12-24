"""
SQL Server transaction log diagnostics and shrink (WF database).

Shrink alone often does nothing until LOG BACKUP (FULL recovery) or CHECKPOINT (SIMPLE).
Backup path must exist on the **SQL Server machine**, not the app server.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.utils import timezone as dj_timezone

logger = logging.getLogger(__name__)

# 0 = no ODBC command timeout (needed for large BACKUP LOG over slow links).
_MAINTENANCE_QUERY_TIMEOUT = int(os.environ.get('WF_LOG_MAINTENANCE_QUERY_TIMEOUT', '0'))
WF_LOG_MAINTENANCE_JOB_CACHE_KEY = 'tan:wf_log_maintenance_job'


def _coerce_json(value: Any) -> Any:
    """Make diagnostics safe for JsonResponse (Decimal, bytes, etc.)."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace')
    if isinstance(value, dict):
        return {str(k): _coerce_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_coerce_json(v) for v in value]
    return str(value)


def _sql_disk_literal(path: str) -> str:
    """Escape path for T-SQL N'…' literal."""
    return (path or '').replace("'", "''")


def _set_pyodbc_timeout(cursor, seconds: int) -> None:
    raw = getattr(cursor, 'cursor', None)
    if raw is not None and hasattr(raw, 'timeout'):
        raw.timeout = seconds


def _execute_maintenance_sql(statements: list[str]) -> None:
    """
    Run BACKUP / DBCC outside Django transactions (required on SQL Server).
    Uses pyodbc autocommit and optional infinite command timeout.
    """
    connection.ensure_connection()
    raw_conn = connection.connection
    if raw_conn is None:
        raise RuntimeError('SQL connection is not available.')
    prev_autocommit = bool(getattr(raw_conn, 'autocommit', False))
    raw_conn.autocommit = True
    try:
        cur = raw_conn.cursor()
        _set_pyodbc_timeout(cur, _MAINTENANCE_QUERY_TIMEOUT)
        for sql in statements:
            logger.warning('WF log maintenance executing: %s', sql[:500])
            cur.execute(sql)
        cur.close()
    finally:
        raw_conn.autocommit = prev_autocommit


@dataclass
class LogFileInfo:
    logical_name: str
    size_mb: float
    used_mb: float | None


def _require_mssql() -> None:
    if connection.vendor != 'microsoft':
        raise RuntimeError('Log maintenance requires SQL Server (default DB).')


def _db_name() -> str:
    return str(settings.DATABASES['default']['NAME'])


def _safe_logical_name(name: str) -> str:
    cleaned = (name or '').strip().strip('[]')
    if not re.fullmatch(r'[A-Za-z0-9_]+', cleaned):
        raise ValueError(f'Unsafe log file name: {name!r}')
    return cleaned


def _safe_backup_path(path: str) -> str:
    p = (path or '').strip()
    if not p:
        raise ValueError('Backup path is required for FULL recovery.')
    if any(c in p for c in ('\n', '\r', ';', "'")):
        raise ValueError('Invalid backup path characters.')
    return p


def _log_file_directory() -> str | None:
    _require_mssql()
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT TOP 1 physical_name
            FROM sys.database_files
            WHERE type_desc = 'LOG'
            """
        )
        row = cur.fetchone()
    if not row or not row[0]:
        return None
    return os.path.dirname(str(row[0]))


def _sql_path_exists(path: str) -> bool | None:
    """Return True/False via xp_fileexist, or None if not permitted."""
    _require_mssql()
    parent = os.path.dirname(path)
    if not parent:
        return None
    try:
        with connection.cursor() as cur:
            cur.execute(
                """
                DECLARE @exists INT;
                EXEC master.dbo.xp_fileexist %s, @exists OUTPUT;
                SELECT @exists;
                """,
                [parent],
            )
            row = cur.fetchone()
            if row is None:
                return None
            return int(row[0]) == 1
    except Exception as exc:
        logger.info('xp_fileexist unavailable: %s', exc)
        return None


def resolve_log_backup_path(
    requested: str | None,
    *,
    force_requested: bool = True,
) -> tuple[str, str]:
    """
    Pick a BACKUP path that exists on the SQL Server host.
    Returns (path, note).

    When the caller passes an explicit path (UI / --backup-path / -BackupPath),
    honor it. Do NOT silently fall back to the LDF drive (often full — OS error 112).
    """
    requested = (requested or '').strip()
    settings_path = (getattr(settings, 'WF_LOG_BACKUP_DISK_PATH', '') or '').strip()
    log_dir = _log_file_directory()

    # Explicit ops path wins — xp_fileexist is often blocked (returns None).
    if requested and force_requested:
        safe = _safe_backup_path(requested)
        exists = _sql_path_exists(safe)
        note = 'from request (forced; must exist on SQL Server host)'
        if exists is False:
            parent = os.path.dirname(safe)
            raise ValueError(
                f'Backup folder does not exist on the SQL Server host: {parent}. '
                'Create it on 10.19.159.82 (e.g. F:\\BackupWF) then retry. '
                'Do not use D:\\MSSQL\\Data when that volume is full.'
            )
        if exists is None:
            note = (
                'from request (xp_fileexist unavailable — using path as-is; '
                'folder must exist on SQL host with enough free space for .trn)'
            )
        return safe, note

    candidates: list[tuple[str, str]] = []
    if requested:
        candidates.append((requested, 'from request'))
    if settings_path and settings_path != requested:
        candidates.append((settings_path, 'from settings'))

    if log_dir:
        candidates.append(
            (os.path.join(log_dir, 'WF_log_maintenance.trn'), 'beside WF log file (SQL host)'),
        )

    seen: set[str] = set()
    for path, source in candidates:
        if path in seen:
            continue
        seen.add(path)
        safe = _safe_backup_path(path)
        exists = _sql_path_exists(safe)
        if exists is True:
            return safe, source
        if exists is False:
            continue
        # exists is None (permission): only auto-accept beside LDF as last auto choice
        if log_dir and os.path.normcase(os.path.dirname(safe)) == os.path.normcase(log_dir):
            return safe, f'{source} (log directory; create file on first BACKUP)'

    if log_dir:
        fallback = os.path.join(log_dir, 'WF_log_maintenance.trn')
        return _safe_backup_path(fallback), 'fallback beside WF log file on SQL host'

    raise ValueError(
        'No usable BACKUP path. Create F:\\BackupWF on the SQL Server (10.19.159.82) '
        'with enough free space, then pass -BackupPath "F:\\BackupWF\\WF_log_emergency.trn".'
    )


def detect_data_file() -> LogFileInfo:
    _require_mssql()
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT name,
                   CAST(size * 8.0 / 1024 AS DECIMAL(18,2)) AS size_mb,
                   CAST(FILEPROPERTY(name, 'SpaceUsed') * 8.0 / 1024 AS DECIMAL(18,2)) AS used_mb
            FROM sys.database_files
            WHERE type_desc = 'ROWS'
            """
        )
        row = cur.fetchone()
        if not row:
            raise RuntimeError('No data file found in sys.database_files.')
        return LogFileInfo(str(row[0]), float(row[1]), float(row[2]) if row[2] is not None else None)


def detect_log_file() -> LogFileInfo:
    _require_mssql()
    db = _db_name()
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT name,
                   CAST(size * 8.0 / 1024 AS DECIMAL(18,2)) AS size_mb,
                   CAST(FILEPROPERTY(name, 'SpaceUsed') * 8.0 / 1024 AS DECIMAL(18,2)) AS used_mb
            FROM sys.database_files
            WHERE type_desc = 'LOG'
            """
        )
        row = cur.fetchone()
        if not row:
            raise RuntimeError('No log file found in sys.database_files.')
        return LogFileInfo(str(row[0]), float(row[1]), float(row[2]) if row[2] is not None else None)


def collect_diagnostics() -> dict[str, Any]:
    _require_mssql()
    db = _db_name()
    log_file = detect_log_file()
    data_file = detect_data_file()
    out: dict[str, Any] = {
        'database': db,
        'log_logical_name': log_file.logical_name,
        'log_size_mb': log_file.size_mb,
        'log_used_mb': log_file.used_mb,
        'data_logical_name': data_file.logical_name,
        'data_size_mb': data_file.size_mb,
        'data_used_mb': data_file.used_mb,
        'host': settings.DATABASES['default'].get('HOST'),
    }
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT recovery_model_desc, log_reuse_wait_desc, state_desc
            FROM sys.databases WHERE name = %s
            """,
            [db],
        )
        row = cur.fetchone()
        if row:
            out['recovery_model'] = row[0]
            out['log_reuse_wait'] = row[1]
            out['database_state'] = row[2]

        cur.execute(
            """
            SELECT DB_NAME(database_id) AS db_name, session_id, status,
                   login_name, host_name, program_name
            FROM sys.dm_exec_sessions
            WHERE database_id = DB_ID(%s) AND open_transaction_count > 0
            """,
            [db],
        )
        out['open_transactions'] = [
            {
                'session_id': r[1],
                'status': r[2],
                'login_name': r[3],
                'host_name': r[4],
                'program_name': r[5],
            }
            for r in cur.fetchall()
        ]

        try:
            cur.execute('DBCC SQLPERF(LOGSPACE)')
            cols = [d[0] for d in cur.description]
            out['logspace'] = [
                dict(zip(cols, r)) for r in cur.fetchall() if r[0] == db
            ]
        except Exception as exc:
            out['logspace_error'] = str(exc)

    out['shrink_blocked_reason'] = _explain_block(out)
    try:
        path, path_note = resolve_log_backup_path(None)
        out['suggested_backup_path'] = path
        out['suggested_backup_path_note'] = path_note
    except Exception as exc:
        out['suggested_backup_path_error'] = str(exc)
    job = cache.get(WF_LOG_MAINTENANCE_JOB_CACHE_KEY)
    if job:
        out['maintenance_job'] = _coerce_json(job)
    return _coerce_json(out)


def get_log_maintenance_job() -> dict[str, Any]:
    return _coerce_json(cache.get(WF_LOG_MAINTENANCE_JOB_CACHE_KEY) or {'status': 'idle'})


def _is_backup_path_unavailable_error(exc: BaseException) -> bool:
    msg = str(exc).casefold()
    return any(
        token in msg
        for token in (
            'operating system error 3',
            'cannot find the path specified',
            'operating system error 112',
            'not enough space',
            'there is not enough space',
            'backup device',
        )
    )


def start_log_maintenance_background(
    *,
    target_mb: int,
    backup_disk_path: str | None,
    emergency_simple: bool = False,
    auto_emergency_fallback: bool = True,
) -> dict[str, Any]:
    """Run BACKUP+shrink in a daemon thread (avoids Waitress HTTP timeout)."""
    existing = cache.get(WF_LOG_MAINTENANCE_JOB_CACHE_KEY) or {}
    if existing.get('status') == 'running':
        return _coerce_json({**existing, 'already_running': True})

    started = dj_timezone.now().isoformat()
    cache.set(
        WF_LOG_MAINTENANCE_JOB_CACHE_KEY,
        {
            'status': 'running',
            'started_at': started,
            'target_mb': target_mb,
            'emergency_simple': bool(emergency_simple),
        },
        timeout=86400 * 7,
    )

    def _worker() -> None:
        connection.close()
        used_emergency = bool(emergency_simple)
        try:
            try:
                result = run_log_maintenance(
                    target_mb=target_mb,
                    backup_disk_path=backup_disk_path,
                    dry_run=False,
                    emergency_simple=used_emergency,
                )
            except Exception as first_exc:
                # Missing F:\Backup\WF (error 3) or disk full (112): fall back to SIMPLE shrink.
                if (
                    not used_emergency
                    and auto_emergency_fallback
                    and _is_backup_path_unavailable_error(first_exc)
                ):
                    logger.warning(
                        'BACKUP LOG path failed (%s); auto-falling back to EMERGENCY SIMPLE shrink',
                        first_exc,
                    )
                    used_emergency = True
                    cache.set(
                        WF_LOG_MAINTENANCE_JOB_CACHE_KEY,
                        {
                            'status': 'running',
                            'started_at': started,
                            'target_mb': target_mb,
                            'emergency_simple': True,
                            'message': (
                                'BACKUP path unavailable — switching to EMERGENCY SIMPLE shrink. '
                                'Take FULL DB backup after this finishes.'
                            ),
                        },
                        timeout=86400 * 7,
                    )
                    result = run_log_maintenance(
                        target_mb=target_mb,
                        backup_disk_path=None,
                        dry_run=False,
                        emergency_simple=True,
                    )
                    result['auto_emergency_fallback'] = True
                    result['backup_path_error'] = str(first_exc)[:2000]
                else:
                    raise
            cache.set(
                WF_LOG_MAINTENANCE_JOB_CACHE_KEY,
                {
                    'status': 'success',
                    'started_at': started,
                    'finished_at': dj_timezone.now().isoformat(),
                    'emergency_simple': used_emergency,
                    'result': result,
                },
                timeout=86400 * 7,
            )
        except Exception as exc:
            logger.exception('Background WF log maintenance failed')
            cache.set(
                WF_LOG_MAINTENANCE_JOB_CACHE_KEY,
                {
                    'status': 'failed',
                    'started_at': started,
                    'finished_at': dj_timezone.now().isoformat(),
                    'emergency_simple': used_emergency,
                    'message': str(exc)[:4000],
                },
                timeout=86400 * 7,
            )
        finally:
            connection.close()

    threading.Thread(target=_worker, name='wf-log-maintenance', daemon=True).start()
    job = get_log_maintenance_job()
    job['already_running'] = False
    return job


def _explain_block(diag: dict[str, Any]) -> str:
    wait = (diag.get('log_reuse_wait') or '').upper()
    if wait in ('LOG_BACKUP', 'BACKUP'):
        return (
            'Log backup required (FULL recovery). Run BACKUP LOG before SHRINKFILE.'
        )
    if wait == 'ACTIVE_TRANSACTION':
        return 'Open transactions hold the log; close them before shrink.'
    if wait and wait not in ('NOTHING', ''):
        return f'log_reuse_wait_desc={diag.get("log_reuse_wait")}'
    if diag.get('open_transactions'):
        return 'Sessions with open transactions detected.'
    return ''


def kill_open_wf_transactions(*, dry_run: bool = False) -> dict[str, Any]:
    """
    KILL other sessions that hold open transactions on WF.

    Stuck TAN/SFTP Python jobs often leave ACTIVE_TRANSACTION and block
    SHRINKFILE / clear_tan_stuck_import. Never kills @@SPID (this connection).
    """
    _require_mssql()
    db = _db_name()
    killed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with connection.cursor() as cur:
        cur.execute('SELECT @@SPID')
        my_spid = int(cur.fetchone()[0])
        cur.execute(
            """
            SELECT session_id, status, login_name, host_name, program_name,
                   open_transaction_count
            FROM sys.dm_exec_sessions
            WHERE database_id = DB_ID(%s)
              AND open_transaction_count > 0
            """,
            [db],
        )
        rows = cur.fetchall()
    for r in rows:
        sid = int(r[0])
        info = {
            'session_id': sid,
            'status': r[1],
            'login_name': r[2],
            'host_name': r[3],
            'program_name': r[4],
            'open_transaction_count': r[5],
        }
        if sid == my_spid:
            skipped.append({**info, 'reason': 'self'})
            continue
        if dry_run:
            skipped.append({**info, 'reason': 'dry_run'})
            continue
        try:
            _execute_maintenance_sql([f'KILL {sid}'])
            killed.append(info)
        except Exception as exc:
            skipped.append({**info, 'reason': str(exc)[:300]})
    return {
        'database': db,
        'my_spid': my_spid,
        'killed': killed,
        'skipped': skipped,
        'killed_count': len(killed),
    }


def run_log_maintenance(
    *,
    target_mb: int = 1024,
    backup_disk_path: str | None = None,
    logical_name: str | None = None,
    dry_run: bool = True,
    emergency_simple: bool = False,
    second_pass: bool = True,
) -> dict[str, Any]:
    """
    FULL: BACKUP LOG → CHECKPOINT → SHRINK TRUNCATEONLY → SHRINK to target.
    emergency_simple: temporarily SIMPLE → CHECKPOINT/SHRINK → back to FULL
    (last resort when every drive lacks space for .trn — breaks log chain until FULL backup).
    """
    _require_mssql()
    target_mb = max(64, int(target_mb))
    diag_before = collect_diagnostics()
    log_name = _safe_logical_name(
        logical_name
        or getattr(settings, 'WF_LOG_LOGICAL_NAME', '')
        or diag_before['log_logical_name']
    )
    recovery = (diag_before.get('recovery_model') or '').upper()
    steps: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        'dry_run': dry_run,
        'before': diag_before,
        'steps': steps,
        'target_mb': target_mb,
        'log_logical_name': log_name,
        'emergency_simple': bool(emergency_simple),
    }

    backup_path = ''
    backup_note = ''
    db = _db_name()

    if emergency_simple:
        steps.append({
            'action': 'SET RECOVERY SIMPLE',
            'sql': f'ALTER DATABASE [{db}] SET RECOVERY SIMPLE WITH NO_WAIT',
            'note': 'LAST RESORT — log chain broken until you take a FULL backup.',
        })
        steps.append({'action': 'CHECKPOINT', 'sql': 'CHECKPOINT'})
        steps.append({
            'action': 'SHRINK TRUNCATEONLY',
            'sql': f"DBCC SHRINKFILE (N'{log_name}', TRUNCATEONLY)",
        })
        steps.append({
            'action': 'SHRINK TARGET',
            'sql': f"DBCC SHRINKFILE (N'{log_name}', {target_mb})",
        })
        steps.append({
            'action': 'SET RECOVERY FULL',
            'sql': f'ALTER DATABASE [{db}] SET RECOVERY FULL WITH NO_WAIT',
        })
        steps.append({'action': 'CHECKPOINT AFTER FULL', 'sql': 'CHECKPOINT'})
    else:
        if recovery == 'FULL':
            backup_path, backup_note = resolve_log_backup_path(
                backup_disk_path,
                force_requested=bool((backup_disk_path or '').strip()),
            )
            disk_lit = _sql_disk_literal(backup_path)
            steps.append({
                'action': 'BACKUP LOG',
                'sql': (
                    f"BACKUP LOG [{db}] TO DISK = N'{disk_lit}' "
                    f"WITH COMPRESSION, INIT, CHECKSUM, STATS = 5"
                ),
                'note': (
                    f'Path on SQL Server host ({backup_note}). '
                    'Needs free space for compressed .trn — NOT the full LDF size, '
                    'but still large when log_used_mb is ~TB.'
                ),
                'backup_path': backup_path,
            })
            result['backup_path'] = backup_path
            result['backup_path_note'] = backup_note
        steps.append({'action': 'CHECKPOINT', 'sql': 'CHECKPOINT'})
        steps.append({
            'action': 'SHRINK TRUNCATEONLY',
            'sql': f"DBCC SHRINKFILE (N'{log_name}', TRUNCATEONLY)",
        })
        steps.append({
            'action': 'SHRINK TARGET',
            'sql': f"DBCC SHRINKFILE (N'{log_name}', {target_mb})",
        })
        if second_pass and recovery == 'FULL' and backup_path:
            disk_lit = _sql_disk_literal(backup_path)
            steps.append({
                'action': 'BACKUP LOG (pass 2)',
                'sql': (
                    f"BACKUP LOG [{db}] TO DISK = N'{disk_lit}' "
                    f"WITH COMPRESSION, INIT, CHECKSUM, STATS = 5"
                ),
                'note': 'Second pass to clear VLFs stuck at end of file.',
            })
            steps.append({'action': 'CHECKPOINT (pass 2)', 'sql': 'CHECKPOINT'})
            steps.append({
                'action': 'SHRINK TARGET (pass 2)',
                'sql': f"DBCC SHRINKFILE (N'{log_name}', {max(64, target_mb // 2)})",
            })

    log_size_mb = float(diag_before.get('log_size_mb') or 0)
    log_used_mb = float(diag_before.get('log_used_mb') or 0)
    if log_size_mb >= 10240:
        result['large_log_warning'] = (
            f'Log file is ~{log_size_mb:,.0f} MB (used ~{log_used_mb:,.0f} MB). '
            'BACKUP LOG needs free space on the SQL host backup drive (prefer F:\\BackupWF, '
            'never D:\\MSSQL\\Data when that volume is full). '
            'If every drive lacks room for .trn, use --emergency-simple (then FULL backup ASAP).'
        )

    if dry_run:
        result['after'] = None
        blocked = (diag_before.get('shrink_blocked_reason') or '').strip()
        if emergency_simple:
            result['message'] = (
                'Plan only: EMERGENCY SIMPLE recovery shrink (breaks log chain). '
                'Take FULL database backup immediately after execute.'
            )
        elif blocked:
            result['message'] = (
                f'Plan only (no SQL executed). Before shrink: {blocked} '
                'Use Run BACKUP + shrink (superuser) or manage.py wf_log_maintenance --execute '
                'with -BackupPath on a drive that has free space (F:\\BackupWF\\…).'
            )
        else:
            result['message'] = 'Plan only (no SQL executed). Ready to run BACKUP + shrink.'
        return _coerce_json(result)

    if recovery == 'FULL' and not emergency_simple and backup_path:
        parent = os.path.dirname(backup_path)
        if parent:
            exists = _sql_path_exists(parent)
            if exists is False:
                raise ValueError(
                    f'Backup folder does not exist on the SQL Server host: {parent}. '
                    'Create it on 10.19.159.82 (e.g. F:\\BackupWF) then retry.'
                )
            if exists is None:
                result['path_check'] = (
                    'Could not verify backup folder via xp_fileexist; proceeding with BACKUP LOG '
                    f'to {backup_path}.'
                )

    executed: list[str] = []
    try:
        for step in steps:
            _execute_maintenance_sql([step['sql']])
            executed.append(step['action'])
    except Exception as exc:
        err = str(exc)
        result['error'] = err
        result['executed'] = executed
        result['after'] = collect_diagnostics()
        hint = ''
        if '112' in err or 'not enough space' in err.lower():
            hint = (
                ' Disk full for .trn. Pick another drive on SQL host 10.19.159.82 with free space '
                '(create F:\\BackupWF), or run with --emergency-simple / Emergency SIMPLE '
                '(then FULL backup ASAP).'
            )
        elif 'operating system error 3' in err.lower() or 'cannot find the path' in err.lower():
            hint = (
                ' Backup folder missing on SQL host. Create F:\\BackupWF on 10.19.159.82, '
                'or re-run with --emergency-simple / Emergency SIMPLE checkbox '
                '(then FULL backup ASAP).'
            )
        raise RuntimeError(err + hint) from exc

    result['executed'] = executed
    result['after'] = collect_diagnostics()
    result['message'] = (
        f"Log size before {diag_before.get('log_size_mb')} MB -> "
        f"after {result['after'].get('log_size_mb')} MB"
    )
    if emergency_simple:
        result['message'] += (
            ' | EMERGENCY SIMPLE used - take BACKUP DATABASE FULL on a free drive immediately.'
        )
    return _coerce_json(result)


def run_data_file_maintenance(
    *,
    target_mb: int | None = None,
    backup_disk_path: str | None = None,
    logical_name: str | None = None,
    dry_run: bool = True,
    with_backup: bool = True,
) -> dict[str, Any]:
    """
    Shrink SQL Server DATA (MDF) file. Free space on disk only if unused pages exist
    inside the file (often needs data cleanup + DBCC SHRINKDATABASE / SHRINKFILE).
    """
    _require_mssql()
    diag_before = collect_diagnostics()
    data_name = _safe_logical_name(
        logical_name
        or getattr(settings, 'WF_DATA_LOGICAL_NAME', '')
        or diag_before.get('data_logical_name')
        or 'WF'
    )
    steps: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        'dry_run': dry_run,
        'before': diag_before,
        'steps': steps,
        'data_logical_name': data_name,
    }
    backup_path = backup_disk_path or getattr(settings, 'WF_DATA_BACKUP_DISK_PATH', '')
    if with_backup:
        backup_path = _safe_backup_path(backup_path)
        steps.append({
            'action': 'BACKUP DATABASE',
            'sql': (
                f"BACKUP DATABASE [{_db_name()}] TO DISK = N'{backup_path}' "
                f"WITH COMPRESSION, INIT, STATS = 5"
            ),
            'note': 'On SQL Server host. Does not shrink by itself; enables safer maintenance.',
        })
    steps.append({'action': 'CHECKPOINT', 'sql': 'CHECKPOINT'})
    if target_mb:
        target_mb = max(64, int(target_mb))
        result['target_mb'] = target_mb
        steps.append({
            'action': 'SHRINK DATA TARGET',
            'sql': f"DBCC SHRINKFILE (N'{data_name}', {target_mb})",
        })
    else:
        steps.append({
            'action': 'SHRINK DATABASE',
            'sql': f"DBCC SHRINKDATABASE ([{_db_name()}], 10)",
            'note': '10 = leave 10%% free space in file; adjust with DBA.',
        })

    if dry_run:
        result['after'] = None
        result['message'] = 'Dry-run only (data file).'
        return result

    executed: list[str] = []
    try:
        with connection.cursor() as cur:
            if with_backup:
                cur.execute(steps[0]['sql'])
                executed.append('BACKUP DATABASE')
            cur.execute('CHECKPOINT')
            executed.append('CHECKPOINT')
            cur.execute(steps[-1]['sql'])
            executed.append(steps[-1]['action'])
    except Exception as exc:
        result['error'] = str(exc)
        result['executed'] = executed
        result['after'] = collect_diagnostics()
        raise

    result['executed'] = executed
    result['after'] = collect_diagnostics()
    result['message'] = (
        f"Data size before {diag_before.get('data_size_mb')} MB -> "
        f"after {result['after'].get('data_size_mb')} MB"
    )
    return result
