# PyInstaller build script - the LAUNCHER executable (small, no Python needed).
#
#   pyinstaller launcher_exe.spec   ->  dist/PeopleCounterLauncher.exe
#
# It only contains the Tk window that starts PeopleCounter.exe on the port you
# choose, so the build is a few MB instead of a few hundred, and it has no
# dependency on the app, torch or the web UI. Put it next to the server:
#
#   dist/PeopleCounter/
#       PeopleCounter.exe            (build_exe.spec)
#       PeopleCounterLauncher.exe    (this file)
#
# Double click the launcher, pick a port, press Start.
import os

block_cipher = None

a = Analysis(
    ["run_windows.pyw"],
    pathex=[os.path.abspath(".")],
    binaries=[],
    datas=[],
    hiddenimports=["tools", "tools.launcher_core"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # the launcher must stay tiny: none of the server stack is needed
    excludes=[
        "app",
        "torch",
        "torchvision",
        "ultralytics",
        "cv2",
        "numpy",
        "fastapi",
        "uvicorn",
        "starlette",
        "sqlalchemy",
        "alembic",
        "pydantic",
        "pydantic_settings",
        "openpyxl",
        "reportlab",
        "bcrypt",
        "jwt",
        "cryptography",
        "matplotlib",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "notebook",
    ],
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
    name="PeopleCounterLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # a window, no console
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
