"""Metrics & KPIs dashboard tab with KPI cards, LNA comparison, and stage table."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import ChainAnalysisResult
from src.engine.constants import format_frequency
from src.engine.validator import ValidationReport
from src.gui.glossary import bind_glossary, glossary_tooltip_html, refresh_glossary_widgets
from src.gui.theme import BLOCK_COLORS, BLOCK_LABELS, COLORS, get_mono_font_family
from src.i18n import L, translate_architecture


def _fmt(val: Optional[float], decimals: int = 2, signed: bool = False) -> str:
    """Format a scalar KPI cleanly, rendering None as em-dash and infinities as symbols."""
    # Aparaitito gia athoryva systimata 0 K (SNR=+inf, N=-inf dBW), gia na emfanizontai
    # kathara symbola apeirous anti gia Python strings "inf"/"-inf".
    if val is None:
        return "—"
    if math.isnan(val):
        return "NaN"
    if math.isinf(val):
        if val < 0:
            return "-∞"
        return "+∞" if signed else "∞"
    fmt_spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, fmt_spec)


class _KpiCard(QFrame):
    """Compact telemetry card showing a KPI label, primary readout, and subtext."""

    def __init__(
        self,
        title: str,
        accent: str,
        tooltip: str = "",
        parent: Optional[QWidget] = None,
        *,
        accent_key: Optional[str] = None,
        glossary_key: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        # Kratame theme keys anti mono gia hex strings oste i enallagi Dark/Light theme
        # na enimeronei oles tis 8 KPI kartes live xoris rebuild.
        self._accent_key = accent_key
        self._accent_fallback = accent
        self._value_color_key: Optional[str] = None
        self._value_color_fallback: Optional[str] = None
        self.setObjectName("elevatedCard")
        if glossary_key:
            bind_glossary(self, glossary_key)
        elif tooltip:
            self.setToolTip(tooltip)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.info_badge = QLabel("ⓘ")
        top_row.addWidget(self.title_lbl, 1)
        top_row.addWidget(self.info_badge)

        self.value_lbl = QLabel("—")
        self.value_lbl.setObjectName("monoTelemetry")
        self.sub_lbl = QLabel(L("Waiting for valid chain", "Αναμονή έγκυρης αλυσίδας"))
        self.sub_lbl.setTextFormat(Qt.TextFormat.RichText)

        layout.addLayout(top_row)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)
        self.refresh_theme()

    def set_title(self, title: str) -> None:
        """Update KPI card title label for the active language."""
        self.title_lbl.setText(title)

    def refresh_theme(self) -> None:
        """Apply active dark/light palette colors to this KPI card."""
        accent = (
            COLORS[self._accent_key]
            if self._accent_key and self._accent_key in COLORS
            else self._accent_fallback
        )
        self.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['bg_card']}; "
            f"border: 1px solid {COLORS['border']}; "
            f"border-left: 3px solid {accent}; "
            f"border-radius: 7px; }}"
        )
        self.title_lbl.setStyleSheet(
            f"font-size: 11px; font-weight: 700; letter-spacing: 0.3px; "
            f"color: {COLORS['text_secondary']};"
        )
        self.info_badge.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_muted']};"
        )
        val_color = (
            COLORS[self._value_color_key]
            if self._value_color_key and self._value_color_key in COLORS
            else (self._value_color_fallback or COLORS["text_primary"])
        )
        self.value_lbl.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {val_color};"
        )
        self.sub_lbl.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")

    def set_values(
        self,
        primary: str,
        subtitle: str,
        value_color: Optional[str] = None,
        *,
        value_color_key: Optional[str] = None,
    ) -> None:
        self._value_color_key = value_color_key
        self._value_color_fallback = value_color
        self.value_lbl.setText(primary)
        color = (
            COLORS[value_color_key]
            if value_color_key and value_color_key in COLORS
            else (value_color or COLORS["text_primary"])
        )
        self.value_lbl.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {color};")
        self.sub_lbl.setText(subtitle)


class MetricsPanel(QWidget):
    """Displays real-time RF receiver KPIs, LNA impact, and per-stage Friis breakdown."""

    stageRowClicked = Signal(str)
    diagnosticsRequested = Signal()

    @staticmethod
    def _columns() -> list[str]:
        return [
            "#",
            L("Stage", "Βαθμίδα"),
            L("Block Type", "Τύπος"),
            L("Gain (dB)", "Απολαβή (dB)"),
            L("Noise Temp (K)", "Θερμ. Θορύβου (K)"),
            L("Noise Fig. (dB)", "Δείκτης Θορύβου (dB)"),
            L("Upstream Gain (dB)", "Προηγ. Απολαβή (dB)"),
            L("Friis ΔT (K)", "Συμβολή Friis ΔT (K)"),
            L("Noise Share", "Ποσοστό Θορύβου"),
            L("Cum. Tcomp (K)", "Αθρ. Tcomp (K)"),
            L("Cum. NF (dB)", "Αθρ. NF (dB)"),
            L("Signal Out (dBW)", "Έξοδος Σήματος (dBW)"),
            L("Noise Out (dBW)", "Έξοδος Θορύβου (dBW)"),
            L("SNR Out (dB)", "SNR Εξόδου (dB)"),
            L("Output Freq", "Συχνότητα Εξόδου"),
        ]

    _COLUMN_GLOSSARY_KEYS = [
        "stage_index",
        "stage_name",
        "stage_type",
        "stage_gain",
        "stage_te",
        "stage_nf",
        "cum_gain_before",
        "delta_t_in",
        "noise_share",
        "cum_tcomp",
        "cum_nf",
        "p_sig",
        "p_noise",
        "stage_snr",
        "freq_out",
    ]

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._mono_font = QFont(get_mono_font_family(), 10)
        self._last_analysis: Optional[ChainAnalysisResult] = None
        self._last_report: Optional[ValidationReport] = None
        self._build_ui()
        self.update_metrics(None, None)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)

        # Header / status banner
        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        self.arch_lbl = QLabel(L("RECEIVER CHAIN METRICS", "ΜΕΤΡΙΚΕΣ ΑΛΥΣΙΔΑΣ ΔΕΚΤΗ"))
        self.arch_lbl.setObjectName("sectionHeader")
        self.summary_strip_lbl = QLabel(
            L("No active simulation results.", "Δεν υπάρχουν ενεργά αποτελέσματα προσομοίωσης.")
        )
        self.summary_strip_lbl.setObjectName("monoTelemetry")
        self.summary_strip_lbl.setWordWrap(True)
        self.summary_strip_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.summary_strip_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
        self._hover_hint = QLabel(
            L(
                "ⓘ Hover any metric or column header for its definition & LaTeX formula",
                "ⓘ Περάστε το δείκτη πάνω από κάθε μετρική ή στήλη για ορισμό & τύπο LaTeX",
            )
        )
        header_row.addWidget(self.arch_lbl)
        header_row.addSpacing(8)
        header_row.addWidget(self.summary_strip_lbl, 1)
        header_row.addWidget(self._hover_hint)
        layout.addLayout(header_row)

        # Invalid-design banner (shown when non-blocking ERROR diagnostics are present)
        self.error_banner = QFrame()
        self.error_banner.setObjectName("elevatedCard")
        self.error_banner.setVisible(False)
        err_layout = QHBoxLayout(self.error_banner)
        err_layout.setContentsMargins(12, 8, 12, 8)
        err_layout.setSpacing(10)

        err_text_col = QVBoxLayout()
        err_text_col.setSpacing(2)
        self.error_banner_title_lbl = QLabel("")
        self.error_banner_title_lbl.setWordWrap(True)
        self.error_banner_detail_lbl = QLabel("")
        self.error_banner_detail_lbl.setWordWrap(True)
        err_text_col.addWidget(self.error_banner_title_lbl)
        err_text_col.addWidget(self.error_banner_detail_lbl)
        err_layout.addLayout(err_text_col, 1)

        self.error_banner_btn = QPushButton(
            L("Open Diagnostics →", "Άνοιγμα Διαγνωστικών →")
        )
        self.error_banner_btn.setObjectName("compactButton")
        self.error_banner_btn.clicked.connect(self.diagnosticsRequested.emit)
        err_layout.addWidget(self.error_banner_btn)
        layout.addWidget(self.error_banner)

        # 4x2 KPI Grid
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)

        self.card_tcomp = _KpiCard(
            L("Composite Noise Temp (T<sub>comp</sub>)", "Σύνθετη Θερμ. Θορύβου (T<sub>comp</sub>)"),
            COLORS["accent"],
            accent_key="accent",
            glossary_key="t_comp",
        )
        self.card_nfcomp = _KpiCard(
            L("Composite Noise Figure (NF<sub>comp</sub>)", "Σύνθετος Δείκτης Θορύβου (NF<sub>comp</sub>)"),
            COLORS["info"],
            accent_key="info",
            glossary_key="nf_comp",
        )
        self.card_tsys = _KpiCard(
            L("System Noise Temp (T<sub>sys</sub>)", "Θερμ. Θορύβου Συστήματος (T<sub>sys</sub>)"),
            COLORS["ok"],
            accent_key="ok",
            glossary_key="t_sys",
        )
        self.card_gt = _KpiCard(
            L("Figure of Merit (G/T)", "Δείκτης Απόδοσης (G/T)"),
            COLORS["kpi_purple"],
            accent_key="kpi_purple",
            glossary_key="g_over_t",
        )
        self.card_n0 = _KpiCard(
            L("Noise Spectral Density (N<sub>0</sub>)", "Φασματική Πυκνότητα Θορύβου (N<sub>0</sub>)"),
            COLORS["warning"],
            accent_key="warning",
            glossary_key="n0",
        )
        self.card_noise_pwr = _KpiCard(
            L("Total Noise Power (N<sub>out</sub>)", "Συνολική Ισχύς Θορύβου (N<sub>out</sub>)"),
            COLORS["warning"],
            accent_key="warning",
            glossary_key="noise_power",
        )
        self.card_snr = _KpiCard(
            L("Output SNR &amp; Chain ΔSNR", "SNR Εξόδου &amp; ΔSNR Αλυσίδας"),
            COLORS["ok"],
            accent_key="ok",
            glossary_key="snr",
        )
        self.card_gain = _KpiCard(
            L("Total Chain Gain / Loss", "Συνολική Απολαβή / Απώλεια"),
            COLORS["kpi_blue"],
            accent_key="kpi_blue",
            glossary_key="net_gain",
        )

        self._kpi_cards = [
            self.card_tcomp,
            self.card_nfcomp,
            self.card_tsys,
            self.card_gt,
            self.card_n0,
            self.card_noise_pwr,
            self.card_snr,
            self.card_gain,
        ]
        # Diataxi 4x2: 4 stiles kai 2 grammes (idx // 4, idx % 4) gia olous tous vasikous KPIs.
        for idx, card in enumerate(self._kpi_cards):
            kpi_grid.addWidget(card, idx // 4, idx % 4)
        layout.addLayout(kpi_grid)

        # LNA Comparison Card (shown whenever an active LNA is present in chain)
        self.lna_comparison_card = QFrame()
        self.lna_comparison_card.setObjectName("elevatedCard")
        bind_glossary(self.lna_comparison_card, "lna_impact")
        lna_layout = QVBoxLayout(self.lna_comparison_card)
        lna_layout.setContentsMargins(12, 9, 12, 9)
        lna_layout.setSpacing(6)

        lna_top = QHBoxLayout()
        self._lna_badge = QLabel(
            L("WITH LNA vs. WITHOUT LNA IMPACT", "ΕΠΙΔΡΑΣΗ LNA: ΜΕ LNA vs. ΧΩΡΙΣ LNA")
        )
        self.lna_delta_snr_lbl = QLabel("ΔSNR = —")
        self.lna_delta_snr_lbl.setObjectName("monoTelemetry")
        lna_top.addWidget(self._lna_badge)
        lna_top.addStretch()
        lna_top.addWidget(self.lna_delta_snr_lbl)
        lna_layout.addLayout(lna_top)

        self.lna_details_lbl = QLabel("")
        self.lna_details_lbl.setObjectName("monoTelemetry")
        self.lna_details_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lna_details_lbl.setWordWrap(True)
        lna_layout.addWidget(self.lna_details_lbl)
        layout.addWidget(self.lna_comparison_card)

        # Cascaded Linearity & Dynamic Range Card (shown when any stage defines IIP3/P1dB)
        self.linearity_card = QFrame()
        self.linearity_card.setObjectName("elevatedCard")
        bind_glossary(self.linearity_card, "sfdr")
        lin_layout = QVBoxLayout(self.linearity_card)
        lin_layout.setContentsMargins(12, 9, 12, 9)
        lin_layout.setSpacing(6)

        lin_top = QHBoxLayout()
        self._lin_badge = QLabel(
            L("CASCADED LINEARITY & DYNAMIC RANGE", "ΑΘΡΟΙΣΤΙΚΗ ΓΡΑΜΜΙΚΟΤΗΤΑ & ΔΥΝΑΜΙΚΗ ΠΕΡΙΟΧΗ")
        )
        self.lin_sfdr_lbl = QLabel("SFDR = —")
        self.lin_sfdr_lbl.setObjectName("monoTelemetry")
        lin_top.addWidget(self._lin_badge)
        lin_top.addStretch()
        lin_top.addWidget(self.lin_sfdr_lbl)
        lin_layout.addLayout(lin_top)

        self.lin_details_lbl = QLabel("")
        self.lin_details_lbl.setObjectName("monoTelemetry")
        self.lin_details_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lin_details_lbl.setWordWrap(True)
        lin_layout.addWidget(self.lin_details_lbl)
        layout.addWidget(self.linearity_card)

        # Downlink Link Budget & Closure Margin Card (shown when antenna link budget enabled)
        self.link_budget_card = QFrame()
        self.link_budget_card.setObjectName("elevatedCard")
        bind_glossary(self.link_budget_card, "link_margin")
        lb_layout = QVBoxLayout(self.link_budget_card)
        lb_layout.setContentsMargins(12, 9, 12, 9)
        lb_layout.setSpacing(6)

        lb_top = QHBoxLayout()
        self._lb_badge = QLabel(
            L("DOWNLINK LINK BUDGET & MARGIN", "ΙΣΟΖΥΓΙΟ ΣΥΝΔΕΣΗΣ ΚΑΘΟΔΟΥ & ΠΕΡΙΘΩΡΙΟ")
        )
        self.lb_margin_lbl = QLabel("Margin = —")
        self.lb_margin_lbl.setObjectName("monoTelemetry")
        lb_top.addWidget(self._lb_badge)
        lb_top.addStretch()
        lb_top.addWidget(self.lb_margin_lbl)
        lb_layout.addLayout(lb_top)

        self.lb_details_lbl = QLabel("")
        self.lb_details_lbl.setObjectName("monoTelemetry")
        self.lb_details_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lb_details_lbl.setWordWrap(True)
        lb_layout.addWidget(self.lb_details_lbl)
        layout.addWidget(self.link_budget_card)

        # Stage-by-Stage Table
        table_header_row = QHBoxLayout()
        self._table_title = QLabel(
            L("STAGE-BY-STAGE FRIIS BREAKDOWN", "ΑΝΑΛΥΣΗ FRIIS ΑΝΑ ΒΑΘΜΙΔΑ")
        )
        self._table_title.setObjectName("sectionHeader")
        self._table_hint = QLabel(
            L(
                "Click any row to highlight & inspect that stage • ★ = Dominant noise contributor (>50%)",
                "Κάντε κλικ σε γραμμή για επιλογή & επιθεώρηση βαθμίδας • ★ = Κυρίαρχος θόρυβος (>50%)",
            )
        )
        table_header_row.addWidget(self._table_title)
        table_header_row.addSpacing(8)
        table_header_row.addWidget(self._table_hint)
        table_header_row.addStretch()
        layout.addLayout(table_header_row)

        cols = self._columns()
        self.stage_table = QTableWidget(0, len(cols))
        self.stage_table.setHorizontalHeaderLabels(cols)
        for col_idx, glossary_key in enumerate(self._COLUMN_GLOSSARY_KEYS):
            hdr_item = self.stage_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(glossary_tooltip_html(glossary_key))
        self.stage_table.setAlternatingRowColors(True)
        self.stage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stage_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.stage_table.verticalHeader().setVisible(False)
        self.stage_table.setMinimumHeight(180)

        # Pinakas 15 stilon: oi arithmitikes stiles exoun ResizeToContents gia synekti anagnosi,
        # eno i stili 1 (Stage Name) menei Interactive oste na tin megalonei o xristis.
        header = self.stage_table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.stage_table.setColumnWidth(1, 130)

        self.stage_table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self.stage_table, 1)

        scroll.setWidget(body)
        self._apply_theme_styles()

    def _apply_theme_styles(self) -> None:
        self._hover_hint.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")
        self._table_hint.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")
        self.error_banner.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['error_bg']}; "
            f"border: 1px solid {COLORS['error']}; "
            f"border-left: 4px solid {COLORS['error']}; "
            f"border-radius: 7px; }}"
        )
        self.error_banner_title_lbl.setStyleSheet(
            f"font-size: 12px; font-weight: 700; color: {COLORS['error']};"
        )
        self.error_banner_detail_lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 11.5px;"
        )
        self.lna_comparison_card.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['lna_card_bg']}; "
            f"border: 1px solid {COLORS['ok']}; "
            f"border-radius: 8px; }}"
        )
        self._lna_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 700; letter-spacing: 0.6px; color: {COLORS['ok']};"
        )
        self.lna_details_lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 12px;"
        )
        self.linearity_card.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['bg_card_alt']}; "
            f"border: 1px solid {COLORS['info']}; "
            f"border-radius: 8px; }}"
        )
        self._lin_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 700; letter-spacing: 0.6px; color: {COLORS['info']};"
        )
        self.lin_details_lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 12px;"
        )
        self.link_budget_card.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['bg_card_alt']}; "
            f"border: 1px solid {COLORS['accent']}; "
            f"border-radius: 8px; }}"
        )
        self._lb_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 700; letter-spacing: 0.6px; color: {COLORS['accent']};"
        )
        self.lb_details_lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 12px;"
        )
        for card in self._kpi_cards:
            card.refresh_theme()
        for col_idx, glossary_key in enumerate(self._COLUMN_GLOSSARY_KEYS):
            hdr_item = self.stage_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(glossary_tooltip_html(glossary_key))
        refresh_glossary_widgets(self)

    def refresh_theme(self) -> None:
        """Refresh all KPI cards, table colors, glossary tooltips, and active metrics."""
        self._apply_theme_styles()
        self.update_metrics(self._last_analysis, self._last_report)

    def retranslate_ui(self) -> None:
        """Refresh headers, KPI card titles, table columns, and glossary tooltips."""
        self.arch_lbl.setText(L("RECEIVER CHAIN METRICS", "ΜΕΤΡΙΚΕΣ ΑΛΥΣΙΔΑΣ ΔΕΚΤΗ"))
        self._hover_hint.setText(
            L(
                "ⓘ Hover any metric or column header for its definition & LaTeX formula",
                "ⓘ Περάστε το δείκτη πάνω από κάθε μετρική ή στήλη για ορισμό & τύπο LaTeX",
            )
        )
        self.card_tcomp.set_title(
            L("Composite Noise Temp (T<sub>comp</sub>)", "Σύνθετη Θερμ. Θορύβου (T<sub>comp</sub>)")
        )
        self.card_nfcomp.set_title(
            L("Composite Noise Figure (NF<sub>comp</sub>)", "Σύνθετος Δείκτης Θορύβου (NF<sub>comp</sub>)")
        )
        self.card_tsys.set_title(
            L("System Noise Temp (T<sub>sys</sub>)", "Θερμ. Θορύβου Συστήματος (T<sub>sys</sub>)")
        )
        self.card_gt.set_title(L("Figure of Merit (G/T)", "Δείκτης Απόδοσης (G/T)"))
        self.card_n0.set_title(
            L("Noise Spectral Density (N<sub>0</sub>)", "Φασματική Πυκνότητα Θορύβου (N<sub>0</sub>)")
        )
        self.card_noise_pwr.set_title(
            L("Total Noise Power (N<sub>out</sub>)", "Συνολική Ισχύς Θορύβου (N<sub>out</sub>)")
        )
        self.card_snr.set_title(
            L("Output SNR &amp; Chain ΔSNR", "SNR Εξόδου &amp; ΔSNR Αλυσίδας")
        )
        self.card_gain.set_title(
            L("Total Chain Gain / Loss", "Συνολική Απολαβή / Απώλεια")
        )
        self._lna_badge.setText(
            L("WITH LNA vs. WITHOUT LNA IMPACT", "ΕΠΙΔΡΑΣΗ LNA: ΜΕ LNA vs. ΧΩΡΙΣ LNA")
        )
        self._lin_badge.setText(
            L("CASCADED LINEARITY & DYNAMIC RANGE", "ΑΘΡΟΙΣΤΙΚΗ ΓΡΑΜΜΙΚΟΤΗΤΑ & ΔΥΝΑΜΙΚΗ ΠΕΡΙΟΧΗ")
        )
        self._lb_badge.setText(
            L("DOWNLINK LINK BUDGET & MARGIN", "ΙΣΟΖΥΓΙΟ ΣΥΝΔΕΣΗΣ ΚΑΘΟΔΟΥ & ΠΕΡΙΘΩΡΙΟ")
        )
        self._table_title.setText(
            L("STAGE-BY-STAGE FRIIS BREAKDOWN", "ΑΝΑΛΥΣΗ FRIIS ΑΝΑ ΒΑΘΜΙΔΑ")
        )
        self._table_hint.setText(
            L(
                "Click any row to highlight & inspect that stage • ★ = Dominant noise contributor (>50%)",
                "Κάντε κλικ σε γραμμή για επιλογή & επιθεώρηση βαθμίδας • ★ = Κυρίαρχος θόρυβος (>50%)",
            )
        )
        self.stage_table.setHorizontalHeaderLabels(self._columns())
        for col_idx, glossary_key in enumerate(self._COLUMN_GLOSSARY_KEYS):
            hdr_item = self.stage_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(glossary_tooltip_html(glossary_key))
        self.error_banner_btn.setText(
            L("Open Diagnostics →", "Άνοιγμα Διαγνωστικών →")
        )
        refresh_glossary_widgets(self)
        self.update_metrics(self._last_analysis, self._last_report)

    def update_metrics(
        self,
        result: Optional[ChainAnalysisResult],
        report: Optional[ValidationReport] = None,
    ) -> None:
        """Populate all KPI cards, LNA comparison card, and stage-by-stage table."""
        self._last_analysis = result
        self._last_report = report
        errors = list(report.errors) if report is not None else []
        if result is None:
            self.error_banner.setVisible(False)
            self.summary_strip_lbl.setText(
                L(
                    "Simulation unavailable — resolve errors in the Diagnostics tab.",
                    "Μη διαθέσιμη προσομοίωση — επιλύστε τα σφάλματα στην καρτέλα Διαγνωστικά.",
                )
            )
            self.summary_strip_lbl.setStyleSheet(
                f"color: {COLORS['error'] if errors else COLORS['warning']};"
            )
            for card in self._kpi_cards:
                card.set_values("—", L("No valid chain result", "Χωρίς έγκυρη αλυσίδα"))
            self.lna_comparison_card.setVisible(False)
            self.linearity_card.setVisible(False)
            self.link_budget_card.setVisible(False)
            self.stage_table.setRowCount(0)
            return

        rf_txt = format_frequency(result.rf_freq_hz)
        out_txt = format_frequency(result.final_freq_hz)
        bw_txt = format_frequency(result.bandwidth_hz)
        arch_disp = translate_architecture(result.architecture_type)
        mixer_word = (
            L(f"mixer{'s' if result.mixer_count != 1 else ''}", "μίκτης" if result.mixer_count == 1 else "μίκτες")
        )
        stage_word = L("stages", "βαθμίδες")
        summary_text = (
            f"{arch_disp} ({result.mixer_count} {mixer_word}) | "
            f"{rf_txt} → {out_txt} | B = {bw_txt} | {len(result.stages)} {stage_word}"
        )
        if errors:
            # Emfanizoume to kokkino banner mono otan yparxoun mi-blocking ERRORs:
            # i prosomoiosi trexei akoma, alla ta KPIs einai prokatarktika/ypovathmismena.
            n_err = len(errors)
            first_title = errors[0].title
            extra = (
                L(f" (+{n_err - 1} more)", f" (+{n_err - 1} ακόμη)")
                if n_err > 1
                else ""
            )
            self.error_banner_title_lbl.setText(
                L(
                    f"⚠ INVALID DESIGN — {n_err} ERROR{'S' if n_err != 1 else ''} IN DIAGNOSTICS",
                    f"⚠ ΜΗ ΕΓΚΥΡΗ ΣΧΕΔΙΑΣΗ — {n_err} {'ΣΦΑΛΜΑ' if n_err == 1 else 'ΣΦΑΛΜΑΤΑ'} ΣΤΑ ΔΙΑΓΝΩΣΤΙΚΑ",
                )
            )
            self.error_banner_detail_lbl.setText(
                L(
                    f"Metrics below are preliminary/degraded until errors are resolved: {first_title}{extra}.",
                    f"Οι παρακάτω μετρικές είναι προκαταρκτικές/υποβαθμισμένες μέχρι να επιλυθούν τα σφάλματα: {first_title}{extra}.",
                )
            )
            self.error_banner_btn.setText(
                L("Open Diagnostics →", "Άνοιγμα Διαγνωστικών →")
            )
            self.error_banner.setVisible(True)
            self.summary_strip_lbl.setStyleSheet(
                f"color: {COLORS['error']}; font-weight: 600;"
            )
            self.summary_strip_lbl.setText(
                f"[{L('INVALID', 'ΜΗ ΕΓΚΥΡΟ')}] {summary_text}"
            )
        else:
            self.error_banner.setVisible(False)
            self.summary_strip_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
            self.summary_strip_lbl.setText(summary_text)

        # Populate 8 KPI cards
        self.card_tcomp.set_values(
            f"{_fmt(result.t_comp_k)} K",
            f"F<sub>comp</sub> = {_fmt(result.f_comp_linear, 4)} ({L('receiver only', 'μόνο δέκτης')})",
            value_color_key="accent",
        )
        self.card_nfcomp.set_values(
            f"{_fmt(result.nf_comp_db)} dB",
            L("Cascaded Noise Figure (RF → IF)", "Συνολικός Δείκτης Θορύβου (RF → IF)"),
            value_color_key="info",
        )
        self.card_tsys.set_values(
            f"{_fmt(result.t_sys_k)} K",
            f"T<sub>A,eff</sub> = {_fmt(result.antenna_temp_k)} K + T<sub>comp</sub> = {_fmt(result.t_comp_k)} K",
            value_color_key="ok",
        )
        if result.total_pol_loss_db > 1e-6:
            gt_sub = (
                f"{L('Antenna', 'Κεραία')} G<sub>rx,eff</sub> = {_fmt(result.antenna_gain_dbi)} "
                f"− L<sub>pol</sub> {_fmt(result.total_pol_loss_db)} dB"
            )
        else:
            gt_sub = (
                f"{L('Antenna Gain', 'Απολαβή Κεραίας')} G<sub>rx,eff</sub> = {_fmt(result.antenna_gain_dbi)} dBi"
            )
        self.card_gt.set_values(
            f"{_fmt(result.g_over_t_db_k)} dB/K",
            gt_sub,
            value_color_key="kpi_purple_val",
        )
        in_lbl = L("In:", "Είσ.:")
        self.card_n0.set_values(
            f"{_fmt(result.n0_output_dbw_per_hz)} dBW/Hz",
            f"{in_lbl} {_fmt(result.n0_input_dbw_per_hz)} dBW/Hz ({result.n0_input_w_per_hz:.2e} W/Hz)",
            value_color_key="warning",
        )
        self.card_noise_pwr.set_values(
            f"{_fmt(result.noise_out_dbw)} dBW",
            f"{in_lbl} {_fmt(result.noise_in_dbw)} dBW | {_fmt(result.noise_out_dbm)} dBm",
            value_color_key="warning",
        )
        snr_key = "ok" if result.snr_out_db >= 10.0 else "warning"
        self.card_snr.set_values(
            f"{_fmt(result.snr_out_db)} dB",
            f"SNR<sub>in</sub> = {_fmt(result.snr_in_db)} dB | ΔSNR = {_fmt(result.delta_snr_chain_db, signed=True)} dB",
            value_color_key=snr_key,
        )
        gain_key = "ok" if result.total_gain_db >= 0.0 else "warning"
        if result.total_pol_loss_db > 1e-6:
            gain_sub = (
                f"{L('Ohmic:', 'Ωμ.:')} {_fmt(result.total_ohmic_gain_db, signed=True)} − "
                f"L<sub>pol</sub> {_fmt(result.total_pol_loss_db)} dB | "
                f"S<sub>out</sub> = {_fmt(result.signal_out_dbw)} dBW"
            )
        else:
            gain_sub = (
                f"S<sub>out</sub> = {_fmt(result.signal_out_dbw)} dBW "
                f"({_fmt(result.signal_out_dbm)} dBm)"
            )
        self.card_gain.set_values(
            f"{_fmt(result.total_gain_db, signed=True)} dB",
            gain_sub,
            value_color_key=gain_key,
        )

        # LNA Comparison Banner
        # Ypo-sygkritiko banner: emfanizetai mono otan yparxei energos LNA stin alysida.
        comp = result.lna_comparison
        if comp is None:
            self.lna_comparison_card.setVisible(False)
        else:
            self.lna_comparison_card.setVisible(True)
            improved = comp.delta_snr_lna_db >= 0.0
            delta_color = COLORS["ok"] if improved else COLORS["error"]
            self.lna_delta_snr_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {delta_color};"
            )
            self.lna_delta_snr_lbl.setText(
                f"{L('SNR Gain with LNA:', 'Κέρδος SNR με LNA:')} {_fmt(comp.delta_snr_lna_db, signed=True)} dB"
            )
            w_lna = L("with LNA", "με LNA")
            wo_lna = L("no LNA", "χωρίς LNA")
            vs_txt = L("vs", "έναντι")
            self.lna_details_lbl.setText(
                f"<b>NF<sub>comp</sub>:</b> {_fmt(comp.with_lna_nf_comp_db)} dB ({w_lna}) {vs_txt} "
                f"{_fmt(comp.without_lna_nf_comp_db)} dB ({wo_lna}) [Δ = {_fmt(comp.delta_nf_db, signed=True)} dB] &nbsp;|&nbsp; "
                f"<b>T<sub>comp</sub>:</b> {_fmt(comp.with_lna_t_comp_k)} K {vs_txt} {_fmt(comp.without_lna_t_comp_k)} K<br>"
                f"<b>T<sub>sys</sub>:</b> {_fmt(comp.with_lna_t_sys_k)} K {vs_txt} {_fmt(comp.without_lna_t_sys_k)} K "
                f"[Δ = {_fmt(comp.delta_tsys_k, signed=True)} K] &nbsp;|&nbsp; "
                f"<b>SNR<sub>out</sub>:</b> {_fmt(comp.with_lna_snr_out_db)} dB {vs_txt} {_fmt(comp.without_lna_snr_out_db)} dB &nbsp;|&nbsp; "
                f"<b>G/T:</b> {_fmt(comp.with_lna_g_over_t_db_k)} {vs_txt} {_fmt(comp.without_lna_g_over_t_db_k)} dB/K"
            )

        # Cascaded Linearity Card
        # Kryvetai an kamia vathmida den exei orismeno IIP3/P1dB gia katharo dashboard.
        lin = result.linearity
        if lin is None:
            self.linearity_card.setVisible(False)
        else:
            self.linearity_card.setVisible(True)
            self.lin_sfdr_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {COLORS['info']};"
            )
            if lin.sfdr_db is not None:
                self.lin_sfdr_lbl.setText(f"SFDR = {_fmt(lin.sfdr_db)} dB")
            elif lin.p1db_in_dbm is not None:
                self.lin_sfdr_lbl.setText(f"P1dB,in = {_fmt(lin.p1db_in_dbm, signed=True)} dBm")
            else:
                self.lin_sfdr_lbl.setText("SFDR = —")
            lim_name = lin.limiting_stage_name or "—"
            iip3_txt = f"{_fmt(lin.iip3_dbm, signed=True)} dBm" if lin.iip3_dbm is not None else "—"
            oip3_txt = f"{_fmt(lin.oip3_dbm, signed=True)} dBm" if lin.oip3_dbm is not None else "—"
            p1in_txt = f"{_fmt(lin.p1db_in_dbm, signed=True)} dBm" if lin.p1db_in_dbm is not None else "—"
            p1out_txt = f"{_fmt(lin.p1db_out_dbm, signed=True)} dBm" if lin.p1db_out_dbm is not None else "—"
            mds_txt = f"{_fmt(lin.mds_dbm, signed=True)} dBm" if lin.mds_dbm is not None else "—"
            marg_txt = (
                f"{_fmt(lin.compression_margin_db, signed=True)} dB"
                if lin.compression_margin_db is not None
                else "—"
            )
            self.lin_details_lbl.setText(
                f"<b>IIP<sub>3</sub>:</b> {iip3_txt} &nbsp;|&nbsp; "
                f"<b>OIP<sub>3</sub>:</b> {oip3_txt} &nbsp;|&nbsp; "
                f"<b>P<sub>1dB,in</sub>:</b> {p1in_txt} &nbsp;|&nbsp; "
                f"<b>P<sub>1dB,out</sub>:</b> {p1out_txt}<br>"
                f"<b>MDS:</b> {mds_txt} &nbsp;|&nbsp; "
                f"<b>{L('1-dB Margin:', 'Περιθώριο 1 dB:')}</b> {marg_txt} &nbsp;|&nbsp; "
                f"<b>{L('Limiting Stage:', 'Περιοριστική Βαθμίδα:')}</b> {lim_name}"
            )

        # Downlink Link Budget Card
        # Emfanizetai mono otan einai energo to Link Budget stin keraia (FSPL, C/N0, Eb/N0, Margin).
        lb = result.link_budget
        if lb is None:
            self.link_budget_card.setVisible(False)
        else:
            self.link_budget_card.setVisible(True)
            m_color = COLORS["ok"] if lb.is_link_closed else COLORS["error"]
            m_tag = L("CLOSED", "ΕΠΙΤΥΧΗΣ") if lb.is_link_closed else L("OPEN / NEGATIVE", "ΑΡΝΗΤΙΚΟ")
            self.lb_margin_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: 700; color: {m_color};"
            )
            self.lb_margin_lbl.setText(
                f"{L('Link Margin:', 'Περιθώριο Ζεύξης:')} {_fmt(lb.link_margin_db, signed=True)} dB ({m_tag})"
            )
            self.lb_details_lbl.setText(
                f"<b>MODCOD:</b> {lb.modcod_name} &nbsp;|&nbsp; "
                f"<b>EIRP:</b> {_fmt(lb.eirp_dbw, signed=True)} dBW &nbsp;|&nbsp; "
                f"<b>FSPL:</b> {_fmt(lb.fspl_db)} dB &nbsp;|&nbsp; "
                f"<b>S<sub>i</sub>:</b> {_fmt(lb.signal_in_dbw, signed=True)} dBW<br>"
                f"<b>C/N<sub>0</sub>:</b> {_fmt(lb.c_n0_db_hz)} dB-Hz &nbsp;|&nbsp; "
                f"<b>E<sub>b</sub>/N<sub>0</sub>:</b> {_fmt(lb.eb_n0_db)} dB "
                f"({L('Req:', 'Απαιτ.:')} {_fmt(lb.required_eb_n0_db)} dB) &nbsp;|&nbsp; "
                f"<b>R<sub>b</sub>:</b> {_fmt(lb.bit_rate_bps / 1e6)} Mbps"
            )

        # Stage-by-Stage Table
        self.stage_table.setRowCount(len(result.stages))
        dominant_bg = QColor(245, 158, 11, 36)
        dominant_fg = QColor(COLORS["dominant_fg"])

        for row, st in enumerate(result.stages):
            freq_txt = format_frequency(st.output_freq_hz) if st.output_freq_hz is not None else "—"
            is_dominant = st.noise_contribution_pct > 50.0
            noise_pct_str = f"★ {st.noise_contribution_pct:.1f}%" if is_dominant else f"{st.noise_contribution_pct:.1f}%"
            type_name = BLOCK_LABELS.get(st.block_type, st.block_type.value)

            gain_txt = _fmt(st.stage_gain_db, signed=True)
            # I apoleia polosis (L_pol) meionei to sima & G/T xoris na mpainei ston Friis thoryvo/gain.
            if st.stage_pol_loss_db > 1e-6:
                gain_txt = f"{gain_txt} (−{_fmt(st.stage_pol_loss_db)} pol)"

            cells = [
                str(st.stage_index),
                st.block_name,
                type_name,
                gain_txt,
                _fmt(st.stage_noise_temp_k),
                _fmt(st.stage_noise_figure_db),
                _fmt(st.cumulative_gain_before_db, signed=True),
                _fmt(st.input_referred_temp_contribution_k),
                noise_pct_str,
                _fmt(st.cumulative_t_comp_k),
                _fmt(st.cumulative_nf_comp_db),
                _fmt(st.signal_power_dbw),
                _fmt(st.noise_power_dbw),
                _fmt(st.snr_db),
                freq_txt,
            ]

            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                # Apothikeuoume to monadiko block_id sto UserRole (oxi to onoma, pou mporei na allaxei)
                # oste to klik se opoiadipote grammi na epilegei ti sosti vathmida ston kamva.
                item.setData(Qt.ItemDataRole.UserRole, st.block_id)

                if col == 0 or col >= 3:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                    if col >= 3:
                        item.setFont(self._mono_font)
                else:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    )

                if col == 3 and st.stage_pol_loss_db > 1e-6:
                    item.setToolTip(
                        L(
                            f"Ohmic gain: {_fmt(st.stage_gain_db, signed=True)} dB (used in Friis cascade & Upstream Gain). "
                            f"Polarization mismatch loss L_pol = {_fmt(st.stage_pol_loss_db)} dB attenuates signal & G/T only.",
                            f"Ωμική απολαβή: {_fmt(st.stage_gain_db, signed=True)} dB (χρησιμοποιείται στη διαδοχή Friis & Προηγ. Απολαβή). "
                            f"Η απώλεια ασυμφωνίας πόλωσης L_pol = {_fmt(st.stage_pol_loss_db)} dB μειώνει μόνο το σήμα & το G/T.",
                        )
                    )

                if col == 2:
                    type_color = BLOCK_COLORS.get(st.block_type, COLORS["text_secondary"])
                    item.setForeground(QColor(type_color))

                if is_dominant:
                    item.setBackground(dominant_bg)
                    if col == 8:
                        bold_font = QFont(self._mono_font)
                        bold_font.setBold(True)
                        item.setFont(bold_font)
                        item.setForeground(dominant_fg)

                self.stage_table.setItem(row, col, item)

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        item = self.stage_table.item(row, 0)
        if item is not None:
            block_id = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(block_id, str) and block_id:
                self.stageRowClicked.emit(block_id)
