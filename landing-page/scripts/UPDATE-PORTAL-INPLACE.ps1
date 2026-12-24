# Safe in-place update of ICS Portal (Landing) WITHOUT changing ports / IIS.
#
# Use this on ops instead of re-running Start-Installer.bat when you only need
# a new app build (titles, accounts UI, bugfixes).
#
# What it DOES:
#   - stops ICSPortal
#   - backs up current app
#   - copies new payload\app over the install (keeps .env)
#   - starts ICSPortal
#   - smoke-tests internal PORTAL_PORT and http://127.0.0.1/login
#
# What it does NOT do:
#   - touch IIS site bindings / web.config
#   - change PORTAL_PORT / PORTAL_BIND / DATABASE_URL / SESSION_SECRET
#   - reinstall WinSW / pick a new random port
#
# Run as Administrator on the ops server:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\UPDATE-PORTAL-INPLACE.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\UPDATE-PORTAL-INPLACE.ps1 -PackageRoot D:\path\to\offline-package
#
param(
  [string]$PackageRoot = "",
  [string]$InstallDir = "",
  [switch]$SkipSmoke
)

$ErrorActionPreference = "Stop"

function Say([string]$m) { Write-Host $m }
function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red; throw $m }

function Assert-Admin {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  $p = New-Object Security.Principal.WindowsPrincipal($id)
  if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail "Run this script as Administrator."
  }
}

function Resolve-PackageRoot([string]$hint) {
  $candidates = @()
  if ($hint) { $candidates += $hint }
  $candidates += $PSScriptRoot
  $candidates += (Split-Path $PSScriptRoot -Parent)
  $candidates += (Join-Path (Split-Path $PSScriptRoot -Parent) "offline-package")
  $candidates += ".\offline-package"
  $candidates += ".\"
  foreach ($c in $candidates) {
    if (-not $c) { continue }
    try {
      $root = (Resolve-Path $c -ErrorAction Stop).Path
    } catch { continue }
    $app = Join-Path $root "payload\app"
    if (Test-Path (Join-Path $app "server.js")) { return $root }
    if (Test-Path (Join-Path $app "start.cjs")) { return $root }
    # Sometimes payload\app is nested under standalone folder contents
    $server = Get-ChildItem $app -Filter "server.js" -Recurse -File -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -notmatch "node_modules" } |
      Select-Object -First 1
    if ($server) { return $root }
  }
  Fail "Could not find offline package payload\app (server.js). Pass -PackageRoot."
}

function Resolve-InstallDir([string]$hint) {
  if ($hint -and (Test-Path $hint)) { return (Resolve-Path $hint).Path }
  $marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
  if (Test-Path $marker) {
    try {
      $m = Get-Content $marker -Raw | ConvertFrom-Json
      foreach ($p in @($m.installDir, $m.installPath, $m.path, $m.appPath)) {
        if ($p -and (Test-Path $p)) { return (Resolve-Path $p).Path }
        if ($p) {
          $parent = Split-Path $p -Parent
          if ($parent -and (Test-Path (Join-Path $parent "app"))) { return (Resolve-Path $parent).Path }
        }
      }
    } catch { }
  }
  foreach ($p in @("C:\ICS\Portal", "C:\Program Files\ICS\Portal", "D:\ICS\Portal")) {
    if (Test-Path (Join-Path $p "app")) { return $p }
  }
  Fail "Could not locate install dir (C:\ICS\Portal). Pass -InstallDir."
}

function Read-EnvMap([string]$envPath) {
  $map = @{}
  if (-not (Test-Path $envPath)) { return $map }
  foreach ($line in Get-Content $envPath) {
    if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
    $k, $v = $line.Split('=', 2)
    $map[$k.Trim()] = $v.Trim().Trim('"').Trim("'")
  }
  return $map
}

function Http-Ok([string]$url, [int]$timeoutMs = 8000) {
  try {
    $req = [System.Net.HttpWebRequest]::Create($url)
    $req.Timeout = $timeoutMs
    $req.AllowAutoRedirect = $false
    $resp = $req.GetResponse()
    $code = [int]$resp.StatusCode
    $resp.Close()
    return ($code -ge 200 -and $code -lt 400)
  } catch {
    if ($_.Exception -is [System.Net.WebException] -and $_.Exception.Response) {
      $code = [int]$_.Exception.Response.StatusCode
      $_.Exception.Response.Close()
      return ($code -ge 200 -and $code -lt 500)
    }
    return $false
  }
}

Assert-Admin
Say "========== UPDATE-PORTAL-INPLACE (ports/IIS untouched) =========="

$pkg = Resolve-PackageRoot $PackageRoot
$install = Resolve-InstallDir $InstallDir
$srcApp = Join-Path $pkg "payload\app"
$dstApp = Join-Path $install "app"
$envPath = Join-Path $dstApp ".env"
$winsw = Join-Path $install "service\ICSPortal.exe"

if (-not (Test-Path $srcApp)) { Fail "Missing $srcApp" }
if (-not (Test-Path $dstApp)) { Fail "Missing $dstApp" }
if (-not (Test-Path $envPath)) { Fail "Missing $envPath — refusing update (would lose port/DB config)." }
if (-not (Test-Path $winsw)) { Fail "Missing $winsw" }

$envMap = Read-EnvMap $envPath
$port = $envMap['PORTAL_PORT']
if (-not $port) { $port = $envMap['PORT'] }
if (-not $port) { $port = "3001" }
$bind = $envMap['PORTAL_BIND']
if (-not $bind) { $bind = "127.0.0.1" }

Ok "Package : $pkg"
Ok "Install : $install"
Ok "Keep .env PORTAL_BIND=$bind PORTAL_PORT=$port (unchanged)"

# Stop service
Say "Stopping ICSPortal..."
& $winsw stop | Out-Host
Start-Sleep -Seconds 2
Get-Service ICSPortal -ErrorAction SilentlyContinue | ForEach-Object {
  if ($_.Status -ne 'Stopped') {
    Stop-Service ICSPortal -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
  }
}

# Backup
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backup = Join-Path $install "app.bak-$stamp"
Say "Backup app -> $backup"
New-Item -ItemType Directory -Force -Path $backup | Out-Null
& robocopy $dstApp $backup /E /NFL /NDL /NJH /NJS /nc /ns /np /R:1 /W:1 | Out-Null
if ($LASTEXITCODE -ge 8) { Fail "Backup robocopy failed ($LASTEXITCODE)" }

# Preserve .env
$envBackup = Join-Path $env:TEMP "ics-portal-env-$stamp.env"
Copy-Item $envPath $envBackup -Force

Say "Copying new app files (excluding .env)..."
& robocopy $srcApp $dstApp /E /NFL /NDL /NJH /NJS /nc /ns /np /R:1 /W:1 /XF .env .env.local .env.production | Out-Null
if ($LASTEXITCODE -ge 8) { Fail "App robocopy failed ($LASTEXITCODE)" }

# Restore .env explicitly (in case source had one)
Copy-Item $envBackup $envPath -Force
Ok "Restored original .env"

# Ensure start.cjs exists (from package installer or keep previous)
$startSrc = Join-Path $pkg "installer\lib\start.cjs"
if ((Test-Path $startSrc) -and -not (Test-Path (Join-Path $dstApp "start.cjs"))) {
  Copy-Item $startSrc (Join-Path $dstApp "start.cjs") -Force
}

Say "Starting ICSPortal..."
& $winsw start | Out-Host
Start-Sleep -Seconds 3

if (-not $SkipSmoke) {
  $localLogin = "http://${bind}:${port}/login"
  if ($bind -eq "0.0.0.0") { $localLogin = "http://127.0.0.1:${port}/login" }
  Say "Smoke internal: $localLogin"
  $okLocal = $false
  for ($i = 0; $i -lt 20; $i++) {
    if (Http-Ok $localLogin) { $okLocal = $true; break }
    Start-Sleep -Seconds 2
  }
  if ($okLocal) { Ok "Internal login OK on PORTAL_PORT=$port" }
  else { Fail "App did not answer on $localLogin — check $install\logs" }

  Say "Smoke IIS front: http://127.0.0.1/login"
  if (Http-Ok "http://127.0.0.1/login") { Ok "IIS :80 -> portal still OK" }
  else { Warn "http://127.0.0.1/login failed — IIS proxy may need check (ports were NOT changed by this script)" }
}

Say ""
Ok "Update finished. Ports and IIS bindings were left as-is."
Say "Public check: https://ics-reports.mci.ir/login  (Ctrl+Shift+R)"
Say "Backup kept at: $backup"
