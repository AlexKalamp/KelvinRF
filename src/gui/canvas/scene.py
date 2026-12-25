"""QGraphicsScene managing receiver blocks, serial cascode wires, and drag-and-drop."""

from __future__ import annotations

from contextlib import contextmanager
import copy
import math
from pathlib import Path
from typing import Iterator, Optional

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QGraphicsScene

from src.engine.calculator import ChainAnalysisResult, StageMetrics
from src.engine.constants import format_frequency
from src.engine.models import (
    BandPassFilterBlock,
    BlockType,
    CableBlock,
    Connection,
    ConnectionKind,
    DiplexerOMTBlock,
    IFAmplifierBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from src.engine.validator import Severity, ValidationReport
from src.gui.theme import BLOCK_LABELS, COLORS, temporary_light_palette
from src.i18n import L

from .block_item import BlockGraphicsItem, GRID_SIZE, PortItem, PortRole
from .wire_item import TempWireItem, WireGraphicsItem

BLOCK_MIME_TYPE = "application/x-kelvinrf-block-type"


def _snap_point(pt: QPointF) -> QPointF:
    return QPointF(
        round(pt.x() / GRID_SIZE) * GRID_SIZE,
        round(pt.y() / GRID_SIZE) * GRID_SIZE,
    )


class ReceiverCanvasScene(QGraphicsScene):
    """Interactive schematic scene synchronized with a ReceiverTopology model."""

    topologyChanged = Signal()
    blockSelected = Signal(object)  # Emits Optional[str]
    blockMoved = Signal(str)
    wiringRejected = Signal(str, str)  # (title, suggestion)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSceneRect(-800.0, -400.0, 3600.0, 1800.0)

        self.topology = ReceiverTopology()
        self.block_items: dict[str, BlockGraphicsItem] = {}
        self.wire_items: dict[str, WireGraphicsItem] = {}

        self._is_rebuilding = False
        self._drag_source_port: Optional[PortItem] = None
        self._temp_wire: Optional[TempWireItem] = None

        self.selectionChanged.connect(self._on_selection_changed)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, QColor(COLORS["bg_canvas"]))

        left = int(math.floor(rect.left() / GRID_SIZE) * GRID_SIZE)
        top = int(math.floor(rect.top() / GRID_SIZE) * GRID_SIZE)
        right = int(math.ceil(rect.right()))
        bottom = int(math.ceil(rect.bottom()))

        dot_pen = QPen(QColor(COLORS["grid_dot"]), 1.6)
        painter.setPen(dot_pen)
        points = []
        for x in range(left, right + 1, int(GRID_SIZE)):
            for y in range(top, bottom + 1, int(GRID_SIZE)):
                points.append(QPointF(float(x), float(y)))
        if points:
            painter.drawPoints(points)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """Paint tight-clearance wire frequency pills above block cards (click-through)."""
        super().drawForeground(painter, rect)
        # Sxediazoyme ta tight-clearance pills sto foreground layer anti gia ksexwrista
        # QGraphicsItems wste na menoyn click-through panw apo tis kartes xwris C++ BSP crashes.
        for wire in self.wire_items.values():
            if wire._tight_pill and wire._label:
                pill_rect = wire._label_rect().adjusted(-4.0, -4.0, 4.0, 4.0)
                if pill_rect.intersects(rect):
                    painter.save()
                    try:
                        wire._paint_pill(painter)
                    finally:
                        painter.restore()

    def _on_selection_changed(self) -> None:
        if self._is_rebuilding:
            return
        selected_blocks = [
            item.block.id
            for item in self.selectedItems()
            if isinstance(item, BlockGraphicsItem)
        ]
        self.blockSelected.emit(selected_blocks[0] if len(selected_blocks) == 1 else None)

    def load_topology(
        self,
        topology: ReceiverTopology,
        selected_id: Optional[str] = None,
    ) -> None:
        """Replace scene contents with blocks and wires from a ReceiverTopology."""
        # To _is_rebuilding katastellei endiamesa selectionChanged kata to clear/add
        # wste o Inspector kai to History na enhmerwthoyn mia fora sto telos.
        self._is_rebuilding = True
        effective_selected_id: Optional[str] = None
        try:
            self.cancel_wire_drag()
            self.clear()
            self.block_items.clear()
            self.wire_items.clear()
            self.topology = topology

            for block in topology.blocks.values():
                item = BlockGraphicsItem(block)
                self.addItem(item)
                self.block_items[block.id] = item

            for conn in topology.connections:
                self._create_wire_item(conn)

            if selected_id and selected_id in self.block_items:
                effective_selected_id = selected_id
                self.block_items[effective_selected_id].setSelected(True)
        finally:
            self._is_rebuilding = False

        self.blockSelected.emit(effective_selected_id)
        self.topologyChanged.emit()

    def _create_wire_item(self, conn: Connection) -> Optional[WireGraphicsItem]:
        src_item = self.block_items.get(conn.source_id)
        dst_item = self.block_items.get(conn.target_id)
        if src_item is None or dst_item is None:
            return None

        if conn.kind == ConnectionKind.SIGNAL:
            src_port = src_item.ports.get(PortRole.SIGNAL_OUT)
            dst_port = dst_item.ports.get(PortRole.SIGNAL_IN)
        else:
            src_port = src_item.ports.get(PortRole.LO_OUT)
            dst_port = dst_item.ports.get(PortRole.LO_IN)

        if src_port is None or dst_port is None:
            return None

        wire = WireGraphicsItem(conn.id, conn.kind, src_port, dst_port)
        self.addItem(wire)
        self.wire_items[conn.id] = wire
        return wire

    def _remove_wire_item(self, connection_id: str) -> None:
        wire = self.wire_items.pop(connection_id, None)
        if wire is not None and wire.scene() is self:
            dirty = wire._last_fg_pill_rect
            self.removeItem(wire)
            if not dirty.isNull():
                self.invalidate(dirty, QGraphicsScene.SceneLayer.ForegroundLayer)

    def update_wires_for_block(self, block_id: str) -> None:
        """Recalculate paths for all wires attached to block_id."""
        for conn in self.topology.connections:
            if conn.source_id == block_id or conn.target_id == block_id:
                wire = self.wire_items.get(conn.id)
                if wire is not None:
                    wire.update_path()

    def _next_block_id_and_name(self, block_type: BlockType) -> tuple[str, str]:
        idx = 1
        while f"{block_type.value}_{idx}" in self.topology.blocks:
            idx += 1
        block_id = f"{block_type.value}_{idx}"

        base_name = BLOCK_LABELS[block_type]
        existing_names = {b.name for b in self.topology.blocks.values()}
        if base_name not in existing_names:
            name = base_name
        else:
            n = 2
            while f"{base_name} {n}" in existing_names:
                n += 1
            name = f"{base_name} {n}"
        return block_id, name

    @staticmethod
    def _instantiate_block(
        block_type: BlockType, block_id: str, name: str, pos: QPointF
    ) -> ReceiverBlock:
        xy = (float(pos.x()), float(pos.y()))
        if block_type == BlockType.RX_ANTENNA:
            return RxAntennaBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.DIPLEXER_OMT:
            return DiplexerOMTBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.BANDPASS_FILTER:
            return BandPassFilterBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.CABLE:
            return CableBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.LNA:
            return LNABlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.LNB:
            return LNBBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.MIXER:
            return MixerBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.LOCAL_OSCILLATOR:
            return LocalOscillatorBlock(id=block_id, name=name, position=xy)
        if block_type == BlockType.IF_AMPLIFIER:
            return IFAmplifierBlock(id=block_id, name=name, position=xy)
        raise ValueError(f"Unsupported block type: {block_type!r}")

    def add_new_block(
        self,
        block_type: BlockType,
        scene_pos: QPointF,
        auto_insert_on_wire: bool = True,
    ) -> ReceiverBlock:
        """Create and insert a new block at scene_pos with optional smart auto-wiring."""
        snapped = _snap_point(scene_pos)
        block_id, name = self._next_block_id_and_name(block_type)
        block = self._instantiate_block(block_type, block_id, name, snapped)

        self.topology.add_block(block)
        item = BlockGraphicsItem(block)
        self.addItem(item)
        self.block_items[block.id] = item

        # Smart inline insertion when a two-port block is dropped onto an existing SIGNAL wire
        # Elegxoyme kai to drop point kai to snapped kentro kartas (oria 28px) gia na
        # kovei to palio kalwdio kai na paremvallei aytomata src -> neo block -> dst.
        if auto_insert_on_wire and block_type in (
            BlockType.DIPLEXER_OMT,
            BlockType.BANDPASS_FILTER,
            BlockType.CABLE,
            BlockType.LNA,
            BlockType.LNB,
            BlockType.MIXER,
            BlockType.IF_AMPLIFIER,
        ):
            center_pt = QPointF(snapped.x() + item.width / 2.0, snapped.y() + item.height / 2.0)
            best_wire: Optional[WireGraphicsItem] = None
            best_dist = 28.0
            for wire in self.wire_items.values():
                if wire.kind != ConnectionKind.SIGNAL:
                    continue
                d = min(wire.distance_to_point(scene_pos), wire.distance_to_point(center_pt))
                if d <= best_dist:
                    best_dist = d
                    best_wire = wire

            if best_wire is not None:
                src_port = best_wire.source_port
                dst_port = best_wire.target_port
                self._remove_wire_item(best_wire.connection_id)
                self.topology.disconnect(best_wire.connection_id)
                self._connect_ports_internal(src_port, item.ports[PortRole.SIGNAL_IN])
                self._connect_ports_internal(item.ports[PortRole.SIGNAL_OUT], dst_port)

        # Auto-connect LO when dropped close to a Mixer lacking an LO
        # Aktina 140px gia grigori syndesh LO->Mixer xwris xeirokinito dragging se mikres apostaseis.
        if auto_insert_on_wire and block_type == BlockType.LOCAL_OSCILLATOR:
            lo_center = QPointF(snapped.x() + item.width / 2.0, snapped.y() + item.height / 2.0)
            best_mixer_item: Optional[BlockGraphicsItem] = None
            best_dist = 140.0
            for candidate in self.block_items.values():
                if not isinstance(candidate.block, MixerBlock):
                    continue
                if self.topology.get_connected_lo(candidate.block.id, include_disabled=True) is not None:
                    continue
                lo_port_pos = candidate.ports[PortRole.LO_IN].scenePos()
                dist = min(
                    math.hypot(scene_pos.x() - lo_port_pos.x(), scene_pos.y() - lo_port_pos.y()),
                    math.hypot(lo_center.x() - lo_port_pos.x(), lo_center.y() - lo_port_pos.y()),
                )
                if dist <= best_dist:
                    best_dist = dist
                    best_mixer_item = candidate

            if best_mixer_item is not None:
                self._connect_ports_internal(
                    item.ports[PortRole.LO_OUT],
                    best_mixer_item.ports[PortRole.LO_IN],
                )

        # Auto-connect Mixer when dropped close to an unconnected LO
        if auto_insert_on_wire and block_type == BlockType.MIXER:
            connected_lo_ids = {
                c.source_id
                for c in self.topology.connections
                if c.kind == ConnectionKind.LO
            }
            lo_in_pos = item.ports[PortRole.LO_IN].scenePos()
            best_lo_item: Optional[BlockGraphicsItem] = None
            best_dist = 140.0
            for candidate in self.block_items.values():
                if not isinstance(candidate.block, LocalOscillatorBlock):
                    continue
                if candidate.block.id in connected_lo_ids:
                    continue
                lo_out_pos = candidate.ports[PortRole.LO_OUT].scenePos()
                lo_center = QPointF(
                    candidate.pos().x() + candidate.width / 2.0,
                    candidate.pos().y() + candidate.height / 2.0,
                )
                dist = min(
                    math.hypot(lo_in_pos.x() - lo_out_pos.x(), lo_in_pos.y() - lo_out_pos.y()),
                    math.hypot(lo_in_pos.x() - lo_center.x(), lo_in_pos.y() - lo_center.y()),
                )
                if dist <= best_dist:
                    best_dist = dist
                    best_lo_item = candidate

            if best_lo_item is not None:
                self._connect_ports_internal(
                    best_lo_item.ports[PortRole.LO_OUT],
                    item.ports[PortRole.LO_IN],
                )

        self.clearSelection()
        item.setSelected(True)
        self.topologyChanged.emit()
        return block

    def _would_create_signal_cycle(self, src_id: str, dst_id: str) -> bool:
        """Return True if adding a SIGNAL edge src_id -> dst_id creates a directed cycle."""
        # Epanaliptiko DFS apo dst_id pros src_id. Agnooyme ta yparxonta edges poy
        # feygoyn apo src_id h mpainoyn sto dst_id epeidh tha antikatastathoyn apo ti nea syndesh.
        if src_id == dst_id:
            return True
        outgoing: dict[str, list[str]] = {}
        for conn in self.topology.connections:
            if conn.kind != ConnectionKind.SIGNAL:
                continue
            # Existing edges leaving src_id or entering dst_id would be replaced
            if conn.source_id == src_id or conn.target_id == dst_id:
                continue
            if conn.source_id in self.topology.blocks and conn.target_id in self.topology.blocks:
                outgoing.setdefault(conn.source_id, []).append(conn.target_id)
        visited: set[str] = set()
        stack: list[str] = [dst_id]
        while stack:
            node = stack.pop()
            if node == src_id:
                return True
            if node in visited:
                continue
            visited.add(node)
            stack.extend(outgoing.get(node, ()))
        return False

    def _ports_would_create_cycle(self, port_a: PortItem, port_b: PortItem) -> bool:
        if not port_a.can_connect_to(port_b):
            return False
        src_port, dst_port = (port_a, port_b) if port_a.is_output else (port_b, port_a)
        if src_port.connection_kind != ConnectionKind.SIGNAL:
            return False
        return self._would_create_signal_cycle(
            src_port.parent_block_item.block.id,
            dst_port.parent_block_item.block.id,
        )

    @staticmethod
    def _explain_cycle_rejection(
        src_block: ReceiverBlock, dst_block: ReceiverBlock
    ) -> tuple[str, str]:
        return (
            L(
                "Cycle in Signal Path (SIGNAL_CYCLE)",
                "Βρόχος στη Διαδρομή Σήματος (SIGNAL_CYCLE)",
            ),
            L(
                f"Connecting '{src_block.name}' → '{dst_block.name}' would create a feedback loop. "
                "Existing wiring was kept; wire RF/IF stages strictly left-to-right.",
                f"Η σύνδεση '{src_block.name}' → '{dst_block.name}' θα δημιουργούσε βρόχο ανάδρασης. "
                "Η υπάρχουσα καλωδίωση διατηρήθηκε· συνδέστε τις βαθμίδες RF/IF από αριστερά προς τα δεξιά.",
            ),
        )

    def _connect_ports_internal(
        self,
        port_a: PortItem,
        port_b: PortItem,
        *,
        emit_rejection: bool = False,
    ) -> Optional[Connection]:
        """Connect two compatible ports without emitting topologyChanged."""
        if not port_a.can_connect_to(port_b):
            return None

        src_port, dst_port = (port_a, port_b) if port_a.is_output else (port_b, port_a)
        kind = src_port.connection_kind
        src_id = src_port.parent_block_item.block.id
        dst_id = dst_port.parent_block_item.block.id

        if kind == ConnectionKind.SIGNAL and self._would_create_signal_cycle(src_id, dst_id):
            if emit_rejection:
                title, suggestion = self._explain_cycle_rejection(
                    src_port.parent_block_item.block, dst_port.parent_block_item.block
                )
                self.wiringRejected.emit(title, suggestion)
            return None

        # Enforce serial single-input / single-output wiring per port role
        # Se seiriakh alysida RF kathe port exei ena mono kalwdio: vgazoyme tyxon palia prin to connect.
        to_remove = [
            c.id
            for c in self.topology.connections
            if c.kind == kind and (c.source_id == src_id or c.target_id == dst_id)
        ]
        for cid in to_remove:
            self._remove_wire_item(cid)
            self.topology.disconnect(cid)

        conn = self.topology.connect(src_id, dst_id, kind=kind)
        self._create_wire_item(conn)
        return conn

    def connect_ports(self, port_a: PortItem, port_b: PortItem) -> Optional[Connection]:
        """Connect two compatible ports and emit topologyChanged."""
        conn = self._connect_ports_internal(port_a, port_b, emit_rejection=True)
        if conn is not None:
            self.topologyChanged.emit()
        return conn

    def begin_wire_drag(self, source_port: PortItem, scene_pos: QPointF) -> None:
        """Start drawing a temporary connection wire from source_port."""
        self.cancel_wire_drag()
        self._drag_source_port = source_port
        self._temp_wire = TempWireItem(source_port.connection_kind)
        self.addItem(self._temp_wire)
        self._temp_wire.update_endpoints(source_port.scenePos(), scene_pos)
        # Kathe thyra ginetai prasinh mono an einai symvath KAI den dhmiourgei RF cycle.
        for block_item in self.block_items.values():
            for port in block_item.ports.values():
                if port is source_port:
                    continue
                is_valid = (
                    source_port.can_connect_to(port)
                    and not self._ports_would_create_cycle(source_port, port)
                )
                port.set_drag_highlight("compatible" if is_valid else "dim")

    def update_wire_drag(self, scene_pos: QPointF) -> None:
        """Update the preview endpoint of an active wire drag."""
        if self._drag_source_port is None or self._temp_wire is None:
            return
        if self._drag_source_port.is_output:
            self._temp_wire.update_endpoints(self._drag_source_port.scenePos(), scene_pos)
        else:
            self._temp_wire.update_endpoints(scene_pos, self._drag_source_port.scenePos())

    def finish_wire_drag(self, scene_pos: QPointF) -> Optional[Connection]:
        """Complete a wire drag onto the nearest compatible port under scene_pos."""
        source_port = self._drag_source_port
        if source_port is None:
            self.cancel_wire_drag()
            return None

        target_port = self._find_compatible_port_near(source_port, scene_pos, radius=16.0)
        if target_port is not None:
            self.cancel_wire_drag()
            return self.connect_ports(source_port, target_port)

        nearby_port = self._find_any_port_near(source_port, scene_pos, radius=18.0)
        self.cancel_wire_drag()
        # An o xristis afise to kalwdio konta se mh-symvath thyra, emfanizoyme ekpaideytiko logo aporripsis.
        if nearby_port is not None and not source_port.can_connect_to(nearby_port):
            title, suggestion = self._explain_incompatible_ports(source_port, nearby_port)
            self.wiringRejected.emit(title, suggestion)
        return None

    def cancel_wire_drag(self) -> None:
        """Abort any active temporary wire preview."""
        if self._temp_wire is not None and self._temp_wire.scene() is self:
            self.removeItem(self._temp_wire)
        self._temp_wire = None
        self._drag_source_port = None
        for block_item in self.block_items.values():
            for port in block_item.ports.values():
                port.set_drag_highlight(None)

    def _find_compatible_port_near(
        self, source_port: PortItem, scene_pos: QPointF, radius: float = 16.0
    ) -> Optional[PortItem]:
        best_port: Optional[PortItem] = None
        best_dist = radius
        for block_item in self.block_items.values():
            for port in block_item.ports.values():
                if not source_port.can_connect_to(port):
                    continue
                p_pos = port.scenePos()
                dist = math.hypot(p_pos.x() - scene_pos.x(), p_pos.y() - scene_pos.y())
                if dist <= best_dist:
                    best_dist = dist
                    best_port = port
        return best_port

    def _find_any_port_near(
        self, source_port: PortItem, scene_pos: QPointF, radius: float = 18.0
    ) -> Optional[PortItem]:
        best_port: Optional[PortItem] = None
        best_dist = radius
        for block_item in self.block_items.values():
            for port in block_item.ports.values():
                if port is source_port:
                    continue
                p_pos = port.scenePos()
                dist = math.hypot(p_pos.x() - scene_pos.x(), p_pos.y() - scene_pos.y())
                if dist <= best_dist:
                    best_dist = dist
                    best_port = port
        return best_port

    @staticmethod
    def _explain_incompatible_ports(
        port_a: PortItem, port_b: PortItem
    ) -> tuple[str, str]:
        blk_a = port_a.parent_block_item.block
        blk_b = port_b.parent_block_item.block
        if blk_a is blk_b:
            return (
                L("Cannot connect a block to itself", "Αδύνατη η σύνδεση μιας βαθμίδας με τον εαυτό της"),
                L(
                    f"Drag the wire from '{blk_a.name}' to a compatible port on another block.",
                    f"Σύρετε το καλώδιο από το '{blk_a.name}' σε συμβατή θύρα άλλης βαθμίδας.",
                ),
            )
        if (isinstance(blk_a, LocalOscillatorBlock) and isinstance(blk_b, LNBBlock)) or (
            isinstance(blk_b, LocalOscillatorBlock) and isinstance(blk_a, LNBBlock)
        ):
            lnb = blk_b if isinstance(blk_b, LNBBlock) else blk_a
            return (
                L("LNB uses an internal Local Oscillator", "Το LNB διαθέτει εσωτερικό Τοπικό Ταλαντωτή"),
                L(
                    f"'{lnb.name}' has an integrated LO (adjust it in the Inspector). "
                    "External Local Oscillators only connect to a Mixer's bottom LO port.",
                    f"Το '{lnb.name}' έχει ενσωματωμένο LO (ρυθμίστε το στον Επιθεωρητή). "
                    "Οι εξωτερικοί Τοπικοί Ταλαντωτές συνδέονται μόνο στην κάτω θύρα LO ενός Μίκτη.",
                ),
            )
        if port_a.connection_kind != port_b.connection_kind:
            return (
                L(
                    "Cannot connect LO port to RF/IF Signal port",
                    "Αδύνατη η σύνδεση θύρας LO με θύρα σήματος RF/IF",
                ),
                L(
                    "Connect a Local Oscillator's top pink port strictly to a Mixer's bottom LO port, "
                    "and wire RF/IF stages left-to-right via blue Signal ports.",
                    "Συνδέστε την επάνω ροζ θύρα του Τοπικού Ταλαντωτή αποκλειστικά με την κάτω θύρα LO ενός Μίκτη "
                    "και συνδέστε τις βαθμίδες RF/IF από αριστερά προς τα δεξιά μέσω των μπλε θυρών σήματος.",
                ),
            )
        if port_a.is_output and port_b.is_output:
            if port_a.connection_kind == ConnectionKind.LO:
                return (
                    L("Cannot connect two LO output ports", "Αδύνατη η σύνδεση δύο θυρών εξόδου LO"),
                    L(
                        "Drag from a Local Oscillator's top LO output to a Mixer's bottom LO input.",
                        "Σύρετε από την επάνω έξοδο LO ενός Τοπικού Ταλαντωτή προς την κάτω είσοδο LO ενός Μίκτη.",
                    ),
                )
            return (
                L("Cannot connect two Signal Output ports", "Αδύνατη η σύνδεση δύο θυρών εξόδου σήματος"),
                L(
                    f"Connect '{blk_a.name}' Signal Out (right port) to a stage's Signal In (left port).",
                    f"Συνδέστε την έξοδο σήματος του '{blk_a.name}' (δεξιά θύρα) στην είσοδο σήματος μιας βαθμίδας (αριστερή θύρα).",
                ),
            )
        if port_a.connection_kind == ConnectionKind.LO:
            return (
                L("Cannot connect two LO input ports", "Αδύνατη η σύνδεση δύο θυρών εισόδου LO"),
                L(
                    "Drag from a Local Oscillator's top LO output to a Mixer's bottom LO input.",
                    "Σύρετε από την επάνω έξοδο LO ενός Τοπικού Ταλαντωτή προς την κάτω είσοδο LO ενός Μίκτη.",
                ),
            )
        return (
            L("Cannot connect two Signal Input ports", "Αδύνατη η σύνδεση δύο θυρών εισόδου σήματος"),
            L(
                "Drag from an upstream stage's right Signal Out port to the next stage's left Signal In port.",
                "Σύρετε από τη δεξιά θύρα εξόδου σήματος μιας προηγούμενης βαθμίδας στην αριστερή θύρα εισόδου σήματος της επόμενης.",
            ),
        )

    def delete_block(self, block_id: str) -> None:
        """Remove a block and all incident wires safely."""
        if block_id not in self.topology.blocks:
            return
        self.cancel_wire_drag()

        # Always remove incident WireGraphicsItems before removing BlockGraphicsItem
        # wste kanena wire na mhn kratisei dangling reference se diagrafmeno PortItem.
        incident_ids = [
            c.id
            for c in self.topology.connections
            if c.source_id == block_id or c.target_id == block_id
        ]
        for cid in incident_ids:
            self._remove_wire_item(cid)

        self.topology.remove_block(block_id)
        item = self.block_items.pop(block_id, None)
        if item is not None and item.scene() is self:
            self.removeItem(item)

        self.topologyChanged.emit()

    def delete_connection(self, connection_id: str) -> None:
        """Remove a connection wire by its id."""
        self._remove_wire_item(connection_id)
        if self.topology.disconnect(connection_id):
            self.topologyChanged.emit()

    def delete_selected(self) -> None:
        """Delete all currently selected wires and blocks."""
        selected = list(self.selectedItems())
        wire_ids = [item.connection_id for item in selected if isinstance(item, WireGraphicsItem)]
        block_ids = [item.block.id for item in selected if isinstance(item, BlockGraphicsItem)]

        if not wire_ids and not block_ids:
            return
        self.cancel_wire_drag()

        for wid in wire_ids:
            self._remove_wire_item(wid)
            self.topology.disconnect(wid)

        # Idia asfaleia gia multi-delete: prwta svinoyme ta incident wires kai meta ta blocks.
        for bid in block_ids:
            incident_ids = [
                c.id
                for c in self.topology.connections
                if c.source_id == bid or c.target_id == bid
            ]
            for cid in incident_ids:
                self._remove_wire_item(cid)
            self.topology.remove_block(bid)
            item = self.block_items.pop(bid, None)
            if item is not None and item.scene() is self:
                self.removeItem(item)

        self.blockSelected.emit(None)
        self.topologyChanged.emit()

    def duplicate_block(self, block_id: str) -> Optional[ReceiverBlock]:
        """Create an independent snapped copy of block_id without copying its wires."""
        original = self.topology.get_block(block_id)
        if original is None:
            return None

        new_id, _ = self._next_block_id_and_name(original.block_type)
        base_name = original.name
        existing_names = {b.name for b in self.topology.blocks.values()}
        dup_name = f"{base_name} (Copy)"
        if dup_name in existing_names:
            n = 2
            while f"{base_name} (Copy {n})" in existing_names:
                n += 1
            dup_name = f"{base_name} (Copy {n})"

        snapped = _snap_point(
            QPointF(original.position[0] + 40.0, original.position[1] + 40.0)
        )
        dup = copy.deepcopy(original)
        dup.id = new_id
        dup.name = dup_name
        dup.position = (float(snapped.x()), float(snapped.y()))

        self.topology.add_block(dup)
        item = BlockGraphicsItem(dup)
        self.addItem(item)
        self.block_items[dup.id] = item

        self.clearSelection()
        item.setSelected(True)
        self.topologyChanged.emit()
        return dup

    def duplicate_selected(self) -> Optional[ReceiverBlock]:
        """Duplicate the currently selected block if exactly one block is selected."""
        selected_blocks = [
            item.block.id
            for item in self.selectedItems()
            if isinstance(item, BlockGraphicsItem)
        ]
        if len(selected_blocks) != 1:
            return None
        return self.duplicate_block(selected_blocks[0])

    def _schematic_source_rect(self, padding: float = 40.0) -> QRectF:
        """Compute tight padded bounding rectangle enclosing all schematic items."""
        # Fallback 640x280 gia adio kamva wste ta PNG/SVG exports na mhn emfanisoyn 0x0 image.
        bounds = self.itemsBoundingRect()
        if bounds.isNull() or bounds.width() < 1.0 or bounds.height() < 1.0:
            return QRectF(0.0, 0.0, 640.0, 280.0)
        return bounds.adjusted(-padding, -padding, padding, padding)

    @contextmanager
    def _suspended_selection(self) -> Iterator[None]:
        """Temporarily clear selection halos without firing selectionChanged signals."""
        # Eksagoyme katharo PNG/SVG xwris selection rings, kratwntas anepafi tin epilogi xristi.
        selected_items = list(self.selectedItems())
        prev_rebuilding = self._is_rebuilding
        self._is_rebuilding = True
        try:
            self.clearSelection()
            yield
        finally:
            for item in selected_items:
                if item.scene() is self:
                    item.setSelected(True)
            self._is_rebuilding = prev_rebuilding

    def render_schematic_image(
        self,
        scale: float = 2.0,
        padding: float = 40.0,
        *,
        light_paper: bool = False,
    ) -> QImage:
        """Render the full receiver schematic cleanly to an offscreen QImage."""
        src_rect = self._schematic_source_rect(padding=padding)
        w = max(1, int(math.ceil(src_rect.width() * scale)))
        h = max(1, int(math.ceil(src_rect.height() * scale)))

        image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)

        if light_paper:
            try:
                with temporary_light_palette():
                    image.fill(QColor(COLORS["bg_canvas"]))
                    for item in self.block_items.values():
                        item.refresh_theme()
                    with self._suspended_selection():
                        painter = QPainter(image)
                        painter.setRenderHints(
                            QPainter.RenderHint.Antialiasing
                            | QPainter.RenderHint.TextAntialiasing
                            | QPainter.RenderHint.SmoothPixmapTransform
                        )
                        try:
                            self.render(
                                painter, QRectF(0.0, 0.0, float(w), float(h)), src_rect
                            )
                        finally:
                            painter.end()
            finally:
                for item in self.block_items.values():
                    item.refresh_theme()
            return image

        image.fill(QColor(COLORS["bg_canvas"]))

        with self._suspended_selection():
            painter = QPainter(image)
            painter.setRenderHints(
                QPainter.RenderHint.Antialiasing
                | QPainter.RenderHint.TextAntialiasing
                | QPainter.RenderHint.SmoothPixmapTransform
            )
            try:
                self.render(painter, QRectF(0.0, 0.0, float(w), float(h)), src_rect)
            finally:
                painter.end()

        return image

    def render_schematic_png_bytes(
        self,
        scale: float = 2.0,
        padding: float = 40.0,
        *,
        light_paper: bool = False,
    ) -> bytes:
        """Render the schematic to in-memory PNG bytes for report embedding."""
        image = self.render_schematic_image(
            scale=scale, padding=padding, light_paper=light_paper
        )
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        try:
            if not image.save(buf, "PNG"):
                raise OSError("Failed to encode schematic image as PNG.")
            return bytes(buf.data())
        finally:
            buf.close()

    def export_schematic_png(
        self, path: str | Path, scale: float = 2.0, padding: float = 40.0
    ) -> Path:
        """Export the full receiver schematic to a high-DPI PNG image file."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        image = self.render_schematic_image(scale=scale, padding=padding)
        if not image.save(str(target), "PNG"):
            raise OSError(f"Failed to write schematic PNG to '{target}'.")
        return target

    def export_schematic_svg(
        self, path: str | Path, padding: float = 40.0
    ) -> Path:
        """Export the full receiver schematic as a crisp vector SVG document."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        src_rect = self._schematic_source_rect(padding=padding)
        w = max(1, int(math.ceil(src_rect.width())))
        h = max(1, int(math.ceil(src_rect.height())))

        gen = QSvgGenerator()
        gen.setFileName(str(target))
        gen.setSize(QSize(w, h))
        gen.setViewBox(QRect(0, 0, w, h))
        gen.setTitle(self.topology.name or "KelvinRF Receiver Schematic")
        gen.setDescription("Generated by KelvinRF RF Receiver Workbench")

        with self._suspended_selection():
            painter = QPainter(gen)
            if not painter.isActive():
                raise OSError(f"Failed to initialize SVG generator for '{target}'.")
            painter.setRenderHints(
                QPainter.RenderHint.Antialiasing
                | QPainter.RenderHint.TextAntialiasing
            )
            try:
                self.render(painter, QRectF(0.0, 0.0, float(w), float(h)), src_rect)
            finally:
                painter.end()

        return target

    def toggle_block_enabled(self, block_id: str) -> None:
        """Toggle bypass/enable state on a block and trigger recomputation."""
        block = self.topology.get_block(block_id)
        if block is None:
            return
        block.enabled = not block.enabled
        item = self.block_items.get(block_id)
        if item is not None:
            item.refresh_from_model()
        self.topologyChanged.emit()

    def disconnect_block_wires(self, block_id: str) -> None:
        """Disconnect all incoming and outgoing wires attached to block_id."""
        incident_ids = [
            c.id
            for c in self.topology.connections
            if c.source_id == block_id or c.target_id == block_id
        ]
        if not incident_ids:
            return
        for cid in incident_ids:
            self._remove_wire_item(cid)
            self.topology.disconnect(cid)
        self.topologyChanged.emit()

    def reorder_block(self, block_id: str, direction: int) -> bool:
        """Swap a downstream stage left (-1) or right (+1) in the ordered cascode chain."""
        chain = self.topology.ordered_signal_chain(include_disabled=True)
        chain_ids = [b.id for b in chain]
        if block_id not in chain_ids:
            return False

        idx = chain_ids.index(block_id)
        if idx == 0:
            # Antenna remains anchored as the RF input source
            return False

        step = -1 if direction < 0 else 1
        new_idx = idx + step
        if new_idx < 1 or new_idx >= len(chain):
            return False

        block_a = chain[idx]
        block_b = chain[new_idx]

        # Remember attached LOs so they move horizontally with their Mixer
        lo_a = (
            self.topology.get_connected_lo(block_a.id, include_disabled=True)
            if isinstance(block_a, MixerBlock)
            else None
        )
        lo_b = (
            self.topology.get_connected_lo(block_b.id, include_disabled=True)
            if isinstance(block_b, MixerBlock)
            else None
        )

        # Swap positions on the canvas
        pos_a = QPointF(*block_a.position)
        pos_b = QPointF(*block_b.position)
        dx_a = pos_b.x() - pos_a.x()
        dx_b = pos_a.x() - pos_b.x()

        item_a = self.block_items.get(block_a.id)
        item_b = self.block_items.get(block_b.id)
        if item_a is not None:
            item_a.set_pos_silently(pos_b)
        if item_b is not None:
            item_b.set_pos_silently(pos_a)

        if lo_a is not None and lo_a.id in self.block_items:
            lo_item_a = self.block_items[lo_a.id]
            lo_item_a.set_pos_silently(QPointF(lo_a.position[0] + dx_a, lo_a.position[1]))
        if lo_b is not None and lo_b.id in self.block_items:
            lo_item_b = self.block_items[lo_b.id]
            lo_item_b.set_pos_silently(QPointF(lo_b.position[0] + dx_b, lo_b.position[1]))

        # Swap order in chain and rewire SIGNAL edges cleanly
        # Afou kaname swap tis theseis (kai metastasame synexomena tous LO twn Mixers),
        # kanoyme rebuild ola ta SIGNAL links gia na synadoun montelo kai sxediastiko.
        chain[idx], chain[new_idx] = chain[new_idx], chain[idx]
        chain_id_set = set(chain_ids)
        old_signal_ids = [
            c.id
            for c in self.topology.connections
            if c.kind == ConnectionKind.SIGNAL
            and c.source_id in chain_id_set
            and c.target_id in chain_id_set
        ]
        for cid in old_signal_ids:
            self._remove_wire_item(cid)
            self.topology.disconnect(cid)

        for src_blk, dst_blk in zip(chain[:-1], chain[1:]):
            conn = self.topology.connect(src_blk.id, dst_blk.id, ConnectionKind.SIGNAL)
            self._create_wire_item(conn)

        for wire in self.wire_items.values():
            wire.update_path()

        self.topologyChanged.emit()
        return True

    def auto_layout(self) -> None:
        """Arrange connected chain blocks cleanly left-to-right with LOs below mixers."""
        chain = self.topology.ordered_signal_chain(include_disabled=True)
        placed_ids: set[str] = set()

        # Kentraroume kathe LO katw apo ton Mixer (y=360) kai mazevoyme asyndeta blocks sto y=500.
        for i, blk in enumerate(chain):
            item = self.block_items.get(blk.id)
            if item is None:
                continue
            x = 80.0 + i * 260.0
            y = 200.0
            item.set_pos_silently(QPointF(x, y))
            placed_ids.add(blk.id)

            if isinstance(blk, MixerBlock):
                lo = self.topology.get_connected_lo(blk.id, include_disabled=True)
                if lo is not None and lo.id in self.block_items:
                    lo_item = self.block_items[lo.id]
                    lo_x = round((x + (item.width - lo_item.width) / 2.0) / GRID_SIZE) * GRID_SIZE
                    lo_item.set_pos_silently(QPointF(lo_x, 360.0))
                    placed_ids.add(lo.id)

        # Place remaining disconnected blocks in a clean row underneath
        unplaced_idx = 0
        for blk_id, item in self.block_items.items():
            if blk_id in placed_ids:
                continue
            item.set_pos_silently(QPointF(80.0 + unplaced_idx * 260.0, 500.0))
            unplaced_idx += 1

        for wire in self.wire_items.values():
            wire.update_path()

    def refresh_theme(self) -> None:
        """Refresh scene background, block cards, and wire items for active theme."""
        for item in self.block_items.values():
            item.refresh_theme()
        for wire in self.wire_items.values():
            wire.refresh_theme()
        self.invalidate(
            self.sceneRect(),
            QGraphicsScene.SceneLayer.BackgroundLayer
            | QGraphicsScene.SceneLayer.ForegroundLayer,
        )
        self.update()

    def retranslate_ui(self) -> None:
        """Refresh all block cards for the active language."""
        for item in self.block_items.values():
            item.retranslate_ui()
        self.update()

    def focus_block(self, block_id: str) -> None:
        """Select a block on the canvas and center active views on it."""
        item = self.block_items.get(block_id)
        if item is None:
            return
        self.clearSelection()
        item.setSelected(True)
        for view in self.views():
            view.centerOn(item)

    def focus_issue(
        self, block_ids: tuple[str, ...], connection_ids: tuple[str, ...] = ()
    ) -> None:
        """Select all affected blocks and wires for an issue and center views on them."""
        target_items = []
        valid_block_ids: list[str] = []
        for bid in block_ids:
            item = self.block_items.get(bid)
            if item is not None:
                target_items.append(item)
                valid_block_ids.append(bid)
        for cid in connection_ids:
            wire = self.wire_items.get(cid)
            if wire is not None:
                target_items.append(wire)

        if not target_items:
            return

        union_rect = target_items[0].sceneBoundingRect()
        for it in target_items[1:]:
            union_rect = union_rect.united(it.sceneBoundingRect())

        # Evresh union bounding rect kai select olwn twn epireazomenwn items xwris
        # pollapla intermediate blockSelected signals.
        prev_rebuilding = self._is_rebuilding
        self._is_rebuilding = True
        try:
            self.clearSelection()
            for it in target_items:
                it.setSelected(True)
        finally:
            self._is_rebuilding = prev_rebuilding

        self.blockSelected.emit(valid_block_ids[0] if valid_block_ids else None)
        for view in self.views():
            view.centerOn(union_rect.center())

    def refresh_visuals(
        self,
        analysis: Optional[ChainAnalysisResult],
        report: Optional[ValidationReport],
    ) -> None:
        """Update block telemetry strips, diagnostic badges, and wire frequency labels."""
        # Map stage metrics by block_id
        stage_by_id: dict[str, StageMetrics] = {}
        if analysis is not None:
            for st in analysis.stages:
                stage_by_id[st.block_id] = st

        # Aggregate validation issues per block and per wire (keeping highest severity)
        sev_rank = {Severity.INFO: 1, Severity.WARNING: 2, Severity.ERROR: 3}
        diag_sev: dict[str, Severity] = {}
        diag_msgs: dict[str, list[str]] = {}
        wire_sev: dict[str, Severity] = {}
        wire_msgs: dict[str, list[str]] = {}
        if report is not None:
            sev_tags = {
                Severity.ERROR: L("ERROR", "ΣΦΑΛΜΑ"),
                Severity.WARNING: L("WARNING", "ΠΡΟΕΙΔΟΠΟΙΗΣΗ"),
                Severity.INFO: L("INFO", "ΠΛΗΡΟΦΟΡΙΑ"),
            }
            for issue in report.issues:
                sev_lbl = sev_tags.get(issue.severity, issue.severity.value.upper())
                parts = [f"[{sev_lbl}] {issue.title}"]
                if issue.location:
                    parts.append(f"{L('Location:', 'Θέση:')} {issue.location}")
                parts.append(issue.message)
                if issue.suggestion:
                    parts.append(f"{L('Suggested fix:', 'Προτεινόμενη λύση:')} {issue.suggestion}")
                tip = "\n".join(parts)

                for bid in issue.block_ids:
                    cur = diag_sev.get(bid)
                    if cur is None or sev_rank[issue.severity] > sev_rank[cur]:
                        diag_sev[bid] = issue.severity
                    diag_msgs.setdefault(bid, []).append(tip)

                for cid in issue.connection_ids:
                    cur_w = wire_sev.get(cid)
                    if cur_w is None or sev_rank[issue.severity] > sev_rank[cur_w]:
                        wire_sev[cid] = issue.severity
                    wire_msgs.setdefault(cid, []).append(tip)

        for bid, item in self.block_items.items():
            item.refresh_from_model()
            st = stage_by_id.get(bid)
            if st is not None:
                if isinstance(item.block, RxAntennaBlock):
                    item.set_telemetry(
                        f"In: {st.signal_power_dbm:.1f} dBm · {format_frequency(st.output_freq_hz)}"
                    )
                elif isinstance(item.block, (MixerBlock, LNBBlock)):
                    item.set_telemetry(
                        f"IF: {format_frequency(st.output_freq_hz)} · ΔT: {st.input_referred_temp_contribution_k:.1f} K"
                    )
                elif isinstance(item.block, BandPassFilterBlock):
                    item.set_telemetry(
                        f"IL: {item.block.loss_db:g} dB · ΔT: {st.input_referred_temp_contribution_k:.1f} K"
                    )
                else:
                    item.set_telemetry(
                        f"ΔT: {st.input_referred_temp_contribution_k:.1f} K · {st.noise_contribution_pct:.0f}%"
                    )
            elif isinstance(item.block, LocalOscillatorBlock) and item.block.enabled:
                item.set_telemetry(f"LO: {format_frequency(item.block.lo_freq_hz)}")
            else:
                item.set_telemetry("")

            if bid in diag_sev:
                item.set_diagnostic_status(diag_sev[bid], "\n".join(diag_msgs[bid]))
            else:
                item.set_diagnostic_status(None, "")

        # Update wire midpoint frequency pills & diagnostic highlights
        for conn in self.topology.connections:
            wire = self.wire_items.get(conn.id)
            if wire is None:
                continue
            if conn.id in wire_sev:
                wire.set_diagnostic_status(
                    wire_sev[conn.id], "\n\n".join(wire_msgs[conn.id])
                )
            else:
                wire.set_diagnostic_status(None, "")

            if conn.kind == ConnectionKind.SIGNAL:
                src_stage = stage_by_id.get(conn.source_id)
                if src_stage is not None:
                    wire.set_label(format_frequency(src_stage.output_freq_hz))
                else:
                    wire.set_label("")
            else:
                lo_blk = self.topology.get_block(conn.source_id)
                if isinstance(lo_blk, LocalOscillatorBlock) and lo_blk.enabled:
                    wire.set_label(f"LO {format_frequency(lo_blk.lo_freq_hz)}")
                else:
                    wire.set_label("")

    # Drag-and-drop handlers from left PalettePanel
    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasFormat(BLOCK_MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasFormat(BLOCK_MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # type: ignore[override]
        if event.mimeData().hasFormat(BLOCK_MIME_TYPE):
            raw = bytes(event.mimeData().data(BLOCK_MIME_TYPE)).decode("utf-8")
            try:
                block_type = BlockType(raw)
            except ValueError:
                event.ignore()
                return
            self.add_new_block(block_type, event.scenePos(), auto_insert_on_wire=True)
            event.acceptProposedAction()
            return
        super().dropEvent(event)
