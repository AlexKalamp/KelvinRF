"""Tests for Light / Dark Mode toggle, theme propagation, and QSettings persistence."""

from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import QApplication
import pytest

from src import APP_LAB, APP_NAME
from src.gui import configure_qt_plugins
from src.gui.dialogs import CircuitMathDialog, FormulaReferenceDialog
from src.gui.glossary import glossary_tooltip_html
from src.gui.main_window import MainWindow
from src.gui.theme import (
    BLOCK_COLORS,
    COLORS,
    DARK_BLOCK_COLORS,
    DARK_COLORS,
    LIGHT_BLOCK_COLORS,
    LIGHT_COLORS,
    THEME_SETTINGS_KEY,
    apply_theme,
    get_theme_mode,
    load_saved_theme_mode,
    normalize_theme_mode,
    save_theme_mode,
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app, "dark")
    return app


def _snapshot_theme_setting() -> tuple[bool, object]:
    settings = QSettings(APP_LAB, APP_NAME)
    exists = settings.contains(THEME_SETTINGS_KEY)
    prev = settings.value(THEME_SETTINGS_KEY) if exists else None
    return exists, prev


def _restore_theme_setting(exists: bool, prev: object) -> None:
    settings = QSettings(APP_LAB, APP_NAME)
    if exists:
        settings.setValue(THEME_SETTINGS_KEY, prev)
    else:
        settings.remove(THEME_SETTINGS_KEY)
    settings.sync()


class TestThemeModeAndPersistence:
    def test_normalize_theme_mode_defaults_to_dark(self) -> None:
        assert normalize_theme_mode(None) == "dark"
        assert normalize_theme_mode("") == "dark"
        assert normalize_theme_mode("unknown") == "dark"
        assert normalize_theme_mode("DARK") == "dark"
        assert normalize_theme_mode("Light") == "light"
        assert normalize_theme_mode(" light ") == "light"

    def test_save_and_load_theme_mode_roundtrip(self, qapp: QApplication) -> None:
        had_key, prev_val = _snapshot_theme_setting()
        try:
            save_theme_mode("light")
            assert load_saved_theme_mode() == "light"
            save_theme_mode("dark")
            assert load_saved_theme_mode() == "dark"
        finally:
            _restore_theme_setting(had_key, prev_val)


class TestLightDarkThemeToggle:
    def test_settings_menu_has_checkable_light_mode_action(self, qapp: QApplication) -> None:
        apply_theme(qapp, "dark")
        win = MainWindow()
        try:
            assert win.act_light_mode in win.settings_menu.actions()
            assert win.act_light_mode.isCheckable()
            assert win.act_light_mode.isChecked() is False
            assert win.act_light_mode.shortcut() == QKeySequence("Ctrl+Shift+T")
            assert get_theme_mode() == "dark"
        finally:
            win.close()

    def test_live_toggle_updates_canvas_charts_panels_math_and_glossary(
        self, qapp: QApplication
    ) -> None:
        had_key, prev_val = _snapshot_theme_setting()
        apply_theme(qapp, "dark")
        win = MainWindow()
        try:
            # Load preset with diagnostics + active chain so guidance bar, badges, charts & math populate
            win.load_preset("demo_faulty_lna_after_if")
            first_id = next(iter(win.scene.topology.blocks))
            win.scene.focus_block(first_id)

            dark_img = win.scene.render_schematic_image()
            assert dark_img.pixelColor(2, 2) == QColor(DARK_COLORS["bg_canvas"])
            dark_tip = glossary_tooltip_html("t_sys")
            assert DARK_COLORS["math_ink"] in dark_tip

            # Toggle via QAction trigger (persists to QSettings) -> Light Mode
            win.act_light_mode.trigger()
            assert get_theme_mode() == "light"
            assert win.act_light_mode.isChecked() is True
            assert COLORS["bg_canvas"] == LIGHT_COLORS["bg_canvas"]
            assert BLOCK_COLORS == LIGHT_BLOCK_COLORS
            assert load_saved_theme_mode() == "light"

            light_img = win.scene.render_schematic_image()
            assert light_img.pixelColor(2, 2) == QColor(LIGHT_COLORS["bg_canvas"])

            fig_rgb = tuple(round(c, 3) for c in win.charts_panel.figure.get_facecolor()[:3])
            expected_c = QColor(LIGHT_COLORS["bg_canvas"])
            expected_rgb = (
                round(expected_c.redF(), 3),
                round(expected_c.greenF(), 3),
                round(expected_c.blueF(), 3),
            )
            assert fig_rgb == expected_rgb

            light_tip = glossary_tooltip_html("t_sys")
            assert LIGHT_COLORS["math_ink"] in light_tip
            assert '<img src="data:image/png;base64,' in light_tip
            assert "<code>" not in light_tip
            assert light_tip != dark_tip

            # Inspector glossary label tooltip & KPI tooltip refreshed to light HTML
            assert win.metrics_panel.card_tsys.toolTip() == light_tip

            # Scenario LaTeX derivations re-rendered cleanly in Light Mode
            s1_html = win.scenarios_panel.s1_steps_text.toHtml()
            assert '<img src="data:image/png;base64,' in s1_html
            assert "<code>" not in s1_html

            # FormulaReferenceDialog and CircuitMathDialog honor Light Mode
            ref_dlg = FormulaReferenceDialog(win)
            try:
                assert '<img src="data:image/png;base64,' in ref_dlg.tabs.widget(0).toHtml()
            finally:
                ref_dlg.close()

            win.load_preset("single_conv_with_lna")
            math_dlg = CircuitMathDialog(
                win.scene.topology, win.last_analysis, win.last_report, win
            )
            try:
                assert math_dlg.derivation is not None
                math_html = math_dlg.browser.toHtml()
                assert '<img src="data:image/png;base64,' in math_html
                assert "<code>" not in math_html
            finally:
                math_dlg.close()

            # Toggle back via QAction trigger -> Dark Mode
            win.act_light_mode.trigger()
            assert get_theme_mode() == "dark"
            assert win.act_light_mode.isChecked() is False
            assert COLORS == DARK_COLORS
            assert BLOCK_COLORS == DARK_BLOCK_COLORS
            assert load_saved_theme_mode() == "dark"

            restored_img = win.scene.render_schematic_image()
            assert restored_img.pixelColor(2, 2) == QColor(DARK_COLORS["bg_canvas"])
        finally:
            win.set_theme_mode("dark", persist=False)
            win.close()
            _restore_theme_setting(had_key, prev_val)
