# Copy bundled middleware (login-only rate limit) into installed ICSPortal app.
# Run from FINAL-ALL.ps1 or alone after updating portal-patch\middleware.js from a fresh npm run build.
param(
  [string]$PortalDir = ""
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $PSCommandPath
$patch = Join-Path $here "portal-patch\middleware.js"
if (-not (Test-Path $patch)) {
  Write-Host "WARN  No portal-patch\middleware.js - skip portal middleware sync"
  exit 0
}

if (-not $PortalDir) {
  $marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
  if (Test-Path $marker) {
    try {
      $m = Get-Content $marker -Raw | ConvertFrom-Json
      if ($m.appPath) { $PortalDir = $m.appPath }
      if ($m.installPath) { $PortalDir = Join-Path $m.installPath "app" }
    } catch { }
  }
}
if (-not $PortalDir) {
  foreach ($c in @("C:\Program Files\ICS\Portal\app", "C:\ICS\Portal\app", "D:\ICS\Portal\app")) {
    if (Test-Path (Join-Path $c "server.js")) { $PortalDir = $c; break }
  }
}
if (-not $PortalDir -or -not (Test-Path $PortalDir)) {
  Write-Host "WARN  Portal app directory not found - skip middleware sync"
  exit 0
}

$targets = @(
  (Join-Path $PortalDir "server\src\middleware.js"),
  (Join-Path $PortalDir ".next\server\src\middleware.js")
)
$updated = $false
foreach ($t in $targets) {
  $dir = Split-Path $t -Parent
  if (-not (Test-Path $dir)) { continue }
  Copy-Item $patch $t -Force
  Write-Host "OK    Updated $t"
  $updated = $true
}
if (-not $updated) {
  Write-Host "WARN  No middleware.js target under $PortalDir"
  exit 0
}

$svc = Get-Service -Name "ICSPortal" -EA SilentlyContinue
if ($svc) {
  Restart-Service $svc.Name -Force
  Write-Host "OK    Restarted ICSPortal"
}
Write-Host "Done."
