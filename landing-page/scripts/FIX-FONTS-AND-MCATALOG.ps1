# Quick fix: fonts (/fonts) proxy + unlock IIS handlers for MCatalog
# Prefer running full FIX-FINAL.ps1; this is a thin wrapper.
$here = Split-Path -Parent $PSCommandPath
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "FIX-FINAL.ps1")
exit $LASTEXITCODE
