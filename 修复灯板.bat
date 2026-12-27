@echo off
call "%~dp0tools\py.cmd" || exit /b 1
chcp 65001 >nul
"%PY%" "%~dp0tools\fix_midi.py"
timeout /t 4 >nul
