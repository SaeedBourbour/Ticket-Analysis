# Reclaim disk used by Ticket Analysis New SFTP cache / staging / stuck imports.
# Run on the APP host (where Waitress + SDM_Data live) when D: (or C:) is full.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\reclaim_disk_tan_sdm.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\reclaim_disk_tan_sdm.ps1 -KillOrphanSync
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\reclaim_disk_tan_sdm.ps1 -Aggressive
#
# After this:
#   1) Restart Waitress (start_app_backend.ps1)
#   2) Optionally disable in-app sync_enabled and use Task Scheduler only
#   3) For SQL WF_log growth on host 82: .\ops\scripts\fix_wf_log_1tb.ps1 / tan_sftp_page_actions.ps1 -ExecuteShrink

param(
    [switch]$KillOrphanSync,
    [switch]$Aggressive,
    [switch]$SkipCompress
)

$ErrorActionPreference = "Continue"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = Join-Path $repo "..\WF\Scripts\python.exe"
}
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $py) { throw "python not found" }

function Show-Disks {
    Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Used -ne $null } | ForEach-Object {
        $freeGb = [math]::Round(($_.Free / 1GB), 2)
        $usedGb = [math]::Round(($_.Used / 1GB), 2)
        Write-Host ("  {0}: free={1} GB  used={2} GB" -f $_.Name, $freeGb, $usedGb)
    }
}

Write-Host "================================================"
Write-Host "  TAN / SDM_Data disk reclaim"
Write-Host "  Repo: $repo"
Write-Host "================================================"
Write-Host "Disk BEFORE:"
Show-Disks

if ($KillOrphanSync) {
    Write-Host ""
    Write-Host "Stopping orphan sync_ticket_analysis_new_sftp processes…" -ForegroundColor Yellow
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and (
                $_.CommandLine -match 'sync_ticket_analysis_new_sftp' -or
                $_.CommandLine -match 'run_tan_sftp_cycle'
            )
        } |
        ForEach-Object {
            Write-Host ("  Kill PID {0}" -f $_.ProcessId)
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    Start-Sleep -Seconds 2
}

Write-Host ""
Write-Host "Clear stuck DB import + cooldown…"
& $py manage.py clear_tan_stuck_import --force 2>&1 | ForEach-Object { Write-Host $_ }

Write-Host ""
Write-Host "Cleanup SDM_Data leftovers + gzip CSVs + pipeline staging…"
$code = @"
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
django.setup()
from services.ticket_analysis_new_sftp import (
    cleanup_sdm_cache_dir, compress_sdm_cache_csvs, local_sdm_cache_dir,
)
from services.ticket_analysis_new_pipeline import cleanup_pipeline_staging_runs
from services.ticket_analysis_new_import_guard import (
    clear_fail_cooldown, force_fail_running_imports,
)
force_fail_running_imports(reason='Disk reclaim script cleared stuck import.')
clear_fail_cooldown()
dest = local_sdm_cache_dir()
print('SDM_Data=', dest)
print('cleanup=', cleanup_sdm_cache_dir(dest))
"@
if (-not $SkipCompress) {
    $code += "`nprint('compress=', compress_sdm_cache_csvs(dest))"
}
$code += "`nprint('staging=', cleanup_pipeline_staging_runs(keep_latest=1))"
if ($Aggressive) {
    $code += @"

# Drop very old subprocess / cycle logs under ops\logs (keep 7 days)
from pathlib import Path
import time
log_dir = Path(r'$repo') / 'ops' / 'logs'
now = time.time()
removed = 0
if log_dir.is_dir():
    for p in log_dir.glob('tan_sftp_*.log'):
        try:
            if now - p.stat().st_mtime > 7 * 86400:
                p.unlink()
                removed += 1
        except OSError:
            pass
print('old_logs_removed=', removed)
"@
}

& $py -c $code 2>&1 | ForEach-Object { Write-Host $_ }

# Incoming folder size report
$sdm = Join-Path $repo "services\SDM_Data"
if (Test-Path $sdm) {
    $bytes = (Get-ChildItem $sdm -Recurse -File -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum
    Write-Host ("SDM_Data size after: {0:N2} GB" -f ($bytes / 1GB))
}

Write-Host ""
Write-Host "Disk AFTER:"
Show-Disks
Write-Host ""
Write-Host "NEXT:" -ForegroundColor Cyan
Write-Host "  1) Restart Waitress: .\ops\scripts\start_app_backend.ps1"
Write-Host "  2) Prefer Task Scheduler for SFTP; set sync_enabled=0 in Management if loop returns"
Write-Host "  3) If SQL disk (D:) on 10.19.159.82 is full: shrink WF_log (fix_wf_log_1tb.ps1)"
Write-Host "DONE"
