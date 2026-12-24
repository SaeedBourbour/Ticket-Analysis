# Fix WinError 5 / stuck SFTP sync on ops SDM_Data.
# Run as Administrator on the app server.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_ops_sftp_access_denied.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_ops_sftp_access_denied.ps1 -StopWaitress

param(
    [switch]$StopWaitress
)

$ErrorActionPreference = "Continue"
$root = "C:\NewProject\ServiceManager\ServiceManager"
if (-not (Test-Path (Join-Path $root "manage.py"))) {
    $root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
}
$sdm = Join-Path $root "services\SDM_Data"
$incoming = Join-Path $sdm "_incoming"
$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "SDM_Data: $sdm" -ForegroundColor Cyan
if (-not (Test-Path $sdm)) { throw "Missing $sdm" }

# 0) Optional: stop Waitress so CSV replace is not blocked
if ($StopWaitress) {
    Write-Host ""
    Write-Host "=== Stopping Waitress / serve.py python processes ===" -ForegroundColor Yellow
    $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '^(python|pythonw|waitress)\.exe$' -and
            $_.CommandLine -and
            (
                $_.CommandLine -match 'serve\.py' -or
                $_.CommandLine -match 'waitress' -or
                $_.CommandLine -match 'runserver'
            )
        }
    if (-not $procs) {
        Write-Host "No matching Waitress/serve.py process found (OK)."
    } else {
        foreach ($p in $procs) {
            Write-Host ("Stopping PID {0}: {1}" -f $p.ProcessId, $p.CommandLine.Substring(0, [Math]::Min(120, $p.CommandLine.Length)))
            try {
                Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
                Write-Host "  stopped."
            } catch {
                Write-Warning ("  could not stop PID {0}: {1}" -f $p.ProcessId, $_)
            }
        }
        Start-Sleep -Seconds 2
    }
}

# 1) Remove download lock
$lock = Join-Path $sdm ".tan_sftp_download.lock"
if (Test-Path $lock) {
    Remove-Item $lock -Force -ErrorAction SilentlyContinue
    Write-Host "Removed lock"
} else {
    Write-Host "No download lock present"
}

# 2) Remove leftover part/bak/swap files (incl. _incoming staging)
$locked = @()
$scanDirs = @($sdm)
if (Test-Path $incoming) { $scanDirs += $incoming }

foreach ($dir in $scanDirs) {
    Get-ChildItem $dir -File -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match '\.(part|bak|new|swap|ready)\.' -or
            $_.Name -like '*.csv.part*' -or
            $_.Name -like '*.csv.swap.*' -or
            $_.Name -like '*.csv.bak.*'
        } |
        ForEach-Object {
            $path = $_.FullName
            $name = $_.Name
            try {
                Remove-Item -LiteralPath $path -Force -ErrorAction Stop
                Write-Host "Removed $name"
            } catch {
                $locked += $name
                Write-Warning "Still locked (in use): $name"
            }
        }
}

if ($locked.Count -gt 0) {
    Write-Host ""
    Write-Host "LOCKED FILES (another process holds them):" -ForegroundColor Yellow
    $locked | ForEach-Object { Write-Host "  - $_" }
    Write-Host ""
    Write-Host "Who may hold them:" -ForegroundColor Yellow
    Write-Host "  1) Waitress / python serve.py  (most common)"
    Write-Host "  2) Antivirus realtime scanner"
    Write-Host "  3) Explorer window open on SDM_Data"
    Write-Host ""
    Write-Host "Do this now:" -ForegroundColor Cyan
    Write-Host "  A) Re-run WITH -StopWaitress:"
    Write-Host "       powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_ops_sftp_access_denied.ps1 -StopWaitress"
    Write-Host "  B) Exclude SDM_Data from antivirus realtime scan"
    Write-Host "  C) Close Explorer windows open on SDM_Data"
    Write-Host "  D) Then: fix_all_tickets_live.ps1  (or Force full sync)"
    Write-Host ""
    Write-Host "Quick: list python processes:"
    Write-Host "  Get-Process python*, waitress* -ErrorAction SilentlyContinue | Format-Table Id,ProcessName,Path"
} else {
    Write-Host "No locked leftover part/swap/bak files." -ForegroundColor Green
}

# 3) Clear stuck import rows in DB
Set-Location $root
& $py manage.py clear_tan_stuck_import --force --skip-checks 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "clear_tan_stuck_import not available or failed - OK if already clear"
} else {
    Write-Host "Stuck import rows cleared"
}

Write-Host ""
Write-Host "IMPORTANT:" -ForegroundColor Yellow
Write-Host "  - Exclude this folder from antivirus realtime scan:"
Write-Host "      $sdm"
Write-Host "  - Also exclude staging folder:"
Write-Host "      $incoming"
Write-Host "  - Close Explorer windows open on SDM_Data"
Write-Host "  - Do NOT run deploy_tan_pbi / BI materialize while SFTP sync runs"
Write-Host "  - Copy fixed Python modules, then restart Waitress"
Write-Host "  - Quick live catch-up (when SQL already has newer tickets):"
Write-Host "      python manage.py refresh_tan_dashboard_data --skip-checks"
Write-Host "  - Full path:"
Write-Host "      powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_all_tickets_live.ps1"
Write-Host "  - Or: python manage.py sync_ticket_analysis_new_sftp --full --skip-checks"
