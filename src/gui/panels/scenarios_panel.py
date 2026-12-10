"""Interactive Theory Scenarios & Inverse-Problem Solver workspace."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import Qt, Signal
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
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.engine.constants import dbw_to_watts, temp_to_nf_db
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
from src.gui.theme import COLORS, get_mono_font_family


def _fmt(val: float, decimals: int = 2, signed: bool = False) -> str:
    if math.isnan(val):
        return "NaN"
    if math.isinf(val):
        return ("+∞" if signed else "∞") if val > 0 else "-∞"
    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, spec)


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

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.scenario_tabs = QTabWidget()
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_1_tab()),
            "1. Cascaded Stages (T_comp & G1 Sizing)",
        )
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_2_tab()),
            "2. Preamp (LNA) vs. Lossy Line",
        )
        self.scenario_tabs.addTab(
            self._wrap_scroll(self._build_scenario_3_tab()),
            "3. SNR_out & Inverse LNA Gain Sizing",
        )
        root.addWidget(self.scenario_tabs)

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
        left_box = QGroupBox("Cascaded Stages & Target Specification")
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        self.s1_stages_table = QTableWidget(0, 3)
        self.s1_stages_table.setHorizontalHeaderLabels(
            ["Stage Name", "Gain (dB)", "Noise Temp Te (K)"]
        )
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
        self.s1_add_btn = QPushButton("+ Add Stage")
        self.s1_remove_btn = QPushButton("- Remove Stage")
        self.s1_reset_btn = QPushButton("Reset Defaults")
        edit_row.addWidget(self.s1_add_btn)
        edit_row.addWidget(self.s1_remove_btn)
        edit_row.addWidget(self.s1_reset_btn)
        edit_row.addStretch()
        left_layout.addLayout(edit_row)

        target_form = QFormLayout()
        self.s1_target_pct_spin = QDoubleSpinBox()
        self.s1_target_pct_spin.setRange(0.1, 500.0)
        self.s1_target_pct_spin.setDecimals(2)
        self.s1_target_pct_spin.setSingleStep(1.0)
        self.s1_target_pct_spin.setSuffix(" %")
        self.s1_target_pct_spin.setValue(10.0)
        self.s1_target_pct_spin.setToolTip(
            "Maximum allowed downstream noise contribution relative to Stage-1 Te"
        )
        target_form.addRow("Target Downstream Noise Share:", self.s1_target_pct_spin)
        left_layout.addLayout(target_form)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.s1_solve_btn = QPushButton("Solve")
        self.s1_solve_btn.setObjectName("primaryButton")
        self.s1_load_baseline_btn = QPushButton("Load Baseline on Canvas")
        self.s1_load_solved_btn = QPushButton("Load Solved (New G1) on Canvas")
        action_row.addWidget(self.s1_solve_btn)
        action_row.addWidget(self.s1_load_baseline_btn)
        action_row.addWidget(self.s1_load_solved_btn)
        left_layout.addLayout(action_row)

        # Right column: Result summary + step-by-step derivation
        right_box = QGroupBox("Composite Temperature & Inverse G1 Solution")
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        summary_card = QFrame()
        summary_card.setObjectName("elevatedCard")
        s_card_layout = QVBoxLayout(summary_card)
        s_card_layout.setContentsMargins(10, 8, 10, 8)
        self.s1_summary_lbl = QLabel("—")
        self.s1_summary_lbl.setObjectName("monoTelemetry")
        self.s1_summary_lbl.setWordWrap(True)
        self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['text_primary']};")
        s_card_layout.addWidget(self.s1_summary_lbl)
        right_layout.addWidget(summary_card)

        self.s1_steps_text = QPlainTextEdit()
        self.s1_steps_text.setReadOnly(True)
        self.s1_steps_text.setFont(self._mono_font)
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

    # ------------------------------------------------------------------
    # Tab 1: Scenario 2 — Preamp vs Lossy Line
    # ------------------------------------------------------------------

    def _build_scenario_2_tab(self) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Left column: Parameters + quick presets + load triggers
        left_box = QGroupBox("Preamplifier, Lossy Line & Receiver Inputs")
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(8)

        def _make_spin(lo: float, hi: float, val: float, suffix: str, dec: int = 2) -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(0.5 if dec <= 2 else 0.05)
            sp.setSuffix(suffix)
            sp.setValue(val)
            return sp

        self.s2_lna_gain_spin = _make_spin(-20.0, 80.0, 20.0, " dB")
        self.s2_lna_nf_spin = _make_spin(0.0, 40.0, 6.0, " dB", dec=4)
        self.s2_line_loss_spin = _make_spin(0.0, 60.0, 3.0, " dB")
        self.s2_line_temp_spin = _make_spin(0.0, 2000.0, 290.0, " K")
        self.s2_rx_gain_spin = _make_spin(-20.0, 120.0, 60.0, " dB")
        self.s2_rx_nf_spin = _make_spin(0.0, 50.0, 16.0, " dB", dec=4)
        self.s2_ta_spin = _make_spin(0.0, 5000.0, 290.0, " K")

        grid.addWidget(QLabel("LNA Gain:"), 0, 0)
        grid.addWidget(self.s2_lna_gain_spin, 0, 1)
        grid.addWidget(QLabel("LNA NF:"), 0, 2)
        grid.addWidget(self.s2_lna_nf_spin, 0, 3)

        grid.addWidget(QLabel("Line Loss:"), 1, 0)
        grid.addWidget(self.s2_line_loss_spin, 1, 1)
        grid.addWidget(QLabel("Line Temp:"), 1, 2)
        grid.addWidget(self.s2_line_temp_spin, 1, 3)

        grid.addWidget(QLabel("Rx Gain:"), 2, 0)
        grid.addWidget(self.s2_rx_gain_spin, 2, 1)
        grid.addWidget(QLabel("Rx NF:"), 2, 2)
        grid.addWidget(self.s2_rx_nf_spin, 2, 3)

        grid.addWidget(QLabel("Antenna TA:"), 3, 0)
        grid.addWidget(self.s2_ta_spin, 3, 1)
        left_layout.addLayout(grid)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.s2_preset_wp2_btn = QPushButton("Worked Problem 2")
        self.s2_preset_slides_btn = QPushButton("Slides 75–76 (TA=25K)")
        preset_row.addWidget(self.s2_preset_wp2_btn)
        preset_row.addWidget(self.s2_preset_slides_btn)
        preset_row.addStretch()
        left_layout.addLayout(preset_row)

        load_row = QHBoxLayout()
        load_row.setSpacing(6)
        self.s2_solve_btn = QPushButton("Solve Comparison")
        self.s2_solve_btn.setObjectName("primaryButton")
        self.s2_load_before_btn = QPushButton("Load: LNA Before Line")
        self.s2_load_none_btn = QPushButton("Load: No LNA")
        self.s2_load_after_btn = QPushButton("Load: LNA After Line")
        load_row.addWidget(self.s2_solve_btn)
        load_row.addWidget(self.s2_load_before_btn)
        load_row.addWidget(self.s2_load_none_btn)
        load_row.addWidget(self.s2_load_after_btn)
        left_layout.addLayout(load_row)
        left_layout.addStretch()

        # Right column: 3-way comparison table + steps
        right_box = QGroupBox("3-Topology Comparison & Derivation")
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        self.s2_compare_table = QTableWidget(3, 7)
        self.s2_compare_table.setHorizontalHeaderLabels(
            [
                "Configuration",
                "F_comp",
                "NF_comp (dB)",
                "T_comp (K)",
                "T_sys (K)",
                "SNR_out (dB)",
                "G/T (dB/K)",
            ]
        )
        self.s2_compare_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.s2_compare_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.s2_compare_table.setAlternatingRowColors(True)
        self.s2_compare_table.verticalHeader().setVisible(False)
        self.s2_compare_table.setMinimumHeight(112)
        s2_hdr = self.s2_compare_table.horizontalHeader()
        s2_hdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        s2_hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        right_layout.addWidget(self.s2_compare_table)

        self.s2_summary_lbl = QLabel("—")
        self.s2_summary_lbl.setObjectName("monoTelemetry")
        self.s2_summary_lbl.setWordWrap(True)
        self.s2_summary_lbl.setStyleSheet(f"color: {COLORS['accent']};")
        right_layout.addWidget(self.s2_summary_lbl)

        self.s2_steps_text = QPlainTextEdit()
        self.s2_steps_text.setReadOnly(True)
        self.s2_steps_text.setFont(self._mono_font)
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

        left_box = QGroupBox("Link, Feed Line, Receiver & Target ΔSNR")
        left_layout = QVBoxLayout(left_box)
        left_layout.setSpacing(8)

        grid = QGridLayout()
        grid.setSpacing(8)

        def _make_spin(lo: float, hi: float, val: float, suffix: str, dec: int = 2) -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(dec)
            sp.setSingleStep(0.5)
            sp.setSuffix(suffix)
            sp.setValue(val)
            return sp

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

        grid.addWidget(QLabel("Antenna TA:"), 0, 0)
        grid.addWidget(self.s3_ta_spin, 0, 1)
        grid.addWidget(QLabel("Signal Si:"), 0, 2)
        grid.addWidget(self.s3_si_dbw_spin, 0, 3)

        grid.addWidget(QLabel("Bandwidth B:"), 1, 0)
        grid.addWidget(self.s3_bw_mhz_spin, 1, 1)
        grid.addWidget(QLabel("Line Loss:"), 1, 2)
        grid.addWidget(self.s3_line_loss_spin, 1, 3)

        grid.addWidget(QLabel("Line Temp:"), 2, 0)
        grid.addWidget(self.s3_line_temp_spin, 2, 1)
        grid.addWidget(QLabel("Rx Gain:"), 2, 2)
        grid.addWidget(self.s3_rx_gain_spin, 2, 3)

        grid.addWidget(QLabel("Rx NF:"), 3, 0)
        grid.addWidget(self.s3_rx_nf_spin, 3, 1)
        grid.addWidget(QLabel("LNA NF:"), 3, 2)
        grid.addWidget(self.s3_lna_nf_spin, 3, 3)

        grid.addWidget(QLabel("Target ΔSNR:"), 4, 0)
        grid.addWidget(self.s3_target_dsnr_spin, 4, 1)
        left_layout.addLayout(grid)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.s3_solve_btn = QPushButton("Solve LNA Gain")
        self.s3_solve_btn.setObjectName("primaryButton")
        self.s3_load_baseline_btn = QPushButton("Load Baseline (No LNA)")
        self.s3_load_solved_btn = QPushButton("Load Solved Chain on Canvas")
        self.s3_reset_btn = QPushButton("Reset Defaults")
        btn_row.addWidget(self.s3_solve_btn)
        btn_row.addWidget(self.s3_load_baseline_btn)
        btn_row.addWidget(self.s3_load_solved_btn)
        btn_row.addWidget(self.s3_reset_btn)
        left_layout.addLayout(btn_row)
        left_layout.addStretch()

        right_box = QGroupBox("Feasibility & Inverse LNA Gain Solution")
        right_layout = QVBoxLayout(right_box)
        right_layout.setSpacing(8)

        self.s3_status_card = QFrame()
        self.s3_status_card.setObjectName("elevatedCard")
        s3_card_layout = QVBoxLayout(self.s3_status_card)
        s3_card_layout.setContentsMargins(10, 8, 10, 8)
        self.s3_summary_lbl = QLabel("—")
        self.s3_summary_lbl.setObjectName("monoTelemetry")
        self.s3_summary_lbl.setWordWrap(True)
        s3_card_layout.addWidget(self.s3_summary_lbl)
        right_layout.addWidget(self.s3_status_card)

        self.s3_steps_text = QPlainTextEdit()
        self.s3_steps_text.setReadOnly(True)
        self.s3_steps_text.setFont(self._mono_font)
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

    def _on_s1_remove_stage(self) -> None:
        r = self.s1_stages_table.currentRow()
        if r < 0:
            r = self.s1_stages_table.rowCount() - 1
        if self.s1_stages_table.rowCount() > 1 and r >= 0:
            self.s1_stages_table.removeRow(r)

    def _on_s1_reset(self) -> None:
        self._populate_s1_default_rows()
        self.s1_target_pct_spin.setValue(10.0)
        self._solve_scenario_1()

    def _parse_s1_stages(self) -> list[CascadedStageSpec]:
        specs: list[CascadedStageSpec] = []
        for r in range(self.s1_stages_table.rowCount()):
            name_item = self.s1_stages_table.item(r, 0)
            gain_item = self.s1_stages_table.item(r, 1)
            te_item = self.s1_stages_table.item(r, 2)
            name = name_item.text().strip() if name_item else f"Stage {r + 1}"
            if not name:
                name = f"Stage {r + 1}"
            gain_str = gain_item.text().strip() if gain_item else ""
            te_str = te_item.text().strip() if te_item else ""
            try:
                gain_db = float(gain_str)
                te_k = float(te_str)
            except ValueError as exc:
                raise ValueError(
                    f"Row {r + 1} ({name}): Gain and Te must be valid numbers."
                ) from exc
            specs.append(CascadedStageSpec(name=name, gain_db=gain_db, noise_temp_k=te_k))
        return specs

    def _solve_scenario_1(self) -> None:
        try:
            stages = self._parse_s1_stages()
            res = solve_cascaded_stages(
                stages, target_downstream_pct=self.s1_target_pct_spin.value()
            )
        except ValueError as exc:
            self.s1_last_result = None
            self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s1_summary_lbl.setText(f"Input Error: {exc}")
            self.s1_steps_text.setPlainText("")
            self.s1_load_baseline_btn.setEnabled(False)
            self.s1_load_solved_btn.setEnabled(False)
            return

        self.s1_last_result = res
        self._s1_last_stages = stages
        self.s1_load_baseline_btn.setEnabled(bool(stages))
        self.s1_load_solved_btn.setEnabled(res.required_g1_db is not None)

        req_str = (
            f"{res.required_g1_db:.2f} dB ({res.required_g1_linear:.3g} linear) -> New T_comp = {res.new_t_comp_k:.2f} K"
            if res.required_g1_db is not None and res.required_g1_linear is not None and res.new_t_comp_k is not None
            else "N/A (see derivation below)"
        )
        self.s1_summary_lbl.setStyleSheet(f"color: {COLORS['ok']};")
        self.s1_summary_lbl.setText(
            f"T_comp = {res.t_comp_k:.2f} K | F_comp = {res.f_comp_linear:.3f} ({res.nf_comp_db:.2f} dB)\n"
            f"Downstream noise share = {res.downstream_share_of_first_pct:.2f}% of T1\n"
            f"Required G1 (for {res.target_downstream_pct:g}% share): {req_str}"
        )
        self.s1_steps_text.setPlainText("\n".join(res.steps))

    def _load_s1_on_canvas(self, solved: bool) -> None:
        self._solve_scenario_1()
        if self.s1_last_result is None or not self._s1_last_stages:
            return
        override = self.s1_last_result.required_g1_db if solved else None
        title = (
            f"Scenario 1 Solved (G1={override:.2f} dB)"
            if override is not None
            else "Scenario 1 Baseline"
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

    def _solve_scenario_2(self) -> None:
        try:
            res = solve_preamp_lossy_line(**self._s2_kwargs())
        except ValueError as exc:
            self.s2_last_result = None
            self.s2_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s2_summary_lbl.setText(f"Input Error: {exc}")
            self.s2_steps_text.setPlainText("")
            return

        self.s2_last_result = res
        rows = [
            ("LNA Before Line", res.with_lna_before_line, COLORS["ok"]),
            ("Without LNA", res.without_lna, COLORS["warning"]),
            ("LNA After Line", res.with_lna_after_line, COLORS["error"]),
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
            f"LNA Advantage (Before Line vs. No LNA): ΔNF = {_fmt(res.delta_nf_with_vs_without_db, 2, signed=True)} dB | "
            f"ΔT_sys = {_fmt(res.delta_tsys_with_vs_without_k, 2, signed=True)} K | "
            f"ΔSNR = {_fmt(res.delta_snr_with_vs_without_db, 2, signed=True)} dB"
        )
        self.s2_steps_text.setPlainText("\n".join(res.steps))

    def _load_s2_on_canvas(self, placement: str) -> None:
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

    def _solve_scenario_3(self) -> None:
        try:
            res = solve_lna_gain_sizing(**self._s3_kwargs())
        except ValueError as exc:
            self.s3_last_result = None
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: #2A1219; "
                f"border: 1px solid {COLORS['error']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s3_summary_lbl.setText(f"Input Error: {exc}")
            self.s3_steps_text.setPlainText("")
            self.s3_load_baseline_btn.setEnabled(False)
            self.s3_load_solved_btn.setEnabled(False)
            return

        self.s3_last_result = res
        self.s3_load_baseline_btn.setEnabled(True)
        self.s3_load_solved_btn.setEnabled(res.is_feasible)

        if res.is_feasible and res.required_lna_gain_db is not None:
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: #0D221D; "
                f"border: 1px solid {COLORS['ok']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['ok']};")
            self.s3_summary_lbl.setText(
                f"FEASIBLE · Required LNA Gain = {res.required_lna_gain_db:.2f} dB "
                f"({res.required_lna_gain_linear:.3g} linear)\n"
                f"Baseline SNR_out = {_fmt(res.baseline.snr_out_db)} dB → "
                f"Target = {_fmt(res.target_snr_out_db)} dB (+{res.target_delta_snr_db:.2f} dB) | "
                f"Physical Ceiling = +{_fmt(res.max_achievable_delta_snr_db)} dB"
            )
        else:
            self.s3_status_card.setStyleSheet(
                f"QFrame#elevatedCard {{ background-color: #2A1219; "
                f"border: 1px solid {COLORS['error']}; border-radius: 7px; }}"
            )
            self.s3_summary_lbl.setStyleSheet(f"color: {COLORS['error']};")
            self.s3_summary_lbl.setText(
                f"INFEASIBLE TARGET (+{res.target_delta_snr_db:.2f} dB > "
                f"+{_fmt(res.max_achievable_delta_snr_db)} dB ceiling)\n"
                f"{res.infeasibility_reason or ''}"
            )

        self.s3_steps_text.setPlainText("\n".join(res.steps))

    def _load_s3_on_canvas(self, solved: bool) -> None:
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
