/*
  VW_TAN_PBI_WORKFLOW_STEPS_ALL
  =============================
  View مطابق تصویر Workflow Steps — دقیق و شامل همه تیکت‌ها (همه دوره‌ها).

  ستون‌ها (همان تصویر):
    Ticket ID, Title, Service Catalog, Workflow Name, Ticket Type, Project Name,
    Create Time, Create Time (Jalali), Current Status, Current Assignee,
    Action, Phase, Status, Next Phase, Assign To, Running Activity, Manager,
    Start Time, Start Time (Jalali), End Time, End Time (Jalali),
    Last Step Time, Last Step Time (Jalali), Last Step Flag,
    Finish Time, Finish Time (Jalali), Step Age, Age

  منبع:
    UNION ALL همه جداول dbo.tan_bi_ticket_steps_YYYY_YYYY
    یا در صورت نبود جدول: dbo.VW_TAN_BI_TICKET_STEPS / _CURRENT

  پیش‌نیاز:
    1) جداول دوره ساخته شده باشند:
         python manage.py refresh_tan_dashboard_data --bi-only
    2) روی همان DB که tan_bi_* / tan_sftp_* دارد اجرا شود.

  تست:
    SELECT TOP 50 * FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL;
    SELECT COUNT_BIG(*), COUNT(DISTINCT [Ticket ID]) FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL;
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 180000;
GO

IF OBJECT_ID(N'tempdb..#src') IS NOT NULL DROP TABLE #src;
CREATE TABLE #src (obj_name sysname NOT NULL PRIMARY KEY, obj_kind char(1) NOT NULL);

INSERT INTO #src(obj_name, obj_kind)
SELECT t.name, N'U'
FROM sys.tables AS t
WHERE t.schema_id = SCHEMA_ID(N'dbo')
  AND t.name LIKE N'tan_bi_ticket_steps_[0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9]';

IF NOT EXISTS (SELECT 1 FROM #src)
   AND OBJECT_ID(N'dbo.VW_TAN_BI_TICKET_STEPS', N'V') IS NOT NULL
    INSERT INTO #src(obj_name, obj_kind) VALUES (N'VW_TAN_BI_TICKET_STEPS', N'V');

IF NOT EXISTS (SELECT 1 FROM #src)
   AND OBJECT_ID(N'dbo.VW_TAN_BI_TICKET_STEPS_CURRENT', N'V') IS NOT NULL
    INSERT INTO #src(obj_name, obj_kind) VALUES (N'VW_TAN_BI_TICKET_STEPS_CURRENT', N'V');

IF NOT EXISTS (SELECT 1 FROM #src)
BEGIN
    RAISERROR(N'No tan_bi_ticket_steps_* source. Run: python manage.py refresh_tan_dashboard_data --bi-only', 16, 1);
    RETURN;
END

SELECT N'SOURCES' AS info, obj_name, obj_kind FROM #src ORDER BY obj_name;

DECLARE @parts nvarchar(max) = N'';
DECLARE @obj sysname;
DECLARE @col_sql nvarchar(max);
DECLARE @sql nvarchar(max);

DECLARE c CURSOR LOCAL FAST_FORWARD FOR
    SELECT obj_name FROM #src ORDER BY obj_name;
OPEN c;
FETCH NEXT FROM c INTO @obj;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @col_sql = N'
SELECT
    s.[Ticket ID],
    s.[Title],
    s.[Service Catalog],
    s.[Workflow Name],
    s.[Ticket Type],
    s.[Project Name],
    s.[Create Time],
    COALESCE(
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Create Time (Jalali)') IS NOT NULL
                 THEN N's.[Create Time (Jalali)]' ELSE N'NULL' END + N',
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Create Time (Shamsi)') IS NOT NULL
                 THEN N's.[Create Time (Shamsi)]' ELSE N'NULL' END + N'
    ) AS [Create Time (Jalali)],
    s.[Current Status],
    s.[Current Assignee],
    s.[Action],
    s.[Phase],
    s.[Status],
    s.[Next Phase],
    s.[Assign To],
    s.[Running Activity],
    s.[Manager],
    s.[Start Time],
    COALESCE(
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Start Time (Jalali)') IS NOT NULL
                 THEN N's.[Start Time (Jalali)]' ELSE N'NULL' END + N',
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Start Time (Shamsi)') IS NOT NULL
                 THEN N's.[Start Time (Shamsi)]' ELSE N'NULL' END + N'
    ) AS [Start Time (Jalali)],
    s.[End Time],
    COALESCE(
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'End Time (Jalali)') IS NOT NULL
                 THEN N's.[End Time (Jalali)]' ELSE N'NULL' END + N',
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'End Time (Shamsi)') IS NOT NULL
                 THEN N's.[End Time (Shamsi)]' ELSE N'NULL' END + N'
    ) AS [End Time (Jalali)],
    s.[Last Step Time],
    COALESCE(
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Last Step Time (Jalali)') IS NOT NULL
                 THEN N's.[Last Step Time (Jalali)]' ELSE N'NULL' END + N',
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Last Step Time (Shamsi)') IS NOT NULL
                 THEN N's.[Last Step Time (Shamsi)]' ELSE N'NULL' END + N'
    ) AS [Last Step Time (Jalali)],
    CASE WHEN TRY_CONVERT(int, s.[Last Step Flag]) = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    s.[Finish Time],
    COALESCE(
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Finish Time (Jalali)') IS NOT NULL
                 THEN N's.[Finish Time (Jalali)]' ELSE N'NULL' END + N',
        ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Finish Time (Shamsi)') IS NOT NULL
                 THEN N's.[Finish Time (Shamsi)]' ELSE N'NULL' END + N'
    ) AS [Finish Time (Jalali)],
    s.[Step Age],
    s.[Age],
    ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'PROCESSID') IS NOT NULL
             THEN N's.[PROCESSID]' ELSE N'CAST(NULL AS nvarchar(80))' END + N' AS [PROCESSID],
    ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'OpenInSDM') IS NOT NULL
             THEN N's.[OpenInSDM]' ELSE N'CAST(NULL AS nvarchar(400))' END + N' AS [OpenInSDM],
    ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Create Year') IS NOT NULL
             THEN N's.[Create Year]' ELSE N'CAST(NULL AS int)' END + N' AS [Create Year],
    ' + CASE WHEN COL_LENGTH(N'dbo.' + @obj, N'Create Period') IS NOT NULL
             THEN N's.[Create Period]' ELSE N'CAST(NULL AS nvarchar(32))' END + N' AS [Create Period]
FROM dbo.' + QUOTENAME(@obj) + N' AS s WITH (NOLOCK)
WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), s.[Ticket ID]))), N'''') IS NOT NULL
';

    IF LEN(@parts) > 0
        SET @parts = @parts + N'
UNION ALL
';
    SET @parts = @parts + @col_sql;

    FETCH NEXT FROM c INTO @obj;
END
CLOSE c;
DEALLOCATE c;

SET @sql = N'CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL AS
' + @parts + N';
';
EXEC sys.sp_executesql @sql;
PRINT N'OK dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL';

SET @sql = N'CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT AS
SELECT * FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK);';
EXEC sys.sp_executesql @sql;
PRINT N'OK dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT -> ALL';

SELECT
    N'VW_TAN_PBI_WORKFLOW_STEPS_ALL' AS view_name,
    COUNT_BIG(*) AS row_count,
    COUNT(DISTINCT [Ticket ID]) AS distinct_tickets
FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK);

SELECT TOP (20)
    [Ticket ID], [Title], [Ticket Type], [Current Status], [Phase], [Status],
    [Action], [Current Assignee], [Last Step Flag], [Step Age], [Age]
FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL WITH (NOLOCK)
ORDER BY [Create Time] DESC;
GO
