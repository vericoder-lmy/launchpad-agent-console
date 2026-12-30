@echo off
call "%~dp0tools\py.cmd" || exit /b 1
chcp 65001 >nul
"%PY%" "%~dp0tools\look_order.py"
pause
