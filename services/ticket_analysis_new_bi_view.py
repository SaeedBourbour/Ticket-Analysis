"""
BI step view over every SFTP ticket table.

One row per workflow step. Period materializations
(VW_TAN_BI_TICKET_STEPS_2025_2026, …) keep Power BI fast; the base view is a
UNION ALL over those tables. Shamsi text uses dbo.tan_shamsi.
"""
from __future__ import annotations

import logging

from django.db import connection

from .ticket_analysis_new_bi_periods import create_year_range_predicate
from .ticket_analysis_new_combined_sql import (
    _optional_text,
    _qident,
    _record_table_name,
    discover_existing_tan_sftp_tables,
    record_row_id_expr,
    record_step_order_desc_sql,
    record_step_order_sql,
    _sql_table,
)
from .ticket_analysis_new_relational import existing_storage_table
from .ticket_analysis_new_type_views import _union_datasource_enriched_sql

logger = logging.getLogger(__name__)

VIEW_NAME = 'VW_TAN_BI_TICKET_STEPS'

_SHAMSI_FUNCTION_SQL = r"""
CREATE OR ALTER FUNCTION dbo.tan_shamsi(@dt datetime2)
RETURNS TABLE
WITH SCHEMABINDING
AS
RETURN
WITH src AS (
    SELECT
        YEAR(@dt) AS gy,
        MONTH(@dt) AS gm,
        DAY(@dt) AS gd,
        CONVERT(char(5), @dt, 108) AS hm
),
base AS (
    SELECT
        gy,
        hm,
        355666
            + (365 * gy)
            + ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 3) / 4)
            - ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 99) / 100)
            + ((CASE WHEN gm > 2 THEN gy + 1 ELSE gy END + 399) / 400)
            + gd
            + CASE gm
                WHEN 1 THEN 0 WHEN 2 THEN 31 WHEN 3 THEN 59 WHEN 4 THEN 90
                WHEN 5 THEN 120 WHEN 6 THEN 151 WHEN 7 THEN 181 WHEN 8 THEN 212
                WHEN 9 THEN 243 WHEN 10 THEN 273 WHEN 11 THEN 304 ELSE 334
              END AS days
    FROM src
    WHERE @dt IS NOT NULL
),
y1 AS (
    SELECT
        hm,
        -1595 + (33 * (days / 12053)) AS jy,
        days % 12053 AS days
    FROM base
),
y2 AS (
    SELECT
        hm,
        jy + (4 * (days / 1461)) AS jy,
        days % 1461 AS days
    FROM y1
),
y3 AS (
    SELECT
        hm,
        CASE
            WHEN days > 365 THEN jy + ((days - 1) / 365)
            ELSE jy
        END AS jy,
        CASE
            WHEN days > 365 THEN (days - 1) % 365
            ELSE days
        END AS days
    FROM y2
)
SELECT
    CONVERT(nvarchar(16),
        CONCAT(
            RIGHT(CONCAT(N'0000', CONVERT(nvarchar(8), jy)), 4),
            N'/',
            RIGHT(CONCAT(N'0', CONVERT(nvarchar(4),
                CASE WHEN days < 186 THEN 1 + (days / 31) ELSE 7 + ((days - 186) / 30) END
            )), 2),
            N'/',
            RIGHT(CONCAT(N'0', CONVERT(nvarchar(4),
                CASE WHEN days < 186 THEN 1 + (days % 31) ELSE 1 + ((days - 186) % 30) END
            )), 2),
            N' ',
            hm
        )
    ) AS shamsi
FROM y3;
"""


def ensure_tan_shamsi_function(*, force: bool = False, retries: int = 5) -> str:
    """Install dbo.tan_shamsi for BI materialization.

    CREATE OR ALTER on a SCHEMABINDING TVF takes a schema-mod lock. On a busy WF
    DB (after live/QA refresh) that often hits lock timeout 1222. Skip when the
    function already exists unless force=True; otherwise retry with a long wait.
    """
    import time

    if connection.vendor != 'microsoft':
        return 'skipped'
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(N'dbo.tan_shamsi', N'IF')")
        exists = bool((cur.fetchone() or (None,))[0])
        if exists and not force:
            logger.info('dbo.tan_shamsi already present — skip CREATE OR ALTER')
            return 'exists'
        # Wait up to 10 minutes for the schema lock (0 = wait forever on some drivers).
        try:
            cur.execute('SET LOCK_TIMEOUT 600000')
        except Exception:
            pass
        last_exc: Exception | None = None
        for attempt in range(1, max(1, int(retries)) + 1):
            try:
                cur.execute(_SHAMSI_FUNCTION_SQL)
                logger.info('dbo.tan_shamsi deployed (attempt %s)', attempt)
                return 'created' if not exists else 'altered'
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                lockish = '1222' in msg or 'Lock request time out' in msg or 'timeout' in msg.lower()
                if not lockish or attempt >= retries:
                    raise
                wait_s = min(30, 5 * attempt)
                logger.warning(
                    'dbo.tan_shamsi lock timeout (attempt %s/%s); sleep %ss then retry',
                    attempt,
                    retries,
                    wait_s,
                )
                time.sleep(wait_s)
        if last_exc:
            raise last_exc
    return 'failed'


def create_period_exprs(dt_expr: str) -> dict[str, str]:
    """Two-year CreateDate buckets for Power BI slicers (2025-2026, 2023-2024, …).

    Odd years start the pair with the following even year; even years join the
    previous odd year. NULL create dates stay NULL.
    """
    year = f'YEAR({dt_expr})'
    start = f'({year} - CASE WHEN ({year}) % 2 = 0 THEN 1 ELSE 0 END)'
    label = (
        f'CASE WHEN {dt_expr} IS NULL THEN NULL '
        f'ELSE CONCAT(CONVERT(nvarchar(4), {start}), N\'-\', '
        f'CONVERT(nvarchar(4), {start} + 1)) END'
    )
    return {
        'year': f'CASE WHEN {dt_expr} IS NULL THEN NULL ELSE {year} END',
        'period_start': f'CASE WHEN {dt_expr} IS NULL THEN NULL ELSE {start} END',
        'period_label': label,
    }


def _token_id_sql(expr: str, prefix: str) -> str:
    """Id inside group:8658; or user:111344; without a LIKE pattern."""
    width = len(prefix) + 1
    start = len(prefix) + 2
    return (
        f"CASE WHEN LOWER(LEFT(LTRIM({expr}), {width})) = N'{prefix}:' "
        f"THEN REPLACE(SUBSTRING(LTRIM({expr}), {start}, 40), N';', N'') "
        f"ELSE NULL END"
    )


def _bare_or_token_id_sql(expr: str, prefix: str = 'user') -> str:
    """Accept bare ids (CREATORID) or tokens (user:123; / group:9;)."""
    token = _token_id_sql(expr, prefix)
    return (
        f"COALESCE({token}, "
        f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), {expr}))), N''))"
    )


def _name_lookup_sql(
    *,
    token_expr: str,
    process_expr: str,
    user_table: str,
    group_table: str,
    alias: str,
    record_table: str = '',
    allow_bare_user_id: bool = False,
) -> tuple[str, str, str]:
    """Resolve SDM tokens like user:146929; / group:82323; to display names.

    Order:
      1) UM_GROUP / UM_USER by id (global, not PROCESSID-bound)
      2) PROCESS_RECORD.OPERATORNAME by OPERATORID (covers ids missing from UM)
      3) raw token
    """
    group_id = _token_id_sql(token_expr, 'group')
    user_id = (
        _bare_or_token_id_sql(token_expr, 'user')
        if allow_bare_user_id
        else _token_id_sql(token_expr, 'user')
    )
    # When token is group:…, bare fallback must not treat whole token as user id.
    if allow_bare_user_id:
        user_id = (
            f"CASE WHEN LOWER(LEFT(LTRIM({token_expr}), 6)) = N'group:' THEN NULL "
            f"ELSE {user_id} END"
        )
    user_apply = ''
    group_apply = ''
    op_apply = ''
    if user_table:
        uq = _qident(user_table)
        user_apply = f"""
        OUTER APPLY (
            SELECT TOP (1)
                COALESCE(
                    NULLIF(LTRIM(RTRIM(u.FULLNAME)), N''),
                    NULLIF(LTRIM(RTRIM(u.USERNAME)), N'')
                ) AS full_name
            FROM dbo.{uq} AS u WITH (NOLOCK)
            WHERE {user_id} IS NOT NULL
              AND LTRIM(RTRIM(CONVERT(nvarchar(80), u.USER_ID))) = {user_id}
            ORDER BY CASE WHEN u.PROCESSID = {process_expr} THEN 0 ELSE 1 END
        ) AS {alias}_user
        """
    if group_table:
        gq = _qident(group_table)
        group_apply = f"""
        OUTER APPLY (
            SELECT TOP (1)
                COALESCE(
                    NULLIF(LTRIM(RTRIM(g.GROUP_NAME)), N''),
                    NULLIF(LTRIM(RTRIM(g.FULLNAME)), N'')
                ) AS full_name
            FROM dbo.{gq} AS g WITH (NOLOCK)
            WHERE {group_id} IS NOT NULL
              AND LTRIM(RTRIM(CONVERT(nvarchar(80), g.GROUP_ID))) = {group_id}
            ORDER BY CASE WHEN g.PROCESSID = {process_expr} THEN 0 ELSE 1 END
        ) AS {alias}_grp
        """
    if record_table:
        rq = _qident(record_table)
        op_apply = f"""
        OUTER APPLY (
            SELECT TOP (1)
                NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') AS full_name
            FROM dbo.{rq} AS op WITH (NOLOCK)
            WHERE {user_id} IS NOT NULL
              AND LTRIM(RTRIM(CONVERT(nvarchar(80), op.OPERATORID))) = {user_id}
              AND NULLIF(LTRIM(RTRIM(op.OPERATORNAME)), N'') IS NOT NULL
        ) AS {alias}_op
        """
    name_parts = []
    if group_table:
        name_parts.append(f'{alias}_grp.full_name')
    if user_table:
        name_parts.append(f'{alias}_user.full_name')
    if record_table:
        name_parts.append(f'{alias}_op.full_name')
    name_parts.append(f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), {token_expr}))), N'')")
    resolved = f"COALESCE({', '.join(name_parts)})"
    return user_apply + op_apply, group_apply, resolved


def build_vw_tan_bi_ticket_steps_sql(
    *,
    existing_tables: set[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
) -> str:
    tables = existing_tables if existing_tables is not None else discover_existing_tan_sftp_tables()
    rec_table = _record_table_name(existing_tables=tables)
    proc_table = existing_storage_table('NF_SYS_PROCESS.csv') or _sql_table('NF_SYS_PROCESS.csv')
    user_table = existing_storage_table('TBL_UM_USER.csv') or ''
    group_table = existing_storage_table('TBL_UM_GROUP.csv') or ''
    rec = _qident(rec_table)
    proc = _qident(proc_table)
    record_id = record_row_id_expr('r', rec_table)
    step_order = record_step_order_sql(rec_table, 'r')
    step_order_desc = record_step_order_desc_sql(rec_table, 'r')
    union = _union_datasource_enriched_sql(existing_tables=tables)
    operate = _optional_text(rec_table, 'OPERATETIME', 'r')
    action = _optional_text(rec_table, 'PERFORMMETHOD', 'r')
    phase = _optional_text(rec_table, 'WORKITEMNAME', 'r')
    status = _optional_text(rec_table, 'BUSINESSSTATUS', 'r')
    next_phase = _optional_text(rec_table, 'NEXTSTEP', 'r')
    assign_to = _optional_text(rec_table, 'ASSIGNTO', 'r')
    memo = _optional_text(rec_table, 'MEMO', 'r')
    operator = _optional_text(rec_table, 'OPERATORNAME', 'r')
    operator_id = _optional_text(rec_table, 'OPERATORID', 'r')
    creator_raw = _optional_text(proc_table, 'CREATORID', 'p')
    assignee_user_apply, assignee_group_apply, assignee_name = _name_lookup_sql(
        token_expr='p.PARTICIPANT',
        process_expr='p.PROCESSID',
        user_table=user_table,
        group_table=group_table,
        alias='cur',
        record_table=rec_table,
    )
    assign_user_apply, assign_group_apply, assign_name = _name_lookup_sql(
        token_expr='s.assign_to',
        process_expr='s.process_id',
        user_table=user_table,
        group_table=group_table,
        alias='asg',
        record_table=rec_table,
    )
    creator_user_apply, creator_group_apply, creator_name = _name_lookup_sql(
        token_expr=creator_raw if creator_raw != 'CAST(NULL AS NVARCHAR(MAX))' else 'p.CREATORID',
        process_expr='p.PROCESSID',
        user_table=user_table,
        group_table='',
        alias='cre',
        record_table=rec_table,
        allow_bare_user_id=True,
    )
    create_period = create_period_exprs('hdr.create_time')
    create_dt = "TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N''))"
    period_filter = ''
    if year_from is not None and year_to is not None:
        period_filter = ' AND ' + create_year_range_predicate(create_dt, year_from, year_to)
    # Escape % for Django mssql formatting when this SQL is executed with params-less cursor.
    like_mci = "N'MCI-%%'"
    return f"""
WITH period_process AS (
    SELECT
        p.PROCESSID AS process_id,
        {create_dt} AS create_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N''))
            ELSE NULL
        END AS finish_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN N'Completed'
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (
                N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
            ) THEN N'Aborted'
            ELSE N'Running'
        END AS current_status,
        p.PARTICIPANT AS participant,
        {creator_raw} AS creator_id
    FROM dbo.{proc} AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE {like_mci}
      AND {create_dt} IS NOT NULL
      {period_filter}
),
ds AS (
    {union}
),
steps AS (
    SELECT
        r.PROCESSID AS process_id,
        TRY_CONVERT(datetime2, NULLIF({operate}, N'')) AS end_time,
        NULLIF({action}, N'') AS action,
        NULLIF({phase}, N'') AS phase_raw,
        NULLIF({status}, N'') AS step_status,
        NULLIF({next_phase}, N'') AS next_phase,
        NULLIF({assign_to}, N'') AS assign_to,
        NULLIF({memo}, N'') AS memo,
        NULLIF({operator}, N'') AS operator_name,
        NULLIF({operator_id}, N'') AS operator_id,
        {record_id} AS record_id,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order}
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order_desc}
        ) AS step_rev,
        LAG(TRY_CONVERT(datetime2, NULLIF({operate}, N''))) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order}
        ) AS prev_end_time,
        MAX(TRY_CONVERT(datetime2, NULLIF({operate}, N''))) OVER (
            PARTITION BY r.PROCESSID
        ) AS last_step_time,
        FIRST_VALUE(NULLIF({action}, N'')) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order_desc}
        ) AS current_phase
    FROM dbo.{rec} AS r WITH (NOLOCK)
    INNER JOIN period_process AS pp
        ON pp.process_id = r.PROCESSID
    WHERE r.PROCESSID IS NOT NULL
      AND r.PROCESSID <> N''
),
manager AS (
    SELECT process_id, operator_name AS manager
    FROM steps
    WHERE step_no = 2
      AND operator_name IS NOT NULL
),
hdr AS (
    SELECT
        pp.process_id,
        pp.create_time,
        pp.finish_time,
        pp.current_status,
        {assignee_name} AS current_assignee,
        {creator_name} AS creator_name
    FROM period_process AS pp
    INNER JOIN dbo.{proc} AS p WITH (NOLOCK)
        ON p.PROCESSID = pp.process_id
    {assignee_user_apply}
    {assignee_group_apply}
    {creator_user_apply}
    {creator_group_apply}
)
SELECT
    ds.ticket_id AS [Ticket ID],
    ds.process_id AS [PROCESSID],
    CASE
        WHEN NULLIF(ds.process_id, N'') IS NULL THEN NULL
        ELSE CONCAT(
            N'https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId=',
            ds.process_id,
            N'&isAuto='
        )
    END AS [OpenInSDM],
    ds.title AS [Title],
    ds.service_catalog AS [Service Catalog],
    ds.workflow_name AS [Workflow Name],
    ds.ticket_type AS [Ticket Type],
    NULLIF(ds.project_name, N'') AS [Project Name],
    hdr.create_time AS [Create Time],
    shamsi_create.shamsi AS [Create Time (Shamsi)],
    {create_period['year']} AS [Create Year],
    {create_period['period_start']} AS [Create Period Start Year],
    {create_period['period_label']} AS [Create Period],
    hdr.current_status AS [Current Status],
    hdr.current_assignee AS [Current Assignee],
    hdr.creator_name AS [Creator],
    s.action AS [Action],
    -- Phase = workitem / phase name; Status = business status of that stage
    COALESCE(s.phase_raw, s.action) AS [Phase],
    COALESCE(s.step_status, s.current_phase) AS [Status],
    s.next_phase AS [Next Phase],
    {assign_name} AS [Assign To],
    -- Person who worked this step (NF_SYS_PROCESS_RECORD.OPERATORNAME)
    s.operator_name AS [Operator],
    s.operator_id AS [Operator ID],
    COALESCE(s.memo, s.step_status, s.action) AS [Running Activity],
    mgr.manager AS [Manager],
    step_bounds.start_time AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Shamsi)],
    s.end_time AS [End Time],
    shamsi_end.shamsi AS [End Time (Shamsi)],
    s.last_step_time AS [Last Step Time],
    shamsi_last.shamsi AS [Last Step Time (Shamsi)],
    CASE WHEN s.step_rev = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    hdr.finish_time AS [Finish Time],
    shamsi_finish.shamsi AS [Finish Time (Shamsi)],
    -- Running open step: age until now; closed step: inbox→action
    DATEDIFF_BIG(
        SECOND,
        step_bounds.start_time,
        CASE
            WHEN s.step_rev = 1 AND hdr.current_status = N'Running'
                THEN SYSDATETIME()
            ELSE COALESCE(s.end_time, SYSDATETIME())
        END
    ) AS [Step Age],
    DATEDIFF_BIG(
        SECOND,
        hdr.create_time,
        CASE
            WHEN hdr.current_status = N'Completed'
                THEN COALESCE(hdr.finish_time, s.last_step_time)
            ELSE SYSDATETIME()
        END
    ) AS [Age]
FROM steps AS s
INNER JOIN ds
    ON ds.process_id = s.process_id
INNER JOIN hdr
    ON hdr.process_id = s.process_id
LEFT JOIN manager AS mgr
    ON mgr.process_id = s.process_id
CROSS APPLY (
    SELECT CASE
        WHEN s.step_no = 1 THEN hdr.create_time
        ELSE s.prev_end_time
    END AS start_time
) AS step_bounds
OUTER APPLY dbo.tan_shamsi(hdr.create_time) AS shamsi_create
OUTER APPLY dbo.tan_shamsi(step_bounds.start_time) AS shamsi_start
OUTER APPLY dbo.tan_shamsi(s.end_time) AS shamsi_end
OUTER APPLY dbo.tan_shamsi(s.last_step_time) AS shamsi_last
OUTER APPLY dbo.tan_shamsi(hdr.finish_time) AS shamsi_finish
{assign_user_apply}
{assign_group_apply}
WHERE ds.ticket_id LIKE {like_mci}
""".strip()


def _ensure_form_option_index() -> None:
    """Seek form-option labels by the code stored on each datasource row."""
    table = 'tan_sftp_TBL_FORMCONF_OPTIONS'
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF COL_LENGTH(N'dbo.{table}', N'_csv_ID') BETWEEN 1 AND 900
               AND NOT EXISTS (
                    SELECT 1
                    FROM sys.indexes AS i
                    INNER JOIN sys.tables AS t ON t.object_id = i.object_id
                    WHERE t.name = N'{table}'
                      AND i.name = N'IX_tan_formconf_csv_id'
               )
                CREATE NONCLUSTERED INDEX IX_tan_formconf_csv_id
                    ON dbo.[{table}] ([_csv_ID])
                    INCLUDE ([OPTIONLABEL])
            """
        )


def deploy_vw_tan_bi_ticket_steps(*, current_only: bool = False) -> str:
    """Materialize CreateDate period tables/views and rebuild the union view."""
    if connection.vendor != 'microsoft':
        return ''
    from .ticket_analysis_new_bi_periods import bi_create_periods, refresh_bi_ticket_steps_periods

    pairs = bi_create_periods()
    if current_only and pairs:
        pairs = [pairs[0]]
    counts = refresh_bi_ticket_steps_periods(periods=pairs)
    logger.info('Deployed %s periods: %s', VIEW_NAME, counts)
    return VIEW_NAME
