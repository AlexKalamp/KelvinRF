"""Main application window for the Satellite Receiver Noise & Link Margin Simulator."""

from __future__ import annotations

from contextlib import contextmanager
import html
from pathlib import Path
from typing import Iterator, Optional

from PySide6.QtCore import QMarginsF, QPointF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QKeySequence,
    QPageLayout,
    QPageSize,
    QPdfWriter,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from src import APP_NAME, APP_VERSION
from src.engine.calculator import ChainAnalysisResult, StageMetrics, analyze_topology
from src.engine.models import (
    BlockType,
    LocalOscillatorBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.presets import get_preset, list_presets
from src.engine.report import (
    build_lab_report_html,
    export_lab_report_html as write_lab_report_html,
)
from src.engine.serialization import export_analysis_csv, load_topology_json, save_topology_json
from src.engine.validator import (
    DiagnosticIssue,
    Severity,
    ValidationReport,
    validate_topology,
)
from src.gui.canvas.scene import ReceiverCanvasScene
from src.gui.canvas.view import ReceiverCanvasView
from src.gui.dialogs import AboutDialog, CircuitMathDialog, FormulaReferenceDialog
from src.gui.history import TopologyHistory
from src.gui.glossary import refresh_glossary_widgets
from src.gui.math_render import render_report_equations_pngs
from src.gui.panels.charts_panel import ChartsPanel
from src.gui.panels.diagnostics_panel import DiagnosticsPanel
from src.gui.panels.inspector_panel import InspectorPanel
from src.gui.panels.metrics_panel import MetricsPanel
from src.gui.panels.palette_panel import PalettePanel
from src.gui.panels.scenarios_panel import ScenariosPanel
from src.gui.theme import (
    BLOCK_LABELS,
    COLORS,
    apply_theme,
    get_theme_mode,
    normalize_theme_mode,
    save_theme_mode,
)


class MainWindow(QMainWindow):
    """Primary workbench window coordinating canvas, palette, and live analysis."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — Receiver Noise & Link Margin Workbench")
        self.resize(1420, 880)

        self.last_analysis: Optional[ChainAnalysisResult] = None
        self.last_report: Optional[ValidationReport] = None
        self._selected_block_id: Optional[str] = None
        self._current_file_path: Optional[Path] = None
        self._syncing_preset_combo = False
        self._last_preset_index = 0

        self._history = TopologyHistory(max_depth=100)
        self._restoring_history = False
        self._history_batch_depth = 0
        self._history_batch_label = "Edit"
        self.confirm_unsaved_changes = True

        self._guidance_issues: list[DiagnosticIssue] = []
        self._guidance_index: int = 0
        self._dismissed_issue_sig: Optional[
            tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]
        ] = None
        self._wiring_tip: Optional[tuple[str, str]] = None
        self._wiring_tip_timer = QTimer(self)
        self._wiring_tip_timer.setSingleShot(True)
        self._wiring_tip_timer.setInterval(7000)
        self._wiring_tip_timer.timeout.connect(self._clear_wiring_tip)

        self.scene = ReceiverCanvasScene(self)
        self.view = ReceiverCanvasView(self.scene, self)

        self._build_toolbar()
        self._build_workspace()
        self._build_menubar()
        self._build_statusbar()
        self._connect_signals()

        # Default startup architecture
        self.load_preset("single_conv_with_lna")

    @property
    def is_dirty(self) -> bool:
        """Return True if the current topology has unsaved edits."""
        return self._history.is_dirty

    @contextmanager
    def _history_batch(self, label: str = "Edit") -> Iterator[None]:
        """Group multi-step scene changes into a single Undo/Redo history entry."""
        self._history_batch_depth += 1
        if self._history_batch_depth == 1:
            self._history_batch_label = label
        try:
            yield
        finally:
            self._history_batch_depth -= 1
            if self._history_batch_depth == 0 and not self._restoring_history:
                if self._history.record(
                    self.scene.topology,
                    selected_id=self._selected_block_id,
                    label=self._history_batch_label,
                ):
                    self._update_window_title()
                    self._update_toolbar_actions()

    def _build_toolbar(self) -> None:
        tb = QToolBar("Workbench Controls")
        tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        self._preset_lbl = QLabel("Preset:")
        self._preset_lbl.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-weight: 600; margin-right: 4px;"
        )
        tb.addWidget(self._preset_lbl)

        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(185)
        self.preset_combo.setMaximumWidth(220)
        for info in list_presets():
            self.preset_combo.addItem(f"[{info.category}] {info.name}", userData=info.id)
        tb.addWidget(self.preset_combo)
        tb.setStyleSheet(
            "QToolBar { spacing: 3px; padding: 5px 8px; } "
            "QToolBar QToolButton { padding: 4px 6px; font-size: 11.5px; }"
        )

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

        self.act_undo = QAction("Undo", self)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.setToolTip("Undo last edit (Ctrl+Z)")
        tb.addAction(self.act_undo)

        self.act_redo = QAction("Redo", self)
        self.act_redo.setShortcuts(
            [QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Shift+Z")]
        )
        self.act_redo.setToolTip("Redo undone edit (Ctrl+Y / Ctrl+Shift+Z)")
        tb.addAction(self.act_redo)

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

        tb.addSeparator()

        self.act_circuit_math = QAction("Math", self)
        self.act_circuit_math.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.act_circuit_math.setToolTip(
            "Show step-by-step LaTeX mathematical derivations for the active circuit (Ctrl+Shift+M)"
        )
        tb.addAction(self.act_circuit_math)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)

        self.status_badge = QPushButton("Ready")
        self.status_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_badge.setToolTip("Click to view Diagnostics and suggested fixes")
        self.status_badge.setMinimumWidth(165)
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

        self._hint_bar = QFrame()
        self._hint_bar.setStyleSheet(
            f"background-color: {COLORS['bg_card_alt']}; border-bottom: 1px solid {COLORS['border']};"
        )
        hint_layout = QHBoxLayout(self._hint_bar)
        hint_layout.setContentsMargins(12, 6, 12, 6)
        self._hint_lbl = QLabel(
            "Drag RF blocks onto the canvas · Drag between ports to wire · "
            "Drop a block onto a wire to insert inline · Scroll to zoom, Space+Drag to pan"
        )
        self._hint_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        hint_layout.addWidget(self._hint_lbl)
        center_layout.addWidget(self._hint_bar)
        self.guidance_bar = self._build_guidance_bar()
        center_layout.addWidget(self.guidance_bar)
        center_layout.addWidget(self.view, stretch=1)

        # Right parameter inspector panel
        self.inspector_panel = InspectorPanel(self)

        self.main_splitter.addWidget(self.palette_panel)
        self.main_splitter.addWidget(center_container)
        self.main_splitter.addWidget(self.inspector_panel)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([245, 780, 395])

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
        self.act_new.setIconText("New")
        self.act_open.setText("&Open Project (JSON)...")
        self.act_open.setIconText("Open")
        self.act_save.setText("&Save Project (JSON)")
        self.act_save.setIconText("Save")

        self.act_save_as = QAction("Save Project &As...", self)
        self.act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)

        self.act_export_csv.setText("&Export Metrics && Stages (CSV)...")
        self.act_export_csv.setIconText("CSV")

        self.act_auto_layout.setIconText("Layout")
        self.act_move_left.setIconText("← Move")
        self.act_move_right.setIconText("Move →")
        self.act_toggle_bypass.setIconText("Bypass")
        self.act_fit.setIconText("Fit")

        self.act_export_png = QAction("Export Active Chart (&PNG)...", self)
        self.act_export_png.setShortcut(QKeySequence("Ctrl+Shift+P"))

        self.act_export_schematic = QAction("Export &Schematic (PNG / SVG)...", self)
        self.act_export_schematic.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.act_export_schematic.setToolTip(
            "Export the receiver schematic diagram as a PNG image or SVG vector file (Ctrl+Shift+I)"
        )

        self.act_export_report = QAction("Export Lab &Report (HTML / PDF)...", self)
        self.act_export_report.setShortcut(QKeySequence("Ctrl+Shift+R"))
        self.act_export_report.setToolTip(
            "Export a complete lab report with schematic, KPIs, stage table, diagnostics, and charts (Ctrl+Shift+R)"
        )

        self.act_quit = QAction("E&xit", self)
        self.act_quit.setShortcut(QKeySequence.StandardKey.Quit)

        self.file_menu.addAction(self.act_new)
        self.file_menu.addAction(self.act_open)
        self.file_menu.addAction(self.act_save)
        self.file_menu.addAction(self.act_save_as)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.act_export_csv)
        self.file_menu.addAction(self.act_export_png)
        self.file_menu.addAction(self.act_export_schematic)
        self.file_menu.addAction(self.act_export_report)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.act_quit)

        # Edit menu
        self.edit_menu = mb.addMenu("&Edit")
        self.act_duplicate = QAction("&Duplicate Block", self)
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setToolTip("Duplicate the selected block on the canvas (Ctrl+D)")

        self.edit_menu.addAction(self.act_undo)
        self.edit_menu.addAction(self.act_redo)
        self.edit_menu.addSeparator()
        self.edit_menu.addAction(self.act_duplicate)
        self.edit_menu.addSeparator()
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
            act.triggered.connect(
                lambda _checked=False, pid=info.id: self._on_preset_requested_interactive(pid)
            )
            sub.addAction(act)

        # Math menu
        self.math_menu = mb.addMenu("&Math")
        self.act_circuit_math.setText("&Active Circuit Math (LaTeX)...")
        self.act_circuit_math.setIconText("Math")
        self.act_formula_ref = QAction("&Formula Reference...", self)
        self.act_formula_ref.setShortcut(QKeySequence("F2"))
        self.act_formula_ref.setToolTip("Open the RF Noise & Link Margin Formula Reference sheet (F2)")
        self.math_menu.addAction(self.act_circuit_math)
        self.math_menu.addSeparator()
        self.math_menu.addAction(self.act_formula_ref)

        # Settings menu
        self.settings_menu = mb.addMenu("&Settings")
        self.act_light_mode = QAction("&Light Mode", self)
        self.act_light_mode.setCheckable(True)
        self.act_light_mode.setChecked(get_theme_mode() == "light")
        self.act_light_mode.setShortcut(QKeySequence("Ctrl+Shift+T"))
        self.act_light_mode.setToolTip(
            "Toggle Light Mode / Dark Mode (Dark Mode is default; preference is saved)"
        )
        self.settings_menu.addAction(self.act_light_mode)
        self.settings_menu.addSeparator()
        self.act_about = QAction(f"&About {APP_NAME}", self)
        self.act_about.setMenuRole(QAction.MenuRole.NoRole)
        self.act_about.setToolTip(
            f"Show application, creator, and license details for {APP_NAME}"
        )
        self.settings_menu.addAction(self.act_about)

        # Help menu
        self.help_menu = mb.addMenu("&Help")
        self.act_shortcuts = QAction("&Keyboard Shortcuts && Quick Guide", self)
        self.act_shortcuts.setShortcut(QKeySequence("F1"))
        self.help_menu.addAction(self.act_shortcuts)

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        sb.showMessage("Ready")

    def _connect_signals(self) -> None:
        self.preset_combo.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.palette_panel.presetRequested.connect(self._on_preset_requested_interactive)
        self.palette_panel.blockQuickAddRequested.connect(self._on_quick_add_block)

        self.act_new.triggered.connect(self._on_action_new)
        self.act_open.triggered.connect(self.open_project_dialog)
        self.act_save.triggered.connect(self.save_project)
        self.act_save_as.triggered.connect(self.save_project_as_dialog)
        self.act_export_csv.triggered.connect(self.export_csv_dialog)
        self.act_export_png.triggered.connect(self.export_chart_png_dialog)
        self.act_export_schematic.triggered.connect(self.export_schematic_dialog)
        self.act_export_report.triggered.connect(self.export_lab_report_dialog)
        self.act_quit.triggered.connect(self.close)

        self.act_undo.triggered.connect(self.undo)
        self.act_redo.triggered.connect(self.redo)
        self.act_duplicate.triggered.connect(self._duplicate_selected_block)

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

        self.act_circuit_math.triggered.connect(self._show_circuit_math_dialog)
        self.act_formula_ref.triggered.connect(self._show_formula_reference_dialog)
        self.act_light_mode.toggled.connect(self._on_light_mode_toggled)
        self.act_shortcuts.triggered.connect(self._show_shortcuts_dialog)
        self.act_about.triggered.connect(self._show_about_dialog)

        self.scene.topologyChanged.connect(self._on_scene_topology_changed)
        self.scene.blockSelected.connect(self._on_block_selected)
        self.scene.blockMoved.connect(self._on_scene_block_moved)
        self.scene.wiringRejected.connect(self._on_wiring_rejected)

        self.status_badge.clicked.connect(self._on_status_badge_clicked)
        self.inspector_panel.blockModified.connect(self._on_inspector_block_modified)
        self.inspector_panel.reorderRequested.connect(self.scene.reorder_block)
        self.inspector_panel.deleteRequested.connect(self.scene.delete_block)
        self.metrics_panel.stageRowClicked.connect(self._focus_canvas_block)
        self.diagnostics_panel.issueLocateRequested.connect(self._focus_canvas_issue)
        self.charts_panel.exportPngRequested.connect(self.export_chart_png_dialog)
        self.scenarios_panel.loadTopologyRequested.connect(self.load_custom_topology)

    def _update_window_title(self) -> None:
        title = f"{APP_NAME} — {self.scene.topology.name}"
        if self._current_file_path is not None:
            title += f" [{self._current_file_path.name}]"
        if self.is_dirty:
            title += " *"
        self.setWindowTitle(title)
        self.setWindowModified(self.is_dirty)

    # ------------------------------------------------------------------
    # Undo / Redo & Unsaved Changes Guard
    # ------------------------------------------------------------------

    def _apply_history_snapshot(
        self, topology: ReceiverTopology, selected_id: Optional[str]
    ) -> None:
        self._restoring_history = True
        try:
            self.scene.load_topology(topology)
            if selected_id and selected_id in self.scene.block_items:
                item = self.scene.block_items[selected_id]
                self.scene.clearSelection()
                item.setSelected(True)
            else:
                self._on_block_selected(None)
        finally:
            self._restoring_history = False
        self._update_window_title()
        self._update_toolbar_actions()

    def undo(self) -> bool:
        """Undo the most recent topology or parameter edit."""
        res = self._history.undo()
        if res is None:
            return False
        topo, selected_id, undone_label = res
        self._apply_history_snapshot(topo, selected_id)
        self.statusBar().showMessage(f"Undid: {undone_label}", 3000)
        return True

    def redo(self) -> bool:
        """Redo the next topology or parameter edit."""
        res = self._history.redo()
        if res is None:
            return False
        topo, selected_id, redone_label = res
        self._apply_history_snapshot(topo, selected_id)
        self.statusBar().showMessage(f"Redid: {redone_label}", 3000)
        return True

    def _confirm_discard_changes(self, action_description: str) -> bool:
        """Prompt to save/discard/cancel when visible with unsaved changes."""
        if not (self.confirm_unsaved_changes and self.is_dirty and self.isVisible()):
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Changes",
            f"You have unsaved changes to '{self.scene.topology.name}'.\n"
            f"Do you want to save them before {action_description}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Save:
            return self.save_project()
        if reply == QMessageBox.StandardButton.Discard:
            return True
        return False

    def closeEvent(self, event: QCloseEvent) -> None:  # type: ignore[override]
        if not self._confirm_discard_changes("closing"):
            event.ignore()
            return
        event.accept()

    # ------------------------------------------------------------------
    # Project Persistence & Exports
    # ------------------------------------------------------------------

    def save_project_file(self, path: str | Path) -> Path:
        """Persist current receiver topology to a JSON project file."""
        target = Path(path)
        save_topology_json(self.scene.topology, target)
        self._current_file_path = target
        self._history.mark_clean()
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(f"Saved project to {target.name}", 4000)
        return target

    def load_project_file(self, path: str | Path) -> ReceiverTopology:
        """Load a receiver topology from a JSON project file onto the canvas."""
        source = Path(path)
        topo = load_topology_json(source)
        self._restoring_history = True
        try:
            self.scene.load_topology(topo)
            self.view.fit_to_contents()
            self._current_file_path = source
        finally:
            self._restoring_history = False
        self._history.reset(self.scene.topology, label=f"Open {source.name}")
        self._update_window_title()
        self._update_toolbar_actions()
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

    def export_schematic(self, path: str | Path) -> Path:
        """Export the canvas schematic as PNG or SVG based on file extension."""
        target = Path(path)
        if target.suffix.lower() == ".svg":
            self.scene.export_schematic_svg(target)
        else:
            self.scene.export_schematic_png(target)
        self.statusBar().showMessage(f"Exported schematic to {target.name}", 4000)
        return target

    def _report_chart_indices(self) -> tuple[int, ...]:
        if self.last_analysis is not None and self.last_analysis.lna_comparison is not None:
            return (0, 1, 2, 3)
        return (0, 1, 2)

    def export_lab_report_html(self, path: str | Path) -> Path:
        """Export a self-contained HTML lab report with embedded schematic & charts."""
        if self.last_analysis is None:
            raise ValueError("No active simulation results available to export.")
        target = Path(path)
        schematic_png = self.scene.render_schematic_png_bytes(scale=2.0)
        chart_imgs = self.charts_panel.render_views_png_bytes(
            view_indices=self._report_chart_indices(), dpi=140
        )
        eq_imgs = render_report_equations_pngs()
        write_lab_report_html(
            target,
            self.scene.topology,
            self.last_analysis,
            self.last_report,
            schematic_png_bytes=schematic_png,
            chart_images=chart_imgs,
            equation_images=eq_imgs,
            app_name=APP_NAME,
            app_version=APP_VERSION,
        )
        self.statusBar().showMessage(f"Exported HTML lab report to {target.name}", 4000)
        return target

    def export_lab_report_pdf(self, path: str | Path) -> Path:
        """Export a formatted multi-page A4 PDF lab report."""
        if self.last_analysis is None:
            raise ValueError("No active simulation results available to export.")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        schematic_png = self.scene.render_schematic_png_bytes(scale=2.0)
        chart_imgs = self.charts_panel.render_views_png_bytes(
            view_indices=self._report_chart_indices(), dpi=140
        )
        eq_imgs = render_report_equations_pngs()
        html_text = build_lab_report_html(
            self.scene.topology,
            self.last_analysis,
            self.last_report,
            schematic_png_bytes=schematic_png,
            chart_images=chart_imgs,
            equation_images=eq_imgs,
            app_name=APP_NAME,
            app_version=APP_VERSION,
            qt_pdf_mode=True,
        )

        writer = QPdfWriter(str(target))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageMargins(
            QMarginsF(15.0, 15.0, 15.0, 15.0), QPageLayout.Unit.Millimeter
        )
        writer.setResolution(150)
        writer.setTitle(f"{APP_NAME} Lab Report — {self.last_analysis.topology_name}")
        writer.setCreator(f"{APP_NAME} v{APP_VERSION}")

        doc = QTextDocument()
        doc.setHtml(html_text)
        doc.print_(writer)

        if not target.exists() or target.stat().st_size == 0:
            raise OSError(f"Failed to write PDF report to '{target}'.")
        self.statusBar().showMessage(f"Exported PDF lab report to {target.name}", 4000)
        return target

    def open_project_dialog(self) -> None:
        if not self._confirm_discard_changes("opening another project"):
            return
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

    def save_project(self) -> bool:
        if self._current_file_path is None:
            return self.save_project_as_dialog()
        try:
            self.save_project_file(self._current_file_path)
            return True
        except OSError as exc:
            QMessageBox.warning(self, "Save Project Failed", str(exc))
            return False

    def save_project_as_dialog(self) -> bool:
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
            return False
        if not Path(selected).suffix:
            selected += ".json"
        try:
            self.save_project_file(selected)
            return True
        except OSError as exc:
            QMessageBox.warning(self, "Save Project Failed", str(exc))
            return False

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

    def export_schematic_dialog(self) -> None:
        selected, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Receiver Schematic",
            "receiver_schematic.png",
            "PNG Image (*.png);;SVG Vector (*.svg);;All Files (*)",
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".svg" if "SVG" in selected_filter else ".png"
        try:
            self.export_schematic(selected)
        except OSError as exc:
            QMessageBox.warning(self, "Schematic Export Failed", str(exc))

    def export_lab_report_dialog(self) -> None:
        if self.last_analysis is None:
            QMessageBox.information(
                self,
                "Export Lab Report Unavailable",
                "Resolve any blocking errors so a valid simulation exists before exporting a lab report.",
            )
            return
        selected, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Receiver Lab Report",
            "receiver_lab_report.pdf",
            "PDF Report (*.pdf);;HTML Report (*.html);;All Files (*)",
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".html" if "HTML" in selected_filter else ".pdf"
        try:
            if Path(selected).suffix.lower() in (".html", ".htm"):
                self.export_lab_report_html(selected)
            else:
                self.export_lab_report_pdf(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Lab Report Export Failed", str(exc))

    def _show_circuit_math_dialog(self) -> None:
        dlg = CircuitMathDialog(
            self.scene.topology, self.last_analysis, self.last_report, self
        )
        dlg.exec()

    def _show_formula_reference_dialog(self) -> None:
        dlg = FormulaReferenceDialog(self)
        dlg.exec()

    def _show_shortcuts_dialog(self) -> None:
        guide = (
            "<h3>Keyboard Shortcuts &amp; Canvas Controls</h3>"
            "<ul>"
            "<li><b>Ctrl/Cmd + N</b>: New Empty Topology</li>"
            "<li><b>Ctrl/Cmd + O / S / Shift+S</b>: Open / Save / Save As JSON Project</li>"
            "<li><b>Ctrl/Cmd + Z / Ctrl/Cmd + Y (or Shift+Z)</b>: Undo / Redo</li>"
            "<li><b>Ctrl/Cmd + D</b>: Duplicate Selected Block</li>"
            "<li><b>Ctrl/Cmd + Shift + E</b>: Export Metrics &amp; Stages to CSV</li>"
            "<li><b>Ctrl/Cmd + Shift + P</b>: Export Active Matplotlib Chart to PNG</li>"
            "<li><b>Ctrl/Cmd + Shift + I</b>: Export Schematic Diagram (PNG / SVG)</li>"
            "<li><b>Ctrl/Cmd + Shift + R</b>: Export Full Lab Report (HTML / PDF)</li>"
            "<li><b>Ctrl/Cmd + Shift + M</b>: Active Circuit Math (LaTeX)</li>"
            "<li><b>Ctrl/Cmd + Shift + T</b>: Toggle Light / Dark Mode (Settings)</li>"
            "<li><b>Ctrl/Cmd + L</b>: Auto-Layout Receiver Chain</li>"
            "<li><b>Alt + Left / Right</b>: Move Selected Stage Earlier / Later</li>"
            "<li><b>Ctrl/Cmd + B</b>: Bypass / Enable Selected Block</li>"
            "<li><b>Del / Backspace</b> (canvas focused): Delete Selected Block or Wire</li>"
            "<li><b>Ctrl/Cmd + 0 / + / -</b>: Fit View / Zoom In / Zoom Out</li>"
            "<li><b>Ctrl/Cmd + 1..4</b>: Switch Metrics / Diagnostics / Charts / Theory Tabs</li>"
            "<li><b>F1 / F2</b>: Keyboard Shortcuts / RF Formula Reference</li>"
            "<li><b>Space + Drag / Mouse Wheel</b>: Pan &amp; Zoom Schematic Canvas</li>"
            "</ul>"
        )
        QMessageBox.information(self, "Keyboard Shortcuts & Quick Guide", guide)

    def _show_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        dlg.exec()

    def _on_light_mode_toggled(self, checked: bool) -> None:
        self.set_theme_mode("light" if checked else "dark", persist=True)

    def set_theme_mode(self, mode: str, *, persist: bool = True) -> str:
        """Apply ``'dark'`` or ``'light'`` theme live across the entire workbench."""
        normalized = normalize_theme_mode(mode)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, normalized)
        if persist:
            save_theme_mode(normalized)

        was_blocked = self.act_light_mode.blockSignals(True)
        try:
            self.act_light_mode.setChecked(normalized == "light")
        finally:
            self.act_light_mode.blockSignals(was_blocked)

        self.refresh_theme()
        return normalized

    def refresh_theme(self) -> None:
        """Refresh window chrome, canvas items, and all panels for the active theme."""
        self._preset_lbl.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-weight: 600; margin-right: 4px;"
        )
        self._hint_bar.setStyleSheet(
            f"background-color: {COLORS['bg_card_alt']}; border-bottom: 1px solid {COLORS['border']};"
        )
        self._hint_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        self.guidance_text_lbl.setStyleSheet(
            f"background: transparent; border: none; font-size: 11.5px; color: {COLORS['text_primary']};"
        )
        self.guidance_count_lbl.setStyleSheet(
            f"background: transparent; border: none; font-size: 11px; color: {COLORS['text_secondary']};"
        )
        self._refresh_guidance_bar()
        if self.last_report is not None:
            self._update_status_badge(self.last_report, self.last_analysis)

        self.view.refresh_theme()
        self.scene.refresh_theme()
        self.palette_panel.refresh_theme()
        self.inspector_panel.refresh_theme()
        self.metrics_panel.refresh_theme()
        self.diagnostics_panel.refresh_theme()
        self.charts_panel.refresh_theme()
        self.scenarios_panel.refresh_theme()
        refresh_glossary_widgets(self)

    # ------------------------------------------------------------------
    # Topology Loading & Scene Synchronization
    # ------------------------------------------------------------------

    def load_preset(self, preset_id: str) -> None:
        """Load a built-in preset topology onto the canvas and fit the view."""
        topo = get_preset(preset_id)
        self._syncing_preset_combo = True
        try:
            idx = self.preset_combo.findData(preset_id)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
                self._last_preset_index = idx
        finally:
            self._syncing_preset_combo = False

        self._restoring_history = True
        try:
            self.scene.load_topology(topo)
            self.view.fit_to_contents()
            self._current_file_path = None
        finally:
            self._restoring_history = False

        self._history.reset(self.scene.topology, label=f"Preset: {topo.name}")
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(f"Loaded preset: {topo.name}", 4000)

    def load_custom_topology(self, topology: ReceiverTopology) -> None:
        """Load a scenario or user-supplied ReceiverTopology onto the canvas."""
        self._restoring_history = True
        try:
            self.scene.load_topology(topology)
            self.view.fit_to_contents()
            self._current_file_path = None
        finally:
            self._restoring_history = False

        self._history.record(
            self.scene.topology,
            selected_id=self._selected_block_id,
            label=f"Load Scenario: {topology.name}",
        )
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(f"Loaded scenario topology: {topology.name}", 4000)

    def new_empty_topology(self) -> None:
        """Clear the canvas with a fresh empty ReceiverTopology."""
        self._restoring_history = True
        try:
            self.scene.load_topology(ReceiverTopology(name="Custom Receiver"))
            self.view.reset_zoom()
            self._current_file_path = None
        finally:
            self._restoring_history = False

        self._history.reset(self.scene.topology, label="New Empty Topology")
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage("Created empty receiver topology", 3000)

    def _on_action_new(self) -> None:
        if self._confirm_discard_changes("creating a new topology"):
            self.new_empty_topology()

    def _on_preset_requested_interactive(self, preset_id: str) -> None:
        if self._confirm_discard_changes("loading a preset"):
            self.load_preset(preset_id)

    def _on_preset_combo_changed(self, index: int) -> None:
        if self._syncing_preset_combo or index < 0:
            return
        preset_id = self.preset_combo.itemData(index)
        if not isinstance(preset_id, str):
            return
        if not self._confirm_discard_changes("loading a preset"):
            self._syncing_preset_combo = True
            try:
                self.preset_combo.setCurrentIndex(self._last_preset_index)
            finally:
                self._syncing_preset_combo = False
            return
        self.load_preset(preset_id)

    def _on_quick_add_block(self, block_type: BlockType) -> None:
        """Append a block cleanly via double-click from the left palette."""
        label = f"Add {BLOCK_LABELS.get(block_type, block_type.value)}"
        with self._history_batch(label):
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
                self.scene.add_new_block(
                    block_type, QPointF(target_x, target_y), auto_insert_on_wire=True
                )
                return

            if chain:
                last = chain[-1]
                new_pos = QPointF(last.position[0] + 220.0, last.position[1])
                created = self.scene.add_new_block(
                    block_type, new_pos, auto_insert_on_wire=False
                )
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
                self.scene.add_new_block(
                    block_type, QPointF(80.0, 200.0), auto_insert_on_wire=False
                )

    def _on_auto_layout(self) -> None:
        self.scene.auto_layout()
        self.view.fit_to_contents()
        if not self._restoring_history and self._history_batch_depth == 0:
            if self._history.record(
                self.scene.topology,
                selected_id=self._selected_block_id,
                label="Auto-Layout",
            ):
                self._update_window_title()
                self._update_toolbar_actions()

    def _on_block_selected(self, block_id: Optional[str]) -> None:
        self._selected_block_id = block_id
        self._update_toolbar_actions()
        self._sync_inspector_selection()

    def _on_scene_topology_changed(self) -> None:
        self._clear_wiring_tip_state()
        self._recompute_and_refresh(rebind_inspector=True)
        if not self._restoring_history and self._history_batch_depth == 0:
            if self._history.record(
                self.scene.topology,
                selected_id=self._selected_block_id,
                label="Edit Topology",
            ):
                self._update_window_title()
                self._update_toolbar_actions()

    def _on_scene_block_moved(self, _block_id: str) -> None:
        if not self._restoring_history and self._history_batch_depth == 0:
            if self._history.record(
                self.scene.topology,
                selected_id=self._selected_block_id,
                label="Move Block",
            ):
                self._update_window_title()
                self._update_toolbar_actions()

    def _duplicate_selected_block(self) -> None:
        if self._selected_block_id is not None:
            self.scene.duplicate_block(self._selected_block_id)
        else:
            self.scene.duplicate_selected()

    def _focus_canvas_block(self, block_id: str) -> None:
        self.scene.focus_block(block_id)

    def _focus_canvas_issue(self, issue: DiagnosticIssue) -> None:
        self.scene.focus_issue(issue.block_ids, issue.connection_ids)

    def _build_guidance_bar(self) -> QFrame:
        bar = QFrame()
        bar.setVisible(False)
        bar.setObjectName("canvasGuidanceBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 6, 10, 6)
        layout.setSpacing(8)

        self.guidance_sev_lbl = QLabel("ERROR")
        self.guidance_sev_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.guidance_sev_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        self.guidance_text_lbl = QLabel("")
        self.guidance_text_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.guidance_text_lbl.setWordWrap(True)
        self.guidance_text_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.guidance_text_lbl.setStyleSheet(
            f"background: transparent; border: none; font-size: 11.5px; color: {COLORS['text_primary']};"
        )
        layout.addWidget(self.guidance_text_lbl, 1)

        self.guidance_prev_btn = QPushButton("◀")
        self.guidance_prev_btn.setFixedSize(24, 22)
        self.guidance_prev_btn.setToolTip("Previous diagnostic")
        self.guidance_prev_btn.clicked.connect(lambda: self._step_guidance_issue(-1))
        layout.addWidget(self.guidance_prev_btn)

        self.guidance_count_lbl = QLabel("1/1")
        self.guidance_count_lbl.setObjectName("monoTelemetry")
        self.guidance_count_lbl.setStyleSheet(
            f"background: transparent; border: none; font-size: 11px; color: {COLORS['text_secondary']};"
        )
        layout.addWidget(self.guidance_count_lbl)

        self.guidance_next_btn = QPushButton("▶")
        self.guidance_next_btn.setFixedSize(24, 22)
        self.guidance_next_btn.setToolTip("Next diagnostic")
        self.guidance_next_btn.clicked.connect(lambda: self._step_guidance_issue(1))
        layout.addWidget(self.guidance_next_btn)

        self.guidance_locate_btn = QPushButton("Locate")
        self.guidance_locate_btn.setFixedHeight(22)
        self.guidance_locate_btn.setToolTip("Select and focus affected blocks/wires on canvas")
        self.guidance_locate_btn.clicked.connect(self._locate_current_guidance_issue)
        layout.addWidget(self.guidance_locate_btn)

        self.guidance_details_btn = QPushButton("Diagnostics")
        self.guidance_details_btn.setFixedHeight(22)
        self.guidance_details_btn.setToolTip("Open Diagnostics tab (Ctrl+2)")
        self.guidance_details_btn.clicked.connect(self._open_diagnostics_tab)
        layout.addWidget(self.guidance_details_btn)

        self.guidance_dismiss_btn = QPushButton("×")
        self.guidance_dismiss_btn.setFixedSize(22, 22)
        self.guidance_dismiss_btn.setToolTip("Dismiss banner for current issues")
        self.guidance_dismiss_btn.clicked.connect(self._dismiss_guidance_bar)
        layout.addWidget(self.guidance_dismiss_btn)

        return bar

    @staticmethod
    def _issue_signature(
        issues: list[DiagnosticIssue],
    ) -> tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]:
        return tuple((i.code, i.block_ids, i.connection_ids) for i in issues)

    def _clear_wiring_tip_state(self) -> None:
        self._wiring_tip_timer.stop()
        self._wiring_tip = None

    def _clear_wiring_tip(self) -> None:
        self._wiring_tip = None
        self._refresh_guidance_bar()

    def _on_wiring_rejected(self, title: str, suggestion: str) -> None:
        self._wiring_tip = (title, suggestion)
        self._wiring_tip_timer.start()
        self.statusBar().showMessage(f"{title}: {suggestion}", 5000)
        self._refresh_guidance_bar()

    def _step_guidance_issue(self, delta: int) -> None:
        if not self._guidance_issues:
            return
        self._guidance_index = (self._guidance_index + delta) % len(self._guidance_issues)
        self._refresh_guidance_bar()

    def _locate_current_guidance_issue(self) -> None:
        if not self._guidance_issues:
            return
        idx = max(0, min(self._guidance_index, len(self._guidance_issues) - 1))
        self._focus_canvas_issue(self._guidance_issues[idx])

    def _open_diagnostics_tab(self) -> None:
        self.bottom_tabs.setCurrentIndex(1)

    def _dismiss_guidance_bar(self) -> None:
        if self._wiring_tip is not None:
            self._clear_wiring_tip_state()
        else:
            self._dismissed_issue_sig = self._issue_signature(self._guidance_issues)
        self._refresh_guidance_bar()

    def _on_status_badge_clicked(self) -> None:
        self.bottom_tabs.setCurrentIndex(1)
        self._dismissed_issue_sig = None
        self._refresh_guidance_bar()
        if self._guidance_issues:
            idx = max(0, min(self._guidance_index, len(self._guidance_issues) - 1))
            self._focus_canvas_issue(self._guidance_issues[idx])

    def _refresh_guidance_bar(self) -> None:
        if self._wiring_tip is not None:
            title, suggestion = self._wiring_tip
            accent = COLORS["accent"]
            self.guidance_bar.setStyleSheet(
                f"QFrame#canvasGuidanceBar {{ background-color: {COLORS['info_bg']}; "
                f"border-bottom: 1px solid {COLORS['border']}; border-left: 4px solid {accent}; }}"
            )
            self.guidance_sev_lbl.setText("WIRING TIP")
            self.guidance_sev_lbl.setStyleSheet(
                f"background-color: {COLORS['bg_card']}; color: {accent}; "
                f"border: 1px solid {accent}; border-radius: 4px; "
                "padding: 2px 7px; font-size: 10px; font-weight: 700;"
            )
            self.guidance_text_lbl.setText(
                f"<b>{html.escape(title)}</b> — {html.escape(suggestion)}"
            )
            self.guidance_text_lbl.setToolTip(f"{title}\n{suggestion}")
            self.guidance_prev_btn.setVisible(False)
            self.guidance_count_lbl.setVisible(False)
            self.guidance_next_btn.setVisible(False)
            self.guidance_locate_btn.setVisible(False)
            self.guidance_details_btn.setVisible(bool(self._guidance_issues))
            self.guidance_dismiss_btn.setVisible(True)
            self.guidance_bar.setVisible(True)
            return

        if not self._guidance_issues or (
            self._issue_signature(self._guidance_issues) == self._dismissed_issue_sig
        ):
            self.guidance_bar.setVisible(False)
            return

        idx = max(0, min(self._guidance_index, len(self._guidance_issues) - 1))
        self._guidance_index = idx
        issue = self._guidance_issues[idx]

        if issue.severity == Severity.ERROR:
            sev_txt, sev_color, bg_col = "ERROR", COLORS["error"], COLORS["error_bg"]
        else:
            sev_txt, sev_color, bg_col = "WARNING", COLORS["warning"], COLORS["warning_bg"]

        self.guidance_bar.setStyleSheet(
            f"QFrame#canvasGuidanceBar {{ background-color: {bg_col}; "
            f"border-bottom: 1px solid {COLORS['border']}; border-left: 4px solid {sev_color}; }}"
        )
        self.guidance_sev_lbl.setText(sev_txt)
        self.guidance_sev_lbl.setStyleSheet(
            f"background-color: {COLORS['bg_card']}; color: {sev_color}; "
            f"border: 1px solid {sev_color}; border-radius: 4px; "
            "padding: 2px 7px; font-size: 10px; font-weight: 700;"
        )

        loc_part = (
            f" <span style='color:{COLORS['text_secondary']};'>({html.escape(issue.location)})</span>"
            if issue.location
            else ""
        )
        sugg_text = issue.suggestion or issue.message
        self.guidance_text_lbl.setText(
            f"<b>{html.escape(issue.title)}</b>{loc_part}<br>"
            f"<span style='color:{COLORS['text_secondary']};'>"
            f"<b style='color:{COLORS['accent']};'>Suggested fix:</b> "
            f"{html.escape(sugg_text)}</span>"
        )
        tip_lines = [issue.title]
        if issue.location:
            tip_lines.append(f"Location: {issue.location}")
        tip_lines.append(issue.message)
        if issue.suggestion:
            tip_lines.append(f"Suggested fix: {issue.suggestion}")
        self.guidance_text_lbl.setToolTip("\n".join(tip_lines))

        multi = len(self._guidance_issues) > 1
        self.guidance_prev_btn.setVisible(multi)
        self.guidance_count_lbl.setVisible(multi)
        self.guidance_next_btn.setVisible(multi)
        if multi:
            self.guidance_count_lbl.setText(f"{idx + 1}/{len(self._guidance_issues)}")

        self.guidance_locate_btn.setVisible(bool(issue.block_ids or issue.connection_ids))
        self.guidance_details_btn.setVisible(True)
        self.guidance_dismiss_btn.setVisible(True)
        self.guidance_bar.setVisible(True)

    def _on_inspector_block_modified(self, block_id: str) -> None:
        self.scene.update_wires_for_block(block_id)
        self._recompute_and_refresh(rebind_inspector=False)
        if not self._restoring_history and self._history_batch_depth == 0:
            focus_w = QApplication.focusWidget()
            merge_key = f"inspect:{block_id}:{id(focus_w)}" if focus_w is not None else None
            if self._history.record(
                self.scene.topology,
                selected_id=self._selected_block_id,
                label="Edit Parameters",
                merge_key=merge_key,
            ):
                self._update_window_title()
                self._update_toolbar_actions()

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
        self.act_duplicate.setEnabled(has_sel)

        has_analysis = self.last_analysis is not None
        self.act_export_csv.setEnabled(has_analysis)
        self.act_export_report.setEnabled(has_analysis)

        self.act_undo.setEnabled(self._history.can_undo)
        undo_lbl = self._history.undo_label
        self.act_undo.setToolTip(
            f"Undo {undo_lbl} (Ctrl+Z)" if undo_lbl else "Nothing to undo (Ctrl+Z)"
        )

        self.act_redo.setEnabled(self._history.can_redo)
        redo_lbl = self._history.redo_label
        self.act_redo.setToolTip(
            f"Redo {redo_lbl} (Ctrl+Y / Ctrl+Shift+Z)"
            if redo_lbl
            else "Nothing to redo (Ctrl+Y)"
        )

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
        self._update_guidance_state(report)
        self._update_toolbar_actions()

    def _update_guidance_state(self, report: ValidationReport) -> None:
        actionable = sorted(
            [
                i
                for i in report.issues
                if i.severity in (Severity.ERROR, Severity.WARNING)
            ],
            key=lambda i: 0 if i.severity == Severity.ERROR else 1,
        )
        prev_sig = self._issue_signature(self._guidance_issues)
        new_sig = self._issue_signature(actionable)
        self._guidance_issues = actionable

        if new_sig != self._dismissed_issue_sig:
            self._dismissed_issue_sig = None
        if new_sig != prev_sig:
            self._guidance_index = 0
        elif self._guidance_issues:
            self._guidance_index = max(
                0, min(self._guidance_index, len(self._guidance_issues) - 1)
            )
        else:
            self._guidance_index = 0

        self._refresh_guidance_bar()

    def _update_status_badge(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        arch = analysis.architecture_type if analysis is not None else "No Simulation"
        err_n = len(report.errors)
        warn_n = len(report.warnings)

        if err_n > 0:
            text = f"{err_n} Error(s) · {arch}"
            fg, bg, bd = COLORS["badge_err_fg"], COLORS["badge_err_bg"], COLORS["error"]
        elif warn_n > 0:
            text = f"{warn_n} Warning(s) · {arch}"
            fg, bg, bd = COLORS["badge_warn_fg"], COLORS["badge_warn_bg"], COLORS["warning"]
        else:
            text = f"Valid · {arch}"
            fg, bg, bd = COLORS["badge_ok_fg"], COLORS["badge_ok_bg"], COLORS["ok"]

        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(
            f"QPushButton {{ color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
            "border-radius: 12px; padding: 4px 12px; font-size: 11px; font-weight: 600; } "
            f"QPushButton:hover {{ border: 1px solid {fg}; }}"
        )

    def _update_bottom_tabs(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        self.metrics_panel.update_metrics(analysis)
        self.diagnostics_panel.update_report(report)
        self.charts_panel.update_charts(self.scene.topology, analysis)
        self.bottom_tabs.setTabText(1, f"Diagnostics ({len(report.issues)})")
