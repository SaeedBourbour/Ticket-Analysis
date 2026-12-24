# Start Landing Page locally on http://127.0.0.1:3001 and http://localhost:3001
# (binds 0.0.0.0 so both IPv4 names work on Windows)
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\start_landing_local.ps1
#
# Optional: -OpenBrowser

param(
    [switch]$OpenBrowser,
    [switch]$SkipDbSetup
)

$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$landing = Join-Path $repo "landing-page"
$legacy = "H:\LandingPage"

if (-not (Test-Path (Join-Path $landing "package.json"))) {
    throw "landing-page missing at $landing"
}

Write-Host "================================================" -ForegroundColor Cyan
Write-Host " Landing Page — local"
Write-Host " Folder: $landing"
Write-Host " URL:    http://127.0.0.1:3001/login"
Write-Host "         http://localhost:3001/login"
Write-Host " Demo:   mainadmin / (local admin password)"
Write-Host "================================================"
Write-Host ""
Write-Host "NOTE: Local Landing is on port 3001 — NOT port 80." -ForegroundColor Yellow
Write-Host "      http://localhost/  (no port) will fail unless IIS is on :80." -ForegroundColor Yellow
Write-Host ""

# Ensure .env (SQLite local)
$envFile = Join-Path $landing ".env"
if (-not (Test-Path $envFile)) {
    if (Test-Path (Join-Path $legacy ".env")) {
        Copy-Item (Join-Path $legacy ".env") $envFile -Force
        Write-Host "Copied .env from H:\LandingPage" -ForegroundColor Green
    } elseif (Test-Path (Join-Path $landing ".env.example")) {
        Copy-Item (Join-Path $landing ".env.example") $envFile -Force
        Write-Host "Created .env from .env.example — set AD_MOCK=true and SQLite DATABASE_URL" -ForegroundColor Yellow
    } else {
        throw ".env missing under $landing"
    }
}

# Force local SQLite + mock AD if ops SQL URL leaked in
$envText = Get-Content $envFile -Raw
if ($envText -match 'sqlserver://' -or $envText -notmatch 'AD_MOCK') {
    Write-Host "Normalizing .env for local SQLite + AD_MOCK..." -ForegroundColor Yellow
}
# Always ensure critical local keys (idempotent rewrite of known lines)
$lines = Get-Content $envFile
$map = @{}
foreach ($line in $lines) {
    if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
    $k, $v = $line.Split('=', 2)
    $map[$k.Trim()] = $v.Trim()
}
$map['DATABASE_URL'] = '"file:./dev.db"'
$map['AD_MOCK'] = '"true"'
$map['AD_MOCK_ADMIN_USER'] = '"mainadmin"'
$map['AD_MOCK_ADMIN_PASS'] = '"123@Abcx@M!n"'
$map['AD_MOCK_USER'] = '"user"'
$map['AD_MOCK_USER_PASS'] = '"User@123"'
if (-not $map.ContainsKey('SESSION_SECRET') -or [string]::IsNullOrWhiteSpace($map['SESSION_SECRET'].Trim('"'))) {
    $map['SESSION_SECRET'] = '"landing-page-dev-secret-key-change-in-production-32"'
}
$map['APP_URL'] = '"http://localhost:3001"'
$map['NEXT_PUBLIC_APP_NAME'] = '"Portal"'
$map['MCATALOG_ORIGIN'] = '"http://127.0.0.1:8090"'
$out = @()
foreach ($k in ($map.Keys | Sort-Object)) {
    $out += "$k=$($map[$k])"
}
Set-Content -Path $envFile -Value ($out -join "`r`n") -Encoding UTF8

# node_modules: junction to H:\LandingPage if missing
$nm = Join-Path $landing "node_modules"
if (-not (Test-Path (Join-Path $nm "next"))) {
    if (Test-Path (Join-Path $legacy "node_modules\next")) {
        Write-Host "Linking node_modules -> H:\LandingPage\node_modules" -ForegroundColor Yellow
        if (Test-Path $nm) { Remove-Item $nm -Force -Recurse -ErrorAction SilentlyContinue }
        cmd /c mklink /J "$nm" "$legacy\node_modules" | Out-Null
    } else {
        Write-Host "npm install (first run)..." -ForegroundColor Yellow
        Push-Location $landing
        npm install
        Pop-Location
    }
}

# SQLite DB
$db = Join-Path $landing "prisma\dev.db"
if (-not (Test-Path $db) -and (Test-Path (Join-Path $legacy "prisma\dev.db"))) {
    Copy-Item (Join-Path $legacy "prisma\dev.db") $db -Force
    Write-Host "Copied prisma\dev.db from H:\LandingPage" -ForegroundColor Green
}

Set-Location $landing
$env:MCATALOG_ORIGIN = "http://127.0.0.1:8090"
$env:MCATALOG_REWRITE = "1"

if (-not $SkipDbSetup) {
    Write-Host "Prisma generate + db push (sqlite)..." -ForegroundColor Cyan
    npx prisma generate --schema prisma/schema.sqlite.prisma
    if (-not (Test-Path $db)) {
        npx prisma db push --schema prisma/schema.sqlite.prisma
        npx tsx prisma/seed.ts
    }
}

# Free stale listener on 3001 if ours hung
$busy = Get-NetTCPConnection -LocalPort 3001 -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Host "Port 3001 already listening (PID $($busy.OwningProcess | Select-Object -First 1))" -ForegroundColor Yellow
    try {
        $r = Invoke-WebRequest "http://127.0.0.1:3001/login" -UseBasicParsing -TimeoutSec 5 -MaximumRedirection 0
        Write-Host "Already OK: HTTP $([int]$r.StatusCode) http://127.0.0.1:3001/login" -ForegroundColor Green
        if ($OpenBrowser) { Start-Process "http://127.0.0.1:3001/login" }
        return
    } catch {
        Write-Host "Port busy but not healthy — stop the other process or change port." -ForegroundColor Red
        throw
    }
}

Write-Host "Starting Next.js on 0.0.0.0:3001 ..." -ForegroundColor Green
if ($OpenBrowser) {
    $openCmd = 'Start-Sleep -Seconds 8; Start-Process "http://127.0.0.1:3001/login"'
    Start-Process powershell -ArgumentList @("-NoProfile", "-Command", $openCmd)
}

npm run dev
