"""Tests for the 300 DPI vector PDF lab report renderer and light-paper exports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.main_window import MainWindow
from src.gui.pdf_report import export_lab_report_pdf
from src.gui.theme import (
    BLOCK_COLORS,
    COLORS,
    apply_theme,
    get_theme_mode,
    temporary_light_palette,
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app, "dark")
    return app


def test_temporary_light_palette_restores_on_exception() -> None:
    saved_colors = dict(COLORS)
    saved_block_colors = dict(BLOCK_COLORS)
    saved_mode = get_theme_mode()

    with pytest.raises(RuntimeError, match="boom"):
        with temporary_light_palette():
            assert COLORS["bg_canvas"] == "#FFFFFF" or COLORS["bg_canvas"] == "#F8FAFC"
            assert COLORS != saved_colors or saved_mode == "light"
            raise RuntimeError("boom")

    assert COLORS == saved_colors
    assert BLOCK_COLORS == saved_block_colors
    assert get_theme_mode() == saved_mode


@pytest.mark.parametrize("theme_mode", ["dark", "light"])
def test_main_window_pdf_export_presets_and_preserves_ui_state(
    qapp: QApplication, tmp_path: Path, theme_mode: str
) -> None:
    apply_theme(qapp, theme_mode)
    win = MainWindow()
    win.confirm_unsaved_changes = False
    try:
        orig_colors = dict(COLORS)
        orig_block_colors = dict(BLOCK_COLORS)
        orig_chart_size = tuple(
            float(v) for v in win.charts_panel.figure.get_size_inches()
        )

        for preset_id, lang in (
            ("geo_ku_link_margin", "el"),
            ("geo_ku_link_margin", "en"),
            ("single_conv_with_lna", "en"),
            ("demo_faulty_lna_after_if", "el"),
        ):
            win.set_language_mode(lang, persist=False)
            win.load_preset(preset_id)
            win.charts_panel.chart_combo.setCurrentIndex(1)
            qapp.processEvents()

            out_pdf = tmp_path / f"{theme_mode}_{preset_id}_{lang}.pdf"
            written = win.export_lab_report_pdf(out_pdf)
            assert written == out_pdf
            raw = out_pdf.read_bytes()
            assert raw[:5] == b"%PDF-"
            assert len(raw) > 15_000

            assert COLORS == orig_colors
            assert BLOCK_COLORS == orig_block_colors
            assert get_theme_mode() == theme_mode
            assert win.charts_panel.chart_combo.currentIndex() == 1
            after_size = tuple(
                float(v) for v in win.charts_panel.figure.get_size_inches()
            )
            assert after_size == pytest.approx(orig_chart_size, abs=1e-6)
    finally:
        win.set_language_mode("en", persist=False)
        apply_theme(qapp, "dark")
        win.close()


def test_antenna_only_pdf_fallback_without_equation_images(
    qapp: QApplication, tmp_path: Path
) -> None:
    topo = ReceiverTopology(name="Antenna Only Test")
    topo.add_block(RxAntennaBlock(id="ant", name="Rx Dish", noise_temp_k=45.0))
    rep = validate_topology(topo)
    res = analyze_topology(topo)

    out_pdf = tmp_path / "antenna_only_fallback.pdf"
    written = export_lab_report_pdf(
        out_pdf,
        topo,
        res,
        rep,
        schematic_png_bytes=None,
        chart_images=None,
        equation_images=None,
    )
    assert written.is_file()
    raw = written.read_bytes()
    assert raw[:5] == b"%PDF-"
    assert len(raw) > 2_000
