# Unblock Ticket Analysis HTTP 502 without starting another hanging Full sync.
# Copy these files onto the ops app:
#   ops\scripts\fix_tan_502_recover_now.ps1
#   services\management\commands\recover_tan_sftp_now.py
#   services\management\commands\clear_tan_stuck_import.py
#   services\ticket_analysis_new_import_guard.py
#   services\ticket_analysis_new_sync.py
#   services\irm_resource_lookup.py
#
# Run FROM app root (keep the Waitress window open):
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_tan_502_recover_now.ps1
#
# Options:
#   -SkipRecover     only smoke Waitress / TAN URLs
#   -FullSync        after unblock, run long SFTP Full sync
#   -ShrinkLog       emergency WF log shrink (disruptive)

param(
    [switch]$SkipRecover,
    [switch]$FullSync,
    [switch]$ShrinkLog
)

$ErrorActionPreference = "Continue"
$AppRoot = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $AppRoot "manage.py"))) {
    $here = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    if (Test-Path (Join-Path $here "manage.py")) { $AppRoot = $here }
}
Set-Location $AppRoot

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$logDir = Join-Path $AppRoot "ops\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $logDir "fix_tan_502_recover_$stamp.log"

function Write-Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

function Test-Port8090 {
    try {
        $c = Get-NetTCPConnection -LocalPort 8090 -State Listen -ErrorAction SilentlyContinue |
            Select-Object -First 1
        return [bool]$c
    } catch { return $false }
}

function Invoke-Smoke([string]$url, [int]$timeoutSec) {
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec $timeoutSec -MaximumRedirection 0 -ErrorAction Stop
        Write-Log ("SMOKE {0} => HTTP {1}" -f $url, [int]$r.StatusCode)
        return [int]$r.StatusCode
    } catch {
        $resp = $_.Exception.Response
        if ($resp -and $resp.StatusCode) {
            $code = [int]$resp.StatusCode
            Write-Log ("SMOKE {0} => HTTP {1}" -f $url, $code)
            return $code
        }
        Write-Log ("SMOKE {0} FAILED: {1}" -f $url, $_.Exception.Message)
        return 0
    }
}

Write-Log "=== fix_tan_502_recover_now ==="
Write-Log "AppRoot=$AppRoot"
Write-Log "Python=$py"
Write-Log "Log=$log"

Write-Log "[1/5] Ensure Waitress listening on 127.0.0.1:8090 (do not restart if already up)…"
if (Test-Port8090) {
    Write-Log "Port 8090 already listening."
} else {
    Write-Log "Port 8090 DOWN — starting Waitress in a NEW window. KEEP THAT WINDOW OPEN."
    $env:HOST = "127.0.0.1"
    $env:PORT = "8090"
    $env:PORT_AUTO = "0"
    $env:PYTHONIOENCODING = "utf-8"
    Start-Process -FilePath $py -ArgumentList ".\serve.py" -WorkingDirectory $AppRoot -WindowStyle Normal
    Start-Sleep -Seconds 6
    if (-not (Test-Port8090)) {
        Write-Log "Waitress still not listening. Start: .\ops\scripts\start_app_backend.ps1"
    } else {
        Write-Log "Waitress is UP on 8090."
    }
}

Invoke-Smoke "http://127.0.0.1:8090/app/services/" 15 | Out-Null
Invoke-Smoke "http://127.0.0.1:8090/app/services/ticket-analysis-new/" 25 | Out-Null
Invoke-Smoke "http://127.0.0.1:8090/app/services/ticket-analysis/" 25 | Out-Null

if ($SkipRecover) {
    Write-Log "SkipRecover — smoke only."
    exit 0
}

Write-Log "[2/5] Stop orphan sync/refresh python (leave serve.py / Waitress running)…"
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'sync_ticket_analysis_new_sftp|run_tan_sftp_cycle|refresh_tan_dashboard|refresh_all_tickets_live'
    } |
    ForEach-Object {
        Write-Log ("Stopping PID {0}" -f $_.ProcessId)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2

$cmdPath = Join-Path $AppRoot "services\management\commands\recover_tan_sftp_now.py"
if (-not (Test-Path $cmdPath)) {
    Write-Log "MISSING: $cmdPath"
    exit 1
}

Write-Log "[3/5] manage.py recover_tan_sftp_now (no Full sync unless -FullSync)…"
$args = @("manage.py", "recover_tan_sftp_now", "--skip-checks")
if ($ShrinkLog) { $args += @("--shrink-log", "--emergency-simple") }
if ($FullSync) { $args += "--full-sync" }

& $py @args 2>&1 | ForEach-Object {
    $_ | Tee-Object -FilePath $log -Append
}
$code = $LASTEXITCODE
Write-Log "recover exit=$code"

Write-Log "[4/5] Smoke TAN again on 8090 and IIS 8081…"
$tan8090 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ticket-analysis-new/" 30
$ta8090 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ticket-analysis/" 30
$tan8081 = Invoke-Smoke "http://127.0.0.1:8081/app/services/ticket-analysis-new/" 30

Write-Log "[5/5] Result"
Write-Log "Direct TAN :8090 = $tan8090 (302/200 = Waitress OK; 0/502 = still blocked)"
Write-Log "Direct TA  :8090 = $ta8090"
Write-Log "IIS TAN    :8081 = $tan8081 (if 8090 OK and 8081 is 502, IIS/ARR is the problem)"
Write-Log "Browser: http://ics-reports.mci.ir:8081/app/services/ticket-analysis-new/"
Write-Log "Keep the Python Waitress window open."
if ($tan8090 -in 200, 301, 302) {
    exit 0
}
exit 1
