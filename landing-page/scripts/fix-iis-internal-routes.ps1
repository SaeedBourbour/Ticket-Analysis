# DEPRECATED wrapper - catch-all proxy breaks Power BI / other apps.
# Forwards to REPAIR-ALL.ps1
param(
  [string]$SiteName = "Default Web Site",
  [string]$WebConfigPath = "",
  [int]$BackendPort = 0,
  [string]$PublicHosts = "ics-reports.mci.ir,infra-ics01",
  [string]$BackendHost = "127.0.0.1"
)

Write-Host "NOTE: fix-iis-internal-routes.ps1 is deprecated."
Write-Host "      Redirecting to REPAIR-ALL.ps1 ..."
Write-Host ""

$here = Split-Path -Parent $PSCommandPath
$target = Join-Path $here "REPAIR-ALL.ps1"
if (-not (Test-Path $target)) { throw "REPAIR-ALL.ps1 not found next to this script" }

& powershell -NoProfile -ExecutionPolicy Bypass -File $target `
  -SiteName $SiteName `
  -BackendPort $BackendPort `
  -Hosts $PublicHosts
exit $LASTEXITCODE
