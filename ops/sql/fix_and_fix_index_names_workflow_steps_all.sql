/*
  بعد از deploy موفق — تأیید داده + اصلاح نام ایندکس‌ها (اختیاری)
*/
SET NOCOUNT ON;

-- 1) وجود جدول / View
SELECT
    OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all', N'U') AS table_id,
    OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_ALL', N'V') AS view_all_id,
    OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', N'V') AS view_cur_id;

-- 2) تعداد ردیف
SELECT
    COUNT_BIG(*) AS row_count,
    COUNT(DISTINCT [Ticket ID]) AS distinct_tickets
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);

-- 3) نمونه Assignee / Assign To (نباید عمدتاً user:#####; باشد)
SELECT TOP (30)
    [Ticket ID], [Current Assignee], [Assign To], [Phase], [Status], [Current Status]
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK)
ORDER BY [Create Time] DESC;

SELECT
    SUM(CASE WHEN [Current Assignee] LIKE N'user:%' OR [Current Assignee] LIKE N'group:%' THEN 1 ELSE 0 END) AS unresolved_assignee,
    SUM(CASE WHEN [Assign To] LIKE N'user:%' OR [Assign To] LIKE N'group:%' THEN 1 ELSE 0 END) AS unresolved_assign_to,
    COUNT_BIG(*) AS total
FROM dbo.tan_pbi_workflow_steps_all WITH (NOLOCK);

-- 4) اصلاح نام ایندکس (اگر هنوز _stg مانده)
IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all')
      AND name = N'IX_tan_pbi_workflow_steps_all_stg_create'
)
    EXEC sys.sp_rename
        N'dbo.tan_pbi_workflow_steps_all.IX_tan_pbi_workflow_steps_all_stg_create',
        N'IX_tan_pbi_workflow_steps_all_create',
        N'INDEX';

IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all')
      AND name = N'IX_tan_pbi_workflow_steps_all_stg_ticket'
)
    EXEC sys.sp_rename
        N'dbo.tan_pbi_workflow_steps_all.IX_tan_pbi_workflow_steps_all_stg_ticket',
        N'IX_tan_pbi_workflow_steps_all_ticket',
        N'INDEX';

SELECT i.name AS index_name
FROM sys.indexes AS i
WHERE i.object_id = OBJECT_ID(N'dbo.tan_pbi_workflow_steps_all')
  AND i.name IS NOT NULL
ORDER BY i.name;
GO
