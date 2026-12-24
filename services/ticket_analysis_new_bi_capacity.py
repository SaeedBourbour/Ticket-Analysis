"""
Capacity view for VM, physical server, and PSR tickets.

One row per workflow step. Disk, CPU, RAM, SFP, HBA, and NIC come from the
datasource columns (the same numbers DATASTORE stores under field ids for the
few tickets it covers). General Office is the dropdown id on the ticket,
resolved to a UM group name when that id is a group, otherwise to the form
option label. The view reads tan_sftp_* and is recreated on each 5-hour load.
"""
from __future__ import annotations

import logging

from django.db import connection

from .ticket_analysis_new_bi_periods import create_year_range_predicate
from .ticket_analysis_new_bi_view import (
    _ensure_form_option_index,
    _name_lookup_sql,
    create_period_exprs,
)
from .ticket_analysis_new_combined_sql import (
    _optional_text,
    _qident,
    _record_table_name,
    record_row_id_expr,
    record_step_order_desc_sql,
    record_step_order_sql,
    _sql_table,
)
from .ticket_analysis_new_relational import existing_storage_table
from .ticket_analysis_new_type_views import _form_option_table, _physical_column, _project_expr

logger = logging.getLogger(__name__)

VIEW_NAME = 'VW_TAN_BI_CAPACITY'


def _dec(table: str, column: str, alias: str = 'd') -> str:
    phys = _physical_column(table, column)
    if not phys:
        return 'CAST(NULL AS decimal(18, 4))'
    return (
        'TRY_CONVERT(decimal(18, 4), NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), '
        f'{alias}.{_qident(phys)}))), N\'\'))'
    )


def _first_dec(table: str, columns: tuple[str, ...]) -> str:
    parts = []
    for column in columns:
        expr = _dec(table, column)
        if expr.startswith('CAST(NULL'):
            continue
        parts.append(expr)
    if not parts:
        return 'CAST(NULL AS decimal(18, 4))'
    if len(parts) == 1:
        return parts[0]
    return f"COALESCE({', '.join(parts)})"


def _txt(table: str, column: str, alias: str = 'd') -> str:
    phys = _physical_column(table, column)
    if not phys:
        return 'CAST(NULL AS nvarchar(200))'
    return (
        'NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), '
        f'{alias}.{_qident(phys)}))), N\'\')'
    )


def _label_apply(form_table: str, id_expr: str, alias: str) -> str:
    return f"""
OUTER APPLY (
    SELECT TOP (1) NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N'') AS option_label
    FROM dbo.{_qident(form_table)} AS f WITH (NOLOCK)
    WHERE f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), {id_expr})))
    ORDER BY f.tan_row_id DESC
) AS {alias}
""".strip()


def _group_name_apply(group_table: str, id_expr: str, alias: str) -> str:
    if not group_table:
        return ''
    return f"""
OUTER APPLY (
    SELECT TOP (1)
        COALESCE(
            NULLIF(LTRIM(RTRIM(g.FULLNAME)), N''),
            NULLIF(LTRIM(RTRIM(g.GROUP_NAME)), N'')
        ) AS group_name
    FROM dbo.{_qident(group_table)} AS g WITH (NOLOCK)
    WHERE g.PROCESSID = d.PROCESSID
      AND g.GROUP_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), {id_expr})))
) AS {alias}
""".strip()


def _capacity_branch(
    *,
    table: str,
    ticket_type: str,
    stem: str,
    form_table: str,
    group_table: str,
    disk_cols: tuple[str, ...],
    sfp_cols: tuple[str, ...],
    hba_cols: tuple[str, ...],
    nic_cols: tuple[str, ...],
    cpu_cols: tuple[str, ...],
    ram_cols: tuple[str, ...],
    vm_cols: tuple[str, ...],
    ps_cols: tuple[str, ...],
    ps_tb_cols: tuple[str, ...],
    vm_tb_from_disk: bool,
    request_col: str,
    approval_col: str,
    office_cols: tuple[str, ...],
) -> str:
    disk = _first_dec(table, disk_cols)
    vm_tb = (
        f'CAST(({disk}) / 1024.0 AS decimal(18, 4))'
        if vm_tb_from_disk
        else 'CAST(NULL AS decimal(18, 4))'
    )
    office_ids = [_txt(table, column) for column in office_cols]
    office_ids = [expr for expr in office_ids if not expr.startswith('CAST(NULL')]
    if not office_ids:
        office_id = 'CAST(NULL AS nvarchar(80))'
    elif len(office_ids) == 1:
        office_id = office_ids[0]
    else:
        office_id = f"COALESCE({', '.join(office_ids)})"
    request_id = _txt(table, request_col)
    approval_id = _txt(table, approval_col)
    group_apply = _group_name_apply(group_table, 'office.office_id', 'office_group')
    group_name = 'office_group.group_name' if group_table else 'CAST(NULL AS nvarchar(300))'
    project = _project_expr(stem, table=table)
    return f"""
SELECT
    N'{ticket_type}' AS ticket_type,
    d.PROCESSID AS process_id,
    {_txt(table, 'PROJECTID')} AS project_id,
    {project} AS project_name,
    {disk} AS disk_gb,
    {_first_dec(table, sfp_cols)} AS sfp_count,
    {_first_dec(table, hba_cols)} AS hba_count,
    {_first_dec(table, nic_cols)} AS nic_core,
    {_first_dec(table, cpu_cols)} AS cpu_core_count,
    {_first_dec(table, vm_cols)} AS vm_count,
    {_first_dec(table, ps_tb_cols)} AS request_size_ps_tb,
    {vm_tb} AS request_size_vm_tb,
    {_first_dec(table, ps_cols)} AS ps_count,
    {_first_dec(table, ram_cols)} AS ram,
    request_opt.option_label AS request_type,
    approval_opt.option_label AS manager_approval,
    COALESCE({group_name}, office_opt.option_label) AS general_office
FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
CROSS APPLY (SELECT {office_id} AS office_id) AS office
CROSS APPLY (SELECT {request_id} AS request_id) AS request_id
CROSS APPLY (SELECT {approval_id} AS approval_id) AS approval_id
{_label_apply(form_table, 'request_id.request_id', 'request_opt')}
{_label_apply(form_table, 'approval_id.approval_id', 'approval_opt')}
{_label_apply(form_table, 'office.office_id', 'office_opt')}
{group_apply}
""".strip()


def build_vw_tan_bi_capacity_sql(
    *,
    year_from: int | None = None,
    year_to: int | None = None,
) -> str:
    vmr = existing_storage_table('TBL_WFVMR_DATASOURCE.csv') or _sql_table('TBL_WFVMR_DATASOURCE.csv')
    pmr = existing_storage_table('TBL_WFPMR_DATASOURCE.csv') or _sql_table('TBL_WFPMR_DATASOURCE.csv')
    psr = existing_storage_table('TBL_WFPSR_DATASOURCE.csv') or _sql_table('TBL_WFPSR_DATASOURCE.csv')
    form_table = _form_option_table()
    group_table = existing_storage_table('TBL_UM_GROUP.csv') or ''
    user_table = existing_storage_table('TBL_UM_USER.csv') or ''
    rec_table = _record_table_name(existing_tables=None)
    proc_table = existing_storage_table('NF_SYS_PROCESS.csv') or _sql_table('NF_SYS_PROCESS.csv')
    rec = _qident(rec_table)
    proc = _qident(proc_table)
    record_id = record_row_id_expr('r', rec_table)
    step_order = record_step_order_sql(rec_table, 'r')
    step_order_desc = record_step_order_desc_sql(rec_table, 'r')
    operate = _optional_text(rec_table, 'OPERATETIME', 'r')
    action = _optional_text(rec_table, 'PERFORMMETHOD', 'r')
    assign_to = _optional_text(rec_table, 'ASSIGNTO', 'r')
    assignee_user_apply, assignee_group_apply, assignee_name = _name_lookup_sql(
        token_expr='p.PARTICIPANT',
        process_expr='p.PROCESSID',
        user_table=user_table,
        group_table=group_table,
        alias='cur',
    )
    assign_user_apply, assign_group_apply, assign_name = _name_lookup_sql(
        token_expr='s.assign_to',
        process_expr='s.process_id',
        user_table=user_table,
        group_table=group_table,
        alias='asg',
    )
    create_dt = "TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N''))"
    period_filter = ''
    if year_from is not None and year_to is not None:
        period_filter = ' AND ' + create_year_range_predicate(create_dt, year_from, year_to)
    like_mci = "N'MCI-%%'"
    branches = [
        _capacity_branch(
            table=vmr,
            ticket_type='VMR',
            stem='TBL_WFVMR_DATASOURCE',
            form_table=form_table,
            group_table=group_table,
            disk_cols=('CVMRDISKPERGB_',),
            sfp_cols=(),
            hba_cols=(),
            nic_cols=('CVMRNICMODI_',),
            cpu_cols=('CVMRCPUPRECORE_',),
            ram_cols=('CVMRRAMPER_', 'CVMRRAM_'),
            vm_cols=('CVMRVMQUANTITY_',),
            ps_cols=(),
            ps_tb_cols=(),
            vm_tb_from_disk=True,
            request_col='CVMREQUESTTYPE_',
            approval_col='VMRMANAPPROVE_',
            office_cols=('CVMRGNRLOFFICEDD_', 'CVMROFFICENAME_'),
        ),
        _capacity_branch(
            table=pmr,
            ticket_type='PMR',
            stem='TBL_WFPMR_DATASOURCE',
            form_table=form_table,
            group_table=group_table,
            disk_cols=('CPMRDISKSPACEINGB_', 'CPMRDISKSPACE_'),
            sfp_cols=('CPMRSFPCOUNT_', 'CPMRSFP_'),
            hba_cols=('CPMRHBACPUNT_', 'CPMRHBA_'),
            nic_cols=('APMRNICCOUNT_', 'CPMRNICCOUNT_'),
            cpu_cols=('CPMRCPUCORECOUNT_', 'CPMRCPUCPRECOUNT_'),
            ram_cols=('CPMRRAMINGB_', 'CPMRRAMGB_'),
            vm_cols=(),
            ps_cols=('CPMRSERVERCOUNT_',),
            ps_tb_cols=('CPMRREQUESTEDSIZE_',),
            vm_tb_from_disk=False,
            request_col='CPMRREQUESTTYPE_',
            approval_col='MANPMROPERMODE_',
            office_cols=('CPMRGNRLOFFICEDD_', 'CPMROFFICENAME_'),
        ),
        _capacity_branch(
            table=psr,
            ticket_type='PSR',
            stem='TBL_WFPSR_DATASOURCE',
            form_table=form_table,
            group_table=group_table,
            disk_cols=(),
            sfp_cols=(),
            hba_cols=(),
            nic_cols=(),
            cpu_cols=(),
            ram_cols=(),
            vm_cols=(),
            ps_cols=(),
            ps_tb_cols=(),
            vm_tb_from_disk=False,
            request_col='CRREQUESTTYPECREATE_',
            approval_col='BWMANAGEROPERATIONMODE_',
            office_cols=('BWCRGENERALOFFICE_',),
        ),
    ]
    union = '\nUNION ALL\n'.join(branches)
    create_period = create_period_exprs('hdr.create_time')
    return f"""
WITH period_process AS (
    SELECT p.PROCESSID AS process_id
    FROM dbo.{proc} AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE {like_mci}
      AND {create_dt} IS NOT NULL
      {period_filter}
),
cap AS (
    {union}
),
steps AS (
    SELECT
        r.PROCESSID AS process_id,
        TRY_CONVERT(datetime2, NULLIF({operate}, N'')) AS end_time,
        NULLIF({action}, N'') AS step_name,
        NULLIF({assign_to}, N'') AS assign_to,
        {record_id} AS record_id,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order}
        ) AS step_no,
        LAG(TRY_CONVERT(datetime2, NULLIF({operate}, N''))) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order}
        ) AS prev_end_time,
        FIRST_VALUE(NULLIF({action}, N'')) OVER (
            PARTITION BY r.PROCESSID
            ORDER BY {step_order_desc}
        ) AS current_status
    FROM dbo.{rec} AS r WITH (NOLOCK)
    INNER JOIN period_process AS pp
        ON pp.process_id = r.PROCESSID
    WHERE r.PROCESSID IS NOT NULL
      AND r.PROCESSID <> N''
      AND EXISTS (
          SELECT 1 FROM cap WHERE cap.process_id = r.PROCESSID
      )
)
SELECT
    cap.disk_gb AS [disk space in GB],
    cap.sfp_count AS [sfp count],
    cap.hba_count AS [hba count],
    cap.nic_core AS [NIC core],
    cap.cpu_core_count AS [cpu core count],
    cap.vm_count AS [vm],
    cap.request_size_ps_tb AS [request size ps in TB],
    cap.request_size_vm_tb AS [request size vm in TB],
    cap.ps_count AS [ps],
    cap.request_type AS [request type],
    cap.manager_approval AS [manager approval],
    cap.ram AS [ram],
    cap.ticket_type AS [ticket type],
    cap.process_id AS [process id],
    p.ORDERID AS [order id],
    CASE
        WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
            THEN N'Completed'
        WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (
            N'abort', N'aborted', N'deleted', N'cancelled', N'canceled'
        ) THEN N'Aborted'
        ELSE N'Running'
    END AS [state],
    s.current_status AS [status],
    NULLIF(cap.project_name, N'') AS [project name],
    cap.project_id AS [project id],
    hdr.create_time AS [create date],
    {create_period['year']} AS [create year],
    {create_period['period_start']} AS [create period start year],
    {create_period['period_label']} AS [create period],
    TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.LASTUPDATETIME)), N'')) AS [last modification],
    DATEDIFF_BIG(SECOND, hdr.create_time, COALESCE(hdr.finish_time, SYSDATETIME())) AS [ticket age],
    DATEDIFF_BIG(SECOND, step_bounds.enter_date, COALESCE(s.end_time, SYSDATETIME())) AS [step age],
    s.step_name AS [step name],
    p.ORDERID AS [ticket id],
    cap.general_office AS [general office],
    NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS [title],
    {assignee_name} AS [assignee],
    {assign_name} AS [assigne to (processor)],
    step_bounds.enter_date AS [enter date of each step]
FROM steps AS s
INNER JOIN cap
    ON cap.process_id = s.process_id
INNER JOIN dbo.{proc} AS p WITH (NOLOCK)
    ON p.PROCESSID = s.process_id
INNER JOIN period_process AS pp
    ON pp.process_id = p.PROCESSID
CROSS APPLY (
    SELECT
        {create_dt} AS create_time,
        CASE
            WHEN LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) IN (N'completed', N'complete', N'closed', N'done')
                THEN TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N''))
            ELSE NULL
        END AS finish_time
) AS hdr
CROSS APPLY (
    SELECT CASE
        WHEN s.step_no = 1 THEN hdr.create_time
        ELSE s.prev_end_time
    END AS enter_date
) AS step_bounds
{assignee_user_apply}
{assignee_group_apply}
{assign_user_apply}
{assign_group_apply}
WHERE p.ORDERID LIKE {like_mci}
""".strip()


def deploy_vw_tan_bi_capacity(*, current_only: bool = False) -> str:
    """Materialize CreateDate period tables/views and rebuild the union view."""
    if connection.vendor != 'microsoft':
        return ''
    from .ticket_analysis_new_bi_periods import bi_create_periods, refresh_bi_capacity_periods

    pairs = bi_create_periods()
    if current_only and pairs:
        pairs = [pairs[0]]
    counts = refresh_bi_capacity_periods(periods=pairs)
    logger.info('Deployed %s periods: %s', VIEW_NAME, counts)
    return VIEW_NAME
