/*
================================================================================
VW_TAN_REJECT_BY_TARGET_TEAMS / _LAST_3M
--------------------------------------------------------------------------------
Reject events for NR, VMR, PMR, PSR, OCP, OSR, PRJ by:

  - ICS-SM-RequestAnalyze
  - MCI-Security-Approver
  - اداره کل ایمنی شبکه   (SDM: MCI_Herasat / Herasat* / *ایمنی شبکه*)

PREREQ: dbo.tan_sftp_NF_SYS_PROCESS + dbo.tan_sftp_NF_SYS_PROCESS_RECORD
PBI_UM_Group is auto-built from tan_sftp_TBL_UM_GROUP when missing.

Prefer phase-based reject (no PBI_UM_Group) after workflow report materialize:
  dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI

Run on: WF
================================================================================
*/

SET NOCOUNT ON;

/* Build PBI_UM_Group from SFTP when missing on ops. */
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
        PRINT N'WARN: PBI_UM_Group empty stub (tan_sftp_TBL_UM_GROUP missing). Phase heuristic still works.';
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
