# Fix PermissionError on logs\info.log / activity.log (OPS)
# Run as Administrator from ServiceManager root:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\fix_logs_permission.ps1

$ErrorActionPreference = "Continue"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not (Test-Path (Join-Path $root "serve.py"))) {
    $root = "C:\NewProject\ServiceManager\ServiceManager"
}
Set-Location $root
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null

Write-Host "=== 1) Stop python/Waitress holding log files ===" -ForegroundColor Cyan
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -match 'python' -and
        $_.CommandLine -match 'serve\.py|waitress|ServiceManager'
    } |
    ForEach-Object {
        Write-Host ("Stopping PID {0}" -f $_.ProcessId)
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 2

Write-Host "=== 2) Rename locked / oversized log files ===" -ForegroundColor Cyan
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
@(
    "info.log", "activity.log", "error.log", "warning.log",
    "debug.log", "security.log"
) | ForEach-Object {
    $p = Join-Path $logs $_
    if (Test-Path $p) {
        $dest = Join-Path $logs ("{0}.bak_{1}" -f $_, $stamp)
        try {
            Move-Item -LiteralPath $p -Destination $dest -Force
            Write-Host "Moved $_ -> $(Split-Path $dest -Leaf)"
        } catch {
            Write-Host "Could not move $_ : $($_.Exception.Message)" -ForegroundColor Yellow
            # Last resort: truncate by recreating empty file after delete attempt
            try {
                Remove-Item -LiteralPath $p -Force -ErrorAction Stop
                Write-Host "Deleted $_"
            } catch {
                Write-Host "Still locked: $_ — reboot or close the process holding it." -ForegroundColor Red
            }
        }
    }
}

Write-Host "=== 3) Grant Modify to Everyone on logs (dev/ops box) ===" -ForegroundColor Cyan
icacls $logs /grant "Users:(OI)(CI)M" /T | Out-Null
icacls $logs /grant "Everyone:(OI)(CI)M" /T | Out-Null

Write-Host "=== Done. Restart backend: ===" -ForegroundColor Green
Write-Host "  .\ops\scripts\start_app_backend.ps1"
