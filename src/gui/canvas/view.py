"""Interactive zoom/pan QGraphicsView hosting ReceiverCanvasScene."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QPushButton,
)

from src.gui.theme import COLORS
from src.i18n import L

from .scene import ReceiverCanvasScene


class ReceiverCanvasView(QGraphicsView):
    """Smooth zoomed/panned schematic viewport with floating zoom controls."""

    MIN_ZOOM: float = 0.35
    MAX_ZOOM: float = 2.20
    ZOOM_STEP: float = 1.15

    def __init__(self, scene: ReceiverCanvasScene, parent=None) -> None:
        super().__init__(scene, parent)
        self._zoom_factor = 1.0
        self._panning = False
        self._space_held = False
        self._last_pan_pos = QPoint()

        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        # AnchorUnderMouse krataei stathero to shmeio katw apo ton kersora sto wheel zoom.
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # FullViewportUpdate apofeygei ghost artifacts apo halos, arrowheads kai
        # floating wire pill overlays kathws kinoyntai panw sto dotted grid.
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        self._build_overlay_controls()

    def _build_overlay_controls(self) -> None:
        self._overlay = QFrame(self)
        self._overlay.setObjectName("elevatedCard")
        layout = QHBoxLayout(self._overlay)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        btn_out = QPushButton("-")
        btn_out.setObjectName("compactIconButton")
        btn_out.setFixedSize(26, 24)
        btn_out.clicked.connect(self.zoom_out)
        self._btn_out = btn_out

        self._zoom_label = QLabel("100%")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setFixedWidth(44)

        btn_in = QPushButton("+")
        btn_in.setObjectName("compactIconButton")
        btn_in.setFixedSize(26, 24)
        btn_in.clicked.connect(self.zoom_in)
        self._btn_in = btn_in

        btn_fit = QPushButton(L("Fit", "Προσαρμογή"))
        btn_fit.setObjectName("compactButton")
        btn_fit.setFixedHeight(24)
        btn_fit.clicked.connect(self.fit_to_contents)
        self._btn_fit = btn_fit

        layout.addWidget(btn_out)
        layout.addWidget(self._zoom_label)
        layout.addWidget(btn_in)
        layout.addWidget(btn_fit)
        self._apply_overlay_theme()
        self.retranslate_ui()

    def _apply_overlay_theme(self) -> None:
        self._overlay.setStyleSheet(
            f"QFrame#elevatedCard {{ background-color: {COLORS['overlay_bg']}; "
            f"border: 1px solid {COLORS['border_strong']}; border-radius: 8px; }}"
        )
        self._zoom_label.setStyleSheet(
            f"color: {COLORS['text_secondary']}; font-size: 11px;"
        )

    def refresh_theme(self) -> None:
        """Refresh overlay styles and repaint canvas viewport for active theme."""
        self._apply_overlay_theme()
        self.viewport().update()
        self._position_overlay()

    def retranslate_ui(self) -> None:
        """Refresh floating overlay button labels and tooltips for active language."""
        self._btn_out.setToolTip(L("Zoom Out", "Σμίκρυνση"))
        self._btn_in.setToolTip(L("Zoom In", "Μεγέθυνση"))
        self._btn_fit.setText(L("Fit", "Προσαρμογή"))
        self._btn_fit.setToolTip(L("Fit Topology to View", "Προσαρμογή τοπολογίας στο παράθυρο"))
        self._overlay.adjustSize()
        self._position_overlay()

    def _position_overlay(self) -> None:
        # Xrhsimopoioyme viewport().width()/height() (oxi self.width()) wste to floating
        # zoom card na mh kalyptetai apo scrollbars kai na menei stathero sto screen space.
        margin = 14
        x = max(margin, self.viewport().width() - self._overlay.width() - margin)
        y = max(margin, self.viewport().height() - self._overlay.height() - margin)
        self._overlay.move(x, y)

    def _update_zoom_label(self) -> None:
        self._zoom_label.setText(f"{round(self._zoom_factor * 100)}%")

    def zoom_in(self) -> None:
        self._apply_zoom(self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._apply_zoom(1.0 / self.ZOOM_STEP)

    def reset_zoom(self) -> None:
        self.resetTransform()
        self._zoom_factor = 1.0
        self._update_zoom_label()

    def _apply_zoom(self, factor: float) -> None:
        # Ypologizoyme clamped sxetiko factor wste self.scale() na "kollisei" akrivws
        # sta MIN_ZOOM/MAX_ZOOM anti na xeperna ta oria se grhgora wheel ticks.
        target = self._zoom_factor * factor
        if target < self.MIN_ZOOM:
            factor = self.MIN_ZOOM / self._zoom_factor
            target = self.MIN_ZOOM
        elif target > self.MAX_ZOOM:
            factor = self.MAX_ZOOM / self._zoom_factor
            target = self.MAX_ZOOM

        if abs(factor - 1.0) > 1e-4:
            self.scale(factor, factor)
            self._zoom_factor = target
            self._update_zoom_label()

    def fit_to_contents(self) -> None:
        """Fit all blocks nicely inside the viewport without over-zooming."""
        sc = self.scene()
        if sc is None:
            return
        bounds = sc.itemsBoundingRect()
        if bounds.isNull() or bounds.width() < 1.0:
            self.reset_zoom()
            return
        padded = bounds.adjusted(-60.0, -50.0, 60.0, 50.0)
        self.fitInView(padded, Qt.AspectRatioMode.KeepAspectRatio)
        current_scale = self.transform().m11()
        # Orizoyme orio 1.2x gia na mh megalynthei ypervolika ena mikro kyklwma (px 2 blocks)·
        # tote epanaferoyme 1.0x kai kentraroyme panw sto bounding rect.
        if current_scale > 1.2:
            self.reset_zoom()
            self.centerOn(padded.center())
        else:
            self._zoom_factor = max(self.MIN_ZOOM, min(self.MAX_ZOOM, current_scale))
            self._update_zoom_label()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._position_overlay()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_in()
        elif delta < 0:
            self.zoom_out()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            sc: Optional[ReceiverCanvasScene] = self.scene()  # type: ignore[assignment]
            if sc is not None and sc._drag_source_port is not None:
                sc.cancel_wire_drag()
                event.accept()
                return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            sc: Optional[ReceiverCanvasScene] = self.scene()  # type: ignore[assignment]
            if sc is not None:
                sc.delete_selected()
                event.accept()
                return
        # Agnooyme OS auto-repeat wste na mhn epanenergopoieitai synexeia to pan state.
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            if not self._panning:
                self.viewport().unsetCursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton or (
            self._space_held and event.button() == Qt.MouseButton.LeftButton
        ):
            self._panning = True
            self._last_pan_pos = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            pos = event.position().toPoint()
            delta = pos - self._last_pan_pos
            self._last_pan_pos = pos
            # Afairoyme to delta apo ta scrollbars gia fysiki aisthisi "travaw ton kamva".
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            if self._space_held:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def focusOutEvent(self, event) -> None:  # type: ignore[override]
        # Katharizoyme Space/pan/temp-wire an o xristis kanei Alt-Tab gia na mh
        # kolisei o kersoras se ClosedHand h meinei anoixto drag wire.
        self._space_held = False
        self._panning = False
        self.viewport().unsetCursor()
        sc: Optional[ReceiverCanvasScene] = self.scene()  # type: ignore[assignment]
        if sc is not None and sc._drag_source_port is not None:
            sc.cancel_wire_drag()
        super().focusOutEvent(event)

    def event(self, event: QEvent) -> bool:
        return super().event(event)
