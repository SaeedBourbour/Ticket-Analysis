param(
  [Parameter(Mandatory = $true)][string]$SiteName,
  [Parameter(Mandatory = $true)][int]$InternalPort,
  [Parameter(Mandatory = $true)][string]$StateFile
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

function Log([string]$Message) { Write-Output "LOG:$Message" }

$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
if (-not (Test-Path $appcmd)) { throw "IIS appcmd.exe was not found" }

Import-Module WebAdministration -ErrorAction Stop

$proxyConfig = & $appcmd list config -section:system.webServer/proxy 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) { throw "ARR proxy could not be read. Install Application Request Routing and URL Rewrite first." }
if ($proxyConfig -notmatch 'enabled="[Tt]rue"') {
  Log "Enabling IIS reverse proxy without changing other sites"
  & $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "ARR proxy could not be enabled. Install Application Request Routing and URL Rewrite first." }
} else {
  Log "ARR proxy is already enabled. Existing proxy settings were left unchanged"
}

function Get-AllowedServerVariablesText {
  return [string](& $appcmd list config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-String)
}

function Ensure-AllowedServerVariable([string]$Name) {
  $text = Get-AllowedServerVariablesText
  if ($text -match [regex]::Escape($Name)) {
    Log "Server variable $Name is already allowed"
    return $true
  }

  # Production IIS often locks this section until unlocked once.
  & $appcmd unlock config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-Null

  $lastError = ""
  try {
    Add-WebConfigurationProperty -PSPath "MACHINE/WEBROOT/APPHOST" `
      -Filter "system.webServer/rewrite/allowedServerVariables" `
      -Name "." `
      -Value @{ name = $Name } `
      -ErrorAction Stop
  } catch {
    $lastError = [string]$_.Exception.Message
    & $appcmd set config -section:system.webServer/rewrite/allowedServerVariables "/+[name='$Name']" /commit:apphost 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
      $alt = & $appcmd set config /section:system.webServer/rewrite/allowedServerVariables "/+[name='$Name']" /commit:apphost 2>&1 | Out-String
      if ($LASTEXITCODE -ne 0) { $lastError = (($lastError + " " + $alt).Trim()) }
    }
  }

  $text = Get-AllowedServerVariablesText
  if ($text -match [regex]::Escape($Name)) {
    Log "Allowed server variable $Name"
    return $true
  }

  Log "Could not allow server variable $Name. $lastError"
  return $false
}

$forwardHeadersOk = $true
foreach ($name in @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_FOR")) {
  if (-not (Ensure-AllowedServerVariable $name)) { $forwardHeadersOk = $false }
}
if (-not $forwardHeadersOk) {
  Log "Forwarded headers will be omitted from web.config so the reverse proxy can still complete"
}

function Resolve-IisPhysicalPath([string]$RawPath) {
  if ([string]::IsNullOrWhiteSpace($RawPath)) {
    throw "IIS site physical path is empty"
  }
  # IIS often stores paths like %SystemDrive%\inetpub\wwwroot
  $expanded = [Environment]::ExpandEnvironmentVariables($RawPath.Trim())
  if ($expanded -match '%[A-Za-z0-9_]+%') {
    throw "IIS site path still contains unresolved variables: $expanded"
  }
  try {
    $full = [System.IO.Path]::GetFullPath($expanded)
  } catch {
    throw "IIS site path is not valid: $expanded"
  }
  if (-not (Test-Path -LiteralPath $full -PathType Container)) {
    throw "IIS site folder was not found: $full"
  }
  return $full
}

$site = Get-Website -Name $SiteName
if (-not $site) { throw "IIS site was not found: $SiteName" }
$physical = Resolve-IisPhysicalPath ([string]$site.PhysicalPath)
Log "IIS site folder: $physical"

$poolName = [string]$site.applicationPool
$shared = @(Get-Website | Where-Object { [string]$_.applicationPool -eq $poolName -and [string]$_.Name -ne $SiteName })
$previousPool = $null
$createdPool = $null
if ($shared.Count -gt 0) {
  $dedicated = "ICSPortal"
  $usedElsewhere = @(Get-Website | Where-Object { [string]$_.applicationPool -eq $dedicated -and [string]$_.Name -ne $SiteName })
  if ($usedElsewhere.Count -gt 0) { $dedicated = "ICSPortal80" }
  $poolPath = "IIS:\AppPools\$dedicated"
  if (-not (Test-Path $poolPath)) {
    New-WebAppPool -Name $dedicated | Out-Null
    Set-ItemProperty $poolPath -Name managedRuntimeVersion -Value ""
    $createdPool = $dedicated
  }
  Set-ItemProperty "IIS:\Sites\$SiteName" -Name applicationPool -Value $dedicated
  $previousPool = $poolName
  Log "Site $SiteName moved to app pool $dedicated so sites on $poolName keep serving"
}

$webConfig = Join-Path $physical "web.config"
$backup = "$webConfig.ics-backup"
$hadPrevious = Test-Path $webConfig
$previousIsOurs = $false
if ($hadPrevious) {
  $previousIsOurs = [bool](Select-String -Path $webConfig -Pattern "ICS-PORTAL-PROXY" -Quiet -ErrorAction SilentlyContinue)
}
if ($hadPrevious -and -not $previousIsOurs) {
  Copy-Item $webConfig $backup -Force
  Log "Previous web.config saved to $backup"
} elseif ($previousIsOurs -and (Test-Path $backup)) {
  Log "Original web.config backup already exists"
} else {
  Log "This site had no web.config to back up"
}

$serverVariablesXml = ""
if ($forwardHeadersOk) {
  $serverVariablesXml = @"
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="http" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
"@
}

# Keep other apps on this IIS site reachable (e.g. Django ServiceManager under /app).
$excludeRoots = New-Object System.Collections.Generic.List[string]
foreach ($root in @("app", "media")) { $excludeRoots.Add($root) }
try {
  foreach ($webApp in @(Get-WebApplication -Site $SiteName -ErrorAction SilentlyContinue)) {
    $appPath = ([string]$webApp.path).Trim().Trim("/")
    if ($appPath -and $appPath -notmatch '[^A-Za-z0-9._-]') {
      if (-not $excludeRoots.Contains($appPath)) { $excludeRoots.Add($appPath) }
      Log "Leaving IIS application /$appPath outside the portal proxy"
    }
  }
} catch {
  Log "Could not enumerate IIS applications; using default path exclusions"
}

$excludePattern = "^/(" + (($excludeRoots | ForEach-Object { [regex]::Escape($_) }) -join "|") + ")(/|$)"
Log "Portal proxy will not take over paths matching $excludePattern"

# If ServiceManager/Django (or similar) listens locally, publish /app and /media on port 80.
$internalBackendPort = 0
foreach ($candidate in @(8000, 8081, 8090, 8080, 5000, 9000)) {
  try {
    $hit = Get-NetTCPConnection -LocalPort $candidate -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hit) { $internalBackendPort = $candidate; break }
  } catch { }
}
$internalRulesXml = ""
if ($internalBackendPort -gt 0) {
  Log "Publishing /app and /media through IIS to http://127.0.0.1:$internalBackendPort"
  $internalRulesXml = @"
        <rule name="ICSInternalAppProxy" stopProcessing="true">
          <match url="^app(/.*)?$" />
          <conditions>
            <add input="{SERVER_PORT}" pattern="^80$" />
          </conditions>
          <action type="Rewrite" url="http://127.0.0.1:${internalBackendPort}/app{R:1}" appendQueryString="true" />
$serverVariablesXml
        </rule>
        <rule name="ICSInternalMediaProxy" stopProcessing="true">
          <match url="^media(/.*)?$" />
          <conditions>
            <add input="{SERVER_PORT}" pattern="^80$" />
          </conditions>
          <action type="Rewrite" url="http://127.0.0.1:${internalBackendPort}/media{R:1}" appendQueryString="true" />
$serverVariablesXml
        </rule>
"@
} else {
  Log "No local backend found on common ports; /app is left for existing IIS apps"
}

$xml = @"
<?xml version="1.0" encoding="UTF-8"?>
<!-- ICS-PORTAL-PROXY -->
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
$internalRulesXml
        <rule name="ICSPortalProxy" stopProcessing="true">
          <match url="(.*)" />
          <conditions logicalGrouping="MatchAll">
            <add input="{SERVER_PORT}" pattern="^80$" />
            <add input="{REQUEST_URI}" pattern="$excludePattern" negate="true" />
          </conditions>
          <action type="Rewrite" url="http://127.0.0.1:${InternalPort}/{R:1}" />
$serverVariablesXml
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
[System.IO.File]::WriteAllText($webConfig, $xml.Trim() + "`r`n", $utf8)
Log "Port 80 now routes the portal and internal /app paths for desktop clients"

if ([string]$site.State -ne "Started") {
  Start-Website -Name $SiteName
  Log "IIS site started"
}

@{
  mode = "iis-proxy"
  site = $SiteName
  physicalPath = $physical
  webConfig = $webConfig
  backup = $(if (Test-Path $backup) { $backup } else { $null })
  createdWebConfig = (-not $hadPrevious)
  internalPort = $InternalPort
  previousPool = $previousPool
  createdPool = $createdPool
  forwardHeaders = [bool]$forwardHeadersOk
} | ConvertTo-Json -Compress | Set-Content -Path $StateFile -Encoding UTF8

Log "IIS reverse proxy is ready"

