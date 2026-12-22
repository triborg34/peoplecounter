# PyInstaller build script - the SERVER executable (no Python needed).
#
#   pyinstaller build_exe.spec      ->  dist/PeopleCounter/PeopleCounter.exe
#
# It contains the whole application: API, engine, web UI build, Persian font and
# (when data/models exists here) the model weights. Start it directly for a
# headless server, or let PeopleCounterLauncher.exe (launcher_exe.spec) start it
# on the port you pick:
#
#   dist/PeopleCounter/PeopleCounter.exe --port 8080 --no-web
#
# Writable data lives next to the executable: data/, logs/, reports/, .env.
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
    ["run_server.py"],
    pathex=[os.path.abspath(".")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6", "notebook"],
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
    console=True,  # a real server: keep stdout/stderr (the launcher hides the window)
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
