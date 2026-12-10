"""Educational Formula Reference and About dialogs for KelvinRF."""

from __future__ import annotations

import html
import platform
from typing import Optional

import matplotlib
import numpy as np
import PySide6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src import (
    APP_CREATORS,
    APP_LAB,
    APP_NAME,
    APP_REPO_URL,
    APP_UNIVERSITY,
    APP_VERSION,
    get_asset_path,
)
from src.engine.calculator import ChainAnalysisResult
from src.engine.derivations import CircuitDerivation, build_circuit_derivation
from src.engine.models import ReceiverTopology
from src.engine.validator import ValidationReport
from src.gui.math_render import latex_img_html
from src.gui.theme import COLORS, get_mono_font_family


def _browser_html(body: str) -> str:
    """Wrap reference HTML in a dark-theme stylesheet matching the workbench."""
    mono = get_mono_font_family()
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  body {{
    background-color: {COLORS['bg_canvas']};
    color: {COLORS['text_primary']};
    font-size: 12.5px;
    line-height: 1.5;
    margin: 10px 14px;
  }}
  h3 {{
    color: {COLORS['accent']};
    font-size: 14px;
    margin: 14px 0 6px 0;
    border-bottom: 1px solid {COLORS['border']};
    padding-bottom: 3px;
  }}
  .eq-card {{
    background-color: {COLORS['bg_surface']};
    border: 1px solid {COLORS['border']};
    border-left: 3px solid {COLORS['accent']};
    border-radius: 6px;
    padding: 8px 12px;
    margin: 8px 0;
  }}
  .eq-line {{
    margin: 5px 0;
  }}
  .eq {{
    font-family: "{mono}";
    font-size: 12.5px;
    color: {COLORS['math_ink']};
    display: block;
    margin: 3px 0;
  }}
  .note {{
    color: {COLORS['text_secondary']};
    font-size: 12px;
    margin-top: 4px;
  }}
  .step-title {{
    color: {COLORS['text_primary']};
    font-size: 12.5px;
    font-weight: 700;
    margin-bottom: 4px;
  }}
  .sec-summary {{
    color: {COLORS['text_secondary']};
    font-size: 12px;
    margin: 2px 0 8px 0;
  }}
  .warn-card {{
    background-color: {COLORS['error_bg']};
    border: 1px solid {COLORS['border']};
    border-left: 3px solid {COLORS['error']};
    border-radius: 6px;
    padding: 10px 14px;
    margin: 10px 0;
  }}
  ul {{ margin: 6px 0 8px 18px; padding: 0; }}
  li {{ margin-bottom: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8px 0; font-size: 12px; }}
  th {{ background-color: {COLORS['bg_card']}; color: {COLORS['text_secondary']}; text-align: left; padding: 6px 8px; border: 1px solid {COLORS['border']}; }}
  td {{ padding: 6px 8px; border: 1px solid {COLORS['border']}; }}
  code {{ font-family: "{mono}"; color: {COLORS['accent']}; }}
</style>
</head>
<body>
{body}
</body>
</html>"""


class FormulaReferenceDialog(QDialog):
    """Three-tab interactive RF Noise & Satellite Link Formula Reference."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — RF Noise & Link Margin Formula Reference")
        self.setMinimumSize(760, 560)
        self.resize(820, 610)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = QLabel("RF RECEIVER NOISE & LINK MARGIN FORMULA SHEET")
        header.setObjectName("sectionHeader")
        root.addWidget(header)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(
            self._make_browser(self._constants_tab_html()),
            "Constants & Noise Conversions",
        )
        self.tabs.addTab(
            self._make_browser(self._friis_tab_html()),
            "Friis Cascade & Link Budget",
        )
        self.tabs.addTab(
            self._make_browser(self._downconv_tab_html()),
            "Downconversion & Inverse Sizing",
        )
        root.addWidget(self.tabs, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("primaryButton")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

    @staticmethod
    def _make_browser(html_content: str) -> QTextBrowser:
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(html_content)
        return browser

    @staticmethod
    def _eq(expr: str, alt: str = "") -> str:
        return latex_img_html(
            expr, fontsize=11.0, color=COLORS["math_ink"], dpi=192, alt=alt, block=True
        )

    @staticmethod
    def _eq_inline(expr: str, alt: str = "") -> str:
        return latex_img_html(
            expr, fontsize=10.5, color=COLORS["math_ink"], dpi=192, alt=alt, block=False
        )

    @classmethod
    def _constants_tab_html(cls) -> str:
        eq = cls._eq
        eqi = cls._eq_inline
        return _browser_html(
            f"""
            <h3>Physical Constants</h3>
            <table>
              <tr><th>Constant</th><th>Symbol</th><th>Value</th></tr>
              <tr>
                <td>Boltzmann's Constant</td>
                <td>{eqi(r"k_B", "k_B")}</td>
                <td>{eqi(r"1.380649 \times 10^{-23}\ \mathrm{J/K}", "1.380649e-23 J/K")} &nbsp;({eqi(r"-228.60\ \mathrm{dBW/Hz/K}", "-228.60 dBW/Hz/K")})</td>
              </tr>
              <tr>
                <td>IEEE Reference Temperature</td>
                <td>{eqi(r"T_0", "T_0")}</td>
                <td>{eqi(r"290.0\ \mathrm{K}", "290.0 K")}</td>
              </tr>
              <tr>
                <td>Default Rain Medium Temp</td>
                <td>{eqi(r"T_m", "T_m")}</td>
                <td>{eqi(r"275.0\ \mathrm{K}", "275.0 K")}</td>
              </tr>
            </table>

            <h3>Noise Figure ↔ Noise Factor ↔ Equivalent Temperature</h3>
            <div class="eq-card">
              {eq(r"F = 10^{\mathrm{NF}_{\mathrm{dB}}/10} \geq 1", "F = 10^(NF_dB / 10) >= 1")}
              {eq(r"\mathrm{NF}_{\mathrm{dB}} = 10\log_{10}(F) = 10\log_{10}\!\left(1 + \frac{T_e}{T_0}\right)", "NF_dB = 10*log10(F) = 10*log10(1 + Te/T0)")}
              {eq(r"T_e = (F - 1)\,T_0 = T_0\!\left(10^{\mathrm{NF}_{\mathrm{dB}}/10} - 1\right)\ [\mathrm{K}]", "Te = (F - 1)*T0 [K]")}
              <div class="note">Reference temperature is standardized at T₀ = 290 K across all active stages.</div>
            </div>

            <h3>Passive Lossy Line / Band-Pass Filter / Diplexer-OMT</h3>
            <div class="eq-card">
              {eq(r"L = 10^{L_{\mathrm{dB}}/10} \geq 1,\quad G = \frac{1}{L} \leq 1", "L = 10^(Loss_dB/10), G = 1/L")}
              {eq(r"T_{e,\mathrm{in}} = (L - 1)\,T_{\mathrm{phys}}\ [\mathrm{K}]", "Te,in = (L - 1)*T_phys [K]")}
              {eq(r"T_{\mathrm{out}} = T_{\mathrm{phys}}\!\left(1 - \frac{1}{L}\right)\ [\mathrm{K}]", "T_out = T_phys*(1 - 1/L) [K]")}
              {eq(r"F = 1 + (L - 1)\frac{T_{\mathrm{phys}}}{T_0}", "F = 1 + (L - 1)*(T_phys/T0)")}
              <div class="note">Applies to coaxial/waveguide feeders, BPF insertion loss, and OMT Rx port loss. When T_phys = T₀ = 290 K, F = L and NF_dB = Loss_dB.</div>
            </div>

            <h3>Polarization Mismatch Loss &amp; Cross-Polarization Discrimination (XPD)</h3>
            <div class="eq-card">
              {eq(r"L_{\mathrm{pol}} = -20\log_{10}(\cos\psi_p)\ [\mathrm{dB}],\quad 0^\circ \leq \psi_p < 90^\circ", "L_pol = -20*log10(cos(psi_p)) [dB]")}
              {eq(r"\mathrm{XPD} = 20\log_{10}\!\left(\frac{\mathrm{AR} + 1}{\mathrm{AR} - 1}\right)\ [\mathrm{dB}],\quad \mathrm{AR} = 10^{\mathrm{AR}_{\mathrm{dB}}/20}", "XPD = 20*log10((AR+1)/(AR-1))")}
              <div class="note">Polarization mismatch attenuates desired signal power and earth-station G/T without lowering antenna thermal noise temperature.</div>
            </div>

            <h3>Effective Antenna Noise Temperature (Rain Fade &amp; Feed Loss)</h3>
            <div class="eq-card">
              {eq(r"T_{A,\mathrm{clear}} = T_{\mathrm{sky}} + T_{\mathrm{ground}}", "T_A,clear = T_sky + T_ground")}
              {eq(r"T_{A,\mathrm{rain}} = \frac{T_{A,\mathrm{clear}}}{A} + T_m\!\left(1 - \frac{1}{A}\right),\quad A = 10^{A_{\mathrm{rain,dB}}/10}", "T_A,rain = T_A,clear/A + Tm*(1 - 1/A)")}
              {eq(r"T_{A,\mathrm{eff}} = \frac{T_A}{L_A} + T_{\mathrm{phys},A}\!\left(1 - \frac{1}{L_A}\right)", "T_A,eff = T_A/L_A + T_phys*(1 - 1/L_A)")}
              {eq(r"G_{\mathrm{rx,eff}}\ [\mathrm{dBi}] = G_{\mathrm{rx}}\ [\mathrm{dBi}] - L_A\ [\mathrm{dB}]", "G_rx,eff = G_rx - L_A [dBi]")}
            </div>
            """
        )

    @classmethod
    def _friis_tab_html(cls) -> str:
        eq = cls._eq
        return _browser_html(
            f"""
            <h3>Friis Cascaded Noise Formula</h3>
            <div class="eq-card">
              {eq(r"T_{\mathrm{comp}} = T_{e1} + \frac{T_{e2}}{G_1} + \frac{T_{e3}}{G_1 G_2} + \cdots + \frac{T_{eN}}{\prod_{i=1}^{N-1} G_i}", "T_comp = Te1 + Te2/G1 + Te3/(G1*G2) + ...")}
              {eq(r"F_{\mathrm{comp}} = F_1 + \frac{F_2 - 1}{G_1} + \frac{F_3 - 1}{G_1 G_2} + \cdots = 1 + \frac{T_{\mathrm{comp}}}{T_0}", "F_comp = F1 + (F2-1)/G1 + ... = 1 + T_comp/T0")}
              {eq(r"\mathrm{NF}_{\mathrm{comp}} = 10\log_{10}(F_{\mathrm{comp}})\ [\mathrm{dB}]", "NF_comp = 10*log10(F_comp) [dB]")}
              <div class="note">High-gain, low-noise front-end LNA gain G₁ suppresses noise contributions from lossy cables, mixers, and IF amplifiers.</div>
            </div>

            <h3>System Noise Temperature &amp; Figure of Merit (G/T)</h3>
            <div class="eq-card">
              {eq(r"T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{comp}}\ [\mathrm{K}]", "T_sys = T_A,eff + T_comp [K]")}
              {eq(r"\frac{G}{T} = G_{\mathrm{rx,eff}}\ [\mathrm{dBi}] - 10\log_{10}(T_{\mathrm{sys}})\ [\mathrm{dB/K}]", "G/T = G_rx,eff [dBi] - 10*log10(T_sys)")}
            </div>

            <h3>Noise Power, Spectral Density, SNR &amp; C/N₀</h3>
            <div class="eq-card">
              {eq(r"N_{0,\mathrm{in}} = k_B\,T_{A,\mathrm{eff}}\ [\mathrm{W/Hz}],\quad N_{0,\mathrm{out}} = k_B\,T_{\mathrm{sys}}\,G_{\mathrm{tot}}\ [\mathrm{W/Hz}]", "N0,in = kB*TA,eff | N0,out = kB*Tsys*Gtot")}
              {eq(r"N_{\mathrm{in}} = N_{0,\mathrm{in}}\,B\ [\mathrm{W}],\quad N_{\mathrm{out}} = N_{0,\mathrm{out}}\,B\ [\mathrm{W}]", "Nin = N0,in*B | Nout = N0,out*B")}
              {eq(r"S_{\mathrm{out}} = S_i\,G_{\mathrm{tot}},\quad (G/L)_{\mathrm{dB}} = \sum_k G_{k,\mathrm{dB}} - L_A", "Sout = Si*Gtot | G/L = sum(Gk) - LA")}
              {eq(r"\mathrm{SNR}_{\mathrm{out}} = 10\log_{10}\!\left(\frac{S_i}{k_B\,T_{\mathrm{sys}}\,B}\right)\ [\mathrm{dB}]", "SNR_out = 10*log10(Si/(kB*Tsys*B))")}
              {eq(r"\Delta\mathrm{SNR}_{\mathrm{chain}} = \mathrm{SNR}_{\mathrm{out}} - \mathrm{SNR}_{\mathrm{in}} = -10\log_{10}\!\left(1 + \frac{T_{\mathrm{comp}}}{T_{A,\mathrm{eff}}}\right)\ [\mathrm{dB}]", "dSNR = -10*log10(1 + Tcomp/TA,eff)")}
              {eq(r"\frac{C}{N_0} = S_{\mathrm{out}}\ [\mathrm{dBW}] - N_{0,\mathrm{out}}\ [\mathrm{dBW/Hz}] = \mathrm{SNR}_{\mathrm{out}} + 10\log_{10}(B)\ [\mathrm{dB-Hz}]", "C/N0 = Sout - N0,out = SNR_out + 10*log10(B)")}
            </div>

            <h3>Integrated LNB Front-End &amp; Effective Noise Bandwidth</h3>
            <div class="eq-card">
              {eq(r"T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{OMT}} + \frac{T_{\mathrm{LNB}}}{G_{\mathrm{OMT}}} + \frac{T_{\mathrm{IFL}}}{G_{\mathrm{OMT}}\,G_{\mathrm{LNB}}} + \cdots", "T_sys = T_A,eff + T_OMT + T_LNB/G_OMT + T_IFL/(G_OMT*G_LNB) + ...")}
              {eq(r"B_{\mathrm{eff}} = \min(B_{\mathrm{ant}},\, B_{\mathrm{BPF}})\ [\mathrm{Hz}]", "B_eff = min(B_ant, B_BPF) [Hz]")}
              <div class="note">An integrated LNB combines LNA + Mixer + LO at the antenna feed ahead of long IFL coax runs; constraining Band-Pass Filters narrow B_eff.</div>
            </div>

            <h3>With-LNA vs. Without-LNA Impact</h3>
            <div class="eq-card">
              {eq(r"\Delta\mathrm{SNR}_{\mathrm{LNA}} = \mathrm{SNR}_{\mathrm{out,LNA}} - \mathrm{SNR}_{\mathrm{out,noLNA}} = 10\log_{10}\!\left(\frac{T_{\mathrm{sys,noLNA}}}{T_{\mathrm{sys,LNA}}}\right)\ [\mathrm{dB}]", "dSNR_LNA = 10*log10(T_sys,noLNA / T_sys,LNA)")}
            </div>
            """
        )

    @classmethod
    def _downconv_tab_html(cls) -> str:
        eq = cls._eq
        return _browser_html(
            f"""
            <h3>Frequency Downconversion &amp; Image Frequency</h3>
            <div class="eq-card">
              {eq(r"\mathrm{Low\text{-}Side:\ } f_{\mathrm{out}} = |f_{\mathrm{in}} - f_{\mathrm{LO}}|,\quad f_{\mathrm{img}} = |2f_{\mathrm{LO}} - f_{\mathrm{in}}|", "Low-Side: f_out = |f_in - f_LO|, f_img = |2*f_LO - f_in|")}
              {eq(r"\mathrm{High\text{-}Side:\ } f_{\mathrm{out}} = |f_{\mathrm{LO}} - f_{\mathrm{in}}|,\quad f_{\mathrm{img}} = |2f_{\mathrm{LO}} - f_{\mathrm{in}}|", "High-Side: f_out = |f_LO - f_in|, f_img = |2*f_LO - f_in|")}
              {eq(r"\mathrm{Sum\ / Upconversion:\ } f_{\mathrm{out}} = f_{\mathrm{in}} + f_{\mathrm{LO}}", "Sum: f_out = f_in + f_LO")}
              <div class="note">Single Downconversion uses 1 active Mixer; Dual Downconversion uses 2 active Mixers (RF → IF1 → IF2).</div>
            </div>

            <h3>Inverse Problem 1 — Stage-1 Gain Sizing for Target Residual Share</h3>
            <div class="eq-card">
              {eq(r"T_{\mathrm{rest}} = T_{e2} + \frac{T_{e3}}{G_2} + \cdots", "T_rest = Te2 + Te3/G2 + ...")}
              {eq(r"\frac{T_{\mathrm{rest}}}{G_1} = r \cdot T_{e1} \;\Rightarrow\; G_1 = \frac{T_{\mathrm{rest}}}{r \cdot T_{e1}}", "T_rest / G1 = r * Te1 => G1 = T_rest / (r * Te1)")}
            </div>

            <h3>Inverse Problem 2 — LNA Gain (G_LNA) Sizing for Target ΔSNR<sub>out</sub></h3>
            <div class="eq-card">
              {eq(r"T_{\mathrm{sys,target}} = \frac{T_{\mathrm{sys,noLNA}}}{10^{\Delta\mathrm{SNR}_{\mathrm{target}}/10}}", "T_sys,target = T_sys,noLNA / 10^(dSNR_target/10)")}
              {eq(r"T_{\mathrm{comp,target}} = T_{\mathrm{sys,target}} - T_{A,\mathrm{eff}} = T_{e,\mathrm{LNA}} + \frac{T_{\mathrm{comp,rest}}}{G_{\mathrm{LNA}}}", "T_comp,target = T_sys,target - TA,eff = Te,LNA + Tcomp,rest/G_LNA")}
              {eq(r"G_{\mathrm{LNA}} = \frac{T_{\mathrm{comp,rest}}}{T_{\mathrm{sys,target}} - T_{A,\mathrm{eff}} - T_{e,\mathrm{LNA}}}", "G_LNA = T_comp,rest / (T_sys,target - TA,eff - Te,LNA)")}
              {eq(r"T_{\mathrm{sys,target}} > T_{A,\mathrm{eff}} + T_{e,\mathrm{LNA}}\quad (\mathrm{Physical\ Feasibility\ Ceiling})", "Physical ceiling: T_sys,target > TA,eff + Te,LNA")}
              <div class="note">Even with infinite LNA gain, system temperature cannot drop below T_A,eff + T_e,LNA.</div>
            </div>

            <h3>Topology &amp; RF Placement Rules Checked Live</h3>
            <ul>
              <li><strong>LNA After IF Amplifier / Mixer (Error):</strong> Upstream loss and high IF/Mixer noise appear unattenuated before LNA gain, severely degrading NF_comp and risking LNA saturation.</li>
              <li><strong>LNA After Lossy Cable (Warning):</strong> Feeder loss L multiplies LNA noise and adds (L − 1)·T_phys directly at input; mount the LNA directly at the antenna when possible.</li>
              <li><strong>LNA / LNB Input Overdrive (Error):</strong> Flags whenever upstream signal power exceeds the LNA/LNB's optional <code>Pin,max</code> compression threshold.</li>
              <li><strong>RF Image-Reject &amp; IF Channel BPFs:</strong> Flags passband mismatches, image frequencies passing through a pre-Mixer BPF, and narrow fractional RF bandwidths (<code>B/fc &lt; 1%</code> at GHz frequencies requiring IF downconversion).</li>
              <li><strong>Diplexer / OMT Feed Placement:</strong> Expects the feed Diplexer/OMT ahead of active stages; warns on high feed loss (&gt;1.5 dB), large polarization mismatch (&gt;15°), or low Tx/Rx isolation (&lt;40 dB).</li>
              <li><strong>Scope:</strong> Focused strictly on communication receiver chains; transmitter HPA nonlinear models (TWTA/SSPA, Saleh/Rapp, IBO/OBO) are out of scope.</li>
            </ul>
            """
        )


class AboutDialog(QDialog):
    """Academic & software release information dialog for KelvinRF."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Top branding header
        top_row = QHBoxLayout()
        top_row.setSpacing(14)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(64, 64)
        icon_path = get_asset_path("icon.svg")
        if icon_path.exists():
            icon_lbl.setPixmap(QIcon(str(icon_path)).pixmap(64, 64))
        top_row.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_lbl = QLabel(APP_NAME)
        name_lbl.setStyleSheet("font-size: 20px; font-weight: 700;")
        ver_lbl = QLabel(f"v{APP_VERSION}")
        ver_lbl.setStyleSheet(
            f"background-color: {COLORS['accent_badge_bg']}; "
            f"color: {COLORS['accent_badge_fg']}; "
            f"border: 1px solid {COLORS['accent']}; "
            "border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
        )
        name_row.addWidget(name_lbl)
        name_row.addWidget(ver_lbl)
        name_row.addStretch(1)

        sub_lbl = QLabel("RF Satellite Receiver Noise & Link Margin Workbench")
        sub_lbl.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 13px;")

        title_col.addLayout(name_row)
        title_col.addWidget(sub_lbl)
        top_row.addLayout(title_col, 1)
        root.addLayout(top_row)

        desc_lbl = QLabel(
            "Interactive cascode satellite receiver simulator supporting Single & Dual "
            "Downconversion chains, real-time Friis noise analysis, G/T, ΔSNR with/without LNA, "
            "RF placement diagnostics, embedded Matplotlib analytics, and inverse LNA sizing."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px;")
        root.addWidget(desc_lbl)

        # Academic & licensing card
        info_card = QFrame()
        info_card.setObjectName("elevatedCard")
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.setSpacing(5)

        creators_text = " &amp; ".join(APP_CREATORS)
        meta_lbl = QLabel(
            "<div style='line-height: 1.45;'>"
            f"<b>Creators:</b> {creators_text}<br>"
            f"<b>University:</b> {APP_UNIVERSITY}<br>"
            f"<b>Laboratory:</b> {APP_LAB}<br>"
            f"<b>License:</b> MIT License<br>"
            f"<b>Repository:</b> <a href='{APP_REPO_URL}' style='color:{COLORS['accent']};'>{APP_REPO_URL}</a>"
            "</div>"
        )
        meta_lbl.setOpenExternalLinks(True)
        meta_lbl.setTextFormat(Qt.TextFormat.RichText)
        meta_lbl.setWordWrap(True)
        info_layout.addWidget(meta_lbl)
        root.addWidget(info_card)

        # Runtime versions
        env_lbl = QLabel(
            f"Runtime: Python {platform.python_version()} · PySide6 {PySide6.__version__} · "
            f"NumPy {np.__version__} · Matplotlib {matplotlib.__version__}"
        )
        env_lbl.setObjectName("monoTelemetry")
        env_lbl.setWordWrap(True)
        env_lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 11px;")
        root.addWidget(env_lbl)

        # Buttons
        btn_row = QHBoxLayout()
        self.formula_btn = QPushButton("Formula Reference...")
        self.formula_btn.clicked.connect(self._open_formula_reference)
        btn_row.addWidget(self.formula_btn)
        btn_row.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("primaryButton")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

    def _open_formula_reference(self) -> None:
        dlg = FormulaReferenceDialog(self)
        dlg.exec()


class CircuitMathDialog(QDialog):
    """Live LaTeX step-by-step mathematical derivations for the active circuit."""

    def __init__(
        self,
        topology: Optional[ReceiverTopology],
        analysis: Optional[ChainAnalysisResult],
        report: Optional[ValidationReport] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} — Active Circuit Math (LaTeX)")
        self.setMinimumSize(780, 560)
        self.resize(880, 680)

        self.derivation: Optional[CircuitDerivation] = None
        self.last_copied_latex: str = ""
        if topology is not None and analysis is not None:
            try:
                self.derivation = build_circuit_derivation(topology, analysis)
            except ValueError:
                self.derivation = None

        self._build_ui(topology, analysis, report)

    def _build_ui(
        self,
        topology: Optional[ReceiverTopology],
        analysis: Optional[ChainAnalysisResult],
        report: Optional[ValidationReport],
    ) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        head_row = QHBoxLayout()
        head_row.setSpacing(10)
        header = QLabel("ACTIVE CIRCUIT MATHEMATICAL DERIVATIONS (LATEX)")
        header.setObjectName("sectionHeader")
        head_row.addWidget(header)
        head_row.addStretch(1)

        if self.derivation is not None:
            meta_txt = f"{self.derivation.topology_name} · {self.derivation.architecture_type}"
            pill_color = COLORS["accent"]
        elif topology is not None and topology.blocks:
            meta_txt = f"{topology.name} · Simulation Blocked"
            pill_color = COLORS["error"]
        else:
            meta_txt = "No Active Circuit"
            pill_color = COLORS["text_muted"]

        meta_pill = QLabel(meta_txt)
        meta_pill.setStyleSheet(
            f"background-color: {COLORS['bg_surface']}; color: {pill_color}; "
            f"border: 1px solid {pill_color}; border-radius: 10px; "
            "padding: 2px 10px; font-size: 11px; font-weight: 600;"
        )
        head_row.addWidget(meta_pill)
        root.addLayout(head_row)

        self.browser = QTextBrowser(self)
        self.browser.setOpenExternalLinks(True)
        self.browser.setHtml(self._render_body_html(report))
        root.addWidget(self.browser, 1)

        btn_row = QHBoxLayout()
        self.copy_latex_btn = QPushButton("Copy LaTeX")
        self.copy_latex_btn.setToolTip(
            "Copy the full LaTeX derivation document to the clipboard"
        )
        self.copy_latex_btn.setEnabled(self.derivation is not None)
        self.copy_latex_btn.clicked.connect(self._copy_latex)
        btn_row.addWidget(self.copy_latex_btn)

        self.formula_ref_btn = QPushButton("Formula Reference...")
        self.formula_ref_btn.setToolTip("Open the general RF Noise & Link Margin Formula Sheet")
        self.formula_ref_btn.clicked.connect(self._open_formula_reference)
        btn_row.addWidget(self.formula_ref_btn)

        btn_row.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("primaryButton")
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

    def _render_body_html(self, report: Optional[ValidationReport]) -> str:
        if self.derivation is None:
            blocking = [i for i in (report.errors if report else []) if i.blocks_simulation]
            if blocking:
                items = "".join(
                    f"<li><strong>{html.escape(err.title)}:</strong> "
                    f"{html.escape(err.suggestion or err.message)}</li>"
                    for err in blocking
                )
                details = f"<ul>{items}</ul>"
            else:
                details = (
                    "<p>Add an <strong>Rx Antenna</strong> and receiver stages to the canvas "
                    "to compute live Friis, noise temperature, SNR, and G/T derivations.</p>"
                )
            return _browser_html(
                f"""
                <div class="warn-card">
                  <div class="step-title">No Active Circuit Calculation Available</div>
                  <div class="note">
                    Resolve blocking topology or parameter issues (see the <strong>Diagnostics</strong>
                    tab) to view live step-by-step LaTeX derivations for your receiver chain.
                  </div>
                  {details}
                </div>
                """
            )

        parts: list[str] = []
        for sec in self.derivation.sections:
            parts.append(f"<h3>{html.escape(sec.title)}</h3>")
            if sec.summary:
                parts.append(f"<div class='sec-summary'>{html.escape(sec.summary)}</div>")
            for step in sec.steps:
                eq_blocks = "".join(
                    latex_img_html(
                        expr,
                        fontsize=11.0,
                        color=COLORS["math_ink"],
                        dpi=192,
                        alt=alt,
                        block=True,
                    )
                    for expr, alt in step.equations
                )
                sub_html = (
                    f"<div class='step-title'>{html.escape(step.subtitle)}</div>"
                    if step.subtitle
                    else ""
                )
                exp_html = (
                    f"<div class='note'>{html.escape(step.explanation)}</div>"
                    if step.explanation
                    else ""
                )
                parts.append(f"<div class='eq-card'>{sub_html}{eq_blocks}{exp_html}</div>")
        return _browser_html("\n".join(parts))

    def _copy_latex(self) -> None:
        if self.derivation is None:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.derivation.raw_latex)
        self.last_copied_latex = self.derivation.raw_latex
        self.copy_latex_btn.setText("Copied LaTeX!")
        QTimer.singleShot(2000, self._restore_copy_btn_label)

    def _restore_copy_btn_label(self) -> None:
        self.copy_latex_btn.setText("Copy LaTeX")

    def _open_formula_reference(self) -> None:
        dlg = FormulaReferenceDialog(self)
        dlg.exec()
