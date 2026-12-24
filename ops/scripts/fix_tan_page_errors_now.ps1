# Fix Ticket Analysis New: All Tickets HTTP 500 and session-refresh redirect loop.
# Copy onto ops:
#   ops\scripts\fix_tan_page_errors_now.ps1
#   services\management\commands\fix_tan_page_errors_now.py
#   plus the app files listed at the bottom of this script.
#
# Run FROM app root. This restarts Waitress so the new Python modules load.
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_tan_page_errors_now.ps1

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
$log = Join-Path $logDir "fix_tan_page_errors_$stamp.log"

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
            $loc = ""
            try { $loc = [string]$resp.Headers["Location"] } catch {}
            Write-Log ("SMOKE {0} => HTTP {1} Location={2}" -f $url, $code, $loc)
            return $code
        }
        Write-Log ("SMOKE {0} FAILED: {1}" -f $url, $_.Exception.Message)
        return 0
    }
}

$required = @(
    "services\middleware.py",
    "services\urls.py",
    "services\ticket_analysis_new_views.py",
    "services\ticket_analysis_new_all_tickets_live.py",
    "services\static\services\js\session_keepalive.js",
    "services\templates\services\base.html",
    "ServiceManager\settings.py",
    "services\management\commands\fix_tan_page_errors_now.py"
)
foreach ($rel in $required) {
    $path = Join-Path $AppRoot $rel
    if (-not (Test-Path $path)) {
        Write-Log "MISSING $path"
        exit 1
    }
}

Write-Log "=== fix_tan_page_errors_now ==="
Write-Log "[1/5] Diagnose + rebuild All Tickets live if the UI read fails…"
& $py manage.py fix_tan_page_errors_now --skip-checks 2>&1 | ForEach-Object {
    $_ | Tee-Object -FilePath $log -Append
}
Write-Log "diagnose exit=$LASTEXITCODE"

Write-Log "[2/5] collectstatic so session_keepalive.js is served…"
& $py manage.py collectstatic --noinput --skip-checks 2>&1 | ForEach-Object {
    $_ | Tee-Object -FilePath $log -Append
}

Write-Log "[3/5] Restart Waitress on 8090 so new modules load…"
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'serve\.py'
    } |
    ForEach-Object {
        Write-Log ("Stopping Waitress PID {0}" -f $_.ProcessId)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2
$env:HOST = "127.0.0.1"
$env:PORT = "8090"
$env:PORT_AUTO = "0"
$env:PYTHONIOENCODING = "utf-8"
Start-Process -FilePath $py -ArgumentList ".\serve.py" -WorkingDirectory $AppRoot -WindowStyle Normal
Start-Sleep -Seconds 8
if (-not (Test-Port8090)) {
    Write-Log "Waitress did not come back on 8090. Start serve.py and keep that window open."
    exit 1
}
Write-Log "Waitress is UP on 8090. Keep the new Python window open."

Write-Log "[4/5] Smoke slash forms (302/200 = OK; 301/308 = loop still present)…"
$s1 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ajax/session-refresh/" 15
$s2 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ajax/session-refresh" 15
$t1 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ajax/ticket-analysis-new/tickets/" 20
$t2 = Invoke-Smoke "http://127.0.0.1:8090/app/services/ajax/ticket-analysis-new/tickets" 20
$tan = Invoke-Smoke "http://127.0.0.1:8090/app/services/ticket-analysis-new/" 25

Write-Log "[5/5] Result"
Write-Log "session-refresh/ = $s1   session-refresh = $s2"
Write-Log "tickets/ = $t1   tickets = $t2"
Write-Log "TAN page = $tan"
Write-Log "Unauthenticated AJAX should be 302 to login, not 301/308/500."
Write-Log "Browser: http://ics-reports.mci.ir:8081/app/services/ticket-analysis-new/  then Ctrl+F5"
Write-Log "Required copies:"
Write-Log "  services\middleware.py"
Write-Log "  services\urls.py"
Write-Log "  services\ticket_analysis_new_views.py"
Write-Log "  services\ticket_analysis_new_all_tickets_live.py"
Write-Log "  services\static\services\js\session_keepalive.js"
Write-Log "  services\templates\services\base.html"
Write-Log "  ServiceManager\settings.py"
Write-Log "  ServiceManager\settings_ops.py  (if ops uses this settings module)"

$bad = @($s1, $s2, $t1, $t2) | Where-Object { $_ -in 0, 301, 308, 500 }
if ($bad.Count -gt 0) { exit 1 }
if ($tan -notin 200, 301, 302) { exit 1 }
exit 0
