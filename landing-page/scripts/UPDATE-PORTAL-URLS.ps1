# Fix MCatalog / Power BI links in Landing DB to RELATIVE paths.
# Absolute https://ics-reports.mci.ir/... causes ERR_CONNECTION_REFUSED on clients
# that can reach infra-ics01 but not the public hostname.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\UPDATE-PORTAL-URLS.ps1
#
# Also prints the exact values to paste in Admin -> Service Catalog if SQL fails.

$ErrorActionPreference = "Continue"

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Say([string]$m) { Write-Host $m }

Say "========== UPDATE-PORTAL-URLS =========="
Say ""
Say "CORRECT values (paste in Admin -> Service Catalog if needed):"
Say "  MCatalog  Path/Link = /app/services"
Say "    (IIS proxies /app -> http://127.0.0.1:8081 on the server)"
Say "  POWER BI  Path/Link = /reports"
Say "  Do NOT put :8081 in the portal link for clients."
Say "  (optional SSO via MCatalog login then Power BI):"
Say "    /app/login/?next=/reports/browse"
Say ""

# Find portal .env DATABASE_URL
$envFiles = @()
$marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
if (Test-Path $marker) {
  try {
    $m = Get-Content $marker -Raw | ConvertFrom-Json
    foreach ($p in @($m.installPath, $m.path, $m.appPath)) {
      if (-not $p) { continue }
      foreach ($n in @(".env", ".env.production", "app\.env", "app\.env.production")) {
        $f = Join-Path $p ($n -replace '\\', [IO.Path]::DirectorySeparatorChar)
        if (Test-Path $f) { $envFiles += $f }
      }
    }
  } catch { }
}
foreach ($root in @("C:\Program Files\ICS\Portal", "C:\ICS\Portal", "D:\ICS\Portal")) {
  foreach ($n in @(".env", "app\.env", ".env.production", "app\.env.production")) {
    $f = Join-Path $root ($n -replace '\\', [IO.Path]::DirectorySeparatorChar)
    if (Test-Path $f) { $envFiles += $f }
  }
}
$envFiles = @($envFiles | Select-Object -Unique)

$dbUrl = $null
foreach ($f in $envFiles) {
  foreach ($line in @(Get-Content $f -EA SilentlyContinue)) {
    if ($line -match '^\s*DATABASE_URL\s*=\s*(.+)$') {
      $dbUrl = $Matches[1].Trim().Trim('"').Trim("'")
      Ok "DATABASE_URL from $f"
      break
    }
  }
  if ($dbUrl) { break }
}

# Prefer sqlcmd update for SQL Server
$sql = @"
UPDATE PortalService SET url = N'/app/services/', updatedAt = SYSUTCDATETIME()
WHERE code IN (N'MCatalog', N'MCATALOG', N'mcatalog');
UPDATE PortalService SET url = N'/reports', updatedAt = SYSUTCDATETIME()
WHERE code IN (N'POWER_BI', N'POWERBI', N'PowerBI', N'power_bi');
-- Also rewrite any remaining absolute same-host links
UPDATE PortalService SET url = REPLACE(url, N'https://ics-reports.mci.ir', N'')
WHERE url LIKE N'https://ics-reports.mci.ir%';
UPDATE PortalService SET url = REPLACE(url, N'http://ics-reports.mci.ir', N'')
WHERE url LIKE N'http://ics-reports.mci.ir%';
UPDATE PortalService SET url = REPLACE(url, N'https://infra-ics01', N'')
WHERE url LIKE N'https://infra-ics01%';
UPDATE PortalService SET url = REPLACE(url, N'http://infra-ics01', N'')
WHERE url LIKE N'http://infra-ics01%';
UPDATE PortalService SET url = N'/' + url WHERE url NOT LIKE N'/%' AND url NOT LIKE N'http%' AND url <> N'#';
SELECT code, title, url FROM PortalService ORDER BY sortOrder;
"@

$sqlFile = Join-Path $env:TEMP "ics-update-portal-urls.sql"
Set-Content -Path $sqlFile -Value $sql -Encoding UTF8

$updated = $false
if (Get-Command sqlcmd -EA SilentlyContinue) {
  # Defaults matching ops settings the user shared (override with env)
  $hostName = if ($env:PORTAL_DB_HOST) { $env:PORTAL_DB_HOST } else { "10.19.159.82" }
  $dbName = if ($env:PORTAL_DB_NAME) { $env:PORTAL_DB_NAME } else { "ICSPortal" }
  $user = if ($env:PORTAL_DB_USER) { $env:PORTAL_DB_USER } else { $null }
  $pass = if ($env:PORTAL_DB_PASSWORD) { $env:PORTAL_DB_PASSWORD } else { $null }

  # Try parse DATABASE_URL sqlserver://user:pass@host:port/db
  if ($dbUrl -match 'sqlserver://([^:]+):([^@]+)@([^:/]+)(?::(\d+))?/([^?;]+)') {
    $user = $Matches[1]; $pass = $Matches[2]; $hostName = $Matches[3]; $dbName = $Matches[5]
  }

  $args = @("-S", $hostName, "-d", $dbName, "-i", $sqlFile, "-b", "-C")
  if ($user) { $args += @("-U", $user, "-P", $pass) } else { $args += "-E" }

  Say "Trying sqlcmd -> $hostName / $dbName ..."
  & sqlcmd @args
  if ($LASTEXITCODE -eq 0) {
    Ok "SQL update applied"
    $updated = $true
  } else {
    Warn "sqlcmd failed (exit $LASTEXITCODE). Use Admin UI values above."
  }
} else {
  Warn "sqlcmd not found. Update links manually in Admin UI (values printed above)."
}

# Write reminder file next to script
$note = @"
PORTAL SERVICE URLS (relative — required for client access via infra-ics01)
=========================================================================
MCatalog : /app/services
POWER BI : /reports

Why: https://ics-reports.mci.ir/... fails on many desktops (ERR_CONNECTION_REFUSED).
Relative paths keep the browser on the same host the user already opened (infra-ics01).

Power BI on server is confirmed at: http://localhost/reports/...
MCatalog (Django) is at: http://infra-ics01/app/services  (after FIX-SM-500.ps1)

Django settings.py CSRF_TRUSTED_ORIGINS must also include:
  http://infra-ics01
  https://infra-ics01
"@
$out = Join-Path (Split-Path -Parent $PSCommandPath) "PORTAL-URLS-FA.txt"
Set-Content -Path $out -Value $note -Encoding UTF8
Ok "Wrote $out"

if (-not $updated) {
  Say ""
  Say "MANUAL (30 seconds): open http://infra-ics01/admin/services"
  Say "  Edit MCatalog -> Path = /app/services -> Save"
  Say "  Edit POWER BI -> Path = /reports -> Save"
}

Say "Done."
