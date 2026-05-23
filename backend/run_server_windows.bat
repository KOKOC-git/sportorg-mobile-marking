@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PYEXE="
set "PYARGS="

py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=py"
    set "PYARGS=-3"
    goto FOUND_PYTHON
)

python -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=python"
    set "PYARGS="
    goto FOUND_PYTHON
)

python3 -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=python3"
    set "PYARGS="
    goto FOUND_PYTHON
)

echo.
echo ============================================================
echo Python 3 was not found.
echo ============================================================
echo.
echo Install Python 3.11 or newer from python.org.
echo During installation enable: Add python.exe to PATH
echo.
echo If Windows opens Microsoft Store instead of Python, disable aliases:
echo Settings - Apps - Advanced app settings - App execution aliases
echo Turn off python.exe and python3.exe.
echo.
pause
exit /b 1

:FOUND_PYTHON
echo.
echo Found Python:
%PYEXE% %PYARGS% --version

echo.
echo Installing required packages...
%PYEXE% %PYARGS% -m pip --version >nul 2>nul
if errorlevel 1 (
    echo pip was not found. Trying to enable pip...
    %PYEXE% %PYARGS% -m ensurepip --upgrade
)

%PYEXE% %PYARGS% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Failed to install required packages.
    echo Check your internet connection and try again.
    pause
    exit /b 1
)

echo.
echo Starting Мобильная отметка server...
echo Admin panel: http://127.0.0.1:8080/admin
echo.
start "" "http://127.0.0.1:8080/admin"
%PYEXE% %PYARGS% server.py --host 0.0.0.0 --port 8080

echo.
echo Server stopped.
pause
