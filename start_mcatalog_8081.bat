@echo off
cd /d "%~dp0"
echo Freeing port 8081 (ignores TIME_WAIT)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0kill_port_8081.ps1"
if errorlevel 1 (
  echo Port 8081 still has a LISTENER. Fix IIS binding then retry.
  pause
  exit /b 1
)
set HOST=0.0.0.0
set PORT=8081
set ALLOW_PORT_8081=1
set PORT_AUTO=0
echo Starting mcatalog on 0.0.0.0:8081 ...
python serve.py
pause