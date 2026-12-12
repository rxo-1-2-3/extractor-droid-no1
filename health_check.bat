@echo off
rem Extractor-droid No.1 health check (double-click).
rem Checks Python, libraries, Chromium, folders, settings, databases, the server,
rem the port and conflicts. Does not access any outside site. Changes nothing.
rem Option: --quick (skip the Chromium launch test)
rem Delegates to tools\launcher.py health. Log: logs\launcher.log
chcp 65001 >nul
cd /d "%~dp0"
call :findpy
if not defined PY goto nopy
%PY% -X utf8 "%~dp0tools\launcher.py" health %*
set "RC=%errorlevel%"
pause
exit /b %RC%

:nopy
type "%~dp0setup\msg_no_python.txt"
pause
exit /b 1

:findpy
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" (
  set PY="%~dp0.venv\Scripts\python.exe"
  goto :eof
)
where py >nul 2>&1
if not errorlevel 1 (
  set "PY=py -3"
  goto :eof
)
where python >nul 2>&1
if not errorlevel 1 set "PY=python"
goto :eof
