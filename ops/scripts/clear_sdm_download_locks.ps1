# Clear stuck SFTP download locks / leftover .part files under services\SDM_Data.
# Run on ops when sync fails with WinError 32 / Access Denied on *.csv.part.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\clear_sdm_download_locks.ps1

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$sdm = Join-Path $repo "services\SDM_Data"

Write-Host "SDM_Data: $sdm"
if (-not (Test-Path $sdm)) { throw "SDM_Data folder not found: $sdm" }

$lock = Join-Path $sdm ".tan_sftp_download.lock"
if (Test-Path $lock) {
    Remove-Item $lock -Force
    Write-Host "Removed lock: $lock"
} else {
    Write-Host "No lock file."
}

$parts = Get-ChildItem $sdm -File -Filter "*.csv.part*" -ErrorAction SilentlyContinue
foreach ($p in $parts) {
    try {
        Remove-Item $p.FullName -Force
        Write-Host "Removed $($p.Name)"
    } catch {
        Write-Warning "Still locked: $($p.Name) — $_"
    }
}

Write-Host ""
Write-Host "Next:"
Write-Host "  1) Ensure antivirus excludes SDM_Data (or temporarily pause scan)"
Write-Host "  2) Close Explorer windows open on SDM_Data"
Write-Host "  3) python manage.py clear_tan_stuck_import --force --skip-checks"
Write-Host "  4) Ticket Analysis New -> SFTP -> Force full sync"
