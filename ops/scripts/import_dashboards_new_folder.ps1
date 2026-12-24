# Stage CSVs from E:\Dashboards\New folder as a new SFTP-style drop, then import.
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\import_dashboards_new_folder.ps1
#   .\ops\scripts\import_dashboards_new_folder.ps1 -SourceDir "E:\Dashboards\New folder"
#   .\ops\scripts\import_dashboards_new_folder.ps1 -SkipBi

param(
    [string]$SourceDir = "E:\Dashboards\New folder",
    [string]$SdmDir = "",
    [switch]$SkipBi,
    [switch]$SkipCopy
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

if (-not $SdmDir) {
    $SdmDir = Join-Path $repo "services\SDM_Data"
}

if (-not (Test-Path -LiteralPath $SourceDir)) {
    throw "Source folder not found: $SourceDir  (map/attach E: drive in this session first)"
}
if (-not (Test-Path -LiteralPath $SdmDir)) {
    New-Item -ItemType Directory -Force -Path $SdmDir | Out-Null
}

$incoming = Join-Path $SdmDir "_incoming"
New-Item -ItemType Directory -Force -Path $incoming | Out-Null

$expected = @(
    'NF_SYS_PROCESS.csv',
    'NF_SYS_PROCESS_RECORD.csv',
    'TBL_DATASTORE.csv',
    'TBL_FORMCONF_OPTIONS.csv',
    'TBL_UM_GROUP.csv',
    'TBL_UM_USER.csv',
    'TBL_WFNR_DATASOURCE.csv',
    'TBL_WFOPS_DATASOURCE.csv',
    'TBL_WFOSR_DATASOURCE.csv',
    'TBL_WFPMR_DATASOURCE.csv',
    'TBL_WFPSR_DATASOURCE.csv',
    'TBL_WFVMR_DATASOURCE.csv',
    'TBL_WF_TABLECOMPONENT_INFO.csv'
)
$optional = @(
    'TBL_WFNSI_DATASOURCE.csv',
    'TBL_WFVDI_DATASOURCE.csv'
)

Write-Host "================================================"
Write-Host "  TAN local drop  (SFTP-style)"
Write-Host "  Source: $SourceDir"
Write-Host "  SDM:    $SdmDir"
Write-Host "================================================"

$srcFiles = Get-ChildItem -LiteralPath $SourceDir -Recurse -File -ErrorAction Stop |
    Where-Object { $_.Extension -match '(?i)^\.(csv|gz)$' -or $_.Name -match '(?i)\.csv(\.gz)?$' }

if (-not $srcFiles -or $srcFiles.Count -eq 0) {
    # also accept plain files without recurse if path has only flat CSVs
    $srcFiles = Get-ChildItem -LiteralPath $SourceDir -File | Where-Object {
        $_.Name -match '(?i)\.csv(\.gz)?$'
    }
}

Write-Host ("Found {0} CSV file(s) under source." -f @($srcFiles).Count)
$byName = @{}
foreach ($f in $srcFiles) {
    $key = $f.Name
    # Prefer top-level / newest when duplicates
    if (-not $byName.ContainsKey($key) -or $f.LastWriteTime -gt $byName[$key].LastWriteTime) {
        $byName[$key] = $f
    }
}

$coreFound = @()
$coreMissing = @()
foreach ($name in $expected) {
    if ($byName.ContainsKey($name)) { $coreFound += $name } else { $coreMissing += $name }
}
$extra = @($byName.Keys | Where-Object {
    ($_ -notin $expected) -and ($_ -notin $optional) -and ($_ -match '(?i)\.csv$')
})

Write-Host ("Core present:  {0}/{1}" -f $coreFound.Count, $expected.Count)
if ($coreMissing.Count) {
    Write-Warning ("Core missing: {0}" -f ($coreMissing -join ', '))
}
if ($extra.Count) {
    Write-Host ("Extra CSVs (also imported): {0}" -f ($extra -join ', '))
}

if (-not $SkipCopy) {
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $copied = 0
    foreach ($name in @($byName.Keys)) {
        $src = $byName[$name]
        $destFinal = Join-Path $SdmDir $name
        $destIncoming = Join-Path $incoming ("{0}.{1}.part" -f $name, $stamp)
        Write-Host ("  COPY  {0}  ({1:N0} bytes)" -f $name, $src.Length)
        Copy-Item -LiteralPath $src.FullName -Destination $destIncoming -Force
        # Atomic-ish promote into SDM_Data (same pattern as SFTP finalize)
        $tmp = Join-Path $SdmDir ("{0}.{1}.swap" -f $name, $stamp)
        Copy-Item -LiteralPath $destIncoming -Destination $tmp -Force
        Move-Item -LiteralPath $tmp -Destination $destFinal -Force
        Remove-Item -LiteralPath $destIncoming -Force -ErrorAction SilentlyContinue
        $copied++
    }
    Write-Host ("Staged {0} file(s) into SDM_Data (+ _incoming)." -f $copied)
} else {
    Write-Host "SkipCopy: using existing SDM_Data contents."
}

$env:TAN_SFTP_ALLOW_LOCAL_SOURCE = "1"
$py = Join-Path $repo "..\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $py) { throw "python not found" }

Write-Host "Python: $py"
Write-Host "Clearing stuck import lease (if any)…"
& $py manage.py clear_tan_stuck_import --skip-checks --force
if ($LASTEXITCODE -ne 0) { Write-Warning "clear_tan_stuck_import exit $LASTEXITCODE" }

Write-Host "Full sync from local folder → dbo.tan_sftp_* …"
& $py manage.py sync_ticket_analysis_new_sftp --skip-checks --full --local-dir $SdmDir
if ($LASTEXITCODE -ne 0) {
    Write-Warning "sync_ticket_analysis_new_sftp failed ($LASTEXITCODE) — falling back to import_tan_sdm_folder"
    & $py manage.py import_tan_sdm_folder --skip-checks --local-dir $SdmDir
    if ($LASTEXITCODE -ne 0) { throw "import_tan_sdm_folder failed: $LASTEXITCODE" }
}

if (-not $SkipBi) {
    Write-Host "Refreshing live / BI surfaces…"
    & $py manage.py refresh_tan_dashboard_data --skip-checks
    & $py manage.py deploy_tan_pbi_report_views --skip-checks
}

Write-Host "DONE. Ticket Analysis New tables updated from: $SourceDir" -ForegroundColor Green
