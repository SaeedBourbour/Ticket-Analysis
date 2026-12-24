# LEGACY alias — prefer ops\scripts\start_app_backend.ps1
# This starts INTERNAL Waitress on 8090. Public clients use IIS :8081 -> 8090.
# If you open :8081 without the IIS proxy, you get HTTP 502.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "NOTE: Public URL is http://<host>:8081/app/services/ (IIS proxy)." -ForegroundColor Yellow
Write-Host "      This process listens on 127.0.0.1:8090 only." -ForegroundColor Yellow
Write-Host ""
& "$PSScriptRoot\ops\scripts\start_app_backend.ps1"