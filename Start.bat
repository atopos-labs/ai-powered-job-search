@echo off
setlocal
call "%~dp0scripts\windows\run_app.bat" stable
exit /b %errorlevel%
