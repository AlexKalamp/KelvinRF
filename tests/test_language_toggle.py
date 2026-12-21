"""Tests for English / Greek Language toggle, live UI retranslation, and QSettings persistence."""

from __future__ import annotations

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
import pytest

from src import APP_LAB, APP_NAME
from src.engine.models import BlockType
from src.engine.report import build_lab_report_html
from src.gui import configure_qt_plugins
from src.gui.dialogs import AboutDialog, CircuitMathDialog, FormulaReferenceDialog
from src.gui.glossary import glossary_tooltip_html
from src.gui.main_window import MainWindow
from src.gui.theme import (
    BLOCK_LABELS,
    apply_language,
    apply_theme,
    load_saved_language,
    save_language,
)
from src.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_SETTINGS_KEY,
    L,
    get_language,
    normalize_language,
    set_language,
)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app, "dark")
    return app


def _snapshot_language_setting() -> tuple[bool, object]:
    settings = QSettings(APP_LAB, APP_NAME)
    exists = settings.contains(LANGUAGE_SETTINGS_KEY)
    prev = settings.value(LANGUAGE_SETTINGS_KEY) if exists else None
    return exists, prev


def _restore_language_setting(exists: bool, prev: object) -> None:
    settings = QSettings(APP_LAB, APP_NAME)
    if exists:
        settings.setValue(LANGUAGE_SETTINGS_KEY, prev)
    else:
        settings.remove(LANGUAGE_SETTINGS_KEY)
    settings.sync()


class TestLanguageNormalizationAndPersistence:
    def test_normalize_language_defaults_to_en(self) -> None:
        assert DEFAULT_LANGUAGE == "en"
        assert normalize_language(None) == "en"
        assert normalize_language("") == "en"
        assert normalize_language("fr") == "en"
        assert normalize_language("EN") == "en"
        assert normalize_language("el") == "el"
        assert normalize_language("EL") == "el"
        assert normalize_language(" greek ") == "el"

    def test_set_language_and_L_helper(self) -> None:
        prev = get_language()
        try:
            assert set_language("el") == "el"
            assert get_language() == "el"
            assert L("English", "Ελληνικά") == "Ελληνικά"
            assert set_language("en") == "en"
            assert get_language() == "en"
            assert L("English", "Ελληνικά") == "English"
        finally:
            set_language(prev)

    def test_save_and_load_language_roundtrip(self, qapp: QApplication) -> None:
        had_key, prev_val = _snapshot_language_setting()
        try:
            save_language("el")
            assert load_saved_language() == "el"
            save_language("en")
            assert load_saved_language() == "en"
        finally:
            _restore_language_setting(had_key, prev_val)


class TestLanguageToggleLiveSwitching:
    def test_settings_menu_has_exclusive_language_submenu_defaulting_en(
        self, qapp: QApplication
    ) -> None:
        apply_language("en")
        win = MainWindow()
        try:
            menu_titles = [act.text() for act in win.menuBar().actions()]
            assert menu_titles == [
                "&File",
                "&Edit",
                "&View",
                "&Presets",
                "&Math",
                "&Settings",
                "&Help",
            ]
            assert win.language_menu.menuAction() in win.settings_menu.actions()
            assert win.act_lang_en in win.language_menu.actions()
            assert win.act_lang_el in win.language_menu.actions()
            assert win.act_lang_en.isCheckable() and win.act_lang_en.isChecked() is True
            assert win.act_lang_el.isCheckable() and win.act_lang_el.isChecked() is False
            assert win.act_about in win.settings_menu.actions()
            assert win.act_about.text() == "&About KelvinRF"
            assert get_language() == "en"
        finally:
            win.set_language_mode("en", persist=False)
            win.close()

    def test_live_en_to_el_to_en_updates_entire_workbench(
        self, qapp: QApplication
    ) -> None:
        had_key, prev_val = _snapshot_language_setting()
        apply_language("en")
        win = MainWindow()
        try:
            win.load_preset("demo_faulty_lna_after_if")
            first_id = next(iter(win.scene.topology.blocks))
            win.scene.focus_block(first_id)
            qapp.processEvents()

            assert win.is_dirty is False
            en_tip = glossary_tooltip_html("t_sys")
            assert "Units:" in en_tip
            assert win.bottom_tabs.tabText(0) == "Metrics && KPIs"

            # Switch to Greek via Settings -> Language action
            win.act_lang_el.trigger()
            qapp.processEvents()

            assert get_language() == "el"
            assert load_saved_language() == "el"
            assert win.act_lang_el.isChecked() is True
            assert win.act_lang_en.isChecked() is False
            assert win.is_dirty is False

            # Menus, language submenu, and block labels localized
            menu_titles_el = [act.text() for act in win.menuBar().actions()]
            assert menu_titles_el == [
                "&Αρχείο",
                "&Επεξεργασία",
                "&Προβολή",
                "&Προεπιλογές",
                "&Μαθηματικά",
                "&Ρυθμίσεις",
                "&Βοήθεια",
            ]
            assert win.language_menu.title() == "&Γλώσσα"
            assert BLOCK_LABELS[BlockType.RX_ANTENNA] == "Κεραία Λήψης"

            # Bottom tabs & panels localized
            assert win.bottom_tabs.tabText(0) == "Μετρικές && KPIs"
            assert win.bottom_tabs.tabText(1).startswith("Διαγνωστικά (")
            assert win.bottom_tabs.tabText(2) == "Διαγράμματα"
            assert win.bottom_tabs.tabText(3) == "Σενάρια Θεωρίας"

            assert win.metrics_panel.stage_table.horizontalHeaderItem(1).text() == "Βαθμίδα"
            el_tip = glossary_tooltip_html("t_sys")
            assert "Μονάδες:" in el_tip
            assert win.metrics_panel.card_tsys.toolTip() == el_tip

            # Diagnostics guidance bar & validator messages regenerated in Greek
            assert win.last_report is not None and len(win.last_report.issues) > 0
            assert win.guidance_sev_lbl.text() in ("ΣΦΑΛΜΑ", "ΠΡΟΕΙΔΟΠΟΙΗΣΗ")
            assert (
                "Σφάλμα" in win.diagnostics_panel.errors_count_lbl.text()
                or "Σφάλματα" in win.diagnostics_panel.errors_count_lbl.text()
            )

            # Charts panel combo & axes titles localized
            assert "Συνεισφορά Θορύβου" in win.charts_panel.chart_combo.itemText(0)
            ax_titles = [ax.get_title() for ax in win.charts_panel.figure.axes]
            assert any("Friis" in t for t in ax_titles)

            # Scenarios panel localized & re-solved
            assert "Βαθμίδες" in win.scenarios_panel.scenario_tabs.tabText(0)
            assert (
                win.scenarios_panel.s2_compare_table.item(0, 0).text()
                == "LNA Πριν τη Γραμμή"
            )

            # Main window title localizes live for presets and empty topologies
            assert "Επίδειξη Διαγνωστικών" in win.windowTitle()

            # Inspector unit combos preserve invariant physical unit tokens & unaccented Greek badges
            assert win.inspector_panel.ant_power_unit.itemText(0) == "dBW"
            accented_caps = set("ΆΈΉΊΌΎΏ")
            win.load_preset("superhet_fig_8_18")
            qapp.processEvents()
            for blk in win.scene.topology.blocks.values():
                win.inspector_panel.set_block(blk, win.scene.topology)
                badge = win.inspector_panel.type_badge_lbl.text()
                assert badge != ""
                assert not (accented_caps & set(badge)), f"Accented uppercase in badge: {badge!r}"
            win.load_preset("single_conv_with_lna")
            qapp.processEvents()
            assert "Απλός Υποβιβασμός (Με LNA)" in win.windowTitle()
            win.new_empty_topology()
            qapp.processEvents()
            assert "Προσαρμοσμένος Δέκτης" in win.windowTitle()
            win.load_preset("demo_faulty_lna_after_if")
            qapp.processEvents()

            # Dialogs render cleanly in Greek
            ref_dlg = FormulaReferenceDialog(win)
            try:
                assert ref_dlg.windowTitle() == f"{APP_NAME} — Αναφορά Τύπων Θορύβου RF & Ζεύξης"
                assert '<img src="data:image/png;base64,' in ref_dlg.tabs.widget(0).toHtml()
            finally:
                ref_dlg.close()

            about_dlg = AboutDialog(win)
            try:
                assert "Σχετικά με" in about_dlg.windowTitle()
            finally:
                about_dlg.close()

            win.load_preset("single_conv_with_lna")
            math_dlg = CircuitMathDialog(
                win.scene.topology, win.last_analysis, win.last_report, win
            )
            try:
                assert "Μαθηματικές Πράξεις" in math_dlg.windowTitle()
                assert math_dlg.derivation is not None
                assert '<img src="data:image/png;base64,' in math_dlg.browser.toHtml()
            finally:
                math_dlg.close()

            # HTML lab report localized with <html lang="el">
            html_el = build_lab_report_html(
                win.scene.topology, win.last_analysis, win.last_report
            )
            assert '<html lang="el">' in html_el

            # Switch back to English via action trigger
            win.act_lang_en.trigger()
            qapp.processEvents()

            assert get_language() == "en"
            assert load_saved_language() == "en"
            assert win.act_lang_en.isChecked() is True
            assert win.act_lang_el.isChecked() is False
            assert [act.text() for act in win.menuBar().actions()] == [
                "&File",
                "&Edit",
                "&View",
                "&Presets",
                "&Math",
                "&Settings",
                "&Help",
            ]
            assert win.bottom_tabs.tabText(0) == "Metrics && KPIs"
            assert glossary_tooltip_html("t_sys") == en_tip
            html_en = build_lab_report_html(
                win.scene.topology, win.last_analysis, win.last_report
            )
            assert '<html lang="en">' in html_en
        finally:
            win.set_language_mode("en", persist=False)
            win.close()
            _restore_language_setting(had_key, prev_val)
