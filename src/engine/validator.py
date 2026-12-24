"""Topology, connectivity, parametric, and RF placement sanity validator."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import math

from src.i18n import L

from .calculator import StageMetrics, analyze_topology
from .constants import (
    format_frequency,
    free_space_path_loss_db,
    polarization_mismatch_loss_db,
)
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
        # Diaxwrismos blocking vs non-blocking errors: lathh topologias/topothethshs
        # (p.x. LNA meta IF, missing LO) exoun blocks_simulation=False wste o xrhsths na
        # blepei live thn epideinwsh NF/T_sys. Mono mh-fysikes times, loops h elleiphs keraia
        # exoun blocks_simulation=True gia na mhn skasei h mhxanh me NaN/ZeroDivisionError.
        return not any(i.blocks_simulation for i in self.issues)


def _stage_loc(block: ReceiverBlock, active_chain: list[ReceiverBlock]) -> str:
    """Format a user-friendly stage location along the active signal chain."""
    for idx, blk in enumerate(active_chain):
        if blk.id == block.id:
            if idx == 0:
                return L(
                    f"Stage #0: '{blk.name}' (RF Input)",
                    f"Βαθμίδα #0: '{blk.name}' (Είσοδος RF)",
                )
            prev_name = active_chain[idx - 1].name
            return L(
                f"Stage #{idx}: '{blk.name}' (after '{prev_name}')",
                f"Βαθμίδα #{idx}: '{blk.name}' (μετά από '{prev_name}')",
            )
    return L(f"Block: '{block.name}'", f"Μπλοκ: '{block.name}'")


def _wire_loc(topology: ReceiverTopology, conn: Connection) -> str:
    """Format a user-friendly description of a connection wire."""
    src = topology.blocks.get(conn.source_id)
    dst = topology.blocks.get(conn.target_id)
    src_name = src.name if src is not None else conn.source_id
    dst_name = dst.name if dst is not None else conn.target_id
    prefix = (
        L("LO Wire", "Γραμμή LO")
        if conn.kind == ConnectionKind.LO
        else L("Wire", "Σύνδεση")
    )
    return f"{prefix}: '{src_name}' → '{dst_name}'"


def _front_end_target_hint(stages: list[ReceiverBlock]) -> str:
    """Return Stage 8-aware front-end placement target hint."""
    if stages and isinstance(stages[0], DiplexerOMTBlock):
        return L(
            f"immediately after Diplexer / OMT '{stages[0].name}' "
            "(before cables, mixers, and IF stages)",
            f"αμέσως μετά το Diplexer / OMT '{stages[0].name}' "
            "(πριν από καλώδια, μίκτες και βαθμίδες IF)",
        )
    return L(
        "directly after Rx Antenna (ahead of cables, mixers, and IF stages)",
        "αμέσως μετά την Κεραία Λήψης (πριν από καλώδια, μίκτες και βαθμίδες IF)",
    )


def _suggest_downconv_lo_hz(in_freq_hz: float, bw_hz: float) -> tuple[float, float]:
    """Return a sensible (target_if_hz, suggested_lo_hz) pair for downconversion."""
    if not math.isfinite(in_freq_hz) or in_freq_hz <= 0.0:
        return 70.0e6, 1.0e9
    safe_bw = bw_hz if (math.isfinite(bw_hz) and bw_hz > 0.0) else 1.0e6
    # Zhtame target IF >= 0.6 * B_eff (> B_eff/2) wste h proteinomenh LO rythmish
    # na mh rixnei to fasma katw apo to DC (aliasing / foldover).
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
    """Walk all outgoing SIGNAL edges from start_id (BFS) and record cycle edges.

    Returns (reachable_block_ids, cycle_edges) where each cycle edge is
    (connection_id, source_block_id, target_block_id).
    """
    # BFS apo thn energo keraia: xrhsimopoieitai gia na broume ola ta prosbasima blocks
    # kai na entopisoume disconnected blocks / split subchains.
    outgoing: dict[str, list[tuple[str, str]]] = {}
    for conn in topology.connections:
        if conn.kind == ConnectionKind.SIGNAL and (
            conn.source_id in topology.blocks and conn.target_id in topology.blocks
        ):
            outgoing.setdefault(conn.source_id, []).append((conn.id, conn.target_id))

    visited: set[str] = {start_id}
    cycle_edges: list[tuple[str, str, str]] = []
    queue: deque[str] = deque([start_id])

    while queue:
        current_id = queue.popleft()
        for conn_id, tgt in outgoing.get(current_id, []):
            if tgt in visited:
                cycle_edges.append((conn_id, current_id, tgt))
            else:
                visited.add(tgt)
                queue.append(tgt)

    return visited, cycle_edges


def _find_all_signal_cycles(
    topology: ReceiverTopology, start_id: str | None = None
) -> list[tuple[str, str, str]]:
    """Detect directed SIGNAL cycles across the full topology graph via 3-color DFS."""
    # Iterative 3-color DFS (0=unvisited, 1=sto active stack, 2=completed) se olo to graph
    # wste na entopizontai akoma kai apokommenoi kykloi makria apo thn keraia.
    # Back-edge yparxei mono se kombo xrwmatos 1 (oxi se cross-edge 2). Xrhsimopoioume
    # explicit stack anti gia recursion gia na mh xtyphsei RecursionError se megales alysides.
    outgoing: dict[str, list[tuple[str, str]]] = {}
    for conn in topology.connections:
        if conn.kind == ConnectionKind.SIGNAL and (
            conn.source_id in topology.blocks and conn.target_id in topology.blocks
        ):
            outgoing.setdefault(conn.source_id, []).append((conn.id, conn.target_id))

    color: dict[str, int] = {}
    cycle_edges: list[tuple[str, str, str]] = []
    seen_conns: set[str] = set()

    roots: list[str] = []
    if start_id is not None and start_id in topology.blocks:
        roots.append(start_id)
    roots.extend(bid for bid in topology.blocks if bid != start_id)

    for root in roots:
        if color.get(root, 0) != 0:
            continue
        color[root] = 1
        stack: list[tuple[str, int]] = [(root, 0)]
        while stack:
            node, edge_idx = stack[-1]
            edges = outgoing.get(node, ())
            if edge_idx < len(edges):
                stack[-1] = (node, edge_idx + 1)
                conn_id, tgt = edges[edge_idx]
                tgt_color = color.get(tgt, 0)
                if tgt_color == 1:
                    if conn_id not in seen_conns:
                        seen_conns.add(conn_id)
                        cycle_edges.append((conn_id, node, tgt))
                elif tgt_color == 0:
                    color[tgt] = 1
                    stack.append((tgt, 0))
            else:
                color[node] = 2
                stack.pop()

    return cycle_edges


def _collect_disconnected_subchains(
    topology: ReceiverTopology,
    reachable_signal_ids: set[str],
    extra_antenna_ids: set[str],
) -> list[list[ReceiverBlock]]:
    """Partition unreached non-LO enabled blocks into SIGNAL-connected components."""
    # Xwrizoume ta mh-prosbasima blocks me undirected BFS se connected components
    # wste na ksexwrisoume ena monaxo orphan block apo mia oloklhrh spasmenh subchain.
    # Apokleioume ta extra antennas kai tous LOs (elegxontai xwrista).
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

        # Taksinomoume thn ypo-alysida ksekinwntas apo kombo xwris eiserxomenh akmh (head)
        # wste to diagnwstiko SPLIT_SIGNAL_CHAIN na deixnei thn akribh seira A -> B -> C.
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
    dev_kind_el = "LNB" if is_lnb else "Μίκτης"
    lo_target = L(
        f"LNB '{block.name}' internal LO"
        if is_lnb
        else f"the Local Oscillator connected to '{block.name}'",
        f"τον εσωτερικό LO του LNB '{block.name}'"
        if is_lnb
        else f"τον Τοπικό Ταλαντωτή (LO) που συνδέεται στο '{block.name}'",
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
                title=L(
                    f"Zero-IF / DC {dev_kind} Output",
                    f"Έξοδος Zero-IF / DC ({dev_kind_el})",
                ),
                message=L(
                    f"{dev_kind} '{block.name}' converts {format_frequency(stage_metric.input_freq_hz)} "
                    f"with LO {format_frequency(stage_metric.lo_freq_hz)} directly to 0 Hz.",
                    f"Ο {dev_kind_el} '{block.name}' μετατρέπει τη συχνότητα "
                    f"{format_frequency(stage_metric.input_freq_hz)} με LO {format_frequency(stage_metric.lo_freq_hz)} "
                    "απευθείας στα 0 Hz.",
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=L(
                    f"Select {lo_target} in the Inspector and tune LO frequency away from "
                    f"{format_frequency(stage_metric.input_freq_hz)} (e.g., to "
                    f"{format_frequency(suggested_lo)} for an IF of {format_frequency(target_if)}).",
                    f"Επιλέξτε {lo_target} στον Επιθεωρητή και ρυθμίστε τη συχνότητα LO μακριά από "
                    f"{format_frequency(stage_metric.input_freq_hz)} (π.χ. στα "
                    f"{format_frequency(suggested_lo)} για IF = {format_frequency(target_if)}).",
                ),
            )
        )
    elif stage_metric.output_freq_hz > stage_metric.input_freq_hz:
        if block.sideband == MixerSideband.SUM:
            sugg = L(
                f"Select '{block.name}' in the Inspector and switch Sideband from 'Sum' to "
                f"'Low-Side' or 'High-Side' difference, with {lo_target} near "
                f"{format_frequency(suggested_lo)} (target IF ≈ {format_frequency(target_if)}).",
                f"Επιλέξτε '{block.name}' στον Επιθεωρητή και αλλάξτε Πλευρική Ζώνη από 'Άθροισμα' σε "
                f"διαφορά 'Κάτω Πλευράς' ή 'Άνω Πλευράς', με {lo_target} περίπου στα "
                f"{format_frequency(suggested_lo)} (στόχος IF ≈ {format_frequency(target_if)}).",
            )
        else:
            sugg = L(
                f"Select {lo_target} in the Inspector and adjust LO frequency closer to "
                f"{format_frequency(stage_metric.input_freq_hz)} (e.g., to "
                f"{format_frequency(suggested_lo)} for an IF of {format_frequency(target_if)}).",
                f"Επιλέξτε {lo_target} στον Επιθεωρητή και προσαρμόστε τη συχνότητα LO πιο κοντά στα "
                f"{format_frequency(stage_metric.input_freq_hz)} (π.χ. στα "
                f"{format_frequency(suggested_lo)} για IF = {format_frequency(target_if)}).",
            )
        issues.append(
            DiagnosticIssue(
                code="UPCONVERSION_DETECTED",
                severity=Severity.WARNING,
                title=L(
                    "Upconversion in Receiver Chain",
                    "Ανω-Μετατροπή Συχνότητας στον Δέκτη",
                ),
                message=L(
                    f"{dev_kind} '{block.name}' increases frequency from "
                    f"{format_frequency(stage_metric.input_freq_hz)} to "
                    f"{format_frequency(stage_metric.output_freq_hz)} instead of downconverting.",
                    f"Ο {dev_kind_el} '{block.name}' αυξάνει τη συχνότητα από "
                    f"{format_frequency(stage_metric.input_freq_hz)} σε "
                    f"{format_frequency(stage_metric.output_freq_hz)} αντί να κάνει υποβιβασμό.",
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=sugg,
            )
        )
    # Aliasing / DC foldover elegxos: an 0 < f_IF < B_eff/2, to katw meros tou
    # fasmatos (platos B_eff/2 gurw apo f_IF) anadiplwnetai panw sta 0 Hz.
    elif 0.0 < stage_metric.output_freq_hz < (bandwidth_hz / 2.0):
        half_bw = bandwidth_hz / 2.0
        if target_if > half_bw and stage_metric.input_freq_hz > half_bw:
            sugg = L(
                f"Adjust {lo_target} (e.g., to {format_frequency(suggested_lo)} for IF ≈ "
                f"{format_frequency(target_if)}) or narrow receiver/BPF bandwidth so f_IF > "
                f"{format_frequency(half_bw)}.",
                f"Ρυθμίστε {lo_target} (π.χ. στα {format_frequency(suggested_lo)} για IF ≈ "
                f"{format_frequency(target_if)}) ή περιορίστε το εύρος ζώνης δέκτη/BPF ώστε f_IF > "
                f"{format_frequency(half_bw)}.",
            )
        else:
            sugg = L(
                f"Reduce receiver/BPF noise bandwidth B below "
                f"{format_frequency(2.0 * stage_metric.output_freq_hz)} or raise RF frequency "
                "so f_IF > B/2.",
                f"Μειώστε το εύρος ζώνης θορύβου B κάτω από "
                f"{format_frequency(2.0 * stage_metric.output_freq_hz)} ή αυξήστε τη συχνότητα RF "
                "ώστε f_IF > B/2.",
            )
        issues.append(
            DiagnosticIssue(
                code="IF_ALIASING_RISK",
                severity=Severity.WARNING,
                title=L(
                    "IF Frequency Below Half Bandwidth (Aliasing Risk)",
                    "Συχνότητα IF Κάτω από το Μισό Εύρος Ζώνης (Κίνδυνος Aliasing)",
                ),
                message=L(
                    f"{dev_kind} '{block.name}' outputs IF = {format_frequency(stage_metric.output_freq_hz)}, "
                    f"which is below half the effective noise bandwidth (B/2 = {format_frequency(half_bw)}), "
                    "causing spectral foldover across DC.",
                    f"Ο {dev_kind_el} '{block.name}' δίνει IF = {format_frequency(stage_metric.output_freq_hz)}, "
                    f"χαμηλότερη από το B/2 ({format_frequency(half_bw)}), προκαλώντας φασματική αναδίπλωση (DC foldover).",
                ),
                block_ids=(block.id,),
                blocks_simulation=False,
                location=loc,
                suggestion=sugg,
            )
        )

    in_hz = stage_metric.input_freq_hz
    lo_hz = stage_metric.lo_freq_hz
    out_hz = stage_metric.output_freq_hz
    # Sideband mismatch: h mathhmatikh diafora |f_in - f_LO| dinei thn idia f_IF,
    # omws otan f_LO > f_in (high-side) symvainei fasmatikh antistrofh, opote
    # proeidopoioume gia na sygklisei h rythmish me thn pragmatikothta.
    if in_hz > 0.0 and lo_hz != in_hz:
        if block.sideband == MixerSideband.HIGH_SIDE and lo_hz < in_hz:
            high_lo = in_hz + out_hz
            issues.append(
                DiagnosticIssue(
                    code="MIXER_SIDEBAND_MISMATCH",
                    severity=Severity.WARNING,
                    title=L(
                        f"{dev_kind} Sideband Mismatch (f_LO < f_in)",
                        f"Ασυμφωνία Πλευρικής Ζώνης {dev_kind_el} (f_LO < f_in)",
                    ),
                    message=L(
                        f"{dev_kind} '{block.name}' is set to High-Side injection (expects f_LO > f_in), "
                        f"but f_LO ({format_frequency(lo_hz)}) is below f_in ({format_frequency(in_hz)}). "
                        "It is effectively operating as Low-Side injection (|f_in − f_LO|).",
                        f"Ο {dev_kind_el} '{block.name}' είναι ρυθμισμένος σε Άνω Πλευρά (αναμένει f_LO > f_in), "
                        f"αλλά το f_LO ({format_frequency(lo_hz)}) είναι χαμηλότερο από το f_in ({format_frequency(in_hz)}). "
                        "Στην πράξη λειτουργεί ως έγχυση Κάτω Πλευράς (|f_in − f_LO|).",
                    ),
                    block_ids=(block.id,),
                    blocks_simulation=False,
                    location=loc,
                    suggestion=L(
                        f"Switch '{block.name}' Sideband to 'Low-Side', or raise {lo_target} above "
                        f"{format_frequency(in_hz)} (e.g., {format_frequency(high_lo)} for the same IF of "
                        f"{format_frequency(out_hz)}).",
                        f"Αλλάξτε την Πλευρική Ζώνη του '{block.name}' σε 'Χαμηλής Πλευράς', ή αυξήστε {lo_target} "
                        f"πάνω από {format_frequency(in_hz)} (π.χ. {format_frequency(high_lo)} για την ίδια IF = "
                        f"{format_frequency(out_hz)}).",
                    ),
                )
            )
        elif block.sideband == MixerSideband.LOW_SIDE and lo_hz > in_hz:
            low_lo = in_hz - out_hz
            if low_lo > 0.0:
                lo_hint = L(
                    f"lower {lo_target} to {format_frequency(low_lo)} for the same IF of {format_frequency(out_hz)}",
                    f"μειώστε {lo_target} στα {format_frequency(low_lo)} για την ίδια IF = {format_frequency(out_hz)}",
                )
            else:
                lo_hint = L(
                    f"lower {lo_target} below {format_frequency(in_hz)} (e.g., {format_frequency(suggested_lo)} for IF ≈ {format_frequency(target_if)})",
                    f"μειώστε {lo_target} κάτω από {format_frequency(in_hz)} (π.χ. {format_frequency(suggested_lo)} για IF ≈ {format_frequency(target_if)})",
                )
            issues.append(
                DiagnosticIssue(
                    code="MIXER_SIDEBAND_MISMATCH",
                    severity=Severity.WARNING,
                    title=L(
                        f"{dev_kind} Sideband Mismatch (f_LO > f_in)",
                        f"Ασυμφωνία Πλευρικής Ζώνης {dev_kind_el} (f_LO > f_in)",
                    ),
                    message=L(
                        f"{dev_kind} '{block.name}' is set to Low-Side injection (expects f_LO < f_in), "
                        f"but f_LO ({format_frequency(lo_hz)}) is above f_in ({format_frequency(in_hz)}). "
                        "It is effectively operating as High-Side injection (with spectral inversion).",
                        f"Ο {dev_kind_el} '{block.name}' είναι ρυθμισμένος σε Κάτω Πλευρά (αναμένει f_LO < f_in), "
                        f"αλλά το f_LO ({format_frequency(lo_hz)}) είναι υψηλότερο από το f_in ({format_frequency(in_hz)}). "
                        "Στην πράξη λειτουργεί ως έγχυση Άνω Πλευράς (με φασματική αντιστροφή).",
                    ),
                    block_ids=(block.id,),
                    blocks_simulation=False,
                    location=loc,
                    suggestion=L(
                        f"Switch '{block.name}' Sideband to 'High-Side', or {lo_hint}.",
                        f"Αλλάξτε την Πλευρική Ζώνη του '{block.name}' σε 'Υψηλής Πλευράς', ή {lo_hint}.",
                    ),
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
                title=L("Empty Topology", "Κενή Τοπολογία"),
                message=L(
                    "Add an Rx Antenna and receiver stages to the canvas to begin.",
                    "Προσθέστε μια Κεραία Λήψης και βαθμίδες δέκτη στον καμβά για να ξεκινήσετε.",
                ),
                blocks_simulation=True,
                location=L("Canvas (empty)", "Καμβάς (κενός)"),
                suggestion=L(
                    "Drag an Rx Antenna onto the canvas first, then add front-end stages "
                    "(LNA/LNB, Cable, Mixer + LO, IF Amp) and wire them left-to-right.",
                    "Σύρετε πρώτα μια Κεραία Λήψης στον καμβά, έπειτα προσθέστε βαθμίδες "
                    "(LNA/LNB, Καλώδιο, Μίκτη + LO, Ενισχυτή IF) και συνδέστε τες από αριστερά προς τα δεξιά.",
                ),
            )
        )
        return ValidationReport(issues=issues)

    # 1. Structural & Connectivity Checks
    # Ksexwrizoume ANTENNA_BYPASSED apo NO_ANTENNA gia na dwsoume akribh odhgia
    # (Ctrl/Cmd+B epanenergopoihsh anti gia prosthkh neas keraias).
    all_antennas = topology.get_antennas()
    enabled_antennas = [b for b in all_antennas if b.enabled]
    if not enabled_antennas:
        if all_antennas:
            disabled_names = ", ".join(f"'{a.name}'" for a in all_antennas)
            issues.append(
                DiagnosticIssue(
                    code="ANTENNA_BYPASSED",
                    severity=Severity.ERROR,
                    title=L("Rx Antenna Is Bypassed", "Η Κεραία Λήψης Είναι Παρακαμφθείσα"),
                    message=L(
                        f"Rx Antenna {disabled_names} is bypassed, disabling the RF input source "
                        "of the receiver chain.",
                        f"Η Κεραία Λήψης {disabled_names} έχει παρακαμφθεί, απενεργοποιώντας την πηγή RF του δέκτη.",
                    ),
                    block_ids=tuple(a.id for a in all_antennas),
                    blocks_simulation=True,
                    location=L(
                        f"Rx Antenna {disabled_names} (bypassed)",
                        f"Κεραία Λήψης {disabled_names} (παράκαμψη)",
                    ),
                    suggestion=L(
                        "Select the bypassed Rx Antenna on the canvas and press Ctrl/Cmd+B "
                        "(or right-click → Enable Block) to re-enable it.",
                        "Επιλέξτε την κεραία στον καμβά και πατήστε Ctrl/Cmd+B "
                        "(ή δεξί κλικ → Ενεργοποίηση Μπλοκ) για επανενεργοποίηση.",
                    ),
                )
            )
        else:
            issues.append(
                DiagnosticIssue(
                    code="NO_ANTENNA",
                    severity=Severity.ERROR,
                    title=L("Missing Rx Antenna", "Λείπει η Κεραία Λήψης"),
                    message=L(
                        "An enabled Rx Antenna is required as the RF input source of the receiver chain.",
                        "Απαιτείται μια ενεργή Κεραία Λήψης ως πηγή εισόδου RF στην αλυσίδα.",
                    ),
                    blocks_simulation=True,
                    location=L("Canvas (no Rx Antenna)", "Καμβάς (χωρίς Κεραία Λήψης)"),
                    suggestion=L(
                        "Drag an Rx Antenna block from the left palette and wire its "
                        "Signal Out port to the first receiver stage.",
                        "Σύρετε μια Κεραία Λήψης από την αριστερή παλέτα και συνδέστε την έξοδο "
                        "σήματός της στην πρώτη βαθμίδα του δέκτη.",
                    ),
                )
            )
    elif len(enabled_antennas) > 1:
        ant_names = ", ".join(f"'{a.name}'" for a in enabled_antennas)
        issues.append(
            DiagnosticIssue(
                code="MULTIPLE_ANTENNAS",
                severity=Severity.ERROR,
                title=L("Multiple Enabled Rx Antennas", "Πολλαπλές Ενεργές Κεραίες Λήψης"),
                message=L(
                    f"Found {len(enabled_antennas)} enabled Rx Antennas. "
                    "A single-chain cascode receiver expects exactly one active Rx Antenna.",
                    f"Βρέθηκαν {len(enabled_antennas)} ενεργές Κεραίες Λήψης. "
                    "Ένας σειριακός δέκτης απαιτεί ακριβώς μία ενεργή Κεραία Λήψης.",
                ),
                block_ids=tuple(a.id for a in enabled_antennas),
                blocks_simulation=True,
                location=L(f"Active Antennas: {ant_names}", f"Ενεργές Κεραίες: {ant_names}"),
                suggestion=L(
                    "Keep only one active Rx Antenna: delete or bypass (Ctrl/Cmd+B) "
                    "the extra antenna block(s).",
                    "Διατηρήστε μόνο μία ενεργή Κεραία Λήψης: διαγράψτε ή παρακάμψτε (Ctrl/Cmd+B) "
                    "τις επιπλέον κεραίες.",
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

        # LO in signal path -> blocking error giati o LO den einai 2-port RF bathmida
        # kai den exei gain/noise figure gia ton Friis ypologismo.
        if conn.kind == ConnectionKind.SIGNAL:
            if isinstance(src, LocalOscillatorBlock) or isinstance(dst, LocalOscillatorBlock):
                lo_ids = tuple(
                    b.id for b in (src, dst) if isinstance(b, LocalOscillatorBlock)
                )
                issues.append(
                    DiagnosticIssue(
                        code="LO_IN_SIGNAL_PATH",
                        severity=Severity.ERROR,
                        title=L(
                            "Local Oscillator in Main Signal Path",
                            "Τοπικός Ταλαντωτής (LO) στην Κύρια Διαδρομή Σήματος",
                        ),
                        message=L(
                            "Local Oscillators must connect to a Mixer's LO port via an LO link, "
                            "not inline along the main RF/IF signal path.",
                            "Ο Τοπικός Ταλαντωτής πρέπει να συνδέεται στη θύρα LO ενός Μίκτη μέσω γραμμής LO, "
                            "όχι σειριακά πάνω στην κύρια διαδρομή RF/IF.",
                        ),
                        block_ids=tuple(dict.fromkeys((*lo_ids, src.id, dst.id))),
                        blocks_simulation=True,
                        connection_ids=(conn.id,),
                        location=_wire_loc(topology, conn),
                        suggestion=L(
                            "Select and delete this signal wire, reconnect the RF/IF stages without "
                            "the Local Oscillator, and wire the LO's top port to a Mixer's bottom LO port.",
                            "Διαγράψτε αυτή τη σύνδεση σήματος, ενώστε ξανά τις βαθμίδες RF/IF χωρίς τον LO "
                            "και συνδέστε την άνω θύρα του LO στην κάτω θύρα LO του Μίκτη.",
                        ),
                    )
                )
            out_sig_count[src.id] = out_sig_count.get(src.id, 0) + 1
            in_sig_count[dst.id] = in_sig_count.get(dst.id, 0) + 1
        elif conn.kind == ConnectionKind.LO:
            # Ta LO cables syndenoun mono LocalOscillatorBlock -> MixerBlock (oxi LNB,
            # dioti to LNB exei eswteriko LO). Non-blocking gia na fainontai kai ta ypoloipa errors.
            if not isinstance(src, LocalOscillatorBlock) or not isinstance(dst, MixerBlock):
                if isinstance(src, LNBBlock) or isinstance(dst, LNBBlock):
                    lnb_sugg = L(
                        "Delete this wire: an LNB has an internal Local Oscillator (configure LO "
                        "frequency inside the LNB Parameter Inspector). External LO blocks only "
                        "connect to discrete Mixer LO ports.",
                        "Διαγράψτε αυτή τη σύνδεση: το LNB διαθέτει ενσωματωμένο LO (ρυθμίστε τον στον "
                        "Επιθεωρητή του LNB). Οι εξωτερικοί LO συνδέονται μόνο σε διακριτούς Μίκτες.",
                    )
                else:
                    lnb_sugg = L(
                        "Delete this LO wire and connect a Local Oscillator's top LO port "
                        "exclusively to a Mixer's bottom LO port.",
                        "Διαγράψτε τη σύνδεση LO και ενώστε την άνω θύρα ενός LO αποκλειστικά "
                        "με την κάτω θύρα LO ενός Μίκτη.",
                    )
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LO_CONNECTION",
                        severity=Severity.ERROR,
                        title=L("Invalid LO Connection", "Μη Έγκυρη Σύνδεση LO"),
                        message=L(
                            f"LO connection from '{src.name}' to '{dst.name}' is invalid: "
                            "LO ports only connect a Local Oscillator to a Mixer.",
                            f"Η σύνδεση LO από '{src.name}' σε '{dst.name}' δεν είναι έγκυρη: "
                            "οι θύρες LO συνδέουν μόνο Τοπικό Ταλαντωτή σε Μίκτη.",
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

    # H Friis alysida ypothetei seiriako cascode grafhma (in-degree <= 1, out-degree <= 1).
    # Ta branches deixnontai ws ERROR wste na mhn yparksei ambiguity sto active signal path.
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
                title=L(
                    "Signal Branching / Multiple Inputs",
                    "Διακλάδωση Σήματος / Πολλαπλές Είσοδοι",
                ),
                message=L(
                    "A serial cascode chain allows at most one signal input and one signal "
                    "output per block. Remove parallel branches or extra incoming links.",
                    "Μια σειριακή αλυσίδα δέκτη επιτρέπει το πολύ μία είσοδο και μία έξοδο σήματος ανά μπλοκ. "
                    "Αφαιρέστε παράλληλους κλάδους ή επιπλέον γραμμές.",
                ),
                block_ids=tuple(branch_ids),
                blocks_simulation=False,
                connection_ids=branch_conn_ids,
                location=L(f"Branching at {branch_names}", f"Διακλάδωση σε {branch_names}"),
                suggestion=L(
                    "Select and delete (Del/Backspace) the extra parallel signal wire(s) so each "
                    "block has at most one Signal In and one Signal Out.",
                    "Επιλέξτε και διαγράψτε (Del/Backspace) τις επιπλέον παράλληλες συνδέσεις ώστε κάθε "
                    "μπλοκ να έχει μία είσοδο και μία έξοδο.",
                ),
            )
        )

    active_chain = topology.ordered_signal_chain(include_disabled=False)
    active_chain_ids = {b.id for b in active_chain}

    primary_start = enabled_antennas[0].id if enabled_antennas else None
    cycle_edges = _find_all_signal_cycles(topology, primary_start)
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
                title=L("Cycle in Signal Path", "Βρόχος (Κύκλος) στη Διαδρομή Σήματος"),
                message=L(
                    "The RF/IF signal path contains a feedback loop. Remove the cycle to form a serial cascode chain.",
                    "Η διαδρομή RF/IF περιέχει βρόχο ανάδρασης. Αφαιρέστε τον κύκλο για να σχηματιστεί σειριακή αλυσίδα.",
                ),
                block_ids=involved,
                blocks_simulation=True,
                connection_ids=cycle_conn_ids,
                location=L(f"Feedback wire: {edge_desc}", f"Γραμμή ανάδρασης: {edge_desc}"),
                suggestion=L(
                    "Select the highlighted backward wire and press Del/Backspace to break the "
                    "loop so signals flow strictly left-to-right.",
                    "Επιλέξτε τη φωτισμένη ανάστροφη γραμμή και πατήστε Del/Backspace για να σπάσετε "
                    "τον βρόχο.",
                ),
            )
        )

    if enabled_antennas:
        primary_ant = enabled_antennas[0]
        reachable_signal_ids, _ = _walk_reachable_signal(topology, primary_ant.id)

        chain_tail = active_chain[-1] if active_chain else primary_ant
        missing_lo_mixers = [
            b
            for b in active_chain
            if isinstance(b, MixerBlock) and len(lo_to_mixer_sources.get(b.id, [])) == 0
        ]
        has_lnb_in_chain = any(isinstance(b, LNBBlock) for b in active_chain)

        for block in topology.blocks.values():
            if block.enabled and isinstance(block, LocalOscillatorBlock):
                feeds_chain_mixer = any(
                    conn.kind == ConnectionKind.LO
                    and conn.source_id == block.id
                    and conn.target_id in reachable_signal_ids
                    and isinstance(topology.blocks.get(conn.target_id), MixerBlock)
                    for conn in topology.connections
                )
                if not feeds_chain_mixer:
                    if missing_lo_mixers:
                        lo_sugg = L(
                            f"Drag an LO wire from '{block.name}' (top port) to Mixer "
                            f"'{missing_lo_mixers[0].name}' (bottom LO port), or delete the unused LO.",
                            f"Σύρετε γραμμή LO από '{block.name}' (άνω θύρα) στον Μίκτη "
                            f"'{missing_lo_mixers[0].name}' (κάτω θύρα LO) ή διαγράψτε τον ανενεργό LO.",
                        )
                    elif has_lnb_in_chain:
                        lo_sugg = L(
                            "LNBs include an internal LO; delete this standalone LO block unless "
                            "you also insert a discrete Mixer stage.",
                            "Τα LNB περιλαμβάνουν εσωτερικό LO· διαγράψτε αυτόν τον εξωτερικό LO εκτός "
                            "αν προσθέσετε διακριτό Μίκτη.",
                        )
                    else:
                        lo_sugg = L(
                            f"Drag an LO wire from '{block.name}' (top port) to a Mixer's bottom "
                            "LO port, or delete this unused Local Oscillator.",
                            f"Σύρετε γραμμή LO από '{block.name}' (άνω θύρα) στην κάτω θύρα LO ενός Μίκτη "
                            "ή διαγράψτε αυτόν τον LO.",
                        )
                    issues.append(
                        DiagnosticIssue(
                            code="DISCONNECTED_BLOCK",
                            severity=Severity.ERROR,
                            title=L("Unconnected Local Oscillator", "Ασύνδετος Τοπικός Ταλαντωτής (LO)"),
                            message=L(
                                f"Local Oscillator '{block.name}' is not connected to an active Mixer in the signal path.",
                                f"Ο Τοπικός Ταλαντωτής '{block.name}' δεν είναι συνδεδεμένος σε ενεργό Μίκτη.",
                            ),
                            block_ids=(block.id,),
                            blocks_simulation=False,
                            location=L(f"Unconnected LO: '{block.name}'", f"Ασύνδετος LO: '{block.name}'"),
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
                        title=L("Broken / Split Signal Chain", "Διασπασμένη / Κομμένη Αλυσίδα Σήματος"),
                        message=L(
                            f"Downstream group ({names_str}) is disconnected from the main signal "
                            f"chain ending at '{chain_tail.name}'.",
                            f"Η ομάδα ({names_str}) είναι αποσυνδεδεμένη από την κύρια αλυσίδα σήματος "
                            f"που τερματίζει στο '{chain_tail.name}'.",
                        ),
                        block_ids=involved_ids,
                        blocks_simulation=False,
                        location=L(
                            f"Break between '{chain_tail.name}' (Signal Out) and '{head.name}' "
                            f"(Signal In) — {len(comp)} unreached stages",
                            f"Κενό μεταξύ '{chain_tail.name}' (Έξοδος) και '{head.name}' "
                            f"(Είσοδος) — {len(comp)} ασύνδετες βαθμίδες",
                        ),
                        suggestion=L(
                            f"Drag a Signal wire from '{chain_tail.name}' (right port) to "
                            f"'{head.name}' (left port) to bridge the gap, or delete the unused stages.",
                            f"Σύρετε γραμμή σήματος από '{chain_tail.name}' (δεξιά θύρα) στο "
                            f"'{head.name}' (αριστερή θύρα) για να ενώσετε την αλυσίδα.",
                        ),
                    )
                )
            else:
                block = comp[0]
                issues.append(
                    DiagnosticIssue(
                        code="DISCONNECTED_BLOCK",
                        severity=Severity.ERROR,
                        title=L("Disconnected Block", "Αποσυνδεδεμένο Μπλοκ"),
                        message=L(
                            f"Block '{block.name}' is not connected to the main signal path from the Rx Antenna.",
                            f"Το μπλοκ '{block.name}' δεν είναι συνδεδεμένο στην κύρια διαδρομή από την Κεραία Λήψης.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=L(f"Disconnected block: '{block.name}'", f"Αποσυνδεδεμένο: '{block.name}'"),
                        suggestion=L(
                            f"Drag a Signal wire from '{chain_tail.name}' (right port) to "
                            f"'{block.name}' (left port), drop it onto an existing wire to insert "
                            "inline, or delete it.",
                            f"Σύρετε γραμμή σήματος από '{chain_tail.name}' στο '{block.name}', "
                            "αφήστε το πάνω σε υπάρχουσα γραμμή για ενδιάμεση εισαγωγή ή διαγράψτε το.",
                        ),
                    )
                )

        if len(enabled_antennas) == 1 and len(active_chain) == 1:
            issues.append(
                DiagnosticIssue(
                    code="EMPTY_SIGNAL_PATH",
                    severity=Severity.WARNING,
                    title=L("No Downstream Receiver Stages", "Χωρίς Επόμενες Βαθμίδες Δέκτη"),
                    message=L(
                        "Only the Rx Antenna is active. Connect RF/IF stages (LNA, Cable, Mixer, IF Amp) to model receiver noise.",
                        "Μόνο η Κεραία Λήψης είναι ενεργή. Συνδέστε βαθμίδες RF/IF (LNA, Καλώδιο, Μίκτη, Ενισχυτή IF).",
                    ),
                    block_ids=(primary_ant.id,),
                    blocks_simulation=False,
                    location=L(
                        f"Stage #0: '{primary_ant.name}' (no downstream stages)",
                        f"Βαθμίδα #0: '{primary_ant.name}' (χωρίς επόμενες βαθμίδες)",
                    ),
                    suggestion=L(
                        "Drag receiver stages (e.g., LNA or LNB, Cable, Mixer + LO, IF Amplifier) "
                        "onto the canvas and wire them to the antenna's Signal Out port.",
                        "Σύρετε βαθμίδες δέκτη (π.χ. LNA ή LNB, Καλώδιο, Μίκτη + LO, Ενισχυτή IF) "
                        "στον καμβά και συνδέστε τες στην έξοδο της κεραίας.",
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
                    lo_sugg = L(
                        f"Drag an LO wire from '{unconnected_los[0].name}' (top port) to "
                        f"Mixer '{block.name}' (bottom LO port).",
                        f"Σύρετε γραμμή LO από '{unconnected_los[0].name}' (άνω θύρα) στον Μίκτη "
                        f"'{block.name}' (κάτω θύρα LO).",
                    )
                else:
                    lo_sugg = L(
                        f"Drag a Local Oscillator from the palette below Mixer '{block.name}' "
                        "(or wire its top LO port to the Mixer's bottom LO port).",
                        f"Σύρετε έναν Τοπικό Ταλαντωτή (LO) από την παλέτα κάτω από τον Μίκτη '{block.name}' "
                        "και συνδέστε την άνω θύρα LO στην κάτω θύρα LO του Μίκτη.",
                    )
                issues.append(
                    DiagnosticIssue(
                        code="MIXER_MISSING_LO",
                        severity=Severity.ERROR,
                        title=L("Mixer Missing Local Oscillator", "Λείπει Τοπικός Ταλαντωτής (LO) από Μίκτη"),
                        message=L(
                            f"Mixer '{block.name}' has no connected Local Oscillator (LO). "
                            "Attach an LO block to determine IF and image frequencies.",
                            f"Ο Μίκτης '{block.name}' δεν έχει συνδεδεμένο Τοπικό Ταλαντωτή (LO). "
                            "Συνδέστε έναν LO για τον υπολογισμό της IF και της συχνότητας ειδώλου.",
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
                        title=L("Multiple LOs Connected to Mixer", "Πολλαπλοί LO Συνδεδεμένοι σε Μίκτη"),
                        message=L(
                            f"Mixer '{block.name}' has {len(attached_los)} enabled Local Oscillators attached. "
                            "Keep exactly one LO per Mixer.",
                            f"Ο Μίκτης '{block.name}' έχει {len(attached_los)} ενεργούς LO συνδεδεμένους. "
                            "Διατηρήστε ακριβώς έναν LO ανά Μίκτη.",
                        ),
                        block_ids=(block.id,) + tuple(lo.id for lo in attached_los),
                        blocks_simulation=False,
                        connection_ids=tuple(lo_to_mixer_conn_ids.get(block.id, ())),
                        location=f"{_stage_loc(block, active_chain)} (LOs: {lo_names})",
                        suggestion=L(
                            f"Delete extra LO wire(s) feeding '{block.name}' or delete/bypass the "
                            "redundant Local Oscillator block(s) so only one LO remains.",
                            f"Διαγράψτε τις επιπλέον συνδέσεις LO προς '{block.name}' ή παρακάμψτε/διαγράψτε "
                            "τους πλεονάζοντες LO.",
                        ),
                    )
                )

    # 3. Parametric / Non-Physical Value Checks
    for block in topology.blocks.values():
        if not block.enabled:
            continue

        if isinstance(block, RxAntennaBlock):
            if not block.link_budget_enabled and (
                not math.isfinite(block.noise_temp_k) or block.noise_temp_k < 0.0
            ):
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_ANTENNA_TEMP",
                        severity=Severity.ERROR,
                        title=L(
                            "Non-Physical Antenna Noise Temperature",
                            "Μη Φυσική Θερμοκρασία Θορύβου Κεραίας",
                        ),
                        message=L(
                            f"Antenna '{block.name}' noise temperature TA must be >= 0 K (got {block.noise_temp_k}).",
                            f"Η θερμοκρασία θορύβου TA της κεραίας '{block.name}' πρέπει να είναι >= 0 K (τιμή: {block.noise_temp_k}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Antenna Temp TA",
                            f"Μπλοκ '{block.name}' — Θερμοκρασία Κεραίας TA",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set TA >= 0 K (typically 20–150 K) in the Inspector.",
                            f"Επιλέξτε '{block.name}' και ορίστε TA >= 0 K (τυπικά 20–150 K) στον Επιθεωρητή.",
                        ),
                    )
                )
            else:
                try:
                    eff_ta = block.effective_noise_temp_k
                except (ValueError, OverflowError):
                    eff_ta = None
                if eff_ta == 0.0:
                    if block.link_budget_enabled:
                        zero_msg = L(
                            f"Antenna '{block.name}' has TA,eff = 0 K (sky/ground temperatures are 0 K); input SNR is infinite (ideal noiseless source).",
                            f"Η κεραία '{block.name}' έχει TA,eff = 0 K (θερμοκρασίες ουρανού/εδάφους 0 K)· το SNR εισόδου είναι άπειρο.",
                        )
                        zero_sugg = L(
                            f"Increase '{block.name}' Clear-Sky Temp (Tsky) or Ground Temp (Tground) above 0 K in Downlink Link Budget for finite input SNR.",
                            f"Αυξήστε τη Θερμοκρασία Ουρανού (Tsky) ή Εδάφους (Tground) πάνω από 0 K στο '{block.name}' για πεπερασμένο SNR εισόδου.",
                        )
                    else:
                        zero_msg = L(
                            f"Antenna '{block.name}' has TA = 0 K; input SNR is infinite (ideal noiseless source).",
                            f"Η κεραία '{block.name}' έχει TA = 0 K· το SNR εισόδου είναι άπειρο (ιδανική αθόρυβη πηγή).",
                        )
                        zero_sugg = L(
                            f"Set '{block.name}' noise temperature TA > 0 K (e.g., 30–120 K for sky/ground) for finite input SNR.",
                            f"Ορίστε θερμοκρασία κεραίας TA > 0 K στο '{block.name}' (π.χ. 30–120 K) για πεπερασμένο SNR εισόδου.",
                        )
                    issues.append(
                        DiagnosticIssue(
                            code="ZERO_ANTENNA_TEMP",
                            severity=Severity.WARNING,
                            title=L(
                                "Ideal Zero-Kelvin Antenna Temperature",
                                "Ιδανική Θερμοκρασία Κεραίας (0 K)",
                            ),
                            message=zero_msg,
                            block_ids=(block.id,),
                            blocks_simulation=False,
                            location=L(
                                f"Block '{block.name}' — Antenna Temp TA",
                                f"Μπλοκ '{block.name}' — Θερμοκρασία Κεραίας TA",
                            ),
                            suggestion=zero_sugg,
                        )
                    )

            if not math.isfinite(block.bandwidth_hz) or block.bandwidth_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_BANDWIDTH",
                        severity=Severity.ERROR,
                        title=L("Invalid Receiver Bandwidth", "Μη Έγκυρο Εύρος Ζώνης Δέκτη"),
                        message=L(
                            f"Antenna '{block.name}' noise bandwidth B must be > 0 Hz (got {block.bandwidth_hz}).",
                            f"Το εύρος ζώνης θορύβου B της κεραίας '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.bandwidth_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Bandwidth B",
                            f"Μπλοκ '{block.name}' — Εύρος Ζώνης B",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and enter a positive bandwidth B > 0 (e.g., 36 MHz) in the Inspector.",
                            f"Επιλέξτε '{block.name}' και εισαγάγετε θετικό εύρος ζώνης B > 0 (π.χ. 36 MHz) στον Επιθεωρητή.",
                        ),
                    )
                )

            if not math.isfinite(block.rf_freq_hz) or block.rf_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_RF_FREQUENCY",
                        severity=Severity.ERROR,
                        title=L("Invalid RF Carrier Frequency", "Μη Έγκυρη Συχνότητα Φέροντος RF"),
                        message=L(
                            f"Antenna '{block.name}' RF frequency must be > 0 Hz (got {block.rf_freq_hz}).",
                            f"Η συχνότητα RF της κεραίας '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.rf_freq_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — RF Frequency",
                            f"Μπλοκ '{block.name}' — Συχνότητα RF",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set RF frequency > 0 (e.g., 12 GHz) in the Inspector.",
                            f"Επιλέξτε '{block.name}' και ορίστε συχνότητα RF > 0 (π.χ. 12 GHz) στον Επιθεωρητή.",
                        ),
                    )
                )

            if not math.isfinite(block.antenna_loss_db) or block.antenna_loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_LOSS",
                        severity=Severity.ERROR,
                        title=L("Non-Physical Antenna Loss", "Μη Φυσική Απώλεια Κεραίας"),
                        message=L(
                            f"Antenna '{block.name}' internal loss L_A must be >= 0 dB (got {block.antenna_loss_db}).",
                            f"Η εσωτερική απώλεια L_A της κεραίας '{block.name}' πρέπει να είναι >= 0 dB (τιμή: {block.antenna_loss_db}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Internal Loss L_A",
                            f"Μπλοκ '{block.name}' — Εσωτερική Απώλεια L_A",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set internal loss L_A >= 0 dB (typically 0–0.5 dB).",
                            f"Επιλέξτε '{block.name}' και ορίστε εσωτερική απώλεια L_A >= 0 dB (τυπικά 0–0.5 dB).",
                        ),
                    )
                )

            if not math.isfinite(block.antenna_phys_temp_k) or block.antenna_phys_temp_k <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_TEMP",
                        severity=Severity.ERROR,
                        title=L("Non-Physical Antenna Temperature", "Μη Φυσική Θερμοκρασία Κεραίας"),
                        message=L(
                            f"Antenna '{block.name}' physical temperature must be > 0 K (got {block.antenna_phys_temp_k}).",
                            f"Η φυσική θερμοκρασία της κεραίας '{block.name}' πρέπει να είναι > 0 K (τιμή: {block.antenna_phys_temp_k}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Physical Temp T_phys",
                            f"Μπλοκ '{block.name}' — Φυσική Θερμοκρασία T_phys",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                            f"Επιλέξτε '{block.name}' και ορίστε φυσική θερμοκρασία > 0 K (τυπικά 290 K).",
                        ),
                    )
                )

            if block.link_budget_enabled:
                lb_bad_fields: list[str] = []
                if not math.isfinite(block.eirp_dbw):
                    lb_bad_fields.append("EIRP")
                if not math.isfinite(block.slant_range_km) or block.slant_range_km <= 0.0:
                    lb_bad_fields.append("Slant Range")
                if not math.isfinite(block.bit_rate_bps) or block.bit_rate_bps <= 0.0:
                    lb_bad_fields.append("Bit Rate")
                if not math.isfinite(block.required_eb_n0_db):
                    lb_bad_fields.append("Required Eb/N0")
                for loss_name, loss_val in (
                    ("Atm Loss", block.atm_loss_db),
                    ("Rain Fade", block.rain_fade_db),
                    ("Misc Loss", block.misc_loss_db),
                    ("Sky Temp", block.sky_temp_k),
                    ("Ground Temp", block.ground_temp_k),
                    ("Rain Temp", block.rain_temp_k),
                ):
                    if not math.isfinite(loss_val) or loss_val < 0.0:
                        lb_bad_fields.append(loss_name)
                if lb_bad_fields:
                    fields_txt = ", ".join(lb_bad_fields)
                    issues.append(
                        DiagnosticIssue(
                            code="INVALID_LINK_BUDGET_PARAMS",
                            severity=Severity.ERROR,
                            title=L("Invalid Downlink Link Budget Parameter", "Μη Έγκυρη Παράμετρος Ισολογισμού Ζεύξης"),
                            message=L(
                                f"Antenna '{block.name}' has invalid downlink link budget field(s): {fields_txt}.",
                                f"Η κεραία '{block.name}' έχει μη έγκυρες παραμέτρους ισολογισμού ζεύξης: {fields_txt}.",
                            ),
                            block_ids=(block.id,),
                            blocks_simulation=True,
                            location=L(
                                f"Block '{block.name}' — Downlink Link Budget",
                                f"Μπλοκ '{block.name}' — Ισολογισμός Ζεύξης",
                            ),
                            suggestion=L(
                                f"Select '{block.name}' and verify Slant Range > 0 km, Bit Rate > 0 bps, and non-negative atmospheric/rain losses & sky temperatures.",
                                f"Επιλέξτε '{block.name}' και ελέγξτε Απόσταση > 0 km, Ρυθμό Bit > 0 bps και μη αρνητικές απώλειες/θερμοκρασίες.",
                            ),
                        )
                    )
                # Elegxoume an h FSPL einai arnhtikh: otan 4*pi*d*f/c < 1 eimaste sto
                # eggys pedio (near-field) opou den isxyei o typos metadoshs Friis.
                elif (
                    math.isfinite(block.rf_freq_hz)
                    and block.rf_freq_hz > 0.0
                    and math.isfinite(block.slant_range_km)
                    and block.slant_range_km > 0.0
                ):
                    fspl_db = free_space_path_loss_db(
                        block.rf_freq_hz, block.slant_range_km
                    )
                    if not math.isfinite(fspl_db) or fspl_db < 0.0:
                        issues.append(
                            DiagnosticIssue(
                                code="INVALID_LINK_BUDGET_PARAMS",
                                severity=Severity.ERROR,
                                title=L(
                                    "Non-Physical Negative Free-Space Path Loss",
                                    "Μη Φυσική Αρνητική Απώλεια Ελεύθερου Χώρου (FSPL)",
                                ),
                                message=L(
                                    f"Antenna '{block.name}' produces negative FSPL ({fspl_db:.2f} dB) because 4πdf/c < 1 (near-field regime).",
                                    f"Η κεραία '{block.name}' παράγει αρνητική FSPL ({fspl_db:.2f} dB) επειδή 4πdf/c < 1 (περιοχή εγγύς πεδίου).",
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=True,
                                location=L(
                                    f"Block '{block.name}' — Downlink Link Budget",
                                    f"Μπλοκ '{block.name}' — Ισολογισμός Ζεύξης",
                                ),
                                suggestion=L(
                                    f"Select '{block.name}' and increase RF Carrier Frequency or Slant Range so FSPL >= 0 dB (4πdf/c >= 1).",
                                    f"Επιλέξτε '{block.name}' και αυξήστε τη Συχνότητα Φέροντος RF ή την Απόσταση ώστε FSPL >= 0 dB (4πdf/c >= 1).",
                                ),
                            )
                        )

            if not math.isfinite(block.gain_dbi) or not math.isfinite(block.signal_power_dbw):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_ANTENNA_PARAM",
                        severity=Severity.ERROR,
                        title=L("Invalid Antenna Parameter", "Μη Έγκυρη Παράμετρος Κεραίας"),
                        message=L(
                            f"Antenna '{block.name}' gain_dbi and signal_power_dbw must be finite numbers.",
                            f"Οι παράμετροι κέρδους και ισχύος σήματος της κεραίας '{block.name}' πρέπει να είναι πεπερασμένες.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Gain / Signal Power",
                            f"Μπλοκ '{block.name}' — Κέρδος / Ισχύς Σήματος",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and enter finite values for Antenna Gain (dBi) and Signal Power.",
                            f"Επιλέξτε '{block.name}' και εισαγάγετε πεπερασμένες τιμές για Κέρδος (dBi) και Ισχύ Σήματος.",
                        ),
                    )
                )

        elif isinstance(block, CableBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_CABLE_LOSS",
                        severity=Severity.ERROR,
                        title=L("Negative Passive Cable Loss", "Αρνητική Απώλεια Παθητικού Καλωδίου"),
                        message=L(
                            f"Cable '{block.name}' loss must be >= 0 dB (passive lines cannot provide gain; got {block.loss_db} dB).",
                            f"Η απώλεια του καλωδίου '{block.name}' πρέπει να είναι >= 0 dB (παθητική γραμμή δεν δίνει κέρδος· τιμή: {block.loss_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Attenuation Loss",
                            f"Μπλοκ '{block.name}' — Απώλεια Εξασθένησης",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set passive insertion loss >= 0 dB (or use an Amplifier for gain).",
                            f"Επιλέξτε '{block.name}' και ορίστε απώλεια εισαγωγής >= 0 dB (ή χρησιμοποιήστε Ενισχυτή για κέρδος).",
                        ),
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_CABLE_TEMP",
                        severity=Severity.ERROR,
                        title=L("Non-Physical Cable Temperature", "Μη Φυσική Θερμοκρασία Καλωδίου"),
                        message=L(
                            f"Cable '{block.name}' physical temperature must be > 0 K (got {block.physical_temp_k} K).",
                            f"Η φυσική θερμοκρασία του καλωδίου '{block.name}' πρέπει να είναι > 0 K (τιμή: {block.physical_temp_k} K).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Physical Temp",
                            f"Μπλοκ '{block.name}' — Φυσική Θερμοκρασία",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                            f"Επιλέξτε '{block.name}' και ορίστε φυσική θερμοκρασία > 0 K (τυπικά 290 K).",
                        ),
                    )
                )

        elif isinstance(block, BandPassFilterBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_FILTER_LOSS",
                        severity=Severity.ERROR,
                        title=L("Negative Filter Insertion Loss", "Αρνητική Απώλεια Εισαγωγής Φίλτρου"),
                        message=L(
                            f"Band-Pass Filter '{block.name}' insertion loss must be >= 0 dB (got {block.loss_db} dB).",
                            f"Η απώλεια εισαγωγής του Φίλτρου Ζώνης '{block.name}' πρέπει να είναι >= 0 dB (τιμή: {block.loss_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Insertion Loss",
                            f"Μπλοκ '{block.name}' — Απώλεια Εισαγωγής",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set insertion loss >= 0 dB (typically 0.5–3 dB).",
                            f"Επιλέξτε '{block.name}' και ορίστε απώλεια εισαγωγής >= 0 dB (τυπικά 0.5–3 dB).",
                        ),
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_FILTER_TEMP",
                        severity=Severity.ERROR,
                        title=L("Non-Physical Filter Temperature", "Μη Φυσική Θερμοκρασία Φίλτρου"),
                        message=L(
                            f"Band-Pass Filter '{block.name}' physical temperature must be > 0 K (got {block.physical_temp_k} K).",
                            f"Η φυσική θερμοκρασία του Φίλτρου Ζώνης '{block.name}' πρέπει να είναι > 0 K (τιμή: {block.physical_temp_k} K).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Physical Temp",
                            f"Μπλοκ '{block.name}' — Φυσική Θερμοκρασία",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                            f"Επιλέξτε '{block.name}' και ορίστε φυσική θερμοκρασία > 0 K (τυπικά 290 K).",
                        ),
                    )
                )
            if not math.isfinite(block.center_freq_hz) or block.center_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_FREQ",
                        severity=Severity.ERROR,
                        title=L("Invalid Filter Center Frequency", "Μη Έγκυρη Κεντρική Συχνότητα Φίλτρου"),
                        message=L(
                            f"Band-Pass Filter '{block.name}' center frequency must be > 0 Hz (got {block.center_freq_hz}).",
                            f"Η κεντρική συχνότητα του Φίλτρου Ζώνης '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.center_freq_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Center Frequency fc",
                            f"Μπλοκ '{block.name}' — Κεντρική Συχνότητα fc",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set center frequency fc to match the passband carrier.",
                            f"Επιλέξτε '{block.name}' και ρυθμίστε την κεντρική συχνότητα fc στη συχνότητα του φέροντος.",
                        ),
                    )
                )
            if not math.isfinite(block.bandwidth_hz) or block.bandwidth_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_BANDWIDTH",
                        severity=Severity.ERROR,
                        title=L("Invalid Filter Bandwidth", "Μη Έγκυρο Εύρος Ζώνης Φίλτρου"),
                        message=L(
                            f"Band-Pass Filter '{block.name}' bandwidth must be > 0 Hz (got {block.bandwidth_hz}).",
                            f"Το εύρος ζώνης του Φίλτρου Ζώνης '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.bandwidth_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Passband Bandwidth",
                            f"Μπλοκ '{block.name}' — Εύρος Διέλευσης",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and enter a positive passband bandwidth > 0 Hz.",
                            f"Επιλέξτε '{block.name}' και εισαγάγετε θετικό εύρος ζώνης διέλευσης > 0 Hz.",
                        ),
                    )
                )
            if not math.isfinite(block.image_rejection_db) or block.image_rejection_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_FILTER_REJECTION",
                        severity=Severity.ERROR,
                        title=L("Invalid Filter Image Rejection", "Μη Έγκυρη Απόρριψη Ειδώλου Φίλτρου"),
                        message=L(
                            f"Band-Pass Filter '{block.name}' image rejection must be >= 0 dB (got {block.image_rejection_db} dB).",
                            f"Η απόρριψη ειδώλου του Φίλτρου Ζώνης '{block.name}' πρέπει να είναι >= 0 dB (τιμή: {block.image_rejection_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Image Rejection",
                            f"Μπλοκ '{block.name}' — Απόρριψη Ειδώλου",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set stopband image rejection >= 0 dB (typically 30–60 dB).",
                            f"Επιλέξτε '{block.name}' και ορίστε απόρριψη ειδώλου >= 0 dB (τυπικά 30–60 dB).",
                        ),
                    )
                )

        elif isinstance(block, DiplexerOMTBlock):
            if not math.isfinite(block.loss_db) or block.loss_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_DIPLEXER_LOSS",
                        severity=Severity.ERROR,
                        title=L(
                            "Negative Diplexer / OMT Insertion Loss",
                            "Αρνητική Απώλεια Diplexer / OMT",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' Rx insertion loss must be >= 0 dB (got {block.loss_db} dB).",
                            f"Η απώλεια λήψης Rx του Diplexer / OMT '{block.name}' πρέπει να είναι >= 0 dB (τιμή: {block.loss_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Rx Insertion Loss",
                            f"Μπλοκ '{block.name}' — Απώλεια Εισαγωγής Rx",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set Rx insertion loss >= 0 dB (typically 0.2–0.8 dB).",
                            f"Επιλέξτε '{block.name}' και ορίστε απώλεια λήψης >= 0 dB (τυπικά 0.2–0.8 dB).",
                        ),
                    )
                )
            if not math.isfinite(block.physical_temp_k) or block.physical_temp_k <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="NON_PHYSICAL_DIPLEXER_TEMP",
                        severity=Severity.ERROR,
                        title=L(
                            "Non-Physical Diplexer / OMT Temperature",
                            "Μη Φυσική Θερμοκρασία Diplexer / OMT",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' physical temperature must be > 0 K (got {block.physical_temp_k} K).",
                            f"Η φυσική θερμοκρασία του Diplexer / OMT '{block.name}' πρέπει να είναι > 0 K (τιμή: {block.physical_temp_k} K).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Physical Temp",
                            f"Μπλοκ '{block.name}' — Φυσική Θερμοκρασία",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set physical temperature > 0 K (typically 290 K).",
                            f"Επιλέξτε '{block.name}' και ορίστε φυσική θερμοκρασία > 0 K (τυπικά 290 K).",
                        ),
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
                        title=L(
                            "Invalid Polarization Mismatch Angle",
                            "Μη Έγκυρη Γωνία Ασύμφωνης Πόλωσης",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' polarization mismatch angle ψ_p must "
                            f"satisfy 0° <= ψ_p < 90° (got {block.polarization_mismatch_deg}°).",
                            f"Η γωνία απόκλισης πόλωσης ψ_p του '{block.name}' πρέπει να ικανοποιεί "
                            f"0° <= ψ_p < 90° (τιμή: {block.polarization_mismatch_deg}°).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Polarization Mismatch ψ_p",
                            f"Μπλοκ '{block.name}' — Ασυμφωνία Πόλωσης ψ_p",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set ψ_p within [0°, 90°) (0° for aligned polarization).",
                            f"Επιλέξτε '{block.name}' και ορίστε ψ_p εντός [0°, 90°) (0° για ευθυγραμμισμένη πόλωση).",
                        ),
                    )
                )
            if not math.isfinite(block.tx_rx_isolation_db) or block.tx_rx_isolation_db < 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_TX_RX_ISOLATION",
                        severity=Severity.ERROR,
                        title=L("Invalid Tx/Rx Port Isolation", "Μη Έγκυρη Απομόνωση Θυρών Tx/Rx"),
                        message=L(
                            f"Diplexer / OMT '{block.name}' Tx/Rx isolation must be >= 0 dB (got {block.tx_rx_isolation_db} dB).",
                            f"Η απομόνωση Tx/Rx του Diplexer / OMT '{block.name}' πρέπει να είναι >= 0 dB (τιμή: {block.tx_rx_isolation_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Tx/Rx Isolation",
                            f"Μπλοκ '{block.name}' — Απομόνωση Tx/Rx",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set Tx/Rx isolation >= 0 dB (typically 50–80 dB).",
                            f"Επιλέξτε '{block.name}' και ορίστε απομόνωση Tx/Rx >= 0 dB (τυπικά 50–80 dB).",
                        ),
                    )
                )

        elif isinstance(block, ActiveStageBlock):
            if not math.isfinite(block.gain_db):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_GAIN",
                        severity=Severity.ERROR,
                        title=L("Invalid Stage Gain", "Μη Έγκυρο Κέρδος Βαθμίδας"),
                        message=L(
                            f"Stage '{block.name}' gain must be finite (got {block.gain_db} dB).",
                            f"Το κέρδος της βαθμίδας '{block.name}' πρέπει να είναι πεπερασμένο (τιμή: {block.gain_db} dB).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(f"Block '{block.name}' — Gain", f"Μπλοκ '{block.name}' — Κέρδος"),
                        suggestion=L(
                            f"Select '{block.name}' and enter a finite gain value in dB.",
                            f"Επιλέξτε '{block.name}' και εισαγάγετε πεπερασμένη τιμή κέρδους σε dB.",
                        ),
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
                        title=L("Non-Physical Noise Parameter", "Μη Φυσική Παράμετρος Θορύβου"),
                        message=L(
                            f"Stage '{block.name}' must have NF >= 0 dB and Te >= 0 K.",
                            f"Η βαθμίδα '{block.name}' πρέπει να έχει NF >= 0 dB και Te >= 0 K.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Noise Figure / Te",
                            f"Μπλοκ '{block.name}' — Δείκτης Θορύβου NF / Te",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set Noise Figure >= 0 dB (or Noise Temp >= 0 K).",
                            f"Επιλέξτε '{block.name}' και ορίστε NF >= 0 dB (ή θερμοκρασία θορύβου Te >= 0 K).",
                        ),
                    )
                )

            if (block.iip3_dbm is not None and not math.isfinite(block.iip3_dbm)) or (
                block.p1db_in_dbm is not None and not math.isfinite(block.p1db_in_dbm)
            ):
                issues.append(
                    DiagnosticIssue(
                        code="NON_FINITE_LINEARITY",
                        severity=Severity.ERROR,
                        title=L("Non-Finite Linearity Parameter", "Μη Πεπερασμένη Παράμετρος Γραμμικότητας"),
                        message=L(
                            f"Stage '{block.name}' IIP3 and P1dB thresholds must be finite numbers when enabled.",
                            f"Τα όρια IIP3 και P1dB της βαθμίδας '{block.name}' πρέπει να είναι πεπερασμένοι αριθμοί.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — IIP3 / P1dB",
                            f"Μπλοκ '{block.name}' — IIP3 / P1dB",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' in the Inspector and enter finite dBm values for IIP3 / P1dB.",
                            f"Επιλέξτε '{block.name}' στον Επιθεωρητή και εισαγάγετε πεπερασμένες τιμές dBm για IIP3 / P1dB.",
                        ),
                    )
                )
            # Sta pragmatika RF stoixeia (3rd-order weakly nonlinear model) isxyei
            # IIP3 ~ P1dB,in + 9.6 dB. Otan P1dB,in > IIP3 proeidopoioume gia lathos datasheet.
            elif (
                block.iip3_dbm is not None
                and block.p1db_in_dbm is not None
                and block.p1db_in_dbm > block.iip3_dbm
            ):
                issues.append(
                    DiagnosticIssue(
                        code="P1DB_EXCEEDS_IIP3",
                        severity=Severity.WARNING,
                        title=L("Input P1dB Exceeds IIP3", "Το P1dB Εισόδου Υπερβαίνει το IIP3"),
                        message=L(
                            f"Stage '{block.name}' has P1dB,in = {block.p1db_in_dbm:.2f} dBm > IIP3 = {block.iip3_dbm:.2f} dBm. "
                            "For typical RF devices, IIP3 lies ~9–11 dB above P1dB,in.",
                            f"Η βαθμίδα '{block.name}' έχει P1dB,in = {block.p1db_in_dbm:.2f} dBm > IIP3 = {block.iip3_dbm:.2f} dBm. "
                            "Τυπικά στα κυκλώματα RF ισχύει IIP3 ≈ P1dB,in + 10 dB.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=L(
                            f"Block '{block.name}' — IIP3 / P1dB",
                            f"Μπλοκ '{block.name}' — IIP3 / P1dB",
                        ),
                        suggestion=L(
                            f"Check '{block.name}' datasheet specs in the Inspector and ensure IIP3 > P1dB,in (typically IIP3 ≈ P1dB + 9.6 dB).",
                            f"Ελέγξτε τις προδιαγραφές του '{block.name}' στον Επιθεωρητή ώστε IIP3 > P1dB,in (τυπικά IIP3 ≈ P1dB + 9.6 dB).",
                        ),
                    )
                )

            if isinstance(block, LNBBlock) and (
                not math.isfinite(block.lo_freq_hz) or block.lo_freq_hz <= 0.0
            ):
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LNB_LO_FREQUENCY",
                        severity=Severity.ERROR,
                        title=L(
                            "Invalid LNB Internal LO Frequency",
                            "Μη Έγκυρη Συχνότητα Εσωτερικού LO του LNB",
                        ),
                        message=L(
                            f"LNB '{block.name}' internal LO frequency must be > 0 Hz (got {block.lo_freq_hz}).",
                            f"Η εσωτερική συχνότητα LO του LNB '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.lo_freq_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — Internal LO Frequency",
                            f"Μπλοκ '{block.name}' — Συχνότητα Εσωτερικού LO",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set internal LO > 0 Hz (e.g., 10.6 GHz for Ku-band or 5.15 GHz for C-band).",
                            f"Επιλέξτε '{block.name}' και ορίστε εσωτερικό LO > 0 Hz (π.χ. 10.6 GHz για Ku-band ή 5.15 GHz για C-band).",
                        ),
                    )
                )

        elif isinstance(block, LocalOscillatorBlock):
            if not math.isfinite(block.lo_freq_hz) or block.lo_freq_hz <= 0.0:
                issues.append(
                    DiagnosticIssue(
                        code="INVALID_LO_FREQUENCY",
                        severity=Severity.ERROR,
                        title=L("Invalid LO Frequency", "Μη Έγκυρη Συχνότητα LO"),
                        message=L(
                            f"Local Oscillator '{block.name}' frequency must be > 0 Hz (got {block.lo_freq_hz}).",
                            f"Η συχνότητα του Τοπικού Ταλαντωτή '{block.name}' πρέπει να είναι > 0 Hz (τιμή: {block.lo_freq_hz}).",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=True,
                        location=L(
                            f"Block '{block.name}' — LO Frequency",
                            f"Μπλοκ '{block.name}' — Συχνότητα LO",
                        ),
                        suggestion=L(
                            f"Select '{block.name}' and set a positive LO frequency > 0 Hz.",
                            f"Επιλέξτε '{block.name}' και ορίστε θετική συχνότητα LO > 0 Hz.",
                        ),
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
            # To Diplexer/OMT xwrizei Tx/Rx sthn trofodosia keraias: meta apo energo
            # LNA/Mixer den prostateyei pleon to front-end kai prosthetei adika apwleia.
            if seen_lna or seen_lnb or seen_mixer or seen_if:
                issues.append(
                    DiagnosticIssue(
                        code="DIPLEXER_AFTER_ACTIVE_STAGE",
                        severity=Severity.WARNING,
                        title=L(
                            "Diplexer / OMT Placed After Active Stage",
                            "Diplexer / OMT Μετά από Ενεργή Βαθμίδα",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' belongs at the antenna feed ahead of "
                            "the LNA/LNB and Mixer to separate Rx/Tx signals or orthogonal polarizations.",
                            f"Το Diplexer / OMT '{block.name}' ανήκει στην τροφοδοσία της κεραίας πριν από "
                            "τον LNA/LNB και τον Μίκτη για διαχωρισμό σημάτων Rx/Tx ή πολώσεων.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move Diplexer / OMT '{block.name}' directly after the Rx Antenna "
                            "(ahead of LNA/LNB and Mixers) using Alt+Left (Move Left).",
                            f"Μετακινήστε το Diplexer / OMT '{block.name}' αμέσως μετά την Κεραία Λήψης "
                            "(πριν από LNA/LNB και Μίκτες) με Alt+Left (Μετακίνηση Αριστερά).",
                        ),
                    )
                )
            if math.isfinite(block.loss_db) and block.loss_db > 1.5:
                issues.append(
                    DiagnosticIssue(
                        code="HIGH_DIPLEXER_LOSS",
                        severity=Severity.WARNING,
                        title=L(
                            "High Diplexer / OMT Insertion Loss",
                            "Υψηλή Απώλεια Εισαγωγής Diplexer / OMT",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' insertion loss is {block.loss_db:.2f} dB (> 1.5 dB). "
                            "Pre-LNA feed losses directly degrade T_sys and earth-station G/T.",
                            f"Η απώλεια εισαγωγής του Diplexer / OMT '{block.name}' είναι {block.loss_db:.2f} dB (> 1.5 dB). "
                            "Απώλειες πριν τον LNA υποβαθμίζουν άμεσα τα T_sys και G/T.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Select '{block.name}' in the Inspector and reduce Rx insertion loss "
                            "to <= 1.5 dB (typical waveguide OMTs are 0.2–0.8 dB).",
                            f"Επιλέξτε '{block.name}' στον Επιθεωρητή και μειώστε την απώλεια λήψης "
                            "σε <= 1.5 dB (τυπικά κυματοδηγοί OMT έχουν 0.2–0.8 dB).",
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
                        title=L(
                            "High Polarization Mismatch Angle",
                            "Μεγάλη Γωνία Ασύμφωνης Πόλωσης",
                        ),
                        message=L(
                            f"Diplexer / OMT '{block.name}' has polarization mismatch angle "
                            f"ψ_p = {block.polarization_mismatch_deg:.1f}° (> 15°), introducing "
                            f"L_pol = {pol_loss:.2f} dB signal and G/T degradation.",
                            f"Το Diplexer / OMT '{block.name}' έχει απόκλιση πόλωσης ψ_p = "
                            f"{block.polarization_mismatch_deg:.1f}° (> 15°), προκαλώντας εξασθένηση "
                            f"L_pol = {pol_loss:.2f} dB στο σήμα και στο G/T.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Align feed polarization in '{block.name}' (reduce ψ_p toward 0°, "
                            f"ideally <= 15°) in the Inspector to recover up to {pol_loss:.2f} dB of G/T.",
                            f"Ευθυγραμμίστε την πόλωση στο '{block.name}' (μειώστε το ψ_p προς 0°, "
                            f"ιδανικά <= 15°) στον Επιθεωρητή για ανάκτηση έως {pol_loss:.2f} dB σε G/T.",
                        ),
                    )
                )
            if math.isfinite(block.tx_rx_isolation_db) and 0.0 <= block.tx_rx_isolation_db < 40.0:
                issues.append(
                    DiagnosticIssue(
                        code="LOW_TX_RX_ISOLATION",
                        severity=Severity.WARNING,
                        title=L("Low Diplexer Tx/Rx Isolation", "Χαμηλή Απομόνωση Tx/Rx του Diplexer"),
                        message=L(
                            f"Diplexer / OMT '{block.name}' Tx/Rx port isolation is "
                            f"{block.tx_rx_isolation_db:.1f} dB (< 40 dB), risking Tx leakage into the receiver front-end.",
                            f"Η απομόνωση Tx/Rx του Diplexer / OMT '{block.name}' είναι {block.tx_rx_isolation_db:.1f} dB "
                            "(< 40 dB), με κίνδυνο διαρροής εκπομπής Tx στον δέκτη.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Increase Tx/Rx port isolation in '{block.name}' to >= 40 dB "
                            "(typical earth-station diplexers achieve 60–80 dB) in the Inspector.",
                            f"Αυξήστε την απομόνωση Tx/Rx στο '{block.name}' σε >= 40 dB "
                            "(τυπικοί επίγειοι σταθμοί: 60–80 dB) στον Επιθεωρητή.",
                        ),
                    )
                )

        elif isinstance(block, BandPassFilterBlock):
            if math.isfinite(block.loss_db) and block.loss_db > 0.0:
                seen_lossy_bpf = True
            # Klasmatiko euros zwnhs B/fc < 1% sta >=1 GHz apaitei polu ypshlo Q
            # (dyskola/akriba RF filtra). Praktika to steno channel filtering ginetai sthn IF.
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
                        title=L(
                            "Very Narrow Fractional Bandwidth at RF",
                            "Πολύ Στενό Κλασματικό Εύρος Ζώνης στα RF",
                        ),
                        message=L(
                            f"Band-Pass Filter '{block.name}' at {format_frequency(block.center_freq_hz)} "
                            f"has fractional bandwidth B/fc = {frac_pct:.2f}% (< 1%). Practical narrowband channel "
                            "filtering (< 1% B/fc) normally requires downconversion to IF first.",
                            f"Το Φίλτρο '{block.name}' στα {format_frequency(block.center_freq_hz)} "
                            f"έχει κλασματικό εύρος B/fc = {frac_pct:.2f}% (< 1%). Τόσο στενή επιλογή καναλιού "
                            "υλοποιείται πρακτικά μετά τον υποβιβασμό σε IF.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Widen '{block.name}' passband above 1% of fc at RF (e.g., >= "
                            f"{format_frequency(0.01 * block.center_freq_hz)}), or move narrowband "
                            "channel filtering to an IF stage after downconversion.",
                            f"Διευρύνετε τη ζώνη διέλευσης του '{block.name}' πάνω από 1% του fc στα RF "
                            f"(>= {format_frequency(0.01 * block.center_freq_hz)}) ή μεταφέρετε το στενό φιλτράρισμα σε IF.",
                        ),
                    )
                )

        elif isinstance(block, LNABlock):
            seen_lna = True
            lna_ids.append(block.id)
            # Kata Friis, opoia apwleia/thorybos prohgeitai tou LNA den diaireitai me to G_LNA,
            # opote to LNA_AFTER_IF / LNA_AFTER_MIXER ektokeyei to NF_comp (non-blocking ERROR
            # wste o xrhsths na dei live thn katastroph).
            if seen_if:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_IF",
                        severity=Severity.ERROR,
                        title=L("Misplaced LNA After IF Stage", "Εσφαλμένη Θέση LNA Μετά από Βαθμίδα IF"),
                        message=L(
                            f"LNA '{block.name}' is placed after an IF Amplifier stage. "
                            "Under Friis' formula, upstream losses and high IF/Mixer noise are no longer "
                            "suppressed by LNA gain—severely degrading composite Noise Figure—and the LNA "
                            "is exposed to frequency mismatch and risk of saturation / overdrive from "
                            "already-amplified IF signal levels.",
                            f"Ο LNA '{block.name}' βρίσκεται μετά από Ενισχυτή IF. "
                            "Κατά τον τύπο Friis, οι προηγούμενες απώλειες και ο θόρυβος Μίκτη/IF δεν "
                            "καταστέλλονται από το κέρδος του LNA—υποβαθμίζοντας δραματικά το NF_comp—ενώ ο LNA "
                            "κινδυνεύει από ασυμφωνία συχνότητας και κόρο/υπερφόρτωση.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move LNA '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so its gain suppresses downstream noise.",
                            f"Μετακινήστε τον LNA '{block.name}' {front_end_hint} με Alt+Left "
                            "ή επανασυνδέστε τον ώστε το κέρδος του να καταστέλλει τον θόρυβο των επόμενων βαθμίδων.",
                        ),
                    )
                )
            elif seen_mixer:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_MIXER",
                        severity=Severity.ERROR,
                        title=L("Misplaced LNA After Mixer", "Εσφαλμένη Θέση LNA Μετά από Μίκτη"),
                        message=L(
                            f"LNA '{block.name}' is placed after a frequency Mixer stage. "
                            "Because the Mixer's conversion loss and noise temperature appear before LNA gain, "
                            "system Noise Figure F_comp degrades dramatically, and the RF LNA faces IF "
                            "frequency mismatch and potential overdrive if preceded by gain.",
                            f"Ο LNA '{block.name}' βρίσκεται μετά από Μίκτη. "
                            "Οι απώλειες και ο θόρυβος του Μίκτη προηγούνται του κέρδους LNA, επιδεινώνοντας "
                            "δραματικά το F_comp, ενώ ο RF LNA δέχεται σήμα συχνότητας IF.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move LNA '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so it amplifies RF before frequency conversion.",
                            f"Μετακινήστε τον LNA '{block.name}' {front_end_hint} με Alt+Left "
                            "ώστε να ενισχύει το σήμα RF πριν τη μίξη.",
                        ),
                    )
                )
            elif seen_lossy_cable:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_AFTER_LOSSY_LINE",
                        severity=Severity.WARNING,
                        title=L("LNA Placed After Lossy Cable", "LNA Τοποθετημένος Μετά από Καλώδιο Απωλειών"),
                        message=L(
                            f"LNA '{block.name}' is placed after a lossy transmission line. "
                            "A preceding feeder of loss L adds (L - 1)*T_phys noise and multiplies the LNA "
                            "noise contribution by L, degrading T_sys and G/T. Mount the LNA directly at the "
                            "antenna output when physically possible.",
                            f"Ο LNA '{block.name}' είναι μετά από καλώδιο απωλειών. "
                            "Προηγούμενο καλώδιο απώλειας L προσθέτει θόρυβο (L - 1)·T_phys και πολλαπλασιάζει "
                            "τη συνεισφορά του LNA επί L, μειώνοντας το G/T. Τοποθετήστε τον LNA στην κεραία.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Swap LNA '{block.name}' ahead of the feeder cable ({front_end_hint}) "
                            "using Alt+Left (Move Left) to minimize feeder noise penalty.",
                            f"Μεταφέρετε τον LNA '{block.name}' πριν από το καλώδιο ({front_end_hint}) "
                            "με Alt+Left για ελαχιστοποίηση του θορύβου γραμμής.",
                        ),
                    )
                )

            if seen_lossy_bpf:
                issues.append(
                    DiagnosticIssue(
                        code="BPF_BEFORE_LNA",
                        severity=Severity.INFO,
                        title=L("Pre-LNA Band-Pass Filter Tradeoff", "Συμβιβασμός Φίλτρου BPF Πριν τον LNA"),
                        message=L(
                            f"A lossy Band-Pass Filter precedes LNA '{block.name}'. While preselection protects "
                            "against out-of-band interference, its insertion loss adds directly to T_sys before LNA gain.",
                            f"Ένα φίλτρο ζώνης με απώλειες προηγείται του LNA '{block.name}'. Προστατεύει από "
                            "εκτός ζώνης παρεμβολές, αλλά η απώλειά του προστίθεται άμεσα στο T_sys πριν το κέρδος του LNA.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Unless strong out-of-band interference requires preselection, consider placing "
                            f"the Band-Pass Filter after LNA '{block.name}' (before the Mixer) to lower T_sys.",
                            f"Αν δεν απαιτείται ισχυρή προ-επιλογή παρεμβολών, εξετάστε να τοποθετήσετε "
                            f"το Φίλτρο Ζώνης μετά τον LNA '{block.name}' (πριν τον Μίκτη) για χαμηλότερο T_sys.",
                        ),
                    )
                )

            # LNA specification sanity check
            lna_nf_bad = False
            try:
                lna_nf_bad = block.get_noise_figure_db() > 6.0
            except (ValueError, OverflowError):
                pass
            if (math.isfinite(block.gain_db) and block.gain_db <= 0.0) or lna_nf_bad:
                issues.append(
                    DiagnosticIssue(
                        code="LNA_SANITY_CHECK",
                        severity=Severity.WARNING,
                        title=L("Unusual LNA Specifications", "Ασυνήθιστες Προδιαγραφές LNA"),
                        message=L(
                            f"LNA '{block.name}' has gain <= 0 dB or NF > 6 dB, which defeats the purpose "
                            "of a Low Noise Amplifier.",
                            f"Ο LNA '{block.name}' έχει κέρδος <= 0 dB ή NF > 6 dB, τιμές ασύμβατες με "
                            "Ενισχυτή Χαμηλού Θορύβου.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Select '{block.name}' in the Inspector and set positive gain "
                            "(typically 15–30 dB) and low noise figure (<= 6 dB, ideally 0.5–2 dB).",
                            f"Επιλέξτε '{block.name}' στον Επιθεωρητή και ορίστε θετικό κέρδος "
                            "(τυπικά 15–30 dB) και χαμηλό NF (<= 6 dB, ιδανικά 0.5–2 dB).",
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
                        title=L("Misplaced LNB After IF Stage", "Εσφαλμένη Θέση LNB Μετά από Βαθμίδα IF"),
                        message=L(
                            f"LNB '{block.name}' is placed after an IF Amplifier stage. "
                            "An LNB integrates the front-end LNA and RF-to-IF downconverter and must sit "
                            "directly at the antenna feed before long IFL cabling and IF amplification.",
                            f"Το LNB '{block.name}' βρίσκεται μετά από Ενισχυτή IF. "
                            "Το LNB ενσωματώνει LNA και υποβιβασμό RF→IF και πρέπει να τοποθετείται "
                            "απευθείας στη χοάνη της κεραίας πριν το καλώδιο IFL.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move LNB '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or by rewiring so it amplifies and downconverts at the antenna feed.",
                            f"Μετακινήστε το LNB '{block.name}' {front_end_hint} με Alt+Left "
                            "ώστε να ενισχύει και να υποβιβάζει αμέσως στην κεραία.",
                        ),
                    )
                )
            elif seen_mixer:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_AFTER_MIXER",
                        severity=Severity.ERROR,
                        title=L("Misplaced LNB After Mixer", "Εσφαλμένη Θέση LNB Μετά από Μίκτη"),
                        message=L(
                            f"LNB '{block.name}' is placed after a frequency Mixer stage. "
                            "Because the LNB acts as both the low-noise RF preamplifier and first downconverter, "
                            "upstream conversion losses severely degrade composite Noise Figure.",
                            f"Το LNB '{block.name}' βρίσκεται μετά από Μίκτη. "
                            "Εφόσον το LNB λειτουργεί ως προενισχυτής RF και πρώτος υποβιβαστής, οι προηγούμενες "
                            "απώλειες μετατροπής επιδεινώνουν σοβαρά το NF_comp.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move LNB '{block.name}' {front_end_hint} using Alt+Left (Move Left) "
                            "or remove the redundant upstream Mixer.",
                            f"Μετακινήστε το LNB '{block.name}' {front_end_hint} με Alt+Left "
                            "ή αφαιρέστε τον πλεονάζοντα Μίκτη πριν από αυτό.",
                        ),
                    )
                )
            elif seen_lossy_cable:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_AFTER_LOSSY_LINE",
                        severity=Severity.WARNING,
                        title=L("LNB Placed After Lossy Cable", "LNB Μετά από Καλώδιο Απωλειών"),
                        message=L(
                            f"LNB '{block.name}' is placed after a lossy transmission line. "
                            "Mount the LNB directly behind the feed/OMT ahead of long IFL coax runs.",
                            f"Το LNB '{block.name}' βρίσκεται μετά από γραμμή απωλειών. "
                            "Τοποθετήστε το LNB αμέσως μετά το feed/OMT και πριν από μεγάλα καλώδια IFL.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Swap LNB '{block.name}' ahead of the feeder cable ({front_end_hint}) "
                            "using Alt+Left (Move Left) so the cable carries amplified IF instead of raw RF.",
                            f"Μεταφέρετε το LNB '{block.name}' πριν το καλώδιο ({front_end_hint}) με Alt+Left "
                            "ώστε το καλώδιο να μεταφέρει ενισχυμένη IF αντί για ασθενές RF.",
                        ),
                    )
                )

            if seen_lossy_bpf:
                issues.append(
                    DiagnosticIssue(
                        code="BPF_BEFORE_LNA",
                        severity=Severity.INFO,
                        title=L("Pre-LNB Band-Pass Filter Tradeoff", "Συμβιβασμός Φίλτρου BPF Πριν το LNB"),
                        message=L(
                            f"A lossy Band-Pass Filter precedes LNB '{block.name}'. Its insertion loss "
                            "adds (L - 1)*T_phys directly to T_sys ahead of LNB gain.",
                            f"Φίλτρο ζώνης με απώλειες προηγείται του LNB '{block.name}'. Η απώλεια εισαγωγής του "
                            "προσθέτει (L - 1)·T_phys απευθείας στο T_sys πριν το κέρδος του LNB.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Keep pre-LNB filter insertion loss as low as possible, or use an IF channel "
                            f"filter after LNB '{block.name}' (moving an RF filter after an LNB requires retuning it to IF).",
                            f"Διατηρήστε ελάχιστη απώλεια πριν το LNB ή χρησιμοποιήστε φίλτρο IF μετά το LNB '{block.name}'.",
                        ),
                    )
                )

            lnb_nf_bad = False
            try:
                lnb_nf_bad = block.get_noise_figure_db() > 6.0
            except (ValueError, OverflowError):
                pass
            if (math.isfinite(block.gain_db) and block.gain_db <= 0.0) or lnb_nf_bad:
                issues.append(
                    DiagnosticIssue(
                        code="LNB_SANITY_CHECK",
                        severity=Severity.WARNING,
                        title=L("Unusual LNB Specifications", "Ασυνήθιστες Προδιαγραφές LNB"),
                        message=L(
                            f"LNB '{block.name}' has gain <= 0 dB or NF > 6 dB, which is non-typical "
                            "for a satellite Low-Noise Block downconverter.",
                            f"Το LNB '{block.name}' έχει κέρδος <= 0 dB ή NF > 6 dB, ασυνήθιστες τιμές "
                            "για δορυφορικό LNB.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Select '{block.name}' in the Inspector and set positive conversion gain "
                            "(typically 50–60 dB) and low noise figure (<= 6 dB, ideally 0.5–1.5 dB).",
                            f"Επιλέξτε '{block.name}' στον Επιθεωρητή και ορίστε κέρδος μετατροπής "
                            "(τυπικά 50–60 dB) και χαμηλό NF (<= 6 dB, ιδανικά 0.5–1.5 dB).",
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
            # Elegxoume kai `not seen_mixer` wste sto dual-conversion o IF1 amp metaksy
            # Mixer 1 kai Mixer 2 na mhn xtypaei lathos warning.
            if not seen_mixer and any(
                isinstance(later, (MixerBlock, LNBBlock)) for later in stages[idx + 1:]
            ):
                issues.append(
                    DiagnosticIssue(
                        code="IF_AMP_BEFORE_MIXER",
                        severity=Severity.WARNING,
                        title=L("IF Amplifier Before Mixer", "Ενισχυτής IF Πριν από Μίκτη"),
                        message=L(
                            f"IF Amplifier '{block.name}' precedes a frequency Mixer stage. "
                            "IF amplification normally follows downconversion to operate at intermediate frequency.",
                            f"Ο Ενισχυτής IF '{block.name}' προηγείται σταδίου Μίκτη. "
                            "Η ενίσχυση IF ακολουθεί κανονικά τον υποβιβασμό συχνότητας.",
                        ),
                        block_ids=(block.id,),
                        blocks_simulation=False,
                        location=loc,
                        suggestion=L(
                            f"Move IF Amplifier '{block.name}' downstream after the first Mixer or LNB "
                            "using Alt+Right (Move Right) or by rewiring.",
                            f"Μετακινήστε τον Ενισχυτή IF '{block.name}' μετά τον πρώτο Μίκτη ή LNB "
                            "με Alt+Right (Μετακίνηση Δεξιά) ή επανασύνδεση.",
                        ),
                    )
                )

    if seen_lna and seen_lnb:
        issues.append(
            DiagnosticIssue(
                code="LNB_AND_LNA_REDUNDANT",
                severity=Severity.INFO,
                title=L(
                    "Discrete LNA Combined with Integrated LNB",
                    "Συνδυασμός Ξεχωριστού LNA με Ενσωματωμένο LNB",
                ),
                message=L(
                    "Both a standalone LNA and an LNB are active in this chain. Note that an LNB "
                    "already incorporates an RF LNA stage; verify total front-end gain against saturation limits.",
                    "Υπάρχουν ενεργοί τόσο αυτόνομος LNA όσο και LNB. Το LNB ενσωματώνει ήδη "
                    "βαθμίδα LNA· ελέγξτε το συνολικό κέρδος έναντι ορίων κόρου.",
                ),
                block_ids=tuple(lna_ids + lnb_ids),
                blocks_simulation=False,
                location=L("Receiver Front-End (LNA + LNB)", "Εμπρόσθιο Τμήμα Δέκτη (LNA + LNB)"),
                suggestion=L(
                    "Unless modeling an external pre-LNA feeding an LNB, bypass (Ctrl/Cmd+B) or "
                    "remove the standalone LNA to avoid redundant gain and saturation risk.",
                    "Εκτός αν προσομοιώνετε εξωτερικό προενισχυτή πριν το LNB, παρακάμψτε (Ctrl/Cmd+B) "
                    "ή αφαιρέστε τον αυτόνομο LNA.",
                ),
            )
        )

    if len(lna_ids) > 1:
        lna_names = ", ".join(f"'{topology.blocks[bid].name}'" for bid in lna_ids)
        issues.append(
            DiagnosticIssue(
                code="MULTIPLE_LNAS_INFO",
                severity=Severity.INFO,
                title=L(
                    "Multiple Active LNAs in Signal Chain",
                    "Πολλαπλοί Ενεργοί LNA στην Αλυσίδα",
                ),
                message=L(
                    f"Chain has {len(lna_ids)} active LNAs ({lna_names}). Under Friis' formula, "
                    "a single front-end LNA normally dominates noise suppression while adding a second "
                    "LNA gives minimal noise improvement and increases saturation risk.",
                    f"Η αλυσίδα περιέχει {len(lna_ids)} ενεργούς LNA ({lna_names}). Κατά Friis, "
                    "ένας μόνο LNA εισόδου καθορίζει την καταστολή θορύβου, ενώ δεύτερος LNA "
                    "προσφέρει ελάχιστη βελτίωση και αυξάνει τον κίνδυνο κόρου.",
                ),
                block_ids=tuple(lna_ids),
                blocks_simulation=False,
                location=L(
                    f"Signal Chain ({len(lna_ids)} LNAs: {lna_names})",
                    f"Αλυσίδα Σήματος ({len(lna_ids)} LNA: {lna_names})",
                ),
                suggestion=L(
                    "Verify whether the second LNA is intentional; normally keep one low-noise front-end "
                    "LNA and place additional gain in an IF Amplifier after downconversion.",
                    "Επιβεβαιώστε αν ο δεύτερος LNA είναι σκόπιμος· συνήθως διατηρείται ένας LNA εισόδου "
                    "και η επιπλέον ενίσχυση γίνεται σε Ενισχυτή IF.",
                ),
            )
        )

    # 5. Overdrive, Passband, Image-Rejection & Frequency Conversion Checks
    # Trexoume thn arithmhtikh analysh mono otan den yparxei blocking error (blocks_simulation=True)
    # wste na elegksoume Pin,max overdrive, image rejection, P1dB compression kai link margin.
    if not any(i.blocks_simulation for i in issues):
        try:
            result = analyze_topology(topology, compute_lna_comparison=False)
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            result = None
            issues.append(
                DiagnosticIssue(
                    code="SIMULATION_NUMERIC_ERROR",
                    severity=Severity.ERROR,
                    title=L(
                        "Simulation Numerical Overflow / Invalid Parameters",
                        "Αριθμητική Υπερχείλιση / Μη Έγκυρες Παράμετροι Προσομοίωσης",
                    ),
                    message=L(
                        f"Receiver chain analysis could not complete: {exc}",
                        f"Η ανάλυση της αλυσίδας δέκτη δεν μπόρεσε να ολοκληρωθεί: {exc}",
                    ),
                    blocks_simulation=True,
                    location=L("Receiver Chain Simulation", "Προσομοίωση Αλυσίδας Δέκτη"),
                    suggestion=L(
                        "Check for extreme gain/loss/noise values or out-of-range link budget parameters in the Inspector.",
                        "Ελέγξτε για ακραίες τιμές κέρδους/απωλειών/θορύβου ή παραμέτρων ισολογισμού ζεύξης στον Επιθεωρητή.",
                    ),
                )
            )

        if result is not None:
            # Kratame ta BPFs ths trexousas zwnhs syxnothtas: meta apo kathe Mixer/LNB
            # h lista katharizei (reset) giati h epomenh zwnh einai pleon IF/IF2.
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
                            od_sugg = L(
                                f"Move {label} '{block.name}' {front_end_hint}, or reduce upstream "
                                f"gain / insert >= {excess_db:.2f} dB of attenuation before it "
                                f"(current input exceeds limit by {excess_db:.2f} dB).",
                                f"Μετακινήστε το {label} '{block.name}' {front_end_hint}, ή μειώστε το "
                                f"προηγούμενο κέρδος / προσθέστε >= {excess_db:.2f} dB εξασθένηση "
                                f"(υπέρβαση ορίου κατά {excess_db:.2f} dB).",
                            )
                        else:
                            od_sugg = L(
                                f"Reduce incoming signal level or insert >= {excess_db:.2f} dB of "
                                f"front-end attenuation before '{block.name}' (or verify its Max Input "
                                f"Power rating in the Inspector; exceeded by {excess_db:.2f} dB).",
                                f"Μειώστε τη στάθμη εισόδου ή προσθέστε >= {excess_db:.2f} dB εξασθένηση "
                                f"πριν το '{block.name}' (ή ελέγξτε το όριο Max Input Power στον Επιθεωρητή· "
                                f"υπέρβαση κατά {excess_db:.2f} dB).",
                            )
                        issues.append(
                            DiagnosticIssue(
                                code="LNB_OVERDRIVE_RISK" if is_lnb else "LNA_OVERDRIVE_RISK",
                                severity=Severity.ERROR,
                                title=L(
                                    f"{label} Input Overdrive / Saturation Risk",
                                    f"Κίνδυνος Υπερφόρτωσης / Κόρου Εισόδου {label}",
                                ),
                                message=L(
                                    f"Signal power entering {label} '{block.name}' is {in_dbm:.2f} dBm, "
                                    f"exceeding its max input limit of {block.max_input_power_dbm:.2f} dBm. "
                                    "This risks nonlinear compression, intermodulation, and saturation.",
                                    f"Η ισχύς εισόδου στο {label} '{block.name}' είναι {in_dbm:.2f} dBm, "
                                    f"υπερβαίνοντας το μέγιστο όριο {block.max_input_power_dbm:.2f} dBm "
                                    "(κίνδυνος μη γραμμικής συμπίεσης και κόρου).",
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
                                title=L(
                                    "Signal Frequency Outside Filter Passband",
                                    "Συχνότητα Σήματος Εκτός Ζώνης Διέλευσης Φίλτρου",
                                ),
                                message=L(
                                    f"Signal entering Band-Pass Filter '{block.name}' is at "
                                    f"{format_frequency(stage_metric.input_freq_hz)}, outside its passband "
                                    f"[{format_frequency(f_lo)}, {format_frequency(f_hi)}].",
                                    f"Το σήμα εισόδου στο Φίλτρο Ζώνης '{block.name}' είναι στα "
                                    f"{format_frequency(stage_metric.input_freq_hz)}, εκτός της ζώνης "
                                    f"[{format_frequency(f_lo)}, {format_frequency(f_hi)}].",
                                ),
                                block_ids=(block.id,),
                                blocks_simulation=False,
                                location=loc,
                                suggestion=L(
                                    f"Select '{block.name}' in the Inspector and tune its center "
                                    f"frequency fc to {format_frequency(stage_metric.input_freq_hz)} "
                                    "(or widen its passband to cover the incoming carrier).",
                                    f"Επιλέξτε '{block.name}' στον Επιθεωρητή και συντονίστε το fc στα "
                                    f"{format_frequency(stage_metric.input_freq_hz)} "
                                    "(ή διευρύνετε το εύρος ζώνης).",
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

                    if stage_metric.image_freq_hz is not None and stage_metric.output_freq_hz > 0.0:
                        effective_bpfs = [
                            bpf
                            for bpf in bpfs_in_current_band
                            if math.isfinite(bpf.image_rejection_db)
                            and bpf.image_rejection_db > 0.0
                        ]
                        if not effective_bpfs:
                            if bpfs_in_current_band:
                                bpf_names = ", ".join(
                                    f"'{b.name}'" for b in bpfs_in_current_band
                                )
                                issues.append(
                                    DiagnosticIssue(
                                        code="MIXER_NO_IMAGE_FILTER",
                                        severity=Severity.INFO,
                                        title=L(
                                            "No Pre-Mixer Image-Reject Filter",
                                            "Χωρίς Φίλτρο Απόρριψης Ειδώλου Πριν τον Μίκτη",
                                        ),
                                        message=L(
                                            f"Mixer '{block.name}' has preceding Band-Pass Filter(s) "
                                            f"{bpf_names}, but all are set to 0.0 dB image rejection, "
                                            f"providing no suppression of image-band noise at "
                                            f"{format_frequency(stage_metric.image_freq_hz)}.",
                                            f"Ο Μίκτης '{block.name}' έχει προηγούμενο Φίλτρο Ζώνης "
                                            f"{bpf_names}, αλλά με απόρριψη ειδώλου 0.0 dB, οπότε δεν "
                                            f"παρέχεται απόρριψη του θορύβου ειδώλου στα "
                                            f"{format_frequency(stage_metric.image_freq_hz)}.",
                                        ),
                                        block_ids=(block.id,)
                                        + tuple(b.id for b in bpfs_in_current_band),
                                        blocks_simulation=False,
                                        location=f"{loc} + " + L("Filter", "Φίλτρο") + f" {bpf_names}",
                                        suggestion=L(
                                            f"Select {bpf_names} in the Inspector and set Image Rejection "
                                            f"> 0 dB (typically 30–60 dB), or drop an image-reject "
                                            f"Band-Pass Filter tuned to {format_frequency(stage_metric.input_freq_hz)} "
                                            f"ahead of '{block.name}'.",
                                            f"Επιλέξτε {bpf_names} στον Επιθεωρητή και ορίστε Απόρριψη "
                                            f"Ειδώλου > 0 dB (τυπικά 30–60 dB), ή εισάγετε Φίλτρο Ζώνης "
                                            f"συντονισμένο στα {format_frequency(stage_metric.input_freq_hz)} "
                                            f"πριν τον '{block.name}'.",
                                        ),
                                    )
                                )
                            else:
                                issues.append(
                                    DiagnosticIssue(
                                        code="MIXER_NO_IMAGE_FILTER",
                                        severity=Severity.INFO,
                                        title=L(
                                            "No Pre-Mixer Image-Reject Filter",
                                            "Χωρίς Φίλτρο Απόρριψης Ειδώλου Πριν τον Μίκτη",
                                        ),
                                        message=L(
                                            f"Mixer '{block.name}' has no preceding Band-Pass Filter in its input band "
                                            f"to suppress image-band noise at {format_frequency(stage_metric.image_freq_hz)}.",
                                            f"Ο Μίκτης '{block.name}' δεν έχει προηγούμενο Φίλτρο Ζώνης στην είσοδό του "
                                            f"για να απορρίψει τον θόρυβο ειδώλου στα {format_frequency(stage_metric.image_freq_hz)}.",
                                        ),
                                        block_ids=(block.id,),
                                        blocks_simulation=False,
                                        location=loc,
                                        suggestion=L(
                                            f"To reject image noise at {format_frequency(stage_metric.image_freq_hz)}, "
                                            f"drop a Band-Pass Filter onto the wire ahead of '{block.name}' "
                                            f"tuned to {format_frequency(stage_metric.input_freq_hz)}.",
                                            f"Για απόρριψη του ειδώλου στα {format_frequency(stage_metric.image_freq_hz)}, "
                                            f"εισάγετε Φίλτρο Ζώνης πριν τον '{block.name}' συντονισμένο στα "
                                            f"{format_frequency(stage_metric.input_freq_hz)}.",
                                        ),
                                    )
                                )
                        # An estw kai ena BPF prin ton mikth aporriptei th f_img (>0 dB rejection),
                        # den xtypaei warning. Xtypaei mono otan OLA ta energa BPFs afinoun th f_img na perasei
                        # (~3 dB epideinwsh apo image-band noise foldover).
                        elif all(
                            bpf.contains_frequency(stage_metric.image_freq_hz)
                            for bpf in effective_bpfs
                        ):
                            max_safe_bw = 2.0 * abs(
                                stage_metric.input_freq_hz - stage_metric.image_freq_hz
                            )
                            rec_bw = max(result.bandwidth_hz, 0.5 * max_safe_bw)
                            if rec_bw >= max_safe_bw:
                                rec_bw = 0.5 * max_safe_bw
                            bpf_names = ", ".join(f"'{b.name}'" for b in effective_bpfs)
                            issues.append(
                                DiagnosticIssue(
                                    code="BPF_PASSES_IMAGE_FREQ",
                                    severity=Severity.WARNING,
                                    title=L(
                                        "Image Frequency Inside Filter Passband",
                                        "Συχνότητα Ειδώλου Εντός Ζώνης Διέλευσης Φίλτρου",
                                    ),
                                    message=L(
                                        f"Mixer '{block.name}' image response at "
                                        f"{format_frequency(stage_metric.image_freq_hz)} passes through the "
                                        "preceding Band-Pass Filter(s), causing ~3 dB image-band noise degradation.",
                                        f"Η απόκριση ειδώλου του Μίκτη '{block.name}' στα "
                                        f"{format_frequency(stage_metric.image_freq_hz)} διέρχεται από το "
                                        "προηγούμενο Φίλτρο Ζώνης, προκαλώντας ~3 dB υποβάθμιση θορύβου.",
                                    ),
                                    block_ids=(block.id,) + tuple(b.id for b in effective_bpfs),
                                    blocks_simulation=False,
                                    location=f"{loc} + " + L("Filter", "Φίλτρο") + f" {bpf_names}",
                                    suggestion=L(
                                        f"Select {bpf_names} in the Inspector, center fc at "
                                        f"{format_frequency(stage_metric.input_freq_hz)}, and narrow its "
                                        f"bandwidth below {format_frequency(max_safe_bw)} (e.g., ~"
                                        f"{format_frequency(rec_bw)}) so {format_frequency(stage_metric.image_freq_hz)} "
                                        "is rejected.",
                                        f"Επιλέξτε {bpf_names} στον Επιθεωρητή, κεντράρετε το fc στα "
                                        f"{format_frequency(stage_metric.input_freq_hz)} και μειώστε το εύρος "
                                        f"ζώνης κάτω από {format_frequency(max_safe_bw)} (π.χ. ~{format_frequency(rec_bw)}) "
                                        f"ώστε να απορρίπτεται το {format_frequency(stage_metric.image_freq_hz)}.",
                                    ),
                                )
                            )
                    bpfs_in_current_band = []

                elif isinstance(block, MixerBlock):
                    # Mixer without LO still resets current frequency band boundary
                    bpfs_in_current_band = []

            if result.linearity is not None:
                lin = result.linearity
                if (
                    lin.compression_margin_db is not None
                    and lin.compression_margin_db < 0.0
                ):
                    excess = -lin.compression_margin_db
                    lim_id = lin.p1db_limiting_stage_id or lin.limiting_stage_id
                    lim_name = (
                        lin.p1db_limiting_stage_name
                        or lin.limiting_stage_name
                        or L("downstream stage", "επόμενη βαθμίδα")
                    )
                    lim_id_tuple = (lim_id,) if lim_id else ()
                    issues.append(
                        DiagnosticIssue(
                            code="CHAIN_COMPRESSION_OVERDRIVE",
                            severity=Severity.WARNING,
                            title=L(
                                "Receiver Chain Input Compression Overdrive",
                                "Υπέρβαση Ορίου Συμπίεσης 1-dB στην Αλυσίδα",
                            ),
                            message=L(
                                f"Incoming antenna power ({result.signal_in_dbm:.2f} dBm) exceeds the cascaded "
                                f"1-dB compression threshold (P1dB,in = {lin.p1db_in_dbm:.2f} dBm) by {excess:.2f} dB "
                                f"(limiting stage: '{lim_name}').",
                                f"Η ισχύς εισόδου ({result.signal_in_dbm:.2f} dBm) υπερβαίνει το συνολικό σημείο "
                                f"συμπίεσης P1dB,in = {lin.p1db_in_dbm:.2f} dBm κατά {excess:.2f} dB "
                                f"(περιοριστική βαθμίδα: '{lim_name}').",
                            ),
                            block_ids=lim_id_tuple,
                            blocks_simulation=False,
                            location=L(
                                f"Cascade Linearity (limiting: '{lim_name}')",
                                f"Γραμμικότητα Αλυσίδας (όριο: '{lim_name}')",
                            ),
                            suggestion=L(
                                f"Lower front-end LNA gain, choose a higher-IIP3/P1dB '{lim_name}', or add >= {excess:.2f} dB attenuation ahead of compression.",
                                f"Μειώστε το κέρδος του LNA, επιλέξτε βαθμίδα '{lim_name}' με υψηλότερο IIP3/P1dB ή προσθέστε >= {excess:.2f} dB εξασθένηση.",
                            ),
                        )
                    )

            # Arnhtiko link margin shmainei oti to Eb/N0 peftei katw apo to MODCOD threshold
            # kai h zevxh den kleinei akoma ki an oloi oi ypoloipoi elegxoi einai katharoi.
            if result.link_budget is not None and not result.link_budget.is_link_closed:
                lb = result.link_budget
                deficit = -lb.link_margin_db
                issues.append(
                    DiagnosticIssue(
                        code="NEGATIVE_LINK_MARGIN",
                        severity=Severity.WARNING,
                        title=L(
                            "Negative Downlink Link Margin (Link Not Closed)",
                            "Αρνητικό Περιθώριο Ζεύξης (Η Ζεύξη Δεν Κλείνει)",
                        ),
                        message=L(
                            f"Received Eb/N0 ({lb.eb_n0_db:.2f} dB) falls {deficit:.2f} dB below the required "
                            f"{lb.required_eb_n0_db:.2f} dB threshold for {lb.modcod_name}.",
                            f"Το λαμβανόμενο Eb/N0 ({lb.eb_n0_db:.2f} dB) υπολείπεται κατά {deficit:.2f} dB "
                            f"από το απαιτούμενο όριο {lb.required_eb_n0_db:.2f} dB για {lb.modcod_name}.",
                        ),
                        block_ids=(enabled_antennas[0].id,),
                        blocks_simulation=False,
                        location=L(
                            f"Downlink Link Margin ({lb.link_margin_db:+.2f} dB)",
                            f"Περιθώριο Ζεύξης ({lb.link_margin_db:+.2f} dB)",
                        ),
                        suggestion=L(
                            f"Recover >= {deficit:.2f} dB by increasing Rx antenna diameter/gain, increasing satellite EIRP, "
                            "lowering front-end T_sys (add/improve LNA), reducing bit rate, or selecting a more robust MODCOD.",
                            f"Ανακτήστε >= {deficit:.2f} dB αυξάνοντας το κέρδος κεραίας Rx ή το EIRP, μειώνοντας το T_sys (καλύτερος LNA), "
                            "μειώνοντας τον ρυθμό bit ή επιλέγοντας ανθεκτικότερο MODCOD.",
                        ),
                    )
                )

            if result.mixer_count > 2:
                issues.append(
                    DiagnosticIssue(
                        code="MULTI_CONVERSION_INFO",
                        severity=Severity.INFO,
                        title=L(
                            "Triple / Multi-Stage Conversion Chain",
                            "Αλυσίδα Τριπλής / Πολλαπλής Μετατροπής",
                        ),
                        message=L(
                            f"Chain uses {result.mixer_count} mixers. Standard satellite receivers typically "
                            "use Single or Dual Downconversion.",
                            f"Η αλυσίδα χρησιμοποιεί {result.mixer_count} μίκτες. Οι τυπικοί δορυφορικοί δέκτες "
                            "χρησιμοποιούν Απλό ή Διπλό Υποβιβασμό.",
                        ),
                        blocks_simulation=False,
                        location=L("Receiver Signal Chain", "Αλυσίδα Σήματος Δέκτη"),
                        suggestion=L(
                            "Standard satellite earth-station receivers typically use 1 or 2 "
                            "downconversion stages; remove extra mixers unless intentionally modeling "
                            "a triple-conversion architecture.",
                            "Οι τυπικοί επίγειοι δορυφορικοί σταθμοί χρησιμοποιούν 1 ή 2 στάδια υποβιβασμού· "
                            "αφαιρέστε τους επιπλέον μίκτες αν δεν μοντελοποιείτε τριπλή μετατροπή.",
                        ),
                    )
                )

    return ValidationReport(issues=issues)
