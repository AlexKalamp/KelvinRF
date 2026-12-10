"""Main application window for the Satellite Receiver Noise & Link Margin Simulator."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src.engine.calculator import ChainAnalysisResult, StageMetrics, analyze_topology
from src.engine.models import (
    BlockType,
    LocalOscillatorBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.presets import get_preset, list_presets
from src.engine.serialization import export_analysis_csv, load_topology_json, save_topology_json
from src.engine.validator import ValidationReport, validate_topology
from src.gui.canvas.scene import ReceiverCanvasScene
from src.gui.canvas.view import ReceiverCanvasView
from src.gui.panels.charts_panel import ChartsPanel
from src.gui.panels.diagnostics_panel import DiagnosticsPanel
from src.gui.panels.inspector_panel import InspectorPanel
from src.gui.panels.metrics_panel import MetricsPanel
from src.gui.panels.palette_panel import PalettePanel
from src.gui.panels.scenarios_panel import ScenariosPanel
from src.gui.theme import COLORS


class MainWindow(QMainWindow):
    """Primary workbench window coordinating canvas, palette, and live analysis."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Satellite — Receiver Noise & Link Margin Workbench")
        self.resize(1420, 880)

        self.last_analysis: Optional[ChainAnalysisResult] = None
        self.last_report: Optional[ValidationReport] = None
        self._selected_block_id: Optional[str] = None
        self._current_file_path: Optional[Path] = None
        self._syncing_preset_combo = False

        self.scene = ReceiverCanvasScene(self)
        self.view = ReceiverCanvasView(self.scene, self)

        self._build_toolbar()
        self._build_workspace()
        self._build_menubar()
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
        self.act_new.setShortcut(QKeySequence.StandardKey.New)
        self.act_new.setToolTip("Clear the canvas to build a custom topology from scratch (Ctrl+N)")
        tb.addAction(self.act_new)

        self.act_open = QAction("Open", self)
        self.act_open.setShortcut(QKeySequence.StandardKey.Open)
        self.act_open.setToolTip("Open a saved receiver topology JSON project (Ctrl+O)")
        tb.addAction(self.act_open)

        self.act_save = QAction("Save", self)
        self.act_save.setShortcut(QKeySequence.StandardKey.Save)
        self.act_save.setToolTip("Save current receiver topology to JSON (Ctrl+S)")
        tb.addAction(self.act_save)

        self.act_export_csv = QAction("Export CSV", self)
        self.act_export_csv.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.act_export_csv.setToolTip("Export KPI summary and stage-by-stage breakdown to CSV (Ctrl+Shift+E)")
        tb.addAction(self.act_export_csv)

        tb.addSeparator()

        self.act_auto_layout = QAction("Auto-Layout", self)
        self.act_auto_layout.setShortcut(QKeySequence("Ctrl+L"))
        self.act_auto_layout.setToolTip("Arrange signal chain left-to-right and align LOs (Ctrl+L)")
        tb.addAction(self.act_auto_layout)

        tb.addSeparator()

        self.act_move_left = QAction("Move Left", self)
        self.act_move_left.setShortcut(QKeySequence("Alt+Left"))
        self.act_move_left.setToolTip("Swap selected stage upstream / left in the chain (Alt+Left)")
        tb.addAction(self.act_move_left)

        self.act_move_right = QAction("Move Right", self)
        self.act_move_right.setShortcut(QKeySequence("Alt+Right"))
        self.act_move_right.setToolTip("Swap selected stage downstream / right in the chain (Alt+Right)")
        tb.addAction(self.act_move_right)

        self.act_toggle_bypass = QAction("Bypass / Enable", self)
        self.act_toggle_bypass.setShortcut(QKeySequence("Ctrl+B"))
        self.act_toggle_bypass.setToolTip("Toggle bypass state for the selected block (Ctrl+B)")
        tb.addAction(self.act_toggle_bypass)

        self.act_delete = QAction("Delete", self)
        self.act_delete.setToolTip("Delete selected blocks or wires (Del / Backspace on canvas)")
        tb.addAction(self.act_delete)

        tb.addSeparator()

        self.act_fit = QAction("Fit View", self)
        self.act_fit.setShortcut(QKeySequence("Ctrl+0"))
        self.act_fit.setToolTip("Fit full topology to viewport (Ctrl+0)")
        self.act_zoom_out = QAction("Zoom -", self)
        self.act_zoom_out.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self.act_zoom_in = QAction("Zoom +", self)
        self.act_zoom_in.setShortcut(QKeySequence.StandardKey.ZoomIn)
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

        # Right parameter inspector panel
        self.inspector_panel = InspectorPanel(self)

        self.main_splitter.addWidget(self.palette_panel)
        self.main_splitter.addWidget(center_container)
        self.main_splitter.addWidget(self.inspector_panel)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([245, 845, 330])

        # Bottom collapsible tab workspace (Stage 4 populates Tabs 0-1; Stage 5 Tabs 2-3)
        self.bottom_tabs = QTabWidget()
        self._build_bottom_tabs()

        self.outer_splitter.addWidget(self.main_splitter)
        self.outer_splitter.addWidget(self.bottom_tabs)
        self.outer_splitter.setStretchFactor(0, 3)
        self.outer_splitter.setStretchFactor(1, 1)
        self.outer_splitter.setSizes([560, 280])

        self.setCentralWidget(self.outer_splitter)

    def _build_bottom_tabs(self) -> None:
        # Tab 0: Metrics & KPIs
        self.metrics_panel = MetricsPanel(self)
        self.bottom_tabs.addTab(self.metrics_panel, "Metrics & KPIs")

        # Tab 1: Diagnostics
        self.diagnostics_panel = DiagnosticsPanel(self)
        self.bottom_tabs.addTab(self.diagnostics_panel, "Diagnostics")

        # Tab 2: Charts
        self.charts_panel = ChartsPanel(self)
        self.bottom_tabs.addTab(self.charts_panel, "Charts")

        # Tab 3: Theory Scenarios
        self.scenarios_panel = ScenariosPanel(self)
        self.bottom_tabs.addTab(self.scenarios_panel, "Theory Scenarios")

    def _build_menubar(self) -> None:
        mb = self.menuBar()

        # File menu
        self.file_menu = mb.addMenu("&File")
        self.act_new.setText("&New Empty Topology")
        self.act_new.setIconText("New Empty")
        self.act_open.setText("&Open Project (JSON)...")
        self.act_open.setIconText("Open")
        self.act_save.setText("&Save Project (JSON)")
        self.act_save.setIconText("Save")

        self.act_save_as = QAction("Save Project &As...", self)
        self.act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)

        self.act_export_csv.setText("&Export Metrics && Stages (CSV)...")
        self.act_export_csv.setIconText("Export CSV")

        self.act_export_png = QAction("Export Active Chart (&PNG)...", self)
        self.act_export_png.setShortcut(QKeySequence("Ctrl+Shift+P"))

        self.act_quit = QAction("E&xit", self)
        self.act_quit.setShortcut(QKeySequence.StandardKey.Quit)

        self.file_menu.addAction(self.act_new)
        self.file_menu.addAction(self.act_open)
        self.file_menu.addAction(self.act_save)
        self.file_menu.addAction(self.act_save_as)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.act_export_csv)
        self.file_menu.addAction(self.act_export_png)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.act_quit)

        # Edit menu
        self.edit_menu = mb.addMenu("&Edit")
        self.edit_menu.addAction(self.act_move_left)
        self.edit_menu.addAction(self.act_move_right)
        self.edit_menu.addAction(self.act_toggle_bypass)
        self.edit_menu.addAction(self.act_delete)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.act_auto_layout)

        # View menu
        self.view_menu = mb.addMenu("&View")
        self.view_menu.addAction(self.act_fit)
        self.view_menu.addAction(self.act_zoom_in)
        self.view_menu.addAction(self.act_zoom_out)
        self.view_menu.addSeparator()

        self.act_tab_metrics = QAction("Metrics && KPIs Tab", self)
        self.act_tab_metrics.setShortcut(QKeySequence("Ctrl+1"))
        self.act_tab_diagnostics = QAction("Diagnostics Tab", self)
        self.act_tab_diagnostics.setShortcut(QKeySequence("Ctrl+2"))
        self.act_tab_charts = QAction("Charts Tab", self)
        self.act_tab_charts.setShortcut(QKeySequence("Ctrl+3"))
        self.act_tab_scenarios = QAction("Theory Scenarios Tab", self)
        self.act_tab_scenarios.setShortcut(QKeySequence("Ctrl+4"))

        self.view_menu.addAction(self.act_tab_metrics)
        self.view_menu.addAction(self.act_tab_diagnostics)
        self.view_menu.addAction(self.act_tab_charts)
        self.view_menu.addAction(self.act_tab_scenarios)

        # Presets menu grouped by category
        self.presets_menu = mb.addMenu("&Presets")
        cat_menus: dict[str, QMenu] = {}
        for info in list_presets():
            sub = cat_menus.get(info.category)
            if sub is None:
                sub = self.presets_menu.addMenu(info.category)
                cat_menus[info.category] = sub
            act = QAction(info.name, self)
            act.setToolTip(info.description)
            act.triggered.connect(lambda _checked=False, pid=info.id: self.load_preset(pid))
            sub.addAction(act)

        # Help menu
        self.help_menu = mb.addMenu("&Help")
        self.act_shortcuts = QAction("&Keyboard Shortcuts && Quick Guide", self)
        self.act_shortcuts.setShortcut(QKeySequence("F1"))
        self.act_about = QAction("&About Project Satellite", self)
        self.help_menu.addAction(self.act_shortcuts)
        self.help_menu.addSeparator()
        self.help_menu.addAction(self.act_about)

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        sb.showMessage("Ready")

    def _connect_signals(self) -> None:
        self.preset_combo.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.palette_panel.presetRequested.connect(self.load_preset)
        self.palette_panel.blockQuickAddRequested.connect(self._on_quick_add_block)

        self.act_new.triggered.connect(self.new_empty_topology)
        self.act_open.triggered.connect(self.open_project_dialog)
        self.act_save.triggered.connect(self.save_project)
        self.act_save_as.triggered.connect(self.save_project_as_dialog)
        self.act_export_csv.triggered.connect(self.export_csv_dialog)
        self.act_export_png.triggered.connect(self.export_chart_png_dialog)
        self.act_quit.triggered.connect(self.close)

        self.act_auto_layout.triggered.connect(self._on_auto_layout)
        self.act_move_left.triggered.connect(lambda: self._reorder_selected(-1))
        self.act_move_right.triggered.connect(lambda: self._reorder_selected(1))
        self.act_toggle_bypass.triggered.connect(self._toggle_selected_bypass)
        self.act_delete.triggered.connect(self.scene.delete_selected)
        self.act_fit.triggered.connect(self.view.fit_to_contents)
        self.act_zoom_in.triggered.connect(self.view.zoom_in)
        self.act_zoom_out.triggered.connect(self.view.zoom_out)

        self.act_tab_metrics.triggered.connect(lambda: self.bottom_tabs.setCurrentIndex(0))
        self.act_tab_diagnostics.triggered.connect(lambda: self.bottom_tabs.setCurrentIndex(1))
        self.act_tab_charts.triggered.connect(lambda: self.bottom_tabs.setCurrentIndex(2))
        self.act_tab_scenarios.triggered.connect(lambda: self.bottom_tabs.setCurrentIndex(3))

        self.act_shortcuts.triggered.connect(self._show_shortcuts_dialog)
        self.act_about.triggered.connect(self._show_about_dialog)

        self.scene.topologyChanged.connect(lambda: self._recompute_and_refresh(rebind_inspector=True))
        self.scene.blockSelected.connect(self._on_block_selected)

        self.inspector_panel.blockModified.connect(self._on_inspector_block_modified)
        self.inspector_panel.reorderRequested.connect(self.scene.reorder_block)
        self.inspector_panel.deleteRequested.connect(self.scene.delete_block)
        self.metrics_panel.stageRowClicked.connect(self._focus_canvas_block)
        self.diagnostics_panel.issueClicked.connect(self._focus_canvas_block)
        self.charts_panel.exportPngRequested.connect(self.export_chart_png_dialog)
        self.scenarios_panel.loadTopologyRequested.connect(self.load_custom_topology)

    def _update_window_title(self) -> None:
        title = f"Project Satellite — {self.scene.topology.name}"
        if self._current_file_path is not None:
            title += f" [{self._current_file_path.name}]"
        self.setWindowTitle(title)

    def save_project_file(self, path: str | Path) -> Path:
        """Persist current receiver topology to a JSON project file."""
        target = Path(path)
        save_topology_json(self.scene.topology, target)
        self._current_file_path = target
        self._update_window_title()
        self.statusBar().showMessage(f"Saved project to {target.name}", 4000)
        return target

    def load_project_file(self, path: str | Path) -> ReceiverTopology:
        """Load a receiver topology from a JSON project file onto the canvas."""
        source = Path(path)
        topo = load_topology_json(source)
        self.scene.load_topology(topo)
        self.view.fit_to_contents()
        self._current_file_path = source
        self._update_window_title()
        self.statusBar().showMessage(f"Opened project: {source.name}", 4000)
        return topo

    def export_metrics_csv(self, path: str | Path) -> Path:
        """Export current chain analysis results and per-stage KPIs to CSV."""
        if self.last_analysis is None:
            raise ValueError("No active simulation results available to export.")
        target = Path(path)
        export_analysis_csv(self.last_analysis, target)
        self.statusBar().showMessage(f"Exported CSV report to {target.name}", 4000)
        return target

    def export_active_chart_png(self, path: str | Path) -> Path:
        """Export the active Matplotlib analytics view as a PNG image."""
        target = Path(path)
        self.charts_panel.save_figure_png(target)
        self.statusBar().showMessage(f"Exported chart PNG to {target.name}", 4000)
        return target

    def open_project_dialog(self) -> None:
        start_dir = str(self._current_file_path.parent) if self._current_file_path else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Open Receiver Project",
            start_dir,
            "Receiver Project (*.json);;All Files (*)",
        )
        if not selected:
            return
        try:
            self.load_project_file(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Open Project Failed", str(exc))

    def save_project(self) -> None:
        if self._current_file_path is None:
            self.save_project_as_dialog()
            return
        try:
            self.save_project_file(self._current_file_path)
        except OSError as exc:
            QMessageBox.warning(self, "Save Project Failed", str(exc))

    def save_project_as_dialog(self) -> None:
        default_path = (
            str(self._current_file_path)
            if self._current_file_path is not None
            else "receiver_project.json"
        )
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Save Receiver Project As",
            default_path,
            "Receiver Project (*.json);;All Files (*)",
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".json"
        try:
            self.save_project_file(selected)
        except OSError as exc:
            QMessageBox.warning(self, "Save Project Failed", str(exc))

    def export_csv_dialog(self) -> None:
        if self.last_analysis is None:
            QMessageBox.information(
                self,
                "Export CSV Unavailable",
                "Resolve any blocking errors so a valid simulation exists before exporting CSV.",
            )
            return
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Export Metrics & Stage Breakdown (CSV)",
            "receiver_analysis.csv",
            "CSV Files (*.csv);;All Files (*)",
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".csv"
        try:
            self.export_metrics_csv(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "CSV Export Failed", str(exc))

    def export_chart_png_dialog(self) -> None:
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Export Active Chart (PNG)",
            "receiver_chart.png",
            "PNG Images (*.png);;All Files (*)",
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".png"
        try:
            self.export_active_chart_png(selected)
        except OSError as exc:
            QMessageBox.warning(self, "PNG Export Failed", str(exc))

    def _show_shortcuts_dialog(self) -> None:
        guide = (
            "<h3>Keyboard Shortcuts & Canvas Controls</h3>"
            "<ul>"
            "<li><b>Ctrl/Cmd + N</b>: New Empty Topology</li>"
            "<li><b>Ctrl/Cmd + O / S / Shift+S</b>: Open / Save / Save As JSON Project</li>"
            "<li><b>Ctrl/Cmd + Shift + E</b>: Export Metrics &amp; Stages to CSV</li>"
            "<li><b>Ctrl/Cmd + Shift + P</b>: Export Active Matplotlib Chart to PNG</li>"
            "<li><b>Ctrl/Cmd + L</b>: Auto-Layout Receiver Chain</li>"
            "<li><b>Alt + Left / Right</b>: Move Selected Stage Earlier / Later</li>"
            "<li><b>Ctrl/Cmd + B</b>: Bypass / Enable Selected Block</li>"
            "<li><b>Del / Backspace</b> (canvas focused): Delete Selected Block or Wire</li>"
            "<li><b>Ctrl/Cmd + 0 / + / -</b>: Fit View / Zoom In / Zoom Out</li>"
            "<li><b>Ctrl/Cmd + 1..4</b>: Switch Metrics / Diagnostics / Charts / Theory Tabs</li>"
            "<li><b>Space + Drag / Mouse Wheel</b>: Pan &amp; Zoom Schematic Canvas</li>"
            "</ul>"
        )
        QMessageBox.information(self, "Keyboard Shortcuts & Quick Guide", guide)

    def _show_about_dialog(self) -> None:
        about_text = (
            "<h3>Project Satellite</h3>"
            "<p>Interactive RF Satellite Receiver Noise &amp; Link Margin Workbench "
            "supporting Single &amp; Dual Downconversion cascode chains, Friis noise figure "
            "analysis, G/T, SNR degradation, LNA sizing, and diagnostic checks.</p>"
            "<p>Cross-platform PySide6 + Matplotlib architecture with a pure-Python simulation core.</p>"
        )
        QMessageBox.about(self, "About Project Satellite", about_text)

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
        self._current_file_path = None
        self._update_window_title()
        self.statusBar().showMessage(f"Loaded preset: {topo.name}", 4000)

    def load_custom_topology(self, topology: ReceiverTopology) -> None:
        """Load a scenario or user-supplied ReceiverTopology onto the canvas."""
        self.scene.load_topology(topology)
        self.view.fit_to_contents()
        self._current_file_path = None
        self._update_window_title()
        self.statusBar().showMessage(f"Loaded scenario topology: {topology.name}", 4000)

    def new_empty_topology(self) -> None:
        """Clear the canvas with a fresh empty ReceiverTopology."""
        self.scene.load_topology(ReceiverTopology(name="Custom Receiver"))
        self.view.reset_zoom()
        self._current_file_path = None
        self._update_window_title()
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
        self._sync_inspector_selection()

    def _focus_canvas_block(self, block_id: str) -> None:
        self.scene.focus_block(block_id)

    def _on_inspector_block_modified(self, block_id: str) -> None:
        self.scene.update_wires_for_block(block_id)
        self._recompute_and_refresh(rebind_inspector=False)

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
        self.act_export_csv.setEnabled(self.last_analysis is not None)

    def _find_stage_metrics(self, block_id: Optional[str]) -> Optional[StageMetrics]:
        if block_id is None or self.last_analysis is None:
            return None
        for st in self.last_analysis.stages:
            if st.block_id == block_id:
                return st
        return None

    def _sync_inspector_selection(self) -> None:
        blk: Optional[ReceiverBlock] = (
            self.scene.topology.get_block(self._selected_block_id)
            if self._selected_block_id is not None
            else None
        )
        stage_m = self._find_stage_metrics(self._selected_block_id)
        self.inspector_panel.set_block(blk, self.scene.topology, stage_m)

    def _recompute_and_refresh(self, rebind_inspector: bool = True) -> None:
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
        if rebind_inspector:
            self._sync_inspector_selection()
        else:
            stage_m = self._find_stage_metrics(self._selected_block_id)
            self.inspector_panel.refresh_context(self.scene.topology, stage_m)
        self._update_bottom_tabs(report, analysis)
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

    def _update_bottom_tabs(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        self.metrics_panel.update_metrics(analysis)
        self.diagnostics_panel.update_report(report)
        self.charts_panel.update_charts(self.scene.topology, analysis)
        self.bottom_tabs.setTabText(1, f"Diagnostics ({len(report.issues)})")
