@echo off
rem ---------------------------------------------------------------------------
rem  STEP 2 of 2 - run this on the OFFLINE machine.
rem
rem  It creates .venv and installs every dependency from offline\wheelhouse
rem  with --no-index, so pip never touches the network.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0.."
title People Counter - offline install

echo ============================================================
echo   People Counter - offline installation (no internet needed)
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found. Install Python 3.11+ from python.org first
    echo        ^(an offline copy of the installer is enough^), then run this again.
    pause
    exit /b 1
)

set "WHEELS=offline\wheelhouse"
if not exist "%WHEELS%" (
    echo ERROR: %WHEELS% is missing.
    echo        On a connected machine run offline\prepare_windows.bat and copy the folder.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] creating the virtual environment .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/3] .venv already exists
)

set "PY=.venv\Scripts\python.exe"

echo [2/3] installing dependencies from %WHEELS% (no internet) ...
"%PY%" -m pip install --no-index --find-links "%WHEELS%" --upgrade pip
"%PY%" -m pip install --no-index --find-links "%WHEELS%" -r requirements.txt
if errorlevel 1 goto :failed

echo [3/3] installing the offline inference backends ...
"%PY%" -m pip install --no-index --find-links "%WHEELS%" openvino onnxruntime
if errorlevel 1 echo WARNING: OpenVINO/ONNX Runtime not installed - the app falls back to .pt

echo.
echo Running the offline audit ...
"%PY%" tools\check_offline.py

echo.
echo ============================================================
echo   DONE. Start the application with run_windows.bat
echo ============================================================
pause
exit /b 0

:failed
echo.
echo ERROR: the installation failed - see the message above.
pause
exit /b 1
