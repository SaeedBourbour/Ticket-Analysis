# Start Django Waitress on 127.0.0.1:8090 for IIS /app proxy.
# Ops SQL default: 10.19.159.82

$ErrorActionPreference = "Stop"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not (Test-Path (Join-Path $root "serve.py"))) {
    $root = Split-Path $PSScriptRoot -Parent
}
if (-not (Test-Path (Join-Path $root "serve.py"))) {
    $root = $PSScriptRoot
    while ($root -and -not (Test-Path (Join-Path $root "serve.py"))) {
        $root = Split-Path $root -Parent
    }
}
Set-Location $root

Remove-Item Env:ALLOW_PORT_8081 -ErrorAction SilentlyContinue
$env:HOST = "127.0.0.1"
$env:PORT = "8090"
$env:PORT_AUTO = "0"
$env:PYTHONIOENCODING = "utf-8"

# Local PC (DESKTOP-*): leave DB_* unset → settings.py defaults (DESKTOP-863HT1C / sa).
# Ops servers: default to 10.19.159.82 unless DB_HOST already set.
$computer = [string]$env:COMPUTERNAME
$isLocalPc = $computer -match '(?i)^DESKTOP-'
if (-not $env:DB_HOST) {
    if (-not $isLocalPc) {
        $env:DB_HOST = "10.19.159.82"
    }
}
if ($env:DB_HOST) {
    if (-not $env:MAGICDATA_DB_HOST) { $env:MAGICDATA_DB_HOST = $env:DB_HOST }
    if (-not $env:SDM_MOJ_DB_HOST) { $env:SDM_MOJ_DB_HOST = $env:DB_HOST }
}

$dbShown = if ($env:DB_HOST) { $env:DB_HOST } else { "(settings.py default)" }
Write-Host "================================================"
Write-Host "  Django backend  127.0.0.1:8090"
Write-Host "  DB_HOST         $dbShown"
Write-Host "  Public URL      http://<host>/app/services/"
Write-Host "================================================"
Write-Host ""
Write-Host "Keep this window open."
Write-Host "Smoke: http://127.0.0.1:8090/app/services/"
Write-Host ""

python .\serve.py