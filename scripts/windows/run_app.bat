@echo off
setlocal
cd /d "%~dp0..\.."

:: Keep one launcher implementation. start /B suppresses the Windows Ctrl+C
:: event Uvicorn needs to restart its worker during development reloads.
if not "%~1"=="" (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_app.ps1" -Mode "%~1"
) else (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_app.ps1"
)
set "APP_EXIT_CODE=%errorlevel%"
if not "%APP_EXIT_CODE%"=="0" echo [ERROR] Job Search could not start. Review the error above.
if not "%APP_EXIT_CODE%"=="0" pause
exit /b %APP_EXIT_CODE%
