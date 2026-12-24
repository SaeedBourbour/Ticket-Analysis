"""
SQL Server views: ticket workflow steps (SDM-style columns) per Ticket Type (VMR, PMR, …).

One row per NF_SYS_PROCESS_RECORD step, joined to WF datasource + process header.
Column titles match the business field dictionary (Ticket ID, Phase, Step Age, …).
"""
from __future__ import annotations

from services.models import TicketAnalysisNewSqlView
from services.ticket_analysis_new_combined_sql import (
    DATASOURCE_SPECS,
    _active_datasource_specs,
    _datasource_ticket_id_sql,
    _qident,
    _record_table_name,
    _title_expr,
    discover_existing_tan_sftp_tables,
    record_row_id_expr,
    record_step_order_desc_sql,
    record_step_order_sql,
    _sql_table,
)
from services.ticket_analysis_new_relational import existing_storage_table, resolve_sql_column_names
from services.ticket_analysis_new_datasource_registry import get_type_source_spec
from services.ticket_analysis_new_ticket_type_catalog import (
    NR_DEFAULT_POLICY_COLUMN,
    TICKET_TYPE_META,
    WORKFLOW_OPTION_COLUMN,
)

_JALALI_EMPTY = 'CAST(N\'\' AS NVARCHAR(32))'


def _form_option_table() -> str:
    return existing_storage_table('TBL_FORMCONF_OPTIONS.csv') or _sql_table('TBL_FORMCONF_OPTIONS.csv')


def _physical_column(table: str, logical: str) -> str:
    found = resolve_sql_column_names(table, (logical,))
    return found[0] if found else ''


def _option_label_apply(form_table: str, source_column: str, alias: str) -> str:
    return f"""
OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None') AS option_label
    FROM dbo.{_qident(form_table)} AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(source_column)})))
    ORDER BY f.tan_row_id DESC
) AS {alias}
""".strip()


def _workflow_sql(ticket_type: str, table: str) -> tuple[str, str]:
    """Return (select expression, extra FROM applies) for Workflow Name."""
    form_table = _form_option_table()
    primary_logical = WORKFLOW_OPTION_COLUMN.get(ticket_type, '')
    primary = _physical_column(table, primary_logical) if primary_logical else ''
    if not primary:
        return 'CAST(NULL AS nvarchar(200))', ''
    applies = [_option_label_apply(form_table, primary, 'wf_type')]
    expr = 'wf_type.option_label'
    if ticket_type == 'NR':
        policy_col = _physical_column(table, NR_DEFAULT_POLICY_COLUMN)
        if policy_col:
            applies.append(_option_label_apply(form_table, policy_col, 'wf_policy'))
            expr = (
                "COALESCE(wf_type.option_label, "
                "CASE WHEN wf_policy.option_label = N'Default Policy' "
                "THEN wf_policy.option_label END)"
            )
    return expr, '\n'.join(applies)


def _project_expr(stem: str, *, table: str) -> str:
    csv_name = f'{stem}.csv'
    spec = get_type_source_spec(csv_name) or {}
    cols = resolve_sql_column_names(table, spec.get('project') or ())
    if not cols:
        return 'N\'\''
    parts = [f"NULLIF(LTRIM(RTRIM(d.{_qident(c)})), N'')" for c in cols]
    return f"COALESCE({', '.join(parts)}, N'')" if parts else "N''"


def _union_datasource_enriched_sql(*, existing_tables: set[str] | None = None) -> str:
    branches: list[str] = []
    proc_table = (
        existing_storage_table('NF_SYS_PROCESS.csv')
        if existing_tables is not None
        else None
    ) or _sql_table('NF_SYS_PROCESS.csv')
    join_process = existing_tables is None or proc_table in existing_tables
    proc_join = (
        f'LEFT JOIN dbo.{_qident(proc_table)} AS p WITH (NOLOCK) '
        f'ON p.PROCESSID = d.PROCESSID'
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
        catalog, _workflow = TICKET_TYPE_META.get(
            ticket_type,
            (f'{ticket_type} Requests', ticket_type),
        )
        t = _qident(table)
        ticket_id_sql = _datasource_ticket_id_sql(table)
        title_expr = _title_expr(
            title_cols,
            join_process=join_process,
            datasource_table=table,
        )
        project_expr = _project_expr(stem, table=table)
        workflow_expr, workflow_apply = _workflow_sql(ticket_type, table)
        branches.append(
            f"""
            SELECT
                N'{ticket_type}' AS ticket_type,
                LTRIM(RTRIM(d.PROCESSID)) AS process_id,
                {ticket_id_sql} AS ticket_id,
                {title_expr} AS title,
                {project_expr} AS project_name,
                N'{catalog}' AS service_catalog,
                {workflow_expr} AS workflow_name,
                N'{stem}' AS source_table
            FROM dbo.{t} AS d WITH (NOLOCK)
            {workflow_apply}
            {proc_join}
            WHERE {ticket_id_sql} LIKE N'MCI-%'
            """.strip()
        )
    if not branches:
        return (
            'SELECT CAST(NULL AS NVARCHAR(32)) AS ticket_type, '
            'CAST(NULL AS NVARCHAR(256)) AS process_id, '
            'CAST(NULL AS NVARCHAR(128)) AS ticket_id, '
            'CAST(NULL AS NVARCHAR(MAX)) AS title, '
            'CAST(NULL AS NVARCHAR(512)) AS project_name, '
            'CAST(NULL AS NVARCHAR(128)) AS service_catalog, '
            'CAST(NULL AS NVARCHAR(128)) AS workflow_name, '
            'CAST(NULL AS NVARCHAR(128)) AS source_table '
            'WHERE 1 = 0'
        )
    return '\nUNION ALL\n'.join(branches)


def build_vw_tan_ticket_analysis_steps_sql(
    *,
    existing_tables: set[str] | None = None,
    ticket_type: str | None = None,
) -> str:
    """
    Step-level ticket analysis (all types, or filtered to one Ticket Type code).
    """
    from .ticket_analysis_new_reporting_sql import build_fast_ticket_steps_sql

    return build_fast_ticket_steps_sql(ticket_type=ticket_type)

    # Legacy raw-mirror builder retained below temporarily for rollback during
    # ops rollout. The canonical current-batch projection above is the serving
    # contract and avoids scanning NF_SYS_PROCESS_RECORD for every page load.
    rec_table = _record_table_name(existing_tables=existing_tables)
    rec = _qident(rec_table)
    proc_table = (
        existing_storage_table('NF_SYS_PROCESS.csv')
        if existing_tables is not None
        else None
    ) or _sql_table('NF_SYS_PROCESS.csv')
    proc = _qident(proc_table)
    record_id = record_row_id_expr('r', rec_table)
    step_order = record_step_order_sql(rec_table, 'r')
    step_order_desc = record_step_order_desc_sql(rec_table, 'r')
    union = _union_datasource_enriched_sql(existing_tables=existing_tables)
    type_filter = (ticket_type or '').strip().upper()
    filter_sql = f"\nAND ds.ticket_type = N'{type_filter}'" if type_filter else ''

    return f"""
WITH ds AS (
    {union}
),
wf AS (
    SELECT
        LTRIM(RTRIM(r.PROCESSID)) AS process_id,
        TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS end_time,
        LTRIM(RTRIM(r.PERFORMMETHOD)) AS action,
        LTRIM(RTRIM(r.WORKITEMNAME)) AS phase,
        LTRIM(RTRIM(r.BUSINESSSTATUS)) AS step_status,
        LTRIM(RTRIM(r.NEXTSTEP)) AS next_phase,
        LTRIM(RTRIM(r.ASSIGNTO)) AS assign_to,
        LTRIM(RTRIM(r.MEMO)) AS memo,
        LTRIM(RTRIM(r.WORKITEMNAME)) AS workitem_name,
        {record_id} AS record_id,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(r.PROCESSID))
            ORDER BY {step_order}
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(r.PROCESSID))
            ORDER BY {step_order_desc}
        ) AS step_rev,
        LAG(TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
            PARTITION BY LTRIM(RTRIM(r.PROCESSID))
            ORDER BY {step_order}
        ) AS prev_end_time,
        MAX(TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
            PARTITION BY LTRIM(RTRIM(r.PROCESSID))
        ) AS last_step_time
    FROM dbo.{rec} AS r
    WHERE NULLIF(LTRIM(RTRIM(r.PROCESSID)), N'') IS NOT NULL
),
creator AS (
    SELECT process_id, end_time AS create_time
    FROM wf
    WHERE step_no = 1
),
manager AS (
    SELECT process_id, assign_to AS manager
    FROM wf
    WHERE step_no = 2
),
ticket_meta AS (
    SELECT
        ds.ticket_id,
        ds.title,
        ds.ticket_type,
        ds.project_name,
        ds.service_catalog,
        ds.workflow_name,
        ds.process_id,
        cr.create_time,
        mgr.manager,
        LTRIM(RTRIM(p.PARTICIPANT)) AS current_assignee,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN N'Completed'
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (
                N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
            ) THEN N'Aborted'
            ELSE N'Running'
        END AS current_status,
        TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')) AS finish_time,
        TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS process_create_time
    FROM ds
    INNER JOIN dbo.{proc} AS p
        ON LTRIM(RTRIM(p.PROCESSID)) = ds.process_id
    LEFT JOIN creator AS cr ON cr.process_id = ds.process_id
    LEFT JOIN manager AS mgr ON mgr.process_id = ds.process_id
    WHERE ds.ticket_id LIKE N'MCI-%'{filter_sql}
)
SELECT
    m.ticket_id AS [Ticket ID],
    m.title AS [Title],
    m.service_catalog AS [Service Catalog],
    m.workflow_name AS [Workflow Name],
    m.ticket_type AS [Ticket Type],
    m.project_name AS [Project Name],
    COALESCE(m.create_time, m.process_create_time) AS [Create Time],
    {_JALALI_EMPTY} AS [Create Time (Jalali)],
    m.current_status AS [Current Status],
    m.current_assignee AS [Current Assignee],
    wf.action AS [Action],
    wf.phase AS [Phase],
    wf.step_status AS [Status],
    wf.next_phase AS [Next Phase],
    wf.assign_to AS [Assign To],
    COALESCE(NULLIF(wf.memo, N''), wf.workitem_name) AS [Running Activity],
    m.manager AS [Manager],
    CASE
        WHEN wf.step_no = 1 THEN COALESCE(m.create_time, m.process_create_time)
        ELSE wf.prev_end_time
    END AS [Start Time],
    {_JALALI_EMPTY} AS [Start Time (Jalali)],
    wf.end_time AS [End Time],
    {_JALALI_EMPTY} AS [End Time (Jalali)],
    wf.last_step_time AS [Last Step Time],
    {_JALALI_EMPTY} AS [Last Step Time (Jalali)],
    CASE WHEN wf.step_rev = 1 THEN N'True' ELSE N'False' END AS [Last Step Flag],
    CASE
        WHEN m.current_status = N'Completed' THEN m.finish_time
        ELSE NULL
    END AS [Finish Time],
    {_JALALI_EMPTY} AS [Finish Time (Jalali)],
    DATEDIFF(
        SECOND,
        CASE
            WHEN wf.step_no = 1 THEN COALESCE(m.create_time, m.process_create_time)
            ELSE wf.prev_end_time
        END,
        COALESCE(wf.end_time, SYSDATETIME())
    ) AS [Step Age],
    CASE
        WHEN m.current_status = N'Completed' AND m.finish_time IS NOT NULL
            THEN DATEDIFF(
                SECOND,
                COALESCE(m.create_time, m.process_create_time),
                m.finish_time
            )
        ELSE DATEDIFF(
            SECOND,
            COALESCE(m.create_time, m.process_create_time),
            SYSDATETIME()
        )
    END AS [Age]
FROM wf
INNER JOIN ticket_meta AS m ON m.process_id = wf.process_id
""".strip()


TYPE_VIEW_DEFINITIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        'tan_ticket_analysis_steps_all',
        'Ticket Analysis — all types (step rows)',
        'VW_TAN_TICKET_ANALYSIS_STEPS',
        '',
    ),
)


def _per_type_definitions(
    *,
    existing_tables: set[str] | None = None,
) -> tuple[tuple[str, str, str, str], ...]:
    rows: list[tuple[str, str, str, str]] = []
    specs = _active_datasource_specs(existing_tables=existing_tables)
    for _stem, ticket_type, _cols in specs:
        code = ticket_type.upper()
        rows.append((
            f'tan_{code.lower()}_ticket_analysis',
            f'Ticket Analysis — {code} workflow steps',
            f'VW_TAN_{code}_TICKET_ANALYSIS',
            code,
        ))
    return tuple(rows)


def all_type_view_definitions(
    *,
    existing_tables: set[str] | None = None,
) -> tuple[tuple[str, str, str, str], ...]:
    return TYPE_VIEW_DEFINITIONS + _per_type_definitions(existing_tables=existing_tables)


def ensure_ticket_type_view_records(
    *,
    existing_tables: set[str] | None = None,
) -> list[TicketAnalysisNewSqlView]:
    saved: list[TicketAnalysisNewSqlView] = []
    for name, title, db_object, ticket_type in all_type_view_definitions(existing_tables=existing_tables):
        body = build_vw_tan_ticket_analysis_steps_sql(
            existing_tables=existing_tables,
            ticket_type=ticket_type or None,
        )
        obj, _ = TicketAnalysisNewSqlView.objects.update_or_create(
            name=name,
            defaults={
                'title': title,
                'sql_body': body,
                'db_object_name': db_object,
                'notes': (
                    'Auto-generated step-level ticket analysis (NF_SYS_PROCESS_RECORD + datasource). '
                    'Jalali columns reserved for UI conversion.'
                ),
            },
        )
        saved.append(obj)
    return saved


def deploy_ticket_type_views(
    *,
    publish: bool = True,
    existing_tables: set[str] | None = None,
) -> dict[str, str]:
    """The per-type VW_TAN_*_TICKET_ANALYSIS set is retired until the next list."""
    del publish, existing_tables
    from services.ticket_analysis_new_sql_views import retire_tan_reporting_views

    dropped = retire_tan_reporting_views()
    return {'_retired': str(len(dropped))}
