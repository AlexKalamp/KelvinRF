"""Physical constants and RF noise/unit conversion helpers.

All formulas follow the course references (ITU-R P.372, Maral & Bousquet,
and the Satellite Link Budget Formulas Reference).
"""

from __future__ import annotations

import math
from typing import Optional, Sequence

# Fundamental physical constants
# To -228.599 dBW/(Hz·K) einai i thesi anaforas gia olo to link budget se dB (N0 = k_B * T se dBW/Hz).
K_BOLTZMANN: float = 1.380649e-23  # J/K (CODATA 2018)
K_BOLTZMANN_DBW_HZ_K: float = 10.0 * math.log10(K_BOLTZMANN)  # ≈ -228.599 dBW/(Hz·K)
SPEED_OF_LIGHT_M_S: float = 299_792_458.0  # Exact SI speed of light in vacuum (m/s)
# T0 = 290 K einai i symvatiki thermokrasia anaforas IEEE/ITU-R P.372 gia NF/F,
# kai den prepei na sygxeeitai me tin pragmatiki T_phys mias vathmidas i ti T_A tis keraias.
T0_KELVIN: float = 290.0  # ITU-R P.372 standard reference temperature (K)
# I vroxi ekpempei sto ypsometro tis troposfairas, opou einai pio krya (~275 K) apo ta 290 K tou edafous.
DEFAULT_RAIN_TEMP_K: float = 275.0  # Typical thermodynamic rain medium temperature (K)

# Common digital satellite modulation & coding presets:
# key -> (display_label, required_eb_n0_db, spectral_efficiency_bps_hz)
MODCOD_PRESETS: dict[str, tuple[str, float, float]] = {
    "bpsk_uncoded": ("BPSK (Uncoded, BER 1e-5)", 9.6, 1.0),
    "qpsk_1_2": ("QPSK 1/2 (DVB-S / FEC)", 4.5, 1.0),
    "qpsk_3_4": ("QPSK 3/4 (DVB-S2)", 5.5, 1.5),
    "8psk_3_4": ("8PSK 3/4 (DVB-S2)", 8.0, 2.25),
    "16apsk_3_4": ("16-APSK 3/4 (DVB-S2X)", 10.2, 3.0),
    "custom": ("Custom Required Eb/N0", 6.0, 1.0),
}


# Elegxos gia NaN/inf noris, wste na mi diadothoun lathos times mesw Friis i log10().
def _require_finite(name: str, value: float) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}.")
    return float(value)


def _require_positive(name: str, value: float) -> float:
    _require_finite(name, value)
    if value <= 0.0:
        raise ValueError(f"{name} must be > 0, got {value}.")
    return float(value)


def _require_non_negative(name: str, value: float) -> float:
    _require_finite(name, value)
    if value < 0.0:
        raise ValueError(f"{name} must be >= 0, got {value}.")
    return float(value)


def db_to_linear(db: float) -> float:
    """Convert a power ratio in dB to linear scale (10^(dB / 10))."""
    val = _require_finite("db", db)
    # Se poly megales/mikres times dB to float64 eite kanei OverflowError eite underflow se 0.0.
    try:
        result = 10.0 ** (val / 10.0)
    except OverflowError as exc:
        raise ValueError(
            f"db value {db} is outside representable positive float64 linear range."
        ) from exc
    if not math.isfinite(result) or result <= 0.0:
        raise ValueError(
            f"db value {db} is outside representable positive float64 linear range."
        )
    return result


def linear_to_db(value: float) -> float:
    """Convert a strictly positive linear power ratio to dB (10 * log10(value))."""
    _require_positive("value", value)
    return 10.0 * math.log10(value)


def watts_to_dbw(watts: float) -> float:
    """Convert power in Watts to dBW."""
    _require_positive("watts", watts)
    return 10.0 * math.log10(watts)


def dbw_to_watts(dbw: float) -> float:
    """Convert power in dBW to Watts."""
    val = _require_finite("dbw", dbw)
    try:
        result = 10.0 ** (val / 10.0)
    except OverflowError as exc:
        raise ValueError(f"dbw value {dbw} overflows float64 Watts.") from exc
    if not math.isfinite(result):
        raise ValueError(f"dbw value {dbw} overflows float64 Watts.")
    return result


def watts_to_dbm(watts: float) -> float:
    """Convert power in Watts to dBm (milliwatt reference)."""
    _require_positive("watts", watts)
    return 10.0 * math.log10(watts) + 30.0


def dbm_to_watts(dbm: float) -> float:
    """Convert power in dBm to Watts."""
    val = _require_finite("dbm", dbm)
    try:
        result = 10.0 ** ((val - 30.0) / 10.0)
    except OverflowError as exc:
        raise ValueError(f"dbm value {dbm} overflows float64 Watts.") from exc
    if not math.isfinite(result):
        raise ValueError(f"dbm value {dbm} overflows float64 Watts.")
    return result


def dbw_to_dbm(dbw: float) -> float:
    """Convert dBW to dBm (dBm = dBW + 30)."""
    _require_finite("dbw", dbw)
    return float(dbw) + 30.0


def dbm_to_dbw(dbm: float) -> float:
    """Convert dBm to dBW (dBW = dBm - 30)."""
    _require_finite("dbm", dbm)
    return float(dbm) - 30.0


def nf_db_to_factor(nf_db: float) -> float:
    """Convert Noise Figure in dB (NF >= 0) to linear Noise Factor F >= 1."""
    # Fysika F >= 1 (NF >= 0 dB): mia vathmida den mporei na afairesei ton yparxonta thermiko thoryvo eisodou.
    val = _require_non_negative("nf_db", nf_db)
    try:
        result = 10.0 ** (val / 10.0)
    except OverflowError as exc:
        raise ValueError(f"nf_db value {nf_db} overflows linear noise factor.") from exc
    if not math.isfinite(result):
        raise ValueError(f"nf_db value {nf_db} overflows linear noise factor.")
    return result


def factor_to_nf_db(factor: float) -> float:
    """Convert linear Noise Factor (F >= 1) to Noise Figure in dB."""
    _require_finite("factor", factor)
    if factor < 1.0:
        raise ValueError(f"Noise factor F must be >= 1.0, got {factor}.")
    return 10.0 * math.log10(factor)


def nf_db_to_temp(nf_db: float, t0: float = T0_KELVIN) -> float:
    """Convert Noise Figure (dB) to equivalent noise temperature Te = T0 * (10^(NF/10) - 1)."""
    # Se doryforikous dektes (opou T_A << 290 K) protimame ti Te (K), giati prostithetai apeytheias sti T_A.
    _require_positive("t0", t0)
    factor = nf_db_to_factor(nf_db)
    result = t0 * (factor - 1.0)
    if not math.isfinite(result):
        raise ValueError(f"nf_db value {nf_db} overflows noise temperature Te.")
    return result


def factor_to_temp(factor: float, t0: float = T0_KELVIN) -> float:
    """Convert linear Noise Factor F >= 1 to equivalent noise temperature Te = (F - 1) * T0."""
    _require_positive("t0", t0)
    _require_finite("factor", factor)
    if factor < 1.0:
        raise ValueError(f"Noise factor F must be >= 1.0, got {factor}.")
    return (factor - 1.0) * t0


def temp_to_factor(temp_k: float, t0: float = T0_KELVIN) -> float:
    """Convert equivalent noise temperature Te >= 0 (K) to Noise Factor F = 1 + Te / T0."""
    _require_non_negative("temp_k", temp_k)
    _require_positive("t0", t0)
    return 1.0 + (temp_k / t0)


def temp_to_nf_db(temp_k: float, t0: float = T0_KELVIN) -> float:
    """Convert equivalent noise temperature Te >= 0 (K) to Noise Figure (dB)."""
    factor = temp_to_factor(temp_k, t0=t0)
    return 10.0 * math.log10(factor)


def attenuator_input_noise_temp(loss_db: float, t_phys_k: float = T0_KELVIN) -> float:
    """Input-referred equivalent noise temperature of a passive lossy element.

    Formula: Te_att = (L - 1) * T_phys, where L = 10^(loss_db / 10) >= 1.
    """
    # Anagwgi stin eisodo: o idios o exasthenitis paragei T_out = T_phys*(1 - 1/L) stin exodo,
    # kai diairontas me to kerdos G = 1/L pairnoume Te = (L - 1)*T_phys gia ton typo tou Friis.
    _require_non_negative("loss_db", loss_db)
    _require_non_negative("t_phys_k", t_phys_k)
    loss_linear = db_to_linear(loss_db)
    result = (loss_linear - 1.0) * t_phys_k
    if not math.isfinite(result):
        raise ValueError(
            f"loss_db={loss_db} and t_phys_k={t_phys_k} overflow noise temperature Te."
        )
    return result


def attenuator_output_noise_temp(loss_db: float, t_phys_k: float = T0_KELVIN) -> float:
    """Output-referred noise temperature generated by a passive lossy element.

    Formula: T_out = Te_att / L = T_phys * (1 - 1 / L).
    """
    _require_non_negative("loss_db", loss_db)
    _require_non_negative("t_phys_k", t_phys_k)
    loss_linear = db_to_linear(loss_db)
    return t_phys_k * (1.0 - 1.0 / loss_linear)


def attenuator_noise_factor(
    loss_db: float,
    t_phys_k: float = T0_KELVIN,
    t0: float = T0_KELVIN,
) -> float:
    """Standard noise factor of a passive attenuator referenced to T0.

    Formula: F = 1 + (L - 1) * (T_phys / T0). Reduces to F = L when T_phys == T0.
    """
    # I gnwsti sxesi F = L (NF = Loss_dB) isxyei MONO otan T_phys == T0 = 290 K.
    _require_non_negative("loss_db", loss_db)
    _require_non_negative("t_phys_k", t_phys_k)
    _require_positive("t0", t0)
    loss_linear = db_to_linear(loss_db)
    result = 1.0 + (loss_linear - 1.0) * (t_phys_k / t0)
    if not math.isfinite(result):
        raise ValueError(
            f"loss_db={loss_db} and t_phys_k={t_phys_k} overflow noise factor F."
        )
    return result


def antenna_temp_with_rain(
    t_sky_k: float,
    t_ground_k: float,
    rain_loss_db: float = 0.0,
    t_rain_k: float = DEFAULT_RAIN_TEMP_K,
) -> float:
    """Compute earth-station antenna noise temperature under clear-sky or rain conditions.

    Formula: TA = T_sky / L_rain + T_rain * (1 - 1 / L_rain) + T_ground.
    """
    # Aktinovoliki metafora: i vroxi exasthenei to kryo ouranio vathos (T_sky/L_rain)
    # KAI ekpempei diko tis thermiko thoryvo T_rain*(1 - 1/L_rain).
    # O T_ground den diaireitai me L_rain giati mpainei apo tous pleurikous lovous topika.
    _require_non_negative("t_sky_k", t_sky_k)
    _require_non_negative("t_ground_k", t_ground_k)
    _require_non_negative("rain_loss_db", rain_loss_db)
    _require_non_negative("t_rain_k", t_rain_k)
    l_rain = db_to_linear(rain_loss_db)
    return (t_sky_k / l_rain) + t_rain_k * (1.0 - 1.0 / l_rain) + t_ground_k


def antenna_temp_with_internal_loss(
    t_a_k: float,
    antenna_loss_db: float,
    t_phys_k: float = T0_KELVIN,
) -> float:
    """Adjust antenna noise temperature for internal antenna ohmic/feed loss L_A.

    Formula: T'_A = T_A / L_A + T_phys * (1 - 1 / L_A).
    """
    # Oi wmikoi/feed apoleies tis keraias drun meta tin T_A (kai gia T_sky kai gia T_ground),
    # opote exasthenoun olokliri ti T_A kai prosthetoun thoryvo T_phys*(1 - 1/L_A) stin exodo tis.
    _require_non_negative("t_a_k", t_a_k)
    _require_non_negative("antenna_loss_db", antenna_loss_db)
    _require_non_negative("t_phys_k", t_phys_k)
    if antenna_loss_db == 0.0:
        return float(t_a_k)
    l_ant = db_to_linear(antenna_loss_db)
    return (t_a_k / l_ant) + t_phys_k * (1.0 - 1.0 / l_ant)


def polarization_mismatch_loss_db(angle_deg: float) -> float:
    """Compute polarization mismatch loss L_pol = -20 * log10(cos(angle)) in dB (>= 0)."""
    # To ilektriko pedio provallitai me cos(angle), ara i isxys me cos^2(angle) -> -20*log10(cos).
    # Stis 90 moires exoume pliri akyrwsi (cos = 0) kai apeiri apwleia.
    _require_non_negative("angle_deg", angle_deg)
    if angle_deg >= 90.0:
        raise ValueError(
            f"Polarization mismatch angle_deg must be < 90 deg, got {angle_deg}."
        )
    if angle_deg == 0.0:
        return 0.0
    return -20.0 * math.log10(math.cos(math.radians(angle_deg)))


def xpd_from_axial_ratio_db(axial_ratio_db: float) -> float:
    """Compute Cross-Polarization Discrimination (XPD) in dB from Axial Ratio (dB)."""
    _require_non_negative("axial_ratio_db", axial_ratio_db)
    if axial_ratio_db == 0.0:
        return math.inf
    # Xrisimopoioume expm1(x) = r - 1 (opou r = 10^(AR/20)) anti gia 10**(AR/20) - 1,
    # gia na apofygoume catastrophic cancellation otan AR -> 0 dB.
    # O klassikos typos (r + 1)/(r - 1) ginetai isodynama (2 + diff)/diff.
    x = float(axial_ratio_db) * math.log(10.0) / 20.0
    try:
        diff = math.expm1(x)
    except OverflowError:
        return 0.0
    if diff <= 0.0:
        return math.inf
    if not math.isfinite(diff):
        return 0.0
    return 20.0 * math.log10((2.0 + diff) / diff)


def format_frequency(freq_hz: float) -> str:
    """Format a frequency in Hz into a clean human-readable string (Hz/kHz/MHz/GHz)."""
    _require_finite("freq_hz", freq_hz)
    abs_f = abs(freq_hz)
    if abs_f >= 1.0e9:
        return f"{freq_hz / 1.0e9:.4g} GHz"
    if abs_f >= 1.0e6:
        return f"{freq_hz / 1.0e6:.4g} MHz"
    if abs_f >= 1.0e3:
        return f"{freq_hz / 1.0e3:.4g} kHz"
    return f"{freq_hz:.4g} Hz"


def free_space_path_loss_db(freq_hz: float, distance_km: float) -> float:
    """Compute Free-Space Path Loss FSPL = 20 * log10(4 * pi * d * f / c) in dB."""
    # Prokyptei apo ti sfairiki eksaplosi isxyos (4*pi*d)^2 me isotropiko anoigma keraias lambda^2/(4*pi), opou lambda = c/f.
    f = _require_positive("freq_hz", freq_hz)
    d_km = _require_positive("distance_km", distance_km)
    distance_m = d_km * 1000.0
    return 20.0 * math.log10((4.0 * math.pi * distance_m * f) / SPEED_OF_LIGHT_M_S)


def compute_downlink_received_power_dbw(
    eirp_dbw: float,
    fspl_db: float,
    rx_gain_dbi: float,
    atm_loss_db: float = 0.0,
    rain_loss_db: float = 0.0,
    misc_loss_db: float = 0.0,
) -> float:
    """Compute downlink received signal power Si (dBW) at Rx antenna reference plane."""
    eirp = _require_finite("eirp_dbw", eirp_dbw)
    fspl = _require_non_negative("fspl_db", fspl_db)
    grx = _require_finite("rx_gain_dbi", rx_gain_dbi)
    latm = _require_non_negative("atm_loss_db", atm_loss_db)
    lrain = _require_non_negative("rain_loss_db", rain_loss_db)
    lmisc = _require_non_negative("misc_loss_db", misc_loss_db)
    return eirp - fspl - latm - lrain - lmisc + grx


def compute_eb_n0_db(c_n0_db_hz: float, bit_rate_bps: float) -> float:
    """Compute energy-per-bit to noise PSD ratio Eb/N0 = C/N0 - 10*log10(Rb) in dB."""
    # Eb = C * Tb = C / Rb, opote se dB afairoume 10*log10(Rb).
    # Otan T_sys = 0 K to C/N0 einai +inf, ara to Eb/N0 parameinei +inf xwris ValueError.
    rb = _require_positive("bit_rate_bps", bit_rate_bps)
    if math.isinf(c_n0_db_hz) and c_n0_db_hz > 0.0:
        return math.inf
    cn0 = _require_finite("c_n0_db_hz", c_n0_db_hz)
    return cn0 - 10.0 * math.log10(rb)


def _calculate_cascaded_threshold_dbm(
    gains_linear: Sequence[float],
    stage_thresholds_dbm: Sequence[Optional[float]],
    name: str,
) -> Optional[float]:
    """Compute input-referred cascaded threshold (IIP3 or P1dB) in dBm via reciprocal sum."""
    # Antistrofo athroisma se mW (worst-case symfasiki prosarmogi): 1/P_casc = sum(G_cum_before_k / P_k).
    # To proigoumeno kerdos enisxyei to sima prin mpei sti vathmida k, opote oi epomenes vathmides
    # koresontai/paraparamorfonontai pio grigora kai kyriarxoun sti mi-grammikotita.
    if len(gains_linear) != len(stage_thresholds_dbm):
        raise ValueError(
            f"gains_linear and {name} must have equal lengths "
            f"({len(gains_linear)} != {len(stage_thresholds_dbm)})."
        )
    cum_gain = 1.0
    inv_sum_mw = 0.0
    has_any = False
    for idx, (g_lin, thr_dbm) in enumerate(zip(gains_linear, stage_thresholds_dbm)):
        g = _require_positive(f"gains_linear[{idx}]", g_lin)
        if not math.isfinite(cum_gain) or cum_gain <= 0.0:
            raise ValueError(
                "Cumulative chain gain overflowed or underflowed float64 range."
            )
        if thr_dbm is not None:
            t_val = _require_finite(f"{name}[{idx}]", thr_dbm)
            has_any = True
            thr_mw = db_to_linear(t_val)
            inv_sum_mw += cum_gain / thr_mw
            if not math.isfinite(inv_sum_mw):
                raise ValueError(
                    f"Cascaded {name} reciprocal power sum overflowed float64 range."
                )
        # To cum_gain pollaplasiazetai META to stadio k giati to orio einai anagmeno stin EISODO tis vathmidas k.
        cum_gain *= g
    if not has_any or inv_sum_mw <= 0.0:
        return None
    return -10.0 * math.log10(inv_sum_mw)


def calculate_cascaded_iip3_dbm(
    gains_linear: Sequence[float],
    stage_iip3_dbm: Sequence[Optional[float]],
) -> Optional[float]:
    """Compute cascaded input-referred IP3 in dBm (ignoring stages with IIP3=None)."""
    return _calculate_cascaded_threshold_dbm(
        gains_linear, stage_iip3_dbm, "stage_iip3_dbm"
    )


def calculate_cascaded_p1db_dbm(
    gains_linear: Sequence[float],
    stage_p1db_dbm: Sequence[Optional[float]],
) -> Optional[float]:
    """Compute cascaded input-referred 1-dB compression point in dBm."""
    return _calculate_cascaded_threshold_dbm(
        gains_linear, stage_p1db_dbm, "stage_p1db_dbm"
    )


def calculate_mds_dbm(
    t_sys_k: float, bandwidth_hz: float, snr_min_db: float = 0.0
) -> float:
    """Compute Minimum Detectable Signal MDS = 10*log10(k_B * T_sys * B) + 30 + SNR_min (dBm)."""
    # Idanikos athorivos dektis (T_sys = 0 K) exei katwfli -inf dBm, apofeygontas log10(0).
    tsys = _require_non_negative("t_sys_k", t_sys_k)
    bw = _require_positive("bandwidth_hz", bandwidth_hz)
    snr_min = _require_finite("snr_min_db", snr_min_db)
    if tsys == 0.0:
        return -math.inf
    noise_w = K_BOLTZMANN * tsys * bw
    return watts_to_dbm(noise_w) + snr_min


def calculate_sfdr_db(iip3_dbm: float, noise_floor_dbm: float) -> float:
    """Compute Spurious-Free Dynamic Range SFDR = (2/3) * (IIP3 - N_floor) in dB."""
    # O syntelestis 2/3 prokyptei epeidi ta IM3 anevainoun me klisi 3:1 (dB) enw to themeliwdes 1:1:
    # eksiswnontas IM3 = N_floor (3*P_in - 2*IIP3 = N_floor) pairnoume SFDR = (2/3)*(IIP3 - N_floor).
    iip3 = _require_finite("iip3_dbm", iip3_dbm)
    if math.isinf(noise_floor_dbm) and noise_floor_dbm < 0.0:
        return math.inf
    nf_fl = _require_finite("noise_floor_dbm", noise_floor_dbm)
    return (2.0 / 3.0) * (iip3 - nf_fl)
