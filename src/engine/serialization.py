"""JSON serialization and deserialization for ReceiverTopology instances."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Optional

from .calculator import ChainAnalysisResult

from .models import (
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
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)

# Version tou JSON schema gia strict elegxo symbatothtas kata to load:
# opoiadhpote diaforetikh timh kovetai nwris prin prokalesei silent corruption.
SCHEMA_VERSION: int = 1


def _block_to_dict(block: ReceiverBlock) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": block.id,
        "name": block.name,
        "block_type": block.block_type.value,
        "position": [float(block.position[0]), float(block.position[1])],
        "enabled": bool(block.enabled),
    }

    if isinstance(block, RxAntennaBlock):
        base.update(
            {
                "noise_temp_k": float(block.noise_temp_k),
                "gain_dbi": float(block.gain_dbi),
                "signal_power_dbw": float(block.signal_power_dbw),
                "rf_freq_hz": float(block.rf_freq_hz),
                "bandwidth_hz": float(block.bandwidth_hz),
                "antenna_loss_db": float(block.antenna_loss_db),
                "antenna_phys_temp_k": float(block.antenna_phys_temp_k),
                "link_budget_enabled": bool(block.link_budget_enabled),
                "eirp_dbw": float(block.eirp_dbw),
                "slant_range_km": float(block.slant_range_km),
                "atm_loss_db": float(block.atm_loss_db),
                "rain_fade_db": float(block.rain_fade_db),
                "rain_temp_k": float(block.rain_temp_k),
                "misc_loss_db": float(block.misc_loss_db),
                "sky_temp_k": float(block.sky_temp_k),
                "ground_temp_k": float(block.ground_temp_k),
                "bit_rate_bps": float(block.bit_rate_bps),
                "required_eb_n0_db": float(block.required_eb_n0_db),
                "modcod_name": str(block.modcod_name),
            }
        )
    elif isinstance(block, CableBlock):
        base.update(
            {
                "loss_db": float(block.loss_db),
                "physical_temp_k": float(block.physical_temp_k),
            }
        )
    elif isinstance(block, BandPassFilterBlock):
        base.update(
            {
                "loss_db": float(block.loss_db),
                "physical_temp_k": float(block.physical_temp_k),
                "center_freq_hz": float(block.center_freq_hz),
                "bandwidth_hz": float(block.bandwidth_hz),
                "image_rejection_db": float(block.image_rejection_db),
                "constrain_noise_bandwidth": bool(block.constrain_noise_bandwidth),
            }
        )
    elif isinstance(block, DiplexerOMTBlock):
        base.update(
            {
                "loss_db": float(block.loss_db),
                "physical_temp_k": float(block.physical_temp_k),
                "polarization_mismatch_deg": float(block.polarization_mismatch_deg),
                "tx_rx_isolation_db": float(block.tx_rx_isolation_db),
            }
        )
    elif isinstance(block, LNABlock):
        base.update(
            {
                "gain_db": float(block.gain_db),
                "noise_figure_db": block.noise_figure_db,
                "noise_temp_k": block.noise_temp_k,
                "noise_input_mode": block.noise_input_mode.value,
                "max_input_power_dbm": (
                    float(block.max_input_power_dbm)
                    if block.max_input_power_dbm is not None
                    else None
                ),
                "iip3_dbm": float(block.iip3_dbm) if block.iip3_dbm is not None else None,
                "p1db_in_dbm": float(block.p1db_in_dbm) if block.p1db_in_dbm is not None else None,
            }
        )
    elif isinstance(block, LNBBlock):
        base.update(
            {
                "gain_db": float(block.gain_db),
                "noise_figure_db": block.noise_figure_db,
                "noise_temp_k": block.noise_temp_k,
                "noise_input_mode": block.noise_input_mode.value,
                "lo_freq_hz": float(block.lo_freq_hz),
                "sideband": block.sideband.value,
                "max_input_power_dbm": (
                    float(block.max_input_power_dbm)
                    if block.max_input_power_dbm is not None
                    else None
                ),
                "iip3_dbm": float(block.iip3_dbm) if block.iip3_dbm is not None else None,
                "p1db_in_dbm": float(block.p1db_in_dbm) if block.p1db_in_dbm is not None else None,
            }
        )
    elif isinstance(block, MixerBlock):
        base.update(
            {
                "gain_db": float(block.gain_db),
                "noise_figure_db": block.noise_figure_db,
                "noise_temp_k": block.noise_temp_k,
                "noise_input_mode": block.noise_input_mode.value,
                "sideband": block.sideband.value,
                "iip3_dbm": float(block.iip3_dbm) if block.iip3_dbm is not None else None,
                "p1db_in_dbm": float(block.p1db_in_dbm) if block.p1db_in_dbm is not None else None,
            }
        )
    elif isinstance(block, LocalOscillatorBlock):
        base.update({"lo_freq_hz": float(block.lo_freq_hz)})
    elif isinstance(block, IFAmplifierBlock):
        base.update(
            {
                "gain_db": float(block.gain_db),
                "noise_figure_db": block.noise_figure_db,
                "noise_temp_k": block.noise_temp_k,
                "noise_input_mode": block.noise_input_mode.value,
                "iip3_dbm": float(block.iip3_dbm) if block.iip3_dbm is not None else None,
                "p1db_in_dbm": float(block.p1db_in_dbm) if block.p1db_in_dbm is not None else None,
            }
        )
    else:
        raise ValueError(f"Unsupported block class for serialization: {type(block).__name__}")

    return base


def _require_key(obj: dict[str, Any], key: str, context: str) -> Any:
    if key not in obj:
        raise ValueError(f"Missing required field '{key}' in {context}.")
    return obj[key]


# Explicit lista non-finite tokens (se case-insensitive sygkrish) gia na
# mhn perasoun strings opws "NaN" h "Infinity" sta RF math tou calculator.
_NON_FINITE_TOKENS = frozenset(
    {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}
)


def _parse_finite_number(raw: Any, field: str, context: str) -> float:
    # Elegxoume kai isinstance(raw, bool) epeidh sthn Python to bool einai subclass
    # tou int, opote xwris ayto to True/False tha ginontan 1.0/0.0 sta parameters!
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        if isinstance(raw, str) and raw.strip().lower() in _NON_FINITE_TOKENS:
            raise ValueError(
                f"Non-finite number for '{field}' in {context}: {raw!r}."
            )
        raise ValueError(
            f"Invalid numeric value for '{field}' in {context}: "
            f"expected number, got {type(raw).__name__}."
        )
    try:
        val = float(raw)
    except OverflowError as exc:
        # Terastioi akeraioi JSON (p.x. 10**400) kanei overflow sto IEEE-754 float64.
        raise ValueError(
            f"Non-finite number (overflow) for '{field}' in {context}."
        ) from exc
    if not math.isfinite(val):
        raise ValueError(f"Non-finite number for '{field}' in {context}: {raw!r}.")
    return val


def _parse_optional_finite_number(
    raw: Any, field: str, context: str
) -> Optional[float]:
    if raw is None:
        return None
    return _parse_finite_number(raw, field, context)


def _get_finite_number(
    obj: dict[str, Any], key: str, default: float, context: str
) -> float:
    if key not in obj:
        return float(default)
    return _parse_finite_number(obj[key], key, context)


def _parse_position(raw: Any, context: str) -> tuple[float, float]:
    if raw is None:
        return (0.0, 0.0)
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f"Invalid 'position' in {context}: expected [x, y].")
    return (
        _parse_finite_number(raw[0], "position[0]", context),
        _parse_finite_number(raw[1], "position[1]", context),
    )


def _block_from_dict(raw: Any) -> ReceiverBlock:
    if not isinstance(raw, dict):
        raise ValueError("Each serialized block entry must be a JSON object.")

    block_id = str(_require_key(raw, "id", "block"))
    ctx = f"block '{block_id}'"
    name = str(_require_key(raw, "name", ctx))
    raw_type = _require_key(raw, "block_type", ctx)
    try:
        block_type = BlockType(raw_type)
    except ValueError as exc:
        raise ValueError(f"Unknown block_type {raw_type!r} for block '{block_id}'.") from exc

    position = _parse_position(raw.get("position"), ctx)
    enabled = bool(raw.get("enabled", True))

    # Xrhsimopoioume backward-compatible defaults sta nea pedia (link budget, linearity,
    # antenna_loss_db) wste palaiotera schema_version=1 JSON arxeia na anoigoun xwris sfalma.
    if block_type == BlockType.RX_ANTENNA:
        return RxAntennaBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            noise_temp_k=_get_finite_number(raw, "noise_temp_k", 50.0, ctx),
            gain_dbi=_get_finite_number(raw, "gain_dbi", 40.0, ctx),
            signal_power_dbw=_get_finite_number(raw, "signal_power_dbw", -120.0, ctx),
            rf_freq_hz=_get_finite_number(raw, "rf_freq_hz", 12.0e9, ctx),
            bandwidth_hz=_get_finite_number(raw, "bandwidth_hz", 36.0e6, ctx),
            antenna_loss_db=_get_finite_number(raw, "antenna_loss_db", 0.0, ctx),
            antenna_phys_temp_k=_get_finite_number(raw, "antenna_phys_temp_k", 290.0, ctx),
            link_budget_enabled=bool(raw.get("link_budget_enabled", False)),
            eirp_dbw=_get_finite_number(raw, "eirp_dbw", 52.0, ctx),
            slant_range_km=_get_finite_number(raw, "slant_range_km", 37_500.0, ctx),
            atm_loss_db=_get_finite_number(raw, "atm_loss_db", 0.3, ctx),
            rain_fade_db=_get_finite_number(raw, "rain_fade_db", 0.0, ctx),
            rain_temp_k=_get_finite_number(raw, "rain_temp_k", 275.0, ctx),
            misc_loss_db=_get_finite_number(raw, "misc_loss_db", 0.5, ctx),
            sky_temp_k=_get_finite_number(raw, "sky_temp_k", 25.0, ctx),
            ground_temp_k=_get_finite_number(raw, "ground_temp_k", 25.0, ctx),
            bit_rate_bps=_get_finite_number(raw, "bit_rate_bps", 20.0e6, ctx),
            required_eb_n0_db=_get_finite_number(raw, "required_eb_n0_db", 5.5, ctx),
            modcod_name=str(raw.get("modcod_name", "QPSK 3/4 (DVB-S2)")),
        )

    if block_type == BlockType.CABLE:
        return CableBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            loss_db=_get_finite_number(raw, "loss_db", 1.0, ctx),
            physical_temp_k=_get_finite_number(raw, "physical_temp_k", 290.0, ctx),
        )

    if block_type == BlockType.BANDPASS_FILTER:
        return BandPassFilterBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            loss_db=_get_finite_number(raw, "loss_db", 1.0, ctx),
            physical_temp_k=_get_finite_number(raw, "physical_temp_k", 290.0, ctx),
            center_freq_hz=_get_finite_number(raw, "center_freq_hz", 12.0e9, ctx),
            bandwidth_hz=_get_finite_number(raw, "bandwidth_hz", 500.0e6, ctx),
            image_rejection_db=_get_finite_number(raw, "image_rejection_db", 40.0, ctx),
            constrain_noise_bandwidth=bool(raw.get("constrain_noise_bandwidth", True)),
        )

    if block_type == BlockType.DIPLEXER_OMT:
        return DiplexerOMTBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            loss_db=_get_finite_number(raw, "loss_db", 0.35, ctx),
            physical_temp_k=_get_finite_number(raw, "physical_temp_k", 290.0, ctx),
            polarization_mismatch_deg=_get_finite_number(
                raw, "polarization_mismatch_deg", 0.0, ctx
            ),
            tx_rx_isolation_db=_get_finite_number(raw, "tx_rx_isolation_db", 80.0, ctx),
        )

    if block_type == BlockType.LOCAL_OSCILLATOR:
        return LocalOscillatorBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            lo_freq_hz=_get_finite_number(raw, "lo_freq_hz", 10.6e9, ctx),
        )

    # Active two-port stages share noise_input_mode parsing
    raw_mode = raw.get("noise_input_mode", NoiseInputMode.NF_DB.value)
    try:
        noise_mode = NoiseInputMode(raw_mode)
    except ValueError as exc:
        raise ValueError(
            f"Invalid noise_input_mode {raw_mode!r} in block '{block_id}'."
        ) from exc

    nf_val = (
        _parse_optional_finite_number(raw["noise_figure_db"], "noise_figure_db", ctx)
        if "noise_figure_db" in raw
        else None
    )
    te_val = (
        _parse_optional_finite_number(raw["noise_temp_k"], "noise_temp_k", ctx)
        if "noise_temp_k" in raw
        else None
    )
    iip3_val = (
        _parse_optional_finite_number(raw["iip3_dbm"], "iip3_dbm", ctx)
        if "iip3_dbm" in raw
        else None
    )
    p1db_val = (
        _parse_optional_finite_number(raw["p1db_in_dbm"], "p1db_in_dbm", ctx)
        if "p1db_in_dbm" in raw
        else None
    )

    if block_type == BlockType.LNA:
        max_pin = (
            _parse_optional_finite_number(
                raw["max_input_power_dbm"], "max_input_power_dbm", ctx
            )
            if "max_input_power_dbm" in raw
            else -20.0
        )
        return LNABlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=_get_finite_number(raw, "gain_db", 25.0, ctx),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            max_input_power_dbm=max_pin,
            iip3_dbm=iip3_val,
            p1db_in_dbm=p1db_val,
        )

    if block_type == BlockType.LNB:
        raw_sb = raw.get("sideband", MixerSideband.LOW_SIDE.value)
        try:
            sideband = MixerSideband(raw_sb)
        except ValueError as exc:
            raise ValueError(f"Invalid sideband {raw_sb!r} in block '{block_id}'.") from exc
        max_pin = (
            _parse_optional_finite_number(
                raw["max_input_power_dbm"], "max_input_power_dbm", ctx
            )
            if "max_input_power_dbm" in raw
            else -25.0
        )
        return LNBBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=_get_finite_number(raw, "gain_db", 55.0, ctx),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            lo_freq_hz=_get_finite_number(raw, "lo_freq_hz", 10.6e9, ctx),
            sideband=sideband,
            max_input_power_dbm=max_pin,
            iip3_dbm=iip3_val,
            p1db_in_dbm=p1db_val,
        )

    if block_type == BlockType.MIXER:
        raw_sb = raw.get("sideband", MixerSideband.LOW_SIDE.value)
        try:
            sideband = MixerSideband(raw_sb)
        except ValueError as exc:
            raise ValueError(f"Invalid sideband {raw_sb!r} in block '{block_id}'.") from exc
        return MixerBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=_get_finite_number(raw, "gain_db", -7.0, ctx),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            sideband=sideband,
            iip3_dbm=iip3_val,
            p1db_in_dbm=p1db_val,
        )

    if block_type == BlockType.IF_AMPLIFIER:
        return IFAmplifierBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=_get_finite_number(raw, "gain_db", 30.0, ctx),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            iip3_dbm=iip3_val,
            p1db_in_dbm=p1db_val,
        )

    raise ValueError(f"Unhandled block type {block_type!r}.")


def topology_to_dict(topology: ReceiverTopology) -> dict[str, Any]:
    """Serialize a ReceiverTopology into a JSON-compatible dictionary."""
    return {
        "schema_version": SCHEMA_VERSION,
        "name": topology.name,
        "description": topology.description,
        "blocks": [_block_to_dict(b) for b in topology.blocks.values()],
        "connections": [
            {
                "id": c.id,
                "source_id": c.source_id,
                "target_id": c.target_id,
                "kind": c.kind.value,
            }
            for c in topology.connections
        ],
    }


def topology_from_dict(data: dict[str, Any]) -> ReceiverTopology:
    """Deserialize a dictionary into a ReceiverTopology."""
    if not isinstance(data, dict):
        raise ValueError("Topology JSON root must be an object.")

    version = _require_key(data, "schema_version", "topology root")
    # O elegxos not isinstance(version, bool) einai kritikos giati sthn Python True == 1.
    if isinstance(version, bool) or not isinstance(version, int) or version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema_version {version!r}; expected {SCHEMA_VERSION}."
        )

    raw_blocks = _require_key(data, "blocks", "topology root")
    raw_conns = _require_key(data, "connections", "topology root")
    if not isinstance(raw_blocks, list):
        raise ValueError("'blocks' must be a list.")
    if not isinstance(raw_conns, list):
        raise ValueError("'connections' must be a list.")

    topology = ReceiverTopology(
        name=str(data.get("name", "Untitled Receiver")),
        description=str(data.get("description", "")),
    )

    for raw_block in raw_blocks:
        topology.add_block(_block_from_dict(raw_block))

    for raw_conn in raw_conns:
        if not isinstance(raw_conn, dict):
            raise ValueError("Each connection entry must be a JSON object.")
        src = str(_require_key(raw_conn, "source_id", "connection"))
        dst = str(_require_key(raw_conn, "target_id", "connection"))
        raw_kind = raw_conn.get("kind", ConnectionKind.SIGNAL.value)
        try:
            kind = ConnectionKind(raw_kind)
        except ValueError as exc:
            raise ValueError(f"Unknown connection kind {raw_kind!r}.") from exc
        cid = str(raw_conn["id"]) if raw_conn.get("id") is not None else None
        topology.connect(src, dst, kind=kind, connection_id=cid)

    return topology


def save_topology_json(topology: ReceiverTopology, path: str | Path) -> None:
    """Write a ReceiverTopology to a UTF-8 JSON file."""
    target = Path(path)
    payload = topology_to_dict(topology)
    # allow_nan=False eggyatai strict RFC-8259 JSON xwris NaN/Infinity sto disko.
    json_text = json.dumps(payload, indent=2, allow_nan=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json_text, encoding="utf-8")


def _parse_finite_float(token: str) -> float:
    """Reject both non-standard JSON constants and overflowing exponents."""
    # H Python metatrepei siwphla p.x. to "1e999" se inf (overflow) kai epitrepei
    # NaN/Infinity os constants. Me math.isfinite kovoume kai tis dyo periptwseis sthn eisodo.
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"Non-finite number in topology: {token}")
    return value


def load_topology_json(path: str | Path) -> ReceiverTopology:
    """Load and deserialize a ReceiverTopology from a UTF-8 JSON file."""
    source = Path(path)
    raw_text = source.read_text(encoding="utf-8")
    try:
        # Pername ton idio validator kai sto parse_float (gia 1e999) kai sto
        # parse_constant (gia NaN/Infinity) wste na mhn yparxei kamia trypha sto parsing.
        data = json.loads(
            raw_text, parse_float=_parse_finite_float, parse_constant=_parse_finite_float
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in topology file '{source}': {exc}") from exc
    return topology_from_dict(data)


def _fmt_csv_float(val: Optional[float]) -> str:
    """Format an optional floating-point metric for clean CSV output."""
    if val is None:
        return ""
    if math.isnan(val):
        return "NaN"
    if math.isinf(val):
        return "-inf" if val < 0.0 else "inf"
    if val == 0.0:
        # Apofeygei thn emfanish "-0.0000" sta CSV exports.
        return "0"
    # Gia akraies times (p.x. GHz syxnothtes h pW/W isxys) xrhsimopoioume scientific notation
    # wste na mh xathei akriveia apo stathera 4 dekadika pshfia.
    if 1.0e-4 <= abs(val) < 1.0e9:
        return f"{val:.4f}"
    return f"{val:.6e}"


def export_analysis_csv(analysis: ChainAnalysisResult, path: str | Path) -> None:
    """Export system KPIs, LNA impact, and stage-by-stage breakdown to UTF-8 CSV."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # newline="" einai ypoxrewtiko me to csv.writer wste na mh grafontai diples kenes grammes sta Windows.
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)

        # Section 1: System Summary
        writer.writerow(["[System Summary]"])
        writer.writerow(["Metric", "Value", "Unit"])
        summary_rows = [
            ("Topology Name", analysis.topology_name, ""),
            ("Architecture", analysis.architecture_type, ""),
            ("Mixer Count", str(analysis.mixer_count), "count"),
            ("RF Frequency", _fmt_csv_float(analysis.rf_freq_hz), "Hz"),
            ("Final Frequency", _fmt_csv_float(analysis.final_freq_hz), "Hz"),
            ("Bandwidth", _fmt_csv_float(analysis.bandwidth_hz), "Hz"),
            ("Antenna Temp TA", _fmt_csv_float(analysis.antenna_temp_k), "K"),
            ("Antenna Gain", _fmt_csv_float(analysis.antenna_gain_dbi), "dBi"),
            ("Composite Noise Temp T_comp", _fmt_csv_float(analysis.t_comp_k), "K"),
            ("Composite Noise Factor F_comp", _fmt_csv_float(analysis.f_comp_linear), "linear"),
            ("Composite Noise Figure NF_comp", _fmt_csv_float(analysis.nf_comp_db), "dB"),
            ("System Noise Temp T_sys", _fmt_csv_float(analysis.t_sys_k), "K"),
            ("Figure of Merit G/T", _fmt_csv_float(analysis.g_over_t_db_k), "dB/K"),
            ("Total Chain Gain G/L", _fmt_csv_float(analysis.total_gain_db), "dB"),
            ("Output Noise Spectral Density N0", _fmt_csv_float(analysis.n0_output_dbw_per_hz), "dBW/Hz"),
            ("Output Noise Power N", _fmt_csv_float(analysis.noise_out_dbw), "dBW"),
            ("SNR_in", _fmt_csv_float(analysis.snr_in_db), "dB"),
            ("SNR_out", _fmt_csv_float(analysis.snr_out_db), "dB"),
            ("Delta SNR Chain", _fmt_csv_float(analysis.delta_snr_chain_db), "dB"),
            ("Output C/N0", _fmt_csv_float(analysis.c_n0_out_db_hz), "dB-Hz"),
        ]
        writer.writerows(summary_rows)
        writer.writerow([])

        # Section 2: Optional LNA Impact Comparison
        if analysis.lna_comparison is not None:
            c = analysis.lna_comparison
            writer.writerow(["[LNA Impact Comparison]"])
            writer.writerow(["Metric", "With LNA", "Without LNA", "Delta", "Unit"])
            writer.writerows(
                [
                    (
                        "T_comp",
                        _fmt_csv_float(c.with_lna_t_comp_k),
                        _fmt_csv_float(c.without_lna_t_comp_k),
                        _fmt_csv_float(c.with_lna_t_comp_k - c.without_lna_t_comp_k),
                        "K",
                    ),
                    (
                        "T_sys",
                        _fmt_csv_float(c.with_lna_t_sys_k),
                        _fmt_csv_float(c.without_lna_t_sys_k),
                        _fmt_csv_float(c.delta_tsys_k),
                        "K",
                    ),
                    (
                        "NF_comp",
                        _fmt_csv_float(c.with_lna_nf_comp_db),
                        _fmt_csv_float(c.without_lna_nf_comp_db),
                        _fmt_csv_float(c.delta_nf_db),
                        "dB",
                    ),
                    (
                        "SNR_out",
                        _fmt_csv_float(c.with_lna_snr_out_db),
                        _fmt_csv_float(c.without_lna_snr_out_db),
                        _fmt_csv_float(c.delta_snr_lna_db),
                        "dB",
                    ),
                    (
                        "G/T",
                        _fmt_csv_float(c.with_lna_g_over_t_db_k),
                        _fmt_csv_float(c.without_lna_g_over_t_db_k),
                        _fmt_csv_float(c.delta_g_over_t_db),
                        "dB/K",
                    ),
                ]
            )
            writer.writerow([])

        # Section 2b: Optional Cascaded Linearity & Dynamic Range
        if analysis.linearity is not None:
            lin = analysis.linearity
            writer.writerow(["[Linearity & Dynamic Range]"])
            writer.writerow(["Metric", "Value", "Unit"])
            writer.writerows(
                [
                    ("Cascaded IIP3", _fmt_csv_float(lin.iip3_dbm), "dBm"),
                    ("Cascaded OIP3", _fmt_csv_float(lin.oip3_dbm), "dBm"),
                    ("Cascaded P1dB_in", _fmt_csv_float(lin.p1db_in_dbm), "dBm"),
                    ("Cascaded P1dB_out", _fmt_csv_float(lin.p1db_out_dbm), "dBm"),
                    ("Minimum Detectable Signal MDS", _fmt_csv_float(lin.mds_dbm), "dBm"),
                    ("Spurious-Free Dynamic Range SFDR", _fmt_csv_float(lin.sfdr_db), "dB"),
                    ("Compression Headroom", _fmt_csv_float(lin.compression_margin_db), "dB"),
                    ("Limiting Stage", lin.limiting_stage_name or "", ""),
                ]
            )
            writer.writerow([])

        # Section 2c: Optional Downlink Link Margin
        if analysis.link_budget is not None:
            lb = analysis.link_budget
            writer.writerow(["[Downlink Link Margin]"])
            writer.writerow(["Metric", "Value", "Unit"])
            writer.writerows(
                [
                    ("Satellite EIRP", _fmt_csv_float(lb.eirp_dbw), "dBW"),
                    ("Slant Range", _fmt_csv_float(lb.slant_range_km), "km"),
                    ("Free-Space Path Loss FSPL", _fmt_csv_float(lb.fspl_db), "dB"),
                    ("Atmospheric Loss", _fmt_csv_float(lb.atm_loss_db), "dB"),
                    ("Rain Fade A_rain", _fmt_csv_float(lb.rain_fade_db), "dB"),
                    ("Misc Losses", _fmt_csv_float(lb.misc_loss_db), "dB"),
                    ("Bit Rate Rb", _fmt_csv_float(lb.bit_rate_bps), "bps"),
                    ("MODCOD", lb.modcod_name, ""),
                    ("Received Eb/N0", _fmt_csv_float(lb.eb_n0_db), "dB"),
                    ("Required Eb/N0", _fmt_csv_float(lb.required_eb_n0_db), "dB"),
                    ("Link Margin", _fmt_csv_float(lb.link_margin_db), "dB"),
                    ("Link Closed", "YES" if lb.is_link_closed else "NO", ""),
                ]
            )
            writer.writerow([])

        # Section 3: Stage-by-Stage Breakdown (19 columns)
        writer.writerow(["[Stage-by-Stage Breakdown]"])
        writer.writerow(
            [
                "Stage #",
                "Block ID",
                "Stage Name",
                "Block Type",
                "Gain (dB)",
                "Te (K)",
                "NF (dB)",
                "Cum. Gain Before (dB)",
                "Delta T_in (K)",
                "Noise Share (%)",
                "Cum. T_comp (K)",
                "Cum. NF_comp (dB)",
                "Signal Power (dBW)",
                "Noise Power (dBW)",
                "SNR (dB)",
                "Input Freq (Hz)",
                "Output Freq (Hz)",
                "LO Freq (Hz)",
                "Image Freq (Hz)",
            ]
        )
        for st in analysis.stages:
            writer.writerow(
                [
                    str(st.stage_index),
                    st.block_id,
                    st.block_name,
                    st.block_type.value,
                    _fmt_csv_float(st.stage_gain_db),
                    _fmt_csv_float(st.stage_noise_temp_k),
                    _fmt_csv_float(st.stage_noise_figure_db),
                    _fmt_csv_float(st.cumulative_gain_before_db),
                    _fmt_csv_float(st.input_referred_temp_contribution_k),
                    _fmt_csv_float(st.noise_contribution_pct),
                    _fmt_csv_float(st.cumulative_t_comp_k),
                    _fmt_csv_float(st.cumulative_nf_comp_db),
                    _fmt_csv_float(st.signal_power_dbw),
                    _fmt_csv_float(st.noise_power_dbw),
                    _fmt_csv_float(st.snr_db),
                    _fmt_csv_float(st.input_freq_hz),
                    _fmt_csv_float(st.output_freq_hz),
                    _fmt_csv_float(st.lo_freq_hz),
                    _fmt_csv_float(st.image_freq_hz),
                ]
            )
