/*
  VW_TAN_PBI_WORKFLOW_STEPS_ALL  (LIVE)
  از ticket_analysis_new_* — همه تیکت‌های batch فعال

  ترتیب اجرا در SSMS: کل فایل را Execute کنید (F5).
  پیش‌نیاز Jalali (اختیاری): deploy_tan_shamsi.sql
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 180000;
GO

IF OBJECT_ID(N'dbo.ticket_analysis_new_imported_ticket', N'U') IS NULL
   OR OBJECT_ID(N'dbo.ticket_analysis_new_workflow_event', N'U') IS NULL
BEGIN
    RAISERROR(N'ticket_analysis_new_imported_ticket / workflow_event missing', 16, 1);
    RETURN;
END
GO

/* ---------- build ALL view (dynamic so CREATE VIEW is alone in its batch) ---------- */
DECLARE @has_shamsi bit = CASE WHEN OBJECT_ID(N'dbo.tan_shamsi', N'IF') IS NOT NULL THEN 1 ELSE 0 END;
DECLARE @sql nvarchar(max);

SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL
AS
WITH active_batch AS (
    SELECT TOP (1) NULLIF(LTRIM(RTRIM([active_batch_id])), N'''') AS batch_id
    FROM dbo.[ticket_analysis_new_config] WITH (NOLOCK)
    WHERE NULLIF(LTRIM(RTRIM([active_batch_id])), N'''') IS NOT NULL
    ORDER BY [id]
),
step_base AS (
    SELECT
        e.*,
        ROW_NUMBER() OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time], e.[id]
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time] DESC, e.[id] DESC
        ) AS step_rev,
        LAG(e.[operation_time]) OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time], e.[id]
        ) AS previous_step_time,
        MAX(e.[operation_time]) OVER (
            PARTITION BY e.[batch_id], e.[process_id]
        ) AS last_step_time
    FROM dbo.[ticket_analysis_new_workflow_event] AS e WITH (NOLOCK)
    INNER JOIN active_batch AS b ON b.batch_id = e.[batch_id]
),
joined AS (
    SELECT
        t.[ticket_id] AS ticket_id,
        t.[title] AS title,
        CASE UPPER(LTRIM(RTRIM(t.[ticket_type])))
            WHEN N''NR''  THEN N''Network Requests''
            WHEN N''NSI'' THEN N''Network Security Requests''
            WHEN N''VDI'' THEN N''VDI Requests''
            WHEN N''VMR'' THEN N''VM Requests''
            WHEN N''PMR'' THEN N''Physical Machine Requests''
            WHEN N''PSR'' THEN N''Platform Service Requests''
            WHEN N''OSR'' THEN N''Operational Service Requests''
            WHEN N''OPS'' THEN N''OpenShift Requests''
            WHEN N''PMP'' THEN N''PMP Requests''
            WHEN N''ZBX'' THEN N''Zabbix Requests''
            WHEN N''DR''  THEN N''DR Requests''
            ELSE CONCAT(UPPER(LTRIM(RTRIM(t.[ticket_type]))), N'' Requests'')
        END AS service_catalog,
        CASE UPPER(LTRIM(RTRIM(t.[ticket_type])))
            WHEN N''NR''  THEN N''Network Request''
            WHEN N''NSI'' THEN N''Network Security''
            WHEN N''VDI'' THEN N''VDI Allocation''
            WHEN N''VMR'' THEN N''VM Allocation''
            WHEN N''PMR'' THEN N''Physical Machine''
            WHEN N''PSR'' THEN N''Platform Service''
            WHEN N''OSR'' THEN N''Operational Service''
            WHEN N''OPS'' THEN N''OpenShift''
            ELSE UPPER(LTRIM(RTRIM(t.[ticket_type])))
        END AS workflow_name,
        t.[ticket_type] AS ticket_type,
        t.[project_name] AS project_name,
        t.[created_at_source] AS create_time,
        t.[status_bucket] AS current_status,
        t.[assignee] AS current_assignee,
        e.[perform_method] AS action_name,
        e.[workitem_name] AS phase_name,
        e.[business_status] AS step_status,
        e.[next_step] AS next_phase,
        e.[assign_to_display] AS assign_to,
        CASE
            WHEN t.[status_bucket] = N''Running'' AND e.step_rev = 1
                THEN COALESCE(NULLIF(e.[perform_method], N''''), NULLIF(e.[next_step], N''''), e.[workitem_name])
            ELSE COALESCE(NULLIF(e.[business_status], N''''), e.[workitem_name])
        END AS running_activity,
        t.[manager] AS manager_name,
        COALESCE(e.previous_step_time, t.[created_at_source]) AS start_time,
        e.[operation_time] AS end_time,
        e.last_step_time AS last_step_time,
        CAST(CASE WHEN e.step_rev = 1 THEN 1 ELSE 0 END AS bit) AS last_step_flag,
        CASE WHEN t.[status_bucket] = N''Completed'' THEN t.[closed_at_source] END AS finish_time,
        CASE
            WHEN COALESCE(e.previous_step_time, t.[created_at_source]) IS NULL THEN CAST(0 AS bigint)
            WHEN e.step_rev = 1 AND t.[status_bucket] = N''Running''
                THEN DATEDIFF_BIG(SECOND, COALESCE(e.previous_step_time, t.[created_at_source]), SYSDATETIME())
            ELSE DATEDIFF_BIG(SECOND, COALESCE(e.previous_step_time, t.[created_at_source]), e.[operation_time])
        END AS step_age,
        DATEDIFF_BIG(
            SECOND,
            t.[created_at_source],
            CASE
                WHEN t.[status_bucket] = N''Completed''
                    THEN COALESCE(t.[closed_at_source], e.last_step_time, SYSDATETIME())
                ELSE SYSDATETIME()
            END
        ) AS age_sec,
        t.[process_id] AS process_id,
        CASE
            WHEN NULLIF(t.[process_id], N'''') IS NULL THEN NULL
            ELSE CONCAT(
                N''https://sdm.mci.ir/sdm/formconfig/WorkflowFormAll.jsp?processId='',
                t.[process_id],
                N''&isAuto=''
            )
        END AS open_in_sdm
    FROM step_base AS e
    INNER JOIN dbo.[ticket_analysis_new_imported_ticket] AS t WITH (NOLOCK)
        ON t.[batch_id] = e.[batch_id]
       AND t.[process_id] = e.[process_id]
    WHERE NULLIF(LTRIM(RTRIM(t.[ticket_id])), N'''') IS NOT NULL
)
SELECT
    j.ticket_id AS [Ticket ID],
    j.title AS [Title],
    j.service_catalog AS [Service Catalog],
    j.workflow_name AS [Workflow Name],
    j.ticket_type AS [Ticket Type],
    j.project_name AS [Project Name],
    j.create_time AS [Create Time],
    ' + CASE WHEN @has_shamsi = 1
             THEN N'sc.shamsi'
             ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [Create Time (Jalali)],
    j.current_status AS [Current Status],
    j.current_assignee AS [Current Assignee],
    j.action_name AS [Action],
    j.phase_name AS [Phase],
    j.step_status AS [Status],
    j.next_phase AS [Next Phase],
    j.assign_to AS [Assign To],
    j.running_activity AS [Running Activity],
    j.manager_name AS [Manager],
    j.start_time AS [Start Time],
    ' + CASE WHEN @has_shamsi = 1
             THEN N'ss.shamsi'
             ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [Start Time (Jalali)],
    j.end_time AS [End Time],
    ' + CASE WHEN @has_shamsi = 1
             THEN N'se.shamsi'
             ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [End Time (Jalali)],
    j.last_step_time AS [Last Step Time],
    ' + CASE WHEN @has_shamsi = 1
             THEN N'sl.shamsi'
             ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [Last Step Time (Jalali)],
    j.last_step_flag AS [Last Step Flag],
    j.finish_time AS [Finish Time],
    ' + CASE WHEN @has_shamsi = 1
             THEN N'sf.shamsi'
             ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [Finish Time (Jalali)],
    j.step_age AS [Step Age],
    j.age_sec AS [Age],
    j.process_id AS [PROCESSID],
    j.open_in_sdm AS [OpenInSDM]
FROM joined AS j
' + CASE WHEN @has_shamsi = 1 THEN N'
OUTER APPLY dbo.tan_shamsi(j.create_time) AS sc
OUTER APPLY dbo.tan_shamsi(j.start_time) AS ss
OUTER APPLY dbo.tan_shamsi(j.end_time) AS se
OUTER APPLY dbo.tan_shamsi(j.last_step_time) AS sl
OUTER APPLY dbo.tan_shamsi(j.finish_time) AS sf
' ELSE N'' END + N';
';

EXEC sys.sp_executesql @sql;
PRINT N'OK dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL (LIVE)';
PRINT CASE WHEN @has_shamsi = 1 THEN N'Jalali: ON' ELSE N'Jalali: OFF — run deploy_tan_shamsi.sql then re-run' END;
GO

/* ---------- CURRENT alias (own batch) ---------- */
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT
AS
SELECT * FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK);
GO

PRINT N'OK dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT -> ALL';
GO

SELECT
    N'VW_TAN_PBI_WORKFLOW_STEPS_ALL' AS view_name,
    COUNT_BIG(*) AS row_count,
    COUNT(DISTINCT [Ticket ID]) AS distinct_tickets
FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK);

SELECT TOP (20)
    [Ticket ID], [Title], [Ticket Type], [Current Status], [Phase], [Status],
    [Action], [Current Assignee], [Create Time (Jalali)], [Last Step Flag], [Step Age], [Age]
FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK)
ORDER BY [Create Time] DESC;
GO
