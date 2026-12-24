"""
FAST materialize for VW_TAN_PBI_WORKFLOW_STEPS_ALL (Fact/Dim, no Jalali).

Why the old ALL_SFTP script is slow
-----------------------------------
- 5× OUTER APPLY dbo.tan_shamsi per step row
- Per-row OUTER APPLY TOP 1 to FORMCONF_OPTIONS for Workflow Name
- Per-row OUTER APPLY name lookups with non-sargable CASE/LEFT expressions
- Process table re-joined inside every datasource UNION branch

This path
---------
1) Dims: user / group / operator / formconf  (seconds)
2) DimTicket header from datasources + process   (hash joins)
3) FactWorkflowStep from PROCESS_RECORD windows
4) Denormalized swap table for Power BI Import
5) Thin views ALL + CURRENT

No Jalali/Shamsi columns. All Ticket Types from active tan_sftp_TBL_WF*_DATASOURCE.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from .ticket_analysis_new_combined_sql import (
    _qident,
    _sql_table,
    discover_existing_tan_sftp_tables,
)
from .ticket_analysis_new_relational import existing_storage_table


def _connection():
    """Same SQL catalog as tan_sftp_* upserts (dest DB or app default)."""
    try:
        from .ticket_analysis_new_dest_db import get_tan_data_connection

        return get_tan_data_connection()
    except Exception:
        from django.db import connection as django_connection

        return django_connection
from .ticket_analysis_new_type_views import (
    NR_DEFAULT_POLICY_COLUMN,
    TICKET_TYPE_META,
    WORKFLOW_OPTION_COLUMN,
    _active_datasource_specs,
    _datasource_ticket_id_sql,
    _form_option_table,
    _physical_column,
    _project_expr,
    _title_expr,
)

logger = logging.getLogger(__name__)

FACT_TABLE = 'tan_fact_workflow_step'
DIM_TICKET = 'tan_dim_ticket'
DIM_USER = '_dim_tan_um_user'
DIM_GROUP = '_dim_tan_um_group'
DIM_OPERATOR = '_dim_tan_operator'
DIM_FORMCONF = '_dim_tan_formconf'
PUBLISH_TABLE = 'tan_pbi_workflow_steps_all'
VIEW_ALL = 'VW_TAN_PBI_WORKFLOW_STEPS_ALL'
VIEW_CURRENT = 'VW_TAN_PBI_WORKFLOW_STEPS_CURRENT'

# Lean 2026 slice (image columns, no Jalali) — preferred for ops speed
FACT_TABLE_2026 = 'tan_fact_workflow_step_2026'
DIM_TICKET_2026 = 'tan_dim_ticket_2026'
PUBLISH_TABLE_2026 = 'tan_pbi_workflow_steps_2026'
VIEW_2026 = 'VW_TAN_PBI_WORKFLOW_STEPS_2026'


def _safe(name: str) -> str:
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or ''):
        raise ValueError(f'Unsafe SQL identifier: {name!r}')
    return name


def _exec(sql: str, *, label: str = '') -> None:
    t0 = time.perf_counter()
    with _connection().cursor() as cur:
        cur.execute(sql)
    elapsed = time.perf_counter() - t0
    msg = f'PBI ALL FAST {label}: {elapsed:.1f}s' if label else f'PBI ALL FAST step: {elapsed:.1f}s'
    logger.info(msg)
    print(msg)


def _drop_if_exists(name: str, kind: str = 'U') -> None:
    """Best-effort drop — never fail if missing or briefly raced by another session."""
    safe = _safe(name)
    obj = 'VIEW' if kind == 'V' else 'TABLE'
    with _connection().cursor() as cur:
        cur.execute(
            f"""
            BEGIN TRY
                DROP {obj} dbo.[{safe}];
            END TRY
            BEGIN CATCH
                -- 3701 = does not exist (or raced away). Other errors rethrow.
                IF ERROR_NUMBER() <> 3701
                BEGIN
                    THROW;
                END
            END CATCH
            """
        )


def _swap_stg_to_live(stg: str, live: str) -> None:
    """Publish swap: live -> __old (if present), stg -> live, drop __old."""
    stg_s, live_s = _safe(stg), _safe(live)
    old = f'{live_s}__old'
    _drop_if_exists(old)
    with _connection().cursor() as cur:
        cur.execute(
            f"""
            BEGIN TRY
                IF OBJECT_ID(N'dbo.{live_s}', N'U') IS NOT NULL
                    EXEC sys.sp_rename N'dbo.{live_s}', N'{old}';
            END TRY
            BEGIN CATCH
                -- 15248/15335 = rename source missing / invalid; 3701 = gone
                IF ERROR_NUMBER() NOT IN (15248, 15335, 3701)
                BEGIN
                    THROW;
                END
            END CATCH
            """
        )
        cur.execute(f"EXEC sys.sp_rename N'dbo.{stg_s}', N'{live_s}';")
    _drop_if_exists(old)


def _object_exists(name: str, kind: str = 'U') -> bool:
    with _connection().cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
        row = cur.fetchone()
    return bool(row and row[0])


def print_tan_sql_target() -> dict[str, Any]:
    """Print server/db/login used for PBI materialize (compare with SSMS)."""
    conn = _connection()
    conn.ensure_connection()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                @@SERVERNAME AS server_name,
                DB_NAME() AS database_name,
                SUSER_SNAME() AS login_name,
                ORIGINAL_LOGIN() AS original_login,
                SCHEMA_NAME() AS default_schema
            """
        )
        row = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*) FROM sys.tables t
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo'
            """
        )
        table_count = cur.fetchone()[0]
        cur.execute(
            """
            SELECT COUNT(*) FROM sys.views v
            INNER JOIN sys.schemas s ON s.schema_id = v.schema_id
            WHERE s.name = N'dbo'
            """
        )
        view_count = cur.fetchone()[0]
        cur.execute(
            """
            SELECT TOP (15) t.name
            FROM sys.tables t
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name LIKE N'tan_%'
            ORDER BY t.name
            """
        )
        tan_samples = [r[0] for r in cur.fetchall()]
    info = {
        'server': row[0],
        'database': row[1],
        'login': row[2],
        'original_login': row[3],
        'default_schema': row[4],
        'dbo_table_count': int(table_count or 0),
        'dbo_view_count': int(view_count or 0),
        'tan_table_samples': tan_samples,
        'alias': getattr(conn, 'alias', 'default'),
    }
    print(
        f"TAN SQL target: alias={info['alias']} "
        f"server={info['server']} database={info['database']} "
        f"login={info['login']} dbo.tables={info['dbo_table_count']} "
        f"dbo.views={info['dbo_view_count']}"
    )
    if tan_samples:
        print('  sample tan_* tables: ' + ', '.join(tan_samples[:8]))
    else:
        print('  WARNING: no dbo.tan_* tables visible on this connection')
    return info


def _parse_user_id_sql(token_expr: str) -> str:
    """Extract bare user id from user:XXXX or bare digits; NULL for group:."""
    t = token_expr
    return f"""
CASE
    WHEN {t} IS NULL OR LTRIM(RTRIM(CONVERT(nvarchar(400), {t}))) = N'' THEN NULL
    WHEN LOWER(LEFT(LTRIM({t}), 6)) = N'group:' THEN NULL
    WHEN LOWER(LEFT(LTRIM({t}), 5)) = N'user:'
        THEN REPLACE(SUBSTRING(LTRIM({t}), 6, 80), N';', N'')
    ELSE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), {t}))), N'')
END
""".strip()


def _parse_group_id_sql(token_expr: str) -> str:
    t = token_expr
    return f"""
CASE
    WHEN {t} IS NULL OR LTRIM(RTRIM(CONVERT(nvarchar(400), {t}))) = N'' THEN NULL
    WHEN LOWER(LEFT(LTRIM({t}), 6)) = N'group:'
        THEN REPLACE(SUBSTRING(LTRIM({t}), 7, 80), N';', N'')
    ELSE NULL
END
""".strip()


def _union_datasource_fast_sql(*, existing_tables: set[str]) -> str:
    """Datasource UNION using LEFT JOIN to _dim_tan_formconf (no per-row APPLY)."""
    branches: list[str] = []
    form_table = DIM_FORMCONF
    specs = _active_datasource_specs(existing_tables=existing_tables)
    for stem, ticket_type, title_cols in specs:
        table = existing_storage_table(f'{stem}.csv') or _sql_table(f'{stem}.csv')
        if table not in existing_tables:
            continue
        catalog, _ = TICKET_TYPE_META.get(ticket_type, (f'{ticket_type} Requests', ticket_type))
        t = _qident(table)
        ticket_id_sql = _datasource_ticket_id_sql(table)
        # Title without process join — process title applied later via DimTicket.
        title_expr = _title_expr(title_cols, join_process=False, datasource_table=table)
        project_expr = _project_expr(stem, table=table)

        primary_logical = WORKFLOW_OPTION_COLUMN.get(ticket_type, '')
        primary = _physical_column(table, primary_logical) if primary_logical else ''
        joins = ''
        if primary:
            joins += f"""
            LEFT JOIN dbo.[{form_table}] AS wf_type WITH (NOLOCK)
                ON wf_type.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(primary)})))
            """
            workflow_expr = 'wf_type.option_label'
            if ticket_type == 'NR':
                policy_col = _physical_column(table, NR_DEFAULT_POLICY_COLUMN)
                if policy_col:
                    joins += f"""
            LEFT JOIN dbo.[{form_table}] AS wf_policy WITH (NOLOCK)
                ON wf_policy.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(policy_col)})))
                    """
                    workflow_expr = (
                        "COALESCE(wf_type.option_label, "
                        "CASE WHEN wf_policy.option_label = N'Default Policy' "
                        "THEN wf_policy.option_label END)"
                    )
        else:
            workflow_expr = 'CAST(NULL AS nvarchar(200))'

        branches.append(
            f"""
            SELECT
                N'{ticket_type}' AS ticket_type,
                LTRIM(RTRIM(CONVERT(nvarchar(80), d.PROCESSID))) AS process_id,
                CONVERT(nvarchar(128), {ticket_id_sql}) AS ticket_id,
                CONVERT(nvarchar(900), {title_expr}) AS title,
                CONVERT(nvarchar(512), {project_expr}) AS project_name,
                N'{catalog}' AS service_catalog,
                CONVERT(nvarchar(200), {workflow_expr}) AS workflow_name,
                N'{stem}' AS source_table
            FROM dbo.{t} AS d WITH (NOLOCK)
            {joins}
            WHERE {ticket_id_sql} LIKE N'MCI-%'
            """.strip()
        )
    if not branches:
        return (
            "SELECT CAST(NULL AS nvarchar(32)) AS ticket_type, "
            "CAST(NULL AS nvarchar(80)) AS process_id, "
            "CAST(NULL AS nvarchar(128)) AS ticket_id, "
            "CAST(NULL AS nvarchar(900)) AS title, "
            "CAST(NULL AS nvarchar(512)) AS project_name, "
            "CAST(NULL AS nvarchar(128)) AS service_catalog, "
            "CAST(NULL AS nvarchar(200)) AS workflow_name, "
            "CAST(NULL AS nvarchar(128)) AS source_table "
            "WHERE 1 = 0"
        )
    return '\nUNION ALL\n'.join(branches)


def _ensure_formconf_index() -> None:
    table = _form_option_table()
    with _connection().cursor() as cur:
        cur.execute(
            f"""
            IF COL_LENGTH(N'dbo.{table}', N'_csv_ID') IS NOT NULL
               AND NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{table}')
                      AND name = N'IX_tan_formconf_csv_id'
               )
            BEGIN
                BEGIN TRY
                    CREATE NONCLUSTERED INDEX IX_tan_formconf_csv_id
                        ON dbo.[{table}] ([_csv_ID])
                        INCLUDE ([OPTIONLABEL], [tan_row_id]);
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def materialize_dims() -> dict[str, Any]:
    _ensure_formconf_index()
    t0 = time.perf_counter()
    user_tbl = existing_storage_table('TBL_UM_USER.csv') or 'tan_sftp_TBL_UM_USER'
    group_tbl = existing_storage_table('TBL_UM_GROUP.csv') or 'tan_sftp_TBL_UM_GROUP'
    rec_tbl = existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or 'tan_sftp_NF_SYS_PROCESS_RECORD'
    form_tbl = _form_option_table()

    _drop_if_exists(f'{DIM_USER}_stg')
    _drop_if_exists(f'{DIM_GROUP}_stg')
    _drop_if_exists(f'{DIM_OPERATOR}_stg')
    _drop_if_exists(f'{DIM_FORMCONF}_stg')

    _exec(
        f"""
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))) AS USER_ID,
            MAX(NULLIF(LTRIM(RTRIM(FULLNAME)), N'')) AS FULLNAME,
            MAX(NULLIF(LTRIM(RTRIM(USERNAME)), N'')) AS USERNAME
        INTO dbo.[{DIM_USER}_stg]
        FROM dbo.[{user_tbl}] WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))), N'') IS NOT NULL
        GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID)));
        CREATE UNIQUE CLUSTERED INDEX IX_{DIM_USER}_stg ON dbo.[{DIM_USER}_stg](USER_ID);
        """,
        label='dim_user',
    )
    _exec(
        f"""
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))) AS GROUP_ID,
            MAX(COALESCE(
                NULLIF(LTRIM(RTRIM(GROUP_NAME)), N''),
                NULLIF(LTRIM(RTRIM(FULLNAME)), N'')
            )) AS GROUP_NAME
        INTO dbo.[{DIM_GROUP}_stg]
        FROM dbo.[{group_tbl}] WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))), N'') IS NOT NULL
        GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID)));
        CREATE UNIQUE CLUSTERED INDEX IX_{DIM_GROUP}_stg ON dbo.[{DIM_GROUP}_stg](GROUP_ID);
        """,
        label='dim_group',
    )
    _exec(
        f"""
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID))) AS OPERATORID,
            MAX(NULLIF(LTRIM(RTRIM(OPERATORNAME)), N'')) AS OPERATORNAME
        INTO dbo.[{DIM_OPERATOR}_stg]
        FROM dbo.[{rec_tbl}] WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID))), N'') IS NOT NULL
          AND NULLIF(LTRIM(RTRIM(OPERATORNAME)), N'') IS NOT NULL
        GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), OPERATORID)));
        CREATE UNIQUE CLUSTERED INDEX IX_{DIM_OPERATOR}_stg ON dbo.[{DIM_OPERATOR}_stg](OPERATORID);
        """,
        label='dim_operator',
    )
    _exec(
        f"""
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID))) AS option_id,
            MAX(NULLIF(NULLIF(LTRIM(RTRIM(OPTIONLABEL)), N''), N'None')) AS option_label
        INTO dbo.[{DIM_FORMCONF}_stg]
        FROM dbo.[{form_tbl}] WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID))), N'') IS NOT NULL
        GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), _csv_ID)));
        CREATE UNIQUE CLUSTERED INDEX IX_{DIM_FORMCONF}_stg ON dbo.[{DIM_FORMCONF}_stg](option_id);
        """,
        label='dim_formconf',
    )

    for live, stg in (
        (DIM_USER, f'{DIM_USER}_stg'),
        (DIM_GROUP, f'{DIM_GROUP}_stg'),
        (DIM_OPERATOR, f'{DIM_OPERATOR}_stg'),
        (DIM_FORMCONF, f'{DIM_FORMCONF}_stg'),
    ):
        t_swap = time.perf_counter()
        _swap_stg_to_live(stg, live)
        print(f'PBI ALL FAST rename_{live}: {time.perf_counter() - t_swap:.1f}s')

    return {'ok': True, 'seconds': round(time.perf_counter() - t0, 1)}


def materialize_dim_ticket(*, existing_tables: set[str] | None = None) -> dict[str, Any]:
    tables = existing_tables or discover_existing_tan_sftp_tables()
    proc = existing_storage_table('NF_SYS_PROCESS.csv') or 'tan_sftp_NF_SYS_PROCESS'
    union = _union_datasource_fast_sql(existing_tables=tables)
    stg = f'{DIM_TICKET}_stg'
    _drop_if_exists(stg)

    participant_user = _parse_user_id_sql('p.PARTICIPANT')
    participant_group = _parse_group_id_sql('p.PARTICIPANT')
    creator_user = _parse_user_id_sql('p.CREATORID')

    sql = f"""
    WITH ds_raw AS (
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
            WHERE dr.ticket_id LIKE N'MCI-%'
              AND NULLIF(dr.process_id, N'') IS NOT NULL
        ) AS x
        WHERE x._rn = 1
    )
    SELECT
        CONVERT(nvarchar(128), ds.ticket_id) AS ticket_id,
        CONVERT(nvarchar(80), ds.process_id) AS process_id,
        CONVERT(
            nvarchar(900),
            COALESCE(
                NULLIF(ds.title, N''),
                NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(900), p.TITLE))), N''),
                N''
            )
        ) AS title,
        CONVERT(nvarchar(128), ds.service_catalog) AS service_catalog,
        CONVERT(nvarchar(200), ds.workflow_name) AS workflow_name,
        CONVERT(nvarchar(32), ds.ticket_type) AS ticket_type,
        CONVERT(nvarchar(512), NULLIF(ds.project_name, N'')) AS project_name,
        CONVERT(nvarchar(128), ds.source_table) AS source_table,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS create_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS)))) IN (
                N'completed', N'complete', N'closed', N'done'
            )
                THEN TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N''))
            ELSE NULL
        END AS finish_time,
        CONVERT(nvarchar(40), CASE
            WHEN LOWER(LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS)))) IN (
                N'completed', N'complete', N'closed', N'done'
            )
                THEN N'Completed'
            WHEN LOWER(LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS)))) IN (
                N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
            ) THEN N'Aborted'
            ELSE N'Running'
        END) AS current_status,
        CONVERT(nvarchar(80), {participant_user}) AS participant_user_id,
        CONVERT(nvarchar(80), {participant_group}) AS participant_group_id,
        CONVERT(nvarchar(80), {creator_user}) AS creator_user_id,
        LTRIM(RTRIM(CONVERT(nvarchar(400), p.PARTICIPANT))) AS participant_raw,
        LTRIM(RTRIM(CONVERT(nvarchar(400), p.CREATORID))) AS creator_raw
    INTO dbo.[{stg}]
    FROM ds
    INNER JOIN dbo.[{proc}] AS p WITH (NOLOCK)
        ON CONVERT(nvarchar(80), p.PROCESSID) = ds.process_id
    WHERE TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) IS NOT NULL
      AND CONVERT(nvarchar(128), p.ORDERID) LIKE N'MCI-%'
    OPTION (HASH JOIN);
    """
    t0 = time.perf_counter()
    _exec(sql, label='dim_ticket_select_into')
    # One DDL per execute — pyodbc/Django does not reliably run multi-statement batches.
    _exec(
        f'CREATE UNIQUE CLUSTERED INDEX IX_{stg}_pid ON dbo.[{stg}](process_id)',
        label='dim_ticket_ix_pid',
    )
    _exec(
        f'CREATE NONCLUSTERED INDEX IX_{stg}_ticket ON dbo.[{stg}](ticket_id)',
        label='dim_ticket_ix_ticket',
    )
    _swap_stg_to_live(stg, DIM_TICKET)
    print(f'PBI ALL FAST dim_ticket_rename: {time.perf_counter() - t0:.1f}s cumulative stage')
    return {'ok': True, 'seconds': round(time.perf_counter() - t0, 1)}


def materialize_fact_steps() -> dict[str, Any]:
    rec = existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or 'tan_sftp_NF_SYS_PROCESS_RECORD'
    stg = f'{FACT_TABLE}_stg'
    _drop_if_exists(stg)
    assign_user = _parse_user_id_sql('r.ASSIGNTO')
    assign_group = _parse_group_id_sql('r.ASSIGNTO')

    sql = f"""
    WITH steps AS (
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), r.PROCESSID))) AS process_id,
            TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS end_time,
            CONVERT(nvarchar(200), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), r.PERFORMMETHOD))), N'')) AS action,
            CONVERT(nvarchar(200), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), r.WORKITEMNAME))), N'')) AS phase_raw,
            CONVERT(nvarchar(200), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), r.BUSINESSSTATUS))), N'')) AS step_status,
            CONVERT(nvarchar(200), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), r.NEXTSTEP))), N'')) AS next_phase,
            CONVERT(nvarchar(400), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), r.ASSIGNTO))), N'')) AS assign_to_raw,
            CONVERT(nvarchar(80), {assign_user}) AS assign_user_id,
            CONVERT(nvarchar(80), {assign_group}) AS assign_group_id,
            CONVERT(nvarchar(max), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), r.MEMO))), N'')) AS memo,
            CONVERT(nvarchar(400), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), r.OPERATORNAME))), N'')) AS operator_name,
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
        INNER JOIN dbo.[{DIM_TICKET}] AS t WITH (NOLOCK)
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
    _exec(sql, label='fact_steps_select_into')
    _exec(
        f'CREATE CLUSTERED INDEX IX_{stg}_pid_step ON dbo.[{stg}](process_id, step_no)',
        label='fact_steps_ix_pid',
    )
    _exec(
        f'CREATE NONCLUSTERED INDEX IX_{stg}_rev ON dbo.[{stg}](process_id, step_rev)',
        label='fact_steps_ix_rev',
    )
    _swap_stg_to_live(stg, FACT_TABLE)
    return {'ok': True, 'seconds': round(time.perf_counter() - t0, 1)}


def publish_denormalized_table() -> dict[str, Any]:
    """Build Power-BI-ready flat table (exact display columns, no Jalali)."""
    stg = f'{PUBLISH_TABLE}_stg'
    _drop_if_exists(stg)
    t0 = time.perf_counter()
    # Optional dims — missing objects must not break publish on lean ops DBs.
    has_wi = _object_exists('PBI_WorkitemName', 'U')
    has_desc = _object_exists('tan_ticket_descriptions_live', 'U')
    phase_expr = (
        'COALESCE(ph.[StepName], NULLIF(LTRIM(RTRIM(s.phase_raw)), N\'\'), s.action)'
        if has_wi
        else 'COALESCE(NULLIF(LTRIM(RTRIM(s.phase_raw)), N\'\'), s.action)'
    )
    next_expr = (
        'COALESCE(nx.[StepName], NULLIF(LTRIM(RTRIM(s.next_phase)), N\'\'))'
        if has_wi
        else 'NULLIF(LTRIM(RTRIM(s.next_phase)), N\'\')'
    )
    status_expr = (
        'COALESCE(st.[StepName], NULLIF(LTRIM(RTRIM(s.step_status)), N\'\'), s.action)'
        if has_wi
        else 'COALESCE(NULLIF(LTRIM(RTRIM(s.step_status)), N\'\'), s.action)'
    )
    desc_select = 'desc_live.[description] AS [Description],' if has_desc else 'CAST(NULL AS nvarchar(max)) AS [Description],'
    wi_joins = ''
    if has_wi:
        wi_joins = f"""
    LEFT JOIN dbo.[PBI_WorkitemName] AS ph WITH (NOLOCK)
        ON ph.[StepId] = CONVERT(nvarchar(80), s.phase_raw)
    LEFT JOIN dbo.[PBI_WorkitemName] AS nx WITH (NOLOCK)
        ON nx.[StepId] = CONVERT(nvarchar(80), s.next_phase)
    LEFT JOIN dbo.[PBI_WorkitemName] AS st WITH (NOLOCK)
        ON st.[StepId] = CONVERT(nvarchar(80), s.step_status)
        """
    desc_join = ''
    if has_desc:
        desc_join = f"""
    LEFT JOIN dbo.[tan_ticket_descriptions_live] AS desc_live WITH (NOLOCK)
        ON desc_live.[process_id] = t.process_id
        """

    sql = f"""
    SELECT
        CONVERT(nvarchar(128), t.ticket_id) AS [Ticket ID],
        CONVERT(nvarchar(80), t.process_id) AS [PROCESSID],
        CASE
            WHEN NULLIF(t.process_id, N'') IS NULL THEN NULL
            ELSE CONCAT(
                N'https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId=',
                t.process_id,
                N'&isAuto='
            )
        END AS [OpenInSDM],
        CONVERT(nvarchar(900), t.title) AS [Title],
        {desc_select}
        CONVERT(nvarchar(128), t.service_catalog) AS [Service Catalog],
        CONVERT(nvarchar(200), t.workflow_name) AS [Workflow Name],
        CONVERT(nvarchar(32), t.ticket_type) AS [Ticket Type],
        CONVERT(nvarchar(512), t.project_name) AS [Project Name],
        t.create_time AS [Create Time],
        YEAR(t.create_time) AS [Create Year],
        (YEAR(t.create_time) - CASE WHEN YEAR(t.create_time) % 2 = 0 THEN 1 ELSE 0 END)
            AS [Create Period Start Year],
        CONVERT(nvarchar(16), CONCAT(
            CONVERT(nvarchar(4), YEAR(t.create_time) - CASE WHEN YEAR(t.create_time) % 2 = 0 THEN 1 ELSE 0 END),
            N'-',
            CONVERT(nvarchar(4), YEAR(t.create_time) - CASE WHEN YEAR(t.create_time) % 2 = 0 THEN 1 ELSE 0 END + 1)
        )) AS [Create Period],
        CONVERT(nvarchar(40), t.current_status) AS [Current Status],
        CONVERT(nvarchar(400), COALESCE(cur_g.GROUP_NAME, cur_u.FULLNAME, cur_u.USERNAME, cur_o.OPERATORNAME, t.participant_raw))
            AS [Current Assignee],
        CONVERT(nvarchar(400), COALESCE(cre_u.FULLNAME, cre_u.USERNAME, cre_o.OPERATORNAME, t.creator_raw)) AS [Creator],
        CONVERT(nvarchar(200), s.action) AS [Action],
        CONVERT(nvarchar(400), {phase_expr}) AS [Phase],
        CONVERT(nvarchar(400), {status_expr}) AS [Status],
        CONVERT(nvarchar(400), {next_expr}) AS [Next Phase],
        CONVERT(nvarchar(400), COALESCE(asg_g.GROUP_NAME, asg_u.FULLNAME, asg_u.USERNAME, asg_o.OPERATORNAME, s.assign_to_raw))
            AS [Assign To],
        CONVERT(nvarchar(400), s.operator_name) AS [Operator],
        CONVERT(nvarchar(80), s.operator_id) AS [Operator ID],
        CONVERT(nvarchar(400), COALESCE(CONVERT(nvarchar(400), s.step_status), CONVERT(nvarchar(200), s.action))) AS [Running Activity],
        CONVERT(nvarchar(max), s.memo) AS [Step Memo],
        CONVERT(nvarchar(400), mgr.manager) AS [Manager],
        CASE WHEN s.step_no = 1 THEN t.create_time ELSE s.prev_end_time END AS [Start Time],
        s.end_time AS [End Time],
        s.last_step_time AS [Last Step Time],
        CASE WHEN s.step_rev = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
        /* Completed: last action / process end. Running: zero-date (1900-01-01). */
        CASE
            WHEN t.current_status = N'Running' THEN CAST('19000101' AS datetime2)
            ELSE COALESCE(t.finish_time, s.last_step_time)
        END AS [Finish Time],
        DATEDIFF_BIG(
            SECOND,
            CASE WHEN s.step_no = 1 THEN t.create_time ELSE s.prev_end_time END,
            CASE
                WHEN s.step_rev = 1 AND t.current_status = N'Running' THEN SYSDATETIME()
                ELSE COALESCE(s.end_time, SYSDATETIME())
            END
        ) AS [Step Age],
        /* Spec: for Running tickets = now − time entered this box (current step only). */
        CASE
            WHEN t.current_status = N'Running' AND s.step_rev = 1 THEN
                DATEDIFF_BIG(
                    SECOND,
                    CASE WHEN s.step_no = 1 THEN t.create_time ELSE s.prev_end_time END,
                    SYSDATETIME()
                )
            ELSE CAST(NULL AS bigint)
        END AS [Step Age (Running)],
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
    FROM dbo.[{FACT_TABLE}] AS s WITH (NOLOCK)
    INNER JOIN dbo.[{DIM_TICKET}] AS t WITH (NOLOCK)
        ON t.process_id = s.process_id
    LEFT JOIN (
        SELECT process_id, MAX(manager_candidate) AS manager
        FROM dbo.[{FACT_TABLE}] WITH (NOLOCK)
        WHERE step_no = 2 AND manager_candidate IS NOT NULL
        GROUP BY process_id
    ) AS mgr ON mgr.process_id = s.process_id
    LEFT JOIN dbo.[{DIM_USER}] AS cur_u WITH (NOLOCK)
        ON cur_u.USER_ID = t.participant_user_id
    LEFT JOIN dbo.[{DIM_GROUP}] AS cur_g WITH (NOLOCK)
        ON cur_g.GROUP_ID = t.participant_group_id
    LEFT JOIN dbo.[{DIM_OPERATOR}] AS cur_o WITH (NOLOCK)
        ON cur_o.OPERATORID = t.participant_user_id
    LEFT JOIN dbo.[{DIM_USER}] AS cre_u WITH (NOLOCK)
        ON cre_u.USER_ID = t.creator_user_id
    LEFT JOIN dbo.[{DIM_OPERATOR}] AS cre_o WITH (NOLOCK)
        ON cre_o.OPERATORID = t.creator_user_id
    LEFT JOIN dbo.[{DIM_USER}] AS asg_u WITH (NOLOCK)
        ON asg_u.USER_ID = s.assign_user_id
    LEFT JOIN dbo.[{DIM_GROUP}] AS asg_g WITH (NOLOCK)
        ON asg_g.GROUP_ID = s.assign_group_id
    LEFT JOIN dbo.[{DIM_OPERATOR}] AS asg_o WITH (NOLOCK)
        ON asg_o.OPERATORID = s.assign_user_id
    {wi_joins}
    {desc_join}
    OPTION (HASH JOIN);
    """
    _exec(sql, label='publish_select_into')
    _exec(
        f"""
        CREATE CLUSTERED INDEX IX_{stg}_create
            ON dbo.[{stg}] ([Create Time], [Ticket ID])
            WITH (DATA_COMPRESSION = PAGE)
        """,
        label='publish_ix_create',
    )
    _exec(
        f"""
        CREATE NONCLUSTERED INDEX IX_{stg}_ticket
            ON dbo.[{stg}] ([Ticket ID])
            WITH (DATA_COMPRESSION = PAGE)
        """,
        label='publish_ix_ticket',
    )
    _exec(
        f"""
        CREATE NONCLUSTERED INDEX IX_{stg}_end
            ON dbo.[{stg}] ([End Time], [Ticket Type], [Action])
            INCLUDE ([Ticket ID], [Phase], [Assign To])
            WITH (DATA_COMPRESSION = PAGE)
        """,
        label='publish_ix_end',
    )

    _drop_if_exists(VIEW_ALL, 'V')
    _drop_if_exists(VIEW_CURRENT, 'V')
    _swap_stg_to_live(stg, PUBLISH_TABLE)

    _exec(
        f"""
        CREATE OR ALTER VIEW dbo.[{VIEW_ALL}]
        AS
        SELECT * FROM dbo.[{PUBLISH_TABLE}] WITH (NOLOCK);
        """,
        label='view_all',
    )
    _exec(
        f"""
        CREATE OR ALTER VIEW dbo.[{VIEW_CURRENT}]
        AS
        SELECT * FROM dbo.[{PUBLISH_TABLE}] WITH (NOLOCK);
        """,
        label='view_current',
    )

    with _connection().cursor() as cur:
        cur.execute(f'SELECT COUNT_BIG(*), COUNT(DISTINCT [Ticket ID]) FROM dbo.[{PUBLISH_TABLE}] WITH (NOLOCK)')
        rows, tickets = cur.fetchone()
    return {
        'ok': True,
        'seconds': round(time.perf_counter() - t0, 1),
        'rows': int(rows or 0),
        'tickets': int(tickets or 0),
    }


def deploy_pbi_workflow_steps_all_fast() -> dict[str, Any]:
    """Full pipeline for ops / management command."""
    from .ticket_analysis_new_datasource_registry import (
        REQUIRED_WF_DATASOURCE_STEMS,
        datasource_specs_for_deploy,
    )

    t0 = time.perf_counter()
    results: dict[str, Any] = {'ok': True, 'stages': {}}
    try:
        results['sql_target'] = print_tan_sql_target()
        results['stages']['dims'] = materialize_dims()
        tables = discover_existing_tan_sftp_tables()
        specs = datasource_specs_for_deploy(existing_tables=tables)
        used_stems = [s[0] for s in specs]
        missing_required = [
            stem for stem in REQUIRED_WF_DATASOURCE_STEMS
            if stem.upper() not in {s.upper() for s in used_stems}
        ]
        results['datasource_stems'] = used_stems
        results['datasource_count'] = len(used_stems)
        results['missing_required_stems'] = missing_required
        print(
            f'PBI ALL FAST datasources in union: {len(used_stems)} '
            f'(missing required on DB: {len(missing_required)})'
        )
        if missing_required:
            print('  missing: ' + ', '.join(missing_required[:12])
                  + (' …' if len(missing_required) > 12 else ''))
        results['stages']['dim_ticket'] = materialize_dim_ticket(existing_tables=tables)
        results['stages']['fact'] = materialize_fact_steps()
        results['stages']['publish'] = publish_denormalized_table()
        results['seconds'] = round(time.perf_counter() - t0, 1)
        results['rows'] = results['stages']['publish'].get('rows')
        results['tickets'] = results['stages']['publish'].get('tickets')
        results['view'] = VIEW_ALL
        results['table'] = PUBLISH_TABLE
        results['dim_ticket'] = DIM_TICKET
        results['fact'] = FACT_TABLE
        logger.info(
            'PBI ALL FAST done in %ss rows=%s tickets=%s datasources=%s',
            results['seconds'],
            results['rows'],
            results['tickets'],
            len(used_stems),
        )
    except Exception as exc:
        logger.exception('PBI ALL FAST failed')
        results['ok'] = False
        results['error'] = str(exc)
        results['seconds'] = round(time.perf_counter() - t0, 1)
    return results
