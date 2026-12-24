"""Main application window for the Satellite Receiver Noise & Link Margin Simulator."""

from __future__ import annotations

from contextlib import contextmanager
import html
from pathlib import Path
from typing import Iterator, Optional

from PySide6.QtCore import QMarginsF, QPointF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QKeySequence,
    QPageLayout,
    QPageSize,
    QPdfWriter,
    QShowEvent,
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
    ConnectionKind,
    LocalOscillatorBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.presets import get_preset, list_presets, translate_topology_name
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
from src.gui.canvas.block_item import GRID_SIZE, PortRole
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
    apply_language,
    apply_theme,
    get_theme_mode,
    normalize_theme_mode,
    save_language,
    save_theme_mode,
)
from src.i18n import L, get_language, translate_architecture


class MainWindow(QMainWindow):
    """Primary workbench window coordinating canvas, palette, and live analysis."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            f"{APP_NAME} — {L('Receiver Noise & Link Margin Workbench', 'Εργαλείο Ανάλυσης Θορύβου Δέκτη & Ισοζυγίου Ζεύξης')}"
        )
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
        # Reference-counted batching: px to double-click add enos Mixer mporei na prosthesei
        # kai na syndesei LO — olo mazi ginetai ena atomiko Undo bhma.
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

        self._preset_lbl = QLabel(L("Preset:", "Προεπιλογή:"))
        self._preset_lbl.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-weight: 600; font-size: 11.5px; margin-right: 2px;"
        )
        tb.addWidget(self._preset_lbl)

        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(170)
        self.preset_combo.setMaximumWidth(220)
        self.preset_combo.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self._rebuild_preset_combo(preserve_current=False)
        tb.addWidget(self.preset_combo)
        tb.setStyleSheet(
            "QToolBar { spacing: 2px; padding: 4px 5px; } "
            "QToolBar::separator { margin: 4px 3px; } "
            "QToolBar QToolButton { padding: 3px 4px; font-size: 11px; }"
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
        self.status_badge.setMinimumWidth(0)
        self.status_badge.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed
        )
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
            L(
                "Drag RF blocks onto the canvas · Drag between ports to wire · "
                "Drop a block onto a wire to insert inline · Scroll to zoom, Space+Drag to pan",
                "Σύρετε βαθμίδες RF στον καμβά · Σύρετε μεταξύ θυρών για σύνδεση · "
                "Αφήστε βαθμίδα πάνω σε καλώδιο για παρεμβολή · Κύλιση για ζουμ, Space+Σύρσιμο για μετατόπιση",
            )
        )
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._hint_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        hint_layout.addWidget(self._hint_lbl, 1)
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
        self.bottom_tabs.addTab(self.metrics_panel, "Metrics && KPIs")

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
        self._rebuild_presets_menu()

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

        self.language_menu = self.settings_menu.addMenu(L("&Language", "&Γλώσσα"))
        self._language_action_group = QActionGroup(self)
        self._language_action_group.setExclusive(True)
        cur_lang = get_language()
        self.act_lang_en = QAction("English", self)
        self.act_lang_en.setCheckable(True)
        self.act_lang_en.setData("en")
        self.act_lang_en.setChecked(cur_lang == "en")
        self.act_lang_el = QAction("Ελληνικά (Greek)", self)
        self.act_lang_el.setCheckable(True)
        self.act_lang_el.setData("el")
        self.act_lang_el.setChecked(cur_lang == "el")
        self._language_action_group.addAction(self.act_lang_en)
        self._language_action_group.addAction(self.act_lang_el)
        self.language_menu.addAction(self.act_lang_en)
        self.language_menu.addAction(self.act_lang_el)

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

        self._apply_chrome_translations()

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        sb.showMessage(L("Ready", "Έτοιμο"))

    def _sync_preset_combo_tooltip(self) -> None:
        idx = self.preset_combo.currentIndex()
        if idx < 0:
            self.preset_combo.setToolTip("")
            return
        tip = self.preset_combo.itemData(idx, Qt.ItemDataRole.ToolTipRole)
        if isinstance(tip, str) and tip:
            self.preset_combo.setToolTip(tip)
        else:
            self.preset_combo.setToolTip(self.preset_combo.currentText())

    def _clear_preset_combo_selection(self) -> None:
        self._syncing_preset_combo = True
        try:
            self.preset_combo.setPlaceholderText(
                L("Select Preset…", "Επιλογή Προεπιλογής…")
            )
            self.preset_combo.setCurrentIndex(-1)
            self._last_preset_index = -1
        finally:
            self._syncing_preset_combo = False
        self._sync_preset_combo_tooltip()

    def _rebuild_preset_combo(self, *, preserve_current: bool = True) -> None:
        self._syncing_preset_combo = True
        try:
            had_no_selection = preserve_current and (self.preset_combo.currentIndex() < 0)
            current_pid = self.preset_combo.currentData() if preserve_current else None
            self.preset_combo.clear()
            self.preset_combo.setPlaceholderText(
                L("Select Preset…", "Επιλογή Προεπιλογής…")
            )
            view = self.preset_combo.view()
            if view is not None:
                view.ensurePolished()
            fm = view.fontMetrics() if view is not None else self.preset_combo.fontMetrics()
            max_w = 0
            for info in list_presets():
                label = f"[{info.category}] {info.name}"
                idx = self.preset_combo.count()
                self.preset_combo.addItem(label, userData=info.id)
                tip = f"{label}\n{info.description}" if info.description else label
                self.preset_combo.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)
                max_w = max(max_w, fm.horizontalAdvance(label))
            if view is not None:
                view.setMinimumWidth(max(max_w + 48, 280))
            if had_no_selection:
                self.preset_combo.setCurrentIndex(-1)
                self._last_preset_index = -1
            elif isinstance(current_pid, str):
                idx = self.preset_combo.findData(current_pid)
                if idx >= 0:
                    self.preset_combo.setCurrentIndex(idx)
                    self._last_preset_index = idx
        finally:
            self._syncing_preset_combo = False
        self._sync_preset_combo_tooltip()

    def _rebuild_presets_menu(self) -> None:
        self.presets_menu.clear()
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

    def _apply_chrome_translations(self) -> None:
        self._preset_lbl.setText(L("Preset:", "Προεπιλογή:"))
        self._hint_lbl.setText(
            L(
                "Drag RF blocks onto the canvas · Drag between ports to wire · "
                "Drop a block onto a wire to insert inline · Scroll to zoom, Space+Drag to pan",
                "Σύρετε βαθμίδες RF στον καμβά · Σύρετε μεταξύ θυρών για σύνδεση · "
                "Αφήστε βαθμίδα πάνω σε καλώδιο για παρεμβολή · Κύλιση για ζουμ, Space+Σύρσιμο για μετατόπιση",
            )
        )

        # Top-level menu titles (exact EN contracts preserved)
        self.file_menu.setTitle(L("&File", "&Αρχείο"))
        self.edit_menu.setTitle(L("&Edit", "&Επεξεργασία"))
        self.view_menu.setTitle(L("&View", "&Προβολή"))
        self.presets_menu.setTitle(L("&Presets", "&Προεπιλογές"))
        self.math_menu.setTitle(L("&Math", "&Μαθηματικά"))
        self.settings_menu.setTitle(L("&Settings", "&Ρυθμίσεις"))
        self.language_menu.setTitle(L("&Language", "&Γλώσσα"))
        self.help_menu.setTitle(L("&Help", "&Βοήθεια"))

        # File actions
        self.act_new.setText(L("&New Empty Topology", "&Νέα Κενή Τοπολογία"))
        self.act_new.setIconText(L("New", "Νέο"))
        self.act_new.setToolTip(
            L(
                "Clear the canvas to build a custom topology from scratch (Ctrl+N)",
                "Καθαρισμός καμβά για δημιουργία νέας τοπολογίας από την αρχή (Ctrl+N)",
            )
        )
        self.act_open.setText(L("&Open Project (JSON)...", "&Άνοιγμα Έργου (JSON)..."))
        self.act_open.setIconText(L("Open", "Άνοιγ."))
        self.act_open.setToolTip(
            L(
                "Open a saved receiver topology JSON project (Ctrl+O)",
                "Άνοιγμα αποθηκευμένου έργου τοπολογίας JSON (Ctrl+O)",
            )
        )
        self.act_save.setText(L("&Save Project (JSON)", "&Αποθήκευση Έργου (JSON)"))
        self.act_save.setIconText(L("Save", "Αποθ."))
        self.act_save.setToolTip(
            L(
                "Save current receiver topology to JSON (Ctrl+S)",
                "Αποθήκευση τρέχουσας τοπολογίας δέκτη σε JSON (Ctrl+S)",
            )
        )
        self.act_save_as.setText(L("Save Project &As...", "Αποθήκευση Έργου &Ως..."))
        self.act_export_csv.setText(
            L("&Export Metrics && Stages (CSV)...", "&Εξαγωγή Μετρικών && Βαθμίδων (CSV)...")
        )
        self.act_export_csv.setIconText("CSV")
        self.act_export_csv.setToolTip(
            L(
                "Export KPI summary and stage-by-stage breakdown to CSV (Ctrl+Shift+E)",
                "Εξαγωγή σύνοψης KPI και ανάλυσης ανά βαθμίδα σε CSV (Ctrl+Shift+E)",
            )
        )
        self.act_export_png.setText(
            L("Export Active Chart (&PNG)...", "Εξαγωγή Ενεργού Διαγράμματος (&PNG)...")
        )
        self.act_export_schematic.setText(
            L("Export &Schematic (PNG / SVG)...", "Εξαγωγή &Σχηματικού (PNG / SVG)...")
        )
        self.act_export_schematic.setToolTip(
            L(
                "Export the receiver schematic diagram as a PNG image or SVG vector file (Ctrl+Shift+I)",
                "Εξαγωγή του σχηματικού διαγράμματος δέκτη ως εικόνα PNG ή διανυσματικό SVG (Ctrl+Shift+I)",
            )
        )
        self.act_export_report.setText(
            L("Export Lab &Report (HTML / PDF)...", "Εξαγωγή Εργαστηριακής &Αναφοράς (HTML / PDF)...")
        )
        self.act_export_report.setToolTip(
            L(
                "Export a complete lab report with schematic, KPIs, stage table, diagnostics, and charts (Ctrl+Shift+R)",
                "Εξαγωγή πλήρους εργαστηριακής αναφοράς με σχηματικό, KPIs, πίνακα βαθμίδων, διαγνωστικά & διαγράμματα (Ctrl+Shift+R)",
            )
        )
        self.act_quit.setText(L("E&xit", "Έ&ξοδος"))

        # Edit actions
        self.act_undo.setText(L("Undo", "Αναίρεση"))
        self.act_undo.setIconText(L("Undo", "Αναίρ."))
        self.act_redo.setText(L("Redo", "Επανάληψη"))
        self.act_redo.setIconText(L("Redo", "Επαν."))
        self.act_duplicate.setText(L("&Duplicate Block", "&Δημιουργία Αντιγράφου"))
        self.act_duplicate.setToolTip(
            L(
                "Duplicate the selected block on the canvas (Ctrl+D)",
                "Δημιουργία αντιγράφου της επιλεγμένης βαθμίδας στον καμβά (Ctrl+D)",
            )
        )
        self.act_auto_layout.setText(L("Auto-Layout", "Αυτόματη Διάταξη"))
        self.act_auto_layout.setIconText(L("Layout", "Διάτ."))
        self.act_auto_layout.setToolTip(
            L(
                "Arrange signal chain left-to-right and align LOs (Ctrl+L)",
                "Τακτοποίηση αλυσίδας σήματος αριστερά-δεξιά και ευθυγράμμιση LO (Ctrl+L)",
            )
        )
        self.act_move_left.setText(L("Move Left", "Μετακίνηση Αριστερά"))
        self.act_move_left.setIconText(L("← Left", "← Πριν"))
        self.act_move_left.setToolTip(
            L(
                "Swap selected stage upstream / left in the chain (Alt+Left)",
                "Μετακίνηση επιλεγμένης βαθμίδας προς τα αριστερά στην αλυσίδα (Alt+Left)",
            )
        )
        self.act_move_right.setText(L("Move Right", "Μετακίνηση Δεξιά"))
        self.act_move_right.setIconText(L("Right →", "Μετά →"))
        self.act_move_right.setToolTip(
            L(
                "Swap selected stage downstream / right in the chain (Alt+Right)",
                "Μετακίνηση επιλεγμένης βαθμίδας προς τα δεξιά στην αλυσίδα (Alt+Right)",
            )
        )
        self.act_toggle_bypass.setText(L("Bypass / Enable", "Παράκαμψη / Ενεργοποίηση"))
        self.act_toggle_bypass.setIconText(L("Bypass", "Παράκ."))
        self.act_toggle_bypass.setToolTip(
            L(
                "Toggle bypass state for the selected block (Ctrl+B)",
                "Εναλλαγή κατάστασης παράκαμψης για την επιλεγμένη βαθμίδα (Ctrl+B)",
            )
        )
        self.act_delete.setText(L("Delete", "Διαγραφή"))
        self.act_delete.setIconText(L("Delete", "Διαγρ."))
        self.act_delete.setToolTip(
            L(
                "Delete selected blocks or wires (Del / Backspace on canvas)",
                "Διαγραφή επιλεγμένων βαθμίδων ή συνδέσεων (Del / Backspace στον καμβά)",
            )
        )

        # View & Tab actions
        self.act_fit.setText(L("Fit View", "Προσαρμογή Προβολής"))
        self.act_fit.setIconText(L("Fit", "Προσαρμογή"))
        self.act_fit.setToolTip(
            L("Fit full topology to viewport (Ctrl+0)", "Προσαρμογή ολόκληρης της τοπολογίας στο παράθυρο (Ctrl+0)")
        )
        self.act_zoom_out.setText(L("Zoom -", "Σμίκρυνση -"))
        self.act_zoom_in.setText(L("Zoom +", "Μεγέθυνση +"))
        self.act_tab_metrics.setText(L("Metrics && KPIs Tab", "Καρτέλα Μετρικών && KPIs"))
        self.act_tab_diagnostics.setText(L("Diagnostics Tab", "Καρτέλα Διαγνωστικών"))
        self.act_tab_charts.setText(L("Charts Tab", "Καρτέλα Διαγραμμάτων"))
        self.act_tab_scenarios.setText(L("Theory Scenarios Tab", "Καρτέλα Σεναρίων Θεωρίας"))

        # Math, Settings & Help
        self.act_circuit_math.setText(
            L("&Active Circuit Math (LaTeX)...", "&Μαθηματικά Ενεργού Κυκλώματος (LaTeX)...")
        )
        self.act_circuit_math.setIconText(L("Math", "Τύποι"))
        self.act_circuit_math.setToolTip(
            L(
                "Show step-by-step LaTeX mathematical derivations for the active circuit (Ctrl+Shift+M)",
                "Προβολή αναλυτικών μαθηματικών υπολογισμών LaTeX για το ενεργό κύκλωμα (Ctrl+Shift+M)",
            )
        )
        self.act_formula_ref.setText(L("&Formula Reference...", "&Πίνακας Τύπων..."))
        self.act_formula_ref.setToolTip(
            L(
                "Open the RF Noise & Link Margin Formula Reference sheet (F2)",
                "Άνοιγμα του πίνακα τύπων Θορύβου RF & Περιθωρίου Ζεύξης (F2)",
            )
        )
        self.act_light_mode.setText(L("&Light Mode", "&Φωτεινό Θέμα"))
        self.act_light_mode.setToolTip(
            L(
                "Toggle Light Mode / Dark Mode (Dark Mode is default; preference is saved)",
                "Εναλλαγή Φωτεινού / Σκοτεινού Θέματος (το Σκοτεινό Θέμα είναι προεπιλογή και αποθηκεύεται)",
            )
        )
        self.act_about.setText(L(f"&About {APP_NAME}", f"&Σχετικά με το {APP_NAME}"))
        self.act_about.setToolTip(
            L(
                f"Show application, creator, and license details for {APP_NAME}",
                f"Προβολή πληροφοριών εφαρμογής, δημιουργού και άδειας για το {APP_NAME}",
            )
        )
        self.act_shortcuts.setText(
            L("&Keyboard Shortcuts && Quick Guide", "&Συντομεύσεις Πληκτρολογίου && Γρήγορος Οδηγός")
        )

        # Guidance bar buttons & tooltips
        self.guidance_prev_btn.setToolTip(L("Previous diagnostic", "Προηγούμενο διαγνωστικό"))
        self.guidance_next_btn.setToolTip(L("Next diagnostic", "Επόμενο διαγνωστικό"))
        self.guidance_locate_btn.setText(L("Locate", "Εντοπισμός"))
        self.guidance_locate_btn.setToolTip(
            L(
                "Select and focus affected blocks/wires on canvas",
                "Επιλογή και εστίαση των επηρεαζόμενων βαθμίδων/συνδέσεων στον καμβά",
            )
        )
        self.guidance_details_btn.setText(L("Diagnostics", "Διαγνωστικά"))
        self.guidance_details_btn.setToolTip(L("Open Diagnostics tab (Ctrl+2)", "Άνοιγμα καρτέλας Διαγνωστικών (Ctrl+2)"))
        self.guidance_dismiss_btn.setToolTip(
            L("Dismiss banner for current issues", "Απόκρυψη ενημερωτικής γραμμής για τα τρέχοντα θέματα")
        )
        self.status_badge.setToolTip(
            L("Click to view Diagnostics and suggested fixes", "Κλικ για προβολή Διαγνωστικών και προτεινόμενων λύσεων")
        )

        # Bottom tabs
        self.bottom_tabs.setTabText(0, L("Metrics && KPIs", "Μετρικές && KPIs"))
        self._update_diagnostics_tab_title(self.last_report)
        self.bottom_tabs.setTabText(2, L("Charts", "Διαγράμματα"))
        self.bottom_tabs.setTabText(3, L("Theory Scenarios", "Σενάρια Θεωρίας"))

        sb = self.statusBar()
        if sb is not None and sb.currentMessage() in ("Ready", "Έτοιμο", ""):
            sb.showMessage(L("Ready", "Έτοιμο"))

    def _connect_signals(self) -> None:
        self.preset_combo.currentIndexChanged.connect(self._on_preset_combo_changed)
        self.preset_combo.activated.connect(self._on_preset_combo_activated)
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
        self.act_lang_en.triggered.connect(
            lambda _checked=False: self.set_language_mode("en", persist=True)
        )
        self.act_lang_el.triggered.connect(
            lambda _checked=False: self.set_language_mode("el", persist=True)
        )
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
        self.metrics_panel.diagnosticsRequested.connect(self._open_diagnostics_tab)
        self.diagnostics_panel.issueLocateRequested.connect(self._focus_canvas_issue)
        self.charts_panel.exportPngRequested.connect(self.export_chart_png_dialog)
        self.scenarios_panel.loadTopologyRequested.connect(self.load_custom_topology)

    def _update_window_title(self) -> None:
        display_name = translate_topology_name(self.scene.topology.name)
        title = f"{APP_NAME} — {display_name}"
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
        prev_selected_id = self._selected_block_id
        prev_block_ids = set(self.scene.topology.blocks.keys())
        restored_ids = set(topology.blocks.keys()) - prev_block_ids
        # Kratame tin epilogi xristi an yparxei akoma sto snapshot· alliws an epestrepse
        # akrivos ena diagrafmeno block, to epilegoyme gia ameso optiko feedback.
        if prev_selected_id and prev_selected_id in topology.blocks:
            target_selected_id: Optional[str] = prev_selected_id
        elif selected_id and selected_id in topology.blocks:
            target_selected_id = selected_id
        elif len(restored_ids) == 1:
            target_selected_id = next(iter(restored_ids))
        else:
            target_selected_id = None

        # _restoring_history empodizei to load_topology na ksana-katagrapsei to snapshot sto stack.
        self._restoring_history = True
        try:
            self.scene.load_topology(topology, selected_id=target_selected_id)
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
        self._current_file_path = self._history.current_file_path
        self._apply_history_snapshot(topo, selected_id)
        self.statusBar().showMessage(f"{L('Undid:', 'Αναίρεση:')} {undone_label}", 3000)
        return True

    def redo(self) -> bool:
        """Redo the next topology or parameter edit."""
        res = self._history.redo()
        if res is None:
            return False
        topo, selected_id, redone_label = res
        self._current_file_path = self._history.current_file_path
        self._apply_history_snapshot(topo, selected_id)
        self.statusBar().showMessage(f"{L('Redid:', 'Επανάληψη:')} {redone_label}", 3000)
        return True

    def _confirm_discard_changes(self, action_description: str) -> bool:
        """Prompt to save/discard/cancel when visible with unsaved changes."""
        # Otan to parathyro den einai orato (px startup / headless tests), proxwrame xwris modal dialog.
        if not (self.confirm_unsaved_changes and self.is_dirty and self.isVisible()):
            return True
        reply = QMessageBox.question(
            self,
            L("Unsaved Changes", "Μη Αποθηκευμένες Αλλαγές"),
            L(
                f"You have unsaved changes to '{self.scene.topology.name}'.\n"
                f"Do you want to save them before {action_description}?",
                f"Υπάρχουν μη αποθηκευμένες αλλαγές στο '{self.scene.topology.name}'.\n"
                f"Θέλετε να αποθηκευτούν πριν {action_description};",
            ),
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
        if not self._confirm_discard_changes(L("closing", "το κλείσιμο")):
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
        self._history.mark_clean(file_path=target)
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(
            f"{L('Saved project to', 'Αποθηκεύτηκε το έργο στο')} {target.name}", 4000
        )
        return target

    def load_project_file(self, path: str | Path) -> ReceiverTopology:
        """Load a receiver topology from a JSON project file onto the canvas."""
        source = Path(path)
        topo = load_topology_json(source)
        self._clear_preset_combo_selection()
        self._restoring_history = True
        try:
            self.scene.load_topology(topo)
            self.view.fit_to_contents()
            self._current_file_path = source
        finally:
            self._restoring_history = False
        self._history.reset(
            self.scene.topology, label=f"Open {source.name}", file_path=source
        )
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(
            f"{L('Opened project:', 'Ανοίχτηκε έργο:')} {source.name}", 4000
        )
        return topo

    def export_metrics_csv(self, path: str | Path) -> Path:
        """Export current chain analysis results and per-stage KPIs to CSV."""
        if self.last_analysis is None:
            raise ValueError(
                L(
                    "No active simulation results available to export.",
                    "Δεν υπάρχουν ενεργά αποτελέσματα προσομοίωσης προς εξαγωγή.",
                )
            )
        target = Path(path)
        export_analysis_csv(self.last_analysis, target)
        self.statusBar().showMessage(
            f"{L('Exported CSV report to', 'Εξήχθη αναφορά CSV στο')} {target.name}", 4000
        )
        return target

    def export_active_chart_png(self, path: str | Path) -> Path:
        """Export the active Matplotlib analytics view as a PNG image."""
        target = Path(path)
        self.charts_panel.save_figure_png(target)
        self.statusBar().showMessage(
            f"{L('Exported chart PNG to', 'Εξήχθη διάγραμμα PNG στο')} {target.name}", 4000
        )
        return target

    def export_schematic(self, path: str | Path) -> Path:
        """Export the canvas schematic as PNG or SVG based on file extension."""
        target = Path(path)
        if target.suffix.lower() == ".svg":
            self.scene.export_schematic_svg(target)
        else:
            self.scene.export_schematic_png(target)
        self.statusBar().showMessage(
            f"{L('Exported schematic to', 'Εξήχθη σχηματικό στο')} {target.name}", 4000
        )
        return target

    def _report_chart_indices(self) -> tuple[int, ...]:
        # Symperilamvanoume ta proairetika charts (3=LNA, 4=Linearity, 5=Link, 6=Freq Map)
        # mono otan h energa topologia exei ta antistoixa dedomena.
        indices = [0, 1, 2]
        if self.last_analysis is None:
            return tuple(indices)
        if self.last_analysis.lna_comparison is not None:
            indices.append(3)
        if self.last_analysis.linearity is not None:
            indices.append(4)
        if self.last_analysis.link_budget is not None:
            indices.append(5)
        if any(
            st.block_type in (BlockType.MIXER, BlockType.LNB, BlockType.BANDPASS_FILTER)
            for st in self.last_analysis.stages
        ):
            indices.append(6)
        return tuple(indices)

    def export_lab_report_html(self, path: str | Path) -> Path:
        """Export a self-contained HTML lab report with embedded schematic & charts."""
        if self.last_analysis is None:
            raise ValueError(
                L(
                    "No active simulation results available to export.",
                    "Δεν υπάρχουν ενεργά αποτελέσματα προσομοίωσης προς εξαγωγή.",
                )
            )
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
        self.statusBar().showMessage(
            f"{L('Exported HTML lab report to', 'Εξήχθη εργαστηριακή αναφορά HTML στο')} {target.name}",
            4000,
        )
        return target

    def export_lab_report_pdf(self, path: str | Path) -> Path:
        """Export a formatted multi-page A4 PDF lab report."""
        if self.last_analysis is None:
            raise ValueError(
                L(
                    "No active simulation results available to export.",
                    "Δεν υπάρχουν ενεργά αποτελέσματα προσομοίωσης προς εξαγωγή.",
                )
            )
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        schematic_png = self.scene.render_schematic_png_bytes(scale=2.0)
        chart_imgs = self.charts_panel.render_views_png_bytes(
            view_indices=self._report_chart_indices(), dpi=140
        )
        eq_imgs = render_report_equations_pngs()
        # qt_pdf_mode=True prosarmozei to HTML/CSS sto ypo-synolo poy ypostirizei to QTextDocument,
        # wste oi pinakes kai oi eikones na apothikevontai kathara sto A4 PDF tou QPdfWriter.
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
        self.statusBar().showMessage(
            f"{L('Exported PDF lab report to', 'Εξήχθη εργαστηριακή αναφορά PDF στο')} {target.name}",
            4000,
        )
        return target

    def open_project_dialog(self) -> None:
        if not self._confirm_discard_changes(L("opening another project", "το άνοιγμα άλλου έργου")):
            return
        start_dir = str(self._current_file_path.parent) if self._current_file_path else ""
        selected, _ = QFileDialog.getOpenFileName(
            self,
            L("Open Receiver Project", "Άνοιγμα Έργου Δέκτη"),
            start_dir,
            L("Receiver Project (*.json);;All Files (*)", "Έργο Δέκτη (*.json);;Όλα τα Αρχεία (*)"),
        )
        if not selected:
            return
        try:
            self.load_project_file(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("Open Project Failed", "Αποτυχία Ανοίγματος Έργου"), str(exc))

    def save_project(self) -> bool:
        if self._current_file_path is None:
            return self.save_project_as_dialog()
        try:
            self.save_project_file(self._current_file_path)
            return True
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("Save Project Failed", "Αποτυχία Αποθήκευσης Έργου"), str(exc))
            return False

    def save_project_as_dialog(self) -> bool:
        default_path = (
            str(self._current_file_path)
            if self._current_file_path is not None
            else "receiver_project.json"
        )
        selected, _ = QFileDialog.getSaveFileName(
            self,
            L("Save Receiver Project As", "Αποθήκευση Έργου Δέκτη Ως"),
            default_path,
            L("Receiver Project (*.json);;All Files (*)", "Έργο Δέκτη (*.json);;Όλα τα Αρχεία (*)"),
        )
        if not selected:
            return False
        if not Path(selected).suffix:
            selected += ".json"
        try:
            self.save_project_file(selected)
            return True
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("Save Project Failed", "Αποτυχία Αποθήκευσης Έργου"), str(exc))
            return False

    def export_csv_dialog(self) -> None:
        if self.last_analysis is None:
            QMessageBox.information(
                self,
                L("Export CSV Unavailable", "Μη Διαθέσιμη Εξαγωγή CSV"),
                L(
                    "Resolve any blocking errors so a valid simulation exists before exporting CSV.",
                    "Επιλύστε τα σφάλματα αποκλεισμού ώστε να υπάρχει έγκυρη προσομοίωση πριν την εξαγωγή CSV.",
                ),
            )
            return
        selected, _ = QFileDialog.getSaveFileName(
            self,
            L("Export Metrics & Stage Breakdown (CSV)", "Εξαγωγή Μετρικών & Ανάλυσης Βαθμίδων (CSV)"),
            "receiver_analysis.csv",
            L("CSV Files (*.csv);;All Files (*)", "Αρχεία CSV (*.csv);;Όλα τα Αρχεία (*)"),
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".csv"
        try:
            self.export_metrics_csv(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("CSV Export Failed", "Αποτυχία Εξαγωγής CSV"), str(exc))

    def export_chart_png_dialog(self) -> None:
        selected, selected_filter = QFileDialog.getSaveFileName(
            self,
            L("Export Active Chart (PNG)", "Εξαγωγή Ενεργού Διαγράμματος (PNG)"),
            "receiver_chart.png",
            L("PNG Images (*.png);;All Files (*)", "Εικόνες PNG (*.png);;Όλα τα Αρχεία (*)"),
        )
        if not selected:
            return
        suffix = Path(selected).suffix
        if not suffix or ("*.png" in selected_filter and suffix.lower() != ".png"):
            selected += ".png"
        try:
            self.export_active_chart_png(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("PNG Export Failed", "Αποτυχία Εξαγωγής PNG"), str(exc))

    def export_schematic_dialog(self) -> None:
        selected, selected_filter = QFileDialog.getSaveFileName(
            self,
            L("Export Receiver Schematic", "Εξαγωγή Σχηματικού Δέκτη"),
            "receiver_schematic.png",
            L(
                "PNG Image (*.png);;SVG Vector (*.svg);;All Files (*)",
                "Εικόνα PNG (*.png);;Διανυσματικό SVG (*.svg);;Όλα τα Αρχεία (*)",
            ),
        )
        if not selected:
            return
        if not Path(selected).suffix:
            selected += ".svg" if "SVG" in selected_filter else ".png"
        try:
            self.export_schematic(selected)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, L("Schematic Export Failed", "Αποτυχία Εξαγωγής Σχηματικού"), str(exc))

    def export_lab_report_dialog(self) -> None:
        if self.last_analysis is None:
            QMessageBox.information(
                self,
                L("Export Lab Report Unavailable", "Μη Διαθέσιμη Εξαγωγή Αναφοράς"),
                L(
                    "Resolve any blocking errors so a valid simulation exists before exporting a lab report.",
                    "Επιλύστε τα σφάλματα αποκλεισμού ώστε να υπάρχει έγκυρη προσομοίωση πριν την εξαγωγή αναφοράς.",
                ),
            )
            return
        selected, selected_filter = QFileDialog.getSaveFileName(
            self,
            L("Export Receiver Lab Report", "Εξαγωγή Εργαστηριακής Αναφοράς Δέκτη"),
            "receiver_lab_report.pdf",
            L(
                "PDF Report (*.pdf);;HTML Report (*.html);;All Files (*)",
                "Αναφορά PDF (*.pdf);;Αναφορά HTML (*.html);;Όλα τα Αρχεία (*)",
            ),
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
            QMessageBox.warning(
                self, L("Lab Report Export Failed", "Αποτυχία Εξαγωγής Εργαστηριακής Αναφοράς"), str(exc)
            )

    def _show_circuit_math_dialog(self) -> None:
        dlg = CircuitMathDialog(
            self.scene.topology, self.last_analysis, self.last_report, self
        )
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _show_formula_reference_dialog(self) -> None:
        dlg = FormulaReferenceDialog(self)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def _show_shortcuts_dialog(self) -> None:
        guide = L(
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
            "</ul>",
            "<h3>Συντομεύσεις Πληκτρολογίου &amp; Χειρισμός Καμβά</h3>"
            "<ul>"
            "<li><b>Ctrl/Cmd + N</b>: Νέα Κενή Τοπολογία</li>"
            "<li><b>Ctrl/Cmd + O / S / Shift+S</b>: Άνοιγμα / Αποθήκευση / Αποθήκευση Ως Έργου JSON</li>"
            "<li><b>Ctrl/Cmd + Z / Ctrl/Cmd + Y (ή Shift+Z)</b>: Αναίρεση / Επανάληψη</li>"
            "<li><b>Ctrl/Cmd + D</b>: Δημιουργία Αντιγράφου Επιλεγμένης Βαθμίδας</li>"
            "<li><b>Ctrl/Cmd + Shift + E</b>: Εξαγωγή Μετρικών &amp; Βαθμίδων σε CSV</li>"
            "<li><b>Ctrl/Cmd + Shift + P</b>: Εξαγωγή Ενεργού Διαγράμματος Matplotlib σε PNG</li>"
            "<li><b>Ctrl/Cmd + Shift + I</b>: Εξαγωγή Σχηματικού Διαγράμματος (PNG / SVG)</li>"
            "<li><b>Ctrl/Cmd + Shift + R</b>: Εξαγωγή Πλήρους Εργαστηριακής Αναφοράς (HTML / PDF)</li>"
            "<li><b>Ctrl/Cmd + Shift + M</b>: Μαθηματικά Ενεργού Κυκλώματος (LaTeX)</li>"
            "<li><b>Ctrl/Cmd + Shift + T</b>: Εναλλαγή Φωτεινού / Σκοτεινού Θέματος (Ρυθμίσεις)</li>"
            "<li><b>Ctrl/Cmd + L</b>: Αυτόματη Διάταξη Αλυσίδας Δέκτη</li>"
            "<li><b>Alt + Left / Right</b>: Μετακίνηση Επιλεγμένης Βαθμίδας Αριστερά / Δεξιά</li>"
            "<li><b>Ctrl/Cmd + B</b>: Παράκαμψη / Ενεργοποίηση Επιλεγμένης Βαθμίδας</li>"
            "<li><b>Del / Backspace</b> (με εστίαση στον καμβά): Διαγραφή Επιλεγμένης Βαθμίδας ή Καλωδίου</li>"
            "<li><b>Ctrl/Cmd + 0 / + / -</b>: Προσαρμογή / Μεγέθυνση / Σμίκρυνση</li>"
            "<li><b>Ctrl/Cmd + 1..4</b>: Εναλλαγή Καρτελών Μετρικών / Διαγνωστικών / Διαγραμμάτων / Θεωρίας</li>"
            "<li><b>F1 / F2</b>: Συντομεύσεις Πληκτρολογίου / Πίνακας Τύπων RF</li>"
            "<li><b>Space + Σύρσιμο / Ροδέλα Ποντικιού</b>: Μετατόπιση &amp; Ζουμ Καμβά</li>"
            "</ul>",
        )
        QMessageBox.information(
            self,
            L("Keyboard Shortcuts & Quick Guide", "Συντομεύσεις Πληκτρολογίου & Γρήγορος Οδηγός"),
            guide,
        )

    def _show_about_dialog(self) -> None:
        dlg = AboutDialog(self)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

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

        # blockSignals(True) gia na mh xanapyrodoteitai to _on_light_mode_toggled se programmatic sync.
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
            f"color: {COLORS['text_secondary']}; font-weight: 600; font-size: 11.5px; margin-right: 2px;"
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

    def set_language_mode(self, lang: str, *, persist: bool = True) -> str:
        """Apply ``'en'`` or ``'el'`` language live across the entire workbench."""
        normalized = apply_language(lang)
        if persist:
            save_language(normalized)

        for act, code in ((self.act_lang_en, "en"), (self.act_lang_el, "el")):
            was_blocked = act.blockSignals(True)
            try:
                act.setChecked(normalized == code)
            finally:
                act.blockSignals(was_blocked)

        self.retranslate_ui()
        return normalized

    def retranslate_ui(self) -> None:
        """Refresh all menus, toolbars, tabs, canvas, panels, and diagnostics for active language."""
        self._update_window_title()
        self._apply_chrome_translations()
        self._rebuild_preset_combo(preserve_current=True)
        self._rebuild_presets_menu()

        self.view.retranslate_ui()
        self.scene.retranslate_ui()
        self.palette_panel.retranslate_ui()
        self.inspector_panel.retranslate_ui()
        self.metrics_panel.retranslate_ui()
        self.diagnostics_panel.retranslate_ui()
        self.charts_panel.retranslate_ui()
        self.scenarios_panel.retranslate_ui()
        refresh_glossary_widgets(self)
        # rebind_inspector=False: ananewnei metafraseis/diagnostics xwris na xathei to focus tou Inspector.
        self._recompute_and_refresh(rebind_inspector=False)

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
        self._sync_preset_combo_tooltip()

        self._restoring_history = True
        try:
            self.scene.load_topology(topo)
            self.view.fit_to_contents()
            self._current_file_path = None
        finally:
            self._restoring_history = False

        self._history.reset(
            self.scene.topology, label=f"Preset: {topo.name}", file_path=None
        )
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(
            f"{L('Loaded preset:', 'Φορτώθηκε προεπιλογή:')} {translate_topology_name(topo.name, preset_id)}",
            4000,
        )

    def load_custom_topology(self, topology: ReceiverTopology) -> None:
        """Load a scenario or user-supplied ReceiverTopology onto the canvas."""
        self._clear_preset_combo_selection()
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
            file_path=None,
        )
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(
            f"{L('Loaded scenario topology:', 'Φορτώθηκε τοπολογία σεναρίου:')} {topology.name}",
            4000,
        )

    def new_empty_topology(self) -> None:
        """Clear the canvas with a fresh empty ReceiverTopology."""
        self._clear_preset_combo_selection()
        self._restoring_history = True
        try:
            self.scene.load_topology(
                ReceiverTopology(name=L("Custom Receiver", "Προσαρμοσμένος Δέκτης"))
            )
            self.view.reset_zoom()
            self._current_file_path = None
        finally:
            self._restoring_history = False

        self._history.reset(
            self.scene.topology, label="New Empty Topology", file_path=None
        )
        self._update_window_title()
        self._update_toolbar_actions()
        self.statusBar().showMessage(
            L("Created empty receiver topology", "Δημιουργήθηκε κενή τοπολογία δέκτη"), 3000
        )

    def _on_action_new(self) -> None:
        if self._confirm_discard_changes(L("creating a new topology", "τη δημιουργία νέας τοπολογίας")):
            self.new_empty_topology()

    def _on_preset_requested_interactive(self, preset_id: str) -> None:
        if self._confirm_discard_changes(L("loading a preset", "τη φόρτωση προεπιλογής")):
            self.load_preset(preset_id)

    def _on_preset_combo_activated(self, index: int) -> None:
        # H Qt den ekpempei currentIndexChanged an ksanaepilekseis to idio preset index·
        # xreiazomaste to activated() gia na epanaferoume ena dirty preset me confirmation.
        if self._syncing_preset_combo or index < 0:
            return
        if index == self._last_preset_index and self.is_dirty:
            self._on_preset_combo_changed(index)

    def _on_preset_combo_changed(self, index: int) -> None:
        # _syncing_preset_combo apotrepei alerts kata programmatically clear/rebuild tou combo.
        if self._syncing_preset_combo or index < 0:
            return
        preset_id = self.preset_combo.itemData(index)
        if not isinstance(preset_id, str):
            return
        if not self._confirm_discard_changes(L("loading a preset", "τη φόρτωση προεπιλογής")):
            self._syncing_preset_combo = True
            try:
                self.preset_combo.setCurrentIndex(self._last_preset_index)
            finally:
                self._syncing_preset_combo = False
            self._sync_preset_combo_tooltip()
            return
        self._sync_preset_combo_tooltip()
        self.load_preset(preset_id)

    def _unrooted_signal_chain(self) -> list[ReceiverBlock]:
        """Return a linear signal chain of non-antenna, non-LO blocks when no antenna exists."""
        topo = self.scene.topology
        stage_blocks = {
            blk.id: blk
            for blk in topo.blocks.values()
            if blk.block_type not in (BlockType.RX_ANTENNA, BlockType.LOCAL_OSCILLATOR)
        }
        if not stage_blocks:
            return []

        outgoing: dict[str, list[str]] = {}
        has_incoming: set[str] = set()
        for conn in topo.connections:
            if conn.kind != ConnectionKind.SIGNAL:
                continue
            if conn.source_id in stage_blocks and conn.target_id in stage_blocks:
                outgoing.setdefault(conn.source_id, []).append(conn.target_id)
                has_incoming.add(conn.target_id)

        roots = [blk for blk_id, blk in stage_blocks.items() if blk_id not in has_incoming]
        candidates = roots if roots else list(stage_blocks.values())
        start = min(candidates, key=lambda b: (b.position[0], b.position[1]))

        chain: list[ReceiverBlock] = []
        visited: set[str] = set()
        current: Optional[ReceiverBlock] = start
        while current is not None and current.id not in visited:
            visited.add(current.id)
            chain.append(current)
            next_blk: Optional[ReceiverBlock] = None
            for target_id in outgoing.get(current.id, ()):
                if target_id not in visited and target_id in stage_blocks:
                    next_blk = stage_blocks[target_id]
                    break
            current = next_blk
        return chain

    def _first_unconnected_lo(self) -> Optional[LocalOscillatorBlock]:
        topo = self.scene.topology
        connected_lo_ids = {
            c.source_id for c in topo.connections if c.kind == ConnectionKind.LO
        }
        for blk in topo.blocks.values():
            if isinstance(blk, LocalOscillatorBlock) and blk.id not in connected_lo_ids:
                return blk
        return None

    def _first_mixer_without_lo(
        self, preferred_order: list[ReceiverBlock]
    ) -> Optional[ReceiverBlock]:
        topo = self.scene.topology
        seen: set[str] = set()
        for blk in preferred_order:
            seen.add(blk.id)
            if blk.block_type == BlockType.MIXER and (
                topo.get_connected_lo(blk.id, include_disabled=True) is None
            ):
                return blk
        for blk in topo.blocks.values():
            if blk.id in seen:
                continue
            if blk.block_type == BlockType.MIXER and (
                topo.get_connected_lo(blk.id, include_disabled=True) is None
            ):
                return blk
        return None

    def _position_lo_under_mixer(self, lo_id: str, mixer_id: str) -> None:
        lo_item = self.scene.block_items.get(lo_id)
        mix_item = self.scene.block_items.get(mixer_id)
        if lo_item is None or mix_item is None:
            return
        lo_x = (
            round(
                (mix_item.pos().x() + (mix_item.width - lo_item.width) / 2.0)
                / GRID_SIZE
            )
            * GRID_SIZE
        )
        lo_y = mix_item.pos().y() + 160.0
        lo_item.set_pos_silently(QPointF(lo_x, lo_y))
        for wire in self.scene.wire_items.values():
            wire.update_path()

    def _on_quick_add_block(self, block_type: BlockType) -> None:
        """Append a block cleanly via double-click from the left palette."""
        label = f"Add {BLOCK_LABELS.get(block_type, block_type.value)}"
        with self._history_batch(label):
            topo = self.scene.topology
            chain = topo.ordered_signal_chain(include_disabled=True)
            if block_type == BlockType.LOCAL_OSCILLATOR:
                target_mixer = self._first_mixer_without_lo(chain)
                if target_mixer is not None:
                    created = self.scene.add_new_block(
                        block_type,
                        QPointF(
                            target_mixer.position[0] + 14.0,
                            target_mixer.position[1] + 160.0,
                        ),
                        auto_insert_on_wire=False,
                    )
                    self._position_lo_under_mixer(created.id, target_mixer.id)
                    lo_item = self.scene.block_items.get(created.id)
                    mix_item = self.scene.block_items.get(target_mixer.id)
                    if lo_item is not None and mix_item is not None:
                        lo_out = lo_item.ports.get(PortRole.LO_OUT)
                        mix_in = mix_item.ports.get(PortRole.LO_IN)
                        if lo_out is not None and mix_in is not None:
                            self.scene.connect_ports(lo_out, mix_in)
                else:
                    connected_lo_ids = {
                        c.source_id
                        for c in topo.connections
                        if c.kind == ConnectionKind.LO
                    }
                    unconn_count = sum(
                        1
                        for blk in topo.blocks.values()
                        if isinstance(blk, LocalOscillatorBlock)
                        and blk.id not in connected_lo_ids
                    )
                    self.scene.add_new_block(
                        block_type,
                        QPointF(320.0 + unconn_count * 200.0, 360.0),
                        auto_insert_on_wire=False,
                    )
                return

            if block_type == BlockType.RX_ANTENNA:
                antennas = topo.get_antennas()
                if not antennas:
                    loose_chain = self._unrooted_signal_chain()
                    if loose_chain:
                        head = loose_chain[0]
                        # An h arxh tis alysidas einai konta sto x=0, metatopizoume olo to chain
                        # (mazi me tous LO twn Mixers) pros ta deksia gia na xwresei h keraia sta aristera.
                        if head.position[0] < 340.0:
                            dx = round((340.0 - head.position[0]) / GRID_SIZE) * GRID_SIZE
                            shift_ids: set[str] = {blk.id for blk in loose_chain}
                            for blk in loose_chain:
                                if blk.block_type == BlockType.MIXER:
                                    lo_blk = topo.get_connected_lo(
                                        blk.id, include_disabled=True
                                    )
                                    if lo_blk is not None:
                                        shift_ids.add(lo_blk.id)
                            for blk_id in shift_ids:
                                item = self.scene.block_items.get(blk_id)
                                if item is not None:
                                    item.set_pos_silently(
                                        QPointF(item.pos().x() + dx, item.pos().y())
                                    )
                            for wire in self.scene.wire_items.values():
                                wire.update_path()
                            ant_pos = QPointF(80.0, head.position[1])
                        else:
                            ant_pos = QPointF(head.position[0] - 260.0, head.position[1])
                        created = self.scene.add_new_block(
                            block_type, ant_pos, auto_insert_on_wire=False
                        )
                        ant_item = self.scene.block_items.get(created.id)
                        head_item = self.scene.block_items.get(head.id)
                        if ant_item is not None and head_item is not None:
                            src_p = ant_item.ports.get(PortRole.SIGNAL_OUT)
                            dst_p = head_item.ports.get(PortRole.SIGNAL_IN)
                            if src_p is not None and dst_p is not None:
                                self.scene.connect_ports(src_p, dst_p)
                    else:
                        self.scene.add_new_block(
                            block_type, QPointF(80.0, 200.0), auto_insert_on_wire=False
                        )
                else:
                    self.scene.add_new_block(
                        block_type,
                        QPointF(80.0, 200.0 + len(antennas) * 160.0),
                        auto_insert_on_wire=False,
                    )
                return

            active_chain = chain if chain else self._unrooted_signal_chain()
            if active_chain:
                last = active_chain[-1]
                new_pos = QPointF(last.position[0] + 260.0, last.position[1])
                created = self.scene.add_new_block(
                    block_type, new_pos, auto_insert_on_wire=False
                )
                src_item = self.scene.block_items.get(last.id)
                dst_item = self.scene.block_items.get(created.id)
                if src_item is not None and dst_item is not None:
                    src_p = src_item.ports.get(PortRole.SIGNAL_OUT)
                    dst_p = dst_item.ports.get(PortRole.SIGNAL_IN)
                    if src_p is not None and dst_p is not None:
                        self.scene.connect_ports(src_p, dst_p)
            else:
                created = self.scene.add_new_block(
                    block_type, QPointF(80.0, 200.0), auto_insert_on_wire=False
                )

            if block_type == BlockType.MIXER:
                lo_blk = self._first_unconnected_lo()
                if lo_blk is not None:
                    self._position_lo_under_mixer(lo_blk.id, created.id)
                    lo_item = self.scene.block_items.get(lo_blk.id)
                    mix_item = self.scene.block_items.get(created.id)
                    if lo_item is not None and mix_item is not None:
                        lo_out = lo_item.ports.get(PortRole.LO_OUT)
                        mix_in = mix_item.ports.get(PortRole.LO_IN)
                        if lo_out is not None and mix_in is not None:
                            self.scene.connect_ports(lo_out, mix_in)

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
        self.guidance_prev_btn.setObjectName("compactIconButton")
        self.guidance_prev_btn.setFixedSize(26, 24)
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
        self.guidance_next_btn.setObjectName("compactIconButton")
        self.guidance_next_btn.setFixedSize(26, 24)
        self.guidance_next_btn.setToolTip("Next diagnostic")
        self.guidance_next_btn.clicked.connect(lambda: self._step_guidance_issue(1))
        layout.addWidget(self.guidance_next_btn)

        self.guidance_locate_btn = QPushButton("Locate")
        self.guidance_locate_btn.setObjectName("compactButton")
        self.guidance_locate_btn.setFixedHeight(24)
        self.guidance_locate_btn.setToolTip("Select and focus affected blocks/wires on canvas")
        self.guidance_locate_btn.clicked.connect(self._locate_current_guidance_issue)
        layout.addWidget(self.guidance_locate_btn)

        self.guidance_details_btn = QPushButton("Diagnostics")
        self.guidance_details_btn.setObjectName("compactButton")
        self.guidance_details_btn.setFixedHeight(24)
        self.guidance_details_btn.setToolTip("Open Diagnostics tab (Ctrl+2)")
        self.guidance_details_btn.clicked.connect(self._open_diagnostics_tab)
        layout.addWidget(self.guidance_details_btn)

        self.guidance_dismiss_btn = QPushButton("×")
        self.guidance_dismiss_btn.setObjectName("compactIconButton")
        self.guidance_dismiss_btn.setFixedSize(26, 24)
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
        # Modulo gia wrap-around stepping (apo teleytaio sfalma epistrefei sto prwto).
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
        # Dipli leitourgia: prosorino _wiring_tip (eksafanizetai me timer 7s) exei proteraiotita
        # enanti twn monimwn validation diagnostics (poy exoyn prev/next kai Locate).
        if self._wiring_tip is not None:
            title, suggestion = self._wiring_tip
            accent = COLORS["accent"]
            self.guidance_bar.setStyleSheet(
                f"QFrame#canvasGuidanceBar {{ background-color: {COLORS['info_bg']}; "
                f"border-bottom: 1px solid {COLORS['border']}; border-left: 4px solid {accent}; }}"
            )
            self.guidance_sev_lbl.setText(L("WIRING TIP", "ΥΠΟΔΕΙΞΗ ΣΥΝΔΕΣΗΣ"))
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
            sev_txt, sev_color, bg_col = (
                L("ERROR", "ΣΦΑΛΜΑ"),
                COLORS["error"],
                COLORS["error_bg"],
            )
        else:
            sev_txt, sev_color, bg_col = (
                L("WARNING", "ΠΡΟΕΙΔΟΠΟΙΗΣΗ"),
                COLORS["warning"],
                COLORS["warning_bg"],
            )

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
            f"<b style='color:{COLORS['accent']};'>{L('Suggested fix:', 'Προτεινόμενη λύση:')}</b> "
            f"{html.escape(sugg_text)}</span>"
        )
        tip_lines = [issue.title]
        if issue.location:
            tip_lines.append(f"{L('Location:', 'Θέση:')} {issue.location}")
        tip_lines.append(issue.message)
        if issue.suggestion:
            tip_lines.append(f"{L('Suggested fix:', 'Προτεινόμενη λύση:')} {issue.suggestion}")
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
            # merge_key ana (block, focused widget): synexomena steps sto idio spinbox
            # synenwnontai se ena Undo entry, enw allagh pediou xekina neo bhma.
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
            L(f"Undo {undo_lbl} (Ctrl+Z)", f"Αναίρεση {undo_lbl} (Ctrl+Z)")
            if undo_lbl
            else L("Nothing to undo (Ctrl+Z)", "Τίποτα για αναίρεση (Ctrl+Z)")
        )

        self.act_redo.setEnabled(self._history.can_redo)
        redo_lbl = self._history.redo_label
        self.act_redo.setToolTip(
            L(f"Redo {redo_lbl} (Ctrl+Y / Ctrl+Shift+Z)", f"Επανάληψη {redo_lbl} (Ctrl+Y / Ctrl+Shift+Z)")
            if redo_lbl
            else L("Nothing to redo (Ctrl+Y)", "Τίποτα για επανάληψη (Ctrl+Y)")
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
        # Kentriko reactive pipeline: validate -> analyze -> enhmerwsh scene, badge,
        # inspector, bottom tabs, guidance bar kai toolbar actions.
        report = validate_topology(self.scene.topology)
        analysis: Optional[ChainAnalysisResult] = None
        if report.can_simulate:
            try:
                analysis = analyze_topology(self.scene.topology)
            except (ValueError, OverflowError, ZeroDivisionError):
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

        # Sig check: to dismiss krivei mono ta yparxonta themata· opoiodipote neo/allagmeno
        # diagnostic ksanamfanizei automatika to guidance bar.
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
        arch_full = (
            translate_architecture(analysis.architecture_type)
            if analysis is not None
            else L("No Simulation", "Χωρίς Προσομοίωση")
        )
        arch_pill = arch_full.replace(" Υποβιβασμός Συχνότητας", " Υποβιβασμός")
        err_n = len(report.errors)
        warn_n = len(report.warnings)

        if err_n > 0:
            text = L(
                f"{err_n} Error(s) · {arch_full}",
                f"{err_n} {'Σφάλμα' if err_n == 1 else 'Σφάλματα'} · {arch_pill}",
            )
            fg, bg, bd = COLORS["badge_err_fg"], COLORS["badge_err_bg"], COLORS["error"]
        elif warn_n > 0:
            text = L(
                f"{warn_n} Warning(s) · {arch_full}",
                f"{warn_n} Προειδ. · {arch_pill}",
            )
            fg, bg, bd = COLORS["badge_warn_fg"], COLORS["badge_warn_bg"], COLORS["warning"]
        else:
            text = L(f"Valid · {arch_full}", f"Έγκυρο · {arch_pill}")
            fg, bg, bd = COLORS["badge_ok_fg"], COLORS["badge_ok_bg"], COLORS["ok"]

        self.status_badge.setText(text)
        self.status_badge.setToolTip(
            f"{arch_full}\n"
            + L(
                "Click to view Diagnostics and suggested fixes",
                "Κλικ για προβολή Διαγνωστικών και προτεινόμενων λύσεων",
            )
        )
        self.status_badge.adjustSize()
        self.status_badge.setStyleSheet(
            f"QPushButton {{ color: {fg}; background-color: {bg}; border: 1px solid {bd}; "
            "border-radius: 12px; padding: 3px 9px; font-size: 11px; font-weight: 600; } "
            f"QPushButton:hover {{ border: 1px solid {fg}; }}"
        )

    def _update_diagnostics_tab_title(
        self, report: Optional[ValidationReport]
    ) -> None:
        base = L("Diagnostics", "Διαγνωστικά")
        if report is None:
            self.bottom_tabs.setTabText(1, base)
        elif not report.issues:
            self.bottom_tabs.setTabText(1, f"{base} (0)")
        elif not report.errors and not report.warnings:
            self.bottom_tabs.setTabText(
                1, f"{base} ({len(report.issues)} {L('info', 'πληρ.')})"
            )
        else:
            self.bottom_tabs.setTabText(1, f"{base} ({len(report.issues)})")

    def _update_bottom_tabs(
        self, report: ValidationReport, analysis: Optional[ChainAnalysisResult]
    ) -> None:
        self.metrics_panel.update_metrics(analysis, report)
        self.diagnostics_panel.update_report(report)
        self.charts_panel.update_charts(self.scene.topology, analysis)
        self._update_diagnostics_tab_title(report)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        # One-time singleShot(0) meta to prwto showEvent: perimenoyme na oloklirwthei to
        # layout pass ths Qt wste to viewport na exei pragmatikes diastaseis gia to auto-fit.
        if not getattr(self, "_initial_fit_done", False):
            self._initial_fit_done = True
            QTimer.singleShot(0, self.view.fit_to_contents)
