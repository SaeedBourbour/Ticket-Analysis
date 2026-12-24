# Shrink WF transaction log to about half of its current size.
# Run on the app server console. Backup file is written on the SQL host.
#
# Diagnose only:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\shrink_wf_log_half.ps1
# Backup log, then shrink to half:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\shrink_wf_log_half.ps1 -Execute
# Last resort, only if BACKUP LOG fails because the SQL host has no room for the .trn:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\shrink_wf_log_half.ps1 -Execute -EmergencySimple
#
# Before -Execute, create F:\BackupWF on SQL Server 10.19.159.82 and leave free space there.

param(
    [switch]$Execute,
    [switch]$EmergencySimple,
    [string]$Server = "10.19.159.82",
    [string]$Database = "WF",
    [string]$BackupPath = "F:\BackupWF\WF_log_emergency_20261222.trn",
    [int]$TargetMb = 0
)

$ErrorActionPreference = "Stop"
$root = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $root "manage.py"))) {
    $root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
}
Set-Location $root

$logDir = Join-Path $root "ops\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logFile = Join-Path $logDir "shrink_wf_log_half_$stamp.log"

function Write-Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Write-Host $line
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

function Get-SettingsText {
    $settingsPath = Join-Path $root "ServiceManager\settings.py"
    if (Test-Path $settingsPath) {
        return Get-Content -LiteralPath $settingsPath -Raw -ErrorAction SilentlyContinue
    }
    return ""
}

function Get-DbUser {
    if ($env:DB_USER) { return $env:DB_USER }
    $text = Get-SettingsText
    if ($text -match "DB_USER'\s*,\s*'([^']+)'") { return $Matches[1] }
    if ($text -match 'DB_USER"\s*,\s*"([^"]+)"') { return $Matches[1] }
    return "admin"
}

function Get-DbPassword {
    if ($env:DB_PASSWORD) { return $env:DB_PASSWORD }
    $text = Get-SettingsText
    if ($text -match "DB_PASSWORD'\s*,\s*'([^']+)'") { return $Matches[1] }
    if ($text -match 'DB_PASSWORD"\s*,\s*"([^"]+)"') { return $Matches[1] }
    $secure = Read-Host "SQL password" -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
}

function Open-WfConnection {
    $user = Get-DbUser
    $password = Get-DbPassword
    $cs = "Server=$Server,1433;Database=master;User ID=$user;Password=$password;TrustServerCertificate=True;Encrypt=False;Connect Timeout=30"
    $conn = New-Object System.Data.SqlClient.SqlConnection $cs
    $handler = [System.Data.SqlClient.SqlInfoMessageEventHandler] {
        param($sender, $eventArgs)
        if ($eventArgs.Message) { Write-Log $eventArgs.Message }
    }
    $conn.add_InfoMessage($handler)
    $conn.FireInfoMessageEventOnUserErrors = $false
    $conn.Open()
    return $conn
}

function Invoke-WfSql {
    param(
        [System.Data.SqlClient.SqlConnection]$Connection,
        [string]$Sql,
        [switch]$NonQuery
    )
    Write-Log ("SQL: " + ($Sql -replace "\s+", " ").Trim())
    $cmd = $Connection.CreateCommand()
    $cmd.CommandText = $Sql
    $cmd.CommandTimeout = 0
    if ($NonQuery) {
        [void]$cmd.ExecuteNonQuery()
        return $null
    }
    $adapter = New-Object System.Data.SqlClient.SqlDataAdapter $cmd
    $table = New-Object System.Data.DataTable
    [void]$adapter.Fill($table)
    $rows = @()
    foreach ($dataRow in $table.Rows) {
        $item = [ordered]@{}
        foreach ($column in $table.Columns) {
            $item[$column.ColumnName] = $dataRow[$column.ColumnName]
        }
        $rows += [pscustomobject]$item
    }
    if ($rows.Count -gt 0) {
        $rows | Format-Table -AutoSize | Out-String -Width 220 | ForEach-Object {
            $text = $_.TrimEnd()
            if ($text) { Write-Log $text }
        }
    }
    return $rows
}

function Get-LogState {
    param([System.Data.SqlClient.SqlConnection]$Connection)
    $Connection.ChangeDatabase($Database)
    $sql = @"
SELECT
    d.recovery_model_desc,
    d.log_reuse_wait_desc,
    mf.name AS logical_name,
    mf.physical_name,
    CAST(mf.size AS bigint) * 8 AS size_kb,
    CAST(mf.size AS bigint) * 8 / 1024 AS size_mb,
    CAST(FILEPROPERTY(mf.name, 'SpaceUsed') AS bigint) * 8 / 1024 AS used_mb
FROM sys.databases AS d
CROSS JOIN sys.database_files AS mf
WHERE d.name = N'$Database'
  AND mf.type_desc = N'LOG';
"@
    $rows = @(Invoke-WfSql -Connection $Connection -Sql $sql)
    if ($rows.Count -lt 1) { return $null }
    return $rows[0]
}

function Test-SqlFolder {
    param(
        [System.Data.SqlClient.SqlConnection]$Connection,
        [string]$Folder
    )
    $safe = $Folder.Replace("'", "''")
    # xp_fileexist OUTPUT is 1 only for a file. A folder returns File Exists = 0
    # and File is a Directory = 1, so the result set must be used.
    $sql = @"
DECLARE @t TABLE (
    file_exists INT,
    file_is_a_directory INT,
    parent_directory_exists INT
);
INSERT INTO @t
EXEC master.dbo.xp_fileexist N'$safe';
SELECT file_is_a_directory AS folder_exists FROM @t;
"@
    try {
        $rows = @(Invoke-WfSql -Connection $Connection -Sql $sql)
        if ($rows.Count -gt 0) {
            return ([int]$rows[0].folder_exists -eq 1)
        }
    } catch {
        Write-Log ("Could not check backup folder: " + $_.Exception.Message)
    }
    return $null
}

function New-SqlFolder {
    param(
        [System.Data.SqlClient.SqlConnection]$Connection,
        [string]$Folder
    )
    $safe = $Folder.Replace("'", "''")
    Write-Log "Creating backup folder on SQL host: $Folder"
    Invoke-WfSql -Connection $Connection -Sql "EXEC master.dbo.xp_create_subdir N'$safe';" -NonQuery
    return (Test-SqlFolder -Connection $Connection -Folder $Folder)
}

Write-Log "=== WF log shrink ==="
Write-Log "Server=$Server Database=$Database"
Write-Log "Log file=$logFile"
Write-Log "Backup path on SQL host=$BackupPath"

$conn = Open-WfConnection
try {
    Write-Log "Current log state:"
    $before = Get-LogState -Connection $conn
    if (-not $before -or -not $before.logical_name) {
        throw "Could not read WF log file information."
    }

    $logical = [string]$before.logical_name
    $sizeMb = [int64]$before.size_mb
    $sizeKb = [int64]$before.size_kb
    $halfMb = [int64][math]::Floor($sizeMb / 2)
    if ($TargetMb -le 0) { $TargetMb = [int]$halfMb }
    if ($TargetMb -gt $halfMb) {
        Write-Log "Requested target is larger than half. Using half: $halfMb MB"
        $TargetMb = [int]$halfMb
    }
    if ($TargetMb -lt 64) { $TargetMb = 64 }

    Write-Log ("Logical log name: {0}" -f $logical)
    Write-Log ("Current size: {0} KB ({1} MB)" -f $sizeKb, $sizeMb)
    Write-Log ("Half target: {0} MB  (~{1} KB)" -f $TargetMb, ($TargetMb * 1024))
    Write-Log ("Recovery: {0}  reuse wait: {1}" -f $before.recovery_model_desc, $before.log_reuse_wait_desc)

    Write-Log "SQL host free space by drive (MB):"
    try {
        [void](Invoke-WfSql -Connection $conn -Sql "EXEC master.dbo.xp_fixeddrives;")
    } catch {
        Write-Log ("xp_fixeddrives unavailable: " + $_.Exception.Message)
    }

    if (-not $Execute) {
        Write-Log "Diagnose only. No backup and no shrink were run."
        Write-Log "Next command creates the backup folder on the SQL host, backs up the log, and shrinks it:"
        Write-Log "  powershell -ExecutionPolicy Bypass -File .\ops\scripts\shrink_wf_log_half.ps1 -Execute"
        exit 0
    }

    if ($EmergencySimple) {
        Write-Log "EMERGENCY SIMPLE: log backup chain will break. Take a FULL backup after this finishes."
        Invoke-WfSql -Connection $conn -Sql "ALTER DATABASE [$Database] SET RECOVERY SIMPLE WITH NO_WAIT;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; CHECKPOINT;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', TRUNCATEONLY);" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', $TargetMb);" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; CHECKPOINT;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', $TargetMb);" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "ALTER DATABASE [$Database] SET RECOVERY FULL WITH NO_WAIT;" -NonQuery
    } else {
        $backupDir = Split-Path -Parent $BackupPath
        $folderOk = Test-SqlFolder -Connection $conn -Folder $backupDir
        if ($folderOk -ne $true) {
            $folderOk = New-SqlFolder -Connection $conn -Folder $backupDir
        }
        if ($folderOk -ne $true) {
            throw "Backup folder is still missing on SQL Server ${Server}: $backupDir . Create that folder on the SQL server and grant the SQL Server service account Modify permission, then rerun."
        }

        $safeBackup = $BackupPath.Replace("'", "''")
        Write-Log "BACKUP LOG started. This can take a long time. Keep this window open."
        Invoke-WfSql -Connection $conn -Sql "BACKUP LOG [$Database] TO DISK = N'$safeBackup' WITH INIT, COMPRESSION, STATS = 5;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; CHECKPOINT;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', TRUNCATEONLY);" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', $TargetMb);" -NonQuery
        Write-Log "Second pass to release the end of the log file."
        Invoke-WfSql -Connection $conn -Sql "BACKUP LOG [$Database] TO DISK = N'$safeBackup' WITH INIT, COMPRESSION, STATS = 5;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; CHECKPOINT;" -NonQuery
        Invoke-WfSql -Connection $conn -Sql "USE [$Database]; DBCC SHRINKFILE (N'$logical', $TargetMb);" -NonQuery
    }

    Write-Log "Log state after shrink:"
    $after = Get-LogState -Connection $conn
    if ($after -and $after.logical_name) {
        $afterKb = [int64]$after.size_kb
        $afterMb = [int64]$after.size_mb
        Write-Log ("Size after: {0} KB ({1} MB)" -f $afterKb, $afterMb)
        if ($afterMb -le $halfMb) {
            Write-Log "Log file is at or below half of the starting size."
        } else {
            Write-Log "Log file is still above half. Used space or an open transaction may be holding the file."
        }
        Write-Log ("Recovery wait: {0}" -f $after.log_reuse_wait_desc)
    }
    Write-Log "Done."
} catch {
    Write-Log ("FAILED: " + $_.Exception.Message)
    Write-Log "Read the SQL error above. A missing backup folder or a full disk needs space on the SQL host."
    exit 1
} finally {
    if ($conn -and $conn.State -eq "Open") { $conn.Close() }
}
