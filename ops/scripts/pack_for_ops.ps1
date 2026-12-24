# Build a transfer ZIP for ops (Django + landing-page source + IIS configs).
# Does NOT include node_modules / .next / venv.
# Run:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\pack_for_ops.ps1

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$stamp = Get-Date -Format "yyyyMMdd"
$outDir = Join-Path $repo "offline_packages\publish_ops_transfer_$stamp"
$zip = "$outDir.zip"

if (Test-Path $outDir) { Remove-Item $outDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$excludeDirs = @(
  "node_modules", ".next", ".next-standalone", "offline-package", "offline-package.tmp",
  "installer-cache", "__pycache__", ".git", "WF", "venv", "ENV", "env",
  "offline_packages"
)

function Should-SkipDir([string]$name) {
    return $excludeDirs -contains $name
}

function Copy-Filtered([string]$from, [string]$to) {
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    Get-ChildItem $from -Force | ForEach-Object {
        if ($_.PSIsContainer) {
            if (Should-SkipDir $_.Name) { return }
            Copy-Filtered $_.FullName (Join-Path $to $_.Name)
        } else {
            if ($_.Extension -in @(".pyc", ".zip") -and $_.Name -notmatch "^publish_") { return }
            if ($_.Name -eq ".env") { return }
            Copy-Item $_.FullName (Join-Path $to $_.Name) -Force
        }
    }
}

Write-Host "Packing from $repo ..." -ForegroundColor Cyan
Copy-Filtered $repo $outDir
Copy-Item (Join-Path $repo "ops\OPS_TRANSFER_TO_SERVER_FA.txt") (Join-Path $outDir "READ_ME_FIRST_FA.txt") -Force

if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $outDir "*") -DestinationPath $zip -Force
Write-Host ""
Write-Host "ZIP ready:" -ForegroundColor Green
Write-Host "  $zip"
Write-Host ""
Write-Host "On server extract to:" -ForegroundColor Yellow
Write-Host "  C:\NewProject\ServiceManager\ServiceManager\"
Write-Host "Then follow READ_ME_FIRST_FA.txt"
