@echo off
call "%~dp0tools\py.cmd" || exit /b 1
start "" "%PYW%" "%~dp0main.py" --admin
