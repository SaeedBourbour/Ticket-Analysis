# Reclaim WF transaction log (~1 TB) on ops.
# Run from app server (C:\NewProject\ServiceManager\ServiceManager) with WF venv.
# BACKUP path must exist on the SQL Server host (default 10.19.159.82), not only here.
#
# Usage:
#   .\ops\scripts\fix_wf_log_1tb.ps1                 # diagnose only
#   .\ops\scripts\fix_wf_log_1tb.ps1 -Execute        # BACKUP LOG + shrink
#   .\ops\scripts\fix_wf_log_1tb.ps1 -Execute -BackupPath "F:\Backup\WF\WF_log_emergency.trn"

param(
    [switch]$Execute,
    [switch]$EmergencySimple,
    [string]$BackupPath = "",
    [int]$TargetMb = 2048
)

$ErrorActionPreference = "Continue"
$root = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $root "manage.py"))) {
    $root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
}
Set-Location $root

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "=== WF log diagnostics ===" -ForegroundColor Cyan
& $py manage.py wf_log_maintenance --skip-checks
if (-not $Execute -and -not $EmergencySimple) {
    Write-Host ""
    Write-Host "Dry-run only. Preferred (folder must exist ON SQL host 10.19.159.82):" -ForegroundColor Yellow
    Write-Host "  1) On SQL host create e.g. F:\BackupWF  (or C:\Temp\WFBackup)"
    Write-Host "  2) .\ops\scripts\fix_wf_log_1tb.ps1 -Execute -BackupPath `"F:\BackupWF\WF_log_emergency.trn`""
    Write-Host ""
    Write-Host "If NO drive on SQL host can take a .trn (D: full, F: path missing):" -ForegroundColor Red
    Write-Host "  .\ops\scripts\fix_wf_log_1tb.ps1 -EmergencySimple -TargetMb 2048"
    Write-Host "  (breaks log chain — take FULL DB backup ASAP after)"
    exit 0
}

if ($EmergencySimple) {
    Write-Host "=== EMERGENCY SIMPLE SHRINK (target ${TargetMb} MB) ===" -ForegroundColor Red
    Write-Host "No BACKUP LOG file needed. Log chain WILL break — FULL backup after." -ForegroundColor Yellow
    Write-Host "Stop Waitress / kill stuck Python (BI rebuild / SFTP) first if sessions block shrink." -ForegroundColor Yellow
    & $py manage.py wf_log_maintenance --skip-checks --execute --emergency-simple --target-mb $TargetMb
    Write-Host "=== Done — re-check size ===" -ForegroundColor Cyan
    & $py manage.py wf_log_maintenance --skip-checks
    exit $LASTEXITCODE
}

Write-Host "=== EXECUTE BACKUP LOG + SHRINK (target ${TargetMb} MB) ===" -ForegroundColor Cyan
Write-Host "This can take a long time for a ~1 TB log. Do not close this window." -ForegroundColor Yellow

$mgrArgs = @(
    "manage.py", "wf_log_maintenance", "--skip-checks",
    "--execute", "--target-mb", "$TargetMb"
)
if ($BackupPath) {
    $mgrArgs += @("--backup-path", $BackupPath)
}

& $py @mgrArgs 2>&1 | Tee-Object -Variable out
$code = $LASTEXITCODE
$text = ($out | Out-String)

# Auto-fallback: path missing (OS error 3) or disk full (112) → Emergency SIMPLE
if ($code -ne 0 -or $text -match 'Operating system error 3|cannot find the path|error 112|there is not enough space') {
    Write-Host ""
    Write-Host "BACKUP LOG failed (path missing or no space). Falling back to EMERGENCY SIMPLE…" -ForegroundColor Red
    Write-Host "This does NOT need F:\Backup\WF. It shrinks WF_log in-place." -ForegroundColor Yellow
    & $py manage.py wf_log_maintenance --skip-checks --execute --emergency-simple --target-mb $TargetMb
    $code = $LASTEXITCODE
}

Write-Host "=== Done — re-check size ===" -ForegroundColor Cyan
& $py manage.py wf_log_maintenance --skip-checks
exit $code
