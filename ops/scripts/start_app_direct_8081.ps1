# Alternative: Waitress owns public :8081 (no IIS proxy on 8081).
# Use ONLY if kill_port_8081.ps1 freed the port from IIS.

$ErrorActionPreference = "Stop"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not (Test-Path (Join-Path $root "serve.py"))) {
    $root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
Set-Location $root

& (Join-Path $root "kill_port_8081.ps1")
if ($LASTEXITCODE -ne 0) {
    Write-Host "Cannot bind 8081. Prefer start_app_backend.ps1 + IIS proxy instead." -ForegroundColor Red
    exit 1
}

$env:HOST = "0.0.0.0"
$env:PORT = "8081"
$env:ALLOW_PORT_8081 = "1"
$env:PORT_AUTO = "0"

Write-Host "Starting mcatalog directly on 0.0.0.0:8081 ..." -ForegroundColor Green
python .\serve.py