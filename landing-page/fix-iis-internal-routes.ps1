# Wire internal apps (/app, ServiceManager / ics-reports) through IIS port 80
# so desktops outside the server can open them via the portal host.
#
# Run on the production server as Administrator:
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-iis-internal-routes.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-iis-internal-routes.ps1 -BackendPort 8081
#   powershell -NoProfile -ExecutionPolicy Bypass -File fix-iis-internal-routes.ps1 -PublicHosts "ics-reports.mci.ir,infra-ics01"
param(
  [string]$SiteName = "Default Web Site",
  [string]$WebConfigPath = "",
  [int]$BackendPort = 0,
  [string]$PublicHosts = "ics-reports.mci.ir",
  [string]$BackendHost = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

function Test-LocalPort([int]$Port) {
  try {
    $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
      Where-Object { $_.LocalAddress -in @("0.0.0.0", "127.0.0.1", "::", "::1") -or $_.LocalAddress -like "*" } |
      Select-Object -First 1
    return [bool]$c
  } catch {
    return $false
  }
}

function Resolve-BackendPort([int]$Preferred) {
  if ($Preferred -gt 0 -and (Test-LocalPort $Preferred)) { return $Preferred }
  foreach ($candidate in @(8081, 8090, 8000, 8080, 5000, 9000)) {
    if (Test-LocalPort $candidate) {
      Write-Host "Detected local listener on port $candidate"
      return $candidate
    }
  }
  if ($Preferred -gt 0) { return $Preferred }
  throw "No backend port found. Pass -BackendPort (for example 8081) for ServiceManager/Django."
}

if (-not $WebConfigPath) {
  $site = Get-Website -Name $SiteName
  if (-not $site) { throw "IIS site not found: $SiteName" }
  $physical = [Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath)
  $physical = [System.IO.Path]::GetFullPath($physical)
  $WebConfigPath = Join-Path $physical "web.config"
}

if (-not (Test-Path -LiteralPath $WebConfigPath)) {
  throw "web.config not found: $WebConfigPath"
}

$resolvedPort = Resolve-BackendPort $BackendPort
$backendBase = "http://${BackendHost}:${resolvedPort}"
Write-Host "Backend target: $backendBase"

# Ensure ARR proxy is on
$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
& $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null

# Optional host headers so ics-reports.mci.ir hits this same IIS site on port 80
$hostList = @($PublicHosts -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ })
foreach ($hostName in $hostList) {
  if ($hostName -notmatch '^[A-Za-z0-9.-]+$') { continue }
  $binding = "*:80:$hostName"
  $exists = @(Get-WebBinding -Name $SiteName -Protocol http -ErrorAction SilentlyContinue |
    Where-Object { [string]$_.bindingInformation -eq $binding })
  if ($exists.Count -eq 0) {
    New-WebBinding -Name $SiteName -Protocol http -Port 80 -HostHeader $hostName -ErrorAction Stop
    Write-Host "Added IIS binding http://$hostName/"
  } else {
    Write-Host "IIS binding already present for http://$hostName/"
  }
}

$backup = "$WebConfigPath.ics-route-fix-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
Copy-Item -LiteralPath $WebConfigPath -Destination $backup -Force
Write-Host "Backup: $backup"

# Read portal internal port from existing rule if present
$portalPort = 3001
$raw = Get-Content -LiteralPath $WebConfigPath -Raw
if ($raw -match 'http://127\.0\.0\.1:(\d+)/\{R:1\}') {
  $portalPort = [int]$Matches[1]
}

$excludeRoots = @("app", "media")
$excludePattern = "^/(" + (($excludeRoots | ForEach-Object { [regex]::Escape($_) }) -join "|") + ")(/|$)"

$serverVars = @"
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="http" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
"@

# Unlock allowed server variables best-effort
foreach ($name in @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_FOR")) {
  & $appcmd unlock config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-Null
  & $appcmd set config -section:system.webServer/rewrite/allowedServerVariables "/+[name='$name']" /commit:apphost 2>&1 | Out-Null
}

$xml = @"
<?xml version="1.0" encoding="UTF-8"?>
<!-- ICS-PORTAL-PROXY -->
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <rule name="ICSInternalAppProxy" stopProcessing="true">
          <match url="^app(/.*)?$" />
          <conditions>
            <add input="{SERVER_PORT}" pattern="^80$" />
          </conditions>
          <action type="Rewrite" url="${backendBase}/app{R:1}" appendQueryString="true" />
$serverVars
        </rule>
        <rule name="ICSInternalMediaProxy" stopProcessing="true">
          <match url="^media(/.*)?$" />
          <conditions>
            <add input="{SERVER_PORT}" pattern="^80$" />
          </conditions>
          <action type="Rewrite" url="${backendBase}/media{R:1}" appendQueryString="true" />
$serverVars
        </rule>
        <rule name="ICSPortalProxy" stopProcessing="true">
          <match url="(.*)" />
          <conditions logicalGrouping="MatchAll">
            <add input="{SERVER_PORT}" pattern="^80$" />
            <add input="{REQUEST_URI}" pattern="$excludePattern" negate="true" />
          </conditions>
          <action type="Rewrite" url="http://127.0.0.1:${portalPort}/{R:1}" />
$serverVars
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

$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($WebConfigPath, $xml.Trim() + "`r`n", $utf8)

Write-Host ""
Write-Host "Updated $WebConfigPath"
Write-Host "Internal app  -> $backendBase/app  (and /media)"
Write-Host "Portal        -> http://127.0.0.1:$portalPort"
Write-Host ""
Write-Host "From a desktop test:"
Write-Host "  http://infra-ics01/app/services"
foreach ($hostName in $hostList) {
  Write-Host "  http://$hostName/app/services"
}
Write-Host ""
Write-Host "In portal admin > Service catalog, prefer relative links like /app/services"
Write-Host "instead of http://ics-reports.mci.ir when clients open the portal host."
