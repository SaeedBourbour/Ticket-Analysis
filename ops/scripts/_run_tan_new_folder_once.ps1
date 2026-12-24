$ErrorActionPreference = "Continue"
$logDir = "H:\WF_Project_Phaze01\WF_Final\ServiceManager\ops\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("tan_import_new_folder_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
function W([string]$m) {
    $line = "{0} {1}" -f (Get-Date -Format "o"), $m
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    Write-Host $line
}
try {
    $drives = [IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.TrimEnd('\') }
    W ("START drives={0}" -f ($drives -join ','))
    W ("Source exists? {0}" -f (Test-Path -LiteralPath 'E:\Dashboards\New folder'))
    if (-not (Test-Path -LiteralPath 'E:\Dashboards\New folder')) {
        # Try common remount / explorer-visible alternatives
        foreach ($cand in @(
            'E:\Dashboards\New folder',
            'E:\Dashboards\New Folder',
            '\\localhost\E$\Dashboards\New folder'
        )) {
            W ("probe {0} => {1}" -f $cand, (Test-Path -LiteralPath $cand))
        }
        W "E: not visible — abort"
        exit 2
    }
    Get-ChildItem -LiteralPath 'E:\Dashboards\New folder' | ForEach-Object {
        W ("FILE {0} size={1}" -f $_.Name, $_.Length)
    }
    Set-Location 'H:\WF_Project_Phaze01\WF_Final\ServiceManager'
    & '.\ops\scripts\import_dashboards_new_folder.ps1' 2>&1 | ForEach-Object { W ("$_") }
    W "IMPORT_SCRIPT_EXIT=$LASTEXITCODE"
    exit $LASTEXITCODE
} catch {
    W ("ERROR: {0}" -f $_.Exception.Message)
    exit 1
} finally {
    W ("LOG={0}" -f $log)
}
