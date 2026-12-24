# Coexistence reverse-proxy for INFRA-ICS01:
#   - Keep Power BI Report Server (/Reports, /ReportServer, ...)
#   - Keep any existing non-ICS rewrite rules
#   - /app + /media  -> serviceManager (default :8000)
#   - Landing only on portal prefixes (not a catch-all)
#   - Works on HTTP :80 and HTTPS :443
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\fix-iis-coexistence.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$WebConfigPath = "",
  [int]$BackendPort = 0,
  [string]$BackendHost = "127.0.0.1",
  [int]$PortalPort = 0,
  [string]$PublicHosts = "ics-reports.mci.ir,infra-ics01",
  # Extra path roots to NEVER send to Landing (comma-separated)
  [string]$ReservedRoots = "Reports,ReportServer,ReportsServer,PowerBI,powerbi,pbi,excel,ReportServerTempDB,api/v2.0",
  # Portal path roots that GO to Next.js (comma-separated). Root "/" is NOT included by default.
  [string]$PortalRoots = "login,api,admin,_next",
  [switch]$PortalOwnsRoot
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop

function Test-LocalPort([int]$Port) {
  @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue).Count -gt 0
}

function Resolve-BackendPort([int]$Preferred) {
  try {
    $sm = Get-Website -Name "serviceManager" -ErrorAction SilentlyContinue
    if ($sm) {
      foreach ($b in @($sm.bindings.Collection)) {
        $info = [string]$b.bindingInformation
        if ($info -match ':(\d+):') {
          $p = [int]$Matches[1]
          if ($p -ne 80 -and $p -ne 443 -and (Test-LocalPort $p)) {
            Write-Host "serviceManager site port: $p"
            return $p
          }
        }
      }
    }
  } catch { }

  if ($Preferred -gt 0 -and (Test-LocalPort $Preferred)) { return $Preferred }
  foreach ($candidate in @(8000, 8081, 8090, 8080, 5000, 9000)) {
    if (Test-LocalPort $candidate) {
      Write-Host "Detected listener on port $candidate"
      return $candidate
    }
  }
  if ($Preferred -gt 0) { return $Preferred }
  throw "No ServiceManager backend port found. Pass -BackendPort 8000"
}

function Resolve-PortalPort([int]$Preferred) {
  if ($Preferred -gt 0 -and (Test-LocalPort $Preferred)) { return $Preferred }
  $marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
  if (Test-Path $marker) {
    try {
      $m = Get-Content $marker -Raw | ConvertFrom-Json
      if ($m.internalPort -and (Test-LocalPort ([int]$m.internalPort))) { return [int]$m.internalPort }
      if ($m.internalPort) { return [int]$m.internalPort }
    } catch { }
  }
  foreach ($candidate in @(3001, 3000, 3010, 4000)) {
    if (Test-LocalPort $candidate) { return $candidate }
  }
  if ($Preferred -gt 0) { return $Preferred }
  return 3001
}

function Get-SplitList([string]$Raw) {
  @($Raw -split "," | ForEach-Object { $_.Trim().Trim("/") } | Where-Object { $_ })
}

function Ensure-AllowedServerVariable([string]$Name) {
  $appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
  & $appcmd unlock config -section:system.webServer/rewrite/allowedServerVariables 2>&1 | Out-Null
  & $appcmd set config -section:system.webServer/rewrite/allowedServerVariables "/+[name='$Name']" /commit:apphost 2>&1 | Out-Null
}

Write-Host "=== IIS coexistence (Landing + ServiceManager + PowerBI + others) ==="
Write-Host "Computer: $env:COMPUTERNAME"

$site = Get-Website -Name $SiteName -ErrorAction Stop
if (-not $WebConfigPath) {
  $physical = [Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath)
  $physical = [System.IO.Path]::GetFullPath($physical)
  $WebConfigPath = Join-Path $physical "web.config"
}
if (-not (Test-Path -LiteralPath $WebConfigPath)) {
  throw "web.config not found: $WebConfigPath"
}

$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
& $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null
foreach ($name in @("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_FORWARDED_FOR")) {
  Ensure-AllowedServerVariable $name
}

$backendPort = Resolve-BackendPort $BackendPort
$portalPort = Resolve-PortalPort $PortalPort
$backendBase = "http://${BackendHost}:${backendPort}"
Write-Host "ServiceManager -> $backendBase"
Write-Host "Landing portal -> http://127.0.0.1:$portalPort"
Write-Host "web.config     -> $WebConfigPath"

# Discover IIS applications under this site (auto-reserve)
$reserved = New-Object System.Collections.Generic.List[string]
foreach ($r in (Get-SplitList $ReservedRoots)) {
  if (-not $reserved.Contains($r)) { [void]$reserved.Add($r) }
}
foreach ($root in @("app", "media", "static", "django_static")) {
  if (-not $reserved.Contains($root)) { [void]$reserved.Add($root) }
}
try {
  foreach ($webApp in @(Get-WebApplication -Site $SiteName -ErrorAction SilentlyContinue)) {
    $appPath = ([string]$webApp.path).Trim().Trim("/")
    if ($appPath -and $appPath -notmatch '[^A-Za-z0-9._/-]') {
      $top = ($appPath -split "/")[0]
      if ($top -and -not $reserved.Contains($top)) {
        [void]$reserved.Add($top)
        Write-Host "Reserved IIS app: /$top"
      }
    }
  }
} catch { }

$portalRoots = New-Object System.Collections.Generic.List[string]
foreach ($r in (Get-SplitList $PortalRoots)) {
  if (-not $portalRoots.Contains($r)) { [void]$portalRoots.Add($r) }
}
if ($portalRoots.Count -eq 0) {
  foreach ($r in @("login", "api", "admin", "_next")) { [void]$portalRoots.Add($r) }
}
Write-Host "Portal roots: $(@($portalRoots) -join ', ')"

# Backup current
$backup = "$WebConfigPath.ics-coexist-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
Copy-Item -LiteralPath $WebConfigPath -Destination $backup -Force
Write-Host "Backup: $backup"

# If a prior installer wiped custom rules, recover non-ICS rules from an older backup
$recoverFrom = $null
$originalBackup = "$WebConfigPath.ics-backup"
$candidates = @()
if (Test-Path -LiteralPath $originalBackup) { $candidates += $originalBackup }
$candidates += @(Get-ChildItem -LiteralPath (Split-Path $WebConfigPath) -Filter "web.config.ics-*" -File -ErrorAction SilentlyContinue |
  Sort-Object LastWriteTime | Select-Object -ExpandProperty FullName)
foreach ($c in $candidates) {
  if ($c -eq $backup) { continue }
  try {
    [xml]$bx = Get-Content -LiteralPath $c -Raw
    $foreign = @($bx.SelectNodes("//rule") | Where-Object {
      $n = [string]$_.GetAttribute("name")
      $n -and ($n -notlike "ICS*")
    })
    if ($foreign.Count -gt 0) {
      $recoverFrom = $c
      Write-Host "Found $($foreign.Count) non-ICS rule(s) in backup candidate"
      break
    }
  } catch { }
}
if ($recoverFrom) {
  Write-Host "Recovering prior rewrite rules from: $recoverFrom"
  Copy-Item -LiteralPath $recoverFrom -Destination $WebConfigPath -Force
}

# Load XML (or create shell)
[xml]$doc = Get-Content -LiteralPath $WebConfigPath -Raw
if (-not $doc.configuration) {
  $doc = [xml]@'
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules />
    </rewrite>
  </system.webServer>
</configuration>
'@
}

$nsMgr = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
$config = $doc.configuration
if (-not $config) { throw "Invalid web.config: missing configuration" }

$sws = $config['system.webServer']
if (-not $sws) {
  $sws = $doc.CreateElement("system.webServer")
  [void]$config.AppendChild($sws)
}
$rewrite = $sws['rewrite']
if (-not $rewrite) {
  $rewrite = $doc.CreateElement("rewrite")
  [void]$sws.AppendChild($rewrite)
}
$rules = $rewrite['rules']
if (-not $rules) {
  $rules = $doc.CreateElement("rules")
  [void]$rewrite.AppendChild($rules)
}

# Drop previous ICS-managed rules only; keep PowerBI / custom rules
$toRemove = @($rules.SelectNodes("rule") | Where-Object {
  $n = [string]$_.GetAttribute("name")
  $n -like "ICS*" -or $n -like "ICS-*"
})
foreach ($node in $toRemove) {
  Write-Host "Removing old rule: $($node.GetAttribute('name'))"
  [void]$rules.RemoveChild($node)
}

function New-RuleElement([xml]$Xml, [string]$OuterXml) {
  $tmp = $Xml.CreateDocumentFragment()
  $tmp.InnerXml = $OuterXml
  return $tmp.FirstChild
}

$serverVars = @"
          <serverVariables>
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
            <set name="HTTP_X_FORWARDED_HOST" value="{HTTP_HOST}" />
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
          </serverVariables>
"@

# Build portal match: login|api|admin|_next ...
$portalAlt = ($portalRoots | ForEach-Object { [regex]::Escape($_) }) -join "|"
$portalMatch = "^($portalAlt)(/.*)?$"
if ($PortalOwnsRoot) {
  Write-Host "PortalOwnsRoot: enabled (root / goes to Landing)"
}

$icsRules = @()

$icsRules += @"
        <rule name="ICSInternalAppProxy" stopProcessing="true">
          <match url="^app(/.*)?$" />
          <action type="Rewrite" url="$backendBase/app{R:1}" appendQueryString="true" />
$serverVars
        </rule>
"@

$icsRules += @"
        <rule name="ICSInternalMediaProxy" stopProcessing="true">
          <match url="^media(/.*)?$" />
          <action type="Rewrite" url="$backendBase/media{R:1}" appendQueryString="true" />
$serverVars
        </rule>
"@

# Django static often under /static when served by ServiceManager
$icsRules += @"
        <rule name="ICSInternalStaticProxy" stopProcessing="true">
          <match url="^static(/.*)?$" />
          <conditions logicalGrouping="MatchAll">
            <add input="{REQUEST_URI}" pattern="^/static/" />
          </conditions>
          <action type="Rewrite" url="$backendBase/static{R:1}" appendQueryString="true" />
$serverVars
        </rule>
"@

$icsRules += @"
        <rule name="ICSPortalProxy" stopProcessing="true">
          <match url="$portalMatch" />
          <action type="Rewrite" url="http://127.0.0.1:${portalPort}/{R:0}" appendQueryString="true" />
$serverVars
        </rule>
"@

$icsRules += @"
        <rule name="ICSPortalFavicon" stopProcessing="true">
          <match url="^favicon\.ico$" />
          <action type="Rewrite" url="http://127.0.0.1:${portalPort}/favicon.ico" appendQueryString="true" />
$serverVars
        </rule>
"@

if ($PortalOwnsRoot) {
  $icsRules += @"
        <rule name="ICSPortalRoot" stopProcessing="true">
          <match url="^$" />
          <action type="Rewrite" url="http://127.0.0.1:${portalPort}/" appendQueryString="true" />
$serverVars
        </rule>
"@
}

# Rebuild rule order: ICS rules first, then every preserved (non-ICS) rule.
$preserved = @($rules.SelectNodes("rule"))
foreach ($node in $preserved) { [void]$rules.RemoveChild($node) }
foreach ($chunk in $icsRules) {
  $el = New-RuleElement $doc $chunk.Trim()
  [void]$rules.AppendChild($el)
}
foreach ($node in $preserved) {
  [void]$rules.AppendChild($node)
}
Write-Host "Preserved non-ICS rewrite rules: $($preserved.Count)"

# Ensure requestFiltering size
$security = $sws['security']
if (-not $security) {
  $security = $doc.CreateElement("security")
  [void]$sws.AppendChild($security)
}
$rf = $security['requestFiltering']
if (-not $rf) {
  $rf = $doc.CreateElement("requestFiltering")
  [void]$security.AppendChild($rf)
}
$limits = $rf['requestLimits']
if (-not $limits) {
  $limits = $doc.CreateElement("requestLimits")
  [void]$rf.AppendChild($limits)
}
$limits.SetAttribute("maxAllowedContentLength", "104857600")

# Marker comment
$markerText = "ICS-PORTAL-PROXY-COEXIST"
$utf8 = New-Object System.Text.UTF8Encoding $false
$settings = New-Object System.Xml.XmlWriterSettings
$settings.Encoding = $utf8
$settings.Indent = $true
$settings.OmitXmlDeclaration = $false
$ms = New-Object System.IO.MemoryStream
$writer = [System.Xml.XmlWriter]::Create($ms, $settings)
$doc.Save($writer)
$writer.Flush()
$xmlOut = $utf8.GetString($ms.ToArray())
$writer.Dispose()
$ms.Dispose()
if ($xmlOut -notmatch [regex]::Escape($markerText)) {
  $xmlOut = $xmlOut -replace '(<configuration[^>]*>)', "`$1`r`n<!-- $markerText -->"
}
[System.IO.File]::WriteAllText($WebConfigPath, $xmlOut.Trim() + "`r`n", $utf8)

Write-Host ""
Write-Host "Updated rules (existing non-ICS rules preserved):"
Write-Host "  /app/*           -> $backendBase/app/*"
Write-Host "  /media/*         -> $backendBase/media/*"
Write-Host "  /static/*        -> $backendBase/static/*"
$portalRootsText = (@($portalRoots) -join "|")
if (-not $portalRootsText) { $portalRootsText = "login|api|admin|_next" }
Write-Host "  /$portalRootsText/*  -> http://127.0.0.1:$portalPort"
Write-Host "  /Reports*        -> left to Power BI / IIS (not proxied to Landing)"
Write-Host "  reserved tops    -> $($reserved -join ', ')"
Write-Host ""

# Local probes
Write-Host "=== Local probes ==="
$probes = @(
  @{ url = "$backendBase/app/services/"; name = "ServiceManager direct" },
  @{ url = "http://127.0.0.1:$portalPort/login"; name = "Landing direct" }
)
foreach ($p in $probes) {
  try {
    $req = [System.Net.HttpWebRequest]::Create($p.url)
    $req.Timeout = 5000
    $req.AllowAutoRedirect = $false
    $resp = $req.GetResponse()
    Write-Host ("OK    {0} -> {1}" -f $p.name, [int]$resp.StatusCode)
    $resp.Close()
  } catch {
    $ex = $_.Exception
    $web = $ex
    if ($ex -isnot [System.Net.WebException] -and $ex.InnerException -is [System.Net.WebException]) {
      $web = $ex.InnerException
    }
    if ($web -is [System.Net.WebException] -and $web.Response) {
      $code = [int]$web.Response.StatusCode
      if ($code -ge 500) {
        Write-Host ("WARN  {0} -> {1} (backend answered but error - check ServiceManager logs)" -f $p.name, $code)
      } else {
        Write-Host ("OK    {0} -> {1} (answered)" -f $p.name, $code)
      }
      $web.Response.Close()
    } else {
      Write-Host ("FAIL  {0} -> {1}" -f $p.name, $ex.Message)
    }
  }
}

Write-Host ""
Write-Host "Desktop HTTPS URLs:"
Write-Host "  Landing:         https://infra-ics01/login"
Write-Host "  Landing (FQDN):  https://ics-reports.mci.ir/login"
Write-Host "  ServiceManager:  https://ics-reports.mci.ir/app/services/"
Write-Host "  Power BI:        https://ics-reports.mci.ir/Reports"
Write-Host "Done."
