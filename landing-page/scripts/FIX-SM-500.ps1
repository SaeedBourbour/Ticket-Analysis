# Fix HTTP 500.19 / 0x8007000d on ServiceManager / MCatalog (ops port 8081)
# Config File often: C:\inetpub\wwwroot\ServiceManager\ServiceManager\web.config
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-SM-500.ps1
param(
  [string]$SiteName = "serviceManager",
  [int]$MCatalogPort = 8081
)

$ErrorActionPreference = "Stop"
Import-Module WebAdministration -ErrorAction Stop
$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"

function Say([string]$m) { Write-Host $m }
function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }

function Write-Utf8NoBom([string]$Path, [string]$Content) {
  $enc = New-Object System.Text.UTF8Encoding $false
  [System.IO.File]::WriteAllText($Path, $Content.Trim() + "`r`n", $enc)
}

Say "========== FIX-SM-500 =========="

# Unlock sections that cause 0x80070021 / 0x8007000d when locked
foreach ($sec in @(
  "system.webServer/handlers",
  "system.webServer/modules",
  "system.webServer/fastCgi",
  "system.webServer/security/authentication/anonymousAuthentication"
)) {
  & $appcmd unlock config -section:$sec 2>&1 | Out-Null
}

$site = Get-Website -Name $SiteName -EA SilentlyContinue
if (-not $site) {
  # fuzzy match
  $site = Get-Website | Where-Object { $_.Name -match 'service|catalog|manager' } | Select-Object -First 1
}
if (-not $site) { throw "IIS site '$SiteName' not found. Sites: $((Get-Website).Name -join ', ')" }

$phys = [System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))
Ok "Site '$($site.Name)' physicalPath = $phys"
Ok "Bindings: $(($site.bindings.Collection | ForEach-Object { "$($_.protocol) $($_.bindingInformation)" }) -join ' | ')"

# Nested app folder often holds the real Django web.config
$candidates = @(
  (Join-Path $phys "web.config"),
  (Join-Path $phys "ServiceManager\web.config"),
  "C:\inetpub\wwwroot\ServiceManager\ServiceManager\web.config",
  "C:\inetpub\wwwroot\ServiceManager\web.config"
) | Select-Object -Unique

# Discover FastCGI scriptProcessor from IIS
$fastCgiRaw = & $appcmd list config -section:system.webServer/fastCgi 2>&1 | Out-String
$processors = @([regex]::Matches($fastCgiRaw, 'fullPath="([^"]+)"') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
$scriptProcessor = $null
foreach ($p in $processors) {
  if ($p -match 'python|wfastcgi' -or (Test-Path ($p -split '\|')[0])) {
    $scriptProcessor = $p
    break
  }
}

# Also search common Python + wfastcgi locations
if (-not $scriptProcessor) {
  $pythons = @(
    Get-ChildItem "C:\Python*","C:\Program Files\Python*","C:\Users\*\AppData\Local\Programs\Python\Python*" -Directory -EA SilentlyContinue |
      ForEach-Object { Join-Path $_.FullName "python.exe" } |
      Where-Object { Test-Path $_ }
  )
  foreach ($py in $pythons) {
    $wfast = Join-Path (Split-Path $py) "Lib\site-packages\wfastcgi.py"
    if (-not (Test-Path $wfast)) {
      $wfast = Get-ChildItem (Split-Path $py) -Recurse -Filter "wfastcgi.py" -EA SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
    }
    if ($wfast -and (Test-Path $wfast)) {
      $scriptProcessor = "$py|$wfast"
      break
    }
  }
}

# Try quarantine / backup for a known-good processor string
if (-not $scriptProcessor) {
  foreach ($dir in @($phys, (Split-Path $phys -Parent), "C:\inetpub\wwwroot\ServiceManager")) {
    if (-not (Test-Path $dir)) { continue }
    foreach ($f in @(Get-ChildItem $dir -Recurse -File -Filter "web.config*" -EA SilentlyContinue | Sort-Object LastWriteTime -Descending)) {
      try {
        $t = [IO.File]::ReadAllText($f.FullName)
        $m = [regex]::Match($t, 'scriptProcessor="([^"]+)"')
        if ($m.Success -and $m.Groups[1].Value -match 'python|wfastcgi') {
          $scriptProcessor = $m.Groups[1].Value
          Ok "Found scriptProcessor in backup: $($f.FullName)"
          break
        }
      } catch { }
    }
    if ($scriptProcessor) { break }
  }
}

if ($scriptProcessor) {
  Ok "Using FastCGI scriptProcessor: $scriptProcessor"
  # Ensure registered at machine level
  $exe = ($scriptProcessor -split '\|')[0]
  if (Test-Path $exe) {
    & $appcmd set config -section:system.webServer/fastCgi "/+[fullPath='$scriptProcessor']" /commit:apphost 2>&1 | Out-Null
  }
} else {
  Warn "Could not auto-detect Python/wfastcgi - writing minimal config without handler (may need manual FastCGI)"
}

# Resolve WSGI / Django settings env if present on site
$djangoSettings = "ServiceManager.settings"
$pythonPath = $phys
$wsgiDir = $phys
foreach ($probe in @(
  (Join-Path $phys "ServiceManager"),
  $phys,
  "C:\NewProject\ServiceManager\ServiceManager",
  "C:\inetpub\wwwroot\ServiceManager\ServiceManager"
)) {
  if (Test-Path (Join-Path $probe "wsgi.py")) { $wsgiDir = $probe; $pythonPath = Split-Path $probe -Parent; break }
  if (Test-Path (Join-Path $probe "ServiceManager\wsgi.py")) {
    $wsgiDir = Join-Path $probe "ServiceManager"
    $pythonPath = $probe
    break
  }
}

# Target web.config at site physical path (do NOT nest another ServiceManager folder)
$target = Join-Path $phys "web.config"
# If phys is parent and nested app exists, prefer nested
$nestedCandidate = Join-Path $phys "ServiceManager\web.config"
if ((Split-Path $phys -Leaf) -ne "ServiceManager" -and (Test-Path (Split-Path $nestedCandidate -Parent))) {
  $target = $nestedCandidate
}
# Classic ops path when site points one level higher
$classic = "C:\inetpub\wwwroot\ServiceManager\ServiceManager\web.config"
if ((Test-Path (Split-Path $classic -Parent)) -and -not (Test-Path $target)) {
  $target = $classic
}

Ok "Will write: $target"

if (Test-Path $target) {
  $bak = "$target.BAK-SM500-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
  Copy-Item $target $bak -Force
  Ok "Backup: $bak"
}

# Parent empty (never put rewrite/handlers there if nested is the app)
$parent = "C:\inetpub\wwwroot\ServiceManager\web.config"
if (Test-Path (Split-Path $parent -Parent)) {
  Write-Utf8NoBom $parent @"
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
  </system.webServer>
</configuration>
"@
  Ok "Parent emptied: $parent"
}

# Build nested config — NO rewrite, UTF-8, no utf-16
if ($scriptProcessor) {
  # Escape for XML
  $spXml = [System.Security.SecurityElement]::Escape($scriptProcessor)
  $pyPathXml = [System.Security.SecurityElement]::Escape($pythonPath)
  $xml = @"
<?xml version="1.0" encoding="utf-8"?>
<!-- ICS-FIX-SM-500 -->
<configuration>
  <appSettings>
    <add key="WSGI_HANDLER" value="django.core.wsgi.get_wsgi_application()" />
    <add key="PYTHONPATH" value="$pyPathXml" />
    <add key="DJANGO_SETTINGS_MODULE" value="$djangoSettings" />
  </appSettings>
  <system.webServer>
    <handlers>
      <clear />
      <add name="PythonFastCGI"
           path="*"
           verb="*"
           modules="FastCgiModule"
           scriptProcessor="$spXml"
           resourceType="Unspecified"
           requireAccess="Script" />
    </handlers>
    <security>
      <requestFiltering>
        <requestLimits maxAllowedContentLength="104857600" />
      </requestFiltering>
    </security>
  </system.webServer>
</configuration>
"@
} else {
  # Last resort: empty valid config so 500.19 goes away; site may need FastCGI added manually
  $xml = @"
<?xml version="1.0" encoding="utf-8"?>
<!-- ICS-FIX-SM-500-EMPTY -->
<configuration>
  <system.webServer>
  </system.webServer>
</configuration>
"@
  Warn "Wrote EMPTY valid web.config - if Django still 404/500, install/register wfastcgi and re-run"
}

Write-Utf8NoBom $target $xml
# Verify parse
try {
  $null = [xml](Get-Content -LiteralPath $target -Raw)
  Ok "web.config is valid XML (UTF-8)"
} catch {
  throw "Wrote invalid XML: $($_.Exception.Message)"
}

# Reject utf-16 accidentally
$bytes = [IO.File]::ReadAllBytes($target)
if ($bytes.Length -ge 2 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xFE) {
  throw "FATAL: web.config is UTF-16 LE - IIS 500.19"
}
Ok "Encoding check OK (not UTF-16 BOM)"

try { Restart-WebAppPool -Name ([string]$site.applicationPool) -EA SilentlyContinue } catch { }
Start-Sleep -Seconds 2

function Probe([string]$Url) {
  try {
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 10000
    $req.AllowAutoRedirect = $false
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

Say ""
Say "=== Probes ==="
foreach ($u in @(
  "http://127.0.0.1:${MCatalogPort}/app/login/",
  "http://127.0.0.1:${MCatalogPort}/app/services/",
  "http://127.0.0.1/app/login/",
  "http://infra-ics01/app/services/"
)) {
  $c = Probe $u
  if ($c -eq 500) { Fail "$u -> 500 (still broken)" }
  elseif ($c -gt 0) { Ok "$u -> $c" }
  else { Warn "$u -> no connect" }
}

Say ""
Say "In SERVER Chrome open:"
Say "  http://infra-ics01/app/services/"
Say "  http://infra-ics01/app/login/?next=/reports/browse"
Say "Must NOT show 500.19 / Config File ServiceManager\web.config"
Say "Done."
