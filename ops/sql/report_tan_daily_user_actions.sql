/*
================================================================================
Ticket Analysis New — Action & Logs activity (detail + daily report)
Database : WF
Purpose  :
  - Past + future rows of every ISM Action and engagement Log
  - Join to dbo.auth_user so you always resolve username / full name
  - Day the ticket first entered Action & Logs for that user (pickup)
  - Day+time of each work event, with Action type OR Log type
================================================================================
*/

/* --------------------------------------------------------------------------
   0) Optional helper view: stable user dimension (refresh = just SELECT)
   -------------------------------------------------------------------------- */
IF OBJECT_ID(N'dbo.VW_TAN_USERS', N'V') IS NOT NULL
    DROP VIEW dbo.VW_TAN_USERS;
GO
CREATE VIEW dbo.VW_TAN_USERS
AS
SELECT
    u.id AS user_id,
    u.username,
    NULLIF(LTRIM(RTRIM(CONCAT(u.first_name, N' ', u.last_name))), N'') AS full_name,
    COALESCE(
        NULLIF(LTRIM(RTRIM(CONCAT(u.first_name, N' ', u.last_name))), N''),
        u.username
    ) AS display_name,
    u.email,
    u.is_active,
    u.date_joined
FROM dbo.auth_user AS u;
GO


/* --------------------------------------------------------------------------
   1) Main detail view — one row per Action or Log event
      Re-run this script anytime; CREATE OR ALTER keeps it current.
   -------------------------------------------------------------------------- */
CREATE OR ALTER VIEW dbo.VW_TAN_ACTION_LOGS_ACTIVITY
AS
WITH users AS (
    SELECT
        u.id AS user_id,
        u.username,
        NULLIF(LTRIM(RTRIM(CONCAT(u.first_name, N' ', u.last_name))), N'') AS full_name,
        COALESCE(
            NULLIF(LTRIM(RTRIM(CONCAT(u.first_name, N' ', u.last_name))), N''),
            u.username
        ) AS display_name,
        LOWER(LTRIM(RTRIM(u.username))) AS username_key,
        LOWER(LTRIM(RTRIM(CONCAT(u.first_name, N' ', u.last_name)))) AS full_name_key
    FROM dbo.auth_user AS u
),
/* First time this ticket was assigned into Action & Logs for each user */
pickup_first AS (
    SELECT
        p.ticket_id,
        p.assigned_user_id AS user_id,
        MIN(p.picked_at) AS entered_action_logs_at
    FROM dbo.ticket_analysis_new_pickup AS p
    WHERE ISNULL(p.ticket_id, N'') <> N''
    GROUP BY p.ticket_id, p.assigned_user_id
),
/* ---- ISM Action rows (JSON inside ticket_analysis.field_values) ---- */
ism_raw AS (
    SELECT
        ta.id AS analysis_id,
        ta.ticket_id,
        COALESCE(
            NULLIF(LTRIM(RTRIM(j.ism_action)), N''),
            NULLIF(LTRIM(RTRIM(j.action)), N'')
        ) AS action_type,
        COALESCE(
            NULLIF(LTRIM(RTRIM(j.ism_action_description)), N''),
            NULLIF(LTRIM(RTRIM(j.description)), N'')
        ) AS event_description,
        TRY_CONVERT(datetime2,
            NULLIF(LTRIM(RTRIM(COALESCE(j.ism_action_time, j.saved_at, N''))), N'')
        ) AS event_at,
        COALESCE(
            NULLIF(LTRIM(RTRIM(j.ism_actioner)), N''),
            NULLIF(LTRIM(RTRIM(j.saved_by)), N'')
        ) AS actioner_raw,
        NULLIF(LTRIM(RTRIM(j.id)), N'') AS entry_id
    FROM dbo.ticket_analysis AS ta
    CROSS APPLY OPENJSON(
        JSON_VALUE(ta.field_values, '$."operational_layer.context.ism_action_entries"')
    ) WITH (
        id                     nvarchar(64)   '$.id',
        ism_action             nvarchar(256)  '$.ism_action',
        action                 nvarchar(256)  '$.action',
        ism_action_description nvarchar(max)  '$.ism_action_description',
        description            nvarchar(max)  '$.description',
        ism_action_time        nvarchar(100)  '$.ism_action_time',
        saved_at               nvarchar(100)  '$.saved_at',
        ism_actioner           nvarchar(256)  '$.ism_actioner',
        saved_by               nvarchar(256)  '$.saved_by'
    ) AS j
    WHERE ISNULL(ta.ticket_id, N'') <> N''
      AND JSON_VALUE(ta.field_values, '$."operational_layer.context.ism_action_entries"') IS NOT NULL
),
ism_events AS (
    SELECT
        r.ticket_id,
        r.analysis_id,
        N'ism_action' AS event_kind,          -- Action vs Log
        r.action_type AS action_type,         -- Accept / Reject / Update / ...
        CAST(NULL AS nvarchar(32)) AS log_type,
        r.event_at,
        CAST(r.event_at AS date) AS event_day,
        r.event_description,
        r.actioner_raw AS actor_raw,
        u.user_id,
        u.username,
        u.full_name,
        u.display_name,
        r.entry_id AS source_key
    FROM ism_raw AS r
    OUTER APPLY (
        SELECT TOP (1) *
        FROM users AS u
        WHERE u.username_key = LOWER(LTRIM(RTRIM(r.actioner_raw)))
           OR (
                u.full_name_key IS NOT NULL
                AND u.full_name_key <> N''
                AND u.full_name_key = LOWER(LTRIM(RTRIM(r.actioner_raw)))
              )
        ORDER BY
            CASE WHEN u.username_key = LOWER(LTRIM(RTRIM(r.actioner_raw))) THEN 0 ELSE 1 END,
            u.user_id
    ) AS u
    WHERE r.event_at IS NOT NULL
      AND ISNULL(r.action_type, N'') <> N''
),
/* ---- Engagement Log rows (phone / email / meeting / escalation) ---- */
log_events AS (
    SELECT
        ta.ticket_id,
        ta.id AS analysis_id,
        N'interaction_log' AS event_kind,
        CAST(NULL AS nvarchar(256)) AS action_type,
        l.interaction_type AS log_type,       -- phone / email / meeting / escalation
        l.created_at AS event_at,
        CAST(l.created_at AS date) AS event_day,
        l.description AS event_description,
        COALESCE(u.display_name, u.username, CONVERT(nvarchar(32), l.user_id)) AS actor_raw,
        u.user_id,
        u.username,
        u.full_name,
        u.display_name,
        CONVERT(nvarchar(64), l.id) AS source_key
    FROM dbo.ticket_analysis_interaction_log AS l
    INNER JOIN dbo.ticket_analysis AS ta ON ta.id = l.analysis_id
    LEFT JOIN users AS u ON u.user_id = l.user_id
    WHERE ISNULL(ta.ticket_id, N'') <> N''
      AND l.created_at IS NOT NULL
),
all_events AS (
    SELECT * FROM ism_events
    UNION ALL
    SELECT * FROM log_events
)
SELECT
    e.ticket_id,
    e.analysis_id,
    e.event_kind,                 -- 'ism_action' | 'interaction_log'
    e.action_type,                -- filled for Actions (Accept, Reject, Update, ...)
    e.log_type,                   -- filled for Logs (phone, email, meeting, escalation)
    CASE
        WHEN e.event_kind = N'ism_action' THEN e.action_type
        ELSE e.log_type
    END AS event_type_label,      -- single column for charts/filters
    e.event_at,                   -- exact work datetime
    e.event_day,                  -- calendar day of the work
    e.event_description,
    e.actor_raw,                  -- original text / fallback
    e.user_id,                    -- dbo.auth_user.id (join key)
    e.username,
    e.full_name,
    e.display_name,               -- preferred name for reports
    pf.entered_action_logs_at,    -- first pickup into Action & Logs for this user+ticket
    CAST(pf.entered_action_logs_at AS date) AS entered_action_logs_day,
    e.source_key
FROM all_events AS e
LEFT JOIN pickup_first AS pf
    ON pf.ticket_id = e.ticket_id
   AND pf.user_id = e.user_id;
GO


/* --------------------------------------------------------------------------
   2) Daily summary by user (ready for Excel / Power BI)
   -------------------------------------------------------------------------- */
CREATE OR ALTER VIEW dbo.VW_TAN_ACTION_LOGS_DAILY
AS
SELECT
    event_day,
    user_id,
    username,
    display_name,
    COUNT(*) AS event_count,
    COUNT(DISTINCT ticket_id) AS distinct_tickets,
    SUM(CASE WHEN event_kind = N'ism_action' THEN 1 ELSE 0 END) AS action_count,
    SUM(CASE WHEN event_kind = N'interaction_log' THEN 1 ELSE 0 END) AS log_count
FROM dbo.VW_TAN_ACTION_LOGS_ACTIVITY
GROUP BY event_day, user_id, username, display_name;
GO


/* --------------------------------------------------------------------------
   3) Example queries
   -------------------------------------------------------------------------- */

-- A) All work events for a date range (detail)
SELECT
    ticket_id,
    display_name,
    username,
    entered_action_logs_day,
    event_day,
    event_at,
    event_kind,
    action_type,
    log_type,
    event_type_label,
    event_description
FROM dbo.VW_TAN_ACTION_LOGS_ACTIVITY
WHERE event_day BETWEEN CAST(DATEADD(DAY, -30, GETDATE()) AS date) AND CAST(GETDATE() AS date)
ORDER BY event_at DESC;

-- B) Daily report per user
SELECT *
FROM dbo.VW_TAN_ACTION_LOGS_DAILY
WHERE event_day BETWEEN CAST(DATEADD(DAY, -30, GETDATE()) AS date) AND CAST(GETDATE() AS date)
ORDER BY event_day DESC, distinct_tickets DESC;

-- C) One user history
SELECT *
FROM dbo.VW_TAN_ACTION_LOGS_ACTIVITY
WHERE username = N'Arezoo'   -- or: user_id = 8
ORDER BY event_at DESC;

-- D) Tickets that entered Action & Logs today (first pickup day)
SELECT DISTINCT
    ticket_id,
    display_name,
    username,
    entered_action_logs_at,
    entered_action_logs_day
FROM dbo.VW_TAN_ACTION_LOGS_ACTIVITY
WHERE entered_action_logs_day = CAST(GETDATE() AS date)
ORDER BY entered_action_logs_at DESC;
