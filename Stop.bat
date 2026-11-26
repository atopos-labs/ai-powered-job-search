@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\kill_app.ps1" -AllModes
exit /b %errorlevel%
