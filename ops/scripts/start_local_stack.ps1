# Local monorepo: Landing FIRST (:3001), then Django Waitress (:8090).
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\start_local_stack.ps1

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$landingScript = Join-Path $PSScriptRoot "start_landing_local.ps1"
$serve = Join-Path $repo "serve.py"

if (-not (Test-Path $serve)) { throw "serve.py not found under $repo" }
if (-not (Test-Path $landingScript)) { throw "start_landing_local.ps1 missing" }

Write-Host "Repo:     $repo" -ForegroundColor Cyan
Write-Host "1) Landing:  http://127.0.0.1:3001/login" -ForegroundColor Cyan
Write-Host "2) Django:   http://127.0.0.1:8090/app/services/" -ForegroundColor Cyan
Write-Host "Via LP:      http://localhost:3001/app/services/  (rewrite -> 8090)" -ForegroundColor Cyan
Write-Host ""

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { throw "python not on PATH (activate WF venv first)" }

$landingCmd = @"
`$env:MCATALOG_ORIGIN = 'http://127.0.0.1:8090'
powershell -ExecutionPolicy Bypass -File '$landingScript'
"@

$djangoCmd = @"
Set-Location '$repo'
`$env:PORT = '8090'
`$env:HOST = '127.0.0.1'
`$env:PORT_AUTO = '0'
`$env:PYTHONIOENCODING = 'utf-8'
python .\serve.py
"@

# Landing first, then mCatalog (as requested for ops parity)
Start-Process powershell -ArgumentList @("-NoExit", "-NoProfile", "-Command", $landingCmd)
Start-Sleep -Seconds 3
Start-Process powershell -ArgumentList @("-NoExit", "-NoProfile", "-Command", $djangoCmd)

Write-Host "Opened: Landing :3001 first, then Django :8090" -ForegroundColor Green
Write-Host "Open: http://127.0.0.1:3001/login" -ForegroundColor Yellow
