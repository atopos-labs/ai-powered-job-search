@echo off
setlocal
call "%~dp0scripts\windows\run_app.bat" demo
exit /b %errorlevel%
