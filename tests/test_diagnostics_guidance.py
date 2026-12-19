"""Tests for diagnostic pinpointing, Stage 8-aware suggestions, wire highlights, and non-invasive GUI guidance."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QPushButton
import pytest

from src.engine import (
    BandPassFilterBlock,
    BlockType,
    CableBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    IFAmplifierBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    ReceiverTopology,
    RxAntennaBlock,
    Severity,
    analyze_topology,
    build_lab_report_html,
    get_preset,
    list_presets,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.canvas.block_item import PortRole
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme


def _wire(topology: ReceiverTopology, blocks: list) -> None:
    for blk in blocks:
        topology.add_block(blk)
    for src, dst in zip(blocks[:-1], blocks[1:]):
        topology.connect(src.id, dst.id, ConnectionKind.SIGNAL)


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestDiagnosticPinpointingEngine:
    def test_all_diagnostics_include_english_location_and_suggestion(self) -> None:
        # 1. Empty topology
        rep_empty = validate_topology(ReceiverTopology())
        assert rep_empty.errors[0].location
        assert rep_empty.errors[0].suggestion

        # 2. Structural wiring errors & Stage 8 placement/tuning issues
        topo = ReceiverTopology(name="Comprehensive Faults")
        ant = RxAntennaBlock(
            id="ant",
            name="Rx Dish",
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
            signal_power_dbw=-45.0,  # -15 dBm
        )
        cab = CableBlock(id="cab", name="Feed Cable", loss_db=1.0)
        bpf = BandPassFilterBlock(
            id="bpf",
            name="Misaligned BPF",
            center_freq_hz=10.6e9,
            bandwidth_hz=4.0e9,
            loss_db=1.0,
        )
        if_amp = IFAmplifierBlock(id="if1", name="IF Amp", gain_db=15.0)
        mix = MixerBlock(id="mix", name="Downconverter", sideband=MixerSideband.LOW_SIDE)
        lo1 = LocalOscillatorBlock(id="lo1", name="LO 1", lo_freq_hz=12.0e9)
        lo2 = LocalOscillatorBlock(id="lo2", name="LO 2", lo_freq_hz=10.6e9)
        lna = LNABlock(
            id="lna",
            name="Late LNA",
            gain_db=-1.0,
            noise_figure_db=8.0,
            max_input_power_dbm=-20.0,
        )
        omt = DiplexerOMTBlock(
            id="omt",
            name="Late OMT",
            loss_db=2.0,
            polarization_mismatch_deg=22.0,
            tx_rx_isolation_db=30.0,
        )
        _wire(topo, [ant, cab, bpf, if_amp, mix, lna, omt])
        topo.add_block(lo1)
        topo.add_block(lo2)
        topo.connect("lo1", "mix", ConnectionKind.LO)
        topo.connect("lo2", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        assert len(rep.issues) >= 10
        for issue in rep.issues:
            assert issue.location.strip(), f"{issue.code} missing location"
            assert issue.suggestion.strip(), f"{issue.code} missing suggestion"
            # Verify English text (ASCII/standard RF notation, no placeholder)
            assert "TODO" not in issue.suggestion

    def test_antenna_bypassed_vs_no_antenna(self) -> None:
        topo_bypassed = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Main Dish", enabled=False)
        lna = LNABlock(id="lna", name="LNA")
        _wire(topo_bypassed, [ant, lna])

        rep_byp = validate_topology(topo_bypassed)
        assert not rep_byp.can_simulate
        assert any(i.code == "ANTENNA_BYPASSED" for i in rep_byp.errors)
        assert not any(i.code == "NO_ANTENNA" for i in rep_byp.errors)
        byp_issue = next(i for i in rep_byp.errors if i.code == "ANTENNA_BYPASSED")
        assert byp_issue.block_ids == ("ant",)
        assert "Main Dish" in byp_issue.location
        assert "Ctrl/Cmd+B" in byp_issue.suggestion

        topo_none = ReceiverTopology()
        topo_none.add_block(LNABlock(id="lna", name="LNA"))
        rep_none = validate_topology(topo_none)
        assert any(i.code == "NO_ANTENNA" for i in rep_none.errors)
        assert not any(i.code == "ANTENNA_BYPASSED" for i in rep_none.errors)

    def test_split_signal_chain_vs_isolated_disconnected_block(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Rx Ant")
        lna = LNABlock(id="lna", name="Front LNA")
        mix = MixerBlock(id="mix", name="Mixer 1")
        if_amp = IFAmplifierBlock(id="if1", name="IF Amp")
        orphan = CableBlock(id="cab_iso", name="Isolated Cable")

        # Main chain: ant -> lna; Split sub-chain: mix -> if_amp; Single orphan: cab_iso
        _wire(topo, [ant, lna])
        _wire(topo, [mix, if_amp])
        topo.add_block(orphan)

        rep = validate_topology(topo)
        split_issues = [i for i in rep.errors if i.code == "SPLIT_SIGNAL_CHAIN"]
        disc_issues = [i for i in rep.errors if i.code == "DISCONNECTED_BLOCK"]
        assert len(split_issues) == 1
        assert len(disc_issues) == 1
        split = split_issues[0]
        assert "Front LNA" in split.location
        assert "Mixer 1" in split.location
        assert "Front LNA" in split.suggestion and "Mixer 1" in split.suggestion
        assert set(["mix", "lna", "if1"]).issubset(set(split.block_ids))
        assert disc_issues[0].block_ids == ("cab_iso",)

    def test_if_aliasing_risk_for_mixer_and_lnb_and_clean_presets(self) -> None:
        # 1. All 13 presets must never trigger IF_ALIASING_RISK
        for info in list_presets():
            rep = validate_topology(get_preset(info.id))
            assert not any(i.code == "IF_ALIASING_RISK" for i in rep.issues), info.id

        # 2. Mixer with f_IF = 10 MHz < B/2 = 18 MHz
        topo_mix = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9, bandwidth_hz=36.0e6)
        mix = MixerBlock(id="mix", name="Mix", sideband=MixerSideband.LOW_SIDE)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=11.99e9)  # -> 10 MHz
        _wire(topo_mix, [ant, mix])
        topo_mix.add_block(lo)
        topo_mix.connect("lo", "mix", ConnectionKind.LO)
        rep_mix = validate_topology(topo_mix)
        alias_mix = [i for i in rep_mix.warnings if i.code == "IF_ALIASING_RISK"]
        assert len(alias_mix) == 1
        assert "10" in alias_mix[0].message and "MHz" in alias_mix[0].message
        assert "Local Oscillator" in alias_mix[0].suggestion

        # 3. LNB with f_IF = 12 MHz < B/2 = 18 MHz
        topo_lnb = ReceiverTopology()
        ant2 = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9, bandwidth_hz=36.0e6)
        lnb = LNBBlock(id="lnb", name="Ku LNB", lo_freq_hz=11.988e9, sideband=MixerSideband.LOW_SIDE)
        _wire(topo_lnb, [ant2, lnb])
        rep_lnb = validate_topology(topo_lnb)
        alias_lnb = [i for i in rep_lnb.warnings if i.code == "IF_ALIASING_RISK"]
        assert len(alias_lnb) == 1
        assert "Ku LNB" in alias_lnb[0].suggestion and "internal LO" in alias_lnb[0].suggestion

    def test_multiple_lnas_info(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        lna1 = LNABlock(id="lna1", name="LNA 1", gain_db=20.0)
        lna2 = LNABlock(id="lna2", name="LNA 2", gain_db=18.0)
        _wire(topo, [ant, lna1, lna2])
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.warnings == []
        infos = [i for i in rep.infos if i.code == "MULTIPLE_LNAS_INFO"]
        assert len(infos) == 1
        assert infos[0].block_ids == ("lna1", "lna2")
        assert "LNA 1" in infos[0].location and "LNA 2" in infos[0].location

    def test_connection_ids_populated_on_wiring_faults(self) -> None:
        # 1. Cycle
        topo_cyc = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        lna = LNABlock(id="lna", name="LNA")
        if_amp = IFAmplifierBlock(id="if1", name="IF Amp")
        _wire(topo_cyc, [ant, lna, if_amp])
        c_back = topo_cyc.connect("if1", "lna", ConnectionKind.SIGNAL)
        rep_cyc = validate_topology(topo_cyc)
        cyc = next(i for i in rep_cyc.errors if i.code == "SIGNAL_CYCLE")
        assert cyc.connection_ids == (c_back.id,)
        assert "IF Amp" in cyc.location and "LNA" in cyc.location

        # 2. LO in signal path
        topo_losig = ReceiverTopology()
        lo = LocalOscillatorBlock(id="lo", name="LO")
        mix = MixerBlock(id="mix", name="Mix")
        topo_losig.add_block(RxAntennaBlock(id="ant", name="Ant"))
        topo_losig.add_block(lo)
        topo_losig.add_block(mix)
        c1 = topo_losig.connect("ant", "lo", ConnectionKind.SIGNAL)
        c2 = topo_losig.connect("lo", "mix", ConnectionKind.SIGNAL)
        rep_losig = validate_topology(topo_losig)
        lo_sig_issues = [i for i in rep_losig.errors if i.code == "LO_IN_SIGNAL_PATH"]
        assert {cid for iss in lo_sig_issues for cid in iss.connection_ids} == {c1.id, c2.id}

        # 3. Invalid LO connection to LNB + Multiple LOs to Mixer
        topo_lo = ReceiverTopology()
        ant_b = RxAntennaBlock(id="ant", name="Ant")
        lnb = LNBBlock(id="lnb", name="Ku LNB")
        mix2 = MixerBlock(id="mix2", name="Mix 2")
        lo_a = LocalOscillatorBlock(id="lo_a", name="LO A")
        lo_b = LocalOscillatorBlock(id="lo_b", name="LO B")
        _wire(topo_lo, [ant_b, lnb, mix2])
        topo_lo.add_block(lo_a)
        topo_lo.add_block(lo_b)
        c_bad = topo_lo.connect("lo_a", "lnb", ConnectionKind.LO)
        c_m1 = topo_lo.connect("lo_a", "mix2", ConnectionKind.LO)
        c_m2 = topo_lo.connect("lo_b", "mix2", ConnectionKind.LO)
        rep_lo = validate_topology(topo_lo)
        inv = next(i for i in rep_lo.errors if i.code == "INVALID_LO_CONNECTION")
        assert inv.connection_ids == (c_bad.id,)
        assert "internal Local Oscillator" in inv.suggestion
        mult = next(i for i in rep_lo.errors if i.code == "MIXER_MULTIPLE_LOS")
        assert set(mult.connection_ids) == {c_m1.id, c_m2.id}

        # 4. Branching
        topo_br = ReceiverTopology()
        ant_c = RxAntennaBlock(id="ant", name="Ant")
        c_a = CableBlock(id="c1", name="Cab 1")
        c_b = CableBlock(id="c2", name="Cab 2")
        topo_br.add_block(ant_c)
        topo_br.add_block(c_a)
        topo_br.add_block(c_b)
        b1 = topo_br.connect("ant", "c1", ConnectionKind.SIGNAL)
        b2 = topo_br.connect("ant", "c2", ConnectionKind.SIGNAL)
        rep_br = validate_topology(topo_br)
        br = next(i for i in rep_br.errors if i.code == "SIGNAL_BRANCHING")
        assert set(br.connection_ids) == {b1.id, b2.id}

    def test_stage8_aware_suggestions_and_lab_report_output(self) -> None:
        topo = ReceiverTopology(name="OMT + Misplaced LNA + Overdrive + Image")
        ant = RxAntennaBlock(
            id="ant",
            name="Ant",
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
            signal_power_dbw=-35.0,  # -5 dBm -> exceeds LNA -20 dBm limit even after losses
        )
        omt = DiplexerOMTBlock(id="omt", name="Feed OMT", loss_db=0.4)
        bpf = BandPassFilterBlock(
            id="bpf",
            name="Wide Preselect",
            center_freq_hz=10.6e9,
            bandwidth_hz=4.0e9,  # 9.2 GHz image passes, 12 GHz passes
        )
        mix = MixerBlock(id="mix", name="Mix", sideband=MixerSideband.LOW_SIDE)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        lna = LNABlock(
            id="lna",
            name="Late LNA",
            gain_db=20.0,
            noise_figure_db=1.0,
            max_input_power_dbm=-20.0,
        )
        _wire(topo, [ant, omt, bpf, mix, lna])
        topo.add_block(lo)
        topo.connect("lo", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        lna_err = next(i for i in rep.errors if i.code == "LNA_AFTER_MIXER")
        assert "Feed OMT" in lna_err.suggestion

        od_err = next(i for i in rep.errors if i.code == "LNA_OVERDRIVE_RISK")
        assert "dB" in od_err.suggestion

        img_warn = next(i for i in rep.warnings if i.code == "BPF_PASSES_IMAGE_FREQ")
        assert "12 GHz" in img_warn.suggestion
        assert "9.2 GHz" in img_warn.suggestion

        res = analyze_topology(topo)
        html_out = build_lab_report_html(topo, res, rep)
        assert "Location:" in html_out
        assert "Suggested fix:" in html_out


class TestDiagnosticsGuidanceGUI:
    def test_guidance_bar_hidden_on_clean_presets_and_shown_on_faults(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        qapp.processEvents()

        # Clean presets (even with INFO MIXER_NO_IMAGE_FILTER) keep guidance_bar hidden
        for pid in ("single_conv_with_lna", "ku_vsat_odu_lnb", "superhet_fig_8_18"):
            win.load_preset(pid)
            qapp.processEvents()
            assert not win.guidance_bar.isVisible(), f"guidance_bar visible on clean preset {pid}"

        # Faulty preset surfaces guidance_bar with Location + Suggested fix + pager
        win.load_preset("demo_faulty_lna_after_if")
        qapp.processEvents()
        assert win.guidance_bar.isVisible()
        assert win.guidance_sev_lbl.text() == "ERROR"
        txt = win.guidance_text_lbl.text()
        assert "Suggested fix:" in txt
        assert "Misplaced LNA" in txt

        # Paging across multiple issues works
        if len(win._guidance_issues) > 1:
            assert win.guidance_next_btn.isVisible()
            first_count = win.guidance_count_lbl.text()
            win.guidance_next_btn.click()
            qapp.processEvents()
            assert win.guidance_count_lbl.text() != first_count

        # Locate button selects affected block(s)
        win.guidance_locate_btn.click()
        qapp.processEvents()
        assert win._selected_block_id is not None

        # Dismiss hides banner quietly
        win.guidance_dismiss_btn.click()
        qapp.processEvents()
        assert not win.guidance_bar.isVisible()

        # Clicking status_badge opens Diagnostics tab and restores guidance bar
        win.bottom_tabs.setCurrentIndex(0)
        win.status_badge.click()
        qapp.processEvents()
        assert win.bottom_tabs.currentIndex() == 1
        assert win.guidance_bar.isVisible()

        # Warning preset also surfaces guidance_bar
        win.load_preset("slides_75_lna_after_cable")
        qapp.processEvents()
        assert win.guidance_bar.isVisible()
        assert win.guidance_sev_lbl.text() == "WARNING"

        win.close()

    def test_diagnostics_panel_no_autofix_and_multi_item_wire_locate(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()

        # Build a topology with a feedback cycle to verify wire highlight + multi-item locate
        topo = ReceiverTopology(name="Cycle Test")
        ant = RxAntennaBlock(id="ant", name="Rx Ant", position=(80.0, 200.0))
        lna = LNABlock(id="lna", name="LNA", position=(300.0, 200.0))
        if_amp = IFAmplifierBlock(id="if1", name="IF Amp", position=(520.0, 200.0))
        _wire(topo, [ant, lna, if_amp])
        c_back = topo.connect("if1", "lna", ConnectionKind.SIGNAL)

        win.load_custom_topology(topo)
        qapp.processEvents()

        # Faulty wire highlighted with ERROR severity and detailed tooltip
        bad_wire = win.scene.wire_items[c_back.id]
        assert bad_wire._diag_severity == Severity.ERROR
        assert "Location:" in bad_wire.toolTip()
        assert "Suggested fix:" in bad_wire.toolTip()

        # Diagnostics cards show Location + Suggested fix and ONLY Locate button (no Apply Fix)
        dp = win.diagnostics_panel
        assert len(dp.issue_cards) >= 2
        cycle_card = next(
            card
            for card in dp.issue_cards
            if any("SIGNAL_CYCLE" in lbl.text() for lbl in card.findChildren(type(dp.errors_count_lbl)))
        )
        card_btns = cycle_card.findChildren(QPushButton)
        assert [b.text() for b in card_btns] == ["Locate on Canvas →"]

        # Clicking Locate selects both involved blocks AND the faulty wire
        card_btns[0].click()
        qapp.processEvents()
        assert bad_wire.isSelected()
        assert win.scene.block_items["lna"].isSelected()
        assert win.scene.block_items["if1"].isSelected()
        cycle_issue = next(i for i in win.last_report.errors if i.code == "SIGNAL_CYCLE")
        assert win._selected_block_id in cycle_issue.block_ids

        win.close()

    def test_live_wiring_rejection_tip_and_port_highlights_reset(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        win.load_preset("ku_vsat_odu_lnb")
        qapp.processEvents()

        sc = win.scene
        lo = sc.add_new_block(
            BlockType.LOCAL_OSCILLATOR,
            QPointF(360.0, 380.0),
            auto_insert_on_wire=False,
        )
        qapp.processEvents()

        lo_out_port = sc.block_items[lo.id].ports[PortRole.LO_OUT]
        lnb_in_port = sc.block_items["lnb"].ports[PortRole.SIGNAL_IN]

        # Begin drag -> compatible/dim states applied cleanly
        sc.begin_wire_drag(lo_out_port, lo_out_port.scenePos())
        assert lnb_in_port._drag_highlight == "dim"

        rejected: list[tuple[str, str]] = []
        sc.wiringRejected.connect(lambda t, s: rejected.append((t, s)))

        # Drop LO onto LNB Signal In -> rejected with clear explanation & port highlights reset
        res = sc.finish_wire_drag(lnb_in_port.scenePos())
        qapp.processEvents()

        assert res is None
        assert lnb_in_port._drag_highlight is None
        assert len(rejected) == 1
        assert "internal Local Oscillator" in rejected[0][0]
        assert win.guidance_bar.isVisible()
        assert win.guidance_sev_lbl.text() == "WIRING TIP"
        assert "internal Local Oscillator" in win.guidance_text_lbl.text()
        assert "integrated LO" in win.guidance_text_lbl.text()

        # Dismiss clears wiring tip cleanly
        win.guidance_dismiss_btn.click()
        qapp.processEvents()
        assert win._wiring_tip is None

        win.close()

    def test_cycle_wiring_rejected_and_preserves_existing_cables(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        win.load_preset("single_conv_with_lna")
        qapp.processEvents()

        sc = win.scene
        ant_out_port = sc.block_items["ant"].ports[PortRole.SIGNAL_OUT]
        lna_in_port = sc.block_items["lna"].ports[PortRole.SIGNAL_IN]
        cable_in_port = sc.block_items["cable"].ports[PortRole.SIGNAL_IN]
        if_out_port = sc.block_items["if_amp"].ports[PortRole.SIGNAL_OUT]

        ant_lna_conn = next(
            c
            for c in sc.topology.connections
            if c.kind == ConnectionKind.SIGNAL
            and c.source_id == "ant"
            and c.target_id == "lna"
        )
        orig_wire_count = len(sc.topology.connections)

        # Dragging IF Out highlights LNA In as dimmed (cycle-creating)
        sc.begin_wire_drag(if_out_port, if_out_port.scenePos())
        assert lna_in_port._drag_highlight == "dim"

        rejected: list[tuple[str, str]] = []
        sc.wiringRejected.connect(lambda t, s: rejected.append((t, s)))

        res_drag = sc.finish_wire_drag(lna_in_port.scenePos())
        qapp.processEvents()
        assert res_drag is None
        assert lna_in_port._drag_highlight is None
        assert len(rejected) == 1
        assert "SIGNAL_CYCLE" in rejected[0][0]
        assert win.guidance_bar.isVisible()
        assert "SIGNAL_CYCLE" in win.guidance_text_lbl.text()

        # Direct connect_ports call also rejects without deleting Antenna -> LNA
        assert sc.connect_ports(if_out_port, lna_in_port) is None
        assert len(rejected) == 2
        assert len(sc.topology.connections) == orig_wire_count
        assert any(c.id == ant_lna_conn.id for c in sc.topology.connections)
        assert ant_lna_conn.id in sc.wire_items
        assert win.last_analysis is not None
        assert win.last_report is not None and win.last_report.is_valid

        # Normal forward re-wiring still succeeds (Ant -> Cable bypasses LNA)
        assert sc.connect_ports(ant_out_port, cable_in_port) is not None
        qapp.processEvents()
        assert any(
            c.kind == ConnectionKind.SIGNAL
            and c.source_id == "ant"
            and c.target_id == "cable"
            for c in sc.topology.connections
        )
        win.close()
