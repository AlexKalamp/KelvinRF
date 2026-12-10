"""Application launcher module for KelvinRF RF Receiver Workbench."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from src import APP_LAB, APP_NAME, APP_VERSION, get_asset_path
from src.gui import configure_qt_plugins
from src.gui.main_window import MainWindow
from src.gui.theme import (
    apply_language,
    apply_theme,
    load_saved_language,
    load_saved_theme_mode,
)


def main() -> int:
    """Launch the KelvinRF interactive PySide6 workbench."""
    configure_qt_plugins()
    # Ensure consistent crisp HiDPI scaling across Windows, Linux, and macOS displays
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_LAB)

    apply_theme(app, load_saved_theme_mode())
    apply_language(load_saved_language())

    icon_path = get_asset_path("icon.svg")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    screen = app.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        target_w = min(1440, int(avail.width() * 0.92))
        target_h = min(900, int(avail.height() * 0.92))
        window.resize(target_w, target_h)
        window.move(
            avail.x() + (avail.width() - target_w) // 2,
            avail.y() + (avail.height() - target_h) // 2,
        )

    window.show()
    window.view.fit_to_contents()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
