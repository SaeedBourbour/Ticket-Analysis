@echo off
cd /d "%~dp0"
set HOST=127.0.0.1
set PORT=8090
set PORT_AUTO=1
set ALLOW_PORT_8081=
echo Starting Waitress on %HOST%:%PORT% (will try next ports if blocked)
python serve.py
pause
