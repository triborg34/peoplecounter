@echo off
rem ---------------------------------------------------------------------------
rem  Build the two executables (nothing on the target PC needs Python):
rem
rem    dist\PeopleCounter\PeopleCounter.exe          the server (app + web UI)
rem    dist\PeopleCounter\PeopleCounterLauncher.exe  the launcher window
rem
rem  Double click PeopleCounterLauncher.exe, choose a port, press Start.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title People Counter - build exe

echo ============================================================
echo   People Counter - build server + launcher executables
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found on THIS build machine.
    echo        Install Python 3.11+ ^(python.org^) - the target PC does not need it.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/6] .venv already exists
)
set "PY=.venv\Scripts\python.exe"

echo [2/6] installing the build requirements ...
"%PY%" -m pip install --quiet "pyinstaller>=6.3"
"%PY%" -c "import fastapi, cv2, torch, ultralytics" 2>nul
if errorlevel 1 (
    echo     installing requirements.txt ...
    "%PY%" -m pip install -q -r requirements.txt
)

echo [3/6] building the web UI ...
where npm >nul 2>nul
if errorlevel 1 (
    if exist "web-ui\dist\index.html" (
        echo     Node.js not found - using the committed web-ui\dist
    ) else (
        echo     WARNING: no Node.js and no web-ui\dist - the server would have no UI
    )
) else (
    pushd web-ui
    call npm ci --no-audit --no-fund
    call npm run build
    popd
)

if not exist "data\models\yolov8n.pt" (
    echo [4/6] WARNING: data\models\yolov8n.pt not found - copy the weights into
    echo        dist\PeopleCounter\data\models after the build.
) else (
    echo [4/6] model weights found, they will be embedded
)

echo [5/6] building the server executable ...
"%PY%" -m PyInstaller --noconfirm --clean build_exe.spec
if errorlevel 1 goto :failed

echo [6/6] building the launcher executable ...
"%PY%" -m PyInstaller --noconfirm --clean launcher_exe.spec
if errorlevel 1 goto :failed

if exist "dist\PeopleCounterLauncher.exe" copy /y "dist\PeopleCounterLauncher.exe" "dist\PeopleCounter\" >nul

echo.
echo ============================================================
echo   DONE - both files are in dist\PeopleCounter\
echo     PeopleCounterLauncher.exe   double click this one
echo     PeopleCounter.exe           the server ^(started by the launcher^)
echo.
echo   data\, logs\, reports\ and .env are created next to the exe.
echo   Copy the whole dist\PeopleCounter folder to the target PC;
echo   no Python is needed there.
echo ============================================================
if exist "dist\PeopleCounter" explorer "dist\PeopleCounter"
pause
exit /b 0

:failed
echo.
echo ERROR: the build failed - see the PyInstaller output above.
pause
exit /b 1
