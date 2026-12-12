@echo off
rem Extractor-droid No.1 stop (double-click).
rem Stops only the server of THIS folder (checked by run\server.json and the process itself).
rem If a fetch is running it asks first, and the server saves before it ends.
rem Options: --yes (stop even while fetching)  --force (kill if it does not end in time)
rem Delegates to tools\launcher.py stop. Log: logs\launcher.log
chcp 65001 >nul
cd /d "%~dp0"
call :findpy
if not defined PY goto nopy
%PY% -X utf8 "%~dp0tools\launcher.py" stop %*
set "RC=%errorlevel%"
if "%RC%"=="0" (
  timeout /t 5 /nobreak >nul 2>&1
) else (
  pause
)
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
