"""Left sidebar palette of draggable RF blocks and built-in receiver presets."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QDrag, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.engine.models import BlockType
from src.engine.presets import list_presets
from src.gui.canvas.scene import BLOCK_MIME_TYPE
from src.gui.theme import BLOCK_COLORS, COLORS


_PALETTE_SPECS: list[tuple[BlockType, str, str]] = [
    (
        BlockType.RX_ANTENNA,
        "Rx Antenna",
        "Antenna noise temp, gain, signal & RF",
    ),
    (
        BlockType.DIPLEXER_OMT,
        "Diplexer / OMT",
        "Feed loss, Tx/Rx isolation & polarization",
    ),
    (
        BlockType.LNA,
        "LNA",
        "Front-end low-noise preamplifier",
    ),
    (
        BlockType.LNB,
        "LNB",
        "Integrated LNA + LO + downconverter",
    ),
    (
        BlockType.BANDPASS_FILTER,
        "Band-Pass Filter",
        "RF image-rejection or IF channel filter",
    ),
    (
        BlockType.CABLE,
        "Cable / Lossy Line",
        "Passive feeder loss & thermal noise",
    ),
    (
        BlockType.MIXER,
        "Mixer",
        "RF / IF downconversion stage",
    ),
    (
        BlockType.LOCAL_OSCILLATOR,
        "Local Oscillator",
        "Reference frequency source for Mixer",
    ),
    (
        BlockType.IF_AMPLIFIER,
        "IF Amplifier",
        "Intermediate-frequency gain stage",
    ),
]


class DraggableBlockCard(QFrame):
    """Draggable component card initiating MIME drops onto the RF canvas."""

    quickAddRequested = Signal(object)  # BlockType

    def __init__(
        self, block_type: BlockType, title: str, subtitle: str, parent=None
    ) -> None:
        super().__init__(parent)
        self.block_type = block_type
        self._drag_start_pos: QPoint | None = None

        self.setObjectName("elevatedCard")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(f"{title}: {subtitle}\nDrag onto the canvas or double-click to add.")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        self._lbl_title = QLabel(title)
        self._lbl_sub = QLabel(subtitle)
        self._lbl_sub.setWordWrap(True)
        text_col.addWidget(self._lbl_title)
        text_col.addWidget(self._lbl_sub)

        self._badge = QLabel("⋮⋮")

        layout.addLayout(text_col, stretch=1)
        layout.addWidget(self._badge)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Apply active dark/light colors to this palette block card."""
        accent = BLOCK_COLORS[self.block_type]
        self.setStyleSheet(
            f"""
            DraggableBlockCard {{
                background-color: {COLORS["bg_card"]};
                border: 1px solid {COLORS["border"]};
                border-left: 4px solid {accent};
                border-radius: 7px;
            }}
            DraggableBlockCard:hover {{
                background-color: {COLORS["bg_hover"]};
                border-color: {COLORS["border_strong"]};
                border-left: 4px solid {accent};
            }}
            """
        )
        self._lbl_title.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-weight: 600; font-size: 12px; border: none; background: transparent;"
        )
        self._lbl_sub.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 11px; border: none; background: transparent;"
        )
        self._badge.setStyleSheet(
            f"color: {COLORS['text_muted']}; font-size: 12px; border: none; background: transparent;"
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if self._drag_start_pos is None:
            return
        if (
            event.position().toPoint() - self._drag_start_pos
        ).manhattanLength() < QApplication.startDragDistance():
            return

        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(BLOCK_MIME_TYPE, QByteArray(self.block_type.value.encode("utf-8")))
        drag.setMimeData(mime)

        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)
        self._drag_start_pos = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.quickAddRequested.emit(self.block_type)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class PalettePanel(QFrame):
    """Left sidebar containing draggable RF building blocks and preset loaders."""

    blockQuickAddRequested = Signal(object)  # BlockType
    presetRequested = Signal(str)  # preset_id

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("panelSurface")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 12, 12, 14)
        layout.setSpacing(8)

        header = QLabel("RF COMPONENTS")
        header.setObjectName("sectionHeader")
        layout.addWidget(header)

        hint = QLabel("Drag blocks onto the canvas or double-click to append.")
        hint.setWordWrap(True)
        self._hint_lbl = hint
        layout.addWidget(hint)

        self._block_cards: list[DraggableBlockCard] = []
        self._cat_labels: list[QLabel] = []
        self._preset_buttons: list[QPushButton] = []

        for block_type, title, subtitle in _PALETTE_SPECS:
            card = DraggableBlockCard(block_type, title, subtitle)
            card.quickAddRequested.connect(self.blockQuickAddRequested.emit)
            self._block_cards.append(card)
            layout.addWidget(card)

        layout.addSpacing(8)

        presets_header = QLabel("QUICK PRESETS")
        presets_header.setObjectName("sectionHeader")
        layout.addWidget(presets_header)

        # Group presets cleanly by category
        grouped: dict[str, list] = {}
        for info in list_presets():
            grouped.setdefault(info.category, []).append(info)

        for category, items in grouped.items():
            cat_lbl = QLabel(category)
            self._cat_labels.append(cat_lbl)
            layout.addWidget(cat_lbl)

            for info in items:
                btn = QPushButton(info.name)
                btn.setToolTip(info.description)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                self._preset_buttons.append(btn)
                btn.clicked.connect(lambda checked=False, pid=info.id: self.presetRequested.emit(pid))
                layout.addWidget(btn)

        layout.addStretch(1)
        scroll.setWidget(content)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Refresh all palette cards, category headers, and preset buttons for active theme."""
        self._hint_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        for card in self._block_cards:
            card.refresh_theme()
        for cat_lbl in self._cat_labels:
            cat_lbl.setStyleSheet(
                f"color: {COLORS['accent']}; font-size: 11px; font-weight: 600; margin-top: 4px;"
            )
        for btn in self._preset_buttons:
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    text-align: left;
                    padding: 6px 9px;
                    font-size: 11px;
                    background-color: {COLORS["bg_card_alt"]};
                }}
                QPushButton:hover {{
                    background-color: {COLORS["bg_hover"]};
                }}
                """
            )
