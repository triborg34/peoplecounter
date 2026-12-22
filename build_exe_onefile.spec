# PyInstaller build script - ONE single portable .exe (no folder).
#
#   pyinstaller build_exe_onefile.spec
#
# Result:
#   dist/PeopleCounter.exe            <- double click: launcher window + server
#   dist/PeopleCounter.exe --port 8080 --no-web   <- headless
#
# Trade-offs versus build_exe.spec (one folder):
#   + a single file, easy to copy to an offline PC,
#   - the first start unpacks ~1-2 GB into %TEMP% and is slower.
#
# data/, logs/, reports/ and .env are still created NEXT TO the exe
# (sys.executable), not in the temporary unpack folder, so nothing is lost.
#
# Notes
#   * build on Windows; PyInstaller does not cross compile,
#   * the model weights are embedded when data/models exists at build time;
#     otherwise drop them next to the exe afterwards: <exe folder>/data/models,
#   * no console window (console=False) - the launcher shows the log; use
#     build_exe.spec if you also want a console build for command line use.
import os

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

datas = [("web-ui/dist", "web-ui/dist")]

if os.path.isdir(os.path.join("data", "models")):
    datas.append((os.path.join("data", "models"), os.path.join("data", "models")))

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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="PeopleCounter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
