"""Solvers and topology builders for course theory & inverse receiver problems."""

from __future__ import annotations

import copy
from dataclasses import dataclass
import math
from typing import Literal, Optional, Sequence

from src.i18n import L

from .calculator import ChainAnalysisResult, analyze_topology, calculate_friis_chain
from .constants import (
    K_BOLTZMANN,
    T0_KELVIN,
    antenna_temp_with_rain,
    attenuator_input_noise_temp,
    db_to_linear,
    linear_to_db,
    nf_db_to_temp,
    temp_to_factor,
    temp_to_nf_db,
    watts_to_dbw,
)
from .models import (
    CableBlock,
    ConnectionKind,
    IFAmplifierBlock,
    LNABlock,
    LNBBlock,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
)


def _fmt_db(val: float, decimals: int = 2, *, signed: bool = False) -> str:
    if math.isnan(val):
        return "NaN dB"
    if math.isinf(val):
        return "+∞ dB" if val > 0.0 else "-∞ dB"
    # Kanonikopoiisi tou -0.0 se +0.0 gia kathari emfanisi sta bimata lysis.
    if val == 0.0:
        val = 0.0
    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return f"{format(val, spec)} dB"


@dataclass(frozen=True)
class CascadedStageSpec:
    """Input specification for one stage in Scenario 1 (Cascaded Stages)."""

    name: str
    gain_db: float
    noise_temp_k: float


@dataclass(frozen=True)
class CascadedStagesResult:
    """Results for Scenario 1: composite noise temperature & Stage-1 gain sizing."""

    stages: list[CascadedStageSpec]
    t_comp_k: float
    f_comp_linear: float
    nf_comp_db: float
    stage_contributions_k: list[float]
    downstream_contribution_k: float
    downstream_share_of_first_pct: float
    target_downstream_pct: float
    required_g1_linear: Optional[float]
    required_g1_db: Optional[float]
    new_t_comp_k: Optional[float]
    steps: list[str]


def build_cascaded_stages_topology(
    stages: Sequence[CascadedStageSpec],
    *,
    antenna_temp_k: float = T0_KELVIN,
    antenna_gain_dbi: float = 40.0,
    signal_power_dbw: float = -120.0,
    rf_freq_hz: float = 12.0e9,
    bandwidth_hz: float = 36.0e6,
    override_g1_db: Optional[float] = None,
    name: str = "Cascaded Amplifier Stages",
) -> ReceiverTopology:
    """Build a serial ReceiverTopology from generic cascaded amplifier stages."""
    if not stages:
        raise ValueError("At least one stage specification is required.")

    topo = ReceiverTopology(
        name=name,
        description="Cascaded amplifier chain for composite noise temperature analysis.",
    )
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=antenna_temp_k,
        gain_dbi=antenna_gain_dbi,
        signal_power_dbw=signal_power_dbw,
        rf_freq_hz=rf_freq_hz,
        bandwidth_hz=bandwidth_hz,
    )
    topo.add_block(ant)

    prev_id = ant.id
    for idx, spec in enumerate(stages, start=1):
        gain_db = override_g1_db if (idx == 1 and override_g1_db is not None) else spec.gain_db
        stage_block = IFAmplifierBlock(
            id=f"stage_{idx}",
            name=spec.name,
            position=(80.0 + idx * 260.0, 200.0),
            gain_db=gain_db,
            noise_temp_k=spec.noise_temp_k,
            noise_input_mode=NoiseInputMode.TEMP_K,
        )
        topo.add_block(stage_block)
        topo.connect(prev_id, stage_block.id, ConnectionKind.SIGNAL)
        prev_id = stage_block.id

    return topo


def solve_cascaded_stages(
    stages: Sequence[CascadedStageSpec],
    target_downstream_pct: float = 10.0,
) -> CascadedStagesResult:
    """Solve Scenario 1: Friis T_comp and required Stage-1 gain for a target share.

    Computes T_comp = T1 + T2/G1 + T3/(G1*G2) + ... and solves for the new first-stage
    gain G1 so that all downstream stages together contribute `target_downstream_pct`%
    of T1.
    """
    if not stages:
        raise ValueError("At least one stage is required for cascaded analysis.")
    if not math.isfinite(target_downstream_pct) or target_downstream_pct <= 0.0:
        raise ValueError(
            f"target_downstream_pct must be > 0, got {target_downstream_pct}."
        )

    gains_lin: list[float] = []
    temps: list[float] = []
    for idx, s in enumerate(stages, start=1):
        if not math.isfinite(s.gain_db):
            raise ValueError(f"Stage {idx} gain_db must be finite, got {s.gain_db}.")
        if not math.isfinite(s.noise_temp_k) or s.noise_temp_k < 0.0:
            raise ValueError(
                f"Stage {idx} noise_temp_k must be >= 0 K, got {s.noise_temp_k}."
            )
        gains_lin.append(db_to_linear(s.gain_db))
        temps.append(float(s.noise_temp_k))

    t_comp_k, f_comp_linear, nf_comp_db = calculate_friis_chain(gains_lin, temps)

    stage_contributions_k: list[float] = []
    cum_g = 1.0
    for g, te in zip(gains_lin, temps):
        stage_contributions_k.append(te / cum_g)
        cum_g *= g

    downstream_contribution_k = sum(stage_contributions_k[1:])
    t1 = temps[0]
    downstream_share_of_first_pct = (
        100.0 * downstream_contribution_k / t1 if t1 > 0.0 else 0.0
    )

    steps: list[str] = [
        L(
            "Step 1 — Convert stage gains from dB to linear ratios:",
            "Βήμα 1 — Μετατροπή κερδών βαθμίδων από dB σε γραμμική αναλογία:",
        ),
    ]
    for idx, (s, g) in enumerate(zip(stages, gains_lin), start=1):
        steps.append(
            L(
                f"  Stage {idx} ({s.name}): G{idx} = 10^({s.gain_db:g}/10) = {g:.4g}, T{idx} = {s.noise_temp_k:g} K",
                f"  Βαθμίδα {idx} ({s.name}): G{idx} = 10^({s.gain_db:g}/10) = {g:.4g}, T{idx} = {s.noise_temp_k:g} K",
            )
        )

    terms = [f"{stage_contributions_k[0]:.4g}"]
    cum = 1.0
    for idx in range(1, len(stages)):
        cum *= gains_lin[idx - 1]
        terms.append(f"{temps[idx]:g}/{cum:.4g} ({stage_contributions_k[idx]:.4g})")
    steps.append(
        L(
            f"Step 2 — Composite noise temperature: T_comp = {' + '.join(terms)} = {t_comp_k:.2f} K",
            f"Βήμα 2 — Σύνθετη θερμοκρασία θορύβου: T_comp = {' + '.join(terms)} = {t_comp_k:.2f} K",
        )
    )
    steps.append(
        L(
            f"  Composite Noise Factor: F_comp = 1 + {t_comp_k:.2f}/{T0_KELVIN:g} = {f_comp_linear:.4g} ({nf_comp_db:.2f} dB)",
            f"  Συντελεστής Θορύβου: F_comp = 1 + {t_comp_k:.2f}/{T0_KELVIN:g} = {f_comp_linear:.4g} ({nf_comp_db:.2f} dB)",
        )
    )

    required_g1_linear: Optional[float] = None
    required_g1_db: Optional[float] = None
    new_t_comp_k: Optional[float] = None

    if len(stages) >= 2:
        # Factor out 1/G1 from all downstream stages: T_downstream = T_rest / G1
        # Apla travwntas to 1/G1 eksw, oloi oi epomenoi oroi symptyssontai se enan monadiko T_rest,
        # opote i lysi gia to G1 einai kleisti morfi: G1 = T_rest / (p * T1).
        t_rest, _, _ = calculate_friis_chain(gains_lin[1:], temps[1:])
        p = target_downstream_pct / 100.0
        if t1 > 0.0 and t_rest > 0.0:
            target_downstream_k = p * t1
            required_g1_linear = t_rest / target_downstream_k
            required_g1_db = linear_to_db(required_g1_linear)
            new_t_comp_k = t1 + target_downstream_k
            steps.append(
                L(
                    f"Step 3 — Downstream numerator referred to Stage 1 output: T_rest = {t_rest:.2f} K",
                    f"Βήμα 3 — Αριθμητής επόμενων βαθμίδων στην έξοδο της Βαθμίδας 1: T_rest = {t_rest:.2f} K",
                )
            )
            steps.append(
                L(
                    f"Step 4 — Require T_rest / G1 = {target_downstream_pct:g}% * {t1:g} K = {target_downstream_k:.2f} K",
                    f"Βήμα 4 — Απαίτηση T_rest / G1 = {target_downstream_pct:g}% * {t1:g} K = {target_downstream_k:.2f} K",
                )
            )
            steps.append(
                L(
                    f"  Required Stage-1 gain: G1 = {t_rest:.2f} / {target_downstream_k:.2f} = {required_g1_linear:.4g} ({required_g1_db:.2f} dB)",
                    f"  Απαιτούμενο κέρδος Βαθμίδας 1: G1 = {t_rest:.2f} / {target_downstream_k:.2f} = {required_g1_linear:.4g} ({required_g1_db:.2f} dB)",
                )
            )
            steps.append(
                L(
                    f"  Resulting composite noise temperature: T_comp(new) = {new_t_comp_k:.2f} K",
                    f"  Νέα σύνθετη θερμοκρασία θορύβου: T_comp(new) = {new_t_comp_k:.2f} K",
                )
            )
        elif t_rest == 0.0:
            new_t_comp_k = t1
            steps.append(
                L(
                    "Step 3 — Downstream stages are noiseless (T_rest = 0 K); Stage-1 gain does not affect T_comp.",
                    "Βήμα 3 — Οι επόμενες βαθμίδες είναι αθόρυβες (T_rest = 0 K)· το κέρδος G1 δεν επηρεάζει τη T_comp.",
                )
            )
        else:
            steps.append(
                L(
                    "Step 3 — Stage 1 is noiseless (T1 = 0 K); a percentage of T1 cannot constrain downstream noise.",
                    "Βήμα 3 — Η Βαθμίδα 1 είναι αθόρυβη (T1 = 0 K)· ποσοστό της T1 δεν μπορεί να περιορίσει τον θόρυβο.",
                )
            )

    return CascadedStagesResult(
        stages=list(stages),
        t_comp_k=t_comp_k,
        f_comp_linear=f_comp_linear,
        nf_comp_db=nf_comp_db,
        stage_contributions_k=stage_contributions_k,
        downstream_contribution_k=downstream_contribution_k,
        downstream_share_of_first_pct=downstream_share_of_first_pct,
        target_downstream_pct=float(target_downstream_pct),
        required_g1_linear=required_g1_linear,
        required_g1_db=required_g1_db,
        new_t_comp_k=new_t_comp_k,
        steps=steps,
    )


@dataclass(frozen=True)
class PreampComparisonResult:
    """Results for Scenario 2: comparing LNA before line, without LNA, and after line."""

    with_lna_before_line: ChainAnalysisResult
    without_lna: ChainAnalysisResult
    with_lna_after_line: ChainAnalysisResult
    delta_nf_with_vs_without_db: float
    delta_tsys_with_vs_without_k: float
    delta_snr_with_vs_without_db: float
    delta_tsys_before_vs_after_line_k: float
    steps: list[str]


def build_preamp_lossy_line_topology(
    *,
    lna_gain_db: float = 20.0,
    lna_nf_db: float = 6.0,
    line_loss_db: float = 3.0,
    line_phys_temp_k: float = T0_KELVIN,
    rx_gain_db: float = 60.0,
    rx_nf_db: float = 16.0,
    antenna_temp_k: float = T0_KELVIN,
    antenna_gain_dbi: float = 40.0,
    signal_power_dbw: float = -120.0,
    rf_freq_hz: float = 12.0e9,
    bandwidth_hz: float = 36.0e6,
    lna_placement: Literal["before_line", "after_line", "none"] = "before_line",
    name: Optional[str] = None,
) -> ReceiverTopology:
    """Build a topology for Scenario 2 with LNA before line, after line, or removed."""
    title_map = {
        "before_line": "Preamp (LNA) + Lossy Line + Receiver",
        "after_line": "Lossy Line + LNA + Receiver",
        "none": "Lossy Line + Receiver (No LNA)",
    }
    topo = ReceiverTopology(
        name=name or title_map[lna_placement],
        description="Preamplifier (LNA) and lossy transmission line comparison topology.",
    )
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=antenna_temp_k,
        gain_dbi=antenna_gain_dbi,
        signal_power_dbw=signal_power_dbw,
        rf_freq_hz=rf_freq_hz,
        bandwidth_hz=bandwidth_hz,
    )
    lna = LNABlock(
        id="lna",
        name="Preamplifier (LNA)",
        position=(340.0 if lna_placement == "before_line" else 600.0, 200.0),
        gain_db=lna_gain_db,
        noise_figure_db=lna_nf_db,
        noise_input_mode=NoiseInputMode.NF_DB,
    )
    line = CableBlock(
        id="line",
        name="Lossy Line",
        position=(600.0 if lna_placement == "before_line" else 340.0, 200.0),
        loss_db=line_loss_db,
        physical_temp_k=line_phys_temp_k,
    )
    rx = IFAmplifierBlock(
        id="rx",
        name="Amplifier / Rx",
        position=(600.0 if lna_placement == "none" else 860.0, 200.0),
        gain_db=rx_gain_db,
        noise_figure_db=rx_nf_db,
        noise_input_mode=NoiseInputMode.NF_DB,
    )

    topo.add_block(ant)
    if lna_placement == "before_line":
        chain = [ant, lna, line, rx]
    elif lna_placement == "after_line":
        chain = [ant, line, lna, rx]
    elif lna_placement == "none":
        chain = [ant, line, rx]
    else:
        raise ValueError(f"Unsupported lna_placement: {lna_placement!r}")

    for blk in chain[1:]:
        topo.add_block(blk)
    for src, dst in zip(chain[:-1], chain[1:]):
        topo.connect(src.id, dst.id, ConnectionKind.SIGNAL)

    return topo


def solve_preamp_lossy_line(
    *,
    lna_gain_db: float = 20.0,
    lna_nf_db: float = 6.0,
    line_loss_db: float = 3.0,
    line_phys_temp_k: float = T0_KELVIN,
    rx_gain_db: float = 60.0,
    rx_nf_db: float = 16.0,
    antenna_temp_k: float = T0_KELVIN,
    antenna_gain_dbi: float = 40.0,
    signal_power_dbw: float = -120.0,
    rf_freq_hz: float = 12.0e9,
    bandwidth_hz: float = 36.0e6,
) -> PreampComparisonResult:
    """Solve Scenario 2: LNA + lossy line + receiver comparison across placements."""
    common = dict(
        lna_gain_db=lna_gain_db,
        lna_nf_db=lna_nf_db,
        line_loss_db=line_loss_db,
        line_phys_temp_k=line_phys_temp_k,
        rx_gain_db=rx_gain_db,
        rx_nf_db=rx_nf_db,
        antenna_temp_k=antenna_temp_k,
        antenna_gain_dbi=antenna_gain_dbi,
        signal_power_dbw=signal_power_dbw,
        rf_freq_hz=rf_freq_hz,
        bandwidth_hz=bandwidth_hz,
    )

    # Trexoume tis 3 topologies me compute_lna_comparison=False gia na min epanalavontai perittes anadromes.
    res_before = analyze_topology(
        build_preamp_lossy_line_topology(lna_placement="before_line", **common),
        compute_lna_comparison=False,
    )
    res_none = analyze_topology(
        build_preamp_lossy_line_topology(lna_placement="none", **common),
        compute_lna_comparison=False,
    )
    res_after = analyze_topology(
        build_preamp_lossy_line_topology(lna_placement="after_line", **common),
        compute_lna_comparison=False,
    )

    delta_nf = res_before.nf_comp_db - res_none.nf_comp_db
    delta_tsys = res_before.t_sys_k - res_none.t_sys_k
    delta_snr = (
        0.0
        if (math.isinf(res_before.snr_out_db) and math.isinf(res_none.snr_out_db))
        else res_before.snr_out_db - res_none.snr_out_db
    )
    delta_tsys_placement = res_before.t_sys_k - res_after.t_sys_k
    # Arnitiko delta deixnei poso Kelvin kerdizoume bazontas ton LNA PRIN ti grammi apwleiwn (kanonas Friis).

    steps = [
        L(
            "Step 1 — With Preamplifier (LNA -> Lossy Line -> Amplifier):",
            "Βήμα 1 — Με Προενισχυτή (LNA -> Γραμμή Απωλειών -> Δέκτης):",
        ),
        f"  F_comp = {res_before.f_comp_linear:.3f} ({res_before.nf_comp_db:.2f} dB), "
        f"T_comp = {res_before.t_comp_k:.2f} K, T_sys = {res_before.t_sys_k:.2f} K, "
        f"SNR_out = {res_before.snr_out_db:.2f} dB",
        L(
            "Step 2 — Preamplifier Removed (Lossy Line -> Amplifier):",
            "Βήμα 2 — Χωρίς Προενισχυτή (Γραμμή Απωλειών -> Δέκτης):",
        ),
        f"  F_comp = {res_none.f_comp_linear:.3f} ({res_none.nf_comp_db:.2f} dB), "
        f"T_comp = {res_none.t_comp_k:.2f} K, T_sys = {res_none.t_sys_k:.2f} K, "
        f"SNR_out = {res_none.snr_out_db:.2f} dB",
        L(
            "Step 3 — Misplaced Preamplifier After Line (Lossy Line -> LNA -> Amplifier):",
            "Βήμα 3 — Εσφαλμένος Προενισχυτής Μετά τη Γραμμή (Γραμμή -> LNA -> Δέκτης):",
        ),
        f"  F_comp = {res_after.f_comp_linear:.3f} ({res_after.nf_comp_db:.2f} dB), "
        f"T_comp = {res_after.t_comp_k:.2f} K, T_sys = {res_after.t_sys_k:.2f} K, "
        f"SNR_out = {res_after.snr_out_db:.2f} dB",
        L(
            f"Step 4 — Summary: Removing LNA degrades F_comp by {-delta_nf:.2f} dB "
            f"and drops SNR_out by {delta_snr:.2f} dB; placing LNA before the line saves "
            f"{-delta_tsys_placement:.2f} K compared to placing it after the line.",
            f"Βήμα 4 — Σύνοψη: Η αφαίρεση του LNA υποβαθμίζει το F_comp κατά {-delta_nf:.2f} dB "
            f"και μειώνει το SNR_out κατά {delta_snr:.2f} dB· η τοποθέτηση πριν τη γραμμή εξοικονομεί "
            f"{-delta_tsys_placement:.2f} K σε σχέση με τη θέση μετά τη γραμμή.",
        ),
    ]

    return PreampComparisonResult(
        with_lna_before_line=res_before,
        without_lna=res_none,
        with_lna_after_line=res_after,
        delta_nf_with_vs_without_db=delta_nf,
        delta_tsys_with_vs_without_k=delta_tsys,
        delta_snr_with_vs_without_db=delta_snr,
        delta_tsys_before_vs_after_line_k=delta_tsys_placement,
        steps=steps,
    )


@dataclass(frozen=True)
class LNASizingResult:
    """Results for Scenario 3: SNR_out and inverse LNA gain sizing."""

    baseline: ChainAnalysisResult
    lna_nf_db: float
    lna_temp_k: float
    target_delta_snr_db: float
    target_snr_out_db: float
    max_achievable_delta_snr_db: float
    max_achievable_snr_out_db: float
    is_feasible: bool
    infeasibility_reason: Optional[str]
    max_allowed_lna_nf_db: Optional[float]
    required_lna_gain_linear: Optional[float]
    required_lna_gain_db: Optional[float]
    target_tsys_k: float
    target_tcomp_k: float
    target_fcomp_linear: Optional[float]
    target_nf_comp_db: Optional[float]
    with_lna_analysis: Optional[ChainAnalysisResult]
    steps: list[str]


def build_lna_sizing_topology(
    *,
    antenna_temp_k: float = 150.0,
    signal_power_w: float = 1.0e-11,
    bandwidth_hz: float = 10.0e6,
    line_loss_db: float = 4.0,
    line_phys_temp_k: float = T0_KELVIN,
    rx_gain_db: float = 10.0,
    rx_nf_db: float = 16.0,
    lna_gain_db: Optional[float] = None,
    lna_nf_db: float = 2.0,
    antenna_gain_dbi: float = 40.0,
    rf_freq_hz: float = 12.0e9,
    name: Optional[str] = None,
) -> ReceiverTopology:
    """Build topology for Scenario 3 (baseline without LNA, or solved with LNA)."""
    default_name = (
        f"LNA Sizing Solved (G_LNA={lna_gain_db:.2f} dB)"
        if lna_gain_db is not None
        else "LNA Sizing Baseline (No LNA)"
    )
    topo = ReceiverTopology(
        name=name or default_name,
        description="Antenna + optional LNA + lossy feed line + receiver chain.",
    )
    ant = RxAntennaBlock(
        id="ant",
        name="Rx Antenna",
        position=(80.0, 200.0),
        noise_temp_k=antenna_temp_k,
        gain_dbi=antenna_gain_dbi,
        signal_power_dbw=watts_to_dbw(signal_power_w),
        rf_freq_hz=rf_freq_hz,
        bandwidth_hz=bandwidth_hz,
    )
    topo.add_block(ant)

    prev_id = ant.id
    x_pos = 340.0
    if lna_gain_db is not None:
        lna = LNABlock(
            id="lna",
            name="LNA",
            position=(x_pos, 200.0),
            gain_db=lna_gain_db,
            noise_figure_db=lna_nf_db,
            noise_input_mode=NoiseInputMode.NF_DB,
        )
        topo.add_block(lna)
        topo.connect(prev_id, lna.id, ConnectionKind.SIGNAL)
        prev_id = lna.id
        x_pos += 260.0

    line = CableBlock(
        id="line",
        name="Lossy Feed Line",
        position=(x_pos, 200.0),
        loss_db=line_loss_db,
        physical_temp_k=line_phys_temp_k,
    )
    rx = IFAmplifierBlock(
        id="rx",
        name="Receiver",
        position=(x_pos + 260.0, 200.0),
        gain_db=rx_gain_db,
        noise_figure_db=rx_nf_db,
        noise_input_mode=NoiseInputMode.NF_DB,
    )
    topo.add_block(line)
    topo.add_block(rx)
    topo.connect(prev_id, line.id, ConnectionKind.SIGNAL)
    topo.connect(line.id, rx.id, ConnectionKind.SIGNAL)
    return topo


def solve_lna_gain_sizing(
    *,
    antenna_temp_k: float = 150.0,
    signal_power_w: float = 1.0e-11,
    bandwidth_hz: float = 10.0e6,
    line_loss_db: float = 4.0,
    line_phys_temp_k: float = T0_KELVIN,
    rx_gain_db: float = 10.0,
    rx_nf_db: float = 16.0,
    lna_nf_db: float = 2.0,
    target_delta_snr_db: float = 5.0,
    antenna_gain_dbi: float = 40.0,
    rf_freq_hz: float = 12.0e9,
) -> LNASizingResult:
    """Solve Scenario 3: baseline SNR_out and inverse LNA gain for target improvement.

    With baseline composite temperature T_comp0 = (L - 1)*T_phys + L*T_rx and
    T_sys0 = TA + T_comp0, inserting an LNA (Te_lna, G_lna) before the line gives:
        T_sys_new = TA + Te_lna + T_comp0 / G_lna.
    Solving for G_lna to achieve SNR_out(new) = SNR_out0 + target_delta_snr_db:
        T_sys_target = T_sys0 / 10^(target_delta_snr_db / 10)
        G_lna = T_comp0 / (T_sys_target - (TA + Te_lna)).
    """
    if not math.isfinite(antenna_temp_k) or antenna_temp_k < 0.0:
        raise ValueError(f"antenna_temp_k must be >= 0 K, got {antenna_temp_k}.")
    if not math.isfinite(signal_power_w) or signal_power_w <= 0.0:
        raise ValueError(f"signal_power_w must be > 0 W, got {signal_power_w}.")
    if not math.isfinite(bandwidth_hz) or bandwidth_hz <= 0.0:
        raise ValueError(f"bandwidth_hz must be > 0 Hz, got {bandwidth_hz}.")
    if not math.isfinite(line_loss_db) or line_loss_db < 0.0:
        raise ValueError(f"line_loss_db must be >= 0 dB, got {line_loss_db}.")
    if not math.isfinite(line_phys_temp_k) or line_phys_temp_k < 0.0:
        raise ValueError(f"line_phys_temp_k must be >= 0 K, got {line_phys_temp_k}.")
    if not math.isfinite(rx_gain_db):
        raise ValueError(f"rx_gain_db must be finite, got {rx_gain_db}.")
    if not math.isfinite(rx_nf_db) or rx_nf_db < 0.0:
        raise ValueError(f"rx_nf_db must be >= 0 dB, got {rx_nf_db}.")
    if not math.isfinite(lna_nf_db) or lna_nf_db < 0.0:
        raise ValueError(f"lna_nf_db must be >= 0 dB, got {lna_nf_db}.")
    if not math.isfinite(target_delta_snr_db) or target_delta_snr_db <= 0.0:
        raise ValueError(
            f"target_delta_snr_db must be > 0 dB, got {target_delta_snr_db}."
        )

    baseline_topo = build_lna_sizing_topology(
        antenna_temp_k=antenna_temp_k,
        signal_power_w=signal_power_w,
        bandwidth_hz=bandwidth_hz,
        line_loss_db=line_loss_db,
        line_phys_temp_k=line_phys_temp_k,
        rx_gain_db=rx_gain_db,
        rx_nf_db=rx_nf_db,
        lna_gain_db=None,
        antenna_gain_dbi=antenna_gain_dbi,
        rf_freq_hz=rf_freq_hz,
    )
    baseline = analyze_topology(baseline_topo, compute_lna_comparison=False)

    lna_temp_k = nf_db_to_temp(lna_nf_db)
    t_comp0 = baseline.t_comp_k
    t_sys0 = baseline.t_sys_k
    # Fysiko katwfli: kathws G_LNA -> +inf, o oros T_comp0/G_LNA midenizetai alla menei panta to TA + Te_LNA.
    t_sys_min = antenna_temp_k + lna_temp_k

    if t_sys0 <= 0.0:
        if t_sys_min <= 0.0:
            max_achievable_delta_snr_db = 0.0
            max_achievable_snr_out_db = math.inf
        else:
            max_achievable_delta_snr_db = -math.inf
            max_achievable_snr_out_db = linear_to_db(
                signal_power_w / (K_BOLTZMANN * t_sys_min * bandwidth_hz)
            )
    elif t_sys_min > 0.0:
        max_achievable_delta_snr_db = 10.0 * math.log10(t_sys0 / t_sys_min)
        max_achievable_snr_out_db = baseline.snr_out_db + max_achievable_delta_snr_db
    else:
        max_achievable_delta_snr_db = math.inf
        max_achievable_snr_out_db = math.inf

    target_snr_out_db = baseline.snr_out_db + target_delta_snr_db
    target_tsys_k = t_sys0 / db_to_linear(target_delta_snr_db)
    target_tcomp_k = target_tsys_k - antenna_temp_k

    target_fcomp_linear: Optional[float] = None
    target_nf_comp_db: Optional[float] = None
    if target_tcomp_k >= 0.0:
        target_fcomp_linear = temp_to_factor(target_tcomp_k)
        target_nf_comp_db = temp_to_nf_db(target_tcomp_k)

    target_str = _fmt_db(target_delta_snr_db, signed=True)
    ceil_str = _fmt_db(max_achievable_delta_snr_db, signed=True)

    steps = [
        L(
            "Step 1 — Baseline (Lossy Line + Receiver without LNA):",
            "Βήμα 1 — Αφετηρία (Γραμμή Απωλειών + Δέκτης χωρίς LNA):",
        ),
        f"  F_comp0 = {baseline.f_comp_linear:.3f} ({baseline.nf_comp_db:.2f} dB), "
        f"T_comp0 = {t_comp0:.2f} K, T_sys0 = {t_sys0:.2f} K",
        f"  SNR_out0 = {_fmt_db(baseline.snr_out_db)}",
        L(
            f"Step 2 — Target performance ({target_str} -> {_fmt_db(target_snr_out_db)}):",
            f"Βήμα 2 — Επίδοση Στόχος ({target_str} -> {_fmt_db(target_snr_out_db)}):",
        ),
        f"  Required T_sys(target) = {target_tsys_k:.2f} K, "
        f"T_comp(target) = {target_tcomp_k:.2f} K",
    ]
    if target_fcomp_linear is not None and target_nf_comp_db is not None:
        steps.append(
            L(
                f"  Required F_comp(target) = {target_fcomp_linear:.3f} ({target_nf_comp_db:.2f} dB)",
                f"  Απαιτούμενο F_comp(target) = {target_fcomp_linear:.3f} ({target_nf_comp_db:.2f} dB)",
            )
        )

    # Einai efikto mono an o paranomastis (T_sys_target - T_sys_min) einai aystira thetikos gia peperasmeno G_LNA.
    is_feasible = target_tsys_k > t_sys_min
    infeasibility_reason: Optional[str] = None
    max_allowed_lna_nf_db: Optional[float] = None
    required_lna_gain_linear: Optional[float] = None
    required_lna_gain_db: Optional[float] = None
    with_lna_analysis: Optional[ChainAnalysisResult] = None

    if is_feasible:
        required_lna_gain_linear = t_comp0 / (target_tsys_k - t_sys_min)
        required_lna_gain_db = linear_to_db(required_lna_gain_linear)

        solved_topo = build_lna_sizing_topology(
            antenna_temp_k=antenna_temp_k,
            signal_power_w=signal_power_w,
            bandwidth_hz=bandwidth_hz,
            line_loss_db=line_loss_db,
            line_phys_temp_k=line_phys_temp_k,
            rx_gain_db=rx_gain_db,
            rx_nf_db=rx_nf_db,
            lna_gain_db=required_lna_gain_db,
            lna_nf_db=lna_nf_db,
            antenna_gain_dbi=antenna_gain_dbi,
            rf_freq_hz=rf_freq_hz,
        )
        with_lna_analysis = analyze_topology(solved_topo, compute_lna_comparison=True)

        steps.append(
            L(
                f"Step 3 — Solve Friis for LNA gain (NF_LNA = {lna_nf_db:.2f} dB -> Te_LNA = {lna_temp_k:.2f} K):",
                f"Βήμα 3 — Επίλυση Friis για κέρδος LNA (NF_LNA = {lna_nf_db:.2f} dB -> Te_LNA = {lna_temp_k:.2f} K):",
            )
        )
        steps.append(
            f"  G_LNA = {t_comp0:.2f} / ({target_tsys_k:.2f} - {t_sys_min:.2f}) = "
            f"{required_lna_gain_linear:.4g} ({required_lna_gain_db:.2f} dB)"
        )
        steps.append(
            L(
                f"Step 4 — Verification with LNA: T_sys = {with_lna_analysis.t_sys_k:.2f} K, "
                f"SNR_out = {_fmt_db(with_lna_analysis.snr_out_db)} "
                f"(ceiling as G_LNA -> inf is {ceil_str})",
                f"Βήμα 4 — Επαλήθευση με LNA: T_sys = {with_lna_analysis.t_sys_k:.2f} K, "
                f"SNR_out = {_fmt_db(with_lna_analysis.snr_out_db)} "
                f"(ανώτατο όριο για G_LNA -> άπειρο: {ceil_str})",
            )
        )
    elif t_sys0 <= 0.0:
        max_allowed_lna_nf_db = None
        infeasibility_reason = L(
            f"Baseline chain is already ideal/noiseless (T_sys0 = 0.00 K, SNR_out0 = +∞ dB); "
            f"a finite target improvement of {target_str} is undefined.",
            f"Η αρχική αλυσίδα είναι ήδη ιδανικά αθόρυβη (T_sys0 = 0.00 K, SNR_out0 = +∞ dB)· "
            f"δεν ορίζεται πεπερασμένος στόχος βελτίωσης {target_str}.",
        )
        if t_sys_min > 0.0:
            infeasibility_reason += L(
                f" Adding an LNA with NF_LNA = {lna_nf_db:.2f} dB (Te_LNA = {lna_temp_k:.2f} K) introduces noise above 0 K.",
                f" Η προσθήκη LNA με NF_LNA = {lna_nf_db:.2f} dB (Te_LNA = {lna_temp_k:.2f} K) εισάγει θόρυβο πάνω από 0 K.",
            )
        steps.append(
            L(
                f"Step 3 — Infeasible Target: {infeasibility_reason}",
                f"Βήμα 3 — Ανέφικτος Στόχος: {infeasibility_reason}",
            )
        )
    else:
        max_allowed_temp = target_tsys_k - antenna_temp_k
        if max_allowed_temp > 0.0:
            max_allowed_lna_nf_db = temp_to_nf_db(max_allowed_temp)
            nf_hint = L(
                f"To achieve {target_str} with finite gain, "
                f"LNA NF must be strictly below {max_allowed_lna_nf_db:.2f} dB.",
                f"Για επίτευξη {target_str} με πεπερασμένο κέρδος, "
                f"το NF του LNA πρέπει να είναι αυστηρά κάτω από {max_allowed_lna_nf_db:.2f} dB.",
            )
        else:
            nf_hint = L(
                f"Even an ideal noiseless LNA (0 dB NF) cannot achieve {target_str} "
                f"because target T_sys ({target_tsys_k:.2f} K) <= TA ({antenna_temp_k:.2f} K).",
                f"Ακόμη και ιδανικός αθόρυβος LNA (0 dB NF) δεν πετυχαίνει {target_str}, "
                f"διότι το T_sys(target) ({target_tsys_k:.2f} K) <= TA ({antenna_temp_k:.2f} K).",
            )

        reaches_or_exceeds = (
            target_delta_snr_db <= max_achievable_delta_snr_db
            or target_str == ceil_str
        )
        en_verb = "reaches/exceeds" if reaches_or_exceeds else "exceeds"
        el_verb = "φτάνει/υπερβαίνει" if reaches_or_exceeds else "υπερβαίνει"
        infeasibility_reason = L(
            f"Target improvement of {target_str} {en_verb} the physical ceiling "
            f"of {ceil_str} for NF_LNA = {lna_nf_db:.2f} dB "
            f"(T_sys_min = TA + Te_LNA = {t_sys_min:.2f} K >= T_sys_target = {target_tsys_k:.2f} K). ",
            f"Η επιθυμητή βελτίωση {target_str} {el_verb} το φυσικό όριο "
            f"{ceil_str} για NF_LNA = {lna_nf_db:.2f} dB "
            f"(T_sys_min = TA + Te_LNA = {t_sys_min:.2f} K >= T_sys_target = {target_tsys_k:.2f} K). ",
        ) + nf_hint
        steps.append(
            L(
                f"Step 3 — Infeasible Target: {infeasibility_reason}",
                f"Βήμα 3 — Ανέφικτος Στόχος: {infeasibility_reason}",
            )
        )

    return LNASizingResult(
        baseline=baseline,
        lna_nf_db=float(lna_nf_db),
        lna_temp_k=lna_temp_k,
        target_delta_snr_db=float(target_delta_snr_db),
        target_snr_out_db=target_snr_out_db,
        max_achievable_delta_snr_db=max_achievable_delta_snr_db,
        max_achievable_snr_out_db=max_achievable_snr_out_db,
        is_feasible=is_feasible,
        infeasibility_reason=infeasibility_reason,
        max_allowed_lna_nf_db=max_allowed_lna_nf_db,
        required_lna_gain_linear=required_lna_gain_linear,
        required_lna_gain_db=required_lna_gain_db,
        target_tsys_k=target_tsys_k,
        target_tcomp_k=target_tcomp_k,
        target_fcomp_linear=target_fcomp_linear,
        target_nf_comp_db=target_nf_comp_db,
        with_lna_analysis=with_lna_analysis,
        steps=steps,
    )


def sweep_lna_gain_vs_snr(
    *,
    antenna_temp_k: float = 150.0,
    signal_power_w: float = 1.0e-11,
    bandwidth_hz: float = 10.0e6,
    line_loss_db: float = 4.0,
    line_phys_temp_k: float = T0_KELVIN,
    rx_gain_db: float = 10.0,
    rx_nf_db: float = 16.0,
    lna_nf_db: float = 2.0,
    gain_db_values: Sequence[float] = (0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0),
) -> list[tuple[float, float, float, float]]:
    """Sweep LNA gain values and return (gain_db, t_sys_k, snr_out_db, delta_snr_db)."""
    for param_name, param_val in (
        ("antenna_temp_k", antenna_temp_k),
        ("signal_power_w", signal_power_w),
        ("bandwidth_hz", bandwidth_hz),
        ("line_loss_db", line_loss_db),
        ("line_phys_temp_k", line_phys_temp_k),
        ("rx_gain_db", rx_gain_db),
        ("rx_nf_db", rx_nf_db),
        ("lna_nf_db", lna_nf_db),
    ):
        if not math.isfinite(param_val):
            raise ValueError(f"{param_name} must be finite, got {param_val!r}.")
    if antenna_temp_k < 0.0 or signal_power_w <= 0.0 or bandwidth_hz <= 0.0:
        raise ValueError("Antenna temperature >= 0 K, signal_power_w > 0, and bandwidth_hz > 0 required.")

    # Grigoros analytikos sarwtis me calculate_friis_chain xwris kataskeyi neou ReceiverTopology se kathe simeio.
    l_line = db_to_linear(line_loss_db)
    te_line = attenuator_input_noise_temp(line_loss_db, line_phys_temp_k)
    g_line = 1.0 / l_line
    g_rx = db_to_linear(rx_gain_db)
    te_rx = nf_db_to_temp(rx_nf_db)
    te_lna = nf_db_to_temp(lna_nf_db)

    t_comp0, _, _ = calculate_friis_chain([g_line, g_rx], [te_line, te_rx])
    t_sys0 = antenna_temp_k + t_comp0
    if t_sys0 == 0.0:
        snr_out0_db = math.inf
    else:
        snr_out0_db = linear_to_db(signal_power_w / (K_BOLTZMANN * t_sys0 * bandwidth_hz))

    sweep: list[tuple[float, float, float, float]] = []
    for gain_db in gain_db_values:
        if not math.isfinite(gain_db):
            raise ValueError(f"gain_db must be finite, got {gain_db!r}.")
        g_lna = db_to_linear(gain_db)
        t_comp, _, _ = calculate_friis_chain(
            [g_lna, g_line, g_rx], [te_lna, te_line, te_rx]
        )
        t_sys_k = antenna_temp_k + t_comp
        if t_sys_k == 0.0:
            snr_out_db = math.inf
        else:
            snr_out_db = linear_to_db(
                signal_power_w / (K_BOLTZMANN * t_sys_k * bandwidth_hz)
            )
        if (
            math.isinf(snr_out_db)
            and math.isinf(snr_out0_db)
            and (snr_out_db > 0.0) == (snr_out0_db > 0.0)
        ):
            delta_snr_db = 0.0
        else:
            delta_snr_db = snr_out_db - snr_out0_db
        sweep.append((float(gain_db), t_sys_k, snr_out_db, delta_snr_db))

    return sweep


def sweep_rain_fade(
    topology: ReceiverTopology,
    rain_fade_db_values: Sequence[float] = (
        0.0,
        0.5,
        1.0,
        2.0,
        3.0,
        5.0,
        7.0,
        10.0,
        12.0,
        15.0,
    ),
) -> list[dict[str, float]]:
    """Sweep rain attenuation (dB) on a topology without mutating the original.

    Models the dual penalty of rain fade: signal attenuation (-A_rain) paired
    with sky noise elevation via ITU-R thermal emission at ``rain_temp_k``.
    """
    chain = topology.ordered_signal_chain(include_disabled=False)
    if not chain or not isinstance(chain[0], RxAntennaBlock):
        return []

    # Kanoume deepcopy gia na mi metallaxthei pote to zontano montelo tou xristi ston kamva.
    clone = copy.deepcopy(topology)
    ant = clone.ordered_signal_chain(include_disabled=False)[0]
    assert isinstance(ant, RxAntennaBlock)
    base_ta = float(ant.noise_temp_k)
    base_si_dbw = float(ant.signal_power_dbw)
    use_link_budget = bool(ant.link_budget_enabled)

    results: list[dict[str, float]] = []
    for raw_fade in rain_fade_db_values:
        fade_db = float(raw_fade)
        if not math.isfinite(fade_db) or fade_db < 0.0:
            raise ValueError(f"rain_fade_db must be finite and >= 0, got {raw_fade}.")

        try:
            if use_link_budget:
                # Sto mode link budget, allagi tou rain_fade_db energei automata kai sto Si kai sti TA (dipli zimia).
                ant.rain_fade_db = fade_db
            else:
                if not math.isfinite(base_ta) or not math.isfinite(base_si_dbw):
                    continue
                # Diplo kostos vroxis: thermiki ekpompi stin TA KAI exasthenisi -A_rain sto epithymito sima.
                ant.noise_temp_k = antenna_temp_with_rain(
                    base_ta, 0.0, fade_db, ant.rain_temp_k
                )
                ant.signal_power_dbw = base_si_dbw - fade_db

            res = analyze_topology(clone, compute_lna_comparison=True)
        except ValueError:
            continue

        comp = res.lna_comparison
        lb = res.link_budget
        results.append(
            {
                "rain_fade_db": fade_db,
                "t_a_k": res.antenna_temp_k,
                "t_sys_k": res.t_sys_k,
                "g_over_t_db_k": res.g_over_t_db_k,
                "snr_out_db": res.snr_out_db,
                "eb_n0_db": lb.eb_n0_db if lb is not None else math.nan,
                "link_margin_db": lb.link_margin_db if lb is not None else math.nan,
                "without_lna_tsys_k": comp.without_lna_t_sys_k if comp is not None else math.nan,
                "without_lna_snr_out_db": (
                    comp.without_lna_snr_out_db if comp is not None else math.nan
                ),
            }
        )
    return results


def sweep_lna_noise_linearity_tradeoff(
    topology: ReceiverTopology,
    gain_db_values: Optional[Sequence[float]] = None,
) -> list[dict[str, float]]:
    """Sweep front-end LNA/LNB gain to evaluate T_sys vs. IIP3/SFDR trade-off."""
    chain = topology.ordered_signal_chain(include_disabled=False)
    if not chain or not isinstance(chain[0], RxAntennaBlock):
        return []

    # Kanoume deepcopy gia na mi metallaxthei pote to zontano montelo tou xristi ston kamva.
    clone = copy.deepcopy(topology)
    clone_chain = clone.ordered_signal_chain(include_disabled=False)
    ant = clone_chain[0]
    target = next(
        (b for b in clone_chain[1:] if isinstance(b, (LNABlock, LNBBlock))), None
    )

    if target is None:
        # An leipei LNA/LNB, paremvaloume enan ypothetiko LNA meta tin keraia ston klono
        # gia na fanei to klasiko RF trade-off: pio psilo G_LNA -> kalytero T_sys alla xeirotero IIP3/SFDR.
        target = LNABlock(
            id="__sweep_tradeoff_lna__",
            name="Hypothetical LNA",
            gain_db=20.0,
            noise_figure_db=1.0,
            iip3_dbm=0.0,
            p1db_in_dbm=-10.0,
        )
        outgoing = [
            c
            for c in clone.connections
            if c.kind == ConnectionKind.SIGNAL and c.source_id == ant.id
        ]
        clone.add_block(target)
        if outgoing:
            orig_conn = outgoing[0]
            dst_id = orig_conn.target_id
            clone.disconnect(orig_conn.id)
            clone.connect(ant.id, target.id, ConnectionKind.SIGNAL)
            clone.connect(target.id, dst_id, ConnectionKind.SIGNAL)
        else:
            clone.connect(ant.id, target.id, ConnectionKind.SIGNAL)

    if gain_db_values is None:
        max_g = 40.0
        if math.isfinite(target.gain_db) and target.gain_db > 35.0:
            max_g = min(80.0, math.ceil((target.gain_db + 10.0) / 5.0) * 5.0)
        n_pts = int(round(max_g / 2.5)) + 1
        sweep_gains = [i * (max_g / max(1, n_pts - 1)) for i in range(n_pts)]
    else:
        sweep_gains = [float(g) for g in gain_db_values]

    results: list[dict[str, float]] = []
    for g_db in sweep_gains:
        target.gain_db = float(g_db)
        try:
            res = analyze_topology(clone, compute_lna_comparison=False)
        except ValueError:
            continue
        lin = res.linearity
        results.append(
            {
                "gain_db": float(g_db),
                "t_sys_k": res.t_sys_k,
                "nf_comp_db": res.nf_comp_db,
                "iip3_dbm": (
                    lin.iip3_dbm
                    if (lin is not None and lin.iip3_dbm is not None)
                    else math.nan
                ),
                "p1db_in_dbm": (
                    lin.p1db_in_dbm
                    if (lin is not None and lin.p1db_in_dbm is not None)
                    else math.nan
                ),
                "mds_dbm": lin.mds_dbm if lin is not None else math.nan,
                "sfdr_db": (
                    lin.sfdr_db
                    if (lin is not None and lin.sfdr_db is not None)
                    else math.nan
                ),
            }
        )
    return results
