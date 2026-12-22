@echo off
rem ---------------------------------------------------------------------------
rem  STEP 1 of 2 - run this on a machine WITH internet.
rem
rem  It creates the virtual environment, installs everything and stores every
rem  wheel in offline\wheelhouse so the same folder can be installed on a
rem  computer with no internet at all.
rem
rem  Afterwards copy the whole project folder (with wheelhouse + data\models)
rem  to the offline machine and run offline\install_windows.bat there.
rem ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0.."
title People Counter - prepare offline bundle

echo ============================================================
echo   People Counter - offline preparation (needs internet once)
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python was not found. Install Python 3.11+ and add it to PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] creating the virtual environment .venv ...
    python -m venv .venv
    if errorlevel 1 goto :failed
) else (
    echo [1/6] .venv already exists
)

set "PY=.venv\Scripts\python.exe"
set "WHEELS=offline\wheelhouse"
if not exist "%WHEELS%" mkdir "%WHEELS%"

echo [2/6] upgrading pip ...
"%PY%" -m pip install --upgrade pip --quiet
if errorlevel 1 goto :failed

echo [3/6] installing torch (CPU build) ...
"%PY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto :failed

echo [4/6] installing the application requirements ...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

echo [5/6] installing the offline inference backends (OpenVINO + ONNX Runtime) ...
"%PY%" -m pip install openvino onnxruntime onnx onnxsim
if errorlevel 1 echo WARNING: a backend package failed - the app still runs with .pt

echo [6/6] downloading every wheel into %WHEELS% ...
"%PY%" -m pip download -r requirements.txt -d "%WHEELS%" --only-binary :all:
"%PY%" -m pip download openvino onnxruntime onnx onnxsim -d "%WHEELS%" --only-binary :all:
"%PY%" -m pip download torch torchvision --index-url https://download.pytorch.org/whl/cpu -d "%WHEELS%"
"%PY%" -m pip download pip setuptools wheel -d "%WHEELS%" --only-binary :all:

echo.
echo --- model weights (the detector needs one file; the app never downloads it) ---
if exist "data\models\yolov8n.pt" (
    echo     data\models\yolov8n.pt already present
) else (
    if not exist "data\models" mkdir "data\models"
    "%PY%" -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"
    if exist "yolov8n.pt" move /y "yolov8n.pt" "data\models\yolov8n.pt" >nul
)

echo --- optional: export the offline backends (OpenVINO / ONNX) ---
if exist "data\models\yolov8n.pt" "%PY%" tools\export_model.py --formats openvino,onnx

echo --- web UI build (needed so the offline machine does not need Node.js) ---
if exist "web-ui\dist\index.html" (
    echo     web-ui\dist already built
) else (
    where npm >nul 2>nul
    if errorlevel 1 (
        echo     WARNING: Node.js/npm not found - copy a prebuilt web-ui\dist folder
    ) else (
        pushd web-ui
        call npm ci --no-audit --no-fund
        call npm run build
        popd
    )
)

echo.
echo Running the offline audit ...
"%PY%" tools\check_offline.py

echo.
echo ============================================================
echo   DONE. Copy this whole folder to the offline computer, then
echo   run offline\install_windows.bat and afterwards run_windows.bat
echo ============================================================
pause
exit /b 0

:failed
echo.
echo ERROR: the preparation failed - see the message above.
pause
exit /b 1
