"""Tests for Stage 6: optional LNA Pin, JSON/CSV/PNG export, menus, and shortcuts."""

from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication
import pytest

from src import APP_NAME
from src.engine import (
    LNABlock,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    export_analysis_csv,
    get_preset,
    load_topology_json,
    save_topology_json,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestEngineSerializationAndCsvExport:
    def test_lna_optional_max_input_power_validation_and_json(
        self, tmp_path: Path
    ) -> None:
        topo = ReceiverTopology(name="No Pin Limit Chain")
        ant = RxAntennaBlock(id="ant", name="Rx Antenna", noise_temp_k=50.0)
        lna = LNABlock(
            id="lna",
            name="Unclamped LNA",
            gain_db=20.0,
            noise_figure_db=1.0,
            max_input_power_dbm=None,
        )
        topo.add_block(ant)
        topo.add_block(lna)
        topo.connect("ant", "lna")

        report = validate_topology(topo)
        assert report.can_simulate
        assert report.is_valid

        json_path = tmp_path / "no_pin_limit.json"
        save_topology_json(topo, json_path)
        reloaded = load_topology_json(json_path)
        reloaded_lna = reloaded.get_block("lna")
        assert isinstance(reloaded_lna, LNABlock)
        assert reloaded_lna.max_input_power_dbm is None

    def test_export_analysis_csv_with_and_without_lna(self, tmp_path: Path) -> None:
        # 1. With LNA preset -> includes [LNA Impact Comparison] section + 5 stages
        res_with = analyze_topology(get_preset("single_conv_with_lna"))
        csv_with = tmp_path / "with_lna.csv"
        export_analysis_csv(res_with, csv_with)

        rows_with = list(csv.reader(csv_with.open("r", encoding="utf-8", newline="")))
        flat_with = [row[0] for row in rows_with if row]
        assert "[System Summary]" in flat_with
        assert "[LNA Impact Comparison]" in flat_with
        assert "[Stage-by-Stage Breakdown]" in flat_with
        stage_header_idx = flat_with.index("Stage #")
        stage_rows = [
            r for r in rows_with[rows_with.index(["Stage #", *[c for c in rows_with if c and c[0] == "Stage #"][0][1:]]) + 1 :] if r
        ]
        assert stage_header_idx > 0
        assert len(stage_rows) == 5
        assert len(stage_rows[0]) == 19

        # 2. Without LNA preset -> omits [LNA Impact Comparison]
        res_no = analyze_topology(get_preset("single_conv_no_lna"))
        csv_no = tmp_path / "no_lna.csv"
        export_analysis_csv(res_no, csv_no)

        rows_no = list(csv.reader(csv_no.open("r", encoding="utf-8", newline="")))
        flat_no = [row[0] for row in rows_no if row]
        assert "[System Summary]" in flat_no
        assert "[LNA Impact Comparison]" not in flat_no
        assert "[Stage-by-Stage Breakdown]" in flat_no


class TestMainWindowExportMenusAndShortcuts:
    def test_project_save_and_open_round_trip(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.load_preset("dual_conv_with_lna")
        qapp.processEvents()

        # Mutate a parameter & verify round-trip preservation
        lna = win.scene.topology.get_block("lna")
        assert isinstance(lna, LNABlock)
        lna.gain_db = 28.5
        lna.max_input_power_dbm = None
        win._on_inspector_block_modified("lna")
        qapp.processEvents()

        expected_tsys = win.last_analysis.t_sys_k
        expected_blocks = len(win.scene.topology.blocks)
        expected_wires = len(win.scene.topology.connections)

        proj_file = tmp_path / "dual_custom.json"
        win.save_project_file(proj_file)
        assert proj_file.exists()
        assert "[dual_custom.json]" in win.windowTitle()

        # Clear workspace and reload saved project
        win.new_empty_topology()
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == 0

        win.load_project_file(proj_file)
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == expected_blocks
        assert len(win.scene.topology.connections) == expected_wires
        assert win.last_analysis is not None
        assert win.last_analysis.t_sys_k == pytest.approx(expected_tsys, rel=1e-9)
        reloaded_lna = win.scene.topology.get_block("lna")
        assert isinstance(reloaded_lna, LNABlock)
        assert reloaded_lna.max_input_power_dbm is None
        win.close()

    def test_export_csv_and_png_workflows(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        assert win.act_export_csv.isEnabled()
        csv_file = win.export_metrics_csv(tmp_path / "out.csv")
        assert csv_file.exists()
        content = csv_file.read_text(encoding="utf-8")
        assert "System Noise Temp T_sys" in content
        assert "[Stage-by-Stage Breakdown]" in content

        win.bottom_tabs.setCurrentIndex(2)
        qapp.processEvents()
        png_file = win.export_active_chart_png(tmp_path / "chart.png")
        assert png_file.exists()
        assert png_file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        # Blocked simulation disables act_export_csv and raises ValueError
        win.new_empty_topology()
        qapp.processEvents()
        assert not win.act_export_csv.isEnabled()
        with pytest.raises(ValueError, match="No active simulation"):
            win.export_metrics_csv(tmp_path / "blocked.csv")
        win.close()

    def test_menubar_structure_and_tab_actions(self, qapp: QApplication) -> None:
        win = MainWindow()
        qapp.processEvents()

        menu_titles = [act.text() for act in win.menuBar().actions()]
        assert menu_titles == [
            "&File",
            "&Edit",
            "&View",
            "&Presets",
            "&Math",
            "&Settings",
            "&Help",
        ]
        assert not win.presets_menu.isEmpty()
        assert win.act_circuit_math in win.math_menu.actions()
        assert win.act_formula_ref in win.math_menu.actions()
        assert win.act_about in win.settings_menu.actions()
        assert win.act_about not in win.help_menu.actions()
        assert win.act_about.menuRole() == QAction.MenuRole.NoRole

        win.act_tab_diagnostics.trigger()
        assert win.bottom_tabs.currentIndex() == 1
        win.act_tab_charts.trigger()
        assert win.bottom_tabs.currentIndex() == 2
        win.act_tab_scenarios.trigger()
        assert win.bottom_tabs.currentIndex() == 3
        win.act_tab_metrics.trigger()
        assert win.bottom_tabs.currentIndex() == 0
        win.close()

    def test_branding_and_icon_rendering(self, qapp: QApplication) -> None:
        win = MainWindow()
        qapp.processEvents()

        assert APP_NAME == "KelvinRF"
        assert win.windowTitle().startswith("KelvinRF — ")
        assert win.act_about.text() == "&About KelvinRF"

        icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon.svg"
        assert icon_path.is_file()
        icon = QIcon(str(icon_path))
        pixmap = icon.pixmap(64, 64)
        assert not pixmap.isNull()
        assert pixmap.width() > 0 and pixmap.height() > 0
        win.close()
