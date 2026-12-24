# Fix localhost / 127.0.0.1 on the OPS app server (IIS Landing :80).
# Run AS ADMINISTRATOR on the IIS host:
#
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_ops_localhost.ps1
#
# Common cause: Default Web Site only has host-header binding
#   *:80:ics-reports.mci.ir
# so http://localhost/ and http://127.0.0.1/ never hit the site.
#
# ASCII-only script (Windows PowerShell 5.1 safe).

$ErrorActionPreference = "Continue"
Import-Module WebAdministration -ErrorAction Stop

$siteName = "Default Web Site"

Write-Host "================================================" -ForegroundColor Cyan
Write-Host " OPS localhost / 127.0.0.1 fix (IIS :80)"
Write-Host (" Machine: {0}" -f $env:COMPUTERNAME)
Write-Host "================================================"

Write-Host ""
Write-Host "=== 1. Start IIS services ===" -ForegroundColor Cyan
Start-Service WAS -ErrorAction SilentlyContinue
Start-Service W3SVC -ErrorAction SilentlyContinue
Get-Service WAS, W3SVC | Format-Table Name, Status -AutoSize

$site = Get-Website -Name $siteName -ErrorAction SilentlyContinue
if (-not $site) {
    Write-Host ("FATAL: '{0}' not found." -f $siteName) -ForegroundColor Red
    Get-Website | Format-Table Name, State, physicalPath -AutoSize
    throw "Create/restore Default Web Site first."
}

Write-Host ""
Write-Host "=== 2. Start site + show current bindings ===" -ForegroundColor Cyan
try { Start-Website -Name $siteName } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
$phys = [Environment]::ExpandEnvironmentVariables($site.physicalPath)
Write-Host ("PhysicalPath: {0}" -f $phys)
Write-Host ("State:        {0}" -f (Get-Website -Name $siteName).State)
Get-WebBinding -Name $siteName | Format-Table protocol, bindingInformation -AutoSize

Write-Host ""
Write-Host "=== 3. Ensure catch-all http *:80: (empty hostname) ===" -ForegroundColor Cyan
$bindings = @(Get-WebBinding -Name $siteName)
$hasCatchAll80 = $false
foreach ($b in $bindings) {
    if ($b.protocol -ne "http") { continue }
    $info = [string]$b.bindingInformation
    if ($info -eq "*:80:" -or $info -eq "0.0.0.0:80:" -or $info -match "^:80:$") {
        $hasCatchAll80 = $true
        break
    }
}
if (-not $hasCatchAll80) {
    New-WebBinding -Name $siteName -Protocol http -Port 80 -IPAddress "*" -ErrorAction Stop
    Write-Host "Added binding *:80: (no host header) - localhost will now match." -ForegroundColor Green
} else {
    Write-Host "Catch-all *:80: already present." -ForegroundColor Green
}

$hasLoop80 = $false
foreach ($b in $bindings) {
    if ([string]$b.bindingInformation -match "127\.0\.0\.1:80") {
        $hasLoop80 = $true
        break
    }
}
if (-not $hasLoop80) {
    try {
        New-WebBinding -Name $siteName -Protocol http -Port 80 -IPAddress "127.0.0.1" -ErrorAction SilentlyContinue
        Write-Host "Added 127.0.0.1:80: binding" -ForegroundColor Green
    } catch {}
}

Write-Host ""
Write-Host "=== 4. Physical path content check ===" -ForegroundColor Cyan
if (-not (Test-Path $phys)) {
    Write-Host ("PhysicalPath MISSING: {0}" -f $phys) -ForegroundColor Red
    $candidates = @(
        "C:\inetpub\wwwroot",
        "C:\NewProject\ServiceManager\ServiceManager\landing",
        "C:\NewProject\ServiceManager\landing",
        "C:\NewApp\LandingPage",
        "C:\NewProject\LandingPage",
        "D:\LandingPage",
        "G:\LandingPage"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) {
            Write-Host ("  found candidate: {0}" -f $c) -ForegroundColor Yellow
        }
    }
    Write-Host "Set Default Web Site physical path to the folder that has index.html / portal files." -ForegroundColor Yellow
} else {
    $markers = @("index.html", "index.htm", "Default.htm", "web.config", "server.js", "package.json")
    foreach ($m in $markers) {
        $p = Join-Path $phys $m
        if (Test-Path $p) {
            Write-Host ("  OK  {0}" -f $m) -ForegroundColor Green
        } else {
            Write-Host ("  --  {0}" -f $m)
        }
    }
    Get-ChildItem $phys -ErrorAction SilentlyContinue | Select-Object -First 15 Name, Length, Mode |
        Format-Table -AutoSize
}

Write-Host ""
Write-Host "=== 5. Who listens on port 80 ===" -ForegroundColor Cyan
netstat -ano | findstr "LISTENING" | findstr ":80 "

Write-Host ""
Write-Host "=== 6. Smoke - localhost / 127.0.0.1 (NO Host header) ===" -ForegroundColor Cyan
$urls = @(
    "http://127.0.0.1/",
    "http://localhost/",
    "http://127.0.0.1/login",
    "http://localhost/login"
)
foreach ($u in $urls) {
    try {
        $r = Invoke-WebRequest $u -UseBasicParsing -MaximumRedirection 5 -TimeoutSec 15
        Write-Host ("OK   {0}  {1}" -f $r.StatusCode, $u) -ForegroundColor Green
    } catch {
        if ($_.Exception.Response) {
            Write-Host ("HTTP {0}  {1}" -f [int]$_.Exception.Response.StatusCode, $u) -ForegroundColor Yellow
        } else {
            Write-Host ("FAIL {0}" -f $u) -ForegroundColor Red
            Write-Host ("     {0}" -f $_.Exception.Message)
        }
    }
}

Write-Host ""
Write-Host "=== 7. Smoke - same URLs with Host ics-reports.mci.ir ===" -ForegroundColor Cyan
foreach ($u in @("http://127.0.0.1/", "http://127.0.0.1/login")) {
    try {
        $r = Invoke-WebRequest $u -Headers @{ Host = "ics-reports.mci.ir" } `
            -UseBasicParsing -MaximumRedirection 5 -TimeoutSec 15
        Write-Host ("OK   {0}  {1} (Host ics-reports)" -f $r.StatusCode, $u) -ForegroundColor Green
    } catch {
        if ($_.Exception.Response) {
            Write-Host ("HTTP {0}  {1} (Host ics-reports)" -f [int]$_.Exception.Response.StatusCode, $u) -ForegroundColor Yellow
        } else {
            Write-Host ("FAIL {0} (Host ics-reports)" -f $u) -ForegroundColor Red
        }
    }
}

Write-Host ""
Write-Host "=== RESULT ===" -ForegroundColor Cyan
Write-Host "On THIS server browser open:"
Write-Host "  http://localhost/"
Write-Host "  http://127.0.0.1/"
Write-Host "  http://localhost/login"
Write-Host ""
Write-Host "If still FAIL:"
Write-Host "  A. W3SVC not Running -> Start-Service W3SVC"
Write-Host "  B. Site Stopped -> Start-Website 'Default Web Site'"
Write-Host "  C. Only host-header binding existed -> step 3 should have fixed"
Write-Host "  D. PhysicalPath empty/wrong -> put Landing files there"
Write-Host "  E. For /app start Waitress -> .\ops\scripts\start_app_backend.ps1"
Write-Host ""
Write-Host "Then re-run: .\ops\scripts\fix_ops_ports_80_8081.ps1  (ARR /app + :8081)"
