# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for KelvinRF (macOS .app & Windows .exe)."""

from pathlib import Path
import re
import sys

ROOT = Path(SPECPATH).resolve().parent
ENTRY_SCRIPT = ROOT / "main.py"
ASSETS_DIR = ROOT / "src" / "assets"
ICONS_DIR = ROOT / "build" / "icons"
ICON_ICO = ICONS_DIR / "icon.ico"
ICON_ICNS = ICONS_DIR / "icon.icns"

_init_txt = (ROOT / "src" / "__init__.py").read_text(encoding="utf-8")
_ver_match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', _init_txt, re.MULTILINE)
APP_VERSION = _ver_match.group(1) if _ver_match else "1.1.2"

block_cipher = None

_datas = [
    (str(ASSETS_DIR / "icon.svg"), "assets"),
]
if ICON_ICO.is_file():
    _datas.append((str(ICON_ICO), "assets"))

a = Analysis(
    [str(ENTRY_SCRIPT)],
    pathex=[str(ROOT)],
    binaries=[],
    datas=_datas,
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
    icon=str(ICON_ICO) if (sys.platform == "win32" and ICON_ICO.is_file()) else None,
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
        icon=str(ICON_ICNS) if ICON_ICNS.is_file() else None,
        bundle_identifier="com.kelvinrf.workbench",
        info_plist={
            "CFBundleName": "KelvinRF",
            "CFBundleDisplayName": "KelvinRF",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
        },
    )
