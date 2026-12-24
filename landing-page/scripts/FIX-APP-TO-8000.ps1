# Thin wrapper -> FIX-NOW.ps1
param(
  [string]$SiteName = "Default Web Site",
  [int]$BackendPort = 8000,
  [int]$PortalPort = 0
)
$here = Split-Path -Parent $PSCommandPath
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "FIX-NOW.ps1") -SiteName $SiteName -PortalPort $PortalPort
exit $LASTEXITCODE
