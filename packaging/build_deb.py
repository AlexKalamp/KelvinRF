"""Build a Debian/Ubuntu .deb package from the PyInstaller Linux bundle."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
INIT_FILE = ROOT / "src" / "__init__.py"
SVG_ICON = ROOT / "src" / "assets" / "icon.svg"


def _read_app_version() -> str:
    text = INIT_FILE.read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else "1.1.1"


def _dir_size_kib(path: Path) -> int:
    total = sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return max(1, (total + 1023) // 1024)


def build_deb_package(
    *,
    dist_dir: Path,
    icons_dir: Path,
    stage_dir: Path,
    output_dir: Path,
    deb_version: str,
    filename_tag: str,
    stage_only: bool = False,
) -> Path:
    """Stage Debian package layout and optionally invoke dpkg-deb."""
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"PyInstaller dist directory not found: {dist_dir}")
    if not deb_version or not deb_version[0].isdigit():
        raise ValueError(f"Debian package version must begin with a digit, got {deb_version!r}")

    if stage_dir.exists():
        shutil.rmtree(stage_dir)

    opt_dir = stage_dir / "opt" / "kelvinrf"
    bin_dir = stage_dir / "usr" / "bin"
    apps_dir = stage_dir / "usr" / "share" / "applications"
    png_icon_dir = stage_dir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    svg_icon_dir = stage_dir / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    debian_dir = stage_dir / "DEBIAN"

    opt_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist_dir, opt_dir, dirs_exist_ok=True)
    for d in (bin_dir, apps_dir, png_icon_dir, svg_icon_dir, debian_dir):
        d.mkdir(parents=True, exist_ok=True)

    launcher = bin_dir / "kelvinrf"
    launcher.write_text("#!/bin/sh\nexec /opt/kelvinrf/KelvinRF \"$@\"\n", encoding="utf-8", newline="\n")
    launcher.chmod(0o755)

    desktop_entry = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        "Name=KelvinRF\n"
        "Comment=RF Receiver Noise, Linearity & Satellite Link Margin Workbench\n"
        "Exec=/usr/bin/kelvinrf\n"
        "Icon=kelvinrf\n"
        "Terminal=false\n"
        "Categories=Science;Education;Engineering;\n"
    )
    (apps_dir / "kelvinrf.desktop").write_text(desktop_entry, encoding="utf-8", newline="\n")

    png_src = icons_dir / "kelvinrf-256.png"
    if png_src.is_file():
        shutil.copy2(png_src, png_icon_dir / "kelvinrf.png")
    if SVG_ICON.is_file():
        shutil.copy2(SVG_ICON, svg_icon_dir / "kelvinrf.svg")

    installed_kib = _dir_size_kib(stage_dir)
    control_text = (
        "Package: kelvinrf\n"
        f"Version: {deb_version}\n"
        "Section: science\n"
        "Priority: optional\n"
        "Architecture: amd64\n"
        f"Installed-Size: {installed_kib}\n"
        "Maintainer: Alex Kalampoukas <https://github.com/AlexKalamp/KelvinRF>\n"
        "Homepage: https://github.com/AlexKalamp/KelvinRF\n"
        "Depends: libgl1, libegl1, libxkbcommon0, libdbus-1-3, "
        "libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0, "
        "libxcb-xinerama0, libfontconfig1\n"
        "Description: RF Receiver Noise, Linearity & Satellite Link Margin Workbench\n"
        " Interactive Friis noise cascade, IIP3/P1dB/SFDR linearity,\n"
        " downlink link budget, and educational receiver chain simulator.\n"
    )
    (debian_dir / "control").write_text(control_text, encoding="utf-8", newline="\n")

    if stage_only:
        return stage_dir

    output_dir.mkdir(parents=True, exist_ok=True)
    deb_path = output_dir / f"kelvinrf_{filename_tag}_amd64.deb"
    cmd = ["dpkg-deb", "--build", "--root-owner-group", str(stage_dir), str(deb_path)]
    proc = subprocess.run(cmd, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"dpkg-deb failed with exit code {proc.returncode}")
    return deb_path


def main() -> int:
    app_ver = _read_app_version()
    parser = argparse.ArgumentParser(description="Build Linux .deb package for KelvinRF.")
    parser.add_argument("--dist-dir", type=Path, default=ROOT / "dist" / "KelvinRF")
    parser.add_argument("--icons-dir", type=Path, default=ROOT / "build" / "icons")
    parser.add_argument("--stage-dir", type=Path, default=ROOT / "build" / "deb_pkg")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "release")
    parser.add_argument("--deb-version", type=str, default=app_ver)
    parser.add_argument("--filename-tag", type=str, default=f"v{app_ver}")
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()

    result = build_deb_package(
        dist_dir=args.dist_dir,
        icons_dir=args.icons_dir,
        stage_dir=args.stage_dir,
        output_dir=args.output_dir,
        deb_version=args.deb_version,
        filename_tag=args.filename_tag,
        stage_only=args.stage_only,
    )
    print(f"Debian package ready: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
