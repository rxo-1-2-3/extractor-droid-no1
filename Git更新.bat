@echo off
rem Extractor-droid No.1 update to latest (double-click this file)
rem Delegates to setup\git_update.ps1 (PowerShell, ExecutionPolicy Bypass for this run).
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\git_update.ps1"
if errorlevel 1 pause
