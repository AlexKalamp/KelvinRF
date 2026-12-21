"""Regression tests for the UI/UX, chart, mnemonic, and bilingual polish pass."""

from __future__ import annotations

import os
import pathlib
import re
import sys
import warnings

from PySide6.QtWidgets import (
    QApplication,
    QGroupBox,
    QScrollArea,
    QToolBar,
    QToolButton,
    QWidget,
)
import pytest

from src.engine.models import BlockType
from src.engine.validator import DiagnosticIssue, Severity, ValidationReport
from src.gui import configure_qt_plugins
from src.gui.dialogs import FormulaReferenceDialog
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme
from src.i18n import block_label, set_language, translate_architecture

_SINGLE_AMP_RE = re.compile(r"(?<!&)&(?!&)")


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app, "dark")
    return app


def _assert_no_unescaped_ampersands(titles: list[str], context: str) -> None:
    bad = [t for t in titles if _SINGLE_AMP_RE.search(t)]
    assert not bad, f"Unescaped '&' mnemonic(s) found in {context}: {bad}"


def _assert_children_fit_width(widget: QWidget, context: str) -> None:
    for child in widget.findChildren(QWidget):
        if not child.isVisible():
            continue
        parent = child.parentWidget()
        assert parent is not None
        assert child.geometry().left() >= 0 and child.geometry().right() < parent.width(), (
            f"{type(child).__name__} overflows horizontally in {context}"
        )


class TestUiPolish:
    def test_inspector_pages_fit_panel_width_in_en_and_el(self, qapp: QApplication) -> None:
        win = MainWindow()
        try:
            win.resize(1440, 900)
            win.show()
            win.inspector_panel.setFixedWidth(320)
            for preset_id in ("superhet_fig_8_18", "ku_vsat_odu_lnb"):
                win.load_preset(preset_id)
                qapp.processEvents()
                for lang in ("en", "el"):
                    win.set_language_mode(lang, persist=False)
                    qapp.processEvents()
                    # Check empty page first
                    win.inspector_panel.set_block(None)
                    qapp.processEvents()
                    empty_page = win.inspector_panel._main_stack.currentWidget()
                    _assert_children_fit_width(empty_page, f"empty inspector page ({lang})")
                    # Check each block type page
                    for b in win.scene.topology.blocks.values():
                        win.inspector_panel.set_block(b, win.scene.topology)
                        qapp.processEvents()
                        editor_scroll = win.inspector_panel._main_stack.currentWidget()
                        assert isinstance(editor_scroll, QScrollArea)
                        assert editor_scroll.widget().width() <= editor_scroll.viewport().width(), (
                            f"Inspector content is wider than its viewport for {b.block_type.value} ({lang})"
                        )
                        page = win.inspector_panel._type_stack.currentWidget()
                        assert page.width() <= win.inspector_panel._type_stack.width(), (
                            f"Inspector page for {b.block_type.value} ({lang}) exceeds the 320px panel"
                        )
                        _assert_children_fit_width(page, f"{b.block_type.value} ({lang})")
        finally:
            win.inspector_panel.setMaximumWidth(460)
            win.set_language_mode("en", persist=False)
            set_language("en")
            win.close()

    def test_no_unescaped_qt_mnemonics_en_and_el(self, qapp: QApplication) -> None:
        win = MainWindow()
        try:
            for lang in ("en", "el"):
                win.set_language_mode(lang, persist=False)
                qapp.processEvents()

                bottom_titles = [
                    win.bottom_tabs.tabText(i) for i in range(win.bottom_tabs.count())
                ]
                _assert_no_unescaped_ampersands(bottom_titles, f"MainWindow.bottom_tabs ({lang})")

                scen_tab_titles = [
                    win.scenarios_panel.scenario_tabs.tabText(i)
                    for i in range(win.scenarios_panel.scenario_tabs.count())
                ]
                _assert_no_unescaped_ampersands(
                    scen_tab_titles, f"ScenariosPanel.scenario_tabs ({lang})"
                )

                scen_group_titles = [
                    gb.title() for gb in win.scenarios_panel.findChildren(QGroupBox)
                ]
                _assert_no_unescaped_ampersands(
                    scen_group_titles, f"ScenariosPanel QGroupBox ({lang})"
                )

                insp_group_titles = [
                    gb.title() for gb in win.inspector_panel.findChildren(QGroupBox)
                ]
                _assert_no_unescaped_ampersands(
                    insp_group_titles, f"InspectorPanel QGroupBox ({lang})"
                )

                dlg = FormulaReferenceDialog(win)
                dlg_titles = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
                _assert_no_unescaped_ampersands(
                    dlg_titles, f"FormulaReferenceDialog.tabs ({lang})"
                )
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")

    def test_diagnostics_clear_cards_detaches_old_cards(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("demo_faulty_lna_after_if")
        qapp.processEvents()
        old_cards = list(win.diagnostics_panel.issue_cards)
        assert old_cards

        win.load_preset("single_conv_with_lna")
        qapp.processEvents()
        for card in old_cards:
            assert card.parent() is None
            assert not card.isVisible()

    def test_compact_buttons_have_expected_object_names(self, qapp: QApplication) -> None:
        win = MainWindow()
        qapp.processEvents()
        for btn in (
            win.view._btn_in,
            win.view._btn_out,
            win.guidance_prev_btn,
            win.guidance_next_btn,
            win.guidance_dismiss_btn,
        ):
            assert btn.objectName() == "compactIconButton"

        for btn in (
            win.view._btn_fit,
            win.guidance_locate_btn,
            win.guidance_details_btn,
        ):
            assert btn.objectName() == "compactButton"

    def test_port_item_tooltips_retranslate_bilingually(self, qapp: QApplication) -> None:
        win = MainWindow()
        try:
            win.load_preset("superhet_fig_8_18")
            qapp.processEvents()
            mixer_item = next(
                it
                for it in win.scene.block_items.values()
                if it.block.block_type == BlockType.MIXER
            )
            lo_port = next(
                p for role, p in mixer_item.ports.items() if role.name == "LO_IN"
            )

            win.set_language_mode("en", persist=False)
            qapp.processEvents()
            en_tip = lo_port.toolTip()
            assert "Local Oscillator Input" in en_tip

            win.set_language_mode("el", persist=False)
            qapp.processEvents()
            el_tip = lo_port.toolTip()
            assert "Είσοδος Τοπικού Ταλαντωτή" in el_tip
            assert el_tip != en_tip
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")

    def test_unified_greek_mixer_spelling(self) -> None:
        assert block_label("mixer", "el") == "Μίκτης (Mixer)"
        assert translate_architecture("Multi-Stage Downconversion (2 mixers)", "el") == (
            "Πολυβάθμιος Υποβιβασμός (2 μίκτες)"
        )
        src_root = pathlib.Path(__file__).resolve().parents[1] / "src"
        for py_path in src_root.rglob("*.py"):
            txt = py_path.read_text(encoding="utf-8")
            assert "Μείκτ" not in txt and "μείκτ" not in txt, (
                f"Legacy spelling remained in {py_path}"
            )

    def test_scenario_1_parses_decimal_commas(self, qapp: QApplication) -> None:
        win = MainWindow()
        sp = win.scenarios_panel
        sp.s1_stages_table.item(0, 1).setText("12,5")
        sp.s1_stages_table.item(0, 2).setText("85,5")
        specs = sp._parse_s1_stages()
        assert specs[0].gain_db == pytest.approx(12.5)
        assert specs[0].noise_temp_k == pytest.approx(85.5)

    def test_all_chart_views_render_without_warnings(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.resize(1420, 880)
        win.show()
        win.bottom_tabs.setCurrentWidget(win.charts_panel)
        qapp.processEvents()

        try:
            for preset_id in ("geo_ku_link_margin", "superhet_fig_8_18"):
                win.load_preset(preset_id)
                qapp.processEvents()
                for idx in range(win.charts_panel.chart_combo.count()):
                    with warnings.catch_warnings(record=True) as caught:
                        warnings.simplefilter("always", UserWarning)
                        win.charts_panel.chart_combo.setCurrentIndex(idx)
                        qapp.processEvents()
                        win.charts_panel.figure.canvas.draw()
                    bad = [
                        str(w.message)
                        for w in caught
                        if "tight_layout" in str(w.message).lower()
                        or "constrained_layout" in str(w.message).lower()
                    ]
                    assert not bad, f"Chart view {idx} on {preset_id} warned: {bad}"
        finally:
            win.close()

    def test_diagnostics_tab_info_label_and_status_badge(self, qapp: QApplication) -> None:
        win = MainWindow()
        try:
            assert win.status_badge.minimumWidth() == 0
            info_report = ValidationReport(
                issues=[
                    DiagnosticIssue(
                        code="INFO_TEST",
                        severity=Severity.INFO,
                        title="Info",
                        message="Note",
                    )
                ]
            )
            win.set_language_mode("en", persist=False)
            win._update_diagnostics_tab_title(info_report)
            assert win.bottom_tabs.tabText(1) == "Diagnostics (1 info)"

            win.set_language_mode("el", persist=False)
            win._update_diagnostics_tab_title(info_report)
            assert win.bottom_tabs.tabText(1) == "Διαγνωστικά (1 πληρ.)"
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")
            win.close()

    def test_preset_dropdown_hint_banner_and_toolbar_fit_1080p_125pct(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            win.show()
            tb = win.findChild(QToolBar)
            assert tb is not None
            for size in ((1420, 824), (1536, 864)):
                for preset_id in (
                    "single_conv_with_lna",
                    "demo_faulty_lna_after_if",
                    "slides_75_lna_after_cable",
                ):
                    win.load_preset(preset_id)
                    for lang in ("en", "el"):
                        win.resize(*size)
                        win.set_language_mode(lang, persist=False)
                        qapp.processEvents()

                        # 1. Preset dropdown popup shows full preset text without 235 px clipping
                        view = win.preset_combo.view()
                        assert view is not None
                        fm = view.fontMetrics()
                        longest_px = max(
                            fm.horizontalAdvance(win.preset_combo.itemText(i))
                            for i in range(win.preset_combo.count())
                        )
                        assert view.minimumWidth() >= longest_px, (
                            f"Preset dropdown popup too narrow ({view.minimumWidth()} < {longest_px}) in {lang}"
                        )
                        assert win.preset_combo.currentText() in win.preset_combo.toolTip()

                        # 2. Canvas hint banner wraps cleanly without horizontal clipping
                        assert win._hint_lbl.wordWrap()
                        assert win._hint_lbl.geometry().right() < win._hint_bar.width(), (
                            f"Canvas hint banner clipped at {size} ({lang})"
                        )

                        # 3. Toolbar fits cleanly on one row with status_badge visible
                        sample = "Single Downconversion"
                        sample_metrics = [
                            win.status_badge.fontMetrics(),
                            fm,
                        ]
                        for btn in tb.findChildren(QToolButton):
                            if btn.objectName() != "qt_toolbar_ext_button" and btn.isVisible():
                                sample_metrics.append(btn.fontMetrics())
                        avg_char_px = max(
                            m.horizontalAdvance(sample) / len(sample)
                            for m in sample_metrics
                        )
                        is_win_offscreen = (
                            sys.platform == "win32"
                            and os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
                        )
                        if is_win_offscreen and avg_char_px > 8.5:
                            scaled_w = int(round(size[0] * (avg_char_px / 6.5)))
                            win.resize(scaled_w, size[1])
                        if tb.layout() is not None:
                            tb.layout().activate()
                        qapp.processEvents()

                        ext_visible = any(
                            getattr(c, "objectName", lambda: "")() == "qt_toolbar_ext_button"
                            and c.isVisible()
                            for c in tb.children()
                        )
                        assert tb.minimumSizeHint().width() <= win.width(), (
                            f"Toolbar minimum width overflows {win.width()}px "
                            f"({tb.minimumSizeHint().width()}px, avg_char_px={avg_char_px:.2f}) "
                            f"for {preset_id} ({lang})"
                        )
                        assert not ext_visible, (
                            f"Toolbar overflow button visible at {size} "
                            f"(tb_hint={tb.sizeHint().width()}, tb_w={tb.width()}, "
                            f"avg_char_px={avg_char_px:.2f}) for {preset_id} ({lang})"
                        )
                        assert win.status_badge.isVisible(), (
                            f"status_badge hidden at {size} for {preset_id} ({lang})"
                        )
                        assert win.status_badge.geometry().right() < tb.width(), (
                            f"status_badge clipped at {size} for {preset_id} ({lang})"
                        )
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")
            win.close()
