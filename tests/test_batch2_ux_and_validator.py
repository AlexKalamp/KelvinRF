"""Regression tests for Batch 2 fixes (#13, #14, #17, #18, #21, #23, CI #30)."""

from __future__ import annotations

from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    BandPassFilterBlock,
    CableBlock,
    ConnectionKind,
    LNABlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    get_preset,
    validate_topology,
)
from src.gui import configure_qt_plugins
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


class TestBatch2Validator:
    def test_antenna_temp_checks_use_effective_temp_and_respect_link_budget(self) -> None:
        # 1. Link budget ON with negative stale noise_temp_k -> valid (not blocked!)
        t1 = ReceiverTopology(name="LB Neg Raw TA")
        t1.add_block(
            RxAntennaBlock(
                id="ant",
                name="Ant",
                link_budget_enabled=True,
                noise_temp_k=-10.0,
                sky_temp_k=25.0,
                ground_temp_k=25.0,
            )
        )
        t1.add_block(LNABlock(id="lna", name="LNA"))
        t1.connect("ant", "lna", ConnectionKind.SIGNAL)
        rep1 = validate_topology(t1)
        assert rep1.can_simulate
        assert not any(
            i.code in ("NON_PHYSICAL_ANTENNA_TEMP", "ZERO_ANTENNA_TEMP")
            for i in rep1.issues
        )

        # 2. Link budget ON with stale noise_temp_k=0.0 -> NO ZERO_ANTENNA_TEMP
        t1.blocks["ant"].noise_temp_k = 0.0
        rep2 = validate_topology(t1)
        assert not any(i.code == "ZERO_ANTENNA_TEMP" for i in rep2.issues)

        # 3. Link budget OFF with noise_temp_k=0.0 but antenna_loss_db=0.5 -> NO ZERO_ANTENNA_TEMP
        t3 = ReceiverTopology(name="Lossy 0K Sky")
        t3.add_block(
            RxAntennaBlock(
                id="ant",
                name="Ant",
                link_budget_enabled=False,
                noise_temp_k=0.0,
                antenna_loss_db=0.5,
            )
        )
        t3.add_block(LNABlock(id="lna", name="LNA"))
        t3.connect("ant", "lna", ConnectionKind.SIGNAL)
        rep3 = validate_topology(t3)
        assert not any(i.code == "ZERO_ANTENNA_TEMP" for i in rep3.issues)

        # 4. Link budget ON with sky=ground=rain=loss=0 -> DOES emit ZERO_ANTENNA_TEMP
        t4 = ReceiverTopology(name="LB True 0K")
        t4.add_block(
            RxAntennaBlock(
                id="ant",
                name="Ant",
                link_budget_enabled=True,
                noise_temp_k=50.0,
                sky_temp_k=0.0,
                ground_temp_k=0.0,
                rain_fade_db=0.0,
                antenna_loss_db=0.0,
            )
        )
        t4.add_block(LNABlock(id="lna", name="LNA"))
        t4.connect("ant", "lna", ConnectionKind.SIGNAL)
        rep4 = validate_topology(t4)
        assert any(i.code == "ZERO_ANTENNA_TEMP" for i in rep4.issues)

    def test_diamond_topology_has_no_false_disconnected_blocks(self) -> None:
        topo = ReceiverTopology(name="Diamond")
        for b in (
            RxAntennaBlock(id="ant", name="Ant"),
            CableBlock(id="a", name="Branch A", loss_db=1.0),
            CableBlock(id="b", name="Branch B", loss_db=1.0),
            LNABlock(id="c", name="Join"),
        ):
            topo.add_block(b)
        topo.connect("ant", "a", ConnectionKind.SIGNAL)
        topo.connect("a", "c", ConnectionKind.SIGNAL)
        topo.connect("ant", "b", ConnectionKind.SIGNAL)
        topo.connect("b", "c", ConnectionKind.SIGNAL)

        rep = validate_topology(topo)
        assert any(i.code == "SIGNAL_BRANCHING" for i in rep.issues)
        assert not any(i.code == "DISCONNECTED_BLOCK" for i in rep.issues)

    def test_zero_if_skips_impossible_image_filter_diagnostics(self) -> None:
        for with_bpf in (False, True):
            topo = ReceiverTopology(name="Zero IF")
            topo.add_block(RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12e9))
            prev = "ant"
            if with_bpf:
                topo.add_block(
                    BandPassFilterBlock(
                        id="bpf",
                        name="RF BPF",
                        center_freq_hz=12e9,
                        bandwidth_hz=500e6,
                        image_rejection_db=40.0,
                    )
                )
                topo.connect(prev, "bpf", ConnectionKind.SIGNAL)
                prev = "bpf"
            topo.add_block(
                MixerBlock(id="mix", name="Mix", sideband=MixerSideband.LOW_SIDE)
            )
            topo.add_block(LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=12e9))
            topo.connect(prev, "mix", ConnectionKind.SIGNAL)
            topo.connect("lo", "mix", ConnectionKind.LO)

            rep = validate_topology(topo)
            codes = {i.code for i in rep.issues}
            assert "BPF_PASSES_IMAGE_FREQ" not in codes
            assert "MIXER_NO_IMAGE_FILTER" not in codes

    def test_compression_overdrive_blames_p1db_limiting_stage(self) -> None:
        topo = ReceiverTopology(name="P1dB Blame")
        topo.add_block(RxAntennaBlock(id="ant", name="Ant", signal_power_dbw=-45.0))
        topo.add_block(
            LNABlock(
                id="lna",
                name="Low-IIP3 LNA",
                gain_db=20.0,
                iip3_dbm=-10.0,
                p1db_in_dbm=None,
                max_input_power_dbm=None,
            )
        )
        topo.add_block(
            MixerBlock(
                id="mix",
                name="Compressing Mixer",
                gain_db=-7.0,
                iip3_dbm=30.0,
                p1db_in_dbm=0.0,
            )
        )
        topo.add_block(LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9))
        topo.connect("ant", "lna", ConnectionKind.SIGNAL)
        topo.connect("lna", "mix", ConnectionKind.SIGNAL)
        topo.connect("lo", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        issue = next(i for i in rep.issues if i.code == "CHAIN_COMPRESSION_OVERDRIVE")
        assert issue.block_ids == ("mix",)
        assert "Compressing Mixer" in issue.message


class TestBatch2InspectorAndCharts:
    def test_inspector_link_budget_sync_zero_w_nf_te_clamping_and_modcod(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        try:
            # 1. Link budget edits sync ant_power_spin and guard manual signal_power_dbw
            win.load_preset("geo_ku_link_margin")
            win.scene.focus_block("ant")
            qapp.processEvents()
            insp = win.inspector_panel
            ant = win.scene.topology.blocks["ant"]
            assert isinstance(ant, RxAntennaBlock)

            insp.ant_gain_spin.setValue(52.0)
            qapp.processEvents()
            assert insp.ant_power_spin.value() == pytest.approx(
                ant.effective_signal_power_dbw, abs=1e-2
            )
            insp.ant_loss_spin.setValue(2.0)
            qapp.processEvents()
            assert insp.ant_power_spin.value() == pytest.approx(
                ant.effective_signal_power_dbw, abs=1e-2
            )
            orig_manual_si = ant.signal_power_dbw
            insp.ant_power_spin.setValue(-99.0)
            qapp.processEvents()
            assert ant.signal_power_dbw == pytest.approx(orig_manual_si)

            # 2. MODCOD becomes canonical "Custom" in Greek when Req. Eb/N0 edited
            win.set_language_mode("el", persist=False)
            qapp.processEvents()
            insp.lb_req_ebn0_spin.setValue(11.0)
            qapp.processEvents()
            assert ant.modcod_name == "Custom"
            assert insp.lb_modcod_combo.currentIndex() == insp.lb_modcod_combo.count() - 1
            qpsk_idx = insp.lb_modcod_combo.findText("QPSK 3/4 (DVB-S2)")
            insp.lb_modcod_combo.setCurrentIndex(qpsk_idx)
            qapp.processEvents()
            assert ant.required_eb_n0_db == pytest.approx(5.5)
            win.set_language_mode("en", persist=False)
            qapp.processEvents()

            # 3. Non-decade 0 W rejection keeps warning and preserves exact -122.0 dBW
            win.load_preset("ku_vsat_odu_lnb")
            win.scene.focus_block("ant")
            qapp.processEvents()
            ant2 = win.scene.topology.blocks["ant"]
            assert ant2.signal_power_dbw == pytest.approx(-122.0)
            insp.ant_power_unit.setCurrentText("W")
            qapp.processEvents()
            insp.ant_power_spin.lineEdit().selectAll()
            QTest.keyClicks(insp.ant_power_spin.lineEdit(), "0.0")
            QTest.keyClick(insp.ant_power_spin.lineEdit(), Qt.Key.Key_Return)
            qapp.processEvents()
            assert insp.ant_power_warn_lbl.isVisible()
            assert ant2.signal_power_dbw == pytest.approx(-122.0, abs=1e-9)

            # 4. NF=40 dB -> Te not clamped to 1,000,000 K; radio switch preserves 40 dB
            win.load_preset("single_conv_with_lna")
            win.scene.focus_block("lna")
            qapp.processEvents()
            lna = win.scene.topology.blocks["lna"]
            assert isinstance(lna, LNABlock)
            insp.stage_nf_spin.setValue(40.0)
            qapp.processEvents()
            assert insp.stage_te_spin.value() == pytest.approx(2_899_710.0, rel=1e-4)
            insp.mode_te_radio.click()
            qapp.processEvents()
            assert lna.noise_figure_db == pytest.approx(40.0, abs=1e-4)

            # 5. Unrelated Link Budget & Linearity fields are not silently clamped
            topo_ext = ReceiverTopology(name="Wide Params")
            ant_ext = RxAntennaBlock(
                id="ant",
                name="Ant",
                link_budget_enabled=True,
                bit_rate_bps=500.0,
                slant_range_km=1_500_000.0,
            )
            lna_ext = LNABlock(
                id="lna",
                name="LNA",
                iip3_dbm=10.0,
                p1db_in_dbm=150.0,
            )
            topo_ext.add_block(ant_ext)
            topo_ext.add_block(lna_ext)
            topo_ext.connect("ant", "lna", ConnectionKind.SIGNAL)
            win.load_custom_topology(topo_ext)
            win.scene.focus_block("ant")
            qapp.processEvents()
            insp.lb_rain_spin.setValue(1.5)
            qapp.processEvents()
            assert ant_ext.bit_rate_bps == pytest.approx(500.0)
            assert ant_ext.slant_range_km == pytest.approx(1_500_000.0)
            win.scene.focus_block("lna")
            qapp.processEvents()
            insp.stage_iip3_spin.setValue(12.0)
            qapp.processEvents()
            assert lna_ext.p1db_in_dbm == pytest.approx(150.0)
        finally:
            win.set_language_mode("en", persist=False)
            win.close()

    def test_charts_view0_view1_and_view5_edge_cases(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            # View 0: no duplicate antenna tick
            win.load_preset("single_conv_with_lna")
            win.charts_panel.chart_combo.setCurrentIndex(0)
            qapp.processEvents()
            ax2_v0 = win.charts_panel.figure.axes[1]
            assert len(ax2_v0.get_xticks()) == len(win.last_analysis.stages)

            # View 1: TA = 0 K still plots finite stage SNRs & noise powers
            win.scene.topology.blocks["ant"].noise_temp_k = 0.0
            win._recompute_and_refresh()
            win.charts_panel.chart_combo.setCurrentIndex(1)
            qapp.processEvents()
            ax1_v1, ax2_v1 = win.charts_panel.figure.axes[:2]
            assert len(ax1_v1.get_lines()) >= 1
            assert len(ax2_v1.get_lines()) >= 2
            assert all("Noiseless" not in t.get_text() for t in ax1_v1.texts)

            # View 5: clear-sky 0 K still plots 9 finite G/T & Link Margin points
            topo_lb0 = ReceiverTopology(name="LB 0K")
            topo_lb0.add_block(
                RxAntennaBlock(
                    id="ant",
                    name="Ant",
                    link_budget_enabled=True,
                    sky_temp_k=0.0,
                    ground_temp_k=0.0,
                    rain_fade_db=0.0,
                    antenna_loss_db=0.0,
                )
            )
            topo_lb0.add_block(
                LNABlock(
                    id="lna",
                    name="Ideal LNA",
                    noise_figure_db=0.0,
                    noise_input_mode=NoiseInputMode.NF_DB,
                )
            )
            topo_lb0.connect("ant", "lna", ConnectionKind.SIGNAL)
            win.load_custom_topology(topo_lb0)
            win.charts_panel.chart_combo.setCurrentIndex(5)
            qapp.processEvents()
            axes_v5 = win.charts_panel.figure.axes
            assert len(axes_v5) == 3  # ax1, ax2, twinx ax1_r
            margin_lbls = [ln.get_label() for ln in axes_v5[1].get_lines()]
            assert any("Margin" in lbl for lbl in margin_lbls)
        finally:
            win.close()


class TestBatch2HistoryPresetComboScenariosPaletteAndCI:
    def test_history_coalesce_revert_restores_clean_state(self) -> None:
        topo = get_preset("single_conv_with_lna")
        hist = TopologyHistory(max_depth=20)
        hist.reset(topo, selected_id="lna", label="Preset")
        lna = topo.blocks["lna"]
        lna.gain_db = 25.5
        assert hist.record(topo, selected_id="lna", label="Gain", merge_key="g", coalesce_window_s=5.0)
        assert hist.is_dirty
        lna.gain_db = 25.0
        assert hist.record(topo, selected_id="lna", label="Gain", merge_key="g", coalesce_window_s=5.0)
        assert not hist.is_dirty
        assert not hist.can_undo

    def test_preset_combo_reset_and_undo_restores_saved_file_path(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_preset("single_conv_with_lna")
            proj_path = tmp_path / "rx.json"
            win.save_project_file(proj_path)
            assert win._current_file_path == proj_path
            assert "[rx.json]" in win.windowTitle()

            win.load_custom_topology(get_preset("ku_vsat_odu_lnb"))
            assert win.preset_combo.currentIndex() == -1
            assert win._current_file_path is None

            assert win.undo() is True
            assert win._current_file_path == proj_path
            assert "[rx.json]" in win.windowTitle()
            assert not win.is_dirty

            win.new_empty_topology()
            assert win.preset_combo.currentIndex() == -1
            win.preset_combo.setCurrentIndex(0)
            qapp.processEvents()
            assert len(win.scene.topology.blocks) > 0

            # Dirty preset 0 and activate index 0 again reloads cleanly
            win.scene.delete_block("lna")
            assert win.is_dirty
            win.preset_combo.activated.emit(0)
            qapp.processEvents()
            assert "lna" in win.scene.topology.blocks
            assert not win.is_dirty
        finally:
            win.close()

    def test_scenario1_guard_palette_ampersand_and_ci_prune(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            sp = win.scenarios_panel
            emitted: list[ReceiverTopology] = []
            sp.loadTopologyRequested.connect(emitted.append)
            while sp.s1_stages_table.rowCount() > 1:
                sp.s1_remove_btn.click()
            sp._load_s1_on_canvas(True)
            assert emitted == []

            for lang in ("en", "el"):
                win.set_language_mode(lang, persist=False)
                qapp.processEvents()
                for btn in win.palette_panel._preset_buttons:
                    assert re.search(r"(?<!&)&(?!&)", btn.text()) is None, btn.text()
        finally:
            win.set_language_mode("en", persist=False)
            win.close()

        wf_text = (
            Path(__file__).resolve().parent.parent
            / ".github"
            / "workflows"
            / "ci-release.yml"
        ).read_text(encoding="utf-8")
        prune_idx = wf_text.index("Prune stale versioned Python packages from latest release")
        upload_idx = wf_text.index("Upload rolling pre-release assets")
        assert prune_idx < upload_idx
        assert "gh release delete-asset latest" in wf_text
