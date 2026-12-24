"""PySide6 graphical user interface for KelvinRF."""

from __future__ import annotations

import os
from pathlib import Path
import sys


def configure_qt_plugins() -> None:
    """Ensure PySide6 resolves its own Qt6 platform plugins before QApplication startup.

    Environments like Anaconda ship a global qt.conf pointing Qt to a Qt5 plugins
    directory, which otherwise causes PySide6 startup to fail locating cocoa/offscreen
    or qwindows plugins.
    """
    # Se frozen PyInstaller builds ta Qt plugins vriskontai idi sto bundle layout.
    if getattr(sys, "frozen", False):
        return
    import PySide6
    from PySide6.QtCore import QLibraryInfo

    base = Path(PySide6.__file__).resolve().parent
    # Anazitoume kai ta dyo layout (PySide6>=6 vs palaiotera) poy exoyn platforms/.
    candidates = (base / "Qt" / "plugins", base / "plugins")
    pyside_plugins = next((p for p in candidates if (p / "platforms").is_dir()), None)
    if pyside_plugins is None:
        return

    # Sygkrinoyme resolved paths gia na apofygoyme false mismatch apo symlinks kai
    # na kanoyme override mono otan system/conda qt.conf deixnei se allo Qt (px Qt5).
    configured_path = Path(
        QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)
    ).resolve()
    if configured_path != pyside_plugins.resolve():
        os.environ["QT_PLUGIN_PATH"] = str(pyside_plugins)


def render_svg_pixmap(svg_path: Path, size: int):
    """Rasterize an SVG directly via QtSvg without relying on imageformat plugins."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    # Kanoyme rasterize kateytheian me QSvgRenderer se ARGB32 QImage anti gia QIcon(path),
    # etsi wste to SVG na leitoyrgei kai xwris egkatestimeno qsvg imageformat plugin.
    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        return QPixmap()
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0.0, 0.0, float(size), float(size)))
    painter.end()
    return QPixmap.fromImage(img)


def load_app_icon():
    """Build a multi-resolution QIcon for KelvinRF without depending on external SVG plugins."""
    from PySide6.QtGui import QIcon

    from src import get_asset_path

    # Gemizoyme diakrites analyseis (16..256) wste taskbar/dock/titlebar na epilegoyn
    # to pio katharo bitmap xwris tholo upscaling; fallback se .ico an leipei to SVG.
    icon = QIcon()
    svg_path = get_asset_path("icon.svg")
    if svg_path.is_file():
        for sz in (16, 24, 32, 48, 64, 128, 256):
            pm = render_svg_pixmap(svg_path, sz)
            if not pm.isNull():
                icon.addPixmap(pm)
    if icon.isNull():
        ico_path = get_asset_path("icon.ico")
        if ico_path.is_file():
            return QIcon(str(ico_path))
    return icon
