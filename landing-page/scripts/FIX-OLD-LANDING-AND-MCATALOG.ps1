# Quick fix for:
#  1) ics-reports.mci.ir shows OLD landing instead of new Next.js portal
#  2) mcatalog /app/services -> 500.19 because ServiceManager web.config has encoding=utf-16
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\FIX-OLD-LANDING-AND-MCATALOG.ps1
$here = Split-Path -Parent $PSCommandPath
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "REPAIR-ALL.ps1")
exit $LASTEXITCODE
