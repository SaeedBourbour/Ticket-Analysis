# Ticket Analysis New — SFTP page actions (CLI, when the UI is stuck / log full).
#
# Same operations as the SFTP Management page buttons:
#   Clear history          → delete import-run history rows (NOT ticket data)
#   Dry-run plan           → diagnose WF log + print BACKUP/SHRINK plan
#   Run BACKUP + shrink    → BACKUP LOG on SQL host path, then DBCC SHRINKFILE
#
# Usage (from ServiceManager app root, WF venv recommended):
#
#   # 1) Clear SFTP Event history (+ force-fail stuck "running" imports)
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\tan_sftp_page_actions.ps1 -ClearHistory
#
#   # 2) Dry-run plan only (safe)
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\tan_sftp_page_actions.ps1 -DryRunPlan
#
#   # 3) Execute BACKUP LOG + shrink (path must exist ON SQL SERVER 10.19.159.82)
#   #    Prefer a drive WITH FREE SPACE (F:\BackupWF). Never D:\MSSQL\Data when full.
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\tan_sftp_page_actions.ps1 -ExecuteShrink `
#       -BackupPath "F:\BackupWF\WF_log_emergency.trn" -TargetMb 2048
#
#   # All three in order (recommended when log is full and UI is unusable)
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\tan_sftp_page_actions.ps1 -All `
#       -BackupPath "F:\BackupWF\WF_log_emergency.trn" -TargetMb 2048
#
#   # LAST RESORT if F: (and every other drive) also has no room for .trn:
#   .\ops\scripts\tan_sftp_page_actions.ps1 -ExecuteShrink -EmergencySimple -TargetMb 2048
#   Then immediately FULL backup the DB on a free drive.
#
# Emergency SSMS (on SQL host 82): ops\sql\wf_log_shrink_emergency.sql

param(
    [switch]$ClearHistory,
    [switch]$DryRunPlan,
    [switch]$ExecuteShrink,
    [switch]$All,
    [switch]$ForceStuck = $true,
    [switch]$EmergencySimple,
    [string]$BackupPath = "",
    [int]$TargetMb = 2048,
    # Typo alias (common): -TagetMb
    [int]$TagetMb = 0,
    [string]$DbHost = ""
)

if ($TagetMb -gt 0) { $TargetMb = $TagetMb }

$ErrorActionPreference = "Stop"

function Resolve-AppRoot {
    $candidates = @(
        "C:\NewProject\ServiceManager\ServiceManager",
        (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent),
        (Get-Location).Path
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path (Join-Path $c "manage.py"))) { return (Resolve-Path $c).Path }
    }
    throw "manage.py not found. cd to ServiceManager app root first."
}

function Resolve-Python([string]$root) {
    foreach ($p in @(
        "C:\NewProject\WF\Scripts\python.exe",
        (Join-Path $root "..\WF\Scripts\python.exe"),
        (Join-Path $root "..\..\WF\Scripts\python.exe"),
        "H:\WF_Project_Phaze01\WF_Final\WF\Scripts\python.exe"
    )) {
        if (Test-Path $p) { return (Resolve-Path $p).Path }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "python not found (activate WF venv or install path)."
}

if ($All) {
    $ClearHistory = $true
    $DryRunPlan = $true
    $ExecuteShrink = $true
}

if (-not ($ClearHistory -or $DryRunPlan -or $ExecuteShrink)) {
    Write-Host @"
Ticket Analysis New — SFTP page actions
=======================================
Pick at least one switch:

  -ClearHistory     Clear Event / run history (keeps ticket data)
  -DryRunPlan       Show WF log size + BACKUP/SHRINK plan
  -ExecuteShrink    Run BACKUP LOG + shrink (long; needs SQL-host path)
  -All              ClearHistory → DryRunPlan → ExecuteShrink

Examples:
  .\ops\scripts\tan_sftp_page_actions.ps1 -ClearHistory
  .\ops\scripts\tan_sftp_page_actions.ps1 -DryRunPlan
  .\ops\scripts\tan_sftp_page_actions.ps1 -ExecuteShrink -BackupPath "F:\Backup\WF\WF_log_emergency.trn"
  .\ops\scripts\tan_sftp_page_actions.ps1 -All -BackupPath "F:\Backup\WF\WF_log_emergency.trn"
"@
    exit 1
}

$root = Resolve-AppRoot
Set-Location $root
$py = Resolve-Python $root

if ($DbHost) {
    $env:DB_HOST = $DbHost
    if (-not $env:MAGICDATA_DB_HOST) { $env:MAGICDATA_DB_HOST = $DbHost }
    if (-not $env:SDM_MOJ_DB_HOST) { $env:SDM_MOJ_DB_HOST = $DbHost }
}

# Ops default when not on DESKTOP-* and DB_HOST unset
$computer = [string]$env:COMPUTERNAME
if (-not $env:DB_HOST -and $computer -notmatch '(?i)^DESKTOP-') {
    $env:DB_HOST = "10.19.159.82"
    $env:MAGICDATA_DB_HOST = $env:DB_HOST
    $env:SDM_MOJ_DB_HOST = $env:DB_HOST
}

if (-not $BackupPath) {
    $BackupPath = if ($env:WF_LOG_BACKUP_DISK_PATH) {
        $env:WF_LOG_BACKUP_DISK_PATH
    } else {
        # Prefer F: on SQL host — D:\MSSQL\Data is often full (OS error 112).
        "F:\BackupWF\WF_log_emergency.trn"
    }
}
if ($BackupPath -match '(?i)^[Dd]:\\MSSQL') {
    Write-Warning "BackupPath looks like the LDF volume ($BackupPath) — often FULL. Prefer F:\BackupWF\… on SQL host 82."
}

Write-Host "================================================" -ForegroundColor Cyan
Write-Host "  TAN SFTP page actions (CLI)"
Write-Host "  App root : $root"
Write-Host "  Python   : $py"
Write-Host "  DB_HOST  : $(if ($env:DB_HOST) { $env:DB_HOST } else { '(settings default)' })"
Write-Host "  Backup   : $BackupPath   (must exist on SQL Server host)"
Write-Host "  TargetMB : $TargetMb"
Write-Host "================================================"

# Django accepts --skip-checks only AFTER the subcommand name
# (manage.py --skip-checks <cmd> → Unknown command: '--skip-checks').

function Ensure-ClearTanSftpHistoryCommand {
    param([string]$AppRoot)
    $dest = Join-Path $AppRoot "services\management\commands\clear_tan_sftp_history.py"
    if (Test-Path -LiteralPath $dest) { return $dest }

    $srcCandidates = @(
        (Join-Path $PSScriptRoot "..\..\services\management\commands\clear_tan_sftp_history.py"),
        "H:\WF_Project_Phaze01\WF_Final\ServiceManager\services\management\commands\clear_tan_sftp_history.py"
    )
    foreach ($src in $srcCandidates) {
        if (Test-Path -LiteralPath $src) {
            New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
            Copy-Item -LiteralPath $src -Destination $dest -Force
            Write-Host "Installed missing command → $dest" -ForegroundColor Yellow
            return $dest
        }
    }

    # Embed minimal command if source tree is unavailable on this host.
    New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
    @'
"""Clear TAN SFTP Event history (UI Clear history)."""
from django.core.management.base import BaseCommand, CommandError
from services.models import TicketAnalysisNewImportRun
from services.ticket_analysis_new_import_guard import (
    force_fail_running_imports, reclaim_stuck_running_imports,
)
from services.ticket_analysis_new_source import get_or_create_ta_new_config

class Command(BaseCommand):
    help = "Clear TAN SFTP import run history rows (not ticket data)."

    def add_arguments(self, parser):
        parser.add_argument("--force-stuck", action="store_true")
        parser.add_argument("--stuck-minutes", type=int, default=20)
        parser.add_argument("--delete-active-batch", action="store_true")

    def handle(self, *args, **options):
        if options["force_stuck"]:
            n = force_fail_running_imports(
                reason="Cancelled via manage.py clear_tan_sftp_history --force-stuck",
            )
            self.stdout.write(self.style.WARNING(f"Force-failed running imports: {n}"))
        else:
            n = reclaim_stuck_running_imports(stuck_minutes=options["stuck_minutes"])
            self.stdout.write(f"Reclaimed stuck imports: {n}")
        if TicketAnalysisNewImportRun.objects.filter(status="running").exists():
            raise CommandError("Import still running — re-run with --force-stuck")
        cfg = get_or_create_ta_new_config()
        active = (cfg.active_batch_id or "").strip()
        keep_active = not options["delete_active_batch"]
        qs = TicketAnalysisNewImportRun.objects.exclude(status="running")
        if keep_active and active:
            qs = qs.exclude(batch_id=active)
        if not qs.exists():
            self.stdout.write(self.style.SUCCESS("No run history to clear."))
            return
        deleted, _ = qs.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Cleared {deleted} run history record(s). kept_active_batch={keep_active and bool(active)}. "
            "Imported SFTP/ticket data was NOT deleted."
        ))
'@ | Set-Content -LiteralPath $dest -Encoding UTF8
    Write-Host "Wrote embedded clear_tan_sftp_history.py → $dest" -ForegroundColor Yellow
    return $dest
}

function Invoke-ClearTanSftpHistory {
    param([string]$Python, [string]$AppRoot, [bool]$Force)

    Ensure-ClearTanSftpHistoryCommand -AppRoot $AppRoot | Out-Null

    # Always go through manage.py so ServiceManager is on sys.path (cwd = app root).
    $histArgs = @("manage.py", "clear_tan_sftp_history", "--skip-checks")
    if ($Force) { $histArgs += "--force-stuck" }
    & $Python @histArgs
    if ($LASTEXITCODE -ne 0) {
        # Fallback: manage.py shell (no temp file under %TEMP% short-path issues)
        Write-Host "manage.py clear_tan_sftp_history failed — trying shell fallback…" -ForegroundColor Yellow
        $forcePy = if ($Force) { "True" } else { "False" }
        $code = @"
from services.models import TicketAnalysisNewImportRun
from services.ticket_analysis_new_import_guard import force_fail_running_imports, reclaim_stuck_running_imports
from services.ticket_analysis_new_source import get_or_create_ta_new_config
force = $forcePy
if force:
    print('Force-failed running imports:', force_fail_running_imports(reason='CLI Clear history shell fallback'))
else:
    print('Reclaimed stuck imports:', reclaim_stuck_running_imports(stuck_minutes=20))
if TicketAnalysisNewImportRun.objects.filter(status='running').exists():
    raise SystemExit('Import still running — re-run with -ForceStuck')
cfg = get_or_create_ta_new_config()
active = (cfg.active_batch_id or '').strip()
qs = TicketAnalysisNewImportRun.objects.exclude(status='running')
if active:
    qs = qs.exclude(batch_id=active)
deleted = qs.delete()[0] if qs.exists() else 0
print(f'Cleared {deleted} run history record(s). kept_active_batch={bool(active)}. Ticket data NOT deleted.')
"@
        & $Python manage.py shell --skip-checks -c $code
        if ($LASTEXITCODE -ne 0) { throw "Clear history failed: $LASTEXITCODE" }
    }
}

if ($ClearHistory) {
    Write-Host ""
    Write-Host "=== Clear history (Event runs) ===" -ForegroundColor Cyan
    Invoke-ClearTanSftpHistory -Python $py -AppRoot $root -Force ([bool]$ForceStuck)
}

if ($DryRunPlan) {
    Write-Host ""
    Write-Host "=== Dry-run plan (WF transaction log) ===" -ForegroundColor Cyan
    Write-Host "Requested BACKUP path on SQL host 82: $BackupPath" -ForegroundColor Cyan
    $dryArgs = @(
        "manage.py", "wf_log_maintenance", "--skip-checks",
        "--target-mb", "$TargetMb", "--backup-path", $BackupPath
    )
    if ($EmergencySimple) { $dryArgs += "--emergency-simple" }
    & $py @dryArgs
    if ($LASTEXITCODE -ne 0) { throw "wf_log_maintenance dry-run failed: $LASTEXITCODE" }
}

if ($ExecuteShrink) {
    Write-Host ""
    if ($EmergencySimple) {
        Write-Host "=== EXECUTE EMERGENCY SIMPLE + SHRINK ===" -ForegroundColor Red
        Write-Host "Breaks point-in-time log chain. Take FULL DB backup immediately after." -ForegroundColor Red
    } else {
        Write-Host "=== EXECUTE BACKUP LOG + SHRINK ===" -ForegroundColor Yellow
        Write-Host "BACKUP target (SQL host 82): $BackupPath" -ForegroundColor Yellow
        Write-Host "Folder must exist and have FREE SPACE for compressed .trn (not on full D:)." -ForegroundColor Yellow
    }
    Write-Host "Can take a long time on a ~TB log. Do not close this window." -ForegroundColor Yellow
    Write-Host "SSMS fallback on SQL host: ops\sql\wf_log_shrink_emergency.sql" -ForegroundColor Yellow

    $execArgs = @(
        "manage.py", "wf_log_maintenance", "--skip-checks",
        "--execute", "--target-mb", "$TargetMb", "--backup-path", $BackupPath
    )
    if ($EmergencySimple) { $execArgs += "--emergency-simple" }
    & $py @execArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        Write-Host "FAILED. If error 112 (disk full):" -ForegroundColor Red
        Write-Host "  1) On SQL host 82, create/free space under F:\BackupWF (or another drive)." -ForegroundColor Red
        Write-Host "  2) Re-run with that path, OR last resort:" -ForegroundColor Red
        Write-Host "     .\ops\scripts\tan_sftp_page_actions.ps1 -ExecuteShrink -EmergencySimple -TargetMb 2048" -ForegroundColor Red
        throw "wf_log_maintenance --execute failed: $LASTEXITCODE"
    }

    Write-Host ""
    Write-Host "=== Re-check log size ===" -ForegroundColor Cyan
    & $py manage.py wf_log_maintenance --skip-checks --target-mb $TargetMb --backup-path $BackupPath
}

Write-Host ""
Write-Host "DONE." -ForegroundColor Green
Write-Host "UI: /app/services/ticket-analysis-new/sftp/  (or ops public /app/... path)"
