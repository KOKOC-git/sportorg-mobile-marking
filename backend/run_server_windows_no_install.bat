@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo Starting Мобильная отметка server without installing packages...
echo Admin panel: http://127.0.0.1:8080/admin
echo.
start "" "http://127.0.0.1:8080/admin"
py -3 server.py --host 0.0.0.0 --port 8080
if not errorlevel 1 goto END
python server.py --host 0.0.0.0 --port 8080
if not errorlevel 1 goto END
python3 server.py --host 0.0.0.0 --port 8080

:END
echo.
echo Server stopped or Python was not found.
pause
