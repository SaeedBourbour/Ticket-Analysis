# Diagnose / fix 502 on /app/services (ARR -> MCatalog :8081)
# 502 = IIS reached the proxy rule but upstream returned invalid/empty response.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-502-MCATALOG.ps1
param(
  [int]$MCatalogPort = 8081
)

$ErrorActionPreference = "Continue"
Import-Module WebAdministration -ErrorAction SilentlyContinue
$here = Split-Path -Parent $PSCommandPath

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }
function Say([string]$m) { Write-Host $m }

function Probe([string]$Url, [string]$HostHeader = "") {
  try {
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 12000
    $req.AllowAutoRedirect = $false
    if ($HostHeader) { $req.Host = $HostHeader }
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    $resp = $req.GetResponse()
    $c = [int]$resp.StatusCode
    $resp.Close()
    return $c
  } catch {
    $ex = $_.Exception
    if ($ex -is [Net.WebException] -and $ex.Response) {
      $c = [int]$ex.Response.StatusCode
      $ex.Response.Close()
      return $c
    }
    return -1
  }
}

Say "========== FIX-502-MCATALOG =========="

# 1) Ensure proxy -> 8081
$set = Join-Path $here "SET-MCATALOG-8081.ps1"
if (Test-Path $set) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $set -MCatalogPort $MCatalogPort
}

# 2) ARR proxy settings (timeouts / preserve host)
$appcmd = Join-Path $env:windir "system32\inetsrv\appcmd.exe"
& $appcmd set config -section:system.webServer/proxy /enabled:"True" /commit:apphost 2>&1 | Out-Null
& $appcmd set config -section:system.webServer/proxy /preserveHostHeader:"True" /commit:apphost 2>&1 | Out-Null
Ok "ARR proxy enabled, preserveHostHeader=True"

# 3) Direct vs proxy matrix
Say ""
Say "=== Probe matrix ==="
$tests = @(
  @{ u = "http://127.0.0.1:${MCatalogPort}/app/services/"; n = "direct :$MCatalogPort /app/services/" },
  @{ u = "http://127.0.0.1:${MCatalogPort}/app/login/"; n = "direct :$MCatalogPort /app/login/" },
  @{ u = "http://127.0.0.1/app/services/"; h = "infra-ics01"; n = "proxy HTTP /app/services/ Host=infra-ics01" },
  @{ u = "http://127.0.0.1/app/services"; h = "infra-ics01"; n = "proxy HTTP /app/services (no slash)" },
  @{ u = "https://127.0.0.1/app/services/"; h = "ics-reports.mci.ir"; n = "proxy HTTPS /app/services/ Host=ics-reports" },
  @{ u = "http://127.0.0.1/reports"; h = "infra-ics01"; n = "Power BI /reports (control)" }
)
foreach ($t in $tests) {
  $c = Probe $t.u $(if ($t.h) { $t.h } else { "" })
  if ($c -eq 502) { Fail ("{0} -> 502 Bad Gateway" -f $t.n) }
  elseif ($c -gt 0) { Ok ("{0} -> {1}" -f $t.n, $c) }
  else { Fail ("{0} -> NO CONNECT (MCatalog process down?)" -f $t.n) }
}

Say ""
Say "INTERPRETATION:"
Say "  - direct :$MCatalogPort fails => start Waitress/Python/wfastcgi for serviceManager"
Say "  - direct OK but proxy 502 => ARR/web.config/timeout; re-run SET-MCATALOG-8081.ps1"
Say "  - URL with ?sso_token=... => deploy portal that stops sending fake SSO (authMode=app_login)"
Say ""
Say "Portal Admin (after deploy):"
Say "  MCatalog path = /app/services/"
Say "  Login handoff = Open the other app login page (app_login)"
Say "  POWER BI path = /reports  (same handoff)"
Say "Done."
