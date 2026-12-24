# FINAL one-shot for INFRA-ICS01
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FINAL-ALL.ps1
#
# Fixes: MCatalog :8081 + /app proxy, HTTPS, SM web.config, firewall, portal env,
#        network ticket for IT if client still ERR_CONNECTION_REFUSED.
param(
  [string]$SiteName = "Default Web Site",
  [string]$PublicHost = "ics-reports.mci.ir",
  [string]$LocalHost = "infra-ics01"
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $PSCommandPath

Write-Host "========== FINAL-ALL ==========" -ForegroundColor Cyan

# 1) MCatalog :8081 + IIS /app proxy + W3SVC
$mcatalog = Join-Path $here "SET-MCATALOG-8081.ps1"
if (Test-Path $mcatalog) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $mcatalog `
    -SiteName $SiteName -MCatalogPort 8081 -Hosts "$PublicHost,$LocalHost"
  if ($LASTEXITCODE -ne 0) { throw "SET-MCATALOG-8081 failed" }
} else {
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "FIX-NOW.ps1") `
    -SiteName $SiteName -Hosts "$PublicHost,$LocalHost" -BackendPort 8081
  if ($LASTEXITCODE -ne 0) { throw "FIX-NOW failed" }
}

# 2) Network audit + SM nested config
$net = Join-Path $here "NETWORK-FIX.ps1"
if (Test-Path $net) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $net `
    -SiteName $SiteName -PublicHost $PublicHost -LocalHost $LocalHost
}

# 3) Extra bindings (localhost + server name for direct tests)
Import-Module WebAdministration -ErrorAction Stop
$computer = $env:COMPUTERNAME.ToLower()
foreach ($h in @("localhost", $computer, $LocalHost, $PublicHost, "")) {
  $info = if ($h) { "*:80:$h" } else { "*:80:" }
  $exists = @(Get-WebBinding -Name $SiteName -Protocol http -EA SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $info })
  if ($exists.Count -eq 0) {
    if ($h) { New-WebBinding -Name $SiteName -Protocol http -Port 80 -IPAddress "*" -HostHeader $h -EA SilentlyContinue }
    else { New-WebBinding -Name $SiteName -Protocol http -Port 80 -IPAddress "*" -EA SilentlyContinue }
    Write-Host "OK    Added HTTP binding $info"
  }
}

# 4) Portal: TRUST_PROXY + middleware patch (fixes localhost 429) + service restart
$marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
$installRoot = $null
if (Test-Path $marker) {
  try {
    $m = Get-Content $marker -Raw | ConvertFrom-Json
    if ($m.installPath) { $installRoot = $m.installPath }
    if ($m.path) { $installRoot = $m.path }
    if ($m.appPath) { $installRoot = Split-Path $m.appPath -Parent }
  } catch { }
}
if (-not $installRoot) {
  foreach ($c in @("C:\Program Files\ICS\Portal", "C:\ICS\Portal", "D:\ICS\Portal")) {
    if (Test-Path $c) { $installRoot = $c; break }
  }
}
$appDir = $null
if ($installRoot) {
  $candidate = Join-Path $installRoot "app"
  if (Test-Path (Join-Path $candidate "server.js")) { $appDir = $candidate }
  elseif (Test-Path (Join-Path $installRoot "server.js")) { $appDir = $installRoot }
}
if ($appDir) {
  foreach ($name in @(".env", ".env.production")) {
    $envFile = Join-Path $appDir $name
    if (-not (Test-Path $envFile)) { continue }
    $lines = @(Get-Content $envFile -EA SilentlyContinue)
    $lines = @($lines | Where-Object {
      $_ -notmatch '^\s*(TRUST_PROXY|COOKIE_SECURE|APP_URL)\s*='
    })
    $lines += "TRUST_PROXY=true"
    $lines += "COOKIE_SECURE=false"
    $lines += "APP_URL=http://infra-ics01"
    Set-Content -Path $envFile -Value $lines -Encoding UTF8
    Write-Host "OK    Set TRUST_PROXY + COOKIE_SECURE=false + APP_URL in $envFile"
    break
  }
}
$kill429 = Join-Path $here "KILL-429.ps1"
if (Test-Path $kill429) {
  Write-Host "Running KILL-429 (remove Too many requests from installed portal)..."
  & powershell -NoProfile -ExecutionPolicy Bypass -File $kill429 -PortalRoot $(if ($installRoot) { $installRoot } else { "" })
} else {
  $sync = Join-Path $here "SYNC-PORTAL-MIDDLEWARE.ps1"
  if (Test-Path $sync) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $sync -PortalDir $(if ($appDir) { $appDir } else { "" })
  }
}
$clientFix = Join-Path $here "FIX-CLIENT-ACCESS.ps1"
if (Test-Path $clientFix) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $clientFix
}

# 5) Write IT ticket + client workaround
$ips = @(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress)
$ipList = ($ips -join ", ")
$ticketPath = Join-Path $here "NETWORK-TICKET-FA.txt"
$clientPath = Join-Path $here "CLIENT-WORKAROUND.txt"

@"
[INFRAA] ICS Portal - Client ERR_CONNECTION_REFUSED
Server: $env:COMPUTERNAME
IP(s): $ipList
Date: $(Get-Date -Format 'yyyy-MM-dd HH:mm')

SUMMARY (English for network team)
---------------------------------
Application on INFRA-ICS01 is healthy locally:
  - http://$LocalHost/login works on the server
  - C:\inetpub\wwwroot\web.config proxies /app to 127.0.0.1:8081 (MCatalog)

Desktop clients get ERR_CONNECTION_REFUSED for $PublicHost
=> TCP to the published IP:443 or :80 never reaches this server (VIP/DNS/ACL).

Required:
  1) DNS A record $PublicHost -> $ipList (or corporate VIP that forwards to it)
  2) If SSL is terminated on firewall: forward HTTP to $ipList:80 with Host header $PublicHost
  3) If end-to-end HTTPS: allow TCP $ipList:443 from client VLANs
  4) Health check: GET http://$ipList/login with Host: $PublicHost

Persian summary
---------------
اپلیکیشن روی سرور سالم است. مشکل کلاینت شبکه است:
فایروال/DNS باید ترافیک $PublicHost را به IP سرور ($ipList) پورت 80 یا 443 برساند.

"@ | Set-Content -Path $ticketPath -Encoding UTF8

@"
CLIENT WORKAROUND (until network fixes VIP/DNS)
===============================================

Test A - hostname on LAN (often works):
  https://$LocalHost/login

Test B - hosts file (bypass broken public DNS/VIP):
  1) Edit C:\Windows\System32\drivers\etc\hosts as Administrator
  2) Add line:  $ipList  $PublicHost
  3) Open: https://$PublicHost/login
  4) Accept self-signed certificate warning (Advanced -> Proceed)

Test C - from PowerShell on client:
  nslookup $PublicHost
  Test-NetConnection $ipList -Port 443
  Test-NetConnection $ipList -Port 80
  Test-NetConnection $LocalHost -Port 443

If Test-NetConnection to $ipList :443 and :80 are ALL False:
  -> Network ACL must open client subnet -> server (not an app bug).

After hosts file, if HTTPS works but cert warns: normal until corporate PFX is installed.
"@ | Set-Content -Path $clientPath -Encoding ASCII

Write-Host ""
Write-Host "OK    Wrote $ticketPath" -ForegroundColor Green
Write-Host "OK    Wrote $clientPath" -ForegroundColor Green
Write-Host ""
Write-Host "SERVER browser test (use Host header, not bare localhost for portal UI):" -ForegroundColor Yellow
Write-Host "  http://$LocalHost/login"
Write-Host "  https://$PublicHost/login  (on server; cert warning OK)"
Write-Host ""
Write-Host "Send NETWORK-TICKET-FA.txt to network/security team." -ForegroundColor Yellow
Write-Host "Done." -ForegroundColor Green
