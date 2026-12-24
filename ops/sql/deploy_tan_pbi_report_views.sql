/*
  Power BI report views — adaptive deploy (SSMS / WF).

  Finds the newest existing period tables:
    dbo.tan_bi_ticket_steps_YYYY_YYYY
    dbo.tan_bi_capacity_YYYY_YYYY
  Falls back to:
    dbo.VW_TAN_BI_TICKET_STEPS_CURRENT
    dbo.VW_TAN_BI_CAPACITY_CURRENT

  If capacity is missing entirely:
    - Workflow Steps view still deploys
    - Delivery deploys WITHOUT General Office / Server Count / VM Count
    - Capacity PBI view is skipped (prints what to run)

  Requires: dbo.tan_shamsi (for Delivery Jalali) when delivery is created.
*/
SET NOCOUNT ON;
SET LOCK_TIMEOUT 120000;
GO

/* ---------- resolve source object names into temp table ---------- */
IF OBJECT_ID(N'tempdb..#pbi_src') IS NOT NULL DROP TABLE #pbi_src;
CREATE TABLE #pbi_src (
    kind nvarchar(32) NOT NULL PRIMARY KEY,
    obj_name sysname NULL,
    obj_kind char(2) NULL  -- U / V
);

DECLARE @steps sysname = NULL, @steps_kind char(2) = NULL;
DECLARE @cap   sysname = NULL, @cap_kind   char(2) = NULL;

-- Prefer newest physical period table (2025_2026, then 2023_2024, …)
SELECT TOP (1)
    @steps = t.name,
    @steps_kind = N'U'
FROM sys.tables AS t
WHERE t.schema_id = SCHEMA_ID(N'dbo')
  AND t.name LIKE N'tan_bi_ticket_steps_[0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9]'
ORDER BY t.name DESC;

IF @steps IS NULL AND OBJECT_ID(N'dbo.VW_TAN_BI_TICKET_STEPS_CURRENT', N'V') IS NOT NULL
BEGIN
    SET @steps = N'VW_TAN_BI_TICKET_STEPS_CURRENT';
    SET @steps_kind = N'V';
END

SELECT TOP (1)
    @cap = t.name,
    @cap_kind = N'U'
FROM sys.tables AS t
WHERE t.schema_id = SCHEMA_ID(N'dbo')
  AND t.name LIKE N'tan_bi_capacity_[0-9][0-9][0-9][0-9]_[0-9][0-9][0-9][0-9]'
ORDER BY t.name DESC;

IF @cap IS NULL AND OBJECT_ID(N'dbo.VW_TAN_BI_CAPACITY_CURRENT', N'V') IS NOT NULL
BEGIN
    SET @cap = N'VW_TAN_BI_CAPACITY_CURRENT';
    SET @cap_kind = N'V';
END

INSERT INTO #pbi_src(kind, obj_name, obj_kind) VALUES
    (N'steps', @steps, @steps_kind),
    (N'capacity', @cap, @cap_kind);

SELECT N'SOURCE' AS info, kind, obj_name, obj_kind FROM #pbi_src;

IF @steps IS NULL
BEGIN
    RAISERROR(
        N'No steps source found. Create period tables first, e.g.:
  python manage.py refresh_tan_dashboard_data --bi-only
or materialize dbo.tan_bi_ticket_steps_2025_2026',
        16, 1);
    RETURN;
END
GO

/* ---------- 1) Workflow steps (image 1) ---------- */
DECLARE @steps sysname = (SELECT obj_name FROM #pbi_src WHERE kind = N'steps');
DECLARE @sql nvarchar(max);

SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT AS
SELECT
    s.[Ticket ID],
    s.[Title],
    s.[Service Catalog],
    s.[Workflow Name],
    s.[Ticket Type],
    s.[Project Name],
    s.[Create Time],
    s.[Create Time (Shamsi)] AS [Create Time (Jalali)],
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
    s.[Start Time (Shamsi)] AS [Start Time (Jalali)],
    s.[End Time],
    s.[End Time (Shamsi)] AS [End Time (Jalali)],
    s.[Last Step Time],
    s.[Last Step Time (Shamsi)] AS [Last Step Time (Jalali)],
    CASE WHEN s.[Last Step Flag] = 1 THEN CAST(1 AS bit) ELSE CAST(0 AS bit) END AS [Last Step Flag],
    s.[Finish Time],
    s.[Finish Time (Shamsi)] AS [Finish Time (Jalali)],
    s.[Step Age],
    s.[Age],
    s.[PROCESSID],
    s.[OpenInSDM],
    s.[Create Year],
    s.[Create Period]
FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK);';
EXEC sys.sp_executesql @sql;
PRINT N'OK VW_TAN_PBI_WORKFLOW_STEPS_CURRENT <- ' + @steps;
GO

/* ---------- 2) Capacity (image 3) — only if source exists ---------- */
DECLARE @cap sysname = (SELECT obj_name FROM #pbi_src WHERE kind = N'capacity');
DECLARE @sql nvarchar(max);

IF @cap IS NULL
BEGIN
    PRINT N'SKIP VW_TAN_PBI_CAPACITY_CURRENT — no tan_bi_capacity_* / VW_TAN_BI_CAPACITY_CURRENT';
    PRINT N'Fix: python manage.py refresh_tan_dashboard_data --bi-only';
    PRINT N'  or: python manage.py shell -c "from services.ticket_analysis_new_bi_periods import refresh_bi_capacity_periods; print(refresh_bi_capacity_periods(periods=[(2025,2026)]))"';
END
ELSE
BEGIN
    SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_CAPACITY_CURRENT AS
SELECT
    c.[disk space in GB],
    c.[sfp count],
    c.[hba count],
    c.[NIC core],
    c.[cpu core count],
    c.[vm],
    c.[request size ps in TB] AS [requst size ps in TB],
    c.[request size vm in TB] AS [requst size vm in TB],
    c.[ps],
    c.[request type],
    c.[manager approval],
    c.[ram],
    c.[ticket type],
    CONCAT(
        CONVERT(nvarchar(80), c.[process id]),
        N'' / '',
        CONVERT(nvarchar(80), c.[order id])
    ) AS [process id/ order id],
    c.[state],
    c.[status],
    c.[project name],
    c.[project id],
    c.[create date],
    c.[last modification],
    c.[ticket age],
    c.[step age],
    c.[step name],
    c.[ticket id],
    c.[general office],
    c.[title],
    c.[assignee],
    c.[assigne to (processor)] AS [assigne to(proccessor)],
    c.[enter date of each step],
    c.[request size ps in TB],
    c.[request size vm in TB],
    c.[process id],
    c.[order id],
    c.[assigne to (processor)],
    c.[create year],
    c.[create period]
FROM dbo.' + QUOTENAME(@cap) + N' AS c WITH (NOLOCK);';
    EXEC sys.sp_executesql @sql;
    PRINT N'OK VW_TAN_PBI_CAPACITY_CURRENT <- ' + @cap;
END
GO

/* ---------- 3) Delivery (image 2) ---------- */
DECLARE @steps sysname = (SELECT obj_name FROM #pbi_src WHERE kind = N'steps');
DECLARE @cap   sysname = (SELECT obj_name FROM #pbi_src WHERE kind = N'capacity');
DECLARE @sql nvarchar(max);

IF OBJECT_ID(N'dbo.tan_shamsi', N'IF') IS NULL
BEGIN
    RAISERROR(N'dbo.tan_shamsi missing — run: python manage.py ensure_tan_ops_ready  (or deploy shamsi TVF)', 16, 1);
END
ELSE IF @cap IS NULL
BEGIN
    /* Delivery without capacity columns (office / server / vm null) */
    SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_DELIVERY_CURRENT AS
WITH hdr AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        s.[Title] AS title,
        s.[Workflow Name] AS workflow_name,
        s.[Project Name] AS project_name,
        s.[Create Time] AS create_time,
        s.[Create Time (Shamsi)] AS create_time_jalali,
        s.[Manager] AS manager
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE s.[Last Step Flag] = 1
),
confirm AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        MIN(s.[Start Time]) AS confirm_start
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE (
        CHARINDEX(N''Confirm'', s.[Action]) > 0
        OR CHARINDEX(N''Confirm'', s.[Next Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Status]) > 0
    )
      AND s.[Start Time] IS NOT NULL
    GROUP BY s.[Ticket ID]
)
SELECT
    h.ticket_id AS [Ticket ID],
    h.title AS [Title],
    h.workflow_name AS [Workflow Name],
    h.project_name AS [Project Name],
    h.create_time AS [Create Time],
    h.create_time_jalali AS [Create Time (Jalali)],
    h.manager AS [Manager],
    cf.confirm_start AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    CAST(NULL AS nvarchar(300)) AS [General Office],
    CAST(NULL AS decimal(18,4)) AS [Server Count],
    CAST(NULL AS decimal(18,4)) AS [VM Count],
    CASE
        WHEN h.create_time IS NOT NULL AND cf.confirm_start IS NOT NULL
            THEN DATEDIFF_BIG(SECOND, h.create_time, cf.confirm_start)
        ELSE NULL
    END AS [Delivery Duration]
FROM hdr AS h
INNER JOIN confirm AS cf
    ON cf.ticket_id = h.ticket_id
OUTER APPLY dbo.tan_shamsi(cf.confirm_start) AS shamsi_start;';
    EXEC sys.sp_executesql @sql;
    PRINT N'OK VW_TAN_PBI_DELIVERY_CURRENT (no capacity — office/vm/ps NULL) <- ' + @steps;
END
ELSE
BEGIN
    SET @sql = N'
CREATE OR ALTER VIEW dbo.VW_TAN_PBI_DELIVERY_CURRENT AS
WITH hdr AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        s.[Title] AS title,
        s.[Workflow Name] AS workflow_name,
        s.[Project Name] AS project_name,
        s.[Create Time] AS create_time,
        s.[Create Time (Shamsi)] AS create_time_jalali,
        s.[Manager] AS manager
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE s.[Last Step Flag] = 1
),
confirm AS (
    SELECT
        s.[Ticket ID] AS ticket_id,
        MIN(s.[Start Time]) AS confirm_start
    FROM dbo.' + QUOTENAME(@steps) + N' AS s WITH (NOLOCK)
    WHERE (
        CHARINDEX(N''Confirm'', s.[Action]) > 0
        OR CHARINDEX(N''Confirm'', s.[Next Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Phase]) > 0
        OR CHARINDEX(N''Confirm'', s.[Status]) > 0
    )
      AND s.[Start Time] IS NOT NULL
    GROUP BY s.[Ticket ID]
),
cap AS (
    SELECT
        c.[ticket id] AS ticket_id,
        MAX(c.[general office]) AS general_office,
        MAX(c.[ps]) AS server_count,
        MAX(c.[vm]) AS vm_count,
        MAX(c.[project name]) AS project_name
    FROM dbo.' + QUOTENAME(@cap) + N' AS c WITH (NOLOCK)
    GROUP BY c.[ticket id]
)
SELECT
    h.ticket_id AS [Ticket ID],
    h.title AS [Title],
    h.workflow_name AS [Workflow Name],
    COALESCE(NULLIF(h.project_name, N''''), NULLIF(cap.project_name, N'''')) AS [Project Name],
    h.create_time AS [Create Time],
    h.create_time_jalali AS [Create Time (Jalali)],
    h.manager AS [Manager],
    cf.confirm_start AS [Start Time],
    shamsi_start.shamsi AS [Start Time (Jalali)],
    cap.general_office AS [General Office],
    cap.server_count AS [Server Count],
    cap.vm_count AS [VM Count],
    CASE
        WHEN h.create_time IS NOT NULL AND cf.confirm_start IS NOT NULL
            THEN DATEDIFF_BIG(SECOND, h.create_time, cf.confirm_start)
        ELSE NULL
    END AS [Delivery Duration]
FROM hdr AS h
INNER JOIN confirm AS cf
    ON cf.ticket_id = h.ticket_id
LEFT JOIN cap
    ON cap.ticket_id = h.ticket_id
OUTER APPLY dbo.tan_shamsi(cf.confirm_start) AS shamsi_start;';
    EXEC sys.sp_executesql @sql;
    PRINT N'OK VW_TAN_PBI_DELIVERY_CURRENT <- steps=' + @steps + N' cap=' + @cap;
END
GO

/* ---------- smoke ---------- */
IF OBJECT_ID(N'tempdb..#pbi_smoke') IS NOT NULL DROP TABLE #pbi_smoke;
CREATE TABLE #pbi_smoke (v nvarchar(128) NOT NULL, n bigint NULL);

IF OBJECT_ID(N'dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', N'V') IS NOT NULL
    INSERT INTO #pbi_smoke(v, n)
    SELECT N'VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', COUNT_BIG(*)
    FROM dbo.VW_TAN_PBI_WORKFLOW_STEPS_CURRENT WITH (NOLOCK);
ELSE
    INSERT INTO #pbi_smoke(v, n) VALUES (N'VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', -1);

IF OBJECT_ID(N'dbo.VW_TAN_PBI_DELIVERY_CURRENT', N'V') IS NOT NULL
    INSERT INTO #pbi_smoke(v, n)
    SELECT N'VW_TAN_PBI_DELIVERY_CURRENT', COUNT_BIG(*)
    FROM dbo.VW_TAN_PBI_DELIVERY_CURRENT WITH (NOLOCK);
ELSE
    INSERT INTO #pbi_smoke(v, n) VALUES (N'VW_TAN_PBI_DELIVERY_CURRENT', -1);

IF OBJECT_ID(N'dbo.VW_TAN_PBI_CAPACITY_CURRENT', N'V') IS NOT NULL
    INSERT INTO #pbi_smoke(v, n)
    SELECT N'VW_TAN_PBI_CAPACITY_CURRENT', COUNT_BIG(*)
    FROM dbo.VW_TAN_PBI_CAPACITY_CURRENT WITH (NOLOCK);
ELSE
    INSERT INTO #pbi_smoke(v, n) VALUES (N'VW_TAN_PBI_CAPACITY_CURRENT (MISSING SOURCE)', -1);

SELECT * FROM #pbi_smoke;
GO

/* What exists for BI periods (diagnostic) */
SELECT o.type_desc, o.name
FROM sys.objects AS o
WHERE o.schema_id = SCHEMA_ID(N'dbo')
  AND (
      o.name LIKE N'tan_bi_%'
      OR o.name LIKE N'VW_TAN_BI_%'
      OR o.name LIKE N'VW_TAN_PBI_%'
  )
ORDER BY o.type_desc, o.name;
GO
