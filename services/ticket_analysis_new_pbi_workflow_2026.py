"""
Lean VW_TAN_PBI_WORKFLOW_STEPS_2026 — image columns only, create year = 2026.

Much smaller than ALL: ~37k tickets / ~220k steps locally.
No Jalali. Reuses name dims when present.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from .ticket_analysis_new_pbi_workflow_all_fast import (
    DIM_FORMCONF,
    DIM_GROUP,
    DIM_OPERATOR,
    DIM_USER,
    DIM_TICKET_2026,
    FACT_TABLE_2026,
    PUBLISH_TABLE_2026,
    VIEW_2026,
    _connection,
    _drop_if_exists,
    _exec,
    _object_exists,
    _swap_stg_to_live,
    materialize_dims,
    print_tan_sql_target,
)
from .ticket_analysis_new_combined_sql import discover_existing_tan_sftp_tables

logger = logging.getLogger(__name__)

CREATE_YEAR = 2026


def publish_lean_2026(
    *,
    dim_ticket_table: str = DIM_TICKET_2026,
    fact_table: str = FACT_TABLE_2026,
    publish_table: str = PUBLISH_TABLE_2026,
    view_name: str = VIEW_2026,
) -> dict[str, Any]:
    """Flat table matching the field dictionary image (no Jalali / no extras)."""
    stg = f'{publish_table}_stg'
    _drop_if_exists(stg)
    t0 = time.perf_counter()
    sql = f"""
    SELECT
        t.ticket_id AS [Ticket ID],
        t.title AS [Title],
        t.service_catalog AS [Service Catalog],
        t.workflow_name AS [Workflow Name],
        t.ticket_type AS [Ticket Type],
        t.project_name AS [Project Name],
        t.create_time AS [Create Time],
        t.current_status AS [Current Status],
        COALESCE(cur_g.GROUP_NAME, cur_u.FULLNAME, cur_u.USERNAME, cur_o.OPERATORNAME, t.participant_raw)
            AS [Current Assignee],
        s.action AS [Action],
        COALESCE(s.phase_raw, s.action) AS [Phase],
        COALESCE(s.step_status, s.action) AS [Status],
        s.next_phase AS [Next Phase],
        COALESCE(asg_g.GROUP_NAME, asg_u.FULLNAME, asg_u.USERNAME, asg_o.OPERATORNAME, s.assign_to_raw)
            AS [Assign To],
        COALESCE(s.memo, s.step_status, s.action) AS [Running Activity],
        mgr.manager AS [Manager],
        CASE WHEN s.step_no = 1 THEN t.create_time ELSE s.prev_end_time END AS [Start Time],
        s.end_time AS [End Time],
        s.last_step_time AS [Last Step Time],
        CASE WHEN s.step_rev = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
        t.finish_time AS [Finish Time],
        DATEDIFF_BIG(
            SECOND,
            CASE WHEN s.step_no = 1 THEN t.create_time ELSE s.prev_end_time END,
            CASE
                WHEN s.step_rev = 1 AND t.current_status = N'Running' THEN SYSDATETIME()
                ELSE COALESCE(s.end_time, SYSDATETIME())
            END
        ) AS [Step Age],
        DATEDIFF_BIG(
            SECOND,
            t.create_time,
            CASE
                WHEN t.current_status = N'Completed'
                    THEN COALESCE(t.finish_time, s.last_step_time)
                ELSE SYSDATETIME()
            END
        ) AS [Age]
    INTO dbo.[{stg}]
    FROM dbo.[{fact_table}] AS s WITH (NOLOCK)
    INNER JOIN dbo.[{dim_ticket_table}] AS t WITH (NOLOCK)
        ON t.process_id = s.process_id
    LEFT JOIN (
        SELECT process_id, MAX(manager_candidate) AS manager
        FROM dbo.[{fact_table}] WITH (NOLOCK)
        WHERE step_no = 2 AND manager_candidate IS NOT NULL
        GROUP BY process_id
    ) AS mgr ON mgr.process_id = s.process_id
    LEFT JOIN dbo.[{DIM_USER}] AS cur_u WITH (NOLOCK)
        ON cur_u.USER_ID = t.participant_user_id
    LEFT JOIN dbo.[{DIM_GROUP}] AS cur_g WITH (NOLOCK)
        ON cur_g.GROUP_ID = t.participant_group_id
    LEFT JOIN dbo.[{DIM_OPERATOR}] AS cur_o WITH (NOLOCK)
        ON cur_o.OPERATORID = t.participant_user_id
    LEFT JOIN dbo.[{DIM_USER}] AS asg_u WITH (NOLOCK)
        ON asg_u.USER_ID = s.assign_user_id
    LEFT JOIN dbo.[{DIM_GROUP}] AS asg_g WITH (NOLOCK)
        ON asg_g.GROUP_ID = s.assign_group_id
    LEFT JOIN dbo.[{DIM_OPERATOR}] AS asg_o WITH (NOLOCK)
        ON asg_o.OPERATORID = s.assign_user_id
    OPTION (HASH JOIN);
    """
    _exec(sql, label='publish_2026_select_into')
    _exec(
        f"""
        CREATE CLUSTERED INDEX IX_{stg}_create
            ON dbo.[{stg}] ([Create Time], [Ticket ID]);
        """,
        label='publish_2026_index',
    )
    _drop_if_exists(view_name, 'V')
    _swap_stg_to_live(stg, publish_table)
    _exec(
        f"""
        CREATE OR ALTER VIEW dbo.[{view_name}]
        AS
        SELECT * FROM dbo.[{publish_table}] WITH (NOLOCK);
        """,
        label='view_2026',
    )
    with _connection().cursor() as cur:
        cur.execute(
            f'SELECT COUNT_BIG(*), COUNT(DISTINCT [Ticket ID]) '
            f'FROM dbo.[{publish_table}] WITH (NOLOCK)'
        )
        rows, tickets = cur.fetchone()
    return {
        'ok': True,
        'seconds': round(time.perf_counter() - t0, 1),
        'rows': int(rows or 0),
        'tickets': int(tickets or 0),
        'table': publish_table,
        'view': view_name,
    }


def deploy_pbi_workflow_steps_2026(*, force_dims: bool = False) -> dict[str, Any]:
    """Build 2026-only lean view for Power BI (image fields)."""
    t0 = time.perf_counter()
    results: dict[str, Any] = {'ok': True, 'stages': {}, 'year': CREATE_YEAR}
    try:
        results['sql_target'] = print_tan_sql_target()
        need_dims = force_dims or not all(
            _object_exists(n)
            for n in (DIM_USER, DIM_GROUP, DIM_OPERATOR, DIM_FORMCONF)
        )
        if need_dims:
            results['stages']['dims'] = materialize_dims()
        else:
            results['stages']['dims'] = {'ok': True, 'seconds': 0, 'reused': True}
            print('PBI 2026 FAST dims: reused existing')

        # Patch materialize_dim_ticket / fact to accept year — call via local wrappers
        tables = discover_existing_tan_sftp_tables()
        results['stages']['dim_ticket'] = _materialize_dim_ticket_year(
            existing_tables=tables,
            create_year=CREATE_YEAR,
            dim_ticket_table=DIM_TICKET_2026,
        )
        results['stages']['fact'] = _materialize_fact_year(
            dim_ticket_table=DIM_TICKET_2026,
            fact_table=FACT_TABLE_2026,
        )
        results['stages']['publish'] = publish_lean_2026()
        results['seconds'] = round(time.perf_counter() - t0, 1)
        results['rows'] = results['stages']['publish'].get('rows')
        results['tickets'] = results['stages']['publish'].get('tickets')
        results['view'] = VIEW_2026
        results['table'] = PUBLISH_TABLE_2026
        logger.info(
            'PBI 2026 FAST done in %ss rows=%s tickets=%s',
            results['seconds'],
            results['rows'],
            results['tickets'],
        )
    except Exception as exc:
        logger.exception('PBI 2026 FAST failed')
        results['ok'] = False
        results['error'] = str(exc)
        results['seconds'] = round(time.perf_counter() - t0, 1)
    return results


def _materialize_dim_ticket_year(
    *,
    existing_tables: set[str],
    create_year: int,
    dim_ticket_table: str,
) -> dict[str, Any]:
    """Year-scoped DimTicket (process period first, then datasource union)."""
    from .ticket_analysis_new_pbi_workflow_all_fast import (
        _parse_group_id_sql,
        _parse_user_id_sql,
        _union_datasource_fast_sql,
    )
    from .ticket_analysis_new_relational import existing_storage_table

    proc = existing_storage_table('NF_SYS_PROCESS.csv') or 'tan_sftp_NF_SYS_PROCESS'
    union = _union_datasource_fast_sql(existing_tables=existing_tables)
    stg = f'{dim_ticket_table}_stg'
    _drop_if_exists(stg)
    participant_user = _parse_user_id_sql('p.PARTICIPANT')
    participant_group = _parse_group_id_sql('p.PARTICIPANT')
    creator_user = _parse_user_id_sql('p.CREATORID')
    y0 = int(create_year)

    sql = f"""
    WITH period AS (
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSID))) AS process_id,
            TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS create_time,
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
            {participant_user} AS participant_user_id,
            {participant_group} AS participant_group_id,
            {creator_user} AS creator_user_id,
            LTRIM(RTRIM(CONVERT(nvarchar(400), p.PARTICIPANT))) AS participant_raw,
            LTRIM(RTRIM(CONVERT(nvarchar(400), p.CREATORID))) AS creator_raw,
            NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS process_title
        FROM dbo.[{proc}] AS p WITH (NOLOCK)
        WHERE p.ORDERID LIKE N'MCI-%'
          AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) >= '{y0}-01-01'
          AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) < '{y0 + 1}-01-01'
    ),
    ds_raw AS (
        {union}
    ),
    ds AS (
        SELECT *
        FROM (
            SELECT
                dr.*,
                ROW_NUMBER() OVER (
                    PARTITION BY dr.process_id
                    ORDER BY
                        CASE WHEN NULLIF(dr.workflow_name, N'') IS NOT NULL THEN 0 ELSE 1 END,
                        CASE WHEN NULLIF(dr.title, N'') IS NOT NULL THEN 0 ELSE 1 END,
                        dr.ticket_type
                ) AS _rn
            FROM ds_raw AS dr
            INNER JOIN period AS pp ON pp.process_id = dr.process_id
            WHERE dr.ticket_id LIKE N'MCI-%'
              AND NULLIF(dr.process_id, N'') IS NOT NULL
        ) AS x
        WHERE x._rn = 1
    )
    SELECT
        ds.ticket_id,
        ds.process_id,
        COALESCE(NULLIF(ds.title, N''), pp.process_title, N'') AS title,
        ds.service_catalog,
        ds.workflow_name,
        ds.ticket_type,
        NULLIF(ds.project_name, N'') AS project_name,
        ds.source_table,
        pp.create_time,
        pp.finish_time,
        pp.current_status,
        pp.participant_user_id,
        pp.participant_group_id,
        pp.creator_user_id,
        pp.participant_raw,
        pp.creator_raw
    INTO dbo.[{stg}]
    FROM ds
    INNER JOIN period AS pp ON pp.process_id = ds.process_id
    OPTION (HASH JOIN);
    """
    t0 = time.perf_counter()
    _exec(sql, label=f'dim_ticket_{y0}')
    _exec(
        f'CREATE UNIQUE CLUSTERED INDEX IX_{stg}_pid ON dbo.[{stg}](process_id);',
        label=f'dim_ticket_{y0}_ix',
    )
    _swap_stg_to_live(stg, dim_ticket_table)
    return {'ok': True, 'seconds': round(time.perf_counter() - t0, 1), 'table': dim_ticket_table}


def _materialize_fact_year(*, dim_ticket_table: str, fact_table: str) -> dict[str, Any]:
    from .ticket_analysis_new_pbi_workflow_all_fast import (
        _parse_group_id_sql,
        _parse_user_id_sql,
    )
    from .ticket_analysis_new_relational import existing_storage_table

    rec = existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or 'tan_sftp_NF_SYS_PROCESS_RECORD'
    stg = f'{fact_table}_stg'
    _drop_if_exists(stg)
    assign_user = _parse_user_id_sql('r.ASSIGNTO')
    assign_group = _parse_group_id_sql('r.ASSIGNTO')
    sql = f"""
    WITH steps AS (
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), r.PROCESSID))) AS process_id,
            TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS end_time,
            NULLIF(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS action,
            NULLIF(LTRIM(RTRIM(r.WORKITEMNAME)), N'') AS phase_raw,
            NULLIF(LTRIM(RTRIM(r.BUSINESSSTATUS)), N'') AS step_status,
            NULLIF(LTRIM(RTRIM(r.NEXTSTEP)), N'') AS next_phase,
            NULLIF(LTRIM(RTRIM(r.ASSIGNTO)), N'') AS assign_to_raw,
            {assign_user} AS assign_user_id,
            {assign_group} AS assign_group_id,
            NULLIF(LTRIM(RTRIM(r.MEMO)), N'') AS memo,
            NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS operator_name,
            NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.OPERATORID))), N'') AS operator_id,
            TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(40), r._csv_ID))), N'')) AS record_id,
            ROW_NUMBER() OVER (
                PARTITION BY r.PROCESSID
                ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')),
                         TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(40), r._csv_ID))), N''))
            ) AS step_no,
            ROW_NUMBER() OVER (
                PARTITION BY r.PROCESSID
                ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                         TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(40), r._csv_ID))), N'')) DESC
            ) AS step_rev,
            LAG(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
                PARTITION BY r.PROCESSID
                ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')),
                         TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(40), r._csv_ID))), N''))
            ) AS prev_end_time,
            MAX(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
                PARTITION BY r.PROCESSID
            ) AS last_step_time
        FROM dbo.[{rec}] AS r WITH (NOLOCK)
        INNER JOIN dbo.[{dim_ticket_table}] AS t WITH (NOLOCK)
            ON t.process_id = LTRIM(RTRIM(CONVERT(nvarchar(80), r.PROCESSID)))
        WHERE r.PROCESSID IS NOT NULL AND LTRIM(RTRIM(r.PROCESSID)) <> N''
    )
    SELECT
        s.*,
        CASE WHEN s.step_no = 2 THEN s.operator_name END AS manager_candidate
    INTO dbo.[{stg}]
    FROM steps AS s
    OPTION (HASH JOIN);
    """
    t0 = time.perf_counter()
    _exec(sql, label='fact_2026')
    _exec(
        f'CREATE CLUSTERED INDEX IX_{stg}_pid_step ON dbo.[{stg}](process_id, step_no);',
        label='fact_2026_ix',
    )
    _swap_stg_to_live(stg, fact_table)
    return {'ok': True, 'seconds': round(time.perf_counter() - t0, 1), 'table': fact_table}
