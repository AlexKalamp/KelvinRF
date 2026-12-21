"""Offscreen PySide6 tests for Stage 4 panels (Inspector, Metrics KPIs, Diagnostics)."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
import pytest

from src.engine import (
    MixerSideband,
    NoiseInputMode,
    Severity,
    antenna_temp_with_rain,
    nf_db_to_temp,
)
from src.gui import configure_qt_plugins
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme
from src.i18n import set_language


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestInspectorPanel:
    def test_quick_converter_empty_state(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.scene.clearSelection()
        qapp.processEvents()

        insp = win.inspector_panel
        assert insp._main_stack.currentIndex() == 0
        insp.quick_nf_spin.setValue(3.0)
        assert insp.quick_te_spin.value() == pytest.approx(nf_db_to_temp(3.0), rel=1e-3)
        insp.quick_te_spin.setValue(290.0)
        assert insp.quick_nf_spin.value() == pytest.approx(3.0103, abs=0.01)
        win.close()

    def test_antenna_edits_units_and_rain_helper(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        win.scene.focus_block("ant")
        qapp.processEvents()

        insp = win.inspector_panel
        ant = win.scene.topology.get_block("ant")
        assert ant is not None

        # Unit conversion dBW -> dBm -> W
        insp.ant_power_unit.setCurrentText("dBm")
        assert insp.ant_power_spin.value() == pytest.approx(ant.signal_power_dbw + 30.0, abs=1e-3)
        insp.ant_power_spin.setValue(-100.0)  # -130 dBW
        assert ant.signal_power_dbw == pytest.approx(-130.0, abs=1e-3)

        insp.ant_power_unit.setCurrentText("W")
        assert insp.ant_power_spin.value() == pytest.approx(1e-13, rel=1e-3)
        insp.ant_power_unit.setCurrentText("dBW")

        # Rain helper button updates TA and triggers live recompute
        insp.sky_temp_spin.setValue(20.0)
        insp.ground_temp_spin.setValue(10.0)
        insp.rain_loss_spin.setValue(3.0)
        insp.rain_phys_spin.setValue(275.0)
        expected_ta = antenna_temp_with_rain(20.0, 10.0, 3.0, 275.0)
        insp.rain_apply_btn.click()
        qapp.processEvents()
        assert ant.noise_temp_k == pytest.approx(expected_ta, abs=0.05)
        assert win.last_analysis is not None
        assert win.last_analysis.antenna_temp_k == pytest.approx(expected_ta, abs=0.05)
        win.close()

    def test_antenna_power_watts_scientific_and_reject_zero(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.load_preset("single_conv_with_lna")
        win.show()
        win.scene.focus_block("ant")
        qapp.processEvents()

        insp = win.inspector_panel
        ant = win.scene.topology.get_block("ant")
        assert ant is not None

        # Sub-150 dBW must render in scientific notation (not 0) and step by +/- 1 dB
        insp.ant_power_unit.setCurrentText("dBW")
        insp.ant_power_spin.setValue(-160.0)
        insp.ant_power_unit.setCurrentText("W")
        qapp.processEvents()

        assert insp.ant_power_spin.value() == pytest.approx(1e-16, rel=1e-6)
        assert insp.ant_power_spin.text() == "1.000e-16"

        insp.ant_power_spin.stepBy(1)
        qapp.processEvents()
        assert ant.signal_power_dbw == pytest.approx(-159.0, abs=0.05)

        insp.ant_power_spin.stepBy(-1)
        qapp.processEvents()
        assert ant.signal_power_dbw == pytest.approx(-160.0, abs=0.05)

        # Typing 0.0 + Return in W mode visibly rejects and restores previous valid power
        insp.ant_power_unit.setCurrentText("dBW")
        insp.ant_power_spin.setValue(-120.0)
        insp.ant_power_unit.setCurrentText("W")
        qapp.processEvents()

        insp.ant_power_spin.lineEdit().selectAll()
        QTest.keyClicks(insp.ant_power_spin.lineEdit(), "0.0")
        QTest.keyClick(insp.ant_power_spin.lineEdit(), Qt.Key.Key_Return)
        qapp.processEvents()

        assert ant.signal_power_dbw == pytest.approx(-120.0, abs=1e-6)
        assert insp.ant_power_spin.text() == "1.000e-12"
        assert insp.ant_power_warn_lbl.isVisible()
        assert "> 0 W" in insp.ant_power_warn_lbl.text()

        # Programmatic setValue(0.0) also visibly rejects without losing valid state
        insp.ant_power_spin.setValue(1e-14)
        qapp.processEvents()
        assert not insp.ant_power_warn_lbl.isVisible()
        assert ant.signal_power_dbw == pytest.approx(-140.0, abs=1e-3)

        insp.ant_power_spin.setValue(0.0)
        qapp.processEvents()
        assert insp.ant_power_warn_lbl.isVisible()
        assert ant.signal_power_dbw == pytest.approx(-140.0, abs=1e-3)

        # Both decimal and scientific notation inputs work in W mode
        insp.ant_power_spin.lineEdit().selectAll()
        QTest.keyClicks(insp.ant_power_spin.lineEdit(), "0.001")
        QTest.keyClick(insp.ant_power_spin.lineEdit(), Qt.Key.Key_Return)
        qapp.processEvents()
        assert ant.signal_power_dbw == pytest.approx(-30.0, abs=1e-3)
        assert not insp.ant_power_warn_lbl.isVisible()

        insp.ant_power_spin.lineEdit().selectAll()
        QTest.keyClicks(insp.ant_power_spin.lineEdit(), "2.5e-18")
        QTest.keyClick(insp.ant_power_spin.lineEdit(), Qt.Key.Key_Return)
        qapp.processEvents()
        assert insp.ant_power_spin.value() == pytest.approx(2.5e-18, rel=1e-6)
        assert ant.signal_power_dbw == pytest.approx(10.0 * math.log10(2.5e-18), abs=1e-3)
        win.close()

    def test_rain_helper_disabled_while_link_budget_enabled(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_preset("geo_ku_link_margin")
            win.show()
            win.scene.focus_block("ant")
            qapp.processEvents()

            insp = win.inspector_panel
            ant = win.scene.topology.get_block("ant")
            assert ant is not None

            assert insp.link_budget_group.isChecked()
            assert not insp.ant_temp_spin.isEnabled()
            assert not insp.rain_group.isEnabled()
            assert not insp.rain_apply_btn.isEnabled()
            assert "Link Budget" in insp.rain_preview_lbl.text()

            modified_count = 0

            def _on_modified(*_args) -> None:
                nonlocal modified_count
                modified_count += 1

            insp.blockModified.connect(_on_modified)
            orig_ta = ant.noise_temp_k

            insp.sky_temp_spin.setValue(40.0)
            insp.rain_loss_spin.setValue(5.0)
            insp.rain_apply_btn.click()
            insp._on_apply_rain_ta()
            insp.ant_temp_spin.setValue(123.45)
            qapp.processEvents()

            assert ant.noise_temp_k == pytest.approx(orig_ta)
            assert insp.ant_temp_spin.value() == pytest.approx(orig_ta)
            assert modified_count == 0

            # Bilingual refresh updates preview and tooltip cleanly
            win.set_language_mode("el", persist=False)
            qapp.processEvents()
            assert "Ισοζύγιο Ζεύξης" in insp.rain_preview_lbl.text()
            assert "Ισοζύγιο Ζεύξης" in insp.rain_group.toolTip()

            win.set_language_mode("en", persist=False)
            qapp.processEvents()
            assert "Link Budget" in insp.rain_preview_lbl.text()
            assert "Link Budget" in insp.rain_group.toolTip()

            # Turning Link Budget off re-enables Rain Helper and allows applying TA
            insp.link_budget_group.setChecked(False)
            qapp.processEvents()
            assert insp.rain_group.isEnabled()
            assert insp.rain_apply_btn.isEnabled()
            assert insp.ant_temp_spin.isEnabled()
            assert "T<sub>A</sub> =" in insp.rain_preview_lbl.text()

            expected_ta = antenna_temp_with_rain(40.0, 25.0, 5.0, 275.0)
            insp.rain_apply_btn.click()
            qapp.processEvents()
            assert ant.noise_temp_k == pytest.approx(expected_ta, abs=0.05)
            assert modified_count >= 1

            # Re-enabling Link Budget disables Rain Helper and guards noise_temp_k again
            applied_ta = ant.noise_temp_k
            insp.link_budget_group.setChecked(True)
            qapp.processEvents()
            assert not insp.rain_group.isEnabled()
            insp.sky_temp_spin.setValue(120.0)
            insp._on_apply_rain_ta()
            qapp.processEvents()
            assert ant.noise_temp_k == pytest.approx(applied_ta)
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")
            win.close()

    def test_active_stage_nf_te_bidirectional_and_lna_gain(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        win.scene.focus_block("lna")
        qapp.processEvents()

        insp = win.inspector_panel
        lna = win.scene.topology.get_block("lna")
        assert lna is not None

        # Edit NF -> Te updates & mode switches to NF_DB
        insp.stage_nf_spin.setValue(2.0)
        assert lna.noise_input_mode == NoiseInputMode.NF_DB
        assert insp.stage_te_spin.value() == pytest.approx(nf_db_to_temp(2.0), abs=0.2)

        # Edit Te -> NF updates & mode switches to TEMP_K
        insp.stage_te_spin.setValue(290.0)
        assert lna.noise_input_mode == NoiseInputMode.TEMP_K
        assert insp.stage_nf_spin.value() == pytest.approx(3.0103, abs=0.01)

        # Edit LNA Gain -> analysis updates immediately
        old_gain = win.last_analysis.total_gain_db
        insp.stage_gain_spin.setValue(lna.gain_db + 5.0)
        qapp.processEvents()
        assert win.last_analysis.total_gain_db == pytest.approx(old_gain + 5.0, abs=0.05)

        # Non-physical negative NF shows validator error & blocks simulation
        insp.stage_nf_spin.setValue(-1.5)
        qapp.processEvents()
        assert win.last_report is not None and not win.last_report.can_simulate
        assert win.last_analysis is None
        win.close()

    def test_cable_mixer_and_lo_editing(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()
        insp = win.inspector_panel

        # Edit Cable
        win.scene.focus_block("cable")
        qapp.processEvents()
        insp.cable_loss_spin.setValue(4.0)
        insp.cable_temp_spin.setValue(190.0)
        cable = win.scene.topology.get_block("cable")
        assert cable.loss_db == pytest.approx(4.0)
        assert cable.physical_temp_k == pytest.approx(190.0)

        # Negative cable loss -> blocked simulation
        insp.cable_loss_spin.setValue(-0.5)
        assert win.last_report is not None and not win.last_report.can_simulate
        insp.cable_loss_spin.setValue(2.0)
        assert win.last_report is not None and win.last_report.can_simulate

        # Mixer sideband editing updates final_freq_hz and flags f_LO side mismatch
        win.scene.focus_block("mix1")
        qapp.processEvents()
        hs_idx = insp.mixer_sideband_combo.findData(MixerSideband.HIGH_SIDE)
        insp.mixer_sideband_combo.setCurrentIndex(hs_idx)
        qapp.processEvents()
        mixer = win.scene.topology.get_block("mix1")
        assert mixer.sideband == MixerSideband.HIGH_SIDE
        assert win.last_report is not None and any(
            i.code == "MIXER_SIDEBAND_MISMATCH" for i in win.last_report.warnings
        )
        assert "Sideband mismatch" in insp.mixer_conv_lbl.text()

        sum_idx = insp.mixer_sideband_combo.findData(MixerSideband.SUM)
        insp.mixer_sideband_combo.setCurrentIndex(sum_idx)
        qapp.processEvents()
        assert mixer.sideband == MixerSideband.SUM
        assert not any(
            i.code == "MIXER_SIDEBAND_MISMATCH" for i in win.last_report.warnings
        )
        assert win.last_analysis.final_freq_hz > win.last_analysis.rf_freq_hz

        # LO unit switching & editing
        win.scene.focus_block("lo1")
        qapp.processEvents()
        lo = win.scene.topology.get_block("lo1")
        mhz_idx = insp.lo_freq_unit.findText("MHz")
        insp.lo_freq_unit.setCurrentIndex(mhz_idx)
        insp.lo_freq_spin.setValue(10_500.0)  # 10.5 GHz
        assert lo.lo_freq_hz == pytest.approx(10.5e9, rel=1e-6)
        win.close()

    def test_toolbar_bypass_and_inspector_reorder_delete(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("slides_76_lna_before_cable")
        win.scene.focus_block("lna")
        qapp.processEvents()

        # Toolbar bypass syncs inspector checkbox
        win.act_toggle_bypass.trigger()
        qapp.processEvents()
        assert not win.inspector_panel.enabled_check.isChecked()
        win.inspector_panel.enabled_check.setChecked(True)
        qapp.processEvents()
        assert win.scene.topology.get_block("lna").enabled

        # Reorder via inspector Move Down button
        win.inspector_panel.move_down_btn.click()
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()] == [
            "ant",
            "cable",
            "lna",
            "rx",
        ]

        # Delete via inspector Delete button
        win.inspector_panel.delete_btn.click()
        qapp.processEvents()
        assert win.scene.topology.get_block("lna") is None
        win.close()


class TestMetricsAndDiagnosticsPanels:
    def test_metrics_panel_kpis_lna_card_and_table_click(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        mp = win.metrics_panel
        assert not mp.lna_comparison_card.isHidden()
        assert "K" in mp.card_tsys.value_lbl.text()
        assert "dB" in mp.card_nfcomp.value_lbl.text()
        assert mp.stage_table.columnCount() == 15
        assert mp.stage_table.rowCount() == len(win.last_analysis.stages)

        # Dominant noise contributor gets star marker when > 50%
        win.scene.focus_block("lna")
        qapp.processEvents()
        win.inspector_panel.stage_nf_spin.setValue(3.0)
        qapp.processEvents()
        noise_pct_texts = [
            mp.stage_table.item(r, 8).text() for r in range(mp.stage_table.rowCount())
        ]
        assert any("★" in txt for txt in noise_pct_texts)

        # Clicking row selects and focuses block on canvas & inspector
        target_block_id = mp.stage_table.item(2, 0).data(Qt.ItemDataRole.UserRole)
        mp.stage_table.cellClicked.emit(2, 0)
        qapp.processEvents()
        assert win._selected_block_id == target_block_id
        assert win.inspector_panel._block is not None
        assert win.inspector_panel._block.id == target_block_id

        # Without LNA hides comparison card cleanly
        win.load_preset("single_conv_no_lna")
        qapp.processEvents()
        assert mp.lna_comparison_card.isHidden()
        win.close()

    def test_n0_card_subtext_matches_input_w_per_hz(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        mp = win.metrics_panel
        res = win.last_analysis
        assert res is not None
        assert f"{res.n0_output_dbw_per_hz:.2f} dBW/Hz" in mp.card_n0.value_lbl.text()
        assert f"({res.n0_input_w_per_hz:.2e} W/Hz)" in mp.card_n0.sub_lbl.text()
        assert f"({res.n0_output_w_per_hz:.2e} W/Hz)" not in mp.card_n0.sub_lbl.text()

        # At TA = 0 K, input N0 must read -∞ dBW/Hz (0.00e+00 W/Hz), not the output W/Hz
        win.scene.focus_block("ant")
        qapp.processEvents()
        win.inspector_panel.ant_temp_spin.setValue(0.0)
        qapp.processEvents()

        res_zero = win.last_analysis
        assert res_zero is not None
        assert res_zero.n0_output_w_per_hz > 0.0
        assert "-∞ dBW/Hz (0.00e+00 W/Hz)" in mp.card_n0.sub_lbl.text()
        assert f"({res_zero.n0_output_w_per_hz:.2e} W/Hz)" not in mp.card_n0.sub_lbl.text()
        win.close()

    def test_infinite_gt_renders_gracefully(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        ant = win.scene.topology.get_block("ant")
        # Force TA=0 and ideal 0 dB NF stages? Wait: TA=0, LNA gain huge -> very low Tsys;
        # specifically set TA=0 and check lossless/noiseless path on slides_72 -> here check T_A=0, NF=0
        win.new_empty_topology()
        sc = win.scene
        from PySide6.QtCore import QPointF
        from src.engine import BlockType
        from src.gui.canvas.block_item import PortRole

        b_ant = sc.add_new_block(BlockType.RX_ANTENNA, QPointF(80, 200), auto_insert_on_wire=False)
        b_lna = sc.add_new_block(BlockType.LNA, QPointF(300, 200), auto_insert_on_wire=False)
        b_ant.noise_temp_k = 0.0
        b_lna.set_noise_figure_db(0.0)
        sc.connect_ports(
            sc.block_items[b_ant.id].ports[PortRole.SIGNAL_OUT],
            sc.block_items[b_lna.id].ports[PortRole.SIGNAL_IN],
        )
        qapp.processEvents()
        assert win.last_analysis is not None
        assert win.metrics_panel.card_gt.value_lbl.text() == "∞ dB/K"
        assert "-∞ dBm" in win.metrics_panel.card_noise_pwr.sub_lbl.text()
        assert "-inf" not in win.metrics_panel.card_noise_pwr.sub_lbl.text()
        win.close()

    def test_diagnostics_panel_errors_warnings_and_locate(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("demo_faulty_lna_after_if")
        qapp.processEvents()

        dp = win.diagnostics_panel
        n_err = len(win.last_report.errors)
        assert n_err >= 1
        assert f"{n_err} Error" in dp.errors_count_lbl.text()
        assert "Error" in dp.overall_status_lbl.text()
        assert len(dp.issue_cards) >= 1
        assert win.bottom_tabs.tabText(1).startswith("Diagnostics (")
        # Non-blocking design errors still show degraded numeric analysis
        assert win.metrics_panel.stage_table.rowCount() > 0

        # Trigger "Locate on Canvas ->" button on first card
        locate_btns = dp.issue_cards[0].findChildren(QPushButton)
        assert locate_btns
        locate_btns[0].click()
        qapp.processEvents()
        assert win._selected_block_id in win.last_report.errors[0].block_ids

        # Blocking error clears stage table & reports Simulation Blocked
        win.new_empty_topology()
        qapp.processEvents()
        assert "Simulation Blocked" in dp.overall_status_lbl.text()
        assert win.metrics_panel.stage_table.rowCount() == 0

        # Warning preset updates severity badges
        win.load_preset("slides_75_lna_after_cable")
        qapp.processEvents()
        assert any(i.severity == Severity.WARNING for i in win.last_report.issues)
        assert "Warning" in dp.warnings_count_lbl.text()
        assert "Valid" in dp.overall_status_lbl.text()
        win.close()

    def test_metrics_error_banner_and_blocking_non_physical_temp(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        mp = win.metrics_panel

        # Valid preset hides error banner and summary has no [INVALID] prefix
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()
        assert not mp.error_banner.isVisible()
        assert "[INVALID]" not in mp.summary_strip_lbl.text()

        # Non-blocking ERROR (demo_faulty_lna_after_if) shows banner + [INVALID] and opens Diagnostics
        win.load_preset("demo_faulty_lna_after_if")
        win.bottom_tabs.setCurrentIndex(0)
        qapp.processEvents()
        assert mp.error_banner.isVisible()
        assert "[INVALID]" in mp.summary_strip_lbl.text()
        assert "INVALID DESIGN" in mp.error_banner_title_lbl.text()
        mp.error_banner_btn.click()
        qapp.processEvents()
        assert win.bottom_tabs.currentIndex() == 1

        # Non-blocking MIXER_MISSING_LO also shows error banner + [INVALID]
        win.load_preset("single_conv_with_lna")
        win.bottom_tabs.setCurrentIndex(0)
        qapp.processEvents()
        win.scene.delete_block("lo1")
        qapp.processEvents()
        assert win.last_report is not None and any(
            i.code == "MIXER_MISSING_LO" for i in win.last_report.errors
        )
        assert mp.error_banner.isVisible()
        assert "[INVALID]" in mp.summary_strip_lbl.text()

        # Blocking parametric ERROR (antenna_phys_temp_k = 0 K) blanks KPIs and hides banner
        win.load_preset("single_conv_with_lna")
        win.scene.focus_block("ant")
        qapp.processEvents()
        win.inspector_panel.ant_phys_temp_spin.setValue(0.0)
        qapp.processEvents()
        assert win.last_report is not None and not win.last_report.can_simulate
        assert win.last_analysis is None
        assert not mp.error_banner.isVisible()
        assert mp.card_tsys.value_lbl.text() == "—"
        assert mp.stage_table.rowCount() == 0

        # Blocking cable physical_temp_k = 0 K also blanks KPIs
        win.load_preset("single_conv_with_lna")
        win.scene.focus_block("cable")
        qapp.processEvents()
        win.inspector_panel.cable_temp_spin.setValue(0.0)
        qapp.processEvents()
        assert win.last_report is not None and not win.last_report.can_simulate
        assert win.last_analysis is None
        assert mp.card_tsys.value_lbl.text() == "—"
        assert mp.stage_table.rowCount() == 0
        win.close()

    def test_omt_polarization_loss_reconciled_in_gain_card_and_table(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.load_preset("superhet_fig_8_18")
        win.scene.focus_block("omt")
        qapp.processEvents()

        mp = win.metrics_panel
        win.inspector_panel.dip_pol_spin.setValue(45.0)
        qapp.processEvents()

        assert mp.card_gain.value_lbl.text() == "+42.19 dB"
        assert "+45.20" in mp.card_gain.sub_lbl.text()
        assert "3.01" in mp.card_gain.sub_lbl.text()

        omt_gain_item = mp.stage_table.item(1, 3)
        assert omt_gain_item is not None
        assert "−3.01 pol" in omt_gain_item.text()
        assert "L_pol" in omt_gain_item.toolTip()

        win.inspector_panel.dip_pol_spin.setValue(0.0)
        qapp.processEvents()
        assert "pol" not in mp.stage_table.item(1, 3).text()
        assert "Ohmic:" not in mp.card_gain.sub_lbl.text()
        win.close()
