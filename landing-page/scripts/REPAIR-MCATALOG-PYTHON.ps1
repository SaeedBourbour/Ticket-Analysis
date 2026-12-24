# Your log proves: Python PID listens on :8081 but HTTP probes get "no connect".
# That is exactly why IIS ARR returns 502 for /app/services.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\REPAIR-MCATALOG-PYTHON.ps1
param(
  [int]$Port = 8081,
  [switch]$RestartPython,
  [switch]$AlsoProxy
)

$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $PSCommandPath

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }
function Say([string]$m) { Write-Host $m }
function Sec([string]$m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }

Sec "1) Who owns :$Port"
$listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue)
if ($listeners.Count -eq 0) {
  Fail "Nothing listening on :$Port — start Waitress/MCatalog first"
  exit 1
}
$pids = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($procId in $pids) {
  $p = Get-Process -Id $procId -EA SilentlyContinue
  Ok ("PID {0} name={1}" -f $procId, $(if ($p) { $p.ProcessName } else { "?" }))
  try {
    $wmi = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -EA Stop
    Say "  CMD: $($wmi.CommandLine)"
  } catch {
    Warn "  Could not read command line"
  }
}

Sec "2) TCP connect to 127.0.0.1:$Port"
try {
  $tcp = New-Object Net.Sockets.TcpClient
  $iar = $tcp.BeginConnect("127.0.0.1", $Port, $null, $null)
  $ok = $iar.AsyncWaitHandle.WaitOne(3000, $false)
  if (-not $ok) { $tcp.Close(); Fail "TCP connect TIMEOUT" }
  else {
    $tcp.EndConnect($iar)
    Ok "TCP connect OK"
    $tcp.Close()
  }
} catch {
  Fail "TCP connect failed: $($_.Exception.Message)"
}

Sec "3) Raw HTTP (what ARR sees)"
function RawHttp([string]$HostHeader, [string]$Path) {
  try {
    $tcp = New-Object Net.Sockets.TcpClient
    $tcp.ReceiveTimeout = 5000
    $tcp.SendTimeout = 5000
    $tcp.Connect("127.0.0.1", $Port)
    $stream = $tcp.GetStream()
    $req = "GET $Path HTTP/1.1`r`nHost: $HostHeader`r`nConnection: close`r`n`r`n"
    $bytes = [Text.Encoding]::ASCII.GetBytes($req)
    $stream.Write($bytes, 0, $bytes.Length)
    $buf = New-Object byte[] 2048
    $n = $stream.Read($buf, 0, $buf.Length)
    $tcp.Close()
    if ($n -le 0) { return "EMPTY" }
    $text = [Text.Encoding]::ASCII.GetString($buf, 0, $n)
    $first = ($text -split "`r?`n")[0]
    return $first
  } catch {
    return "ERR: $($_.Exception.Message)"
  }
}

foreach ($t in @(
  @{ h = "127.0.0.1:$Port"; p = "/" },
  @{ h = "127.0.0.1:$Port"; p = "/app/" },
  @{ h = "127.0.0.1:$Port"; p = "/app/services/" },
  @{ h = "127.0.0.1:$Port"; p = "/app/login/" },
  @{ h = "infra-ics01"; p = "/app/services/" },
  @{ h = "ics-reports.mci.ir"; p = "/app/services/" }
)) {
  $r = RawHttp $t.h $t.p
  if ($r -match '^HTTP/') { Ok ("Host={0} {1} -> {2}" -f $t.h, $t.p, $r) }
  else { Fail ("Host={0} {1} -> {2}" -f $t.h, $t.p, $r) }
}

if (Get-Command curl.exe -EA SilentlyContinue) {
  Sec "4) curl.exe -v (first lines)"
  $out = & curl.exe -sS -m 8 -D - -o NUL "http://127.0.0.1:$Port/app/services/" 2>&1 | Select-Object -First 15
  $out | ForEach-Object { Say "  $_" }
}

Sec "5) Optional restart Python on :$Port"
$svcCandidates = @(Get-Service -EA SilentlyContinue | Where-Object {
  $_.Name -match 'waitress|mcatalog|servicemanager|django|ServiceManager' -or
  $_.DisplayName -match 'waitress|mcatalog|ServiceManager|MCatalog'
})
if ($svcCandidates.Count -gt 0) {
  foreach ($s in $svcCandidates) { Say ("  Found service: {0} ({1}) state={2}" -f $s.Name, $s.DisplayName, $s.Status) }
}

if ($RestartPython) {
  foreach ($procId in $pids) {
    Warn "Stopping PID $procId ..."
    Stop-Process -Id $procId -Force -EA SilentlyContinue
  }
  Start-Sleep -Seconds 2
  foreach ($s in $svcCandidates) {
    try {
      Start-Service $s.Name -EA Stop
      Ok "Started service $($s.Name)"
    } catch {
      Warn "Could not start $($s.Name): $($_.Exception.Message)"
    }
  }
  # Common ops start scripts
  foreach ($bat in @(
    "C:\NewProject\ServiceManager\start.bat",
    "C:\NewProject\ServiceManager\ServiceManager\start.bat",
    "C:\inetpub\wwwroot\ServiceManager\ServiceManager\start_waitress.bat",
    "C:\ICS\MCatalog\start.bat"
  )) {
    if (Test-Path $bat) {
      Say "Launching $bat"
      Start-Process -FilePath "cmd.exe" -ArgumentList "/c `"$bat`"" -WindowStyle Hidden
      break
    }
  }
  Start-Sleep -Seconds 3
  if (@(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue).Count -gt 0) {
    Ok "Port $Port listening again"
  } else {
    Fail "Port $Port still down — start Waitress manually from MCatalog folder"
  }
} else {
  Say ""
  Say "If section 3 shows EMPTY/ERR for /app/services/:"
  Say "  Re-run with:  .\REPAIR-MCATALOG-PYTHON.ps1 -RestartPython"
  Say "  Or restart the Windows service / start.bat that runs Waitress for MCatalog."
}

if ($AlsoProxy) {
  Sec "6) Rewrite IIS proxy"
  $fixNow = Join-Path $here "FIX-NOW.ps1"
  if (Test-Path $fixNow) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $fixNow -BackendPort $Port
  }
  $hotfix = Join-Path $here "HOTFIX-REMOVE-FAKE-SSO.ps1"
  if (Test-Path $hotfix) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $hotfix
  }
}

Say ""
Say "NEXT:"
Say "  1) If section 3 failed:  .\REPAIR-MCATALOG-PYTHON.ps1 -RestartPython"
Say "  2) Then:               .\FIX-NOW.ps1 -BackendPort $Port"
Say "  3) Then:               .\HOTFIX-REMOVE-FAKE-SSO.ps1"
Say "  4) Browser (no sso_token): http://127.0.0.1:$Port/app/services/"
Say "                             http://infra-ics01/app/services/"
Say "Done."
