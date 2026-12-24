# Compatibility wrapper -> FIX-NOW.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [int]$BackendPort = 8000,
  [int]$PortalPort = 0
)
$here = Split-Path -Parent $PSCommandPath
$target = Join-Path $here "FIX-NOW.ps1"
if (-not (Test-Path $target)) { throw "FIX-NOW.ps1 missing" }
Write-Host "Redirecting to FIX-NOW.ps1 ..."
& powershell -NoProfile -ExecutionPolicy Bypass -File $target -SiteName $SiteName -PortalPort $PortalPort
exit $LASTEXITCODE
