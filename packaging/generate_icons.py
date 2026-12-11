"""Generate native macOS (.icns), Windows (.ico), and Linux (.png) icons from icon.svg."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SVG_PATH = ROOT / "src" / "assets" / "icon.svg"


def _render_svg_pngs(svg_path: Path, sizes: tuple[int, ...]) -> dict[int, tuple[bytes, bytes, bytes]]:
    """Render SVG into (png_bytes, bottom_up_bgra, bottom_up_and_mask) per pixel size."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    from src.gui import configure_qt_plugins

    configure_qt_plugins()
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG icon source: {svg_path}")

    rendered: dict[int, tuple[bytes, bytes, bytes]] = {}
    for size in sizes:
        img = QImage(size, size, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(size), float(size)))
        painter.end()

        # PNG encoding
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not img.save(buf, "PNG"):
            raise RuntimeError(f"Failed to encode {size}x{size} PNG icon.")
        buf.close()
        png_bytes = bytes(ba.data())

        # Windows DIB expects bottom-up BGRA scanlines + 1-bit bottom-up AND mask (32-bit DWORD aligned)
        bpl = img.bytesPerLine()
        raw_mem = bytes(img.constBits())
        row_bytes = size * 4
        and_stride = ((size + 31) // 32) * 4
        bottom_up = bytearray()
        and_mask = bytearray()
        for y in range(size - 1, -1, -1):
            start = y * bpl
            row = bytearray(raw_mem[start : start + row_bytes])
            mask_row = bytearray(and_stride)
            for x in range(size):
                idx = x * 4
                alpha = row[idx + 3]
                if alpha == 0:
                    row[idx] = 0
                    row[idx + 1] = 0
                    row[idx + 2] = 0
                if alpha < 128:
                    mask_row[x // 8] |= 1 << (7 - (x % 8))
            bottom_up.extend(row)
            and_mask.extend(mask_row)

        rendered[size] = (png_bytes, bytes(bottom_up), bytes(and_mask))
    return rendered


def _write_ico(ico_path: Path, rendered: dict[int, tuple[bytes, bytes, bytes]]) -> None:
    """Write a multi-resolution Windows .ico file (DIB + AND mask for <=128px, PNG for 256px)."""
    ico_sizes = (16, 24, 32, 48, 64, 128, 256)
    payloads: list[tuple[int, bytes]] = []
    for size in ico_sizes:
        png_bytes, bgra_bottom_up, and_mask = rendered[size]
        if size >= 256:
            payloads.append((size, png_bytes))
        else:
            header = struct.pack(
                "<IiiHHIIiiII",
                40,
                size,
                size * 2,
                1,
                32,
                0,
                len(bgra_bottom_up) + len(and_mask),
                0,
                0,
                0,
                0,
            )
            payloads.append((size, header + bgra_bottom_up + and_mask))

    dir_header = struct.pack("<HHH", 0, 1, len(payloads))
    offset = len(dir_header) + 16 * len(payloads)
    entries = bytearray()
    blobs = bytearray()
    for size, payload in payloads:
        dim = 0 if size >= 256 else size
        entries.extend(
            struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset)
        )
        blobs.extend(payload)
        offset += len(payload)

    ico_path.write_bytes(dir_header + bytes(entries) + bytes(blobs))


def _write_icns(icns_path: Path, rendered: dict[int, tuple[bytes, bytes, bytes]]) -> None:
    """Write a macOS .icns bundle via iconutil on macOS or pure-Python fallback elsewhere."""
    if sys.platform == "darwin" and shutil.which("iconutil"):
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "KelvinRF.iconset"
            iconset.mkdir(parents=True, exist_ok=True)
            mapping = {
                "icon_16x16.png": 16,
                "icon_16x16@2x.png": 32,
                "icon_32x32.png": 32,
                "icon_32x32@2x.png": 64,
                "icon_128x128.png": 128,
                "icon_128x128@2x.png": 256,
                "icon_256x256.png": 256,
                "icon_256x256@2x.png": 512,
                "icon_512x512.png": 512,
                "icon_512x512@2x.png": 1024,
            }
            for fname, sz in mapping.items():
                (iconset / fname).write_bytes(rendered[sz][0])
            proc = subprocess.run(
                ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and icns_path.is_file():
                return

    chunks = bytearray()
    for tag, sz in ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512), (b"ic10", 1024)):
        png_bytes = rendered[sz][0]
        chunks.extend(tag)
        chunks.extend(struct.pack(">I", 8 + len(png_bytes)))
        chunks.extend(png_bytes)
    icns_path.write_bytes(b"icns" + struct.pack(">I", 8 + len(chunks)) + bytes(chunks))


def generate_icons(output_dir: Path | None = None, svg_path: Path = SVG_PATH) -> dict[str, Path]:
    """Render .ico, .icns, and Linux PNG icons into output_dir and return generated paths."""
    out = output_dir or (ROOT / "build" / "icons")
    out.mkdir(parents=True, exist_ok=True)

    sizes = (16, 24, 32, 48, 64, 128, 256, 512, 1024)
    rendered = _render_svg_pngs(svg_path, sizes)

    ico_path = out / "icon.ico"
    icns_path = out / "icon.icns"
    png_256_path = out / "kelvinrf-256.png"
    png_512_path = out / "kelvinrf-512.png"

    _write_ico(ico_path, rendered)
    _write_icns(icns_path, rendered)
    png_256_path.write_bytes(rendered[256][0])
    png_512_path.write_bytes(rendered[512][0])

    return {
        "ico": ico_path,
        "icns": icns_path,
        "png_256": png_256_path,
        "png_512": png_512_path,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate native KelvinRF application icons.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "build" / "icons",
        help="Destination directory for generated .ico, .icns, and .png icons.",
    )
    args = parser.parse_args()
    paths = generate_icons(args.output_dir)
    for kind, path in paths.items():
        print(f"{kind:8s}: {path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
