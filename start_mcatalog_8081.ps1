# Start mcatalog on port 8081 only. Run as Administrator.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Freeing port 8081 if needed..." -ForegroundColor Cyan
& "$PSScriptRoot\kill_port_8081.ps1"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Port 8081 still has a LISTENER. Fix that, then retry." -ForegroundColor Red
    exit 1
}

$env:HOST = "0.0.0.0"
$env:PORT = "8081"
$env:ALLOW_PORT_8081 = "1"
$env:PORT_AUTO = "0"

Write-Host "Starting mcatalog on 0.0.0.0:8081 ..." -ForegroundColor Green
python .\serve.py