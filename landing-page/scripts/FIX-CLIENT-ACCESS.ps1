# Client ERR_CONNECTION_REFUSED helper for INFRA-ICS01
# Run on SERVER as Admin, then follow printed steps on the CLIENT PC.
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-CLIENT-ACCESS.ps1
param(
  [string]$PublicHost = "ics-reports.mci.ir",
  [string]$LocalHost = "infra-ics01"
)

$ErrorActionPreference = "Continue"
Import-Module WebAdministration -ErrorAction SilentlyContinue

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }
function Sec([string]$m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }

Sec "1) Server IPs (use these on client hosts file)"
$ips = @(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress -Unique)
$ips | ForEach-Object { Ok $_ }
$primary = $ips[0]

Sec "2) Listening on 80 / 443"
foreach ($port in @(80, 443)) {
  $rows = @(Get-NetTCPConnection -LocalPort $port -State Listen -EA SilentlyContinue)
  if ($rows.Count -eq 0) { Fail ":$port NOT listening" }
  else {
    $addrs = ($rows | Select-Object -ExpandProperty LocalAddress -Unique) -join ", "
    Ok ":$port on $addrs"
  }
}

Sec "3) Firewall allow 80/443"
foreach ($port in @(80, 443)) {
  $name = "ICS-CLIENT-Allow-$port"
  if (-not (Get-NetFirewallRule -DisplayName $name -EA SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -Profile Any | Out-Null
  } else {
    Set-NetFirewallRule -DisplayName $name -Enabled True -Action Allow -Profile Any -EA SilentlyContinue
  }
  Ok "Firewall allow TCP $port"
}

Sec "4) IIS HTTP bindings for $PublicHost / $LocalHost / localhost"
$site = "Default Web Site"
foreach ($h in @($PublicHost, $LocalHost, "localhost", "")) {
  $info = if ($h) { "*:80:$h" } else { "*:80:" }
  $exists = @(Get-WebBinding -Name $site -Protocol http -EA SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $info })
  if ($exists.Count -eq 0) {
    if ($h) { New-WebBinding -Name $site -Protocol http -Port 80 -IPAddress "*" -HostHeader $h -EA SilentlyContinue }
    else { New-WebBinding -Name $site -Protocol http -Port 80 -IPAddress "*" -EA SilentlyContinue }
    Ok "Added $info"
  } else { Ok "Present $info" }
}

$outDir = Split-Path -Parent $PSCommandPath
$hostsLine = "$primary  $PublicHost"
$ticket = @"
CLIENT WORKAROUND - ERR_CONNECTION_REFUSED
==========================================
DNS/VIP for $PublicHost does not reach this server from client VLAN.

ON CLIENT PC (Admin Notepad):
  1) Open: C:\Windows\System32\drivers\etc\hosts
  2) Add this line:
     $hostsLine
  3) Save, then open Chrome:
     http://$PublicHost/login
     or
     https://$PublicHost/login
  4) If HTTPS cert warning: Advanced -> Proceed

ALTERNATIVE (if LAN name resolves):
  http://$LocalHost/login
  https://$LocalHost/login

TEST FROM CLIENT PowerShell:
  nslookup $PublicHost
  Test-NetConnection $primary -Port 80
  Test-NetConnection $primary -Port 443
  Test-NetConnection $PublicHost -Port 443

If BOTH Port 80 and 443 show TcpTestSucceeded : False
  -> Network team must open ACL / fix VIP (not an app bug).
  Server IP: $primary
  Required: client subnet -> $primary :80 and/or :443
"@
$path = Join-Path $outDir "CLIENT-WORKAROUND.txt"
$ticket | Set-Content -Path $path -Encoding UTF8
Ok "Wrote $path"

Sec "5) What YOU must do"
Write-Host @"

A) SERVER Chrome (after KILL-429.ps1):
   http://localhost/login
   http://$LocalHost/login

B) CLIENT Chrome still ERR_CONNECTION_REFUSED:
   Open CLIENT-WORKAROUND.txt
   Add hosts line:  $hostsLine
   Then: http://$PublicHost/login

C) Permanent fix = network/DNS team (not IIS rewrite).
"@ -ForegroundColor Yellow

Write-Host "Done." -ForegroundColor Green
