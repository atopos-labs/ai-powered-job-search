@echo off
setlocal
if "%PORT%"=="" set "PORT=8051"
call "%~dp0kill_app.bat"
exit /b %errorlevel%
