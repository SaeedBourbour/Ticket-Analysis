# Nuclear fix: remove "Too many requests" (HTTP 429) from installed ICSPortal on THIS server.
# Run as Administrator:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\KILL-429.ps1
param(
  [string]$PortalRoot = ""
)

$ErrorActionPreference = "Continue"
$here = Split-Path -Parent $PSCommandPath

function Say([string]$m) { Write-Host $m }
function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Fail([string]$m) { Write-Host "FAIL  $m" -ForegroundColor Red }

Say "========== KILL-429 =========="

# Resolve install roots
$roots = New-Object System.Collections.Generic.List[string]
if ($PortalRoot) { [void]$roots.Add($PortalRoot) }

$marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
if (Test-Path $marker) {
  try {
    $m = Get-Content $marker -Raw | ConvertFrom-Json
    foreach ($p in @($m.installPath, $m.path, $m.appPath)) {
      if ($p) { [void]$roots.Add([string]$p) }
    }
    Ok "install.json: $marker"
  } catch { Warn "Could not parse install.json" }
}

foreach ($c in @(
  "C:\Program Files\ICS\Portal",
  "C:\ICS\Portal",
  "D:\ICS\Portal",
  "C:\Program Files\ICS\Portal\app",
  "C:\ICS\Portal\app"
)) {
  if (Test-Path $c) { [void]$roots.Add($c) }
}

$roots = @($roots | ForEach-Object {
  try { [System.IO.Path]::GetFullPath($_) } catch { $_ }
} | Select-Object -Unique)

if ($roots.Count -eq 0) {
  Fail "No portal install folder found. Pass -PortalRoot 'C:\path\to\Portal'"
  exit 1
}

Say "Search roots:"
$roots | ForEach-Object { Say "  $_" }

# Prefer fresh built middleware from this ZIP (no rate limit at all)
$fresh = Join-Path $here "portal-patch\middleware.js"
$hasFresh = Test-Path $fresh
if ($hasFresh) { Ok "Fresh middleware in package: $fresh ($((Get-Item $fresh).Length) bytes)" }
else { Warn "portal-patch\middleware.js missing - will only neutralize old 429 strings" }

function Patch-Text([string]$text) {
  $orig = $text
  # Always-true allow() (old builds)
  $text = [regex]::Replace($text, 'function allow\([^)]*\)\s*\{(?:[^{}]|\{[^{}]*\})*\}', 'function allow(){return true}')
  # Direct 429 JSON (source / pretty)
  $text = $text.Replace(
    'NextResponse.json({ error: "Too many requests" }, { status: 429 })',
    'NextResponse.next()'
  )
  $text = $text.Replace(
    'NextResponse.json({error:"Too many requests"},{status:429})',
    'NextResponse.next()'
  )
  # Minified variants
  $text = [regex]::Replace(
    $text,
    '[\w$.]*NextResponse\.json\(\s*\{\s*error\s*:\s*"Too many requests"\s*\}\s*,\s*\{\s*status\s*:\s*429\s*\}\s*\)',
    'NextResponse.next()'
  )
  $text = [regex]::Replace(
    $text,
    '\.json\(\s*\{\s*error\s*:\s*"Too many requests"\s*\}\s*,\s*\{\s*status\s*:\s*429\s*\}\s*\)',
    '.next()'
  )
  # Last resort: never emit that error string
  if ($text -match 'Too many requests') {
    $text = $text.Replace('Too many requests', 'rate-limit-disabled')
  }
  return @{ text = $text; changed = ($text -ne $orig) }
}

$hitFiles = New-Object System.Collections.Generic.List[string]
foreach ($root in $roots) {
  if (-not (Test-Path $root)) { continue }
  Get-ChildItem -LiteralPath $root -Recurse -File -Filter "*middleware*.js" -EA SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\node_modules\\' } |
    ForEach-Object {
      try {
        $raw = [IO.File]::ReadAllText($_.FullName)
        if ($raw -match 'Too many requests|rate-limit|function allow') {
          [void]$hitFiles.Add($_.FullName)
        }
      } catch { }
    }
  # Also any .js containing the exact error (edge chunks)
  Get-ChildItem -LiteralPath $root -Recurse -File -Include "*.js" -EA SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\node_modules\\' -and $_.Length -lt 5MB } |
    ForEach-Object {
      try {
        $sample = [IO.File]::ReadAllText($_.FullName)
        if ($sample -match 'Too many requests' -and -not $hitFiles.Contains($_.FullName)) {
          [void]$hitFiles.Add($_.FullName)
        }
      } catch { }
    }
}

$hitFiles = @($hitFiles | Select-Object -Unique)
Say ""
Say "Files with rate-limit / Too many requests: $($hitFiles.Count)"
if ($hitFiles.Count -eq 0) {
  Warn "No matching files under portal roots (wrong path or already clean)."
}

$patched = 0
foreach ($path in $hitFiles) {
  $bak = "$path.BAK-KILL429-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
  try {
    Copy-Item -LiteralPath $path -Destination $bak -Force
    $dirName = Split-Path $path -Parent
    $fileName = Split-Path $path -Leaf

    if ($hasFresh -and ($fileName -eq "middleware.js") -and ($dirName -match '[\\/]src$|[\\/]server$|[\\/]\.next[\\/]server')) {
      Copy-Item -LiteralPath $fresh -Destination $path -Force
      Ok "Replaced with fresh middleware: $path"
      $patched++
      continue
    }

    $raw = [IO.File]::ReadAllText($path)
    $r = Patch-Text $raw
    if ($r.changed) {
      [IO.File]::WriteAllText($path, $r.text, [Text.UTF8Encoding]::new($false))
      Ok "Neutralized 429 in: $path"
      $patched++
    } else {
      Warn "No text change: $path"
    }
  } catch {
    Fail "Could not patch $path : $($_.Exception.Message)"
  }
}

# Also copy fresh middleware into known standalone slots even if string not found
if ($hasFresh) {
  $slots = @(
    "app\.next\server\src\middleware.js",
    "app\server\src\middleware.js",
    "app\.next-standalone\server\src\middleware.js",
    ".next\server\src\middleware.js",
    "server\src\middleware.js",
    ".next-standalone\server\src\middleware.js"
  )
  foreach ($root in $roots) {
    foreach ($rel in $slots) {
      $t = Join-Path $root ($rel -replace '\\', [IO.Path]::DirectorySeparatorChar)
      $parent = Split-Path $t -Parent
      if (Test-Path $parent) {
        try {
          if (Test-Path $t) {
            Copy-Item $t "$t.BAK-KILL429-$(Get-Date -Format 'yyyyMMdd-HHmmss')" -Force -EA SilentlyContinue
          }
          Copy-Item $fresh $t -Force
          Ok "Forced fresh middleware -> $t"
          $patched++
        } catch {
          Warn "Skip slot $t : $($_.Exception.Message)"
        }
      }
    }
  }
}

# Stop rate-limit via env if present
foreach ($root in $roots) {
  foreach ($envName in @(".env", ".env.production", "app\.env", "app\.env.production")) {
    $envFile = Join-Path $root ($envName -replace '\\', [IO.Path]::DirectorySeparatorChar)
    if (-not (Test-Path $envFile)) { continue }
    $lines = @(Get-Content $envFile -EA SilentlyContinue)
    $lines = @($lines | Where-Object { $_ -notmatch '^\s*(RATE_LIMIT|DISABLE_RATE)' })
    $lines += "TRUST_PROXY=true"
    Set-Content -Path $envFile -Value $lines -Encoding UTF8
    Ok "Updated env: $envFile"
  }
}

# Restart portal service
$svc = Get-Service -Name "ICSPortal" -EA SilentlyContinue
if (-not $svc) { $svc = Get-Service | Where-Object { $_.Name -match 'ICS.*Portal|Portal.*ICS' } | Select-Object -First 1 }
if ($svc) {
  Say "Restarting $($svc.Name)..."
  Restart-Service $svc.Name -Force -EA SilentlyContinue
  Start-Sleep -Seconds 3
  Ok "Service state: $((Get-Service $svc.Name).Status)"
} else {
  Warn "ICSPortal service not found - restart Node/WinSW manually"
}

# Local probes
function Probe([string]$url, [string]$hostHeader = "") {
  try {
    $req = [System.Net.HttpWebRequest]::Create($url)
    $req.Timeout = 8000
    $req.AllowAutoRedirect = $false
    if ($hostHeader) { $req.Host = $hostHeader }
    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    $resp = $req.GetResponse()
    $code = [int]$resp.StatusCode
    $resp.Close()
    return $code
  } catch {
    $ex = $_.Exception
    if ($ex -is [System.Net.WebException] -and $ex.Response) {
      $code = [int]$ex.Response.StatusCode
      try {
        $sr = New-Object IO.StreamReader($ex.Response.GetResponseStream())
        $body = $sr.ReadToEnd()
        $sr.Close()
        $ex.Response.Close()
        if ($body -match 'Too many requests') { return "429-body" }
      } catch { }
      return $code
    }
    return -1
  }
}

Say ""
Say "=== Probes (must NOT be 429 / Too many requests) ==="
foreach ($t in @(
  @{ u = "http://127.0.0.1:3001/login"; h = ""; n = "direct :3001/login" },
  @{ u = "http://127.0.0.1/login"; h = "localhost"; n = "IIS Host=localhost /login" },
  @{ u = "http://127.0.0.1/"; h = "localhost"; n = "IIS Host=localhost /" },
  @{ u = "http://127.0.0.1/login"; h = "infra-ics01"; n = "IIS Host=infra-ics01 /login" }
)) {
  $c = Probe $t.u $t.h
  if ($c -eq "429-body" -or $c -eq 429) { Fail ("{0} -> {1}  << STILL RATE LIMITED" -f $t.n, $c) }
  elseif ($c -gt 0) { Ok ("{0} -> {1}" -f $t.n, $c) }
  else { Warn ("{0} -> no connect" -f $t.n) }
}

Say ""
Say "Patched file operations: $patched"
Say "In Chrome on SERVER open:  http://localhost/login   (hard refresh Ctrl+F5)"
Say "If still JSON 429: send output of this script +:"
Say "  Get-ChildItem 'C:\Program Files\ICS' -Recurse -Filter '*middleware*.js' | Select FullName"
Say "Done."
