"""Modern dark RF-workbench color theme, fonts, and Qt stylesheet helpers."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from src.engine.models import BlockType

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication


COLORS: dict[str, str] = {
    "bg_canvas": "#0F172A",
    "bg_surface": "#111C2E",
    "bg_card": "#1E293B",
    "bg_card_alt": "#162235",
    "bg_hover": "#26354D",
    "bg_pressed": "#1B283C",
    "border": "#2B3A52",
    "border_strong": "#3B4F6E",
    "text_primary": "#F1F5F9",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "accent": "#38BDF8",
    "accent_soft": "#0EA5E9",
    "signal_wire": "#38BDF8",
    "lo_wire": "#F472B6",
    "ok": "#10B981",
    "warning": "#F59E0B",
    "error": "#EF4444",
    "info": "#38BDF8",
    "grid_dot": "#1E2D45",
}


BLOCK_COLORS: dict[BlockType, str] = {
    BlockType.RX_ANTENNA: "#38BDF8",
    BlockType.DIPLEXER_OMT: "#FB923C",
    BlockType.LNA: "#10B981",
    BlockType.LNB: "#34D399",
    BlockType.BANDPASS_FILTER: "#2DD4BF",
    BlockType.CABLE: "#F59E0B",
    BlockType.MIXER: "#A78BFA",
    BlockType.LOCAL_OSCILLATOR: "#F472B6",
    BlockType.IF_AMPLIFIER: "#60A5FA",
}


BLOCK_LABELS: dict[BlockType, str] = {
    BlockType.RX_ANTENNA: "Rx Antenna",
    BlockType.DIPLEXER_OMT: "Diplexer / OMT",
    BlockType.LNA: "LNA",
    BlockType.LNB: "LNB",
    BlockType.BANDPASS_FILTER: "Band-Pass Filter",
    BlockType.CABLE: "Cable / Lossy Line",
    BlockType.MIXER: "Mixer",
    BlockType.LOCAL_OSCILLATOR: "Local Oscillator",
    BlockType.IF_AMPLIFIER: "IF Amplifier",
}


def get_ui_font_family() -> str:
    """Return a clean cross-platform sans-serif UI font family."""
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "Helvetica Neue"
    return "DejaVu Sans"


def get_mono_font_family() -> str:
    """Return a clean cross-platform monospace font family for RF telemetry."""
    if sys.platform == "win32":
        return "Consolas"
    if sys.platform == "darwin":
        return "Menlo"
    return "DejaVu Sans Mono"


def build_dark_stylesheet() -> str:
    """Construct the global QSS dark RF-workbench stylesheet."""
    ui_font = get_ui_font_family()
    mono_font = get_mono_font_family()
    c = COLORS
    return f"""
    QMainWindow, QDialog {{
        background-color: {c["bg_canvas"]};
        color: {c["text_primary"]};
        font-family: "{ui_font}";
        font-size: 13px;
    }}

    QWidget {{
        color: {c["text_primary"]};
        font-family: "{ui_font}";
    }}

    QToolBar {{
        background-color: {c["bg_surface"]};
        border-bottom: 1px solid {c["border"]};
        spacing: 6px;
        padding: 6px 10px;
    }}

    QToolBar::separator {{
        background-color: {c["border"]};
        width: 1px;
        margin: 4px 6px;
    }}

    QToolButton, QPushButton {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 5px 11px;
        font-size: 12px;
        font-weight: 500;
    }}

    QToolButton:hover, QPushButton:hover {{
        background-color: {c["bg_hover"]};
        border-color: {c["border_strong"]};
    }}

    QToolButton:pressed, QPushButton:pressed {{
        background-color: {c["bg_pressed"]};
    }}

    QToolButton:disabled, QPushButton:disabled {{
        color: {c["text_muted"]};
        background-color: {c["bg_card_alt"]};
        border-color: {c["bg_card"]};
    }}

    QPushButton#primaryButton {{
        background-color: #0284C7;
        border-color: #0EA5E9;
        color: #FFFFFF;
        font-weight: 600;
    }}

    QPushButton#primaryButton:hover {{
        background-color: #0369A1;
    }}

    QPushButton#dangerButton {{
        background-color: #3B1820;
        border-color: #7F1D1D;
        color: #FCA5A5;
    }}

    QPushButton#dangerButton:hover {{
        background-color: #4C1D28;
        border-color: {c["error"]};
    }}

    QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 5px 9px;
        min-height: 22px;
        selection-background-color: #0284C7;
    }}

    QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
        border-color: {c["border_strong"]};
    }}

    QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {c["accent"]};
    }}

    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}

    QComboBox QAbstractItemView {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border_strong"]};
        selection-background-color: #0284C7;
        outline: none;
    }}

    QSplitter::handle {{
        background-color: {c["border"]};
    }}

    QSplitter::handle:horizontal {{
        width: 2px;
    }}

    QSplitter::handle:vertical {{
        height: 2px;
    }}

    QSplitter::handle:hover {{
        background-color: {c["accent"]};
    }}

    QTabWidget::pane {{
        border: 1px solid {c["border"]};
        background-color: {c["bg_surface"]};
        border-radius: 6px;
        top: -1px;
    }}

    QTabBar::tab {{
        background-color: {c["bg_card_alt"]};
        color: {c["text_secondary"]};
        border: 1px solid {c["border"]};
        border-bottom: none;
        padding: 6px 14px;
        margin-right: 3px;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        font-weight: 500;
    }}

    QTabBar::tab:selected {{
        background-color: {c["bg_surface"]};
        color: {c["text_primary"]};
        border-color: {c["border_strong"]};
    }}

    QTabBar::tab:hover:!selected {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
    }}

    QScrollArea {{
        border: none;
        background-color: transparent;
    }}

    QScrollBar:vertical {{
        background-color: {c["bg_surface"]};
        width: 9px;
        margin: 0px;
    }}

    QScrollBar::handle:vertical {{
        background-color: {c["border_strong"]};
        min-height: 24px;
        border-radius: 4px;
    }}

    QScrollBar::handle:vertical:hover {{
        background-color: {c["text_muted"]};
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}

    QScrollBar:horizontal {{
        background-color: {c["bg_surface"]};
        height: 9px;
        margin: 0px;
    }}

    QScrollBar::handle:horizontal {{
        background-color: {c["border_strong"]};
        min-width: 24px;
        border-radius: 4px;
    }}

    QScrollBar::handle:horizontal:hover {{
        background-color: {c["text_muted"]};
    }}

    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}

    QStatusBar {{
        background-color: {c["bg_surface"]};
        color: {c["text_secondary"]};
        border-top: 1px solid {c["border"]};
        font-size: 12px;
    }}

    QMenu {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border_strong"]};
        padding: 4px;
        border-radius: 6px;
    }}

    QMenu::item {{
        padding: 6px 18px;
        border-radius: 4px;
    }}

    QMenu::item:selected {{
        background-color: #0284C7;
        color: #FFFFFF;
    }}

    QMenu::separator {{
        height: 1px;
        background-color: {c["border"]};
        margin: 4px 6px;
    }}

    QToolTip {{
        background-color: #0B1220;
        color: {c["text_primary"]};
        border: 1px solid {c["border_strong"]};
        padding: 8px 10px;
        border-radius: 7px;
        font-size: 12px;
    }}

    QLabel[glossary="true"] {{
        border-bottom: 1px dotted {c["border_strong"]};
        padding-bottom: 1px;
    }}

    QLabel[glossary="true"]:hover {{
        color: {c["accent"]};
        border-bottom: 1px solid {c["accent"]};
    }}

    QFrame#panelSurface {{
        background-color: {c["bg_surface"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
    }}

    QFrame#elevatedCard {{
        background-color: {c["bg_card"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
    }}

    QLabel#sectionHeader {{
        color: {c["text_secondary"]};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.7px;
    }}

    QLabel#monoTelemetry {{
        font-family: "{mono_font}";
        font-size: 12px;
    }}

    QGroupBox {{
        background-color: {c["bg_card_alt"]};
        border: 1px solid {c["border"]};
        border-radius: 8px;
        margin-top: 12px;
        padding: 12px 10px 10px 10px;
        font-weight: 600;
        color: {c["text_secondary"]};
    }}

    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 6px;
        color: {c["text_secondary"]};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}

    QCheckBox, QRadioButton {{
        spacing: 7px;
        color: {c["text_primary"]};
        background-color: transparent;
    }}

    QCheckBox::indicator, QRadioButton::indicator {{
        width: 15px;
        height: 15px;
        border: 1px solid {c["border_strong"]};
        background-color: {c["bg_card"]};
    }}

    QCheckBox::indicator {{
        border-radius: 4px;
    }}

    QRadioButton::indicator {{
        border-radius: 8px;
    }}

    QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
        border-color: {c["accent"]};
    }}

    QCheckBox::indicator:checked {{
        background-color: {c["accent_soft"]};
        border-color: {c["accent"]};
    }}

    QRadioButton::indicator:checked {{
        background-color: {c["accent"]};
        border: 3px solid {c["bg_card"]};
    }}

    QTableWidget {{
        background-color: {c["bg_canvas"]};
        alternate-background-color: {c["bg_card_alt"]};
        color: {c["text_primary"]};
        gridline-color: {c["border"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        selection-background-color: #0C4A6E;
        selection-color: #F8FAFC;
        font-size: 12px;
    }}

    QTableWidget::item {{
        padding: 5px 8px;
        border-bottom: 1px solid {c["border"]};
    }}

    QHeaderView::section {{
        background-color: {c["bg_card"]};
        color: {c["text_secondary"]};
        border: none;
        border-right: 1px solid {c["border"]};
        border-bottom: 1px solid {c["border_strong"]};
        padding: 6px 8px;
        font-size: 11px;
        font-weight: 700;
    }}

    QTableCornerButton::section {{
        background-color: {c["bg_card"]};
        border: none;
        border-right: 1px solid {c["border"]};
        border-bottom: 1px solid {c["border_strong"]};
    }}

    QPlainTextEdit {{
        background-color: {c["bg_canvas"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 6px 8px;
        selection-background-color: #0284C7;
        font-family: "{mono_font}";
        font-size: 11px;
    }}

    QTextBrowser {{
        background-color: {c["bg_canvas"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 6px 8px;
        selection-background-color: #0284C7;
    }}

    QMenuBar {{
        background-color: {c["bg_surface"]};
        color: {c["text_primary"]};
        border-bottom: 1px solid {c["border"]};
        padding: 2px 6px;
        spacing: 4px;
    }}

    QMenuBar::item {{
        background-color: transparent;
        padding: 5px 10px;
        border-radius: 5px;
    }}

    QMenuBar::item:selected {{
        background-color: {c["bg_hover"]};
        color: {c["text_primary"]};
    }}

    QMenuBar::item:pressed {{
        background-color: #0284C7;
        color: #FFFFFF;
    }}

    QMessageBox {{
        background-color: {c["bg_surface"]};
        color: {c["text_primary"]};
    }}

    QMessageBox QLabel {{
        color: {c["text_primary"]};
        font-size: 12px;
    }}
    """


def apply_theme(app: "QApplication") -> None:
    """Apply Fusion style, dark palette, and global RF-workbench stylesheet."""
    from PySide6.QtGui import QColor, QFont, QPalette

    app.setStyle("Fusion")
    app.setFont(QFont(get_ui_font_family(), 10))

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["bg_canvas"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(COLORS["bg_card"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(COLORS["bg_surface"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#0B1220"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(COLORS["bg_card"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0284C7"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)

    app.setStyleSheet(build_dark_stylesheet())
