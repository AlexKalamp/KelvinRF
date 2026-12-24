"""Interactive vector RF block and port graphics items for the canvas."""

from __future__ import annotations

from enum import Enum
import math
from typing import TYPE_CHECKING, Any, Optional

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsObject,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from src.engine.constants import format_frequency
from src.engine.models import (
    ActiveStageBlock,
    BandPassFilterBlock,
    BlockType,
    CableBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    ReceiverBlock,
    RxAntennaBlock,
)
from src.engine.validator import Severity
from src.gui.theme import BLOCK_COLORS, COLORS, get_mono_font_family, get_ui_font_family
from src.i18n import L

if TYPE_CHECKING:
    from .scene import ReceiverCanvasScene


GRID_SIZE: float = 20.0


class PortRole(str, Enum):
    """Port role and signal direction on a BlockGraphicsItem."""

    SIGNAL_IN = "signal_in"
    SIGNAL_OUT = "signal_out"
    LO_IN = "lo_in"
    LO_OUT = "lo_out"


class PortItem(QGraphicsEllipseItem):
    """Interactive connection terminal mounted on the edge of a receiver block."""

    DEFAULT_RADIUS: float = 7.0
    HOVER_RADIUS: float = 9.0

    def __init__(self, role: PortRole, parent_block_item: "BlockGraphicsItem") -> None:
        r = self.DEFAULT_RADIUS
        super().__init__(-r, -r, 2.0 * r, 2.0 * r, parent_block_item)
        self.role = role
        self.parent_block_item = parent_block_item
        self._hovered = False
        self._drag_highlight: Optional[str] = None

        self.setAcceptHoverEvents(True)
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setZValue(3.0)

        self.retranslate_ui()
        self._refresh_style()

    def retranslate_ui(self) -> None:
        """Update port tooltip for the active language."""
        tooltip_map = {
            PortRole.SIGNAL_IN: L(
                "RF/IF Signal Input (drag from/to output port)",
                "Είσοδος Σήματος RF/IF (σύρετε από/προς θύρα εξόδου)",
            ),
            PortRole.SIGNAL_OUT: L(
                "RF/IF Signal Output (drag to next stage input)",
                "Έξοδος Σήματος RF/IF (σύρετε στην είσοδο επόμενης βαθμίδας)",
            ),
            PortRole.LO_IN: L(
                "Local Oscillator Input (connect from LO block)",
                "Είσοδος Τοπικού Ταλαντωτή (σύνδεση από βαθμίδα LO)",
            ),
            PortRole.LO_OUT: L(
                "Local Oscillator Output (drag to Mixer LO port)",
                "Έξοδος Τοπικού Ταλαντωτή (σύρετε στη θύρα LO Μίκτη)",
            ),
        }
        self.setToolTip(tooltip_map[self.role])

    @property
    def connection_kind(self) -> ConnectionKind:
        if self.role in (PortRole.LO_IN, PortRole.LO_OUT):
            return ConnectionKind.LO
        return ConnectionKind.SIGNAL

    @property
    def is_output(self) -> bool:
        return self.role in (PortRole.SIGNAL_OUT, PortRole.LO_OUT)

    def can_connect_to(self, other: "PortItem") -> bool:
        """Return True if two ports can form a valid directed link."""
        # Empodizei self-loop sto idio block kai epitrepei mono syzygia OUT<->IN idioy typoy (SIGNAL h LO).
        if other is self or other.parent_block_item is self.parent_block_item:
            return False
        pair = {self.role, other.role}
        return pair == {PortRole.SIGNAL_OUT, PortRole.SIGNAL_IN} or pair == {
            PortRole.LO_OUT,
            PortRole.LO_IN,
        }

    def set_drag_highlight(self, mode: Optional[str]) -> None:
        """Highlight compatible target ports or dim incompatible ports during wire drag."""
        if self._drag_highlight != mode:
            self._drag_highlight = mode
            self._refresh_style()

    def _refresh_style(self) -> None:
        fill = QColor(
            COLORS["signal_wire"]
            if self.connection_kind == ConnectionKind.SIGNAL
            else COLORS["lo_wire"]
        )
        if self._drag_highlight == "compatible":
            r = 9.5
            fill = fill.lighter(135)
            border = QColor(COLORS["ok"])
            border_w = 2.4
            self.setOpacity(1.0)
        elif self._drag_highlight == "dim":
            r = self.DEFAULT_RADIUS
            border = QColor(COLORS["port_border"])
            border_w = 1.8
            self.setOpacity(0.35)
        else:
            r = self.HOVER_RADIUS if self._hovered else self.DEFAULT_RADIUS
            if self._hovered:
                fill = fill.lighter(125)
            border = QColor(
                COLORS["marker_edge"] if self._hovered else COLORS["port_border"]
            )
            border_w = 1.8
            self.setOpacity(1.0)
        self.setRect(-r, -r, 2.0 * r, 2.0 * r)
        self.setBrush(QBrush(fill))
        self.setPen(QPen(border, border_w))

    def hoverEnterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self._refresh_style()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self._refresh_style()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        scene = self._canvas_scene()
        if event.button() == Qt.MouseButton.LeftButton and scene is not None:
            scene.begin_wire_drag(self, event.scenePos())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        scene = self._canvas_scene()
        if scene is not None:
            scene.update_wire_drag(event.scenePos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        scene = self._canvas_scene()
        if event.button() == Qt.MouseButton.LeftButton and scene is not None:
            scene.finish_wire_drag(event.scenePos())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def sceneEvent(self, event) -> bool:  # type: ignore[override]
        # Otan xathei to mouse grab stin mesi enos wire drag (px Alt-Tab h dialog),
        # akyrwnoyme to temp wire oste na mh meinei kremenmeno ston kamva.
        if event.type() == QEvent.Type.UngrabMouse:
            scene = self._canvas_scene()
            if scene is not None and scene._drag_source_port is self:
                scene.cancel_wire_drag()
        return super().sceneEvent(event)

    def _canvas_scene(self) -> Optional["ReceiverCanvasScene"]:
        sc = self.scene()
        return sc if sc is not None else None  # type: ignore[return-value]


class BlockGraphicsItem(QGraphicsObject):
    """Draggable RF schematic card representing a ReceiverBlock on the canvas."""

    def __init__(self, block: ReceiverBlock) -> None:
        super().__init__()
        self.block = block
        self.width = 156.0 if isinstance(block, LocalOscillatorBlock) else 184.0
        self.height = 78.0 if isinstance(block, LocalOscillatorBlock) else 98.0

        self._hovered = False
        self._telemetry_text = ""
        self._diag_severity: Optional[Severity] = None
        self._diag_tooltip = ""
        self._suppress_pos_sync = False
        self._drag_start_block_pos: Optional[tuple[float, float]] = None

        self._title_font = QFont(get_ui_font_family(), 10, QFont.Weight.DemiBold)
        self._sub_font = QFont(get_ui_font_family(), 8)
        self._mono_font = QFont(get_mono_font_family(), 8)

        self.setZValue(1.0)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        # Aparaitito flag wste h Qt na kalei itemChange() gia snap-to-grid kai live wire updates.
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(True)

        self.ports: dict[PortRole, PortItem] = {}
        self._create_ports()
        self.setPos(float(block.position[0]), float(block.position[1]))
        self._update_tooltip()

    def _create_ports(self) -> None:
        w, h = self.width, self.height
        # Keraia = mono SIGNAL_OUT, LO = panw LO_OUT (syndetai apo katw ston Mixer LO_IN).
        if isinstance(self.block, RxAntennaBlock):
            self._add_port(PortRole.SIGNAL_OUT, w, h / 2.0)
        elif isinstance(self.block, LocalOscillatorBlock):
            self._add_port(PortRole.LO_OUT, w / 2.0, 0.0)
        elif isinstance(self.block, MixerBlock):
            self._add_port(PortRole.SIGNAL_IN, 0.0, h / 2.0)
            self._add_port(PortRole.SIGNAL_OUT, w, h / 2.0)
            self._add_port(PortRole.LO_IN, w / 2.0, h)
        else:
            # Cable, LNA, IF Amplifier
            self._add_port(PortRole.SIGNAL_IN, 0.0, h / 2.0)
            self._add_port(PortRole.SIGNAL_OUT, w, h / 2.0)

    def _add_port(self, role: PortRole, x: float, y: float) -> None:
        port = PortItem(role, self)
        port.setPos(x, y)
        self.ports[role] = port

    def set_pos_silently(self, pos: QPointF) -> None:
        """Move item programmatically without triggering snap/wire loops."""
        # Guard kata re-entrant snap/update kata to auto_layout kai reorder_block.
        self._suppress_pos_sync = True
        try:
            self.setPos(pos)
            self.block.position = (float(pos.x()), float(pos.y()))
        finally:
            self._suppress_pos_sync = False

    def set_telemetry(self, text: str) -> None:
        """Update bottom telemetry summary displayed on the card."""
        if self._telemetry_text != text:
            self._telemetry_text = text
            self.update()

    def set_diagnostic_status(
        self, severity: Optional[Severity], tooltip: str = ""
    ) -> None:
        """Set error/warning badge and halo overlay for this block."""
        if self._diag_severity != severity or self._diag_tooltip != tooltip:
            self._diag_severity = severity
            self._diag_tooltip = tooltip
            self._update_tooltip()
            self.update()

    def refresh_from_model(self) -> None:
        """Refresh visual appearance after block parameter or enabled state changes."""
        self._update_tooltip()
        self.update()

    def refresh_theme(self) -> None:
        """Refresh block card and port graphics items for the active theme."""
        for port in self.ports.values():
            port._refresh_style()
        self.update()

    def retranslate_ui(self) -> None:
        """Refresh tooltips, parameter summaries, and footer strings for active language."""
        for port in self.ports.values():
            port.retranslate_ui()
        self.refresh_from_model()

    def _update_tooltip(self) -> None:
        lines = [f"{self.block.name} ({self._param_summary()})"]
        if not self.block.enabled:
            lines.append(
                L(
                    "Status: BYPASSED (click or right-click to enable)",
                    "Κατάσταση: ΠΑΡΑΚΑΜΨΗ (κλικ ή δεξί κλικ για ενεργοποίηση)",
                )
            )
        if self._diag_tooltip:
            lines.append("")
            lines.append(self._diag_tooltip)
        self.setToolTip("\n".join(lines))

    def _param_summary(self) -> str:
        b = self.block
        if isinstance(b, RxAntennaBlock):
            try:
                ta_val = b.effective_noise_temp_k
            except (ValueError, OverflowError):
                ta_val = b.noise_temp_k
            if math.isfinite(ta_val):
                ta_str = f"{ta_val:.1f}".rstrip("0").rstrip(".") if ta_val != 0.0 else "0"
            else:
                ta_str = str(ta_val)
            return f"TA: {ta_str} K · {format_frequency(b.rf_freq_hz)}"
        if isinstance(b, BandPassFilterBlock):
            return f"fc: {format_frequency(b.center_freq_hz)} · BW: {format_frequency(b.bandwidth_hz)}"
        if isinstance(b, DiplexerOMTBlock):
            if b.polarization_mismatch_deg > 0.0:
                return f"IL: {b.loss_db:g} dB · ψp: {b.polarization_mismatch_deg:g}°"
            return f"IL: {b.loss_db:g} dB · {b.physical_temp_k:g} K"
        if isinstance(b, CableBlock):
            return f"{L('Loss:', 'Απώλειες:')} {b.loss_db:g} dB · {b.physical_temp_k:g} K"
        if isinstance(b, LocalOscillatorBlock):
            return f"f_LO: {format_frequency(b.lo_freq_hz)}"
        if isinstance(b, LNBBlock):
            try:
                nf_val = b.get_noise_figure_db()
                te_val = b.get_noise_temp_k()
                lo_txt = format_frequency(b.lo_freq_hz)
                if b.noise_input_mode.value == "temp_k":
                    return f"G: {b.gain_db:+g} dB · Te: {te_val:.1f} K · LO {lo_txt}"
                return f"G: {b.gain_db:+g} dB · NF: {nf_val:.2f} dB · LO {lo_txt}"
            except ValueError:
                return f"G: {b.gain_db:+g} dB · {L('Invalid noise', 'Μη έγκυρος θόρυβος')}"
        if isinstance(b, ActiveStageBlock):
            try:
                nf_val = b.get_noise_figure_db()
                te_val = b.get_noise_temp_k()
                if b.noise_input_mode.value == "temp_k":
                    return f"G: {b.gain_db:+g} dB · Te: {te_val:.1f} K"
                return f"G: {b.gain_db:+g} dB · NF: {nf_val:.2f} dB"
            except ValueError:
                return f"G: {b.gain_db:+g} dB · {L('Invalid noise', 'Μη έγκυρος θόρυβος')}"
        return ""

    def boundingRect(self) -> QRectF:
        # Leave generous padding for port circles, selection ring, and corner alert badge
        return QRectF(-12.0, -12.0, self.width + 24.0, self.height + 24.0)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        # ItemPositionChange trexei PRIN ti metakinisi (snap-to-grid),
        # enw ItemPositionHasChanged trexei META (sync sto model & anakalwdiosh wires).
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            if not self._suppress_pos_sync and self.scene() is not None:
                pt: QPointF = value
                snapped = QPointF(
                    round(pt.x() / GRID_SIZE) * GRID_SIZE,
                    round(pt.y() / GRID_SIZE) * GRID_SIZE,
                )
                return snapped
        elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            pos: QPointF = value
            self.block.position = (float(pos.x()), float(pos.y()))
            sc = self.scene()
            if sc is not None and hasattr(sc, "update_wires_for_block"):
                sc.update_wires_for_block(self.block.id)  # type: ignore[attr-defined]
        return super().itemChange(change, value)

    def hoverEnterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        # Kratame tin arxiki thesi gia na ekpempsoyme ena mono blockMoved sto release
        # (kai oxi ena Undo snapshot se kathe pixel drag).
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_block_pos = self.block.position
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._drag_start_block_pos is not None:
            moved = self.block.position != self._drag_start_block_pos
            self._drag_start_block_pos = None
            if moved:
                sc = self.scene()
                if sc is not None and hasattr(sc, "blockMoved"):
                    sc.blockMoved.emit(self.block.id)  # type: ignore[attr-defined]

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        sc = self.scene()
        if sc is None:
            return
        menu = QMenu()
        toggle_label = (
            L("Bypass Block", "Παράκαμψη βαθμίδας")
            if self.block.enabled
            else L("Enable Block", "Ενεργοποίηση βαθμίδας")
        )
        act_toggle = menu.addAction(toggle_label)

        # H keraia menei panta prwth (source) kai o LO akoloythei ton Mixer tou.
        can_reorder = not isinstance(
            self.block, (RxAntennaBlock, LocalOscillatorBlock)
        )
        act_left = menu.addAction(L("Move Left in Chain", "Μετακίνηση αριστερά στην αλυσίδα"))
        act_right = menu.addAction(L("Move Right in Chain", "Μετακίνηση δεξιά στην αλυσίδα"))
        act_left.setEnabled(can_reorder)
        act_right.setEnabled(can_reorder)

        menu.addSeparator()
        act_duplicate = menu.addAction(L("Duplicate Block", "Δημιουργία αντιγράφου"))
        act_disconnect = menu.addAction(L("Disconnect Wires", "Αποσύνδεση καλωδίων"))
        act_delete = menu.addAction(L("Delete Block", "Διαγραφή βαθμίδας"))

        chosen = menu.exec(event.screenPos())
        if chosen is None:
            return
        if chosen == act_toggle and hasattr(sc, "toggle_block_enabled"):
            sc.toggle_block_enabled(self.block.id)  # type: ignore[attr-defined]
        elif chosen == act_left and hasattr(sc, "reorder_block"):
            sc.reorder_block(self.block.id, -1)  # type: ignore[attr-defined]
        elif chosen == act_right and hasattr(sc, "reorder_block"):
            sc.reorder_block(self.block.id, 1)  # type: ignore[attr-defined]
        elif chosen == act_duplicate and hasattr(sc, "duplicate_block"):
            sc.duplicate_block(self.block.id)  # type: ignore[attr-defined]
        elif chosen == act_disconnect and hasattr(sc, "disconnect_block_wires"):
            sc.disconnect_block_wires(self.block.id)  # type: ignore[attr-defined]
        elif chosen == act_delete and hasattr(sc, "delete_block"):
            sc.delete_block(self.block.id)  # type: ignore[attr-defined]

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: Optional[QWidget] = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Xamhlwnoume to opacity sta bypassed blocks gia amesh optikh diaxwrish.
        if not self.block.enabled:
            painter.setOpacity(0.52)

        accent = QColor(BLOCK_COLORS[self.block.block_type])
        card_rect = QRectF(0.0, 0.0, self.width, self.height)

        # Diagnostic or selection outer halo
        if self._diag_severity == Severity.ERROR:
            halo = QColor(COLORS["error"])
            halo.setAlpha(95)
            painter.setPen(QPen(halo, 6.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(card_rect.adjusted(-1.0, -1.0, 1.0, 1.0), 11.0, 11.0)
        elif self._diag_severity == Severity.WARNING:
            halo = QColor(COLORS["warning"])
            halo.setAlpha(85)
            painter.setPen(QPen(halo, 5.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(card_rect.adjusted(-1.0, -1.0, 1.0, 1.0), 11.0, 11.0)
        elif self.isSelected():
            halo = QColor(COLORS["accent"])
            halo.setAlpha(90)
            painter.setPen(QPen(halo, 5.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(card_rect.adjusted(-1.0, -1.0, 1.0, 1.0), 11.0, 11.0)

        # Card body
        body_color = QColor(
            COLORS["canvas_card_hover"] if self._hovered else COLORS["canvas_card_bg"]
        )
        if self._diag_severity == Severity.ERROR:
            border_color = QColor(COLORS["error"])
            border_w = 2.0
        elif self._diag_severity == Severity.WARNING:
            border_color = QColor(COLORS["warning"])
            border_w = 1.8
        elif self.isSelected():
            border_color = QColor(COLORS["accent"])
            border_w = 2.0
        else:
            border_color = QColor(COLORS["border_strong"] if self._hovered else COLORS["border"])
            border_w = 1.3

        pen_style = Qt.PenStyle.DashLine if not self.block.enabled else Qt.PenStyle.SolidLine
        painter.setPen(QPen(border_color, border_w, pen_style))
        painter.setBrush(QBrush(body_color))
        painter.drawRoundedRect(card_rect, 10.0, 10.0)

        # Top colored accent bar clipped cleanly inside card corners
        # Clip path sta rounded corners gia na mh ksefevgei to accent orthogwnio eksw apo tis gwnies.
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(card_rect, 10.0, 10.0)
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(accent))
        painter.drawRect(QRectF(0.0, 0.0, self.width, 4.5))
        painter.restore()

        # Vector RF icon badge at top-left
        icon_rect = QRectF(11.0, 13.0, 28.0, 28.0)
        icon_bg = QColor(accent)
        icon_bg.setAlpha(35)
        painter.setPen(QPen(accent, 1.1))
        painter.setBrush(QBrush(icon_bg))
        painter.drawRoundedRect(icon_rect, 7.0, 7.0)
        self._draw_rf_symbol(painter, icon_rect, accent)

        # Title & parameter subtitle
        text_x = 46.0
        text_w = self.width - text_x - 10.0
        painter.setFont(self._title_font)
        painter.setPen(QColor(COLORS["text_primary"]))
        fm_title = QFontMetricsF(self._title_font)
        elided_title = fm_title.elidedText(
            self.block.name, Qt.TextElideMode.ElideRight, text_w
        )
        painter.drawText(
            QRectF(text_x, 12.0, text_w, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided_title,
        )

        painter.setFont(self._sub_font)
        painter.setPen(QColor(COLORS["text_secondary"]))
        fm_sub = QFontMetricsF(self._sub_font)
        elided_sub = fm_sub.elidedText(
            self._param_summary(), Qt.TextElideMode.ElideRight, text_w
        )
        painter.drawText(
            QRectF(text_x, 29.0, text_w, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided_sub,
        )

        # Bottom telemetry bar or BYPASSED badge
        footer_h = 22.0
        footer_rect = QRectF(10.0, self.height - footer_h - 8.0, self.width - 20.0, footer_h)
        painter.setPen(QPen(QColor(COLORS["border"]), 0.9))
        painter.setBrush(QBrush(QColor(COLORS["canvas_card_footer"])))
        painter.drawRoundedRect(footer_rect, 5.0, 5.0)

        painter.setFont(self._mono_font)
        if not self.block.enabled:
            painter.setPen(QColor(COLORS["warning"]))
            footer_str = L("BYPASSED", "ΠΑΡΑΚΑΜΨΗ")
        else:
            painter.setPen(QColor(accent if self._telemetry_text else COLORS["text_muted"]))
            footer_str = self._telemetry_text or L("Awaiting link", "Αναμονή σύνδεσης")
        fm_mono = QFontMetricsF(self._mono_font)
        elided_footer = fm_mono.elidedText(
            footer_str, Qt.TextElideMode.ElideRight, footer_rect.width() - 10.0
        )
        painter.drawText(footer_rect, Qt.AlignmentFlag.AlignCenter, elided_footer)

        # Corner diagnostic alert badge
        if self._diag_severity in (Severity.ERROR, Severity.WARNING):
            badge_color = QColor(
                COLORS["error"] if self._diag_severity == Severity.ERROR else COLORS["warning"]
            )
            badge_rect = QRectF(self.width - 14.0, -8.0, 20.0, 20.0)
            # Epanafora se opacity=1.0 wste to sfalma/proeidopoiisi na menei entono kai se bypassed karta.
            painter.setOpacity(1.0)
            painter.setPen(QPen(QColor(COLORS["port_border"]), 1.8))
            painter.setBrush(QBrush(badge_color))
            painter.drawEllipse(badge_rect)
            badge_font = QFont(get_ui_font_family(), 9, QFont.Weight.Bold)
            painter.setFont(badge_font)
            painter.setPen(QColor("#FFFFFF"))
            symbol = "×" if self._diag_severity == Severity.ERROR else "!"
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, symbol)

    def _draw_rf_symbol(self, painter: QPainter, box: QRectF, color: QColor) -> None:
        """Draw a crisp vector RF schematic symbol inside the icon box."""
        cx = box.center().x()
        cy = box.center().y()
        pen = QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        btype = self.block.block_type
        if btype == BlockType.RX_ANTENNA:
            # Parabolic dish arc + feed horn
            dish = QPainterPath()
            dish.moveTo(cx - 5.0, cy - 7.0)
            dish.quadTo(cx + 3.0, cy, cx - 5.0, cy + 7.0)
            painter.drawPath(dish)
            painter.drawLine(QPointF(cx - 1.0, cy), QPointF(cx + 6.0, cy))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(cx + 6.0, cy), 1.8, 1.8)
        elif btype == BlockType.CABLE:
            # Lossy transmission line / coax segment
            painter.drawLine(QPointF(cx - 9.0, cy), QPointF(cx - 5.0, cy))
            painter.drawRect(QRectF(cx - 5.0, cy - 3.5, 10.0, 7.0))
            painter.drawLine(QPointF(cx + 5.0, cy), QPointF(cx + 9.0, cy))
        elif btype == BlockType.BANDPASS_FILTER:
            # Three stacked sine waves with top/bottom rejection slashes (Fig. 8.18 style)
            for row_idx, dy in enumerate((-4.5, 0.0, 4.5)):
                wave = QPainterPath()
                for i in range(13):
                    t = i / 12.0
                    px = cx - 7.0 + t * 14.0
                    py = (cy + dy) - math.sin(t * 2.0 * math.pi) * 1.6
                    if i == 0:
                        wave.moveTo(px, py)
                    else:
                        wave.lineTo(px, py)
                painter.drawPath(wave)
                if row_idx in (0, 2):
                    painter.drawLine(
                        QPointF(cx - 2.5, cy + dy + 2.2),
                        QPointF(cx + 2.5, cy + dy - 2.2),
                    )
        elif btype == BlockType.DIPLEXER_OMT:
            # Orthomode waveguide Y-junction: feed splitting to Tx (dashed) and Rx (solid)
            painter.drawLine(QPointF(cx - 8.5, cy), QPointF(cx - 1.5, cy))
            painter.drawLine(QPointF(cx - 1.5, cy), QPointF(cx + 7.5, cy + 5.0))
            painter.drawLine(QPointF(cx + 4.5, cy + 5.0), QPointF(cx + 7.5, cy + 5.0))
            painter.drawLine(QPointF(cx + 6.5, cy + 2.3), QPointF(cx + 7.5, cy + 5.0))
            dash_pen = QPen(color, 1.4, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(dash_pen)
            painter.drawLine(QPointF(cx - 1.5, cy), QPointF(cx + 7.5, cy - 5.0))
            painter.setPen(pen)
        elif btype == BlockType.LNB:
            # Integrated LNA triangle + downconverter circle/cross
            tri = QPolygonF(
                [
                    QPointF(cx - 9.0, cy - 6.0),
                    QPointF(cx - 0.5, cy),
                    QPointF(cx - 9.0, cy + 6.0),
                ]
            )
            painter.drawPolygon(tri)
            painter.drawLine(QPointF(cx - 0.5, cy), QPointF(cx + 1.0, cy))
            r = 4.2
            mcx = cx + 5.2
            painter.drawEllipse(QPointF(mcx, cy), r, r)
            d = r * 0.62
            painter.drawLine(QPointF(mcx - d, cy - d), QPointF(mcx + d, cy + d))
            painter.drawLine(QPointF(mcx - d, cy + d), QPointF(mcx + d, cy - d))
        elif btype in (BlockType.LNA, BlockType.IF_AMPLIFIER):
            # Amplifier triangle + compact tag
            tri = QPolygonF(
                [
                    QPointF(cx - 7.0, cy - 7.0),
                    QPointF(cx + 8.0, cy),
                    QPointF(cx - 7.0, cy + 7.0),
                ]
            )
            painter.drawPolygon(tri)
            tag_font = QFont(get_ui_font_family(), 5, QFont.Weight.Bold)
            painter.setFont(tag_font)
            label = "LN" if btype == BlockType.LNA else "IF"
            painter.drawText(QRectF(cx - 6.5, cy - 5.0, 9.0, 10.0), Qt.AlignmentFlag.AlignCenter, label)
        elif btype == BlockType.MIXER:
            # Circle with diagonal cross
            r = 7.5
            painter.drawEllipse(QPointF(cx, cy), r, r)
            d = r * 0.65
            painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            painter.drawLine(QPointF(cx - d, cy + d), QPointF(cx + d, cy - d))
        elif btype == BlockType.LOCAL_OSCILLATOR:
            # Oscillator circle with sine wave
            r = 7.5
            painter.drawEllipse(QPointF(cx, cy), r, r)
            wave = QPainterPath()
            for i in range(13):
                t = i / 12.0
                px = cx - 5.0 + t * 10.0
                py = cy - math.sin(t * 2.0 * math.pi) * 3.0
                if i == 0:
                    wave.moveTo(px, py)
                else:
                    wave.lineTo(px, py)
            painter.drawPath(wave)
