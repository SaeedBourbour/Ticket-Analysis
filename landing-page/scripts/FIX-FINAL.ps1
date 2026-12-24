# Thin wrapper -> FIX-NOW.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [int]$BackendPort = 8000,
  [int]$PortalPort = 0
)
$here = Split-Path -Parent $PSCommandPath
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "FIX-NOW.ps1") -SiteName $SiteName -Hosts $Hosts -PortalPort $PortalPort
exit $LASTEXITCODE
