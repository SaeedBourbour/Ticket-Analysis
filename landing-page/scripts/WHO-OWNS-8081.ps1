# Show what owns TCP 8081 / 8000 / 80 / 443 — for 0x80070020 conflicts
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\WHO-OWNS-8081.ps1
Import-Module WebAdministration -ErrorAction SilentlyContinue

function Show([int]$Port) {
  Write-Host ""
  Write-Host "=== :$Port ===" -ForegroundColor Cyan
  $rows = @(Get-NetTCPConnection -LocalPort $Port -State Listen -EA SilentlyContinue)
  if ($rows.Count -eq 0) {
    Write-Host "  (nothing listening)" -ForegroundColor Yellow
    return
  }
  foreach ($r in $rows) {
    $p = Get-Process -Id $r.OwningProcess -EA SilentlyContinue
    Write-Host ("  {0,-16} PID={1,-6} {2}" -f $r.LocalAddress, $r.OwningProcess, $(if ($p) { $p.ProcessName } else { '?' }))
  }
}

foreach ($port in @(8081, 8000, 80, 443, 8090, 3001)) { Show $port }

Write-Host ""
Write-Host "=== IIS sites ===" -ForegroundColor Cyan
Get-Website | ForEach-Object {
  $binds = ($_.bindings.Collection | ForEach-Object { "$($_.protocol) $($_.bindingInformation)" }) -join " | "
  Write-Host ("  {0,-22} {1,-10} {2}" -f $_.Name, $_.State, $binds)
}

Write-Host ""
Write-Host "If :8081 is python/waitress and serviceManager is Stopped: OK — keep it that way."
Write-Host "Clients must use http://infra-ics01/...  (ics-reports.mci.ir refused = network/DNS)"
