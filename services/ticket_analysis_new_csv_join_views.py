"""Reporting JOIN views over dbo.tan_sftp_* CSV mirrors (schema-first layer).

These views read the relational SFTP tables directly so SSMS / Power BI can
build a complete ticket report before (or without) the Django projection batch.
"""
from __future__ import annotations

import logging

from django.db import connection

from services.models import TicketAnalysisNewSqlView
from services.ticket_analysis_new_combined_sql import (
    _process_table_name,
    _qident,
    _record_table_name,
    _union_datasource_sql,
    record_row_id_expr,
    record_step_order_sql,
)
from services.ticket_analysis_new_relational import (
    dbo_table_column_map,
    existing_storage_table,
    resolve_storage_table,
    sql_ident,
)
logger = logging.getLogger(__name__)

CSV_JOIN_VIEW_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    (
        'tan_csv_datasource_union',
        'CSV layer — all TBL_WF*_DATASOURCE rows unioned by PROCESSID',
        'VW_TAN_CSV_DATASOURCE_UNION',
    ),
    (
        'tan_csv_ticket_master',
        'CSV layer — process hub + datasource + creator user + participant group',
        'VW_TAN_CSV_TICKET_MASTER',
    ),
    (
        'tan_csv_workflow_steps',
        'CSV layer — process record steps joined to process, user, and datasource',
        'VW_TAN_CSV_WORKFLOW_STEPS',
    ),
    (
        'tan_csv_form_values',
        'CSV layer — datastore field values joined to process, options, and table grids',
        'VW_TAN_CSV_FORM_VALUES',
    ),
)


def _storage(csv_name: str, existing_tables: set[str] | None) -> str | None:
    if existing_tables is not None:
        found = existing_storage_table(csv_name)
        if found and found in existing_tables:
            return found
        return found
    return existing_storage_table(csv_name) or resolve_storage_table(csv_name)


def _col_expr(colmap: dict[str, str], alias: str, *logicals: str, fallback: str = "CAST(N'' AS NVARCHAR(256))") -> str:
    for logical in logicals:
        key = (logical or '').casefold()
        if key in colmap:
            return f"LTRIM(RTRIM({alias}.{sql_ident(colmap[key])}))"
    return fallback


def build_csv_datasource_union_sql(*, existing_tables: set[str] | None = None) -> str:
    union = _union_datasource_sql(existing_tables=existing_tables)
    return f"""
SELECT
    ds.ticket_type AS TicketType,
    ds.process_id AS ProcessId,
    ds.ticket_id AS TicketId,
    ds.title AS Title,
    ds.source_table AS SourceTable,
    ds.datasource_status AS DatasourceStatus
FROM (
    {union}
) AS ds
""".strip()


def build_csv_ticket_master_sql(*, existing_tables: set[str] | None = None) -> str:
    proc = _storage('NF_SYS_PROCESS.csv', existing_tables) or _process_table_name(
        existing_tables=existing_tables,
    )
    user = _storage('TBL_UM_USER.csv', existing_tables)
    group = _storage('TBL_UM_GROUP.csv', existing_tables)
    proc_map = dbo_table_column_map(proc) if proc else {}
    ticket_id = _col_expr(proc_map, 'p', 'ORDERID', 'CUSTOMORDERID', 'PROCESSID')
    title = _col_expr(proc_map, 'p', 'TITLE', fallback="CAST(N'' AS NVARCHAR(MAX))")
    creator_id = _col_expr(proc_map, 'p', 'CREATORID')
    participant = _col_expr(proc_map, 'p', 'PARTICIPANT')
    status = _col_expr(proc_map, 'p', 'PROCESSSTATUS')
    created = _col_expr(proc_map, 'p', 'CREATETIME', 'CREATE_DATE')
    updated = _col_expr(proc_map, 'p', 'LASTUPDATETIME')
    template = _col_expr(proc_map, 'p', 'TEMPLATENAME')
    union = _union_datasource_sql(existing_tables=existing_tables)

    user_join = ''
    creator_name = "CAST(N'' AS NVARCHAR(256))"
    creator_username = "CAST(N'' AS NVARCHAR(256))"
    if user:
        umap = dbo_table_column_map(user)
        uid = _col_expr(umap, 'u', 'USER_ID')
        user_join = f"""
LEFT JOIN dbo.{_qident(user)} AS u
    ON LTRIM(RTRIM(u.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
   AND {uid} = {creator_id}
""".rstrip()
        creator_name = _col_expr(umap, 'u', 'FULLNAME', 'USERNAME')
        creator_username = _col_expr(umap, 'u', 'USERNAME')

    group_join = ''
    group_name = "CAST(N'' AS NVARCHAR(256))"
    group_id = "CAST(N'' AS NVARCHAR(256))"
    if group:
        gmap = dbo_table_column_map(group)
        gid = _col_expr(gmap, 'g', 'GROUP_ID')
        gname = _col_expr(gmap, 'g', 'GROUP_NAME', 'FULLNAME')
        group_join = f"""
LEFT JOIN dbo.{_qident(group)} AS g
    ON LTRIM(RTRIM(g.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
   AND (
        {gid} = {participant}
        OR LOWER({gname}) = LOWER({participant})
   )
""".rstrip()
        group_name = gname
        group_id = gid

    return f"""
WITH ds AS (
    {union}
)
SELECT
    LTRIM(RTRIM(p.PROCESSID)) AS ProcessId,
    {ticket_id} AS TicketId,
    COALESCE(NULLIF(ds.title, N''), {title}) AS Title,
    COALESCE(ds.ticket_type, N'WF') AS TicketType,
    COALESCE(ds.source_table, N'NF_SYS_PROCESS') AS SourceTable,
    {status} AS ProcessStatus,
    CASE
        WHEN LOWER({status}) IN (N'completed', N'complete', N'closed', N'done')
            THEN N'Completed'
        WHEN LOWER({status}) IN (N'abort', N'aborted', N'deleted', N'cancelled', N'canceled')
            THEN N'Aborted'
        ELSE N'Running'
    END AS StatusBucket,
    {creator_id} AS CreatorId,
    {creator_username} AS CreatorUsername,
    {creator_name} AS CreatorName,
    {participant} AS Participant,
    {group_id} AS ParticipantGroupId,
    {group_name} AS ParticipantGroupName,
    {created} AS CreateTime,
    {updated} AS LastUpdateTime,
    {template} AS TemplateName,
    ds.datasource_status AS DatasourceStatus
FROM dbo.{_qident(proc)} AS p
LEFT JOIN ds
    ON ds.process_id = LTRIM(RTRIM(p.PROCESSID))
{user_join}
{group_join}
""".strip()


def build_csv_workflow_steps_sql(*, existing_tables: set[str] | None = None) -> str:
    rec = _record_table_name(existing_tables=existing_tables)
    proc = _storage('NF_SYS_PROCESS.csv', existing_tables) or _process_table_name(
        existing_tables=existing_tables,
    )
    user = _storage('TBL_UM_USER.csv', existing_tables)
    rec_map = dbo_table_column_map(rec) if rec else {}
    proc_map = dbo_table_column_map(proc) if proc else {}
    record_id = record_row_id_expr('r', rec)
    operate = _col_expr(rec_map, 'r', 'OPERATETIME')
    operator_id = _col_expr(rec_map, 'r', 'OPERATORID')
    operator_name = _col_expr(rec_map, 'r', 'OPERATORNAME')
    workitem = _col_expr(rec_map, 'r', 'WORKITEMNAME')
    workitem_id = _col_expr(rec_map, 'r', 'WORKITEMID')
    next_step = _col_expr(rec_map, 'r', 'NEXTSTEP')
    assign_to = _col_expr(rec_map, 'r', 'ASSIGNTO')
    perform = _col_expr(rec_map, 'r', 'PERFORMMETHOD')
    business = _col_expr(rec_map, 'r', 'BUSINESSSTATUS')
    memo = _col_expr(rec_map, 'r', 'MEMO', fallback="CAST(N'' AS NVARCHAR(MAX))")
    ticket_id = _col_expr(proc_map, 'p', 'ORDERID', 'CUSTOMORDERID', 'PROCESSID')
    title = _col_expr(proc_map, 'p', 'TITLE', fallback="CAST(N'' AS NVARCHAR(MAX))")
    order_by = record_step_order_sql(rec, 'r')
    union = _union_datasource_sql(existing_tables=existing_tables)

    user_join = ''
    operator_full = operator_name
    if user:
        umap = dbo_table_column_map(user)
        uid = _col_expr(umap, 'u', 'USER_ID')
        user_join = f"""
LEFT JOIN dbo.{_qident(user)} AS u
    ON LTRIM(RTRIM(u.PROCESSID)) = LTRIM(RTRIM(r.PROCESSID))
   AND {uid} = {operator_id}
""".rstrip()
        operator_full = f"COALESCE(NULLIF({_col_expr(umap, 'u', 'FULLNAME', 'USERNAME')}, N''), {operator_name})"

    return f"""
WITH ds AS (
    {union}
)
SELECT
    LTRIM(RTRIM(r.PROCESSID)) AS ProcessId,
    {ticket_id} AS TicketId,
    COALESCE(ds.ticket_type, N'WF') AS TicketType,
    COALESCE(NULLIF(ds.title, N''), {title}) AS Title,
    {record_id} AS RecordId,
    {operate} AS OperateTime,
    {operator_id} AS OperatorId,
    {operator_name} AS OperatorName,
    {operator_full} AS OperatorFullName,
    {workitem_id} AS WorkItemId,
    {workitem} AS WorkItemName,
    {next_step} AS NextStep,
    {assign_to} AS AssignTo,
    {perform} AS PerformMethod,
    {business} AS BusinessStatus,
    {memo} AS Memo,
    ROW_NUMBER() OVER (
        PARTITION BY LTRIM(RTRIM(r.PROCESSID))
        ORDER BY {order_by}
    ) AS StepNo
FROM dbo.{_qident(rec)} AS r
INNER JOIN dbo.{_qident(proc)} AS p
    ON LTRIM(RTRIM(p.PROCESSID)) = LTRIM(RTRIM(r.PROCESSID))
LEFT JOIN ds
    ON ds.process_id = LTRIM(RTRIM(r.PROCESSID))
{user_join}
WHERE NULLIF(LTRIM(RTRIM(r.PROCESSID)), N'') IS NOT NULL
""".strip()


def build_csv_form_values_sql(*, existing_tables: set[str] | None = None) -> str:
    store = _storage('TBL_DATASTORE.csv', existing_tables)
    proc = _storage('NF_SYS_PROCESS.csv', existing_tables) or _process_table_name(
        existing_tables=existing_tables,
    )
    options = _storage('TBL_FORMCONF_OPTIONS.csv', existing_tables)
    grids = _storage('TBL_WF_TABLECOMPONENT_INFO.csv', existing_tables)
    if not store:
        return (
            "SELECT CAST(NULL AS NVARCHAR(256)) AS ProcessId, "
            "CAST(NULL AS NVARCHAR(128)) AS TicketId, "
            "CAST(NULL AS NVARCHAR(256)) AS FieldId, "
            "CAST(NULL AS NVARCHAR(MAX)) AS StringValue "
            "WHERE 1 = 0"
        )
    smap = dbo_table_column_map(store)
    pmap = dbo_table_column_map(proc) if proc else {}
    process_id = _col_expr(smap, 'd', 'PROCESSID')
    field_id = _col_expr(smap, 'd', 'FIELDID')
    form_id = _col_expr(smap, 'd', 'FORMID')
    string_value = _col_expr(smap, 'd', 'STRINGVALUE', fallback="CAST(N'' AS NVARCHAR(MAX))")
    number_value = _col_expr(smap, 'd', 'NUMBERVALUE')
    date_value = _col_expr(smap, 'd', 'DATEVALUE')
    field_type = _col_expr(smap, 'd', 'FIELDTYPE')
    csv_id = _col_expr(smap, 'd', '_csv_ID', 'ID')
    ticket_id = _col_expr(pmap, 'p', 'ORDERID', 'CUSTOMORDERID', 'PROCESSID')
    title = _col_expr(pmap, 'p', 'TITLE', fallback="CAST(N'' AS NVARCHAR(MAX))")
    union = _union_datasource_sql(existing_tables=existing_tables)

    option_join = ''
    option_label = "CAST(N'' AS NVARCHAR(MAX))"
    if options:
        omap = dbo_table_column_map(options)
        oid = _col_expr(omap, 'o', '_csv_ID', 'ID')
        option_join = f"""
LEFT JOIN dbo.{_qident(options)} AS o
    ON {oid} = {string_value}
    OR {oid} = {field_id}
""".rstrip()
        option_label = _col_expr(omap, 'o', 'OPTIONLABEL', fallback="CAST(N'' AS NVARCHAR(MAX))")

    grid_join = ''
    grid_value = "CAST(N'' AS NVARCHAR(MAX))"
    if grids:
        gmap = dbo_table_column_map(grids)
        dsid = _col_expr(gmap, 't', 'DATASTORE_ID')
        grid_join = f"""
LEFT JOIN dbo.{_qident(grids)} AS t
    ON {dsid} = {csv_id}
    OR {dsid} = {string_value}
""".rstrip()
        grid_value = _col_expr(gmap, 't', 'VALUE', fallback="CAST(N'' AS NVARCHAR(MAX))")

    proc_join = ''
    if proc:
        proc_join = f"""
LEFT JOIN dbo.{_qident(proc)} AS p
    ON LTRIM(RTRIM(p.PROCESSID)) = {process_id}
""".rstrip()

    return f"""
WITH ds AS (
    {union}
)
SELECT
    {process_id} AS ProcessId,
    {ticket_id} AS TicketId,
    COALESCE(ds.ticket_type, N'WF') AS TicketType,
    COALESCE(NULLIF(ds.title, N''), {title}) AS Title,
    {csv_id} AS DatastoreExportId,
    {form_id} AS FormId,
    {field_id} AS FieldId,
    {field_type} AS FieldType,
    {string_value} AS StringValue,
    {number_value} AS NumberValue,
    {date_value} AS DateValue,
    {option_label} AS OptionLabel,
    {grid_value} AS TableComponentValue
FROM dbo.{_qident(store)} AS d
{proc_join}
LEFT JOIN ds
    ON ds.process_id = {process_id}
{option_join}
{grid_join}
WHERE NULLIF({process_id}, N'') IS NOT NULL
""".strip()


_BUILDERS = {
    'tan_csv_datasource_union': build_csv_datasource_union_sql,
    'tan_csv_ticket_master': build_csv_ticket_master_sql,
    'tan_csv_workflow_steps': build_csv_workflow_steps_sql,
    'tan_csv_form_values': build_csv_form_values_sql,
}


def ensure_csv_join_view_records(*, existing_tables: set[str] | None = None) -> list[TicketAnalysisNewSqlView]:
    saved: list[TicketAnalysisNewSqlView] = []
    for name, title, db_object in CSV_JOIN_VIEW_DEFINITIONS:
        body = _BUILDERS[name](existing_tables=existing_tables)
        obj, _ = TicketAnalysisNewSqlView.objects.update_or_create(
            name=name,
            defaults={
                'title': title,
                'sql_body': body,
                'db_object_name': db_object,
                'notes': 'JOIN views over tan_sftp_* CSV mirrors (process hub).',
            },
        )
        saved.append(obj)
    return saved


def deploy_csv_join_views(*, existing_tables: set[str] | None = None) -> dict[str, str]:
    del existing_tables
    from .ticket_analysis_new_sql_views import retire_tan_reporting_views

    dropped = retire_tan_reporting_views()
    return {'_retired': str(len(dropped))}
