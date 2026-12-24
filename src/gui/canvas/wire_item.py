"""Graphics items for signal and local-oscillator connections on the canvas."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

from src.engine.models import ConnectionKind
from src.engine.validator import Severity
from src.gui.theme import COLORS, get_mono_font_family

if TYPE_CHECKING:
    from .block_item import PortItem


def _build_cubic_path(p1: QPointF, p2: QPointF, kind: ConnectionKind) -> tuple[QPainterPath, QPointF, QPointF]:
    """Return a smooth cubic Bezier path and its control points between p1 and p2."""
    path = QPainterPath(p1)
    # Orizonties Bezier ephreazoyn tis SIGNAL syndeseis (left-to-right RF alysida),
    # enw katakoryfes (sign_y) tairiazoyn sta LO kalwdia poy erxontai apo katw ston Mixer.
    if kind == ConnectionKind.SIGNAL:
        dx = max(abs(p2.x() - p1.x()) * 0.45, 50.0)
        c1 = QPointF(p1.x() + dx, p1.y())
        c2 = QPointF(p2.x() - dx, p2.y())
    else:
        dy = max(abs(p2.y() - p1.y()) * 0.45, 45.0)
        sign_y = -1.0 if p2.y() < p1.y() else 1.0
        c1 = QPointF(p1.x(), p1.y() + sign_y * dy)
        c2 = QPointF(p2.x(), p2.y() - sign_y * dy)
    path.cubicTo(c1, c2, p2)
    return path, c1, c2


def _make_arrowhead(tip: QPointF, tangent_from: QPointF, size: float = 9.0) -> QPolygonF:
    """Create a filled directional arrowhead polygon terminating at tip."""
    vx = tip.x() - tangent_from.x()
    vy = tip.y() - tangent_from.y()
    length = math.hypot(vx, vy)
    # Fallback se orizontia kateythynsi gia na apofygoyme diairesi me to mhden se degenerate curve.
    if length < 1e-4:
        vx, vy = 1.0, 0.0
    else:
        vx /= length
        vy /= length
    # Perpendicular unit vector
    px, py = -vy, vx
    base = QPointF(tip.x() - vx * size, tip.y() - vy * size)
    left = QPointF(base.x() + px * (size * 0.48), base.y() + py * (size * 0.48))
    right = QPointF(base.x() - px * (size * 0.48), base.y() - py * (size * 0.48))
    return QPolygonF([tip, left, right])


class _WirePillOverlayItem(QGraphicsItem):
    """Click-through overlay that keeps tight-clearance wire labels above cards."""

    def __init__(self, wire: "WireGraphicsItem") -> None:
        super().__init__()
        self._wire = wire
        # Z=2.0 panw apo ta BlockGraphicsItem (Z=1.0) kai xwris hit area (NoButton / empty
        # shape) wste ta click/drag na pernoyn kateytheian sta blocks apo katw.
        self.setZValue(2.0)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setAcceptHoverEvents(False)

    def boundingRect(self) -> QRectF:
        if self._wire._tight_pill and self._wire._label:
            return self._wire._label_rect().adjusted(-4.0, -4.0, 4.0, 4.0)
        return QRectF()

    def shape(self) -> QPainterPath:
        return QPainterPath()

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: Optional[QWidget] = None,
    ) -> None:
        if self._wire._tight_pill and self._wire._label:
            self._wire._paint_pill(painter)


class WireGraphicsItem(QGraphicsPathItem):
    """Visual connection curve between two compatible PortItems."""

    def __init__(
        self,
        connection_id: str,
        kind: ConnectionKind,
        source_port: "PortItem",
        target_port: "PortItem",
    ) -> None:
        super().__init__()
        self.connection_id = connection_id
        self.kind = kind
        self.source_port = source_port
        self.target_port = target_port

        self._label: str = ""
        self._hovered: bool = False
        self._diag_severity: Optional[Severity] = None
        self._diag_tooltip: str = ""
        self._arrow_poly = QPolygonF()
        self._label_pos = QPointF()
        self._tight_pill: bool = False
        self._pill_overlay: Optional[_WirePillOverlayItem] = None
        self._label_font = QFont(get_mono_font_family(), 8)
        self._label_font.setWeight(QFont.Weight.DemiBold)

        self.setZValue(0.0)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setAcceptHoverEvents(True)
        self.update_path()

    def _safe_update_overlay(self) -> None:
        overlay = self._pill_overlay
        if overlay is None:
            return
        # Guard se RuntimeError: sto scene.clear() h Qt mporei na katastrepsei prwta to
        # C++ antikeimeno tou overlay prin katharisei h Python anafora tou wire.
        try:
            overlay.prepareGeometryChange()
            overlay.update()
        except RuntimeError:
            self._pill_overlay = None

    def _sync_pill_overlay(self) -> None:
        sc = self.scene()
        want = bool(sc is not None and self._tight_pill and self._label)
        if want:
            if self._pill_overlay is None:
                self._pill_overlay = _WirePillOverlayItem(self)
                sc.addItem(self._pill_overlay)
            else:
                try:
                    if self._pill_overlay.scene() is not sc:
                        sc.addItem(self._pill_overlay)
                except RuntimeError:
                    self._pill_overlay = _WirePillOverlayItem(self)
                    sc.addItem(self._pill_overlay)
            self._safe_update_overlay()
        elif self._pill_overlay is not None:
            overlay = self._pill_overlay
            self._pill_overlay = None
            try:
                osc = overlay.scene()
                if osc is not None:
                    osc.removeItem(overlay)
            except RuntimeError:
                pass

    def refresh_theme(self) -> None:
        """Repaint wire and any floating tight-pill overlay for the active theme."""
        self.update()
        self._safe_update_overlay()

    def set_label(self, text: str) -> None:
        """Set or clear the midpoint frequency telemetry pill."""
        if self._label != text:
            self.prepareGeometryChange()
            self._label = text
            self._update_pill_clearance(
                self.source_port.scenePos(), self.target_port.scenePos()
            )
            self.update()

    def set_diagnostic_status(
        self, severity: Optional[Severity], tooltip: str = ""
    ) -> None:
        """Apply or clear diagnostic error/warning highlighting and tooltip."""
        if self._diag_severity != severity or self._diag_tooltip != tooltip:
            self._diag_severity = severity
            self._diag_tooltip = tooltip
            self.setToolTip(tooltip)
            self.update()
            self._safe_update_overlay()

    def update_path(self) -> None:
        """Recompute Bezier path, arrowhead, and midpoint label location."""
        self.prepareGeometryChange()
        p1 = self.source_port.scenePos()
        p2 = self.target_port.scenePos()
        path, _, c2 = _build_cubic_path(p1, p2, self.kind)
        self.setPath(path)
        self._label_pos = path.pointAtPercent(0.5)
        # Deigmatolhptoyme thn efaptomenh sto 95% ths Bezier (fallback sto control point c2)
        # wste to velaki na deixnei akrivws sthn gwnia eisodoy sth thyra.
        tangent_pt = path.pointAtPercent(0.95)
        if math.hypot(p2.x() - tangent_pt.x(), p2.y() - tangent_pt.y()) < 1e-3:
            tangent_pt = c2
        self._arrow_poly = _make_arrowhead(p2, tangent_pt, size=9.5)
        self._update_pill_clearance(p1, p2)

    def _update_pill_clearance(self, p1: QPointF, p2: QPointF) -> None:
        # Otan dyo blocks einai poly konta kai to horizontal gap den xwraei to pill,
        # energopoioyme _tight_pill gia na anevei panw apo th grammh mesa sto overlay item.
        if self._label and self.kind == ConnectionKind.SIGNAL:
            fm = QFontMetricsF(self._label_font)
            w = max(46.0, fm.horizontalAdvance(self._label) + 14.0)
            self._tight_pill = abs(p2.x() - p1.x()) < (w + 8.0)
        else:
            self._tight_pill = False
        self.setZValue(0.0)
        self._sync_pill_overlay()

    def itemChange(self, change, value):  # type: ignore[override]
        if change == QGraphicsItem.GraphicsItemChange.ItemSceneHasChanged:
            if value is None:
                overlay = self._pill_overlay
                self._pill_overlay = None
                if overlay is not None:
                    try:
                        osc = overlay.scene()
                        if osc is not None:
                            osc.removeItem(overlay)
                    except RuntimeError:
                        pass
            else:
                self._sync_pill_overlay()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._safe_update_overlay()
        return super().itemChange(change, value)

    def distance_to_point(self, scene_pos: QPointF) -> float:
        """Return approximate minimum distance in pixels from scene_pos to the curve."""
        # 24 omoiomorfa deigmata sthn Bezier arkoyn gia grhgoro kai akrives inline-drop hit test.
        path = self.path()
        best = float("inf")
        steps = 24
        for i in range(steps + 1):
            pt = path.pointAtPercent(i / steps)
            dist = math.hypot(pt.x() - scene_pos.x(), pt.y() - scene_pos.y())
            if dist < best:
                best = dist
        return best

    def _label_rect(self) -> QRectF:
        if not self._label:
            return QRectF()
        fm = QFontMetricsF(self._label_font)
        text_w = fm.horizontalAdvance(self._label)
        w = max(46.0, text_w + 14.0)
        h = 20.0
        y_top = (
            self._label_pos.y() - h - 5.0
            if self._tight_pill
            else self._label_pos.y() - h / 2.0
        )
        return QRectF(
            self._label_pos.x() - w / 2.0,
            y_top,
            w,
            h,
        )

    def boundingRect(self) -> QRectF:
        rect = super().boundingRect().adjusted(-14.0, -14.0, 14.0, 14.0)
        if not self._tight_pill:
            label_r = self._label_rect()
            if not label_r.isNull():
                rect = rect.united(label_r.adjusted(-4.0, -4.0, 4.0, 4.0))
        return rect

    def shape(self) -> QPainterPath:
        # Diaplatynoyme to aorato hit-test corridor sta 14px gia na epilegetai eykola ena 2-3px wire.
        stroker = QPainterPathStroker()
        stroker.setWidth(14.0)
        return stroker.createStroke(self.path())

    def hoverEnterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        self._safe_update_overlay()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        self._safe_update_overlay()
        super().hoverLeaveEvent(event)

    def _active_color(self) -> QColor:
        if self._diag_severity == Severity.ERROR:
            base_color = QColor(COLORS["error"])
        elif self._diag_severity == Severity.WARNING:
            base_color = QColor(COLORS["warning"])
        else:
            base_color = QColor(
                COLORS["signal_wire"]
                if self.kind == ConnectionKind.SIGNAL
                else COLORS["lo_wire"]
            )
        return (
            base_color.lighter(128)
            if (self.isSelected() or self._hovered)
            else base_color
        )

    def _paint_pill(self, painter: QPainter) -> None:
        if not self._label:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        active_color = self._active_color()
        pill = self._label_rect()
        bg = QColor(COLORS["wire_pill_bg"])
        bg.setAlpha(235)
        border_c = QColor(active_color)
        border_c.setAlpha(190)
        painter.setPen(QPen(border_c, 1.1))
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(pill, 9.0, 9.0)

        painter.setFont(self._label_font)
        painter.setPen(QColor(COLORS["text_primary"]))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, self._label)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: Optional[QWidget] = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_selected = self.isSelected()
        active_color = self._active_color()

        # Diagnostic or selection halo
        if self._diag_severity == Severity.ERROR:
            halo_color = QColor(COLORS["error"])
            halo_color.setAlpha(95)
            halo_pen = QPen(halo_color, 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(halo_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.path())
        elif self._diag_severity == Severity.WARNING:
            halo_color = QColor(COLORS["warning"])
            halo_color.setAlpha(85)
            halo_pen = QPen(halo_color, 6.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(halo_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.path())
        elif is_selected:
            halo_color = QColor(active_color)
            halo_color.setAlpha(75)
            halo_pen = QPen(halo_color, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(halo_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.path())

        # Main wire stroke
        pen_style = (
            Qt.PenStyle.SolidLine
            if self.kind == ConnectionKind.SIGNAL
            else Qt.PenStyle.DashLine
        )
        width = (
            3.2
            if (is_selected or self._hovered or self._diag_severity == Severity.ERROR)
            else (2.4 if self.kind == ConnectionKind.SIGNAL else 2.0)
        )
        pen = QPen(active_color, width, pen_style, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())

        # Directional arrowhead
        if not self._arrow_poly.isEmpty():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(active_color))
            painter.drawPolygon(self._arrow_poly)

        # Midpoint frequency pill (tight pills render in _WirePillOverlayItem)
        if self._label and not self._tight_pill:
            self._paint_pill(painter)


class TempWireItem(QGraphicsPathItem):
    """Temporary dashed preview curve drawn while connecting two ports."""

    def __init__(self, kind: ConnectionKind) -> None:
        super().__init__()
        self.kind = kind
        color = QColor(
            COLORS["signal_wire"] if kind == ConnectionKind.SIGNAL else COLORS["lo_wire"]
        )
        color.setAlpha(210)
        pen = QPen(color, 2.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap)
        self.setPen(pen)
        self.setBrush(Qt.BrushStyle.NoBrush)
        self.setZValue(2.0)

    def update_endpoints(self, start: QPointF, end: QPointF) -> None:
        self.prepareGeometryChange()
        path, _, _ = _build_cubic_path(start, end, self.kind)
        self.setPath(path)
