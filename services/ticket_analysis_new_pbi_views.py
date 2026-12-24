"""
Power BI report views — exact field titles from ops report specs.

Performance rules (must stay under ~3 minutes Import in Power BI):
  - Always read CURRENT period *tables* (already materialized), never the
    heavy definition / full-UNION views.
  - Thin presentation views only rename/project columns.
  - Delivery is one row per ticket, materialized into tan_bi_delivery_*.

Views for Power BI:
  VW_TAN_PBI_WORKFLOW_STEPS_CURRENT   — image 1 (workflow step grain)
  VW_TAN_PBI_DELIVERY_CURRENT         — image 2 (ticket grain, Confirmation)
  VW_TAN_PBI_CAPACITY_CURRENT         — image 3 (capacity + step grain)
"""
from __future__ import annotations

import logging
import re
import time

from django.db import connection

from .ticket_analysis_new_bi_periods import (
    BI_CAPACITY_CURRENT,
    BI_STEPS_CURRENT,
    bi_create_periods,
    capacity_table_name,
    period_suffix,
    steps_table_name,
)

logger = logging.getLogger(__name__)

PBI_STEPS_CURRENT = 'VW_TAN_PBI_WORKFLOW_STEPS_CURRENT'
PBI_CAPACITY_CURRENT = 'VW_TAN_PBI_CAPACITY_CURRENT'
PBI_DELIVERY_CURRENT = 'VW_TAN_PBI_DELIVERY_CURRENT'
PBI_DELIVERY_BASE = 'VW_TAN_PBI_DELIVERY'


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def _safe(name: str) -> str:
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or ''):
        raise ValueError(f'Unsafe SQL identifier: {name!r}')
    return name


def _object_exists(name: str, kind: str = 'U') -> bool:
    with connection.cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
        row = cur.fetchone()
    return bool(row and row[0])


def delivery_table_name(year_from: int, year_to: int) -> str:
    return f'tan_bi_delivery_{period_suffix(year_from, year_to)}'


def delivery_view_name(year_from: int, year_to: int) -> str:
    return f'{PBI_DELIVERY_BASE}_{period_suffix(year_from, year_to)}'


def _current_period() -> tuple[int, int] | None:
    pairs = bi_create_periods()
    return pairs[0] if pairs else None


def _deploy_pbi_workflow_steps_view(*, steps_src: str) -> str:
    """Image 1 — Jalali aliases over CURRENT steps table/view."""
    src = _safe(steps_src)
    sql = f"""
CREATE OR ALTER VIEW dbo.[{PBI_STEPS_CURRENT}] AS
SELECT
    s.[Ticket ID],
    s.[Title],
    s.[Service Catalog],
    s.[Workflow Name],
    s.[Ticket Type],
    s.[Project Name],
    s.[Create Time],
    s.[Create Time (Shamsi)] AS [Create Time (Jalali)],
    s.[Current Status],
    s.[Current Assignee],
    s.[Action],
    s.[Phase],
    s.[Status],
    s.[Next Phase],
    s.[Assign To],
    s.[Running Activity],
    s.[Manager],
    s.[Start Time],
    s.[Start Time (Shamsi)] AS [Start Time (Jalali)],
    s.[End Time],
    s.[End Time (Shamsi)] AS [End Time (Jalali)],
    s.[Last Step Time],
    s.[Last Step Time (Shamsi)] AS [Last Step Time (Jalali)],
    CASE WHEN s.[Last Step Flag] = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    s.[Finish Time],
    s.[Finish Time (Shamsi)] AS [Finish Time (Jalali)],
    s.[Step Age],
    s.[Age],
    s.[PROCESSID],
    s.[OpenInSDM],
    s.[Create Year],
    s.[Create Period]
FROM dbo.{_q(src)} AS s WITH (NOLOCK)
""".strip()
    with connection.cursor() as cur:
        cur.execute(sql)
    return PBI_STEPS_CURRENT


def _deploy_pbi_capacity_view(*, capacity_src: str) -> str:
    """Image 3 — exact report titles over CURRENT capacity table/view."""
    src = _safe(capacity_src)
    sql = f"""
CREATE OR ALTER VIEW dbo.[{PBI_CAPACITY_CURRENT}] AS
SELECT
    c.[disk space in GB],
    c.[sfp count],
    c.[hba count],
    c.[NIC core],
    c.[cpu core count],
    c.[vm],
    c.[request size ps in TB] AS [requst size ps in TB],
    c.[request size vm in TB] AS [requst size vm in TB],
    c.[ps],
    c.[request type],
    c.[manager approval],
    c.[ram],
    c.[ticket type],
    CONCAT(
        CONVERT(nvarchar(80), c.[process id]),
        N' / ',
        CONVERT(nvarchar(80), c.[order id])
    ) AS [process id/ order id],
    c.[state],
    c.[status],
    c.[project name],
    c.[project id],
    c.[create date],
    c.[last modification],
    c.[ticket age],
    c.[step age],
    c.[step name],
    c.[ticket id],
    c.[general office],
    c.[title],
    c.[assignee],
    c.[assigne to (processor)] AS [assigne to(proccessor)],
    c.[enter date of each step],
    /* also keep clean spellings for models that prefer them */
    c.[request size ps in TB],
    c.[request size vm in TB],
    c.[process id],
    c.[order id],
    c.[assigne to (processor)],
    c.[create year],
    c.[create period]
FROM dbo.{_q(src)} AS c WITH (NOLOCK)
""".strip()
    with connection.cursor() as cur:
        cur.execute(sql)
    return PBI_CAPACITY_CURRENT


def _confirm_predicate(alias: str = 's') -> str:
    """Match Confirmation / User Confirmation (Creator confirmation box).

    CHARINDEX is cheaper than multi-column LIKE %% patterns on large scans.
    """
    a = alias
    return f"""
(
    CHARINDEX(N'Confirm', {a}.[Action]) > 0
    OR CHARINDEX(N'Confirm', {a}.[Next Phase]) > 0
    OR CHARINDEX(N'Confirm', {a}.[Phase]) > 0
    OR CHARINDEX(N'Confirm', {a}.[Status]) > 0
)
""".strip()


def _build_delivery_select_sql(*, steps_table: str, capacity_table: str) -> str:
    """One row per ticket: create → first Confirmation enter, plus VM/PS/office.

    Header fields come from Last Step Flag=1 (1 row/ticket) — avoids heavy GROUP BY.
    """
    st = _safe(steps_table)
    ct = _safe(capacity_table)
    confirm = _confirm_predicate('s')
    return f"""
WITH hdr AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        s.[Title] AS title,
        s.[Workflow Name] AS workflow_name,
        s.[Project Name] AS project_name,
        s.[Create Time] AS create_time,
        s.[Create Time (Shamsi)] AS create_time_jalali,
        s.[Manager] AS manager
    FROM dbo.{_q(st)} AS s WITH (NOLOCK)
    WHERE s.[Last Step Flag] = 1
),
confirm AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        MIN(s.[Start Time]) AS confirm_start
    FROM dbo.{_q(st)} AS s WITH (NOLOCK)
    WHERE {confirm}
      AND s.[Start Time] IS NOT NULL
    GROUP BY s.[Ticket ID]
),
cap AS (
    SELECT
        c.[ticket id] AS ticket_id,
        MAX(c.[general office]) AS general_office,
        MAX(c.[ps]) AS server_count,
        MAX(c.[vm]) AS vm_count,
        MAX(c.[project name]) AS project_name
    FROM dbo.{_q(ct)} AS c WITH (NOLOCK)
    WHERE c.[enter date of each step] IS NOT NULL
    GROUP BY c.[ticket id]
)
SELECT
    h.ticket_id AS [Ticket ID],
    h.title AS [Title],
    h.workflow_name AS [Workflow Name],
    COALESCE(NULLIF(h.project_name, N''), NULLIF(cap.project_name, N'')) AS [Project Name],
    h.create_time AS [Create Time],
    h.create_time_jalali AS [Create Time (Jalali)],
    h.manager AS [Manager],
    cf.confirm_start AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    cap.general_office AS [General Office],
    cap.server_count AS [Server Count],
    cap.vm_count AS [VM Count],
    CASE
        WHEN h.create_time IS NOT NULL AND cf.confirm_start IS NOT NULL
            THEN DATEDIFF_BIG(SECOND, h.create_time, cf.confirm_start)
        ELSE NULL
    END AS [Delivery Duration]
FROM hdr AS h
INNER JOIN confirm AS cf
    ON cf.ticket_id = h.ticket_id
LEFT JOIN cap
    ON cap.ticket_id = h.ticket_id
OUTER APPLY dbo.tan_shamsi(cf.confirm_start) AS shamsi_start
""".strip()


def _deploy_delivery_view(*, steps_src: str, capacity_src: str) -> dict[str, str | int]:
    """Thin/fast delivery view (no SELECT INTO). Power BI Import stays under 3 min."""
    body = _build_delivery_select_sql(steps_table=steps_src, capacity_table=capacity_src)
    t0 = time.monotonic()
    with connection.cursor() as cur:
        cur.execute(
            f'CREATE OR ALTER VIEW dbo.[{PBI_DELIVERY_CURRENT}] AS\n{body}'
        )
    elapsed = round(time.monotonic() - t0, 2)
    logger.info('PBI delivery view %s created in %ss', PBI_DELIVERY_CURRENT, elapsed)
    return {'view': PBI_DELIVERY_CURRENT, 'mode': 'view', 'seconds': elapsed}


def _materialize_delivery(*, year_from: int, year_to: int) -> dict[str, int | str]:
    """Optional: snapshot delivery into a table for maximum Import speed."""
    steps_t = steps_table_name(year_from, year_to)
    cap_t = capacity_table_name(year_from, year_to)
    if not _object_exists(steps_t, 'U'):
        raise RuntimeError(
            f'Missing {steps_t} — run: python manage.py refresh_tan_dashboard_data --bi-current'
        )
    if not _object_exists(cap_t, 'U'):
        raise RuntimeError(
            f'Missing {cap_t} — run: python manage.py refresh_tan_dashboard_data --bi-current'
        )

    dest = delivery_table_name(year_from, year_to)
    dest_v = delivery_view_name(year_from, year_to)
    staging = _safe(f'_stgt_{dest}'[:100])
    old = _safe(f'_old_{dest}'[:100])
    body = _build_delivery_select_sql(steps_table=steps_t, capacity_table=cap_t)

    t0 = time.monotonic()
    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 120000')
        except Exception:
            pass
        for name in (staging, old):
            cur.execute(
                f'IF OBJECT_ID(N\'dbo.{name}\', N\'U\') IS NOT NULL '
                f'DROP TABLE dbo.{_q(name)}'
            )
        logger.info('PBI delivery: SELECT INTO %s …', staging)
        stgv = _safe(f'_stgv_{dest}'[:100])
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stgv}\', N\'V\') IS NOT NULL DROP VIEW dbo.{_q(stgv)}'
        )
        cur.execute(f'CREATE VIEW dbo.{_q(stgv)} AS\n{body}')
        cur.execute(
            f'SELECT * INTO dbo.{_q(staging)} FROM dbo.{_q(stgv)} WITH (NOLOCK)'
        )
        cur.execute(f'DROP VIEW dbo.{_q(stgv)}')
        cur.execute(f'SELECT COUNT_BIG(*) FROM dbo.{_q(staging)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0] or 0)
        if _object_exists(dest, 'U'):
            cur.execute(f"EXEC sp_rename N'dbo.{dest}', N'{old}'")
        cur.execute(f"EXEC sp_rename N'dbo.{staging}', N'{dest}'")
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{old}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(old)}'
        )
        cur.execute(
            f"""
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.{dest}')
                  AND name = N'IX_{dest}_ticket'
            )
            BEGIN TRY
                CREATE CLUSTERED INDEX [IX_{dest}_ticket]
                    ON dbo.{_q(dest)} ([Ticket ID])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
            """
        )
        cur.execute(
            f'CREATE OR ALTER VIEW dbo.{_q(dest_v)} AS '
            f'SELECT * FROM dbo.{_q(dest)} WITH (NOLOCK)'
        )
        cur.execute(
            f'CREATE OR ALTER VIEW dbo.[{PBI_DELIVERY_CURRENT}] AS '
            f'SELECT * FROM dbo.{_q(dest)} WITH (NOLOCK)'
        )
    elapsed = int(time.monotonic() - t0)
    logger.info('PBI delivery %s: %s rows in %ss', dest, count, elapsed)
    return {'table': dest, 'rows': count, 'seconds': elapsed, 'mode': 'table'}


def deploy_pbi_report_views(
    *,
    refresh_delivery: bool = True,
    materialize_delivery: bool = False,
    fast: bool = True,
) -> dict:
    """
    Ensure the three Power BI presentation views exist over CURRENT period data.

    fast=True (default): build thin tan_bi_capacity_ticket_* (1 row/process) and
    JOIN to existing steps — minutes instead of rematerializing full capacity.
    """
    if connection.vendor != 'microsoft':
        return {'ok': False, 'error': 'SQL Server required'}

    period = _current_period()
    if not period:
        return {'ok': False, 'error': 'No BI period'}
    y0, y1 = period
    steps_t = steps_table_name(y0, y1)
    cap_t = capacity_table_name(y0, y1)

    steps_src = steps_t if _object_exists(steps_t, 'U') else BI_STEPS_CURRENT
    if not _object_exists(steps_src, 'U') and not _object_exists(steps_src, 'V'):
        return {
            'ok': False,
            'error': f'Missing steps source {steps_src} — materialize BI steps first',
        }

    result: dict = {
        'ok': True,
        'period': f'{y0}-{y1}',
        'steps_source': steps_src,
        'views': {},
        'mode': 'fast' if fast else 'legacy',
    }
    result['views'][PBI_STEPS_CURRENT] = _deploy_pbi_workflow_steps_view(steps_src=steps_src)

    if fast:
        from .ticket_analysis_new_bi_capacity_fast import (
            build_pbi_capacity_join_sql,
            build_pbi_delivery_with_ticket_attrs_sql,
            capacity_ticket_table_name,
            materialize_capacity_ticket_fast,
        )

        fast_mat = materialize_capacity_ticket_fast(year_from=y0, year_to=y1)
        result['capacity_ticket'] = fast_mat
        if not fast_mat.get('ok'):
            result['ok'] = False
            result['error'] = fast_mat.get('error')
            return result

        attrs = capacity_ticket_table_name(y0, y1)
        result['capacity_source'] = attrs
        cap_sql = build_pbi_capacity_join_sql(steps_src=steps_src, ticket_attrs=attrs)
        with connection.cursor() as cur:
            cur.execute(
                f'CREATE OR ALTER VIEW dbo.[{PBI_CAPACITY_CURRENT}] AS\n{cap_sql}'
            )
        result['views'][PBI_CAPACITY_CURRENT] = PBI_CAPACITY_CURRENT

        if refresh_delivery:
            del_sql = build_pbi_delivery_with_ticket_attrs_sql(
                steps_src=steps_src, ticket_attrs=attrs,
            )
            with connection.cursor() as cur:
                cur.execute(
                    f'CREATE OR ALTER VIEW dbo.[{PBI_DELIVERY_CURRENT}] AS\n{del_sql}'
                )
            result['delivery'] = {'mode': 'view_fast', 'attrs': attrs}
            result['views'][PBI_DELIVERY_CURRENT] = PBI_DELIVERY_CURRENT
        else:
            result['delivery'] = {'skipped': True}
        return result

    # Legacy: require full tan_bi_capacity_* step-grain table
    cap_src = cap_t if _object_exists(cap_t, 'U') else BI_CAPACITY_CURRENT
    if not _object_exists(cap_src, 'U') and not _object_exists(cap_src, 'V'):
        return {
            'ok': False,
            'error': (
                f'Missing capacity source {cap_src}. '
                f'Use fast=True (default) or materialize full capacity.'
            ),
        }
    result['capacity_source'] = cap_src
    result['views'][PBI_CAPACITY_CURRENT] = _deploy_pbi_capacity_view(capacity_src=cap_src)

    if not refresh_delivery:
        result['delivery'] = {'skipped': True}
        return result

    if materialize_delivery:
        result['delivery'] = _materialize_delivery(year_from=y0, year_to=y1)
    else:
        result['delivery'] = _deploy_delivery_view(steps_src=steps_src, capacity_src=cap_src)
    result['views'][PBI_DELIVERY_CURRENT] = PBI_DELIVERY_CURRENT
    return result


def pbi_powerbi_read_objects() -> tuple[tuple[str, str, str], ...]:
    return (
        (
            'VIEW',
            PBI_STEPS_CURRENT,
            'Power BI — Workflow steps (image 1). ~current 2y period. FAST.',
        ),
        (
            'VIEW',
            PBI_DELIVERY_CURRENT,
            'Power BI — Delivery to Confirmation (image 2). 1 row/ticket. FAST.',
        ),
        (
            'VIEW',
            PBI_CAPACITY_CURRENT,
            'Power BI — Capacity / infra (image 3). ~current 2y period. FAST.',
        ),
    )
