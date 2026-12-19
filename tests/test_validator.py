"""Unit tests for Stage 2 topology & RF sanity validator."""

from __future__ import annotations

import pytest

from src.engine import (
    BandPassFilterBlock,
    CableBlock,
    ConnectionKind,
    DiplexerOMTBlock,
    IFAmplifierBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
    Severity,
    get_preset,
    validate_topology,
)


def _wire(topology: ReceiverTopology, blocks: list) -> None:
    for b in blocks:
        topology.add_block(b)
    for src, dst in zip(blocks[:-1], blocks[1:]):
        topology.connect(src.id, dst.id, ConnectionKind.SIGNAL)


class TestStructuralAndConnectivityChecks:
    def test_empty_topology(self) -> None:
        report = validate_topology(ReceiverTopology(name="Empty"))
        assert not report.is_valid
        assert not report.can_simulate
        assert [i.code for i in report.errors] == ["EMPTY_TOPOLOGY"]

    def test_missing_and_multiple_antennas(self) -> None:
        topo_no_ant = ReceiverTopology()
        topo_no_ant.add_block(LNABlock(id="lna", name="LNA"))
        rep1 = validate_topology(topo_no_ant)
        assert not rep1.is_valid
        assert not rep1.can_simulate
        assert any(i.code == "NO_ANTENNA" for i in rep1.errors)

        topo_two = ReceiverTopology()
        a1 = RxAntennaBlock(id="a1", name="Ant 1")
        a2 = RxAntennaBlock(id="a2", name="Ant 2")
        lna = LNABlock(id="lna", name="LNA")
        _wire(topo_two, [a1, lna])
        topo_two.add_block(a2)
        rep2 = validate_topology(topo_two)
        assert not rep2.is_valid
        assert not rep2.can_simulate
        assert any(i.code == "MULTIPLE_ANTENNAS" for i in rep2.errors)

    def test_lo_in_signal_path_and_invalid_lo_connection(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        lo = LocalOscillatorBlock(id="lo", name="LO")
        mix = MixerBlock(id="mix", name="Mix")
        _wire(topo, [ant, lo, mix])
        rep = validate_topology(topo)
        assert not rep.can_simulate
        assert any(i.code == "LO_IN_SIGNAL_PATH" for i in rep.errors)

        topo2 = ReceiverTopology()
        ant2 = RxAntennaBlock(id="ant", name="Ant")
        lna2 = LNABlock(id="lna", name="LNA")
        lo2 = LocalOscillatorBlock(id="lo", name="LO")
        _wire(topo2, [ant2, lna2])
        topo2.add_block(lo2)
        topo2.connect(lo2.id, lna2.id, ConnectionKind.LO)
        rep2 = validate_topology(topo2)
        assert any(i.code == "INVALID_LO_CONNECTION" for i in rep2.errors)

    def test_branching_and_cycle_and_disconnected_blocks(self) -> None:
        # Branching
        topo_branch = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        lna = LNABlock(id="lna", name="LNA")
        cab = CableBlock(id="cab", name="Cable")
        topo_branch.add_block(ant)
        topo_branch.add_block(lna)
        topo_branch.add_block(cab)
        topo_branch.connect("ant", "lna", ConnectionKind.SIGNAL)
        topo_branch.connect("ant", "cab", ConnectionKind.SIGNAL)
        rep_b = validate_topology(topo_branch)
        assert any(i.code == "SIGNAL_BRANCHING" for i in rep_b.errors)

        # Cycle
        topo_cycle = ReceiverTopology()
        ant_c = RxAntennaBlock(id="ant", name="Ant")
        lna_c = LNABlock(id="lna", name="LNA")
        if_c = IFAmplifierBlock(id="if", name="IF")
        _wire(topo_cycle, [ant_c, lna_c, if_c])
        topo_cycle.connect("if", "lna", ConnectionKind.SIGNAL)
        rep_c = validate_topology(topo_cycle)
        assert not rep_c.can_simulate
        assert any(i.code == "SIGNAL_CYCLE" for i in rep_c.errors)

        # Detached cycle (unreachable from antenna) must still raise SIGNAL_CYCLE
        topo_detached = ReceiverTopology()
        topo_detached.add_block(RxAntennaBlock(id="ant", name="Ant"))
        _wire(
            topo_detached,
            [
                LNABlock(id="lna", name="LNA"),
                CableBlock(id="cab", name="Cable"),
                IFAmplifierBlock(id="if", name="IF"),
            ],
        )
        topo_detached.connect("if", "lna", ConnectionKind.SIGNAL)
        rep_det = validate_topology(topo_detached)
        assert not rep_det.can_simulate
        assert any(i.code == "SIGNAL_CYCLE" for i in rep_det.errors)

        # Non-cyclic diamond branch must NOT trigger a false SIGNAL_CYCLE
        topo_diamond = ReceiverTopology()
        for blk in (
            RxAntennaBlock(id="ant", name="Ant"),
            LNABlock(id="a", name="A"),
            CableBlock(id="b", name="B"),
            IFAmplifierBlock(id="c", name="C"),
        ):
            topo_diamond.add_block(blk)
        topo_diamond.connect("ant", "a", ConnectionKind.SIGNAL)
        topo_diamond.connect("ant", "b", ConnectionKind.SIGNAL)
        topo_diamond.connect("a", "c", ConnectionKind.SIGNAL)
        topo_diamond.connect("b", "c", ConnectionKind.SIGNAL)
        rep_dia = validate_topology(topo_diamond)
        assert not any(i.code == "SIGNAL_CYCLE" for i in rep_dia.errors)

        # Disconnected block & unconnected LO
        topo_disc = ReceiverTopology()
        ant_d = RxAntennaBlock(id="ant", name="Ant")
        lna_d = LNABlock(id="lna", name="LNA")
        orphan = CableBlock(id="orphan", name="Orphan Cable")
        lo_d = LocalOscillatorBlock(id="lo", name="Orphan LO")
        _wire(topo_disc, [ant_d, lna_d])
        topo_disc.add_block(orphan)
        topo_disc.add_block(lo_d)
        rep_d = validate_topology(topo_disc)
        disc_issues = [i for i in rep_d.errors if i.code == "DISCONNECTED_BLOCK"]
        assert len(disc_issues) == 2
        assert rep_d.can_simulate

    def test_bypassing_mixer_does_not_raise_disconnected_lo(self) -> None:
        topo = get_preset("single_conv_with_lna")
        mix = topo.get_block("mix1")
        assert mix is not None
        mix.enabled = False
        rep = validate_topology(topo)
        assert rep.can_simulate
        assert rep.is_valid
        assert rep.errors == []
        assert not any(i.code == "DISCONNECTED_BLOCK" for i in rep.errors)

        # Truly unconnected LO still triggers DISCONNECTED_BLOCK
        orphan_lo = LocalOscillatorBlock(id="lo_orphan", name="Unused LO")
        topo.add_block(orphan_lo)
        rep_orphan = validate_topology(topo)
        assert any(
            i.code == "DISCONNECTED_BLOCK" and "lo_orphan" in i.block_ids
            for i in rep_orphan.errors
        )

        # LO wired only to an orphan mixer outside the signal path still triggers DISCONNECTED_BLOCK
        topo_om = ReceiverTopology()
        _wire(topo_om, [RxAntennaBlock(id="ant", name="Ant"), LNABlock(id="lna", name="LNA")])
        topo_om.add_block(MixerBlock(id="mix_orphan", name="Orphan Mixer"))
        topo_om.add_block(LocalOscillatorBlock(id="lo_om", name="Orphan Mixer LO"))
        topo_om.connect("lo_om", "mix_orphan", ConnectionKind.LO)
        rep_om = validate_topology(topo_om)
        assert any(
            i.code == "DISCONNECTED_BLOCK" and "lo_om" in i.block_ids
            for i in rep_om.errors
        )

    def test_empty_signal_path_warning(self) -> None:
        topo = ReceiverTopology()
        topo.add_block(RxAntennaBlock(id="ant", name="Ant"))
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.can_simulate
        assert any(i.code == "EMPTY_SIGNAL_PATH" for i in rep.warnings)


class TestMixerLOAndParametricChecks:
    def test_mixer_missing_and_multiple_los(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        mix = MixerBlock(id="mix", name="Mix")
        _wire(topo, [ant, mix])
        rep = validate_topology(topo)
        assert rep.can_simulate
        assert any(i.code == "MIXER_MISSING_LO" for i in rep.errors)

        lo1 = LocalOscillatorBlock(id="lo1", name="LO1", lo_freq_hz=10.6e9)
        lo2 = LocalOscillatorBlock(id="lo2", name="LO2", lo_freq_hz=10.5e9)
        topo.add_block(lo1)
        topo.add_block(lo2)
        topo.connect("lo1", "mix", ConnectionKind.LO)
        topo.connect("lo2", "mix", ConnectionKind.LO)
        rep2 = validate_topology(topo)
        assert any(i.code == "MIXER_MULTIPLE_LOS" for i in rep2.errors)

    def test_non_physical_parameters_blocked(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(
            id="ant",
            name="Ant",
            noise_temp_k=-10.0,
            bandwidth_hz=0.0,
            rf_freq_hz=-1.0,
            antenna_loss_db=-0.5,
            antenna_phys_temp_k=-5.0,
        )
        cab = CableBlock(id="cab", name="Cable", loss_db=-2.0, physical_temp_k=-1.0)
        lna = LNABlock(id="lna", name="LNA", gain_db=float("nan"), noise_figure_db=-3.0)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=0.0)
        mix = MixerBlock(id="mix", name="Mix")
        _wire(topo, [ant, cab, lna, mix])
        topo.add_block(lo)
        topo.connect("lo", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        assert not rep.can_simulate
        codes = {i.code for i in rep.errors}
        assert {
            "NON_PHYSICAL_ANTENNA_TEMP",
            "INVALID_BANDWIDTH",
            "INVALID_RF_FREQUENCY",
            "NON_PHYSICAL_LOSS",
            "NON_PHYSICAL_TEMP",
            "NEGATIVE_CABLE_LOSS",
            "NON_PHYSICAL_CABLE_TEMP",
            "INVALID_GAIN",
            "NON_PHYSICAL_NOISE",
            "INVALID_LO_FREQUENCY",
        }.issubset(codes)

    def test_zero_kelvin_antenna_warning(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", noise_temp_k=0.0)
        lna = LNABlock(id="lna", name="LNA")
        _wire(topo, [ant, lna])
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.can_simulate
        assert any(i.code == "ZERO_ANTENNA_TEMP" for i in rep.warnings)

    def test_zero_kelvin_physical_temps_and_negative_isolation_rejection_block(self) -> None:
        # RxAntenna physical feed temp = 0 K must error and block (unlike TA = 0 K warning)
        topo_ant = ReceiverTopology()
        _wire(
            topo_ant,
            [
                RxAntennaBlock(id="ant", name="Ant", antenna_phys_temp_k=0.0),
                LNABlock(id="lna", name="LNA"),
            ],
        )
        rep_ant = validate_topology(topo_ant)
        assert not rep_ant.can_simulate
        assert any(i.code == "NON_PHYSICAL_TEMP" for i in rep_ant.errors)

        # Cable, BPF, and OMT at physical_temp_k = 0 K must each error and block
        for blk, code in (
            (CableBlock(id="cab", name="Cable", physical_temp_k=0.0), "NON_PHYSICAL_CABLE_TEMP"),
            (BandPassFilterBlock(id="bpf", name="BPF", physical_temp_k=0.0), "NON_PHYSICAL_FILTER_TEMP"),
            (DiplexerOMTBlock(id="omt", name="OMT", physical_temp_k=0.0), "NON_PHYSICAL_DIPLEXER_TEMP"),
            (DiplexerOMTBlock(id="omt", name="OMT", tx_rx_isolation_db=-5.0), "INVALID_TX_RX_ISOLATION"),
            (BandPassFilterBlock(id="bpf", name="BPF", image_rejection_db=-1.0), "INVALID_FILTER_REJECTION"),
        ):
            topo = ReceiverTopology()
            _wire(topo, [RxAntennaBlock(id="ant", name="Ant"), blk])
            rep = validate_topology(topo)
            assert not rep.can_simulate, f"{code} should block simulation"
            assert any(i.code == code for i in rep.errors), f"Expected {code} in {rep.errors}"


class TestRFPlacementOverdriveAndFrequencyChecks:
    def test_lna_after_if_error_with_detailed_explanation(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", signal_power_dbw=-120.0)
        mix = MixerBlock(id="mix", name="Mix")
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        if_amp = IFAmplifierBlock(id="if", name="IF Amp", gain_db=30.0)
        lna = LNABlock(id="lna", name="LNA", max_input_power_dbm=-20.0)
        _wire(topo, [ant, mix, if_amp, lna])
        topo.add_block(lo)
        topo.connect("lo", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        assert rep.can_simulate
        assert not rep.is_valid
        lna_err = [i for i in rep.errors if i.code == "LNA_AFTER_IF"]
        assert len(lna_err) == 1
        msg = lna_err[0].message.lower()
        assert "friis" in msg
        assert "saturation" in msg or "overdrive" in msg

    def test_lna_after_mixer_error(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        mix = MixerBlock(id="mix", name="Mix")
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        lna = LNABlock(id="lna", name="LNA")
        _wire(topo, [ant, mix, lna])
        topo.add_block(lo)
        topo.connect("lo", "mix", ConnectionKind.LO)

        rep = validate_topology(topo)
        assert rep.can_simulate
        assert any(i.code == "LNA_AFTER_MIXER" for i in rep.errors)
        assert not any(i.code == "LNA_AFTER_IF" for i in rep.errors)

    def test_lna_after_lossy_line_warning(self) -> None:
        topo = get_preset("slides_75_lna_after_cable")
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.can_simulate
        assert any(i.code == "LNA_AFTER_LOSSY_LINE" for i in rep.warnings)

    def test_if_amp_before_mixer_only_triggers_with_downstream_mixer(self) -> None:
        # Generic mixer-less cascade must NOT trigger IF_AMP_BEFORE_MIXER
        topo_no_mix = get_preset("worked_problem_1")
        rep_no_mix = validate_topology(topo_no_mix)
        assert rep_no_mix.is_valid
        assert not any(i.code == "IF_AMP_BEFORE_MIXER" for i in rep_no_mix.warnings)

        # Placing IF Amp before Mixer triggers warning
        topo_with_mix = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        if_amp = IFAmplifierBlock(id="if", name="IF Amp")
        mix = MixerBlock(id="mix", name="Mix")
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        _wire(topo_with_mix, [ant, if_amp, mix])
        topo_with_mix.add_block(lo)
        topo_with_mix.connect("lo", "mix", ConnectionKind.LO)

        rep_with_mix = validate_topology(topo_with_mix)
        assert rep_with_mix.is_valid
        assert any(i.code == "IF_AMP_BEFORE_MIXER" for i in rep_with_mix.warnings)

    def test_lna_overdrive_and_sanity_checks(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", signal_power_dbw=-40.0)  # -10 dBm
        lna = LNABlock(
            id="lna",
            name="LNA",
            gain_db=0.0,
            noise_figure_db=8.0,
            max_input_power_dbm=-20.0,
        )
        _wire(topo, [ant, lna])

        rep = validate_topology(topo)
        assert rep.can_simulate
        assert any(i.code == "LNA_OVERDRIVE_RISK" for i in rep.errors)
        assert any(i.code == "LNA_SANITY_CHECK" for i in rep.warnings)

    def test_zero_if_upconversion_and_multi_conversion_info(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=10.0e9)
        m1 = MixerBlock(id="m1", name="Mix1", sideband=MixerSideband.LOW_SIDE)
        lo1 = LocalOscillatorBlock(id="lo1", name="LO1", lo_freq_hz=10.0e9)  # 0 Hz output
        m2 = MixerBlock(id="m2", name="Mix2", sideband=MixerSideband.SUM)
        lo2 = LocalOscillatorBlock(id="lo2", name="LO2", lo_freq_hz=2.0e9)  # upconversion
        m3 = MixerBlock(id="m3", name="Mix3", sideband=MixerSideband.LOW_SIDE)
        lo3 = LocalOscillatorBlock(id="lo3", name="LO3", lo_freq_hz=1.93e9)  # -> 70 MHz

        _wire(topo, [ant, m1, m2, m3])
        for lo, m in ((lo1, m1), (lo2, m2), (lo3, m3)):
            topo.add_block(lo)
            topo.connect(lo.id, m.id, ConnectionKind.LO)

        rep = validate_topology(topo)
        assert rep.is_valid
        assert any(i.code == "ZERO_IF_OUTPUT" for i in rep.warnings)
        assert any(i.code == "UPCONVERSION_DETECTED" for i in rep.warnings)
        assert any(i.code == "MULTI_CONVERSION_INFO" and i.severity == Severity.INFO for i in rep.infos)

    def test_valid_single_and_dual_conversion_clean(self) -> None:
        for pid in ("single_conv_with_lna", "single_conv_no_lna", "dual_conv_with_lna", "dual_conv_no_lna"):
            rep = validate_topology(get_preset(pid))
            assert rep.is_valid, f"{pid} failed validation: {rep.errors}"
            assert rep.warnings == [], f"{pid} had unexpected warnings: {rep.warnings}"
            assert rep.can_simulate

    def test_mixer_and_lnb_sideband_mismatch_warning(self) -> None:
        # Mixer HIGH_SIDE with f_LO (10.6 GHz) < f_RF (12.0 GHz) -> warns and suggests 13.4 GHz
        topo_hs = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9)
        mix = MixerBlock(id="mix", name="Mix", sideband=MixerSideband.HIGH_SIDE)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        _wire(topo_hs, [ant, mix])
        topo_hs.add_block(lo)
        topo_hs.connect("lo", "mix", ConnectionKind.LO)
        rep_hs = validate_topology(topo_hs)
        assert rep_hs.can_simulate
        mm_hs = [i for i in rep_hs.warnings if i.code == "MIXER_SIDEBAND_MISMATCH"]
        assert len(mm_hs) == 1
        assert "13.4" in mm_hs[0].suggestion

        # Mixer LOW_SIDE with f_LO (13.4 GHz) > f_RF (12.0 GHz) -> warns and suggests 10.6 GHz
        mix.sideband = MixerSideband.LOW_SIDE
        lo.lo_freq_hz = 13.4e9
        rep_ls = validate_topology(topo_hs)
        assert rep_ls.can_simulate
        mm_ls = [i for i in rep_ls.warnings if i.code == "MIXER_SIDEBAND_MISMATCH"]
        assert len(mm_ls) == 1
        assert "10.6" in mm_ls[0].suggestion

        # LNB LOW_SIDE with f_LO (5.15 GHz) > f_RF (3.95 GHz) -> warns
        topo_lnb = ReceiverTopology()
        _wire(
            topo_lnb,
            [
                RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=3.95e9),
                LNBBlock(id="lnb", name="C LNB", lo_freq_hz=5.15e9, sideband=MixerSideband.LOW_SIDE),
            ],
        )
        rep_lnb = validate_topology(topo_lnb)
        assert any(i.code == "MIXER_SIDEBAND_MISMATCH" for i in rep_lnb.warnings)

        # Zero-IF (f_LO == f_RF) emits ZERO_IF_OUTPUT, not MIXER_SIDEBAND_MISMATCH
        mix.sideband = MixerSideband.HIGH_SIDE
        lo.lo_freq_hz = 12.0e9
        rep_zif = validate_topology(topo_hs)
        assert any(i.code == "ZERO_IF_OUTPUT" for i in rep_zif.warnings)
        assert not any(i.code == "MIXER_SIDEBAND_MISMATCH" for i in rep_zif.warnings)

        # Matching LOW_SIDE, HIGH_SIDE, and SUM emit no mismatch warning
        for sb, lo_hz in (
            (MixerSideband.LOW_SIDE, 10.6e9),
            (MixerSideband.HIGH_SIDE, 13.4e9),
            (MixerSideband.SUM, 10.6e9),
            (MixerSideband.SUM, 13.4e9),
        ):
            mix.sideband = sb
            lo.lo_freq_hz = lo_hz
            rep_ok = validate_topology(topo_hs)
            assert not any(i.code == "MIXER_SIDEBAND_MISMATCH" for i in rep_ok.warnings)
