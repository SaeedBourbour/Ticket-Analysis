/*
Apply Todo List schema for countdown + assignee work logs (migration 0112).
Safe to re-run (IF NOT EXISTS guards).

  sqlcmd -S <host> -d <db> -E -i ops\sql\0112_todo_countdown_assignee_worklog.sql
  Or run in SSMS against the WF database.
*/
SET NOCOUNT ON;

IF COL_LENGTH(N'dbo.work_group_todos', N'countdown_paused_at') IS NULL
BEGIN
    ALTER TABLE dbo.work_group_todos
        ADD countdown_paused_at DATETIME2 NULL;
END
GO

IF COL_LENGTH(N'dbo.work_group_todos', N'countdown_paused_total_seconds') IS NULL
BEGIN
    ALTER TABLE dbo.work_group_todos
        ADD countdown_paused_total_seconds INT NOT NULL
            CONSTRAINT DF_work_group_todos_countdown_paused_total DEFAULT (0);
END
GO

IF OBJECT_ID(N'dbo.work_group_todo_assignee_states', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.work_group_todo_assignee_states (
        id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        status NVARCHAR(16) NOT NULL CONSTRAINT DF_todo_asg_status DEFAULT (N'active'),
        logged_minutes INT NOT NULL CONSTRAINT DF_todo_asg_mins DEFAULT (0),
        completed_at DATETIME2 NULL,
        countdown_paused_at DATETIME2 NULL,
        note NVARCHAR(MAX) NOT NULL CONSTRAINT DF_todo_asg_note DEFAULT (N''),
        updated_at DATETIME2 NOT NULL CONSTRAINT DF_todo_asg_upd DEFAULT (SYSUTCDATETIME()),
        created_at DATETIME2 NOT NULL CONSTRAINT DF_todo_asg_crt DEFAULT (SYSUTCDATETIME()),
        todo_id INT NOT NULL,
        user_id INT NOT NULL,
        work_group_id INT NULL,
        CONSTRAINT UQ_todo_assignee_state UNIQUE (todo_id, user_id)
    );
    CREATE INDEX work_group__todo_id_7a1c01_idx
        ON dbo.work_group_todo_assignee_states (todo_id, status);
    CREATE INDEX work_group__user_id_3b9e22_idx
        ON dbo.work_group_todo_assignee_states (user_id, status);
END
GO

IF OBJECT_ID(N'dbo.work_group_todo_work_logs', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.work_group_todo_work_logs (
        id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        minutes INT NOT NULL CONSTRAINT DF_todo_wl_mins DEFAULT (0),
        note NVARCHAR(MAX) NOT NULL CONSTRAINT DF_todo_wl_note DEFAULT (N''),
        marks_complete BIT NOT NULL CONSTRAINT DF_todo_wl_done DEFAULT (0),
        auto_seconds INT NOT NULL CONSTRAINT DF_todo_wl_auto DEFAULT (0),
        created_at DATETIME2 NOT NULL CONSTRAINT DF_todo_wl_crt DEFAULT (SYSUTCDATETIME()),
        todo_id INT NOT NULL,
        subtask_id INT NULL,
        user_id INT NOT NULL,
        work_group_id INT NULL
    );
    CREATE INDEX work_group__todo_id_9f2a11_idx
        ON dbo.work_group_todo_work_logs (todo_id, created_at);
    CREATE INDEX work_group__user_id_8c4d33_idx
        ON dbo.work_group_todo_work_logs (user_id, created_at);
END
GO

/* Record migration as applied so django_migrations stays consistent */
IF NOT EXISTS (
    SELECT 1 FROM dbo.django_migrations
    WHERE app = N'services' AND name = N'0112_todo_countdown_assignee_worklog'
)
BEGIN
    INSERT INTO dbo.django_migrations (app, name, applied)
    VALUES (N'services', N'0112_todo_countdown_assignee_worklog', SYSUTCDATETIME());
END
GO

PRINT N'0112_todo_countdown_assignee_worklog applied.';
