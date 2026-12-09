"""Main application window for the Satellite Receiver Noise & Link Margin Simulator."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import ChainAnalysisResult, analyze_topology
from src.engine.constants import format_frequency
from src.engine.models import (
    ActiveStageBlock,
    BlockType,
    CableBlock,
    LocalOscillatorBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.presets import get_preset, list_presets
from src.engine.validator import Severity, ValidationReport, validate_topology
from src.gui.canvas.scene import ReceiverCanvasScene
from src.gui.canvas.view import ReceiverCanvasView
from src.gui.panels.palette_panel import PalettePanel
from src.gui.theme import COLORS, get_mono_font_family


class MainWindow(QMainWindow):
    """Primary workbench window coordinating canvas, palette, and live analysis."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Satellite — Receiver Noise & Link Margin Workbench")
        self.resize(1420, 880)

        self.last_analysis: Optional[ChainAnalysisResult] = None
        self.last_report: Optional[ValidationReport] = None
        self._selected_block_id: Optional[str] = None
        self._syncing_preset_combo = False

        self.scene = ReceiverCanvasScene(self)
        self.view = ReceiverCanvasView(self.scene, self)

        self._build_toolbar()
        self._build_workspace()
        self._build_statusbar()
        self._connect_signals()

        # Default startup architecture
        self.load_preset("single_conv_with_lna")

    def _build_toolbar(self) -> None:
        tb = QToolBar("Workbench Controls")
        tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        lbl_preset = QLabel("Preset:")
        lbl_preset.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-weight: 600; margin-right: 4px;"
        )
        tb.addWidget(lbl_preset)

        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(250)
        for info in list_presets():
            self.preset_combo.addItem(f"[{info.category}] {info.name}", userData=info.id)
        tb.addWidget(self.preset_combo)

        tb.addSeparator()

        self.act_new = QAction("New Empty", self)
        self.act_new.setToolTip("Clear the canvas to build a custom topology from scratch")
        tb.addAction(self.act_new)

        self.act_auto_layout = QAction("Auto-Layout", self)
        self.act_auto_layout.setToolTip("Arrange signal chain left-to-right and align LOs")
        tb.addAction(self.act_auto_layout)

        tb.addSeparator()

        self.act_move_left = QAction("Move Left", self)
        self.act_move_left.setToolTip("Swap selected stage upstream (left) in the chain")
        tb.addAction(self.act_move_left)

        self.act_move_right = QAction("Move Right", self)
        self.act_move_right.setToolTip("Swap selected stage downstream (right) in the chain")
        tb.addAction(self.act_move_right)

        self.act_toggle_bypass = QAction("Bypass / Enable", self)
        self.act_toggle_bypass.setToolTip("Toggle bypass state for the selected block")
        tb.addAction(self.act_toggle_bypass)

        self.act_delete = QAction("Delete", self)
        self.act_delete.setToolTip("Delete selected blocks or wires (Del / Backspace)")
        tb.addAction(self.act_delete)

        tb.addSeparator()

        self.act_fit = QAction("Fit View", self)
        self.act_zoom_out = QAction("Zoom -", self)
        self.act_zoom_in = QAction("Zoom +", self)
        tb.addAction(self.act_fit)
        tb.addAction(self.act_zoom_out)
        tb.addAction(self.act_zoom_in)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)

        self.status_badge = QLabel("Ready")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setMinimumWidth(210)
        tb.addWidget(self.status_badge)

    def _build_workspace(self) -> None:
        self.outer_splitter = QSplitter(Qt.Orientation.Vertical)

        # Upper 3-column splitter: Palette | Canvas | Right Inspector Slot
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)

        self.palette_panel = PalettePanel()
        self.palette_panel.setMinimumWidth(220)
        self.palette_panel.setMaximumWidth(310)

        # Center canvas container with subtle hint banner
        center_container = QFrame()
        center_container.setObjectName("panelSurface")
        center_layout = QVBoxLayout(center_container)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(0)

        hint_bar = QFrame()
        hint_bar.setStyleSheet(
            f"background-color: {COLORS['bg_card_alt']}; border-bottom: 1px solid {COLORS['border']};"
        )
        hint_layout = QHBoxLayout(hint_bar)
        hint_layout.setContentsMargins(12, 6, 12, 6)
        hint_lbl = QLabel(
            "Drag RF blocks onto the canvas · Drag between ports to wire · "
            "Drop a block onto a wire to insert inline · Scroll to zoom, Space+Drag to pan"
        )
        hint_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        hint_layout.addWidget(hint_lbl)
        center_layout.addWidget(hint_bar)
        center_layout.addWidget(self.view, stretch=1)

        # Right panel slot (Stage 3 live snapshot summary; Stage 4 drops InspectorPanel here)
        self.right_panel_container = QFrame()
        self.right_panel_container.setObjectName("panelSurface")
        self.right_panel_container.setMinimumWidth(260)
        self.right_panel_container.setMaximumWidth(400)
        self._build_right_placeholder(self.right_panel_container)

        self.main_splitter.addWidget(self.palette_panel)
        self.main_splitter.addWidget(center_container)
        self.main_splitter.addWidget(self.right_panel_container)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([255, 860, 300])

        # Bottom collapsible tab workspace (Stage 4 & Stage 5 populate these tabs)
        self.bottom_tabs = QTabWidget()
        self._build_bottom_placeholders()

        self.outer_splitter.addWidget(self.main_splitter)
        self.outer_splitter.addWidget(self.bottom_tabs)
        self.outer_splitter.setStretchFactor(0, 3)
        self.outer_splitter.setStretchFactor(1, 1)
        self.outer_splitter.setSizes([610, 230])

        self.setCentralWidget(self.outer_splitter)

    def _build_right_placeholder(self, container: QFrame) -> None:
        layout = QVBoxLayout(container)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        hdr = QLabel("SELECTION & LIVE SNAPSHOT")
        hdr.setObjectName("sectionHeader")
        layout.addWidget(hdr)

        self._selection_card = QFrame()
        self._selection_card.setObjectName("elevatedCard")
        sel_layout = QVBoxLayout(self._selection_card)
        sel_layout.setContentsMargins(12, 10, 12, 10)
        sel_layout.setSpacing(4)
        self._lbl_selected_title = QLabel("No block selected")
        self._lbl_selected_title.setStyleSheet("font-weight: 600; font-size: 13px;")
        self._lbl_selected_details = QLabel(
            "Click any block on the canvas to inspect its parameters.\n"
            "(Full interactive parameter editor arrives in Stage 4.)"
        )
        self._lbl_selected_details.setWordWrap(True)
        self._lbl_selected_details.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 12px;"
        )
        sel_layout.addWidget(self._lbl_selected_title)
        sel_layout.addWidget(self._lbl_selected_details)
        layout.addWidget(self._selection_card)

        sys_hdr = QLabel("SYSTEM TELEMETRY")
        sys_hdr.setObjectName("sectionHeader")
        layout.addWidget(sys_hdr)

        self._snapshot_card = QFrame()
        self._snapshot_card.setObjectName("elevatedCard")
        snap_layout = QVBoxLayout(self._snapshot_card)
        snap_layout.setContentsMargins(12, 10, 12, 10)
        self._lbl_system_snapshot = QLabel("Waiting for valid chain...")
        self._lbl_system_snapshot.setWordWrap(True)
        self._lbl_system_snapshot.setObjectName("monoTelemetry")
        self._lbl_system_snapshot.setStyleSheet(
            f"font-family: '{get_mono_font_family()}'; font-size: 12px; color: {COLORS['text_primary']};"
        )
        snap_layout.addWidget(self._lbl_system_snapshot)
        layout.addWidget(self._snapshot_card)

        layout.addStretch(1)

    def _build_bottom_placeholders(self) -> None:
        # Tab 0: Metrics & KPIs
        metrics_scroll = QScrollArea()
        metrics_scroll.setWidgetResizable(True)
        metrics_body = QWidget()
        m_layout = QVBoxLayout(metrics_body)
        m_layout.setContentsMargins(14, 12, 14, 12)
        self._lbl_bottom_metrics = QLabel("Metrics will appear here.")
        self._lbl_bottom_metrics.setWordWrap(True)
        self._lbl_bottom_metrics.setStyleSheet(
            f"font-family: '{get_mono_font_family()}'; font-size: 12px; color: {COLORS['text_primary']};"
        )
        m_layout.addWidget(self._lbl_bottom_metrics)
        m_layout.addStretch(1)
        metrics_scroll.setWidget(metrics_body)
        self.bottom_tabs.addTab(metrics_scroll, "Metrics & KPIs")

        # Tab 1: Diagnostics
        diag_scroll = QScrollArea()
        diag_scroll.setWidgetResizable(True)
        diag_body = QWidget()
        d_layout = QVBoxLayout(diag_body)
        d_layout.setContentsMargins(14, 12, 14, 12)
        self._lbl_bottom_diagnostics = QLabel("No diagnostics yet.")
        self._lbl_bottom_diagnostics.setWordWrap(True)
        self._lbl_bottom_diagnostics.setStyleSheet(
            f"font-size: 12px; color: {COLORS['text_primary']};"
        )
        d_layout.addWidget(self._lbl_bottom_diagnostics)
        d_layout.addStretch(1)
        diag_scroll.setWidget(diag_body)
        self.bottom_tabs.addTab(diag_scroll, "Diagnostics")

        # Tab 2: Charts (Stage 5 slot)
        charts_tab = QWidget()
        c_layout = QVBoxLayout(charts_tab)
        c_layout.setContentsMargins(14, 14, 14, 14)
        c_lbl = QLabel(
            "Embedded Matplotlib noise contribution, SNR cascade, and LNA gain-sweep charts "
            "will appear in this tab in Stage 5."
        )
        c_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        c_layout.addWidget(c_lbl)
        c_layout.addStretch(1)
        self.bottom_tabs.addTab(charts_tab, "Charts")

        # Tab 3: Theory Scenarios (Stage 5 slot)
        scenarios_tab = QWidget()
        s_layout = QVBoxLayout(scenarios_tab)
        s_layout.setContentsMargins(14, 14, 14, 14)
        s_lbl = QLabel(
            "Interactive Theory & Inverse-Problem Solver workspace (Cascaded Stages, "
            "Preamp vs. Lossy Line, and LNA Gain Sizing) will appear in this tab in Stage 5."
        )
        s_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 12px;")
        s_layout.addWidget(s_lbl)
        s_layout.addStretch(1)
        self.bottom_tabs.addTab(scenarios_tab, "Theory Scenarios")

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        sb.showMessage("Ready")

    def _connect_signals(self) -> None:
        self.preset_combo.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.palette_panel.presetRequested.connect(self.load_preset)
        self.palette_panel.blockQuickAddRequested.connect(self._on_quick_add_block)

        self.act_new.triggered.connect(self.new_empty_topology)
        self.act_auto_layout.triggered.connect(self._on_auto_layout)
        self.act_move_left.triggered.connect(lambda: self._reorder_selected(-1))
        self.act_move_right.triggered.connect(lambda: self._reorder_selected(1))
        self.act_toggle_bypass.triggered.connect(self._toggle_selected_bypass)
        self.act_delete.triggered.connect(self.scene.delete_selected)
        self.act_fit.triggered.connect(self.view.fit_to_contents)
        self.act_zoom_in.triggered.connect(self.view.zoom_in)
        self.act_zoom_out.triggered.connect(self.view.zoom_out)

        self.scene.topologyChanged.connect(self._recompute_and_refresh)
        self.scene.blockSelected.connect(self._on_block_selected)

    def load_preset(self, preset_id: str) -> None:
        """Load a built-in preset topology onto the canvas and fit the view."""
        topo = get_preset(preset_id)
        self._syncing_preset_combo = True
        try:
            idx = self.preset_combo.findData(preset_id)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
        finally:
            self._syncing_preset_combo = False

        self.scene.load_topology(topo)
        self.view.fit_to_contents()
        self.statusBar().showMessage(f"Loaded preset: {topo.name}", 4000)

    def new_empty_topology(self) -> None:
        """Clear the canvas with a fresh empty ReceiverTopology."""
        self.scene.load_topology(ReceiverTopology(name="Custom Receiver"))
        self.view.reset_zoom()
        self.statusBar().showMessage("Created empty receiver topology", 3000)

    def _on_preset_combo_changed(self, index: int) -> None:
        if self._syncing_preset_combo or index < 0:
            return
        preset_id = self.preset_combo.itemData(index)
        if isinstance(preset_id, str):
            self.load_preset(preset_id)

    def _on_quick_add_block(self, block_type: BlockType) -> None:
        """Append a block cleanly via double-click from the left palette."""
        chain = self.scene.topology.ordered_signal_chain(include_disabled=True)
        if block_type == BlockType.LOCAL_OSCILLATOR:
            # Place below the first Mixer missing an LO if present
            target_x, target_y = 320.0, 360.0
            for blk in chain:
                if blk.block_type == BlockType.MIXER and (
                    self.scene.topology.get_connected_lo(blk.id, include_disabled=True) is None
                ):
                    target_x = blk.position[0] + 14.0
                    target_y = blk.position[1] + 160.0
                    break
            self.scene.add_new_block(block_type, QPointF(target_x, target_y), auto_insert_on_wire=True)
            return

        if chain:
            last = chain[-1]
            new_pos = QPointF(last.position[0] + 220.0, last.position[1])
            created = self.scene.add_new_block(block_type, new_pos, auto_insert_on_wire=False)
            # Wire onto tail of chain automatically when appending a stage block
            if block_type != BlockType.RX_ANTENNA:
                src_item = self.scene.block_items.get(last.id)
                dst_item = self.scene.block_items.get(created.id)
                if src_item is not None and dst_item is not None:
                    from src.gui.canvas.block_item import PortRole

                    src_p = src_item.ports.get(PortRole.SIGNAL_OUT)
                    dst_p = dst_item.ports.get(PortRole.SIGNAL_IN)
                    if src_p is not None and dst_p is not None:
                        self.scene.connect_ports(src_p, dst_p)
        else:
            self.scene.add_new_block(block_type, QPointF(80.0, 200.0), auto_insert_on_wire=False)

    def _on_auto_layout(self) -> None:
        self.scene.auto_layout()
        self.view.fit_to_contents()

    def _on_block_selected(self, block_id: Optional[str]) -> None:
        self._selected_block_id = block_id
        self._update_toolbar_actions()
        self._update_selection_card()

    def _reorder_selected(self, direction: int) -> None:
        if self._selected_block_id is not None:
            self.scene.reorder_block(self._selected_block_id, direction)

    def _toggle_selected_bypass(self) -> None:
        if self._selected_block_id is not None:
            self.scene.toggle_block_enabled(self._selected_block_id)

    def _update_toolbar_actions(self) -> None:
        has_sel = self._selected_block_id is not None
        block = (
            self.scene.topology.get_block(self._selected_block_id)
            if self._selected_block_id is not None
            else None
        )
        can_reorder = block is not None and not isinstance(
            block, (RxAntennaBlock, LocalOscillatorBlock)
        )
        self.act_move_left.setEnabled(can_reorder)
        self.act_move_right.setEnabled(can_reorder)
        self.act_toggle_bypass.setEnabled(has_sel)

    def _update_selection_card(self) -> None:
        if self._selected_block_id is None:
            self._lbl_selected_title.setText("No block selected")
            self._lbl_selected_details.setText(
                "Click any block on the canvas to inspect its parameters.\n"
                "(Full interactive parameter editor arrives in Stage 4.)"
            )
            return

        blk: Optional[ReceiverBlock] = self.scene.topology.get_block(self._selected_block_id)
        if blk is None:
            return

        state = "Enabled" if blk.enabled else "BYPASSED"
        self._lbl_selected_title.setText(f"{blk.name}  [{state}]")

        lines = [f"Type: {blk.block_type.value}"]
        if isinstance(blk, RxAntennaBlock):
            lines.extend(
                [
                    f"TA: {blk.noise_temp_k:g} K",
                    f"Grx: {blk.gain_dbi:g} dBi",
                    f"Si: {blk.signal_power_dbw:g} dBW ({blk.signal_power_dbm:g} dBm)",
                    f"RF Freq: {format_frequency(blk.rf_freq_hz)}",
                    f"Bandwidth: {format_frequency(blk.bandwidth_hz)}",
                ]
            )
        elif isinstance(blk, CableBlock):
            lines.extend(
                [
                    f"Loss: {blk.loss_db:g} dB",
                    f"Physical Temp: {blk.physical_temp_k:g} K",
                ]
            )
        elif isinstance(blk, LocalOscillatorBlock):
            lines.append(f"LO Freq: {format_frequency(blk.lo_freq_hz)}")
        elif isinstance(blk, ActiveStageBlock):
            lines.append(f"Gain: {blk.gain_db:+g} dB")
            try:
                lines.append(f"NF: {blk.get_noise_figure_db():.2f} dB")
                lines.append(f"Te: {blk.get_noise_temp_k():.2f} K")
            except ValueError:
                lines.append("Noise: Non-physical / Invalid")

        self._lbl_selected_details.setText("\n".join(lines))

    def _recompute_and_refresh(self) -> None:
        report = validate_topology(self.scene.topology)
        analysis: Optional[ChainAnalysisResult] = None
        if report.can_simulate:
            try:
                analysis = analyze_topology(self.scene.topology)
            except ValueError:
                analysis = None

        self.last_report = report
        self.last_analysis = analysis

        self.scene.refresh_visuals(analysis, report)
        self._update_status_badge(report, analysis)
        self._update_selection_card()
        self._update_snapshot_and_bottom_tabs(report, analysis)
        self._update_toolbar_actions()

    def _update_status_badge(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        arch = analysis.architecture_type if analysis is not None else "No Simulation"
        err_n = len(report.errors)
        warn_n = len(report.warnings)

        if err_n > 0:
            text = f"{err_n} Error(s) · {arch}"
            fg, bg, bd = "#FCA5A5", "#3B1820", COLORS["error"]
        elif warn_n > 0:
            text = f"{warn_n} Warning(s) · {arch}"
            fg, bg, bd = "#FCD34D", "#3B2B14", COLORS["warning"]
        else:
            text = f"Valid · {arch}"
            fg, bg, bd = "#6EE7B7", "#113227", COLORS["ok"]

        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(
            f"color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
            "border-radius: 12px; padding: 4px 12px; font-size: 11px; font-weight: 600;"
        )

    def _update_snapshot_and_bottom_tabs(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        if analysis is None:
            self._lbl_system_snapshot.setText(
                "Simulation blocked due to structural or non-physical input errors.\n"
                "Check the Diagnostics tab for details."
            )
            self._lbl_bottom_metrics.setText(
                "Simulation unavailable until blocking errors are resolved."
            )
        else:
            snap_lines = [
                f"Arch     : {analysis.architecture_type}",
                f"T_comp   : {analysis.t_comp_k:.2f} K",
                f"F_comp   : {analysis.f_comp_linear:.3f} ({analysis.nf_comp_db:.2f} dB)",
                f"T_sys    : {analysis.t_sys_k:.2f} K",
                f"G / T    : {analysis.g_over_t_db_k:.2f} dB/K",
                f"Gain (G/L): {analysis.total_gain_db:+.2f} dB",
                f"SNR_in   : {analysis.snr_in_db:.2f} dB",
                f"SNR_out  : {analysis.snr_out_db:.2f} dB",
                f"ΔSNR     : {analysis.delta_snr_chain_db:+.2f} dB",
                f"C / N0   : {analysis.c_n0_out_db_hz:.2f} dB-Hz",
                f"Final f  : {format_frequency(analysis.final_freq_hz)}",
            ]
            if analysis.lna_comparison is not None:
                snap_lines.append(
                    f"LNA ΔSNR : {analysis.lna_comparison.delta_snr_lna_db:+.2f} dB"
                )
            self._lbl_system_snapshot.setText("\n".join(snap_lines))

            stage_rows = [
                f"Stage {s.stage_index}: {s.block_name:<18} | G={s.stage_gain_db:+6.2f} dB | "
                f"Te={s.stage_noise_temp_k:7.2f} K | ΔT_in={s.input_referred_temp_contribution_k:7.2f} K "
                f"({s.noise_contribution_pct:5.1f}%) | Out={format_frequency(s.output_freq_hz)}"
                for s in analysis.stages
            ]
            self._lbl_bottom_metrics.setText(
                f"System: T_sys = {analysis.t_sys_k:.2f} K | NF_comp = {analysis.nf_comp_db:.2f} dB | "
                f"SNR_out = {analysis.snr_out_db:.2f} dB | G/T = {analysis.g_over_t_db_k:.2f} dB/K\n\n"
                + "\n".join(stage_rows)
            )

        if not report.issues:
            self._lbl_bottom_diagnostics.setText(
                "All topology, parametric, and RF placement checks passed with 0 issues."
            )
            self.bottom_tabs.setTabText(1, "Diagnostics (0)")
        else:
            diag_lines = [
                f"[{i.severity.value.upper()}] {i.title} ({i.code}): {i.message}"
                for i in report.issues
            ]
            self._lbl_bottom_diagnostics.setText("\n\n".join(diag_lines))
            self.bottom_tabs.setTabText(1, f"Diagnostics ({len(report.issues)})")
