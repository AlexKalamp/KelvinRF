"""Regression tests for verified engine, validation, serialization, and GUI crash fixes."""

from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    CableBlock,
    ConnectionKind,
    LNABlock,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    build_circuit_derivation,
    db_to_linear,
    get_preset,
    load_topology_json,
    save_topology_json,
    sweep_lna_gain_vs_snr,
    sweep_rain_fade,
    topology_from_dict,
    topology_to_dict,
    validate_topology,
    xpd_from_axial_ratio_db,
)
from src.gui import configure_qt_plugins
from src.gui.dialogs import CircuitMathDialog
from src.gui.main_window import MainWindow
from src.gui.math_render import latex_img_html
from src.gui.panels.charts_panel import ChartsPanel
from src.gui.theme import apply_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestPartialLinearityNoCrash:
    @pytest.mark.parametrize(
        "iip3_dbm,p1db_in_dbm",
        [
            (5.0, None),
            (None, -5.0),
        ],
    )
    def test_derivations_dialog_and_metrics_handle_partial_linearity(
        self,
        qapp: QApplication,
        iip3_dbm: float | None,
        p1db_in_dbm: float | None,
    ) -> None:
        topo = ReceiverTopology(name="Partial Linearity")
        topo.add_block(RxAntennaBlock(id="ant", name="Ant"))
        topo.add_block(
            LNABlock(
                id="lna",
                name="LNA",
                gain_db=20.0,
                noise_figure_db=1.0,
                iip3_dbm=iip3_dbm,
                p1db_in_dbm=p1db_in_dbm,
            )
        )
        topo.connect("ant", "lna", ConnectionKind.SIGNAL)

        analysis = analyze_topology(topo)
        assert analysis.linearity is not None

        deriv = build_circuit_derivation(topo, analysis)
        for sec in deriv.sections:
            for step in sec.steps:
                for expr, alt in step.equations:
                    rendered = latex_img_html(expr, alt=alt, block=True)
                    assert '<img src="data:image/png;base64,' in rendered
                    assert "<div class='eq-line'><code>" not in rendered

        rep = validate_topology(topo)
        dlg = CircuitMathDialog(topo, analysis, rep)
        qapp.processEvents()
        assert dlg.derivation is not None
        dlg.close()

        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_custom_topology(topo)
            qapp.processEvents()
            assert win.metrics_panel.linearity_card.isVisible() is True or not win.metrics_panel.linearity_card.isHidden()
            details = win.metrics_panel.lin_details_lbl.text()
            assert "—" in details
            if iip3_dbm is None:
                assert "P1dB,in =" in win.metrics_panel.lin_sfdr_lbl.text()
            else:
                assert "SFDR =" in win.metrics_panel.lin_sfdr_lbl.text()
        finally:
            win.close()


class TestInspectorCrashHardening:
    def test_negative_nf_te_with_none_companion_does_not_crash(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            # 1. JSON load with negative NF and null Te
            payload = {
                "schema_version": 1,
                "name": "Invalid Noise",
                "blocks": [
                    {"id": "ant", "name": "Ant", "block_type": "rx_antenna"},
                    {
                        "id": "lna",
                        "name": "Bad LNA",
                        "block_type": "lna",
                        "noise_figure_db": -1.0,
                        "noise_temp_k": None,
                        "noise_input_mode": "nf_db",
                    },
                ],
                "connections": [
                    {"id": "c1", "source_id": "ant", "target_id": "lna", "kind": "signal"}
                ],
            }
            topo = topology_from_dict(payload)
            win.load_custom_topology(topo)
            lna = win.scene.topology.blocks["lna"]
            assert isinstance(lna, LNABlock)
            assert lna.noise_temp_k is None

            # Selecting block in inspector must not raise TypeError
            win.inspector_panel.set_block(lna, win.scene.topology)
            qapp.processEvents()

            # 2. Pure GUI trigger: negative NF -> negative Te -> click NF radio button
            win.inspector_panel.stage_nf_spin.setValue(-2.0)
            win.inspector_panel.stage_te_spin.setValue(-10.0)
            win.inspector_panel.mode_nf_radio.click()
            qapp.processEvents()
            assert lna.noise_temp_k is None
        finally:
            win.close()

    def test_link_budget_zero_freq_and_negative_fspl_do_not_crash_inspector(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_preset("geo_ku_link_margin")
            ant = win.scene.topology.get_antennas()[0]
            win.inspector_panel.set_block(ant, win.scene.topology)
            qapp.processEvents()

            # Enter 0 Hz RF freq with link budget active
            win.inspector_panel.ant_rf_spin.setValue(0.0)
            qapp.processEvents()

            # Switch power unit, toggle link budget, adjust parameter, re-bind block
            win.inspector_panel.ant_power_unit.setCurrentText("W")
            qapp.processEvents()
            win.inspector_panel.ant_power_unit.setCurrentText("dBm")
            qapp.processEvents()
            win.inspector_panel.link_budget_group.setChecked(False)
            qapp.processEvents()
            win.inspector_panel.link_budget_group.setChecked(True)
            qapp.processEvents()
            win.inspector_panel.lb_rain_spin.setValue(2.0)
            qapp.processEvents()
            win.inspector_panel.set_block(ant, win.scene.topology)
            qapp.processEvents()

            # Near-field negative FSPL (1 kHz at 10 km)
            ant.rf_freq_hz = 1000.0
            ant.slant_range_km = 10.0
            win.inspector_panel.set_block(ant, win.scene.topology)
            qapp.processEvents()
        finally:
            win.close()


class TestValidatorAndMathOverflowHardening:
    def test_negative_fspl_blocks_simulation_with_diagnostic(self) -> None:
        topo = ReceiverTopology(name="Near Field")
        topo.add_block(
            RxAntennaBlock(
                id="ant",
                name="Ant",
                rf_freq_hz=1e6,
                slant_range_km=0.01,
                link_budget_enabled=True,
            )
        )
        topo.add_block(LNABlock(id="lna", name="LNA", max_input_power_dbm=-200.0))
        topo.connect("ant", "lna", ConnectionKind.SIGNAL)

        rep = validate_topology(topo)
        assert rep.is_valid is False
        assert rep.can_simulate is False
        assert any(i.code == "INVALID_LINK_BUDGET_PARAMS" for i in rep.issues)

    def test_extreme_db_and_cascaded_loss_never_crash_validator(self) -> None:
        cases = [
            lambda t: t.add_block(LNABlock(id="l", name="L", gain_db=4000.0)),
            lambda t: t.add_block(CableBlock(id="c", name="C", loss_db=4000.0)),
            lambda t: t.add_block(LNABlock(id="l", name="L", iip3_dbm=4000.0)),
            lambda t: t.add_block(LNABlock(id="l", name="L", iip3_dbm=-4000.0)),
        ]
        for add_stage in cases:
            topo = ReceiverTopology(name="Extreme")
            topo.add_block(RxAntennaBlock(id="a", name="Ant"))
            add_stage(topo)
            stage_id = next(bid for bid in topo.blocks if bid != "a")
            topo.connect("a", stage_id, ConnectionKind.SIGNAL)
            rep = validate_topology(topo)
            assert rep.can_simulate is False
            assert any(i.blocks_simulation for i in rep.issues)

        # 4x 1000 dB cables cause cumulative gain underflow
        topo_u = ReceiverTopology(name="Deep Loss")
        topo_u.add_block(RxAntennaBlock(id="a", name="Ant"))
        prev = "a"
        for idx in range(4):
            cid = f"c{idx}"
            topo_u.add_block(CableBlock(id=cid, name=f"C{idx}", loss_db=1000.0))
            topo_u.connect(prev, cid, ConnectionKind.SIGNAL)
            prev = cid
        topo_u.add_block(LNABlock(id="l", name="L"))
        topo_u.connect(prev, "l", ConnectionKind.SIGNAL)
        rep_u = validate_topology(topo_u)
        assert rep_u.can_simulate is False
        assert any(i.blocks_simulation for i in rep_u.issues)

        # Mutated extreme NF in Section 4 sanity check
        topo_nf = ReceiverTopology(name="Huge NF")
        topo_nf.add_block(RxAntennaBlock(id="a", name="Ant"))
        lna = LNABlock(id="l", name="L")
        lna.noise_figure_db = 5000.0
        topo_nf.add_block(lna)
        topo_nf.connect("a", "l", ConnectionKind.SIGNAL)
        rep_nf = validate_topology(topo_nf)
        assert rep_nf.can_simulate is False

    def test_db_to_linear_and_xpd_edge_values(self) -> None:
        with pytest.raises(ValueError):
            db_to_linear(4000.0)
        with pytest.raises(ValueError):
            db_to_linear(-4000.0)

        xpd_tiny = xpd_from_axial_ratio_db(1e-16)
        assert math.isfinite(xpd_tiny)
        assert xpd_tiny == pytest.approx(344.8, abs=0.5)
        assert xpd_from_axial_ratio_db(1.0) == pytest.approx(24.80, abs=0.05)


class TestSerializationCrashHardening:
    @pytest.mark.parametrize(
        "patch",
        [
            {"gain_db": None},
            {"gain_db": [10.0]},
            {"gain_db": {"v": 10.0}},
            {"gain_db": True},
            {"gain_db": "NaN"},
            {"gain_db": "Infinity"},
            {"gain_db": "-1e999"},
            {"gain_db": "12.5"},
            {"gain_db": 10**350},
            {"position": [None, 0.0]},
            {"position": ["NaN", "Infinity"]},
            {"position": [True, False]},
            {"position": [10**350, 0.0]},
            {"noise_figure_db": 5000.0},
            {"noise_figure_db": "NaN"},
            {"iip3_dbm": []},
            {"max_input_power_dbm": "Infinity"},
        ],
    )
    def test_malformed_block_fields_raise_value_error(
        self, tmp_path: Path, patch: dict
    ) -> None:
        payload = {
            "schema_version": 1,
            "name": "Bad",
            "blocks": [
                {"id": "l", "name": "L", "block_type": "lna", **patch},
            ],
            "connections": [],
        }
        with pytest.raises(ValueError):
            topology_from_dict(payload)

        path = tmp_path / "bad.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            load_topology_json(path)

    def test_save_topology_json_rejects_nan_without_writing_file(
        self, tmp_path: Path
    ) -> None:
        topo = ReceiverTopology(name="NaN Save")
        topo.add_block(LNABlock(id="l", name="L", gain_db=float("nan")))
        out_path = tmp_path / "should_not_exist.json"
        with pytest.raises(ValueError):
            save_topology_json(topo, out_path)
        assert not out_path.exists()

        # Existing file must stay untouched when save fails
        valid_topo = get_preset("single_conv_with_lna")
        existing = tmp_path / "existing.json"
        save_topology_json(valid_topo, existing)
        orig_text = existing.read_text(encoding="utf-8")
        with pytest.raises(ValueError):
            save_topology_json(topo, existing)
        assert existing.read_text(encoding="utf-8") == orig_text


class TestScenariosCrashHardening:
    def test_sweep_lna_gain_vs_snr_handles_zero_k_and_non_finite(self) -> None:
        res = sweep_lna_gain_vs_snr(
            antenna_temp_k=0.0, line_loss_db=0.0, rx_nf_db=0.0, lna_nf_db=0.0
        )
        assert res
        for _g, t_sys, snr_out, dsnr in res:
            assert t_sys == 0.0
            assert math.isinf(snr_out) and snr_out > 0.0
            assert dsnr == 0.0

        with pytest.raises(ValueError):
            sweep_lna_gain_vs_snr(antenna_temp_k=float("nan"))
        with pytest.raises(ValueError):
            sweep_lna_gain_vs_snr(gain_db_values=[10.0, float("inf")])

    def test_sweep_rain_fade_handles_negative_rain_temp_without_link_budget(self) -> None:
        topo = ReceiverTopology(name="Bad Rain Temp")
        topo.add_block(
            RxAntennaBlock(
                id="ant",
                name="Ant",
                link_budget_enabled=False,
                rain_temp_k=-10.0,
            )
        )
        topo.add_block(LNABlock(id="lna", name="LNA"))
        topo.connect("ant", "lna", ConnectionKind.SIGNAL)

        assert sweep_rain_fade(topo) == []

    def test_scenario_1_panel_handles_overflow_and_underflow(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            sp = win.scenarios_panel
            # Overflowing gain
            sp.s1_stages_table.item(0, 1).setText("4000")
            sp._solve_scenario_1()
            assert "Input Error:" in sp.s1_summary_lbl.text()

            # Underflowing cumulative gain
            sp.s1_stages_table.item(0, 1).setText("-2000")
            sp.s1_stages_table.item(1, 1).setText("-2000")
            sp._solve_scenario_1()
            assert "Input Error:" in sp.s1_summary_lbl.text()
        finally:
            win.close()


class TestExportsAndDialogTimerHardening:
    def test_save_figure_png_writes_png_even_with_dots_or_other_suffix(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        panel = ChartsPanel()
        topo = get_preset("single_conv_with_lna")
        panel.update_charts(topo, analyze_topology(topo))

        for fname in ("chart_v1.2", "chart.bmp"):
            target = tmp_path / fname
            panel.save_figure_png(target)
            assert target.exists()
            assert target.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        panel.close()

    def test_circuit_math_dialog_copy_timer_is_owned_by_dialog(
        self, qapp: QApplication
    ) -> None:
        topo = get_preset("single_conv_with_lna")
        res = analyze_topology(topo)
        rep = validate_topology(topo)
        dlg = CircuitMathDialog(topo, res, rep)
        dlg.copy_latex_btn.click()
        assert dlg._copy_reset_timer.isActive()
        assert dlg._copy_reset_timer.parent() is dlg
        timers = dlg.findChildren(QTimer)
        assert dlg._copy_reset_timer in timers
        dlg.deleteLater()
        qapp.processEvents()
