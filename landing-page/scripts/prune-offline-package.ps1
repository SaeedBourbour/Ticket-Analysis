# Prune the offline package for smaller transfer size, then build a ZIP.
param(
  [string]$PackageDir = (Join-Path $PSScriptRoot "..\offline-package"),
  [string]$ZipPath = (Join-Path $PSScriptRoot "..\ICS-Portal-Offline.zip")
)

$ErrorActionPreference = "Stop"
$PackageDir = (Resolve-Path $PackageDir).Path
$app = Join-Path $PackageDir "payload\app"
$vendor = Join-Path $PackageDir "installer\vendor"

function SizeMB($path) {
  if (-not (Test-Path $path)) { return 0 }
  [math]::Round(((Get-ChildItem $path -Recurse -File -EA SilentlyContinue | Measure-Object Length -Sum).Sum) / 1MB, 1)
}

Write-Host "Before prune: $(SizeMB $PackageDir) MB"

# --- Prisma: keep one Windows query engine, drop caches and unused DB engines ---
$prismaClient = Join-Path $app "node_modules\.prisma\client"
if (Test-Path $prismaClient) {
  Get-ChildItem $prismaClient -File | Where-Object {
    $_.Name -like "*.tmp*" -or
    $_.Name -like "*query_engine*" -and $_.Name -notmatch "windows"
  } | Remove-Item -Force -EA SilentlyContinue
  $engines = @(Get-ChildItem $prismaClient -Filter "query_engine*.node" -File)
  if ($engines.Count -gt 1) {
    $engines | Select-Object -Skip 1 | Remove-Item -Force
  }
}

$prismaEngines = Join-Path $app "node_modules\@prisma\engines"
if (Test-Path $prismaEngines) {
  $cache = Join-Path $prismaEngines "node_modules"
  if (Test-Path $cache) { Remove-Item $cache -Recurse -Force -EA SilentlyContinue }
  Get-ChildItem $prismaEngines -File | Where-Object {
    $_.Name -like "schema-engine*" -or
    ($_.Name -like "query_engine*" -and $_.Name -notmatch "windows")
  } | Remove-Item -Force -EA SilentlyContinue
}

$prismaClientPkg = Join-Path $app "node_modules\@prisma\client"
if (Test-Path $prismaClientPkg) {
  Get-ChildItem (Join-Path $prismaClientPkg "runtime") -File -EA SilentlyContinue | Where-Object {
    $_.Name -match "query_engine_bg\.(cockroachdb|postgresql|mysql|sqlite|sqlserver)" -and
    $_.Name -notmatch "sqlserver"
  } | Remove-Item -Force -EA SilentlyContinue
  # keep only sqlserver wasm helpers
  Get-ChildItem (Join-Path $prismaClientPkg "runtime") -File -EA SilentlyContinue | Where-Object {
    $_.Name -match "query_engine_bg\.(cockroachdb|postgresql|mysql|sqlite)\."
  } | Remove-Item -Force -EA SilentlyContinue
}

# --- Drop packages never needed at runtime for this portal ---
foreach ($name in @(
  "typescript", "@types", "sharp", "@img", "eslint", "prettier",
  "webpack", "terser", "sass", "less", "stylus"
)) {
  $p = Join-Path $app "node_modules\$name"
  if (Test-Path $p) { Remove-Item $p -Recurse -Force -EA SilentlyContinue }
}
# nested sharp under next if any
Get-ChildItem (Join-Path $app "node_modules") -Directory -Filter "sharp*" -Recurse -Depth 2 -EA SilentlyContinue |
  Remove-Item -Recurse -Force -EA SilentlyContinue
Get-ChildItem (Join-Path $app "node_modules") -Directory -Filter "@img" -EA SilentlyContinue |
  Remove-Item -Recurse -Force -EA SilentlyContinue

# --- Source maps and docs ---
Get-ChildItem $PackageDir -Recurse -Include *.map,*.md,*.ts,*.tsx,LICENSE,CHANGELOG*,README* -File -EA SilentlyContinue |
  Where-Object { $_.FullName -match "node_modules|vendor" } |
  Remove-Item -Force -EA SilentlyContinue

# --- Installer vendor: keep mssql/tedious deps (@azure, @js-joda are required at load time) ---
if (Test-Path $vendor) {
  Get-ChildItem (Join-Path $vendor "node_modules") -Recurse -Include *.map -File -EA SilentlyContinue |
    Remove-Item -Force -EA SilentlyContinue
}

# --- Next junk ---
foreach ($junk in @(".env", ".env.local", "README.md", "package-lock.json")) {
  $p = Join-Path $app $junk
  if (Test-Path $p) { Remove-Item $p -Force -EA SilentlyContinue }
}

$after = SizeMB $PackageDir
Write-Host "After prune: $after MB"

if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
Write-Host "Creating ZIP for transfer..."
Compress-Archive -Path (Join-Path $PackageDir "*") -DestinationPath $ZipPath -CompressionLevel Optimal
$zipMb = [math]::Round((Get-Item $ZipPath).Length / 1MB, 1)
Write-Host "ZIP ready: $ZipPath ($zipMb MB)"
Write-Host "Copy the ZIP to the server, extract, then run Start-Installer.bat as Administrator."
