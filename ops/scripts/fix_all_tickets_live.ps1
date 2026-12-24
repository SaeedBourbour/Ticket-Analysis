# Rebuild All Tickets live from SFTP + dbo.tan_sftp_*.
# Default = incremental SFTP (fast). Use -Full only when checksum skip is wrong.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_live.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_live.ps1 -SkipSync
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_live.ps1 -Full
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_live.ps1 -StopWaitress

param(
    [switch]$SkipSync,
    [switch]$Full,
    [switch]$StopWaitress
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

$cycle = Join-Path $PSScriptRoot "run_tan_sftp_cycle.ps1"
$extra = @()
if ($SkipSync) { $extra += "-SkipSync" }
if ($Full) { $extra += "-Full" }
if ($StopWaitress) { $extra += "-StopWaitress" }

Write-Host "Delegating to run_tan_sftp_cycle.ps1 (incremental by default) …" -ForegroundColor Cyan
& powershell -ExecutionPolicy Bypass -File $cycle @extra
if ($LASTEXITCODE -ne 0) { throw "run_tan_sftp_cycle failed: $LASTEXITCODE" }

# Cheap thin Reject views (already refreshed inside cycle; keep alias wired)
$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if ($py) {
    Write-Host "=== Deploy VW_RejectTickets thin views (seconds) ===" -ForegroundColor Cyan
    & $py manage.py deploy_vw_reject_tickets --count --skip-checks
}

Write-Host ""
Write-Host "DONE." -ForegroundColor Green
Write-Host "Hard-refresh All Tickets (Ctrl+F5)."
