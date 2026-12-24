"""Deploy dbo.VW_RejectTickets — reject history for NR/VMR/PMR/PSR/OCP/OSR/PRJ.

SQL is loaded from (first hit wins):
  1) services/sql/*.sql   (ships with the Python package — preferred on ops)
  2) ops/sql/*.sql
  3) embedded fallback strings (so missing files never break deploy)
"""
from __future__ import annotations

import logging
from pathlib import Path

from django.db import connection

logger = logging.getLogger(__name__)

VIEW_NAME = 'VW_RejectTickets'
BASE_VIEW = 'VW_TAN_REJECT_BY_TARGET_TEAMS'
LAST3M_VIEW = 'VW_TAN_REJECT_BY_TARGET_TEAMS_LAST_3M'
LIVE_TABLE = 'tan_reject_tickets_live'

_SERVICES_DIR = Path(__file__).resolve().parent
_APP_ROOT = _SERVICES_DIR.parent

_BASE_SQL_NAME = 'deploy_vw_tan_reject_by_security_ism_herasat.sql'
_ALIAS_SQL_NAME = 'deploy_vw_reject_tickets.sql'


def _sql_candidates(filename: str) -> tuple[Path, ...]:
    return (
        _SERVICES_DIR / 'sql' / filename,
        _APP_ROOT / 'ops' / 'sql' / filename,
    )


def _split_batches(sql_text: str) -> list[str]:
    batches: list[str] = []
    buf: list[str] = []
    for line in sql_text.splitlines():
        if line.strip().upper() == 'GO':
            chunk = '\n'.join(buf).strip()
            if chunk:
                batches.append(chunk)
            buf = []
        else:
            buf.append(line)
    chunk = '\n'.join(buf).strip()
    if chunk:
        batches.append(chunk)
    return batches


def _exec_sql_text(sql_text: str, *, label: str) -> None:
    batches = _split_batches(sql_text)
    logger.info('Executing %s (%s batch(es))', label, len(batches))
    with connection.cursor() as cur:
        for i, batch in enumerate(batches, start=1):
            try:
                cur.execute(batch)
            except Exception:
                logger.exception('%s batch %s/%s failed', label, i, len(batches))
                raise


def _read_sql_file(filename: str) -> tuple[str | None, Path | None]:
    for path in _sql_candidates(filename):
        if path.is_file():
            return path.read_text(encoding='utf-8-sig'), path
    return None, None


def _embedded_base_sql() -> str:
    """Minimal self-contained base views (same logic as ops/sql file)."""
    return r"""
SET NOCOUNT ON;

IF OBJECT_ID(N'dbo.PBI_UM_Group', N'U') IS NULL
BEGIN
    IF OBJECT_ID(N'dbo.tan_sftp_TBL_UM_GROUP', N'U') IS NOT NULL
    BEGIN
        SELECT
            LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))) AS GROUP_ID,
            MAX(CONVERT(nvarchar(400), COALESCE(
                NULLIF(LTRIM(RTRIM(GROUP_NAME)), N''),
                NULLIF(LTRIM(RTRIM(FULLNAME)), N'')
            ))) AS GROUP_NAME,
            MAX(CONVERT(nvarchar(400), NULLIF(LTRIM(RTRIM(FULLNAME)), N''))) AS FULLNAME
        INTO dbo.PBI_UM_Group
        FROM dbo.tan_sftp_TBL_UM_GROUP WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))), N'') IS NOT NULL
        GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID)));

        CREATE UNIQUE CLUSTERED INDEX PK_PBI_UM_Group
            ON dbo.PBI_UM_Group (GROUP_ID)
            WITH (DATA_COMPRESSION = PAGE);
    END
    ELSE
    BEGIN
        CREATE TABLE dbo.PBI_UM_Group (
            GROUP_ID NVARCHAR(80) NOT NULL,
            GROUP_NAME NVARCHAR(400) NULL,
            FULLNAME NVARCHAR(400) NULL,
            CONSTRAINT PK_PBI_UM_Group PRIMARY KEY CLUSTERED (GROUP_ID)
        ) WITH (DATA_COMPRESSION = PAGE);
    END
END
GO

IF OBJECT_ID(N'dbo.PBI_WorkitemName', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.PBI_WorkitemName (
        [StepId] NVARCHAR(80) NOT NULL,
        [StepName] NVARCHAR(500) NULL,
        CONSTRAINT PK_PBI_WorkitemName PRIMARY KEY CLUSTERED ([StepId])
    ) WITH (DATA_COMPRESSION = PAGE);
END
GO

IF OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS', N'U') IS NULL
   OR OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS_RECORD', N'U') IS NULL
BEGIN
    RAISERROR(N'tan_sftp_NF_SYS_PROCESS / _RECORD missing. Run SFTP import first.', 16, 1);
END
GO

IF OBJECT_ID(N'dbo.VW_TAN_REJECT_TARGET_TEAMS', N'V') IS NOT NULL
    DROP VIEW dbo.VW_TAN_REJECT_TARGET_TEAMS;
GO

CREATE VIEW dbo.VW_TAN_REJECT_TARGET_TEAMS
AS
SELECT DISTINCT
    CONVERT(nvarchar(40), g.GROUP_ID) AS group_id,
    g.GROUP_NAME AS sdm_group_name,
    g.FULLNAME AS sdm_group_fullname,
    CASE
        WHEN UPPER(REPLACE(REPLACE(g.GROUP_NAME, N'_', N'-'), N' ', N''))
             LIKE N'%ICS-SM-REQUESTANALYZE%'
          OR UPPER(REPLACE(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-'), N' ', N''))
             LIKE N'%ICS-SM-REQUESTANALYZE%'
            THEN N'ICS-SM-RequestAnalyze'
        WHEN UPPER(REPLACE(g.GROUP_NAME, N'_', N'-')) = N'MCI-SECURITY-APPROVER'
          OR UPPER(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-')) = N'MCI-SECURITY-APPROVER'
            THEN N'MCI-Security-Approver'
        WHEN g.GROUP_NAME LIKE N'%ایمنی شبکه%'
          OR ISNULL(g.FULLNAME, N'') LIKE N'%ایمنی شبکه%'
          OR UPPER(g.GROUP_NAME) LIKE N'%HERASAT%'
          OR UPPER(ISNULL(g.FULLNAME, N'')) LIKE N'%HERASAT%'
            THEN N'اداره کل ایمنی شبکه'
        ELSE NULL
    END AS team_display_name
FROM dbo.PBI_UM_Group AS g WITH (NOLOCK)
WHERE
    UPPER(REPLACE(REPLACE(g.GROUP_NAME, N'_', N'-'), N' ', N'')) LIKE N'%ICS-SM-REQUESTANALYZE%'
 OR UPPER(REPLACE(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-'), N' ', N'')) LIKE N'%ICS-SM-REQUESTANALYZE%'
 OR UPPER(REPLACE(g.GROUP_NAME, N'_', N'-')) = N'MCI-SECURITY-APPROVER'
 OR UPPER(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-')) = N'MCI-SECURITY-APPROVER'
 OR g.GROUP_NAME LIKE N'%ایمنی شبکه%'
 OR ISNULL(g.FULLNAME, N'') LIKE N'%ایمنی شبکه%'
 OR UPPER(g.GROUP_NAME) LIKE N'%HERASAT%'
 OR UPPER(ISNULL(g.FULLNAME, N'')) LIKE N'%HERASAT%';
GO

CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS
AS
WITH ticket AS (
    SELECT
        LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSID))) AS process_id,
        LTRIM(RTRIM(CONVERT(nvarchar(128), p.ORDERID))) AS ticket_id,
        NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS ticket_title,
        CASE
            WHEN p.ORDERID LIKE N'MCI-NR-%'  THEN N'NR'
            WHEN p.ORDERID LIKE N'MCI-VMR-%' THEN N'VMR'
            WHEN p.ORDERID LIKE N'MCI-PMR-%' THEN N'PMR'
            WHEN p.ORDERID LIKE N'MCI-PSR-%' THEN N'PSR'
            WHEN p.ORDERID LIKE N'MCI-OCP-%' THEN N'OCP'
            WHEN p.ORDERID LIKE N'MCI-OSR-%' THEN N'OSR'
            WHEN p.ORDERID LIKE N'MCI-PRJ-%' THEN N'PRJ'
            ELSE NULL
        END AS ticket_type,
        CASE
            WHEN p.ORDERID LIKE N'MCI-NR-%'  THEN N'Network Request (NR)'
            WHEN p.ORDERID LIKE N'MCI-VMR-%' THEN N'VM Request (VMR)'
            WHEN p.ORDERID LIKE N'MCI-PMR-%' THEN N'Physical Machine Request (PMR)'
            WHEN p.ORDERID LIKE N'MCI-PSR-%' THEN N'PaaS Request (PSR)'
            WHEN p.ORDERID LIKE N'MCI-OCP-%' THEN N'OCP / OPS Request'
            WHEN p.ORDERID LIKE N'MCI-OSR-%' THEN N'OS Request (OSR)'
            WHEN p.ORDERID LIKE N'MCI-PRJ-%' THEN N'Project Request (PRJ)'
            ELSE NULL
        END AS process_name,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), p.TEMPLATENAME))), N'') AS template_step_id,
        NULLIF(LTRIM(RTRIM(p.PROCESSSTATUS)), N'') AS process_status,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS create_time,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')) AS end_time
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE N'MCI-NR-%'
       OR p.ORDERID LIKE N'MCI-VMR-%'
       OR p.ORDERID LIKE N'MCI-PMR-%'
       OR p.ORDERID LIKE N'MCI-PSR-%'
       OR p.ORDERID LIKE N'MCI-OCP-%'
       OR p.ORDERID LIKE N'MCI-OSR-%'
       OR p.ORDERID LIKE N'MCI-PRJ-%'
),
reject_rows AS (
    SELECT
        r.tan_row_id,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.PROCESSID))) AS process_id,
        NULLIF(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS reject_action,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS reject_at,
        NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS operator_name,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.OPERATORID))), N'') AS operator_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMID))), N'') AS workitem_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMNAME))), N'') AS workitem_name_raw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.STEPID))), N'') AS step_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))), N'') AS next_step_raw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), r.MEMO))), N'') AS reject_comment
    FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
    WHERE r.PERFORMMETHOD LIKE N'Reject%'
),
reject_enriched AS (
    SELECT
        r.*,
        COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) AS phase_name,
        gassign.ASSIGNTO AS lookback_assign_raw,
        REPLACE(SUBSTRING(LTRIM(gassign.ASSIGNTO), 7, 80), N';', N'') AS lookback_group_id,
        tg_lb.team_display_name AS lookback_team
    FROM reject_rows AS r
    LEFT JOIN dbo.PBI_WorkitemName AS ph WITH (NOLOCK)
        ON ph.StepId = COALESCE(r.workitem_name_raw, r.workitem_id, r.step_id)
    LEFT JOIN dbo.PBI_WorkitemName AS nx WITH (NOLOCK)
        ON nx.StepId = r.next_step_raw
    OUTER APPLY (
        SELECT TOP (1)
            r2.ASSIGNTO
        FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r2 WITH (NOLOCK)
        WHERE r2.PROCESSID = r.process_id
          AND r.reject_at IS NOT NULL
          AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r2.OPERATETIME)), N'')) <= r.reject_at
          AND LOWER(LEFT(LTRIM(r2.ASSIGNTO), 6)) = N'group:'
          AND EXISTS (
                SELECT 1
                FROM dbo.VW_TAN_REJECT_TARGET_TEAMS AS tg0
                WHERE tg0.group_id = REPLACE(SUBSTRING(LTRIM(r2.ASSIGNTO), 7, 80), N';', N'')
                  AND tg0.team_display_name IS NOT NULL
          )
        ORDER BY
            TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r2.OPERATETIME)), N'')) DESC,
            r2.tan_row_id DESC
    ) AS gassign
    LEFT JOIN dbo.VW_TAN_REJECT_TARGET_TEAMS AS tg_lb
        ON tg_lb.group_id = REPLACE(SUBSTRING(LTRIM(gassign.ASSIGNTO), 7, 80), N';', N'')
),
reject_with_team AS (
    SELECT
        e.*,
        CASE
            WHEN e.phase_name LIKE N'%Security Check%'
              OR e.phase_name LIKE N'%Security Approver%'
                THEN N'MCI-Security-Approver'
            WHEN e.phase_name LIKE N'%Herasat%'
              OR e.phase_name LIKE N'%ایمنی%'
                THEN N'اداره کل ایمنی شبکه'
            WHEN e.phase_name LIKE N'%Request Analyze%'
              OR e.phase_name LIKE N'%RequestAnalyze%'
                THEN N'ICS-SM-RequestAnalyze'
            ELSE e.lookback_team
        END AS team_display_name
    FROM reject_enriched AS e
),
dedup AS (
    SELECT
        x.*,
        ROW_NUMBER() OVER (
            PARTITION BY
                x.process_id,
                x.reject_at,
                x.reject_action,
                x.operator_id,
                x.workitem_name_raw,
                x.team_display_name
            ORDER BY x.tan_row_id
        ) AS rn
    FROM reject_with_team AS x
    WHERE x.team_display_name IS NOT NULL
)
SELECT
    t.ticket_id AS [شناسه درخواست],
    t.ticket_type AS [نوع درخواست],
    t.ticket_title AS [عنوان درخواست],
    COALESCE(wf.StepName, t.process_name, t.template_step_id, N'-') AS [نام فرایند],
    COALESCE(d.phase_name, d.workitem_name_raw, d.workitem_id, d.step_id, N'-')
        AS [مرحله ثبت Reject],
    d.team_display_name AS [تیم یا واحد ثبت‌کننده Reject],
    COALESCE(tg.sdm_group_name, d.lookback_assign_raw, N'-') AS [نام گروه SDM],
    d.reject_at AS [تاریخ و ساعت ثبت اکشن],
    d.reject_action AS [نوع اکشن Reject],
    COALESCE(d.reject_comment, N'') AS [متن کامل کامنت Reject],
    d.operator_name AS [اپراتور ثبت‌کننده],
    d.operator_id AS [شناسه اپراتور],
    t.process_id AS [PROCESSID],
    t.process_status AS [وضعیت فعلی فرایند],
    t.create_time AS [زمان ایجاد درخواست],
    t.end_time AS [زمان پایان فرایند],
    CASE
        WHEN NULLIF(t.process_id, N'') IS NULL THEN NULL
        ELSE CONCAT(
            N'https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId=',
            t.process_id,
            N'&isAuto='
        )
    END AS [OpenInSDM],
    d.tan_row_id AS [record_row_id]
FROM dedup AS d
INNER JOIN ticket AS t
    ON t.process_id = d.process_id
OUTER APPLY (
    SELECT TOP (1)
        tg0.sdm_group_name
    FROM dbo.VW_TAN_REJECT_TARGET_TEAMS AS tg0
    WHERE tg0.team_display_name = d.team_display_name
    ORDER BY
        CASE WHEN tg0.group_id = d.lookback_group_id THEN 0 ELSE 1 END,
        tg0.group_id
) AS tg
LEFT JOIN dbo.PBI_WorkitemName AS wf WITH (NOLOCK)
    ON wf.StepId = t.template_step_id
WHERE d.rn = 1
  AND t.ticket_type IS NOT NULL;
GO

CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_LAST_3M
AS
SELECT *
FROM dbo.VW_TAN_REJECT_BY_TARGET_TEAMS
WHERE [تاریخ و ساعت ثبت اکشن] >= DATEADD(MONTH, -3, SYSUTCDATETIME());
GO
"""


def _thin_reject_views_sql() -> str:
    """Fast SSMS/BI surfaces — always read the materialized live table."""
    return rf"""
SET NOCOUNT ON;

IF OBJECT_ID(N'dbo.{LIVE_TABLE}', N'U') IS NULL
BEGIN
    RAISERROR(N'{LIVE_TABLE} missing — run refresh_reject_tickets_live first.', 16, 1);
END
GO

CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_LAST_3M
AS
SELECT
    [شناسه درخواست],
    [نوع درخواست],
    [عنوان درخواست],
    [نام فرایند],
    [مرحله ثبت Reject],
    [تیم یا واحد ثبت‌کننده Reject],
    [نام گروه SDM],
    [تاریخ و ساعت ثبت اکشن],
    [نوع اکشن Reject],
    [متن کامل کامنت Reject],
    [اپراتور ثبت‌کننده],
    [شناسه اپراتور],
    [PROCESSID],
    [وضعیت فعلی فرایند],
    [زمان ایجاد درخواست],
    [زمان پایان فرایند],
    [OpenInSDM],
    [record_row_id]
FROM dbo.[{LIVE_TABLE}] WITH (NOLOCK);
GO

CREATE OR ALTER VIEW dbo.VW_RejectTickets
AS
SELECT
    v.[شناسه درخواست]                         AS [شناسه درخواست],
    v.[نوع درخواست]                           AS [نوع درخواست],
    v.[عنوان درخواست]                         AS [عنوان درخواست],
    v.[نام فرایند]                            AS [نام فرایند],
    v.[مرحله ثبت Reject]                      AS [مرحله ثبت Reject],
    v.[تیم یا واحد ثبت‌کننده Reject]          AS [تیم یا واحد ثبت‌کننده Reject],
    v.[تاریخ و ساعت ثبت اکشن]                 AS [تاریخ و ساعت ثبت اکشن],
    v.[متن کامل کامنت Reject]                 AS [متن کامل و کامنت علت Reject],
    v.[شناسه درخواست]                         AS [TicketId],
    v.[نوع درخواست]                           AS [TicketType],
    v.[عنوان درخواست]                         AS [TicketTitle],
    v.[نام فرایند]                            AS [ProcessName],
    v.[مرحله ثبت Reject]                      AS [RejectStage],
    v.[تیم یا واحد ثبت‌کننده Reject]          AS [RejectingTeam],
    v.[تاریخ و ساعت ثبت اکشن]                 AS [RejectAt],
    v.[متن کامل کامنت Reject]                 AS [RejectComment],
    v.[نوع اکشن Reject]                       AS [RejectAction],
    v.[اپراتور ثبت‌کننده]                     AS [OperatorName],
    v.[نام گروه SDM]                          AS [SdmGroupName],
    v.[وضعیت فعلی فرایند]                     AS [CurrentProcessStatus],
    v.[زمان ایجاد درخواست]                    AS [TicketCreateTime],
    v.[زمان پایان فرایند]                     AS [TicketEndTime],
    v.[PROCESSID]                             AS [PROCESSID],
    v.[OpenInSDM]                             AS [OpenInSDM],
    v.[record_row_id]                         AS [RecordRowId],
    v.[refreshed_at]                          AS [RefreshedAt]
FROM dbo.[{LIVE_TABLE}] AS v WITH (NOLOCK);
GO
"""


def _embedded_alias_sql() -> str:
    return _thin_reject_views_sql()


def ensure_base_reject_views() -> None:
    """Deploy / refresh heavy definition VW_TAN_REJECT_BY_TARGET_TEAMS."""
    if connection.vendor != 'microsoft':
        return
    text, path = _read_sql_file(_BASE_SQL_NAME)
    if text:
        logger.info('Deploying reject base views from %s', path)
        _exec_sql_text(text, label='reject-base-file')
        return
    logger.warning(
        'Reject base SQL files missing under services/sql and ops/sql — using embedded SQL'
    )
    _exec_sql_text(_embedded_base_sql(), label='reject-base-embedded')


def _ensure_reject_source_indexes() -> None:
    """Speed up Reject materialize scans on PROCESS_RECORD / PROCESS."""
    if connection.vendor != 'microsoft':
        return
    stmts = [
        """
        IF OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS_RECORD', N'U') IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM sys.indexes
               WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS_RECORD')
                 AND name = N'IX_tan_sftp_RECORD_RejectMethod'
           )
        BEGIN
            CREATE NONCLUSTERED INDEX IX_tan_sftp_RECORD_RejectMethod
            ON dbo.tan_sftp_NF_SYS_PROCESS_RECORD (PERFORMMETHOD)
            INCLUDE (PROCESSID, OPERATETIME, OPERATORNAME, OPERATORID, WORKITEMID,
                     WORKITEMNAME, STEPID, NEXTSTEP, MEMO, ASSIGNTO, tan_row_id)
            WHERE PERFORMMETHOD LIKE N'Reject%'
            WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
        END
        """,
        """
        IF OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS', N'U') IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM sys.indexes
               WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS')
                 AND name = N'IX_tan_sftp_PROCESS_OrderId'
           )
        BEGIN
            CREATE NONCLUSTERED INDEX IX_tan_sftp_PROCESS_OrderId
            ON dbo.tan_sftp_NF_SYS_PROCESS (ORDERID)
            INCLUDE (PROCESSID, TITLE, TEMPLATENAME, PROCESSSTATUS, CREATETIME, ENDTIME)
            WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
        END
        """,
    ]
    with connection.cursor() as cur:
        for sql in stmts:
            try:
                cur.execute(sql)
            except Exception:
                logger.warning('Reject source index ensure skipped', exc_info=True)


def _fast_reject_select_into_sql(stg: str) -> str:
    """Direct 3-month Reject materialize — no heavy VIEW + no correlated full-history APPLY.

    Phase-name heuristics cover most rows; lookback only for the remainder and only
    against group-assigns already limited to the same 3-month window + target teams.
    """
    return f"""
WITH target_teams AS (
    SELECT DISTINCT
        CONVERT(nvarchar(40), g.GROUP_ID) AS group_id,
        g.GROUP_NAME AS sdm_group_name,
        CASE
            WHEN UPPER(REPLACE(REPLACE(g.GROUP_NAME, N'_', N'-'), N' ', N''))
                 LIKE N'%ICS-SM-REQUESTANALYZE%'
              OR UPPER(REPLACE(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-'), N' ', N''))
                 LIKE N'%ICS-SM-REQUESTANALYZE%'
                THEN N'ICS-SM-RequestAnalyze'
            WHEN UPPER(REPLACE(g.GROUP_NAME, N'_', N'-')) = N'MCI-SECURITY-APPROVER'
              OR UPPER(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-')) = N'MCI-SECURITY-APPROVER'
                THEN N'MCI-Security-Approver'
            WHEN g.GROUP_NAME LIKE N'%ایمنی شبکه%'
              OR ISNULL(g.FULLNAME, N'') LIKE N'%ایمنی شبکه%'
              OR UPPER(g.GROUP_NAME) LIKE N'%HERASAT%'
              OR UPPER(ISNULL(g.FULLNAME, N'')) LIKE N'%HERASAT%'
                THEN N'اداره کل ایمنی شبکه'
            ELSE NULL
        END AS team_display_name
    FROM dbo.PBI_UM_Group AS g WITH (NOLOCK)
    WHERE
        UPPER(REPLACE(REPLACE(g.GROUP_NAME, N'_', N'-'), N' ', N'')) LIKE N'%ICS-SM-REQUESTANALYZE%'
     OR UPPER(REPLACE(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-'), N' ', N'')) LIKE N'%ICS-SM-REQUESTANALYZE%'
     OR UPPER(REPLACE(g.GROUP_NAME, N'_', N'-')) = N'MCI-SECURITY-APPROVER'
     OR UPPER(REPLACE(ISNULL(g.FULLNAME, N''), N'_', N'-')) = N'MCI-SECURITY-APPROVER'
     OR g.GROUP_NAME LIKE N'%ایمنی شبکه%'
     OR ISNULL(g.FULLNAME, N'') LIKE N'%ایمنی شبکه%'
     OR UPPER(g.GROUP_NAME) LIKE N'%HERASAT%'
     OR UPPER(ISNULL(g.FULLNAME, N'')) LIKE N'%HERASAT%'
),
ticket AS (
    SELECT
        LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSID))) AS process_id,
        LTRIM(RTRIM(CONVERT(nvarchar(128), p.ORDERID))) AS ticket_id,
        NULLIF(LTRIM(RTRIM(p.TITLE)), N'') AS ticket_title,
        CASE
            WHEN p.ORDERID LIKE N'MCI-NR-%'  THEN N'NR'
            WHEN p.ORDERID LIKE N'MCI-VMR-%' THEN N'VMR'
            WHEN p.ORDERID LIKE N'MCI-PMR-%' THEN N'PMR'
            WHEN p.ORDERID LIKE N'MCI-PSR-%' THEN N'PSR'
            WHEN p.ORDERID LIKE N'MCI-OCP-%' THEN N'OCP'
            WHEN p.ORDERID LIKE N'MCI-OSR-%' THEN N'OSR'
            WHEN p.ORDERID LIKE N'MCI-PRJ-%' THEN N'PRJ'
            ELSE NULL
        END AS ticket_type,
        CASE
            WHEN p.ORDERID LIKE N'MCI-NR-%'  THEN N'Network Request (NR)'
            WHEN p.ORDERID LIKE N'MCI-VMR-%' THEN N'VM Request (VMR)'
            WHEN p.ORDERID LIKE N'MCI-PMR-%' THEN N'Physical Machine Request (PMR)'
            WHEN p.ORDERID LIKE N'MCI-PSR-%' THEN N'PaaS Request (PSR)'
            WHEN p.ORDERID LIKE N'MCI-OCP-%' THEN N'OCP / OPS Request'
            WHEN p.ORDERID LIKE N'MCI-OSR-%' THEN N'OS Request (OSR)'
            WHEN p.ORDERID LIKE N'MCI-PRJ-%' THEN N'Project Request (PRJ)'
            ELSE NULL
        END AS process_name,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), p.TEMPLATENAME))), N'') AS template_step_id,
        NULLIF(LTRIM(RTRIM(p.PROCESSSTATUS)), N'') AS process_status,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS create_time,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')) AS end_time
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE N'MCI-NR-%'
       OR p.ORDERID LIKE N'MCI-VMR-%'
       OR p.ORDERID LIKE N'MCI-PMR-%'
       OR p.ORDERID LIKE N'MCI-PSR-%'
       OR p.ORDERID LIKE N'MCI-OCP-%'
       OR p.ORDERID LIKE N'MCI-OSR-%'
       OR p.ORDERID LIKE N'MCI-PRJ-%'
),
reject_rows AS (
    SELECT
        r.tan_row_id,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.PROCESSID))) AS process_id,
        NULLIF(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS reject_action,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS reject_at,
        NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS operator_name,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.OPERATORID))), N'') AS operator_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMID))), N'') AS workitem_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMNAME))), N'') AS workitem_name_raw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.STEPID))), N'') AS step_id,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))), N'') AS next_step_raw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), r.MEMO))), N'') AS reject_comment
    FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
    WHERE r.PERFORMMETHOD LIKE N'Reject%'
      AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))
            >= DATEADD(MONTH, -3, SYSUTCDATETIME())
),
reject_phased AS (
    SELECT
        r.*,
        COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) AS phase_name,
        CASE
            WHEN COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%Security Check%'
              OR COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%Security Approver%'
                THEN N'MCI-Security-Approver'
            WHEN COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%Herasat%'
              OR COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%ایمنی%'
                THEN N'اداره کل ایمنی شبکه'
            WHEN COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%Request Analyze%'
              OR COALESCE(ph.StepName, nx.StepName, r.workitem_name_raw) LIKE N'%RequestAnalyze%'
                THEN N'ICS-SM-RequestAnalyze'
            ELSE NULL
        END AS phase_team
    FROM reject_rows AS r
    LEFT JOIN dbo.PBI_WorkitemName AS ph WITH (NOLOCK)
        ON ph.StepId = COALESCE(r.workitem_name_raw, r.workitem_id, r.step_id)
    LEFT JOIN dbo.PBI_WorkitemName AS nx WITH (NOLOCK)
        ON nx.StepId = r.next_step_raw
),
group_assign_3m AS (
    SELECT
        LTRIM(RTRIM(CONVERT(nvarchar(80), r2.PROCESSID))) AS process_id,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r2.OPERATETIME)), N'')) AS assign_at,
        r2.tan_row_id,
        r2.ASSIGNTO AS assign_raw,
        REPLACE(SUBSTRING(LTRIM(r2.ASSIGNTO), 7, 80), N';', N'') AS group_id,
        tg.team_display_name,
        tg.sdm_group_name
    FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r2 WITH (NOLOCK)
    INNER JOIN target_teams AS tg
        ON tg.group_id = REPLACE(SUBSTRING(LTRIM(r2.ASSIGNTO), 7, 80), N';', N'')
       AND tg.team_display_name IS NOT NULL
    WHERE LOWER(LEFT(LTRIM(r2.ASSIGNTO), 6)) = N'group:'
      AND TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r2.OPERATETIME)), N''))
            >= DATEADD(MONTH, -3, SYSUTCDATETIME())
),
reject_with_team AS (
    SELECT
        p.*,
        COALESCE(p.phase_team, lb.team_display_name) AS team_display_name,
        lb.assign_raw AS lookback_assign_raw,
        lb.group_id AS lookback_group_id,
        lb.sdm_group_name AS lookback_sdm_group_name
    FROM reject_phased AS p
    OUTER APPLY (
        SELECT TOP (1)
            g.assign_raw,
            g.group_id,
            g.team_display_name,
            g.sdm_group_name
        FROM group_assign_3m AS g
        WHERE p.phase_team IS NULL
          AND g.process_id = p.process_id
          AND p.reject_at IS NOT NULL
          AND g.assign_at <= p.reject_at
        ORDER BY g.assign_at DESC, g.tan_row_id DESC
    ) AS lb
),
dedup AS (
    SELECT
        x.*,
        ROW_NUMBER() OVER (
            PARTITION BY
                x.process_id,
                x.reject_at,
                x.reject_action,
                x.operator_id,
                x.workitem_name_raw,
                x.team_display_name
            ORDER BY x.tan_row_id
        ) AS rn
    FROM reject_with_team AS x
    WHERE x.team_display_name IS NOT NULL
)
SELECT
    t.ticket_id AS [شناسه درخواست],
    t.ticket_type AS [نوع درخواست],
    t.ticket_title AS [عنوان درخواست],
    COALESCE(wf.StepName, t.process_name, t.template_step_id, N'-') AS [نام فرایند],
    COALESCE(d.phase_name, d.workitem_name_raw, d.workitem_id, d.step_id, N'-')
        AS [مرحله ثبت Reject],
    d.team_display_name AS [تیم یا واحد ثبت‌کننده Reject],
    COALESCE(d.lookback_sdm_group_name, d.lookback_assign_raw, N'-') AS [نام گروه SDM],
    d.reject_at AS [تاریخ و ساعت ثبت اکشن],
    d.reject_action AS [نوع اکشن Reject],
    COALESCE(d.reject_comment, N'') AS [متن کامل کامنت Reject],
    d.operator_name AS [اپراتور ثبت‌کننده],
    d.operator_id AS [شناسه اپراتور],
    t.process_id AS [PROCESSID],
    t.process_status AS [وضعیت فعلی فرایند],
    t.create_time AS [زمان ایجاد درخواست],
    t.end_time AS [زمان پایان فرایند],
    CASE
        WHEN NULLIF(t.process_id, N'') IS NULL THEN NULL
        ELSE CONCAT(
            N'https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId=',
            t.process_id,
            N'&isAuto='
        )
    END AS [OpenInSDM],
    d.tan_row_id AS [record_row_id],
    SYSUTCDATETIME() AS [refreshed_at]
INTO dbo.[{stg}]
FROM dedup AS d
INNER JOIN ticket AS t
    ON t.process_id = d.process_id
LEFT JOIN dbo.PBI_WorkitemName AS wf WITH (NOLOCK)
    ON wf.StepId = t.template_step_id
WHERE d.rn = 1
  AND t.ticket_type IS NOT NULL;
"""


def ensure_reject_live_table_shell() -> None:
    """Create empty live table so thin VW_RejectTickets can deploy in seconds."""
    if connection.vendor != 'microsoft':
        return
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT CASE WHEN OBJECT_ID(N'dbo.{LIVE_TABLE}', N'U') IS NULL THEN 0 ELSE 1 END"
        )
        if cur.fetchone()[0]:
            return
        cur.execute(
            f"""
            CREATE TABLE dbo.[{LIVE_TABLE}] (
                [شناسه درخواست] NVARCHAR(128) NULL,
                [نوع درخواست] NVARCHAR(32) NULL,
                [عنوان درخواست] NVARCHAR(500) NULL,
                [نام فرایند] NVARCHAR(500) NULL,
                [مرحله ثبت Reject] NVARCHAR(500) NULL,
                [تیم یا واحد ثبت‌کننده Reject] NVARCHAR(200) NULL,
                [نام گروه SDM] NVARCHAR(400) NULL,
                [تاریخ و ساعت ثبت اکشن] DATETIME2 NULL,
                [نوع اکشن Reject] NVARCHAR(200) NULL,
                [متن کامل کامنت Reject] NVARCHAR(MAX) NULL,
                [اپراتور ثبت‌کننده] NVARCHAR(256) NULL,
                [شناسه اپراتور] NVARCHAR(80) NULL,
                [PROCESSID] NVARCHAR(80) NULL,
                [وضعیت فعلی فرایند] NVARCHAR(80) NULL,
                [زمان ایجاد درخواست] DATETIME2 NULL,
                [زمان پایان فرایند] DATETIME2 NULL,
                [OpenInSDM] NVARCHAR(400) NULL,
                [record_row_id] BIGINT NULL,
                [refreshed_at] DATETIME2 NULL
            ) WITH (DATA_COMPRESSION = PAGE);
            """
        )


def _ensure_pbi_um_group_stub() -> None:
    """Cheap stub so fast materialize can resolve target teams without heavy base deploy."""
    if connection.vendor != 'microsoft':
        return
    sql = """
    IF OBJECT_ID(N'dbo.PBI_UM_Group', N'U') IS NULL
    BEGIN
        IF OBJECT_ID(N'dbo.tan_sftp_TBL_UM_GROUP', N'U') IS NOT NULL
        BEGIN
            SELECT
                LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))) AS GROUP_ID,
                MAX(CONVERT(nvarchar(400), COALESCE(
                    NULLIF(LTRIM(RTRIM(GROUP_NAME)), N''),
                    NULLIF(LTRIM(RTRIM(FULLNAME)), N'')
                ))) AS GROUP_NAME,
                MAX(CONVERT(nvarchar(400), NULLIF(LTRIM(RTRIM(FULLNAME)), N''))) AS FULLNAME
            INTO dbo.PBI_UM_Group
            FROM dbo.tan_sftp_TBL_UM_GROUP WITH (NOLOCK)
            WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))), N'') IS NOT NULL
            GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID)));
        END
        ELSE
        BEGIN
            CREATE TABLE dbo.PBI_UM_Group (
                GROUP_ID NVARCHAR(80) NOT NULL,
                GROUP_NAME NVARCHAR(400) NULL,
                FULLNAME NVARCHAR(400) NULL,
                CONSTRAINT PK_PBI_UM_Group PRIMARY KEY CLUSTERED (GROUP_ID)
            ) WITH (DATA_COMPRESSION = PAGE);
        END
    END
    IF OBJECT_ID(N'dbo.PBI_WorkitemName', N'U') IS NULL
    BEGIN
        CREATE TABLE dbo.PBI_WorkitemName (
            [StepId] NVARCHAR(80) NOT NULL,
            [StepName] NVARCHAR(500) NULL,
            CONSTRAINT PK_PBI_WorkitemName PRIMARY KEY CLUSTERED ([StepId])
        ) WITH (DATA_COMPRESSION = PAGE);
    END
    """
    with connection.cursor() as cur:
        try:
            cur.execute(sql)
        except Exception:
            logger.warning('PBI_UM_Group / WorkitemName stub ensure skipped', exc_info=True)


def refresh_reject_tickets_live(
    *,
    redeploy_definition: bool = False,
    ensure_indexes: bool = False,
    use_fast: bool = True,
) -> int:
    """
    Materialize last-3-months Reject events into tan_reject_tickets_live,
    then point VW_RejectTickets / LAST_3M at that table (SSMS-fast).

    Default path uses a direct 3-month SQL (seconds–few minutes) instead of
    scanning the heavy VW_TAN_REJECT_BY_TARGET_TEAMS definition (often 20+ min).
    """
    if connection.vendor != 'microsoft':
        return 0
    if redeploy_definition:
        ensure_base_reject_views()
    else:
        _ensure_pbi_um_group_stub()
    if ensure_indexes:
        _ensure_reject_source_indexes()

    stg = f'{LIVE_TABLE}__bld'
    try:
        raw = connection.connection
        if raw is not None:
            raw.timeout = 0
    except Exception:
        pass

    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 120000')
        except Exception:
            pass
        cur.execute(
            f"IF OBJECT_ID(N'dbo.{stg}', N'U') IS NOT NULL DROP TABLE dbo.[{stg}]"
        )
        if use_fast:
            logger.info('Reject live: FAST materialize (3 months) INTO %s …', stg)
            cur.execute(_fast_reject_select_into_sql(stg))
        else:
            logger.info(
                'Reject live: legacy materialize FROM %s (3 months) INTO %s …',
                BASE_VIEW,
                stg,
            )
            if not redeploy_definition:
                ensure_base_reject_views()
            cur.execute(
                f"""
                SELECT
                    v.*,
                    SYSUTCDATETIME() AS [refreshed_at]
                INTO dbo.[{stg}]
                FROM dbo.[{BASE_VIEW}] AS v WITH (NOLOCK)
                WHERE v.[تاریخ و ساعت ثبت اکشن] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
                """
            )
        cur.execute(f'SELECT COUNT(*) FROM dbo.[{stg}] WITH (NOLOCK)')
        count = int(cur.fetchone()[0] or 0)

        # Create empty live shell from staging schema if needed (still inside
        # materialize cursor — OK). Actual row swap happens after DDL reset.
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{LIVE_TABLE}', N'U') IS NULL
            BEGIN
                SELECT TOP (0) * INTO dbo.[{LIVE_TABLE}] FROM dbo.[{stg}];
            END
            """
        )

    # Avoid SQL 3997 (MARS + BEGIN TRANSACTION after SELECT INTO).
    from .ticket_analysis_new_all_tickets_live import _swap_staging_into_live_table

    _swap_staging_into_live_table(
        live_table=LIVE_TABLE,
        staging_table=stg,
        columns=None,
    )
    try:
        with connection.cursor() as cur:
            cur.execute(
                f"""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{LIVE_TABLE}')
                      AND name = N'IX_tan_reject_live_RejectAt'
                )
                CREATE NONCLUSTERED INDEX IX_tan_reject_live_RejectAt
                ON dbo.[{LIVE_TABLE}] ([تاریخ و ساعت ثبت اکشن] DESC)
                INCLUDE ([شناسه درخواست], [نوع درخواست], [تیم یا واحد ثبت‌کننده Reject])
                WITH (DATA_COMPRESSION = PAGE);
                """
            )
    except Exception:
        logger.warning('Reject live index create skipped', exc_info=True)

    _exec_sql_text(_thin_reject_views_sql(), label='reject-thin-live')
    logger.info('Reject live refreshed: %s row(s) → dbo.%s / %s', count, LIVE_TABLE, VIEW_NAME)
    return count


def deploy_vw_reject_tickets(
    *,
    ensure_base: bool = False,
    materialize: bool = False,
    fast: bool = True,
) -> str:
    """Deploy thin VW_RejectTickets quickly; optionally materialize live table.

    Defaults are ops-safe (seconds): shell table + thin views.
    Pass materialize=True (or manage.py --refresh) to refill live data.
    """
    if connection.vendor != 'microsoft':
        return VIEW_NAME
    if materialize:
        refresh_reject_tickets_live(
            redeploy_definition=ensure_base,
            ensure_indexes=ensure_base,
            use_fast=fast,
        )
    else:
        if ensure_base:
            ensure_base_reject_views()
        else:
            _ensure_pbi_um_group_stub()
        ensure_reject_live_table_shell()
        with connection.cursor() as cur:
            cur.execute(
                f"SELECT CASE WHEN OBJECT_ID(N'dbo.{LIVE_TABLE}', N'U') IS NULL THEN 0 ELSE 1 END"
            )
            has_live = bool(cur.fetchone()[0])
        if has_live:
            try:
                _exec_sql_text(_thin_reject_views_sql(), label='reject-thin-live')
            except Exception:
                # Empty shell still works for CREATE VIEW once columns exist.
                _exec_sql_text(_thin_reject_views_sql(), label='reject-thin-live-retry')
        else:
            text, path = _read_sql_file(_ALIAS_SQL_NAME)
            if text:
                logger.info('Deploying VW_RejectTickets from %s (no live yet)', path)
                _exec_sql_text(text, label='reject-alias-file')
            else:
                _exec_sql_text(_embedded_alias_sql(), label='reject-alias-embedded')
    logger.info('Deployed dbo.%s (live=%s materialize=%s)', VIEW_NAME, LIVE_TABLE, materialize)
    return VIEW_NAME


def count_reject_tickets(*, months: int = 3) -> int:
    if connection.vendor != 'microsoft':
        return 0
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{LIVE_TABLE}', N'U') IS NOT NULL
                SELECT COUNT(*) FROM dbo.[{LIVE_TABLE}] WITH (NOLOCK)
            ELSE IF OBJECT_ID(N'dbo.[{VIEW_NAME}]', N'V') IS NULL
                SELECT 0
            ELSE
                SELECT COUNT(*) FROM dbo.[{VIEW_NAME}] WITH (NOLOCK)
            """
        )
        row = cur.fetchone()
    return int(row[0] or 0) if row else 0
