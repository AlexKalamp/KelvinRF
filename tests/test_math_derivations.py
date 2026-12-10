"""Tests for pure-Python live LaTeX circuit derivations, CircuitMathDialog, and Math menu."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    BandPassFilterBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    LNABlock,
    LNBBlock,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    build_circuit_derivation,
    get_preset,
    list_presets,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.dialogs import CircuitMathDialog, FormulaReferenceDialog
from src.gui.main_window import MainWindow
from src.gui.math_render import latex_img_html
from src.gui.theme import apply_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestCircuitDerivationEngine:
    def test_all_13_presets_generate_valid_latex_with_zero_fallbacks(self) -> None:
        for info in list_presets():
            topo = get_preset(info.id)
            res = analyze_topology(topo)
            deriv = build_circuit_derivation(topo, res)

            assert deriv.topology_name == topo.name
            assert len(deriv.sections) >= 5
            assert r"\section*{" in deriv.raw_latex
            assert r"\[" in deriv.raw_latex

            eq_count = 0
            for sec in deriv.sections:
                assert sec.title.strip()
                assert sec.steps
                for step in sec.steps:
                    assert step.explanation.strip(), f"Missing explanation in {info.id}: {sec.title}"
                    for expr, alt in step.equations:
                        eq_count += 1
                        rendered = latex_img_html(expr, alt=alt, block=True)
                        assert '<img src="data:image/png;base64,' in rendered, (
                            f"Failed LaTeX render in {info.id}: {expr}"
                        )
                        assert "<div class='eq-line'><code>" not in rendered, (
                            f"Fallback triggered in {info.id}: {expr}"
                        )
            assert eq_count >= 25

    def test_stage8_omt_bpf_lnb_and_antenna_loss_derivations(self) -> None:
        topo = ReceiverTopology(name="Stage 8 Math")
        ant = RxAntennaBlock(
            id="ant",
            name="Dish #1 (100% & Rx)",
            noise_temp_k=40.0,
            gain_dbi=41.0,
            rf_freq_hz=12.0e9,
            bandwidth_hz=100.0e6,
            antenna_loss_db=0.5,
            antenna_phys_temp_k=290.0,
        )
        omt = DiplexerOMTBlock(
            id="omt",
            name="Feed OMT & Diplexer",
            loss_db=0.4,
            polarization_mismatch_deg=20.0,
        )
        lnb = LNBBlock(
            id="lnb",
            name="Ku_LNB #1",
            gain_db=55.0,
            noise_temp_k=45.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
            lo_freq_hz=10.6e9,
        )
        bpf = BandPassFilterBlock(
            id="bpf",
            name="IF BPF [25 MHz]",
            loss_db=1.2,
            center_freq_hz=1.4e9,
            bandwidth_hz=25.0e6,
            constrain_noise_bandwidth=True,
        )
        for b in (ant, omt, lnb, bpf):
            topo.add_block(b)
        topo.connect("ant", "omt", ConnectionKind.SIGNAL)
        topo.connect("omt", "lnb", ConnectionKind.SIGNAL)
        topo.connect("lnb", "bpf", ConnectionKind.SIGNAL)

        res = analyze_topology(topo)
        deriv = build_circuit_derivation(topo, res)
        all_latex = "\n".join(
            expr for s in deriv.sections for st in s.steps for expr, _ in st.equations
        )
        assert "L_A" in all_latex
        assert r"L_{\mathrm{pol},1}" in all_latex
        assert r"\min(" in all_latex
        assert r"f_{\mathrm{img},2}" in all_latex
        # Special characters in user block names never break LaTeX rendering
        for sec in deriv.sections:
            for step in sec.steps:
                for expr, alt in step.equations:
                    rendered = latex_img_html(expr, alt=alt, block=True)
                    assert '<img src="data:image/png;base64,' in rendered
                    assert "<div class='eq-line'><code>" not in rendered

    def test_zero_kelvin_and_antenna_only_edge_cases(self) -> None:
        # 1. Antenna-only noiseless (TA = 0 K)
        topo_zero = ReceiverTopology(name="Ideal 0K")
        topo_zero.add_block(
            RxAntennaBlock(id="ant", name="Ideal Ant", noise_temp_k=0.0)
        )
        res_zero = analyze_topology(topo_zero)
        deriv_zero = build_circuit_derivation(topo_zero, res_zero)
        assert len(deriv_zero.sections) == 3
        for sec in deriv_zero.sections:
            for step in sec.steps:
                for expr, alt in step.equations:
                    rendered = latex_img_html(expr, alt=alt, block=True)
                    assert '<img src="data:image/png;base64,' in rendered
                    assert "<div class='eq-line'><code>" not in rendered

        # 2. Long 7-stage chain exercises Friis line splitting
        topo_long = ReceiverTopology(name="Long Chain")
        ant_l = RxAntennaBlock(id="ant", name="Ant")
        stages = [LNABlock(id="lna", name="LNA")] + [
            BandPassFilterBlock(id=f"f{i}", name=f"BPF {i}", loss_db=0.5)
            for i in range(1, 7)
        ]
        all_b = [ant_l, *stages]
        for b in all_b:
            topo_long.add_block(b)
        for s, d in zip(all_b[:-1], all_b[1:]):
            topo_long.connect(s.id, d.id, ConnectionKind.SIGNAL)
        res_long = analyze_topology(topo_long)
        deriv_long = build_circuit_derivation(topo_long, res_long)
        friis_sec = next(s for s in deriv_long.sections if "Friis" in s.title)
        friis_eq = friis_sec.steps[0].equations[0][0]
        assert r"\cdots" in friis_eq
        for sec in deriv_long.sections:
            for step in sec.steps:
                for expr, alt in step.equations:
                    assert "<div class='eq-line'><code>" not in latex_img_html(
                        expr, alt=alt, block=True
                    )


class TestCircuitMathDialogAndMenuGUI:
    def test_circuit_math_dialog_renders_and_copies_latex(
        self, qapp: QApplication
    ) -> None:
        topo = get_preset("ku_vsat_odu_lnb")
        res = analyze_topology(topo)
        rep = validate_topology(topo)

        dlg = CircuitMathDialog(topo, res, rep)
        qapp.processEvents()

        assert dlg.derivation is not None
        assert dlg.copy_latex_btn.isEnabled()
        html_src = dlg.browser.toHtml()
        assert '<img src="data:image/png;base64,' in html_src
        assert "<div class='eq-line'><code>" not in html_src
        assert "Friis Cascade Noise Analysis" in dlg.browser.toPlainText()

        dlg.copy_latex_btn.click()
        qapp.processEvents()
        assert dlg.last_copied_latex == dlg.derivation.raw_latex
        assert dlg.copy_latex_btn.text() == "Copied LaTeX!"
        cb = QApplication.clipboard()
        if cb is not None and cb.text():
            assert cb.text() == dlg.derivation.raw_latex
        dlg.close()

    def test_circuit_math_dialog_handles_blocked_or_empty_topology(
        self, qapp: QApplication
    ) -> None:
        empty_topo = ReceiverTopology(name="Empty")
        rep = validate_topology(empty_topo)
        dlg = CircuitMathDialog(empty_topo, None, rep)
        qapp.processEvents()

        assert dlg.derivation is None
        assert not dlg.copy_latex_btn.isEnabled()
        plain = dlg.browser.toPlainText()
        assert "No Active Circuit Calculation Available" in plain
        assert "Empty Topology" in plain
        dlg.close()

    def test_main_window_math_menu_and_toolbar_action(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        assert hasattr(win, "math_menu")
        assert hasattr(win, "act_circuit_math")
        assert win.act_circuit_math in win.math_menu.actions()
        assert win.act_formula_ref in win.math_menu.actions()

        # FormulaReferenceDialog remains intact with 3 tabs
        fref = FormulaReferenceDialog()
        assert fref.tabs.count() == 3
        fref.close()

        win.close()
