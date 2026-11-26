@echo off
setlocal
call "%~dp0run_app.bat" demo
exit /b %errorlevel%
