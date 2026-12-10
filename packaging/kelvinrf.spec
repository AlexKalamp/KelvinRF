# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for KelvinRF (macOS .app & Windows .exe)."""

from pathlib import Path
import sys

ROOT = Path(SPECPATH).resolve().parent
ENTRY_SCRIPT = ROOT / "main.py"
ASSETS_DIR = ROOT / "src" / "assets"

block_cipher = None

a = Analysis(
    [str(ENTRY_SCRIPT)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ASSETS_DIR / "icon.svg"), "assets"),
    ],
    hiddenimports=[
        "PySide6.QtSvg",
        "PySide6.QtPrintSupport",
        "matplotlib.backends.backend_qtagg",
        "src.i18n",
        "src.app",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "_tkinter",
        "pytest",
        "IPython",
        "jupyter",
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
    [],
    exclude_binaries=True,
    name="KelvinRF",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="KelvinRF",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="KelvinRF.app",
        icon=None,
        bundle_identifier="com.kelvinrf.workbench",
        info_plist={
            "CFBundleName": "KelvinRF",
            "CFBundleDisplayName": "KelvinRF",
            "CFBundleShortVersionString": "1.1.0",
            "CFBundleVersion": "1.1.0",
            "NSHighResolutionCapable": True,
        },
    )
