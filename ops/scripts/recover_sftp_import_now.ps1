# Recover TAN SFTP import on OPS when Recent runs stuck at 0 files / 0 rows
# and/or WF transaction log is huge (FULL recovery).
#
# Run ON the app server (10.19.159.81), from ServiceManager root:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\recover_sftp_import_now.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\recover_sftp_import_now.ps1 -EmergencySimple
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\recover_sftp_import_now.ps1 -SkipLogShrink -FullSync
#
# Order:
#   1) Diagnose WF log
#   2) BACKUP LOG + shrink (or Emergency SIMPLE)
#   3) Clear stuck running import + lease + fail-cooldown
#   4) Optional: kill orphan sync python children
#   5) Full SFTP sync (foreground — wait until finished)

param(
    [switch]$EmergencySimple,
    [switch]$SkipLogShrink,
    [switch]$SkipSync,
    [switch]$FullSync,
    # Prefer a path that usually exists on SQL host 10.19.159.82 (F:\Backup\WF often missing).
    [string]$BackupPath = "D:\MSSQL\Data\WF_log_maintenance.trn",
    [int]$TargetMb = 2048
)

$ErrorActionPreference = "Continue"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not (Test-Path (Join-Path $root "manage.py"))) {
    $root = "C:\NewProject\ServiceManager\ServiceManager"
}
Set-Location $root

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $localPy = Join-Path $root "..\WF\Scripts\python.exe"
    if (Test-Path $localPy) { $py = (Resolve-Path $localPy).Path }
}
if (-not (Test-Path $py)) { $py = "python" }

$logDir = Join-Path $root "ops\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $logDir "recover_sftp_import_$stamp.log"

function Write-Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

Write-Log "=== recover_sftp_import_now ==="
Write-Log "Root=$root"
Write-Log "Python=$py"
Write-Log "Log=$log"

Write-Log "[0/6] Stop orphan sync/refresh Python jobs FIRST (they hold SQL transactions)…"
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'sync_ticket_analysis_new_sftp|run_tan_sftp_cycle|refresh_tan_dashboard|clear_tan_stuck'
    } |
    ForEach-Object {
        Write-Log ("Stopping PID {0}: {1}" -f $_.ProcessId, $_.CommandLine)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2

Write-Log "[1/6] WF transaction log report…"
& $py manage.py wf_log_maintenance --skip-checks 2>&1 | ForEach-Object {
    $_ | Tee-Object -FilePath $log -Append
}

Write-Log "[1b] KILL open WF transactions that block shrink / clear…"
& $py manage.py wf_log_maintenance --skip-checks --kill-open-transactions --execute 2>&1 |
    ForEach-Object { $_ | Tee-Object -FilePath $log -Append }

if (-not $SkipLogShrink) {
    if ($EmergencySimple) {
        Write-Log "[2/6] EMERGENCY SIMPLE shrink (target ${TargetMb} MB)…"
        & $py manage.py wf_log_maintenance --skip-checks --execute --emergency-simple --target-mb $TargetMb 2>&1 |
            ForEach-Object { $_ | Tee-Object -FilePath $log -Append }
    } else {
        Write-Log "[2/6] BACKUP LOG + shrink → $BackupPath (target ${TargetMb} MB)…"
        & $py manage.py wf_log_maintenance --skip-checks --execute --target-mb $TargetMb --backup-path $BackupPath 2>&1 |
            ForEach-Object { $_ | Tee-Object -FilePath $log -Append }
        if ($LASTEXITCODE -ne 0) {
            Write-Log "BACKUP LOG failed — falling back to EMERGENCY SIMPLE…"
            & $py manage.py wf_log_maintenance --skip-checks --execute --emergency-simple --target-mb $TargetMb 2>&1 |
                ForEach-Object { $_ | Tee-Object -FilePath $log -Append }
        }
    }
    Write-Log "Log after shrink:"
    & $py manage.py wf_log_maintenance --skip-checks 2>&1 | ForEach-Object {
        $_ | Tee-Object -FilePath $log -Append
    }
} else {
    Write-Log "[2/6] SkipLogShrink — assuming log already OK"
}

Write-Log "[3/6] Clear stuck import + lease + cooldown…"
& $py manage.py clear_tan_stuck_import --force --skip-checks 2>&1 | ForEach-Object {
    $_ | Tee-Object -FilePath $log -Append
}

Write-Log "[3b] Remove stale SFTP download locks if present…"
$lockCandidates = @(
    (Join-Path $root "SDM_Data\.tan_sftp_download.lock"),
    (Join-Path $root "media\SDM_Data\.tan_sftp_download.lock"),
    "D:\SDM_Data\.tan_sftp_download.lock",
    "C:\SDM_Data\.tan_sftp_download.lock"
)
foreach ($lockPath in $lockCandidates) {
    if (Test-Path $lockPath) {
        try {
            Remove-Item $lockPath -Force
            Write-Log "Removed lock: $lockPath"
        } catch {
            Write-Log "Could not remove lock $lockPath : $_"
        }
    }
}

Write-Log "[4/6] Re-check no orphan sync processes…"
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'sync_ticket_analysis_new_sftp|run_tan_sftp_cycle'
    } |
    ForEach-Object {
        Write-Log ("Stopping PID {0}: {1}" -f $_.ProcessId, $_.CommandLine)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }

if ($SkipSync) {
    Write-Log "[5/6] SkipSync — cleared only. Start Full sync from UI or re-run without -SkipSync."
    Write-Log "DONE (no sync)"
    exit 0
}

Write-Log "[5/6] Starting Full SFTP sync (foreground — may take 30–90+ minutes)…"
# Always --full after recovery so checksum skip cannot hide new remote files.
$syncArgs = @("manage.py", "sync_ticket_analysis_new_sftp", "--skip-checks", "--full")
& $py @syncArgs 2>&1 | ForEach-Object { $_ | Tee-Object -FilePath $log -Append }
$code = $LASTEXITCODE
Write-Log "Sync exit code=$code"

if ($code -eq 0) {
    Write-Log "Refreshing All Tickets live (fast)…"
    & $py manage.py refresh_tan_dashboard_data --fast --skip-checks 2>&1 |
        ForEach-Object { $_ | Tee-Object -FilePath $log -Append }
}

Write-Log "DONE — check Management → TAN SFTP Recent runs for success + non-zero files/rows"
exit $code
