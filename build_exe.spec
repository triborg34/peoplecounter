# PyInstaller build script - packages the graphical launcher + API server.
#
#   pyinstaller build_exe.spec
#
# Result (one folder, no installer needed):
#   dist/PeopleCounter/PeopleCounter.exe   <- double click: launcher window
#   dist/PeopleCounter/PeopleCounter.exe --port 8080 --no-web   <- headless
#
# Everything the app needs is inside the folder (web UI build, fonts, and the
# model weights when data/models/yolov8n.pt exists here). The writable data
# lives next to the executable: dist/PeopleCounter/data, logs, reports.
import os

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

datas = [("web-ui/dist", "web-ui/dist")]

# optional: ship the model weights so the executable works on an offline PC
# (the whole folder, so the OpenVINO *_openvino_model/ directory keeps its name)
if os.path.isdir(os.path.join("data", "models")):
    datas.append((os.path.join("data", "models"), os.path.join("data", "models")))

# the .env template so a fresh install has something to copy
if os.path.exists(".env.example"):
    datas.append((".env.example", "."))

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "ultralytics",
    "ultralytics.models.yolo.model",
    "ultralytics.trackers.byte_tracker",
    "ultralytics.utils.ops",
    "cv2",
    "sqlalchemy.dialects.postgresql",
    "openpyxl",
    "reportlab",
    "psutil",
    "tkinter",
    "tkinter.ttk",
    "tkinter.messagebox",
    "tools",
    "tools.launcher_core",
]

# the inference backend that happens to be installed in the build environment
for module, package in (("onnxruntime", "onnxruntime"), ("openvino", "openvino"), ("tensorrt", "tensorrt")):
    try:
        __import__(module)
    except Exception:
        continue
    hiddenimports.append(module)
    try:
        hiddenimports += collect_submodules(package)
    except Exception:
        pass

a = Analysis(
    ["run_windows.pyw"],
    pathex=[os.path.abspath(".")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6", "notebook"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PeopleCounter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # graphical launcher; the log is shown in the window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="PeopleCounter",
)
