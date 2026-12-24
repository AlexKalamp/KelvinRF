"""Built-in receiver architecture presets and course benchmark topologies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from src.i18n import L, is_greek

from .constants import T0_KELVIN, db_to_linear, watts_to_dbw
from .models import (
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
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)
from .scenarios import (
    CascadedStageSpec,
    build_cascaded_stages_topology,
    build_lna_sizing_topology,
    build_preamp_lossy_line_topology,
)


@dataclass(frozen=True)
class PresetInfo:
    """Metadata and factory callback for a built-in receiver topology preset."""

    id: str
    name: str
    category: str
    description: str
    builder: Callable[[], ReceiverTopology]


def _wire_chain(topology: ReceiverTopology, blocks: list[ReceiverBlock]) -> None:
    for block in blocks:
        topology.add_block(block)
    for src, dst in zip(blocks[:-1], blocks[1:]):
        topology.connect(src.id, dst.id, ConnectionKind.SIGNAL)


def _build_single_conversion(with_lna: bool) -> ReceiverTopology:
    # Aplos ypovibasmos Ku-band (12 GHz -> 1.4 GHz me LO=10.6 GHz): zeygari Me/Xwris LNA
    # gia amesh optikh kai arithmhtikh sygkrish ths Friis katastolhs thorybou.
    suffix = "With LNA" if with_lna else "Without LNA"
    topo = ReceiverTopology(
        name=f"Single Downconversion (Ku-Band, {suffix})",
        description=(
            "12 GHz Ku-band receiver converting directly to 1.4 GHz IF "
            f"{'with a front-end LNA' if with_lna else 'without a front-end LNA'}."
        ),
    )

    x = 80.0
    y = 200.0
    step = 260.0
    chain: list[ReceiverBlock] = []

    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(x, y),
        noise_temp_k=50.0,
        gain_dbi=40.0,
        signal_power_dbw=-120.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    chain.append(ant)
    x += step

    if with_lna:
        chain.append(
            LNABlock(
                id="lna",
                name="LNA",
                position=(x, y),
                gain_db=25.0,
                noise_figure_db=0.8,
                noise_input_mode=NoiseInputMode.NF_DB,
                iip3_dbm=0.0,
                p1db_in_dbm=-10.0,
            )
        )
        x += step

    chain.append(
        CableBlock(
            id="cable",
            name="Feeder Cable",
            position=(x, y),
            loss_db=1.5,
            physical_temp_k=T0_KELVIN,
        )
    )
    x += step

    mix = MixerBlock(
        id="mix1",
        name="Downconverter",
        position=(x, y),
        gain_db=-7.0,
        noise_figure_db=7.0,
        sideband=MixerSideband.LOW_SIDE,
        iip3_dbm=12.0,
        p1db_in_dbm=2.0,
    )
    lo = LocalOscillatorBlock(
        id="lo1",
        name="LO (10.6 GHz)",
        position=(x, y + 160.0),
        lo_freq_hz=10.6e9,
    )
    chain.append(mix)
    x += step

    chain.append(
        IFAmplifierBlock(
            id="if_amp",
            name="IF Amplifier",
            position=(x, y),
            gain_db=30.0,
            noise_figure_db=6.0,
            noise_input_mode=NoiseInputMode.NF_DB,
            iip3_dbm=15.0,
            p1db_in_dbm=5.0,
        )
    )

    _wire_chain(topo, chain)
    topo.add_block(lo)
    topo.connect(lo.id, mix.id, ConnectionKind.LO)
    return topo


def _build_dual_conversion(with_lna: bool) -> ReceiverTopology:
    # Diplos ypovibasmos (12 GHz -> 1.4 GHz IF1 -> 70 MHz IF2): epitrepei eykolo
    # kanali-filtering sta 70 MHz xwris akraia apaithsh Q sta 12 GHz.
    suffix = "With LNA" if with_lna else "Without LNA"
    topo = ReceiverTopology(
        name=f"Dual Downconversion (Ku-Band, {suffix})",
        description=(
            "12 GHz Ku-band superheterodyne receiver: RF -> 1.4 GHz IF1 -> 70 MHz IF2 "
            f"({suffix.lower()})."
        ),
    )

    x = 80.0
    y = 200.0
    step = 260.0
    chain: list[ReceiverBlock] = []

    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(x, y),
        noise_temp_k=50.0,
        gain_dbi=40.0,
        signal_power_dbw=-120.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    chain.append(ant)
    x += step

    if with_lna:
        chain.append(
            LNABlock(
                id="lna",
                name="LNA",
                position=(x, y),
                gain_db=25.0,
                noise_figure_db=0.8,
                noise_input_mode=NoiseInputMode.NF_DB,
                iip3_dbm=0.0,
                p1db_in_dbm=-10.0,
            )
        )
        x += step

    chain.append(
        CableBlock(
            id="cable",
            name="Feeder Cable",
            position=(x, y),
            loss_db=1.5,
            physical_temp_k=T0_KELVIN,
        )
    )
    x += step

    mix1 = MixerBlock(
        id="mix1",
        name="Mixer 1 (RF->IF1)",
        position=(x, y),
        gain_db=-6.0,
        noise_figure_db=7.0,
        sideband=MixerSideband.LOW_SIDE,
        iip3_dbm=12.0,
        p1db_in_dbm=2.0,
    )
    lo1 = LocalOscillatorBlock(
        id="lo1",
        name="LO1 (10.6 GHz)",
        position=(x, y + 160.0),
        lo_freq_hz=10.6e9,
    )
    chain.append(mix1)
    x += step

    chain.append(
        IFAmplifierBlock(
            id="if1_amp",
            name="IF1 Amplifier",
            position=(x, y),
            gain_db=20.0,
            noise_figure_db=4.0,
            noise_input_mode=NoiseInputMode.NF_DB,
            iip3_dbm=15.0,
            p1db_in_dbm=5.0,
        )
    )
    x += step

    mix2 = MixerBlock(
        id="mix2",
        name="Mixer 2 (IF1->IF2)",
        position=(x, y),
        gain_db=-6.0,
        noise_figure_db=8.0,
        sideband=MixerSideband.HIGH_SIDE,
        iip3_dbm=14.0,
        p1db_in_dbm=4.0,
    )
    lo2 = LocalOscillatorBlock(
        id="lo2",
        name="LO2 (1.47 GHz)",
        position=(x, y + 160.0),
        lo_freq_hz=1.47e9,
    )
    chain.append(mix2)
    x += step

    chain.append(
        IFAmplifierBlock(
            id="if2_amp",
            name="IF2 Amplifier",
            position=(x, y),
            gain_db=25.0,
            noise_figure_db=6.0,
            noise_input_mode=NoiseInputMode.NF_DB,
            iip3_dbm=18.0,
            p1db_in_dbm=8.0,
        )
    )

    _wire_chain(topo, chain)
    topo.add_block(lo1)
    topo.add_block(lo2)
    topo.connect(lo1.id, mix1.id, ConnectionKind.LO)
    topo.connect(lo2.id, mix2.id, ConnectionKind.LO)
    return topo


def _build_textbook_problem_8_1() -> ReceiverTopology:
    # Anafora textbook Problem 8.1 (pp. 300-302): T_sys ~ 110.13 K, C/N0 ~ 88.17 dB-Hz.
    topo = ReceiverTopology(
        name="Textbook Problem 8.1 (Superhet Chain)",
        description=(
            "Satellite Communications textbook Problem 8.1 (pp. 300-302): "
            "TA=40 K, LNA(26 dB, 5 K), Cable(1 dB, Te=45 K), Downconverter(-13 dB, 500 K), "
            "IF Amp(30 dB, NF=6.5 dB)."
        ),
    )
    # Antistrefoume to Te = (L - 1) * T_phys gia na tairiaxei akrivws to Te=45 K ths ekfwnhshs.
    cable_phys_temp = 45.0 / (db_to_linear(1.0) - 1.0)
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=40.0,
        gain_dbi=40.0,
        signal_power_dbw=watts_to_dbw(1.0e-12),
        rf_freq_hz=12.0e9,
        bandwidth_hz=1.0e6,
    )
    lna = LNABlock(
        id="lna",
        name="LNA",
        position=(340.0, 200.0),
        gain_db=26.0,
        noise_temp_k=5.0,
        noise_input_mode=NoiseInputMode.TEMP_K,
    )
    cable = CableBlock(
        id="cable",
        name="Transmission Line",
        position=(600.0, 200.0),
        loss_db=1.0,
        physical_temp_k=cable_phys_temp,
    )
    mix = MixerBlock(
        id="mix1",
        name="Downconverter",
        position=(860.0, 200.0),
        gain_db=-13.0,
        noise_temp_k=500.0,
        noise_input_mode=NoiseInputMode.TEMP_K,
        sideband=MixerSideband.LOW_SIDE,
    )
    lo = LocalOscillatorBlock(
        id="lo1",
        name="LO (10.6 GHz)",
        position=(860.0, 360.0),
        lo_freq_hz=10.6e9,
    )
    if_amp = IFAmplifierBlock(
        id="if_amp",
        name="IF Amplifier",
        position=(1120.0, 200.0),
        gain_db=30.0,
        noise_figure_db=6.5,
        noise_input_mode=NoiseInputMode.NF_DB,
    )

    _wire_chain(topo, [ant, lna, cable, mix, if_amp])
    topo.add_block(lo)
    topo.connect(lo.id, mix.id, ConnectionKind.LO)
    return topo


def _build_slides_75_76(lna_before_cable: bool) -> ReceiverTopology:
    # Klasiko paradeigma dialeksewn (Slides 75 vs 76): idia blocks, allagh monaxa sthn
    # seira LNA/cable. Kalwdio 0.5 dB prin ton LNA anevazei T_sys apo 30.79 K se 54.35 K.
    label = "LNA Before Cable (Tsys=30.79 K)" if lna_before_cable else "LNA After Cable (Tsys=54.35 K)"
    slide_num = "76" if lna_before_cable else "75"
    topo = ReceiverTopology(
        name=f"Lecture Slide {slide_num}: {label}",
        description=(
            "Course lecture comparison (TA=25 K, 0.5 dB cable at 190 K, LNA 20 dB / 5 K, Rx 50 K)."
        ),
    )
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=25.0,
        gain_dbi=40.0,
        signal_power_dbw=-120.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    lna = LNABlock(
        id="lna",
        name="LNA",
        position=(340.0 if lna_before_cable else 600.0, 200.0),
        gain_db=20.0,
        noise_temp_k=5.0,
        noise_input_mode=NoiseInputMode.TEMP_K,
    )
    cable = CableBlock(
        id="cable",
        name="Feeder (0.5 dB)",
        position=(600.0 if lna_before_cable else 340.0, 200.0),
        loss_db=0.5,
        physical_temp_k=190.0,
    )
    rx = IFAmplifierBlock(
        id="rx",
        name="Receiver",
        position=(860.0, 200.0),
        gain_db=40.0,
        noise_temp_k=50.0,
        noise_input_mode=NoiseInputMode.TEMP_K,
    )
    chain = [ant, lna, cable, rx] if lna_before_cable else [ant, cable, lna, rx]
    _wire_chain(topo, chain)
    return topo


def _build_worked_problem_1() -> ReceiverTopology:
    # Lymeno problhma 1: katharh 3-bathmia Friis alysida gia epalhtheysh xeiropoihtwn
    # ypologismwn (T_comp ~ 2082.06 K me TA = T0 = 290 K).
    return build_cascaded_stages_topology(
        stages=[
            CascadedStageSpec(name="Stage 1", gain_db=10.0, noise_temp_k=1800.0),
            CascadedStageSpec(name="Stage 2", gain_db=16.0, noise_temp_k=2700.0),
            CascadedStageSpec(name="Stage 3", gain_db=20.0, noise_temp_k=4800.0),
        ],
        antenna_temp_k=T0_KELVIN,
        name="Worked Problem 1: 3 Cascaded Stages",
    )


def _build_worked_problem_2() -> ReceiverTopology:
    # Lymeno problhma 2: epideixh katastolhs apwleias grammhs (3 dB) kai ypshlou NF
    # dekth (16 dB) otan prohgeitai proenisxyths 20 dB.
    return build_preamp_lossy_line_topology(
        lna_gain_db=20.0,
        lna_nf_db=6.0,
        line_loss_db=3.0,
        line_phys_temp_k=T0_KELVIN,
        rx_gain_db=60.0,
        rx_nf_db=16.0,
        antenna_temp_k=T0_KELVIN,
        lna_placement="before_line",
        name="Worked Problem 2: Preamp + 3 dB Line + Amp",
    )


def _build_worked_problem_3() -> ReceiverTopology:
    # Exact G_LNA for +5 dB SNR improvement is ~5.1322 dB
    # Lymeno problhma 3 (reverse sizing): me ayto to G_LNA to SNR_out anevenei akrivws +5 dB (9.00 dB).
    solved_gain_db = 5.1322
    return build_lna_sizing_topology(
        antenna_temp_k=150.0,
        signal_power_w=1.0e-11,
        bandwidth_hz=10.0e6,
        line_loss_db=4.0,
        line_phys_temp_k=T0_KELVIN,
        rx_gain_db=10.0,
        rx_nf_db=16.0,
        lna_gain_db=solved_gain_db,
        lna_nf_db=2.0,
        name="Worked Problem 3: LNA Sizing (+5 dB SNR)",
    )


def _build_demo_faulty_lna_after_if() -> ReceiverTopology:
    # Skepimh antitheth topologia (LNA meta ton IF amp + ypshlh eisodos -90 dBW)
    # wste na energopoieitai live to validator gia LNA_AFTER_IF kai LNA_OVERDRIVE_RISK.
    topo = ReceiverTopology(
        name="Diagnostics Demo: Misplaced LNA After IF",
        description=(
            "Intentional misconfiguration placing the LNA after Mixer and IF Amplifier "
            "to demonstrate Friis NF degradation and overdrive/saturation diagnostics."
        ),
    )
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=50.0,
        gain_dbi=40.0,
        signal_power_dbw=-90.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    cable = CableBlock(
        id="cable",
        name="Feeder Cable",
        position=(340.0, 200.0),
        loss_db=2.0,
        physical_temp_k=T0_KELVIN,
    )
    mix = MixerBlock(
        id="mix1",
        name="Downconverter",
        position=(600.0, 200.0),
        gain_db=-7.0,
        noise_figure_db=7.0,
        sideband=MixerSideband.LOW_SIDE,
    )
    lo = LocalOscillatorBlock(
        id="lo1",
        name="LO (10.6 GHz)",
        position=(600.0, 360.0),
        lo_freq_hz=10.6e9,
    )
    if_amp = IFAmplifierBlock(
        id="if_amp",
        name="IF Amplifier",
        position=(860.0, 200.0),
        gain_db=35.0,
        noise_figure_db=6.0,
    )
    lna = LNABlock(
        id="lna",
        name="Misplaced LNA",
        position=(1120.0, 200.0),
        gain_db=25.0,
        noise_figure_db=0.8,
        max_input_power_dbm=-40.0,
    )

    _wire_chain(topo, [ant, cable, mix, if_amp, lna])
    topo.add_block(lo)
    topo.connect(lo.id, mix.id, ConnectionKind.LO)
    return topo


def _build_ku_vsat_odu_lnb() -> ReceiverTopology:
    # Pragmatikh ODU/IDU arxitektonikh VSAT/DTH: to integrated LNB (55 dB) bazetai
    # eks'arxhs panw sthn keraia gia na "skepasei" thn apwleia 6 dB tou 50 m IFL kalwdiou.
    topo = ReceiverTopology(
        name="Ku-Band VSAT / DTH (OMT + LNB + IFL)",
        description=(
            "Realistic Ku-band earth-station/VSAT chain: Rx Antenna -> Diplexer/OMT (0.35 dB) -> "
            "Integrated Ku-Band LNB (55 dB, 0.7 dB NF, LO=10.6 GHz) -> 50 m IFL Coax (6 dB) -> "
            "IF Channel BPF (1.4 GHz, 36 MHz) -> IDU IF Amplifier."
        ),
    )
    x = 80.0
    y = 200.0
    step = 260.0
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(x, y),
        noise_temp_k=50.0,
        gain_dbi=39.0,
        signal_power_dbw=-122.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    omt = DiplexerOMTBlock(
        id="omt",
        name="Diplexer / OMT",
        position=(x + step, y),
        loss_db=0.35,
        physical_temp_k=T0_KELVIN,
        polarization_mismatch_deg=0.0,
        tx_rx_isolation_db=85.0,
    )
    lnb = LNBBlock(
        id="lnb",
        name="Ku-Band LNB",
        position=(x + 2 * step, y),
        gain_db=55.0,
        noise_figure_db=0.7,
        noise_input_mode=NoiseInputMode.NF_DB,
        lo_freq_hz=10.6e9,
        sideband=MixerSideband.LOW_SIDE,
        max_input_power_dbm=-25.0,
        iip3_dbm=-20.0,
        p1db_in_dbm=-30.0,
    )
    ifl = CableBlock(
        id="ifl",
        name="IFL Coax (50 m)",
        position=(x + 3 * step, y),
        loss_db=6.0,
        physical_temp_k=T0_KELVIN,
    )
    if_bpf = BandPassFilterBlock(
        id="if_bpf",
        name="IF Channel BPF",
        position=(x + 4 * step, y),
        loss_db=1.2,
        physical_temp_k=T0_KELVIN,
        center_freq_hz=1.4e9,
        bandwidth_hz=36.0e6,
        image_rejection_db=45.0,
        constrain_noise_bandwidth=True,
    )
    idu_amp = IFAmplifierBlock(
        id="idu_amp",
        name="IDU IF Amp",
        position=(x + 5 * step, y),
        gain_db=20.0,
        noise_figure_db=6.0,
        noise_input_mode=NoiseInputMode.NF_DB,
        iip3_dbm=18.0,
        p1db_in_dbm=8.0,
    )
    _wire_chain(topo, [ant, omt, lnb, ifl, if_bpf, idu_amp])
    return topo


def _build_superhet_fig_8_18() -> ReceiverTopology:
    # Anafora Sx. 8.18: plhrhs superhet me OMT kai 2 BPF. To RF image-reject BPF exei
    # constrain_noise_bandwidth=False wste to teliko B_eff na orizetai apo to steno IF BPF (36 MHz).
    topo = ReceiverTopology(
        name="Textbook Fig. 8.18 Superhet (RF & IF BPFs)",
        description=(
            "Complete textbook superheterodyne receiver (Fig. 8.18a) with Feed Diplexer/OMT, "
            "LNA, RF Image-Reject BPF (12 GHz, 500 MHz), Downconverter + LO (10.6 GHz), "
            "IF Channel BPF (1.4 GHz, 36 MHz), and IF Amplifier."
        ),
    )
    x = 80.0
    y = 200.0
    step = 260.0
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(x, y),
        noise_temp_k=50.0,
        gain_dbi=40.0,
        signal_power_dbw=-120.0,
        rf_freq_hz=12.0e9,
        bandwidth_hz=36.0e6,
    )
    omt = DiplexerOMTBlock(
        id="omt",
        name="Feed Diplexer / OMT",
        position=(x + step, y),
        loss_db=0.3,
        physical_temp_k=T0_KELVIN,
        polarization_mismatch_deg=0.0,
        tx_rx_isolation_db=80.0,
    )
    lna = LNABlock(
        id="lna",
        name="LNA",
        position=(x + 2 * step, y),
        gain_db=25.0,
        noise_figure_db=0.8,
        noise_input_mode=NoiseInputMode.NF_DB,
        iip3_dbm=0.0,
        p1db_in_dbm=-10.0,
    )
    rf_bpf = BandPassFilterBlock(
        id="rf_bpf",
        name="RF Image-Reject BPF",
        position=(x + 3 * step, y),
        loss_db=1.0,
        physical_temp_k=T0_KELVIN,
        center_freq_hz=12.0e9,
        bandwidth_hz=500.0e6,
        image_rejection_db=50.0,
        constrain_noise_bandwidth=False,
    )
    mix = MixerBlock(
        id="mix1",
        name="Downconverter",
        position=(x + 4 * step, y),
        gain_db=-7.0,
        noise_figure_db=7.0,
        sideband=MixerSideband.LOW_SIDE,
        iip3_dbm=14.0,
        p1db_in_dbm=4.0,
    )
    lo = LocalOscillatorBlock(
        id="lo1",
        name="LO (10.6 GHz)",
        position=(x + 4 * step, y + 160.0),
        lo_freq_hz=10.6e9,
    )
    if_bpf = BandPassFilterBlock(
        id="if_bpf",
        name="IF Channel BPF",
        position=(x + 5 * step, y),
        loss_db=1.5,
        physical_temp_k=T0_KELVIN,
        center_freq_hz=1.4e9,
        bandwidth_hz=36.0e6,
        image_rejection_db=45.0,
        constrain_noise_bandwidth=True,
    )
    if_amp = IFAmplifierBlock(
        id="if_amp",
        name="IF Amplifier",
        position=(x + 6 * step, y),
        gain_db=30.0,
        noise_figure_db=6.0,
        noise_input_mode=NoiseInputMode.NF_DB,
        iip3_dbm=16.0,
        p1db_in_dbm=6.0,
    )
    _wire_chain(topo, [ant, omt, lna, rf_bpf, mix, if_bpf, if_amp])
    topo.add_block(lo)
    topo.connect(lo.id, mix.id, ConnectionKind.LO)
    return topo


def _build_geo_ku_link_margin() -> ReceiverTopology:
    # Oloklhrwmenh GEO Ku-band zevxh (37,500 km, rain fade 1.5 dB, DVB-S2 QPSK 3/4):
    # syndeei FSPL/Eb/N0 link budget me cascaded IIP3/P1dB/SFDR grammikothta.
    topo = ReceiverTopology(
        name="GEO Ku-Band Downlink Link Margin & Linearity",
        description=(
            "End-to-end 12 GHz GEO Ku-band downlink budget (EIRP = 52 dBW, slant range = 37,500 km, "
            "1.5 dB rain fade, 20 Mbps QPSK 3/4) coupled with cascaded IIP3/SFDR linearity analysis."
        ),
    )
    x = 80.0
    y = 200.0
    step = 260.0
    ant = RxAntennaBlock(
        id="ant",
        name="1.2m Ku-Band Dish",
        position=(x, y),
        noise_temp_k=50.0,
        gain_dbi=42.0,
        signal_power_dbw=-113.82,
        rf_freq_hz=12.0e9,
        bandwidth_hz=25.0e6,
        antenna_loss_db=0.1,
        link_budget_enabled=True,
        eirp_dbw=52.0,
        slant_range_km=37_500.0,
        atm_loss_db=0.3,
        rain_fade_db=1.5,
        misc_loss_db=0.5,
        sky_temp_k=25.0,
        ground_temp_k=25.0,
        bit_rate_bps=20.0e6,
        required_eb_n0_db=5.5,
        modcod_name="QPSK 3/4 (DVB-S2)",
    )
    omt = DiplexerOMTBlock(
        id="omt",
        name="Feed Diplexer / OMT",
        position=(x + step, y),
        loss_db=0.3,
        physical_temp_k=T0_KELVIN,
        polarization_mismatch_deg=0.0,
        tx_rx_isolation_db=80.0,
    )
    lna = LNABlock(
        id="lna",
        name="HEMT LNA",
        position=(x + 2 * step, y),
        gain_db=25.0,
        noise_figure_db=0.8,
        noise_input_mode=NoiseInputMode.NF_DB,
        max_input_power_dbm=-20.0,
        iip3_dbm=2.0,
        p1db_in_dbm=-8.0,
    )
    rf_bpf = BandPassFilterBlock(
        id="rf_bpf",
        name="RF Image-Reject BPF",
        position=(x + 3 * step, y),
        loss_db=1.0,
        physical_temp_k=T0_KELVIN,
        center_freq_hz=12.0e9,
        bandwidth_hz=500.0e6,
        image_rejection_db=50.0,
        constrain_noise_bandwidth=False,
    )
    mix = MixerBlock(
        id="mix1",
        name="Downconverter",
        position=(x + 4 * step, y),
        gain_db=-7.0,
        noise_figure_db=7.0,
        sideband=MixerSideband.LOW_SIDE,
        iip3_dbm=15.0,
        p1db_in_dbm=5.0,
    )
    lo = LocalOscillatorBlock(
        id="lo1",
        name="LO (10.6 GHz)",
        position=(x + 4 * step, y + 160.0),
        lo_freq_hz=10.6e9,
    )
    if_bpf = BandPassFilterBlock(
        id="if_bpf",
        name="IF Channel BPF",
        position=(x + 5 * step, y),
        loss_db=1.2,
        physical_temp_k=T0_KELVIN,
        center_freq_hz=1.4e9,
        bandwidth_hz=25.0e6,
        image_rejection_db=45.0,
        constrain_noise_bandwidth=True,
    )
    if_amp = IFAmplifierBlock(
        id="if_amp",
        name="IF Amplifier",
        position=(x + 6 * step, y),
        gain_db=30.0,
        noise_figure_db=6.0,
        noise_input_mode=NoiseInputMode.NF_DB,
        iip3_dbm=18.0,
        p1db_in_dbm=8.0,
    )
    _wire_chain(topo, [ant, omt, lna, rf_bpf, mix, if_bpf, if_amp])
    topo.add_block(lo)
    topo.connect(lo.id, mix.id, ConnectionKind.LO)
    return topo


_PRESET_REGISTRY: list[PresetInfo] = [
    PresetInfo(
        id="single_conv_with_lna",
        name="Single Downconversion (With LNA)",
        category="Architecture",
        description="Ku-band 12 GHz -> 1.4 GHz single-conversion receiver with front-end LNA.",
        builder=lambda: _build_single_conversion(with_lna=True),
    ),
    PresetInfo(
        id="single_conv_no_lna",
        name="Single Downconversion (Without LNA)",
        category="Architecture",
        description="Ku-band 12 GHz -> 1.4 GHz single-conversion receiver without LNA.",
        builder=lambda: _build_single_conversion(with_lna=False),
    ),
    PresetInfo(
        id="dual_conv_with_lna",
        name="Dual Downconversion (With LNA)",
        category="Architecture",
        description="Ku-band 12 GHz -> 1.4 GHz -> 70 MHz dual-conversion receiver with LNA.",
        builder=lambda: _build_dual_conversion(with_lna=True),
    ),
    PresetInfo(
        id="dual_conv_no_lna",
        name="Dual Downconversion (Without LNA)",
        category="Architecture",
        description="Ku-band 12 GHz -> 1.4 GHz -> 70 MHz dual-conversion receiver without LNA.",
        builder=lambda: _build_dual_conversion(with_lna=False),
    ),
    PresetInfo(
        id="textbook_problem_8_1",
        name="Textbook Problem 8.1 (Superhet)",
        category="Course Benchmark",
        description="Textbook Problem 8.1 stage-by-stage receiver chain (T_sys ≈ 110.13 K, C/N0 ≈ 88.17 dB-Hz).",
        builder=_build_textbook_problem_8_1,
    ),
    PresetInfo(
        id="slides_75_lna_after_cable",
        name="Lecture Slide 75 (LNA After Cable)",
        category="Course Benchmark",
        description="Demonstrates cable-first penalty: T_sys = 54.35 K.",
        builder=lambda: _build_slides_75_76(lna_before_cable=False),
    ),
    PresetInfo(
        id="slides_76_lna_before_cable",
        name="Lecture Slide 76 (LNA Before Cable)",
        category="Course Benchmark",
        description="Demonstrates LNA-first improvement: T_sys = 30.79 K.",
        builder=lambda: _build_slides_75_76(lna_before_cable=True),
    ),
    PresetInfo(
        id="worked_problem_1",
        name="Worked Problem 1 (3 Cascaded Stages)",
        category="Worked Problem",
        description="3 cascaded amplifier stages yielding T_comp ≈ 2082.06 K.",
        builder=_build_worked_problem_1,
    ),
    PresetInfo(
        id="worked_problem_2",
        name="Worked Problem 2 (Preamp + 3 dB Line)",
        category="Worked Problem",
        description="Preamplifier (20 dB, 6 dB NF) + 3 dB line + Rx (60 dB, 16 dB NF).",
        builder=_build_worked_problem_2,
    ),
    PresetInfo(
        id="worked_problem_3",
        name="Worked Problem 3 (LNA Sizing +5 dB SNR)",
        category="Worked Problem",
        description="Antenna (150 K) + sized LNA (5.13 dB, 2 dB NF) + 4 dB line + Rx -> SNR_out = 9.00 dB.",
        builder=_build_worked_problem_3,
    ),
    PresetInfo(
        id="demo_faulty_lna_after_if",
        name="Diagnostics Demo (Misplaced LNA After IF)",
        category="Diagnostics Demo",
        description="Faulty topology with LNA placed after IF Amplifier to showcase validation alerts.",
        builder=_build_demo_faulty_lna_after_if,
    ),
    PresetInfo(
        id="ku_vsat_odu_lnb",
        name="Ku-Band VSAT / DTH (OMT + LNB + IFL)",
        category="Architecture",
        description="12 GHz Ku-band ODU/IDU chain: Diplexer/OMT + Ku-Band LNB (55 dB, 0.7 dB NF) + 50 m IFL Coax + IF BPF + IDU Amp.",
        builder=_build_ku_vsat_odu_lnb,
    ),
    PresetInfo(
        id="superhet_fig_8_18",
        name="Textbook Fig. 8.18 Superhet (RF & IF BPFs)",
        category="Course Benchmark",
        description="Complete textbook superheterodyne chain with OMT, LNA, RF Image-Reject BPF, Mixer + LO, IF Channel BPF, and IF Amplifier.",
        builder=_build_superhet_fig_8_18,
    ),
    PresetInfo(
        id="geo_ku_link_margin",
        name="GEO Ku-Band Downlink Link Margin & Linearity",
        category="Link Budget & Linearity",
        description="Complete 12 GHz GEO Ku-band downlink (EIRP=52 dBW, FSPL, 1.5 dB rain fade, QPSK 3/4) + cascaded IIP3/SFDR linearity.",
        builder=_build_geo_ku_link_margin,
    ),
]


_PRESET_TRANSLATIONS_EL: dict[str, tuple[str, str, str]] = {
    "single_conv_with_lna": (
        "Απλός Υποβιβασμός (Με LNA)",
        "Αρχιτεκτονική",
        "Δέκτης Ku-band 12 GHz -> 1.4 GHz απλού υποβιβασμού με εμπρόσθιο LNA.",
    ),
    "single_conv_no_lna": (
        "Απλός Υποβιβασμός (Χωρίς LNA)",
        "Αρχιτεκτονική",
        "Δέκτης Ku-band 12 GHz -> 1.4 GHz απλού υποβιβασμού χωρίς LNA.",
    ),
    "dual_conv_with_lna": (
        "Διπλός Υποβιβασμός (Με LNA)",
        "Αρχιτεκτονική",
        "Δέκτης Ku-band 12 GHz -> 1.4 GHz -> 70 MHz διπλού υποβιβασμού με LNA.",
    ),
    "dual_conv_no_lna": (
        "Διπλός Υποβιβασμός (Χωρίς LNA)",
        "Αρχιτεκτονική",
        "Δέκτης Ku-band 12 GHz -> 1.4 GHz -> 70 MHz διπλού υποβιβασμού χωρίς LNA.",
    ),
    "textbook_problem_8_1": (
        "Πρόβλημα Βιβλίου 8.1 (Superhet)",
        "Αναφορά Μαθήματος",
        "Πρόβλημα βιβλίου 8.1: αλυσίδα δέκτη ανά βαθμίδα (T_sys ≈ 110.13 K, C/N0 ≈ 88.17 dB-Hz).",
    ),
    "slides_75_lna_after_cable": (
        "Διαφάνεια 75 (LNA Μετά το Καλώδιο)",
        "Αναφορά Μαθήματος",
        "Αναδεικνύει την υποβάθμιση από καλώδιο πριν τον LNA: T_sys = 54.35 K.",
    ),
    "slides_76_lna_before_cable": (
        "Διαφάνεια 76 (LNA Πριν το Καλώδιο)",
        "Αναφορά Μαθήματος",
        "Αναδεικνύει τη βελτίωση με LNA στην είσοδο: T_sys = 30.79 K.",
    ),
    "worked_problem_1": (
        "Λυμένο Πρόβλημα 1 (3 Διαδοχικές Βαθμίδες)",
        "Λυμένο Πρόβλημα",
        "3 διαδοχικές βαθμίδες ενισχυτών με T_comp ≈ 2082.06 K.",
    ),
    "worked_problem_2": (
        "Λυμένο Πρόβλημα 2 (LNA + Γραμμή 3 dB)",
        "Λυμένο Πρόβλημα",
        "Προενισχυτής LNA (20 dB, 6 dB NF) + γραμμή 3 dB + Rx (60 dB, 16 dB NF).",
    ),
    "worked_problem_3": (
        "Λυμένο Πρόβλημα 3 (Διαστασιολόγηση LNA +5 dB SNR)",
        "Λυμένο Πρόβλημα",
        "Κεραία (150 K) + υπολογισμένος LNA (5.13 dB, 2 dB NF) + γραμμή 4 dB + Rx -> SNR_out = 9.00 dB.",
    ),
    "demo_faulty_lna_after_if": (
        "Επίδειξη Διαγνωστικών (LNA Μετά από IF)",
        "Επίδειξη Διαγνωστικών",
        "Ελαττωματική τοπολογία με LNA μετά τον Ενισχυτή IF για επίδειξη ειδοποιήσεων.",
    ),
    "ku_vsat_odu_lnb": (
        "Ku-Band VSAT / DTH (OMT + LNB + IFL)",
        "Αρχιτεκτονική",
        "Αλυσίδα Ku-band ODU/IDU 12 GHz: Diplexer/OMT + Ku-Band LNB (55 dB, 0.7 dB NF) + ομοαξονικό IFL 50 m + IF BPF + Ενισχυτής IDU.",
    ),
    "superhet_fig_8_18": (
        "Superhet Σχ. 8.18 (Φίλτρα RF & IF BPF)",
        "Αναφορά Μαθήματος",
        "Πλήρης υπερετερόδυνη αλυσίδα βιβλίου με OMT, LNA, φίλτρο απόρριψης ειδώλου RF, Μίκτη + LO, φίλτρο IF και Ενισχυτή IF.",
    ),
    "geo_ku_link_margin": (
        "Γεωσύγχρονη Ζεύξη Ku-Band (Link Margin & Γραμμικότητα)",
        "Ισολογισμός Ζεύξης & Γραμμικότητα",
        "Πλήρης δορυφορική ζεύξη Ku-Band 12 GHz (EIRP=52 dBW, FSPL, 1.5 dB βροχή, QPSK 3/4) με ανάλυση IIP3/SFDR.",
    ),
}


_TOPOLOGY_NAME_TO_PRESET_ID: dict[str, str] = {
    "Single Downconversion (Ku-Band, With LNA)": "single_conv_with_lna",
    "Single Downconversion (Ku-Band, Without LNA)": "single_conv_no_lna",
    "Dual Downconversion (Ku-Band, With LNA)": "dual_conv_with_lna",
    "Dual Downconversion (Ku-Band, Without LNA)": "dual_conv_no_lna",
    "Textbook Problem 8.1 (Superhet Chain)": "textbook_problem_8_1",
    "Lecture Slide 75: LNA After Cable (Tsys=54.35 K)": "slides_75_lna_after_cable",
    "Lecture Slide 76: LNA Before Cable (Tsys=30.79 K)": "slides_76_lna_before_cable",
    "Worked Problem 1: 3 Cascaded Stages": "worked_problem_1",
    "Worked Problem 2: Preamp + 3 dB Line + Amp": "worked_problem_2",
    "Worked Problem 3: LNA Sizing (+5 dB SNR)": "worked_problem_3",
    "Diagnostics Demo: Misplaced LNA After IF": "demo_faulty_lna_after_if",
    "Ku-Band VSAT / DTH (OMT + LNB + IFL)": "ku_vsat_odu_lnb",
    "Textbook Fig. 8.18 Superhet (RF & IF BPFs)": "superhet_fig_8_18",
    "GEO Ku-Band Downlink Link Margin & Linearity": "geo_ku_link_margin",
}


def translate_topology_name(name: str, preset_id: Optional[str] = None) -> str:
    """Return a localized display name for built-in presets and default empty topologies."""
    if name in ("Custom Receiver", "Προσαρμοσμένος Δέκτης"):
        return L("Custom Receiver", "Προσαρμοσμένος Δέκτης")
    if name in ("Untitled Receiver Topology", "Ανώνυμη Τοπολογία Δέκτη"):
        return L("Untitled Receiver Topology", "Ανώνυμη Τοπολογία Δέκτη")
    pid = preset_id or _TOPOLOGY_NAME_TO_PRESET_ID.get(name)
    if is_greek() and pid is not None:
        tr_entry = _PRESET_TRANSLATIONS_EL.get(pid)
        if tr_entry is not None:
            return tr_entry[0]
    return name


def list_presets() -> list[PresetInfo]:
    """Return metadata for all built-in receiver presets in the active language."""
    if not is_greek():
        return list(_PRESET_REGISTRY)
    out: list[PresetInfo] = []
    for p in _PRESET_REGISTRY:
        tr_entry = _PRESET_TRANSLATIONS_EL.get(p.id)
        if tr_entry is None:
            out.append(p)
        else:
            name_el, cat_el, desc_el = tr_entry
            out.append(
                PresetInfo(
                    id=p.id,
                    name=name_el,
                    category=cat_el,
                    description=desc_el,
                    builder=p.builder,
                )
            )
    return out


def get_preset(preset_id: str) -> ReceiverTopology:
    """Instantiate and return a fresh ReceiverTopology for the requested preset_id."""
    for preset in _PRESET_REGISTRY:
        if preset.id == preset_id:
            return preset.builder()
    available = ", ".join(p.id for p in _PRESET_REGISTRY)
    raise KeyError(f"Unknown preset '{preset_id}'. Available presets: {available}")
