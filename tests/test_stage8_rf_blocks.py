"""Comprehensive engine, validator, export, and PySide6 GUI tests for Stage 8."""

from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import (
    T0_KELVIN,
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
    NoiseInputMode,
    PassiveStageBlock,
    ReceiverTopology,
    RxAntennaBlock,
    Severity,
    analyze_topology,
    build_circuit_derivation,
    build_lab_report_html,
    export_analysis_csv,
    get_preset,
    polarization_mismatch_loss_db,
    topology_from_dict,
    topology_to_dict,
    validate_topology,
    xpd_from_axial_ratio_db,
)
from src.gui import configure_qt_plugins
from src.gui.main_window import MainWindow
from src.gui.panels.palette_panel import DraggableBlockCard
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


class TestStage8EnginePhysics:
    def test_constants_and_passive_hierarchy(self) -> None:
        assert polarization_mismatch_loss_db(0.0) == 0.0
        expected_30 = -20.0 * math.log10(math.cos(math.radians(30.0)))
        assert polarization_mismatch_loss_db(30.0) == pytest.approx(expected_30, rel=1e-9)
        assert polarization_mismatch_loss_db(30.0) == pytest.approx(1.249387, abs=1e-5)

        with pytest.raises(ValueError):
            polarization_mismatch_loss_db(-1.0)
        with pytest.raises(ValueError):
            polarization_mismatch_loss_db(90.0)

        assert math.isinf(xpd_from_axial_ratio_db(0.0))
        # AR = 1.0 dB -> ar_lin = 10^(1/20) = 1.122018 -> 20*log10((ar+1)/(ar-1)) ≈ 24.80 dB
        assert xpd_from_axial_ratio_db(1.0) == pytest.approx(24.80, abs=0.05)

        cable = CableBlock(id="c", name="Cable")
        bpf = BandPassFilterBlock(id="f", name="BPF")
        omt = DiplexerOMTBlock(id="o", name="OMT")
        assert isinstance(cable, PassiveStageBlock)
        assert isinstance(bpf, PassiveStageBlock)
        assert isinstance(omt, PassiveStageBlock)
        assert not isinstance(bpf, CableBlock)
        assert not isinstance(omt, CableBlock)

    def test_bandpass_filter_noise_and_effective_bandwidth(self) -> None:
        ant = RxAntennaBlock(
            id="ant",
            name="Ant",
            noise_temp_k=50.0,
            gain_dbi=40.0,
            signal_power_dbw=-120.0,
            rf_freq_hz=12.0e9,
            bandwidth_hz=100.0e6,
        )
        lna = LNABlock(id="lna", name="LNA", gain_db=20.0, noise_figure_db=1.0)

        # Unconstrained filter (wide RF preselector) keeps antenna bandwidth
        topo_wide = ReceiverTopology(name="Wide BPF")
        bpf_wide = BandPassFilterBlock(
            id="bpf",
            name="RF BPF",
            loss_db=1.0,
            physical_temp_k=T0_KELVIN,
            center_freq_hz=12.0e9,
            bandwidth_hz=500.0e6,
            constrain_noise_bandwidth=False,
        )
        _wire(topo_wide, [ant, lna, bpf_wide])
        res_wide = analyze_topology(topo_wide)
        assert res_wide.bandwidth_hz == pytest.approx(100.0e6)
        # Thermal noise Te = (L - 1) * T0 for 1 dB IL at 290 K
        assert res_wide.stages[2].stage_noise_temp_k == pytest.approx(
            (10 ** 0.1 - 1.0) * T0_KELVIN, rel=1e-6
        )

        # Constraining IF filter narrows B_eff from 100 MHz to 25 MHz (+6.0206 dB SNR)
        topo_narrow = ReceiverTopology(name="Narrow BPF")
        bpf_narrow = BandPassFilterBlock(
            id="bpf",
            name="Channel BPF",
            loss_db=1.0,
            physical_temp_k=T0_KELVIN,
            center_freq_hz=12.0e9,
            bandwidth_hz=25.0e6,
            constrain_noise_bandwidth=True,
        )
        _wire(topo_narrow, [ant, lna, bpf_narrow])
        res_narrow = analyze_topology(topo_narrow)
        assert res_narrow.bandwidth_hz == pytest.approx(25.0e6)
        assert res_narrow.snr_out_db - res_wide.snr_out_db == pytest.approx(
            10.0 * math.log10(4.0), abs=1e-6
        )
        # Friis chain degradation and C/N0 remain unchanged
        assert res_narrow.delta_snr_chain_db == pytest.approx(
            res_wide.delta_snr_chain_db, abs=1e-6
        )
        assert res_narrow.c_n0_out_db_hz == pytest.approx(res_wide.c_n0_out_db_hz, abs=1e-6)

        # Passband helper checks
        f_lo, f_hi = bpf_wide.passband_edges_hz()
        assert f_lo == pytest.approx(11.75e9)
        assert f_hi == pytest.approx(12.25e9)
        assert bpf_wide.contains_frequency(12.0e9)
        assert bpf_wide.contains_frequency(11.75e9)
        assert not bpf_wide.contains_frequency(9.2e9)
        assert bpf_wide.fractional_bandwidth() == pytest.approx(500e6 / 12e9)

    def test_diplexer_omt_ohmic_and_polarization_loss(self) -> None:
        ant = RxAntennaBlock(
            id="ant",
            name="Ant",
            noise_temp_k=50.0,
            gain_dbi=40.0,
            signal_power_dbw=-120.0,
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
        )
        lna = LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=0.8)

        topo_aligned = ReceiverTopology(name="OMT 0 deg")
        omt_0 = DiplexerOMTBlock(
            id="omt",
            name="OMT",
            loss_db=0.5,
            physical_temp_k=T0_KELVIN,
            polarization_mismatch_deg=0.0,
        )
        _wire(topo_aligned, [ant, omt_0, lna])
        res_0 = analyze_topology(topo_aligned)

        topo_misaligned = ReceiverTopology(name="OMT 30 deg")
        omt_30 = DiplexerOMTBlock(
            id="omt",
            name="OMT",
            loss_db=0.5,
            physical_temp_k=T0_KELVIN,
            polarization_mismatch_deg=30.0,
        )
        _wire(topo_misaligned, [ant, omt_30, lna])
        res_30 = analyze_topology(topo_misaligned)

        l_pol = polarization_mismatch_loss_db(30.0)
        # Ohmic T_sys does not change when polarization is misaligned
        assert res_30.t_comp_k == pytest.approx(res_0.t_comp_k, rel=1e-9)
        assert res_30.t_sys_k == pytest.approx(res_0.t_sys_k, rel=1e-9)
        # Signal output, SNR_out, G/T, and net G/L all drop by L_pol
        assert res_0.signal_out_dbw - res_30.signal_out_dbw == pytest.approx(l_pol, abs=1e-6)
        assert res_0.snr_out_db - res_30.snr_out_db == pytest.approx(l_pol, abs=1e-6)
        assert res_0.g_over_t_db_k - res_30.g_over_t_db_k == pytest.approx(l_pol, abs=1e-6)
        assert res_0.total_gain_db - res_30.total_gain_db == pytest.approx(l_pol, abs=1e-6)
        assert res_30.total_ohmic_gain_db == pytest.approx(res_0.total_ohmic_gain_db, abs=1e-9)
        assert res_30.total_pol_loss_db == pytest.approx(l_pol, abs=1e-6)
        assert res_30.stages[1].stage_pol_loss_db == pytest.approx(l_pol, abs=1e-6)

        # superhet_fig_8_18 (6 stages) with OMT at 45 deg reconciles ohmic vs net gain everywhere
        topo_sup = get_preset("superhet_fig_8_18")
        omt_sup = topo_sup.get_block("omt")
        assert isinstance(omt_sup, DiplexerOMTBlock)
        omt_sup.polarization_mismatch_deg = 45.0
        res_sup = analyze_topology(topo_sup)
        assert res_sup.total_ohmic_gain_db == pytest.approx(45.20, abs=0.01)
        assert res_sup.total_pol_loss_db == pytest.approx(3.0103, abs=0.01)
        assert res_sup.total_gain_db == pytest.approx(
            res_sup.total_ohmic_gain_db - res_sup.total_pol_loss_db, abs=1e-6
        )
        assert res_sup.stages[-1].cumulative_gain_after_db == pytest.approx(
            res_sup.total_ohmic_gain_db, abs=1e-6
        )
        assert res_sup.stages[1].stage_pol_loss_db == pytest.approx(3.0103, abs=0.01)

        deriv = build_circuit_derivation(topo_sup, res_sup)
        all_eqs = "\n".join(
            f"{latex}\n{plain}"
            for sec in deriv.sections
            for st in sec.steps
            for latex, plain in st.equations
        )
        assert "45.20" in all_eqs and "3.01" in all_eqs and "42.19" in all_eqs

    def test_lnb_friis_frequency_conversion_and_comparison(self) -> None:
        # Ku-band low-side: 12.0 GHz - 10.6 GHz = 1.4 GHz, image = 9.2 GHz
        ant = RxAntennaBlock(
            id="ant",
            name="Ant",
            noise_temp_k=40.0,
            gain_dbi=39.0,
            signal_power_dbw=-122.0,
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
        )
        lnb_ku = LNBBlock(
            id="lnb",
            name="Ku LNB",
            gain_db=55.0,
            noise_figure_db=0.7,
            lo_freq_hz=10.6e9,
            sideband=MixerSideband.LOW_SIDE,
        )
        cab = CableBlock(id="cab", name="IFL", loss_db=6.0, physical_temp_k=T0_KELVIN)
        topo_ku = ReceiverTopology(name="Ku LNB Chain")
        _wire(topo_ku, [ant, lnb_ku, cab])
        res_ku = analyze_topology(topo_ku)
        assert res_ku.architecture_type == "Single Downconversion (LNB)"
        assert res_ku.mixer_count == 1
        assert res_ku.final_freq_hz == pytest.approx(1.4e9)
        assert res_ku.stages[1].image_freq_hz == pytest.approx(9.2e9)
        assert res_ku.stages[1].lo_freq_hz == pytest.approx(10.6e9)
        assert res_ku.lna_comparison is not None
        assert res_ku.lna_comparison.delta_snr_lna_db > 5.0

        # C-band high-side: |5.15 GHz - 3.95 GHz| = 1.2 GHz, image = 6.35 GHz
        ant_c = RxAntennaBlock(id="ant", name="C Ant", rf_freq_hz=3.95e9)
        lnb_c = LNBBlock(
            id="lnb",
            name="C LNB",
            lo_freq_hz=5.15e9,
            sideband=MixerSideband.HIGH_SIDE,
        )
        mix2 = MixerBlock(id="mix2", name="IF2 Mixer", sideband=MixerSideband.LOW_SIDE)
        lo2 = LocalOscillatorBlock(id="lo2", name="LO2", lo_freq_hz=1.13e9)
        topo_dual = ReceiverTopology(name="Dual LNB+Mixer")
        _wire(topo_dual, [ant_c, lnb_c, mix2])
        topo_dual.add_block(lo2)
        topo_dual.connect(lo2.id, mix2.id, ConnectionKind.LO)
        res_dual = analyze_topology(topo_dual)
        assert res_dual.architecture_type == "Dual Downconversion (LNB + Mixer)"
        assert res_dual.mixer_count == 2
        assert res_dual.stages[1].output_freq_hz == pytest.approx(1.2e9)
        assert res_dual.stages[1].image_freq_hz == pytest.approx(6.35e9)
        assert res_dual.final_freq_hz == pytest.approx(70.0e6)


class TestStage8ValidationRules:
    def test_parametric_errors_blocked_cleanly(self) -> None:
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant")
        omt = DiplexerOMTBlock(
            id="omt",
            name="OMT",
            loss_db=-0.5,
            physical_temp_k=-10.0,
            polarization_mismatch_deg=92.0,
            tx_rx_isolation_db=-5.0,
        )
        bpf = BandPassFilterBlock(
            id="bpf",
            name="BPF",
            loss_db=-1.0,
            physical_temp_k=-5.0,
            center_freq_hz=0.0,
            bandwidth_hz=-10.0,
            image_rejection_db=-2.0,
        )
        lnb = LNBBlock(id="lnb", name="LNB", lo_freq_hz=0.0)
        _wire(topo, [ant, omt, bpf, lnb])
        rep = validate_topology(topo)
        assert not rep.can_simulate
        codes = {i.code for i in rep.errors}
        assert {
            "NEGATIVE_DIPLEXER_LOSS",
            "NON_PHYSICAL_DIPLEXER_TEMP",
            "INVALID_POLARIZATION_MISMATCH",
            "INVALID_TX_RX_ISOLATION",
            "NEGATIVE_FILTER_LOSS",
            "NON_PHYSICAL_FILTER_TEMP",
            "INVALID_FILTER_FREQ",
            "INVALID_FILTER_BANDWIDTH",
            "INVALID_FILTER_REJECTION",
            "INVALID_LNB_LO_FREQUENCY",
        }.issubset(codes)

    def test_bpf_passband_image_rejection_and_q_rules(self) -> None:
        # 1. Image frequency inside pre-mixer BPF -> BPF_PASSES_IMAGE_FREQ warning
        topo_img = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9)
        bpf_wide = BandPassFilterBlock(
            id="bpf",
            name="Wide Preselect",
            center_freq_hz=10.6e9,
            bandwidth_hz=4.0e9,  # [8.6, 12.6] GHz passes both 12 GHz RF and 9.2 GHz image!
        )
        mix = MixerBlock(id="mix", name="Mix", sideband=MixerSideband.LOW_SIDE)
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        _wire(topo_img, [ant, bpf_wide, mix])
        topo_img.add_block(lo)
        topo_img.connect("lo", "mix", ConnectionKind.LO)
        rep_img = validate_topology(topo_img)
        assert any(i.code == "BPF_PASSES_IMAGE_FREQ" for i in rep_img.warnings)

        # 2. Out-of-band signal + unrealistic RF Q (< 1% at GHz)
        topo_oob = ReceiverTopology()
        ant2 = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9)
        bpf_oob = BandPassFilterBlock(
            id="bpf",
            name="Narrow Misaligned",
            center_freq_hz=10.0e9,
            bandwidth_hz=50.0e6,  # 0.5% fractional BW + excludes 12 GHz
        )
        _wire(topo_oob, [ant2, bpf_oob])
        rep_oob = validate_topology(topo_oob)
        warn_codes = {i.code for i in rep_oob.warnings}
        assert "BPF_PASSBAND_MISMATCH" in warn_codes
        assert "BPF_UNREALISTIC_Q" in warn_codes

        # 3. Pre-LNA BPF info and Mixer without BPF stays INFO (not WARNING)
        topo_pre = ReceiverTopology()
        ant3 = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9)
        bpf3 = BandPassFilterBlock(
            id="bpf", name="Pre-LNA BPF", loss_db=0.8, center_freq_hz=12.0e9, bandwidth_hz=500e6
        )
        lna3 = LNABlock(id="lna", name="LNA")
        _wire(topo_pre, [ant3, bpf3, lna3])
        rep_pre = validate_topology(topo_pre)
        assert any(i.code == "BPF_BEFORE_LNA" and i.severity == Severity.INFO for i in rep_pre.infos)

        rep_single = validate_topology(get_preset("single_conv_with_lna"))
        assert rep_single.warnings == []
        assert any(i.code == "MIXER_NO_IMAGE_FILTER" and i.severity == Severity.INFO for i in rep_single.infos)

    def test_bpf_zero_image_rejection_does_not_suppress_mixer_no_image_filter(self) -> None:
        def _build_chain(bpfs: list[BandPassFilterBlock]) -> ReceiverTopology:
            topo = ReceiverTopology()
            ant = RxAntennaBlock(id="ant", name="Ant", rf_freq_hz=12.0e9)
            mix = MixerBlock(id="mix", name="Mix", sideband=MixerSideband.LOW_SIDE)
            lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
            _wire(topo, [ant, *bpfs, mix])
            topo.add_block(lo)
            topo.connect("lo", "mix", ConnectionKind.LO)
            return topo

        # 1. Single narrow BPF with 0.0 dB image rejection -> still reports MIXER_NO_IMAGE_FILTER
        bpf_zero = BandPassFilterBlock(
            id="bpf_zero",
            name="Zero-Rej BPF",
            center_freq_hz=12.0e9,
            bandwidth_hz=500.0e6,
            image_rejection_db=0.0,
        )
        rep_zero = validate_topology(_build_chain([bpf_zero]))
        no_img_issues = [i for i in rep_zero.infos if i.code == "MIXER_NO_IMAGE_FILTER"]
        assert len(no_img_issues) == 1
        assert no_img_issues[0].severity == Severity.INFO
        assert "bpf_zero" in no_img_issues[0].block_ids
        assert "mix" in no_img_issues[0].block_ids
        assert "0.0 dB" in no_img_issues[0].message
        assert not any(i.code == "BPF_PASSES_IMAGE_FREQ" for i in rep_zero.warnings)

        # 2. Same narrow BPF with 40.0 dB image rejection -> suppresses both
        bpf_ok = BandPassFilterBlock(
            id="bpf_ok",
            name="Image-Reject BPF",
            center_freq_hz=12.0e9,
            bandwidth_hz=500.0e6,
            image_rejection_db=40.0,
        )
        rep_ok = validate_topology(_build_chain([bpf_ok]))
        assert not any(i.code == "MIXER_NO_IMAGE_FILTER" for i in rep_ok.infos)
        assert not any(i.code == "BPF_PASSES_IMAGE_FREQ" for i in rep_ok.warnings)

        # 3. Narrow 0.0 dB BPF + wideband 40.0 dB BPF -> BPF_PASSES_IMAGE_FREQ is NOT suppressed
        bpf_wide = BandPassFilterBlock(
            id="bpf_wide",
            name="Wide BPF",
            center_freq_hz=10.6e9,
            bandwidth_hz=4.0e9,
            image_rejection_db=40.0,
        )
        rep_combo_wide = validate_topology(_build_chain([bpf_zero, bpf_wide]))
        assert not any(i.code == "MIXER_NO_IMAGE_FILTER" for i in rep_combo_wide.infos)
        passes_warns = [i for i in rep_combo_wide.warnings if i.code == "BPF_PASSES_IMAGE_FREQ"]
        assert len(passes_warns) == 1
        assert "bpf_wide" in passes_warns[0].block_ids
        assert "bpf_zero" not in passes_warns[0].block_ids

        # 4. Narrow 0.0 dB BPF + narrow 40.0 dB BPF -> image is rejected by effective BPF
        rep_combo_ok = validate_topology(_build_chain([bpf_zero, bpf_ok]))
        assert not any(i.code == "MIXER_NO_IMAGE_FILTER" for i in rep_combo_ok.infos)
        assert not any(i.code == "BPF_PASSES_IMAGE_FREQ" for i in rep_combo_ok.warnings)

    def test_lnb_and_diplexer_placement_and_overdrive_rules(self) -> None:
        # Misplaced LNB after IF + overdrive + redundant LNA + OMT after active
        topo = ReceiverTopology()
        ant = RxAntennaBlock(id="ant", name="Ant", signal_power_dbw=-60.0)  # -30 dBm
        lna = LNABlock(id="lna", name="LNA", gain_db=20.0)
        if_amp = IFAmplifierBlock(id="if", name="IF", gain_db=10.0)
        lnb = LNBBlock(id="lnb", name="LNB", gain_db=-1.0, noise_figure_db=8.0, max_input_power_dbm=-20.0)
        omt = DiplexerOMTBlock(
            id="omt",
            name="OMT",
            loss_db=2.0,
            polarization_mismatch_deg=25.0,
            tx_rx_isolation_db=30.0,
        )
        _wire(topo, [ant, lna, if_amp, lnb, omt])
        rep = validate_topology(topo)
        err_codes = {i.code for i in rep.errors}
        warn_codes = {i.code for i in rep.warnings}
        info_codes = {i.code for i in rep.infos}
        assert "LNB_AFTER_IF" in err_codes
        assert "LNB_OVERDRIVE_RISK" in err_codes
        assert "LNB_SANITY_CHECK" in warn_codes
        assert "DIPLEXER_AFTER_ACTIVE_STAGE" in warn_codes
        assert "HIGH_DIPLEXER_LOSS" in warn_codes
        assert "HIGH_POLARIZATION_MISMATCH" in warn_codes
        assert "LOW_TX_RX_ISOLATION" in warn_codes
        assert "LNB_AND_LNA_REDUNDANT" in info_codes

        # DiplexerOMT before LNB must NOT trigger LNB_AFTER_LOSSY_LINE
        topo_clean = ReceiverTopology()
        _wire(
            topo_clean,
            [
                RxAntennaBlock(id="ant", name="Ant"),
                DiplexerOMTBlock(id="omt", name="OMT", loss_db=0.35),
                LNBBlock(id="lnb", name="LNB"),
            ],
        )
        rep_clean = validate_topology(topo_clean)
        assert rep_clean.is_valid
        assert rep_clean.warnings == []

        # LNB after mixer & after cable
        topo_after_mix = ReceiverTopology()
        m = MixerBlock(id="mix", name="Mix")
        lo = LocalOscillatorBlock(id="lo", name="LO", lo_freq_hz=10.6e9)
        _wire(
            topo_after_mix,
            [
                RxAntennaBlock(id="ant", name="Ant"),
                CableBlock(id="cab", name="Cable", loss_db=2.0),
                m,
                LNBBlock(id="lnb", name="LNB"),
            ],
        )
        topo_after_mix.add_block(lo)
        topo_after_mix.connect("lo", "mix", ConnectionKind.LO)
        rep_am = validate_topology(topo_after_mix)
        assert any(i.code == "LNB_AFTER_MIXER" for i in rep_am.errors)


class TestStage8PresetsSerializationAndReports:
    @pytest.mark.parametrize("preset_id", ["ku_vsat_odu_lnb", "superhet_fig_8_18"])
    def test_new_presets_clean_and_json_roundtrip(self, preset_id: str, tmp_path: Path) -> None:
        topo = get_preset(preset_id)
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.warnings == [], f"{preset_id} unexpected warnings: {rep.warnings}"
        res = analyze_topology(topo)
        assert math.isfinite(res.snr_out_db)
        assert res.final_freq_hz == pytest.approx(1.4e9)

        # JSON round-trip preserves exact fields including Optional LNB max_input_power_dbm=None
        if preset_id == "ku_vsat_odu_lnb":
            lnb = topo.get_block("lnb")
            assert isinstance(lnb, LNBBlock)
            lnb.max_input_power_dbm = None
            omt = topo.get_block("omt")
            assert isinstance(omt, DiplexerOMTBlock)
            omt.polarization_mismatch_deg = 12.5

        payload = topology_to_dict(topo)
        restored = topology_from_dict(payload)
        res_restored = analyze_topology(restored)
        assert res_restored.t_sys_k == pytest.approx(analyze_topology(topo).t_sys_k, rel=1e-9)
        assert res_restored.snr_out_db == pytest.approx(analyze_topology(topo).snr_out_db, rel=1e-9)

        if preset_id == "ku_vsat_odu_lnb":
            restored_lnb = restored.get_block("lnb")
            assert isinstance(restored_lnb, LNBBlock)
            assert restored_lnb.max_input_power_dbm is None
            assert restored_lnb.lo_freq_hz == pytest.approx(10.6e9)

        csv_path = tmp_path / f"{preset_id}.csv"
        export_analysis_csv(res, csv_path)
        csv_text = csv_path.read_text(encoding="utf-8")
        assert "diplexer_omt" in csv_text
        assert "bandpass_filter" in csv_text

        html_text = build_lab_report_html(topo, res, rep)
        assert "Diplexer / OMT" in html_text
        assert "Band-Pass Filter" in html_text
        assert "L_pol" in html_text


class TestStage8GUI:
    def test_palette_inline_insert_inspector_charts_and_exports(
        self, qapp: QApplication, tmp_path: Path
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        qapp.processEvents()

        cards = win.palette_panel.findChildren(DraggableBlockCard)
        assert len(cards) == 9
        card_types = {c.block_type for c in cards}
        assert {
            BlockType.BANDPASS_FILTER,
            BlockType.LNB,
            BlockType.DIPLEXER_OMT,
        }.issubset(card_types)

        # Load Ku-Band VSAT ODU/IDU preset & inspect each new block type
        win.load_preset("ku_vsat_odu_lnb")
        qapp.processEvents()
        assert win.last_analysis is not None
        assert win.last_analysis.architecture_type == "Single Downconversion (LNB)"

        # Inspect Diplexer/OMT
        win.scene.focus_block("omt")
        qapp.processEvents()
        assert win.inspector_panel._type_stack.currentIndex() == 5
        win.inspector_panel.dip_pol_spin.setValue(20.0)
        qapp.processEvents()
        assert win.last_analysis.g_over_t_db_k < 19.0
        assert any(i.code == "HIGH_POLARIZATION_MISMATCH" for i in win.last_report.warnings)

        # Inspect LNB & test quick LO preset (5.15 GHz C-Band High-Side)
        win.scene.focus_block("lnb")
        qapp.processEvents()
        assert win.inspector_panel._type_stack.currentIndex() == 2
        assert win.inspector_panel.lnb_extra_group.isVisible()
        win.inspector_panel.lnb_c_band_btn.click()
        qapp.processEvents()
        lnb_blk = win.scene.topology.get_block("lnb")
        assert isinstance(lnb_blk, LNBBlock)
        assert lnb_blk.lo_freq_hz == pytest.approx(5.15e9)
        assert lnb_blk.sideband == MixerSideband.HIGH_SIDE

        # Inspect Band-Pass Filter
        win.scene.focus_block("if_bpf")
        qapp.processEvents()
        assert win.inspector_panel._type_stack.currentIndex() == 4
        win.inspector_panel.bpf_constrain_bw_check.setChecked(False)
        qapp.processEvents()

        # Undo restores prior state cleanly
        assert win.act_undo.isEnabled()
        win.act_undo.trigger()
        qapp.processEvents()
        if_bpf_blk = win.scene.topology.get_block("if_bpf")
        assert isinstance(if_bpf_blk, BandPassFilterBlock)
        assert if_bpf_blk.constrain_noise_bandwidth is True

        # Charts View 2 Gain Sweep works on LNB chain with extended x-axis (>55 dB)
        win.load_preset("ku_vsat_odu_lnb")
        win.bottom_tabs.setCurrentIndex(2)
        win.charts_panel.chart_combo.setCurrentIndex(2)
        qapp.processEvents()
        assert not win.charts_panel.hyp_lna_nf_spin.isVisible()
        assert len(win.charts_panel.figure.axes) == 2
        xlim = win.charts_panel.figure.axes[0].get_xlim()
        assert xlim[1] >= 55.0

        # Inline wire splitting with Band-Pass Filter and Duplicate Block
        win.load_preset("superhet_fig_8_18")
        qapp.processEvents()
        svg_path = tmp_path / "fig818.svg"
        win.export_schematic(svg_path)
        assert svg_path.exists()
        assert QSvgRenderer(str(svg_path)).isValid()

        win.new_empty_topology()
        sc = win.scene
        ant = sc.add_new_block(BlockType.RX_ANTENNA, QPointF(80.0, 200.0), auto_insert_on_wire=False)
        lnb_new = sc.add_new_block(BlockType.LNB, QPointF(540.0, 200.0), auto_insert_on_wire=False)
        from src.gui.canvas.block_item import PortRole

        wire = sc.connect_ports(
            sc.block_items[ant.id].ports[PortRole.SIGNAL_OUT],
            sc.block_items[lnb_new.id].ports[PortRole.SIGNAL_IN],
        )
        assert wire is not None
        mid = QPointF(300.0, 200.0)
        omt_inline = sc.add_new_block(BlockType.DIPLEXER_OMT, mid, auto_insert_on_wire=True)
        chain_ids = [b.id for b in sc.topology.ordered_signal_chain()]
        assert chain_ids == [ant.id, omt_inline.id, lnb_new.id]

        dup = sc.duplicate_block(omt_inline.id)
        assert isinstance(dup, DiplexerOMTBlock)

        win.close()
