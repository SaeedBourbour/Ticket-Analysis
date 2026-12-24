# Fix client access via VIP 10.19.252.106 -> this server (10.19.159.81)
# Landing /login is IIS :80/:443 — NOT Waitress :8090.
# Waitress 127.0.0.1:8090 is correct for /app proxy only.
#
# Run AS ADMIN on app server:
#   cd C:\NewProject\ServiceManager\ServiceManager
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_client_vip_access.ps1

$ErrorActionPreference = "Continue"
Import-Module WebAdministration

$serverIp = "10.19.159.81"
$vipIp = "10.19.252.106"

Write-Host "================================================" -ForegroundColor Cyan
Write-Host " Client access fix (VIP -> IIS)"
Write-Host " VIP (what clients ping): $vipIp"
Write-Host " App server (real IIS):   $serverIp"
Write-Host "================================================"

Write-Host ""
Write-Host "=== 1) Start IIS ===" -ForegroundColor Cyan
Start-Service WAS -ErrorAction SilentlyContinue
Start-Service W3SVC -ErrorAction SilentlyContinue
try { Start-Website -Name "Default Web Site" } catch { Write-Host $_.Exception.Message }

Write-Host ""
Write-Host "=== 2) Firewall allow 80/443/8081 ===" -ForegroundColor Cyan
foreach ($p in @(80, 443, 8081)) {
    $n = "ICS-Allow-TCP-$p"
    if (-not (Get-NetFirewallRule -Name $n -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -Name $n -DisplayName $n -Direction Inbound `
            -Protocol TCP -LocalPort $p -Action Allow -Profile Any | Out-Null
        Write-Host "Created $n"
    } else {
        Enable-NetFirewallRule -Name $n -ErrorAction SilentlyContinue
        Set-NetFirewallRule -Name $n -Enabled True -Action Allow -ErrorAction SilentlyContinue
        Write-Host "Enabled $n"
    }
}
Enable-NetFirewallRule -DisplayGroup "World Wide Web Services (HTTP)" -ErrorAction SilentlyContinue
Enable-NetFirewallRule -DisplayGroup "World Wide Web Services (HTTPS)" -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "=== 3) Bindings on Default Web Site ===" -ForegroundColor Cyan
Get-WebBinding -Name "Default Web Site" | Format-Table protocol, bindingInformation -AutoSize

# Ensure catch-all http *:80: exists
$b80 = Get-WebBinding -Name "Default Web Site" | Where-Object { $_.bindingInformation -eq "*:80:" -or $_.bindingInformation -eq "*:80:ics-reports.mci.ir" }
if (-not $b80) {
    New-WebBinding -Name "Default Web Site" -Protocol http -Port 80 -IPAddress "*" -ErrorAction SilentlyContinue
    Write-Host "Added *:80: binding"
}

Write-Host ""
Write-Host "=== 4) Who listens on 80/443/8081/8090 ===" -ForegroundColor Cyan
netstat -ano | findstr "LISTENING" | findstr ":80 "
netstat -ano | findstr "LISTENING" | findstr ":443 "
netstat -ano | findstr "LISTENING" | findstr ":8081"
netstat -ano | findstr "LISTENING" | findstr ":8090"

Write-Host ""
Write-Host "=== 5) Smoke on REAL server IP (not only 127.0.0.1) ===" -ForegroundColor Cyan
$urls = @(
    "http://127.0.0.1/",
    "http://${serverIp}/",
    "http://127.0.0.1/login",
    "http://${serverIp}/login",
    "http://127.0.0.1/app/services/",
    "http://${serverIp}/app/services/"
)
foreach ($u in $urls) {
    try {
        $r = Invoke-WebRequest $u -Headers @{ Host = "ics-reports.mci.ir" } `
            -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 12
        Write-Host "OK   $($r.StatusCode)  $u" -ForegroundColor Green
    } catch {
        if ($_.Exception.Response) {
            Write-Host "HTTP $([int]$_.Exception.Response.StatusCode)  $u" -ForegroundColor Yellow
        } else {
            Write-Host "FAIL $u" -ForegroundColor Red
            Write-Host "     $($_.Exception.Message)"
        }
    }
}

Write-Host ""
Write-Host "=== 6) ARR proxy for /app ===" -ForegroundColor Cyan
try {
    Set-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" `
        -Filter "system.webServer/proxy" -Name "enabled" -Value $true
    Write-Host "ARR enabled"
} catch {
    Write-Host "ARR: $($_.Exception.Message)" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "=== RESULT / WHAT TO TELL NETWORK ===" -ForegroundColor Cyan
Write-Host "A) If step 5 OK on http://$serverIp/  but clients still RESET:"
Write-Host "   VIP $vipIp is NOT forwarding TCP 80/443 to $serverIp correctly."
Write-Host "   Ask network to verify DNAT:"
Write-Host "     $vipIp`:80  -> $serverIp`:80"
Write-Host "     $vipIp`:443 -> $serverIp`:443"
Write-Host "     $vipIp`:8081 -> $serverIp`:8081   (if used)"
Write-Host ""
Write-Host "B) Clients open Landing at:"
Write-Host "     http://ics-reports.mci.ir/login"
Write-Host "   That hits VIP:80 then must land on THIS IIS Default Web Site."
Write-Host ""
Write-Host "C) Waitress on 127.0.0.1:8090 is CORRECT."
Write-Host "   Do NOT bind Waitress public for Landing. Keep:"
Write-Host "     .\ops\scripts\start_app_backend.ps1"
Write-Host ""
Write-Host "D) From a CLIENT PC run PowerShell:"
Write-Host "     Test-NetConnection $vipIp -Port 80"
Write-Host "     Test-NetConnection $vipIp -Port 443"
Write-Host "     Test-NetConnection $serverIp -Port 80"
Write-Host "   If VIP:80 False but serverIp:80 True -> network VIP rule broken."
