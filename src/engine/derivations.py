"""Pure-Python step-by-step LaTeX mathematical derivation builder for active circuits."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional

from src.i18n import L, block_label, translate_architecture

from .calculator import ChainAnalysisResult, StageMetrics
from .constants import (
    K_BOLTZMANN,
    T0_KELVIN,
    antenna_temp_with_rain,
    db_to_linear,
    format_frequency,
)
from .models import (
    ActiveStageBlock,
    BandPassFilterBlock,
    CableBlock,
    DiplexerOMTBlock,
    LNBBlock,
    MixerBlock,
    MixerSideband,
    NoiseInputMode,
    PassiveStageBlock,
    ReceiverBlock,
    ReceiverTopology,
    RxAntennaBlock,
)


# Olo to derivation pipeline einai pure-Python (xwris GUI/Qt imports) kai paragei
# zeygaria (latex_expr, plain_alt_text) symvata me Matplotlib mathtext, HTML kai raw LaTeX export.
@dataclass(frozen=True)
class DerivationStep:
    """Single calculation step with LaTeX equations and brief physics explanation."""

    subtitle: str
    equations: tuple[tuple[str, str], ...]  # (latex_expr, plain_alt_text)
    explanation: str


@dataclass(frozen=True)
class DerivationSection:
    """Logical section grouping related calculation steps for an active circuit."""

    title: str
    summary: str
    steps: tuple[DerivationStep, ...]


@dataclass(frozen=True)
class CircuitDerivation:
    """Complete live mathematical derivation and raw LaTeX export for a topology."""

    topology_name: str
    architecture_type: str
    sections: tuple[DerivationSection, ...]
    raw_latex: str


def _lnum(
    val: Optional[float],
    decimals: int = 2,
    *,
    signed: bool = False,
    sci_threshold: tuple[float, float] = (1e-3, 1e5),
) -> str:
    """Format a scalar cleanly for Matplotlib-compatible LaTeX math strings."""
    if val is None:
        return r"\mathrm{N/A}"
    if math.isnan(val):
        return r"\mathrm{NaN}"
    if math.isinf(val):
        if val < 0.0:
            return r"-\infty"
        return r"+\infty" if signed else r"\infty"

    # Eksoudeuterwnei to arnhtiko mhden (-0.0) prin apo formatting se LaTeX.
    if val == 0.0:
        val = 0.0
    abs_v = abs(val)
    # Gia akraies klimakes (p.x. k_B = 1.38e-23 h W isxys) xrhsimopoioume
    # \times 10^{n} wste na diathreitai h akriveia kai na diavazetai kathara.
    if abs_v > 0.0 and (abs_v < sci_threshold[0] or abs_v >= sci_threshold[1]):
        sci_dec = max(decimals, 2)
        mantissa_s, exp_s = f"{val:.{sci_dec}e}".split("e")
        exp_int = int(exp_s)
        prefix = "+" if (signed and val > 0.0) else ""
        return rf"{prefix}{mantissa_s} \times 10^{{{exp_int}}}"

    spec = f"+.{decimals}f" if signed else f".{decimals}f"
    return format(val, spec)


def _lfreq(freq_hz: float) -> str:
    """Format a frequency in Hz cleanly for LaTeX math expressions."""
    if not math.isfinite(freq_hz):
        return _lnum(freq_hz)
    abs_f = abs(freq_hz)
    if abs_f >= 1e9:
        scaled, unit = freq_hz / 1e9, "GHz"
    elif abs_f >= 1e6:
        scaled, unit = freq_hz / 1e6, "MHz"
    elif abs_f >= 1e3:
        scaled, unit = freq_hz / 1e3, "kHz"
    else:
        scaled, unit = freq_hz, "Hz"

    # Periorizei ta peritta mhdenika (12.0000 -> 12) kai apofeygei "-0 GHz" sto mathtext.
    if 1e-3 <= abs(scaled) < 1e5:
        s = f"{scaled:.4f}".rstrip("0").rstrip(".")
        if s == "-0":
            s = "0"
    else:
        s = _lnum(scaled, 2)
    return rf"{s}\ \mathrm{{{unit}}}"


def _stage_role_label(block: ReceiverBlock) -> str:
    """Human-readable role label for a block without unsafe LaTeX characters."""
    if isinstance(block, LNBBlock):
        return L("LNB (Low-Noise Block)", "LNB (Μονάδα Χαμηλού Θορύβου)")
    return block_label(block.block_type)


def _build_antenna_section(
    antenna: RxAntennaBlock,
    stage_blocks: list[ReceiverBlock],
    analysis: ChainAnalysisResult,
) -> DerivationSection:
    steps: list[DerivationStep] = []

    t_a_eff = analysis.antenna_temp_k
    g_rx_eff = analysis.antenna_gain_dbi
    eqs: list[tuple[str, str]] = []
    if antenna.link_budget_enabled:
        base_ta = antenna_temp_with_rain(
            antenna.sky_temp_k,
            antenna.ground_temp_k,
            antenna.rain_fade_db,
            antenna.rain_temp_k,
        )
        if antenna.rain_fade_db > 0.0:
            l_rain = db_to_linear(antenna.rain_fade_db)
            eqs.append(
                (
                    rf"L_{{\mathrm{{rain}}}} = 10^{{{_lnum(antenna.rain_fade_db)}/10}} = {_lnum(l_rain, 3)}",
                    f"L_rain = {_lnum(l_rain, 3)}",
                )
            )
            eqs.append(
                (
                    rf"T_A = \frac{{T_{{\mathrm{{sky}}}}}}{{L_{{\mathrm{{rain}}}}}} + T_m\left(1 - \frac{{1}}{{L_{{\mathrm{{rain}}}}}}\right) + T_{{\mathrm{{ground}}}} = "
                    rf"\frac{{{_lnum(antenna.sky_temp_k)}}}{{{_lnum(l_rain, 3)}}} + {_lnum(antenna.rain_temp_k)}\left(1 - \frac{{1}}{{{_lnum(l_rain, 3)}}}\right) + {_lnum(antenna.ground_temp_k)} = {_lnum(base_ta)}\ \mathrm{{K}}",
                    f"T_A = {_lnum(base_ta)} K",
                )
            )
        else:
            eqs.append(
                (
                    rf"T_A = T_{{\mathrm{{sky}}}} + T_{{\mathrm{{ground}}}} = {_lnum(antenna.sky_temp_k)} + {_lnum(antenna.ground_temp_k)} = {_lnum(base_ta)}\ \mathrm{{K}}",
                    f"T_A = {_lnum(base_ta)} K",
                )
            )
    else:
        base_ta = float(antenna.noise_temp_k)

    if antenna.antenna_loss_db > 0.0:
        l_a_lin = db_to_linear(antenna.antenna_loss_db)
        eqs.extend(
            [
                (
                    rf"L_A = 10^{{{_lnum(antenna.antenna_loss_db)}/10}} = {_lnum(l_a_lin, 3)},\quad "
                    rf"G_{{\mathrm{{rx,eff}}}} = {_lnum(antenna.gain_dbi)} - {_lnum(antenna.antenna_loss_db)} = {_lnum(g_rx_eff)}\ \mathrm{{dBi}}",
                    f"L_A = {_lnum(l_a_lin, 3)}, G_rx,eff = {_lnum(g_rx_eff)} dBi",
                ),
                (
                    rf"T_{{A,\mathrm{{eff}}}} = \frac{{T_A}}{{L_A}} + T_{{\mathrm{{phys}},A}}\left(1 - \frac{{1}}{{L_A}}\right) = "
                    rf"\frac{{{_lnum(base_ta)}}}{{{_lnum(l_a_lin, 3)}}} + {_lnum(antenna.antenna_phys_temp_k)}\left(1 - \frac{{1}}{{{_lnum(l_a_lin, 3)}}}\right) = {_lnum(t_a_eff)}\ \mathrm{{K}}",
                    f"T_A,eff = {_lnum(t_a_eff)} K",
                ),
            ]
        )
        exp = L(
            f"Internal antenna feed loss ({antenna.antenna_loss_db:g} dB) attenuates antenna gain and "
            "adds self-thermal noise to yield the effective noise temperature T_A,eff.",
            f"Η εσωτερική απώλεια της κεραίας ({antenna.antenna_loss_db:g} dB) εξασθενεί το κέρδος της και "
            "προσθέτει θερμικό αυτο-θόρυβο δίνοντας την ενεργή θερμοκρασία θορύβου T_A,eff.",
        )
    else:
        eqs.append(
            (
                rf"T_{{A,\mathrm{{eff}}}} = T_A = {_lnum(t_a_eff)}\ \mathrm{{K}},\quad "
                rf"G_{{\mathrm{{rx,eff}}}} = {_lnum(g_rx_eff)}\ \mathrm{{dBi}}",
                f"T_A,eff = {_lnum(t_a_eff)} K, G_rx,eff = {_lnum(g_rx_eff)} dBi",
            )
        )
        exp = L(
            "With zero internal antenna loss (L_A = 0 dB), the effective antenna noise temperature "
            "and gain equal the configured sky/ground values.",
            "Με μηδενική εσωτερική απώλεια (L_A = 0 dB), η ενεργή θερμοκρασία θορύβου και το κέρδος "
            "ισούνται με τις ονομαστικές τιμές της κεραίας.",
        )
    steps.append(
        DerivationStep(
            subtitle=L(
                f"{antenna.name} — Effective Temperature & Gain",
                f"{antenna.name} — Ενεργή Θερμοκρασία & Κέρδος",
            ),
            equations=tuple(eqs),
            explanation=exp,
        )
    )

    # Effective noise bandwidth (check constraining Band-Pass Filters)
    constraining_bpfs = [
        b
        for b in stage_blocks
        if isinstance(b, BandPassFilterBlock) and b.constrain_noise_bandwidth
    ]
    b_eff = analysis.bandwidth_hz
    if constraining_bpfs:
        bw_terms = ", ".join(
            [_lfreq(antenna.bandwidth_hz)] + [_lfreq(b.bandwidth_hz) for b in constraining_bpfs]
        )
        bw_eq = (
            rf"B_{{\mathrm{{eff}}}} = \min({bw_terms}) = {_lfreq(b_eff)}",
            f"B_eff = {_lfreq(b_eff)}",
        )
        bw_exp = L(
            "One or more constraining Band-Pass Filters limit the receiver's effective noise "
            "bandwidth B_eff to the narrowest passband in the chain.",
            "Ένα ή περισσότερα περιοριστικά Φίλτρα Ζώνης καθορίζουν το ενεργό εύρος ζώνης θορύβου "
            "B_eff στο στενότερο φίλτρο της αλυσίδας.",
        )
    else:
        bw_eq = (
            rf"B_{{\mathrm{{eff}}}} = B_{{\mathrm{{ant}}}} = {_lfreq(b_eff)}",
            f"B_eff = {_lfreq(b_eff)}",
        )
        bw_exp = L(
            "Effective noise bandwidth is set by the Rx Antenna bandwidth B_ant.",
            "Το ενεργό εύρος ζώνης θορύβου καθορίζεται από το εύρος B_ant της κεραίας.",
        )

    sig_eq = (
        rf"S_i = {_lnum(analysis.signal_in_dbw)}\ \mathrm{{dBW}} = {_lnum(analysis.signal_in_dbm)}\ \mathrm{{dBm}} = {_lnum(analysis.signal_in_w, 2)}\ \mathrm{{W}}",
        f"Si = {_lnum(analysis.signal_in_dbw)} dBW",
    )
    if t_a_eff > 0.0:
        noise_eqs = [
            sig_eq,
            bw_eq,
            (
                rf"N_{{0,\mathrm{{in}}}} = k_B\,T_{{A,\mathrm{{eff}}}} = ({_lnum(K_BOLTZMANN, 3)})({_lnum(t_a_eff)}) = {_lnum(analysis.n0_input_w_per_hz, 2)}\ \mathrm{{W/Hz}}\ ({_lnum(analysis.n0_input_dbw_per_hz)}\ \mathrm{{dBW/Hz}})",
                f"N0,in = {_lnum(analysis.n0_input_dbw_per_hz)} dBW/Hz",
            ),
            (
                rf"N_{{\mathrm{{in}}}} = N_{{0,\mathrm{{in}}}}\,B_{{\mathrm{{eff}}}} = {_lnum(analysis.noise_in_w, 2)}\ \mathrm{{W}}\ ({_lnum(analysis.noise_in_dbw)}\ \mathrm{{dBW}})",
                f"Nin = {_lnum(analysis.noise_in_dbw)} dBW",
            ),
            (
                rf"\mathrm{{SNR}}_{{\mathrm{{in}}}} = S_i - N_{{\mathrm{{in}}}} = {_lnum(analysis.signal_in_dbw)} - ({_lnum(analysis.noise_in_dbw)}) = {_lnum(analysis.snr_in_db)}\ \mathrm{{dB}}",
                f"SNR_in = {_lnum(analysis.snr_in_db)} dB",
            ),
        ]
        noise_exp = L(
            f"{bw_exp} Thermal input noise power N_in = k_B·T_A,eff·B_eff establishes the baseline "
            "input SNR before receiver amplification.",
            f"{bw_exp} Η θερμική ισχύς θορύβου εισόδου N_in = k_B·T_A,eff·B_eff καθορίζει το "
            "αρχικό SNR_in πριν την ενίσχυση.",
        )
    # Eidikh periptwsh idanikhs keraias 0 K: apofeygoume log(0)/diairesh me 0
    # kai deixnoume rhta N_in = 0 W, SNR_in = +inf dB.
    else:
        noise_eqs = [
            sig_eq,
            bw_eq,
            (
                rf"T_{{A,\mathrm{{eff}}}} = 0\ \mathrm{{K}} \;\Rightarrow\; N_{{\mathrm{{in}}}} = 0\ \mathrm{{W}},\quad \mathrm{{SNR}}_{{\mathrm{{in}}}} = +\infty\ \mathrm{{dB}}",
                "TA,eff = 0 K => Nin = 0 W, SNR_in = +inf dB",
            ),
        ]
        noise_exp = L(
            f"{bw_exp} An ideal 0 K antenna injects zero thermal input noise, yielding infinite input SNR.",
            f"{bw_exp} Ιδανική κεραία 0 K εισάγει μηδενικό θερμικό θόρυβο, δίνοντας άπειρο SNR εισόδου.",
        )

    steps.append(
        DerivationStep(
            subtitle=L(
                "Input Signal, Bandwidth & Reference Noise",
                "Σήμα Εισόδου, Εύρος Ζώνης & Θόρυβος Αναφοράς",
            ),
            equations=tuple(noise_eqs),
            explanation=noise_exp,
        )
    )
    return DerivationSection(
        title=L(
            "1. Rx Antenna & Input Reference",
            "1. Κεραία Λήψης & Αναφορά Εισόδου",
        ),
        summary=L(
            f"Input carrier at {format_frequency(analysis.rf_freq_hz)} with B_eff = {format_frequency(b_eff)}.",
            f"Φέρον εισόδου στα {format_frequency(analysis.rf_freq_hz)} με B_eff = {format_frequency(b_eff)}.",
        ),
        steps=tuple(steps),
    )


def _build_stages_section(
    stage_blocks: list[ReceiverBlock],
    analysis: ChainAnalysisResult,
) -> Optional[DerivationSection]:
    if not stage_blocks:
        return None

    steps: list[DerivationStep] = []
    for k, block in enumerate(stage_blocks, start=1):
        st = analysis.stages[k]
        eqs: list[tuple[str, str]] = []
        role = _stage_role_label(block)

        if isinstance(block, PassiveStageBlock):
            loss_lin = block.get_loss_linear()
            eqs.append(
                (
                    rf"L_{k} = 10^{{{_lnum(block.loss_db)}/10}} = {_lnum(loss_lin, 3)},\quad "
                    rf"G_{k} = \frac{{1}}{{L_{k}}} = {_lnum(st.stage_gain_linear, 3)}\ ({_lnum(st.stage_gain_db, signed=True)}\ \mathrm{{dB}})",
                    f"L{k} = {_lnum(loss_lin, 3)}, G{k} = {_lnum(st.stage_gain_linear, 3)}",
                )
            )
            eqs.append(
                (
                    rf"T_{{e,{k}}} = (L_{k} - 1)\,T_{{\mathrm{{phys}},{k}}} = ({_lnum(loss_lin, 3)} - 1)({_lnum(block.physical_temp_k)}) = {_lnum(st.stage_noise_temp_k)}\ \mathrm{{K}}",
                    f"Te,{k} = {_lnum(st.stage_noise_temp_k)} K",
                )
            )
            eqs.append(
                (
                    rf"F_{k} = 1 + \frac{{T_{{e,{k}}}}}{{T_0}} = {_lnum(st.stage_noise_factor, 3)},\quad "
                    rf"\mathrm{{NF}}_{k} = 10\log_{{10}}(F_{k}) = {_lnum(st.stage_noise_figure_db)}\ \mathrm{{dB}}",
                    f"F{k} = {_lnum(st.stage_noise_factor, 3)}, NF{k} = {_lnum(st.stage_noise_figure_db)} dB",
                )
            )
            exp = L(
                f"Passive {role} attenuates signal by L_{k} and generates input-referred thermal noise "
                f"proportional to (L_{k} − 1)·T_phys.",
                f"Το παθητικό στάδιο {role} εξασθενεί το σήμα κατά L_{k} και παράγει θερμικό θόρυβο "
                f"αναφοράς εισόδου ανάλογο του (L_{k} − 1)·T_phys.",
            )
            if isinstance(block, DiplexerOMTBlock) and block.polarization_mismatch_deg > 0.0:
                pol_db = block.get_polarization_loss_db()
                eqs.append(
                    (
                        rf"L_{{\mathrm{{pol}},{k}}} = -20\log_{{10}}(\cos({_lnum(block.polarization_mismatch_deg, 1)}^\circ)) = {_lnum(pol_db)}\ \mathrm{{dB}}",
                        f"L_pol,{k} = {_lnum(pol_db)} dB",
                    )
                )
                exp += L(
                    " Geometric polarization mismatch reduces desired carrier power and G/T by "
                    f"L_pol = {pol_db:.2f} dB without lowering thermal noise.",
                    " Η γεωμετρική απόκλιση πόλωσης μειώνει την ισχύ φέροντος και το G/T κατά "
                    f"L_pol = {pol_db:.2f} dB χωρίς να μειώνει τον θερμικό θόρυβο.",
                )
        elif isinstance(block, ActiveStageBlock):
            eqs.append(
                (
                    rf"G_{k} = 10^{{{_lnum(st.stage_gain_db)}/10}} = {_lnum(st.stage_gain_linear, 3)}\ ({_lnum(st.stage_gain_db, signed=True)}\ \mathrm{{dB}})",
                    f"G{k} = {_lnum(st.stage_gain_linear, 3)}",
                )
            )
            if block.noise_input_mode == NoiseInputMode.TEMP_K:
                eqs.append(
                    (
                        rf"T_{{e,{k}}} = {_lnum(st.stage_noise_temp_k)}\ \mathrm{{K}},\quad "
                        rf"F_{k} = 1 + \frac{{T_{{e,{k}}}}}{{T_0}} = 1 + \frac{{{_lnum(st.stage_noise_temp_k)}}}{{{_lnum(T0_KELVIN, 1)}}} = {_lnum(st.stage_noise_factor, 3)}",
                        f"Te,{k} = {_lnum(st.stage_noise_temp_k)} K, F{k} = {_lnum(st.stage_noise_factor, 3)}",
                    )
                )
                eqs.append(
                    (
                        rf"\mathrm{{NF}}_{k} = 10\log_{{10}}(F_{k}) = {_lnum(st.stage_noise_figure_db)}\ \mathrm{{dB}}",
                        f"NF{k} = {_lnum(st.stage_noise_figure_db)} dB",
                    )
                )
                exp = L(
                    f"Active {role} specified by equivalent noise temperature T_e,{k}; converted "
                    f"to Noise Factor F_{k} and Noise Figure NF_{k} at T₀ = 290 K.",
                    f"Ενεργή βαθμίδα {role} με δεδομένη ισοδύναμη θερμοκρασία θορύβου T_e,{k}· "
                    f"μετατροπή σε F_{k} και NF_{k} στους T₀ = 290 K.",
                )
            else:
                eqs.append(
                    (
                        rf"\mathrm{{NF}}_{k} = {_lnum(st.stage_noise_figure_db)}\ \mathrm{{dB}},\quad "
                        rf"F_{k} = 10^{{{_lnum(st.stage_noise_figure_db)}/10}} = {_lnum(st.stage_noise_factor, 3)}",
                        f"NF{k} = {_lnum(st.stage_noise_figure_db)} dB, F{k} = {_lnum(st.stage_noise_factor, 3)}",
                    )
                )
                eqs.append(
                    (
                        rf"T_{{e,{k}}} = (F_{k} - 1)\,T_0 = ({_lnum(st.stage_noise_factor, 3)} - 1)({_lnum(T0_KELVIN, 1)}) = {_lnum(st.stage_noise_temp_k)}\ \mathrm{{K}}",
                        f"Te,{k} = {_lnum(st.stage_noise_temp_k)} K",
                    )
                )
                exp = L(
                    f"Active {role} specified by Noise Figure NF_{k}; converted to linear Noise Factor "
                    f"F_{k} and equivalent input noise temperature T_e,{k} at T₀ = 290 K.",
                    f"Ενεργή βαθμίδα {role} με δεδομένο Δείκτη Θορύβου NF_{k}· μετατροπή σε γραμμικό "
                    f"F_{k} και ισοδύναμη θερμοκρασία θορύβου T_e,{k} στους T₀ = 290 K.",
                )

        steps.append(
            DerivationStep(
                subtitle=L(f"Stage {k}: {block.name}", f"Βαθμίδα {k}: {block.name}")
                if block.name.strip().lower() == role.strip().lower()
                else L(
                    f"Stage {k}: {block.name} ({role})",
                    f"Βαθμίδα {k}: {block.name} ({role})",
                ),
                equations=tuple(eqs),
                explanation=exp,
            )
        )

    return DerivationSection(
        title=L(
            "2. Stage-by-Stage Gain & Noise Parameters",
            "2. Παράμετροι Κέρδους & Θορύβου ανά Βαθμίδα",
        ),
        summary=L(
            f"Linear gain and noise conversions for {len(stage_blocks)} active/passive stage(s).",
            f"Γραμμικές μετατροπές κέρδους και θορύβου για {len(stage_blocks)} βαθμίδα(-ες).",
        ),
        steps=tuple(steps),
    )


def _build_frequency_section(
    stage_blocks: list[ReceiverBlock],
    analysis: ChainAnalysisResult,
) -> Optional[DerivationSection]:
    steps: list[DerivationStep] = []
    for k, block in enumerate(stage_blocks, start=1):
        st = analysis.stages[k]
        if st.lo_freq_hz is None or not isinstance(block, (MixerBlock, LNBBlock)):
            continue
        role = _stage_role_label(block)
        fin_s = _lfreq(st.input_freq_hz)
        flo_s = _lfreq(st.lo_freq_hz)
        fout_s = _lfreq(st.output_freq_hz)

        if block.sideband == MixerSideband.SUM:
            eq_conv = (
                rf"f_{{\mathrm{{out}},{k}}} = f_{{\mathrm{{in}},{k}}} + f_{{\mathrm{{LO}},{k}}} = {fin_s} + {flo_s} = {fout_s}",
                f"f_out,{k} = {fout_s}",
            )
            sb_desc = L("Sum (upper sideband)", "Άθροισμα (άνω πλευρική)")
        elif block.sideband == MixerSideband.HIGH_SIDE:
            eq_conv = (
                rf"f_{{\mathrm{{out}},{k}}} = |f_{{\mathrm{{LO}},{k}}} - f_{{\mathrm{{in}},{k}}}| = |{flo_s} - {fin_s}| = {fout_s}",
                f"f_out,{k} = {fout_s}",
            )
            if st.lo_freq_hz < st.input_freq_hz:
                sb_desc = L(
                    "High-side selection with f_LO < f_in (effective low-side difference)",
                    "Επιλογή άνω πλευράς με f_LO < f_in (πραγματική διαφορά κάτω πλευράς)",
                )
            else:
                sb_desc = L(
                    "High-side difference injection (f_LO > f_in, spectral inversion)",
                    "Έγχυση άνω πλευράς (f_LO > f_in, φασματική αντιστροφή)",
                )
        else:
            eq_conv = (
                rf"f_{{\mathrm{{out}},{k}}} = |f_{{\mathrm{{in}},{k}}} - f_{{\mathrm{{LO}},{k}}}| = |{fin_s} - {flo_s}| = {fout_s}",
                f"f_out,{k} = {fout_s}",
            )
            if st.lo_freq_hz > st.input_freq_hz:
                sb_desc = L(
                    "Low-side selection with f_LO > f_in (effective high-side difference, spectral inversion)",
                    "Επιλογή κάτω πλευράς με f_LO > f_in (πραγματική διαφορά άνω πλευράς, φασματική αντιστροφή)",
                )
            else:
                sb_desc = L(
                    "Low-side difference injection (f_LO < f_in)",
                    "Έγχυση κάτω πλευράς (f_LO < f_in)",
                )

        eqs = [eq_conv]
        if st.image_freq_hz is not None:
            fimg_s = _lfreq(st.image_freq_hz)
            eqs.append(
                (
                    rf"f_{{\mathrm{{img}},{k}}} = |2 f_{{\mathrm{{LO}},{k}}} - f_{{\mathrm{{in}},{k}}}| = |2({flo_s}) - {fin_s}| = {fimg_s}",
                    f"f_img,{k} = {fimg_s}",
                )
            )
            exp = L(
                f"{sb_desc} translates the carrier from {format_frequency(st.input_freq_hz)} "
                f"to {format_frequency(st.output_freq_hz)} while creating an image response symmetric across f_LO.",
                f"Η {sb_desc} μεταφέρει το φέρον από {format_frequency(st.input_freq_hz)} "
                f"στα {format_frequency(st.output_freq_hz)}, δημιουργώντας συμμετρική απόκριση ειδώλου ως προς f_LO.",
            )
        else:
            exp = L(
                f"{sb_desc} mixes the input carrier with f_LO to produce the upper sideband.",
                f"Η {sb_desc} αναμειγνύει το φέρον εισόδου με f_LO παράγοντας την άνω πλευρική ζώνη.",
            )

        steps.append(
            DerivationStep(
                subtitle=L(f"Stage {k}: {block.name}", f"Βαθμίδα {k}: {block.name}")
                if block.name.strip().lower() == role.strip().lower()
                else L(
                    f"Stage {k}: {block.name} ({role})",
                    f"Βαθμίδα {k}: {block.name} ({role})",
                ),
                equations=tuple(eqs),
                explanation=exp,
            )
        )

    if not steps:
        return None
    return DerivationSection(
        title=L(
            "3. Frequency Conversion & Image Tracking",
            "3. Μετατροπή Συχνότητας & Συχνότητα Ειδώλου",
        ),
        summary=L(
            f"Final output carrier frequency: {format_frequency(analysis.final_freq_hz)}.",
            f"Τελική συχνότητα εξόδου φέροντος: {format_frequency(analysis.final_freq_hz)}.",
        ),
        steps=tuple(steps),
    )


def _build_friis_section(
    stage_blocks: list[ReceiverBlock],
    analysis: ChainAnalysisResult,
    section_num: int,
) -> Optional[DerivationSection]:
    n = len(stage_blocks)
    if n == 0:
        return None

    stage_metrics = analysis.stages[1:]
    # Symbolic Friis expansion
    # Gia >4 bathmides allazoume se sympagh morfh me \cdots wste na mh kopei
    # h eksiswsh sto platos tou Matplotlib mathtext canvas.
    if n == 1:
        sym_expr = r"T_{\mathrm{comp}} = T_{e,1}"
    elif n <= 4:
        terms = [r"T_{e,1}"] + [
            rf"\frac{{T_{{e,{k}}}}}{{{' '.join(f'G_{i}' for i in range(1, k))}}}"
            for k in range(2, n + 1)
        ]
        sym_expr = r"T_{\mathrm{comp}} = " + " + ".join(terms)
    else:
        g_prod = r"G_1 G_2 \cdots G_{" + str(n - 1) + r"}"
        sym_expr = (
            r"T_{\mathrm{comp}} = T_{e,1} + \frac{T_{e,2}}{G_1} + \frac{T_{e,3}}{G_1 G_2} "
            rf"+ \cdots + \frac{{T_{{e,{n}}}}}{{{g_prod}}}"
        )

    steps: list[DerivationStep] = [
        DerivationStep(
            subtitle=L("Friis Noise Cascade Formula", "Τύπος Αλυσιδωτού Θορύβου Friis"),
            equations=((sym_expr, "T_comp = sum_k Te_k / prod_{i<k} G_i"),),
            explanation=L(
                "Each stage's noise temperature T_e,k is divided by the cumulative linear power "
                "gain of all preceding stages before entering the receiver input reference plane.",
                "Η θερμοκρασία θορύβου T_e,k κάθε βαθμίδας διαιρείται με το αθροιστικό γραμμικό κέρδος "
                "ισχύος όλων των προηγούμενων βαθμίδων κατά την αναγωγή στην είσοδο.",
            ),
        )
    ]

    # Per-stage input-referred contributions (each on its own line so wide chains fit cleanly)
    contrib_eqs: list[tuple[str, str]] = []
    for k, (blk, st) in enumerate(zip(stage_blocks, stage_metrics), start=1):
        pct_s = _lnum(st.noise_contribution_pct, 1)
        if k == 1:
            expr = (
                rf"\Delta T_1 = T_{{e,1}} = {_lnum(st.input_referred_temp_contribution_k)}\ \mathrm{{K}}"
                rf"\quad ({pct_s}\%)"
            )
        else:
            g_sym = r"\cdot ".join(f"G_{i}" for i in range(1, k)) if k <= 4 else rf"\prod_{{i=1}}^{{{k - 1}}} G_i"
            expr = (
                rf"\Delta T_{k} = \frac{{T_{{e,{k}}}}}{{{g_sym}}} = "
                rf"\frac{{{_lnum(st.stage_noise_temp_k)}}}{{{_lnum(st.cumulative_gain_before_linear, 3)}}} = "
                rf"{_lnum(st.input_referred_temp_contribution_k)}\ \mathrm{{K}}\quad ({pct_s}\%)"
            )
        contrib_eqs.append(
            (expr, f"dT_{k} ({blk.name}) = {_lnum(st.input_referred_temp_contribution_k)} K ({pct_s}%)")
        )

    dominant_idx = max(range(n), key=lambda i: stage_metrics[i].input_referred_temp_contribution_k)
    dominant_name = stage_blocks[dominant_idx].name
    dominant_pct = stage_metrics[dominant_idx].noise_contribution_pct
    steps.append(
        DerivationStep(
            subtitle=L(
                "Per-Stage Input-Referred Noise Contributions",
                "Συνεισφορά Θορύβου ανά Βαθμίδα στην Είσοδο",
            ),
            equations=tuple(contrib_eqs),
            explanation=L(
                f"Stage {dominant_idx + 1} ({dominant_name}) is the dominant electronics noise "
                f"contributor at {dominant_pct:.1f}% of total T_sys.",
                f"Η Βαθμίδα {dominant_idx + 1} ({dominant_name}) κυριαρχεί στον ηλεκτρονικό θόρυβο "
                f"με ποσοστό {dominant_pct:.1f}% επί της ολικής T_sys.",
            ),
        )
    )

    # Composite totals
    if n <= 5:
        sum_terms = " + ".join(_lnum(st.input_referred_temp_contribution_k) for st in stage_metrics)
        tcomp_expr = (
            rf"T_{{\mathrm{{comp}}}} = \sum_{{k=1}}^{{{n}}} \Delta T_k = {sum_terms} = {_lnum(analysis.t_comp_k)}\ \mathrm{{K}}"
            if n > 1
            else rf"T_{{\mathrm{{comp}}}} = \Delta T_1 = {_lnum(analysis.t_comp_k)}\ \mathrm{{K}}"
        )
    else:
        tcomp_expr = rf"T_{{\mathrm{{comp}}}} = \sum_{{k=1}}^{{{n}}} \Delta T_k = {_lnum(analysis.t_comp_k)}\ \mathrm{{K}}"

    tot_eqs = (
        (tcomp_expr, f"T_comp = {_lnum(analysis.t_comp_k)} K"),
        (
            rf"F_{{\mathrm{{comp}}}} = 1 + \frac{{T_{{\mathrm{{comp}}}}}}{{T_0}} = "
            rf"1 + \frac{{{_lnum(analysis.t_comp_k)}}}{{{_lnum(T0_KELVIN, 1)}}} = {_lnum(analysis.f_comp_linear, 3)},\quad "
            rf"\mathrm{{NF}}_{{\mathrm{{comp}}}} = 10\log_{{10}}(F_{{\mathrm{{comp}}}}) = {_lnum(analysis.nf_comp_db)}\ \mathrm{{dB}}",
            f"F_comp = {_lnum(analysis.f_comp_linear, 3)}, NF_comp = {_lnum(analysis.nf_comp_db)} dB",
        ),
    )
    steps.append(
        DerivationStep(
            subtitle=L(
                "Composite Receiver Noise Temperature & Noise Figure",
                "Σύνθετη Θερμοκρασία Θορύβου & Δείκτης Θορύβου Δέκτη",
            ),
            equations=tot_eqs,
            explanation=L(
                "Summing all input-referred stage terms yields the composite receiver noise "
                "temperature T_comp, equivalent Noise Factor F_comp, and Noise Figure NF_comp.",
                "Η άθροιση όλων των όρων αναγωγής εισόδου δίνει τη σύνθετη θερμοκρασία T_comp, "
                "τον συντελεστή θορύβου F_comp και τον δείκτη NF_comp.",
            ),
        )
    )

    return DerivationSection(
        title=L(
            f"{section_num}. Friis Cascade Noise Analysis",
            f"{section_num}. Ανάλυση Θορύβου Friis",
        ),
        summary=L(
            f"Composite receiver noise: T_comp = {analysis.t_comp_k:.2f} K (NF_comp = {analysis.nf_comp_db:.2f} dB).",
            f"Σύνθετος θόρυβος δέκτη: T_comp = {analysis.t_comp_k:.2f} K (NF_comp = {analysis.nf_comp_db:.2f} dB).",
        ),
        steps=tuple(steps),
    )


def _build_system_and_snr_sections(
    stage_blocks: list[ReceiverBlock],
    analysis: ChainAnalysisResult,
    start_num: int,
) -> list[DerivationSection]:
    sections: list[DerivationSection] = []

    # System Noise Temperature & G/T
    total_pol_db = sum(
        b.get_polarization_loss_db()
        for b in stage_blocks
        if isinstance(b, DiplexerOMTBlock)
    )
    tsys_eq = (
        rf"T_{{\mathrm{{sys}}}} = T_{{A,\mathrm{{eff}}}} + T_{{\mathrm{{comp}}}} = "
        rf"{_lnum(analysis.antenna_temp_k)} + {_lnum(analysis.t_comp_k)} = {_lnum(analysis.t_sys_k)}\ \mathrm{{K}}",
        f"T_sys = {_lnum(analysis.t_sys_k)} K",
    )
    if analysis.t_sys_k > 0.0:
        if total_pol_db > 0.0:
            gt_eq = (
                rf"\frac{{G}}{{T}} = (G_{{\mathrm{{rx,eff}}}} - L_{{\mathrm{{pol}}}}) - 10\log_{{10}}(T_{{\mathrm{{sys}}}}) = "
                rf"({_lnum(analysis.antenna_gain_dbi)} - {_lnum(total_pol_db)}) - 10\log_{{10}}({_lnum(analysis.t_sys_k)}) = {_lnum(analysis.g_over_t_db_k)}\ \mathrm{{dB/K}}",
                f"G/T = {_lnum(analysis.g_over_t_db_k)} dB/K",
            )
            gt_exp = L(
                "System noise temperature combines effective antenna noise with cascaded receiver noise. "
                "Earth-station G/T accounts for both antenna gain and Diplexer/OMT polarization mismatch loss.",
                "Η θερμοκρασία θορύβου συστήματος συνδυάζει τον θόρυβο κεραίας με τον αλυσιδωτό θόρυβο δέκτη. "
                "Το G/T επίγειου σταθμού συνυπολογίζει το κέρδος κεραίας και την απώλεια πόλωσης Diplexer/OMT.",
            )
        else:
            gt_eq = (
                rf"\frac{{G}}{{T}} = G_{{\mathrm{{rx,eff}}}} - 10\log_{{10}}(T_{{\mathrm{{sys}}}}) = "
                rf"{_lnum(analysis.antenna_gain_dbi)} - 10\log_{{10}}({_lnum(analysis.t_sys_k)}) = {_lnum(analysis.g_over_t_db_k)}\ \mathrm{{dB/K}}",
                f"G/T = {_lnum(analysis.g_over_t_db_k)} dB/K",
            )
            gt_exp = L(
                "System noise temperature T_sys sums antenna and composite receiver noise; G/T measures "
                "receiver sensitivity in dB/K at the antenna reference plane.",
                "Η T_sys αθροίζει τον θόρυβο κεραίας και δέκτη· ο λόγος G/T μετρά την ευαισθησία του δέκτη "
                "σε dB/K στο επίπεδο αναφοράς της κεραίας.",
            )
    else:
        gt_eq = (
            r"T_{\mathrm{sys}} = 0\ \mathrm{K} \;\Rightarrow\; \frac{G}{T} = +\infty\ \mathrm{dB/K}",
            "T_sys = 0 K => G/T = +inf dB/K",
        )
        gt_exp = L(
            "With zero system noise temperature, ideal sensitivity G/T is infinite.",
            "Με μηδενική θερμοκρασία θορύβου συστήματος, η ιδανική ευαισθησία G/T τείνει στο άπειρο.",
        )

    gt_str = f"{analysis.g_over_t_db_k:.2f}" if math.isfinite(analysis.g_over_t_db_k) else "+∞"
    sections.append(
        DerivationSection(
            title=L(
                f"{start_num}. System Noise Temperature & Figure of Merit (G/T)",
                f"{start_num}. Θερμοκρασία Θορύβου Συστήματος & Ευαισθησία (G/T)",
            ),
            summary=f"T_sys = {analysis.t_sys_k:.2f} K, G/T = {gt_str} dB/K.",
            steps=(
                DerivationStep(
                    subtitle=L(
                        "Total Input-Referred System Noise & Sensitivity",
                        "Συνολικός Θόρυβος Συστήματος & Λόγος G/T",
                    ),
                    equations=(tsys_eq, gt_eq),
                    explanation=gt_exp,
                ),
            ),
        )
    )

    # Total Gain, Output Power, SNR & C/N0
    n = len(stage_blocks)
    if n > 0:
        if total_pol_db > 0.0:
            ohmic_db = analysis.total_ohmic_gain_db
            gain_eq = (
                rf"G_{{\mathrm{{tot}}}} = G_{{\mathrm{{ohmic}}}} - L_{{\mathrm{{pol}}}} = "
                rf"{_lnum(ohmic_db, signed=True)} - {_lnum(total_pol_db)} = {_lnum(analysis.total_gain_db, signed=True)}\ \mathrm{{dB}}\ ({_lnum(analysis.total_gain_linear, 3)}\ \mathrm{{linear}})",
                f"G_tot = {_lnum(ohmic_db, signed=True)} - {_lnum(total_pol_db)} = {_lnum(analysis.total_gain_db, signed=True)} dB",
            )
        elif n <= 4:
            g_terms = " + ".join(f"({_lnum(st.stage_gain_db, signed=True)})" for st in analysis.stages[1:])
            gain_eq = (
                rf"G_{{\mathrm{{tot}}}} = {g_terms} = {_lnum(analysis.total_gain_db, signed=True)}\ \mathrm{{dB}}\ ({_lnum(analysis.total_gain_linear, 3)}\ \mathrm{{linear}})",
                f"G_tot = {_lnum(analysis.total_gain_db, signed=True)} dB",
            )
        else:
            gain_eq = (
                rf"G_{{\mathrm{{tot}}}} = {_lnum(analysis.total_gain_db, signed=True)}\ \mathrm{{dB}}\ ({_lnum(analysis.total_gain_linear, 3)}\ \mathrm{{linear}})",
                f"G_tot = {_lnum(analysis.total_gain_db, signed=True)} dB",
            )
    else:
        gain_eq = (
            r"G_{\mathrm{tot}} = 0.00\ \mathrm{dB}\ (1.00\ \mathrm{linear})",
            "G_tot = 0.00 dB",
        )

    sout_eq = (
        rf"S_{{\mathrm{{out}}}} = S_i + G_{{\mathrm{{tot,dB}}}} = {_lnum(analysis.signal_in_dbw)} + ({_lnum(analysis.total_gain_db, signed=True)}) = {_lnum(analysis.signal_out_dbw)}\ \mathrm{{dBW}}\ ({_lnum(analysis.signal_out_dbm)}\ \mathrm{{dBm}})",
        f"Sout = {_lnum(analysis.signal_out_dbw)} dBW",
    )

    out_eqs = [gain_eq, sout_eq]
    if analysis.t_sys_k > 0.0:
        # O thermikos thorybos eksodou pollaplasiazetai mono me to ohmic gain
        # (xwris L_pol): h asymfwnia polwshs eksasthenei mono to xrhsimo shma,
        # oxi ton isotropiko thermiko thorybo.
        ohmic_gain_lin = 1.0
        for st in analysis.stages[1:]:
            ohmic_gain_lin *= st.stage_gain_linear
        out_eqs.append(
            (
                rf"N_{{0,\mathrm{{out}}}} = k_B\,T_{{\mathrm{{sys}}}}\,G_{{\mathrm{{ohmic}}}} = ({_lnum(K_BOLTZMANN, 3)})({_lnum(analysis.t_sys_k)})({_lnum(ohmic_gain_lin, 3)}) = {_lnum(analysis.n0_output_w_per_hz, 2)}\ \mathrm{{W/Hz}}\ ({_lnum(analysis.n0_output_dbw_per_hz)}\ \mathrm{{dBW/Hz}})",
                f"N0,out = {_lnum(analysis.n0_output_dbw_per_hz)} dBW/Hz",
            )
        )
        out_eqs.append(
            (
                rf"N_{{\mathrm{{out}}}} = N_{{0,\mathrm{{out}}}}\,B_{{\mathrm{{eff}}}} = {_lnum(analysis.noise_out_w, 2)}\ \mathrm{{W}}\ ({_lnum(analysis.noise_out_dbw)}\ \mathrm{{dBW}})",
                f"Nout = {_lnum(analysis.noise_out_dbw)} dBW",
            )
        )
        out_eqs.append(
            (
                rf"\mathrm{{SNR}}_{{\mathrm{{out}}}} = S_{{\mathrm{{out}}}} - N_{{\mathrm{{out}}}} = {_lnum(analysis.signal_out_dbw)} - ({_lnum(analysis.noise_out_dbw)}) = {_lnum(analysis.snr_out_db)}\ \mathrm{{dB}}",
                f"SNR_out = {_lnum(analysis.snr_out_db)} dB",
            )
        )
        if analysis.antenna_temp_k > 0.0 and math.isfinite(analysis.snr_in_db):
            if analysis.total_pol_loss_db > 1e-6:
                dsnr_latex = (
                    rf"\Delta\mathrm{{SNR}}_{{\mathrm{{chain}}}} = \mathrm{{SNR}}_{{\mathrm{{out}}}} - \mathrm{{SNR}}_{{\mathrm{{in}}}} = "
                    rf"-10\log_{{10}}\left(1 + \frac{{{_lnum(analysis.t_comp_k)}}}{{{_lnum(analysis.antenna_temp_k)}}}\right) "
                    rf"- {_lnum(analysis.total_pol_loss_db)} = {_lnum(analysis.delta_snr_chain_db, signed=True)}\ \mathrm{{dB}}"
                )
                dsnr_alt = f"Delta SNR_chain (incl. L_pol) = {analysis.delta_snr_chain_db:+.2f} dB"
            else:
                dsnr_latex = (
                    rf"\Delta\mathrm{{SNR}}_{{\mathrm{{chain}}}} = \mathrm{{SNR}}_{{\mathrm{{out}}}} - \mathrm{{SNR}}_{{\mathrm{{in}}}} = "
                    rf"-10\log_{{10}}\left(1 + \frac{{{_lnum(analysis.t_comp_k)}}}{{{_lnum(analysis.antenna_temp_k)}}}\right) = "
                    rf"{_lnum(analysis.delta_snr_chain_db, signed=True)}\ \mathrm{{dB}}"
                )
                dsnr_alt = f"Delta SNR_chain = {_lnum(analysis.delta_snr_chain_db, signed=True)} dB"
            out_eqs.append((dsnr_latex, dsnr_alt))
        out_eqs.append(
            (
                rf"\frac{{C}}{{N_0}} = S_{{\mathrm{{out}}}} - N_{{0,\mathrm{{out}}}} = \mathrm{{SNR}}_{{\mathrm{{out}}}} + 10\log_{{10}}(B_{{\mathrm{{eff}}}}) = {_lnum(analysis.c_n0_out_db_hz)}\ \mathrm{{dB\!-\!Hz}}",
                f"C/N0 = {_lnum(analysis.c_n0_out_db_hz)} dB-Hz",
            )
        )
        out_exp = L(
            "Output signal and noise scale through total chain gain; ΔSNR_chain quantifies the SNR "
            "degradation caused by internal receiver noise relative to antenna noise.",
            "Το σήμα και ο θόρυβος εξόδου ενισχύονται κατά το συνολικό κέρδος· το ΔSNR_chain ποσοτικοποιεί "
            "την υποβάθμιση του SNR λόγω του εσωτερικού θορύβου του δέκτη.",
        )
    else:
        out_eqs.append(
            (
                r"N_{0,\mathrm{out}} = 0,\quad N_{\mathrm{out}} = 0\ \mathrm{W},\quad \mathrm{SNR}_{\mathrm{out}} = +\infty\ \mathrm{dB}",
                "Nout = 0 W, SNR_out = +inf dB",
            )
        )
        out_exp = L(
            "With zero total system noise temperature, output noise vanishes and output SNR is infinite.",
            "Με μηδενική θερμοκρασία θορύβου συστήματος, ο θόρυβος εξόδου μηδενίζεται και το SNR_out είναι άπειρο.",
        )

    snr_str = f"{analysis.snr_out_db:.2f}" if math.isfinite(analysis.snr_out_db) else "+∞"
    cn0_str = f"{analysis.c_n0_out_db_hz:.2f}" if math.isfinite(analysis.c_n0_out_db_hz) else "+∞"
    sections.append(
        DerivationSection(
            title=L(
                f"{start_num + 1}. Net Gain, Output Powers, SNR & C/N₀",
                f"{start_num + 1}. Καθαρό Κέρδος, Ισχύς Εξόδου, SNR & C/N₀",
            ),
            summary=f"SNR_out = {snr_str} dB, C/N₀ = {cn0_str} dB-Hz.",
            steps=(
                DerivationStep(
                    subtitle=L(
                        "End-to-End Link & Noise Budget",
                        "Συνολικός Ισολογισμός Σήματος & Θορύβου",
                    ),
                    equations=tuple(out_eqs),
                    explanation=out_exp,
                ),
            ),
        )
    )

    # Optional With-LNA/LNB vs Without-LNA/LNB Comparison
    if analysis.lna_comparison is not None:
        comp = analysis.lna_comparison
        comp_eqs = [
            (
                rf"\Delta T_{{\mathrm{{sys}}}} = T_{{\mathrm{{sys,LNA}}}} - T_{{\mathrm{{sys,noLNA}}}} = "
                rf"{_lnum(comp.with_lna_t_sys_k)} - {_lnum(comp.without_lna_t_sys_k)} = {_lnum(comp.delta_tsys_k, signed=True)}\ \mathrm{{K}}",
                f"Delta T_sys = {_lnum(comp.delta_tsys_k, signed=True)} K",
            ),
            (
                rf"\Delta\mathrm{{NF}}_{{\mathrm{{comp}}}} = {_lnum(comp.with_lna_nf_comp_db)} - {_lnum(comp.without_lna_nf_comp_db)} = {_lnum(comp.delta_nf_db, signed=True)}\ \mathrm{{dB}}",
                f"Delta NF_comp = {_lnum(comp.delta_nf_db, signed=True)} dB",
            ),
        ]
        if comp.with_lna_t_sys_k > 0.0 and comp.without_lna_t_sys_k > 0.0:
            comp_eqs.append(
                (
                    rf"\Delta\mathrm{{SNR}}_{{\mathrm{{LNA}}}} = 10\log_{{10}}\left(\frac{{T_{{\mathrm{{sys,noLNA}}}}}}{{T_{{\mathrm{{sys,LNA}}}}}}\right) = "
                    rf"10\log_{{10}}\left(\frac{{{_lnum(comp.without_lna_t_sys_k)}}}{{{_lnum(comp.with_lna_t_sys_k)}}}\right) = {_lnum(comp.delta_snr_lna_db, signed=True)}\ \mathrm{{dB}}",
                    f"Delta SNR_LNA = {_lnum(comp.delta_snr_lna_db, signed=True)} dB",
                )
            )
        comp_eqs.append(
            (
                rf"\Delta(G/T) = {_lnum(comp.with_lna_g_over_t_db_k)} - {_lnum(comp.without_lna_g_over_t_db_k)} = {_lnum(comp.delta_g_over_t_db, signed=True)}\ \mathrm{{dB/K}}",
                f"Delta G/T = {_lnum(comp.delta_g_over_t_db, signed=True)} dB/K",
            )
        )
        dsnr_str = f"{comp.delta_snr_lna_db:+.2f}" if math.isfinite(comp.delta_snr_lna_db) else "0.00"
        sections.append(
            DerivationSection(
                title=L(
                    f"{start_num + 2}. Front-End Preamplifier Impact (With vs. Without LNA/LNB)",
                    f"{start_num + 2}. Επίδραση Προενισχυτή Εισόδου (Με vs. Χωρίς LNA/LNB)",
                ),
                summary=L(
                    f"LNA/LNB improvement: ΔSNR = {dsnr_str} dB.",
                    f"Βελτίωση από LNA/LNB: ΔSNR = {dsnr_str} dB.",
                ),
                steps=(
                    DerivationStep(
                        subtitle=L(
                            "Bypassed LNA/LNB Reference Comparison",
                            "Σύγκριση Αναφοράς Χωρίς Προενισχυτή LNA/LNB",
                        ),
                        equations=tuple(comp_eqs),
                        explanation=L(
                            "Compares the active receiver against the identical chain with all LNA/LNB "
                            "preamplifier stages removed; positive ΔSNR_LNA confirms front-end noise suppression.",
                            "Συγκρίνει τον ενεργό δέκτη με την ίδια αλυσίδα χωρίς LNA/LNB· θετικό ΔSNR_LNA "
                            "επιβεβαιώνει την καταστολή θορύβου στο εμπρόσθιο τμήμα.",
                        ),
                    ),
                ),
            )
        )

    return sections


def _build_linearity_section(
    analysis: ChainAnalysisResult,
    section_num: int,
) -> Optional[DerivationSection]:
    """Build step-by-step cascaded IIP3, OIP3, P1dB, MDS, and SFDR derivation."""
    lin = analysis.linearity
    if lin is None:
        return None
    # Kanoume escape ta underscores sto onoma bathmidas gia na mh ta parei h LaTeX os subscripts.
    lim_txt = (lin.limiting_stage_name or "—").replace("_", r"\_")
    eqs_step1: list[tuple[str, str]] = []
    if lin.iip3_dbm is not None and lin.oip3_dbm is not None:
        eqs_step1.append(
            (
                r"\frac{1}{\mathrm{IIP}_{3,\mathrm{cas}}} = \sum_{k} \frac{G_{\mathrm{prev},k}}{\mathrm{IIP}_{3,k}}",
                "1/IIP3_cas = sum(G_prev,k / IIP3_k)",
            )
        )
        eqs_step1.append(
            (
                rf"\mathrm{{IIP}}_{{3,\mathrm{{cas}}}} = {_lnum(lin.iip3_dbm, signed=True)}\;\mathrm{{dBm}}, \quad "
                rf"\mathrm{{OIP}}_{{3,\mathrm{{cas}}}} = {_lnum(lin.oip3_dbm, signed=True)}\;\mathrm{{dBm}}",
                f"IIP3_cas = {lin.iip3_dbm:.2f} dBm, OIP3_cas = {lin.oip3_dbm:.2f} dBm",
            )
        )
    elif lin.p1db_in_dbm is not None:
        eqs_step1.append(
            (
                r"\frac{1}{\mathrm{P}_{1\mathrm{dB,in}}} = \sum_{k} \frac{G_{\mathrm{prev},k}}{\mathrm{P}_{1\mathrm{dB},k}}",
                "1/P1dB_in = sum(G_prev,k / P1dB_k)",
            )
        )

    if lin.p1db_in_dbm is not None and lin.p1db_out_dbm is not None:
        eqs_step1.append(
            (
                rf"\mathrm{{P}}_{{1\mathrm{{dB,in}}}} = {_lnum(lin.p1db_in_dbm, signed=True)}\;\mathrm{{dBm}}, \quad "
                rf"\mathrm{{P}}_{{1\mathrm{{dB,out}}}} = {_lnum(lin.p1db_out_dbm, signed=True)}\;\mathrm{{dBm}}",
                f"P1dB_in = {lin.p1db_in_dbm:.2f} dBm, P1dB_out = {lin.p1db_out_dbm:.2f} dBm",
            )
        )
    if lin.compression_margin_db is not None:
        eqs_step1.append(
            (
                rf"\Delta P_{{1\mathrm{{dB}}}} = \mathrm{{P}}_{{1\mathrm{{dB,in}}}} - S_{{i,\mathrm{{dBm}}}} = "
                rf"{_lnum(lin.compression_margin_db, signed=True)}\;\mathrm{{dB}}",
                f"Compression margin = {lin.compression_margin_db:+.2f} dB",
            )
        )

    eqs_step2: list[tuple[str, str]] = [
        (
            rf"\mathrm{{MDS}} = 10\log_{{10}}\left(k T_{{\mathrm{{sys}}}} B\right) + 30 = "
            rf"{_lnum(lin.mds_dbm, signed=True)}\;\mathrm{{dBm}}",
            f"MDS = {lin.mds_dbm:.2f} dBm",
        )
    ]
    if lin.iip3_dbm is not None and lin.sfdr_db is not None:
        eqs_step2.append(
            (
                rf"\mathrm{{SFDR}} = \frac{{2}}{{3}}\left(\mathrm{{IIP}}_{{3,\mathrm{{cas}}}} - \mathrm{{MDS}}\right) = "
                rf"{_lnum(lin.sfdr_db)}\;\mathrm{{dB}}",
                f"SFDR = (2/3) * (IIP3_cas - MDS) = {lin.sfdr_db:.2f} dB",
            )
        )

    steps = (
        DerivationStep(
            subtitle=L(
                "Cascaded Third-Order Intercept & Compression",
                "Αθροιστικό Σημείο Αποκοπής 3ης Τάξης & Συμπίεση",
            ),
            equations=tuple(eqs_step1),
            explanation=L(
                f"Harmonic reciprocal power summation across nonlinear stages (limiting stage: {lim_txt}). "
                "Upstream gain amplifies downstream distortion requirements.",
                f"Αρμονική άθροιση αντίστροφων ισχύων στις μη γραμμικές βαθμίδες (περιοριστική βαθμίδα: {lim_txt}). "
                "Το προηγούμενο κέρδος εντείνει την επίδραση των επόμενων βαθμίδων.",
            ),
        ),
        DerivationStep(
            subtitle=L(
                "Minimum Detectable Signal & SFDR",
                "Ελάχιστο Ανιχνεύσιμο Σήμα & Δυναμική Περιοχή SFDR",
            ),
            equations=tuple(eqs_step2),
            explanation=L(
                "SFDR defines the usable dynamic range between the thermal noise floor (MDS) and third-order "
                "intermodulation products reaching the noise floor.",
                "Η SFDR ορίζει τη διαθέσιμη δυναμική περιοχή μεταξύ του κατωφλίου θορύβου (MDS) και των "
                "παραμορφώσεων ενδοδιαμόρφωσης 3ης τάξης.",
            ),
        ),
    )
    return DerivationSection(
        title=L(
            f"{section_num}. Cascaded Linearity & Dynamic Range",
            f"{section_num}. Αθροιστική Γραμμικότητα & Δυναμική Περιοχή",
        ),
        summary=L(
            "IIP3, OIP3, 1-dB compression margin, MDS, and spurious-free dynamic range.",
            "IIP3, OIP3, περιθώριο συμπίεσης 1 dB, MDS και δυναμική περιοχή SFDR.",
        ),
        steps=steps,
    )


def _build_link_budget_section(
    analysis: ChainAnalysisResult,
    section_num: int,
) -> Optional[DerivationSection]:
    """Build step-by-step Friis free-space path loss and Eb/N0 link margin derivation."""
    lb = analysis.link_budget
    if lb is None:
        return None
    steps = (
        DerivationStep(
            subtitle=L(
                "Free-Space Path Loss & Received Power",
                "Απώλεια Ελεύθερου Χώρου & Ισχύς Λήψης",
            ),
            equations=(
                (
                    rf"\mathrm{{FSPL}} = 20\log_{{10}}\left(\frac{{4\pi d f}}{{c}}\right) = "
                    rf"{_lnum(lb.fspl_db)}\;\mathrm{{dB}}",
                    f"FSPL = {lb.fspl_db:.2f} dB",
                ),
                (
                    rf"S_i = \mathrm{{EIRP}} - \mathrm{{FSPL}} - A_{{\mathrm{{atm}}}} - A_{{\mathrm{{rain}}}} - "
                    rf"A_{{\mathrm{{misc}}}} + G_{{\mathrm{{rx,eff}}}} = {_lnum(lb.signal_in_dbw, signed=True)}\;\mathrm{{dBW}}",
                    f"Si = {lb.signal_in_dbw:.2f} dBW",
                ),
            ),
            explanation=L(
                f"Computed at RF = {format_frequency(analysis.rf_freq_hz)} over slant range d = {lb.slant_range_km:.1f} km.",
                f"Υπολογισμός στα RF = {format_frequency(analysis.rf_freq_hz)} για απόσταση d = {lb.slant_range_km:.1f} km.",
            ),
        ),
        DerivationStep(
            subtitle=L(
                "Carrier-to-Noise Density, Eb/N0 & Link Margin",
                "Λόγος C/N0, Eb/N0 & Περιθώριο Σύνδεσης",
            ),
            equations=(
                (
                    (
                        rf"\frac{{C}}{{N_0}} = S_i - L_{{\mathrm{{pol}}}} - 10\log_{{10}}\left(k T_{{\mathrm{{sys}}}}\right) = "
                        rf"{_lnum(lb.c_n0_db_hz)}\;\mathrm{{dB}}\mathrm{{-}}\mathrm{{Hz}}",
                        f"C/N0 = Si - L_pol - 10*log10(k*T_sys) = {lb.c_n0_db_hz:.2f} dB-Hz",
                    )
                    if analysis.total_pol_loss_db > 1e-6
                    else (
                        rf"\frac{{C}}{{N_0}} = S_i - 10\log_{{10}}\left(k T_{{\mathrm{{sys}}}}\right) = "
                        rf"{_lnum(lb.c_n0_db_hz)}\;\mathrm{{dB}}\mathrm{{-}}\mathrm{{Hz}}",
                        f"C/N0 = {lb.c_n0_db_hz:.2f} dB-Hz",
                    )
                ),
                (
                    rf"\frac{{E_b}}{{N_0}} = \frac{{C}}{{N_0}} - 10\log_{{10}}\left(R_b\right) = "
                    rf"{_lnum(lb.eb_n0_db)}\;\mathrm{{dB}}",
                    f"Eb/N0 = {lb.eb_n0_db:.2f} dB",
                ),
                (
                    rf"M_{{\mathrm{{link}}}} = \frac{{E_b}}{{N_0}} - \left(\frac{{E_b}}{{N_0}}\right)_{{\mathrm{{req}}}} = "
                    rf"{_lnum(lb.link_margin_db, signed=True)}\;\mathrm{{dB}}",
                    f"Link Margin = {lb.link_margin_db:+.2f} dB",
                ),
            ),
            explanation=L(
                f"MODCOD preset: {lb.modcod_name} at bit rate Rb = {lb.bit_rate_bps / 1e6:.2f} Mbps.",
                f"Διαμόρφωση MODCOD: {lb.modcod_name} με ρυθμό Rb = {lb.bit_rate_bps / 1e6:.2f} Mbps.",
            ),
        ),
    )
    return DerivationSection(
        title=L(
            f"{section_num}. Downlink Link Budget & Margin",
            f"{section_num}. Ισοζύγιο Σύνδεσης Καθόδου & Περιθώριο",
        ),
        summary=L(
            "Orbital geometry path loss, rain fade, G/T-linked C/N0, Eb/N0, and closure margin.",
            "Απώλεια διαδρομής, εξασθένηση βροχής, C/N0, Eb/N0 και περιθώριο κλεισίματος σύνδεσης.",
        ),
        steps=steps,
    )


def _build_raw_latex(
    topology_name: str,
    architecture_type: str,
    sections: tuple[DerivationSection, ...],
) -> str:
    """Assemble a clean, paste-ready LaTeX document from all derivation sections."""
    arch_disp = translate_architecture(architecture_type)
    lines: list[str] = [
        L(
            f"% KelvinRF Circuit Math Derivation — {topology_name} ({arch_disp})",
            f"% KelvinRF Μαθηματικές Πράξεις Κυκλώματος — {topology_name} ({arch_disp})",
        ),
        "",
    ]
    for sec in sections:
        lines.append(rf"\section*{{{sec.title}}}")
        if sec.summary:
            lines.append(f"% {sec.summary}")
        for step in sec.steps:
            if step.subtitle:
                lines.append(rf"\subsection*{{{step.subtitle}}}")
            for latex_expr, _alt in step.equations:
                lines.append(r"\[")
                lines.append(f"  {latex_expr}")
                lines.append(r"\]")
            if step.explanation:
                lines.append(step.explanation)
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_circuit_derivation(
    topology: ReceiverTopology,
    analysis: ChainAnalysisResult,
) -> CircuitDerivation:
    """Build step-by-step LaTeX derivations and explanations for an analyzed circuit."""
    active_chain = topology.ordered_signal_chain(include_disabled=False)
    if not active_chain or not isinstance(active_chain[0], RxAntennaBlock):
        raise ValueError("Active topology must begin with an enabled RxAntennaBlock.")
    # To length tou active_chain prepei na sympiptei 1-pros-1 me ta analysis.stages
    # wste to mapping block -> StageMetrics na mh metatopistei an yparxoun bypassed blocks.
    if len(active_chain) != len(analysis.stages):
        raise ValueError(
            "Analysis stages do not match active topology chain length "
            f"({len(analysis.stages)} != {len(active_chain)})."
        )

    antenna = active_chain[0]
    stage_blocks = active_chain[1:]

    sections: list[DerivationSection] = [
        _build_antenna_section(antenna, stage_blocks, analysis)
    ]

    stages_sec = _build_stages_section(stage_blocks, analysis)
    if stages_sec is not None:
        sections.append(stages_sec)

    freq_sec = _build_frequency_section(stage_blocks, analysis)
    if freq_sec is not None:
        sections.append(freq_sec)

    next_num = len(sections) + 1
    friis_sec = _build_friis_section(stage_blocks, analysis, next_num)
    if friis_sec is not None:
        sections.append(friis_sec)
        next_num += 1

    sections.extend(_build_system_and_snr_sections(stage_blocks, analysis, next_num))

    lin_sec = _build_linearity_section(analysis, len(sections) + 1)
    if lin_sec is not None:
        sections.append(lin_sec)

    lb_sec = _build_link_budget_section(analysis, len(sections) + 1)
    if lb_sec is not None:
        sections.append(lb_sec)

    sec_tuple = tuple(sections)
    raw_latex = _build_raw_latex(
        analysis.topology_name, analysis.architecture_type, sec_tuple
    )
    return CircuitDerivation(
        topology_name=analysis.topology_name,
        architecture_type=analysis.architecture_type,
        sections=sec_tuple,
        raw_latex=raw_latex,
    )
