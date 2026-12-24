# Register Windows Task Scheduler jobs for TAN SFTP cycle every 6 hours
# starting at 05:30 local (slots: 05:30 / 11:30 / 17:30 / 23:30).
#
# Run as Administrator once on the ops app server:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\install_tan_sftp_schedule.ps1

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$script = Join-Path $PSScriptRoot "run_tan_sftp_cycle.ps1"
if (-not (Test-Path $script)) { throw "Missing $script" }

$taskName = "TAN_SFTP_Cycle_6h"
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument ("-NoProfile -ExecutionPolicy Bypass -File `"{0}`" -Full" -f $script) `
    -WorkingDirectory $repo

$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At "05:30"),
    (New-ScheduledTaskTrigger -Daily -At "11:30"),
    (New-ScheduledTaskTrigger -Daily -At "17:30"),
    (New-ScheduledTaskTrigger -Daily -At "23:30")
)

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 5) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal `
    -UserId "SYSTEM" `
    -LogonType ServiceAccount `
    -RunLevel Highest

Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $triggers `
    -Settings $settings `
    -Principal $principal `
    -Description "Ticket Analysis New: SFTP to SDM_Data to All Tickets / Reject live (every 6h from 05:30)" | Out-Null

Write-Host "Registered scheduled task: $taskName" -ForegroundColor Green
Write-Host "  Script : $script"
Write-Host "  Slots  : 05:30 / 11:30 / 17:30 / 23:30 (local)"
Write-Host "  Log dir: $(Join-Path $repo 'ops\logs')"
Write-Host ""
Write-Host "Test now:"
Write-Host "  powershell -ExecutionPolicy Bypass -File `"$script`""
Write-Host "Or:"
Write-Host "  Start-ScheduledTask -TaskName $taskName"
