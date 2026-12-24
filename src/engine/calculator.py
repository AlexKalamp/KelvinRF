"""Core RF noise, Friis cascade, SNR, and G/T calculation engine."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional, Sequence

from .constants import (
    K_BOLTZMANN,
    T0_KELVIN,
    calculate_cascaded_iip3_dbm,
    calculate_cascaded_p1db_dbm,
    calculate_mds_dbm,
    calculate_sfdr_db,
    compute_eb_n0_db,
    db_to_linear,
    dbw_to_dbm,
    dbw_to_watts,
    free_space_path_loss_db,
    linear_to_db,
    temp_to_factor,
    temp_to_nf_db,
    watts_to_dbm,
    watts_to_dbw,
)
from .models import (
    ActiveStageBlock,
    BandPassFilterBlock,
    BlockType,
    CableBlock,
    DiplexerOMTBlock,
    LNABlock,
    LNBBlock,
    LocalOscillatorBlock,
    MixerBlock,
    PassiveStageBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)


def calculate_friis_chain(
    gains_linear: Sequence[float],
    noise_temps_k: Sequence[float],
    t0: float = T0_KELVIN,
) -> tuple[float, float, float]:
    """Compute composite noise temperature and noise figure via Friis' formula.

    Formula:
        T_comp = sum_{k=1..N} Te_k / prod_{i=1..k-1} G_i
        F_comp = 1 + T_comp / T0
        NF_comp = 10 * log10(F_comp)

    Returns:
        (t_comp_k, f_comp_linear, nf_comp_db)
    """
    if len(gains_linear) != len(noise_temps_k):
        raise ValueError(
            "gains_linear and noise_temps_k must have equal lengths "
            f"({len(gains_linear)} != {len(noise_temps_k)})."
        )
    if not math.isfinite(t0) or t0 <= 0.0:
        raise ValueError(f"Reference temperature t0 must be > 0 K, got {t0}.")

    if not gains_linear:
        return (0.0, 1.0, 0.0)

    t_comp = 0.0
    cumulative_gain = 1.0

    for idx, (gain, te) in enumerate(zip(gains_linear, noise_temps_k)):
        if not math.isfinite(gain) or gain <= 0.0:
            raise ValueError(
                f"Stage {idx + 1} linear gain must be finite and > 0, got {gain}."
            )
        if not math.isfinite(te) or te < 0.0:
            raise ValueError(
                f"Stage {idx + 1} noise temperature must be finite and >= 0 K, got {te}."
            )
        if not math.isfinite(cumulative_gain) or cumulative_gain <= 0.0:
            raise ValueError(
                "Cumulative chain gain overflowed or underflowed float64 range."
            )
        # To cumulative_gain ksekinaei sto 1.0 kai enimerwnetai META tin prosthesi tou orou:
        # etsi i 1i vathmida den exastheneitai apo to diko tis G1 (einai idi anagmeni stin eisodo).
        t_comp += te / cumulative_gain
        if not math.isfinite(t_comp):
            raise ValueError(
                "Composite noise temperature overflowed float64 range."
            )
        cumulative_gain *= gain

    f_comp = 1.0 + (t_comp / t0)
    if not math.isfinite(f_comp):
        raise ValueError("Composite noise factor overflowed float64 range.")
    nf_comp_db = 10.0 * math.log10(f_comp)
    return (t_comp, f_comp, nf_comp_db)


@dataclass(frozen=True)
class StageMetrics:
    """Stage-by-stage RF noise, power, SNR, and frequency metrics."""

    stage_index: int  # 0 for RxAntenna, 1..N for downstream stages
    block_id: str
    block_name: str
    block_type: BlockType
    stage_gain_db: float
    stage_gain_linear: float
    stage_noise_temp_k: float
    stage_noise_factor: float
    stage_noise_figure_db: float
    cumulative_gain_before_db: float
    cumulative_gain_before_linear: float
    cumulative_gain_after_db: float
    cumulative_gain_after_linear: float
    input_referred_temp_contribution_k: float
    noise_contribution_pct: float
    cumulative_t_comp_k: float
    cumulative_f_comp_linear: float
    cumulative_nf_comp_db: float
    output_noise_temp_k: float  # Progressive T^(k) = (T^(k-1) + Te_k) * G_k
    referred_total_tsys_at_output_k: float  # T_sys * prod_{i=1..k} G_i
    signal_power_w: float
    signal_power_dbw: float
    signal_power_dbm: float
    noise_power_w: float
    noise_power_dbw: float
    noise_power_dbm: float
    noise_psd_w_per_hz: float
    noise_psd_dbw_per_hz: float
    snr_db: float
    c_n0_db_hz: float
    delta_snr_stage_db: float
    input_freq_hz: float
    output_freq_hz: float
    lo_freq_hz: Optional[float] = None
    image_freq_hz: Optional[float] = None
    stage_iip3_dbm: Optional[float] = None
    stage_p1db_in_dbm: Optional[float] = None
    iip3_contribution_pct: float = 0.0
    stage_pol_loss_db: float = 0.0


@dataclass(frozen=True)
class LinearityResult:
    """Cascaded third-order intercept, compression, noise floor, and SFDR metrics."""

    iip3_dbm: Optional[float]
    oip3_dbm: Optional[float]
    p1db_in_dbm: Optional[float]
    p1db_out_dbm: Optional[float]
    mds_dbm: float
    sfdr_db: Optional[float]
    compression_margin_db: Optional[float]
    limiting_stage_id: Optional[str]
    limiting_stage_name: Optional[str]
    p1db_limiting_stage_id: Optional[str] = None
    p1db_limiting_stage_name: Optional[str] = None


@dataclass(frozen=True)
class LinkBudgetResult:
    """End-to-end satellite downlink path-loss and Eb/N0 link margin summary."""

    enabled: bool
    eirp_dbw: float
    slant_range_km: float
    fspl_db: float
    atm_loss_db: float
    rain_fade_db: float
    misc_loss_db: float
    received_isotropic_power_dbw: float
    signal_in_dbw: float
    c_n0_db_hz: float
    bit_rate_bps: float
    eb_n0_db: float
    required_eb_n0_db: float
    link_margin_db: float
    modcod_name: str
    is_link_closed: bool


@dataclass(frozen=True)
class LNAComparisonResult:
    """Comparison between the active receiver chain (with LNA) and LNA bypassed.

    All delta_* fields follow the convention (with_lna - without_lna), so a
    beneficial LNA produces delta_snr_lna_db > 0, delta_g_over_t_db > 0,
    delta_tsys_k < 0, and delta_nf_db < 0.
    """

    with_lna_t_comp_k: float
    without_lna_t_comp_k: float
    with_lna_t_sys_k: float
    without_lna_t_sys_k: float
    with_lna_nf_comp_db: float
    without_lna_nf_comp_db: float
    with_lna_snr_out_db: float
    without_lna_snr_out_db: float
    with_lna_g_over_t_db_k: float
    without_lna_g_over_t_db_k: float
    delta_snr_lna_db: float
    delta_tsys_k: float
    delta_nf_db: float
    delta_g_over_t_db: float


@dataclass(frozen=True)
class ChainAnalysisResult:
    """Complete system-level and stage-by-stage analysis of a receiver chain."""

    topology_name: str
    architecture_type: str
    mixer_count: int
    antenna_temp_k: float
    antenna_gain_dbi: float
    rf_freq_hz: float
    final_freq_hz: float
    bandwidth_hz: float
    signal_in_w: float
    signal_in_dbw: float
    signal_in_dbm: float
    signal_out_w: float
    signal_out_dbw: float
    signal_out_dbm: float
    t_comp_k: float
    f_comp_linear: float
    nf_comp_db: float
    t_sys_k: float
    n0_input_w_per_hz: float
    n0_input_dbw_per_hz: float
    n0_input_dbm_per_hz: float
    noise_in_w: float
    noise_in_dbw: float
    noise_in_dbm: float
    n0_output_w_per_hz: float
    n0_output_dbw_per_hz: float
    n0_output_dbm_per_hz: float
    noise_out_w: float
    noise_out_dbw: float
    noise_out_dbm: float
    snr_in_db: float
    snr_out_db: float
    delta_snr_chain_db: float
    c_n0_in_db_hz: float
    c_n0_out_db_hz: float
    g_over_t_db_k: float
    g_over_t_linear: float
    total_gain_db: float
    total_gain_linear: float
    stages: list[StageMetrics]
    lna_comparison: Optional[LNAComparisonResult] = None
    linearity: Optional[LinearityResult] = None
    link_budget: Optional[LinkBudgetResult] = None
    total_ohmic_gain_db: float = 0.0
    total_ohmic_gain_linear: float = 1.0
    total_pol_loss_db: float = 0.0


def _classify_architecture(mixer_count: int, lnb_count: int = 0) -> str:
    total_conv = mixer_count + lnb_count
    if lnb_count == 0:
        if mixer_count == 0:
            return "Direct / No Downconversion"
        if mixer_count == 1:
            return "Single Downconversion"
        if mixer_count == 2:
            return "Dual Downconversion"
        return f"Multi-Stage Downconversion ({mixer_count} mixers)"
    if mixer_count == 0:
        if lnb_count == 1:
            return "Single Downconversion (LNB)"
        return f"Multi-Stage Downconversion ({total_conv} stages)"
    if lnb_count == 1 and mixer_count == 1:
        return "Dual Downconversion (LNB + Mixer)"
    return f"Multi-Stage Downconversion ({total_conv} stages)"


def _extract_stage_params(
    block: ReceiverBlock,
) -> tuple[float, float, float, float, float]:
    """Return (gain_db, gain_linear, te_k, f_linear, nf_db) for a two-port stage."""
    if isinstance(block, PassiveStageBlock):
        gain_db = block.gain_db
        gain_linear = block.get_gain_linear()
        te_k = block.get_noise_temp_k()
        f_linear = block.get_noise_factor()
        nf_db = block.get_noise_figure_db()
        return (gain_db, gain_linear, te_k, f_linear, nf_db)

    if isinstance(block, ActiveStageBlock):
        gain_db = float(block.gain_db)
        gain_linear = block.get_gain_linear()
        te_k = block.get_noise_temp_k()
        f_linear = block.get_noise_factor()
        nf_db = block.get_noise_figure_db()
        return (gain_db, gain_linear, te_k, f_linear, nf_db)

    if isinstance(block, LocalOscillatorBlock):
        raise ValueError(
            f"LocalOscillatorBlock '{block.name}' cannot be placed directly in the "
            "RF signal path; connect it to a Mixer via an LO connection."
        )

    raise ValueError(
        f"Unsupported block '{block.name}' ({block.block_type.value}) in signal chain."
    )


def _noise_power_metrics(
    noise_temp_k: float, bandwidth_hz: float, signal_w: float
) -> tuple[float, float, float, float, float, float, float, float]:
    """Compute (N0_W_Hz, N0_dBW_Hz, N_W, N_dBW, N_dBm, SNR_dB, C_N0_dBHz, signal_dbm)."""
    signal_dbm = watts_to_dbm(signal_w)
    if noise_temp_k <= 0.0:
        # Eidikis periptwsis 0 K (idanikos athorivos dektis): epistrefoume apeira SNR/C/N0 anti gia log10(0).
        return (
            0.0,
            -math.inf,
            0.0,
            -math.inf,
            -math.inf,
            math.inf,
            math.inf,
            signal_dbm,
        )

    n0_w = K_BOLTZMANN * noise_temp_k
    n0_dbw = watts_to_dbw(n0_w)
    n_w = n0_w * bandwidth_hz
    n_dbw = watts_to_dbw(n_w)
    n_dbm = dbw_to_dbm(n_dbw)
    snr_db = linear_to_db(signal_w / n_w)
    c_n0_db_hz = linear_to_db(signal_w / n0_w)
    return (n0_w, n0_dbw, n_w, n_dbw, n_dbm, snr_db, c_n0_db_hz, signal_dbm)


def _safe_delta_db(after_db: float, before_db: float) -> float:
    # Apofeygoume NaN otan kai ta dyo SNR einai +inf (px 0 K vs 0 K).
    if math.isinf(after_db) and math.isinf(before_db) and after_db == before_db:
        return 0.0
    return after_db - before_db


def _analyze_chain(
    topology_name: str,
    antenna: RxAntennaBlock,
    stage_blocks: Sequence[ReceiverBlock],
    lo_map: dict[str, Optional[LocalOscillatorBlock]],
    compute_lna_comparison: bool,
) -> ChainAnalysisResult:
    # Validate antenna preconditions
    t_a_k = antenna.effective_noise_temp_k
    if not math.isfinite(antenna.bandwidth_hz) or antenna.bandwidth_hz <= 0.0:
        raise ValueError(
            f"Antenna '{antenna.name}' bandwidth must be > 0 Hz, got {antenna.bandwidth_hz}."
        )
    if not math.isfinite(antenna.signal_power_dbw):
        raise ValueError(
            f"Antenna '{antenna.name}' signal_power_dbw must be finite, "
            f"got {antenna.signal_power_dbw}."
        )
    if not math.isfinite(antenna.rf_freq_hz) or antenna.rf_freq_hz < 0.0:
        raise ValueError(
            f"Antenna '{antenna.name}' RF frequency must be >= 0 Hz, got {antenna.rf_freq_hz}."
        )
    if not math.isfinite(antenna.gain_dbi):
        raise ValueError(
            f"Antenna '{antenna.name}' gain_dbi must be finite, got {antenna.gain_dbi}."
        )

    bandwidth_hz = float(antenna.bandwidth_hz)
    signal_in_dbw = antenna.effective_signal_power_dbw
    signal_in_w = dbw_to_watts(signal_in_dbw)
    signal_in_dbm = dbw_to_dbm(signal_in_dbw)
    antenna_gain_dbi = antenna.effective_gain_dbi

    # Extract parameters for each downstream stage and verify physical constraints
    extracted: list[tuple[ReceiverBlock, float, float, float, float, float]] = []
    gains_linear: list[float] = []
    signal_gains_linear: list[float] = []
    noise_temps: list[float] = []
    mixer_count = 0
    lnb_count = 0
    total_pol_loss_db = 0.0
    total_pol_loss_linear = 1.0

    for block in stage_blocks:
        stage_pol_lin = 1.0
        if isinstance(block, RxAntennaBlock):
            raise ValueError(
                f"Additional RxAntennaBlock '{block.name}' cannot appear mid-chain."
            )
        if isinstance(block, MixerBlock):
            mixer_count += 1
        elif isinstance(block, LNBBlock):
            lnb_count += 1
        elif isinstance(block, BandPassFilterBlock):
            if not math.isfinite(block.center_freq_hz) or block.center_freq_hz <= 0.0:
                raise ValueError(
                    f"Filter '{block.name}' center_freq_hz must be > 0 Hz, got {block.center_freq_hz}."
                )
            if not math.isfinite(block.bandwidth_hz) or block.bandwidth_hz <= 0.0:
                raise ValueError(
                    f"Filter '{block.name}' bandwidth_hz must be > 0 Hz, got {block.bandwidth_hz}."
                )
            if block.constrain_noise_bandwidth:
                # To pio steno energo BPF kyriarxei sto energo eyros thoryvou B_eff olokliris tis alysidas.
                bandwidth_hz = min(bandwidth_hz, float(block.bandwidth_hz))
        elif isinstance(block, DiplexerOMTBlock):
            pol_db = block.get_polarization_loss_db()
            stage_pol_lin = db_to_linear(pol_db)
            total_pol_loss_db += pol_db
            total_pol_loss_linear *= stage_pol_lin
            if not math.isfinite(total_pol_loss_linear) or total_pol_loss_linear <= 0.0:
                raise ValueError(
                    "Cumulative polarization loss overflowed float64 range."
                )

        params = _extract_stage_params(block)
        gain_db, gain_lin, te_k, f_lin, nf_db = params
        if not math.isfinite(gain_lin) or gain_lin <= 0.0:
            raise ValueError(
                f"Stage '{block.name}' linear gain must be finite and > 0, got {gain_lin}."
            )
        # I apwleia polwsis meiwnei mono to kerdos simatos (sig_gain_lin), oxi to wmiko kerdos gia ton thoryvo.
        sig_gain_lin = gain_lin / stage_pol_lin
        if not math.isfinite(sig_gain_lin) or sig_gain_lin <= 0.0:
            raise ValueError(
                f"Stage '{block.name}' signal gain overflowed or underflowed float64 range."
            )
        extracted.append((block, gain_db, gain_lin, te_k, f_lin, nf_db))
        gains_linear.append(gain_lin)
        signal_gains_linear.append(sig_gain_lin)
        noise_temps.append(te_k)

    # Composite Friis parameters referred to the antenna output
    t_comp_k, f_comp_linear, nf_comp_db = calculate_friis_chain(
        gains_linear, noise_temps, t0=T0_KELVIN
    )
    t_sys_k = t_a_k + t_comp_k
    if not math.isfinite(t_sys_k):
        raise ValueError("System noise temperature T_sys overflowed float64 range.")

    total_noise_gain_linear = 1.0
    for g in gains_linear:
        total_noise_gain_linear *= g
    if not math.isfinite(total_noise_gain_linear) or total_noise_gain_linear <= 0.0:
        raise ValueError(
            "Cumulative ohmic chain gain overflowed or underflowed float64 range."
        )
    total_ohmic_gain_db = linear_to_db(total_noise_gain_linear)
    total_signal_gain_linear = total_noise_gain_linear / total_pol_loss_linear
    if not math.isfinite(total_signal_gain_linear) or total_signal_gain_linear <= 0.0:
        raise ValueError(
            "Total signal chain gain overflowed or underflowed float64 range."
        )
    total_gain_linear = total_signal_gain_linear
    total_gain_db = linear_to_db(total_signal_gain_linear)

    # System-level input & output noise/SNR metrics
    (
        n0_in_w,
        n0_in_dbw,
        noise_in_w,
        noise_in_dbw,
        noise_in_dbm,
        snr_in_db,
        c_n0_in_db_hz,
        _,
    ) = _noise_power_metrics(t_a_k, bandwidth_hz, signal_in_w)
    n0_in_dbm = dbw_to_dbm(n0_in_dbw) if math.isfinite(n0_in_dbw) else -math.inf

    signal_out_w = signal_in_w * total_signal_gain_linear
    signal_out_dbw = watts_to_dbw(signal_out_w)
    signal_out_dbm = dbw_to_dbm(signal_out_dbw)

    # True output noise power integrates T_sys amplified by ohmic chain gain
    # Diaxwrismos: to sima exastheneitai kai apo mismatch polwsis, enw o thermikos thoryvos (T_sys)
    # enisxyetai mono apo ta wmika kerdh/apwleies tis alysidas (total_noise_gain_linear).
    t_sys_at_output_k = t_sys_k * total_noise_gain_linear
    if not math.isfinite(t_sys_at_output_k):
        raise ValueError(
            "Output-referred system noise temperature overflowed float64 range."
        )
    (
        n0_out_w,
        n0_out_dbw,
        noise_out_w,
        noise_out_dbw,
        noise_out_dbm,
        snr_out_db,
        c_n0_out_db_hz,
        _,
    ) = _noise_power_metrics(t_sys_at_output_k, bandwidth_hz, signal_out_w)
    n0_out_dbm = dbw_to_dbm(n0_out_dbw) if math.isfinite(n0_out_dbw) else -math.inf

    delta_snr_chain_db = _safe_delta_db(snr_out_db, snr_in_db)

    # Figure of Merit G/T at the antenna reference plane (adjusted for pol mismatch)
    effective_ant_gain_dbi = antenna_gain_dbi - total_pol_loss_db
    if t_sys_k > 0.0:
        g_over_t_db_k = effective_ant_gain_dbi - 10.0 * math.log10(t_sys_k)
        g_over_t_linear = db_to_linear(effective_ant_gain_dbi) / t_sys_k
        if not math.isfinite(g_over_t_linear):
            raise ValueError("G/T linear ratio overflowed float64 range.")
    else:
        g_over_t_db_k = math.inf
        g_over_t_linear = math.inf

    # Build stage-by-stage breakdown starting with index 0 = RxAntenna
    stages: list[StageMetrics] = []
    ant_pct = (100.0 * t_a_k / t_sys_k) if t_sys_k > 0.0 else 0.0
    stages.append(
        StageMetrics(
            stage_index=0,
            block_id=antenna.id,
            block_name=antenna.name,
            block_type=antenna.block_type,
            stage_gain_db=0.0,
            stage_gain_linear=1.0,
            stage_noise_temp_k=t_a_k,
            stage_noise_factor=1.0,
            stage_noise_figure_db=0.0,
            cumulative_gain_before_db=0.0,
            cumulative_gain_before_linear=1.0,
            cumulative_gain_after_db=0.0,
            cumulative_gain_after_linear=1.0,
            input_referred_temp_contribution_k=t_a_k,
            noise_contribution_pct=ant_pct,
            cumulative_t_comp_k=0.0,
            cumulative_f_comp_linear=1.0,
            cumulative_nf_comp_db=0.0,
            output_noise_temp_k=t_a_k,
            referred_total_tsys_at_output_k=t_sys_k,
            signal_power_w=signal_in_w,
            signal_power_dbw=signal_in_dbw,
            signal_power_dbm=signal_in_dbm,
            noise_power_w=noise_in_w,
            noise_power_dbw=noise_in_dbw,
            noise_power_dbm=noise_in_dbm,
            noise_psd_w_per_hz=n0_in_w,
            noise_psd_dbw_per_hz=n0_in_dbw,
            snr_db=snr_in_db,
            c_n0_db_hz=c_n0_in_db_hz,
            delta_snr_stage_db=0.0,
            input_freq_hz=float(antenna.rf_freq_hz),
            output_freq_hz=float(antenna.rf_freq_hz),
            lo_freq_hz=None,
            image_freq_hz=None,
        )
    )

    cum_gain_before_lin = 1.0
    cum_pol_loss_lin = 1.0
    cum_t_comp = 0.0
    prev_out_temp_k = t_a_k
    prev_snr_db = snr_in_db
    current_freq_hz = float(antenna.rf_freq_hz)

    # Pre-scan cascaded IIP3/P1dB contributions across active stages
    # Xrisimopoioume signal_gains_linear (oxi wmiko kerdos) epeidi i apwleia polwsis meiwnei
    # pragmatika tin isxy pou ftanei stis epomenes mi-grammikes vathmides.
    stage_iip3s: list[Optional[float]] = [
        b.iip3_dbm if isinstance(b, ActiveStageBlock) else None
        for b, *_ in extracted
    ]
    stage_p1dbs: list[Optional[float]] = [
        b.p1db_in_dbm if isinstance(b, ActiveStageBlock) else None
        for b, *_ in extracted
    ]
    iip3_terms_mw: list[float] = []
    p1db_terms_mw: list[float] = []
    scan_gain = 1.0
    for sig_g_lin, st_iip3, st_p1db in zip(
        signal_gains_linear, stage_iip3s, stage_p1dbs
    ):
        if not math.isfinite(scan_gain) or scan_gain <= 0.0:
            raise ValueError(
                "Cumulative chain gain overflowed or underflowed float64 range."
            )
        if st_iip3 is not None:
            if not math.isfinite(st_iip3):
                raise ValueError(f"Stage IIP3 must be finite, got {st_iip3}.")
            term = scan_gain / db_to_linear(float(st_iip3))
            if not math.isfinite(term):
                raise ValueError("Stage IIP3 contribution overflowed float64 range.")
            iip3_terms_mw.append(term)
        else:
            iip3_terms_mw.append(0.0)
        if st_p1db is not None:
            if not math.isfinite(st_p1db):
                raise ValueError(f"Stage P1dB must be finite, got {st_p1db}.")
            term = scan_gain / db_to_linear(float(st_p1db))
            if not math.isfinite(term):
                raise ValueError("Stage P1dB contribution overflowed float64 range.")
            p1db_terms_mw.append(term)
        else:
            p1db_terms_mw.append(0.0)
        scan_gain *= sig_g_lin
    total_iip3_inv_mw = sum(iip3_terms_mw)

    for idx, (block, gain_db, gain_lin, te_k, f_lin, nf_db) in enumerate(
        extracted, start=1
    ):
        cum_gain_before_db = linear_to_db(cum_gain_before_lin)
        cum_gain_after_lin = cum_gain_before_lin * gain_lin
        cum_gain_after_db = linear_to_db(cum_gain_after_lin)

        stage_pol_db = 0.0
        if isinstance(block, DiplexerOMTBlock):
            stage_pol_db = block.get_polarization_loss_db()
            cum_pol_loss_lin *= db_to_linear(stage_pol_db)

        # Input-referred noise contribution of stage k: Te_k / prod_{i<k} G_i
        delta_t_k = te_k / cum_gain_before_lin
        cum_t_comp += delta_t_k
        cum_f_comp = temp_to_factor(cum_t_comp, t0=T0_KELVIN)
        cum_nf_comp_db = temp_to_nf_db(cum_t_comp, t0=T0_KELVIN)
        pct_share = (100.0 * delta_t_k / t_sys_k) if t_sys_k > 0.0 else 0.0

        # Progressive noise temperature at this stage's output: T^(k) = (T^(k-1) + Te_k) * G_k
        # H out_temp_k deixnei ton pragmatiko thoryvo pou xtizetai stadiaka, enw i referred_tsys_out_k
        # anagei to teliko T_sys stin exodo autis tis vathmidas gia sygkrisi.
        out_temp_k = (prev_out_temp_k + te_k) * gain_lin
        referred_tsys_out_k = t_sys_k * cum_gain_after_lin
        if not math.isfinite(out_temp_k) or not math.isfinite(referred_tsys_out_k):
            raise ValueError(
                f"Stage '{block.name}' output noise temperature overflowed float64 range."
            )

        stage_sig_w = (signal_in_w * cum_gain_after_lin) / cum_pol_loss_lin
        stage_sig_dbw = watts_to_dbw(stage_sig_w)
        (
            st_n0_w,
            st_n0_dbw,
            st_n_w,
            st_n_dbw,
            st_n_dbm,
            st_snr_db,
            st_c_n0_db_hz,
            stage_sig_dbm,
        ) = _noise_power_metrics(out_temp_k, bandwidth_hz, stage_sig_w)
        delta_snr_stage = _safe_delta_db(st_snr_db, prev_snr_db)

        # Track RF -> IF frequency conversion across Mixers and LNBs
        # Etsi ta filtra prin ton mikti vlepoun RF kai ta filtra meta ton mikti vlepoun IF.
        in_freq = current_freq_hz
        out_freq = in_freq
        lo_freq: Optional[float] = None
        image_freq: Optional[float] = None
        if isinstance(block, MixerBlock):
            lo_block = lo_map.get(block.id)
            if lo_block is not None:
                if not math.isfinite(lo_block.lo_freq_hz) or lo_block.lo_freq_hz <= 0.0:
                    raise ValueError(
                        f"LocalOscillator '{lo_block.name}' frequency must be > 0 Hz, "
                        f"got {lo_block.lo_freq_hz}."
                    )
                lo_freq = float(lo_block.lo_freq_hz)
                out_freq, image_freq = block.convert_frequency(in_freq, lo_freq)
        elif isinstance(block, LNBBlock):
            if not math.isfinite(block.lo_freq_hz) or block.lo_freq_hz <= 0.0:
                raise ValueError(
                    f"LNB '{block.name}' LO frequency must be > 0 Hz, "
                    f"got {block.lo_freq_hz}."
                )
            lo_freq = float(block.lo_freq_hz)
            out_freq, image_freq = block.convert_frequency(in_freq)

        st_iip3_val = stage_iip3s[idx - 1]
        st_p1db_val = stage_p1dbs[idx - 1]
        iip3_pct = (
            (100.0 * iip3_terms_mw[idx - 1] / total_iip3_inv_mw)
            if (total_iip3_inv_mw > 0.0 and st_iip3_val is not None)
            else 0.0
        )

        stages.append(
            StageMetrics(
                stage_index=idx,
                block_id=block.id,
                block_name=block.name,
                block_type=block.block_type,
                stage_gain_db=gain_db,
                stage_gain_linear=gain_lin,
                stage_noise_temp_k=te_k,
                stage_noise_factor=f_lin,
                stage_noise_figure_db=nf_db,
                cumulative_gain_before_db=cum_gain_before_db,
                cumulative_gain_before_linear=cum_gain_before_lin,
                cumulative_gain_after_db=cum_gain_after_db,
                cumulative_gain_after_linear=cum_gain_after_lin,
                input_referred_temp_contribution_k=delta_t_k,
                noise_contribution_pct=pct_share,
                cumulative_t_comp_k=cum_t_comp,
                cumulative_f_comp_linear=cum_f_comp,
                cumulative_nf_comp_db=cum_nf_comp_db,
                output_noise_temp_k=out_temp_k,
                referred_total_tsys_at_output_k=referred_tsys_out_k,
                signal_power_w=stage_sig_w,
                signal_power_dbw=stage_sig_dbw,
                signal_power_dbm=stage_sig_dbm,
                noise_power_w=st_n_w,
                noise_power_dbw=st_n_dbw,
                noise_power_dbm=st_n_dbm,
                noise_psd_w_per_hz=st_n0_w,
                noise_psd_dbw_per_hz=st_n0_dbw,
                snr_db=st_snr_db,
                c_n0_db_hz=st_c_n0_db_hz,
                delta_snr_stage_db=delta_snr_stage,
                input_freq_hz=in_freq,
                output_freq_hz=out_freq,
                lo_freq_hz=lo_freq,
                image_freq_hz=image_freq,
                stage_iip3_dbm=st_iip3_val,
                stage_p1db_in_dbm=st_p1db_val,
                iip3_contribution_pct=iip3_pct,
                stage_pol_loss_db=stage_pol_db,
            )
        )

        cum_gain_before_lin = cum_gain_after_lin
        prev_out_temp_k = out_temp_k
        prev_snr_db = st_snr_db
        current_freq_hz = out_freq

    # Optional automatic comparison with all LNA / LNB front-end blocks bypassed
    # compute_lna_comparison=False stin anadromiki klisi gia na min yparxei apeiri anadromi.
    lna_comparison: Optional[LNAComparisonResult] = None
    has_lna = any(isinstance(b, (LNABlock, LNBBlock)) for b in stage_blocks)
    if compute_lna_comparison and has_lna:
        non_lna_stages = [
            b for b in stage_blocks if not isinstance(b, (LNABlock, LNBBlock))
        ]
        no_lna_result = _analyze_chain(
            topology_name=topology_name,
            antenna=antenna,
            stage_blocks=non_lna_stages,
            lo_map=lo_map,
            compute_lna_comparison=False,
        )
        lna_comparison = LNAComparisonResult(
            with_lna_t_comp_k=t_comp_k,
            without_lna_t_comp_k=no_lna_result.t_comp_k,
            with_lna_t_sys_k=t_sys_k,
            without_lna_t_sys_k=no_lna_result.t_sys_k,
            with_lna_nf_comp_db=nf_comp_db,
            without_lna_nf_comp_db=no_lna_result.nf_comp_db,
            with_lna_snr_out_db=snr_out_db,
            without_lna_snr_out_db=no_lna_result.snr_out_db,
            with_lna_g_over_t_db_k=g_over_t_db_k,
            without_lna_g_over_t_db_k=no_lna_result.g_over_t_db_k,
            delta_snr_lna_db=_safe_delta_db(snr_out_db, no_lna_result.snr_out_db),
            delta_tsys_k=t_sys_k - no_lna_result.t_sys_k,
            delta_nf_db=nf_comp_db - no_lna_result.nf_comp_db,
            delta_g_over_t_db=_safe_delta_db(
                g_over_t_db_k, no_lna_result.g_over_t_db_k
            ),
        )

    # Optional cascaded linearity & dynamic range summary
    linearity_res: Optional[LinearityResult] = None
    casc_iip3 = calculate_cascaded_iip3_dbm(signal_gains_linear, stage_iip3s)
    casc_p1db = calculate_cascaded_p1db_dbm(signal_gains_linear, stage_p1dbs)
    if casc_iip3 is not None or casc_p1db is not None:
        # Prosthetoume +total_pol_loss_db gia na anagoume to MDS prin tin apwleia polwsis stin eisodo.
        mds_dbm = calculate_mds_dbm(t_sys_k, bandwidth_hz, snr_min_db=0.0) + total_pol_loss_db
        oip3_dbm = (casc_iip3 + total_gain_db) if casc_iip3 is not None else None
        # Ex orismou sto P1dB to pragmatiko kerdos exei pesei kata 1 dB apo to grammiko kerdos.
        p1db_out_dbm = (casc_p1db + total_gain_db - 1.0) if casc_p1db is not None else None
        sfdr_db = calculate_sfdr_db(casc_iip3, mds_dbm) if casc_iip3 is not None else None
        comp_margin_db = (casc_p1db - signal_in_dbm) if casc_p1db is not None else None

        # H perioristiki vathmida (bottleneck) einai ekeini me to megalytero antistrofo oro G_cum / P_k.
        terms_for_limit = iip3_terms_mw if casc_iip3 is not None else p1db_terms_mw
        limit_id: Optional[str] = None
        limit_name: Optional[str] = None
        if terms_for_limit and max(terms_for_limit) > 0.0:
            lim_pos = max(range(len(terms_for_limit)), key=lambda i: terms_for_limit[i])
            lim_blk = extracted[lim_pos][0]
            limit_id = lim_blk.id
            limit_name = lim_blk.name

        p1db_limit_id: Optional[str] = None
        p1db_limit_name: Optional[str] = None
        if p1db_terms_mw and max(p1db_terms_mw) > 0.0:
            p1db_pos = max(range(len(p1db_terms_mw)), key=lambda i: p1db_terms_mw[i])
            p1db_blk = extracted[p1db_pos][0]
            p1db_limit_id = p1db_blk.id
            p1db_limit_name = p1db_blk.name

        linearity_res = LinearityResult(
            iip3_dbm=casc_iip3,
            oip3_dbm=oip3_dbm,
            p1db_in_dbm=casc_p1db,
            p1db_out_dbm=p1db_out_dbm,
            mds_dbm=mds_dbm,
            sfdr_db=sfdr_db,
            compression_margin_db=comp_margin_db,
            limiting_stage_id=limit_id,
            limiting_stage_name=limit_name,
            p1db_limiting_stage_id=p1db_limit_id,
            p1db_limiting_stage_name=p1db_limit_name,
        )

    # Optional downlink link budget summary
    link_budget_res: Optional[LinkBudgetResult] = None
    if antenna.link_budget_enabled:
        fspl_db = free_space_path_loss_db(antenna.rf_freq_hz, antenna.slant_range_km)
        if (
            not math.isfinite(antenna.atm_loss_db)
            or antenna.atm_loss_db < 0.0
            or not math.isfinite(antenna.rain_fade_db)
            or antenna.rain_fade_db < 0.0
            or not math.isfinite(antenna.misc_loss_db)
            or antenna.misc_loss_db < 0.0
        ):
            raise ValueError("Link budget attenuation losses must be >= 0 dB.")
        if not math.isfinite(antenna.required_eb_n0_db):
            raise ValueError("Required Eb/N0 must be finite.")
        rip_dbw = (
            float(antenna.eirp_dbw)
            - fspl_db
            - float(antenna.atm_loss_db)
            - float(antenna.rain_fade_db)
            - float(antenna.misc_loss_db)
        )
        # Xrisimopoioume to teliko c_n0_out_db_hz (symperilamvanontai T_comp kai apwleies polwsis).
        eb_n0_db = compute_eb_n0_db(c_n0_out_db_hz, antenna.bit_rate_bps)
        link_margin_db = eb_n0_db - float(antenna.required_eb_n0_db)
        link_budget_res = LinkBudgetResult(
            enabled=True,
            eirp_dbw=float(antenna.eirp_dbw),
            slant_range_km=float(antenna.slant_range_km),
            fspl_db=fspl_db,
            atm_loss_db=float(antenna.atm_loss_db),
            rain_fade_db=float(antenna.rain_fade_db),
            misc_loss_db=float(antenna.misc_loss_db),
            received_isotropic_power_dbw=rip_dbw,
            signal_in_dbw=signal_in_dbw,
            c_n0_db_hz=c_n0_out_db_hz,
            bit_rate_bps=float(antenna.bit_rate_bps),
            eb_n0_db=eb_n0_db,
            required_eb_n0_db=float(antenna.required_eb_n0_db),
            link_margin_db=link_margin_db,
            modcod_name=str(antenna.modcod_name),
            is_link_closed=bool(link_margin_db >= 0.0),
        )

    total_conv_count = mixer_count + lnb_count
    return ChainAnalysisResult(
        topology_name=topology_name,
        architecture_type=_classify_architecture(mixer_count, lnb_count),
        mixer_count=total_conv_count,
        antenna_temp_k=t_a_k,
        antenna_gain_dbi=antenna_gain_dbi,
        rf_freq_hz=float(antenna.rf_freq_hz),
        final_freq_hz=current_freq_hz,
        bandwidth_hz=bandwidth_hz,
        signal_in_w=signal_in_w,
        signal_in_dbw=signal_in_dbw,
        signal_in_dbm=signal_in_dbm,
        signal_out_w=signal_out_w,
        signal_out_dbw=signal_out_dbw,
        signal_out_dbm=signal_out_dbm,
        t_comp_k=t_comp_k,
        f_comp_linear=f_comp_linear,
        nf_comp_db=nf_comp_db,
        t_sys_k=t_sys_k,
        n0_input_w_per_hz=n0_in_w,
        n0_input_dbw_per_hz=n0_in_dbw,
        n0_input_dbm_per_hz=n0_in_dbm,
        noise_in_w=noise_in_w,
        noise_in_dbw=noise_in_dbw,
        noise_in_dbm=noise_in_dbm,
        n0_output_w_per_hz=n0_out_w,
        n0_output_dbw_per_hz=n0_out_dbw,
        n0_output_dbm_per_hz=n0_out_dbm,
        noise_out_w=noise_out_w,
        noise_out_dbw=noise_out_dbw,
        noise_out_dbm=noise_out_dbm,
        snr_in_db=snr_in_db,
        snr_out_db=snr_out_db,
        delta_snr_chain_db=delta_snr_chain_db,
        c_n0_in_db_hz=c_n0_in_db_hz,
        c_n0_out_db_hz=c_n0_out_db_hz,
        g_over_t_db_k=g_over_t_db_k,
        g_over_t_linear=g_over_t_linear,
        total_gain_db=total_gain_db,
        total_gain_linear=total_gain_linear,
        stages=stages,
        lna_comparison=lna_comparison,
        linearity=linearity_res,
        link_budget=link_budget_res,
        total_ohmic_gain_db=total_ohmic_gain_db,
        total_ohmic_gain_linear=total_noise_gain_linear,
        total_pol_loss_db=total_pol_loss_db,
    )


def analyze_topology(
    topology: ReceiverTopology,
    compute_lna_comparison: bool = True,
) -> ChainAnalysisResult:
    """Analyze the ordered receiver signal chain of a ReceiverTopology.

    Disabled intermediate blocks are bypassed automatically, and when an
    enabled LNABlock is present, an automatic with-LNA vs without-LNA
    comparison is included unless compute_lna_comparison=False.
    """
    chain = topology.ordered_signal_chain(include_disabled=False)
    if not chain or not isinstance(chain[0], RxAntennaBlock):
        raise ValueError(
            "Topology must contain an enabled RxAntennaBlock as the chain input."
        )

    antenna = chain[0]
    stage_blocks = chain[1:]
    # Apomonwnoume ta energa LOs: an ena LO ginei disable, o miktis menei gia thoryvo/kerdos xwris allagi syxnotitas.
    lo_map: dict[str, Optional[LocalOscillatorBlock]] = {
        block.id: topology.get_connected_lo(block.id, include_disabled=False)
        for block in stage_blocks
        if isinstance(block, MixerBlock)
    }

    return _analyze_chain(
        topology_name=topology.name,
        antenna=antenna,
        stage_blocks=stage_blocks,
        lo_map=lo_map,
        compute_lna_comparison=compute_lna_comparison,
    )
