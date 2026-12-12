@echo off
rem Extractor-droid No.1 setup (double-click). First time, or after updating the ZIP.
rem Finds Python (3.10-3.14), prepares .venv, installs only missing libraries,
rem prepares the Chromium browser parts, then checks everything (tools\launcher.py check).
rem Delegates to setup\launch.ps1 -SetupOnly. Log: logs\setup_*.log and logs\launcher.log
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\launch.ps1" -SetupOnly
set "RC=%errorlevel%"
if "%RC%"=="0" pause
exit /b %RC%
