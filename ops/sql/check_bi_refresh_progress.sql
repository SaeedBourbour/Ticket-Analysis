-- Run in SSMS on WF while --bi-only is running.
-- Are we WORKING or BLOCKED?

-- 1) Your Django session activity
SELECT
    r.session_id,
    r.status,
    r.command,
    r.wait_type,
    r.wait_time / 1000.0 AS wait_sec,
    r.blocking_session_id,
    r.cpu_time,
    r.total_elapsed_time / 1000.0 AS elapsed_sec,
    r.reads,
    r.writes,
    SUBSTRING(t.text, 1, 200) AS sql_preview
FROM sys.dm_exec_requests r
CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) t
WHERE r.session_id <> @@SPID
  AND (
        t.text LIKE N'%tan_bi_%'
     OR t.text LIKE N'%_stgt_tan_bi_%'
     OR t.text LIKE N'%tan_shamsi%'
     OR t.text LIKE N'%SELECT * INTO%'
  )
ORDER BY r.total_elapsed_time DESC;

-- 2) Staging / period tables appearing?
SELECT s.name AS schema_name, o.name, o.create_date, SUM(p.rows) AS approx_rows
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.partitions p ON p.object_id = o.object_id AND p.index_id IN (0, 1)
WHERE o.name LIKE N'tan_bi_%'
   OR o.name LIKE N'_stgt_tan_bi_%'
   OR o.name LIKE N'_old_tan_bi_%'
   OR o.name LIKE N'_stgv_tan_bi_%'
GROUP BY s.name, o.name, o.create_date
ORDER BY o.create_date DESC;

-- 3) CURRENT views exist yet?
SELECT name, create_date, modify_date
FROM sys.views
WHERE name IN (
    N'VW_TAN_BI_TICKET_STEPS_CURRENT',
    N'VW_TAN_BI_CAPACITY_CURRENT',
    N'VW_TAN_BI_TICKET_STEPS',
    N'VW_TAN_BI_CAPACITY'
);
