"""
Fast capacity path for Power BI (minutes, not hours).

Old path: rematerialize tan_bi_capacity_YYYY_YYYY = every workflow STEP
× VMR/PMR/PSR (heavy SELECT INTO, often 30–180+ min on ops).

New path:
  1) tan_bi_capacity_ticket_YYYY_YYYY — ONE row per PROCESSID from datasources
  2) VW_TAN_PBI_CAPACITY_CURRENT = JOIN steps CURRENT ⋈ ticket attrs
  3) Delivery office/vm/ps also read ticket attrs

Requires an existing steps period table (tan_bi_ticket_steps_*), which ops
already has when workflow PBI view works.
"""
from __future__ import annotations

import logging
import re
import time

from django.db import connection

from .ticket_analysis_new_bi_capacity import (
    _first_dec,
    _txt,
)
from .ticket_analysis_new_bi_periods import (
    bi_create_periods,
    period_suffix,
    steps_table_name,
)
from .ticket_analysis_new_combined_sql import _qident, _sql_table
from .ticket_analysis_new_relational import existing_storage_table
from .ticket_analysis_new_type_views import _form_option_table, _project_expr

logger = logging.getLogger(__name__)

CAPACITY_TICKET_PREFIX = 'tan_bi_capacity_ticket_'


def _safe(name: str) -> str:
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or ''):
        raise ValueError(f'Unsafe SQL identifier: {name!r}')
    return name


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def capacity_ticket_table_name(year_from: int, year_to: int) -> str:
    return f'{CAPACITY_TICKET_PREFIX}{period_suffix(year_from, year_to)}'


def _object_exists(name: str, kind: str = 'U') -> bool:
    with connection.cursor() as cur:
        cur.execute('SELECT OBJECT_ID(%s, %s)', [f'dbo.{name}', kind])
        row = cur.fetchone()
    return bool(row and row[0])


def _capacity_branch_fast(
    *,
    table: str,
    ticket_type: str,
    stem: str,
    form_table: str,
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
    """Same metrics as full capacity branch, but LEFT JOIN labels once (no OUTER APPLY)."""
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
    project = _project_expr(stem, table=table)
    form = _qident(form_table) if form_table else ''
    label_join = ''
    request_label = 'CAST(NULL AS nvarchar(200))'
    approval_label = 'CAST(NULL AS nvarchar(200))'
    office_label = 'CAST(NULL AS nvarchar(200))'
    if form_table:
        # Deduped label map — avoids row explosion vs raw formconf join.
        form_map = f"""
(
    SELECT f._csv_ID AS csv_id,
           MAX(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N'')) AS option_label
    FROM dbo.{form} AS f WITH (NOLOCK)
    WHERE f._csv_ID IS NOT NULL AND f._csv_ID <> N''
    GROUP BY f._csv_ID
)"""
        label_join = f"""
LEFT JOIN {form_map} AS f_req
    ON f_req.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), {request_id})))
LEFT JOIN {form_map} AS f_appr
    ON f_appr.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), {approval_id})))
LEFT JOIN {form_map} AS f_off
    ON f_off.csv_id = LTRIM(RTRIM(CONVERT(nvarchar(80), {office_id})))
"""
        request_label = 'f_req.option_label'
        approval_label = 'f_appr.option_label'
        office_label = 'f_off.option_label'
    return f"""
SELECT
    N'{ticket_type}' AS ticket_type,
    CONVERT(nvarchar(128), LTRIM(RTRIM(d.PROCESSID))) AS process_id,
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
    {request_label} AS request_type,
    {approval_label} AS manager_approval,
    {office_label} AS general_office
FROM dbo.{_qident(table)} AS d WITH (NOLOCK)
{label_join}
WHERE d.PROCESSID IS NOT NULL AND d.PROCESSID <> N''
""".strip()


def build_capacity_ticket_attrs_sql(*, steps_table: str) -> str:
    """One row per PROCESSID; only tickets that appear in the steps period table."""
    steps = _safe(steps_table)
    vmr = existing_storage_table('TBL_WFVMR_DATASOURCE.csv') or _sql_table('TBL_WFVMR_DATASOURCE.csv')
    pmr = existing_storage_table('TBL_WFPMR_DATASOURCE.csv') or _sql_table('TBL_WFPMR_DATASOURCE.csv')
    psr = existing_storage_table('TBL_WFPSR_DATASOURCE.csv') or _sql_table('TBL_WFPSR_DATASOURCE.csv')
    form_table = _form_option_table()
    branches = [
        _capacity_branch_fast(
            table=vmr,
            ticket_type='VMR',
            stem='TBL_WFVMR_DATASOURCE',
            form_table=form_table,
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
        _capacity_branch_fast(
            table=pmr,
            ticket_type='PMR',
            stem='TBL_WFPMR_DATASOURCE',
            form_table=form_table,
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
        _capacity_branch_fast(
            table=psr,
            ticket_type='PSR',
            stem='TBL_WFPSR_DATASOURCE',
            form_table=form_table,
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
    # Deduplicate if a process appears in more than one datasource (keep first).
    return f"""
WITH raw_cap AS (
    {union}
),
ranked AS (
    SELECT
        raw_cap.*,
        ROW_NUMBER() OVER (
            PARTITION BY raw_cap.process_id
            ORDER BY raw_cap.ticket_type
        ) AS rn
    FROM raw_cap
    WHERE EXISTS (
        SELECT 1
        FROM dbo.{_q(steps)} AS s WITH (NOLOCK)
        WHERE s.[PROCESSID] = raw_cap.process_id
    )
)
SELECT
    ticket_type,
    CONVERT(nvarchar(128), process_id) AS process_id,
    project_id,
    project_name,
    disk_gb,
    sfp_count,
    hba_count,
    nic_core,
    cpu_core_count,
    vm_count,
    request_size_ps_tb,
    request_size_vm_tb,
    ps_count,
    ram,
    request_type,
    manager_approval,
    general_office
FROM ranked
WHERE rn = 1
""".strip()


def materialize_capacity_ticket_fast(
    *,
    year_from: int | None = None,
    year_to: int | None = None,
) -> dict:
    """Build thin ticket-level capacity table (typically seconds–few minutes)."""
    if connection.vendor != 'microsoft':
        return {'ok': False, 'error': 'SQL Server required'}

    pairs = bi_create_periods()
    if not pairs:
        return {'ok': False, 'error': 'No BI period'}
    y0, y1 = (year_from, year_to) if year_from and year_to else pairs[0]
    steps_t = steps_table_name(y0, y1)
    if not _object_exists(steps_t, 'U'):
        return {
            'ok': False,
            'error': f'Missing {steps_t}. Need steps period table first.',
        }

    dest = capacity_ticket_table_name(y0, y1)
    staging = _safe(f'_stgt_{dest}'[:100])
    old = _safe(f'_old_{dest}'[:100])
    stgv = _safe(f'_stgv_{dest}'[:100])
    body = build_capacity_ticket_attrs_sql(steps_table=steps_t)

    t0 = time.monotonic()
    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 180000')
        except Exception:
            pass
        for name in (staging, old):
            cur.execute(
                f'IF OBJECT_ID(N\'dbo.{name}\', N\'U\') IS NOT NULL '
                f'DROP TABLE dbo.{_q(name)}'
            )
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{stgv}\', N\'V\') IS NOT NULL DROP VIEW dbo.{_q(stgv)}'
        )
        logger.info('FAST capacity ticket: CREATE staging view…')
        cur.execute(f'CREATE VIEW dbo.{_q(stgv)} AS\n{body}')
        logger.info('FAST capacity ticket: SELECT INTO %s…', staging)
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
        # SELECT INTO can leave process_id as nvarchar(max) — shrink before indexing (1919).
        cur.execute(
            f"DELETE FROM dbo.{_q(dest)} WHERE process_id IS NULL OR LTRIM(RTRIM(process_id)) = N''"
        )
        try:
            cur.execute(
                f"""
                ALTER TABLE dbo.{_q(dest)} ALTER COLUMN [process_id] nvarchar(128) NOT NULL
                """
            )
        except Exception as alter_exc:
            logger.warning('FAST capacity ticket process_id shrink skipped on %s: %s', dest, alter_exc)
        try:
            cur.execute(
                f"""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{dest}')
                      AND (name = N'PK_{dest}' OR name = N'IX_{dest}_pid')
                )
                CREATE CLUSTERED INDEX [IX_{dest}_pid]
                    ON dbo.{_q(dest)} ([process_id]);
                """
            )
        except Exception as idx_exc:
            logger.warning('FAST capacity ticket index skipped on %s: %s', dest, idx_exc)
    elapsed = round(time.monotonic() - t0, 1)
    logger.info('FAST capacity ticket %s: %s rows in %ss', dest, count, elapsed)
    return {
        'ok': True,
        'table': dest,
        'rows': count,
        'seconds': elapsed,
        'period': f'{y0}-{y1}',
        'steps_table': steps_t,
    }


def build_pbi_capacity_join_sql(*, steps_src: str, ticket_attrs: str) -> str:
    """Power BI capacity (image 3) = steps ⋈ ticket attrs (no heavy rematerialize)."""
    st = _safe(steps_src)
    at = _safe(ticket_attrs)
    return f"""
SELECT
    a.disk_gb AS [disk space in GB],
    a.sfp_count AS [sfp count],
    a.hba_count AS [hba count],
    a.nic_core AS [NIC core],
    a.cpu_core_count AS [cpu core count],
    a.vm_count AS [vm],
    a.request_size_ps_tb AS [requst size ps in TB],
    a.request_size_vm_tb AS [requst size vm in TB],
    a.ps_count AS [ps],
    a.request_type AS [request type],
    a.manager_approval AS [manager approval],
    a.ram AS [ram],
    COALESCE(NULLIF(s.[Ticket Type], N''), a.ticket_type) AS [ticket type],
    CONCAT(
        CONVERT(nvarchar(80), s.[PROCESSID]),
        N' / ',
        CONVERT(nvarchar(80), s.[Ticket ID])
    ) AS [process id/ order id],
    s.[Current Status] AS [state],
    s.[Status] AS [status],
    COALESCE(NULLIF(s.[Project Name], N''), NULLIF(a.project_name, N'')) AS [project name],
    a.project_id AS [project id],
    s.[Create Time] AS [create date],
    s.[Last Step Time] AS [last modification],
    s.[Age] AS [ticket age],
    s.[Step Age] AS [step age],
    s.[Action] AS [step name],
    s.[Ticket ID] AS [ticket id],
    a.general_office AS [general office],
    s.[Title] AS [title],
    s.[Current Assignee] AS [assignee],
    s.[Assign To] AS [assigne to(proccessor)],
    s.[Start Time] AS [enter date of each step],
    a.request_size_ps_tb AS [request size ps in TB],
    a.request_size_vm_tb AS [request size vm in TB],
    s.[PROCESSID] AS [process id],
    s.[Ticket ID] AS [order id],
    s.[Assign To] AS [assigne to (processor)],
    s.[Create Year] AS [create year],
    s.[Create Period] AS [create period]
FROM dbo.{_q(st)} AS s WITH (NOLOCK)
INNER JOIN dbo.{_q(at)} AS a WITH (NOLOCK)
    ON a.process_id = s.[PROCESSID]
""".strip()


def build_pbi_delivery_with_ticket_attrs_sql(*, steps_src: str, ticket_attrs: str) -> str:
    st = _safe(steps_src)
    at = _safe(ticket_attrs)
    return f"""
WITH hdr AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        s.[PROCESSID] AS process_id,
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
    WHERE (
        CHARINDEX(N'Confirm', s.[Action]) > 0
        OR CHARINDEX(N'Confirm', s.[Next Phase]) > 0
        OR CHARINDEX(N'Confirm', s.[Phase]) > 0
        OR CHARINDEX(N'Confirm', s.[Status]) > 0
    )
      AND s.[Start Time] IS NOT NULL
    GROUP BY s.[Ticket ID]
)
SELECT
    h.ticket_id AS [Ticket ID],
    h.title AS [Title],
    h.workflow_name AS [Workflow Name],
    COALESCE(NULLIF(h.project_name, N''), NULLIF(a.project_name, N'')) AS [Project Name],
    h.create_time AS [Create Time],
    h.create_time_jalali AS [Create Time (Jalali)],
    h.manager AS [Manager],
    cf.confirm_start AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    a.general_office AS [General Office],
    a.ps_count AS [Server Count],
    a.vm_count AS [VM Count],
    CASE
        WHEN h.create_time IS NOT NULL AND cf.confirm_start IS NOT NULL
            THEN DATEDIFF_BIG(SECOND, h.create_time, cf.confirm_start)
        ELSE NULL
    END AS [Delivery Duration]
FROM hdr AS h
INNER JOIN confirm AS cf
    ON cf.ticket_id = h.ticket_id
LEFT JOIN dbo.{_q(at)} AS a WITH (NOLOCK)
    ON a.process_id = h.process_id
OUTER APPLY dbo.tan_shamsi(cf.confirm_start) AS shamsi_start
""".strip()
