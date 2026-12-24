"""
SQL Server views: union WF datasource tables + workflow steps (Creator / Manager / CreateDate).

Targets dbo.tan_sftp_* tables populated by SFTP relational import.
"""
from __future__ import annotations

import logging

from django.db import connection

logger = logging.getLogger(__name__)

from services.models import TicketAnalysisNewSqlView
from services.ticket_analysis_new_import import SOURCE_ORDER
from services.ticket_analysis_new_relational import (
    _identity_column_names,
    _storage_candidates,
    dbo_table_column_map,
    effective_title_columns,
    existing_storage_table,
    list_wf_tan_storage_objects,
    resolve_sql_column_names,
    resolve_storage_table,
    table_prefix,
)
from services.ticket_analysis_new_datasource_registry import datasource_specs_for_deploy
from services.ticket_analysis_new_sql_views import deploy_view

CORE_SFTP_SOURCES = ('NF_SYS_PROCESS.csv', 'NF_SYS_PROCESS_RECORD.csv')

# Backward-compatible default (known TYPE_SOURCES only).
DATASOURCE_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = datasource_specs_for_deploy()


def _active_datasource_specs(*, existing_tables: set[str] | None) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    if existing_tables is None:
        return DATASOURCE_SPECS
    return datasource_specs_for_deploy(existing_tables=existing_tables)


def _qident(name: str) -> str:
    safe = (name or '').replace(']', ']]')
    return f'[{safe}]'


def _title_expr(
    cols: tuple[str, ...],
    *,
    join_process: bool,
    datasource_table: str = '',
) -> str:
    if datasource_table:
        cols = effective_title_columns(datasource_table, cols)
    parts = [f"NULLIF(LTRIM(RTRIM(d.{_qident(c)})), N'')" for c in cols]
    if join_process:
        parts.append("NULLIF(LTRIM(RTRIM(p.TITLE)), N'')")
    return f"COALESCE({', '.join(parts)}, N'')" if parts else "N''"


def _ticket_id_coalesce_sql(alias: str, table: str) -> str:
    """ORDERID / CUSTOMORDERID only when present on dbo.{table} (ops schema drift).

    Always nvarchar(128) — ops SDM columns are often nvarchar(max) and cannot be
    index keys (SQL Server error 1919).
    """
    colmap = dbo_table_column_map(table)
    parts: list[str] = []
    for key in ('orderid', 'customorderid'):
        if key in colmap:
            c = _qident(colmap[key])
            parts.append(
                f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(128), {alias}.{c}))), N'')"
            )
    if 'processid' in colmap:
        proc = _qident(colmap['processid'])
        parts.append(
            f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(128), {alias}.{proc}))), N'')"
        )
    if not parts:
        return (
            f"CONVERT(nvarchar(128), "
            f"LTRIM(RTRIM(CONVERT(nvarchar(128), {alias}.PROCESSID))))"
        )
    return f"CONVERT(nvarchar(128), COALESCE({', '.join(parts)}))"


def _datasource_ticket_id_sql(table: str) -> str:
    return _ticket_id_coalesce_sql('d', table)


def _record_table_name(*, existing_tables: set[str] | None) -> str:
    if existing_tables is not None:
        found = existing_storage_table('NF_SYS_PROCESS_RECORD.csv')
        if found:
            return found
    return _sql_table('NF_SYS_PROCESS_RECORD.csv')


def record_row_id_expr(alias: str, rec_table: str) -> str:
    """Stable step key from NF_SYS_PROCESS_RECORD (_csv_ID / tan_row_id; never legacy identity ID)."""
    colmap = dbo_table_column_map(rec_table)
    identity_keys = _identity_column_names(rec_table)
    if '_csv_id' in colmap:
        c = _qident(colmap['_csv_id'])
        return f"TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM({alias}.{c})), N''))"
    if 'tan_row_id' in colmap:
        c = _qident(colmap['tan_row_id'])
        return f"TRY_CONVERT(BIGINT, {alias}.{c})"
    id_phys = colmap.get('id')
    if id_phys and 'id' not in identity_keys:
        c = _qident(id_phys)
        return f"TRY_CONVERT(BIGINT, NULLIF(LTRIM(RTRIM({alias}.{c})), N''))"
    return 'CAST(NULL AS BIGINT)'


def record_step_order_parts(rec_table: str, alias: str = 'r') -> list[str]:
    """ORDER BY expressions for workflow steps (one item per sort key)."""
    colmap = dbo_table_column_map(rec_table)
    parts: list[str] = []
    if 'operatetime' in colmap:
        c = _qident(colmap['operatetime'])
        parts.append(
            f"TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM({alias}.{c})), N''))"
        )
    id_expr = record_row_id_expr(alias, rec_table)
    if id_expr != 'CAST(NULL AS BIGINT)':
        parts.append(id_expr)
    return parts


def record_step_order_sql(rec_table: str, alias: str = 'r') -> str:
    parts = record_step_order_parts(rec_table, alias)
    return ', '.join(parts) if parts else '1'


def record_step_order_desc_sql(rec_table: str, alias: str = 'r') -> str:
    parts = record_step_order_parts(rec_table, alias)
    if not parts:
        return '1'
    return ', '.join(f'{part} DESC' for part in parts)


def _workflow_row_order_sql(rec_table: str) -> str:
    return record_step_order_sql(rec_table, 'r')


_DISCOVER_TABLES_CACHE: tuple[float, set[str]] | None = None
_DISCOVER_TABLES_TTL = 300.0


def discover_existing_tan_sftp_tables() -> set[str]:
    """Relational SFTP tables on dbo (tan_sftp_* or native TBL_WF* / NF_SYS_* names)."""
    import time

    global _DISCOVER_TABLES_CACHE
    if connection.vendor != 'microsoft':
        return set()
    now = time.time()
    if _DISCOVER_TABLES_CACHE and (now - _DISCOVER_TABLES_CACHE[0]) < _DISCOVER_TABLES_TTL:
        return set(_DISCOVER_TABLES_CACHE[1])
    found: set[str] = set()
    # Known core/lookup sources.
    for csv_name in SOURCE_ORDER:
        table = existing_storage_table(csv_name)
        if table:
            found.add(table)
    # Dynamic datasource exports (DR, PMP, ZBX, and future types) must not be
    # limited by SOURCE_ORDER. Query the WF catalog directly.
    prefix = table_prefix()
    prefixed_like = f'{prefix}TBL_WF%_DATASOURCE' if prefix else 'TBL_WF%_DATASOURCE'
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT o.name
            FROM sys.objects o
            INNER JOIN sys.schemas s ON s.schema_id = o.schema_id
            WHERE s.name = N'dbo'
              AND o.type IN (N'U', N'V', N'SN')
              AND (
                    o.name LIKE %s
                    OR o.name LIKE N'TBL_WF%%_DATASOURCE'
              )
            ORDER BY o.name
            """,
            [prefixed_like],
        )
        found.update(str(row[0]) for row in cur.fetchall())
    _DISCOVER_TABLES_CACHE = (now, set(found))
    return found


def _sql_table(source_csv: str) -> str:
    return resolve_storage_table(source_csv)


def deploy_prerequisites_report(*, existing: set[str] | None = None) -> dict[str, list[str]]:
    existing = existing if existing is not None else discover_existing_tan_sftp_tables()
    missing_core = sorted(
        csv_name for csv_name in CORE_SFTP_SOURCES if existing_storage_table(csv_name) is None
    )
    present_ds: list[str] = []
    missing_ds: list[str] = []
    for stem, _, _ in _active_datasource_specs(existing_tables=existing):
        csv_name = f'{stem}.csv'
        resolved = existing_storage_table(csv_name)
        if resolved:
            present_ds.append(resolved)
        else:
            missing_ds.append(_storage_candidates(csv_name)[0])
    proc_table = existing_storage_table('NF_SYS_PROCESS.csv')
    process_fallback = bool(proc_table) and not present_ds
    return {
        'missing_core': missing_core,
        'present_datasource': sorted(present_ds),
        'missing_datasource': sorted(missing_ds),
        'existing_count': len(existing),
        'process_fallback': process_fallback,
        'process_table': proc_table or '',
    }


def _union_datasource_sql(*, existing_tables: set[str] | None = None) -> str:
    """
    Union WF datasource tables into one rowset.
    When existing_tables is set (deploy on SQL Server), skip tables not yet imported.
    When None (unit tests / definition preview), emit all branches.
    """
    branches: list[str] = []
    proc_table = (
        existing_storage_table('NF_SYS_PROCESS.csv')
        if existing_tables is not None
        else None
    ) or _sql_table('NF_SYS_PROCESS.csv')
    join_process = existing_tables is None or proc_table in existing_tables
    proc_join = (
        f'LEFT JOIN dbo.{_qident(proc_table)} AS p '
        f'ON LTRIM(RTRIM(p.PROCESSID)) = LTRIM(RTRIM(d.PROCESSID))'
        if join_process
        else ''
    )
    specs = _active_datasource_specs(existing_tables=existing_tables)
    for stem, ticket_type, title_cols in specs:
        table = _sql_table(f'{stem}.csv')
        resolved = existing_storage_table(f'{stem}.csv') if existing_tables is not None else table
        if existing_tables is not None:
            if not resolved or resolved not in existing_tables:
                continue
            table = resolved
        t = _qident(table)
        ticket_id_sql = _datasource_ticket_id_sql(table)
        title_expr = _title_expr(
            title_cols,
            join_process=join_process,
            datasource_table=table,
        )
        colmap = dbo_table_column_map(table)
        if 'processstatus' in colmap:
            status_expr = f"LTRIM(RTRIM(d.{_qident(colmap['processstatus'])}))"
        else:
            status_expr = "CAST(N'' AS NVARCHAR(64))"
        branches.append(
            f"""
            SELECT
                N'{ticket_type}' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                {ticket_id_sql} AS ticket_id,
                {title_expr} AS title,
                N'{stem}' AS source_table,
                {status_expr} AS datasource_status
            FROM dbo.{t} AS d
            {proc_join}
            WHERE {ticket_id_sql} LIKE N'MCI-%'
            """.strip()
        )
    if not branches:
        fallback_proc = (
            existing_storage_table('NF_SYS_PROCESS.csv')
            if existing_tables is not None
            else _sql_table('NF_SYS_PROCESS.csv')
        ) or _sql_table('NF_SYS_PROCESS.csv')
        if existing_tables is None or fallback_proc in existing_tables:
            pt = _qident(fallback_proc)
            proc_tid = _ticket_id_coalesce_sql('p', fallback_proc)
            branches.append(
                f"""
                SELECT
                    N'WF' AS ticket_type,
                    LTRIM(RTRIM(p.PROCESSID)) AS process_id,
                    {proc_tid} AS ticket_id,
                    NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS title,
                    N'NF_SYS_PROCESS' AS source_table,
                    LTRIM(RTRIM(p.PROCESSSTATUS)) AS datasource_status
                FROM dbo.{pt} AS p
                WHERE {proc_tid} LIKE N'MCI-%'
                """.strip()
            )
    if not branches:
        return (
            "SELECT CAST(NULL AS NVARCHAR(32)) AS ticket_type, "
            "CAST(NULL AS NVARCHAR(256)) AS process_id, "
            "CAST(NULL AS NVARCHAR(128)) AS ticket_id, "
            "CAST(NULL AS NVARCHAR(MAX)) AS title, "
            "CAST(NULL AS NVARCHAR(128)) AS source_table, "
            "CAST(NULL AS NVARCHAR(64)) AS datasource_status "
            "WHERE 1 = 0"
        )
    return '\nUNION ALL\n'.join(branches)


def _workflow_rank_cte_sql(*, existing_tables: set[str] | None = None) -> str:
    rec_table = _record_table_name(existing_tables=existing_tables)
    rec = _qident(rec_table)
    order_by = _workflow_row_order_sql(rec_table)
    return f"""
    wf_ranked AS (
        SELECT
            LTRIM(RTRIM(r.PROCESSID)) AS process_id,
            LTRIM(RTRIM(r.OPERATORNAME)) AS operator_name,
            TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS operate_time,
            LTRIM(RTRIM(r.WORKITEMNAME)) AS workitem_name,
            LTRIM(RTRIM(r.NEXTSTEP)) AS next_step,
            LTRIM(RTRIM(r.BUSINESSSTATUS)) AS business_status,
            LTRIM(RTRIM(r.PERFORMMETHOD)) AS perform_method,
            LTRIM(RTRIM(r.ASSIGNTO)) AS assign_to,
            LTRIM(RTRIM(r.MEMO)) AS memo,
            LTRIM(RTRIM(r.STEPID)) AS step_id,
            ROW_NUMBER() OVER (
                PARTITION BY LTRIM(RTRIM(r.PROCESSID))
                ORDER BY {order_by}
            ) AS step_rank
        FROM dbo.{rec} AS r
        WHERE NULLIF(LTRIM(RTRIM(r.PROCESSID)), N'') IS NOT NULL
    )
    """.strip()


def _workflow_core_ctes_sql(*, existing_tables: set[str] | None = None) -> str:
    union = _union_datasource_sql(existing_tables=existing_tables)
    wf = _workflow_rank_cte_sql(existing_tables=existing_tables)
    return f"""
    ds AS (
        {union}
    ),
    {wf},
    creator AS (
        SELECT process_id, operator_name AS creator, operate_time AS create_time_gregorian
        FROM wf_ranked WHERE step_rank = 1
    ),
    manager AS (
        SELECT process_id, operator_name AS manager
        FROM wf_ranked WHERE step_rank = 2
    )
    """.strip()


def _process_table_name(*, existing_tables: set[str] | None) -> str:
    if existing_tables is not None:
        found = existing_storage_table('NF_SYS_PROCESS.csv')
        if found:
            return found
    return _sql_table('NF_SYS_PROCESS.csv')


def _enriched_select_sql(*, existing_tables: set[str] | None = None) -> str:
    proc = _qident(_process_table_name(existing_tables=existing_tables))
    return f"""
    SELECT
        ds.ticket_id AS TicketId,
        ds.title AS Title,
        mgr.manager AS Manager,
        cr.creator AS Creator,
        cr.create_time_gregorian AS CreateDateGregorian,
        CONVERT(NVARCHAR(19), cr.create_time_gregorian, 120) AS CreateDateGregorianText,
        ds.ticket_type AS TicketType,
        ds.process_id AS ProcessId,
        ds.source_table AS SourceTable,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN N'Completed'
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'abort', N'aborted', N'deleted', N'cancelled', N'canceled')
                THEN N'Aborted'
            ELSE N'Running'
        END AS StatusBucket,
        LTRIM(RTRIM(p.PARTICIPANT)) AS CurrentParticipant
    FROM ds
    INNER JOIN dbo.{proc} AS p
        ON LTRIM(RTRIM(p.PROCESSID)) = ds.process_id
    LEFT JOIN creator AS cr ON cr.process_id = ds.process_id
    LEFT JOIN manager AS mgr ON mgr.process_id = ds.process_id
    """.strip()


def build_vw_tan_ticket_workflow_sql(*, existing_tables: set[str] | None = None) -> str:
    """Fast current-batch ticket projection used by UI/reporting."""
    from .ticket_analysis_new_reporting_sql import build_fast_ticket_workflow_sql

    return build_fast_ticket_workflow_sql()


def build_vw_tan_all_tickets_queue_sql(*, existing_tables: set[str] | None = None) -> str:
    """Fast current-batch queue; active pickups are excluded in SQL."""
    from .ticket_analysis_new_reporting_sql import build_fast_all_tickets_queue_sql

    return build_fast_all_tickets_queue_sql()


def build_vw_tan_qa_eligible_sql(*, existing_tables: set[str] | None = None) -> str:
    """QA pool after at least two Request Analyze workflow events."""
    from .ticket_analysis_new_reporting_sql import build_fast_qa_eligible_sql

    return build_fast_qa_eligible_sql()


def _optional_text(table: str, logical: str, alias: str) -> str:
    colmap = dbo_table_column_map(table) if table else {}
    physical = colmap.get((logical or '').casefold())
    if not physical:
        return 'CAST(NULL AS NVARCHAR(MAX))'
    return f'LTRIM(RTRIM({alias}.{_qident(physical)}))'


def _token_id_sql(expr: str, prefix: str) -> str:
    """Extract the id from SDM tokens such as group:82323; or user:26559;."""
    return (
        f"CASE WHEN LOWER({expr}) LIKE N'{prefix}:%' "
        f"THEN REPLACE(SUBSTRING({expr}, CHARINDEX(N':', {expr}) + 1, 80), N';', N'') "
        f"ELSE NULL END"
    )


def build_vw_tan_csv_report_join_sql(*, existing_tables: set[str] | None = None) -> str:
    """
    One reporting row per workflow step.

    NF_SYS_PROCESS is the ticket hub. Every TBL_WF*_DATASOURCE row joins on
    PROCESSID for type and title. NF_SYS_PROCESS_RECORD supplies the step.
    TBL_UM_USER and TBL_UM_GROUP resolve creator, current participant, and
    the step assignee inside the same PROCESSID.
    """
    proc_table = _process_table_name(existing_tables=existing_tables)
    rec_table = _record_table_name(existing_tables=existing_tables)
    user_table = existing_storage_table('TBL_UM_USER.csv') or ''
    group_table = existing_storage_table('TBL_UM_GROUP.csv') or ''
    proc = _qident(proc_table)
    rec = _qident(rec_table)
    ticket_id = _ticket_id_coalesce_sql('p', proc_table)
    step_asc = record_step_order_sql(rec_table, 's')
    step_desc = record_step_order_desc_sql(rec_table, 's')
    union = _union_datasource_sql(existing_tables=existing_tables)
    participant = _optional_text(proc_table, 'PARTICIPANT', 'p')
    assign_to = _optional_text(rec_table, 'ASSIGNTO', 's')
    create_time = _optional_text(proc_table, 'CREATETIME', 'p')
    end_time = _optional_text(proc_table, 'ENDTIME', 'p')
    step_time = _optional_text(rec_table, 'OPERATETIME', 's')
    creator_sql = 'CAST(NULL AS NVARCHAR(MAX))'
    current_user_sql = 'CAST(NULL AS NVARCHAR(MAX))'
    assign_user_sql = 'CAST(NULL AS NVARCHAR(MAX))'
    user_joins = ''
    if user_table:
        uq = _qident(user_table)
        user_joins = f"""
    LEFT JOIN dbo.{uq} AS um_creator
        ON um_creator.PROCESSID = p.PROCESSID
       AND um_creator.USER_ID = {_optional_text(proc_table, 'CREATORID', 'p')}
    LEFT JOIN dbo.{uq} AS um_participant
        ON um_participant.PROCESSID = p.PROCESSID
       AND um_participant.USER_ID = tok.participant_user_id
    LEFT JOIN dbo.{uq} AS um_assignee
        ON um_assignee.PROCESSID = p.PROCESSID
       AND um_assignee.USER_ID = tok.assign_user_id
        """
        creator_sql = (
            f"COALESCE(NULLIF({_optional_text(user_table, 'FULLNAME', 'um_creator')}, N''), "
            f"NULLIF({_optional_text(user_table, 'USERNAME', 'um_creator')}, N''))"
        )
        current_user_sql = (
            f"COALESCE(NULLIF({_optional_text(user_table, 'FULLNAME', 'um_participant')}, N''), "
            f"NULLIF({_optional_text(user_table, 'USERNAME', 'um_participant')}, N''))"
        )
        assign_user_sql = (
            f"COALESCE(NULLIF({_optional_text(user_table, 'FULLNAME', 'um_assignee')}, N''), "
            f"NULLIF({_optional_text(user_table, 'USERNAME', 'um_assignee')}, N''))"
        )
    group_joins = ''
    current_group_sql = 'CAST(NULL AS NVARCHAR(MAX))'
    assign_group_sql = 'CAST(NULL AS NVARCHAR(MAX))'
    if group_table:
        gq = _qident(group_table)
        group_joins = f"""
    LEFT JOIN dbo.{gq} AS um_current_group
        ON um_current_group.PROCESSID = p.PROCESSID
       AND um_current_group.GROUP_ID = tok.participant_group_id
    LEFT JOIN dbo.{gq} AS um_assign_group
        ON um_assign_group.PROCESSID = p.PROCESSID
       AND um_assign_group.GROUP_ID = tok.assign_group_id
        """
        current_group_sql = _optional_text(group_table, 'GROUP_NAME', 'um_current_group')
        assign_group_sql = _optional_text(group_table, 'GROUP_NAME', 'um_assign_group')
    return f"""
WITH ds AS (
    {union}
),
ds_one AS (
    SELECT process_id, ticket_type, title, source_table
    FROM (
        SELECT
            src.process_id,
            src.ticket_type,
            src.title,
            src.source_table,
            ROW_NUMBER() OVER (
                PARTITION BY src.process_id
                ORDER BY src.source_table
            ) AS src_rank
        FROM ds AS src
    ) AS ranked_source
    WHERE src_rank = 1
),
steps AS (
    SELECT
        LTRIM(RTRIM(s.PROCESSID)) AS process_id,
        {_optional_text(rec_table, 'PERFORMMETHOD', 's')} AS action,
        {_optional_text(rec_table, 'WORKITEMNAME', 's')} AS phase,
        {_optional_text(rec_table, 'BUSINESSSTATUS', 's')} AS step_status,
        {_optional_text(rec_table, 'NEXTSTEP', 's')} AS next_phase,
        {assign_to} AS assign_to,
        {_optional_text(rec_table, 'OPERATORNAME', 's')} AS operator_name,
        {step_time} AS step_time,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(s.PROCESSID))
            ORDER BY {step_asc}
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(s.PROCESSID))
            ORDER BY {step_desc}
        ) AS step_rev
    FROM dbo.{rec} AS s
    WHERE NULLIF(LTRIM(RTRIM(s.PROCESSID)), N'') IS NOT NULL
),
manager_step AS (
    SELECT process_id, operator_name AS manager_name
    FROM steps
    WHERE step_no = 2
)
SELECT
    {ticket_id} AS [Ticket ID],
    {_optional_text(proc_table, 'PROCESSID', 'p')} AS [Process ID],
    COALESCE(NULLIF(ds.title, N''), NULLIF({_optional_text(proc_table, 'TITLE', 'p')}, N''), N'') AS [Title],
    CASE COALESCE(NULLIF(ds.ticket_type, N''), N'WF')
        WHEN N'NR' THEN N'Network Requests'
        WHEN N'NSI' THEN N'Network Security Requests'
        WHEN N'VDI' THEN N'VDI Requests'
        WHEN N'VMR' THEN N'VM Requests'
        WHEN N'PMR' THEN N'Physical Machine Requests'
        WHEN N'PSR' THEN N'Platform Service Requests'
        WHEN N'OSR' THEN N'Operational Service Requests'
        WHEN N'OPS' THEN N'OpenShift Requests'
        WHEN N'PMP' THEN N'PMP Requests'
        WHEN N'ZBX' THEN N'Zabbix Requests'
        WHEN N'DR' THEN N'DR Requests'
        WHEN N'IGM' THEN N'IGM Requests'
        WHEN N'CDA' THEN N'CDA Requests'
        WHEN N'DBR' THEN N'DBR Requests'
        ELSE CONCAT(COALESCE(NULLIF(ds.ticket_type, N''), N'WF'), N' Requests')
    END AS [Service Catalog],
    CASE COALESCE(NULLIF(ds.ticket_type, N''), N'WF')
        WHEN N'NR' THEN N'Network Request'
        WHEN N'NSI' THEN N'Network Security'
        WHEN N'VDI' THEN N'VDI Allocation'
        WHEN N'VMR' THEN N'VM Allocation'
        WHEN N'PMR' THEN N'Physical Machine'
        WHEN N'PSR' THEN N'Platform Service'
        WHEN N'OSR' THEN N'Operational Service'
        WHEN N'OPS' THEN N'OpenShift'
        ELSE COALESCE(NULLIF(ds.ticket_type, N''), N'WF')
    END AS [Workflow Name],
    COALESCE(NULLIF(ds.ticket_type, N''), N'WF') AS [Ticket Type],
    ds.source_table AS [Datasource Table],
    {_optional_text(proc_table, 'PROJECT_ID', 'p')} AS [Project ID],
    {_optional_text(proc_table, 'PROCESSSTATUS', 'p')} AS [Current Status],
    COALESCE({current_group_sql}, {current_user_sql}, {participant}) AS [Current Assignee],
    {participant} AS [Participant],
    {creator_sql} AS [Creator],
    mgr.manager_name AS [Manager],
    step.action AS [Action],
    step.phase AS [Phase],
    step.step_status AS [Status],
    step.next_phase AS [Next Phase],
    COALESCE({assign_group_sql}, {assign_user_sql}, step.assign_to) AS [Assign To],
    step.operator_name AS [Operator],
    {create_time} AS [Create Time],
    step.step_time AS [Step Time],
    {_optional_text(proc_table, 'LASTUPDATETIME', 'p')} AS [Last Update Time],
    {end_time} AS [Finish Time],
    CASE WHEN step.step_rev = 1 THEN 1 ELSE 0 END AS [Last Step Flag],
    DATEDIFF(
        DAY,
        TRY_CONVERT(DATETIME2, NULLIF(step.step_time, N'')),
        COALESCE(TRY_CONVERT(DATETIME2, NULLIF({end_time}, N'')), SYSUTCDATETIME())
    ) AS [Step Age],
    DATEDIFF(
        DAY,
        TRY_CONVERT(DATETIME2, NULLIF({create_time}, N'')),
        COALESCE(TRY_CONVERT(DATETIME2, NULLIF({end_time}, N'')), SYSUTCDATETIME())
    ) AS [Age]
FROM dbo.{proc} AS p
LEFT JOIN steps AS step
    ON step.process_id = LTRIM(RTRIM(p.PROCESSID))
CROSS APPLY (
    SELECT
        {_token_id_sql(participant, 'group')} AS participant_group_id,
        {_token_id_sql(participant, 'user')} AS participant_user_id,
        {_token_id_sql('step.assign_to', 'group')} AS assign_group_id,
        {_token_id_sql('step.assign_to', 'user')} AS assign_user_id
) AS tok
LEFT JOIN ds_one AS ds
    ON ds.process_id = LTRIM(RTRIM(p.PROCESSID))
LEFT JOIN manager_step AS mgr
    ON mgr.process_id = LTRIM(RTRIM(p.PROCESSID))
{user_joins}
{group_joins}
WHERE {ticket_id} LIKE N'MCI-%'
""".strip()


def build_vw_tan_ticket_steps_sql(*, existing_tables: set[str] | None = None) -> str:
    """Complete current-batch ticket + workflow-step reporting join."""
    from .ticket_analysis_new_reporting_sql import build_fast_ticket_steps_sql

    return build_fast_ticket_steps_sql()


VIEW_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    (
        'tan_ticket_workflow_all',
        'Ticket Analysis — all tickets + workflow Creator/Manager',
        'VW_TAN_TICKET_WORKFLOW_ALL',
    ),
    (
        'tan_all_tickets_queue',
        'Ticket Analysis — All Tickets queue (ICS-SM-REQUESTANALYZE)',
        'VW_TAN_ALL_TICKETS_QUEUE',
    ),
    (
        'tan_qa_eligible',
        'Ticket Analysis — QA eligible tickets after Request Analyze',
        'VW_TAN_QA_ELIGIBLE',
    ),
    (
        'tan_ticket_analysis_steps_all',
        'Ticket Analysis — complete ticket and workflow step report',
        'VW_TAN_TICKET_ANALYSIS_STEPS',
    ),
    (
        'tan_csv_report_join',
        'Ticket Analysis — CSV tables joined for reporting',
        'VW_TAN_CSV_REPORT_JOIN',
    ),
)


def ensure_sql_view_records(*, existing_tables: set[str] | None = None) -> list[TicketAnalysisNewSqlView]:
    builders = {
        'tan_ticket_workflow_all': build_vw_tan_ticket_workflow_sql,
        'tan_all_tickets_queue': build_vw_tan_all_tickets_queue_sql,
        'tan_qa_eligible': build_vw_tan_qa_eligible_sql,
        'tan_ticket_analysis_steps_all': build_vw_tan_ticket_steps_sql,
        'tan_csv_report_join': build_vw_tan_csv_report_join_sql,
    }
    saved: list[TicketAnalysisNewSqlView] = []
    for name, title, db_object in VIEW_DEFINITIONS:
        body = builders[name](existing_tables=existing_tables)
        obj, _ = TicketAnalysisNewSqlView.objects.update_or_create(
            name=name,
            defaults={
                'title': title,
                'sql_body': body,
                'db_object_name': db_object,
                'notes': 'Auto-generated from tan_sftp_* datasource union + NF_SYS_PROCESS_RECORD.',
            },
        )
        saved.append(obj)
    return saved


class TanCombinedViewsNotReadyError(RuntimeError):
    """Raised when tan_sftp_* tables are missing on WF SQL Server."""


def _deploy_storage_hint(existing: set[str]) -> str:
    prefix = table_prefix()
    prefix_label = repr(prefix) if prefix else '(empty — native dbo.TBL_WF* / NF_SYS_*)'
    on_db = list_wf_tan_storage_objects()
    chunks = [f'Current TAN_SFTP_TABLE_PREFIX={prefix_label}.']
    if on_db:
        sample = ', '.join(on_db[:30])
        extra = f' (+{len(on_db) - 30} more)' if len(on_db) > 30 else ''
        chunks.append(f'WF dbo catalog sample: {sample}{extra}.')
    elif existing:
        chunks.append(f'Matched: {", ".join(sorted(existing)[:30])}.')
    else:
        chunks.append(
            'No tan_sftp_ / TBL_WF*_DATASOURCE / NF_SYS_PROCESS* objects on this DB connection.'
        )
    for csv_name in CORE_SFTP_SOURCES:
        if existing_storage_table(csv_name) is None:
            tried = ' | '.join(_storage_candidates(csv_name))
            chunks.append(f'{csv_name} not found (tried {tried}).')
    return ' '.join(chunks)


def deploy_combined_views(
    *,
    publish: bool = True,
    materialize_batch_id: str | None = None,
    skip_type_views: bool = False,
    skip_materialize: bool = False,
) -> dict[str, str]:
    """
    The previous VW_TAN_* reporting set was retired.

    Rebuilding it inside the 5-hour SFTP cycle locked WF for a long time.
    New views will be plain SELECTs over tan_sftp_*, so they follow new rows
    without a refresh job. Until that list arrives, deploy only drops the old set.
    """
    del publish, materialize_batch_id, skip_type_views, skip_materialize
    from .ticket_analysis_new_sql_views import retire_tan_reporting_views

    dropped = retire_tan_reporting_views()
    return {
        '_retired': str(len(dropped)),
        '_note': 'reporting views removed until the next view list',
    }

