# Import CSVs from services\SDM_Data into WF (upsert: new+changed rows merge with existing).
#
# Ops day-to-day: prefer Ticket Analysis New → SFTP Management (downloads from SFTP,
# replaces same filenames under services\SDM_Data, then upserts + refreshes views).
# Use this script only for offline / already-copied CSV folders.
#
# Usage on ops or local:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\import_sdm_data_local.ps1
# Optional:
#   .\ops\scripts\import_sdm_data_local.ps1 -SdmDir "D:\path\to\SDM_Data"
#   .\ops\scripts\import_sdm_data_local.ps1 -SkipBi


param(
    [string]$SdmDir = "",
    [switch]$SkipBi
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

if (-not $SdmDir) {
    $SdmDir = Join-Path $repo "services\SDM_Data"
}
if (-not (Test-Path $SdmDir)) {
    throw "SDM_Data folder not found: $SdmDir"
}

$env:TAN_SFTP_ALLOW_LOCAL_SOURCE = "1"
$py = Join-Path $repo "..\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $py) { throw "python not found" }

Write-Host "Repo: $repo"
Write-Host "SDM:  $SdmDir"
Write-Host "Python: $py"

& $py manage.py clear_tan_stuck_import --force
if ($LASTEXITCODE -ne 0) { Write-Warning "clear_tan_stuck_import exit $LASTEXITCODE" }

Write-Host "Full sync from local folder (upsert into tan_sftp_*)…"
& $py manage.py sync_ticket_analysis_new_sftp --full --local-dir $SdmDir
if ($LASTEXITCODE -ne 0) { throw "sync failed: $LASTEXITCODE" }

if (-not $SkipBi) {
    Write-Host "Refresh live / BI CURRENT (may take a while)…"
    & $py manage.py refresh_tan_dashboard_data
    & $py manage.py deploy_tan_pbi_report_views
}

Write-Host "DONE. Check Ticket Analysis New + Power BI CURRENT views."
