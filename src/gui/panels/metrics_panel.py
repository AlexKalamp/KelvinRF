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
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import ChainAnalysisResult
from src.engine.constants import format_frequency
from src.gui.theme import BLOCK_COLORS, BLOCK_LABELS, COLORS, get_mono_font_family


def _fmt(val: float, decimals: int = 2, signed: bool = False) -> str:
    """Format a scalar KPI cleanly, rendering infinities as unicode symbols."""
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
    ) -> None:
        super().__init__(parent)
        self.setObjectName("elevatedCard")
        if tooltip:
            self.setToolTip(tooltip)
        self.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: {COLORS['bg_card']}; "
            f"border: 1px solid {COLORS['border']}; "
            f"border-left: 3px solid {accent}; "
            f"border-radius: 7px; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        self.title_lbl = QLabel(title.upper())
        self.title_lbl.setStyleSheet(
            f"font-size: 10px; font-weight: 700; letter-spacing: 0.6px; "
            f"color: {COLORS['text_secondary']};"
        )
        self.value_lbl = QLabel("—")
        self.value_lbl.setObjectName("monoTelemetry")
        self.value_lbl.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color: {COLORS['text_primary']};"
        )
        self.sub_lbl = QLabel("Waiting for valid chain")
        self.sub_lbl.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)

    def set_values(self, primary: str, subtitle: str, value_color: Optional[str] = None) -> None:
        self.value_lbl.setText(primary)
        color = value_color or COLORS["text_primary"]
        self.value_lbl.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {color};")
        self.sub_lbl.setText(subtitle)


class MetricsPanel(QWidget):
    """Displays real-time RF receiver KPIs, LNA impact, and per-stage Friis breakdown."""

    stageRowClicked = Signal(str)

    _COLUMNS = [
        "#",
        "Stage",
        "Type",
        "Gain (dB)",
        "Te (K)",
        "NF (dB)",
        "G_prev (dB)",
        "ΔT_in (K)",
        "Noise %",
        "Cum. Tcomp (K)",
        "Cum. NF (dB)",
        "P_sig (dBW)",
        "P_noise (dBW)",
        "SNR (dB)",
        "Freq Out",
    ]

    _COLUMN_TOOLTIPS = [
        "Stage index along active signal chain (0 = Rx Antenna)",
        "Block name in the receiver schematic",
        "RF block category (Antenna, Diplexer/OMT, LNA, LNB, BPF, Cable, Mixer, IF Amp)",
        "Stage power gain G_k in dB (negative for passive loss or conversion loss)",
        "Equivalent input noise temperature Te_k (K); for cables Te = (L - 1) * T_phys",
        "Stage Noise Figure NF_k = 10 * log10(1 + Te_k / T0) in dB (T0 = 290 K)",
        "Cumulative upstream power gain prod_{i=1..k-1} G_i before this stage (dB)",
        "Friis input-referred contribution ΔT_in = Te_k / prod_{i=1..k-1} G_i (K)",
        "Percentage share of total receiver composite noise temperature T_comp (%)",
        "Cumulative composite noise temperature T_comp up to this stage (K)",
        "Cumulative composite Noise Figure NF_comp = 10 * log10(1 + T_comp / T0) (dB)",
        "Signal power at stage output: P_sig,k = S_i * prod_{i=1..k} G_i (dBW)",
        "Total thermal noise power at stage output: P_noise,k = k_B * T^(k) * B (dBW)",
        "Signal-to-Noise Ratio at stage output: SNR_k = P_sig,k - P_noise,k (dB)",
        "Carrier or intermediate frequency at stage output (Hz/MHz/GHz)",
    ]

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._mono_font = QFont(get_mono_font_family(), 10)
        self._build_ui()
        self.update_metrics(None)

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
        self.arch_lbl = QLabel("RECEIVER CHAIN METRICS")
        self.arch_lbl.setObjectName("sectionHeader")
        self.summary_strip_lbl = QLabel("No active simulation results.")
        self.summary_strip_lbl.setObjectName("monoTelemetry")
        self.summary_strip_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
        header_row.addWidget(self.arch_lbl)
        header_row.addSpacing(8)
        header_row.addWidget(self.summary_strip_lbl, 1)
        layout.addLayout(header_row)

        # 4x2 KPI Grid
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)

        self.card_tcomp = _KpiCard(
            "Composite Noise Temp (Tcomp)",
            COLORS["accent"],
            "Friis Composite Noise Temperature (K):\n"
            "T_comp = Te1 + Te2/G1 + Te3/(G1*G2) + ...\n"
            "F_comp = 1 + T_comp / T0  (T0 = 290 K)",
        )
        self.card_nfcomp = _KpiCard(
            "Composite Noise Figure (NFcomp)",
            COLORS["info"],
            "Composite Noise Figure (dB):\n"
            "NF_comp = 10 * log10(F_comp)\n"
            "where F_comp = 1 + T_comp / 290 K",
        )
        self.card_tsys = _KpiCard(
            "System Noise Temp (Tsys)",
            COLORS["ok"],
            "System Noise Temperature (K):\n"
            "T_sys = T_A,eff + T_comp\n"
            "Combines effective antenna sky/ground noise and receiver chain noise.",
        )
        self.card_gt = _KpiCard(
            "Figure of Merit (G/T)",
            "#A78BFA",
            "Receiver Figure of Merit (dB/K):\n"
            "G/T = G_rx,eff [dBi] - 10 * log10(T_sys)\n"
            "Higher G/T indicates stronger satellite link sensitivity.",
        )
        self.card_n0 = _KpiCard(
            "Noise Spectral Density (N₀)",
            COLORS["warning"],
            "Output Noise Power Spectral Density (dBW/Hz):\n"
            "N0_out = k_B * T_sys * G_tot  [W/Hz]\n"
            "where k_B = 1.380649e-23 J/K (-228.60 dBW/Hz/K).",
        )
        self.card_noise_pwr = _KpiCard(
            "Total Noise Power (N)",
            COLORS["warning"],
            "Total Output Thermal Noise Power (dBW / dBm):\n"
            "N_out = N0_out * B = k_B * T_sys * B * G_tot",
        )
        self.card_snr = _KpiCard(
            "SNR Out & Degradation (ΔSNR)",
            COLORS["ok"],
            "Output Signal-to-Noise Ratio & Chain Degradation (dB):\n"
            "SNR_in = S_i / (k_B * T_A,eff * B)\n"
            "SNR_out = S_out / N_out  |  ΔSNR = SNR_out - SNR_in",
        )
        self.card_gain = _KpiCard(
            "Net Chain Gain (G/L)",
            "#60A5FA",
            "Net Cascaded Gain / Attenuation (dB):\n"
            "G/L = sum(G_k [dB]) - sum(L_k [dB]) - L_A\n"
            "C/N0 = S_out [dBW] - N0_out [dBW/Hz]",
        )

        cards = [
            self.card_tcomp,
            self.card_nfcomp,
            self.card_tsys,
            self.card_gt,
            self.card_n0,
            self.card_noise_pwr,
            self.card_snr,
            self.card_gain,
        ]
        for idx, card in enumerate(cards):
            kpi_grid.addWidget(card, idx // 4, idx % 4)
        layout.addLayout(kpi_grid)

        # LNA Comparison Card (shown whenever an active LNA is present in chain)
        self.lna_comparison_card = QFrame()
        self.lna_comparison_card.setObjectName("elevatedCard")
        self.lna_comparison_card.setToolTip(
            "Compares the active receiver chain against the same topology with LNA(s) bypassed:\n"
            "ΔSNR_LNA = SNR_out(with LNA) - SNR_out(without LNA) = 10 * log10(T_sys,noLNA / T_sys,LNA)"
        )
        self.lna_comparison_card.setStyleSheet(
            f"QFrame#elevatedCard {{ "
            f"background-color: #0D2229; "
            f"border: 1px solid {COLORS['ok']}; "
            f"border-radius: 8px; }}"
        )
        lna_layout = QVBoxLayout(self.lna_comparison_card)
        lna_layout.setContentsMargins(12, 9, 12, 9)
        lna_layout.setSpacing(6)

        lna_top = QHBoxLayout()
        lna_badge = QLabel("WITH LNA vs. WITHOUT LNA IMPACT")
        lna_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 700; letter-spacing: 0.6px; color: {COLORS['ok']};"
        )
        self.lna_delta_snr_lbl = QLabel("ΔSNR = —")
        self.lna_delta_snr_lbl.setObjectName("monoTelemetry")
        self.lna_delta_snr_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {COLORS['ok']};"
        )
        lna_top.addWidget(lna_badge)
        lna_top.addStretch()
        lna_top.addWidget(self.lna_delta_snr_lbl)
        lna_layout.addLayout(lna_top)

        self.lna_details_lbl = QLabel("")
        self.lna_details_lbl.setObjectName("monoTelemetry")
        self.lna_details_lbl.setWordWrap(True)
        self.lna_details_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px;")
        lna_layout.addWidget(self.lna_details_lbl)
        layout.addWidget(self.lna_comparison_card)

        # Stage-by-Stage Table
        table_header_row = QHBoxLayout()
        table_title = QLabel("STAGE-BY-STAGE FRIIS BREAKDOWN")
        table_title.setObjectName("sectionHeader")
        table_hint = QLabel("Click any row to highlight & inspect that stage • ★ = Dominant noise contributor (>50%)")
        table_hint.setStyleSheet(f"font-size: 11px; color: {COLORS['text_muted']};")
        table_header_row.addWidget(table_title)
        table_header_row.addSpacing(8)
        table_header_row.addWidget(table_hint)
        table_header_row.addStretch()
        layout.addLayout(table_header_row)

        self.stage_table = QTableWidget(0, len(self._COLUMNS))
        self.stage_table.setHorizontalHeaderLabels(self._COLUMNS)
        for col_idx, tip in enumerate(self._COLUMN_TOOLTIPS):
            hdr_item = self.stage_table.horizontalHeaderItem(col_idx)
            if hdr_item is not None:
                hdr_item.setToolTip(tip)
        self.stage_table.setAlternatingRowColors(True)
        self.stage_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stage_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.stage_table.verticalHeader().setVisible(False)
        self.stage_table.setMinimumHeight(180)

        header = self.stage_table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.stage_table.setColumnWidth(1, 130)

        self.stage_table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self.stage_table, 1)

        scroll.setWidget(body)

    def update_metrics(self, result: Optional[ChainAnalysisResult]) -> None:
        """Populate all KPI cards, LNA comparison card, and stage-by-stage table."""
        if result is None:
            self.summary_strip_lbl.setText(
                "Simulation unavailable — resolve errors in the Diagnostics tab."
            )
            self.summary_strip_lbl.setStyleSheet(f"color: {COLORS['warning']};")
            for card in (
                self.card_tcomp,
                self.card_nfcomp,
                self.card_tsys,
                self.card_gt,
                self.card_n0,
                self.card_noise_pwr,
                self.card_snr,
                self.card_gain,
            ):
                card.set_values("—", "No valid chain result")
            self.lna_comparison_card.setVisible(False)
            self.stage_table.setRowCount(0)
            return

        rf_txt = format_frequency(result.rf_freq_hz)
        out_txt = format_frequency(result.final_freq_hz)
        bw_txt = format_frequency(result.bandwidth_hz)
        self.summary_strip_lbl.setStyleSheet(f"color: {COLORS['text_secondary']};")
        self.summary_strip_lbl.setText(
            f"{result.architecture_type} ({result.mixer_count} mixer{'s' if result.mixer_count != 1 else ''}) | "
            f"{rf_txt} → {out_txt} | B = {bw_txt} | {len(result.stages)} stages"
        )

        # Populate 8 KPI cards
        self.card_tcomp.set_values(
            f"{_fmt(result.t_comp_k)} K",
            f"Fcomp = {_fmt(result.f_comp_linear, 4)} (receiver only)",
            COLORS["accent"],
        )
        self.card_nfcomp.set_values(
            f"{_fmt(result.nf_comp_db)} dB",
            "Cascaded Noise Figure (RF → IF)",
            COLORS["info"],
        )
        self.card_tsys.set_values(
            f"{_fmt(result.t_sys_k)} K",
            f"TA = {_fmt(result.antenna_temp_k)} K + Tcomp = {_fmt(result.t_comp_k)} K",
            COLORS["ok"],
        )
        self.card_gt.set_values(
            f"{_fmt(result.g_over_t_db_k)} dB/K",
            f"Ant Gain G = {_fmt(result.antenna_gain_dbi)} dBi",
            "#C4B5FD",
        )
        self.card_n0.set_values(
            f"{_fmt(result.n0_output_dbw_per_hz)} dBW/Hz",
            f"In: {_fmt(result.n0_input_dbw_per_hz)} dBW/Hz ({result.n0_output_w_per_hz:.2e} W/Hz)",
            COLORS["warning"],
        )
        self.card_noise_pwr.set_values(
            f"{_fmt(result.noise_out_dbw)} dBW",
            f"In: {_fmt(result.noise_in_dbw)} dBW | {result.noise_out_dbm:.2f} dBm",
            COLORS["warning"],
        )
        snr_color = COLORS["ok"] if result.snr_out_db >= 10.0 else COLORS["warning"]
        self.card_snr.set_values(
            f"{_fmt(result.snr_out_db)} dB",
            f"SNRin = {_fmt(result.snr_in_db)} dB | ΔSNR = {_fmt(result.delta_snr_chain_db, signed=True)} dB",
            snr_color,
        )
        gain_color = COLORS["ok"] if result.total_gain_db >= 0.0 else COLORS["warning"]
        self.card_gain.set_values(
            f"{_fmt(result.total_gain_db, signed=True)} dB",
            f"Sout = {_fmt(result.signal_out_dbw)} dBW ({_fmt(result.signal_out_dbm)} dBm)",
            gain_color,
        )

        # LNA Comparison Banner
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
                f"SNR Gain with LNA: {_fmt(comp.delta_snr_lna_db, signed=True)} dB"
            )
            self.lna_details_lbl.setText(
                f"NFcomp: {_fmt(comp.with_lna_nf_comp_db)} dB (with LNA) vs "
                f"{_fmt(comp.without_lna_nf_comp_db)} dB (no LNA) [Δ = {_fmt(comp.delta_nf_db, signed=True)} dB]  |  "
                f"Tcomp: {_fmt(comp.with_lna_t_comp_k)} K vs {_fmt(comp.without_lna_t_comp_k)} K\n"
                f"Tsys: {_fmt(comp.with_lna_t_sys_k)} K vs {_fmt(comp.without_lna_t_sys_k)} K "
                f"[Δ = {_fmt(comp.delta_tsys_k, signed=True)} K]  |  "
                f"SNRout: {_fmt(comp.with_lna_snr_out_db)} dB vs {_fmt(comp.without_lna_snr_out_db)} dB  |  "
                f"G/T: {_fmt(comp.with_lna_g_over_t_db_k)} vs {_fmt(comp.without_lna_g_over_t_db_k)} dB/K"
            )

        # Stage-by-Stage Table
        self.stage_table.setRowCount(len(result.stages))
        dominant_bg = QColor(245, 158, 11, 36)
        dominant_fg = QColor("#FBBF24")

        for row, st in enumerate(result.stages):
            freq_txt = format_frequency(st.output_freq_hz) if st.output_freq_hz is not None else "—"
            is_dominant = st.noise_contribution_pct > 50.0
            noise_pct_str = f"★ {st.noise_contribution_pct:.1f}%" if is_dominant else f"{st.noise_contribution_pct:.1f}%"
            type_name = BLOCK_LABELS.get(st.block_type, st.block_type.value)

            cells = [
                str(st.stage_index),
                st.block_name,
                type_name,
                _fmt(st.stage_gain_db, signed=True),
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
