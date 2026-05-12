@echo off
setlocal
cd /d "%~dp0"

echo Мобильная отметка home replication setup
set /p VPS_URL=VPS URL [https://marks.24virtual-tour.ru]: 
if "%VPS_URL%"=="" set VPS_URL=https://marks.24virtual-tour.ru
set /p TOKEN=Replication token: 
if "%TOKEN%"=="" (
  echo Token is required.
  pause
  exit /b 1
)

set CFG=home_replication_config.bat
(
  echo @echo off
  echo set MOBILE_MARKING_VPS_URL=%VPS_URL%
  echo set MOBILE_MARKING_REPLICATION_TOKEN=%TOKEN%
  echo set MOBILE_MARKING_MOBILE_DB=..\backend\mobile_marking.db
  echo python pull_from_vps.py
  echo pause
) > "%CFG%"

echo Created %CFG%
echo Run replication\home_replication_config.bat to pull data from VPS.
pause
