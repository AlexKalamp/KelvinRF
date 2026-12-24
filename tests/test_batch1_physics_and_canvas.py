"""Regression tests for Batch 1 fixes (#5-#12, #15-#16)."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    CableBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    build_circuit_derivation,
    build_lab_report_html,
    get_preset,
    sweep_lna_noise_linearity_tradeoff,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.canvas.block_item import PortItem, PortRole
from src.gui.glossary import GLOSSARY, glossary_tooltip_html
from src.gui.main_window import MainWindow
from src.gui.math_render import latex_img_html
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


class TestBatch1PhysicsAndDerivations:
    def test_omt_polarization_loss_in_cascaded_linearity_and_mds(self) -> None:
        topo = ReceiverTopology(name="OMT Linearity")
        ant = RxAntennaBlock(id="ant", name="Ant", noise_temp_k=50.0, bandwidth_hz=36e6)
        omt = DiplexerOMTBlock(
            id="omt", name="OMT", loss_db=0.0, polarization_mismatch_deg=60.0
        )
        lna = LNABlock(
            id="lna",
            name="LNA",
            gain_db=20.0,
            noise_figure_db=1.0,
            iip3_dbm=0.0,
            p1db_in_dbm=-10.0,
        )
        for b in (ant, omt, lna):
            topo.add_block(b)
        topo.connect("ant", "omt", ConnectionKind.SIGNAL)
        topo.connect("omt", "lna", ConnectionKind.SIGNAL)

        res = analyze_topology(topo)
        assert res.linearity is not None
        pol_loss = omt.get_polarization_loss_db()
        assert pol_loss == pytest.approx(6.0206, abs=1e-3)
        assert res.linearity.iip3_dbm == pytest.approx(pol_loss, abs=1e-3)
        assert res.linearity.oip3_dbm == pytest.approx(20.0, abs=1e-3)
        assert res.linearity.p1db_in_dbm == pytest.approx(-10.0 + pol_loss, abs=1e-3)
        assert res.linearity.p1db_out_dbm == pytest.approx(9.0, abs=1e-3)

        # Injecting signal equal to MDS yields SNR_out == 0.0 dB
        ant.signal_power_dbw = res.linearity.mds_dbm - 30.0
        res_mds = analyze_topology(topo)
        assert res_mds.snr_out_db == pytest.approx(0.0, abs=1e-6)

        # Intermediate OMT attenuates carrier power reaching downstream Mixer IIP3
        topo2 = ReceiverTopology(name="Mid OMT")
        ant2 = RxAntennaBlock(id="ant", name="Ant")
        lna2 = LNABlock(id="lna", name="LNA", gain_db=20.0, iip3_dbm=20.0)
        omt2 = DiplexerOMTBlock(
            id="omt", name="OMT", loss_db=0.0, polarization_mismatch_deg=60.0
        )
        mix2 = MixerBlock(id="mix", name="Mix", gain_db=-7.0, iip3_dbm=10.0)
        lo2 = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        for b in (ant2, lna2, omt2, mix2, lo2):
            topo2.add_block(b)
        topo2.connect("ant", "lna", ConnectionKind.SIGNAL)
        topo2.connect("lna", "omt", ConnectionKind.SIGNAL)
        topo2.connect("omt", "mix", ConnectionKind.SIGNAL)
        topo2.connect("lo", "mix", ConnectionKind.LO)
        res2 = analyze_topology(topo2)
        assert res2.linearity is not None
        # Effective gain before mixer is 20 - 6.0206 = 13.9794 dB -> mixer term = 25/10 = 2.5
        # LNA term = 1/100 = 0.01 -> total = 2.51 -> IIP3 = -10*log10(2.51) = -3.9967 dBm
        assert res2.linearity.iip3_dbm == pytest.approx(-3.9967, abs=1e-2)
        mix_stage = next(s for s in res2.stages if s.block_id == "mix")
        assert mix_stage.iip3_contribution_pct == pytest.approx(
            100.0 * 2.5 / 2.51, abs=0.1
        )

    def test_derivations_geo_ku_rain_ta_and_omt_pol_equations(self) -> None:
        topo = get_preset("geo_ku_link_margin")
        res = analyze_topology(topo)
        deriv = build_circuit_derivation(topo, res)
        sec0_latex = "\n".join(
            expr for step in deriv.sections[0].steps for expr, _ in step.equations
        )
        # Pre-loss rain-adjusted TA is ~123.01 K (not stale 50.00 K)
        assert r"L_{\mathrm{rain}}" in sec0_latex
        assert "123.01" in sec0_latex
        assert r"\frac{50.00}" not in sec0_latex

        # Add OMT polarization mismatch and confirm ΔSNR_chain & C/N0 include L_pol
        omt = topo.blocks["omt"]
        assert isinstance(omt, DiplexerOMTBlock)
        omt.polarization_mismatch_deg = 30.0
        res_pol = analyze_topology(topo)
        deriv_pol = build_circuit_derivation(topo, res_pol)
        all_eqs = [
            (expr, alt)
            for sec in deriv_pol.sections
            for step in sec.steps
            for expr, alt in step.equations
        ]
        all_latex = "\n".join(expr for expr, _ in all_eqs)
        assert f"- {res_pol.total_pol_loss_db:.2f}" in all_latex
        assert r"L_{\mathrm{pol}}" in all_latex
        assert r"G_{\mathrm{rx,eff}}" in all_latex
        for expr, alt in all_eqs:
            rendered = latex_img_html(expr, alt=alt, block=True)
            assert '<img src="data:image/png;base64,' in rendered
            assert "<div class='eq-line'><code>" not in rendered


class TestBatch1ChartsAndGlossary:
    def test_chart_view2_asymptote_and_multi_lna(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            cp = win.charts_panel
            cp.chart_combo.setCurrentIndex(2)
            for preset_id, expected_min_k in (
                ("ku_vsat_odu_lnb", 129.32),
                ("slides_75_lna_after_cable", 53.79),
                ("demo_faulty_lna_after_if", 8930.75),
            ):
                win.load_preset(preset_id)
                qapp.processEvents()
                sweep = cp._compute_lna_sweep(win.scene.topology, win.last_analysis)
                assert sweep is not None
                assert sweep["has_pre_stages"] is True
                assert sweep["t_sys_min"] == pytest.approx(expected_min_k, abs=0.5)
                if preset_id == "demo_faulty_lna_after_if":
                    assert sweep["max_dsnr"] == pytest.approx(0.0, abs=0.05)

            # Multi-stage LNB -> Cable -> LNA sweeps front-end LNB against single-LNB bypass
            topo = ReceiverTopology(name="LNB plus LNA")
            ant = RxAntennaBlock(id="ant", name="Ant", noise_temp_k=50.0)
            lnb = LNBBlock(id="lnb", name="Front LNB", gain_db=50.0, noise_figure_db=0.8)
            cab = CableBlock(id="cab", name="IFL", loss_db=5.0)
            lna = LNABlock(id="lna", name="Post LNA", gain_db=20.0, noise_figure_db=2.0)
            for b in (ant, lnb, cab, lna):
                topo.add_block(b)
            topo.connect("ant", "lnb", ConnectionKind.SIGNAL)
            topo.connect("lnb", "cab", ConnectionKind.SIGNAL)
            topo.connect("cab", "lna", ConnectionKind.SIGNAL)
            win.load_custom_topology(topo)
            qapp.processEvents()
            sweep = cp._compute_lna_sweep(win.scene.topology, win.last_analysis)
            assert sweep is not None
            assert sweep["label"] == "Front LNB"
            assert sweep["is_lnb"] is True
            # Compare against disabling only lnb (keeping lna enabled)
            no_lnb = ReceiverTopology(name="No LNB")
            no_lnb.add_block(RxAntennaBlock(id="ant", name="Ant", noise_temp_k=50.0))
            no_lnb.add_block(CableBlock(id="cab", name="IFL", loss_db=5.0))
            no_lnb.add_block(LNABlock(id="lna", name="Post LNA", gain_db=20.0, noise_figure_db=2.0))
            no_lnb.connect("ant", "cab", ConnectionKind.SIGNAL)
            no_lnb.connect("cab", "lna", ConnectionKind.SIGNAL)
            base = analyze_topology(no_lnb, compute_lna_comparison=False)
            assert sweep["orig_dsnr_db"] == pytest.approx(
                win.last_analysis.snr_out_db - base.snr_out_db, abs=1e-4
            )
        finally:
            win.close()

    def test_chart_view4_no_fabricated_linearity_and_operating_legend(
        self, qapp: QApplication
    ) -> None:
        # 1. Existing LNA with IIP3=None -> must match analyze_topology exactly
        topo = ReceiverTopology(name="LNA No IIP3")
        ant = RxAntennaBlock(id="ant", name="Ant")
        lna = LNABlock(id="lna", name="LNA", gain_db=10.0, noise_figure_db=1.0, iip3_dbm=None, p1db_in_dbm=None)
        mix = MixerBlock(id="mix", name="Mix", gain_db=-7.0, noise_figure_db=7.0, iip3_dbm=12.0, p1db_in_dbm=2.0)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        for b in (ant, lna, mix, lo):
            topo.add_block(b)
        topo.connect("ant", "lna", ConnectionKind.SIGNAL)
        topo.connect("lna", "mix", ConnectionKind.SIGNAL)
        topo.connect("lo", "mix", ConnectionKind.LO)
        res = analyze_topology(topo)
        assert res.linearity is not None
        rows = sweep_lna_noise_linearity_tradeoff(topo, gain_db_values=[10.0])
        assert rows[0]["iip3_dbm"] == pytest.approx(res.linearity.iip3_dbm, abs=1e-6)
        assert rows[0]["p1db_in_dbm"] == pytest.approx(res.linearity.p1db_in_dbm, abs=1e-6)

        # 2. P1dB-only chain displays empty-state message (1 axis), and geo_ku shows Operating G
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            topo_p1db = ReceiverTopology(name="P1dB Only")
            topo_p1db.add_block(RxAntennaBlock(id="ant", name="Ant"))
            topo_p1db.add_block(LNABlock(id="lna", name="LNA", iip3_dbm=None, p1db_in_dbm=-10.0))
            topo_p1db.connect("ant", "lna", ConnectionKind.SIGNAL)
            win.load_custom_topology(topo_p1db)
            win.charts_panel.chart_combo.setCurrentIndex(4)
            qapp.processEvents()
            assert len(win.charts_panel.figure.axes) == 1

            win.load_preset("geo_ku_link_margin")
            win.charts_panel.chart_combo.setCurrentIndex(4)
            qapp.processEvents()
            ax1 = win.charts_panel.figure.axes[0]
            legend_labels = [t.get_text() for t in ax1.get_legend().get_texts()]
            assert "Operating G" in legend_labels
        finally:
            win.close()

    def test_glossary_metrics_and_report_consistency(self, qapp: QApplication) -> None:
        assert "T_{\\mathrm{sky}}" in GLOSSARY["rain_atten"].latex[0]
        assert "T_{\\mathrm{ground}}" in GLOSSARY["rain_atten"].latex[0]
        assert "T_{\\mathrm{sys}}" in GLOSSARY["noise_share"].latex[0]
        assert "L_{\\mathrm{pol}}" in GLOSSARY["net_gain"].latex[0]

        try:
            for lang in ("en", "el"):
                set_language(lang)
                for key in ("rain_atten", "rain_temp", "noise_share", "net_gain"):
                    tip = glossary_tooltip_html(key)
                    assert '<img src="data:image/png;base64,' in tip
                    assert "<div class='eq-line'><code>" not in tip
        finally:
            set_language("en")

        topo = get_preset("geo_ku_link_margin")
        topo.blocks["omt"].polarization_mismatch_deg = 30.0
        res = analyze_topology(topo)
        rep = validate_topology(topo)
        html_doc = build_lab_report_html(topo, res, rep)
        assert "50% of Tsys" in html_doc
        assert "50% of Tcomp" not in html_doc
        assert "Signal at Antenna Output" in html_doc
        assert "Signal at LNA Input" not in html_doc

        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_custom_topology(topo)
            qapp.processEvents()
            assert "L<sub>pol</sub>" in win.metrics_panel.card_gt.sub_lbl.text()
        finally:
            win.close()


class TestBatch1CanvasAndTopology:
    def test_tight_pill_wire_keeps_ports_clickable_and_safe_cleanup(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.show()
            win.load_preset("single_conv_with_lna")
            sc = win.scene
            ant_item = sc.block_items["ant"]
            lna_item = sc.block_items["lna"]
            # Move LNA close to Antenna so wire gap < pill width
            lna_item.setPos(ant_item.pos() + QPointF(ant_item.width + 20.0, 0.0))
            qapp.processEvents()

            wire = next(
                w
                for w in sc.wire_items.values()
                if w.source_port.parent_block_item is ant_item
            )
            assert wire._tight_pill is True
            assert wire.zValue() == 0.0
            assert not hasattr(wire, "_pill_overlay")

            # Port must be top-most hit-testable item at both ends
            src_top = sc.items(wire.source_port.scenePos())[0]
            dst_top = sc.items(wire.target_port.scenePos())[0]
            assert isinstance(src_top, PortItem)
            assert isinstance(dst_top, PortItem)

            # Foreground tight pill renders cleanly in PNG and SVG exports
            img = sc.render_schematic_image()
            assert not img.isNull()
            svg_path = win.export_schematic(tmp_path / "tight_pill.svg")
            assert svg_path.is_file()
            assert QSvgRenderer(str(svg_path)).isValid()

            # Reproduce the Windows offscreen crash sequence with all chain wires tight
            win.load_preset("single_conv_with_lna")
            qapp.processEvents()
            chain_ids = ["ant", "lna", "cable", "mix1", "if_amp"]
            cur_x = sc.block_items["ant"].pos().x()
            base_y = sc.block_items["ant"].pos().y()
            for bid in chain_ids[1:]:
                prev_id = chain_ids[chain_ids.index(bid) - 1]
                cur_x += sc.block_items[prev_id].width + 20.0
                sc.block_items[bid].setPos(QPointF(cur_x, base_y))
            qapp.processEvents()

            signal_wires = [
                w for w in sc.wire_items.values() if w.kind == ConnectionKind.SIGNAL
            ]
            assert signal_wires and all(w._tight_pill for w in signal_wires)

            sc.focus_block("cable")
            sc.delete_selected()
            sc.focus_block("lna")
            qapp.processEvents()
            assert win.undo()
            qapp.processEvents()
            assert win.redo()
            qapp.processEvents()

            # Rebuilding/clearing scene with tight pills active must not raise
            win.load_preset("ku_vsat_odu_lnb")
            qapp.processEvents()
        finally:
            win.close()

    def test_wire_drag_cancelled_on_delete_escape_focus_loss_and_ungrab(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            sc = win.scene
            view = win.view
            for trigger in ("delete_block", "delete_selected", "escape", "focus_out", "ungrab"):
                win.load_preset("single_conv_with_lna")
                qapp.processEvents()
                ant_item = sc.block_items["ant"]
                src_port = ant_item.ports[PortRole.SIGNAL_OUT]
                sc.begin_wire_drag(src_port, src_port.scenePos() + QPointF(80.0, 0.0))
                assert sc._temp_wire is not None

                if trigger == "delete_block":
                    sc.delete_block("ant")
                elif trigger == "delete_selected":
                    ant_item.setSelected(True)
                    sc.delete_selected()
                elif trigger == "escape":
                    ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
                    view.keyPressEvent(ev)
                elif trigger == "focus_out":
                    view.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
                else:
                    src_port.sceneEvent(QEvent(QEvent.Type.UngrabMouse))

                assert sc._temp_wire is None, trigger
                assert sc._drag_source_port is None, trigger
                for blk_item in sc.block_items.values():
                    for port in blk_item.ports.values():
                        assert port._drag_highlight is None, trigger
                        assert port.opacity() == 1.0, trigger
        finally:
            win.close()

    def test_space_pan_resets_on_focus_out(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            view = win.view
            press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
            view.keyPressEvent(press)
            assert view._space_held is True
            view.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut))
            assert view._space_held is False
            assert view._panning is False
        finally:
            win.close()

    def test_bypassed_extra_antenna_and_effective_ta_card(
        self, qapp: QApplication
    ) -> None:
        topo = ReceiverTopology(name="Dual Antenna")
        ant1 = RxAntennaBlock(id="ant1", name="Bypassed Ant", enabled=False)
        ant2 = RxAntennaBlock(id="ant2", name="Active Ant", enabled=True)
        lna = LNABlock(id="lna", name="LNA")
        cab = CableBlock(id="cab", name="Cable")
        for b in (ant1, ant2, lna, cab):
            topo.add_block(b)
        topo.connect("ant2", "lna", ConnectionKind.SIGNAL)
        topo.connect("lna", "cab", ConnectionKind.SIGNAL)

        chain = topo.ordered_signal_chain(include_disabled=True)
        assert [b.id for b in chain] == ["ant2", "lna", "cab"]

        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.load_custom_topology(topo)
            qapp.processEvents()
            assert win.scene.reorder_block("lna", 1) is True
            assert [b.id for b in win.scene.topology.ordered_signal_chain(include_disabled=True)] == [
                "ant2",
                "cab",
                "lna",
            ]
            win.scene.auto_layout()
            for bid in ("ant2", "cab", "lna"):
                assert win.scene.block_items[bid].pos().y() == pytest.approx(200.0)

            # Antenna card shows effective TA (~126.8 K) on geo_ku_link_margin, not raw 50 K
            win.load_preset("geo_ku_link_margin")
            qapp.processEvents()
            summary = win.scene.block_items["ant"]._param_summary()
            assert "126.8 K" in summary
            assert "TA: 50 K" not in summary
        finally:
            win.close()
