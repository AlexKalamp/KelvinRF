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
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.engine.models import BlockType
from src.engine.presets import list_presets
from src.gui.canvas.scene import BLOCK_MIME_TYPE
from src.gui.theme import BLOCK_COLORS, COLORS
from src.i18n import L


def _palette_specs() -> list[tuple[BlockType, str, str]]:
    return [
        (
            BlockType.RX_ANTENNA,
            L("Rx Antenna", "Κεραία Λήψης"),
            L("Antenna noise temp, gain, signal & RF", "Θερμ. θορύβου κεραίας, απολαβή, σήμα & RF"),
        ),
        (
            BlockType.DIPLEXER_OMT,
            L("Diplexer / OMT", "Διπλέκτης / OMT"),
            L("Feed loss, Tx/Rx isolation & polarization", "Απώλειες τροφοδότη, απομόνωση Tx/Rx & πόλωση"),
        ),
        (
            BlockType.LNA,
            "LNA",
            L("Front-end low-noise preamplifier", "Προενισχυτής χαμηλού θορύβου (LNA) εμπρόσθιας βαθμίδας"),
        ),
        (
            BlockType.LNB,
            "LNB",
            L("Integrated LNA + LO + downconverter", "Ενσωματωμένο LNA + LO + υπομετατροπέας"),
        ),
        (
            BlockType.BANDPASS_FILTER,
            L("Band-Pass Filter", "Ζωνοπερατό Φίλτρο (BPF)"),
            L("RF image-rejection or IF channel filter", "Φίλτρο απόρριψης ειδώλου RF ή καναλιού IF"),
        ),
        (
            BlockType.CABLE,
            L("Cable / Lossy Line", "Καλώδιο / Γραμμή Απωλειών"),
            L("Passive feeder loss & thermal noise", "Παθητικές απώλειες γραμμής & θερμικός θόρυβος"),
        ),
        (
            BlockType.MIXER,
            L("Mixer", "Μίκτης (Mixer)"),
            L("RF / IF downconversion stage", "Βαθμίδα υπομετατροπής συχνότητας RF / IF"),
        ),
        (
            BlockType.LOCAL_OSCILLATOR,
            L("Local Oscillator", "Τοπικός Ταλαντωτής (LO)"),
            L("Reference frequency source for Mixer", "Πηγή συχνότητας αναφοράς για Μίκτη"),
        ),
        (
            BlockType.IF_AMPLIFIER,
            L("IF Amplifier", "Ενισχυτής IF"),
            L("Intermediate-frequency gain stage", "Βαθμίδα ενίσχυσης ενδιάμεσης συχνότητας (IF)"),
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
        self.set_texts(title, subtitle)
        self.refresh_theme()

    def set_texts(self, title: str, subtitle: str) -> None:
        """Update card labels and hover tooltip for the active language."""
        self._lbl_title.setText(title)
        self._lbl_sub.setText(subtitle)
        self.setToolTip(
            L(
                f"{title}: {subtitle}\nDrag onto the canvas or double-click to add.",
                f"{title}: {subtitle}\nΣύρετε στον καμβά ή κάντε διπλό κλικ για προσθήκη.",
            )
        )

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
            # Katofli apostasis Manhattan: diaxorizei tin pragmatiki kinesi drag
            # apo tyxaio mikro-trema tou pontikiou kata to klik i diplo klik.
            return

        drag = QDrag(self)
        mime = QMimeData()
        # Metaferoume mono to string BlockType.value meso MIME payload (aplos & asfalos
        # tropos xoris pickling antikeimenon; to scene ftiaxnei neo block sto drop).
        mime.setData(BLOCK_MIME_TYPE, QByteArray(self.block_type.value.encode("utf-8")))
        drag.setMimeData(mime)

        pixmap = self.grab()
        drag.setPixmap(pixmap)
        # Kentrarei to thumbnail kato apo ton kersora gia fysiki topothetisi pano ston kamva.
        drag.setHotSpot(QPoint(pixmap.width() // 2, pixmap.height() // 2))
        drag.exec(Qt.DropAction.CopyAction)
        self._drag_start_pos = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        # Grigoros tropos prosthikis xoris drag-and-drop: ekpempei to BlockType
        # gia na mpei automata sto telos tis trechousas alysidas.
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

        header = QLabel(L("RF COMPONENTS", "ΣΤΟΙΧΕΙΑ RF"))
        header.setObjectName("sectionHeader")
        self._header_lbl = header
        layout.addWidget(header)

        hint = QLabel(
            L(
                "Drag blocks onto the canvas or double-click to append.",
                "Σύρετε βαθμίδες στον καμβά ή κάντε διπλό κλικ για προσθήκη.",
            )
        )
        hint.setWordWrap(True)
        self._hint_lbl = hint
        layout.addWidget(hint)

        self._block_cards: list[DraggableBlockCard] = []
        self._cat_labels: list[QLabel] = []
        self._preset_buttons: list[QPushButton] = []

        for block_type, title, subtitle in _palette_specs():
            card = DraggableBlockCard(block_type, title, subtitle)
            card.quickAddRequested.connect(self.blockQuickAddRequested.emit)
            self._block_cards.append(card)
            layout.addWidget(card)

        layout.addSpacing(8)

        presets_header = QLabel(L("QUICK PRESETS", "ΕΤΟΙΜΕΣ ΠΡΟΕΠΙΛΟΓΕΣ"))
        presets_header.setObjectName("sectionHeader")
        self._presets_header_lbl = presets_header
        layout.addWidget(presets_header)

        self._presets_container = QWidget()
        self._presets_layout = QVBoxLayout(self._presets_container)
        self._presets_layout.setContentsMargins(0, 0, 0, 0)
        self._presets_layout.setSpacing(6)
        layout.addWidget(self._presets_container)
        self._rebuild_presets()

        layout.addStretch(1)
        scroll.setWidget(content)
        self.refresh_theme()

    def _rebuild_presets(self) -> None:
        self._cat_labels.clear()
        self._preset_buttons.clear()
        while self._presets_layout.count():
            child = self._presets_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                # hide() + setParent(None) prin to deleteLater() gia na mi menoun
                # ghost preset buttons kata to live retranslation (EN <-> EL).
                w.hide()
                w.setParent(None)
                w.deleteLater()

        grouped: dict[str, list] = {}
        for info in list_presets():
            grouped.setdefault(info.category, []).append(info)

        for category, items in grouped.items():
            cat_lbl = QLabel(category)
            self._cat_labels.append(cat_lbl)
            self._presets_layout.addWidget(cat_lbl)

            for info in items:
                # Diplasiasei to '&' -> '&&' giati to QPushButton ermhneuei mono '&' os shortcut mnemonic.
                btn = QPushButton(info.name.replace("&", "&&"))
                btn.setMinimumWidth(0)
                btn.setSizePolicy(
                    QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
                )
                btn.setToolTip(f"{info.name}\n{info.description}")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                self._preset_buttons.append(btn)
                # Default arg pid=info.id gia na "kleidosei" to sosto preset ID se kathe koumpi.
                btn.clicked.connect(
                    lambda checked=False, pid=info.id: self.presetRequested.emit(pid)
                )
                self._presets_layout.addWidget(btn)

    def retranslate_ui(self) -> None:
        """Refresh component cards and preset list for the active language."""
        self._header_lbl.setText(L("RF COMPONENTS", "ΣΤΟΙΧΕΙΑ RF"))
        self._hint_lbl.setText(
            L(
                "Drag blocks onto the canvas or double-click to append.",
                "Σύρετε βαθμίδες στον καμβά ή κάντε διπλό κλικ για προσθήκη.",
            )
        )
        self._presets_header_lbl.setText(L("QUICK PRESETS", "ΕΤΟΙΜΕΣ ΠΡΟΕΠΙΛΟΓΕΣ"))
        spec_map = {bt: (title, sub) for bt, title, sub in _palette_specs()}
        for card in self._block_cards:
            title, sub = spec_map[card.block_type]
            card.set_texts(title, sub)
        self._rebuild_presets()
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
