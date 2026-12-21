"""Tests for Stage 7: Undo/Redo, schematic & lab report exports, educational UI, and packaging."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from PySide6.QtCore import QPointF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QTextBrowser
import pytest

from src import APP_REPO_URL, APP_VERSION, get_asset_path
from src.engine import (
    BlockType,
    LNABlock,
    ReceiverTopology,
    analyze_topology,
    build_lab_report_html,
    build_lna_sizing_topology,
    get_preset,
    load_topology_json,
    solve_lna_gain_sizing,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.canvas.block_item import PortRole
from src.gui.dialogs import AboutDialog, FormulaReferenceDialog
from src.gui.history import TopologyHistory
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


class TestTopologyHistory:
    def test_history_undo_redo_clean_state_coalesce_and_truncate(self) -> None:
        topo = get_preset("single_conv_with_lna")
        hist = TopologyHistory(max_depth=20)
        hist.reset(topo, selected_id="lna", label="Preset")

        assert not hist.is_dirty
        assert not hist.can_undo
        assert not hist.can_redo

        # Recording identical state is a no-op
        assert not hist.record(topo, selected_id="lna", label="No-op")
        assert not hist.is_dirty

        # First edit pushes cleanly
        lna = topo.get_block("lna")
        assert isinstance(lna, LNABlock)
        lna.gain_db = 28.0
        assert hist.record(topo, selected_id="lna", label="Edit Gain", merge_key="lna_gain")
        assert hist.is_dirty
        assert hist.can_undo
        assert hist.undo_label == "Edit Gain"

        # Subsequent rapid edit with same merge_key coalesces (since index != clean_index)
        lna.gain_db = 30.0
        assert hist.record(
            topo,
            selected_id="lna",
            label="Edit Gain",
            merge_key="lna_gain",
            coalesce_window_s=5.0,
        )

        # Undo returns to baseline 25.0 dB and clears dirty flag
        undone = hist.undo()
        assert undone is not None
        restored_topo, sel_id, undone_lbl = undone
        assert undone_lbl == "Edit Gain"
        assert sel_id == "lna"
        restored_lna = restored_topo.get_block("lna")
        assert isinstance(restored_lna, LNABlock)
        assert restored_lna.gain_db == pytest.approx(25.0)
        assert not hist.is_dirty
        assert hist.can_redo
        assert hist.redo_label == "Edit Gain"

        # Redo restores coalesced 30.0 dB value
        redone = hist.redo()
        assert redone is not None
        redone_topo, _, _ = redone
        assert redone_topo.get_block("lna").gain_db == pytest.approx(30.0)
        assert hist.is_dirty

        # Undo then diverge with a new edit truncates redo branch
        hist.undo()
        assert hist.can_redo
        lna.gain_db = 22.0
        assert hist.record(topo, selected_id="lna", label="Different Gain", merge_key="other")
        assert not hist.can_redo


class TestUndoRedoDuplicateAndDirtyGuard:
    def test_main_window_undo_redo_across_operations(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        assert not win.is_dirty
        assert not win.act_undo.isEnabled()
        assert not win.act_redo.isEnabled()

        baseline_count = len(win.scene.topology.blocks)
        baseline_tsys = win.last_analysis.t_sys_k

        # 1. Duplicate LNA via act_duplicate
        win.scene.focus_block("lna")
        qapp.processEvents()
        assert win.act_duplicate.isEnabled()
        win.act_duplicate.trigger()
        qapp.processEvents()

        assert len(win.scene.topology.blocks) == baseline_count + 1
        assert win.is_dirty
        assert win.windowTitle().endswith(" *")
        assert win.act_undo.isEnabled()

        # Undo duplicate -> back to baseline count & clean state
        assert win.undo()
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == baseline_count
        assert not win.is_dirty
        assert not win.windowTitle().endswith(" *")
        assert win.act_redo.isEnabled()

        # Redo duplicate -> copy returns
        assert win.redo()
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == baseline_count + 1
        win.undo()
        qapp.processEvents()

        # 2. Inspector edit -> Undo restores original T_sys
        win.scene.focus_block("lna")
        qapp.processEvents()
        win.inspector_panel.stage_nf_spin.setValue(4.5)
        qapp.processEvents()
        assert win.last_analysis.t_sys_k > baseline_tsys
        assert win.undo()
        qapp.processEvents()
        assert win.last_analysis.t_sys_k == pytest.approx(baseline_tsys, rel=1e-9)

        # 3. Reorder, bypass, auto-layout, delete, and scenario load are all undoable
        win.scene.reorder_block("lna", 1)
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()][1] == "cable"
        assert win.undo()
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()][1] == "lna"

        win.scene.toggle_block_enabled("lna")
        qapp.processEvents()
        assert not win.scene.topology.get_block("lna").enabled
        assert win.undo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").enabled

        win.scene.delete_block("lna")
        qapp.processEvents()
        assert win.scene.topology.get_block("lna") is None
        assert win.undo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna") is not None

        # Quick add new block & undo
        win.scene.add_new_block(BlockType.CABLE, QPointF(200.0, 420.0), auto_insert_on_wire=False)
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == baseline_count + 1
        assert win.undo()
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == baseline_count

        # Move block & Auto-layout undo/redo
        orig_lna_pos = win.scene.topology.get_block("lna").position
        moved_pos = (1000.0, 1000.0)
        win.scene.block_items["lna"].set_pos_silently(QPointF(*moved_pos))
        win.scene.blockMoved.emit("lna")
        qapp.processEvents()
        win.act_auto_layout.trigger()
        qapp.processEvents()
        auto_pos = win.scene.topology.get_block("lna").position
        assert auto_pos != moved_pos
        assert win.undo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").position == moved_pos
        assert win.undo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").position == orig_lna_pos
        assert win.redo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").position == moved_pos
        assert win.redo()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").position == auto_pos

        # Load custom scenario topology -> Undo returns to previous preset chain
        sizing = solve_lna_gain_sizing()
        solved_topo = build_lna_sizing_topology(lna_gain_db=sizing.required_lna_gain_db)
        win.load_custom_topology(solved_topo)
        qapp.processEvents()
        assert win.scene.topology.name == solved_topo.name
        assert win.undo()
        qapp.processEvents()
        assert len(win.scene.topology.blocks) == baseline_count

        win.confirm_unsaved_changes = False
        win.close()

    def test_undo_redo_preserves_active_block_selection(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_preset("single_conv_with_lna")
            win.show()
            qapp.processEvents()

            # 1. Parameter edit -> Undo back to Entry 0 -> Redo keeps LNA selected
            win.scene.focus_block("lna")
            qapp.processEvents()
            orig_gain = win.inspector_panel.stage_gain_spin.value()
            win.inspector_panel.stage_gain_spin.setValue(orig_gain + 5.0)
            qapp.processEvents()
            assert win._selected_block_id == "lna"

            assert win.undo()
            qapp.processEvents()
            assert win._selected_block_id == "lna"
            assert win.inspector_panel._block is not None
            assert win.inspector_panel._block.id == "lna"
            assert win.inspector_panel.stage_gain_spin.value() == pytest.approx(orig_gain)
            assert [it.block.id for it in win.scene.selectedItems()] == ["lna"]

            assert win.redo()
            qapp.processEvents()
            assert win._selected_block_id == "lna"
            assert win.inspector_panel._block is not None
            assert win.inspector_panel._block.id == "lna"
            assert win.inspector_panel.stage_gain_spin.value() == pytest.approx(orig_gain + 5.0)

            # 2. Edit block A (lna), then edit block B (cable), then Undo -> stays on active block B
            win.scene.focus_block("cable")
            qapp.processEvents()
            orig_loss = win.inspector_panel.cable_loss_spin.value()
            win.inspector_panel.cable_loss_spin.setValue(orig_loss + 1.5)
            qapp.processEvents()
            assert win._selected_block_id == "cable"

            assert win.undo()
            qapp.processEvents()
            assert win._selected_block_id == "cable"
            assert win.inspector_panel._block is not None
            assert win.inspector_panel._block.id == "cable"
            assert win.inspector_panel.cable_loss_spin.value() == pytest.approx(orig_loss)

            # 3. Delete another block (cable), select lna -> Undo/Redo keeps lna selected
            win.load_preset("single_conv_with_lna")
            qapp.processEvents()
            win.scene.focus_block("cable")
            win.scene.delete_selected()
            win.scene.focus_block("lna")
            qapp.processEvents()
            assert win._selected_block_id == "lna"

            assert win.undo()
            qapp.processEvents()
            assert win.scene.topology.get_block("cable") is not None
            assert win._selected_block_id == "lna"

            assert win.redo()
            qapp.processEvents()
            assert win.scene.topology.get_block("cable") is None
            assert win._selected_block_id == "lna"

            # 4. Delete active block (lna) from Entry 0 -> Undo restores & re-selects lna; Redo deletes & deselects
            win.load_preset("single_conv_with_lna")
            qapp.processEvents()
            win.scene.focus_block("lna")
            win.scene.delete_selected()
            qapp.processEvents()
            assert win._selected_block_id is None

            assert win.undo()
            qapp.processEvents()
            assert win.scene.topology.get_block("lna") is not None
            assert win._selected_block_id == "lna"

            assert win.redo()
            qapp.processEvents()
            assert win.scene.topology.get_block("lna") is None
            assert win._selected_block_id is None

            # 5. Add new block -> Undo removes & deselects; Redo restores & re-selects
            win.load_preset("single_conv_with_lna")
            qapp.processEvents()
            added = win.scene.add_new_block(
                BlockType.CABLE, QPointF(200.0, 420.0), auto_insert_on_wire=False
            )
            qapp.processEvents()
            assert win._selected_block_id == added.id

            assert win.undo()
            qapp.processEvents()
            assert win.scene.topology.get_block(added.id) is None
            assert win._selected_block_id is None

            assert win.redo()
            qapp.processEvents()
            assert win.scene.topology.get_block(added.id) is not None
            assert win._selected_block_id == added.id
        finally:
            win.close()

    def test_unsaved_changes_guard_cancel_discard_and_save(
        self, qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        proj_path = tmp_path / "guard_test.json"
        win.save_project_file(proj_path)
        win.show()
        qapp.processEvents()

        assert not win.is_dirty
        win.scene.focus_block("lna")
        win.act_duplicate.trigger()
        qapp.processEvents()
        assert win.is_dirty

        # 1. Cancel keeps window open and restores preset combo index
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Cancel,
        )
        orig_idx = win.preset_combo.currentIndex()
        next_idx = (orig_idx + 1) % win.preset_combo.count()
        win.preset_combo.setCurrentIndex(next_idx)
        qapp.processEvents()
        assert win.preset_combo.currentIndex() == orig_idx

        win.close()
        qapp.processEvents()
        assert win.isVisible()

        # 2. Save persists changes to existing _current_file_path and closes cleanly
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Save,
        )
        expected_blocks = len(win.scene.topology.blocks)
        win.close()
        qapp.processEvents()
        assert not win.isVisible()
        assert not win.is_dirty
        reloaded = load_topology_json(proj_path)
        assert len(reloaded.blocks) == expected_blocks

        # 3. Discard closes without saving
        win.show()
        win.scene.focus_block("cable")
        win.act_duplicate.trigger()
        qapp.processEvents()
        assert win.is_dirty
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *args, **kwargs: QMessageBox.StandardButton.Discard,
        )
        win.close()
        qapp.processEvents()
        assert not win.isVisible()


class TestSchematicAndLabReportExports:
    def test_schematic_png_and_svg_export(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        png_out = win.export_schematic(tmp_path / "schematic.png")
        assert png_out.is_file()
        assert png_out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert png_out.stat().st_size > 5_000

        svg_out = win.export_schematic(tmp_path / "schematic.svg")
        assert svg_out.is_file()
        assert svg_out.stat().st_size > 5_000
        svg_text = svg_out.read_text(encoding="utf-8")
        root = ET.fromstring(svg_text)
        assert root.tag.endswith("svg")
        assert root.attrib.get("viewBox")
        assert "Single Downconversion (Ku-Band, With LNA)" in svg_text
        assert "KelvinRF" in svg_text
        assert "<path" in svg_text
        assert "<circle" in svg_text
        assert QSvgRenderer(str(svg_out)).isValid()
        win.close()

    def test_pure_engine_html_report_escaping_and_variants(self) -> None:
        # With LNA & HTML escaping
        topo = get_preset("single_conv_with_lna")
        topo.name = '<script>alert("xss")</script> & Custom Rx'
        topo.description = 'Test <tag> & "quotes"'
        report = validate_topology(topo)
        analysis = analyze_topology(topo)
        html_with = build_lab_report_html(topo, analysis, report)
        assert "<script>alert" not in html_with
        assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; Custom Rx" in html_with
        assert "With-LNA vs. Without-LNA Impact" in html_with
        assert "Stage-by-Stage Friis Breakdown" in html_with
        assert "Applied RF Equations" in html_with

        # Without LNA omits LNA comparison table
        topo_no = get_preset("single_conv_no_lna")
        res_no = analyze_topology(topo_no)
        html_no = build_lab_report_html(topo_no, res_no, validate_topology(topo_no))
        assert "With-LNA vs. Without-LNA Impact" not in html_no

    def test_main_window_html_and_pdf_report_export(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.load_preset("dual_conv_with_lna")
        win.charts_panel.chart_combo.setCurrentIndex(1)
        qapp.processEvents()

        assert win.act_export_report.isEnabled()

        html_out = win.export_lab_report_html(tmp_path / "lab_report.html")
        assert html_out.is_file()
        html_text = html_out.read_text(encoding="utf-8")
        assert "data:image/png;base64," in html_text
        assert "System Performance Summary" in html_text
        assert "With-LNA vs. Without-LNA Impact" in html_text
        assert "Stage-by-Stage Friis Breakdown" in html_text
        assert "Applied RF Equations" in html_text
        # Active chart index must remain untouched
        assert win.charts_panel.chart_combo.currentIndex() == 1

        pdf_out = win.export_lab_report_pdf(tmp_path / "lab_report.pdf")
        assert pdf_out.is_file()
        pdf_bytes = pdf_out.read_bytes()
        assert pdf_bytes[:5] == b"%PDF-"
        assert len(pdf_bytes) > 10_000

        # Blocked topology disables report export and raises ValueError
        win.new_empty_topology()
        qapp.processEvents()
        assert not win.act_export_report.isEnabled()
        with pytest.raises(ValueError, match="No active simulation"):
            win.export_lab_report_html(tmp_path / "blocked.html")
        with pytest.raises(ValueError, match="No active simulation"):
            win.export_lab_report_pdf(tmp_path / "blocked.pdf")
        win.close()


class TestEducationalUIAndPackaging:
    def test_formula_tooltips_on_metrics_and_headers(self, qapp: QApplication) -> None:
        win = MainWindow()
        qapp.processEvents()
        mp = win.metrics_panel

        cards = (
            mp.card_tcomp,
            mp.card_nfcomp,
            mp.card_tsys,
            mp.card_gt,
            mp.card_n0,
            mp.card_noise_pwr,
            mp.card_snr,
            mp.card_gain,
        )
        for card in cards:
            tip = card.toolTip()
            assert tip.strip()
            assert "=" in tip

        assert "=" in mp.lna_comparison_card.toolTip()
        assert mp.stage_table.columnCount() == 15
        for col in range(mp.stage_table.columnCount()):
            hdr = mp.stage_table.horizontalHeaderItem(col)
            assert hdr is not None
            assert hdr.toolTip().strip()

        win.close()

    def test_formula_reference_and_about_dialogs(self, qapp: QApplication) -> None:
        formula_dlg = FormulaReferenceDialog()
        assert formula_dlg.tabs.count() == 3
        combined_text = "\n".join(
            formula_dlg.tabs.widget(i).toPlainText()
            for i in range(formula_dlg.tabs.count())
            if isinstance(formula_dlg.tabs.widget(i), QTextBrowser)
        )
        for token in ("290", "Friis", "G/T", "GLNA"):
            assert token in combined_text
        formula_dlg.close()

        about_dlg = AboutDialog()
        label_texts = "\n".join(lbl.text() for lbl in about_dlg.findChildren(QLabel))
        for expected in (
            "KelvinRF",
            APP_VERSION,
            "Creators:",
            "Alex Kalampoukas",
            "Ioannis Arsenios Nikolaou",
            "University:",
            "Hellenic Mediterranean University",
            "Satellite Communications Lab",
            "MIT License",
            APP_REPO_URL,
            "Runtime:",
        ):
            assert expected in label_texts
        about_dlg.close()

    def test_packaging_license_assets_and_screenshots(self) -> None:
        root = Path(__file__).resolve().parent.parent
        assert APP_VERSION == "1.1.3"

        license_path = root / "LICENSE"
        assert license_path.is_file()
        assert "MIT License" in license_path.read_text(encoding="utf-8")

        assert get_asset_path("icon.svg").is_file()

        proc = subprocess.run(
            [sys.executable, str(root / "packaging" / "build.py"), "--check-only"],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr

        screenshots_dir = root / "docs" / "screenshots"
        for name in (
            "workbench_overview.png",
            "charts_analytics.png",
            "diagnostics_faulty_lna.png",
            "theory_scenarios.png",
        ):
            shot = screenshots_dir / name
            assert shot.is_file(), f"Missing screenshot: {shot}"
            assert shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
            assert shot.stat().st_size > 10_000
