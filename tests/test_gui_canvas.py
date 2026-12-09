"""Offscreen PySide6 GUI and interactive canvas tests for Stage 3."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import BlockType, ConnectionKind, Severity, list_presets
from src.gui import configure_qt_plugins
from src.gui.canvas.block_item import PortRole
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestMainWindowAndPresets:
    def test_main_window_startup_renders_cleanly(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.show()
        qapp.processEvents()
        win.repaint()
        pixmap = win.grab()
        assert not pixmap.isNull()
        assert win.last_analysis is not None
        assert win.last_analysis.architecture_type == "Single Downconversion"
        assert len(win.scene.block_items) == 6
        assert len(win.scene.wire_items) == 5
        win.close()

    def test_loading_all_11_presets(self, qapp: QApplication) -> None:
        win = MainWindow()
        presets = list_presets()
        assert len(presets) == 11

        for info in presets:
            win.load_preset(info.id)
            qapp.processEvents()
            assert win.last_report is not None
            assert win.last_analysis is not None
            assert len(win.scene.block_items) == len(win.scene.topology.blocks)
            assert len(win.scene.wire_items) == len(win.scene.topology.connections)

        win.view.zoom_in()
        win.view.zoom_out()
        win.view.fit_to_contents()
        win.new_empty_topology()
        assert len(win.scene.block_items) == 0
        assert win.last_report is not None and not win.last_report.can_simulate
        win.close()


class TestInteractiveCanvasOperations:
    def test_add_connect_inline_insert_and_lo_auto_connect(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.new_empty_topology()
        sc = win.scene

        ant = sc.add_new_block(BlockType.RX_ANTENNA, QPointF(80.0, 200.0), auto_insert_on_wire=False)
        cab = sc.add_new_block(BlockType.CABLE, QPointF(540.0, 200.0), auto_insert_on_wire=False)

        conn = sc.connect_ports(
            sc.block_items[ant.id].ports[PortRole.SIGNAL_OUT],
            sc.block_items[cab.id].ports[PortRole.SIGNAL_IN],
        )
        assert conn is not None
        assert len(sc.wire_items) == 1

        # Drop an LNA directly onto the midpoint of the Ant -> Cable wire to split it
        wire_item = sc.wire_items[conn.id]
        midpoint = wire_item.path().pointAtPercent(0.5)
        lna = sc.add_new_block(BlockType.LNA, midpoint, auto_insert_on_wire=True)
        chain = sc.topology.ordered_signal_chain()
        assert [b.id for b in chain] == [ant.id, lna.id, cab.id]
        assert len(sc.wire_items) == 2

        # Add a Mixer and wire Cable -> Mixer, then drop an LO near Mixer to auto-connect
        mix = sc.add_new_block(BlockType.MIXER, QPointF(780.0, 200.0), auto_insert_on_wire=False)
        sc.connect_ports(
            sc.block_items[cab.id].ports[PortRole.SIGNAL_OUT],
            sc.block_items[mix.id].ports[PortRole.SIGNAL_IN],
        )
        lo_port_pos = sc.block_items[mix.id].ports[PortRole.LO_IN].scenePos()
        lo = sc.add_new_block(
            BlockType.LOCAL_OSCILLATOR,
            QPointF(lo_port_pos.x() - 60.0, lo_port_pos.y() + 50.0),
            auto_insert_on_wire=True,
        )
        assert any(
            c.kind == ConnectionKind.LO and c.source_id == lo.id and c.target_id == mix.id
            for c in sc.topology.connections
        )
        assert win.last_report is not None and win.last_report.is_valid
        win.close()

    def test_reorder_bypass_auto_layout_and_delete(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("slides_76_lna_before_cable")
        sc = win.scene

        # Initially Ant -> LNA -> Cable -> Rx
        assert [b.id for b in sc.topology.ordered_signal_chain()] == ["ant", "lna", "cable", "rx"]
        tsys_before = win.last_analysis.t_sys_k  # 30.79 K

        # Move LNA right (swap with Cable) -> Ant -> Cable -> LNA -> Rx
        assert sc.reorder_block("lna", 1)
        assert [b.id for b in sc.topology.ordered_signal_chain()] == ["ant", "cable", "lna", "rx"]
        assert win.last_analysis.t_sys_k == pytest.approx(54.35, abs=0.05)
        assert win.last_analysis.t_sys_k > tsys_before

        # Bypass LNA -> chain skips LNA
        sc.toggle_block_enabled("lna")
        assert [b.id for b in sc.topology.ordered_signal_chain(include_disabled=False)] == [
            "ant",
            "cable",
            "rx",
        ]

        # Auto-layout and safe deletion
        sc.auto_layout()
        sc.delete_block("lna")
        assert "lna" not in sc.block_items
        assert "lna" not in sc.topology.blocks

        # Selecting a wire and pressing delete removes it cleanly
        first_wire = next(iter(sc.wire_items.values()))
        sc.clearSelection()
        first_wire.setSelected(True)
        sc.delete_selected()
        assert first_wire.connection_id not in sc.wire_items
        win.close()


class TestDiagnosticCanvasOverlays:
    def test_faulty_lna_after_if_visual_overlay(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("demo_faulty_lna_after_if")
        qapp.processEvents()

        lna_item = win.scene.block_items["lna"]
        assert lna_item._diag_severity == Severity.ERROR
        assert "LNA" in lna_item.toolTip()
        assert "Error" in win.status_badge.text()
        win.close()

    def test_lna_after_lossy_cable_warning_overlay(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.load_preset("slides_75_lna_after_cable")
        qapp.processEvents()

        lna_item = win.scene.block_items["lna"]
        assert lna_item._diag_severity == Severity.WARNING
        assert "Warning" in win.status_badge.text()
        win.close()
