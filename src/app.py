"""Application launcher module for KelvinRF RF Receiver Workbench."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src import APP_LAB, APP_NAME, APP_VERSION
from src.gui import configure_qt_plugins, load_app_icon
from src.gui.main_window import MainWindow
from src.gui.theme import (
    apply_language,
    apply_theme,
    load_saved_language,
    load_saved_theme_mode,
)


def main() -> int:
    # Prepei na klithei prin dhmiourghthei to QApplication wste h Qt na brei swsta plugins/platforms.
    configure_qt_plugins()
    if sys.platform == "win32":
        try:
            # Xwris explicit AppUserModelID, ta Windows omadopoioun to parathyro katw
            # apo to eikonidio ths python.exe anti gia to diko mas KelvinRF taskbar icon.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "com.kelvinrf.workbench"
            )
        except Exception:
            pass
    # Ensure consistent crisp HiDPI scaling across Windows, Linux, and macOS displays
    # To PassThrough apofeygei strogkylopoihsh tou scale factor (p.x. 125% -> 100%)
    # gia na menoun kathara ta grammatosyra kai ta grafhmata se fractional HiDPI othones.
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_LAB)

    # Efarmozoume theme kai glwssa prin xtisoun ta widgets tou MainWindow
    # wste oles oi arxikes etiketes L(...) kai ta QSS styles na einai sygxronismena.
    apply_theme(app, load_saved_theme_mode())
    apply_language(load_saved_language())

    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    window = MainWindow()
    if not app_icon.isNull():
        window.setWindowIcon(app_icon)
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
    # To fit_to_contents() ginetai meta to show() epeidh mono tote h Qt exei
    # ypologisei tis telikes pragmatikhes diastaseis tou viewport gia swsto zoom.
    window.view.fit_to_contents()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
