/*
  Why VW_TAN_PBI_* return 0 rows?
  Run on WF in SSMS.
*/
SET NOCOUNT ON;

PRINT N'=== 1) PBI views exist? ===';
SELECT name, create_date, modify_date
FROM sys.views
WHERE name LIKE N'VW_TAN_PBI_%'
ORDER BY name;

PRINT N'=== 2) BI period tables (row counts) ===';
DECLARE @t sysname, @sql nvarchar(max);
DECLARE c CURSOR LOCAL FAST_FORWARD FOR
    SELECT name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND (
          name LIKE N'tan_bi_ticket_steps_%'
          OR name LIKE N'tan_bi_capacity_%'
          OR name LIKE N'tan_bi_capacity_ticket_%'
          OR name IN (N'tan_all_tickets_live', N'tan_qa_tickets_live')
      )
    ORDER BY name;
OPEN c;
FETCH NEXT FROM c INTO @t;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'SELECT ''' + @t + N''' AS table_name, COUNT_BIG(*) AS n FROM dbo.' + QUOTENAME(@t) + N' WITH (NOLOCK)';
    EXEC sys.sp_executesql @sql;
    FETCH NEXT FROM c INTO @t;
END
CLOSE c; DEALLOCATE c;

PRINT N'=== 3) SFTP / WF source tables (need data BEFORE BI) ===';
DECLARE c2 CURSOR LOCAL FAST_FORWARD FOR
    SELECT name FROM sys.tables
    WHERE schema_id = SCHEMA_ID(N'dbo')
      AND name IN (
          N'tan_sftp_NF_SYS_PROCESS',
          N'tan_sftp_NF_SYS_PROCESS_RECORD',
          N'NF_SYS_PROCESS',
          N'NF_SYS_PROCESS_RECORD',
          N'tan_sftp_TBL_WFVMR_DATASOURCE',
          N'tan_sftp_TBL_WFPMR_DATASOURCE'
      )
    ORDER BY name;
OPEN c2;
FETCH NEXT FROM c2 INTO @t;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'SELECT ''' + @t + N''' AS table_name, COUNT_BIG(*) AS n FROM dbo.' + QUOTENAME(@t) + N' WITH (NOLOCK)';
    EXEC sys.sp_executesql @sql;
    FETCH NEXT FROM c2 INTO @t;
END
CLOSE c2; DEALLOCATE c2;

PRINT N'=== 4) What does WORKFLOW view point at? ===';
SELECT OBJECT_DEFINITION(OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT')) AS workflow_def;

PRINT N'=== 5) Sample from steps if any ===';
IF OBJECT_ID(N'dbo.tan_bi_ticket_steps_2025_2026', N'U') IS NOT NULL
BEGIN
    SELECT TOP (5) [Ticket ID], [Title], [Create Time], [Ticket Type]
    FROM dbo.tan_bi_ticket_steps_2025_2026 WITH (NOLOCK);
END
ELSE
    PRINT N'tan_bi_ticket_steps_2025_2026 MISSING';

PRINT N'=== Verdict ===';
PRINT N'If steps table n=0 → views are fine; materialize BI steps after SFTP has data.';
PRINT N'If NF_SYS_PROCESS n=0 → run: python manage.py clear_tan_stuck_import --force';
PRINT N'                     then: python manage.py sync_ticket_analysis_new_sftp --full';
PRINT N'If process has rows but steps=0 →: python manage.py refresh_tan_dashboard_data --bi-only';
GO
