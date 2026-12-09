@echo off
rem Extractor-droid No.1 Git setup (double-click this file)
rem Delegates to setup\git_setup.ps1 (PowerShell, ExecutionPolicy Bypass for this run).
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\git_setup.ps1"
if errorlevel 1 pause
