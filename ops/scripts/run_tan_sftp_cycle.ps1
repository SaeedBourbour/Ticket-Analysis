# One SFTP to SDM_Data to All Tickets / Reject live cycle.
# Intended for Windows Task Scheduler at 05:30 / 11:30 / 17:30 / 23:30.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\run_tan_sftp_cycle.ps1
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\run_tan_sftp_cycle.ps1 -Full
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\run_tan_sftp_cycle.ps1 -SkipSync
#
# Keep this file ASCII. Windows PowerShell 5.1 reads a UTF-8 file without BOM
# as the ANSI code page, and a UTF-8 dash can break the closing quote.

param(
    [switch]$Full,
    [switch]$SkipSync,
    [switch]$StopWaitress,
    [switch]$WithDescriptions
)

$ErrorActionPreference = "Stop"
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

$logDir = Join-Path $repo "ops\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$log = Join-Path $logDir "tan_sftp_cycle_$stamp.log"

function Write-Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

Write-Log "Repo=$repo"
Write-Log "Python=$py"
Write-Log "Log=$log"

$unlock = Join-Path $PSScriptRoot "fix_ops_sftp_access_denied.ps1"
if (Test-Path $unlock) {
    if ($StopWaitress) {
        Write-Log "Stopping Waitress briefly for file unlock"
        & powershell -ExecutionPolicy Bypass -File $unlock -StopWaitress
    } else {
        & powershell -ExecutionPolicy Bypass -File $unlock
    }
}

$cmdArgs = @("manage.py", "run_tan_sftp_cycle", "--skip-checks")
if ($Full) { $cmdArgs += "--full" }
if ($SkipSync) { $cmdArgs += "--skip-sync" }
if ($WithDescriptions) { $cmdArgs += "--with-descriptions" }

Write-Log ("Running: {0} {1}" -f $py, ($cmdArgs -join " "))

# Python warnings go to stderr. With ErrorAction Stop, "2>&1" turns those
# warnings into terminating NativeCommandError and aborts a healthy sync.
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $py @cmdArgs 2>&1 | ForEach-Object {
    $text = "$_"
    Write-Host $text
    Add-Content -Path $log -Value $text -Encoding UTF8
}
$code = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($null -eq $code) { $code = 1 }
Write-Log "ExitCode=$code"

if ($StopWaitress) {
    Write-Log "NOTE: Waitress was stopped. Start it again for the UI."
}

if ($code -ne 0) { throw "run_tan_sftp_cycle failed: $code" }
Write-Log "DONE"
