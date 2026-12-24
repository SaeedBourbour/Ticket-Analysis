# Run EMERGENCY SIMPLE shrink against SQL host 82 (WF_log ~TB).
# Requires network access to 10.19.159.82:1433.
# Breaks the FULL recovery log chain — take BACKUP DATABASE FULL immediately after.
#
# Usage (from ServiceManager app root or any machine that can reach SQL 82):
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\run_wf_log_emergency_simple.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\run_wf_log_emergency_simple.ps1 -TargetMb 2048

param(
    [string]$DbHost = "10.19.159.82",
    [int]$TargetMb = 2048
)

$ErrorActionPreference = "Stop"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not (Test-Path (Join-Path $root "manage.py"))) {
    $root = "H:\WF_Project_Phaze01\WF_Final\ServiceManager"
}
Set-Location $root

$env:DB_HOST = $DbHost
$env:MAGICDATA_DB_HOST = $DbHost
$env:SDM_MOJ_DB_HOST = $DbHost

$py = if (Test-Path "H:\WF_Project_Phaze01\WF_Final\WF\Scripts\python.exe") {
    "H:\WF_Project_Phaze01\WF_Final\WF\Scripts\python.exe"
} else {
    "python"
}

Write-Host "================================================" -ForegroundColor Red
Write-Host "  EMERGENCY SIMPLE shrink"
Write-Host "  DB_HOST   : $DbHost"
Write-Host "  TargetMB  : $TargetMb"
Write-Host "  NOTE      : log chain breaks — FULL backup after"
Write-Host "================================================" -ForegroundColor Red

& $py manage.py wf_log_maintenance --skip-checks --execute --emergency-simple --target-mb $TargetMb
if ($LASTEXITCODE -ne 0) {
    throw "wf_log_maintenance --execute --emergency-simple failed: $LASTEXITCODE"
}

Write-Host ""
Write-Host "=== Re-check ===" -ForegroundColor Cyan
& $py manage.py wf_log_maintenance --skip-checks
