"""Educational RF glossary, rendered LaTeX tooltip popups, and formula banner helpers."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import html
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from src.gui.math_render import latex_img_html, render_latex_png, render_latex_pixmap
from src.gui.theme import (
    COLORS,
    DARK_COLORS,
    LIGHT_COLORS,
    get_theme_mode,
    normalize_theme_mode,
)


@dataclass(frozen=True)
class GlossaryEntry:
    """Concise educational definition, LaTeX formula(s), and units for an RF quantity."""

    key: str
    title: str
    symbol_html: str
    summary: str
    latex: tuple[str, ...]
    plain_eq: str
    units: str
    tip: str = ""


GLOSSARY: dict[str, GlossaryEntry] = {
    # ------------------------------------------------------------------
    # System Metrics & KPIs
    # ------------------------------------------------------------------
    "t_comp": GlossaryEntry(
        key="t_comp",
        title="Composite Noise Temperature",
        symbol_html="T<sub>comp</sub>",
        summary=(
            "Total equivalent input noise temperature contributed by the entire "
            "receiver hardware chain (excluding antenna sky/ground noise), referred to the receiver input."
        ),
        latex=(
            r"T_{\mathrm{comp}} = T_{e1} + \frac{T_{e2}}{G_1} + \frac{T_{e3}}{G_1 G_2} + \cdots + \frac{T_{eN}}{\prod_{i=1}^{N-1} G_i}",
        ),
        plain_eq="T_comp = Te1 + Te2/G1 + Te3/(G1*G2) + ...",
        units="Kelvin (K)",
        tip="Stage 1 gain G1 suppresses thermal noise from all downstream stages.",
    ),
    "f_comp": GlossaryEntry(
        key="f_comp",
        title="Composite Noise Factor",
        symbol_html="F<sub>comp</sub>",
        summary=(
            "Linear ratio quantifying how much the receiver chain degrades the input SNR "
            "relative to an ideal noiseless receiver held at IEEE reference T₀ = 290 K."
        ),
        latex=(
            r"F_{\mathrm{comp}} = F_1 + \frac{F_2 - 1}{G_1} + \frac{F_3 - 1}{G_1 G_2} + \cdots = 1 + \frac{T_{\mathrm{comp}}}{T_0}",
        ),
        plain_eq="F_comp = 1 + T_comp / T0  (T0 = 290 K)",
        units="Dimensionless linear ratio (>= 1)",
        tip="Ideal noiseless chain has F_comp = 1 (0 dB).",
    ),
    "nf_comp": GlossaryEntry(
        key="nf_comp",
        title="Composite Noise Figure",
        symbol_html="NF<sub>comp</sub>",
        summary=(
            "Decibel expression of the receiver chain's composite noise factor relative to T₀ = 290 K."
        ),
        latex=(
            r"\mathrm{NF}_{\mathrm{comp}} = 10\log_{10}(F_{\mathrm{comp}}) = 10\log_{10}\!\left(1 + \frac{T_{\mathrm{comp}}}{T_0}\right)",
        ),
        plain_eq="NF_comp = 10 * log10(1 + T_comp / 290 K)",
        units="Decibels (dB)",
        tip="Lower NF means cleaner weak-signal reception.",
    ),
    "t_sys": GlossaryEntry(
        key="t_sys",
        title="System Noise Temperature",
        symbol_html="T<sub>sys</sub>",
        summary=(
            "Total thermal noise temperature referenced to the receiver input, combining "
            "the effective antenna temperature (sky, ground, rain) with the receiver hardware noise."
        ),
        latex=(
            r"T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{comp}}",
        ),
        plain_eq="T_sys = T_A,eff + T_comp",
        units="Kelvin (K)",
        tip="Directly controls output thermal noise N0 and satellite link sensitivity G/T.",
    ),
    "g_over_t": GlossaryEntry(
        key="g_over_t",
        title="Earth-Station Figure of Merit",
        symbol_html="G/T",
        summary=(
            "Primary satellite link-budget sensitivity metric balancing effective antenna "
            "directive gain against total system noise temperature (including polarization mismatch)."
        ),
        latex=(
            r"\frac{G}{T} = G_{\mathrm{rx,eff}}\ [\mathrm{dBi}] - 10\log_{10}(T_{\mathrm{sys}})",
        ),
        plain_eq="G/T = G_rx,eff [dBi] - 10 * log10(T_sys)",
        units="dB/K (dB per Kelvin)",
        tip="Higher G/T directly increases received carrier-to-noise density C/N0.",
    ),
    "n0": GlossaryEntry(
        key="n0",
        title="Output Noise Spectral Density",
        symbol_html="N<sub>0</sub>",
        summary=(
            "Thermal noise power per 1 Hz of bandwidth at the receiver output, driven by "
            "Boltzmann's constant, system noise temperature, and net chain gain."
        ),
        latex=(
            r"N_{0,\mathrm{out}} = k_B \, T_{\mathrm{sys}} \, G_{\mathrm{tot}},\quad k_B = 1.380649 \times 10^{-23}\ \mathrm{J/K}",
        ),
        plain_eq="N0_out = k_B * T_sys * G_tot",
        units="W/Hz or dBW/Hz",
        tip="Independent of filter bandwidth B; k_B ≈ -228.60 dBW/Hz/K.",
    ),
    "noise_power": GlossaryEntry(
        key="noise_power",
        title="Total Output Noise Power",
        symbol_html="N<sub>out</sub>",
        summary=(
            "Total integrated thermal noise power delivered to the demodulator across the "
            "effective receiver noise bandwidth B_eff."
        ),
        latex=(
            r"N_{\mathrm{out}} = N_{0,\mathrm{out}} \cdot B_{\mathrm{eff}} = k_B \, T_{\mathrm{sys}} \, B_{\mathrm{eff}} \, G_{\mathrm{tot}}",
        ),
        plain_eq="N_out = k_B * T_sys * B_eff * G_tot",
        units="dBW / dBm / Watts",
        tip="Narrowing B_eff with a Band-Pass Filter lowers total noise power.",
    ),
    "snr": GlossaryEntry(
        key="snr",
        title="Output Signal-to-Noise Ratio & Chain Degradation",
        symbol_html="SNR<sub>out</sub> / ΔSNR",
        summary=(
            "Ratio of desired signal power to thermal noise power at the receiver output, "
            "plus the SNR change caused by receiver hardware noise."
        ),
        latex=(
            r"\mathrm{SNR}_{\mathrm{out}} = \frac{S_{\mathrm{out}}}{N_{\mathrm{out}}} = \frac{S_i}{k_B\,T_{\mathrm{sys}}\,B_{\mathrm{eff}}}",
            r"\Delta\mathrm{SNR} = \mathrm{SNR}_{\mathrm{out}} - \mathrm{SNR}_{\mathrm{in}} = -10\log_{10}\!\left(1 + \frac{T_{\mathrm{comp}}}{T_{A,\mathrm{eff}}}\right)",
        ),
        plain_eq="SNR_out = S_i / (k_B * T_sys * B_eff) | ΔSNR = SNR_out - SNR_in",
        units="Decibels (dB)",
        tip="Passive hardware noise makes ΔSNR <= 0 dB relative to the antenna output.",
    ),
    "net_gain": GlossaryEntry(
        key="net_gain",
        title="Net Cascaded Gain & Carrier-to-Noise Density",
        symbol_html="G/L &amp; C/N<sub>0</sub>",
        summary=(
            "End-to-end signal power gain (or net attenuation) from antenna aperture to output, "
            "together with output Carrier-to-Noise spectral density ratio C/N0."
        ),
        latex=(
            r"(G/L)_{\mathrm{dB}} = \sum_{k} G_k - \sum_{k} L_k - L_A,\quad \frac{C}{N_0} = S_{\mathrm{out}} - N_{0,\mathrm{out}}",
        ),
        plain_eq="G/L = sum(G_k) - sum(L_k) - L_A | C/N0 = S_out - N0_out",
        units="dB (Gain) · dB-Hz (C/N0)",
        tip="G/L scales signal and noise together, while C/N0 sets demodulation link margin.",
    ),
    "lna_impact": GlossaryEntry(
        key="lna_impact",
        title="With-LNA vs. Without-LNA Impact",
        symbol_html="ΔSNR<sub>LNA</sub>",
        summary=(
            "Quantifies the output SNR and system temperature improvement gained by keeping "
            "the active LNA/LNB stage enabled compared to bypassing it."
        ),
        latex=(
            r"\Delta\mathrm{SNR}_{\mathrm{LNA}} = \mathrm{SNR}_{\mathrm{out,LNA}} - \mathrm{SNR}_{\mathrm{out,noLNA}} = 10\log_{10}\!\left(\frac{T_{\mathrm{sys,noLNA}}}{T_{\mathrm{sys,LNA}}}\right)",
        ),
        plain_eq="ΔSNR_LNA = 10 * log10(T_sys,noLNA / T_sys,LNA)",
        units="Decibels (dB) · Kelvin (K)",
        tip="Mounting a high-gain, low-NF LNA at the feed maximizes this improvement.",
    ),
    # ------------------------------------------------------------------
    # Stage-by-Stage Table Columns
    # ------------------------------------------------------------------
    "stage_index": GlossaryEntry(
        key="stage_index",
        title="Stage Index",
        symbol_html="#",
        summary="Sequential position along the active signal path starting at the Rx Antenna (0).",
        latex=(r"k \in \{0, 1, \dots, N\}",),
        plain_eq="k = stage index (0 = Rx Antenna)",
        units="Integer index",
    ),
    "stage_name": GlossaryEntry(
        key="stage_name",
        title="Stage Block Name",
        symbol_html="Stage",
        summary="Label of the RF block instance in the schematic. Click any row to highlight it on the canvas.",
        latex=(r"\mathrm{Stage}_k \to \mathrm{Inspector}",),
        plain_eq="Block = schematic stage instance",
        units="Label",
    ),
    "stage_type": GlossaryEntry(
        key="stage_type",
        title="RF Component Category",
        symbol_html="Block Type",
        summary="Functional hardware role (Antenna, Diplexer/OMT, LNA, LNB, Band-Pass Filter, Cable, Mixer, IF Amp).",
        latex=(r"\mathrm{Active}\ (G_k \geq 0) \;\mid\; \mathrm{Passive}\ (G_k = 1/L_k)",),
        plain_eq="Active or Passive RF stage type",
        units="Category",
    ),
    "stage_gain": GlossaryEntry(
        key="stage_gain",
        title="Stage Power Gain",
        symbol_html="G<sub>k</sub>",
        summary=(
            "Power gain of this single stage. Negative values represent passive insertion loss "
            "(cables, filters, OMT) or mixer conversion loss."
        ),
        latex=(r"G_{k,\mathrm{dB}} = 10\log_{10}(G_k),\quad G_k = 10^{G_{k,\mathrm{dB}}/10}",),
        plain_eq="G_k,dB = 10 * log10(G_k)",
        units="Decibels (dB)",
    ),
    "stage_te": GlossaryEntry(
        key="stage_te",
        title="Stage Equivalent Noise Temperature",
        symbol_html="T<sub>e,k</sub>",
        summary=(
            "Internal thermal noise of this individual stage referred to its own input port. "
            "For passive attenuators, depends on loss L and physical temperature T_phys."
        ),
        latex=(
            r"T_{e,k} = (F_k - 1)T_0\ \mathrm{(Active)},\quad T_{e,k} = (L_k - 1)T_{\mathrm{phys}}\ \mathrm{(Passive)}",
        ),
        plain_eq="Te = (F - 1)*T0 (Active) | Te = (L - 1)*T_phys (Passive)",
        units="Kelvin (K)",
    ),
    "stage_nf": GlossaryEntry(
        key="stage_nf",
        title="Noise Figure",
        symbol_html="NF",
        summary=(
            "Logarithmic measure of noise added by a single RF component relative to a 290 K source."
        ),
        latex=(
            r"\mathrm{NF} = 10\log_{10}(F) = 10\log_{10}\!\left(1 + \frac{T_e}{T_0}\right)\quad (T_0 = 290\ \mathrm{K})",
        ),
        plain_eq="NF = 10 * log10(1 + Te / 290 K)",
        units="Decibels (dB)",
        tip="When T_phys = 290 K, a passive cable's NF equals its loss in dB.",
    ),
    "stage_f": GlossaryEntry(
        key="stage_f",
        title="Noise Factor",
        symbol_html="F",
        summary="Linear ratio of output noise to ideal amplified input noise at standard temperature T₀ = 290 K.",
        latex=(r"F = 10^{\mathrm{NF}/10} = 1 + \frac{T_e}{T_0} \geq 1",),
        plain_eq="F = 10^(NF/10) = 1 + Te / T0",
        units="Linear ratio (>= 1)",
    ),
    "cum_gain_before": GlossaryEntry(
        key="cum_gain_before",
        title="Cumulative Upstream Gain",
        symbol_html="G<sub>prev</sub>",
        summary=(
            "Total power gain of all stages preceding this block. Divides this stage's "
            "noise temperature in the Friis cascade."
        ),
        latex=(r"G_{\mathrm{prev},k} = \prod_{i=1}^{k-1} G_i,\quad G_{\mathrm{prev,dB}} = \sum_{i=1}^{k-1} G_{i,\mathrm{dB}}",),
        plain_eq="G_prev = prod_{i=1..k-1} G_i",
        units="Decibels (dB)",
        tip="Large positive G_prev strongly suppresses downstream noise.",
    ),
    "delta_t_in": GlossaryEntry(
        key="delta_t_in",
        title="Friis Input-Referred Contribution",
        symbol_html="ΔT<sub>in,k</sub>",
        summary=(
            "Effective noise temperature this stage adds at the receiver input after being "
            "divided by all upstream gain."
        ),
        latex=(r"\Delta T_{\mathrm{in},k} = \frac{T_{e,k}}{\prod_{i=1}^{k-1} G_i}",),
        plain_eq="ΔT_in,k = Te,k / G_prev",
        units="Kelvin (K)",
        tip="Sum of ΔT_in across all stages equals T_comp.",
    ),
    "noise_share": GlossaryEntry(
        key="noise_share",
        title="Percentage Share of Composite Noise",
        symbol_html="Noise %",
        summary=(
            "Fraction of total receiver composite noise T_comp generated by this stage. "
            "Stages exceeding 50% are starred (★) as dominant bottlenecks."
        ),
        latex=(r"\mathrm{Share}_k = \frac{\Delta T_{\mathrm{in},k}}{T_{\mathrm{comp}}} \times 100\%",),
        plain_eq="Share_k = 100 * ΔT_in,k / T_comp",
        units="Percent (%)",
    ),
    "cum_tcomp": GlossaryEntry(
        key="cum_tcomp",
        title="Cumulative Composite Noise Temperature",
        symbol_html="Cum. T<sub>comp</sub>",
        summary="Running Friis sum of input-referred noise temperatures from Stage 1 up through stage k.",
        latex=(r"T_{\mathrm{comp}}^{(k)} = \sum_{j=1}^{k} \frac{T_{e,j}}{\prod_{i=1}^{j-1} G_i}",),
        plain_eq="Cum. T_comp = sum_{j=1..k} ΔT_in,j",
        units="Kelvin (K)",
    ),
    "cum_nf": GlossaryEntry(
        key="cum_nf",
        title="Cumulative Composite Noise Figure",
        symbol_html="Cum. NF",
        summary="Equivalent Noise Figure of the partial chain from Stage 1 up through stage k.",
        latex=(r"\mathrm{NF}_{\mathrm{comp}}^{(k)} = 10\log_{10}\!\left(1 + \frac{T_{\mathrm{comp}}^{(k)}}{T_0}\right)",),
        plain_eq="Cum. NF = 10 * log10(1 + Cum. T_comp / T0)",
        units="Decibels (dB)",
    ),
    "p_sig": GlossaryEntry(
        key="p_sig",
        title="Stage Output Signal Power",
        symbol_html="P<sub>sig,k</sub>",
        summary="Desired carrier signal power measured immediately at the output of stage k.",
        latex=(r"P_{\mathrm{sig},k} = S_i \prod_{i=1}^{k} G_i,\quad P_{\mathrm{sig},k}\ [\mathrm{dBW}] = S_{i,\mathrm{dBW}} + \sum_{i=1}^{k} G_{i,\mathrm{dB}}",),
        plain_eq="P_sig,k = S_i + sum(G_1..k) [dBW]",
        units="dBW",
    ),
    "p_noise": GlossaryEntry(
        key="p_noise",
        title="Stage Output Thermal Noise Power",
        symbol_html="P<sub>noise,k</sub>",
        summary="Cumulative thermal noise power (antenna + stages 1..k) amplified to the output of stage k.",
        latex=(r"P_{\mathrm{noise},k} = k_B \left(T_{A,\mathrm{eff}} + T_{\mathrm{comp}}^{(k)}\right) B_{\mathrm{eff}} \prod_{i=1}^{k} G_i",),
        plain_eq="P_noise,k = k_B * (TA_eff + Cum_Tcomp) * B_eff * G_1..k",
        units="dBW",
    ),
    "stage_snr": GlossaryEntry(
        key="stage_snr",
        title="Stage Output SNR",
        symbol_html="SNR<sub>k</sub>",
        summary="Signal-to-Noise Ratio evaluated at the output port of stage k.",
        latex=(r"\mathrm{SNR}_k\ [\mathrm{dB}] = P_{\mathrm{sig},k}\ [\mathrm{dBW}] - P_{\mathrm{noise},k}\ [\mathrm{dBW}]",),
        plain_eq="SNR_k = P_sig,k - P_noise,k [dB]",
        units="Decibels (dB)",
    ),
    "freq_out": GlossaryEntry(
        key="freq_out",
        title="Stage Output Center Frequency",
        symbol_html="f<sub>out</sub>",
        summary="Carrier or Intermediate Frequency (IF) leaving this stage after any Mixer or LNB downconversion.",
        latex=(r"f_{\mathrm{out}} = |f_{\mathrm{in}} - f_{\mathrm{LO}}|\ \mathrm{(Low)},\quad |f_{\mathrm{LO}} - f_{\mathrm{in}}|\ \mathrm{(High)},\quad f_{\mathrm{in}} + f_{\mathrm{LO}}\ \mathrm{(Sum)}",),
        plain_eq="f_out = |f_in - f_LO| (Low) | |f_LO - f_in| (High)",
        units="Hz / MHz / GHz",
    ),
    # ------------------------------------------------------------------
    # Inspector & Block Parameters
    # ------------------------------------------------------------------
    "t_ant": GlossaryEntry(
        key="t_ant",
        title="Antenna Noise Temperature",
        symbol_html="T<sub>A</sub>",
        summary="Equivalent noise temperature captured by the antenna aperture from sky, cosmic background, ground spillover, and rain.",
        latex=(r"T_{A,\mathrm{eff}} = \frac{T_A}{L_A} + T_{\mathrm{phys},A}\!\left(1 - \frac{1}{L_A}\right)",),
        plain_eq="T_A,eff = T_A / L_A + T_phys * (1 - 1/L_A)",
        units="Kelvin (K)",
    ),
    "ant_gain": GlossaryEntry(
        key="ant_gain",
        title="Antenna Directive Gain",
        symbol_html="G<sub>rx</sub>",
        summary="On-axis receive antenna gain relative to an isotropic radiator, minus any internal feed loss.",
        latex=(r"G_{\mathrm{rx,eff}} = G_{\mathrm{rx}} - L_A\ [\mathrm{dBi}]",),
        plain_eq="G_rx,eff = G_rx - L_A [dBi]",
        units="dBi",
    ),
    "signal_power": GlossaryEntry(
        key="signal_power",
        title="Input Signal Power",
        symbol_html="S<sub>i</sub>",
        summary="Received carrier power at the antenna output terminal entering the RF front end.",
        latex=(r"S_i\ [\mathrm{dBm}] = S_i\ [\mathrm{dBW}] + 30,\quad S_i\ [\mathrm{W}] = 10^{S_{i,\mathrm{dBW}}/10}",),
        plain_eq="S_i [dBm] = S_i [dBW] + 30",
        units="dBW / dBm / Watts",
    ),
    "rf_freq": GlossaryEntry(
        key="rf_freq",
        title="RF Carrier Frequency",
        symbol_html="f<sub>RF</sub>",
        summary="Incoming satellite downlink carrier frequency tracked through filters, mixers, and LNBs.",
        latex=(r"f_{\mathrm{RF}} \;\rightarrow\; f_{\mathrm{IF}} = |f_{\mathrm{RF}} \pm f_{\mathrm{LO}}|",),
        plain_eq="f_RF -> f_IF = |f_RF ± f_LO|",
        units="Hz / MHz / GHz",
    ),
    "bandwidth": GlossaryEntry(
        key="bandwidth",
        title="Receiver Noise Bandwidth",
        symbol_html="B / B<sub>eff</sub>",
        summary="Noise-equivalent channel bandwidth; constraining Band-Pass Filters narrow the effective bandwidth B_eff.",
        latex=(r"B_{\mathrm{eff}} = \min\!\left(B_{\mathrm{ant}},\, B_{\mathrm{BPF,constraining}}\right)",),
        plain_eq="B_eff = min(B_ant, B_BPF)",
        units="Hz / kHz / MHz / GHz",
    ),
    "ant_loss": GlossaryEntry(
        key="ant_loss",
        title="Antenna Internal Feed Loss",
        symbol_html="L<sub>A</sub>",
        summary="Ohmic attenuation inside the antenna feed horn before the first external block.",
        latex=(r"L_A = 10^{L_{A,\mathrm{dB}}/10} \geq 1,\quad G_{\mathrm{rx,eff}} = G_{\mathrm{rx}} - L_{A,\mathrm{dB}}",),
        plain_eq="L_A = 10^(L_A,dB / 10)",
        units="Decibels (dB)",
    ),
    "t_phys": GlossaryEntry(
        key="t_phys",
        title="Physical Component Temperature",
        symbol_html="T<sub>phys</sub>",
        summary="Actual ambient physical temperature of a passive lossy element (cable, waveguide, BPF, OMT).",
        latex=(r"T_e = (L - 1)\,T_{\mathrm{phys}},\quad T_{\mathrm{out}} = T_{\mathrm{phys}}\!\left(1 - \frac{1}{L}\right)",),
        plain_eq="Te = (L - 1) * T_phys",
        units="Kelvin (K) — Standard 290 K",
    ),
    "t_sky": GlossaryEntry(
        key="t_sky",
        title="Clear-Sky Brightness Temperature",
        symbol_html="T<sub>sky</sub>",
        summary="Atmospheric oxygen/water-vapor and cosmic microwave background noise seen by the antenna main beam.",
        latex=(r"T_{A,\mathrm{clear}} = T_{\mathrm{sky}} + T_{\mathrm{ground}}",),
        plain_eq="T_A,clear = T_sky + T_ground",
        units="Kelvin (K)",
    ),
    "t_ground": GlossaryEntry(
        key="t_ground",
        title="Ground Spillover Noise",
        symbol_html="T<sub>ground</sub>",
        summary="Thermal noise picked up by antenna sidelobes and backlobes viewing the warm Earth.",
        latex=(r"T_{A,\mathrm{clear}} = T_{\mathrm{sky}} + T_{\mathrm{ground}}",),
        plain_eq="T_A,clear = T_sky + T_ground",
        units="Kelvin (K)",
    ),
    "rain_atten": GlossaryEntry(
        key="rain_atten",
        title="Rain Fade Attenuation",
        symbol_html="A<sub>rain</sub>",
        summary="Atmospheric rain attenuation along the slant path; both weakens signal and raises sky noise.",
        latex=(r"T_{A,\mathrm{rain}} = \frac{T_{A,\mathrm{clear}}}{A} + T_m\!\left(1 - \frac{1}{A}\right),\quad A = 10^{A_{\mathrm{dB}}/10}",),
        plain_eq="T_A,rain = T_A,clear / A + T_m * (1 - 1/A)",
        units="Decibels (dB)",
    ),
    "rain_temp": GlossaryEntry(
        key="rain_temp",
        title="Effective Rain Medium Temperature",
        symbol_html="T<sub>m</sub>",
        summary="Physical radiating temperature of the precipitating atmospheric layer (typically 270–280 K).",
        latex=(r"T_{A,\mathrm{rain}} \to T_m \quad \mathrm{as}\ A_{\mathrm{rain}} \to \infty",),
        plain_eq="T_m = radiating temperature of rain medium (default 275 K)",
        units="Kelvin (K)",
    ),
    "cable_loss": GlossaryEntry(
        key="cable_loss",
        title="Passive Insertion Loss",
        symbol_html="L / IL",
        summary="Signal attenuation of a passive waveguide, coaxial cable, filter, or feed network.",
        latex=(r"L = 10^{L_{\mathrm{dB}}/10},\quad G = \frac{1}{L},\quad T_e = (L - 1)\,T_{\mathrm{phys}}",),
        plain_eq="L = 10^(L_dB/10), Te = (L - 1)*T_phys",
        units="Decibels (dB >= 0)",
    ),
    "max_pin": GlossaryEntry(
        key="max_pin",
        title="LNA / LNB Max Input Power Threshold",
        symbol_html="P<sub>in,max</sub>",
        summary="Optional saturation/1-dB compression guardrail; triggers an error if upstream signal power exceeds this limit.",
        latex=(r"P_{\mathrm{in,stage}}\ [\mathrm{dBm}] \leq P_{\mathrm{in,max}}\ [\mathrm{dBm}]",),
        plain_eq="P_in <= P_in,max (overdrive check)",
        units="dBm",
    ),
    "lo_freq": GlossaryEntry(
        key="lo_freq",
        title="Local Oscillator Frequency",
        symbol_html="f<sub>LO</sub>",
        summary="Reference oscillator frequency mixed with the incoming carrier to shift it to an Intermediate Frequency (IF).",
        latex=(r"f_{\mathrm{IF}} = |f_{\mathrm{in}} - f_{\mathrm{LO}}|,\quad f_{\mathrm{img}} = |2f_{\mathrm{LO}} - f_{\mathrm{in}}|",),
        plain_eq="f_IF = |f_in - f_LO|, f_img = |2*f_LO - f_in|",
        units="Hz / MHz / GHz",
    ),
    "sideband": GlossaryEntry(
        key="sideband",
        title="Mixer Sideband Selection",
        symbol_html="Sideband",
        summary="Selects low-side (f_LO < f_in), high-side (f_LO > f_in), or sum-frequency (upconversion) mixing.",
        latex=(
            r"\mathrm{Low:\ } |f_{\mathrm{in}} - f_{\mathrm{LO}}|,\quad \mathrm{High:\ } |f_{\mathrm{LO}} - f_{\mathrm{in}}|,\quad \mathrm{Sum:\ } f_{\mathrm{in}} + f_{\mathrm{LO}}",
        ),
        plain_eq="Low: |f_in - f_LO| | High: |f_LO - f_in| | Sum: f_in + f_LO",
        units="Mixer mode",
    ),
    "bpf_fc": GlossaryEntry(
        key="bpf_fc",
        title="Filter Center Frequency",
        symbol_html="f<sub>c</sub>",
        summary="Center of the Band-Pass Filter passband [f_c - B/2, f_c + B/2] and fractional bandwidth B/f_c.",
        latex=(r"f_{\mathrm{pass}} = \left[f_c - \frac{B}{2},\; f_c + \frac{B}{2}\right],\quad Q^{-1} = \frac{B}{f_c}",),
        plain_eq="Passband = [f_c - B/2, f_c + B/2]",
        units="Hz / MHz / GHz",
    ),
    "bpf_rej": GlossaryEntry(
        key="bpf_rej",
        title="Stopband Image Rejection",
        symbol_html="Rej<sub>img</sub>",
        summary="Out-of-band attenuation provided against unwanted image-frequency noise before a Mixer or LNB.",
        latex=(r"f_{\mathrm{img}} = |2f_{\mathrm{LO}} - f_{\mathrm{in}}| \notin [f_c - B/2,\; f_c + B/2]",),
        plain_eq="f_img = |2*f_LO - f_in| rejected outside passband",
        units="Decibels (dB)",
    ),
    "pol_mismatch": GlossaryEntry(
        key="pol_mismatch",
        title="Polarization Mismatch Angle",
        symbol_html="ψ<sub>p</sub>",
        summary="Angular tilt error between incoming wave polarization and feed alignment; attenuates signal and G/T without reducing thermal noise.",
        latex=(r"L_{\mathrm{pol}} = -20\log_{10}(\cos\psi_p)\ [\mathrm{dB}],\quad 0^\circ \leq \psi_p < 90^\circ",),
        plain_eq="L_pol = -20 * log10(cos(psi_p)) [dB]",
        units="Degrees (°)",
    ),
    "tx_rx_iso": GlossaryEntry(
        key="tx_rx_iso",
        title="Diplexer / OMT Tx-to-Rx Isolation",
        symbol_html="Iso<sub>Tx/Rx</sub>",
        summary="Attenuation preventing high-power transmitter leakage from saturating the sensitive LNA/LNB input.",
        latex=(r"P_{\mathrm{leak,Rx}} = P_{\mathrm{Tx}} - \mathrm{Iso}_{\mathrm{Tx/Rx}}\ [\mathrm{dBm}]",),
        plain_eq="P_leak,Rx = P_Tx - Iso_Tx/Rx [dBm]",
        units="Decibels (dB)",
        tip="Recommended >= 40 dB for full-duplex VSAT feeds.",
    ),
    "axial_ratio": GlossaryEntry(
        key="axial_ratio",
        title="Polarization Axial Ratio & XPD",
        symbol_html="AR → XPD",
        summary="Converts circular polarization Axial Ratio (dB) into Cross-Polarization Discrimination (dB).",
        latex=(r"\mathrm{XPD} = 20\log_{10}\!\left(\frac{\mathrm{AR} + 1}{\mathrm{AR} - 1}\right),\quad \mathrm{AR} = 10^{\mathrm{AR}_{\mathrm{dB}}/20}",),
        plain_eq="XPD = 20 * log10((AR + 1) / (AR - 1))",
        units="Decibels (dB)",
    ),
    # ------------------------------------------------------------------
    # Scenario Inputs
    # ------------------------------------------------------------------
    "target_downstream_pct": GlossaryEntry(
        key="target_downstream_pct",
        title="Target Downstream Noise Share",
        symbol_html="r = T<sub>rest</sub>/(G<sub>1</sub>T<sub>1</sub>)",
        summary="Maximum allowed thermal noise contribution from all stages after Stage 1, expressed as a percentage of T1.",
        latex=(r"\frac{T_{\mathrm{rest}}}{G_1} = r \cdot T_{e1} \;\Rightarrow\; G_1 = \frac{T_{\mathrm{rest}}}{r \cdot T_{e1}}",),
        plain_eq="G1 = T_rest / (r * Te1)",
        units="Percent (%)",
    ),
    "target_delta_snr": GlossaryEntry(
        key="target_delta_snr",
        title="Target Output SNR Improvement",
        symbol_html="ΔSNR<sub>target</sub>",
        summary="Desired gain in output SNR from inserting a front-end LNA; bounded above by the infinite-gain physical ceiling.",
        latex=(
            r"G_{\mathrm{LNA}} = \frac{T_{\mathrm{comp},0}}{T_{\mathrm{sys,target}} - (T_A + T_{e,\mathrm{LNA}})}",
            r"\Delta\mathrm{SNR}_{\max} = 10\log_{10}\!\left(\frac{T_{\mathrm{sys},0}}{T_A + T_{e,\mathrm{LNA}}}\right)",
        ),
        plain_eq="G_LNA = T_comp0 / (T_sys,target - TA - Te,LNA)",
        units="Decibels (dB)",
    ),
}


def glossary_tooltip_html(key: str, theme_mode: Optional[str] = None) -> str:
    """Build a theme-aware rich HTML hover card containing explanation, LaTeX equation(s), and units."""
    mode = (
        get_theme_mode()
        if theme_mode is None
        else normalize_theme_mode(theme_mode)
    )
    return _glossary_tooltip_html_cached(key, mode)


@lru_cache(maxsize=256)
def _glossary_tooltip_html_cached(key: str, theme_mode: str) -> str:
    """Cached glossary tooltip HTML keyed by glossary ``key`` and ``theme_mode``."""
    entry = GLOSSARY.get(key)
    if entry is None:
        return ""

    palette = LIGHT_COLORS if theme_mode == "light" else DARK_COLORS
    math_ink = palette["math_ink"]

    eq_widths: list[int] = []
    eq_blocks: list[str] = []
    for eq in entry.latex:
        try:
            _png, lw, _lh = render_latex_png(
                eq, fontsize=10.5, color=math_ink, dpi=192
            )
            eq_widths.append(lw)
        except (ValueError, RuntimeError):
            pass
        eq_blocks.append(
            latex_img_html(
                eq,
                fontsize=10.5,
                color=math_ink,
                dpi=192,
                alt=entry.plain_eq,
                block=True,
            )
        )

    max_eq_w = max(eq_widths, default=260)
    col_w = max(330, min(520, max_eq_w + 24))
    eq_html = "".join(eq_blocks)

    tip_line = (
        f"<div style=\"color:{palette['text_secondary']}; font-size:10.5px; margin-top:3px;\">"
        f"<i>{html.escape(entry.tip)}</i></div>"
        if entry.tip
        else ""
    )

    return (
        "<table cellspacing=\"0\" cellpadding=\"0\">"
        f"<tr><td width=\"{col_w}\">"
        f"<div style=\"color:{palette['accent']}; font-weight:700; font-size:12.5px; margin-bottom:4px;\">"
        f"{html.escape(entry.title)} "
        f"<span style=\"color:{math_ink};\">({entry.symbol_html})</span></div>"
        f"<div style=\"color:{palette['text_primary']}; font-size:11.5px; line-height:1.35; margin-bottom:6px;\">"
        f"{html.escape(entry.summary)}</div>"
        f"<div style=\"background-color:{palette['bg_surface']}; border:1px solid {palette['border']}; "
        f"border-left:3px solid {palette['accent']}; border-radius:4px; padding:5px 8px; margin-bottom:5px;\">"
        f"{eq_html}</div>"
        f"<div style=\"color:{palette['text_secondary']}; font-size:10.5px;\">"
        f"<b>Units:</b> {html.escape(entry.units)}</div>"
        f"{tip_line}"
        "</td></tr></table>"
    )


def bind_glossary(widget: QWidget, key: str) -> None:
    """Attach the educational LaTeX hover tooltip for ``key`` to any QWidget."""
    widget.setProperty("_glossary_key", key)
    tip = glossary_tooltip_html(key)
    if tip:
        widget.setToolTip(tip)


def make_glossary_label(
    text_html: str,
    key: str,
    *,
    parent: Optional[QWidget] = None,
) -> QLabel:
    """Create a RichText QLabel marked with dotted underline and educational LaTeX hover popup."""
    lbl = QLabel(text_html, parent)
    lbl.setTextFormat(Qt.TextFormat.RichText)
    lbl.setProperty("glossary", True)
    bind_glossary(lbl, key)
    return lbl


def _apply_formula_banner_style(
    lbl: QLabel,
    latex: str,
    plain_alt: str,
    fontsize: float,
) -> None:
    """Apply active-theme styling and rendered LaTeX pixmap to a formula banner QLabel."""
    lbl.setStyleSheet(
        f"background-color: {COLORS['bg_surface']}; "
        f"border: 1px solid {COLORS['border']}; "
        f"border-left: 3px solid {COLORS['accent']}; "
        "border-radius: 6px; padding: 6px 8px;"
    )
    try:
        lbl.setPixmap(
            render_latex_pixmap(
                latex, fontsize=fontsize, color=COLORS["math_ink"], dpi=192
            )
        )
    except (ValueError, RuntimeError):
        lbl.setText(plain_alt or latex)


def make_formula_banner(
    latex: str,
    *,
    plain_alt: str = "",
    fontsize: float = 10.0,
    parent: Optional[QWidget] = None,
) -> QLabel:
    """Create a centered theme-aware formula card displaying a HiDPI rendered LaTeX equation."""
    lbl = QLabel(parent)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setProperty("_formula_banner_spec", (latex, plain_alt, fontsize))
    _apply_formula_banner_style(lbl, latex, plain_alt, fontsize)
    if plain_alt:
        lbl.setToolTip(plain_alt)
    return lbl


def refresh_glossary_widgets(root: QWidget) -> None:
    """Refresh glossary tooltips and formula banners inside ``root`` for the active theme."""
    widgets: list[QWidget] = [root, *root.findChildren(QWidget)]
    for widget in widgets:
        key = widget.property("_glossary_key")
        if isinstance(key, str) and key:
            tip = glossary_tooltip_html(key)
            if tip:
                widget.setToolTip(tip)
        if isinstance(widget, QLabel):
            spec = widget.property("_formula_banner_spec")
            if isinstance(spec, tuple) and len(spec) == 3:
                latex, plain_alt, fontsize = spec
                _apply_formula_banner_style(widget, latex, plain_alt, fontsize)
