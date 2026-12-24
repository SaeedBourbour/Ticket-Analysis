# Run ADD-AUTH-MODE.sql against the Landing portal database (ICSPortal).
# You do NOT copy this into IIS wwwroot. Keep it next to the other scripts and run:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\RUN-ADD-AUTH-MODE.ps1
#
# Uses DATABASE_URL from C:\ICS\Portal\app\.env (same as UPDATE-PORTAL-URLS.ps1).

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $PSCommandPath
$sqlFile = Join-Path $here "ADD-AUTH-MODE.sql"
if (-not (Test-Path $sqlFile)) { throw "Missing ADD-AUTH-MODE.sql next to this script" }

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Say([string]$m) { Write-Host $m }

Say "========== RUN-ADD-AUTH-MODE =========="
Say "SQL file: $sqlFile"
Say "(This runs on SQL Server — not placed under inetpub\wwwroot)"
Say ""

$dbUrl = $null
foreach ($f in @(
  "C:\ICS\Portal\app\.env",
  "C:\ICS\Portal\.env",
  "C:\Program Files\ICS\Portal\app\.env",
  "C:\Program Files\ICS\Portal\.env"
)) {
  if (-not (Test-Path $f)) { continue }
  foreach ($line in @(Get-Content $f -EA SilentlyContinue)) {
    if ($line -match '^\s*DATABASE_URL\s*=\s*(.+)$') {
      $dbUrl = $Matches[1].Trim().Trim('"').Trim("'")
      Ok "DATABASE_URL from $f"
      break
    }
  }
  if ($dbUrl) { break }
}

$hostName = "10.19.159.82"
$dbName = "ICSPortal"
$user = $null
$pass = $null
if ($dbUrl -match 'sqlserver://([^:]+):([^@]+)@([^:/]+)(?::(\d+))?/([^?;]+)') {
  $user = $Matches[1]; $pass = $Matches[2]; $hostName = $Matches[3]; $dbName = $Matches[5]
}

if (-not (Get-Command sqlcmd -EA SilentlyContinue)) {
  throw "sqlcmd not found. Install SQL tools or run ADD-AUTH-MODE.sql in SSMS against $hostName / $dbName"
}

$args = @("-S", $hostName, "-d", $dbName, "-i", $sqlFile, "-b", "-C")
if ($user) { $args += @("-U", $user, "-P", $pass) } else { $args += "-E" }

Say "sqlcmd -> $hostName / $dbName ..."
& sqlcmd @args
if ($LASTEXITCODE -ne 0) { throw "sqlcmd failed exit $LASTEXITCODE" }
Ok "authMode column ready (app_login default)"
Say ""
Say "After portal redeploy you will see Login handoff in Admin."
Say "Until then use HOTFIX-REMOVE-FAKE-SSO.ps1 so links have no sso_token."
Say "Done."
