"""Topology, connectivity, parametric, and RF placement sanity validator."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

from .calculator import analyze_topology
from .constants import format_frequency
from .models import (
    ActiveStageBlock,
    CableBlock,
    ConnectionKind,
    IFAmplifierBlock,
    LNABlock,
    LocalOscillatorBlock,
    MixerBlock,
    NoiseInputMode,
    ReceiverTopology,
    RxAntennaBlock,
)


class Severity(str, Enum):
    """Severity level of a topology validation diagnostic."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class DiagnosticIssue:
    """Single validation diagnostic attached to zero or more blocks."""

    code: str
    severity: Severity
    title: str
    message: str
    block_ids: tuple[str, ...] = ()
    blocks_simulation: bool = False


@dataclass(frozen=True)
class ValidationReport:
    """Aggregated validation results for a ReceiverTopology."""

    issues: list[DiagnosticIssue]

    @property
    def errors(self) -> list[DiagnosticIssue]:
        return [i for i in self.issues if i.severity == Severity.ERROR]

    @property
    def warnings(self) -> list[DiagnosticIssue]:
        return [i for i in self.issues if i.severity == Severity.WARNING]

    @property
    def infos(self) -> list[DiagnosticIssue]:
        return [i for i in self.issues if i.severity == Severity.INFO]

    @property
    def is_valid(self) -> bool:
        """True if no ERROR-level issues exist."""
        return len(self.errors) == 0

    @property
    def can_simulate(self) -> bool:
        """True if no issue prevents the numerical engine from evaluating the chain."""
        return not any(i.blocks_simulation for i in self.issues)


def _walk_reachable_signal(
    topology: ReceiverTopology, start_id: str
) -> tuple[set[str], list[tuple[str, str]]]:
    """Walk outgoing SIGNAL edges from start_id and detect any directed cycle."""
    outgoing: dict[str, list[str]] = {}
    for conn in topology.connections:
        if conn.kind == ConnectionKind.SIGNAL and (
            conn.source_id in topology.blocks and conn.target_id in topology.blocks
        ):
            outgoing.setdefault(conn.source_id, []).append(conn.target_id)

    visited: set[str] = set()
    cycle_edges: list[tuple[str, str]] = []
    current_id: str | None = start_id

    while current_id is not None:
        visited.add(current_id)
        next_id: str | None = None
        for tgt in outgoing.get(current_id, []):
            if tgt in visited:
                cycle_edges.append((current_id, tgt))
            elif next_id is None:
                next_id = tgt
        current_id = next_id

    return visited, cycle_edges


def validate_topology(topology: ReceiverTopology) -> ValidationReport:
    """Run structural, parametric, RF placement, overdrive, and frequency checks."""
    issues: list[DiagnosticIssue] = []

    if not topology.blocks:
        issues.append(
            DiagnosticIssue(
                code="EMPTY_TOPOLOGY",
                severity=Severity.ERROR,
                title="Empty Topology",
                message="Add an Rx Antenna and receiver stages to the canvas to begin.",
                blocks_simulation=True,
            )
        )
        return ValidationReport(issues=issues)

    # 1. Structural & Connectivity Checks
    enabled_antennas = [
        b for b in topology.get_antennas() if b.enabled
    ]
    if not enabled_antennas:
        issues.append(
            DiagnosticIssue(
                code="NO_ANTENNA",
                severity=Severity.ERROR,
                title="Missing Rx Antenna",
                message="An enabled Rx Antenna is required as the RF input source of the receiver chain.",
                blocks_simulation=True,
            )
        )
    elif len(enabled_antennas) > 1:
        issues.append(
            DiagnosticIssue(
                code="MULTIPLE_ANTENNAS",
                severity=Severity.ERROR,
                title="Multiple Enabled Rx Antennas",
                message=(
                    f"Found {len(enabled_antennas)} enabled Rx Antennas. "
                    "A single-chain cascode receiver expects exactly one active Rx Antenna."
                ),
                block_ids=tuple(a.id for a in enabled_antennas),
                blocks_simulation=True,
            )
        )

    # Check edge validity across existing blocks
    in_sig_count: dict[str, int] = {}
    out_sig_count: dict[str, int] = {}
    lo_to_mixer_sources: dict[str, list[LocalOscillatorBlock]] = {}

    for conn in topology.connections:
        src = topology.blocks.get(conn.source_id)
        dst = topology.blocks.get(conn.target_id)
        if src is None or dst is None:
            continue

        if conn.kind == ConnectionKind.SIGNAL:
            if isinstance(src, LocalOscillatorBlock) or isinstance(dst, LocalOscillatorBlock):
                lo_ids = tuple(
                    b.id for b in (src, dst) if isinstance(b, LocalOscillatorBlock)
                )
                issues.append(
                    DiagnosticIssue(
                        code="LO_IN_SIGNAL_PATH",
                        severity=Severity.ERROR,
                        title="Local Oscillator in Main Signal Path",
                        message=(
                            "Local Oscillators must connect to a Mixer's LO port via an LO link, "
                            "not inline along the main RF/IF signal path."
                        ),
                        block_ids=lo_ids,
                        blocks_simulation=True,
                    )
                )
            out_sig_count[src.id] = out_sig_count.get(src.id, 0) + 1
            in_sig_count[dst.id] = in_sig_count.get(dst.id, 0) + 1
        elif conn.kind == ConnectionKind.LO:
            if not isinstance(src, LocalOscillatorBlock) or not isinstance(dst, MixerBlock):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LO_CONNECTION",
                        severity=Severity.ERROR,
                        title="Invalid LO Connection",
                        message=(
                            f"LO connection from '{src.name}' to '{dst.name}' is invalid: "
                            "LO ports only connect a Local Oscillator to a Mixer."
                        ),
                        block_ids=(src.id, dst.id),
                        blocks_simulation=False,
                    )
                )
            else:
                if src.enabled and dst.enabled:
                    lo_to_mixer_sources.setdefault(dst.id, []).append(src)

    branch_ids = sorted(
        {
            bid
            for bid, cnt in list(out_sig_count.items()) + list(in_sig_count.items())
            if cnt > 1
        }
    )
    if branch_ids:
        issues.append(
            DiagnosticIssue(
                code="SIGNAL_BRANCHING",
                severity=Severity.ERROR,
                title="Signal Branching / Multiple Inputs",
                message=(
                    "A serial cascode chain allows at most one signal input and one signal "
                    "output per block. Remove parallel branches or extra incoming links."
                ),
                block_ids=tuple(branch_ids),
                blocks_simulation=False,
            )
        )

    active_chain = topology.ordered_signal_chain(include_disabled=False)
    active_chain_ids = {b.id for b in active_chain}

    if enabled_antennas:
        primary_ant = enabled_antennas[0]
        reachable_signal_ids, cycle_edges = _walk_reachable_signal(topology, primary_ant.id)
        if cycle_edges:
            involved = tuple(sorted({bid for edge in cycle_edges for bid in edge}))
            issues.append(
                DiagnosticIssue(
                    code="SIGNAL_CYCLE",
                    severity=Severity.ERROR,
                    title="Cycle in Signal Path",
                    message="The RF/IF signal path contains a feedback loop. Remove the cycle to form a serial cascode chain.",
                    block_ids=involved,
                    blocks_simulation=True,
                )
            )

        # Disconnected non-LO blocks (exclude secondary antennas already flagged above)
        extra_antenna_ids = {a.id for a in enabled_antennas[1:]}
        for block in topology.blocks.values():
            if not block.enabled:
                continue
            if isinstance(block, LocalOscillatorBlock):
                # Check if LO connects to any active Mixer in the signal chain
                feeds_active_mixer = any(
                    conn.kind == ConnectionKind.LO
                    and conn.source_id == block.id
                    and conn.target_id in active_chain_ids
                    and isinstance(topology.blocks.get(conn.target_id), MixerBlock)
                    for conn in topology.connections
                )
                if not feeds_active_mixer:
                    issues.append(
                        DiagnosticIssue(
                            code="DISCONNECTED_BLOCK",
                            severity=Severity.ERROR,
                            title="Unconnected Local Oscillator",
                            message=(
                                f"Local Oscillator '{block.name}' is not connected to an active Mixer in the signal path."
                            ),
                            block_ids=(block.id,),
                            blocks_simulation=False,
                        )
                    )
            else:
                if block.id not in reachable_signal_ids and block.id not in extra_antenna_ids:
                    issues.append(
                        DiagnosticIssue(
                            code="DISCONNECTED_BLOCK",
                            severity=Severity.ERROR,
                            title="Disconnected Block",
                            message=(
                                f"Block '{block.name}' is not connected to the main signal path from the Rx Antenna."
                            ),
                            block_ids=(block.id,),
                            blocks_simulation=False,
                        )
                    )

        if len(enabled_antennas) == 1 and len(active_chain) == 1:
            issues.append(
                DiagnosticIssue(
                    code="EMPTY_SIGNAL_PATH",
                    severity=Severity.WARNING,
                    title="No Downstream Receiver Stages",
                    message="Only the Rx Antenna is active. Connect RF/IF stages (LNA, Cable, Mixer, IF Amp) to model receiver noise.",
                    block_ids=(primary_ant.id,),
                    blocks_simulation=False,
                )
            )

    # 2. Mixer / LO Checks
    for block in active_chain:
        if isinstance(block, MixerBlock):
            attached_los = lo_to_mixer_sources.get(block.id, [])
            if len(attached_los) == 0:
                issues.append(
                    DiagnosticIssue(
                        code="MIXER_MISSING_LO",
                        severity=Severity.ERROR,
                        title="Mixer Missing Local Oscillator",
                        message=(
                            f"Mixer '{block.name}' has no connected Local Oscillator (LO). "
                            "Attach an LO block to determine IF and image frequencies."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )
            elif len(attached_los) > 1:
                issues.append(
                    DiagnosticIssue(
                        code="MIXER_MULTIPLE_LOS",
                        severity=Severity.ERROR,
                        title="Multiple LOs Connected to Mixer",
                        message=(
                            f"Mixer '{block.name}' has {len(attached_los)} enabled Local Oscillators attached. "
                            "Keep exactly one LO per Mixer."
                        ),
                        block_ids=(block.id,) + tuple(lo.id for lo in attached_los),
                        blocks_simulation=False,
                    )
                )

    # 3. Parametric / Non-Physical Value Checks
    for block in topology.blocks.values():
        if not block.enabled:
            continue

        if isinstance(block, RxAntennaBlock):
            if not math.isfinite(block.noise_temp_k) or block.noise_temp_k < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_ANTENNA_TEMP",
                        severity=Severity.ERROR,
                        title="Non-Physical Antenna Noise Temperature",
                        message=f"Antenna '{block.name}' noise temperature TA must be >= 0 K (got {block.noise_temp_k}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )
            elif block.noise_temp_k == 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="ZERO_ANTENNA_TEMP",
                        severity=Severity.WARNING,
                        title="Ideal Zero-Kelvin Antenna Temperature",
                        message=f"Antenna '{block.name}' has TA = 0 K; input SNR is infinite (ideal noiseless source).",
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )

            if not math.isfinite(block.bandwidth_hz) or block.bandwidth_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_BANDWIDTH",
                        severity=Severity.ERROR,
                        title="Invalid Receiver Bandwidth",
                        message=f"Antenna '{block.name}' noise bandwidth B must be > 0 Hz (got {block.bandwidth_hz}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

            if not math.isfinite(block.rf_freq_hz) or block.rf_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_RF_FREQUENCY",
                        severity=Severity.ERROR,
                        title="Invalid RF Carrier Frequency",
                        message=f"Antenna '{block.name}' RF frequency must be > 0 Hz (got {block.rf_freq_hz}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

            if not math.isfinite(block.antenna_loss_db) or block.antenna_loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_LOSS",
                        severity=Severity.ERROR,
                        title="Non-Physical Antenna Loss",
                        message=f"Antenna '{block.name}' internal loss L_A must be >= 0 dB (got {block.antenna_loss_db}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

            if not math.isfinite(block.antenna_phys_temp_k) or block.antenna_phys_temp_k < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_TEMP",
                        severity=Severity.ERROR,
                        title="Non-Physical Antenna Temperature",
                        message=f"Antenna '{block.name}' physical temperature must be >= 0 K (got {block.antenna_phys_temp_k}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

            if not math.isfinite(block.gain_dbi) or not math.isfinite(block.signal_power_dbw):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_ANTENNA_PARAM",
                        severity=Severity.ERROR,
                        title="Invalid Antenna Parameter",
                        message=f"Antenna '{block.name}' gain_dbi and signal_power_dbw must be finite numbers.",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

        elif isinstance(block, CableBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_CABLE_LOSS",
                        severity=Severity.ERROR,
                        title="Negative Passive Cable Loss",
                        message=f"Cable '{block.name}' loss must be >= 0 dB (passive lines cannot provide gain; got {block.loss_db} dB).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                blocks_sim = not math.isfinite(block.physical_temp_k) or block.physical_temp_k < 0.0
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_CABLE_TEMP",
                        severity=Severity.ERROR,
                        title="Non-Physical Cable Temperature",
                        message=f"Cable '{block.name}' physical temperature must be > 0 K (got {block.physical_temp_k} K).",
                        block_ids=(block.id,),
                        blocks_simulation=blocks_sim,
                    )
                )

        elif isinstance(block, ActiveStageBlock):
            if not math.isfinite(block.gain_db):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_GAIN",
                        severity=Severity.ERROR,
                        title="Invalid Stage Gain",
                        message=f"Stage '{block.name}' gain must be finite (got {block.gain_db} dB).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

            noise_bad = False
            if block.noise_input_mode == NoiseInputMode.TEMP_K:
                if block.noise_temp_k is None or not math.isfinite(block.noise_temp_k) or block.noise_temp_k < 0.0:
                    noise_bad = True
            else:
                if block.noise_figure_db is None or not math.isfinite(block.noise_figure_db) or block.noise_figure_db < 0.0:
                    noise_bad = True

            if noise_bad:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_NOISE",
                        severity=Severity.ERROR,
                        title="Non-Physical Noise Parameter",
                        message=f"Stage '{block.name}' must have NF >= 0 dB and Te >= 0 K.",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

        elif isinstance(block, LocalOscillatorBlock):
            if not math.isfinite(block.lo_freq_hz) or block.lo_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LO_FREQUENCY",
                        severity=Severity.ERROR,
                        title="Invalid LO Frequency",
                        message=f"Local Oscillator '{block.name}' frequency must be > 0 Hz (got {block.lo_freq_hz}).",
                        block_ids=(block.id,),
                        blocks_simulation=True,
                    )
                )

    # 4. RF Placement & Ordering Sanity Checks along active signal chain
    stages = active_chain[1:] if active_chain and isinstance(active_chain[0], RxAntennaBlock) else []
    seen_if = False
    seen_mixer = False
    seen_lossy_cable = False

    for idx, block in enumerate(stages):
        if isinstance(block, LNABlock):
            if seen_if:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_IF",
                        severity=Severity.ERROR,
                        title="Misplaced LNA After IF Stage",
                        message=(
                            f"LNA '{block.name}' is placed after an IF Amplifier stage. "
                            "Under Friis' formula, upstream losses and high IF/Mixer noise are no longer "
                            "suppressed by LNA gain—severely degrading composite Noise Figure—and the LNA "
                            "is exposed to frequency mismatch and risk of saturation / overdrive from "
                            "already-amplified IF signal levels."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )
            elif seen_mixer:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_MIXER",
                        severity=Severity.ERROR,
                        title="Misplaced LNA After Mixer",
                        message=(
                            f"LNA '{block.name}' is placed after a frequency Mixer stage. "
                            "Because the Mixer's conversion loss and noise temperature appear before LNA gain, "
                            "system Noise Figure F_comp degrades dramatically, and the RF LNA faces IF "
                            "frequency mismatch and potential overdrive if preceded by gain."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )
            elif seen_lossy_cable:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_LOSSY_LINE",
                        severity=Severity.WARNING,
                        title="LNA Placed After Lossy Cable",
                        message=(
                            f"LNA '{block.name}' is placed after a lossy transmission line. "
                            "A preceding feeder of loss L adds (L - 1)*T_phys noise and multiplies the LNA "
                            "noise contribution by L, degrading T_sys and G/T. Mount the LNA directly at the "
                            "antenna output when physically possible."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )

            # LNA specification sanity check
            lna_nf_bad = False
            try:
                lna_nf_bad = block.get_noise_figure_db() > 6.0
            except ValueError:
                pass
            if (math.isfinite(block.gain_db) and block.gain_db <= 0.0) or lna_nf_bad:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_SANITY_CHECK",
                        severity=Severity.WARNING,
                        title="Unusual LNA Specifications",
                        message=(
                            f"LNA '{block.name}' has gain <= 0 dB or NF > 6 dB, which defeats the purpose "
                            "of a Low Noise Amplifier."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )

        elif isinstance(block, CableBlock):
            if math.isfinite(block.loss_db) and block.loss_db > 0.0:
                seen_lossy_cable = True

        elif isinstance(block, MixerBlock):
            seen_mixer = True

        elif isinstance(block, IFAmplifierBlock):
            seen_if = True
            # Flag only when an IF Amplifier sits in the RF path before the first Mixer
            # while a downstream Mixer exists (allows IF1 Amp -> Mixer 2 in dual conversion).
            if not seen_mixer and any(isinstance(later, MixerBlock) for later in stages[idx + 1:]):
                issues.append(
                    DiagnosticIssue(
                        code="IF_AMP_BEFORE_MIXER",
                        severity=Severity.WARNING,
                        title="IF Amplifier Before Mixer",
                        message=(
                            f"IF Amplifier '{block.name}' precedes a frequency Mixer stage. "
                            "IF amplification normally follows downconversion to operate at intermediate frequency."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                    )
                )

    # 5. Overdrive & Frequency Conversion Checks (only if simulation can execute)
    if not any(i.blocks_simulation for i in issues):
        try:
            result = analyze_topology(topology, compute_lna_comparison=False)
        except ValueError:
            result = None

        if result is not None:
            for k in range(1, len(result.stages)):
                stage_metric = result.stages[k]
                prev_metric = result.stages[k - 1]
                block = active_chain[k]

                if (
                    isinstance(block, LNABlock)
                    and block.max_input_power_dbm is not None
                    and math.isfinite(block.max_input_power_dbm)
                ):
                    in_dbm = prev_metric.signal_power_dbm
                    if in_dbm > block.max_input_power_dbm:
                        issues.append(
                            DiagnosticIssue(
                                code="LNA_OVERDRIVE_RISK",
                                severity=Severity.ERROR,
                                title="LNA Input Overdrive / Saturation Risk",
                                message=(
                                    f"Signal power entering LNA '{block.name}' is {in_dbm:.2f} dBm, "
                                    f"exceeding its max input limit of {block.max_input_power_dbm:.2f} dBm. "
                                    "This risks nonlinear compression, intermodulation, and saturation."
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                            )
                        )

                if isinstance(block, MixerBlock) and stage_metric.lo_freq_hz is not None:
                    if stage_metric.output_freq_hz == 0.0:
                        issues.append(
                            DiagnosticIssue(
                                code="ZERO_IF_OUTPUT",
                                severity=Severity.WARNING,
                                title="Zero-IF / DC Mixer Output",
                                message=(
                                    f"Mixer '{block.name}' converts {format_frequency(stage_metric.input_freq_hz)} "
                                    f"with LO {format_frequency(stage_metric.lo_freq_hz)} directly to 0 Hz."
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                            )
                        )
                    elif stage_metric.output_freq_hz > stage_metric.input_freq_hz:
                        issues.append(
                            DiagnosticIssue(
                                code="UPCONVERSION_DETECTED",
                                severity=Severity.WARNING,
                                title="Upconversion in Receiver Chain",
                                message=(
                                    f"Mixer '{block.name}' increases frequency from "
                                    f"{format_frequency(stage_metric.input_freq_hz)} to "
                                    f"{format_frequency(stage_metric.output_freq_hz)} instead of downconverting."
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                            )
                        )

            if result.mixer_count > 2:
                issues.append(
                    DiagnosticIssue(
                        code="MULTI_CONVERSION_INFO",
                        severity=Severity.INFO,
                        title="Triple / Multi-Stage Conversion Chain",
                        message=(
                            f"Chain uses {result.mixer_count} mixers. Standard satellite receivers typically "
                            "use Single or Dual Downconversion."
                        ),
                        blocks_simulation=False,
                    )
                )

    return ValidationReport(issues=issues)
