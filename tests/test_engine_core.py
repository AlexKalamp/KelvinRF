"""Comprehensive unit tests for Stage 1 core RF noise engine.

Benchmarks are taken directly from:
- Course slides ("Ανάλυση και Σχεδίαση Δορυφορικών Ζεύξεων", pp. 72, 75, 76, 107, 109)
- Textbook ("Δορυφορικές Επικοινωνίες", Table 8.1 & Problem 8.1, pp. 291, 300-302)
- Worked Noise Problems ("Ενδεικτικά Πρόβλήματα Μοντελοποίησης Θορύβου", Problems 1-3)
"""

from __future__ import annotations

import math
import subprocess
import sys

import pytest

from src.engine import (
    K_BOLTZMANN,
    T0_KELVIN,
    CableBlock,
    ConnectionKind,
    IFAmplifierBlock,
    LNABlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    antenna_temp_with_internal_loss,
    antenna_temp_with_rain,
    attenuator_input_noise_temp,
    attenuator_noise_factor,
    attenuator_output_noise_temp,
    calculate_friis_chain,
    db_to_linear,
    dbm_to_dbw,
    dbm_to_watts,
    dbw_to_dbm,
    dbw_to_watts,
    factor_to_nf_db,
    factor_to_temp,
    format_frequency,
    linear_to_db,
    nf_db_to_factor,
    nf_db_to_temp,
    temp_to_factor,
    temp_to_nf_db,
    watts_to_dbm,
    watts_to_dbw,
)


def _wire_serial_chain(topology: ReceiverTopology, blocks: list) -> None:
    for block in blocks:
        topology.add_block(block)
    for src, dst in zip(blocks[:-1], blocks[1:]):
        topology.connect(src.id, dst.id, ConnectionKind.SIGNAL)


class TestConstantsAndConversions:
    """Verify unit conversions, Table 8.1 values, and domain validation."""

    @pytest.mark.parametrize(
        "temp_k, expected_nf_db",
        [
            (0.0, 0.0),
            (100.0, 1.29),
            (290.0, 3.01),
            (1000.0, 6.48),
        ],
    )
    def test_table_8_1_temp_to_nf_roundtrip(
        self, temp_k: float, expected_nf_db: float
    ) -> None:
        nf_db = temp_to_nf_db(temp_k)
        assert nf_db == pytest.approx(expected_nf_db, abs=0.015)
        assert nf_db_to_temp(nf_db) == pytest.approx(temp_k, abs=1e-9)

    def test_power_and_factor_conversions(self) -> None:
        assert db_to_linear(20.0) == pytest.approx(100.0)
        assert linear_to_db(100.0) == pytest.approx(20.0)
        assert watts_to_dbw(100.0) == pytest.approx(20.0)
        assert dbw_to_watts(20.0) == pytest.approx(100.0)
        assert watts_to_dbm(1.0e-3) == pytest.approx(0.0)
        assert dbm_to_watts(0.0) == pytest.approx(1.0e-3)
        assert dbw_to_dbm(-120.0) == pytest.approx(-90.0)
        assert dbm_to_dbw(-90.0) == pytest.approx(-120.0)
        assert nf_db_to_factor(3.0103) == pytest.approx(2.0, rel=1e-4)
        assert factor_to_nf_db(2.0) == pytest.approx(3.0103, rel=1e-4)
        assert factor_to_temp(2.0) == pytest.approx(T0_KELVIN)
        assert temp_to_factor(T0_KELVIN) == pytest.approx(2.0)

    def test_attenuator_slide_72(self) -> None:
        # Slide 72: L_ATT = 0.5 dB, T_ATT = 190 K -> Te = 23.18 K, T_out = 20.66 K
        te_in = attenuator_input_noise_temp(loss_db=0.5, t_phys_k=190.0)
        te_out = attenuator_output_noise_temp(loss_db=0.5, t_phys_k=190.0)
        assert te_in == pytest.approx(23.18, abs=0.02)
        assert te_out == pytest.approx(20.66, abs=0.02)
        assert attenuator_noise_factor(loss_db=3.0, t_phys_k=T0_KELVIN) == pytest.approx(
            db_to_linear(3.0)
        )

    def test_antenna_rain_and_internal_loss(self) -> None:
        # Slide 109: T_sky = 20 K, T_ground = 45 K, A_rain = 7 dB, T_rain = 275 K -> 269 K
        t_a_rain = antenna_temp_with_rain(
            t_sky_k=20.0, t_ground_k=45.0, rain_loss_db=7.0, t_rain_k=275.0
        )
        assert t_a_rain == pytest.approx(269.1, abs=0.2)

        t_a_int = antenna_temp_with_internal_loss(t_a_k=65.0, antenna_loss_db=0.5, t_phys_k=290.0)
        expected = 65.0 / db_to_linear(0.5) + 290.0 * (1.0 - 1.0 / db_to_linear(0.5))
        assert t_a_int == pytest.approx(expected)

    def test_format_frequency(self) -> None:
        assert format_frequency(12.0e9) == "12 GHz"
        assert format_frequency(70.0e6) == "70 MHz"
        assert format_frequency(500.0e3) == "500 kHz"
        assert format_frequency(50.0) == "50 Hz"

    def test_invalid_domain_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            linear_to_db(0.0)
        with pytest.raises(ValueError):
            linear_to_db(-5.0)
        with pytest.raises(ValueError):
            nf_db_to_factor(-0.5)
        with pytest.raises(ValueError):
            factor_to_nf_db(0.9)
        with pytest.raises(ValueError):
            factor_to_temp(0.5)
        with pytest.raises(ValueError):
            temp_to_factor(-10.0)
        with pytest.raises(ValueError):
            attenuator_input_noise_temp(-1.0, 290.0)
        with pytest.raises(ValueError):
            attenuator_input_noise_temp(1.0, -5.0)


class TestLectureAndTextbookBenchmarks:
    """Validate Friis cascade and chain metrics against course PDF benchmarks."""

    def test_slides_75_76_lna_before_vs_after_cable(self) -> None:
        # Slides 75 & 76: TA=25 K, L=0.5 dB (T_phys=190 K), LNA(G=20 dB, Te=5 K), RX(Te=50 K)
        # Case A (Slide 75): Antenna -> Cable -> LNA -> Receiver => T_sys = 54.35 K
        topo_cable_first = ReceiverTopology(name="Cable First")
        ant_a = RxAntennaBlock(id="ant", name="Antenna", noise_temp_k=25.0)
        cable_a = CableBlock(id="cab", name="Feeder", loss_db=0.5, physical_temp_k=190.0)
        lna_a = LNABlock(
            id="lna",
            name="LNA",
            gain_db=20.0,
            noise_temp_k=5.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        rx_a = IFAmplifierBlock(
            id="rx",
            name="Receiver",
            gain_db=40.0,
            noise_temp_k=50.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        _wire_serial_chain(topo_cable_first, [ant_a, cable_a, lna_a, rx_a])
        res_a = analyze_topology(topo_cable_first)
        assert res_a.t_sys_k == pytest.approx(54.35, abs=0.05)

        # Case B (Slide 76): Antenna -> LNA -> Cable -> Receiver => T_sys = 30.79 K
        topo_lna_first = ReceiverTopology(name="LNA First")
        ant_b = RxAntennaBlock(id="ant", name="Antenna", noise_temp_k=25.0)
        lna_b = LNABlock(
            id="lna",
            name="LNA",
            gain_db=20.0,
            noise_temp_k=5.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        cable_b = CableBlock(id="cab", name="Feeder", loss_db=0.5, physical_temp_k=190.0)
        rx_b = IFAmplifierBlock(
            id="rx",
            name="Receiver",
            gain_db=40.0,
            noise_temp_k=50.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        _wire_serial_chain(topo_lna_first, [ant_b, lna_b, cable_b, rx_b])
        res_b = analyze_topology(topo_lna_first)
        assert res_b.t_sys_k == pytest.approx(30.79, abs=0.05)

    def test_textbook_problem_8_1(self) -> None:
        # Textbook pp. 300-302:
        # Ant(TA=40 K, C=1 pW=-120 dBW) -> LNA(26 dB, 5 K) -> Cable(1 dB, Te=45 K)
        # -> Downconverter(-13 dB, 500 K) -> IF Amp(30 dB, NF=6.5 dB => F=4.467, Te=1005.43 K)
        cable_phys_temp = 45.0 / (db_to_linear(1.0) - 1.0)  # ~173.795 K so Te_cable == 45 K
        topo = ReceiverTopology(name="Problem 8.1")
        ant = RxAntennaBlock(
            id="ant",
            name="Antenna",
            noise_temp_k=40.0,
            signal_power_dbw=watts_to_dbw(1.0e-12),
            bandwidth_hz=1.0e6,
        )
        lna = LNABlock(
            id="lna",
            name="LNA",
            gain_db=26.0,
            noise_temp_k=5.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        cable = CableBlock(
            id="cab",
            name="Transmission Line",
            loss_db=1.0,
            physical_temp_k=cable_phys_temp,
        )
        mixer = MixerBlock(
            id="mix",
            name="Downconverter",
            gain_db=-13.0,
            noise_temp_k=500.0,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        if_amp = IFAmplifierBlock(
            id="if_amp",
            name="IF Amplifier",
            gain_db=30.0,
            noise_figure_db=6.5,
            noise_input_mode=NoiseInputMode.NF_DB,
        )
        _wire_serial_chain(topo, [ant, lna, cable, mixer, if_amp])

        res = analyze_topology(topo)
        # Exact double-precision gives T_sys = 110.130 K (textbook rounds G2=0.794, G3=0.05 -> 110.31 K)
        assert res.t_sys_k == pytest.approx(110.1295, abs=1e-3)
        assert res.t_sys_k == pytest.approx(110.31, rel=2e-3)
        assert res.c_n0_out_db_hz == pytest.approx(88.17, abs=0.05)

        # Input-referred noise contributions at Point 1 (Antenna output)
        contribs = [s.input_referred_temp_contribution_k for s in res.stages]
        assert contribs[0] == pytest.approx(40.0, abs=0.05)
        assert contribs[1] == pytest.approx(5.0, abs=0.05)
        assert contribs[2] == pytest.approx(0.113, abs=0.005)
        assert contribs[3] == pytest.approx(1.582, abs=0.01)
        assert contribs[4] == pytest.approx(63.435, abs=0.01)
        assert contribs[4] == pytest.approx(63.62, rel=3e-3)

        # Progressive noise temperatures at points 1..5 (allowing ~0.3% for textbook rounding)
        out_temps = [s.output_noise_temp_k for s in res.stages]
        assert out_temps[0] == pytest.approx(40.0, rel=1e-3)
        assert out_temps[1] == pytest.approx(17915.0, rel=2e-3)
        assert out_temps[2] == pytest.approx(14260.0, rel=3e-3)
        assert out_temps[3] == pytest.approx(738.0, rel=5e-3)
        assert out_temps[4] == pytest.approx(1743435.0, rel=5e-3)

        # Referred T_sys at each stage output matches Problem 8.1 Point 1..5 table
        referred_tsys = [s.referred_total_tsys_at_output_k for s in res.stages]
        assert referred_tsys[0] == pytest.approx(110.31, rel=2e-3)
        assert referred_tsys[1] == pytest.approx(43915.23, rel=2e-3)
        assert referred_tsys[2] == pytest.approx(34868.69, rel=3e-3)
        assert referred_tsys[3] == pytest.approx(1743.43, rel=5e-3)
        assert referred_tsys[4] == pytest.approx(1743434.66, rel=5e-3)

    def test_worked_problem_1_three_stage_friis(self) -> None:
        # Worked Problems PDF - Problem 1:
        # G = [10, 16, 20] dB, T = [1800, 2700, 4800] K -> T_comp ≈ 2082.06 K
        gains = [db_to_linear(10.0), db_to_linear(16.0), db_to_linear(20.0)]
        temps = [1800.0, 2700.0, 4800.0]
        t_comp, _, _ = calculate_friis_chain(gains, temps)
        assert t_comp == pytest.approx(2082.06, abs=0.1)

    def test_worked_problem_2_preamp_and_lna_comparison(self) -> None:
        # Worked Problems PDF - Problem 2:
        # Preamp (G=20 dB, NF=6 dB) -> 3 dB Lossy Line -> Amp (G=60 dB, NF=16 dB)
        topo = ReceiverTopology(name="Worked Problem 2")
        ant = RxAntennaBlock(id="ant", name="Antenna", noise_temp_k=0.0)
        lna = LNABlock(id="lna", name="Preamplifier", gain_db=20.0, noise_figure_db=6.0)
        cable = CableBlock(id="cab", name="Lossy Line", loss_db=3.0, physical_temp_k=T0_KELVIN)
        amp = IFAmplifierBlock(id="amp", name="Amplifier", gain_db=60.0, noise_figure_db=16.0)
        _wire_serial_chain(topo, [ant, lna, cable, amp])

        res = analyze_topology(topo)
        assert res.nf_comp_db == pytest.approx(6.78, abs=0.05)
        assert res.lna_comparison is not None
        assert res.lna_comparison.with_lna_nf_comp_db == pytest.approx(6.78, abs=0.05)
        assert res.lna_comparison.without_lna_nf_comp_db == pytest.approx(19.00, abs=0.05)
        assert res.lna_comparison.delta_nf_db < -12.0

    def test_worked_problem_3_snr_and_lna_sizing_verification(self) -> None:
        # Worked Problems PDF - Problem 3:
        # Ant(TA=150 K, Si=1e-11 W, B=10 MHz) -> 4 dB Line -> Rx(G=10 dB, NF=16 dB)
        topo_no_lna = ReceiverTopology(name="Worked Problem 3 (No LNA)")
        ant1 = RxAntennaBlock(
            id="ant",
            name="Antenna",
            noise_temp_k=150.0,
            signal_power_dbw=watts_to_dbw(1.0e-11),
            bandwidth_hz=10.0e6,
        )
        line1 = CableBlock(id="line", name="Feed Line", loss_db=4.0, physical_temp_k=T0_KELVIN)
        rx1 = IFAmplifierBlock(id="rx", name="Receiver", gain_db=10.0, noise_figure_db=16.0)
        _wire_serial_chain(topo_no_lna, [ant1, line1, rx1])

        res_no_lna = analyze_topology(topo_no_lna)
        assert res_no_lna.f_comp_linear == pytest.approx(100.0, rel=1e-2)
        assert res_no_lna.nf_comp_db == pytest.approx(20.0, abs=0.05)
        assert res_no_lna.t_sys_k == pytest.approx(28860.0, rel=1e-2)
        assert res_no_lna.snr_out_db == pytest.approx(4.0, abs=0.05)
        assert res_no_lna.lna_comparison is None

        # Adding LNA(NF=2 dB, G=5.13 dB) improves SNR_out by +5 dB to ~9.00 dB
        topo_with_lna = ReceiverTopology(name="Worked Problem 3 (With LNA)")
        ant2 = RxAntennaBlock(
            id="ant",
            name="Antenna",
            noise_temp_k=150.0,
            signal_power_dbw=watts_to_dbw(1.0e-11),
            bandwidth_hz=10.0e6,
        )
        lna2 = LNABlock(id="lna", name="LNA", gain_db=5.13, noise_figure_db=2.0)
        line2 = CableBlock(id="line", name="Feed Line", loss_db=4.0, physical_temp_k=T0_KELVIN)
        rx2 = IFAmplifierBlock(id="rx", name="Receiver", gain_db=10.0, noise_figure_db=16.0)
        _wire_serial_chain(topo_with_lna, [ant2, lna2, line2, rx2])

        res_with_lna = analyze_topology(topo_with_lna)
        assert res_with_lna.snr_out_db == pytest.approx(9.0, abs=0.05)
        assert res_with_lna.lna_comparison is not None
        assert res_with_lna.lna_comparison.delta_snr_lna_db == pytest.approx(5.0, abs=0.05)
        assert res_with_lna.lna_comparison.without_lna_snr_out_db == pytest.approx(
            res_no_lna.snr_out_db, abs=1e-9
        )

    def test_downlink_g_over_t_slide_107(self) -> None:
        # Slide 107: GR = 51.8 - 0.6 = 51.2 dBi, TA = 65 K, L_FRX = 0.5 dB (290 K), NF_RX = 1.0 dB
        topo = ReceiverTopology(name="Downlink Slide 107")
        ant = RxAntennaBlock(
            id="ant",
            name="ES Dish",
            noise_temp_k=65.0,
            gain_dbi=51.2,
        )
        feeder = CableBlock(id="cab", name="Feeder", loss_db=0.5, physical_temp_k=290.0)
        rx = IFAmplifierBlock(id="rx", name="Receiver", gain_db=30.0, noise_figure_db=1.0)
        _wire_serial_chain(topo, [ant, feeder, rx])

        res = analyze_topology(topo)
        assert res.g_over_t_db_k == pytest.approx(28.5, abs=0.1)


class TestDownconversionAndEdgeCases:
    """Verify single/dual downconversion tracking, topology mechanics, and edge cases."""

    def test_single_downconversion_frequency_tracking(self) -> None:
        topo = ReceiverTopology(name="Single Conversion")
        ant = RxAntennaBlock(id="ant", name="Rx Ant", rf_freq_hz=12.0e9, noise_temp_k=50.0)
        lna = LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=1.0)
        mixer = MixerBlock(
            id="mix1",
            name="Mixer",
            gain_db=-6.0,
            noise_figure_db=7.0,
            sideband=MixerSideband.LOW_SIDE,
        )
        lo = LocalOscillatorBlock(id="lo1", name="LO1", lo_freq_hz=10.6e9)
        if_amp = IFAmplifierBlock(id="if1", name="IF Amp", gain_db=30.0, noise_figure_db=5.0)

        _wire_serial_chain(topo, [ant, lna, mixer, if_amp])
        topo.add_block(lo)
        topo.connect(lo.id, mixer.id, ConnectionKind.LO)

        res = analyze_topology(topo)
        assert res.architecture_type == "Single Downconversion"
        assert res.mixer_count == 1
        assert res.final_freq_hz == pytest.approx(1.4e9)
        mixer_stage = res.stages[2]
        assert mixer_stage.lo_freq_hz == pytest.approx(10.6e9)
        assert mixer_stage.output_freq_hz == pytest.approx(1.4e9)
        assert mixer_stage.image_freq_hz == pytest.approx(9.2e9)
        assert res.total_gain_db == pytest.approx(25.0 - 6.0 + 30.0)

    def test_dual_downconversion_frequency_tracking(self) -> None:
        topo = ReceiverTopology(name="Dual Conversion")
        ant = RxAntennaBlock(id="ant", name="Rx Ant", rf_freq_hz=12.0e9, noise_temp_k=50.0)
        lna = LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=1.0)
        mix1 = MixerBlock(
            id="mix1",
            name="Mixer 1",
            gain_db=-6.0,
            noise_figure_db=7.0,
            sideband=MixerSideband.LOW_SIDE,
        )
        lo1 = LocalOscillatorBlock(id="lo1", name="LO1", lo_freq_hz=10.6e9)
        if1 = IFAmplifierBlock(id="if1", name="IF1 Amp", gain_db=20.0, noise_figure_db=4.0)
        mix2 = MixerBlock(
            id="mix2",
            name="Mixer 2",
            gain_db=-6.0,
            noise_figure_db=8.0,
            sideband=MixerSideband.HIGH_SIDE,
        )
        lo2 = LocalOscillatorBlock(id="lo2", name="LO2", lo_freq_hz=1.47e9)
        if2 = IFAmplifierBlock(id="if2", name="IF2 Amp", gain_db=25.0, noise_figure_db=6.0)

        _wire_serial_chain(topo, [ant, lna, mix1, if1, mix2, if2])
        topo.add_block(lo1)
        topo.add_block(lo2)
        topo.connect(lo1.id, mix1.id, ConnectionKind.LO)
        topo.connect(lo2.id, mix2.id, ConnectionKind.LO)

        res = analyze_topology(topo)
        assert res.architecture_type == "Dual Downconversion"
        assert res.mixer_count == 2
        assert res.stages[2].output_freq_hz == pytest.approx(1.4e9)
        assert res.stages[4].output_freq_hz == pytest.approx(70.0e6)
        assert res.stages[4].image_freq_hz == pytest.approx(1.54e9)
        assert res.final_freq_hz == pytest.approx(70.0e6)

    def test_antenna_only_chain(self) -> None:
        topo = ReceiverTopology(name="Antenna Only")
        ant = RxAntennaBlock(
            id="ant",
            name="Antenna",
            noise_temp_k=100.0,
            gain_dbi=35.0,
            signal_power_dbw=-130.0,
            bandwidth_hz=1.0e6,
        )
        topo.add_block(ant)

        res = analyze_topology(topo)
        assert res.architecture_type == "Direct / No Downconversion"
        assert res.t_comp_k == 0.0
        assert res.f_comp_linear == 1.0
        assert res.nf_comp_db == 0.0
        assert res.t_sys_k == pytest.approx(100.0)
        assert res.total_gain_db == 0.0
        assert res.delta_snr_chain_db == pytest.approx(0.0)
        assert res.g_over_t_db_k == pytest.approx(35.0 - 20.0)
        expected_n_in = K_BOLTZMANN * 100.0 * 1.0e6
        assert res.noise_in_w == pytest.approx(expected_n_in)

    def test_disabled_block_bypass_and_removal(self) -> None:
        topo = ReceiverTopology(name="Bypass Test")
        ant = RxAntennaBlock(id="ant", name="Ant", noise_temp_k=50.0)
        lna = LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=0.8, enabled=False)
        cab = CableBlock(id="cab", name="Cable", loss_db=3.0)
        _wire_serial_chain(topo, [ant, lna, cab])

        res = analyze_topology(topo)
        assert len(res.stages) == 2  # Ant + Cable (LNA bypassed)
        assert res.total_gain_db == pytest.approx(-3.0)
        assert res.lna_comparison is None

        # Removing a block cleans up incident connections cleanly
        topo.remove_block("lna")
        assert topo.get_block("lna") is None
        assert all(c.source_id != "lna" and c.target_id != "lna" for c in topo.connections)

    def test_zero_kelvin_antenna_and_stage_sync(self) -> None:
        topo = ReceiverTopology(name="Zero Kelvin Antenna")
        ant = RxAntennaBlock(id="ant", name="Cold Ant", noise_temp_k=0.0, bandwidth_hz=1.0e6)
        amp = IFAmplifierBlock(id="amp", name="Amp", gain_db=20.0, noise_figure_db=3.0)
        _wire_serial_chain(topo, [ant, amp])

        res = analyze_topology(topo)
        assert math.isinf(res.snr_in_db)
        assert math.isinf(res.c_n0_in_db_hz)
        assert res.delta_snr_chain_db == -math.inf
        assert math.isfinite(res.snr_out_db)

        # Verify ActiveStageBlock setters sync NF and Te accurately
        amp.set_noise_temp_k(290.0)
        assert amp.noise_input_mode == NoiseInputMode.TEMP_K
        assert amp.noise_figure_db == pytest.approx(10.0 * math.log10(2.0))
        amp.set_noise_figure_db(0.0)
        assert amp.noise_input_mode == NoiseInputMode.NF_DB
        assert amp.noise_temp_k == pytest.approx(0.0)

    def test_zero_gui_imports_in_engine(self) -> None:
        code = (
            "import sys, src.engine; "
            "bad = [m for m in sys.modules if m.startswith(('PySide6','PyQt','tkinter','matplotlib'))]; "
            "assert not bad, bad"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
