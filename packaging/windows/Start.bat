@echo off
setlocal
set "PYTHONUTF8=1"
cd /d "%~dp0"
runtime\python.exe scripts\manage.py portable %*
if errorlevel 1 exit /b %errorlevel%
