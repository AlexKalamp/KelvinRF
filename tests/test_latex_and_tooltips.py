"""Tests for offline LaTeX equation rendering, cleaned labels, and educational hover popups."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QTextBrowser
import pytest

from src.engine import analyze_topology, build_lab_report_html, get_preset, validate_topology
from src.gui import configure_qt_plugins
from src.gui.dialogs import FormulaReferenceDialog
from src.gui.glossary import GLOSSARY, glossary_tooltip_html
from src.gui.main_window import MainWindow
from src.gui.math_render import (
    latex_img_html,
    latex_num,
    render_latex_pixmap,
    render_latex_png,
    render_report_equations_pngs,
)
from src.gui.theme import apply_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestMathRendererAndGlossary:
    def test_math_render_png_html_pixmap_and_fallback(self, qapp: QApplication) -> None:
        png, lw, lh = render_latex_png(r"T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{comp}}")
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert lw > 20 and lh > 8

        html_block = latex_img_html(r"F = 1 + \frac{T_e}{T_0}", alt="F = 1 + Te/T0", block=True)
        assert '<div class="eq-line"' in html_block
        assert '<img src="data:image/png;base64,' in html_block
        assert 'alt="F = 1 + Te/T0"' in html_block

        html_inline = latex_img_html(r"k_B", block=False)
        assert '<div class="eq-line"' not in html_inline
        assert '<img src="data:image/png;base64,' in html_inline

        # Unsupported LaTeX command falls back cleanly without raising
        fallback = latex_img_html(r"\nonexistentcommand{x}", alt="fallback_expr")
        assert "<code>fallback_expr</code>" in fallback

        pm = render_latex_pixmap(r"G/T = G_{\mathrm{rx}} - 10\log_{10}(T_{\mathrm{sys}})")
        assert not pm.isNull()
        assert pm.devicePixelRatio() == pytest.approx(2.0)

        assert latex_num(math.nan) == r"\mathrm{NaN}"
        assert latex_num(math.inf) == r"\infty"
        assert latex_num(math.inf, signed=True) == r"+\infty"
        assert latex_num(-math.inf) == r"-\infty"
        assert r"\times 10^{-23}" in latex_num(1.380649e-23, decimals=2)

    def test_all_glossary_entries_render_latex_hover_cards(self, qapp: QApplication) -> None:
        assert len(GLOSSARY) >= 45
        for key, entry in GLOSSARY.items():
            assert entry.summary.strip()
            tip = glossary_tooltip_html(key)
            assert "<table cellspacing=\"0\"" in tip, key
            assert '<img src="data:image/png;base64,' in tip, key
            assert "<div class='eq-line'><code>" not in tip, key
            assert "<b>Units:</b>" in tip, key
            assert "=" in tip, key

    def test_latex_png_transparent_background_for_dark_mode(
        self, qapp: QApplication
    ) -> None:
        expr = r"T_{\mathrm{sys}} = T_A + T_{\mathrm{comp}}"
        png_bytes, _lw, _lh = render_latex_png(expr, color="#E0F2FE")
        img = QImage.fromData(png_bytes, "PNG")
        assert not img.isNull()
        assert img.hasAlphaChannel()
        assert img.pixelColor(0, 0).alpha() == 0

        opaque_white = 0
        ink_pixels = 0
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                if c.alpha() == 255 and c.red() > 250 and c.green() > 250 and c.blue() > 250:
                    opaque_white += 1
                elif c.alpha() > 0:
                    ink_pixels += 1
        assert opaque_white == 0
        assert ink_pixels > 0

        eq_html = latex_img_html(expr, color="#E0F2FE", block=True)
        tb = QTextBrowser()
        try:
            tb.resize(400, 120)
            tb.setHtml(
                f"<html><body style=\"background-color:#111C2E; margin:10px;\">{eq_html}</body></html>"
            )
            tb.show()
            qapp.processEvents()
            rendered = tb.grab().toImage()

            white_px = 0
            dark_bg_px = 0
            light_ink_px = 0
            for y in range(10, 55):
                for x in range(10, 220):
                    c = rendered.pixelColor(x, y)
                    if c.red() > 240 and c.green() > 240 and c.blue() > 240:
                        white_px += 1
                    elif (
                        abs(c.red() - 0x11) <= 3
                        and abs(c.green() - 0x1C) <= 3
                        and abs(c.blue() - 0x2E) <= 3
                    ):
                        dark_bg_px += 1
                    elif c.blue() > 120:
                        light_ink_px += 1

            assert white_px == 0
            assert dark_bg_px > 0
            assert light_ink_px > 0
        finally:
            tb.close()

    def test_report_equations_prerender(self) -> None:
        eqs = render_report_equations_pngs()
        assert len(eqs) == 7
        for title, png_bytes, lw, lh in eqs:
            assert title
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
            assert lw > 10 and lh > 6


class TestLatexAndTooltipsAcrossPanels:
    def test_formula_reference_dialog_embeds_latex_images(self, qapp: QApplication) -> None:
        dlg = FormulaReferenceDialog()
        assert dlg.tabs.count() == 3
        for idx in range(dlg.tabs.count()):
            browser = dlg.tabs.widget(idx)
            assert isinstance(browser, QTextBrowser)
            src_html = browser.toHtml()
            assert '<img src="data:image/png;base64,' in src_html
            assert "<div class='eq-line'><code>" not in src_html
        dlg.close()

    def test_scenarios_panel_latex_derivations_feasible_and_infeasible(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        sp = win.scenarios_panel
        qapp.processEvents()

        for browser in (sp.s1_steps_text, sp.s2_steps_text, sp.s3_steps_text):
            assert isinstance(browser, QTextBrowser)
            src_html = browser.toHtml()
            assert '<img src="data:image/png;base64,' in src_html
            assert "<div class='eq-line'><code>" not in src_html

        # Infeasible Scenario 3 still renders LaTeX ceiling equations
        sp.s3_target_dsnr_spin.setValue(25.0)
        sp.s3_solve_btn.click()
        qapp.processEvents()
        inf_html = sp.s3_steps_text.toHtml()
        assert '<img src="data:image/png;base64,' in inf_html
        assert "<div class='eq-line'><code>" not in inf_html
        assert "INFEASIBLE" in sp.s3_summary_lbl.text()

        # Glossary tooltips attached to Scenario inputs
        for lbl in sp.findChildren(QLabel):
            if lbl.property("glossary"):
                assert '<img src="data:image/png;base64,' in lbl.toolTip()

        win.close()

    def test_metrics_panel_kpi_and_table_header_hover_cards(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("single_conv_with_lna")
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
            mp.lna_comparison_card,
        )
        for card in cards:
            tip = card.toolTip()
            assert '<img src="data:image/png;base64,' in tip
            assert "=" in tip

        assert mp.stage_table.columnCount() == 15
        header_labels = [
            mp.stage_table.horizontalHeaderItem(c).text()
            for c in range(mp.stage_table.columnCount())
        ]
        assert "Block Type" in header_labels
        assert "Noise Temp (K)" in header_labels
        assert "Noise Fig. (dB)" in header_labels
        assert "Friis ΔT (K)" in header_labels
        assert "Output Freq" in header_labels

        for col in range(mp.stage_table.columnCount()):
            hdr = mp.stage_table.horizontalHeaderItem(col)
            assert hdr is not None
            assert '<img src="data:image/png;base64,' in hdr.toolTip()

        win.close()

    def test_inspector_panel_glossary_labels_and_formula_banners(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.load_preset("ku_vsat_odu_lnb")
        qapp.processEvents()

        insp = win.inspector_panel
        win.scene.clearSelection()
        qapp.processEvents()
        assert insp._main_stack.currentIndex() == 0

        for block_id in ("ant", "omt", "lnb", "if_bpf"):
            win.scene.focus_block(block_id)
            qapp.processEvents()

        win.load_preset("single_conv_with_lna")
        qapp.processEvents()
        for block_id in ("lna", "cable", "mix1", "lo1"):
            win.scene.focus_block(block_id)
            qapp.processEvents()

        glossary_labels = [
            lbl for lbl in insp.findChildren(QLabel) if lbl.property("glossary")
        ]
        assert len(glossary_labels) >= 20
        for lbl in glossary_labels:
            assert '<img src="data:image/png;base64,' in lbl.toolTip()

        # Formula banners display crisp rendered pixmaps
        pixmap_labels = [
            lbl for lbl in insp.findChildren(QLabel) if not lbl.pixmap().isNull()
        ]
        assert len(pixmap_labels) >= 4

        win.close()

    def test_charts_and_lab_report_embedded_equations(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.load_preset("ku_vsat_odu_lnb")
        qapp.processEvents()
        for idx in range(4):
            win.charts_panel.chart_combo.setCurrentIndex(idx)
            qapp.processEvents()
            assert len(win.charts_panel.figure.axes) >= 1

        win.load_preset("single_conv_no_lna")
        win.charts_panel.chart_combo.setCurrentIndex(2)
        qapp.processEvents()
        assert '<img src="data:image/png;base64,' in win.charts_panel.hyp_lna_nf_label.toolTip()

        win.load_preset("single_conv_with_lna")
        qapp.processEvents()
        html_out = win.export_lab_report_html(tmp_path / "latex_report.html")
        html_text = html_out.read_text(encoding="utf-8")
        assert "Applied RF Equations" in html_text
        assert "Boltzmann &amp; Reference Constants" in html_text
        assert "data:image/png;base64," in html_text

        pdf_out = win.export_lab_report_pdf(tmp_path / "latex_report.pdf")
        assert pdf_out.read_bytes()[:5] == b"%PDF-"

        # Pure-engine headless fallback emits clean HTML subscripts
        topo = get_preset("single_conv_with_lna")
        headless_html = build_lab_report_html(
            topo, analyze_topology(topo), validate_topology(topo)
        )
        assert "T<sub>comp</sub>" in headless_html
        assert "T<sub>sys</sub>" in headless_html

        win.close()
