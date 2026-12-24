$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$cache = Join-Path $root "installer-cache"
$stage = Join-Path $root "offline-package.tmp"
$final = Join-Path $root "offline-package"
New-Item -ItemType Directory -Force -Path $cache | Out-Null
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

function Get-File($url, $name) {
  $dest = Join-Path $cache $name
  if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt 100000)) {
    Write-Host "cached $name"
    return $dest
  }
  Write-Host "downloading $name"
  & curl.exe --ipv4 -L --fail --retry 3 --retry-delay 2 -o $dest $url
  if ($LASTEXITCODE -ne 0) { throw "Download failed: $url" }
  return $dest
}

Write-Host "Resolving Node.js LTS"
$index = Invoke-RestMethod -Uri "https://nodejs.org/dist/index.json"
$lts = $index | Where-Object { $_.lts -ne $false } | Select-Object -First 1
if (-not $lts) { throw "Could not resolve a Node.js LTS release" }
$nodeVersion = [string]$lts.version
$nodeZip = Get-File "https://nodejs.org/dist/$nodeVersion/node-$nodeVersion-win-x64.zip" "node-$nodeVersion-win-x64.zip"
$nodeExtract = Join-Path $cache "node-$nodeVersion-win-x64"
if (-not (Test-Path (Join-Path $nodeExtract "node.exe"))) {
  if (Test-Path $nodeExtract) { Remove-Item $nodeExtract -Recurse -Force }
  New-Item -ItemType Directory -Force -Path $nodeExtract | Out-Null
  & tar.exe -xf $nodeZip -C $cache
}

Get-File "https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe" "WinSW-x64.exe" | Out-Null
Get-File "https://aka.ms/vs/17/release/vc_redist.x64.exe" "vc_redist.x64.exe" | Out-Null
Get-File "https://download.microsoft.com/download/1/2/8/128E2E22-C1B9-44A4-BE2A-5859ED1D4592/rewrite_amd64_en-US.msi" "rewrite_amd64_en-US.msi" | Out-Null
Get-File "https://download.microsoft.com/download/E/9/8/E9849D6A-020E-47E4-9FD0-A023E99B54EB/requestRouter_amd64.msi" "requestRouter_amd64.msi" | Out-Null

Write-Host "Building the portal (ops-safe: no Next /app rewrite; IIS owns :80 and /app -> :8081)"
$env:NEXT_DIST_DIR = ".next-standalone"
$env:NODE_OPTIONS = "--max-old-space-size=4096"
# Ops: IIS ARR proxies /app to MCatalog :8081. Do not bake localhost:8090 rewrites into the standalone build.
$env:MCATALOG_REWRITE = "0"
Remove-Item Env:MCATALOG_ORIGIN -ErrorAction SilentlyContinue
Remove-Item Env:LOCAL_MCATALOG_ORIGIN -ErrorAction SilentlyContinue
if (Test-Path (Join-Path $root ".next-standalone")) { Remove-Item (Join-Path $root ".next-standalone") -Recurse -Force }
& npm run build
if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }

$standaloneRoot = Join-Path $root ".next-standalone\standalone"
$server = Get-ChildItem $standaloneRoot -Filter server.js -Recurse -File |
  Where-Object { $_.FullName -notmatch "node_modules" } |
  Select-Object -First 1
if (-not $server) { throw "standalone server.js was not produced" }
$appSource = $server.DirectoryName
Write-Host "standalone app: $appSource"

$static = Join-Path $root ".next-standalone\static"
$staticDest = Join-Path $appSource ".next-standalone\static"
New-Item -ItemType Directory -Force -Path $staticDest | Out-Null
& robocopy $static $staticDest /E /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Failed to copy Next static files" }

$publicDest = Join-Path $appSource "public"
if (Test-Path $publicDest) { Remove-Item $publicDest -Recurse -Force }
& robocopy (Join-Path $root "public") $publicDest /E /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Failed to copy public assets" }

function Copy-Tree($from, $to) {
  New-Item -ItemType Directory -Force -Path $to | Out-Null
  & robocopy $from $to /E /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "Failed to copy $from" }
}

Remove-Item (Join-Path $appSource ".env") -Force -ErrorAction SilentlyContinue
if (Test-Path (Join-Path $appSource ".next")) { Remove-Item (Join-Path $appSource ".next") -Recurse -Force }
Copy-Tree (Join-Path $root "node_modules\.prisma") (Join-Path $appSource "node_modules\.prisma")
Copy-Tree (Join-Path $root "node_modules\@prisma") (Join-Path $appSource "node_modules\@prisma")
foreach ($pkg in @("ldapts", "asn1", "debug", "strict-event-emitter-types", "uuid", "whatwg-url", "tr46", "webidl-conversions", "punycode")) {
  $from = Join-Path $root "node_modules\$pkg"
  if (Test-Path $from) { Copy-Tree $from (Join-Path $appSource "node_modules\$pkg") }
}

& node (Join-Path $root "scripts\verify-standalone.cjs") $appSource
if ($LASTEXITCODE -ne 0) { throw "Standalone verification failed" }

$payloadApp = Join-Path $stage "payload\app"
Copy-Tree $appSource $payloadApp

$sqlDir = Join-Path $stage "payload\sql"
New-Item -ItemType Directory -Force -Path $sqlDir | Out-Null
Write-Host "Generating SQL Server table script"
& npx prisma migrate diff --from-empty --to-schema-datamodel prisma/schema.prisma --script | Set-Content (Join-Path $sqlDir "init.sql") -Encoding UTF8
if ($LASTEXITCODE -ne 0) { throw "Could not generate the SQL Server script" }
$vendor = Join-Path $root "installer\vendor"
if (-not (Test-Path (Join-Path $vendor "node_modules\mssql"))) {
  Write-Host "Installing offline SQL Server driver"
  New-Item -ItemType Directory -Force -Path $vendor | Out-Null
  & npm install mssql --omit=dev --prefix $vendor
  if ($LASTEXITCODE -ne 0) { throw "Could not install the SQL Server driver" }
}

$runtime = Join-Path $stage "runtime"
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
Copy-Item (Join-Path $nodeExtract "node.exe") (Join-Path $runtime "node.exe") -Force

$prereqs = Join-Path $stage "prereqs"
New-Item -ItemType Directory -Force -Path $prereqs | Out-Null
foreach ($name in @("WinSW-x64.exe", "vc_redist.x64.exe", "rewrite_amd64_en-US.msi", "requestRouter_amd64.msi")) {
  Copy-Item (Join-Path $cache $name) (Join-Path $prereqs $name) -Force
}

Copy-Tree (Join-Path $root "installer") (Join-Path $stage "installer")
$fontDir = Join-Path $stage "installer\public\fonts"
New-Item -ItemType Directory -Force -Path $fontDir | Out-Null
Copy-Item (Join-Path $root "public\fonts\IRANSans-web.woff") (Join-Path $fontDir "IRANSans-web.woff") -Force
Copy-Item (Join-Path $root "public\logo-white.png") (Join-Path $stage "installer\public\logo.png") -Force
Copy-Item (Join-Path $root "installer\README.txt") (Join-Path $stage "README.txt") -Force
# Safe ops update helpers (do NOT re-run full installer for app-only updates)
Copy-Item (Join-Path $root "scripts\UPDATE-PORTAL-INPLACE.ps1") (Join-Path $stage "UPDATE-PORTAL-INPLACE.ps1") -Force
Copy-Item (Join-Path $root "scripts\UPDATE-PORTAL-URLS.ps1") (Join-Path $stage "UPDATE-PORTAL-URLS.ps1") -Force
Copy-Item (Join-Path $root "scripts\NETWORK-FIX.ps1") (Join-Path $stage "NETWORK-FIX.ps1") -Force
$safeGuide = Join-Path $root "..\ops\OPS_LANDING_SAFE_UPDATE_FA.txt"
if (Test-Path $safeGuide) {
  Copy-Item $safeGuide (Join-Path $stage "OPS_LANDING_SAFE_UPDATE_FA.txt") -Force
}

$pkg = Get-Content (Join-Path $root "package.json") -Raw | ConvertFrom-Json
@{
  appVersion = [string]$pkg.version
  nodeVersion = $nodeVersion
  builtAt = (Get-Date).ToString("o")
} | ConvertTo-Json | Set-Content (Join-Path $stage "payload\manifest.json") -Encoding UTF8

@'
@echo off
setlocal
cd /d "%~dp0"
net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Administrator permission is required.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
if not exist "%~dp0runtime\node.exe" (
  echo The offline Node.js runtime is missing.
  pause
  exit /b 1
)
"%~dp0runtime\node.exe" "%~dp0installer\server.js"
if not "%errorlevel%"=="0" pause
'@ | Set-Content (Join-Path $stage "Start-Installer.bat") -Encoding ASCII

if (Test-Path $final) { Remove-Item $final -Recurse -Force }
New-Item -ItemType Directory -Force -Path $final | Out-Null
& robocopy $stage $final /E /COPY:DAT /R:1 /W:1 /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Could not publish the offline package" }
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "Pruning package size and creating transfer ZIP"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "scripts\prune-offline-package.ps1") -PackageDir $final -ZipPath (Join-Path $root "ICS-Portal-Offline.zip")
if ($LASTEXITCODE -ne 0) { throw "Prune/ZIP step failed" }

Write-Host ""
Write-Host "Offline package is ready: $final"
Write-Host "Transfer ZIP: $(Join-Path $root 'ICS-Portal-Offline.zip')"
Write-Host "Copy the ZIP to the server, extract it, then run Start-Installer.bat as Administrator."
