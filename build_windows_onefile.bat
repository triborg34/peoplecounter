@echo off
rem ---------------------------------------------------------------------------
rem  Build ONE single portable file: dist\PeopleCounter.exe
rem
rem  Slower to start (it unpacks itself into %TEMP% on every run) but easier to
rem  carry to an offline computer. Prefer build_windows.bat for daily use.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title People Counter - build single exe

echo ============================================================
echo   People Counter - build a single file exe
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found. Install Python 3.11+ and add it to PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/4] .venv already exists
)
set "PY=.venv\Scripts\python.exe"

echo [2/4] installing the build requirements ...
"%PY%" -m pip install --quiet "pyinstaller>=6.3"
"%PY%" -c "import fastapi, cv2, torch, ultralytics" 2>nul
if errorlevel 1 "%PY%" -m pip install -q -r requirements.txt

echo [3/4] building the web UI ...
where npm >nul 2>nul
if errorlevel 1 (
    if not exist "web-ui\dist\index.html" echo     WARNING: no web-ui\dist and no Node.js - building the API only
) else (
    pushd web-ui
    call npm ci --no-audit --no-fund
    call npm run build
    popd
)

echo [4/4] running PyInstaller (one file, this takes a few minutes) ...
"%PY%" -m PyInstaller --noconfirm --clean build_exe_onefile.spec
if errorlevel 1 goto :failed

echo.
echo ============================================================
echo   DONE  ->  dist\PeopleCounter.exe
echo     double click          : launcher window + server
echo     --port 8080 --no-web  : headless server
echo   Keep data\models\ next to the exe if the weights were not embedded.
echo ============================================================
pause
exit /b 0

:failed
echo.
echo ERROR: the build failed - see the PyInstaller output above.
pause
exit /b 1
