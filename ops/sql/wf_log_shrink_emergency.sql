/*
================================================================================
WF transaction log emergency reclaim (ops SQL: 10.19.159.82, DB WF)
================================================================================
Error you see:
  The transaction log for database 'WF' is full due to 'LOG_BACKUP' (9002)

Run in SSMS (sysadmin) ON THE SQL SERVER HOST — not on the app server.
Batches must run in order. Do not skip step 2 when recovery = FULL.

If the drive that holds WF_log.ldf is nearly full (<1% free):
  - Prefer step 2a backup to a DIFFERENT drive that still has free space
    (edit @BackupPathOverride below), then shrink.
  - Only if no drive has room for .trn: use step 2b (SIMPLE) as last resort,
    then switch back to FULL and take a full backup ASAP.
================================================================================
*/
SET NOCOUNT ON;
USE [WF];
GO

/* ========== 1) Diagnostics ========== */
SELECT
    name AS db_name,
    recovery_model_desc,
    log_reuse_wait_desc,
    state_desc
FROM sys.databases
WHERE name = N'WF';

SELECT
    df.name AS logical_name,
    df.physical_name,
    CAST(df.size AS bigint) * 8.0 / 1024 AS size_mb,
    CAST(FILEPROPERTY(df.name, 'SpaceUsed') AS bigint) * 8.0 / 1024 AS used_mb
FROM sys.database_files AS df
WHERE df.type_desc = N'LOG';

DBCC SQLPERF(LOGSPACE);
GO

/* ========== 2a) BACKUP LOG (COMPRESSED) + SHRINK — preferred ========== */
DECLARE @LogicalLog sysname;
DECLARE @Physical   nvarchar(4000);
DECLARE @BackupDir  nvarchar(4000);
DECLARE @BackupPath nvarchar(4000);
DECLARE @Recovery   nvarchar(60);
/* If LDF drive (D:\MSSQL\Data) is full — REQUIRED: path on a drive WITH FREE SPACE.
   Example on ops SQL 10.19.159.82:
   N'F:\BackupWF\WF_log_emergency.trn'
   Create F:\BackupWF first. Leave empty ONLY if LDF drive still has free space. */
DECLARE @BackupPathOverride nvarchar(4000) = N'F:\BackupWF\WF_log_emergency.trn';

SELECT @Recovery = recovery_model_desc
FROM sys.databases WHERE name = N'WF';

SELECT TOP (1)
    @LogicalLog = name,
    @Physical = physical_name
FROM sys.database_files
WHERE type_desc = N'LOG';

SET @BackupDir = LEFT(@Physical, LEN(@Physical) - CHARINDEX(N'\', REVERSE(@Physical)));
SET @BackupPath = CASE
    WHEN NULLIF(LTRIM(RTRIM(@BackupPathOverride)), N'') IS NOT NULL
        THEN @BackupPathOverride
    ELSE @BackupDir + N'\WF_log_emergency_' + CONVERT(nvarchar(8), GETDATE(), 112) + N'.trn'
END;

PRINT CONCAT(N'recovery=', @Recovery);
PRINT CONCAT(N'logical=', @LogicalLog);
PRINT CONCAT(N'ldf=', @Physical);
PRINT CONCAT(N'backup_file=', @BackupPath);

IF @Recovery = N'FULL'
BEGIN
    PRINT N'Pass 1: BACKUP LOG WITH COMPRESSION...';
    BACKUP LOG [WF]
    TO DISK = @BackupPath
    WITH INIT, COMPRESSION, STATS = 5;
END
ELSE
BEGIN
    PRINT N'SIMPLE recovery: CHECKPOINT only.';
END

CHECKPOINT;
DBCC SHRINKFILE (@LogicalLog, TRUNCATEONLY);
DBCC SHRINKFILE (@LogicalLog, 2048);

/* Second pass — clears VLF stuck at end of file */
IF @Recovery = N'FULL'
BEGIN
    PRINT N'Pass 2: BACKUP LOG + SHRINK again...';
    BACKUP LOG [WF]
    TO DISK = @BackupPath
    WITH INIT, COMPRESSION, STATS = 5;
END

CHECKPOINT;
DBCC SHRINKFILE (@LogicalLog, 1024);

SELECT
    df.name AS logical_name,
    df.physical_name,
    CAST(df.size AS bigint) * 8.0 / 1024 AS size_mb,
    CAST(FILEPROPERTY(df.name, 'SpaceUsed') AS bigint) * 8.0 / 1024 AS used_mb,
    d.log_reuse_wait_desc
FROM sys.database_files AS df
CROSS JOIN sys.databases AS d
WHERE df.type_desc = N'LOG'
  AND d.name = N'WF';
GO

/*
========== 2b) LAST RESORT — only if 2a fails because disk has no room for .trn ==========
When BACKUP LOG cannot write anywhere, temporarily switch to SIMPLE, shrink, then
return to FULL. Take a FULL database backup immediately after.

USE [master];
ALTER DATABASE [WF] SET RECOVERY SIMPLE WITH NO_WAIT;
USE [WF];
CHECKPOINT;
DBCC SHRINKFILE (N'WF_log', 1024);   -- use logical name from step 1 if different
USE [master];
ALTER DATABASE [WF] SET RECOVERY FULL WITH NO_WAIT;

-- Then ASAP on a drive with free space:
-- BACKUP DATABASE [WF] TO DISK = N'E:\SQLBackup\WF_full_after_log_fix.bak' WITH COMPRESSION, INIT;
*/

/*
Troubleshooting:
  OS error 3 on BACKUP: path missing — set @BackupPathOverride to an existing folder
    on a drive that still has free space, then re-run step 2a.
  log_reuse_wait_desc = LOG_BACKUP: run BACKUP LOG again to a NEW .trn, then SHRINK.
  log_reuse_wait_desc = ACTIVE_TRANSACTION: find/kill long open transaction first:
    SELECT session_id, open_transaction_count, status
    FROM sys.dm_exec_sessions WHERE open_transaction_count > 0;
  After success: delete old *.trn emergency files to reclaim disk.
*/
