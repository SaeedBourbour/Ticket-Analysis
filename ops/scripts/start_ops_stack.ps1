# Unified OPS start: Landing FIRST (:80 IIS), then mCatalog Waitress (:8090).
# Run AS ADMINISTRATOR on the app server:
#
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\start_ops_stack.ps1
#
# Optional:
#   -SkipIisFix     do not run ARR / binding repair
#   -SkipSmoke      skip HTTP checks
#   -NoWaitressWindow  start Waitress in this window (blocks)
#
# ASCII-only (Windows PowerShell 5.1 safe).

param(
    [switch]$SkipIisFix,
    [switch]$SkipSmoke,
    [switch]$NoWaitressWindow
)

$ErrorActionPreference = "Continue"

function Resolve-RepoRoot {
    $candidates = @(
        "C:\NewProject\ServiceManager\ServiceManager",
        (Resolve-Path (Join-Path $PSScriptRoot "..\..") -ErrorAction SilentlyContinue).Path
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path (Join-Path $c "serve.py"))) { return $c }
    }
    throw "serve.py not found. Run from ops server under C:\NewProject\ServiceManager\ServiceManager"
}

$repo = Resolve-RepoRoot
Set-Location $repo

Write-Host "================================================" -ForegroundColor Cyan
Write-Host " OPS STACK START"
Write-Host " 1) Landing  (IIS :80)"
Write-Host " 2) mCatalog (Waitress 127.0.0.1:8090)"
Write-Host " Repo: $repo"
Write-Host "================================================"
Write-Host ""

# --- Step 1: Landing via IIS ---
Write-Host "=== STEP 1: Landing (IIS) ===" -ForegroundColor Cyan
Start-Service WAS -ErrorAction SilentlyContinue
Start-Service W3SVC -ErrorAction SilentlyContinue
try { Import-Module WebAdministration -ErrorAction Stop } catch {
    Write-Host "WebAdministration missing - is IIS installed?" -ForegroundColor Red
    throw
}

$site80 = Get-Website -Name "Default Web Site" -ErrorAction SilentlyContinue
if (-not $site80) {
    Write-Host "Default Web Site not found. Create Landing IIS site on :80 first." -ForegroundColor Red
    throw "Missing Default Web Site"
}
try { Start-Website -Name "Default Web Site" } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }

# Catch-all *:80: so localhost works (not only ics-reports host header)
$bindings = @(Get-WebBinding -Name "Default Web Site")
$hasCatchAll = $false
foreach ($b in $bindings) {
    if ($b.protocol -eq "http" -and ([string]$b.bindingInformation -eq "*:80:")) {
        $hasCatchAll = $true
        break
    }
}
if (-not $hasCatchAll) {
    try {
        New-WebBinding -Name "Default Web Site" -Protocol http -Port 80 -IPAddress "*" -ErrorAction SilentlyContinue
        Write-Host "Added *:80: catch-all binding for localhost." -ForegroundColor Green
    } catch {}
}

$phys = [Environment]::ExpandEnvironmentVariables($site80.physicalPath)
Write-Host ("Landing PhysicalPath: {0}" -f $phys)
Write-Host ("Landing State:        {0}" -f (Get-Website -Name "Default Web Site").State)

if (-not $SkipIisFix) {
    $fixPorts = Join-Path $repo "ops\scripts\fix_ops_ports_80_8081.ps1"
    if (Test-Path $fixPorts) {
        Write-Host "Applying IIS :80 / :8081 ARR fix ..." -ForegroundColor Yellow
        try {
            powershell -NoProfile -ExecutionPolicy Bypass -File $fixPorts
        } catch {
            Write-Host ("fix_ops_ports warning: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
        }
    }
}

# Ensure mcatalog site started (public /app)
$mc = Get-Website | Where-Object { $_.Name -eq "mcatalog" }
if ($mc) {
    try { Start-Website -Name "mcatalog" } catch {}
    Write-Host ("mcatalog site State: {0}" -f (Get-Website -Name "mcatalog").State)
} else {
    Write-Host "Site mcatalog on :8081 not found - /app public URL may 404 until created." -ForegroundColor Yellow
}

if (-not $SkipSmoke) {
    Write-Host "Smoke Landing ..." -ForegroundColor Cyan
    foreach ($u in @("http://127.0.0.1/", "http://localhost/")) {
        try {
            $r = Invoke-WebRequest $u -UseBasicParsing -MaximumRedirection 5 -TimeoutSec 12
            Write-Host ("OK   {0}  {1}" -f $r.StatusCode, $u) -ForegroundColor Green
        } catch {
            if ($_.Exception.Response) {
                Write-Host ("HTTP {0}  {1}" -f [int]$_.Exception.Response.StatusCode, $u) -ForegroundColor Yellow
            } else {
                Write-Host ("FAIL {0}  {1}" -f $u, $_.Exception.Message) -ForegroundColor Red
            }
        }
    }
}

Write-Host ""
Write-Host "=== STEP 2: mCatalog Waitress :8090 ===" -ForegroundColor Cyan

# Prefer WF venv python if present
$pyCandidates = @(
    "C:\NewProject\WF\Scripts\python.exe",
    "C:\NewProject\ServiceManager\WF\Scripts\python.exe",
    (Join-Path (Split-Path $repo -Parent) "WF\Scripts\python.exe")
)
$python = $null
foreach ($p in $pyCandidates) {
    if (Test-Path $p) { $python = $p; break }
}
if (-not $python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $python = $cmd.Source }
}
if (-not $python) { throw "python.exe not found (activate WF venv or install under C:\NewProject\WF)" }

Write-Host ("Python: {0}" -f $python)

$envBlock = @"
Set-Location '$repo'
`$env:HOST = '127.0.0.1'
`$env:PORT = '8090'
`$env:PORT_AUTO = '0'
`$env:PYTHONIOENCODING = 'utf-8'
if (-not `$env:DB_HOST -or `$env:DB_HOST -match 'DESKTOP|localhost') {
  `$env:DB_HOST = '10.19.159.82'
}
if (-not `$env:MAGICDATA_DB_HOST) { `$env:MAGICDATA_DB_HOST = `$env:DB_HOST }
if (-not `$env:SDM_MOJ_DB_HOST) { `$env:SDM_MOJ_DB_HOST = `$env:DB_HOST }
Remove-Item Env:ALLOW_PORT_8081 -ErrorAction SilentlyContinue
Write-Host 'Waitress http://127.0.0.1:8090  (keep this window open)'
& '$python' .\serve.py
"@

if ($NoWaitressWindow) {
    Invoke-Expression $envBlock
} else {
    Start-Process powershell -ArgumentList @("-NoExit", "-NoProfile", "-Command", $envBlock)
    Write-Host "Waitress started in a new window." -ForegroundColor Green
    Start-Sleep -Seconds 4
}

if (-not $SkipSmoke) {
    Write-Host "Smoke mCatalog ..." -ForegroundColor Cyan
    foreach ($u in @(
        "http://127.0.0.1:8090/app/services/",
        "http://127.0.0.1:8081/app/services/",
        "http://127.0.0.1/app/services/"
    )) {
        try {
            $r = Invoke-WebRequest $u -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 15
            Write-Host ("OK   {0}  {1}" -f $r.StatusCode, $u) -ForegroundColor Green
        } catch {
            if ($_.Exception.Response) {
                Write-Host ("HTTP {0}  {1}" -f [int]$_.Exception.Response.StatusCode, $u) -ForegroundColor Yellow
            } else {
                Write-Host ("FAIL {0}  {1}" -f $u, $_.Exception.Message) -ForegroundColor Red
            }
        }
    }
}

Write-Host ""
Write-Host "=== DONE ===" -ForegroundColor Green
Write-Host "Landing:  http://127.0.0.1/   or  http://ics-reports.mci.ir/"
Write-Host "mCatalog: http://127.0.0.1:8081/app/services/  (via IIS)"
Write-Host "Backend:  http://127.0.0.1:8090/app/services/  (Waitress)"
Write-Host ""
Write-Host "After first deploy / SDM load, run once:"
Write-Host "  python manage.py ensure_tan_ops_ready"
Write-Host "  python manage.py import_tan_sdm_folder --local-dir .\services\SDM_Data"
