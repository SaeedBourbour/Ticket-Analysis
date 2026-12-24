# Rebuild All Tickets live AFTER a successful SFTP sync.
# Copy to: C:\NewProject\ServiceManager\ServiceManager\ops\scripts\fix_all_tickets_now.ps1
# Also copy: services\management\commands\refresh_all_tickets_live_now.py
# And:       services\ticket_analysis_new_all_tickets_live.py
#
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_now.ps1

$ErrorActionPreference = "Continue"
$AppRoot = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $AppRoot "manage.py"))) {
    $here = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    if (Test-Path (Join-Path $here "manage.py")) { $AppRoot = $here }
}
Set-Location $AppRoot

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "=== fix_all_tickets_now ==="
Write-Host "AppRoot=$AppRoot"

$cmd = Join-Path $AppRoot "services\management\commands\refresh_all_tickets_live_now.py"
if (-not (Test-Path $cmd)) {
    Write-Host "MISSING: $cmd"
    Write-Host "Copy refresh_all_tickets_live_now.py into services\management\commands\"
    exit 1
}

# Prefer new command; fall back to dashboard refresh --fast
& $py manage.py refresh_all_tickets_live_now --skip-checks
$code = $LASTEXITCODE
if ($code -ne 0) {
    Write-Host "New command failed — fallback refresh_tan_dashboard_data --fast"
    & $py manage.py refresh_tan_dashboard_data --fast --skip-checks
    $code = $LASTEXITCODE
}

Write-Host "exit=$code"
Write-Host "Hard-refresh All Tickets (Ctrl+F5)."
exit $code
