"""JSON serialization and deserialization for ReceiverTopology instances."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import (
    BlockType,
    CableBlock,
    ConnectionKind,
    IFAmplifierBlock,
    LNABlock,
    LocalOscillatorBlock,
    MixerBlock,
    MixerSideband,
    NoiseInputMode,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)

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
            }
        )
    elif isinstance(block, CableBlock):
        base.update(
            {
                "loss_db": float(block.loss_db),
                "physical_temp_k": float(block.physical_temp_k),
            }
        )
    elif isinstance(block, LNABlock):
        base.update(
            {
                "gain_db": float(block.gain_db),
                "noise_figure_db": block.noise_figure_db,
                "noise_temp_k": block.noise_temp_k,
                "noise_input_mode": block.noise_input_mode.value,
                "max_input_power_dbm": float(block.max_input_power_dbm),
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
            }
        )
    else:
        raise ValueError(f"Unsupported block class for serialization: {type(block).__name__}")

    return base


def _require_key(obj: dict[str, Any], key: str, context: str) -> Any:
    if key not in obj:
        raise ValueError(f"Missing required field '{key}' in {context}.")
    return obj[key]


def _parse_position(raw: Any, context: str) -> tuple[float, float]:
    if raw is None:
        return (0.0, 0.0)
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f"Invalid 'position' in {context}: expected [x, y].")
    return (float(raw[0]), float(raw[1]))


def _block_from_dict(raw: Any) -> ReceiverBlock:
    if not isinstance(raw, dict):
        raise ValueError("Each serialized block entry must be a JSON object.")

    block_id = str(_require_key(raw, "id", "block"))
    name = str(_require_key(raw, "name", f"block '{block_id}'"))
    raw_type = _require_key(raw, "block_type", f"block '{block_id}'")
    try:
        block_type = BlockType(raw_type)
    except ValueError as exc:
        raise ValueError(f"Unknown block_type {raw_type!r} for block '{block_id}'.") from exc

    position = _parse_position(raw.get("position"), f"block '{block_id}'")
    enabled = bool(raw.get("enabled", True))

    if block_type == BlockType.RX_ANTENNA:
        return RxAntennaBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            noise_temp_k=float(raw.get("noise_temp_k", 50.0)),
            gain_dbi=float(raw.get("gain_dbi", 40.0)),
            signal_power_dbw=float(raw.get("signal_power_dbw", -120.0)),
            rf_freq_hz=float(raw.get("rf_freq_hz", 12.0e9)),
            bandwidth_hz=float(raw.get("bandwidth_hz", 36.0e6)),
            antenna_loss_db=float(raw.get("antenna_loss_db", 0.0)),
            antenna_phys_temp_k=float(raw.get("antenna_phys_temp_k", 290.0)),
        )

    if block_type == BlockType.CABLE:
        return CableBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            loss_db=float(raw.get("loss_db", 1.0)),
            physical_temp_k=float(raw.get("physical_temp_k", 290.0)),
        )

    if block_type == BlockType.LOCAL_OSCILLATOR:
        return LocalOscillatorBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            lo_freq_hz=float(raw.get("lo_freq_hz", 10.6e9)),
        )

    # Active two-port stages share noise_input_mode parsing
    raw_mode = raw.get("noise_input_mode", NoiseInputMode.NF_DB.value)
    try:
        noise_mode = NoiseInputMode(raw_mode)
    except ValueError as exc:
        raise ValueError(
            f"Invalid noise_input_mode {raw_mode!r} in block '{block_id}'."
        ) from exc

    nf_val = float(raw["noise_figure_db"]) if raw.get("noise_figure_db") is not None else None
    te_val = float(raw["noise_temp_k"]) if raw.get("noise_temp_k") is not None else None

    if block_type == BlockType.LNA:
        return LNABlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=float(raw.get("gain_db", 25.0)),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            max_input_power_dbm=float(raw.get("max_input_power_dbm", -20.0)),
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
            gain_db=float(raw.get("gain_db", -7.0)),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
            sideband=sideband,
        )

    if block_type == BlockType.IF_AMPLIFIER:
        return IFAmplifierBlock(
            id=block_id,
            name=name,
            position=position,
            enabled=enabled,
            gain_db=float(raw.get("gain_db", 30.0)),
            noise_figure_db=nf_val,
            noise_temp_k=te_val,
            noise_input_mode=noise_mode,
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
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = topology_to_dict(topology)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_topology_json(path: str | Path) -> ReceiverTopology:
    """Load and deserialize a ReceiverTopology from a UTF-8 JSON file."""
    source = Path(path)
    raw_text = source.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in topology file '{source}': {exc}") from exc
    return topology_from_dict(data)
