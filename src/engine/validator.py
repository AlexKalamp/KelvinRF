"""Topology, connectivity, parametric, and RF placement sanity validator."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

from .calculator import StageMetrics, analyze_topology
from .constants import format_frequency, polarization_mismatch_loss_db
from .models import (
    ActiveStageBlock,
    BandPassFilterBlock,
    CableBlock,
    Connection,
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


class Severity(str, Enum):
    """Severity level of a topology validation diagnostic."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class DiagnosticIssue:
    """Single validation diagnostic attached to zero or more blocks and wires."""

    code: str
    severity: Severity
    title: str
    message: str
    block_ids: tuple[str, ...] = ()
    blocks_simulation: bool = False
    connection_ids: tuple[str, ...] = ()
    location: str = ""
    suggestion: str = ""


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


def _stage_loc(block: ReceiverBlock, active_chain: list[ReceiverBlock]) -> str:
    """Format a user-friendly stage location along the active signal chain."""
    for idx, blk in enumerate(active_chain):
        if blk.id == block.id:
            if idx == 0:
                return f"Stage #0: '{blk.name}' (RF Input)"
            prev_name = active_chain[idx - 1].name
            return f"Stage #{idx}: '{blk.name}' (after '{prev_name}')"
    return f"Block: '{block.name}'"


def _wire_loc(topology: ReceiverTopology, conn: Connection) -> str:
    """Format a user-friendly description of a connection wire."""
    src = topology.blocks.get(conn.source_id)
    dst = topology.blocks.get(conn.target_id)
    src_name = src.name if src is not None else conn.source_id
    dst_name = dst.name if dst is not None else conn.target_id
    prefix = "LO Wire" if conn.kind == ConnectionKind.LO else "Wire"
    return f"{prefix}: '{src_name}' → '{dst_name}'"


def _front_end_target_hint(stages: list[ReceiverBlock]) -> str:
    """Return Stage 8-aware front-end placement target hint."""
    if stages and isinstance(stages[0], DiplexerOMTBlock):
        return (
            f"immediately after Diplexer / OMT '{stages[0].name}' "
            "(before cables, mixers, and IF stages)"
        )
    return "directly after Rx Antenna (ahead of cables, mixers, and IF stages)"


def _suggest_downconv_lo_hz(in_freq_hz: float, bw_hz: float) -> tuple[float, float]:
    """Return a sensible (target_if_hz, suggested_lo_hz) pair for downconversion."""
    if not math.isfinite(in_freq_hz) or in_freq_hz <= 0.0:
        return 70.0e6, 1.0e9
    safe_bw = bw_hz if (math.isfinite(bw_hz) and bw_hz > 0.0) else 1.0e6
    min_safe_if = max(safe_bw * 0.6, 1.0)
    if in_freq_hz > 2.5e9 and 1.4e9 > min_safe_if:
        target_if = 1.4e9
    elif in_freq_hz > 200.0e6 and 70.0e6 > min_safe_if:
        target_if = 70.0e6
    else:
        candidate = max(safe_bw, 0.1 * in_freq_hz)
        if candidate >= in_freq_hz:
            candidate = max(min_safe_if, 0.25 * in_freq_hz)
        if candidate >= in_freq_hz:
            candidate = 0.25 * in_freq_hz
        target_if = candidate
    suggested_lo = max(in_freq_hz - target_if, 1.0)
    return target_if, suggested_lo


def _walk_reachable_signal(
    topology: ReceiverTopology, start_id: str
) -> tuple[set[str], list[tuple[str, str, str]]]:
    """Walk outgoing SIGNAL edges from start_id and detect any directed cycle.

    Returns (reachable_block_ids, cycle_edges) where each cycle edge is
    (connection_id, source_block_id, target_block_id).
    """
    outgoing: dict[str, list[tuple[str, str]]] = {}
    for conn in topology.connections:
        if conn.kind == ConnectionKind.SIGNAL and (
            conn.source_id in topology.blocks and conn.target_id in topology.blocks
        ):
            outgoing.setdefault(conn.source_id, []).append((conn.id, conn.target_id))

    visited: set[str] = set()
    cycle_edges: list[tuple[str, str, str]] = []
    current_id: str | None = start_id

    while current_id is not None:
        visited.add(current_id)
        next_id: str | None = None
        for conn_id, tgt in outgoing.get(current_id, []):
            if tgt in visited:
                cycle_edges.append((conn_id, current_id, tgt))
            elif next_id is None:
                next_id = tgt
        current_id = next_id

    return visited, cycle_edges


def _collect_disconnected_subchains(
    topology: ReceiverTopology,
    reachable_signal_ids: set[str],
    extra_antenna_ids: set[str],
) -> list[list[ReceiverBlock]]:
    """Partition unreached non-LO enabled blocks into SIGNAL-connected components."""
    unreached_by_id: dict[str, ReceiverBlock] = {
        block.id: block
        for block in topology.blocks.values()
        if block.enabled
        and not isinstance(block, LocalOscillatorBlock)
        and block.id not in reachable_signal_ids
        and block.id not in extra_antenna_ids
    }
    if not unreached_by_id:
        return []

    sub_out: dict[str, list[str]] = {}
    sub_in: dict[str, list[str]] = {}
    undir: dict[str, list[str]] = {bid: [] for bid in unreached_by_id}
    for conn in topology.connections:
        if (
            conn.kind == ConnectionKind.SIGNAL
            and conn.source_id in unreached_by_id
            and conn.target_id in unreached_by_id
        ):
            sub_out.setdefault(conn.source_id, []).append(conn.target_id)
            sub_in.setdefault(conn.target_id, []).append(conn.source_id)
            undir[conn.source_id].append(conn.target_id)
            undir[conn.target_id].append(conn.source_id)

    seen: set[str] = set()
    components: list[list[ReceiverBlock]] = []
    for start_bid in unreached_by_id:
        if start_bid in seen:
            continue
        queue = [start_bid]
        comp_ids: set[str] = set()
        while queue:
            cur = queue.pop(0)
            if cur in seen:
                continue
            seen.add(cur)
            comp_ids.add(cur)
            for nb in undir.get(cur, ()):
                if nb not in seen:
                    queue.append(nb)

        ordered_comp_ids = [bid for bid in unreached_by_id if bid in comp_ids]
        if len(ordered_comp_ids) == 1:
            components.append([unreached_by_id[ordered_comp_ids[0]]])
            continue

        heads = [bid for bid in ordered_comp_ids if not sub_in.get(bid)]
        head_id = heads[0] if heads else ordered_comp_ids[0]
        ordered_blocks: list[ReceiverBlock] = []
        walked: set[str] = set()
        cur_id: str | None = head_id
        while cur_id is not None and cur_id not in walked:
            walked.add(cur_id)
            ordered_blocks.append(unreached_by_id[cur_id])
            nxt = next((t for t in sub_out.get(cur_id, ()) if t not in walked), None)
            cur_id = nxt
        for bid in ordered_comp_ids:
            if bid not in walked:
                ordered_blocks.append(unreached_by_id[bid])
        components.append(ordered_blocks)

    return components


def _append_frequency_conversion_issues(
    issues: list[DiagnosticIssue],
    block: MixerBlock | LNBBlock,
    stage_metric: StageMetrics,
    active_chain: list[ReceiverBlock],
    bandwidth_hz: float,
) -> None:
    """Append Zero-IF, upconversion, and IF aliasing diagnostics for Mixer/LNB."""
    if stage_metric.lo_freq_hz is None:
        return
    is_lnb = isinstance(block, LNBBlock)
    dev_kind = "LNB" if is_lnb else "Mixer"
    lo_target = (
        f"LNB '{block.name}' internal LO"
        if is_lnb
        else f"the Local Oscillator connected to '{block.name}'"
    )
    loc = _stage_loc(block, active_chain)
    target_if, suggested_lo = _suggest_downconv_lo_hz(
        stage_metric.input_freq_hz, bandwidth_hz
    )

    if stage_metric.output_freq_hz == 0.0:
        issues.append(
            DiagnosticIssue(
                code="ZERO_IF_OUTPUT",
                severity=Severity.WARNING,
                title=f"Zero-IF / DC {dev_kind} Output",
                message=(
                    f"{dev_kind} '{block.name}' converts {format_frequency(stage_metric.input_freq_hz)} "
                    f"with LO {format_frequency(stage_metric.lo_freq_hz)} directly to 0 Hz."
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=(
                    f"Select {lo_target} in the Inspector and tune LO frequency away from "
                    f"{format_frequency(stage_metric.input_freq_hz)} (e.g., to "
                    f"{format_frequency(suggested_lo)} for an IF of {format_frequency(target_if)})."
                ),
            )
        )
    elif stage_metric.output_freq_hz > stage_metric.input_freq_hz:
        if block.sideband == MixerSideband.SUM:
            sugg = (
                f"Select '{block.name}' in the Inspector and switch Sideband from 'Sum' to "
                f"'Low-Side' or 'High-Side' difference, with {lo_target} near "
                f"{format_frequency(suggested_lo)} (target IF ≈ {format_frequency(target_if)})."
            )
        else:
            sugg = (
                f"Select {lo_target} in the Inspector and adjust LO frequency closer to "
                f"{format_frequency(stage_metric.input_freq_hz)} (e.g., to "
                f"{format_frequency(suggested_lo)} for an IF of {format_frequency(target_if)})."
            )
        issues.append(
            DiagnosticIssue(
                code="UPCONVERSION_DETECTED",
                severity=Severity.WARNING,
                title="Upconversion in Receiver Chain",
                message=(
                    f"{dev_kind} '{block.name}' increases frequency from "
                    f"{format_frequency(stage_metric.input_freq_hz)} to "
                    f"{format_frequency(stage_metric.output_freq_hz)} instead of downconverting."
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=sugg,
            )
        )
    elif 0.0 < stage_metric.output_freq_hz < (bandwidth_hz / 2.0):
        half_bw = bandwidth_hz / 2.0
        if target_if > half_bw and stage_metric.input_freq_hz > half_bw:
            sugg = (
                f"Adjust {lo_target} (e.g., to {format_frequency(suggested_lo)} for IF ≈ "
                f"{format_frequency(target_if)}) or narrow receiver/BPF bandwidth so f_IF > "
                f"{format_frequency(half_bw)}."
            )
        else:
            sugg = (
                f"Reduce receiver/BPF noise bandwidth B below "
                f"{format_frequency(2.0 * stage_metric.output_freq_hz)} or raise RF frequency "
                "so f_IF > B/2."
            )
        issues.append(
            DiagnosticIssue(
                code="IF_ALIASING_RISK",
                severity=Severity.WARNING,
                title="IF Frequency Below Half Bandwidth (Aliasing Risk)",
                message=(
                    f"{dev_kind} '{block.name}' outputs IF = {format_frequency(stage_metric.output_freq_hz)}, "
                    f"which is below half the effective noise bandwidth (B/2 = {format_frequency(half_bw)}), "
                    "causing spectral foldover across DC."
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=sugg,
            )
        )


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
                location="Canvas (empty)",
                suggestion=(
                    "Drag an Rx Antenna onto the canvas first, then add front-end stages "
                    "(LNA/LNB, Cable, Mixer + LO, IF Amp) and wire them left-to-right."
                ),
            )
        )
        return ValidationReport(issues=issues)

    # 1. Structural & Connectivity Checks
    all_antennas = topology.get_antennas()
    enabled_antennas = [b for b in all_antennas if b.enabled]
    if not enabled_antennas:
        if all_antennas:
            disabled_names = ", ".join(f"'{a.name}'" for a in all_antennas)
            issues.append(
                DiagnosticIssue(
                    code="ANTENNA_BYPASSED",
                    severity=Severity.ERROR,
                    title="Rx Antenna Is Bypassed",
                    message=(
                        f"Rx Antenna {disabled_names} is bypassed, disabling the RF input source "
                        "of the receiver chain."
                    ),
                    block_ids=tuple(a.id for a in all_antennas),
                    blocks_simulation=True,
                    location=f"Rx Antenna {disabled_names} (bypassed)",
                    suggestion=(
                        "Select the bypassed Rx Antenna on the canvas and press Ctrl/Cmd+B "
                        "(or right-click → Enable Block) to re-enable it."
                    ),
                )
            )
        else:
            issues.append(
                DiagnosticIssue(
                    code="NO_ANTENNA",
                    severity=Severity.ERROR,
                    title="Missing Rx Antenna",
                    message="An enabled Rx Antenna is required as the RF input source of the receiver chain.",
                    blocks_simulation=True,
                    location="Canvas (no Rx Antenna)",
                    suggestion=(
                        "Drag an Rx Antenna block from the left palette and wire its "
                        "Signal Out port to the first receiver stage."
                    ),
                )
            )
    elif len(enabled_antennas) > 1:
        ant_names = ", ".join(f"'{a.name}'" for a in enabled_antennas)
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
                location=f"Active Antennas: {ant_names}",
                suggestion=(
                    "Keep only one active Rx Antenna: delete or bypass (Ctrl/Cmd+B) "
                    "the extra antenna block(s)."
                ),
            )
        )

    # Check edge validity across existing blocks
    in_sig_count: dict[str, int] = {}
    out_sig_count: dict[str, int] = {}
    lo_to_mixer_sources: dict[str, list[LocalOscillatorBlock]] = {}
    lo_to_mixer_conn_ids: dict[str, list[str]] = {}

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
                        block_ids=tuple(dict.fromkeys((*lo_ids, src.id, dst.id))),
                        blocks_simulation=True,
                        connection_ids=(conn.id,),
                        location=_wire_loc(topology, conn),
                        suggestion=(
                            "Select and delete this signal wire, reconnect the RF/IF stages without "
                            "the Local Oscillator, and wire the LO's top port to a Mixer's bottom LO port."
                        ),
                    )
                )
            out_sig_count[src.id] = out_sig_count.get(src.id, 0) + 1
            in_sig_count[dst.id] = in_sig_count.get(dst.id, 0) + 1
        elif conn.kind == ConnectionKind.LO:
            if not isinstance(src, LocalOscillatorBlock) or not isinstance(dst, MixerBlock):
                if isinstance(src, LNBBlock) or isinstance(dst, LNBBlock):
                    lnb_sugg = (
                        "Delete this wire: an LNB has an internal Local Oscillator (configure LO "
                        "frequency inside the LNB Parameter Inspector). External LO blocks only "
                        "connect to discrete Mixer LO ports."
                    )
                else:
                    lnb_sugg = (
                        "Delete this LO wire and connect a Local Oscillator's top LO port "
                        "exclusively to a Mixer's bottom LO port."
                    )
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
                        connection_ids=(conn.id,),
                        location=_wire_loc(topology, conn),
                        suggestion=lnb_sugg,
                    )
                )
            else:
                if src.enabled and dst.enabled:
                    lo_to_mixer_sources.setdefault(dst.id, []).append(src)
                    lo_to_mixer_conn_ids.setdefault(dst.id, []).append(conn.id)

    branch_ids = sorted(
        {
            bid
            for bid, cnt in list(out_sig_count.items()) + list(in_sig_count.items())
            if cnt > 1
        }
    )
    if branch_ids:
        branch_conn_ids = tuple(
            conn.id
            for conn in topology.connections
            if conn.kind == ConnectionKind.SIGNAL
            and conn.source_id in topology.blocks
            and conn.target_id in topology.blocks
            and (
                out_sig_count.get(conn.source_id, 0) > 1
                or in_sig_count.get(conn.target_id, 0) > 1
            )
        )
        branch_names = ", ".join(f"'{topology.blocks[bid].name}'" for bid in branch_ids)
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
                connection_ids=branch_conn_ids,
                location=f"Branching at {branch_names}",
                suggestion=(
                    "Select and delete (Del/Backspace) the extra parallel signal wire(s) so each "
                    "block has at most one Signal In and one Signal Out."
                ),
            )
        )

    active_chain = topology.ordered_signal_chain(include_disabled=False)
    active_chain_ids = {b.id for b in active_chain}

    if enabled_antennas:
        primary_ant = enabled_antennas[0]
        reachable_signal_ids, cycle_edges = _walk_reachable_signal(topology, primary_ant.id)
        if cycle_edges:
            involved = tuple(sorted({bid for _, s, d in cycle_edges for bid in (s, d)}))
            cycle_conn_ids = tuple(cid for cid, _, _ in cycle_edges)
            edge_desc = ", ".join(
                f"'{topology.blocks[s].name}' → '{topology.blocks[d].name}'"
                for _, s, d in cycle_edges
            )
            issues.append(
                DiagnosticIssue(
                    code="SIGNAL_CYCLE",
                    severity=Severity.ERROR,
                    title="Cycle in Signal Path",
                    message="The RF/IF signal path contains a feedback loop. Remove the cycle to form a serial cascode chain.",
                    block_ids=involved,
                    blocks_simulation=True,
                    connection_ids=cycle_conn_ids,
                    location=f"Feedback wire: {edge_desc}",
                    suggestion=(
                        "Select the highlighted backward wire and press Del/Backspace to break the "
                        "loop so signals flow strictly left-to-right."
                    ),
                )
            )

        chain_tail = active_chain[-1] if active_chain else primary_ant
        missing_lo_mixers = [
            b
            for b in active_chain
            if isinstance(b, MixerBlock) and len(lo_to_mixer_sources.get(b.id, [])) == 0
        ]
        has_lnb_in_chain = any(isinstance(b, LNBBlock) for b in active_chain)

        for block in topology.blocks.values():
            if block.enabled and isinstance(block, LocalOscillatorBlock):
                feeds_active_mixer = any(
                    conn.kind == ConnectionKind.LO
                    and conn.source_id == block.id
                    and conn.target_id in active_chain_ids
                    and isinstance(topology.blocks.get(conn.target_id), MixerBlock)
                    for conn in topology.connections
                )
                if not feeds_active_mixer:
                    if missing_lo_mixers:
                        lo_sugg = (
                            f"Drag an LO wire from '{block.name}' (top port) to Mixer "
                            f"'{missing_lo_mixers[0].name}' (bottom LO port), or delete the unused LO."
                        )
                    elif has_lnb_in_chain:
                        lo_sugg = (
                            "LNBs include an internal LO; delete this standalone LO block unless "
                            "you also insert a discrete Mixer stage."
                        )
                    else:
                        lo_sugg = (
                            f"Drag an LO wire from '{block.name}' (top port) to a Mixer's bottom "
                            "LO port, or delete this unused Local Oscillator."
                        )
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
                            location=f"Unconnected LO: '{block.name}'",
                            suggestion=lo_sugg,
                        )
                    )

        extra_antenna_ids = {a.id for a in enabled_antennas[1:]}
        for comp in _collect_disconnected_subchains(
            topology, reachable_signal_ids, extra_antenna_ids
        ):
            if len(comp) >= 2:
                head = comp[0]
                names_str = " → ".join(b.name for b in comp)
                involved_ids = tuple(
                    dict.fromkeys([head.id, chain_tail.id, *(b.id for b in comp)])
                )
                issues.append(
                    DiagnosticIssue(
                        code="SPLIT_SIGNAL_CHAIN",
                        severity=Severity.ERROR,
                        title="Broken / Split Signal Chain",
                        message=(
                            f"Downstream group ({names_str}) is disconnected from the main signal "
                            f"chain ending at '{chain_tail.name}'."
                        ),
                        block_ids=involved_ids,
                        blocks_simulation=False,
                        location=(
                            f"Break between '{chain_tail.name}' (Signal Out) and '{head.name}' "
                            f"(Signal In) — {len(comp)} unreached stages"
                        ),
                        suggestion=(
                            f"Drag a Signal wire from '{chain_tail.name}' (right port) to "
                            f"'{head.name}' (left port) to bridge the gap, or delete the unused stages."
                        ),
                    )
                )
            else:
                block = comp[0]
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
                        location=f"Disconnected block: '{block.name}'",
                        suggestion=(
                            f"Drag a Signal wire from '{chain_tail.name}' (right port) to "
                            f"'{block.name}' (left port), drop it onto an existing wire to insert "
                            "inline, or delete it."
                        ),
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
                    location=f"Stage #0: '{primary_ant.name}' (no downstream stages)",
                    suggestion=(
                        "Drag receiver stages (e.g., LNA or LNB, Cable, Mixer + LO, IF Amplifier) "
                        "onto the canvas and wire them to the antenna's Signal Out port."
                    ),
                )
            )

    # 2. Mixer / LO Checks
    unconnected_los = [
        b
        for b in topology.blocks.values()
        if b.enabled
        and isinstance(b, LocalOscillatorBlock)
        and not any(
            c.kind == ConnectionKind.LO and c.source_id == b.id and c.target_id in active_chain_ids
            for c in topology.connections
        )
    ]
    for block in active_chain:
        if isinstance(block, MixerBlock):
            attached_los = lo_to_mixer_sources.get(block.id, [])
            if len(attached_los) == 0:
                if unconnected_los:
                    lo_sugg = (
                        f"Drag an LO wire from '{unconnected_los[0].name}' (top port) to "
                        f"Mixer '{block.name}' (bottom LO port)."
                    )
                else:
                    lo_sugg = (
                        f"Drag a Local Oscillator from the palette below Mixer '{block.name}' "
                        "(or wire its top LO port to the Mixer's bottom LO port)."
                    )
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
                        location=_stage_loc(block, active_chain),
                        suggestion=lo_sugg,
                    )
                )
            elif len(attached_los) > 1:
                lo_names = ", ".join(f"'{lo.name}'" for lo in attached_los)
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
                        connection_ids=tuple(lo_to_mixer_conn_ids.get(block.id, ())),
                        location=f"{_stage_loc(block, active_chain)} (LOs: {lo_names})",
                        suggestion=(
                            f"Delete extra LO wire(s) feeding '{block.name}' or delete/bypass the "
                            "redundant Local Oscillator block(s) so only one LO remains."
                        ),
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
                        location=f"Block '{block.name}' — Antenna Temp TA",
                        suggestion=f"Select '{block.name}' and set TA >= 0 K (typically 20–150 K) in the Inspector.",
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
                        location=f"Block '{block.name}' — Antenna Temp TA",
                        suggestion=f"Set '{block.name}' noise temperature TA > 0 K (e.g., 30–120 K for sky/ground) for finite input SNR.",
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
                        location=f"Block '{block.name}' — Bandwidth B",
                        suggestion=f"Select '{block.name}' and enter a positive bandwidth B > 0 (e.g., 36 MHz) in the Inspector.",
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
                        location=f"Block '{block.name}' — RF Frequency",
                        suggestion=f"Select '{block.name}' and set RF frequency > 0 (e.g., 12 GHz) in the Inspector.",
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
                        location=f"Block '{block.name}' — Internal Loss L_A",
                        suggestion=f"Select '{block.name}' and set internal loss L_A >= 0 dB (typically 0–0.5 dB).",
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
                        location=f"Block '{block.name}' — Physical Temp T_phys",
                        suggestion=f"Select '{block.name}' and set physical temperature >= 0 K (typically 290 K).",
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
                        location=f"Block '{block.name}' — Gain / Signal Power",
                        suggestion=f"Select '{block.name}' and enter finite values for Antenna Gain (dBi) and Signal Power.",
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
                        location=f"Block '{block.name}' — Attenuation Loss",
                        suggestion=f"Select '{block.name}' and set passive insertion loss >= 0 dB (or use an Amplifier for gain).",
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
                        location=f"Block '{block.name}' — Physical Temp",
                        suggestion=f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                    )
                )

        elif isinstance(block, BandPassFilterBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_FILTER_LOSS",
                        severity=Severity.ERROR,
                        title="Negative Filter Insertion Loss",
                        message=(
                            f"Band-Pass Filter '{block.name}' insertion loss must be >= 0 dB "
                            f"(got {block.loss_db} dB)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Insertion Loss",
                        suggestion=f"Select '{block.name}' and set insertion loss >= 0 dB (typically 0.5–3 dB).",
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                blocks_sim = not math.isfinite(block.physical_temp_k) or block.physical_temp_k < 0.0
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_FILTER_TEMP",
                        severity=Severity.ERROR,
                        title="Non-Physical Filter Temperature",
                        message=(
                            f"Band-Pass Filter '{block.name}' physical temperature must be > 0 K "
                            f"(got {block.physical_temp_k} K)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=blocks_sim,
                        location=f"Block '{block.name}' — Physical Temp",
                        suggestion=f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                    )
                )
            if not math.isfinite(block.center_freq_hz) or block.center_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_FREQ",
                        severity=Severity.ERROR,
                        title="Invalid Filter Center Frequency",
                        message=(
                            f"Band-Pass Filter '{block.name}' center frequency must be > 0 Hz "
                            f"(got {block.center_freq_hz})."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Center Frequency fc",
                        suggestion=f"Select '{block.name}' and set center frequency fc to match the passband carrier.",
                    )
                )
            if not math.isfinite(block.bandwidth_hz) or block.bandwidth_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_BANDWIDTH",
                        severity=Severity.ERROR,
                        title="Invalid Filter Bandwidth",
                        message=(
                            f"Band-Pass Filter '{block.name}' bandwidth must be > 0 Hz "
                            f"(got {block.bandwidth_hz})."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Passband Bandwidth",
                        suggestion=f"Select '{block.name}' and enter a positive passband bandwidth > 0 Hz.",
                    )
                )
            if not math.isfinite(block.image_rejection_db) or block.image_rejection_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_REJECTION",
                        severity=Severity.ERROR,
                        title="Invalid Filter Image Rejection",
                        message=(
                            f"Band-Pass Filter '{block.name}' image rejection must be >= 0 dB "
                            f"(got {block.image_rejection_db} dB)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=f"Block '{block.name}' — Image Rejection",
                        suggestion=f"Select '{block.name}' and set stopband image rejection >= 0 dB (typically 30–60 dB).",
                    )
                )

        elif isinstance(block, DiplexerOMTBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_DIPLEXER_LOSS",
                        severity=Severity.ERROR,
                        title="Negative Diplexer / OMT Insertion Loss",
                        message=(
                            f"Diplexer / OMT '{block.name}' Rx insertion loss must be >= 0 dB "
                            f"(got {block.loss_db} dB)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Rx Insertion Loss",
                        suggestion=f"Select '{block.name}' and set Rx insertion loss >= 0 dB (typically 0.2–0.8 dB).",
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                blocks_sim = not math.isfinite(block.physical_temp_k) or block.physical_temp_k < 0.0
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_DIPLEXER_TEMP",
                        severity=Severity.ERROR,
                        title="Non-Physical Diplexer / OMT Temperature",
                        message=(
                            f"Diplexer / OMT '{block.name}' physical temperature must be > 0 K "
                            f"(got {block.physical_temp_k} K)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=blocks_sim,
                        location=f"Block '{block.name}' — Physical Temp",
                        suggestion=f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                    )
                )
            if (
                not math.isfinite(block.polarization_mismatch_deg)
                or block.polarization_mismatch_deg < 0.0
                or block.polarization_mismatch_deg >= 90.0
            ):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_POLARIZATION_MISMATCH",
                        severity=Severity.ERROR,
                        title="Invalid Polarization Mismatch Angle",
                        message=(
                            f"Diplexer / OMT '{block.name}' polarization mismatch angle ψ_p must "
                            f"satisfy 0° <= ψ_p < 90° (got {block.polarization_mismatch_deg}°)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Polarization Mismatch ψ_p",
                        suggestion=f"Select '{block.name}' and set ψ_p within [0°, 90°) (0° for aligned polarization).",
                    )
                )
            if not math.isfinite(block.tx_rx_isolation_db) or block.tx_rx_isolation_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_TX_RX_ISOLATION",
                        severity=Severity.ERROR,
                        title="Invalid Tx/Rx Port Isolation",
                        message=(
                            f"Diplexer / OMT '{block.name}' Tx/Rx isolation must be >= 0 dB "
                            f"(got {block.tx_rx_isolation_db} dB)."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=f"Block '{block.name}' — Tx/Rx Isolation",
                        suggestion=f"Select '{block.name}' and set Tx/Rx isolation >= 0 dB (typically 50–80 dB).",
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
                        location=f"Block '{block.name}' — Gain",
                        suggestion=f"Select '{block.name}' and enter a finite gain value in dB.",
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
                        location=f"Block '{block.name}' — Noise Figure / Te",
                        suggestion=f"Select '{block.name}' and set Noise Figure >= 0 dB (or Noise Temp >= 0 K).",
                    )
                )

            if isinstance(block, LNBBlock) and (
                not math.isfinite(block.lo_freq_hz) or block.lo_freq_hz <= 0.0
            ):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LNB_LO_FREQUENCY",
                        severity=Severity.ERROR,
                        title="Invalid LNB Internal LO Frequency",
                        message=(
                            f"LNB '{block.name}' internal LO frequency must be > 0 Hz "
                            f"(got {block.lo_freq_hz})."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=f"Block '{block.name}' — Internal LO Frequency",
                        suggestion=f"Select '{block.name}' and set internal LO > 0 Hz (e.g., 10.6 GHz for Ku-band or 5.15 GHz for C-band).",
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
                        location=f"Block '{block.name}' — LO Frequency",
                        suggestion=f"Select '{block.name}' and set a positive LO frequency > 0 Hz.",
                    )
                )

    # 4. RF Placement & Ordering Sanity Checks along active signal chain
    stages = active_chain[1:] if active_chain and isinstance(active_chain[0], RxAntennaBlock) else []
    seen_if = False
    seen_mixer = False
    seen_lossy_cable = False
    seen_lna = False
    seen_lnb = False
    seen_lossy_bpf = False
    lna_ids: list[str] = []
    lnb_ids: list[str] = []
    front_end_hint = _front_end_target_hint(stages)

    for idx, block in enumerate(stages):
        loc = _stage_loc(block, active_chain)
        if isinstance(block, DiplexerOMTBlock):
            if seen_lna or seen_lnb or seen_mixer or seen_if:
                issues.append(
                    DiagnosticIssue(
                        code="DIPLEXER_AFTER_ACTIVE_STAGE",
                        severity=Severity.WARNING,
                        title="Diplexer / OMT Placed After Active Stage",
                        message=(
                            f"Diplexer / OMT '{block.name}' belongs at the antenna feed ahead of "
                            "the LNA/LNB and Mixer to separate Rx/Tx signals or orthogonal polarizations."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Move Diplexer / OMT '{block.name}' directly after the Rx Antenna "
                            "(ahead of LNA/LNB and Mixers) using Alt+Left (Move Left)."
                        ),
                    )
                )
            if math.isfinite(block.loss_db) and block.loss_db > 1.5:
                issues.append(
                    DiagnosticIssue(
                        code="HIGH_DIPLEXER_LOSS",
                        severity=Severity.WARNING,
                        title="High Diplexer / OMT Insertion Loss",
                        message=(
                            f"Diplexer / OMT '{block.name}' insertion loss is {block.loss_db:.2f} dB (> 1.5 dB). "
                            "Pre-LNA feed losses directly degrade T_sys and earth-station G/T."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Select '{block.name}' in the Inspector and reduce Rx insertion loss "
                            "to <= 1.5 dB (typical waveguide OMTs are 0.2–0.8 dB)."
                        ),
                    )
                )
            if (
                math.isfinite(block.polarization_mismatch_deg)
                and 15.0 < block.polarization_mismatch_deg < 90.0
            ):
                pol_loss = polarization_mismatch_loss_db(block.polarization_mismatch_deg)
                issues.append(
                    DiagnosticIssue(
                        code="HIGH_POLARIZATION_MISMATCH",
                        severity=Severity.WARNING,
                        title="High Polarization Mismatch Angle",
                        message=(
                            f"Diplexer / OMT '{block.name}' has polarization mismatch angle "
                            f"ψ_p = {block.polarization_mismatch_deg:.1f}° (> 15°), introducing "
                            f"L_pol = {pol_loss:.2f} dB signal and G/T degradation."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Align feed polarization in '{block.name}' (reduce ψ_p toward 0°, "
                            f"ideally <= 15°) in the Inspector to recover up to {pol_loss:.2f} dB of G/T."
                        ),
                    )
                )
            if math.isfinite(block.tx_rx_isolation_db) and 0.0 <= block.tx_rx_isolation_db < 40.0:
                issues.append(
                    DiagnosticIssue(
                        code="LOW_TX_RX_ISOLATION",
                        severity=Severity.WARNING,
                        title="Low Diplexer Tx/Rx Isolation",
                        message=(
                            f"Diplexer / OMT '{block.name}' Tx/Rx port isolation is "
                            f"{block.tx_rx_isolation_db:.1f} dB (< 40 dB), risking Tx leakage into the receiver front-end."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Increase Tx/Rx port isolation in '{block.name}' to >= 40 dB "
                            "(typical earth-station diplexers achieve 60–80 dB) in the Inspector."
                        ),
                    )
                )

        elif isinstance(block, BandPassFilterBlock):
            if math.isfinite(block.loss_db) and block.loss_db > 0.0:
                seen_lossy_bpf = True
            if (
                math.isfinite(block.center_freq_hz)
                and math.isfinite(block.bandwidth_hz)
                and block.center_freq_hz >= 1.0e9
                and block.bandwidth_hz > 0.0
                and (block.bandwidth_hz / block.center_freq_hz) < 0.01
            ):
                frac_pct = 100.0 * (block.bandwidth_hz / block.center_freq_hz)
                issues.append(
                    DiagnosticIssue(
                        code="BPF_UNREALISTIC_Q",
                        severity=Severity.WARNING,
                        title="Very Narrow Fractional Bandwidth at RF",
                        message=(
                            f"Band-Pass Filter '{block.name}' at {format_frequency(block.center_freq_hz)} "
                            f"has fractional bandwidth B/fc = {frac_pct:.2f}% (< 1%). Practical narrowband channel "
                            "filtering (< 1% B/fc) normally requires downconversion to IF first."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Widen '{block.name}' passband above 1% of fc at RF (e.g., >= "
                            f"{format_frequency(0.01 * block.center_freq_hz)}), or move narrowband "
                            "channel filtering to an IF stage after downconversion."
                        ),
                    )
                )

        elif isinstance(block, LNABlock):
            seen_lna = True
            lna_ids.append(block.id)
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
                        location=loc,
                        suggestion=(
                            f"Move LNA '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so its gain suppresses downstream noise."
                        ),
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
                        location=loc,
                        suggestion=(
                            f"Move LNA '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so it amplifies RF before frequency conversion."
                        ),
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
                        location=loc,
                        suggestion=(
                            f"Swap LNA '{block.name}' ahead of the feeder cable ({front_end_hint}) "
                            "using Alt+Left (Move Left) to minimize feeder noise penalty."
                        ),
                    )
                )

            if seen_lossy_bpf:
                issues.append(
                    DiagnosticIssue(
                        code="BPF_BEFORE_LNA",
                        severity=Severity.INFO,
                        title="Pre-LNA Band-Pass Filter Tradeoff",
                        message=(
                            f"A lossy Band-Pass Filter precedes LNA '{block.name}'. While preselection protects "
                            "against out-of-band interference, its insertion loss adds directly to T_sys before LNA gain."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Unless strong out-of-band interference requires preselection, consider placing "
                            f"the Band-Pass Filter after LNA '{block.name}' (before the Mixer) to lower T_sys."
                        ),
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
                        location=loc,
                        suggestion=(
                            f"Select '{block.name}' in the Inspector and set positive gain "
                            "(typically 15–30 dB) and low noise figure (<= 6 dB, ideally 0.5–2 dB)."
                        ),
                    )
                )

        elif isinstance(block, LNBBlock):
            seen_lnb = True
            lnb_ids.append(block.id)
            if seen_if:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_AFTER_IF",
                        severity=Severity.ERROR,
                        title="Misplaced LNB After IF Stage",
                        message=(
                            f"LNB '{block.name}' is placed after an IF Amplifier stage. "
                            "An LNB integrates the front-end LNA and RF-to-IF downconverter and must sit "
                            "directly at the antenna feed before long IFL cabling and IF amplification."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Move LNB '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so it amplifies and downconverts at the antenna feed."
                        ),
                    )
                )
            elif seen_mixer:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_AFTER_MIXER",
                        severity=Severity.ERROR,
                        title="Misplaced LNB After Mixer",
                        message=(
                            f"LNB '{block.name}' is placed after a frequency Mixer stage. "
                            "Because the LNB acts as both the low-noise RF preamplifier and first downconverter, "
                            "upstream conversion losses severely degrade composite Noise Figure."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Move LNB '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or remove the redundant upstream Mixer."
                        ),
                    )
                )
            elif seen_lossy_cable:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_AFTER_LOSSY_LINE",
                        severity=Severity.WARNING,
                        title="LNB Placed After Lossy Cable",
                        message=(
                            f"LNB '{block.name}' is placed after a lossy transmission line. "
                            "Mount the LNB directly behind the feed/OMT ahead of long IFL coax runs."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Swap LNB '{block.name}' ahead of the feeder cable ({front_end_hint}) "
                            "using Alt+Left (Move Left) so the cable carries amplified IF instead of raw RF."
                        ),
                    )
                )

            if seen_lossy_bpf:
                issues.append(
                    DiagnosticIssue(
                        code="BPF_BEFORE_LNA",
                        severity=Severity.INFO,
                        title="Pre-LNB Band-Pass Filter Tradeoff",
                        message=(
                            f"A lossy Band-Pass Filter precedes LNB '{block.name}'. Its insertion loss "
                            "adds (L - 1)*T_phys directly to T_sys ahead of LNB gain."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Keep pre-LNB filter insertion loss as low as possible, or use an IF channel "
                            f"filter after LNB '{block.name}' (moving an RF filter after an LNB requires retuning it to IF)."
                        ),
                    )
                )

            lnb_nf_bad = False
            try:
                lnb_nf_bad = block.get_noise_figure_db() > 6.0
            except ValueError:
                pass
            if (math.isfinite(block.gain_db) and block.gain_db <= 0.0) or lnb_nf_bad:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_SANITY_CHECK",
                        severity=Severity.WARNING,
                        title="Unusual LNB Specifications",
                        message=(
                            f"LNB '{block.name}' has gain <= 0 dB or NF > 6 dB, which is non-typical "
                            "for a satellite Low-Noise Block downconverter."
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=(
                            f"Select '{block.name}' in the Inspector and set positive conversion gain "
                            "(typically 50–60 dB) and low noise figure (<= 6 dB, ideally 0.5–1.5 dB)."
                        ),
                    )
                )
            seen_mixer = True

        elif isinstance(block, CableBlock):
            if math.isfinite(block.loss_db) and block.loss_db > 0.0:
                seen_lossy_cable = True

        elif isinstance(block, MixerBlock):
            seen_mixer = True

        elif isinstance(block, IFAmplifierBlock):
            seen_if = True
            # Flag only when an IF Amplifier sits in the RF path before the first Mixer/LNB
            # while a downstream downconverter exists (allows IF1 Amp -> Mixer 2 in dual conversion).
            if not seen_mixer and any(
                isinstance(later, (MixerBlock, LNBBlock)) for later in stages[idx + 1:]
            ):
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
                        location=loc,
                        suggestion=(
                            f"Move IF Amplifier '{block.name}' downstream after the first Mixer or LNB "
                            "using Alt+Right (Move Right) or by rewiring."
                        ),
                    )
                )

    if seen_lna and seen_lnb:
        issues.append(
            DiagnosticIssue(
                code="LNB_AND_LNA_REDUNDANT",
                severity=Severity.INFO,
                title="Discrete LNA Combined with Integrated LNB",
                message=(
                    "Both a standalone LNA and an LNB are active in this chain. Note that an LNB "
                    "already incorporates an RF LNA stage; verify total front-end gain against saturation limits."
                ),
                block_ids=tuple(lna_ids + lnb_ids),
                blocks_simulation=False,
                location="Receiver Front-End (LNA + LNB)",
                suggestion=(
                    "Unless modeling an external pre-LNA feeding an LNB, bypass (Ctrl/Cmd+B) or "
                    "remove the standalone LNA to avoid redundant gain and saturation risk."
                ),
            )
        )

    if len(lna_ids) > 1:
        lna_names = ", ".join(f"'{topology.blocks[bid].name}'" for bid in lna_ids)
        issues.append(
            DiagnosticIssue(
                code="MULTIPLE_LNAS_INFO",
                severity=Severity.INFO,
                title="Multiple Active LNAs in Signal Chain",
                message=(
                    f"Chain has {len(lna_ids)} active LNAs ({lna_names}). Under Friis' formula, "
                    "a single front-end LNA normally dominates noise suppression while adding a second "
                    "LNA gives minimal noise improvement and increases saturation risk."
                ),
                block_ids=tuple(lna_ids),
                blocks_simulation=False,
                location=f"Signal Chain ({len(lna_ids)} LNAs: {lna_names})",
                suggestion=(
                    "Verify whether the second LNA is intentional; normally keep one low-noise front-end "
                    "LNA and place additional gain in an IF Amplifier after downconversion."
                ),
            )
        )

    # 5. Overdrive, Passband, Image-Rejection & Frequency Conversion Checks
    if not any(i.blocks_simulation for i in issues):
        try:
            result = analyze_topology(topology, compute_lna_comparison=False)
        except ValueError:
            result = None

        if result is not None:
            bpfs_in_current_band: list[BandPassFilterBlock] = []
            for k in range(1, len(result.stages)):
                stage_metric = result.stages[k]
                prev_metric = result.stages[k - 1]
                block = active_chain[k]
                loc = _stage_loc(block, active_chain)

                if (
                    isinstance(block, (LNABlock, LNBBlock))
                    and block.max_input_power_dbm is not None
                    and math.isfinite(block.max_input_power_dbm)
                ):
                    in_dbm = prev_metric.signal_power_dbm
                    if in_dbm > block.max_input_power_dbm:
                        is_lnb = isinstance(block, LNBBlock)
                        label = "LNB" if is_lnb else "LNA"
                        excess_db = in_dbm - block.max_input_power_dbm
                        preceded_by_amp = any(
                            isinstance(up, (LNABlock, LNBBlock, IFAmplifierBlock))
                            for up in active_chain[1:k]
                        )
                        if preceded_by_amp:
                            od_sugg = (
                                f"Move {label} '{block.name}' {front_end_hint}, or reduce upstream "
                                f"gain / insert >= {excess_db:.2f} dB of attenuation before it "
                                f"(current input exceeds limit by {excess_db:.2f} dB)."
                            )
                        else:
                            od_sugg = (
                                f"Reduce incoming signal level or insert >= {excess_db:.2f} dB of "
                                f"front-end attenuation before '{block.name}' (or verify its Max Input "
                                f"Power rating in the Inspector; exceeded by {excess_db:.2f} dB)."
                            )
                        issues.append(
                            DiagnosticIssue(
                                code="LNB_OVERDRIVE_RISK" if is_lnb else "LNA_OVERDRIVE_RISK",
                                severity=Severity.ERROR,
                                title=f"{label} Input Overdrive / Saturation Risk",
                                message=(
                                    f"Signal power entering {label} '{block.name}' is {in_dbm:.2f} dBm, "
                                    f"exceeding its max input limit of {block.max_input_power_dbm:.2f} dBm. "
                                    "This risks nonlinear compression, intermodulation, and saturation."
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                                location=loc,
                                suggestion=od_sugg,
                            )
                        )

                if isinstance(block, BandPassFilterBlock):
                    if not block.contains_frequency(stage_metric.input_freq_hz):
                        f_lo, f_hi = block.passband_edges_hz()
                        issues.append(
                            DiagnosticIssue(
                                code="BPF_PASSBAND_MISMATCH",
                                severity=Severity.WARNING,
                                title="Signal Frequency Outside Filter Passband",
                                message=(
                                    f"Signal entering Band-Pass Filter '{block.name}' is at "
                                    f"{format_frequency(stage_metric.input_freq_hz)}, outside its passband "
                                    f"[{format_frequency(f_lo)}, {format_frequency(f_hi)}]."
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                                location=loc,
                                suggestion=(
                                    f"Select '{block.name}' in the Inspector and tune its center "
                                    f"frequency fc to {format_frequency(stage_metric.input_freq_hz)} "
                                    "(or widen its passband to cover the incoming carrier)."
                                ),
                            )
                        )
                    bpfs_in_current_band.append(block)

                elif isinstance(block, LNBBlock):
                    _append_frequency_conversion_issues(
                        issues, block, stage_metric, active_chain, result.bandwidth_hz
                    )
                    bpfs_in_current_band = []

                elif isinstance(block, MixerBlock) and stage_metric.lo_freq_hz is not None:
                    _append_frequency_conversion_issues(
                        issues, block, stage_metric, active_chain, result.bandwidth_hz
                    )

                    if stage_metric.image_freq_hz is not None:
                        if not bpfs_in_current_band:
                            issues.append(
                                DiagnosticIssue(
                                    code="MIXER_NO_IMAGE_FILTER",
                                    severity=Severity.INFO,
                                    title="No Pre-Mixer Image-Reject Filter",
                                    message=(
                                        f"Mixer '{block.name}' has no preceding Band-Pass Filter in its input band "
                                        f"to suppress image-band noise at {format_frequency(stage_metric.image_freq_hz)}."
                                    ),
                                    block_ids=(block.id,),
                                    blocks_simulation=False,
                                    location=loc,
                                    suggestion=(
                                        f"To reject image noise at {format_frequency(stage_metric.image_freq_hz)}, "
                                        f"drop a Band-Pass Filter onto the wire ahead of '{block.name}' "
                                        f"tuned to {format_frequency(stage_metric.input_freq_hz)}."
                                    ),
                                )
                            )
                        elif all(
                            bpf.contains_frequency(stage_metric.image_freq_hz)
                            for bpf in bpfs_in_current_band
                        ):
                            max_safe_bw = 2.0 * abs(
                                stage_metric.input_freq_hz - stage_metric.image_freq_hz
                            )
                            rec_bw = max(result.bandwidth_hz, 0.5 * max_safe_bw)
                            if rec_bw >= max_safe_bw:
                                rec_bw = 0.5 * max_safe_bw
                            bpf_names = ", ".join(f"'{b.name}'" for b in bpfs_in_current_band)
                            issues.append(
                                DiagnosticIssue(
                                    code="BPF_PASSES_IMAGE_FREQ",
                                    severity=Severity.WARNING,
                                    title="Image Frequency Inside Filter Passband",
                                    message=(
                                        f"Mixer '{block.name}' image response at "
                                        f"{format_frequency(stage_metric.image_freq_hz)} passes through the "
                                        "preceding Band-Pass Filter(s), causing ~3 dB image-band noise degradation."
                                    ),
                                    block_ids=(block.id,) + tuple(b.id for b in bpfs_in_current_band),
                                    blocks_simulation=False,
                                    location=f"{loc} + Filter {bpf_names}",
                                    suggestion=(
                                        f"Select {bpf_names} in the Inspector, center fc at "
                                        f"{format_frequency(stage_metric.input_freq_hz)}, and narrow its "
                                        f"bandwidth below {format_frequency(max_safe_bw)} (e.g., ~"
                                        f"{format_frequency(rec_bw)}) so {format_frequency(stage_metric.image_freq_hz)} "
                                        "is rejected."
                                    ),
                                )
                            )
                    bpfs_in_current_band = []

                elif isinstance(block, MixerBlock):
                    # Mixer without LO still resets current frequency band boundary
                    bpfs_in_current_band = []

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
                        location="Receiver Signal Chain",
                        suggestion=(
                            "Standard satellite earth-station receivers typically use 1 or 2 "
                            "downconversion stages; remove extra mixers unless intentionally modeling "
                            "a triple-conversion architecture."
                        ),
                    )
                )

    return ValidationReport(issues=issues)
