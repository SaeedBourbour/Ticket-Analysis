# MCatalog on :8081 (server-local) + public path /app/* via Default Web Site :80/:443
#
# Inside server:
#   http://127.0.0.1:8081/app/services/
# Outside / clients (same host they use for Landing):
#   http://infra-ics01/app/services/
#   https://ics-reports.mci.ir/app/services/   (when DNS/VIP works)
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\SET-MCATALOG-8081.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$SmSiteName = "serviceManager",
  [int]$MCatalogPort = 8081,
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01"
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop
$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
$here = Split-Path -Parent $PSCommandPath

function Say([string]$m) { Write-Host $m }
function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }

function Test-Listen([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue).Count -gt 0
}

function Probe([string]$Url, [string]$HostHeader = "") {
  try {
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 10000
    $req.AllowAutoRedirect = $false
    if ($HostHeader) { $req.Host = $HostHeader }
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    $resp = $req.GetResponse()
    $c = [int]$resp.StatusCode
    $resp.Close()
    return $c
  } catch {
    $ex = $_.Exception
    if ($ex -is [Net.WebException] -and $ex.Response) {
      $c = [int]$ex.Response.StatusCode
      $ex.Response.Close()
      return $c
    }
    return -1
  }
}

Say "========== SET-MCATALOG-$MCatalogPort =========="
Say "Computer: $env:COMPUTERNAME"
Say ""

# --- 1) Ensure serviceManager (or fallback) listens on 8081 ---
$sm = Get-Website -Name $SmSiteName -EA SilentlyContinue
if (-not $sm) {
  $sm = Get-Website | Where-Object { $_.Name -match 'service|catalog|manager' } | Select-Object -First 1
}
if (-not $sm) {
  Fail "No serviceManager IIS site found. Create/bind MCatalog to port $MCatalogPort first."
  throw "serviceManager site missing"
}

$smName = [string]$sm.Name
Ok "MCatalog IIS site: $smName  state=$($sm.State)  path=$($sm.PhysicalPath)"

# Add *:8081: binding if missing
$bindInfo = "*:${MCatalogPort}:"
$has = @(Get-WebBinding -Name $smName -Protocol http -EA SilentlyContinue |
  Where-Object { [string]$_.bindingInformation -eq $bindInfo -or [string]$_.bindingInformation -match ":${MCatalogPort}:" })
if ($has.Count -eq 0) {
  New-WebBinding -Name $smName -Protocol http -Port $MCatalogPort -IPAddress "*" -EA Stop
  Ok "Added HTTP binding *:${MCatalogPort}:"
} else {
  Ok "HTTP binding on :$MCatalogPort already present"
}

# Remove accidental 8090 binding for this site if it steals /app (optional warn only)
foreach ($b in @(Get-WebBinding -Name $smName -Protocol http -EA SilentlyContinue)) {
  if ([string]$b.bindingInformation -match ':8090:') {
    Warn "Site $smName also has :8090 binding - DataCenter conflict risk; leave as-is but /app proxy will use :$MCatalogPort only"
  }
}

# 0x80070020 = port already in use. If Waitress/Python already owns :8081, IIS site
# can stay Stopped — ARR only needs something listening on 127.0.0.1:8081.
function Show-PortOwner([int]$Port) {
  $conns = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue)
  if ($conns.Count -eq 0) {
    Warn ":$Port not listening"
    return $false
  }
  foreach ($c in $conns) {
    $proc = $null
    try { $proc = Get-Process -Id $c.OwningProcess -EA SilentlyContinue } catch { }
    $name = if ($proc) { $proc.ProcessName } else { "?" }
    Ok (":{0} listening by PID {1} ({2}) on {3}" -f $Port, $c.OwningProcess, $name, $c.LocalAddress)
  }
  return $true
}

if ([string]$sm.State -ne "Started") {
  try {
    Start-Website -Name $smName -ErrorAction Stop
    Ok "Started IIS site $smName"
  } catch {
    $msg = [string]$_.Exception.Message
    if ($msg -match '0x80070020|being used by another process') {
      Warn "Cannot start IIS site $smName (0x80070020) — port $MCatalogPort is already taken."
      Warn "This is OK if Waitress/Python already serves MCatalog on :$MCatalogPort."
      $null = Show-PortOwner $MCatalogPort
      # If another IIS site holds 8081, list it
      Get-Website | ForEach-Object {
        $n = $_.Name
        foreach ($b in @($_.bindings.Collection)) {
          if ([string]$b.bindingInformation -match ":${MCatalogPort}:") {
            Warn "IIS site '$n' also has binding on :$MCatalogPort (state=$($_.State))"
          }
        }
      }
    } else {
      throw
    }
  }
} else {
  Ok "IIS site $smName already Started"
}

# Firewall (server-local + LAN direct tests on 8081)
$fw = "ICS MCatalog HTTP $MCatalogPort"
if (-not (Get-NetFirewallRule -DisplayName $fw -EA SilentlyContinue)) {
  New-NetFirewallRule -DisplayName $fw -Direction Inbound -Protocol TCP -LocalPort $MCatalogPort -Action Allow -Profile Any | Out-Null
  Ok "Firewall allow TCP $MCatalogPort"
} else {
  Enable-NetFirewallRule -DisplayName $fw -EA SilentlyContinue
  Ok "Firewall already allows TCP $MCatalogPort"
}

Start-Sleep -Seconds 1
if (-not (Show-PortOwner $MCatalogPort)) {
  Warn "Start MCatalog process (Waitress/Python) so :$MCatalogPort listens — proxy cannot work without it"
}

# --- 2) Fix nested web.config 500.19 if needed (skip hard-fail; Python/Waitress owns :8081) ---
$sm500 = Join-Path $here "FIX-SM-500.ps1"
if (Test-Path $sm500) {
  Say "Running FIX-SM-500..."
  try {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $sm500 -SiteName $smName -MCatalogPort $MCatalogPort
  } catch {
    Warn "FIX-SM-500 failed (ignored): $($_.Exception.Message)"
  }
}

# --- 2b) If Python listens but HTTP dead -> auto START-MCATALOG-8081 ---
$direct = Probe "http://127.0.0.1:${MCatalogPort}/app/services/"
if ($direct -le 0) {
  Fail "Python listens on :$MCatalogPort but HTTP /app/services does NOT respond — this causes IIS 502"
  $starter = Join-Path $here "START-MCATALOG-8081.ps1"
  if (Test-Path $starter) {
    Say "Running START-MCATALOG-8081.ps1 (kill hung Python + start Waitress)..." -ForegroundColor Yellow
    & powershell -NoProfile -ExecutionPolicy Bypass -File $starter -Port $MCatalogPort
    $direct = Probe "http://127.0.0.1:${MCatalogPort}/app/services/"
  }
  if ($direct -le 0) {
    Fail "Still no HTTP on :$MCatalogPort after restart attempt"
    Say "Open START-MCATALOG logs under %TEMP%\ics-mcatalog\ and start Waitress manually." -ForegroundColor Yellow
  } else {
    Ok "MCatalog HTTP recovered on :$MCatalogPort -> $direct"
  }
}

# --- 3) Point Default Web Site /app|/media|/static -> 127.0.0.1:8081 ---
$fixNow = Join-Path $here "FIX-NOW.ps1"
if (Test-Path $fixNow) {
  Say "Writing Default Web Site proxy -> :$MCatalogPort ..."
  & powershell -NoProfile -ExecutionPolicy Bypass -File $fixNow `
    -SiteName $SiteName -Hosts $Hosts -BackendPort $MCatalogPort
} else {
  throw "FIX-NOW.ps1 missing"
}

# Confirm web.config actually has 8081
$siteObj = Get-Website -Name $SiteName
$wcPath = Join-Path ([IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$siteObj.PhysicalPath))) "web.config"
if (Test-Path $wcPath) {
  $raw = Get-Content $wcPath -Raw
  if ($raw -match [regex]::Escape("127.0.0.1:$MCatalogPort")) { Ok "Confirmed wwwroot web.config -> :$MCatalogPort" }
  else {
    Fail "web.config still missing :$MCatalogPort — open $wcPath"
  }
}

# --- 4) Portal service URLs stay relative /app/services ---
$urlFix = Join-Path $here "UPDATE-PORTAL-URLS.ps1"
if (Test-Path $urlFix) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $urlFix
}

# --- 5) Probes ---
Say ""
Say "=== Probes ==="
$tests = @(
  @{ u = "http://127.0.0.1:${MCatalogPort}/app/services/"; h = ""; n = "DIRECT server :$MCatalogPort/app/services" },
  @{ u = "http://127.0.0.1:${MCatalogPort}/app/login/"; h = ""; n = "DIRECT server :$MCatalogPort/app/login" },
  @{ u = "http://127.0.0.1/app/services/"; h = "infra-ics01"; n = "PUBLIC proxy Host=infra-ics01 /app/services" },
  @{ u = "http://127.0.0.1/app/services/"; h = "ics-reports.mci.ir"; n = "PUBLIC proxy Host=ics-reports /app/services" },
  @{ u = "http://infra-ics01/app/services/"; h = ""; n = "http://infra-ics01/app/services" },
  @{ u = "http://127.0.0.1/login"; h = "infra-ics01"; n = "Landing /login" }
)
foreach ($t in $tests) {
  $c = Probe $t.u $t.h
  if ($c -eq 500) { Fail ("{0} -> {1}" -f $t.n, $c) }
  elseif ($c -gt 0) { Ok ("{0} -> {1}" -f $t.n, $c) }
  else { Warn ("{0} -> no connect" -f $t.n) }
}

# Verify web.config target
$site = Get-Website -Name $SiteName
$wc = Join-Path ([IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))) "web.config"
if (Test-Path $wc) {
  $raw = Get-Content $wc -Raw
  if ($raw -match [regex]::Escape("127.0.0.1:$MCatalogPort")) { Ok "wwwroot web.config -> :$MCatalogPort" }
  else { Fail "wwwroot web.config missing :$MCatalogPort" }
  if ($raw -match '8090') { Fail "wwwroot web.config still has :8090" }
  else { Ok "wwwroot web.config has no :8090" }
}

Say ""
Say "=== VERIFY IN BROWSER ===" -ForegroundColor Yellow
Say "ON SERVER:"
Say "  http://127.0.0.1:${MCatalogPort}/app/services/     <- direct MCatalog"
Say "  http://infra-ics01/app/services/                 <- same app via /app (port 80)"
Say "  If IIS error page: Requested URL MUST show :${MCatalogPort}  (not :8000/:8090)"
Say ""
Say "ON CLIENT (desktop):"
Say "  http://infra-ics01/login  then open MCatalog tile"
Say "  OR  http://infra-ics01/app/services/"
Say "  Path in Admin must stay:  /app/services   (relative)"
Say "Done."
