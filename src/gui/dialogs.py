"""Educational Formula Reference and About dialogs for KelvinRF."""

from __future__ import annotations

import platform
from typing import Optional

import matplotlib
import numpy as np
import PySide6
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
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
  .eq {{
    font-family: "{mono}";
    font-size: 12.5px;
    color: #E0F2FE;
    display: block;
    margin: 3px 0;
  }}
  .note {{
    color: {COLORS['text_secondary']};
    font-size: 12px;
    margin-top: 4px;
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
    def _constants_tab_html() -> str:
        return _browser_html(
            """
            <h3>Physical Constants</h3>
            <table>
              <tr><th>Constant</th><th>Symbol</th><th>Value</th></tr>
              <tr><td>Boltzmann's Constant</td><td><code>k_B</code></td><td><code>1.380649 × 10⁻²³ J/K</code> (−228.60 dBW/Hz/K)</td></tr>
              <tr><td>IEEE Reference Temperature</td><td><code>T₀</code></td><td><code>290.0 K</code></td></tr>
              <tr><td>Default Rain Medium Temp</td><td><code>T_m</code></td><td><code>275.0 K</code></td></tr>
            </table>

            <h3>Noise Figure ↔ Noise Factor ↔ Equivalent Temperature</h3>
            <div class="eq-card">
              <span class="eq">F = 10^(NF_dB / 10)  ≥  1</span>
              <span class="eq">NF_dB = 10 · log₁₀(F)  =  10 · log₁₀(1 + T_e / T₀)</span>
              <span class="eq">T_e = (F − 1) · T₀  =  T₀ · (10^(NF_dB / 10) − 1)   [K]</span>
              <div class="note">Reference temperature is standardized at T₀ = 290 K across all active stages.</div>
            </div>

            <h3>Passive Lossy Line / Band-Pass Filter / Diplexer-OMT</h3>
            <div class="eq-card">
              <span class="eq">L = 10^(Loss_dB / 10)  ≥  1,     G = 1 / L  ≤  1</span>
              <span class="eq">T_e,in = (L − 1) · T_phys   [K]</span>
              <span class="eq">T_out = T_phys · (1 − 1 / L)   [K]</span>
              <span class="eq">F = 1 + (L − 1) · (T_phys / T₀)</span>
              <div class="note">Applies to coaxial/waveguide feeders, BPF insertion loss, and OMT Rx port loss. When T_phys = T₀ = 290 K, F = L and NF_dB = Loss_dB.</div>
            </div>

            <h3>Polarization Mismatch Loss &amp; Cross-Polarization Discrimination (XPD)</h3>
            <div class="eq-card">
              <span class="eq">L_pol [dB] = −20 · log₁₀(cos ψ_p)   (0° ≤ ψ_p &lt; 90°)</span>
              <span class="eq">XPD [dB] = 20 · log₁₀((AR + 1) / (AR − 1)),   AR = 10^(AR_dB / 20)</span>
              <div class="note">Polarization mismatch attenuates desired signal power and earth-station G/T without lowering antenna thermal noise temperature.</div>
            </div>

            <h3>Effective Antenna Noise Temperature (Rain Fade &amp; Feed Loss)</h3>
            <div class="eq-card">
              <span class="eq">T_A,clear = T_sky + T_ground</span>
              <span class="eq">T_A,rain = T_A,clear / A + T_m · (1 − 1 / A)   (A = 10^(A_rain,dB / 10))</span>
              <span class="eq">T_A,eff = T_A / L_A + T_phys,A · (1 − 1 / L_A)</span>
              <span class="eq">G_rx,eff [dBi] = G_rx [dBi] − L_A [dB]</span>
            </div>
            """
        )

    @staticmethod
    def _friis_tab_html() -> str:
        return _browser_html(
            """
            <h3>Friis Cascaded Noise Formula</h3>
            <div class="eq-card">
              <span class="eq">T_comp = T_e1 + T_e2 / G₁ + T_e3 / (G₁ · G₂) + … + T_eN / ∏_{i=1}^{N−1} G_i</span>
              <span class="eq">F_comp = F₁ + (F₂ − 1)/G₁ + (F₃ − 1)/(G₁ · G₂) + … = 1 + T_comp / T₀</span>
              <span class="eq">NF_comp [dB] = 10 · log₁₀(F_comp)</span>
              <div class="note">High-gain, low-noise front-end LNA gain G₁ suppresses noise contributions from lossy cables, mixers, and IF amplifiers.</div>
            </div>

            <h3>System Noise Temperature &amp; Figure of Merit (G/T)</h3>
            <div class="eq-card">
              <span class="eq">T_sys = T_A,eff + T_comp   [K]</span>
              <span class="eq">G/T [dB/K] = G_rx,eff [dBi] − 10 · log₁₀(T_sys)</span>
            </div>

            <h3>Noise Power, Spectral Density, SNR &amp; C/N₀</h3>
            <div class="eq-card">
              <span class="eq">N₀,in = k_B · T_A,eff   [W/Hz],     N₀,out = k_B · T_sys · G_tot   [W/Hz]</span>
              <span class="eq">N_in = N₀,in · B   [W],              N_out = N₀,out · B   [W]</span>
              <span class="eq">S_out = S_i · G_tot,                 G_tot [dB] = G/L = ∑ G_k [dB] − L_A</span>
              <span class="eq">SNR_out [dB] = 10 · log₁₀(S_i / (k_B · T_sys · B))</span>
              <span class="eq">ΔSNR_chain [dB] = SNR_out − SNR_in = −10 · log₁₀(1 + T_comp / T_A,eff)</span>
              <span class="eq">C/N₀ [dB-Hz] = S_out [dBW] − N₀,out [dBW/Hz] = SNR_out [dB] + 10 · log₁₀(B)</span>
            </div>

            <h3>Integrated LNB Front-End &amp; Effective Noise Bandwidth</h3>
            <div class="eq-card">
              <span class="eq">T_sys = T_A,eff + T_OMT + T_LNB / G_OMT + T_IFL / (G_OMT · G_LNB) + …</span>
              <span class="eq">B_eff = min(B_ant, B_BPF)   [Hz]</span>
              <div class="note">An integrated LNB combines LNA + Mixer + LO at the antenna feed ahead of long IFL coax runs; constraining Band-Pass Filters narrow B_eff.</div>
            </div>

            <h3>With-LNA vs. Without-LNA Impact</h3>
            <div class="eq-card">
              <span class="eq">ΔSNR_LNA [dB] = SNR_out(with LNA) − SNR_out(without LNA) = 10 · log₁₀(T_sys,noLNA / T_sys,LNA)</span>
            </div>
            """
        )

    @staticmethod
    def _downconv_tab_html() -> str:
        return _browser_html(
            """
            <h3>Frequency Downconversion &amp; Image Frequency</h3>
            <div class="eq-card">
              <span class="eq">Low-Side Injection:    f_out = |f_in − f_LO|,   f_img = |2·f_LO − f_in|</span>
              <span class="eq">High-Side Injection:   f_out = |f_LO − f_in|,   f_img = |2·f_LO − f_in|</span>
              <span class="eq">Sum / Upconversion:    f_out = f_in + f_LO</span>
              <div class="note">Single Downconversion uses 1 active Mixer; Dual Downconversion uses 2 active Mixers (RF → IF1 → IF2).</div>
            </div>

            <h3>Inverse Problem 1 — Stage-1 Gain Sizing for Target Residual Share</h3>
            <div class="eq-card">
              <span class="eq">T_rest = T_e2 + T_e3/G₂ + …</span>
              <span class="eq">Target:  T_rest / G₁ = r · T_e1   ⇒   G₁ = T_rest / (r · T_e1)</span>
            </div>

            <h3>Inverse Problem 2 — LNA Gain Sizing for Target ΔSNR_out</h3>
            <div class="eq-card">
              <span class="eq">T_sys,target = T_sys,noLNA / 10^(ΔSNR_target / 10)</span>
              <span class="eq">T_comp,target = T_sys,target − T_A,eff = T_e,LNA + T_comp,rest / G_LNA</span>
              <span class="eq">Required Gain:  G_LNA = T_comp,rest / (T_sys,target − T_A,eff − T_e,LNA)</span>
              <span class="eq">Physical Feasibility Ceiling:  T_sys,target &gt; T_A,eff + T_e,LNA</span>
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
            f"background-color: #0C4A6E; color: #E0F2FE; border: 1px solid {COLORS['accent']}; "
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
