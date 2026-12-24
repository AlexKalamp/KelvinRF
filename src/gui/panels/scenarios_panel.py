"""Interactive Theory Scenarios & Inverse-Problem Solver workspace."""

from __future__ import annotations

import html
import math
from typing import Optional

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.engine.constants import T0_KELVIN, db_to_linear, dbw_to_watts, temp_to_nf_db
from src.engine.scenarios import (
    CascadedStageSpec,
    CascadedStagesResult,
    LNASizingResult,
    PreampComparisonResult,
    build_cascaded_stages_topology,
    build_lna_sizing_topology,
    build_preamp_lossy_line_topology,
    solve_cascaded_stages,
    solve_lna_gain_sizing,
    solve_preamp_lossy_line,
)
from src.gui.glossary import (
    bind_glossary,
    glossary_tooltip_html,
    make_glossary_label,
    refresh_glossary_widgets,
)
from src.gui.math_render import latex_img_html, latex_num
from src.gui.theme import COLORS, get_mono_font_family
from src.i18n import L


def _fmt(val: float, decimals: int = 2, signed: bool = False) -> str:
    if math.isnan(val):
        return "NaN"
    if math.isinf(val):
        return ("+∞" if signed else "∞") if val > 0 else "-∞"
    if val == 0.0:
        val = 0.0
    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, spec)


def _eq_html(latex: str, alt: str = "") -> str:
    return latex_img_html(
        latex, fontsize=10.5, color=COLORS["math_ink"], dpi=192, alt=alt, block=True
    )


def _derivation_doc(body_html: str) -> str:
    # To QTextBrowser tis Qt den kanei native LaTeX rendering, opote xrisimopoioume
    # HTML step cards me enswmatomenes hi-DPI eikones exisoseon apo Matplotlib (latex_img_html).
    return f"""<!DOCTYPE html>
<html lang="{L('en', 'el')}">
<head>
<meta charset="utf-8" />
<style>
  body {{
    background-color: {COLORS['bg_canvas']};
    color: {COLORS['text_primary']};
    font-size: 12px;
    line-height: 1.45;
    margin: 6px 8px;
  }}
  .step-card {{
    background-color: {COLORS['bg_surface']};
    border: 1px solid {COLORS['border']};
    border-left: 3px solid {COLORS['accent']};
    border-radius: 6px;
    padding: 8px 10px;
    margin-bottom: 8px;
  }}
  .step-card-ok {{
    border-left-color: {COLORS['ok']};
  }}
  .step-card-err {{
    background-color: {COLORS['error_bg']};
    border-color: {COLORS['error']};
    border-left-color: {COLORS['error']};
  }}
  .step-title {{
    color: {COLORS['accent']};
    font-weight: 700;
    font-size: 12px;
    margin-bottom: 4px;
  }}
  .step-title-ok {{ color: {COLORS['ok']}; }}
  .step-title-err {{ color: {COLORS['error']}; }}
  .step-note {{
    color: {COLORS['text_secondary']};
    font-size: 11.5px;
    margin-top: 3px;
  }}
  .eq-line {{
    margin: 4px 0;
  }}
</style>
</head>
<body>
{body_html}
</body>
</html>"""


class ScenariosPanel(QWidget):
    """Interactive solver panel for the 3 course theory & inverse-problem scenarios."""

    loadTopologyRequested = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._mono_font = QFont(get_mono_font_family(), 10)

        self.s1_last_result: Optional[CascadedStagesResult] = None
        self._s1_last_stages: list[CascadedStageSpec] = []
        self.s2_last_result: Optional[PreampComparisonResult] = None
        self.s3_last_result: Optional[LNASizingResult] = None

        self._build_ui()
        self._connect_signals()

        self._solve_scenario_1()
        self._solve_scenario_2()
        self._solve_scenario_3()

    def refresh_theme(self) -> None:
        """Refresh glossary tooltips, summary styles, and re-render scenario derivations."""
        for col_idx, g_key in enumerate(("stage_name", "stage_gain", "stage_te")):
            hdr_item = self.s1_stages_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(glossary_tooltip_html(g_key))
        for col_idx, g_key in enumerate(
            ("stage_name", "f_comp", "nf_comp", "t_comp", "t_sys", "stage_snr", "g_over_t")
        ):
            hdr_item = self.s2_compare_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None and col_idx > 0:
                hdr_item.setToolTip(glossary_tooltip_html(g_key))
        refresh_glossary_widgets(self)
        self._solve_scenario_1()
        self._solve_scenario_2()
        self._solve_scenario_3()

    @staticmethod
    def _s1_headers() -> list[str]:
        return [
            L("Stage Name", "Όνομα Βαθμίδας"),
            L("Power Gain (dB)", "Απολαβή Ισχύος (dB)"),
            L("Noise Temp Te (K)", "Θερμ. Θορύβου Te (K)"),
        ]

    @staticmethod
    def _s2_headers() -> list[str]:
        return [
            L("Configuration", "Διάταξη"),
            "Fcomp",
            "NF (dB)",
            "Tcomp (K)",
            "Tsys (K)",
            "SNR (dB)",
            "G/T (dB/K)",
        ]

    def retranslate_ui(self) -> None:
        """Refresh tabs, group boxes, form labels, buttons, table headers, and solutions."""
        self.scenario_tabs.setTabText(
            0, L("1. Cascaded Stages (Friis && Stage-1 Gain)", "1. Βαθμίδες σε Διαδοχή (Friis && Απολαβή G1)")
        )
        self.scenario_tabs.setTabText(
            1, L("2. LNA Placement vs. Lossy Line", "2. Τοποθέτηση LNA vs. Γραμμή Απωλειών")
        )
        self.scenario_tabs.setTabText(
            2, L("3. Output SNR && Inverse LNA Sizing", "3. SNR Εξόδου && Αντίστροφος Υπολογισμός LNA")
        )

        # Scenario 1 static widgets
        self._s1_left_box.setTitle(
            L("Cascaded Stages && Target Specification", "Βαθμίδες σε Διαδοχή && Στόχος")
        )
        self._s1_right_box.setTitle(
            L("Composite Noise Temperature && Inverse G1 Solution", "Σύνθετη Θερμοκρασία Θορύβου && Λύση G1")
        )
        self.s1_stages_table.setHorizontalHeaderLabels(self._s1_headers())
        self.s1_add_btn.setText(L("+ Add Stage", "+ Προσθήκη Βαθμίδας"))
        self.s1_remove_btn.setText(L("- Remove Stage", "- Αφαίρεση Βαθμίδας"))
        self.s1_reset_btn.setText(L("Reset Defaults", "Επαναφορά Προεπιλογών"))
        self._s1_target_lbl.setText(
            L("Target Downstream Share (r):", "Στόχος Μεριδίου Επόμενων Βαθμίδων (r):")
        )
        self.s1_solve_btn.setText(L("Solve", "Επίλυση"))
        self.s1_load_baseline_btn.setText(L("Load Baseline on Canvas", "Φόρτωση Αρχικής στον Καμβά"))
        self.s1_load_solved_btn.setText(L("Load Solved (New G1) on Canvas", "Φόρτωση Επιλυμένης (Νέο G1)"))

        # Scenario 2 static widgets
        self._s2_left_box.setTitle(
            L("Preamplifier, Lossy Line && Receiver Inputs", "Είσοδοι Προενισχυτή, Γραμμής Απωλειών && Δέκτη")
        )
        self._s2_right_box.setTitle(
            L("3-Topology Comparison && Friis Derivation", "Σύγκριση 3 Διατάξεων && Παραγωγή Friis")
        )
        for lbl, (en_txt, el_txt) in self._retranslatable_labels:
            lbl.setText(L(en_txt, el_txt))
        self.s2_preset_wp2_btn.setText(L("Worked Problem 2", "Λυμένο Πρόβλημα 2"))
        self.s2_preset_slides_btn.setText(L("Slides 75–76 (TA=25K)", "Διαφάνειες 75–76 (TA=25K)"))
        self.s2_solve_btn.setText(L("Solve Comparison", "Επίλυση Σύγκρισης"))
        self.s2_load_before_btn.setText(L("Load: LNA Before Line", "Φόρτωση: LNA Πριν τη Γραμμή"))
        self.s2_load_none_btn.setText(L("Load: No LNA", "Φόρτωση: Χωρίς LNA"))
        self.s2_load_after_btn.setText(L("Load: LNA After Line", "Φόρτωση: LNA Μετά τη Γραμμή"))
        self.s2_compare_table.setHorizontalHeaderLabels(self._s2_headers())

        # Scenario 3 static widgets
        self._s3_left_box.setTitle(
            L("Link, Feed Line, Receiver && Target ΔSNR", "Ζεύξη, Γραμμή Τροφοδοσίας, Δέκτης && Στόχος ΔSNR")
        )
        self._s3_right_box.setTitle(
            L("Feasibility && Inverse LNA Gain Solution", "Εφικτότητα && Αντίστροφη Λύση Απολαβής LNA")
        )
        self.s3_solve_btn.setText(L("Solve LNA Gain", "Υπολογισμός Απολαβής LNA"))
        self.s3_load_baseline_btn.setText(L("Load Baseline (No LNA)", "Φόρτωση Βάσης (Χωρίς LNA)"))
        self.s3_load_solved_btn.setText(L("Load Solved Chain on Canvas", "Φόρτωση Επιλυμένης στον Καμβά"))
        self.s3_reset_btn.setText(L("Reset Defaults", "Επαναφορά Προεπιλογών"))

        self.refresh_theme()

    def _build_ui(self) -> None:
        self._retranslatable_labels: list[tuple[QLabel, tuple[str, str]]] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.scenario_tabs = QTabWidget()
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_1_tab()),
            L("1. Cascaded Stages (Friis && Stage-1 Gain)", "1. Βαθμίδες σε Διαδοχή (Friis && Απολαβή G1)"),
        )
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_2_tab()),
            L("2. LNA Placement vs. Lossy Line", "2. Τοποθέτηση LNA vs. Γραμμή Απωλειών"),
        )
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_3_tab()),
            L("3. Output SNR && Inverse LNA Sizing", "3. SNR Εξόδου && Αντίστροφος Υπολογισμός LNA"),
        )
        root.addWidget(self.scenario_tabs)

    @staticmethod
    def _make_steps_browser() -> QTextBrowser:
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        return browser

    @staticmethod
    def _wrap_scroll(inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        return scroll

    # ------------------------------------------------------------------
    # Tab 0: Scenario 1 — Cascaded Stages
    # ------------------------------------------------------------------

    def _build_scenario_1_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Left column: Editable stages table + target + actions
        left_box = QGroupBox(
            L("Cascaded Stages && Target Specification", "Βαθμίδες σε Διαδοχή && Στόχος")
        )
        self._s1_left_box = left_box
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        self.s1_stages_table = QTableWidget(0, 3)
        self.s1_stages_table.setHorizontalHeaderLabels(self._s1_headers())
        for col_idx, g_key in enumerate(("stage_name", "stage_gain", "stage_te")):
            hdr_item = self.s1_stages_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(glossary_tooltip_html(g_key))
        self.s1_stages_table.setAlternatingRowColors(True)
        self.s1_stages_table.verticalHeader().setVisible(False)
        self.s1_stages_table.setMinimumHeight(120)
        s1_hdr = self.s1_stages_table.horizontalHeader()
        s1_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        s1_hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        s1_hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._populate_s1_default_rows()
        left_layout.addWidget(self.s1_stages_table, 1)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(6)
        self.s1_add_btn = QPushButton(L("+ Add Stage", "+ Προσθήκη Βαθμίδας"))
        self.s1_remove_btn = QPushButton(L("- Remove Stage", "- Αφαίρεση Βαθμίδας"))
        self.s1_reset_btn = QPushButton(L("Reset Defaults", "Επαναφορά Προεπιλογών"))
        self._sync_s1_remove_button()
        edit_row.addWidget(self.s1_add_btn)
        edit_row.addWidget(self.s1_remove_btn)
        edit_row.addWidget(self.s1_reset_btn)
        edit_row.addStretch()
        left_layout.addLayout(edit_row)

        target_form = QFormLayout()
        self.s1_target_pct_spin = QDoubleSpinBox()
        self.s1_target_pct_spin.setLocale(QLocale.c())
        self.s1_target_pct_spin.setRange(0.1, 500.0)
        self.s1_target_pct_spin.setDecimals(2)
        self.s1_target_pct_spin.setSingleStep(1.0)
        self.s1_target_pct_spin.setSuffix(" %")
        self.s1_target_pct_spin.setValue(10.0)
        bind_glossary(self.s1_target_pct_spin, "target_downstream_pct")
        s1_target_lbl = make_glossary_label(
            L("Target Downstream Share (r):", "Στόχος Μεριδίου Επόμενων Βαθμίδων (r):"),
            "target_downstream_pct",
        )
        self._s1_target_lbl = s1_target_lbl
        target_form.addRow(s1_target_lbl, self.s1_target_pct_spin)
        left_layout.addLayout(target_form)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.s1_solve_btn = QPushButton(L("Solve", "Επίλυση"))
        self.s1_solve_btn.setObjectName("primaryButton")
        self.s1_load_baseline_btn = QPushButton(
            L("Load Baseline on Canvas", "Φόρτωση Αρχικής στον Καμβά")
        )
        self.s1_load_solved_btn = QPushButton(
            L("Load Solved (New G1) on Canvas", "Φόρτωση Επιλυμένης (Νέο G1)")
        )
        action_row.addWidget(self.s1_solve_btn)
        action_row.addWidget(self.s1_load_baseline_btn)
        action_row.addWidget(self.s1_load_solved_btn)
        left_layout.addLayout(action_row)

        # Right column: Result summary + step-by-step LaTeX derivation
        right_box = QGroupBox(
            L("Composite Noise Temperature && Inverse G1 Solution", "Σύνθετη Θερμοκρασία Θορύβου && Λύση G1")
        )
        self._s1_right_box = right_box
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        summary_card = QFrame()
        summary_card.setObjectName("elevatedCard")
        s_card_layout = QVBoxLayout(summary_card)
        s_card_layout.setContentsMargins(10, 8, 10, 8)
        self.s1_summary_lbl = QLabel("—")
        self.s1_summary_lbl.setObjectName("monoTelemetry")
        self.s1_summary_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.s1_summary_lbl.setWordWrap(True)
        self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['text_primary']};")
        s_card_layout.addWidget(self.s1_summary_lbl)
        right_layout.addWidget(summary_card)

        self.s1_steps_text = self._make_steps_browser()
        right_layout.addWidget(self.s1_steps_text, 1)

        layout.addWidget(left_box, 1)
        layout.addWidget(right_box, 1)
        return tab

    def _populate_s1_default_rows(self) -> None:
        defaults = [
            ("Stage 1", "10.0", "1800.0"),
            ("Stage 2", "16.0", "2700.0"),
            ("Stage 3", "20.0", "4800.0"),
        ]
        self.s1_stages_table.setRowCount(len(defaults))
        for r, (name, gain_s, te_s) in enumerate(defaults):
            for c, txt in enumerate((name, gain_s, te_s)):
                item = QTableWidgetItem(txt)
                item.setFlags(
                    Qt.ItemFlag.ItemIsEditable
                    | Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                )
                if c > 0:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.s1_stages_table.setItem(r, c, item)
        self._sync_s1_remove_button()

    # ------------------------------------------------------------------
    # Tab 1: Scenario 2 — Preamp vs Lossy Line
    # ------------------------------------------------------------------

    def _build_scenario_2_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Left column: Parameters + quick presets + load triggers
        left_box = QGroupBox(
            L("Preamplifier, Lossy Line && Receiver Inputs", "Είσοδοι Προενισχυτή, Γραμμής Απωλειών && Δέκτη")
        )
        self._s2_left_box = left_box
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(8)

        def _make_spin(lo: float, hi: float, val: float, suffix: str, dec: int = 2) -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setLocale(QLocale.c())
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(0.5 if dec <= 2 else 0.05)
            sp.setSuffix(suffix)
            sp.setValue(val)
            return sp

        def _add_g_label(en_txt: str, el_txt: str, key: str, row: int, col: int) -> None:
            lbl = make_glossary_label(L(en_txt, el_txt), key)
            self._retranslatable_labels.append((lbl, (en_txt, el_txt)))
            grid.addWidget(lbl, row, col)

        self.s2_lna_gain_spin = _make_spin(-20.0, 80.0, 20.0, " dB")
        self.s2_lna_nf_spin = _make_spin(0.0, 40.0, 6.0, " dB", dec=4)
        self.s2_line_loss_spin = _make_spin(0.0, 60.0, 3.0, " dB")
        self.s2_line_temp_spin = _make_spin(0.0, 2000.0, 290.0, " K")
        self.s2_rx_gain_spin = _make_spin(-20.0, 120.0, 60.0, " dB")
        self.s2_rx_nf_spin = _make_spin(0.0, 50.0, 16.0, " dB", dec=4)
        self.s2_ta_spin = _make_spin(0.0, 5000.0, 290.0, " K")

        _add_g_label("LNA Power Gain (G<sub>LNA</sub>):", "Απολαβή Ισχύος LNA (G<sub>LNA</sub>):", "stage_gain", 0, 0)
        bind_glossary(self.s2_lna_gain_spin, "stage_gain")
        grid.addWidget(self.s2_lna_gain_spin, 0, 1)
        _add_g_label("LNA Noise Fig. (NF<sub>LNA</sub>):", "Δείκτης Θορύβου LNA (NF<sub>LNA</sub>):", "stage_nf", 0, 2)
        bind_glossary(self.s2_lna_nf_spin, "stage_nf")
        grid.addWidget(self.s2_lna_nf_spin, 0, 3)

        _add_g_label("Feed Line Loss (L):", "Απώλειες Γραμμής (L):", "cable_loss", 1, 0)
        bind_glossary(self.s2_line_loss_spin, "cable_loss")
        grid.addWidget(self.s2_line_loss_spin, 1, 1)
        _add_g_label("Line Phys. Temp (T<sub>phys</sub>):", "Φυσ. Θερμ. Γραμμής (T<sub>phys</sub>):", "t_phys", 1, 2)
        bind_glossary(self.s2_line_temp_spin, "t_phys")
        grid.addWidget(self.s2_line_temp_spin, 1, 3)

        _add_g_label("Receiver Gain (G<sub>Rx</sub>):", "Απολαβή Δέκτη (G<sub>Rx</sub>):", "stage_gain", 2, 0)
        bind_glossary(self.s2_rx_gain_spin, "stage_gain")
        grid.addWidget(self.s2_rx_gain_spin, 2, 1)
        _add_g_label("Receiver Noise Fig. (NF<sub>Rx</sub>):", "Δείκτης Θορύβου Δέκτη (NF<sub>Rx</sub>):", "stage_nf", 2, 2)
        bind_glossary(self.s2_rx_nf_spin, "stage_nf")
        grid.addWidget(self.s2_rx_nf_spin, 2, 3)

        _add_g_label("Antenna Noise Temp (T<sub>A</sub>):", "Θερμ. Θορύβου Κεραίας (T<sub>A</sub>):", "t_ant", 3, 0)
        bind_glossary(self.s2_ta_spin, "t_ant")
        grid.addWidget(self.s2_ta_spin, 3, 1)
        left_layout.addLayout(grid)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.s2_preset_wp2_btn = QPushButton(L("Worked Problem 2", "Λυμένο Πρόβλημα 2"))
        self.s2_preset_slides_btn = QPushButton(
            L("Slides 75–76 (TA=25K)", "Διαφάνειες 75–76 (TA=25K)")
        )
        preset_row.addWidget(self.s2_preset_wp2_btn)
        preset_row.addWidget(self.s2_preset_slides_btn)
        preset_row.addStretch()
        left_layout.addLayout(preset_row)

        load_row = QHBoxLayout()
        load_row.setSpacing(6)
        self.s2_solve_btn = QPushButton(L("Solve Comparison", "Επίλυση Σύγκρισης"))
        self.s2_solve_btn.setObjectName("primaryButton")
        self.s2_load_before_btn = QPushButton(
            L("Load: LNA Before Line", "Φόρτωση: LNA Πριν τη Γραμμή")
        )
        self.s2_load_none_btn = QPushButton(L("Load: No LNA", "Φόρτωση: Χωρίς LNA"))
        self.s2_load_after_btn = QPushButton(
            L("Load: LNA After Line", "Φόρτωση: LNA Μετά τη Γραμμή")
        )
        load_row.addWidget(self.s2_solve_btn)
        load_row.addWidget(self.s2_load_before_btn)
        load_row.addWidget(self.s2_load_none_btn)
        load_row.addWidget(self.s2_load_after_btn)
        left_layout.addLayout(load_row)
        left_layout.addStretch()

        # Right column: 3-way comparison table + LaTeX steps
        right_box = QGroupBox(
            L("3-Topology Comparison && Friis Derivation", "Σύγκριση 3 Διατάξεων && Παραγωγή Friis")
        )
        self._s2_right_box = right_box
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        self.s2_compare_table = QTableWidget(3, 7)
        self.s2_compare_table.setHorizontalHeaderLabels(self._s2_headers())
        for col_idx, g_key in enumerate(
            ("stage_name", "f_comp", "nf_comp", "t_comp", "t_sys", "stage_snr", "g_over_t")
        ):
            hdr_item = self.s2_compare_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None and col_idx > 0:
                hdr_item.setToolTip(glossary_tooltip_html(g_key))
        self.s2_compare_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.s2_compare_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.s2_compare_table.setAlternatingRowColors(True)
        self.s2_compare_table.verticalHeader().setVisible(False)
        self.s2_compare_table.setMinimumHeight(112)
        # Stratigiki header: Stretch stis arithmitikes stiles gia omoiomorfi katanomi,
        # alla ResizeToContents sti stili 0 (Configuration) gia na min kovontai ellinika/agglika labels.
        s2_hdr = self.s2_compare_table.horizontalHeader()
        s2_hdr.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        s2_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        right_layout.addWidget(self.s2_compare_table)

        self.s2_summary_lbl = QLabel("—")
        self.s2_summary_lbl.setObjectName("monoTelemetry")
        self.s2_summary_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.s2_summary_lbl.setWordWrap(True)
        self.s2_summary_lbl.setStyleSheet(f"color: {COLORS['accent']};")
        right_layout.addWidget(self.s2_summary_lbl)

        self.s2_steps_text = self._make_steps_browser()
        right_layout.addWidget(self.s2_steps_text, 1)

        layout.addWidget(left_box, 1)
        layout.addWidget(right_box, 1)
        return tab

    # ------------------------------------------------------------------
    # Tab 2: Scenario 3 — SNR_out & Inverse LNA Gain Sizing
    # ------------------------------------------------------------------

    def _build_scenario_3_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        left_box = QGroupBox(
            L("Link, Feed Line, Receiver && Target ΔSNR", "Ζεύξη, Γραμμή Τροφοδοσίας, Δέκτης && Στόχος ΔSNR")
        )
        self._s3_left_box = left_box
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(8)

        def _make_spin(lo: float, hi: float, val: float, suffix: str, dec: int = 2) -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setLocale(QLocale.c())
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(0.5)
            sp.setSuffix(suffix)
            sp.setValue(val)
            return sp

        def _add_g_label(en_txt: str, el_txt: str, key: str, row: int, col: int) -> None:
            lbl = make_glossary_label(L(en_txt, el_txt), key)
            self._retranslatable_labels.append((lbl, (en_txt, el_txt)))
            grid.addWidget(lbl, row, col)

        self.s3_ta_spin = _make_spin(0.0, 5000.0, 150.0, " K")
        self.s3_si_dbw_spin = _make_spin(-250.0, 30.0, -110.0, " dBW")
        self.s3_si_dbw_spin.setToolTip("10 pW = 1e-11 W = -110 dBW")
        self.s3_bw_mhz_spin = _make_spin(0.001, 10000.0, 10.0, " MHz", dec=3)
        self.s3_line_loss_spin = _make_spin(0.0, 60.0, 4.0, " dB")
        self.s3_line_temp_spin = _make_spin(0.0, 2000.0, 290.0, " K")
        self.s3_rx_gain_spin = _make_spin(-20.0, 120.0, 10.0, " dB")
        self.s3_rx_nf_spin = _make_spin(0.0, 50.0, 16.0, " dB")
        self.s3_lna_nf_spin = _make_spin(0.0, 40.0, 2.0, " dB")
        self.s3_target_dsnr_spin = _make_spin(0.05, 60.0, 5.0, " dB")

        _add_g_label("Antenna Noise Temp (T<sub>A</sub>):", "Θερμ. Θορύβου Κεραίας (T<sub>A</sub>):", "t_ant", 0, 0)
        bind_glossary(self.s3_ta_spin, "t_ant")
        grid.addWidget(self.s3_ta_spin, 0, 1)
        _add_g_label("Input Signal Power (S<sub>i</sub>):", "Ισχύς Σήματος Εισόδου (S<sub>i</sub>):", "signal_power", 0, 2)
        bind_glossary(self.s3_si_dbw_spin, "signal_power")
        grid.addWidget(self.s3_si_dbw_spin, 0, 3)

        _add_g_label("Channel Bandwidth (B):", "Εύρος Ζώνης Καναλιού (B):", "bandwidth", 1, 0)
        bind_glossary(self.s3_bw_mhz_spin, "bandwidth")
        grid.addWidget(self.s3_bw_mhz_spin, 1, 1)
        _add_g_label("Feed Line Loss (L):", "Απώλειες Γραμμής (L):", "cable_loss", 1, 2)
        bind_glossary(self.s3_line_loss_spin, "cable_loss")
        grid.addWidget(self.s3_line_loss_spin, 1, 3)

        _add_g_label("Line Phys. Temp (T<sub>phys</sub>):", "Φυσ. Θερμ. Γραμμής (T<sub>phys</sub>):", "t_phys", 2, 0)
        bind_glossary(self.s3_line_temp_spin, "t_phys")
        grid.addWidget(self.s3_line_temp_spin, 2, 1)
        _add_g_label("Receiver Gain (G<sub>Rx</sub>):", "Απολαβή Δέκτη (G<sub>Rx</sub>):", "stage_gain", 2, 2)
        bind_glossary(self.s3_rx_gain_spin, "stage_gain")
        grid.addWidget(self.s3_rx_gain_spin, 2, 3)

        _add_g_label("Receiver Noise Fig. (NF<sub>Rx</sub>):", "Δείκτης Θορύβου Δέκτη (NF<sub>Rx</sub>):", "stage_nf", 3, 0)
        bind_glossary(self.s3_rx_nf_spin, "stage_nf")
        grid.addWidget(self.s3_rx_nf_spin, 3, 1)
        _add_g_label("LNA Noise Fig. (NF<sub>LNA</sub>):", "Δείκτης Θορύβου LNA (NF<sub>LNA</sub>):", "stage_nf", 3, 2)
        bind_glossary(self.s3_lna_nf_spin, "stage_nf")
        grid.addWidget(self.s3_lna_nf_spin, 3, 3)

        _add_g_label("Target SNR Gain (ΔSNR):", "Στόχος Βελτίωσης SNR (ΔSNR):", "target_delta_snr", 4, 0)
        bind_glossary(self.s3_target_dsnr_spin, "target_delta_snr")
        grid.addWidget(self.s3_target_dsnr_spin, 4, 1)
        left_layout.addLayout(grid)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.s3_solve_btn = QPushButton(L("Solve LNA Gain", "Υπολογισμός Απολαβής LNA"))
        self.s3_solve_btn.setObjectName("primaryButton")
        self.s3_load_baseline_btn = QPushButton(
            L("Load Baseline (No LNA)", "Φόρτωση Βάσης (Χωρίς LNA)")
        )
        self.s3_load_solved_btn = QPushButton(
            L("Load Solved Chain on Canvas", "Φόρτωση Επιλυμένης στον Καμβά")
        )
        self.s3_reset_btn = QPushButton(L("Reset Defaults", "Επαναφορά Προεπιλογών"))
        btn_row.addWidget(self.s3_solve_btn)
        btn_row.addWidget(self.s3_load_baseline_btn)
        btn_row.addWidget(self.s3_load_solved_btn)
        btn_row.addWidget(self.s3_reset_btn)
        left_layout.addLayout(btn_row)
        left_layout.addStretch()

        right_box = QGroupBox(
            L("Feasibility && Inverse LNA Gain Solution", "Εφικτότητα && Αντίστροφη Λύση Απολαβής LNA")
        )
        self._s3_right_box = right_box
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        self.s3_status_card = QFrame()
        self.s3_status_card.setObjectName("elevatedCard")
        s3_card_layout = QVBoxLayout(self.s3_status_card)
        s3_card_layout.setContentsMargins(10, 8, 10, 8)
        self.s3_summary_lbl = QLabel("—")
        self.s3_summary_lbl.setObjectName("monoTelemetry")
        self.s3_summary_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.s3_summary_lbl.setWordWrap(True)
        s3_card_layout.addWidget(self.s3_summary_lbl)
        right_layout.addWidget(self.s3_status_card)

        self.s3_steps_text = self._make_steps_browser()
        right_layout.addWidget(self.s3_steps_text, 1)

        layout.addWidget(left_box, 1)
        layout.addWidget(right_box, 1)
        return tab

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        # Scenario 1
        self.s1_add_btn.clicked.connect(self._on_s1_add_stage)
        self.s1_remove_btn.clicked.connect(self._on_s1_remove_stage)
        self.s1_reset_btn.clicked.connect(self._on_s1_reset)
        self.s1_solve_btn.clicked.connect(self._solve_scenario_1)
        self.s1_load_baseline_btn.clicked.connect(lambda: self._load_s1_on_canvas(False))
        self.s1_load_solved_btn.clicked.connect(lambda: self._load_s1_on_canvas(True))

        # Scenario 2
        self.s2_preset_wp2_btn.clicked.connect(self._apply_s2_wp2)
        self.s2_preset_slides_btn.clicked.connect(self._apply_s2_slides)
        self.s2_solve_btn.clicked.connect(self._solve_scenario_2)
        self.s2_load_before_btn.clicked.connect(lambda: self._load_s2_on_canvas("before_line"))
        self.s2_load_none_btn.clicked.connect(lambda: self._load_s2_on_canvas("none"))
        self.s2_load_after_btn.clicked.connect(lambda: self._load_s2_on_canvas("after_line"))

        # Scenario 3
        self.s3_solve_btn.clicked.connect(self._solve_scenario_3)
        self.s3_reset_btn.clicked.connect(self._on_s3_reset)
        self.s3_load_baseline_btn.clicked.connect(lambda: self._load_s3_on_canvas(False))
        self.s3_load_solved_btn.clicked.connect(lambda: self._load_s3_on_canvas(True))

    # ------------------------------------------------------------------
    # Scenario 1 handlers & solver
    # ------------------------------------------------------------------

    def _sync_s1_remove_button(self) -> None:
        if hasattr(self, "s1_remove_btn"):
            self.s1_remove_btn.setEnabled(self.s1_stages_table.rowCount() > 1)

    def _on_s1_add_stage(self) -> None:
        r = self.s1_stages_table.rowCount()
        self.s1_stages_table.insertRow(r)
        for c, txt in enumerate((f"Stage {r + 1}", "10.0", "290.0")):
            item = QTableWidgetItem(txt)
            item.setFlags(
                Qt.ItemFlag.ItemIsEditable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            if c > 0:
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            self.s1_stages_table.setItem(r, c, item)
        self._sync_s1_remove_button()

    def _on_s1_remove_stage(self) -> None:
        r = self.s1_stages_table.currentRow()
        if r < 0:
            r = self.s1_stages_table.rowCount() - 1
        if self.s1_stages_table.rowCount() > 1 and r >= 0:
            self.s1_stages_table.removeRow(r)
        self._sync_s1_remove_button()

    def _on_s1_reset(self) -> None:
        self._populate_s1_default_rows()
        self.s1_target_pct_spin.setValue(10.0)
        self._solve_scenario_1()
        self._sync_s1_remove_button()

    def _parse_s1_stages(self) -> list[CascadedStageSpec]:
        specs: list[CascadedStageSpec] = []
        for r in range(self.s1_stages_table.rowCount()):
            name_item = self.s1_stages_table.item(r, 0)
            gain_item = self.s1_stages_table.item(r, 1)
            te_item = self.s1_stages_table.item(r, 2)
            name = name_item.text().strip() if name_item else f"Stage {r + 1}"
            if not name:
                name = f"Stage {r + 1}"
            # Antitheta me ta QDoubleSpinBox (QLocale.c()), sta editable QTableWidgetItem
            # oi ellines xristes syxna pliktrologoun dekadiko komma (,), opote to metatrepoume se teleia.
            gain_str = (gain_item.text().strip() if gain_item else "").replace(",", ".")
            te_str = (te_item.text().strip() if te_item else "").replace(",", ".")
            try:
                gain_db = float(gain_str)
                te_k = float(te_str)
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise ValueError(
                    L(
                        f"Row {r + 1} ({name}): Gain and Te must be valid numbers.",
                        f"Γραμμή {r + 1} ({name}): Η Απολαβή και η Te πρέπει να είναι έγκυροι αριθμοί.",
                    )
                ) from exc
            specs.append(CascadedStageSpec(name=name, gain_db=gain_db, noise_temp_k=te_k))
        return specs

    def _render_s1_derivation_html(self, res: CascadedStagesResult) -> str:
        gains_lin = [db_to_linear(s.gain_db) for s in res.stages]
        step1_lines: list[str] = []
        for idx, (s, g_lin) in enumerate(zip(res.stages, gains_lin), start=1):
            step1_lines.append(
                f"<div class='step-note'><b>{L('Stage', 'Βαθμίδα')} {idx}:</b> {html.escape(s.name)}</div>"
                + _eq_html(
                    rf"G_{idx} = 10^{{{latex_num(s.gain_db)}/10}} = {latex_num(g_lin, 4)},\quad T_{{e{idx}}} = {latex_num(s.noise_temp_k)}\ \mathrm{{K}}",
                    f"G{idx} = {g_lin:.4g}, Te{idx} = {s.noise_temp_k:g} K",
                )
            )

        terms_tex = [latex_num(res.stages[0].noise_temp_k)]
        cum = 1.0
        for idx in range(1, len(res.stages)):
            cum *= gains_lin[idx - 1]
            terms_tex.append(
                rf"\frac{{{latex_num(res.stages[idx].noise_temp_k)}}}{{{latex_num(cum, 4)}}}"
            )
        tcomp_expr = (
            rf"T_{{\mathrm{{comp}}}} = {' + '.join(terms_tex)} = {latex_num(res.t_comp_k)}\ \mathrm{{K}}"
        )
        fcomp_expr = (
            rf"F_{{\mathrm{{comp}}}} = 1 + \frac{{{latex_num(res.t_comp_k)}}}{{{T0_KELVIN:g}}} = "
            rf"{latex_num(res.f_comp_linear, 4)}\quad (\mathrm{{NF}}_{{\mathrm{{comp}}}} = {latex_num(res.nf_comp_db)}\ \mathrm{{dB}})"
        )

        cards = [
            f"<div class='step-card'><div class='step-title'>{L('Step 1 — Convert Stage Gains (dB → Linear)', 'Βήμα 1 — Μετατροπή Απολαβών Βαθμίδων (dB → Γραμμική)')}</div>{''.join(step1_lines)}</div>",
            (
                f"<div class='step-card'><div class='step-title'>{L('Step 2 — Friis Composite Noise Temperature &amp; Factor', 'Βήμα 2 — Σύνθετη Θερμοκρασία &amp; Συντελεστής Θορύβου Friis')}</div>"
                f"{_eq_html(tcomp_expr, f'T_comp = {res.t_comp_k:.2f} K')}"
                f"{_eq_html(fcomp_expr, f'F_comp = {res.f_comp_linear:.4g} ({res.nf_comp_db:.2f} dB)')}"
                f"<div class='step-note'>{L('Composite Noise Temperature:', 'Σύνθετη Θερμοκρασία Θορύβου:')} <b>T<sub>comp</sub> = {res.t_comp_k:.2f} K</b> · "
                f"F<sub>comp</sub> = {res.f_comp_linear:.4g} ({res.nf_comp_db:.2f} dB)</div></div>"
            ),
        ]

        if len(res.stages) >= 2:
            t1 = res.stages[0].noise_temp_k
            if (
                res.required_g1_db is not None
                and res.required_g1_linear is not None
                and res.new_t_comp_k is not None
            ):
                t_rest = res.downstream_contribution_k * gains_lin[0]
                target_downstream_k = (res.target_downstream_pct / 100.0) * t1
                cards.append(
                    "<div class='step-card step-card-ok'>"
                    f"<div class='step-title step-title-ok'>{L('Steps 3 &amp; 4 — Inverse Stage-1 Gain Sizing', 'Βήματα 3 &amp; 4 — Αντίστροφος Υπολογισμός Απολαβής G1')}</div>"
                    + _eq_html(
                        rf"T_{{\mathrm{{rest}}}} = {latex_num(t_rest)}\ \mathrm{{K}},\quad \frac{{T_{{\mathrm{{rest}}}}}}{{G_1}} = {latex_num(res.target_downstream_pct)}\% \cdot {latex_num(t1)}\ \mathrm{{K}} = {latex_num(target_downstream_k)}\ \mathrm{{K}}",
                        f"T_rest = {t_rest:.2f} K",
                    )
                    + _eq_html(
                        rf"G_1 = \frac{{{latex_num(t_rest)}}}{{{latex_num(target_downstream_k)}}} = {latex_num(res.required_g1_linear, 4)}\quad ({latex_num(res.required_g1_db)}\ \mathrm{{dB}})",
                        f"G1 = {res.required_g1_linear:.4g} ({res.required_g1_db:.2f} dB)",
                    )
                    + _eq_html(
                        rf"T_{{\mathrm{{comp,new}}}} = {latex_num(t1)} + {latex_num(target_downstream_k)} = {latex_num(res.new_t_comp_k)}\ \mathrm{{K}}",
                        f"T_comp(new) = {res.new_t_comp_k:.2f} K",
                    )
                    + "</div>"
                )
            else:
                extra_notes = "<br>".join(
                    html.escape(s) for s in res.steps if s.startswith(("Step 3", "Βήμα 3"))
                )
                if extra_notes:
                    cards.append(
                        f"<div class='step-card'><div class='step-title'>{L('Step 3 — Sizing Note', 'Βήμα 3 — Σημείωση Υπολογισμού')}</div>"
                        f"<div class='step-note'>{extra_notes}</div></div>"
                    )

        return _derivation_doc("".join(cards))

    def _solve_scenario_1(self) -> None:
        # Kaloume ton katharo Python solver tou engine gia na menoun ta mathimatika Friis
        # aposyndedemena apo to Qt UI (epitrepei unit tests & headless ektelesi).
        try:
            stages = self._parse_s1_stages()
            res = solve_cascaded_stages(
                stages, target_downstream_pct=self.s1_target_pct_spin.value()
            )
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            self.s1_last_result = None
            self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s1_summary_lbl.setText(
                f"{L('Input Error:', 'Σφάλμα Εισόδου:')} {html.escape(str(exc))}"
            )
            self.s1_steps_text.setHtml("")
            self.s1_load_baseline_btn.setEnabled(False)
            self.s1_load_solved_btn.setEnabled(False)
            return

        self.s1_last_result = res
        self._s1_last_stages = stages
        self.s1_load_baseline_btn.setEnabled(bool(stages))
        self.s1_load_solved_btn.setEnabled(res.required_g1_db is not None)

        lin_word = L("linear", "γραμμική")
        new_t_lbl = L("New T<sub>comp</sub>", "Νέα T<sub>comp</sub>")
        req_str = (
            f"{res.required_g1_db:.2f} dB ({res.required_g1_linear:.3g} {lin_word}) → {new_t_lbl} = {res.new_t_comp_k:.2f} K"
            if res.required_g1_db is not None and res.required_g1_linear is not None and res.new_t_comp_k is not None
            else L("N/A (see derivation below)", "Μη διαθέσιμο (δείτε την ανάλυση παρακάτω)")
        )
        self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['ok']};")
        self.s1_summary_lbl.setText(
            f"<b>T<sub>comp</sub></b> = {res.t_comp_k:.2f} K &nbsp;|&nbsp; "
            f"<b>F<sub>comp</sub></b> = {res.f_comp_linear:.3f} ({res.nf_comp_db:.2f} dB)<br>"
            f"{L('Downstream noise share =', 'Μερίδιο θορύβου επόμενων βαθμίδων =')} {res.downstream_share_of_first_pct:.2f}% {L('of', 'της')} T<sub>1</sub><br>"
            f"{L('Required', 'Απαιτούμενη')} G<sub>1</sub> ({L('for', 'για')} {res.target_downstream_pct:g}% {L('share', 'μερίδιο')}): {req_str}"
        )
        self.s1_steps_text.setHtml(self._render_s1_derivation_html(res))

    def _load_s1_on_canvas(self, solved: bool) -> None:
        # Ksanakanoume solve prin ti fortosi ston kamva oste i topologia na antapokrinetai
        # panta stis trechouses times tou pinaka akoma ki an den patithike prota to "Solve".
        self._solve_scenario_1()
        if self.s1_last_result is None or not self._s1_last_stages:
            return
        override = self.s1_last_result.required_g1_db if solved else None
        if solved and override is None:
            return
        title = (
            L(f"Scenario 1 Solved (G1={override:.2f} dB)", f"Σενάριο 1 Επιλυμένο (G1={override:.2f} dB)")
            if override is not None
            else L("Scenario 1 Baseline", "Σενάριο 1 Βάση")
        )
        topo = build_cascaded_stages_topology(
            self._s1_last_stages,
            override_g1_db=override,
            name=title,
        )
        self.loadTopologyRequested.emit(topo)

    # ------------------------------------------------------------------
    # Scenario 2 handlers & solver
    # ------------------------------------------------------------------

    def _apply_s2_wp2(self) -> None:
        self.s2_lna_gain_spin.setValue(20.0)
        self.s2_lna_nf_spin.setValue(6.0)
        self.s2_line_loss_spin.setValue(3.0)
        self.s2_line_temp_spin.setValue(290.0)
        self.s2_rx_gain_spin.setValue(60.0)
        self.s2_rx_nf_spin.setValue(16.0)
        self.s2_ta_spin.setValue(290.0)
        self._solve_scenario_2()

    def _apply_s2_slides(self) -> None:
        # Strogylopoiisi sta 4 dekadika oste oi akribeis times T_e=5 K / 50 K ton diafaneion
        # na antistoixoun sta decimals ton NF spinboxes.
        self.s2_lna_gain_spin.setValue(20.0)
        self.s2_lna_nf_spin.setValue(round(temp_to_nf_db(5.0), 4))
        self.s2_line_loss_spin.setValue(0.5)
        self.s2_line_temp_spin.setValue(190.0)
        self.s2_rx_gain_spin.setValue(40.0)
        self.s2_rx_nf_spin.setValue(round(temp_to_nf_db(50.0), 4))
        self.s2_ta_spin.setValue(25.0)
        self._solve_scenario_2()

    def _s2_kwargs(self) -> dict[str, float]:
        return {
            "lna_gain_db": self.s2_lna_gain_spin.value(),
            "lna_nf_db": self.s2_lna_nf_spin.value(),
            "line_loss_db": self.s2_line_loss_spin.value(),
            "line_phys_temp_k": self.s2_line_temp_spin.value(),
            "rx_gain_db": self.s2_rx_gain_spin.value(),
            "rx_nf_db": self.s2_rx_nf_spin.value(),
            "antenna_temp_k": self.s2_ta_spin.value(),
        }

    def _render_s2_derivation_html(self, res: PreampComparisonResult) -> str:
        cases = [
            (
                L(
                    "1. With Preamplifier (LNA → Lossy Line → Receiver)",
                    "1. Με Προενισχυτή (LNA → Γραμμή Απωλειών → Δέκτης)",
                ),
                res.with_lna_before_line,
                "step-card step-card-ok",
                "step-title step-title-ok",
                r"T_{\mathrm{comp}} = T_{e,\mathrm{LNA}} + \frac{T_{e,\mathrm{line}}}{G_{\mathrm{LNA}}} + \frac{T_{e,\mathrm{Rx}}}{G_{\mathrm{LNA}}\,G_{\mathrm{line}}}",
            ),
            (
                L(
                    "2. Without Preamplifier (Lossy Line → Receiver)",
                    "2. Χωρίς Προενισχυτή (Γραμμή Απωλειών → Δέκτης)",
                ),
                res.without_lna,
                "step-card",
                "step-title",
                r"T_{\mathrm{comp}} = T_{e,\mathrm{line}} + \frac{T_{e,\mathrm{Rx}}}{G_{\mathrm{line}}}",
            ),
            (
                L(
                    "3. Misplaced Preamplifier (Lossy Line → LNA → Receiver)",
                    "3. Εσφαλμένη Τοποθέτηση Προενισχυτή (Γραμμή Απωλειών → LNA → Δέκτης)",
                ),
                res.with_lna_after_line,
                "step-card step-card-err",
                "step-title step-title-err",
                r"T_{\mathrm{comp}} = T_{e,\mathrm{line}} + \frac{T_{e,\mathrm{LNA}}}{G_{\mathrm{line}}} + \frac{T_{e,\mathrm{Rx}}}{G_{\mathrm{line}}\,G_{\mathrm{LNA}}}",
            ),
        ]
        cards: list[str] = []
        for title, chain_res, card_cls, title_cls, formula in cases:
            vals_tex = (
                rf"F_{{\mathrm{{comp}}}} = {latex_num(chain_res.f_comp_linear, 3)}\ ({latex_num(chain_res.nf_comp_db)}\ \mathrm{{dB}}),\quad "
                rf"T_{{\mathrm{{comp}}}} = {latex_num(chain_res.t_comp_k)}\ \mathrm{{K}},\quad "
                rf"T_{{\mathrm{{sys}}}} = {latex_num(chain_res.t_sys_k)}\ \mathrm{{K}},\quad "
                rf"\mathrm{{SNR}}_{{\mathrm{{out}}}} = {latex_num(chain_res.snr_out_db)}\ \mathrm{{dB}}"
            )
            cards.append(
                f"<div class='{card_cls}'><div class='{title_cls}'>{html.escape(title)}</div>"
                + _eq_html(formula, title)
                + _eq_html(vals_tex, f"T_sys = {chain_res.t_sys_k:.2f} K")
                + "</div>"
            )

        summary_tex = (
            rf"\Delta\mathrm{{NF}} = {latex_num(res.delta_nf_with_vs_without_db, signed=True)}\ \mathrm{{dB}},\quad "
            rf"\Delta T_{{\mathrm{{sys}}}} = {latex_num(res.delta_tsys_with_vs_without_k, signed=True)}\ \mathrm{{K}},\quad "
            rf"\Delta\mathrm{{SNR}} = {latex_num(res.delta_snr_with_vs_without_db, signed=True)}\ \mathrm{{dB}}"
        )
        cards.append(
            f"<div class='step-card'><div class='step-title'>{L('4. Summary — LNA Placement Advantage', '4. Σύνοψη — Πλεονέκτημα Τοποθέτησης LNA')}</div>"
            + _eq_html(summary_tex, L("LNA advantage", "Πλεονέκτημα LNA"))
            + f"<div class='step-note'>{L('Placing the LNA before the line saves', 'Η τοποθέτηση του LNA πριν τη γραμμή εξοικονομεί')} "
            f"<b>{-res.delta_tsys_before_vs_after_line_k:.2f} K</b> {L('compared to placing it after the line.', 'σε σύγκριση με την τοποθέτηση μετά τη γραμμή.')}</div></div>"
        )
        return _derivation_doc("".join(cards))

    def _solve_scenario_2(self) -> None:
        # Sygkrisi 3 topologion (LNA prin/xoris/meta ti grammi) meso tou engine solver.
        try:
            res = solve_preamp_lossy_line(**self._s2_kwargs())
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            self.s2_last_result = None
            self.s2_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s2_summary_lbl.setText(
                f"{L('Input Error:', 'Σφάλμα Εισόδου:')} {html.escape(str(exc))}"
            )
            self.s2_steps_text.setHtml("")
            return

        self.s2_last_result = res
        rows = [
            (L("LNA Before Line", "LNA Πριν τη Γραμμή"), res.with_lna_before_line, COLORS["ok"]),
            (L("Without LNA", "Χωρίς LNA"), res.without_lna, COLORS["warning"]),
            (L("LNA After Line", "LNA Μετά τη Γραμμή"), res.with_lna_after_line, COLORS["error"]),
        ]
        for r_idx, (label, chain_res, color_hex) in enumerate(rows):
            vals = [
                label,
                _fmt(chain_res.f_comp_linear, 3),
                _fmt(chain_res.nf_comp_db, 2),
                _fmt(chain_res.t_comp_k, 2),
                _fmt(chain_res.t_sys_k, 2),
                _fmt(chain_res.snr_out_db, 2),
                _fmt(chain_res.g_over_t_db_k, 2),
            ]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c_idx == 0:
                    item.setForeground(QColor(color_hex))
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    )
                else:
                    item.setFont(self._mono_font)
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.s2_compare_table.setItem(r_idx, c_idx, item)

        self.s2_summary_lbl.setStyleSheet(f"color: {COLORS['accent']};")
        self.s2_summary_lbl.setText(
            f"<b>{L('LNA Advantage (Before Line vs. No LNA):', 'Πλεονέκτημα LNA (Πριν τη Γραμμή vs. Χωρίς LNA):')}</b> "
            f"ΔNF = {_fmt(res.delta_nf_with_vs_without_db, 2, signed=True)} dB &nbsp;|&nbsp; "
            f"ΔT<sub>sys</sub> = {_fmt(res.delta_tsys_with_vs_without_k, 2, signed=True)} K &nbsp;|&nbsp; "
            f"ΔSNR = {_fmt(res.delta_snr_with_vs_without_db, 2, signed=True)} dB"
        )
        self.s2_steps_text.setHtml(self._render_s2_derivation_html(res))

    def _load_s2_on_canvas(self, placement: str) -> None:
        # Epilyoume prota gia na epivevaiothei i egkyrotita kai meta fortonei i topologia me 1 klik.
        self._solve_scenario_2()
        topo = build_preamp_lossy_line_topology(
            **self._s2_kwargs(),
            lna_placement=placement,  # type: ignore[arg-type]
        )
        self.loadTopologyRequested.emit(topo)

    # ------------------------------------------------------------------
    # Scenario 3 handlers & solver
    # ------------------------------------------------------------------

    def _on_s3_reset(self) -> None:
        self.s3_ta_spin.setValue(150.0)
        self.s3_si_dbw_spin.setValue(-110.0)
        self.s3_bw_mhz_spin.setValue(10.0)
        self.s3_line_loss_spin.setValue(4.0)
        self.s3_line_temp_spin.setValue(290.0)
        self.s3_rx_gain_spin.setValue(10.0)
        self.s3_rx_nf_spin.setValue(16.0)
        self.s3_lna_nf_spin.setValue(2.0)
        self.s3_target_dsnr_spin.setValue(5.0)
        self._solve_scenario_3()

    def _s3_kwargs(self) -> dict[str, float]:
        return {
            "antenna_temp_k": self.s3_ta_spin.value(),
            "signal_power_w": dbw_to_watts(self.s3_si_dbw_spin.value()),
            "bandwidth_hz": self.s3_bw_mhz_spin.value() * 1.0e6,
            "line_loss_db": self.s3_line_loss_spin.value(),
            "line_phys_temp_k": self.s3_line_temp_spin.value(),
            "rx_gain_db": self.s3_rx_gain_spin.value(),
            "rx_nf_db": self.s3_rx_nf_spin.value(),
            "lna_nf_db": self.s3_lna_nf_spin.value(),
            "target_delta_snr_db": self.s3_target_dsnr_spin.value(),
        }

    def _render_s3_derivation_html(self, res: LNASizingResult) -> str:
        b = res.baseline
        ta = b.antenna_temp_k
        t_sys_min = ta + res.lna_temp_k

        cards = [
            (
                f"<div class='step-card'><div class='step-title'>{L('Step 1 — Baseline Chain (Without LNA)', 'Βήμα 1 — Αρχική Αλυσίδα (Χωρίς LNA)')}</div>"
                + _eq_html(
                    rf"F_{{\mathrm{{comp}},0}} = {latex_num(b.f_comp_linear, 3)}\ ({latex_num(b.nf_comp_db)}\ \mathrm{{dB}}),\quad "
                    rf"T_{{\mathrm{{comp}},0}} = {latex_num(b.t_comp_k)}\ \mathrm{{K}},\quad "
                    rf"T_{{\mathrm{{sys}},0}} = {latex_num(b.t_sys_k)}\ \mathrm{{K}}",
                    f"T_sys0 = {b.t_sys_k:.2f} K",
                )
                + _eq_html(
                    rf"\mathrm{{SNR}}_{{\mathrm{{out}},0}} = 10\log_{{10}}\!\left(\frac{{S_i}}{{k_B\,T_{{\mathrm{{sys}},0}}\,B}}\right) = {latex_num(b.snr_out_db)}\ \mathrm{{dB}}",
                    f"SNR_out0 = {b.snr_out_db:.2f} dB",
                )
                + "</div>"
            ),
            (
                f"<div class='step-card'><div class='step-title'>{L('Step 2 — Target Performance', 'Βήμα 2 — Στόχος Απόδοσης')} ({_fmt(res.target_delta_snr_db, 2, signed=True)} dB → {_fmt(res.target_snr_out_db)} dB)</div>"
                + _eq_html(
                    rf"T_{{\mathrm{{sys,target}}}} = \frac{{T_{{\mathrm{{sys}},0}}}}{{10^{{{latex_num(res.target_delta_snr_db)}/10}}}} = {latex_num(res.target_tsys_k)}\ \mathrm{{K}},\quad "
                    rf"T_{{\mathrm{{comp,target}}}} = T_{{\mathrm{{sys,target}}}} - T_A = {latex_num(res.target_tcomp_k)}\ \mathrm{{K}}",
                    f"T_sys,target = {res.target_tsys_k:.2f} K",
                )
                + (
                    _eq_html(
                        rf"F_{{\mathrm{{comp,target}}}} = 1 + \frac{{{latex_num(res.target_tcomp_k)}}}{{{T0_KELVIN:g}}} = "
                        rf"{latex_num(res.target_fcomp_linear, 3)}\ ({latex_num(res.target_nf_comp_db)}\ \mathrm{{dB}})",
                        f"F_comp,target = {res.target_fcomp_linear:.3f}",
                    )
                    if (res.target_fcomp_linear is not None and res.target_nf_comp_db is not None)
                    else ""
                )
                + "</div>"
            ),
        ]

        if (
            res.is_feasible
            and res.required_lna_gain_db is not None
            and res.required_lna_gain_linear is not None
            and res.with_lna_analysis is not None
        ):
            cards.append(
                "<div class='step-card step-card-ok'>"
                f"<div class='step-title step-title-ok'>{L('Step 3 — Inverse Friis Solution for Required LNA Gain', 'Βήμα 3 — Αντίστροφη Λύση Friis για Απαιτούμενη Απολαβή LNA')}</div>"
                + _eq_html(
                    rf"T_{{e,\mathrm{{LNA}}}} = T_0\!\left(10^{{{latex_num(res.lna_nf_db)}/10}} - 1\right) = {latex_num(res.lna_temp_k)}\ \mathrm{{K}}",
                    f"Te,LNA = {res.lna_temp_k:.2f} K",
                )
                + _eq_html(
                    rf"G_{{\mathrm{{LNA}}}} = \frac{{T_{{\mathrm{{comp}},0}}}}{{T_{{\mathrm{{sys,target}}}} - (T_A + T_{{e,\mathrm{{LNA}}}})}} = "
                    rf"\frac{{{latex_num(b.t_comp_k)}}}{{{latex_num(res.target_tsys_k)} - {latex_num(t_sys_min)}}} = "
                    rf"{latex_num(res.required_lna_gain_linear, 4)}\ ({latex_num(res.required_lna_gain_db)}\ \mathrm{{dB}})",
                    f"G_LNA = {res.required_lna_gain_db:.2f} dB",
                )
                + "</div>"
            )
            w = res.with_lna_analysis
            cards.append(
                "<div class='step-card step-card-ok'>"
                f"<div class='step-title step-title-ok'>{L('Step 4 — Closed-Loop Verification &amp; Physical Ceiling', 'Βήμα 4 — Επαλήθευση &amp; Φυσικό Όριο')}</div>"
                + _eq_html(
                    rf"T_{{\mathrm{{sys}}}} = {latex_num(w.t_sys_k)}\ \mathrm{{K}},\quad "
                    rf"\mathrm{{SNR}}_{{\mathrm{{out}}}} = {latex_num(w.snr_out_db)}\ \mathrm{{dB}},\quad "
                    rf"\Delta\mathrm{{SNR}}_{{\max}}\ (G_{{\mathrm{{LNA}}}} \to \infty) = {latex_num(res.max_achievable_delta_snr_db, signed=True)}\ \mathrm{{dB}}",
                    f"T_sys = {w.t_sys_k:.2f} K, SNR_out = {w.snr_out_db:.2f} dB",
                )
                + "</div>"
            )
        elif b.t_sys_k <= 0.0:
            cards.append(
                "<div class='step-card step-card-err'>"
                f"<div class='step-title step-title-err'>{L('Step 3 — Infeasible Target (Ideal Noiseless Baseline)', 'Βήμα 3 — Ανέφικτος Στόχος (Ιδανικά Αθόρυβη Βάση)')}</div>"
                + _eq_html(
                    rf"T_{{\mathrm{{sys}},0}} = 0\ \mathrm{{K}},\quad \mathrm{{SNR}}_{{\mathrm{{out}},0}} = +\infty\ \mathrm{{dB}},\quad "
                    rf"T_{{\mathrm{{sys,min}}}} = T_A + T_{{e,\mathrm{{LNA}}}} = {latex_num(t_sys_min)}\ \mathrm{{K}}",
                    f"T_sys,0 = 0 K, SNR_out,0 = +∞ dB, T_sys,min = {t_sys_min:.2f} K",
                )
                + f"<div class='step-note'>{html.escape(res.infeasibility_reason or '')}</div>"
                + "</div>"
            )
        else:
            cards.append(
                "<div class='step-card step-card-err'>"
                f"<div class='step-title step-title-err'>{L('Step 3 — Infeasible Target (Physical Ceiling Exceeded)', 'Βήμα 3 — Ανέφικτος Στόχος (Υπέρβαση Φυσικού Ορίου)')}</div>"
                + _eq_html(
                    rf"T_{{\mathrm{{sys,min}}}} = T_A + T_{{e,\mathrm{{LNA}}}} = {latex_num(t_sys_min)}\ \mathrm{{K}} \geq T_{{\mathrm{{sys,target}}}} = {latex_num(res.target_tsys_k)}\ \mathrm{{K}}",
                    f"T_sys,min = {t_sys_min:.2f} K >= T_sys,target = {res.target_tsys_k:.2f} K",
                )
                + _eq_html(
                    rf"\Delta\mathrm{{SNR}}_{{\max}} = 10\log_{{10}}\!\left(\frac{{T_{{\mathrm{{sys}},0}}}}{{T_{{\mathrm{{sys,min}}}}}}\right) = {latex_num(res.max_achievable_delta_snr_db, signed=True)}\ \mathrm{{dB}}",
                    f"Max Delta SNR = {_fmt(res.max_achievable_delta_snr_db, 2, signed=True)} dB",
                )
                + f"<div class='step-note'>{html.escape(res.infeasibility_reason or '')}</div>"
                + "</div>"
            )

        return _derivation_doc("".join(cards))

    def _solve_scenario_3(self) -> None:
        try:
            res = solve_lna_gain_sizing(**self._s3_kwargs())
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            self.s3_last_result = None
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: {COLORS['error_bg']}; "
                f"border: 1px solid {COLORS['error']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s3_summary_lbl.setText(
                f"{L('Input Error:', 'Σφάλμα Εισόδου:')} {html.escape(str(exc))}"
            )
            self.s3_steps_text.setHtml("")
            self.s3_load_baseline_btn.setEnabled(False)
            self.s3_load_solved_btn.setEnabled(False)
            return

        self.s3_last_result = res
        self.s3_load_baseline_btn.setEnabled(True)
        self.s3_load_solved_btn.setEnabled(res.is_feasible)

        if res.is_feasible and res.required_lna_gain_db is not None:
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: {COLORS['ok_bg']}; "
                f"border: 1px solid {COLORS['ok']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['ok']};")
            lin_word = L("linear", "γραμμική")
            self.s3_summary_lbl.setText(
                f"<b>{L('FEASIBLE', 'ΕΦΙΚΤΟ')}</b> · {L('Required LNA Gain =', 'Απαιτούμενη Απολαβή LNA =')} <b>{res.required_lna_gain_db:.2f} dB</b> "
                f"({res.required_lna_gain_linear:.3g} {lin_word})<br>"
                f"{L('Baseline', 'Βάση')} SNR<sub>out</sub> = {_fmt(res.baseline.snr_out_db)} dB → "
                f"{L('Target', 'Στόχος')} = {_fmt(res.target_snr_out_db)} dB ({_fmt(res.target_delta_snr_db, 2, signed=True)} dB) &nbsp;|&nbsp; "
                f"{L('Physical Ceiling =', 'Φυσικό Όριο =')} {_fmt(res.max_achievable_delta_snr_db, 2, signed=True)} dB"
            )
        else:
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: {COLORS['error_bg']}; "
                f"border: 1px solid {COLORS['error']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            if res.baseline.t_sys_k <= 0.0:
                self.s3_summary_lbl.setText(
                    f"<b>{L('INFEASIBLE TARGET', 'ΑΝΕΦΙΚΤΟΣ ΣΤΟΧΟΣ')}</b> "
                    f"({L('baseline is already noiseless: T<sub>sys,0</sub> = 0 K', 'η βάση είναι ήδη αθόρυβη: T<sub>sys,0</sub> = 0 K')})<br>"
                    f"{html.escape(res.infeasibility_reason or '')}"
                )
            else:
                target_str = _fmt(res.target_delta_snr_db, 2, signed=True)
                ceil_str = _fmt(res.max_achievable_delta_snr_db, 2, signed=True)
                # An i stroggylopoiimeni emfanisi einai idia (px "+5.00 dB" vs "+5.00 dB"),
                # emfanizoume ">=" anti gia ">" gia na min fainetai mathimatika paradoxo.
                cmp_op = (
                    "&gt;"
                    if (
                        res.target_delta_snr_db > res.max_achievable_delta_snr_db
                        and target_str != ceil_str
                    )
                    else "&ge;"
                )
                self.s3_summary_lbl.setText(
                    f"<b>{L('INFEASIBLE TARGET', 'ΑΝΕΦΙΚΤΟΣ ΣΤΟΧΟΣ')}</b> ({target_str} dB {cmp_op} "
                    f"{ceil_str} dB {L('ceiling', 'όριο')})<br>"
                    f"{html.escape(res.infeasibility_reason or '')}"
                )

        self.s3_steps_text.setHtml(self._render_s3_derivation_html(res))

    def _load_s3_on_canvas(self, solved: bool) -> None:
        # Ksanaypologizoume prota ton antistrofo LNA solver oste na min fortothei palia lysi.
        self._solve_scenario_3()
        if self.s3_last_result is None:
            return
        kw = self._s3_kwargs()
        kw.pop("target_delta_snr_db")
        if solved:
            if not self.s3_last_result.is_feasible or self.s3_last_result.required_lna_gain_db is None:
                return
            lna_gain: Optional[float] = self.s3_last_result.required_lna_gain_db
        else:
            lna_gain = None
        topo = build_lna_sizing_topology(**kw, lna_gain_db=lna_gain)
        self.loadTopologyRequested.emit(topo)
