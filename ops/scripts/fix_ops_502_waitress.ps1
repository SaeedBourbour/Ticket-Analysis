# Fix HTTP 502 on ops: IIS :8081 proxies to Waitress 127.0.0.1:8090.
# Run as Administrator on the ops app server.
# Usage:
#   powershell -ExecutionPolicy Bypass -File C:\NewProject\ServiceManager\ServiceManager\ops\scripts\fix_ops_502_waitress.ps1

$ErrorActionPreference = "Continue"
$root = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $root "serve.py"))) {
    $root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
}
Set-Location $root

Write-Host "=== 1) Who listens on 8090? ===" -ForegroundColor Cyan
netstat -ano | findstr ":8090"

$pids = @()
netstat -ano | findstr ":8090" | ForEach-Object {
    if ($_ -match '\s+(\d+)\s*$') { $pids += [int]$Matches[1] }
}
$pids = $pids | Select-Object -Unique | Where-Object { $_ -gt 0 -and $_ -ne 0 }

Write-Host "=== 2) Stop stuck Waitress / serve.py on 8090 ===" -ForegroundColor Cyan
foreach ($procId in $pids) {
    try {
        $p = Get-Process -Id $procId -ErrorAction Stop
        Write-Host "Stopping PID $procId ($($p.ProcessName))"
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    } catch {
        Write-Host "PID $procId already gone"
    }
}

# Also stop orphaned manage.py deploys that hold SQL locks (optional, named match)
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'deploy_tan_pbi_workflow_steps_all_fast|refresh_workflow_steps_report|serve\.py'
    } |
    ForEach-Object {
        if ($_.CommandLine -match 'serve\.py' -or $_.CommandLine -match 'deploy_tan_pbi') {
            Write-Host "Stopping related python PID $($_.ProcessId)"
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }

Start-Sleep -Seconds 2

Write-Host "=== 3) Start Waitress backend ===" -ForegroundColor Cyan
$venvPython = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $venvPython)) { $venvPython = "python" }

$env:HOST = "127.0.0.1"
$env:PORT = "8090"
$env:PORT_AUTO = "0"
$env:PYTHONIOENCODING = "utf-8"
if (-not $env:DB_HOST) { $env:DB_HOST = "10.19.159.82" }

$log = Join-Path $root "var\waitress_8090.log"
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

Start-Process -FilePath $venvPython `
    -ArgumentList ".\serve.py" `
    -WorkingDirectory $root `
    -WindowStyle Minimized `
    -RedirectStandardOutput $log `
    -RedirectStandardError $log

Start-Sleep -Seconds 4

Write-Host "=== 4) Smoke ===" -ForegroundColor Cyan
netstat -ano | findstr ":8090"
try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:8090/app/services/" -UseBasicParsing -TimeoutSec 20
    Write-Host "8090 /app/services/ -> HTTP $($r.StatusCode)" -ForegroundColor Green
} catch {
    Write-Host "8090 smoke FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Check log: $log"
}

try {
    $r2 = Invoke-WebRequest -Uri "http://127.0.0.1:8081/app/services/" -UseBasicParsing -TimeoutSec 20
    Write-Host "8081 proxy -> HTTP $($r2.StatusCode)" -ForegroundColor Green
} catch {
    Write-Host "8081 still bad (IIS/ARR?): $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "If 8090 is OK but 8081 is 502: run ops\scripts\fix_ops_ports_80_8081.ps1"
}

Write-Host ""
Write-Host "Public: http://ics-reports.mci.ir:8081/app/services/ticket-analysis-new/"
Write-Host "Direct: http://127.0.0.1:8090/app/services/ticket-analysis-new/"
