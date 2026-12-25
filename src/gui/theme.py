"""Dark and light RF-workbench color themes, fonts, persistence, and stylesheets."""

from __future__ import annotations

from contextlib import contextmanager
import sys
from typing import TYPE_CHECKING, Iterator

from src import APP_LAB, APP_NAME
from src.engine.models import BlockType
from src.i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_SETTINGS_KEY,
    get_block_labels,
    normalize_language,
    set_language,
)

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication


THEME_SETTINGS_KEY = "ui/theme"
DEFAULT_THEME_MODE = "dark"

DARK_COLORS: dict[str, str] = {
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
    "math_ink": "#E0F2FE",
    "tooltip_bg": "#0B1220",
    "canvas_card_bg": "#172336",
    "canvas_card_hover": "#1E2C42",
    "canvas_card_footer": "#0D1526",
    "port_border": "#0F172A",
    "wire_pill_bg": "#0B1324",
    "overlay_bg": "rgba(17, 28, 46, 225)",
    "error_bg": "#24131B",
    "warning_bg": "#241D12",
    "info_bg": "#0D2236",
    "ok_bg": "#0D221D",
    "lna_card_bg": "#0D2229",
    "badge_err_fg": "#FCA5A5",
    "badge_err_bg": "#3B1820",
    "badge_warn_fg": "#FCD34D",
    "badge_warn_bg": "#332611",
    "badge_ok_fg": "#6EE7B7",
    "badge_ok_bg": "#103026",
    "danger_bg": "#3B1820",
    "danger_hover": "#4C1D28",
    "danger_border": "#7F1D1D",
    "danger_fg": "#FCA5A5",
    "table_sel_bg": "#0C4A6E",
    "table_sel_fg": "#F8FAFC",
    "accent_badge_bg": "#0C4A6E",
    "accent_badge_fg": "#E0F2FE",
    "selection_bg": "#0284C7",
    "primary_btn_bg": "#0284C7",
    "primary_btn_hover": "#0369A1",
    "primary_btn_border": "#0EA5E9",
    "primary_btn_fg": "#FFFFFF",
    "kpi_purple": "#A78BFA",
    "kpi_purple_val": "#C4B5FD",
    "kpi_blue": "#60A5FA",
    "dominant_fg": "#FBBF24",
    "marker_edge": "#FFFFFF",
    "bar_without_lna": "#F87171",
    "shadow_color": "#000000",
}

LIGHT_COLORS: dict[str, str] = {
    "bg_canvas": "#F8FAFC",
    "bg_surface": "#FFFFFF",
    "bg_card": "#F1F5F9",
    "bg_card_alt": "#E2E8F0",
    "bg_hover": "#E2E8F0",
    "bg_pressed": "#CBD5E1",
    "border": "#CBD5E1",
    "border_strong": "#94A3B8",
    "text_primary": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#64748B",
    "accent": "#0284C7",
    "accent_soft": "#0EA5E9",
    "signal_wire": "#0284C7",
    "lo_wire": "#DB2777",
    "ok": "#059669",
    "warning": "#D97706",
    "error": "#DC2626",
    "info": "#0284C7",
    "grid_dot": "#CBD5E1",
    "math_ink": "#0F172A",
    "tooltip_bg": "#FFFFFF",
    "canvas_card_bg": "#FFFFFF",
    "canvas_card_hover": "#F8FAFC",
    "canvas_card_footer": "#F1F5F9",
    "port_border": "#FFFFFF",
    "wire_pill_bg": "#FFFFFF",
    "overlay_bg": "rgba(255, 255, 255, 232)",
    "error_bg": "#FEF2F2",
    "warning_bg": "#FFFBEB",
    "info_bg": "#F0F9FF",
    "ok_bg": "#ECFDF5",
    "lna_card_bg": "#ECFEFF",
    "badge_err_fg": "#991B1B",
    "badge_err_bg": "#FEE2E2",
    "badge_warn_fg": "#92400E",
    "badge_warn_bg": "#FEF3C7",
    "badge_ok_fg": "#065F46",
    "badge_ok_bg": "#D1FAE5",
    "danger_bg": "#FEE2E2",
    "danger_hover": "#FECACA",
    "danger_border": "#FCA5A5",
    "danger_fg": "#991B1B",
    "table_sel_bg": "#BAE6FD",
    "table_sel_fg": "#0F172A",
    "accent_badge_bg": "#E0F2FE",
    "accent_badge_fg": "#0369A1",
    "selection_bg": "#0284C7",
    "primary_btn_bg": "#0284C7",
    "primary_btn_hover": "#0369A1",
    "primary_btn_border": "#0284C7",
    "primary_btn_fg": "#FFFFFF",
    "kpi_purple": "#7C3AED",
    "kpi_purple_val": "#6D28D9",
    "kpi_blue": "#2563EB",
    "dominant_fg": "#B45309",
    "marker_edge": "#0F172A",
    "bar_without_lna": "#DC2626",
    "shadow_color": "#64748B",
}

# Krateitai ena koino dict object (enhmerwnetai in-place sto apply_theme) wste osa
# modules ekanan `from src.gui.theme import COLORS` na vlepoyn panta to energo thema.
COLORS: dict[str, str] = dict(DARK_COLORS)

DARK_BLOCK_COLORS: dict[BlockType, str] = {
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

LIGHT_BLOCK_COLORS: dict[BlockType, str] = {
    BlockType.RX_ANTENNA: "#0284C7",
    BlockType.DIPLEXER_OMT: "#EA580C",
    BlockType.LNA: "#059669",
    BlockType.LNB: "#0D9488",
    BlockType.BANDPASS_FILTER: "#0F766E",
    BlockType.CABLE: "#D97706",
    BlockType.MIXER: "#7C3AED",
    BlockType.LOCAL_OSCILLATOR: "#DB2777",
    BlockType.IF_AMPLIFIER: "#2563EB",
}

# Antistoixa in-place mutation gia ta xrwmata kathe BlockType meta apo live theme switch.
BLOCK_COLORS: dict[BlockType, str] = dict(DARK_BLOCK_COLORS)

_CURRENT_THEME_MODE: str = DEFAULT_THEME_MODE


def normalize_theme_mode(mode: object) -> str:
    """Normalize an arbitrary theme identifier to ``'dark'`` or ``'light'``."""
    if isinstance(mode, str) and mode.strip().lower() == "light":
        return "light"
    return "dark"


def get_theme_mode() -> str:
    """Return the active GUI theme mode (``'dark'`` or ``'light'``)."""
    return _CURRENT_THEME_MODE


def load_saved_theme_mode() -> str:
    """Read the persisted user theme preference from QSettings (defaults to dark)."""
    from PySide6.QtCore import QSettings

    settings = QSettings(APP_LAB, APP_NAME)
    return normalize_theme_mode(settings.value(THEME_SETTINGS_KEY, DEFAULT_THEME_MODE))


def save_theme_mode(mode: str) -> str:
    """Persist the chosen theme mode to QSettings and return the normalized value."""
    from PySide6.QtCore import QSettings

    normalized = normalize_theme_mode(mode)
    settings = QSettings(APP_LAB, APP_NAME)
    settings.setValue(THEME_SETTINGS_KEY, normalized)
    # Rhto sync() gia ameso flush se disk/plist/registry (na mh xathei se grigoro close).
    settings.sync()
    return normalized


def load_saved_language() -> str:
    """Read the persisted UI language preference from QSettings (defaults to English)."""
    from PySide6.QtCore import QSettings

    settings = QSettings(APP_LAB, APP_NAME)
    return normalize_language(settings.value(LANGUAGE_SETTINGS_KEY, DEFAULT_LANGUAGE))


def save_language(lang: str) -> str:
    """Persist the chosen language code to QSettings and return the normalized value."""
    from PySide6.QtCore import QSettings

    normalized = normalize_language(lang)
    settings = QSettings(APP_LAB, APP_NAME)
    settings.setValue(LANGUAGE_SETTINGS_KEY, normalized)
    # Rhto sync() oste h glossa na epivevaiwnetai amesa sthn epomenh ekkinhsh.
    settings.sync()
    return normalized


# In-place update opws sta COLORS, gia na mh menoyn stale labels se palia imports.
BLOCK_LABELS: dict[BlockType, str] = get_block_labels(DEFAULT_LANGUAGE)


def apply_language(lang: str = DEFAULT_LANGUAGE) -> str:
    """Apply ``'en'`` or ``'el'`` across engine i18n state and in-place ``BLOCK_LABELS``."""
    normalized = set_language(lang)
    BLOCK_LABELS.update(get_block_labels(normalized))
    return normalized


def get_ui_font_family() -> str:
    """Return a clean cross-platform sans-serif UI font family."""
    # Cross-platform fallbacks oste to layout/padding na menei synepes se Win/macOS/Linux.
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "Helvetica Neue"
    return "DejaVu Sans"


def get_mono_font_family() -> str:
    """Return a clean cross-platform monospace font family for RF telemetry."""
    # Monospace gia na eythygrammizontai sthles dB/K/Hz kai telemetry pills xwris jitter.
    if sys.platform == "win32":
        return "Consolas"
    if sys.platform == "darwin":
        return "Menlo"
    return "DejaVu Sans Mono"


def build_stylesheet(mode: str | None = None) -> str:
    """Construct the global QSS RF-workbench stylesheet for dark or light mode."""
    ui_font = get_ui_font_family()
    mono_font = get_mono_font_family()
    # Otan dinetai rito mode epilegoyme paletta xwris na allaxoyme to global COLORS.
    # Shmeiosi QSS: ta #compactIconButton / #compactButton mhdhenizoyn/mikrainoyn to
    # default padding wste mikra koumpia (zoom/guidance bar) na mhn kovoyn symbola,
    # kai to QLabel[glossary="true"] anoigei dotted underline sta educational hover labels.
    if mode is None:
        c = COLORS
    else:
        c = LIGHT_COLORS if normalize_theme_mode(mode) == "light" else DARK_COLORS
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
        spacing: 4px;
        padding: 5px 8px;
    }}

    QToolBar QToolButton {{
        padding: 4px 8px;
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
        background-color: {c["primary_btn_bg"]};
        border-color: {c["primary_btn_border"]};
        color: {c["primary_btn_fg"]};
        font-weight: 600;
    }}

    QPushButton#primaryButton:hover {{
        background-color: {c["primary_btn_hover"]};
    }}

    QPushButton#dangerButton {{
        background-color: {c["danger_bg"]};
        border-color: {c["danger_border"]};
        color: {c["danger_fg"]};
        padding: 4px 8px;
    }}

    QPushButton#dangerButton:hover {{
        background-color: {c["danger_hover"]};
        border-color: {c["error"]};
    }}

    QPushButton#compactIconButton {{
        padding: 0px;
        min-width: 24px;
        min-height: 22px;
        font-weight: 700;
    }}

    QPushButton#compactButton {{
        padding: 3px 7px;
        font-size: 11.5px;
    }}

    QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
        background-color: {c["bg_card"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 5px 9px;
        min-height: 22px;
        selection-background-color: {c["selection_bg"]};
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
        font-size: 12px;
        selection-background-color: {c["selection_bg"]};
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
        background-color: {c["selection_bg"]};
        color: #FFFFFF;
    }}

    QMenu::separator {{
        height: 1px;
        background-color: {c["border"]};
        margin: 4px 6px;
    }}

    QToolTip {{
        background-color: {c["tooltip_bg"]};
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
        selection-background-color: {c["table_sel_bg"]};
        selection-color: {c["table_sel_fg"]};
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
        selection-background-color: {c["selection_bg"]};
        font-family: "{mono_font}";
        font-size: 11px;
    }}

    QTextBrowser {{
        background-color: {c["bg_canvas"]};
        color: {c["text_primary"]};
        border: 1px solid {c["border"]};
        border-radius: 6px;
        padding: 6px 8px;
        selection-background-color: {c["selection_bg"]};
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
        background-color: {c["selection_bg"]};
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


def build_dark_stylesheet() -> str:
    """Construct the global QSS dark RF-workbench stylesheet."""
    return build_stylesheet("dark")


def apply_theme(app: "QApplication", mode: str = DEFAULT_THEME_MODE) -> str:
    """Apply Fusion style, palette, and global RF-workbench stylesheet for ``mode``."""
    global _CURRENT_THEME_MODE
    from PySide6.QtGui import QColor, QFont, QPalette

    normalized = normalize_theme_mode(mode)
    _CURRENT_THEME_MODE = normalized

    COLORS.update(LIGHT_COLORS if normalized == "light" else DARK_COLORS)
    BLOCK_COLORS.update(
        LIGHT_BLOCK_COLORS if normalized == "light" else DARK_BLOCK_COLORS
    )

    # Epivalloyme Fusion wste macOS/Windows native styles na mhn agnooyn to dark/light QSS.
    app.setStyle("Fusion")
    app.setFont(QFont(get_ui_font_family(), 10))

    # Enhmerwnoyme kai to QPalette ektos apo QSS, giati native popups/selections/scroll
    # widgets diavazoyn roloys tou QPalette prin efarmosoyn stylesheet rules.
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["bg_canvas"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(COLORS["bg_card"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(COLORS["bg_surface"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(COLORS["tooltip_bg"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(COLORS["bg_card"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(COLORS["text_primary"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["selection_bg"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)

    app.setStyleSheet(build_stylesheet(normalized))
    return normalized


@contextmanager
def temporary_light_palette() -> Iterator[None]:
    """Temporarily switch shared COLORS/BLOCK_COLORS to light-paper print values."""
    saved_colors = dict(COLORS)
    saved_block_colors = dict(BLOCK_COLORS)
    COLORS.clear()
    COLORS.update(LIGHT_COLORS)
    BLOCK_COLORS.clear()
    BLOCK_COLORS.update(LIGHT_BLOCK_COLORS)
    try:
        yield
    finally:
        COLORS.clear()
        COLORS.update(saved_colors)
        BLOCK_COLORS.clear()
        BLOCK_COLORS.update(saved_block_colors)
