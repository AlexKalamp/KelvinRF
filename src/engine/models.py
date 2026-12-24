"""Domain models for receiver blocks, connections, and cascode topologies."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Optional
import uuid

from .constants import (
    DEFAULT_RAIN_TEMP_K,
    T0_KELVIN,
    antenna_temp_with_internal_loss,
    antenna_temp_with_rain,
    attenuator_input_noise_temp,
    attenuator_noise_factor,
    attenuator_output_noise_temp,
    compute_downlink_received_power_dbw,
    db_to_linear,
    dbw_to_dbm,
    dbw_to_watts,
    factor_to_nf_db,
    free_space_path_loss_db,
    nf_db_to_factor,
    nf_db_to_temp,
    polarization_mismatch_loss_db,
    temp_to_factor,
    temp_to_nf_db,
)


class BlockType(str, Enum):
    """Supported building blocks on the receiver design canvas."""

    RX_ANTENNA = "rx_antenna"
    CABLE = "cable"
    BANDPASS_FILTER = "bandpass_filter"
    DIPLEXER_OMT = "diplexer_omt"
    LNA = "lna"
    LNB = "lnb"
    MIXER = "mixer"
    LOCAL_OSCILLATOR = "local_oscillator"
    IF_AMPLIFIER = "if_amplifier"


class NoiseInputMode(str, Enum):
    """Preferred noise specification parameter for active two-port blocks."""

    NF_DB = "nf_db"
    TEMP_K = "temp_k"


class MixerSideband(str, Enum):
    """Frequency conversion rule applied by a mixer stage."""

    LOW_SIDE = "low_side"  # f_IF = |f_RF - f_LO| (typical f_LO < f_RF)
    HIGH_SIDE = "high_side"  # f_IF = |f_LO - f_RF| (typical f_LO > f_RF)
    SUM = "sum"  # f_out = f_RF + f_LO (upconversion)


class ConnectionKind(str, Enum):
    """Connection type between receiver blocks."""

    SIGNAL = "signal"
    LO = "lo"


def _is_valid_non_negative(value: Optional[float]) -> bool:
    return value is not None and math.isfinite(value) and value >= 0.0


def convert_mixer_frequency(
    input_freq_hz: float,
    lo_freq_hz: float,
    sideband: MixerSideband,
) -> tuple[float, Optional[float]]:
    """Compute (output_freq_hz, image_freq_hz) for a frequency conversion stage."""
    if not math.isfinite(input_freq_hz) or input_freq_hz < 0.0:
        raise ValueError(f"Input frequency must be >= 0 Hz, got {input_freq_hz}.")
    if not math.isfinite(lo_freq_hz) or lo_freq_hz <= 0.0:
        raise ValueError(f"LO frequency must be > 0 Hz, got {lo_freq_hz}.")

    if sideband == MixerSideband.SUM:
        # Se upconversion (f_RF + f_LO) den yparxei kladiki eikona (image) pros katwmetatropi.
        return (input_freq_hz + lo_freq_hz, None)

    if sideband == MixerSideband.HIGH_SIDE:
        f_out = abs(lo_freq_hz - input_freq_hz)
    else:
        # LOW_SIDE: |f_in - f_LO|
        f_out = abs(input_freq_hz - lo_freq_hz)

    # For difference mixing, image response sits at |2 * f_LO - f_in|
    # I syxnotita eikonas vrisketai symmetrika apenanti apo ti f_LO se apostasi isi me ti f_IF.
    image_freq = abs(2.0 * lo_freq_hz - input_freq_hz)
    return (f_out, image_freq)


@dataclass
class ReceiverBlock:
    """Base dataclass for any receiver block placed on the canvas.

    Validation of non-physical parameter values is intentionally deferred
    to the calculator and topology validator so users can enter or edit
    parameters in the GUI without uncaught construction errors.
    """

    id: str
    name: str
    position: tuple[float, float] = (0.0, 0.0)
    enabled: bool = True

    @property
    def block_type(self) -> BlockType:
        raise NotImplementedError("Subclasses must define block_type.")


@dataclass
class ActiveStageBlock(ReceiverBlock):
    """Base class for active two-port RF/IF stages parameterized by G and NF/Te."""

    gain_db: float = 0.0
    noise_figure_db: Optional[float] = None
    noise_temp_k: Optional[float] = None
    noise_input_mode: NoiseInputMode = NoiseInputMode.NF_DB
    iip3_dbm: Optional[float] = None  # Optional input-referred 3rd-order intercept (dBm)
    p1db_in_dbm: Optional[float] = None  # Optional input 1-dB compression point (dBm)

    def __post_init__(self) -> None:
        # Synchronize NF (dB) and Te (K) according to the active input mode,
        # without raising if a user temporarily entered a non-physical negative value.
        # To active noise_input_mode orizei poia timi einai "kyria" wste na min xanoume akribeia apo round-trip metatropes.
        if self.noise_input_mode == NoiseInputMode.TEMP_K:
            if self.noise_temp_k is not None:
                if _is_valid_non_negative(self.noise_temp_k):
                    self.noise_figure_db = temp_to_nf_db(self.noise_temp_k)
            elif self.noise_figure_db is not None:
                self.noise_input_mode = NoiseInputMode.NF_DB
                if _is_valid_non_negative(self.noise_figure_db):
                    self.noise_temp_k = nf_db_to_temp(self.noise_figure_db)
            else:
                self.noise_temp_k = 0.0
                self.noise_figure_db = 0.0
        else:
            if self.noise_figure_db is not None:
                if _is_valid_non_negative(self.noise_figure_db):
                    self.noise_temp_k = nf_db_to_temp(self.noise_figure_db)
            elif self.noise_temp_k is not None:
                self.noise_input_mode = NoiseInputMode.TEMP_K
                if _is_valid_non_negative(self.noise_temp_k):
                    self.noise_figure_db = temp_to_nf_db(self.noise_temp_k)
            else:
                self.noise_figure_db = 0.0
                self.noise_temp_k = 0.0

    def set_noise_figure_db(self, nf_db: float) -> None:
        """Update stage noise using Noise Figure (dB) and sync Te."""
        # An o xristis grapsei proswrina arnitiko NF, midenizoume to Te se None (anti gia exception)
        # wste o calculator na epishmainei to lathos xwris na "spaei" to GUI.
        self.noise_input_mode = NoiseInputMode.NF_DB
        self.noise_figure_db = float(nf_db)
        if _is_valid_non_negative(self.noise_figure_db):
            self.noise_temp_k = nf_db_to_temp(self.noise_figure_db)
        else:
            self.noise_temp_k = None

    def set_noise_temp_k(self, temp_k: float) -> None:
        """Update stage noise using equivalent noise temperature (K) and sync NF."""
        self.noise_input_mode = NoiseInputMode.TEMP_K
        self.noise_temp_k = float(temp_k)
        if _is_valid_non_negative(self.noise_temp_k):
            self.noise_figure_db = temp_to_nf_db(self.noise_temp_k)
        else:
            self.noise_figure_db = None

    def get_gain_linear(self) -> float:
        """Return linear power gain G = 10^(gain_db / 10)."""
        return db_to_linear(self.gain_db)

    def get_noise_temp_k(self) -> float:
        """Return equivalent input noise temperature Te (K)."""
        if self.noise_input_mode == NoiseInputMode.TEMP_K and self.noise_temp_k is not None:
            if not math.isfinite(self.noise_temp_k) or self.noise_temp_k < 0.0:
                raise ValueError(
                    f"Stage '{self.name}' noise temperature must be >= 0 K, got {self.noise_temp_k}."
                )
            return float(self.noise_temp_k)
        if self.noise_figure_db is not None:
            return nf_db_to_temp(self.noise_figure_db)
        if self.noise_temp_k is not None:
            if not math.isfinite(self.noise_temp_k) or self.noise_temp_k < 0.0:
                raise ValueError(
                    f"Stage '{self.name}' noise temperature must be >= 0 K, got {self.noise_temp_k}."
                )
            return float(self.noise_temp_k)
        raise ValueError(f"Stage '{self.name}' has no noise parameter configured.")

    def get_noise_factor(self) -> float:
        """Return linear Noise Factor F = 1 + Te / T0 >= 1."""
        if self.noise_input_mode == NoiseInputMode.TEMP_K and self.noise_temp_k is not None:
            return temp_to_factor(self.noise_temp_k)
        if self.noise_figure_db is not None:
            return nf_db_to_factor(self.noise_figure_db)
        return temp_to_factor(self.get_noise_temp_k())

    def get_noise_figure_db(self) -> float:
        """Return Noise Figure in dB."""
        return factor_to_nf_db(self.get_noise_factor())


@dataclass
class RxAntennaBlock(ReceiverBlock):
    """Receiving antenna source block defining TA, Grx, Si, RF frequency, and bandwidth."""

    noise_temp_k: float = 50.0  # TA (K)
    gain_dbi: float = 40.0  # Receive antenna gain (dBi)
    signal_power_dbw: float = -120.0  # Si at antenna output (dBW)
    rf_freq_hz: float = 12.0e9  # Carrier RF frequency (Hz)
    bandwidth_hz: float = 36.0e6  # Receiver noise bandwidth B (Hz)
    antenna_loss_db: float = 0.0  # Optional internal ohmic/feed loss L_A (dB)
    antenna_phys_temp_k: float = T0_KELVIN  # Physical temperature for L_A (K)
    link_budget_enabled: bool = False
    eirp_dbw: float = 52.0
    slant_range_km: float = 37_500.0
    atm_loss_db: float = 0.3
    rain_fade_db: float = 0.0
    rain_temp_k: float = DEFAULT_RAIN_TEMP_K
    misc_loss_db: float = 0.5
    sky_temp_k: float = 25.0
    ground_temp_k: float = 25.0
    bit_rate_bps: float = 20.0e6
    required_eb_n0_db: float = 5.5
    modcod_name: str = "QPSK 3/4 (DVB-S2)"

    @property
    def block_type(self) -> BlockType:
        return BlockType.RX_ANTENNA

    @property
    def effective_signal_power_dbw(self) -> float:
        """Return signal power Si (dBW) directly or computed from the downlink budget."""
        # Otan to link_budget_enabled einai False, o xristis dinei apeytheias Si/TA· otan einai True,
        # ta dyo parageontai synepes apo EIRP, FSPL kai vroxi gia na mi yparxoun antikrouomenes eisodoi.
        if not self.link_budget_enabled:
            if not math.isfinite(self.signal_power_dbw):
                raise ValueError(
                    f"Antenna '{self.name}' signal_power_dbw must be finite, got {self.signal_power_dbw}."
                )
            return float(self.signal_power_dbw)
        fspl_db = free_space_path_loss_db(self.rf_freq_hz, self.slant_range_km)
        return compute_downlink_received_power_dbw(
            eirp_dbw=self.eirp_dbw,
            fspl_db=fspl_db,
            rx_gain_dbi=self.effective_gain_dbi,
            atm_loss_db=self.atm_loss_db,
            rain_loss_db=self.rain_fade_db,
            misc_loss_db=self.misc_loss_db,
        )

    @property
    def signal_power_w(self) -> float:
        """Signal power at the antenna output in Watts."""
        return dbw_to_watts(self.effective_signal_power_dbw)

    @property
    def signal_power_dbm(self) -> float:
        """Signal power at the antenna output in dBm."""
        return dbw_to_dbm(self.effective_signal_power_dbw)

    @property
    def effective_noise_temp_k(self) -> float:
        """Effective antenna noise temperature, adjusted for rain (if link budget) and loss L_A."""
        if not math.isfinite(self.antenna_loss_db) or self.antenna_loss_db < 0.0:
            raise ValueError(
                f"Antenna '{self.name}' internal loss must be >= 0 dB, got {self.antenna_loss_db}."
            )
        if self.link_budget_enabled:
            base_ta = antenna_temp_with_rain(
                self.sky_temp_k,
                self.ground_temp_k,
                self.rain_fade_db,
                self.rain_temp_k,
            )
        else:
            if not math.isfinite(self.noise_temp_k) or self.noise_temp_k < 0.0:
                raise ValueError(
                    f"Antenna '{self.name}' noise temperature must be >= 0 K, got {self.noise_temp_k}."
                )
            base_ta = float(self.noise_temp_k)
        if self.antenna_loss_db > 0.0:
            return antenna_temp_with_internal_loss(
                base_ta, self.antenna_loss_db, self.antenna_phys_temp_k
            )
        return float(base_ta)

    @property
    def effective_gain_dbi(self) -> float:
        """Net antenna gain after optional internal antenna loss L_A (dBi)."""
        # I eswteriki wmiki apwleia L_A xtypaei dipla to G/T: meiwnei to katharo G_rx kai auxanei ti T'_A.
        return float(self.gain_dbi) - float(self.antenna_loss_db)


@dataclass
class PassiveStageBlock(ReceiverBlock):
    """Base class for passive two-port RF/IF elements with insertion loss and T_phys."""
    # Enopoiei Cable, BPF kai Diplexer/OMT me G = 1/L <= 1 kai ksexwristi T_phys (krisimo gia kryogenika feeds).

    loss_db: float = 1.0  # Positive attenuation in dB (L >= 1 linear)
    physical_temp_k: float = T0_KELVIN  # Thermodynamic temperature T_att (K)

    @property
    def gain_db(self) -> float:
        """Equivalent gain in dB (-loss_db)."""
        return -float(self.loss_db)

    def get_loss_linear(self) -> float:
        """Return linear loss factor L >= 1."""
        if not math.isfinite(self.loss_db) or self.loss_db < 0.0:
            raise ValueError(
                f"{self.__class__.__name__.replace('Block', '')} '{self.name}' "
                f"loss_db must be >= 0 dB, got {self.loss_db}."
            )
        return db_to_linear(self.loss_db)

    def get_gain_linear(self) -> float:
        """Return linear gain G = 1 / L <= 1."""
        return 1.0 / self.get_loss_linear()

    def get_noise_temp_k(self) -> float:
        """Return input-referred noise temperature Te = (L - 1) * T_phys."""
        return attenuator_input_noise_temp(self.loss_db, self.physical_temp_k)

    def get_output_noise_temp_k(self) -> float:
        """Return output-referred self-noise temperature T_out = T_phys * (1 - 1/L)."""
        return attenuator_output_noise_temp(self.loss_db, self.physical_temp_k)

    def get_noise_factor(self) -> float:
        """Return Noise Factor F = 1 + (L - 1) * (T_phys / T0)."""
        return attenuator_noise_factor(self.loss_db, self.physical_temp_k, t0=T0_KELVIN)

    def get_noise_figure_db(self) -> float:
        """Return Noise Figure in dB."""
        return factor_to_nf_db(self.get_noise_factor())


@dataclass
class CableBlock(PassiveStageBlock):
    """Passive transmission line / feeder / waveguide with attenuation loss_db."""

    loss_db: float = 1.0  # Positive attenuation in dB (L >= 1 linear)
    physical_temp_k: float = T0_KELVIN  # Thermodynamic temperature T_att (K)

    @property
    def block_type(self) -> BlockType:
        return BlockType.CABLE


@dataclass
class BandPassFilterBlock(PassiveStageBlock):
    """Passive RF or IF band-pass filter with passband, image rejection, and IL."""

    loss_db: float = 1.0
    physical_temp_k: float = T0_KELVIN
    center_freq_hz: float = 12.0e9
    bandwidth_hz: float = 500.0e6
    image_rejection_db: float = 40.0
    constrain_noise_bandwidth: bool = True

    @property
    def block_type(self) -> BlockType:
        return BlockType.BANDPASS_FILTER

    def passband_edges_hz(self) -> tuple[float, float]:
        """Return (f_low_hz, f_high_hz) 3-dB passband bounds."""
        if not math.isfinite(self.center_freq_hz) or self.center_freq_hz <= 0.0:
            raise ValueError(
                f"Filter '{self.name}' center_freq_hz must be > 0 Hz, got {self.center_freq_hz}."
            )
        if not math.isfinite(self.bandwidth_hz) or self.bandwidth_hz <= 0.0:
            raise ValueError(
                f"Filter '{self.name}' bandwidth_hz must be > 0 Hz, got {self.bandwidth_hz}."
            )
        half_bw = 0.5 * float(self.bandwidth_hz)
        f_low = max(0.0, float(self.center_freq_hz) - half_bw)
        f_high = float(self.center_freq_hz) + half_bw
        return (f_low, f_high)

    def contains_frequency(self, freq_hz: float) -> bool:
        """Return True when freq_hz lies inside the filter passband [f_low, f_high]."""
        if not math.isfinite(freq_hz) or freq_hz < 0.0:
            return False
        f_low, f_high = self.passband_edges_hz()
        # Sxetiki anoxi gia na min apotypwnontai sfalmata floating-point akrivws sta oria tou passband.
        tol = max(1.0, float(self.center_freq_hz)) * 1e-9
        return (f_low - tol) <= freq_hz <= (f_high + tol)

    def fractional_bandwidth(self) -> float:
        """Return fractional bandwidth B / f_c."""
        if not math.isfinite(self.center_freq_hz) or self.center_freq_hz <= 0.0:
            raise ValueError(
                f"Filter '{self.name}' center_freq_hz must be > 0 Hz, got {self.center_freq_hz}."
            )
        if not math.isfinite(self.bandwidth_hz) or self.bandwidth_hz <= 0.0:
            raise ValueError(
                f"Filter '{self.name}' bandwidth_hz must be > 0 Hz, got {self.bandwidth_hz}."
            )
        return float(self.bandwidth_hz) / float(self.center_freq_hz)


@dataclass
class DiplexerOMTBlock(PassiveStageBlock):
    """Antenna feed Diplexer / Orthomode Transducer (OMT) with polarization mismatch."""

    loss_db: float = 0.35
    physical_temp_k: float = T0_KELVIN
    polarization_mismatch_deg: float = 0.0
    tx_rx_isolation_db: float = 80.0

    @property
    def block_type(self) -> BlockType:
        return BlockType.DIPLEXER_OMT

    def get_polarization_loss_db(self) -> float:
        """Return geometric polarization mismatch loss L_pol (dB >= 0)."""
        return polarization_mismatch_loss_db(self.polarization_mismatch_deg)

    def get_polarization_loss_linear(self) -> float:
        """Return linear polarization mismatch attenuation factor (>= 1)."""
        return db_to_linear(self.get_polarization_loss_db())

    def get_total_signal_loss_db(self) -> float:
        """Return combined ohmic insertion loss + polarization mismatch loss (dB)."""
        # Diaxwrizoume tis dyo apwleies: to loss_db paragei thermiko thoryvo (L-1)*T_phys,
        # enw to mismatch polwsis exasthenei mono to epithymito sima xwris na ekpempei extra thoryvo.
        return float(self.loss_db) + self.get_polarization_loss_db()


@dataclass
class LNABlock(ActiveStageBlock):
    """Low Noise Amplifier placed at the RF front-end."""

    gain_db: float = 25.0
    noise_figure_db: Optional[float] = 0.8
    max_input_power_dbm: Optional[float] = -20.0  # Compression / overdrive threshold

    @property
    def block_type(self) -> BlockType:
        return BlockType.LNA


@dataclass
class LNBBlock(ActiveStageBlock):
    """Integrated Low-Noise Block downconverter (LNA + Mixer + internal LO + IF)."""
    # Se antithesi me ton diakrito MixerBlock (opou thelei exwteriko LO edge), to LNB exei enswmatwmeno LO.

    gain_db: float = 55.0
    noise_figure_db: Optional[float] = 0.7
    lo_freq_hz: float = 10.6e9
    sideband: MixerSideband = MixerSideband.LOW_SIDE
    max_input_power_dbm: Optional[float] = -25.0

    @property
    def block_type(self) -> BlockType:
        return BlockType.LNB

    def convert_frequency(
        self, input_freq_hz: float
    ) -> tuple[float, Optional[float]]:
        """Compute (output_freq_hz, image_freq_hz) using the integrated LO."""
        return convert_mixer_frequency(input_freq_hz, self.lo_freq_hz, self.sideband)


@dataclass
class MixerBlock(ActiveStageBlock):
    """Frequency downconverter / mixer stage driven by a Local Oscillator."""

    gain_db: float = -7.0  # Negative denotes conversion loss
    noise_figure_db: Optional[float] = 7.0
    sideband: MixerSideband = MixerSideband.LOW_SIDE

    @property
    def block_type(self) -> BlockType:
        return BlockType.MIXER

    def convert_frequency(
        self, input_freq_hz: float, lo_freq_hz: float
    ) -> tuple[float, Optional[float]]:
        """Compute (output_freq_hz, image_freq_hz) for the configured mixing rule."""
        return convert_mixer_frequency(input_freq_hz, lo_freq_hz, self.sideband)


@dataclass
class LocalOscillatorBlock(ReceiverBlock):
    """Local Oscillator (LO) providing the mixing frequency to a MixerBlock."""

    lo_freq_hz: float = 10.6e9

    @property
    def block_type(self) -> BlockType:
        return BlockType.LOCAL_OSCILLATOR


@dataclass
class IFAmplifierBlock(ActiveStageBlock):
    """Intermediate Frequency (IF) amplification stage."""

    gain_db: float = 30.0
    noise_figure_db: Optional[float] = 6.0

    @property
    def block_type(self) -> BlockType:
        return BlockType.IF_AMPLIFIER


@dataclass
class Connection:
    """Directed edge representing either a main RF/IF signal path or an LO feed."""

    id: str
    source_id: str
    target_id: str
    kind: ConnectionKind = ConnectionKind.SIGNAL


@dataclass
class ReceiverTopology:
    """Graph container representing a complete cascode receiver architecture."""

    name: str = "Untitled Receiver"
    description: str = ""
    blocks: dict[str, ReceiverBlock] = field(default_factory=dict)
    connections: list[Connection] = field(default_factory=list)

    def add_block(self, block: ReceiverBlock) -> ReceiverBlock:
        """Register a block in the topology."""
        if block.id in self.blocks:
            raise ValueError(f"Block with id '{block.id}' already exists in topology.")
        self.blocks[block.id] = block
        return block

    def remove_block(self, block_id: str) -> Optional[ReceiverBlock]:
        """Remove a block and all connections attached to it."""
        removed = self.blocks.pop(block_id, None)
        if removed is not None:
            self.connections = [
                c
                for c in self.connections
                if c.source_id != block_id and c.target_id != block_id
            ]
        return removed

    def connect(
        self,
        source_id: str,
        target_id: str,
        kind: ConnectionKind = ConnectionKind.SIGNAL,
        connection_id: Optional[str] = None,
    ) -> Connection:
        """Create a directed connection between two existing blocks."""
        if source_id not in self.blocks:
            raise ValueError(f"Unknown source block id '{source_id}'.")
        if target_id not in self.blocks:
            raise ValueError(f"Unknown target block id '{target_id}'.")
        if source_id == target_id:
            raise ValueError("Self-loop connections are not permitted.")

        # Return existing connection if exact same link already exists
        for existing in self.connections:
            if (
                existing.source_id == source_id
                and existing.target_id == target_id
                and existing.kind == kind
            ):
                return existing

        cid = connection_id or f"conn_{uuid.uuid4().hex[:8]}"
        conn = Connection(id=cid, source_id=source_id, target_id=target_id, kind=kind)
        self.connections.append(conn)
        return conn

    def disconnect(self, connection_id: str) -> bool:
        """Remove a connection by its id. Returns True if found and removed."""
        before = len(self.connections)
        self.connections = [c for c in self.connections if c.id != connection_id]
        return len(self.connections) < before

    def get_block(self, block_id: str) -> Optional[ReceiverBlock]:
        """Retrieve a block by id, or None if not found."""
        return self.blocks.get(block_id)

    def get_antennas(self) -> list[RxAntennaBlock]:
        """Return all RxAntennaBlock instances in insertion order."""
        return [b for b in self.blocks.values() if isinstance(b, RxAntennaBlock)]

    def get_connected_lo(
        self, mixer_id: str, include_disabled: bool = False
    ) -> Optional[LocalOscillatorBlock]:
        """Return the LocalOscillatorBlock feeding a mixer via a ConnectionKind.LO edge."""
        # Ta LO sindeontai me kexwristo typo akmis (LO) gia na dinoun f_LO xwris na mpainoun sti seira tou Friis.
        for conn in self.connections:
            if conn.target_id == mixer_id and conn.kind == ConnectionKind.LO:
                source = self.blocks.get(conn.source_id)
                if isinstance(source, LocalOscillatorBlock):
                    if include_disabled or source.enabled:
                        return source
        return None

    def ordered_signal_chain(self, include_disabled: bool = False) -> list[ReceiverBlock]:
        """Traverse outgoing SIGNAL connections starting at the primary RxAntennaBlock.

        When include_disabled is False, disabled intermediate stages are traversed
        so downstream connected blocks remain in the chain while disabled blocks
        themselves are bypassed.
        """
        antennas = self.get_antennas()
        if not antennas:
            return []

        start_antenna: Optional[RxAntennaBlock] = None
        for ant in antennas:
            if ant.enabled:
                start_antenna = ant
                break
        if start_antenna is None:
            if include_disabled:
                start_antenna = antennas[0]
            else:
                return []

        # Build adjacency map for SIGNAL edges
        outgoing_signal: dict[str, list[str]] = {}
        for conn in self.connections:
            if conn.kind == ConnectionKind.SIGNAL:
                outgoing_signal.setdefault(conn.source_id, []).append(conn.target_id)

        # Monodromi diadromi me `visited` set gia prostasia apo tyxaious kyklous sto grafo tou xristi.
        # Ta disabled endiamesa blocks den mpainoun sto `chain`, alla synexizoume ti diadromi apo ayta (bypass).
        chain: list[ReceiverBlock] = []
        visited: set[str] = set()
        current: Optional[ReceiverBlock] = start_antenna

        while current is not None and current.id not in visited:
            visited.add(current.id)
            if include_disabled or current.enabled:
                chain.append(current)

            next_block: Optional[ReceiverBlock] = None
            for target_id in outgoing_signal.get(current.id, []):
                if target_id not in visited and target_id in self.blocks:
                    next_block = self.blocks[target_id]
                    break
            current = next_block

        return chain
