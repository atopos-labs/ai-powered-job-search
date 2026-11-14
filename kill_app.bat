@echo off
setlocal

if "%PORT%"=="" set PORT=8050
if "%FRONTEND_PORT%"=="" set FRONTEND_PORT=5173

title Stop Job Search Mission Control
echo =======================================================
echo     * JOB SEARCH MISSION CONTROL - APP SHUTDOWN
echo =======================================================
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0kill_app.ps1"
set "STOP_RESULT=%ERRORLEVEL%"

if not "%STOP_RESULT%"=="0" (
    echo [ERROR] Shutdown could not verify or stop all owned app processes.
    pause
)

exit /b %STOP_RESULT%
