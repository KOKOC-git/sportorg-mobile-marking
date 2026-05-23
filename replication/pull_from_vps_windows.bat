@echo off
setlocal
cd /d "%~dp0"

REM === Configure these values ===
set MOBILE_MARKING_VPS_URL=https://marks.24virtual-tour.ru
set MOBILE_MARKING_REPLICATION_TOKEN=CHANGE_ME_REPLICATION_TOKEN
set MOBILE_MARKING_MOBILE_DB=..\backend\mobile_marking.db

py -3 pull_from_vps.py --vps-url "%MOBILE_MARKING_VPS_URL%" --token "%MOBILE_MARKING_REPLICATION_TOKEN%" --db "%MOBILE_MARKING_MOBILE_DB%"
if errorlevel 1 pause
