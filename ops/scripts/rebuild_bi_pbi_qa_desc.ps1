# Rebuild descriptions + All Tickets/QA + BI CURRENT + Power BI FAST views.
# Use when BI/PBI CURRENT views are empty or QA Description is blank.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\rebuild_bi_pbi_qa_desc.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\rebuild_bi_pbi_qa_desc.ps1 -WithBiRematerialize
#
# NEVER run -WithBiRematerialize (or auto --bi-only) while SQL data drive (D:) is nearly full.
# Heavy SELECT INTO grows WF_log and will crash the host at <10MB free.

param(
    [switch]$WithBiRematerialize,
    [switch]$AllowAutoBiRematerialize,
    [long]$MinFreeMb = 2048
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

$py = Join-Path $repo "..\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $py) { throw "python not found" }

function Get-DriveFreeMb([string]$Letter) {
    $d = Get-PSDrive -Name $Letter -ErrorAction SilentlyContinue
    if (-not $d) { return $null }
    return [long]([math]::Floor($d.Free / 1MB))
}

Write-Host "Repo: $repo"
Write-Host "Python: $py"

# Local app disk (often C:) + warn about SQL D: which lives on 10.19.159.82
foreach ($letter in @('C', 'D', 'F', 'G')) {
    $free = Get-DriveFreeMb $letter
    if ($null -ne $free) {
        Write-Host ("  Drive {0}: free {1:N0} MB" -f $letter, $free)
    }
}

$dFree = Get-DriveFreeMb 'D'
if ($null -ne $dFree -and $dFree -lt $MinFreeMb) {
    Write-Host ""
    Write-Host "ABORT: Drive D: has only $dFree MB free (need >= $MinFreeMb MB)." -ForegroundColor Red
    Write-Host "Heavy BI rematerialize / SFTP import will fill WF_log and crash SQL." -ForegroundColor Red
    Write-Host "1) Stop this script / kill any stuck python rebuild." -ForegroundColor Yellow
    Write-Host "2) Shrink WF_log on SQL host (prefer F: backup path):" -ForegroundColor Yellow
    Write-Host '     .\ops\scripts\fix_wf_log_1tb.ps1 -Execute -BackupPath "F:\Backup\WF\WF_log_emergency.trn"'
    Write-Host "   or Emergency SIMPLE if BACKUP cannot write:" -ForegroundColor Yellow
    Write-Host "     .\ops\scripts\run_wf_log_emergency_simple.ps1 -TargetMb 2048"
    Write-Host "3) Clear stuck SFTP: python manage.py clear_tan_stuck_import --force" -ForegroundColor Yellow
    Write-Host "4) Re-run this script ONLY after D: has several GB free." -ForegroundColor Yellow
    throw "Disk D critically low ($dFree MB). Refusing rebuild."
}

& $py manage.py clear_tan_stuck_import --force --skip-checks

if ($WithBiRematerialize) {
    Write-Host "=== refresh_tan_dashboard_data --with-bi ===" -ForegroundColor Yellow
    Write-Host "WARNING: --with-bi can take 30-180+ min and grow WF_log heavily." -ForegroundColor Yellow
    & $py manage.py refresh_tan_dashboard_data --with-bi --skip-checks
} else {
    Write-Host "=== refresh_tan_dashboard_data (FAST path, no BI rematerialize) ==="
    & $py manage.py refresh_tan_dashboard_data --skip-checks
}
if ($LASTEXITCODE -ne 0) { throw "refresh_tan_dashboard_data failed: $LASTEXITCODE" }

# Auto BI rematerialize is DISABLED by default — it was filling D: on ops.
$needBi = & $py .\ops\scripts\_probe_need_bi_rematerialize.py
if ($needBi -eq '1') {
    if ($AllowAutoBiRematerialize -or $WithBiRematerialize) {
        Write-Host "=== BI period tables empty - running --bi-only ===" -ForegroundColor Yellow
        & $py manage.py refresh_tan_dashboard_data --bi-only --skip-checks
        if ($LASTEXITCODE -ne 0) { throw "BI rematerialize failed: $LASTEXITCODE" }
        & $py manage.py deploy_tan_pbi_report_views --skip-checks
        if ($LASTEXITCODE -ne 0) { throw "deploy_tan_pbi_report_views failed: $LASTEXITCODE" }
    } else {
        Write-Host "=== BI period tables empty — SKIPPED auto --bi-only ===" -ForegroundColor Yellow
        Write-Host "  Re-run with -AllowAutoBiRematerialize ONLY after D: has free space (several GB)."
        Write-Host "  Or: .\ops\scripts\rebuild_bi_pbi_qa_desc.ps1 -WithBiRematerialize"
    }
}

Write-Host "=== VERIFY ==="
& $py .\ops\scripts\_verify_bi_pbi_qa.py
Write-Host "DONE."
