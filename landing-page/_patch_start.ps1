# Kill hung Python on :8081 and start Waitress for MCatalog / Django.
# Use when you see: "Python listens on :8081 but HTTP /app/services does NOT respond"
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\START-MCATALOG-8081.ps1
param(
  [int]$Port = 8081,
  [string]$PythonExe = "",
  [string]$AppRoot = ""
)

$ErrorActionPreference = "Continue"

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }
function Say([string]$m) { Write-Host $m }
function Sec([string]$m) { Write-Host ""; Write-Host "=== $m ===" -ForegroundColor Cyan }

function Test-Http([string]$Url) {
  try {
    $req = [Net.HttpWebRequest]::Create($Url)
    $req.Timeout = 12000
    $req.AllowAutoRedirect = $false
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

function Find-WsgiRoot {
  $candidates = @(
    $AppRoot,
    "C:\NewProject\ServiceManager\ServiceManager",
    "C:\NewProject\ServiceManager",
    "C:\inetpub\wwwroot\ServiceManager\ServiceManager",
    "C:\inetpub\wwwroot\ServiceManager\ServiceManager\ServiceManager",
    "D:\NewProject\ServiceManager\ServiceManager",
    "C:\ICS\ServiceManager\ServiceManager"
  ) | Where-Object { $_ }
  foreach ($root in $candidates) {
    if (Test-Path (Join-Path $root "wsgi.py")) { return (Resolve-Path $root).Path }
    if (Test-Path (Join-Path $root "ServiceManager\wsgi.py")) {
      return (Resolve-Path (Join-Path $root "ServiceManager")).Path
    }
  }
  # Search shallow under NewProject / inetpub
  foreach ($base in @("C:\NewProject", "C:\inetpub\wwwroot\ServiceManager", "C:\ICS")) {
    if (-not (Test-Path $base)) { continue }
    $hit = Get-ChildItem $base -Recurse -Filter "wsgi.py" -EA SilentlyContinue |
      Where-Object { $_.FullName -match 'ServiceManager\\wsgi\.py$' } |
      Select-Object -First 1
    if ($hit) { return $hit.DirectoryName }
  }
  return $null
}

Sec "START-MCATALOG on :$Port"

# 1) Capture current listener CMD (so we can restart the same way)
$oldCmd = $null
$oldPids = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue |
  Select-Object -ExpandProperty OwningProcess -Unique)
foreach ($procId in $oldPids) {
  try {
    $wmi = Get-CimInstance Win32_Process -Filter "ProcessId=$procId"
    $oldCmd = $wmi.CommandLine
    Say "Current PID $procId CMD:"
    Say "  $oldCmd"
  } catch { }
}

# 2) Kill hung listeners on this port
Sec "Stop hung process on :$Port"
foreach ($procId in $oldPids) {
  try {
    Stop-Process -Id $procId -Force -ErrorAction Stop
    Ok "Stopped PID $procId"
  } catch {
    Warn "Could not stop PID $procId : $($_.Exception.Message)"
  }
}
Start-Sleep -Seconds 2
# Also kill stray python that still holds the port
$left = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue)
foreach ($row in $left) {
  try { Stop-Process -Id $row.OwningProcess -Force -EA Stop; Ok "Force-stopped $($row.OwningProcess)" } catch { }
}
Start-Sleep -Seconds 1
if (@(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue).Count -gt 0) {
  Fail "Port $Port still busy. Close it in Task Manager (python.exe) and re-run."
  exit 1
}
Ok "Port $Port is free"

# 3) Resolve Python + app
Sec "Locate Django / Waitress"
if (-not $PythonExe) {
  foreach ($c in @(
    "C:\Users\s.bourbour\AppData\Local\Programs\Python\Python314\python.exe",
    "C:\Users\s.bourbour\AppData\Local\Programs\Python\Python313\python.exe",
    "C:\Users\s.bourbour\AppData\Local\Programs\Python\Python312\python.exe",
    "C:\Python314\python.exe",
    "C:\Python312\python.exe",
    "C:\Program Files\Python314\python.exe"
  )) {
    if (Test-Path $c) { $PythonExe = $c; break }
  }
}
if (-not $PythonExe) {
  $cmdPy = Get-Command python.exe -EA SilentlyContinue
  if ($cmdPy) { $PythonExe = $cmdPy.Source }
}
if (-not $PythonExe -or -not (Test-Path $PythonExe)) {
  Fail "python.exe not found. Pass -PythonExe 'C:\path\python.exe'"
  exit 1
}
Ok "Python: $PythonExe"

$wsgiDir = Find-WsgiRoot
if (-not $wsgiDir) {
  Fail "wsgi.py not found. Pass -AppRoot 'C:\NewProject\ServiceManager\ServiceManager'"
  exit 1
}
Ok "WSGI dir: $wsgiDir"

# Parent on PYTHONPATH (project root that contains ServiceManager package)
$projectRoot = Split-Path $wsgiDir -Parent
if (-not (Test-Path (Join-Path $projectRoot "manage.py")) -and (Test-Path (Join-Path $wsgiDir "manage.py"))) {
  $projectRoot = $wsgiDir
}
Ok "Project root: $projectRoot"

$logDir = Join-Path $env:TEMP "ics-mcatalog"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$outLog = Join-Path $logDir "waitress-out.log"
$errLog = Join-Path $logDir "waitress-err.log"

# 4) Prefer re-running the old command if it looks like waitress/manage
Sec "Start Waitress"
$started = $false
if ($oldCmd -and $oldCmd -match 'waitress|manage\.py|wsgi|serve') {
  Say "Trying previous command line..."
  try {
    # Extract exe + args roughly
    if ($oldCmd -match '^"([^"]+)"\s+(.*)$' -or $oldCmd -match '^(\S+)\s+(.*)$') {
      $exe = $Matches[1]
      $arg = $Matches[2]
      if (Test-Path $exe) {
        Start-Process -FilePath $exe -ArgumentList $arg -WorkingDirectory $projectRoot `
          -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog
        $started = $true
        Ok "Started via previous CMD"
      }
    }
  } catch {
    Warn "Previous CMD failed: $($_.Exception.Message)"
    $started = $false
  }
}

if (-not $started) {
  # Always use .bat so Waitress is detached (RedirectStandard* can deadlock long-running procs)
  $waitressExe = Join-Path (Split-Path $PythonExe) "Scripts\waitress-serve.exe"
  if (Test-Path $waitressExe) {
    $runLine = "`"$waitressExe`" --listen=0.0.0.0:$Port --call=ServiceManager.wsgi:application"
  } else {
    $runLine = "`"$PythonExe`" -m waitress --listen=0.0.0.0:$Port --call ServiceManager.wsgi:application"
  }
  $cmd = @"
@echo off
set DJANGO_SETTINGS_MODULE=ServiceManager.settings
set PYTHONPATH=$projectRoot
cd /d "$projectRoot"
echo [%date% %time%] starting MCatalog on $Port>> "$outLog"
$runLine >> "$outLog" 2>> "$errLog"
"@
  $bat = Join-Path $logDir "start-waitress.bat"
  Set-Content -Path $bat -Value $cmd -Encoding ASCII
  Start-Process -FilePath "cmd.exe" -ArgumentList "/c `"$bat`"" -WindowStyle Hidden
  Ok "Started via $bat"
  $started = $true
}

# 5) Wait for listen + HTTP
Sec "Health check"
$okHttp = $false
for ($i = 1; $i -le 20; $i++) {
  Start-Sleep -Seconds 1
  $listening = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue).Count -gt 0
  if (-not $listening) {
    Say "  [$i] waiting for listen..."
    continue
  }
  foreach ($path in @("/app/services/", "/app/login/", "/app/", "/")) {
    $code = Test-Http "http://127.0.0.1:${Port}${path}"
    if ($code -gt 0) {
      Ok "HTTP http://127.0.0.1:${Port}${path} -> $code"
      $okHttp = $true
      break
    }
  }
  if ($okHttp) { break }
  Say "  [$i] listening but HTTP not ready..."
}

if (-not $okHttp) {
  Fail "Still no HTTP on :$Port"
  Say "---- waitress-err.log ----"
  if (Test-Path $errLog) { Get-Content $errLog -Tail 40 | ForEach-Object { Say $_ } }
  Say "---- waitress-out.log ----"
  if (Test-Path $outLog) { Get-Content $outLog -Tail 40 | ForEach-Object { Say $_ } }
  Say ""
  Say "Manual start (from project root):"
  Say "  cd /d `"$projectRoot`""
  Say "  set DJANGO_SETTINGS_MODULE=ServiceManager.settings"
  Say "  set PYTHONPATH=$projectRoot"
  Say "  `"$PythonExe`" -m waitress --listen=0.0.0.0:$Port --call ServiceManager.wsgi:application"
  exit 1
}

Ok "MCatalog HTTP is alive on :$Port"
Say ""
Say "Now rewrite IIS proxy + remove fake SSO:"
Say "  powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-NOW.ps1 -BackendPort $Port"
Say "  powershell -NoProfile -ExecutionPolicy Bypass -File .\HOTFIX-REMOVE-FAKE-SSO.ps1"
Say "Test: http://127.0.0.1:$Port/app/services/   then   http://infra-ics01/app/services/"
Say "Done."
