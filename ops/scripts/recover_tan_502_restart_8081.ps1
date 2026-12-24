#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Emergency recovery when https://ics-reports.mci.ir shows HTTP 502 for Ticket Analysis New.

.DESCRIPTION
  IIS reverse-proxies /app to Waitress on 0.0.0.0:8081.
  502 almost always means Waitress is down, hung, or starved.
  Run THIS SCRIPT ON THE OPS SERVER (10.19.159.82), not on a developer PC.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\ops\scripts\recover_tan_502_restart_8081.ps1
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path (Join-Path $Root 'serve.py'))) {
    $Root = (Get-Location).Path
}
Set-Location $Root

Write-Host "=== TAN / mcatalog 502 recovery ===" -ForegroundColor Cyan
Write-Host "Root: $Root"

# Soften disk pressure signal (do not fail if missing)
try {
    Get-PSDrive -PSProvider FileSystem | ForEach-Object {
        $freeGb = [math]::Round(($_.Free / 1GB), 2)
        Write-Host ("  Drive {0}: {1} GB free" -f $_.Name, $freeGb)
    }
} catch {}

Write-Host "`n[1/4] Freeing port 8081 ..." -ForegroundColor Yellow
$kill = Join-Path $Root 'kill_port_8081.ps1'
if (Test-Path $kill) {
    & $kill
} else {
    Get-NetTCPConnection -LocalPort 8081 -ErrorAction SilentlyContinue |
        ForEach-Object {
            if ($_.OwningProcess -gt 0 -and $_.OwningProcess -ne 4) {
                Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
            }
        }
    Start-Sleep -Seconds 2
}

Write-Host "[2/4] Clearing stuck TAN import lease (best-effort) ..." -ForegroundColor Yellow
$py = Join-Path $Root '..\WF\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
try {
    & $py manage.py clear_tan_stuck_import --clear-cooldown 2>$null
} catch {
    Write-Host "  clear_tan_stuck_import skipped: $($_.Exception.Message)" -ForegroundColor DarkYellow
}

Write-Host "[3/4] Starting Waitress on 0.0.0.0:8081 ..." -ForegroundColor Yellow
$env:HOST = '0.0.0.0'
$env:PORT = '8081'
$env:PORT_AUTO = '0'
$env:ALLOW_PORT_8081 = '1'
$env:WAITRESS_THREADS = '16'
$env:TAN_INAPP_HEAVY_JOBS = '0'
$env:TAN_SFTP_SYNC_SUBPROCESS = '1'
$env:TAN_DISABLE_INAPP_SCHEDULER = '0'

$logDir = Join-Path $Root 'ops\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$outLog = Join-Path $logDir "waitress_8081_$stamp.out.log"
$errLog = Join-Path $logDir "waitress_8081_$stamp.err.log"

$proc = Start-Process -FilePath $py -ArgumentList @('serve.py') `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog `
    -PassThru

Start-Sleep -Seconds 4
Write-Host "[4/4] Smoke test http://127.0.0.1:8081/app/services/ ..." -ForegroundColor Yellow
$ok = $false
for ($i = 1; $i -le 8; $i++) {
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8081/app/services/' -UseBasicParsing -TimeoutSec 8
        Write-Host "  OK HTTP $([int]$r.StatusCode) (pid=$($proc.Id))" -ForegroundColor Green
        $ok = $true
        break
    } catch {
        Write-Host "  attempt $i failed: $($_.Exception.Message)"
        Start-Sleep -Seconds 2
    }
}

if (-not $ok) {
    Write-Host "Waitress did not answer. Check logs:" -ForegroundColor Red
    Write-Host "  $outLog"
    Write-Host "  $errLog"
    exit 1
}

Write-Host "`nNext for users:" -ForegroundColor Cyan
Write-Host "  https://ics-reports.mci.ir/app/services/ticket-analysis-new/"
Write-Host "  (hyphens, not spaces)"
Write-Host "`nThen deploy harden ZIP if not already applied:"
Write-Host "  offline_packages\publish_ops_tan_502_harden_20261117_164724.zip"
Write-Host "  then re-run this script."
