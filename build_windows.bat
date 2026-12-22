@echo off
rem ---------------------------------------------------------------------------
rem  Build dist\PeopleCounter\  (folder build: the launcher GUI + API server)
rem
rem  Run this on Windows. It builds the web UI if Node.js is available, embeds
rem  the model weights from data\models when they exist, and calls PyInstaller.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"
title People Counter - build exe

echo ============================================================
echo   People Counter - build the Windows executable
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found. Install Python 3.11+ and add it to PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] creating .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/5] .venv already exists
)
set "PY=.venv\Scripts\python.exe"

echo [2/5] installing the runtime requirements (needed at build time) ...
"%PY%" -m pip install --quiet "pyinstaller>=6.3"
"%PY%" -c "import fastapi, cv2, torch, ultralytics" 2>nul
if errorlevel 1 (
    echo     installing requirements.txt ...
    "%PY%" -m pip install -q -r requirements.txt
)

echo [3/5] building the web UI ...
if exist "web-ui\dist\index.html" (
    echo     a build already exists ^(web-ui\dist^)
)
where npm >nul 2>nul
if errorlevel 1 (
    if not exist "web-ui\dist\index.html" (
        echo     WARNING: Node.js not found and no prebuilt web-ui\dist - the exe would
        echo              serve the API without the web interface.
    ) else (
        echo     Node.js not found, using the committed web-ui\dist
    )
) else (
    pushd web-ui
    call npm ci --no-audit --no-fund
    call npm run build
    popd
)

if not exist "data\models\yolov8n.pt" (
    echo [4/5] WARNING: data\models\yolov8n.pt not found - copying the weights into
    echo        dist\PeopleCounter\data\models after the build is required.
) else (
    echo [4/5] model weights found, they will be embedded
)

echo [5/5] running PyInstaller ...
"%PY%" -m PyInstaller --noconfirm --clean build_exe.spec
if errorlevel 1 goto :failed

echo.
echo ============================================================
echo   DONE
echo     launcher : dist\PeopleCounter\PeopleCounter.exe
echo     headless : dist\PeopleCounter\PeopleCounter.exe --port 8080 --no-web
echo.
echo   data\, logs\, reports\ and .env are created next to the exe.
echo   If the weights were not embedded, copy them to
echo     dist\PeopleCounter\data\models\
echo ============================================================
if exist "dist\PeopleCounter\PeopleCounter.exe" explorer "dist\PeopleCounter"
pause
exit /b 0

:failed
echo.
echo ERROR: the build failed - see the PyInstaller output above.
pause
exit /b 1
