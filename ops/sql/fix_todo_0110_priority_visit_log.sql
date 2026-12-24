/*
================================================================================
Fix Todo List 500 on /app/services/todos/
Error: Invalid column name 'priority' / 'priority_order'

Cause : migration services.0110_todo_project_priority_visit_log not applied on ops WF DB
Safe  : idempotent — skip if objects already exist
Run on: WF (default Django DB) as db owner
================================================================================
*/

SET NOCOUNT ON;
SET XACT_ABORT ON;

BEGIN TRAN;

/* ---- 1) work_group_todo_projects.priority ---- */
IF COL_LENGTH(N'dbo.work_group_todo_projects', N'priority') IS NULL
BEGIN
    ALTER TABLE dbo.work_group_todo_projects
        ADD [priority] nvarchar(16) NOT NULL
            CONSTRAINT DF_wg_todo_proj_priority DEFAULT (N'medium');
    PRINT N'Added column work_group_todo_projects.priority';
END
ELSE
    PRINT N'Column priority already present';

/* ---- 2) work_group_todo_projects.priority_order ---- */
IF COL_LENGTH(N'dbo.work_group_todo_projects', N'priority_order') IS NULL
BEGIN
    ALTER TABLE dbo.work_group_todo_projects
        ADD [priority_order] smallint NOT NULL
            CONSTRAINT DF_wg_todo_proj_priority_order DEFAULT (2);
    PRINT N'Added column work_group_todo_projects.priority_order';
END
ELSE
    PRINT N'Column priority_order already present';

/* Keep order in sync with priority label */
UPDATE dbo.work_group_todo_projects
SET priority_order = CASE LOWER(LTRIM(RTRIM(priority)))
        WHEN N'high' THEN 1
        WHEN N'low' THEN 3
        ELSE 2
    END
WHERE priority_order IS NULL
   OR priority_order NOT IN (1, 2, 3);

/* ---- 3) Index (work_group, priority_order) ---- */
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'wg_todo_proj_prio_ord'
      AND object_id = OBJECT_ID(N'dbo.work_group_todo_projects')
)
BEGIN
    CREATE INDEX wg_todo_proj_prio_ord
        ON dbo.work_group_todo_projects (work_group_id, priority_order);
    PRINT N'Created index wg_todo_proj_prio_ord';
END
ELSE
    PRINT N'Index wg_todo_proj_prio_ord already present';

/* ---- 4) Visit log table (also part of 0110) ---- */
IF OBJECT_ID(N'dbo.work_group_todo_visit_logs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.work_group_todo_visit_logs (
        id int IDENTITY(1,1) NOT NULL PRIMARY KEY,
        visited_at datetime2 NOT NULL
            CONSTRAINT DF_wg_todo_visit_at DEFAULT (SYSUTCDATETIME()),
        source nvarchar(16) NOT NULL
            CONSTRAINT DF_wg_todo_visit_source DEFAULT (N'detail'),
        todo_id int NOT NULL,
        user_id int NULL,
        CONSTRAINT FK_wg_todo_visit_todo
            FOREIGN KEY (todo_id) REFERENCES dbo.work_group_todos(id) ON DELETE CASCADE,
        CONSTRAINT FK_wg_todo_visit_user
            FOREIGN KEY (user_id) REFERENCES dbo.auth_user(id) ON DELETE SET NULL
    );
    CREATE INDEX wg_todo_visit_todo ON dbo.work_group_todo_visit_logs (todo_id, visited_at);
    CREATE INDEX wg_todo_visit_user ON dbo.work_group_todo_visit_logs (user_id, visited_at);
    CREATE INDEX wg_todo_visit_at   ON dbo.work_group_todo_visit_logs (visited_at);
    PRINT N'Created table work_group_todo_visit_logs';
END
ELSE
    PRINT N'Table work_group_todo_visit_logs already present';

/* ---- 5) Record migration so Django migrate stays consistent ---- */
IF NOT EXISTS (
    SELECT 1 FROM dbo.django_migrations
    WHERE app = N'services' AND name = N'0110_todo_project_priority_visit_log'
)
BEGIN
    INSERT INTO dbo.django_migrations (app, name, applied)
    VALUES (N'services', N'0110_todo_project_priority_visit_log', SYSUTCDATETIME());
    PRINT N'Recorded django_migrations 0110_todo_project_priority_visit_log';
END
ELSE
    PRINT N'django_migrations 0110 already recorded';

COMMIT TRAN;
PRINT N'DONE — Todo priority columns ready. Reload /app/services/todos/';
GO
