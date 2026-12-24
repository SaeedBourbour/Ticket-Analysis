# Fix ERR_TOO_MANY_REDIRECTS on http://infra-ics01
# Causes:
#   1) Stale portal_session JWT -> middleware / <-> /login bounce
#   2) X-Forwarded-Proto forced to https while browsing http://
#   3) COOKIE_SECURE=true in production on plain HTTP
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-REDIRECT-LOOP.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$LocalHost = "infra-ics01"
)

$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $PSCommandPath
Import-Module WebAdministration -ErrorAction SilentlyContinue

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Say([string]$m) { Write-Host $m }

Say "========== FIX-REDIRECT-LOOP =========="

# 1) Re-apply IIS proxy with ProtoMap (http/https matches real connection)
$fixNow = Join-Path $here "FIX-NOW.ps1"
if (Test-Path $fixNow) {
  Say "Re-writing wwwroot web.config (ProtoMap)..."
  & powershell -NoProfile -ExecutionPolicy Bypass -File $fixNow -SiteName $SiteName -Hosts "ics-reports.mci.ir,$LocalHost"
} else {
  Warn "FIX-NOW.ps1 missing"
}

# 2) Portal env: force non-Secure cookies + HTTP APP_URL
$roots = @()
$marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
if (Test-Path $marker) {
  try {
    $m = Get-Content $marker -Raw | ConvertFrom-Json
    foreach ($p in @($m.installPath, $m.path, $m.appPath)) { if ($p) { $roots += $p } }
  } catch { }
}
$roots += @("C:\Program Files\ICS\Portal", "C:\ICS\Portal", "D:\ICS\Portal", "C:\Program Files\ICS\Portal\app")
$roots = @($roots | Select-Object -Unique)

foreach ($root in $roots) {
  foreach ($rel in @(".env", ".env.production", "app\.env", "app\.env.production")) {
    $envFile = Join-Path $root ($rel -replace '\\', [IO.Path]::DirectorySeparatorChar)
    if (-not (Test-Path $envFile)) { continue }
    $lines = @(Get-Content $envFile -EA SilentlyContinue)
    $lines = @($lines | Where-Object {
      $_ -notmatch '^\s*(COOKIE_SECURE|APP_URL|TRUST_PROXY)\s*='
    })
    $lines += "TRUST_PROXY=true"
    $lines += "COOKIE_SECURE=false"
    $lines += "APP_URL=http://$LocalHost"
    Set-Content -Path $envFile -Value $lines -Encoding UTF8
    Ok "Env fixed: $envFile (COOKIE_SECURE=false, APP_URL=http://$LocalHost)"
  }
}

# 3) Deploy middleware without /login <-> / bounce
$kill = Join-Path $here "KILL-429.ps1"
$sync = Join-Path $here "SYNC-PORTAL-MIDDLEWARE.ps1"
if (Test-Path $sync) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $sync
} elseif (Test-Path $kill) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $kill
}

# 4) Remove IIS HTTP->HTTPS redirect rules if any (origin must stay HTTP-friendly)
try {
  $site = Get-Website -Name $SiteName -EA Stop
  $phys = [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables([string]$site.PhysicalPath))
  $wc = Join-Path $phys "web.config"
  if (Test-Path $wc) {
    $raw = Get-Content $wc -Raw
    if ($raw -match 'redirectType="Permanent"|HTTP to HTTPS|http.*https.*redirect') {
      Warn "web.config may still contain an HTTP->HTTPS redirect rule - check manually"
    } else {
      Ok "No obvious HTTP->HTTPS redirect in wwwroot web.config"
    }
  }
} catch { }

# 5) Restart portal + recycle pool
$svc = Get-Service -Name "ICSPortal" -EA SilentlyContinue
if ($svc) {
  Restart-Service $svc.Name -Force -EA SilentlyContinue
  Start-Sleep -Seconds 3
  Ok "Restarted ICSPortal"
}
try {
  $site = Get-Website -Name $SiteName
  Restart-WebAppPool -Name ([string]$site.applicationPool) -EA SilentlyContinue
  Ok "Recycled app pool"
} catch { }

Say ""
Say "=== YOU MUST DO IN CHROME (server) ===" -ForegroundColor Yellow
Say "1) Close ALL tabs for infra-ics01 / localhost / ics-reports"
Say "2) Chrome Settings -> Privacy -> Clear browsing data -> Cookies (or use Incognito)"
Say "3) Open ONLY:  http://$LocalHost/login"
Say "   (use http, not https, until corporate cert is installed)"
Say ""
Say "If still looping, run Incognito and send:"
Say "  curl.exe -I -L --max-redirs 5 http://$LocalHost/login"
Say "Done."
