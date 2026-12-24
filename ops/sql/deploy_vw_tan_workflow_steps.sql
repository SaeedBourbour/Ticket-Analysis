/*
================================================================================
VW_TAN_WORKFLOW_STEPS — ALL tickets/steps + full Description, fast read
================================================================================
PREREQUISITE (ops): dbo.tan_pbi_workflow_steps_all must exist.

  Preferred (app server, venv):
    cd C:\NewProject\ServiceManager\ServiceManager
    C:\NewProject\WF\Scripts\python.exe manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks
    C:\NewProject\WF\Scripts\python.exe -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','ServiceManager.settings'); django.setup(); from services.ticket_analysis_new_descriptions import refresh_ticket_descriptions_live; from services.ticket_analysis_new_workflow_report import refresh_workflow_steps_report; print(refresh_ticket_descriptions_live()); print(refresh_workflow_steps_report())"

  Then this SQL is optional (Python already builds the report + thin views).

If you still run this file in SSMS: sqlcmd mode recommended, or ensure
tan_pbi_workflow_steps_all exists first. Each batch is guarded so a missing
source will NOT cascade into broken views.

Run on: WF
================================================================================
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 300000;
GO

/* Guard flag: 1 = source OK, 0 = abort remaining materialize batches */
IF OBJECT_ID(N'tempdb..#tan_wf_guard', N'U') IS NOT NULL DROP TABLE #tan_wf_guard;
CREATE TABLE #tan_wf_guard (ok bit NOT NULL);
INSERT INTO #tan_wf_guard (ok)
SELECT CASE WHEN OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all', N'U') IS NULL THEN 0 ELSE 1 END;
GO

IF EXISTS (SELECT 1 FROM #tan_wf_guard WHERE ok = 0)
BEGIN
    RAISERROR(N'dbo.tan_pbi_workflow_steps_all missing. Run: python manage.py deploy_tan_pbi_workflow_steps_all_fast --skip-checks', 16, 1);
END
GO

IF OBJECT_ID(N'dbo.tan_ticket_descriptions_live', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.tan_ticket_descriptions_live (
        [process_id] NVARCHAR(256) NOT NULL,
        [ticket_type] NVARCHAR(32) NOT NULL CONSTRAINT DF_tan_desc_tt DEFAULT (N''),
        [description] NVARCHAR(MAX) NOT NULL CONSTRAINT DF_tan_desc_txt DEFAULT (N''),
        [source_table] NVARCHAR(256) NOT NULL CONSTRAINT DF_tan_desc_st DEFAULT (N''),
        [source_column] NVARCHAR(256) NOT NULL CONSTRAINT DF_tan_desc_sc DEFAULT (N''),
        [refreshed_at] DATETIME2 NOT NULL CONSTRAINT DF_tan_desc_at DEFAULT (SYSUTCDATETIME()),
        CONSTRAINT PK_tan_ticket_descriptions_live PRIMARY KEY CLUSTERED ([process_id])
    ) WITH (DATA_COMPRESSION = PAGE);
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

IF EXISTS (SELECT 1 FROM #tan_wf_guard WHERE ok = 1)
AND OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
    DROP TABLE dbo.tan_workflow_steps_report__bld;
GO

IF EXISTS (SELECT 1 FROM #tan_wf_guard WHERE ok = 1)
BEGIN
    DECLARE @src_rows bigint;
    SELECT @src_rows = COUNT_BIG(*) FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);
    PRINT CONCAT(N'Source rows=', @src_rows);
END
GO

IF EXISTS (SELECT 1 FROM #tan_wf_guard WHERE ok = 1)
BEGIN
    SELECT
        s.[Ticket ID],
        s.[PROCESSID],
        s.[OpenInSDM],
        s.[Title],
        s.[Service Catalog],
        s.[Workflow Name],
        s.[Ticket Type],
        s.[Project Name],
        s.[Create Time],
        s.[Create Year],
        s.[Create Period Start Year],
        s.[Create Period],
        s.[Current Status],
        s.[Current Assignee],
        s.[Creator],
        s.[Action],
        COALESCE(ph.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Phase]))), N''), s.[Action]) AS [Phase],
        CONVERT(nvarchar(80), s.[Phase]) AS [Phase Id],
        COALESCE(st.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Status]))), N''), s.[Action]) AS [Status],
        COALESCE(nx.StepName, NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Next Phase]))), N'')) AS [Next Phase],
        CONVERT(nvarchar(80), s.[Next Phase]) AS [Next Phase Id],
        s.[Assign To],
        s.[Operator],
        s.[Operator ID],
        s.[Running Activity],
        CAST(ISNULL(d.[description], N'') AS NVARCHAR(MAX)) AS [Description],
        s.[Manager],
        s.[Start Time],
        s.[End Time],
        s.[Last Step Time],
        CAST(CASE WHEN s.[Last Step Flag] = 1 THEN 1 ELSE 0 END AS bit) AS [Last Step Flag],
        s.[Finish Time],
        s.[Step Age],
        s.[Age]
    INTO dbo.tan_workflow_steps_report__bld
    FROM dbo.tan_pbi_workflow_steps_all AS s WITH (NOLOCK)
    LEFT JOIN dbo.PBI_WorkitemName AS ph WITH (NOLOCK)
        ON ph.StepId = CONVERT(nvarchar(80), s.[Phase])
    LEFT JOIN dbo.PBI_WorkitemName AS nx WITH (NOLOCK)
        ON nx.StepId = CONVERT(nvarchar(80), s.[Next Phase])
    LEFT JOIN dbo.PBI_WorkitemName AS st WITH (NOLOCK)
        ON st.StepId = CONVERT(nvarchar(80), s.[Status])
    LEFT JOIN dbo.tan_ticket_descriptions_live AS d WITH (NOLOCK)
        ON d.process_id = CONVERT(nvarchar(256), s.[PROCESSID])
    OPTION (HASH JOIN, MAXDOP 4);
END
GO

IF EXISTS (SELECT 1 FROM #tan_wf_guard WHERE ok = 1)
AND OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
BEGIN
    DECLARE @bld_rows bigint;
    SELECT @bld_rows = COUNT_BIG(*) FROM dbo.tan_workflow_steps_report__bld WITH (NOLOCK);
    PRINT CONCAT(N'Build rows=', @bld_rows);
END
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
    ALTER TABLE dbo.tan_workflow_steps_report__bld REBUILD WITH (DATA_COMPRESSION = PAGE);
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
AND NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_workflow_steps_report__bld')
      AND name = N'IX_tan_wf_steps_report_end'
)
    CREATE CLUSTERED INDEX IX_tan_wf_steps_report_end
        ON dbo.tan_workflow_steps_report__bld ([End Time], [Ticket ID])
        WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4);
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
AND NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_workflow_steps_report__bld')
      AND name = N'IX_tan_wf_steps_report_ticket'
)
    CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_ticket
        ON dbo.tan_workflow_steps_report__bld ([Ticket ID], [End Time])
        INCLUDE ([Action], [Phase], [Assign To], [Ticket Type], [Last Step Flag])
        WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4);
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
AND NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_workflow_steps_report__bld')
      AND name = N'IX_tan_wf_steps_report_type_action'
)
    CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_type_action
        ON dbo.tan_workflow_steps_report__bld ([Ticket Type], [End Time])
        INCLUDE ([Ticket ID], [Phase], [Assign To], [Action])
        WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4);
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
AND NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_workflow_steps_report__bld')
      AND name = N'IX_tan_wf_steps_report_pid'
)
    CREATE NONCLUSTERED INDEX IX_tan_wf_steps_report_pid
        ON dbo.tan_workflow_steps_report__bld ([PROCESSID])
        WITH (DATA_COMPRESSION = PAGE, MAXDOP = 4);
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report__bld', N'U') IS NOT NULL
BEGIN
    IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
        DROP TABLE dbo.tan_workflow_steps_report;
    EXEC sp_rename N'dbo.tan_workflow_steps_report__bld', N'tan_workflow_steps_report';
END
GO

/* Thin views only when material table exists */
IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_WORKFLOW_STEPS
    AS
    SELECT
        [Ticket ID], [PROCESSID], [OpenInSDM], [Title], [Service Catalog], [Workflow Name],
        [Ticket Type], [Project Name], [Create Time], [Create Year], [Create Period Start Year],
        [Create Period], [Current Status], [Current Assignee], [Creator], [Action],
        [Phase], [Phase Id], [Status], [Next Phase], [Next Phase Id],
        [Assign To], [Operator], [Operator ID], [Running Activity], [Description], [Manager],
        [Start Time], [End Time], [Last Step Time], [Last Step Flag], [Finish Time], [Step Age], [Age]
    FROM dbo.tan_workflow_steps_report WITH (NOLOCK);
    ');
END
GO

IF OBJECT_ID(N'dbo.VW_TAN_WORKFLOW_STEPS', N'V') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS
    AS
    SELECT * FROM dbo.VW_TAN_WORKFLOW_STEPS;
    ');
END
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL
    AS
    SELECT * FROM dbo.tan_workflow_steps_report WITH (NOLOCK);
    ');
END
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_WORKFLOW_STEPS_LAST_3M
    AS
    SELECT *
    FROM dbo.tan_workflow_steps_report WITH (NOLOCK)
    WHERE [End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME());
    ');
END
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN
    AS
    SELECT
        v.*,
        CASE
            WHEN v.[Phase] LIKE N''%Security Check%''
              OR v.[Phase] LIKE N''%Security Approver%''
              OR UPPER(REPLACE(ISNULL(v.[Assign To], N''''), N''_'', N''-'')) LIKE N''%MCI-SECURITY-APPROVER%''
                THEN N''MCI-Security-Approver''
            WHEN v.[Phase] LIKE N''%Herasat%''
              OR v.[Phase] LIKE N''%ایمنی%''
              OR UPPER(ISNULL(v.[Assign To], N'''')) LIKE N''%HERASAT%''
              OR ISNULL(v.[Assign To], N'''') LIKE N''%ایمنی شبکه%''
                THEN N''اداره کل ایمنی شبکه''
            WHEN v.[Phase] LIKE N''%Request Analyze%''
              OR v.[Phase] LIKE N''%RequestAnalyze%''
              OR v.[Phase] LIKE N''%Analyze 1%''
              OR v.[Phase] LIKE N''%Analyze1%''
              OR v.[Phase] LIKE N''%Analyze One%''
              OR v.[Phase] LIKE N''%Analyze Two%''
              OR v.[Phase] LIKE N''%Analyze and Process%''
              OR UPPER(REPLACE(REPLACE(ISNULL(v.[Assign To], N''''), N''_'', N''-''), N'' '', N''''))
                 LIKE N''%ICS-SM-REQUESTANALYZE%''
                THEN N''ICS-SM-RequestAnalyze''
            ELSE NULL
        END AS [Rejecting Team]
    FROM dbo.tan_workflow_steps_report AS v WITH (NOLOCK)
    WHERE v.[Action] LIKE N''Reject%''
      AND v.[Ticket Type] IN (N''NR'', N''VMR'', N''PMR'', N''PSR'', N''OCP'', N''OSR'', N''PRJ'')
      AND v.[End Time] >= DATEADD(MONTH, -3, SYSUTCDATETIME())
      AND (
            v.[Phase] LIKE N''%Security Check%''
         OR v.[Phase] LIKE N''%Security Approver%''
         OR v.[Phase] LIKE N''%Herasat%''
         OR v.[Phase] LIKE N''%ایمنی%''
         OR v.[Phase] LIKE N''%Request Analyze%''
         OR v.[Phase] LIKE N''%RequestAnalyze%''
         OR v.[Phase] LIKE N''%Analyze 1%''
         OR v.[Phase] LIKE N''%Analyze1%''
         OR v.[Phase] LIKE N''%Analyze One%''
         OR v.[Phase] LIKE N''%Analyze Two%''
         OR v.[Phase] LIKE N''%Analyze and Process%''
         OR UPPER(REPLACE(REPLACE(ISNULL(v.[Assign To], N''''), N''_'', N''-''), N'' '', N''''))
            LIKE N''%ICS-SM-REQUESTANALYZE%''
         OR UPPER(REPLACE(ISNULL(v.[Assign To], N''''), N''_'', N''-'')) LIKE N''%MCI-SECURITY-APPROVER%''
         OR UPPER(ISNULL(v.[Assign To], N'''')) LIKE N''%HERASAT%''
         OR ISNULL(v.[Assign To], N'''') LIKE N''%ایمنی شبکه%''
      );
    ');
END
GO

IF OBJECT_ID(N'dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN', N'V') IS NOT NULL
BEGIN
    EXEC(N'
    CREATE OR ALTER VIEW dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI
    AS
    SELECT * FROM dbo.VW_TAN_REJECT_BY_TARGET_TEAMS_PBI_CLEAN
    WHERE [Rejecting Team] IS NOT NULL;
    ');
END
GO

IF OBJECT_ID(N'dbo.tan_workflow_steps_report', N'U') IS NOT NULL
BEGIN
    SELECT
        COUNT_BIG(*) AS row_count,
        COUNT(DISTINCT [Ticket ID]) AS distinct_tickets,
        SUM(CASE WHEN NULLIF([Description], N'') IS NOT NULL THEN 1 ELSE 0 END) AS rows_with_description
    FROM dbo.tan_workflow_steps_report WITH (NOLOCK);
END
ELSE
BEGIN
    PRINT N'SKIPPED: tan_workflow_steps_report not built. Publish tan_pbi_workflow_steps_all first.';
END
GO

IF OBJECT_ID(N'tempdb..#tan_wf_guard', N'U') IS NOT NULL DROP TABLE #tan_wf_guard;
GO
