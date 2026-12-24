# Wrapper: run the one-shot repair.
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\fix-landing-desktop-access.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$Hosts = "ics-reports.mci.ir,infra-ics01",
  [int]$BackendPort = 8000,
  [string]$BackendHost = "127.0.0.1"
)

$here = Split-Path -Parent $PSCommandPath
$repair = Join-Path $here "REPAIR-ALL.ps1"
if (-not (Test-Path $repair)) { throw "REPAIR-ALL.ps1 not found next to this script" }

Write-Host "Redirecting to REPAIR-ALL.ps1 ..."
& powershell -NoProfile -ExecutionPolicy Bypass -File $repair `
  -SiteName $SiteName `
  -Hosts $Hosts `
  -BackendPort $BackendPort
exit $LASTEXITCODE
