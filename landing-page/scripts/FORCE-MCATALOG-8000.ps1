# Force /app (MCatalog) to serviceManager :8000 — never DataCenter :8090
# Also refreshes Landing proxy rules without HTTP->HTTPS origin redirect.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FORCE-MCATALOG-8000.ps1
param(
  [string]$SiteName = "Default Web Site",
  [int]$BackendPort = 8000,
  [int]$PortalPort = 0
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

function Say([string]$m) { Write-Host $m }
function SayOk([string]$m) { Write-Host "OK    $m" }
function SayWarn([string]$m) { Write-Host "WARN  $m" }
function SayFail([string]$m) { Write-Host "FAIL  $m" }

function Test-LocalPort([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue).Count -gt 0
}

function Get-HttpStatus([string]$Url, [string]$HostHeader = "") {
  try {
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 8000
    $req.AllowAutoRedirect = $false
    if ($HostHeader) { $req.Host = $HostHeader }
    $resp = $req.GetResponse()
    $code = [int]$resp.StatusCode
    $resp.Close()
    return $code
  } catch {
    $ex = $_.Exception
    if ($ex -is [System.Net.WebException] -and $ex.Response) {
      $code = [int]$ex.Response.StatusCode
      $ex.Response.Close()
      return $code
    }
    if ($ex.InnerException -is [System.Net.WebException] -and $ex.InnerException.Response) {
      $code = [int]$ex.InnerException.Response.StatusCode
      $ex.InnerException.Response.Close()
      return $code
    }
    return -1
  }
}

function Write-Utf8NoBom([string]$Path, [string]$Content) {
  $enc = New-Object System.Text.UTF8Encoding $false
  [System.IO.File]::WriteAllText($Path, $Content.Trim() + "`r`n", $enc)
}

$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
Say "=== FORCE MCatalog -> serviceManager :$BackendPort ==="

# Resolve serviceManager port from IIS binding if present
$sm = Get-Website -Name "serviceManager" -ErrorAction SilentlyContinue
if ($sm) {
  if ([string]$sm.State -ne "Started") { Start-Website -Name "serviceManager" }
  foreach ($b in @($sm.bindings.Collection)) {
    if ([string]$b.bindingInformation -match ':(\d+):') {
      $p = [int]$Matches[1]
      if ($p -ne 80 -and $p -ne 443) {
        $BackendPort = $p
        SayOk "serviceManager IIS binding port = $BackendPort"
        break
      }
    }
  }
} else {
  SayWarn "IIS site 'serviceManager' not found; using -BackendPort $BackendPort"
}

if (-not (Test-LocalPort $BackendPort)) {
  throw "Port $BackendPort is not listening. Start serviceManager / MCatalog first."
}

# Portal port
if ($PortalPort -le 0) {
  $marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
  if (Test-Path $marker) {
    try {
      $m = Get-Content $marker -Raw | ConvertFrom-Json
      if ($m.internalPort) { $PortalPort = [int]$m.internalPort }
    } catch { }
  }
}
if ($PortalPort -le 0) {
  foreach ($c in @(3001, 3000, 3010)) { if (Test-LocalPort $c) { $PortalPort = $c; break } }
}
if ($PortalPort -le 0) { $PortalPort = 3001 }

Say "Backend (MCatalog) : http://127.0.0.1:$BackendPort"
Say "Portal  (Landing)  : http://127.0.0.1:$PortalPort"

# Unlock + ARR
& $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null
foreach ($section in @("system.webServer/handlers", "system.webServer/modules", "system.webServer/fastCgi")) {
  & $appcmd unlock config -section:$section 2>&1 | Out-Null
}
foreach ($name in @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_FOR")) {
  & $appcmd unlock config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-Null
  & $appcmd set config -section:system.webServer/rewrite/allowedServerVariables "/+[name='$name']" /commit:apphost 2>&1 | Out-Null
}

$site = Get-Website -Name $SiteName -ErrorAction Stop
$physical = [System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))
$webConfig = Join-Path $physical "web.config"
if (-not (Test-Path $physical)) { throw "Site path missing: $physical" }

$backup = "$webConfig.force8000-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
if (Test-Path $webConfig) {
  Copy-Item $webConfig $backup -Force
  SayOk "Backup: $backup"
}

# Keep only non-ICS rules that do NOT target /app or port 8090
$foreign = ""
if (Test-Path $webConfig) {
  try {
    [xml]$bx = Get-Content -LiteralPath $webConfig -Raw
    foreach ($rule in @($bx.SelectNodes("//rule"))) {
      $n = [string]$rule.GetAttribute("name")
      $outer = [string]$rule.OuterXml
      if (-not $n) { continue }
      if ($n -like "ICS*") { continue }
      if ($outer -match '8090') {
        SayWarn "Dropping foreign rule (mentions 8090): $n"
        continue
      }
      if ($outer -match 'match\s+url=.*app' -or $outer -match 'url="\^app') {
        SayWarn "Dropping foreign rule (matches /app): $n"
        continue
      }
      $foreign += "        $($outer.Trim())`r`n"
    }
  } catch {
    SayWarn "Could not parse previous web.config for foreign rules"
  }
}

$backendBase = "http://127.0.0.1:$BackendPort"
$portalBase = "http://127.0.0.1:$PortalPort"

# NOTE: no HTTP->HTTPS redirect (corporate firewall SSL-offload uses HTTP to origin)
$xml = @"
<?xml version="1.0" encoding="utf-8"?>
<!-- ICS-FORCE-MCATALOG-8000 -->
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <rule name="ICSInternalAppProxy" stopProcessing="true">
          <match url="^app(/.*)?$" />
          <action type="Rewrite" url="$backendBase/app{R:1}" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
        <rule name="ICSInternalMediaProxy" stopProcessing="true">
          <match url="^media(/.*)?$" />
          <action type="Rewrite" url="$backendBase/media{R:1}" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
        <rule name="ICSInternalStaticProxy" stopProcessing="true">
          <match url="^static(/.*)?$" />
          <action type="Rewrite" url="$backendBase/static{R:1}" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
        <rule name="ICSPortalProxy" stopProcessing="true">
          <match url="^(login|api|admin|_next|icons|fonts)(/.*)?$" />
          <action type="Rewrite" url="$portalBase/{R:0}" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
        <rule name="ICSPortalAssets" stopProcessing="true">
          <match url="^(logo-.*\.(png|svg|webp|jpg|jpeg)|favicon\.ico)$" />
          <action type="Rewrite" url="$portalBase/{R:0}" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
        <rule name="ICSPortalRoot" stopProcessing="true">
          <match url="^$" />
          <action type="Rewrite" url="$portalBase/" appendQueryString="true" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
        </rule>
$foreign      </rules>
    </rewrite>
    <security>
      <requestFiltering>
        <requestLimits maxAllowedContentLength="104857600" />
      </requestFiltering>
    </security>
  </system.webServer>
</configuration>
"@

Write-Utf8NoBom $webConfig $xml
SayOk "Wrote $webConfig"
SayOk "/app/* -> $backendBase/app/*  (NOT :8090 / C:\NewApp)"

# Prove web.config no longer mentions 8090 for app
$check = Get-Content -LiteralPath $webConfig -Raw
if ($check -match '127\.0\.0\.1:8090/app') {
  throw "FATAL: web.config still contains 8090/app"
}
if ($check -notmatch [regex]::Escape("${backendBase}/app")) {
  throw "FATAL: web.config missing $backendBase/app"
}
SayOk "Verified web.config targets :$BackendPort for /app"

try { Restart-WebAppPool -Name ([string]$site.applicationPool) -EA SilentlyContinue } catch { }
if ($sm) { try { Restart-WebAppPool -Name ([string]$sm.applicationPool) -EA SilentlyContinue } catch { } }
Start-Sleep -Seconds 2

Say ""
Say "=== Probes ==="
[System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }

$c8000 = Get-HttpStatus "http://127.0.0.1:$BackendPort/app/services/"
Say ("direct :{0}/app/services/ -> {1}" -f $BackendPort, $c8000)

$c8090 = -1
if (Test-LocalPort 8090) {
  $c8090 = Get-HttpStatus "http://127.0.0.1:8090/app/services/"
  Say ("direct :8090/app/services/ -> {0}  (DataCenter - should NOT be used for MCatalog)" -f $c8090)
}

foreach ($item in @(
  @{ h = "ics-reports.mci.ir"; p = "/login" },
  @{ h = "ics-reports.mci.ir"; p = "/app/services/" },
  @{ h = "localhost"; p = "/app/services/" }
)) {
  $code = Get-HttpStatus "https://127.0.0.1$($item.p)" $item.h
  if ($code -le 0) { $code = Get-HttpStatus "http://127.0.0.1$($item.p)" $item.h }
  if ($code -eq 200 -or $code -eq 302 -or $code -eq 301 -or $code -eq 307) {
    SayOk ("proxy {0}{1} -> {2}" -f $item.h, $item.p, $code)
  } elseif ($code -gt 0) {
    SayWarn ("proxy {0}{1} -> {2}" -f $item.h, $item.p, $code)
  } else {
    SayFail ("proxy {0}{1} -> no response" -f $item.h, $item.p)
  }
}

# Show which port ARR would hit - grep web.config
Say ""
Say "=== web.config /app action line ==="
Select-String -Path $webConfig -Pattern 'ICSInternalAppProxy|127\.0\.0\.1:\d+/app' | ForEach-Object { Say $_.Line.Trim() }

Say ""
Say "=== CLIENT ERR_CONNECTION_REFUSED ==="
Say "On server, https://ics-reports.mci.ir can open (you got IIS 404 to :8090 before)."
Say "On desktop client, refuse means the CLIENT network cannot open TCP to this server."
$ip = @(Get-NetIPAddress -AddressFamily IPv4 -EA SilentlyContinue |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object -ExpandProperty IPAddress -First 1)
Say "Run on CLIENT PC:"
Say "  nslookup ics-reports.mci.ir"
Say "  Test-NetConnection $ip -Port 443"
Say "  Test-NetConnection $ip -Port 80"
Say "  https://infra-ics01/login"
Say "If Test-NetConnection TcpTestSucceeded : False -> firewall/network team must allow client VLAN to $ip :443 (and/or :80)."
Say "Done."
