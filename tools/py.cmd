@echo off
rem Finds Python 3.10+ (with tkinter) on this computer. Sets PY and PYW.
set "PY="
set "PYW="
set "PYTEST=import sys,tkinter;sys.version_info>=(3,10) and print(sys.executable)"
if exist "%~dp0..\python\python.exe" set "PY=%~dp0..\python\python.exe"
if not defined PY for /f "delims=" %%I in ('py -3 -c "%PYTEST%" 2^>nul') do set "PY=%%I"
if not defined PY for /f "delims=" %%I in ('python -c "%PYTEST%" 2^>nul') do set "PY=%%I"
if defined PY goto found
chcp 65001 >nul
echo 没有找到 Python 3.10 或更新的版本。
echo 请到 https://www.python.org/downloads/ 下载安装，安装时勾选 Add python.exe to PATH，再重新双击。
pause
exit /b 1
:found
for %%I in ("%PY%") do set "PYW=%%~dpIpythonw.exe"
exit /b 0
