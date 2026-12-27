@echo off
call "%~dp0tools\py.cmd" || exit /b 1
"%PY%" "%~dp0main.py" --quit
timeout /t 2 >nul
