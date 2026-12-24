"""Two-year CreateDate BI partitions for Power BI.

Each pair (e.g. 2025-2026) gets its own narrow materialized table + view so
dashboards load one period at a time. Sync refreshes every period table;
tickets move to the period matching their CreateDate.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Iterable

from django.db import connection

logger = logging.getLogger(__name__)

BI_STEPS_BASE = 'VW_TAN_BI_TICKET_STEPS'
BI_CAPACITY_BASE = 'VW_TAN_BI_CAPACITY'
# Thin aliases for Power BI — current 2-year bucket only (NOT the full UNION).
BI_STEPS_CURRENT = 'VW_TAN_BI_TICKET_STEPS_CURRENT'
BI_CAPACITY_CURRENT = 'VW_TAN_BI_CAPACITY_CURRENT'
_MIN_PERIOD_START = 2017


def bi_create_periods(*, as_of: datetime | None = None) -> list[tuple[int, int]]:
    """Odd/even pairs ending at the current year bucket: (2025,2026), (2023,2024), …"""
    year = (as_of or datetime.utcnow()).year
    start = year - (1 if year % 2 == 0 else 0)
    periods: list[tuple[int, int]] = []
    while start >= _MIN_PERIOD_START:
        periods.append((start, start + 1))
        start -= 2
    return periods


def period_suffix(year_from: int, year_to: int) -> str:
    return f'{int(year_from)}_{int(year_to)}'


def period_label(year_from: int, year_to: int) -> str:
    return f'{int(year_from)}-{int(year_to)}'


def steps_table_name(year_from: int, year_to: int) -> str:
    return f'tan_bi_ticket_steps_{period_suffix(year_from, year_to)}'


def capacity_table_name(year_from: int, year_to: int) -> str:
    return f'tan_bi_capacity_{period_suffix(year_from, year_to)}'


def steps_view_name(year_from: int, year_to: int) -> str:
    return f'{BI_STEPS_BASE}_{period_suffix(year_from, year_to)}'


def capacity_view_name(year_from: int, year_to: int) -> str:
    return f'{BI_CAPACITY_BASE}_{period_suffix(year_from, year_to)}'


def create_year_range_predicate(dt_expr: str, year_from: int, year_to: int) -> str:
    y0 = int(year_from)
    y1 = int(year_to) + 1
    return (
        f'{dt_expr} >= CONVERT(datetime2, N\'{y0}-01-01\') '
        f'AND {dt_expr} < CONVERT(datetime2, N\'{y1}-01-01\')'
    )


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def _safe_ident(name: str) -> str:
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or ''):
        raise ValueError(f'Unsafe SQL identifier: {name!r}')
    return name


def _object_exists(name: str, kind: str) -> bool:
    with connection.cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
        row = cur.fetchone()
    return bool(row and row[0])


def _drop_table(name: str) -> None:
    ident = _safe_ident(name)
    with connection.cursor() as cur:
        cur.execute(f'IF OBJECT_ID(N\'dbo.{ident}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(ident)}')


def _bi_progress(msg: str) -> None:
    """Visible progress for long ops BI runs (stdout + log)."""
    import sys
    import time as _time

    line = f'[BI {int(_time.time())}] {msg}'
    logger.info('%s', msg)
    try:
        print(line, flush=True)
        sys.stdout.flush()
    except Exception:
        pass


def _acquire_bi_materialize_lock(*, wait_seconds: int = 120) -> str | None:
    """Serialize heavy BI SELECT INTO so concurrent sync/QA do not hit lock 1222."""
    import time as _time
    import uuid as _uuid

    from django.core.cache import cache

    token = str(_uuid.uuid4())
    key = 'tan:bi_materialize_lock'
    deadline = _time.monotonic() + max(5, wait_seconds)
    while _time.monotonic() < deadline:
        if cache.add(key, token, timeout=4 * 60 * 60):
            return token
        _time.sleep(2)
    return None


def _release_bi_materialize_lock(token: str | None) -> None:
    if not token:
        return
    from django.core.cache import cache

    key = 'tan:bi_materialize_lock'
    try:
        if cache.get(key) == token:
            cache.delete(key)
    except Exception:
        pass


def _materialize_select_into(table: str, select_sql: str) -> int:
    """Replace table via staging view + SELECT INTO, then atomic rename swap.

    Builds into a side table first so Power BI / readers keep the previous
    period table until the new one is ready (critical on large ops volumes).
    """
    import time as _time

    from django.db import OperationalError, close_old_connections

    ident = _safe_ident(table)
    staging_view = _safe_ident(f'_stgv_{ident}'[:100])
    staging_table = _safe_ident(f'_stgt_{ident}'[:100])
    old_table = _safe_ident(f'_old_{ident}'[:100])
    body = (select_sql or '').strip().rstrip(';')
    t0 = _time.monotonic()
    lock_token = _acquire_bi_materialize_lock(wait_seconds=180)
    if not lock_token:
        raise OperationalError(
            f'BI materialize lock busy for {ident}; another heavy SELECT INTO is running'
        )
    try:
        last_exc: Exception | None = None
        for attempt in range(1, 5):
            try:
                close_old_connections()
                _prepare_bi_session()
                with connection.cursor() as cur:
                    try:
                        cur.execute('SET LOCK_TIMEOUT 600000')
                    except Exception:
                        pass
                    _bi_progress(f'{ident}: drop old staging objects (if any)')
                    cur.execute(
                        f'IF OBJECT_ID(N\'dbo.{staging_view}\', N\'V\') IS NOT NULL '
                        f'DROP VIEW dbo.{_q(staging_view)}'
                    )
                    _drop_table(staging_table)
                    _drop_table(old_table)
                    # Staging view may contain CTEs; SELECT INTO cannot wrap CTEs in a subquery.
                    _bi_progress(f'{ident}: CREATE staging view {staging_view}')
                    cur.execute(f'CREATE VIEW dbo.{_q(staging_view)} AS\n{body}')
                    _bi_progress(
                        f'{ident}: SELECT INTO {staging_table} START '
                        f'(heavy — often 30-180+ min on ops; wait unless blocked)'
                    )
                    cur.execute(
                        f'SELECT * INTO dbo.{_q(staging_table)} '
                        f'FROM dbo.{_q(staging_view)} WITH (NOLOCK)'
                    )
                    elapsed = int(_time.monotonic() - t0)
                    _bi_progress(f'{ident}: SELECT INTO done in {elapsed}s; counting rows')
                    cur.execute(f'DROP VIEW dbo.{_q(staging_view)}')
                    cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(staging_table)} WITH (NOLOCK)')
                    count = int(cur.fetchone()[0] or 0)
                    _bi_progress(f'{ident}: staging has {count} row(s); swapping into live table')
                    # Swap: keep old readable until new table is renamed into place.
                    if _object_exists(ident, 'U'):
                        cur.execute(f'EXEC sp_rename N\'dbo.{ident}\', N\'{old_table}\'')
                    cur.execute(f'EXEC sp_rename N\'dbo.{staging_table}\', N\'{ident}\'')
                    _drop_table(old_table)
                _bi_progress(f'{ident}: DONE ({count} rows, {int(_time.monotonic() - t0)}s)')
                return count
            except Exception as exc:
                last_exc = exc
                msg = str(exc).casefold()
                retryable = any(
                    token in msg
                    for token in (
                        '1222',
                        'lock request time out',
                        '08s01',
                        '10060',
                        'communication link failure',
                    )
                )
                if not retryable or attempt >= 4:
                    raise
                logger.warning(
                    'BI materialize retry %s/4 for %s after transient SQL error: %s',
                    attempt,
                    ident,
                    exc,
                )
                _time.sleep(min(5 * attempt, 30))
                try:
                    close_old_connections()
                except Exception:
                    pass
        assert last_exc is not None
        raise last_exc
    finally:
        _release_bi_materialize_lock(lock_token)


def _create_or_alter_view_over_table(view: str, table: str) -> None:
    v = _safe_ident(view)
    t = _safe_ident(table)
    with connection.cursor() as cur:
        cur.execute(
            f'CREATE OR ALTER VIEW dbo.{_q(v)} AS SELECT * FROM dbo.{_q(t)} WITH (NOLOCK)'
        )


def _ensure_clustered_index(table: str, columns_sql: str, index_name: str) -> None:
    t = _safe_ident(table)
    ix = _safe_ident(index_name)
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.{t}') AND name = N'{ix}'
            )
            BEGIN
                BEGIN TRY
                    CREATE CLUSTERED INDEX [{ix}] ON dbo.{_q(t)} ({columns_sql})
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def _union_view(view: str, tables: Iterable[str]) -> None:
    v = _safe_ident(view)
    parts = []
    for table in tables:
        if _object_exists(table, 'U'):
            parts.append(f'SELECT * FROM dbo.{_q(_safe_ident(table))} WITH (NOLOCK)')
    if not parts:
        sql = (
            f'CREATE OR ALTER VIEW dbo.{_q(v)} AS '
            f'SELECT CAST(NULL AS nvarchar(32)) AS [_empty] WHERE 1 = 0'
        )
    else:
        sql = f'CREATE OR ALTER VIEW dbo.{_q(v)} AS\n' + '\nUNION ALL\n'.join(parts)
    with connection.cursor() as cur:
        cur.execute(sql)


def _ensure_current_period_views() -> None:
    """Dashboards should hit CURRENT views / period tables — never the full UNION."""
    pairs = bi_create_periods()
    if not pairs:
        return
    y0, y1 = pairs[0]
    steps_t = steps_table_name(y0, y1)
    cap_t = capacity_table_name(y0, y1)
    with connection.cursor() as cur:
        if _object_exists(steps_t, 'U'):
            cur.execute(
                f"""
                CREATE OR ALTER VIEW dbo.[{BI_STEPS_CURRENT}] AS
                SELECT * FROM dbo.{_q(steps_t)} WITH (NOLOCK)
                """
            )
        if _object_exists(cap_t, 'U'):
            cur.execute(
                f"""
                CREATE OR ALTER VIEW dbo.[{BI_CAPACITY_CURRENT}] AS
                SELECT * FROM dbo.{_q(cap_t)} WITH (NOLOCK)
                """
            )


def _prepare_bi_session() -> None:
    """Long lock wait + no client query timeout for heavy BI SELECT INTO."""
    try:
        raw = connection.connection
        if raw is not None:
            raw.timeout = 0
    except Exception:
        pass
    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 600000')
        except Exception:
            pass


def refresh_bi_ticket_steps_periods(*, periods: list[tuple[int, int]] | None = None) -> dict[str, int]:
    from .ticket_analysis_new_bi_view import (
        _ensure_form_option_index,
        build_vw_tan_bi_ticket_steps_sql,
        ensure_tan_shamsi_function,
    )

    if connection.vendor != 'microsoft':
        return {}
    _prepare_bi_session()
    _bi_progress('BI ticket_steps: ensure indexes + tan_shamsi')
    _ensure_form_option_index()
    # Skip CREATE when function exists — avoids lock 1222 after live/QA refresh.
    ensure_tan_shamsi_function(force=False)

    pairs = periods or bi_create_periods()
    counts: dict[str, int] = {}
    for year_from, year_to in pairs:
        table = steps_table_name(year_from, year_to)
        view = steps_view_name(year_from, year_to)
        _bi_progress(f'BI ticket_steps period {year_from}-{year_to} -> {table}')
        sql = build_vw_tan_bi_ticket_steps_sql(year_from=year_from, year_to=year_to)
        try:
            count = _materialize_select_into(table, sql)
            _ensure_clustered_index(
                table,
                '[Create Time], [Ticket ID], [PROCESSID]',
                f'IX_{table}_create',
            )
            _create_or_alter_view_over_table(view, table)
            counts[view] = count
            logger.info('BI steps %s refreshed: %s row(s)', view, count)
        except Exception:
            logger.exception('BI steps period %s-%s failed', year_from, year_to)
            counts[view] = -1
    # Union always covers every known period table that exists (not only refreshed).
    _union_view(
        BI_STEPS_BASE,
        [steps_table_name(a, b) for a, b in bi_create_periods()],
    )
    _ensure_current_period_views()
    return counts


def refresh_bi_capacity_periods(*, periods: list[tuple[int, int]] | None = None) -> dict[str, int]:
    from .ticket_analysis_new_bi_capacity import build_vw_tan_bi_capacity_sql
    from .ticket_analysis_new_bi_view import _ensure_form_option_index

    if connection.vendor != 'microsoft':
        return {}
    _prepare_bi_session()
    _bi_progress('BI capacity: ensure indexes')
    _ensure_form_option_index()
    pairs = periods or bi_create_periods()
    counts: dict[str, int] = {}
    for year_from, year_to in pairs:
        table = capacity_table_name(year_from, year_to)
        view = capacity_view_name(year_from, year_to)
        _bi_progress(f'BI capacity period {year_from}-{year_to} -> {table}')
        sql = build_vw_tan_bi_capacity_sql(year_from=year_from, year_to=year_to)
        try:
            count = _materialize_select_into(table, sql)
            _ensure_clustered_index(
                table,
                '[create date], [ticket id], [process id]',
                f'IX_{table}_create',
            )
            _create_or_alter_view_over_table(view, table)
            counts[view] = count
            logger.info('BI capacity %s refreshed: %s row(s)', view, count)
        except Exception:
            logger.exception('BI capacity period %s-%s failed', year_from, year_to)
            counts[view] = -1
    _union_view(
        BI_CAPACITY_BASE,
        [capacity_table_name(a, b) for a, b in bi_create_periods()],
    )
    _ensure_current_period_views()
    return counts


def refresh_all_bi_periods(*, current_only: bool = False) -> dict[str, dict[str, int]]:
    pairs = bi_create_periods()
    if current_only and pairs:
        pairs = [pairs[0]]
    _prepare_bi_session()
    return {
        'ticket_steps': refresh_bi_ticket_steps_periods(periods=pairs),
        'capacity': refresh_bi_capacity_periods(periods=pairs),
    }
