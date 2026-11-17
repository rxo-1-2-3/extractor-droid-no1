@echo off
rem Extractor-droid No.1 one-click launcher (double-click this file)
rem Delegates to setup\launch.ps1 (PowerShell, ExecutionPolicy Bypass for this run).
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\launch.ps1"
if errorlevel 1 pause
