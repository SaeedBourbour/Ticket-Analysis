# Apply Todo List migration 0112 (countdown columns + work-log tables).
# Run from app root with Waitress stopped or while running (DDL is online-safe):
#
#   powershell -ExecutionPolicy Bypass -File .\ops\scripts\apply_todo_0112_schema.ps1

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repo

$py = "C:\NewProject\WF\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $py) { throw "python not found" }

Write-Host "Repo: $repo"
Write-Host "Applying django migrate services 0112 …" -ForegroundColor Cyan
& $py manage.py migrate services 0112_todo_countdown_assignee_worklog --skip-checks
if ($LASTEXITCODE -ne 0) {
    Write-Warning "migrate failed — trying raw SQL fallback"
    $sql = Join-Path $PSScriptRoot "..\sql\0112_todo_countdown_assignee_worklog.sql"
    if (-not (Test-Path $sql)) { throw "Missing $sql" }
    & $py -c @"
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
django.setup()
from django.db import connection
from pathlib import Path
sql = Path(r'''$sql''').read_text(encoding='utf-8-sig')
batches = []
buf = []
for line in sql.splitlines():
    if line.strip().upper() == 'GO':
        chunk = '\n'.join(buf).strip()
        if chunk: batches.append(chunk)
        buf = []
    else:
        buf.append(line)
chunk = '\n'.join(buf).strip()
if chunk: batches.append(chunk)
with connection.cursor() as cur:
    for i, b in enumerate(batches, 1):
        print(f'batch {i}/{len(batches)} …')
        cur.execute(b)
print('SQL fallback OK')
"@
}

Write-Host "DONE. Restart Waitress / refresh /app/services/todos/" -ForegroundColor Green
