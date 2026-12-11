"""Cross-platform PyInstaller build helper for KelvinRF."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "packaging" / "kelvinrf.spec"
ENTRY_PATH = ROOT / "main.py"
ICON_PATH = ROOT / "src" / "assets" / "icon.svg"


def check_preflight() -> tuple[bool, bool]:
    """Verify repository structure, Python version, runtime deps, and PyInstaller."""
    if sys.version_info < (3, 10):
        print(
            f"ERROR: Python 3.10+ is required, found {sys.version.split()[0]}.",
            file=sys.stderr,
        )
        return False, False

    missing_files = [
        p for p in (ENTRY_PATH, SPEC_PATH, ICON_PATH) if not p.is_file()
    ]
    if missing_files:
        for mf in missing_files:
            print(f"ERROR: Required packaging file missing: {mf}", file=sys.stderr)
        return False, False

    missing_runtime = [
        mod
        for mod in ("PySide6", "PySide6.QtSvg", "PySide6.QtPrintSupport", "numpy", "matplotlib")
        if importlib.util.find_spec(mod) is None
    ]
    if missing_runtime:
        print(
            f"ERROR: Missing runtime packages: {', '.join(missing_runtime)}. "
            "Install via: pip install -r requirements.txt",
            file=sys.stderr,
        )
        return False, False

    has_pyinstaller = importlib.util.find_spec("PyInstaller") is not None
    print(f"Python       : {sys.version.split()[0]} ({sys.platform})")
    print(f"Spec         : {SPEC_PATH}")
    print(f"Asset Icon   : {ICON_PATH}")
    print("Runtime Deps : OK (PySide6, QtSvg, QtPrintSupport, numpy, matplotlib)")
    if has_pyinstaller:
        print("PyInstaller  : OK")
    else:
        print("PyInstaller  : Not installed (install via: pip install -r requirements-dev.txt)")
    return True, has_pyinstaller


def run_build() -> int:
    ok, has_pyinstaller = check_preflight()
    if not ok:
        return 1
    if not has_pyinstaller:
        print(
            "ERROR: PyInstaller is required to build binaries. "
            "Install it with: pip install -r requirements-dev.txt",
            file=sys.stderr,
        )
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        str(SPEC_PATH),
    ]
    icons_script = ROOT / "packaging" / "generate_icons.py"
    spec = importlib.util.spec_from_file_location("kelvinrf_generate_icons", icons_script)
    assert spec is not None and spec.loader is not None
    icons_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(icons_mod)
    icons_mod.generate_icons(ROOT / "build" / "icons")
    print(f"Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        return proc.returncode

    if sys.platform == "darwin":
        artifact = ROOT / "dist" / "KelvinRF.app"
    elif sys.platform == "win32":
        artifact = ROOT / "dist" / "KelvinRF" / "KelvinRF.exe"
    else:
        artifact = ROOT / "dist" / "KelvinRF" / "KelvinRF"

    if not artifact.exists():
        print(f"ERROR: Expected build artifact not found at {artifact}", file=sys.stderr)
        return 1

    print(f"Build succeeded: {artifact}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Preflight check and PyInstaller bundler for KelvinRF."
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate spec, assets, and runtime dependencies without invoking PyInstaller.",
    )
    args = parser.parse_args()

    if args.check_only:
        ok, _ = check_preflight()
        return 0 if ok else 1
    return run_build()


if __name__ == "__main__":
    raise SystemExit(main())
