# Make the ICS Landing portal reachable from user desktops.
# Run on the PRODUCTION server as Administrator:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-landing-desktop-access.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-landing-desktop-access.ps1 -Hosts "ics-reports.mci.ir,infra-ics01" -BackendPort 8081
#
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [int]$BackendPort = 0,
  [string]$BackendHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

function Test-LocalPort([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue).Count -gt 0
}

function Get-ServerIpv4 {
  @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.PrefixOrigin -ne "WellKnown" } |
    Select-Object -ExpandProperty IPAddress -Unique)
}

Write-Host "=== ICS Landing desktop access repair ==="
Write-Host "Computer: $env:COMPUTERNAME"
$ips = Get-ServerIpv4
Write-Host "Server IPv4: $($ips -join ', ')"

# 1) Firewall: allow HTTP 80 from clients
$ruleName = "ICS Portal HTTP"
$existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if (-not $existing) {
  New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort 80 -Action Allow -Profile Any | Out-Null
  Write-Host "Firewall rule added for TCP 80"
} else {
  Enable-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
  Write-Host "Firewall rule for TCP 80 is present"
}

# 2) Ensure W3SVC is running and site is started
$w3 = Get-Service W3SVC -ErrorAction SilentlyContinue
if ($w3 -and $w3.Status -ne "Running") {
  Start-Service W3SVC
  Write-Host "Started W3SVC"
}
$site = Get-Website -Name $SiteName -ErrorAction Stop
if ([string]$site.State -ne "Started") {
  Start-Website -Name $SiteName
  Write-Host "Started site $SiteName"
}

# 3) Bind hostnames on port 80 (empty host + named hosts)
$hostList = @($Hosts -split "," | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ })
$hostList += @(($env:COMPUTERNAME).ToLower())
$hostList = $hostList | Select-Object -Unique

# Catch-all binding *:80:
$catchAll = @(Get-WebBinding -Name $SiteName -Protocol http -ErrorAction SilentlyContinue |
  Where-Object { [string]$_.bindingInformation -match '^(\*|0\.0\.0\.0):80:$' })
if ($catchAll.Count -eq 0) {
  New-WebBinding -Name $SiteName -Protocol http -Port 80 -IPAddress "*" -ErrorAction SilentlyContinue
  Write-Host "Added catch-all http binding *:80:"
} else {
  Write-Host "Catch-all http *:80: already present"
}

foreach ($hostName in $hostList) {
  if ($hostName -notmatch '^[a-z0-9.-]+$') { continue }
  $binding = "*:80:$hostName"
  $exists = @(Get-WebBinding -Name $SiteName -Protocol http -ErrorAction SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $binding })
  if ($exists.Count -eq 0) {
    New-WebBinding -Name $SiteName -Protocol http -Port 80 -HostHeader $hostName -ErrorAction Stop
    Write-Host "Added binding http://$hostName/"
  } else {
    Write-Host "Binding already present: http://$hostName/"
  }
}

# 4) DNS check from this server
Write-Host ""
Write-Host "=== DNS check (must point to THIS server for desktop access) ==="
foreach ($hostName in $hostList) {
  try {
    $resolved = @(Resolve-DnsName $hostName -Type A -ErrorAction Stop | Where-Object { $_.IPAddress } | Select-Object -ExpandProperty IPAddress -Unique)
  } catch {
    $resolved = @()
  }
  if (-not $resolved.Count) {
    Write-Host "WARN  $hostName  ->  (no A record)  Ask DNS team to point it to $($ips[0])"
    continue
  }
  $match = $false
  foreach ($r in $resolved) { if ($ips -contains $r) { $match = $true } }
  if ($match) {
    Write-Host "OK    $hostName  ->  $($resolved -join ', ')"
  } else {
    Write-Host "FAIL  $hostName  ->  $($resolved -join ', ')   << NOT this server ($($ips -join ', '))"
    Write-Host "      Desktop users get connection errors until DNS A record is changed to $($ips[0])"
  }
}

# 5) Rebuild web.config: /app -> Django backend, everything else -> portal
$fixRoutes = Join-Path $PSScriptRoot "fix-iis-internal-routes.ps1"
if (-not (Test-Path $fixRoutes)) {
  $fixRoutes = Join-Path (Split-Path $PSCommandPath -Parent) "fix-iis-internal-routes.ps1"
}
if (Test-Path $fixRoutes) {
  Write-Host ""
  Write-Host "Updating IIS reverse-proxy routes..."
  & powershell -NoProfile -ExecutionPolicy Bypass -File $fixRoutes `
    -SiteName $SiteName `
    -BackendPort $BackendPort `
    -BackendHost $BackendHost `
    -PublicHosts ($hostList -join ",")
} else {
  Write-Host "WARN: fix-iis-internal-routes.ps1 not found next to this script"
}

# 6) Local smoke tests
Write-Host ""
Write-Host "=== Local smoke tests ==="
foreach ($hostName in $hostList) {
  try {
    $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1/login")
    $req.Host = $hostName
    $req.Timeout = 5000
    $req.AllowAutoRedirect = $false
    $resp = $req.GetResponse()
    $code = [int]$resp.StatusCode
    $resp.Close()
    Write-Host "OK    http://$hostName/login  (via 127.0.0.1 Host header) status=$code"
  } catch {
    $ex = $_.Exception
    if ($ex.InnerException) { $ex = $ex.InnerException }
    Write-Host "FAIL  http://$hostName/login  $($ex.Message)"
  }
}

if (Test-LocalPort 443) {
  Write-Host "INFO  Port 443 is listening"
} else {
  Write-Host "INFO  Port 443 is NOT listening. If Chrome opens https://ics-reports.mci.ir it will fail."
  Write-Host "      Tell users to open:  http://ics-reports.mci.ir/login"
  Write-Host "      or preferred:       http://$($env:COMPUTERNAME)/login"
  if ($ips.Count) { Write-Host "      or by IP:            http://$($ips[0])/login" }
}

Write-Host ""
Write-Host "=== What users on desktops should open ==="
Write-Host "  http://$($env:COMPUTERNAME)/login"
if ($ips.Count) { Write-Host "  http://$($ips[0])/login" }
Write-Host "  http://ics-reports.mci.ir/login   (only if DNS points to this server)"
Write-Host ""
Write-Host "Do NOT use https:// unless a certificate is installed on IIS port 443."
Write-Host "Done."
