@echo off
setlocal
set "PYTHONUTF8=1"
where python >nul 2>nul
if errorlevel 1 goto launcher
python "%~dp0scripts\manage.py" install %*
exit /b %errorlevel%
:launcher
py -3 "%~dp0scripts\manage.py" install %*
exit /b %errorlevel%
