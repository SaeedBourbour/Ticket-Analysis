# Immediate hotfix on the SERVER: stop appending fake sso_token to service links
# (causes MCatalog 502; Power BI ignored it). No full rebuild required.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\HOTFIX-REMOVE-FAKE-SSO.ps1
$ErrorActionPreference = "Stop"

function Ok([string]$m) { Write-Host "OK    $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "WARN  $m" -ForegroundColor Yellow }
function Say([string]$m) { Write-Host $m }

Say "========== HOTFIX-REMOVE-FAKE-SSO =========="

$roots = @()
$marker = Join-Path $env:ProgramData "ICS\Portal\install.json"
if (Test-Path $marker) {
  try {
    $m = Get-Content $marker -Raw | ConvertFrom-Json
    foreach ($p in @($m.installPath, $m.path, $m.appPath)) { if ($p) { $roots += $p } }
  } catch { }
}
$roots += @(
  "C:\Program Files\ICS\Portal",
  "C:\ICS\Portal",
  "D:\ICS\Portal",
  "C:\Program Files\ICS\Portal\app"
)
$roots = @($roots | Select-Object -Unique | Where-Object { $_ -and (Test-Path $_) })

$needle = "sso_token=valid_token_"
$patched = 0
foreach ($root in $roots) {
  Get-ChildItem -LiteralPath $root -Recurse -File -Include "*.js","*.js.map" -EA SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\node_modules\\' -and $_.Length -lt 8MB } |
    ForEach-Object {
      try {
        $text = [IO.File]::ReadAllText($_.FullName)
        if ($text -notmatch [regex]::Escape($needle)) { return }
        $bak = "$($_.FullName).BAK-SSO-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        Copy-Item $_.FullName $bak -Force
        # Neutralize the fake token value so even old bundles open clean URLs
        $new = $text.Replace($needle, "ics_sso_disabled_")
        # Prefer: open target without appending — common minified patterns
        $new = $new -replace '\$\{[^}]+\}sso_token=valid_token_\$\{[^}]+\}', ''
        $new = $new.Replace('sso_token=valid_token_', 'ics_sso_disabled_')
        if ($new -ne $text) {
          [IO.File]::WriteAllText($_.FullName, $new, [Text.UTF8Encoding]::new($false))
          Ok "Patched $($_.FullName)"
          $patched++
        }
      } catch {
        Warn "Skip $($_.FullName): $($_.Exception.Message)"
      }
    }
}

if ($patched -eq 0) {
  Warn "No bundles containing fake sso_token found (already patched or different build path)."
} else {
  $svc = Get-Service -Name "ICSPortal" -EA SilentlyContinue
  if ($svc) {
    Restart-Service $svc.Name -Force
    Ok "Restarted ICSPortal"
  }
}

Say ""
Say "Now in Admin set MCatalog path = /app/services/  (trailing slash)"
Say "Open service tile again — URL must NOT contain sso_token=valid_token_"
Say "If still 502: run FIX-502-MCATALOG.ps1 (upstream :8081 issue)"
Say "Done."
