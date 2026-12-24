# Pack SDM refresh + Power BI FAST deploy kit for ops transfer.
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\pack_sdm_pbi_ops.ps1
# Optional:
#   .\ops\scripts\pack_sdm_pbi_ops.ps1 -IncludeSdmData

param(
    [switch]$IncludeSdmData
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$stamp = Get-Date -Format "yyyyMMdd_HHmm"
$outDir = Join-Path $repo "offline_packages\publish_ops_sdm_pbi_$stamp"
$zip = "$outDir.zip"

if (Test-Path $outDir) { Remove-Item $outDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

function Ensure-Dir([string]$p) {
    New-Item -ItemType Directory -Force -Path $p | Out-Null
}

function Copy-Safe([string]$from, [string]$to) {
    if (-not (Test-Path $from)) {
        Write-Warning "Missing: $from"
        return
    }
    Ensure-Dir (Split-Path $to)
    Copy-Item $from $to -Force -Recurse
}

Write-Host "Packing SDM/PBI ops kit -> $outDir" -ForegroundColor Cyan

# README
Copy-Safe (Join-Path $repo "ops\OPS_SDM_REFRESH_PBI_20261028_FA.txt") (Join-Path $outDir "READ_ME_FIRST_FA.txt")

# Import + related scripts
Ensure-Dir (Join-Path $outDir "ops\scripts")
@(
    "import_sdm_data_local.ps1",
    "pack_sdm_pbi_ops.ps1"
) | ForEach-Object {
    Copy-Safe (Join-Path $repo "ops\scripts\$_") (Join-Path $outDir "ops\scripts\$_")
}

# SQL helpers
Ensure-Dir (Join-Path $outDir "ops\sql")
@(
    "deploy_tan_pbi_report_views_FAST.sql",
    "deploy_tan_pbi_report_views.sql"
) | ForEach-Object {
    Copy-Safe (Join-Path $repo "ops\sql\$_") (Join-Path $outDir "ops\sql\$_")
}

# TAN / PBI Python code needed on ops
$pyFiles = @(
    "services\ticket_analysis_new_sync.py",
    "services\ticket_analysis_new_import.py",
    "services\ticket_analysis_new_pipeline.py",
    "services\ticket_analysis_new_relational.py",
    "services\ticket_analysis_new_combined_sql.py",
    "services\ticket_analysis_new_type_views.py",
    "services\ticket_analysis_new_all_tickets_queue.py",
    "services\ticket_analysis_new_page_materialize.py",
    "services\ticket_analysis_new_pbi_views.py",
    "services\ticket_analysis_new_bi_capacity_fast.py",
    "services\ticket_analysis_new_queue_refresh.py",
    "services\management\commands\sync_ticket_analysis_new_sftp.py",
    "services\management\commands\clear_tan_stuck_import.py",
    "services\management\commands\refresh_tan_dashboard_data.py",
    "services\management\commands\deploy_tan_pbi_report_views.py",
    "services\management\commands\deploy_tan_combined_views.py",
    "ServiceManager\settings.py"
)
foreach ($rel in $pyFiles) {
    Copy-Safe (Join-Path $repo $rel) (Join-Path $outDir $rel)
}

if ($IncludeSdmData) {
    $src = Join-Path $repo "services\SDM_Data"
    $dst = Join-Path $outDir "services\SDM_Data"
    if (Test-Path $src) {
        Write-Host "Including SDM_Data CSVs (large)…" -ForegroundColor Yellow
        Ensure-Dir $dst
        Copy-Item (Join-Path $src "*.csv") $dst -Force
    }
} else {
    Ensure-Dir (Join-Path $outDir "services\SDM_Data")
    Set-Content -Path (Join-Path $outDir "services\SDM_Data\PUT_CSV_FILES_HERE.txt") -Value @(
        "Copy the SDM CSV export into this folder on the ops server,",
        "or pass -SdmDir to import_sdm_data_local.ps1.",
        "",
        "Then run:",
        "  powershell -ExecutionPolicy Bypass -File .\ops\scripts\import_sdm_data_local.ps1"
    )
}

if (Test-Path $zip) { Remove-Item $zip -Force }
# Compress-Archive hangs / OOMs on multi-GB SDM packs; Windows tar (libarchive) is reliable.
Push-Location (Split-Path $outDir)
try {
    & tar.exe -a -cf (Split-Path $zip -Leaf) (Split-Path $outDir -Leaf)
    if ($LASTEXITCODE -ne 0) { throw "tar zip failed: $LASTEXITCODE" }
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "ZIP ready:" -ForegroundColor Green
Write-Host "  $zip"
Write-Host "Folder:"
Write-Host "  $outDir"
