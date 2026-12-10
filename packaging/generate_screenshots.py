"""Generate reproducible offscreen GUI screenshots for documentation."""

from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from src.gui import configure_qt_plugins  # noqa: E402
from src.gui.main_window import MainWindow  # noqa: E402
from src.gui.theme import apply_theme  # noqa: E402


def _capture(win: MainWindow, app: QApplication, output_path: Path) -> None:
    app.processEvents()
    win.view.fit_to_contents()
    app.processEvents()
    win.repaint()
    app.processEvents()
    pixmap = win.grab()
    if pixmap.isNull():
        raise RuntimeError(f"Captured null pixmap for {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not pixmap.save(str(output_path), "PNG"):
        raise OSError(f"Failed to save screenshot to {output_path}")
    print(f"Saved {output_path.relative_to(ROOT)} ({pixmap.width()}x{pixmap.height()})")


def main() -> int:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    apply_theme(app)

    out_dir = ROOT / "docs" / "screenshots"
    win = MainWindow()
    win.confirm_unsaved_changes = False
    win.resize(1420, 880)
    win.show()
    app.processEvents()

    try:
        # 1. Main workbench overview with Dual Conversion & LNA selected
        win.outer_splitter.setSizes([540, 300])
        win.load_preset("dual_conv_with_lna")
        win.scene.focus_block("lna")
        win.bottom_tabs.setCurrentIndex(0)
        _capture(win, app, out_dir / "workbench_overview.png")

        # 2. Embedded Matplotlib analytics view
        win.outer_splitter.setSizes([430, 410])
        win.load_preset("single_conv_with_lna")
        win.bottom_tabs.setCurrentIndex(2)
        win.charts_panel.chart_combo.setCurrentIndex(0)
        _capture(win, app, out_dir / "charts_analytics.png")

        # 3. Faulty LNA diagnostics view
        win.outer_splitter.setSizes([540, 300])
        win.load_preset("demo_faulty_lna_after_if")
        win.bottom_tabs.setCurrentIndex(1)
        _capture(win, app, out_dir / "diagnostics_faulty_lna.png")

        # 4. Theory Scenarios & Inverse LNA Gain Sizing workspace
        win.outer_splitter.setSizes([430, 410])
        win.load_preset("worked_problem_3")
        win.bottom_tabs.setCurrentIndex(3)
        win.scenarios_panel.scenario_tabs.setCurrentIndex(2)
        _capture(win, app, out_dir / "theory_scenarios.png")

        # 5. Ku-Band GEO Downlink Link Budget & Cascaded Linearity showcase
        win.outer_splitter.setSizes([430, 410])
        win.load_preset("geo_ku_link_margin")
        win.scene.focus_block("ant")
        win.bottom_tabs.setCurrentIndex(2)
        win.charts_panel.chart_combo.setCurrentIndex(5)
        _capture(win, app, out_dir / "link_budget_linearity.png")
    finally:
        win.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
