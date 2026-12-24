# Senior network-style audit + harden for INFRA-ICS01
# Premise (from your evidence):
#   - C:\inetpub\wwwroot\web.config should proxy /app -> :8081 (MCatalog)
#   - Landing works on server via http://infra-ics01/login
#   - Client https://ics-reports.mci.ir -> ERR_CONNECTION_REFUSED (never reaches IIS)
#   - Parent ServiceManager\web.config is empty; real app is ServiceManager\ServiceManager\
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\NETWORK-FIX.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$PublicHost = "ics-reports.mci.ir",
  [string]$LocalHost = "infra-ics01"
)

$ErrorActionPreference = "Continue"
Import-Module WebAdministration -ErrorAction Stop
$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"

function Say([string]$m) { Write-Host $m }
function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }
function Sec([string]$m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }

function Test-Listen([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue)
}

function HttpCode([string]$Url, [string]$HostHeader = "", [bool]$IgnoreCert = $true) {
  try {
    if ($IgnoreCert) {
      [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    }
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 6000
    $req.AllowAutoRedirect = $false
    if ($HostHeader) { $req.Host = $HostHeader }
    $resp = $req.GetResponse()
    $c = [int]$resp.StatusCode
    $resp.Close()
    return $c
  } catch {
    $ex = $_.Exception
    if ($ex -is [System.Net.WebException] -and $ex.Response) {
      $c = [int]$ex.Response.StatusCode
      $ex.Response.Close()
      return $c
    }
    if ($ex.InnerException -is [System.Net.WebException] -and $ex.InnerException.Response) {
      $c = [int]$ex.InnerException.Response.StatusCode
      $ex.InnerException.Response.Close()
      return $c
    }
    return -1
  }
}

Sec "1) Server identity / NICs"
Say "Computer: $env:COMPUTERNAME"
$ips = @(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object IPAddress, InterfaceAlias)
foreach ($i in $ips) { Say ("  {0,-16} {1}" -f $i.IPAddress, $i.InterfaceAlias) }
$primaryIp = $ips[0].IPAddress

Sec "2) DNS (what THIS server thinks)"
foreach ($h in @($PublicHost, $LocalHost)) {
  try {
    $a = @(Resolve-DnsName $h -Type A -EA Stop | Where-Object { $_.IPAddress } | Select-Object -ExpandProperty IPAddress -Unique)
    $onMe = $false
    foreach ($r in $a) { if ($ips.IPAddress -contains $r) { $onMe = $true } }
    if ($onMe) { Ok "$h -> $($a -join ', ')  (THIS server)" }
    else {
      Fail "$h -> $($a -join ', ')  << NOT this server ($(($ips.IPAddress) -join ', '))"
      Warn "Clients may hit a VIP/firewall. That device must forward to ${primaryIp}:80 and/or :443"
    }
  } catch {
    Fail "$h DNS resolve failed"
  }
}

Sec "3) Who listens on 80 / 443 / 8081 / 8000"
foreach ($port in @(80, 443, 8081, 8000, 3001, 8090)) {
  $rows = @(Test-Listen $port)
  if ($rows.Count -eq 0) {
    Fail ":$port NOT listening"
    continue
  }
  $addrs = @($rows | Select-Object -ExpandProperty LocalAddress -Unique)
  $okRemote = ($addrs -contains '0.0.0.0') -or ($addrs -contains '::') -or ($addrs | Where-Object { $_ -notlike '127.*' }).Count -gt 0
  if ($okRemote) { Ok ":$port listening on $($addrs -join ', ') (remote OK)" }
  else { Fail ":$port only on $($addrs -join ', ') - remote clients will get CONNECTION_REFUSED" }
}

Sec "4) IIS site bindings"
Get-Website | ForEach-Object {
  $binds = ($_.bindings.Collection | ForEach-Object { "$($_.protocol) $($_.bindingInformation)" }) -join " | "
  Say ("  {0,-22} {1,-10} {2}" -f $_.Name, $_.State, $binds)
}

$site = Get-Website -Name $SiteName
# Ensure required bindings exist
foreach ($hostName in @($PublicHost, $LocalHost, "")) {
  $httpInfo = if ($hostName) { "*:80:$hostName" } else { "*:80:" }
  $exists = @(Get-WebBinding -Name $SiteName -Protocol http -EA SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $httpInfo })
  if ($exists.Count -eq 0) {
    if ($hostName) {
      New-WebBinding -Name $SiteName -Protocol http -Port 80 -IPAddress "*" -HostHeader $hostName -EA SilentlyContinue
      Ok "Added http binding $httpInfo"
    } else {
      New-WebBinding -Name $SiteName -Protocol http -Port 80 -IPAddress "*" -EA SilentlyContinue
      Ok "Added http catch-all *:80:"
    }
  } else {
    Ok "HTTP binding present: $httpInfo"
  }
}

Sec "5) HTTPS / SSL cert for $PublicHost"
$httpsScript = Join-Path (Split-Path -Parent $PSCommandPath) "enable-iis-https.ps1"
if (Test-Path $httpsScript) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $httpsScript `
    -SiteName $SiteName `
    -Hosts "$PublicHost,$LocalHost" `
    -ForceNewSanCert
} else {
  Warn "enable-iis-https.ps1 missing - skipping cert recreate"
}

Say "sslcert hostname entries:"
netsh http show sslcert | Select-String -Pattern "Hostname:port|IP:port|Certificate Hash" | ForEach-Object { Say "  $_" }

Sec "6) Windows Firewall (inbound 80/443 must Allow on Domain+Private+Public)"
foreach ($port in @(80, 443, 8081, 8000)) {
  $name = "ICS-NET-Allow-$port"
  $r = Get-NetFirewallRule -DisplayName $name -EA SilentlyContinue
  if (-not $r) {
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port -Profile Any | Out-Null
    Ok "Created firewall allow TCP $port (all profiles)"
  } else {
    Set-NetFirewallRule -DisplayName $name -Enabled True -Profile Any -Action Allow -EA SilentlyContinue
    Ok "Firewall allow TCP $port already present (forced enabled)"
  }
}
# Also enable built-in World Wide Web services rules if present
Get-NetFirewallRule -DisplayGroup "World Wide Web Services (HTTP)" -EA SilentlyContinue | Enable-NetFirewallRule -EA SilentlyContinue
Get-NetFirewallRule -DisplayName "*World Wide Web*" -EA SilentlyContinue | Enable-NetFirewallRule -EA SilentlyContinue

Sec "7) Local reachability matrix (from THIS server)"
$tests = @(
  @{ u = "http://127.0.0.1/login"; h = $LocalHost; n = "HTTP  127.0.0.1 Host=$LocalHost /login" },
  @{ u = "http://127.0.0.1/login"; h = $PublicHost; n = "HTTP  127.0.0.1 Host=$PublicHost /login" },
  @{ u = "https://127.0.0.1/login"; h = $LocalHost; n = "HTTPS 127.0.0.1 Host=$LocalHost /login" },
  @{ u = "https://127.0.0.1/login"; h = $PublicHost; n = "HTTPS 127.0.0.1 Host=$PublicHost /login" },
  @{ u = "http://${LocalHost}/login"; h = ""; n = "HTTP  $LocalHost/login (name)" },
  @{ u = "http://${PublicHost}/login"; h = ""; n = "HTTP  $PublicHost/login (name)" },
  @{ u = "https://${PublicHost}/login"; h = ""; n = "HTTPS $PublicHost/login (name)" },
  @{ u = "http://127.0.0.1:8081/app/services/"; h = ""; n = "Direct MCatalog :8081/app/services" },
  @{ u = "http://127.0.0.1:8000/app/services/"; h = ""; n = "Direct SM :8000/app/services (legacy)" },
  @{ u = "http://127.0.0.1/app/services/"; h = $PublicHost; n = "Proxy HTTP Host=$PublicHost /app/services" },
  @{ u = "https://127.0.0.1/app/services/"; h = $PublicHost; n = "Proxy HTTPS Host=$PublicHost /app/services" }
)
foreach ($t in $tests) {
  $c = HttpCode $t.u $t.h
  if ($c -ge 200 -and $c -lt 500) { Ok ("{0} -> {1}" -f $t.n, $c) }
  elseif ($c -gt 0) { Warn ("{0} -> {1}" -f $t.n, $c) }
  else { Fail ("{0} -> NO CONNECT" -f $t.n) }
}

Sec "8) Restore nested ServiceManager app web.config (Python FastCGI)"
$nested = "C:\inetpub\wwwroot\ServiceManager\ServiceManager\web.config"
$parent = "C:\inetpub\wwwroot\ServiceManager\web.config"
$smSite = Get-Website -Name "serviceManager" -EA SilentlyContinue
if ($smSite) {
  $phys = [Environment]::ExpandEnvironmentVariables([string]$smSite.PhysicalPath)
  Say "serviceManager physicalPath = $phys"
  $nested = Join-Path ([System.IO.Path]::GetFullPath($phys)) "web.config"
}

# Parent empty config is OK; ensure nested has handlers from quarantine
$searchDirs = @(
  "C:\inetpub\wwwroot\ServiceManager\ServiceManager",
  "C:\inetpub\wwwroot\ServiceManager"
)
$best = $null
foreach ($d in $searchDirs) {
  if (-not (Test-Path $d)) { continue }
  foreach ($q in @(Get-ChildItem $d -Directory -Filter "_ics_quarantine_*" -EA SilentlyContinue | Sort-Object LastWriteTime)) {
    foreach ($f in @(Get-ChildItem $q.FullName -File -Filter "web.config*" -EA SilentlyContinue | Sort-Object Length -Descending)) {
      try {
        $txt = [IO.File]::ReadAllText($f.FullName)
        $txt = $txt -replace 'encoding\s*=\s*"utf-16"', 'encoding="utf-8"'
        if ($txt -match 'Python|FastCGI|wfastcgi|handlers') {
          $null = [xml]$txt
          $best = @{ path = $f.FullName; text = $txt }
          break
        }
      } catch { }
    }
    if ($best) { break }
  }
  if ($best) { break }
}

& $appcmd unlock config -section:system.webServer/handlers 2>&1 | Out-Null
& $appcmd unlock config -section:system.webServer/fastCgi 2>&1 | Out-Null

if ($best -and (Test-Path (Split-Path $nested -Parent))) {
  $txt = [regex]::Replace($best.text, '(?is)<rewrite\b[^>]*>.*?</rewrite>', '')
  if ($txt -notmatch 'encoding="utf-8"') {
    $txt = $txt -replace '<\?xml[^?]*\?>', '<?xml version="1.0" encoding="utf-8"?>'
  }
  $enc = New-Object System.Text.UTF8Encoding $false
  [IO.File]::WriteAllText($nested, $txt.Trim() + "`r`n", $enc)
  Ok "Restored nested app web.config from $($best.path)"
} else {
  Warn "No FastCGI web.config found in quarantine for nested app"
}

# Keep parent minimal (do not put rewrite here)
if (Test-Path (Split-Path $parent -Parent)) {
  $empty = @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
  </system.webServer>
</configuration>
"@
  $enc = New-Object System.Text.UTF8Encoding $false
  [IO.File]::WriteAllText($parent, $empty.Trim() + "`r`n", $enc)
  Ok "Parent ServiceManager\web.config kept empty (OK)"
}

if ($smSite) {
  try { Restart-WebAppPool -Name ([string]$smSite.applicationPool) -EA SilentlyContinue } catch { }
}

Sec "9) Confirm Default Web Site web.config points /app to :8081"
$www = Join-Path ([System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))) "web.config"
if (Test-Path $www) {
  $raw = Get-Content $www -Raw
  if ($raw -match '127\.0\.0\.1:8081') { Ok "wwwroot web.config -> :8081" }
  elseif ($raw -match '127\.0\.0\.1:8000') { Warn "wwwroot web.config still -> :8000 (run SET-MCATALOG-8081.ps1)" }
  else { Fail "wwwroot web.config missing :8081/:8000" }
  if ($raw -match '8090') { Fail "wwwroot web.config STILL contains :8090 - re-run SET-MCATALOG-8081.ps1" }
  else { Ok "wwwroot web.config has no :8090" }
} else {
  Fail "wwwroot web.config missing"
}

Sec "10) VERDICT / what to do on CLIENT"
Say @"

INTERPRETATION:
A) If section 7 HTTPS/HTTP Host=$PublicHost works on server, but CLIENT gets ERR_CONNECTION_REFUSED:
   -> Path client -> DNS IP:443 is blocked OR DNS points to a dead VIP.
   -> Not an IIS rewrite bug (your wwwroot web.config is already correct).

B) If section 2 shows $PublicHost DNS != this server IP:
   -> Firewall/LB VIP owns the name. Ask network team:
      VIP $PublicHost  backend = ${primaryIp}:443  (or :80 if SSL-offload)
      Health check: http://${primaryIp}/login  with Host: $PublicHost

C) If CLIENT can open http://$LocalHost/login but not https://$PublicHost :
   -> Use temporary URL http://$LocalHost/login from desktop (if ACL allows),
      OR fix VIP/443 ACL for $PublicHost.

RUN ON A DESKTOP CLIENT and send results:
  nslookup $PublicHost
  nslookup $LocalHost
  Test-NetConnection $primaryIp -Port 443
  Test-NetConnection $primaryIp -Port 80
  Test-NetConnection $PublicHost -Port 443
  Test-NetConnection $LocalHost -Port 443
  Test-NetConnection $LocalHost -Port 80

EXPECTED:
  TcpTestSucceeded : True on at least one of 80/443 to $primaryIp
  If ALL False -> network ACL / firewall between client VLAN and INFRA-ICS01
"@

Say "Done."
