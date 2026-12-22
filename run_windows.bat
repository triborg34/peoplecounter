@echo off
rem ---------------------------------------------------------------------------
rem  People Counter - Windows launcher (graphical)
rem  Double click this file. It opens the Tk launcher window; pick a port there.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title People Counter - launcher

set "PYW="
if exist ".venv\Scripts\pythonw.exe" set "PYW=.venv\Scripts\pythonw.exe"
if not defined PYW if exist ".venv-win\Scripts\pythonw.exe" set "PYW=.venv-win\Scripts\pythonw.exe"
if not defined PYW (
    where pythonw >nul 2>nul && set "PYW=pythonw"
)
if not defined PYW (
    where python >nul 2>nul && set "PYW=python"
)

if not defined PYW (
    echo.
    echo   Python was not found on this computer.
    echo   Install Python 3.11+ from python.org ^(check "Add python.exe to PATH"^),
    echo   then run:  offline\prepare_windows.bat   ^(online machine^)
    echo         or:  offline\install_windows.bat   ^(offline machine + wheelhouse^)
    echo.
    pause
    exit /b 1
)

start "" %PYW% "run_windows.pyw"
exit /b 0
