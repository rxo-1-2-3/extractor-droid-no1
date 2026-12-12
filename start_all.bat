@echo off
rem Extractor-droid No.1 start (double-click).
rem Starts the server in its own window, waits until it answers, then opens the browser.
rem Never starts it twice. If .venv or a library is missing, runs the setup first.
rem Delegates to tools\launcher.py start. Log: logs\launcher.log and logs\server_YYYYMMDD.log
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" goto setup
"%PY%" -X utf8 "%~dp0tools\launcher.py" start %*
set "RC=%errorlevel%"
if "%RC%"=="3" goto setup
goto done

:setup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\launch.ps1" -SetupOnly
if errorlevel 1 exit /b 1
if not exist "%PY%" exit /b 1
"%PY%" -X utf8 "%~dp0tools\launcher.py" start %*
set "RC=%errorlevel%"

:done
if "%RC%"=="0" (
  timeout /t 5 /nobreak >nul 2>&1
) else (
  pause
)
exit /b %RC%
