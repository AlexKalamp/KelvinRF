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
    if getattr(sys, "frozen", False):
        return
    import PySide6
    from PySide6.QtCore import QLibraryInfo

    base = Path(PySide6.__file__).resolve().parent
    candidates = (base / "Qt" / "plugins", base / "plugins")
    pyside_plugins = next((p for p in candidates if (p / "platforms").is_dir()), None)
    if pyside_plugins is None:
        return

    configured_path = Path(
        QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)
    ).resolve()
    if configured_path != pyside_plugins.resolve():
        os.environ["QT_PLUGIN_PATH"] = str(pyside_plugins)
