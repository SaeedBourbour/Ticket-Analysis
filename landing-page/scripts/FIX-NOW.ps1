# BULLETPROOF fix for INFRA-ICS01
# Wipes conflicting rewrite rules and forces /app -> MCatalog (default :8081).
# Never proxies /app to DataCenter :8090.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-NOW.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-NOW.ps1 -BackendPort 8081
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [int]$PortalPort = 0,
  [int]$BackendPort = 8081
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

function Say([string]$m) { Write-Host $m }
function SayOk([string]$m) { Write-Host "OK    $m" }
function SayWarn([string]$m) { Write-Host "WARN  $m" }
function SayFail([string]$m) { Write-Host "FAIL  $m" }

function Test-LocalPort([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue).Count -gt 0
}

function Write-Utf8NoBom([string]$Path, [string]$Content) {
  $enc = New-Object System.Text.UTF8Encoding $false
  [System.IO.File]::WriteAllText($Path, $Content.Trim() + "`r`n", $enc)
}

function Get-HttpStatus([string]$Url, [string]$HostHeader = "") {
  try {
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 8000
    $req.AllowAutoRedirect = $false
    if ($HostHeader) { $req.Host = $HostHeader }
    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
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

$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
Say "=== FIX-NOW (force /app -> :$BackendPort, kill :8090) ==="
Say "Computer: $env:COMPUTERNAME"
Say ""

# --- Resolve ports (prefer explicit -BackendPort, default 8081) ---
$backendPort = $BackendPort
if ($backendPort -le 0) { $backendPort = 8081 }
$sm = Get-Website -Name "serviceManager" -EA SilentlyContinue
if ($sm) {
  # Prefer binding that matches requested BackendPort; else first non-80/443/8090
  $bound = @()
  foreach ($b in @($sm.bindings.Collection)) {
    if ([string]$b.bindingInformation -match ':(\d+):') {
      $p = [int]$Matches[1]
      if ($p -ne 80 -and $p -ne 443 -and $p -ne 8090) { $bound += $p }
    }
  }
  if ($bound -contains $backendPort) {
    SayOk "serviceManager already has :$backendPort"
  } elseif ($bound.Count -gt 0 -and $BackendPort -eq 8081 -and -not (Test-LocalPort 8081) -and (Test-LocalPort $bound[0])) {
    # Only auto-fallback if 8081 not listening but another SM port is
    SayWarn "Port 8081 not listening; using serviceManager port $($bound[0]) (pass -BackendPort to force)"
    $backendPort = $bound[0]
  }
  if ([string]$sm.State -ne "Started") {
    try {
      Start-Website -Name "serviceManager" -ErrorAction Stop
      SayOk "Started serviceManager"
    } catch {
      # 0x80070020: Waitress/Python already owns the port — IIS site can stay Stopped
      SayWarn "serviceManager not started (port likely in use by Python). Continuing proxy write anyway."
    }
  }
}
if ($backendPort -eq 8090) { $backendPort = 8081 }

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

Say "MCatalog backend : $backendPort  (must be 8081 in ops; NEVER 8090)"
Say "Landing portal   : $PortalPort"
if ($backendPort -eq 8090) { throw "Refusing to use port 8090" }

# --- Firewall + ARR ---
foreach ($pair in @(
  @{ n = "ICS Portal HTTP"; p = 80 },
  @{ n = "ICS Portal HTTPS"; p = 443 },
  @{ n = "ICS MCatalog HTTP $backendPort"; p = $backendPort },
  @{ n = "ICS ServiceManager HTTP"; p = 8000 }
)) {
  $rule = Get-NetFirewallRule -DisplayName $pair.n -EA SilentlyContinue
  if (-not $rule) {
    New-NetFirewallRule -DisplayName $pair.n -Direction Inbound -Protocol TCP -LocalPort $pair.p -Action Allow -Profile Any | Out-Null
  } else {
    Enable-NetFirewallRule -DisplayName $pair.n -EA SilentlyContinue
  }
}

& $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null
foreach ($sec in @("system.webServer/handlers", "system.webServer/modules", "system.webServer/fastCgi")) {
  & $appcmd unlock config -section:$sec 2>&1 | Out-Null
}
foreach ($name in @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_FOR")) {
  & $appcmd unlock config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-Null
  & $appcmd set config -section:system.webServer/rewrite/allowedServerVariables "/+[name='$name']" /commit:apphost 2>&1 | Out-Null
}

# --- Wipe site-level rewrite in applicationHost (if any) then write clean web.config ---
$site = Get-Website -Name $SiteName -EA Stop
$physical = [System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))
$webConfig = Join-Path $physical "web.config"

Say ""
Say "=== BEFORE (current web.config) ==="
if (Test-Path $webConfig) {
  $before = Get-Content -LiteralPath $webConfig -Raw
  if ($before -match '8090') { SayFail "FOUND :8090 in current web.config - this is your bug" }
  else { SayOk "No :8090 string in current file (rules may be elsewhere)" }
  # Show all rewrite targets
  [regex]::Matches($before, 'url="([^"]+)"') | ForEach-Object { Say "  action: $($_.Groups[1].Value)" }
  $bak = "$webConfig.BEFORE-FIX-NOW-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
  Copy-Item $webConfig $bak -Force
  SayOk "Backup: $bak"
} else {
  SayWarn "No web.config yet"
}

# Clear rewrite rules via appcmd at site level (removes inherited/site config clutter)
Say ""
Say "=== Clearing site rewrite rules via appcmd ==="
& $appcmd clear config "$SiteName" -section:system.webServer/rewrite/rules /commit:apphost 2>&1 | ForEach-Object { Say "  $_" }
& $appcmd clear config "$SiteName" -section:system.webServer/rewrite/rules /commit:webroot 2>&1 | Out-Null

$backendBase = "http://127.0.0.1:$backendPort"
$portalBase = "http://127.0.0.1:$PortalPort"

# Proto follows real connection (http vs https). Forcing "https" while users open
# http://infra-ics01 caused Secure cookies + Location: https://... redirect loops.
$fwdVars = @"
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="{ProtoMap:{HTTPS}}" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
"@

# NO foreign rules. Clean only. Power BI /Reports is an IIS app path - not rewritten.
$xml = @"
<?xml version="1.0" encoding="utf-8"?>
<!-- ICS-FIX-NOW-MCATALOG-$backendPort -->
<configuration>
  <system.webServer>
    <rewrite>
      <rewriteMaps>
        <rewriteMap name="ProtoMap" defaultValue="http">
          <add key="on" value="https" />
          <add key="ON" value="https" />
          <add key="off" value="http" />
          <add key="OFF" value="http" />
        </rewriteMap>
      </rewriteMaps>
      <rules>
        <rule name="ICSInternalAppProxy" stopProcessing="true">
          <match url="^app(/.*)?$" />
          <action type="Rewrite" url="$backendBase/app{R:1}" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSInternalMediaProxy" stopProcessing="true">
          <match url="^media(/.*)?$" />
          <action type="Rewrite" url="$backendBase/media{R:1}" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSInternalStaticProxy" stopProcessing="true">
          <match url="^static(/.*)?$" />
          <action type="Rewrite" url="$backendBase/static{R:1}" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSPortalProxy" stopProcessing="true">
          <match url="^(login|api|admin|_next|icons|fonts)(/.*)?$" />
          <action type="Rewrite" url="$portalBase/{R:0}" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSPortalAssets" stopProcessing="true">
          <match url="^(logo-.*\.(png|svg|webp|jpg|jpeg)|favicon\.ico)$" />
          <action type="Rewrite" url="$portalBase/{R:0}" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSPortalRoot" stopProcessing="true">
          <match url="^$" />
          <action type="Rewrite" url="$portalBase/" appendQueryString="true" />
$fwdVars
        </rule>
        <rule name="ICSPortalCatchAll" stopProcessing="true">
          <match url="(.*)" />
          <conditions logicalGrouping="MatchAll">
            <add input="{REQUEST_URI}" pattern="^/(app|media|static|Reports|ReportServer|ReportServerTempDB)(/|$)" negate="true" />
          </conditions>
          <action type="Rewrite" url="$portalBase/{R:1}" appendQueryString="true" />
$fwdVars
        </rule>
      </rules>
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
SayOk "Wrote clean web.config (NO foreign rules, NO :8090)"

$after = Get-Content -LiteralPath $webConfig -Raw
if ($after -match '8090') { throw "FATAL: :8090 still in web.config after write" }
if ($after -notmatch [regex]::Escape("127.0.0.1:$backendPort")) { throw "FATAL: backend port $backendPort missing from web.config" }
SayOk "Verified web.config targets :$backendPort only"

Say ""
Say "=== Effective rewrite rules (appcmd) ==="
& $appcmd list config "$SiteName" -section:system.webServer/rewrite/rules 2>&1 | Select-String -Pattern "8090|8000|ICSInternal|url=" | ForEach-Object { Say "  $_" }

# HTTPS
$https = Join-Path (Split-Path -Parent $PSCommandPath) "enable-iis-https.ps1"
if (Test-Path $https) {
  Say ""
  Say "=== HTTPS ==="
  & powershell -NoProfile -ExecutionPolicy Bypass -File $https -SiteName $SiteName -Hosts $Hosts -ForceNewSanCert
}

# Hard recycle
try { Restart-WebAppPool -Name ([string]$site.applicationPool) -EA SilentlyContinue } catch { }
if ($sm) { try { Restart-WebAppPool -Name ([string]$sm.applicationPool) -EA SilentlyContinue } catch { } }
# Flush HTTP.sys URL cache isn't trivial; recycle W3SVC is heavy but reliable
Say "Recycling W3SVC..."
Restart-Service W3SVC -Force -EA SilentlyContinue
Start-Sleep -Seconds 4

Say ""
Say "=== AFTER probes ==="
Say ("Direct :{0} -> {1}" -f $backendPort, (Get-HttpStatus "http://127.0.0.1:$backendPort/app/services/"))
Say ("Direct :8090 -> {0} (DataCenter - must NOT be used for /app)" -f (Get-HttpStatus "http://127.0.0.1:8090/app/services/"))

$code = Get-HttpStatus "http://127.0.0.1/app/services/" "infra-ics01"
if ($code -le 0) { $code = Get-HttpStatus "http://127.0.0.1/app/services/" "ics-reports.mci.ir" }
Say ("Proxy /app/services -> {0}" -f $code)
$login = Get-HttpStatus "http://127.0.0.1/login" "infra-ics01"
Say ("Proxy /login -> {0}" -f $login)

Say ""
Say "=== VERIFY ==="
Say "Server direct:  http://127.0.0.1:$backendPort/app/services/"
Say "Public path:    http://infra-ics01/app/services/   (IIS -> :$backendPort)"
Say "Error page Requested URL MUST show :$backendPort  NOT :8090"
Say "Done."
