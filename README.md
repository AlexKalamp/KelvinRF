<img src="src/assets/icon.svg" width="64" height="64" alt="KelvinRF">

# KelvinRF — RF Receiver Noise & Link Margin Workbench

[![Version](https://img.shields.io/badge/version-v1.1.2-0EA5E9)](https://github.com/AlexKalamp/KelvinRF/releases)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)](https://www.python.org/)
[![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20%7C%20Linux-10B981)](https://github.com/AlexKalamp/KelvinRF/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-A78BFA)](LICENSE)

A cross-platform (**macOS**, **Windows**, & **Linux**) desktop RF workbench and reusable pure-Python scientific engine for modeling **cascode satellite receiver topologies**, computing electronic/thermal noise, **cascaded nonlinearity ($\text{IIP}_3$, $P_{1\mathrm{dB}}$, $\text{MDS}$, $\text{SFDR}$)**, and **downlink link margins ($\text{FSPL}$, $C/N_0$, $E_b/N_0$, $\text{MODCOD}$)**, diagnosing RF design flaws, exporting publication-ready lab reports, and solving worked theory & inverse LNA sizing problems in real time.

> **Scope note:** KelvinRF focuses strictly on the **receiver chain** (Single Downconversion and Dual Downconversion architectures, with or without a front-end LNA). Transmitter High-Power Amplifier (HPA / TWTA / SSPA, Saleh/Rapp, IBO/OBO) models are intentionally out of scope.

---

## Screenshots

| Workbench & Live KPI Dashboard | Embedded Matplotlib Analytics |
| :---: | :---: |
| ![Workbench Overview](docs/screenshots/workbench_overview.png) | ![Charts Analytics](docs/screenshots/charts_analytics.png) |

| Real-Time RF Diagnostics | Theory Scenarios & Inverse Solvers |
| :---: | :---: |
| ![Diagnostics Faulty LNA](docs/screenshots/diagnostics_faulty_lna.png) | ![Theory Scenarios](docs/screenshots/theory_scenarios.png) |

| Ku-Band Downlink Margin, Rain-Fade Sweep & Cascaded Linearity |
| :---: |
| ![Downlink Link Budget & Linearity](docs/screenshots/link_budget_linearity.png) |

---

## Key Features

- **Interactive Drag-and-Drop Cascode Canvas (`PySide6`):**
  - Snap-to-grid schematic editor supporting `Rx Antenna`, `Diplexer / OMT`, `LNA`, `LNB`, `Band-Pass Filter`, `Cable / Lossy Line`, `Mixer`, `Local Oscillator (LO)`, and `IF Amplifier`.
  - Drag-and-drop block placement, live compatible-port highlighting & non-invasive wiring rejection tips (e.g., explaining internal LNB LO vs. Mixer LO ports), wire error/warning highlighting, automatic inline wire splitting when dropping blocks onto wires, auto-LO connection, stage reordering, per-block bypass toggling, block duplication (`Ctrl/Cmd+D`), zoom/pan, and auto-layout.
  - Full snapshot **Undo / Redo** (`Ctrl/Cmd+Z`, `Ctrl/Cmd+Y` / `Ctrl/Cmd+Shift+Z`) with parameter-edit coalescing and an **unsaved-changes confirmation guard** when closing or switching projects.
- **Pure-Python Friis, Linearity & Downlink Engine (`src/engine/`):**
  - Zero-GUI scientific core reusable directly in headless Python scripts and automated test benches.
  - Real-time calculation of $\text{NF} \leftrightarrow T_e$, Composite Noise Temperature ($T_{\text{comp}}$), Composite Noise Factor ($F_{\text{comp}}$ / $\text{NF}_{\text{comp}}$), System Noise Temperature ($T_{\text{sys}}$), Figure of Merit ($G/T$), Noise Spectral Density ($N_0$), Total Noise Power ($N$), $\text{SNR}_{\text{in}}$ / $\text{SNR}_{\text{out}}$, Chain $\Delta\text{SNR}$, Net Chain Gain ($G/L$), effective BPF noise bandwidth ($B_{\text{eff}}$), polarization mismatch loss ($L_{\text{pol}}$), **cascaded linearity ($\text{IIP}_3$, $\text{OIP}_3$, $P_{1\mathrm{dB,in}}$, $P_{1\mathrm{dB,out}}$, $\text{MDS}$, $\text{SFDR}$, 1-dB compression margin, limiting nonlinear stage)**, and **downlink link budget ($\text{EIRP}$, $\text{FSPL}$, atmospheric/rain/misc attenuation, $C/N_0$, $E_b/N_0$, $\text{MODCOD}$ margin closure)**—plus live step-by-step LaTeX derivation generation (`build_circuit_derivation`).
  - Automatic With-LNA/LNB vs. Without comparison ($\Delta\text{SNR}$, $\Delta T_{\text{sys}}$, $\Delta\text{NF}$, $\Delta(G/T)$).
  - Analytical benchmarks & validation tables documented in [`docs/verification_benchmarks.md`](docs/verification_benchmarks.md).
- **Topology & Sanity Diagnostics with Pinpoint Guidance:**
  - Real-time detection of bypassed Rx Antennas (`ANTENNA_BYPASSED`), broken/split signal chains (`SPLIT_SIGNAL_CHAIN`), misplaced LNAs/LNBs (after an IF Amplifier, Mixer, or lossy feed line), LNA/LNB input saturation/overdrive risk (`Pin,max`), **cascaded compression overdrive (`CHAIN_COMPRESSION_OVERDRIVE`), $P_{1\mathrm{dB}} > \text{IIP}_3$ rating warnings, negative downlink margins (`NEGATIVE_LINK_MARGIN`)**, IF amplifiers placed before Mixers/LNBs, BPF passband mismatches, pre-Mixer image-frequency pass-through, narrow fractional RF bandwidths ($B/f_c < 1\%$), IF aliasing/foldover risk ($0 < f_{\text{IF}} < B_{\text{eff}}/2$), multiple active LNAs, Diplexer/OMT high insertion loss / polarization mismatch / low isolation, missing/multiple LOs, disconnected paths, branching/cycles, and non-physical parameters.
  - Pinpoints exact **Location**, explains why and gives a concrete **Suggested Fix** (with computed RF values, letting students apply corrections themselves), highlights faulty blocks and wires on the canvas with multi-item **Locate on Canvas**, and provides a clickable toolbar status badge plus a slim, dismissible non-invasive **Canvas Guidance Bar**.
- **Live LaTeX Circuit Math, Formula Reference & Educational Glossary:**
  - Top-level **`Math`** menu and 1-click toolbar **`Math`** button open **`Active Circuit Math (LaTeX)` (`Ctrl/Cmd+Shift+M`)**, displaying every step-by-step calculation, numerical substitution, result, and explanation for the active circuit, with a **`Copy LaTeX`** button for Overleaf and lab write-ups.
  - Offline HiDPI STIX LaTeX equation rendering across `Active Circuit Math`, the 3-tab **`Formula Reference` (`F2`, under `Math`)**, `Theory Scenarios` step derivations, exported lab reports, and 45+ educational **hover glossary tooltips** across Inspector inputs, KPI cards, stage-table headers, and Scenario controls (plus `Settings → Light Mode` (`Cmd/Ctrl+Shift+T`) with persistent preference—Dark Mode by default—`Settings → Language → English / Ελληνικά (Greek)` for live instant language switching persisted between sessions with English default, and `Settings → About KelvinRF` for creator, lab, license, and runtime details).
- **Parameter Inspector & Live KPI Dashboard:**
  - Bidirectional $\text{NF (dB)} \leftrightarrow T_e\text{ (K)}$ editing, multi-unit support (`dBW`/`dBm`/`W` and `GHz`/`MHz`/`kHz`/`Hz`), **toggleable Downlink Link Budget card on `Rx Antenna` (`GEO`/`MEO`/`LEO` orbit range presets, $\text{EIRP}$, $\text{FSPL}$, rain fade, bit rate $R_b$, DVB-S2/CCSDS `MODCOD` selector)**, **optional $\text{IIP}_3$ / $P_{1\mathrm{dB,in}}$ linearity inputs on active stages**, Sky/Ground/Rain $T_A$ calculator, BPF passband & $B_{\text{eff}}$ controls, Diplexer/OMT polarization mismatch & AR $\to$ XPD helper, integrated LNB quick LO presets (`9.75`/`10.6`/`5.15 GHz`), 4×2 KPI cards, LNA/LNB comparison card, **Cascaded Linearity & Downlink Link Margin cards**, and 15-column interactive stage breakdown table.
- **Embedded Matplotlib Analytics (`Charts` tab — 7 interactive views):**
  - Per-stage Friis noise contribution & cumulative $T_{\text{comp}}/T_{\text{sys}}$ cascade.
  - SNR & Signal/Noise power progression.
  - Non-mutating LNA/LNB Gain Sweep (auto-scaled range) with hypothetical-LNA mode when no LNA/LNB is in the chain.
  - With-LNA vs. Without-LNA comparative bar charts.
  - **Noise vs. Linearity Trade-off ($T_{\text{sys}}$ vs. cascaded $\text{IIP}_3$ and $\text{SFDR}$ peak across LNA gain).**
  - **Rain-Fade Degradation Sweep ($T_{A,\text{eff}}$, $G/T$, $\text{SNR}_{\text{out}}$, and $E_b/N_0$ Link Margin across $A_{\text{rain}}$).**
  - **RF / Image / LO / IF Frequency Plan & BPF Passband Mask diagram.**
- **Interactive Theory Scenarios & Inverse Solvers (`Theory Scenarios` tab):**
  1. Cascaded Amplifier Stages ($T_{\text{comp}}$ and inverse Stage-1 gain $G_1$ sizing).
  2. Preamplifier (LNA) vs. Lossy Transmission Line 3-way comparison.
  3. $\text{SNR}_{\text{out}}$ & Inverse LNA Gain Sizing (with physical feasibility ceiling check) and one-click canvas loading.
- **14 Built-in Presets & Publication-Grade Exports:**
  - Single & Dual Downconversion presets (with/without LNA), Ku-Band VSAT/DTH (OMT + LNB + IFL), **Ku-Band GEO Downlink + Linearity (`geo_ku_link_margin`)**, Textbook Problem 8.1, Textbook Fig. 8.18 Superhet (RF & IF BPFs), Lecture Slides 75–76, Worked Problems 1–3, and the Faulty LNA Diagnostics Demo.
  - Schema-versioned **JSON** project Save/Open, structured **CSV** breakdown export, **high-DPI PNG** chart export, **PNG & Vector SVG** schematic export, and self-contained **HTML / multi-page A4 PDF Lab Report** export (embedding schematic, KPIs, linearity & link-budget tables, stage table, diagnostics with `Location` & `Suggested fix`, dynamic charts, and offline-rendered LaTeX appendix equations).

---

## Project Architecture

```text
KelvinRF/
├── LICENSE                       # MIT License
├── CITATION.cff                  # Academic citation metadata (CFF 1.2.0)
├── pyproject.toml                # PEP 517/621 Python package (`kelvinrf` CLI)
├── main.py                       # Thin launcher delegating to `src.app:main`
├── requirements.txt              # Runtime dependencies
├── requirements-dev.txt          # Development & PyInstaller build dependencies
├── docs/
│   ├── verification_benchmarks.md # Analytical verification benchmark tables
│   └── screenshots/              # Workbench showcase screenshots
├── packaging/
│   ├── kelvinrf.spec             # PyInstaller spec (macOS .app, Windows .exe, Linux)
│   ├── build.py                  # Cross-platform preflight & bundler CLI
│   ├── generate_icons.py         # Native .ico / .icns / .png generator from SVG
│   ├── installer.iss             # Windows Inno Setup 6 installer script
│   ├── build_deb.py              # Debian / Ubuntu .deb package builder
│   └── generate_screenshots.py   # Offscreen screenshot generator
├── .github/workflows/
│   └── ci-release.yml            # Multi-OS pytest CI, wheels & GitHub Releases
├── src/
│   ├── __init__.py               # App metadata (v1.1.2) & wheel/frozen asset resolver
│   ├── app.py                    # Cross-platform HiDPI PySide6 entry point (`kelvinrf`)
│   ├── assets/icon.svg           # Application vector icon
│   ├── i18n.py                   # Pure-Python EN/EL bilingual localization & block/arch helpers
│   ├── engine/                   # 100% GUI-free scientific calculation core
│   │   ├── constants.py          # Physical constants, FSPL, IIP3/P1dB/SFDR, dB/rain helpers
│   │   ├── models.py             # Receiver block dataclasses & cascode topology graph
│   │   ├── calculator.py         # Friis cascade, linearity, link budget, SNR, G/T, freq tracking
│   │   ├── derivations.py        # Pure-Python step-by-step LaTeX circuit derivation builder
│   │   ├── validator.py          # Structural, parametric, RF placement, linearity & link checks
│   │   ├── scenarios.py          # Course theory, inverse solvers, rain-fade & IIP3 sweeps
│   │   ├── presets.py            # 14 built-in receiver architectures & textbook examples
│   │   ├── serialization.py      # Schema-versioned JSON project I/O & CSV export
│   │   └── report.py             # Pure-Python academic HTML lab report generator
│   └── gui/                      # PySide6 + Matplotlib desktop interface
│       ├── theme.py              # Dark workbench theme, Qt stylesheet & OS fonts
│       ├── history.py            # Snapshot Undo/Redo stack & clean-state tracking
│       ├── math_render.py        # Offline Matplotlib STIX LaTeX-to-HiDPI-PNG renderer
│       ├── glossary.py           # Educational RF glossary & LaTeX hover tooltip cards
│       ├── dialogs.py            # Active Circuit Math, Formula Reference & About dialogs
│       ├── canvas/               # QGraphicsScene/View schematic editor, PNG/SVG export
│       ├── panels/               # Palette, Inspector, Metrics, Diagnostics, Charts, Scenarios
│       └── main_window.py        # Main workbench, menus, toolbar, shortcuts & exports
└── tests/                        # Comprehensive unit & offscreen PySide6 GUI test suite
```

---

## Installation, Releases & Packaging

### Option A — Prebuilt Desktop Installers & Portable Releases (macOS, Windows & Linux)

Download ready-to-run installers or portable archives (plus `SHA256SUMS.txt` checksums) from the [GitHub Releases](https://github.com/AlexKalamp/KelvinRF/releases) page — built automatically via [`.github/workflows/ci-release.yml`](.github/workflows/ci-release.yml) for both **versioned releases (`v*`)** and the rolling **`latest` pre-release** (updated on every `main` push):
- **Windows:** Run `KelvinRF-<version>-Windows-Setup.exe` (wizard installer with Start Menu / optional Desktop shortcut) or extract portable `KelvinRF-<version>-Windows.zip`.
- **macOS:** Open `KelvinRF-<version>-macOS.dmg` and drag `KelvinRF.app` into `Applications` (or extract `KelvinRF-<version>-macOS.zip`).
- **Linux (Debian / Ubuntu):** Install with `sudo apt install ./kelvinrf_<version>_amd64.deb` (creates launcher icon & `kelvinrf` command) or extract portable `KelvinRF-<version>-Linux.tar.gz` and run `./KelvinRF/KelvinRF`.

*(Unsigned open-source binaries may show an OS SmartScreen/Gatekeeper prompt on first launch.)*

### Option B — Install as a Python Package or Run from Source

**Requirements:** Python **3.10+** (tested on Python 3.12).

```bash
pip install .      # Installs runtime dependencies and the `kelvinrf` launcher command
kelvinrf
```

#### macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

#### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

### Option C — Building Standalone Bundles Locally (PyInstaller)

```bash
pip install -r requirements-dev.txt
python packaging/build.py --check-only   # Preflight validation
python packaging/build.py                # Builds dist/KelvinRF.app (macOS) or dist/KelvinRF/KelvinRF.exe (Windows)
```

### Running the Automated Test Suite

macOS / Linux (headless Qt offscreen):

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```

Windows PowerShell:

```powershell
$env:QT_QPA_PLATFORM="offscreen"
pytest -v
```

---

## Reusable Python Engine API (`src/engine/`)

`src/engine/` contains zero GUI or Matplotlib imports and can be imported directly into lab notebooks, grading scripts, or automated link-budget pipelines:

```python
from pathlib import Path
from src.engine import (
    RxAntennaBlock,
    LNABlock,
    CableBlock,
    IFAmplifierBlock,
    ReceiverTopology,
    analyze_topology,
    validate_topology,
    solve_lna_gain_sizing,
    export_analysis_csv,
    export_lab_report_html,
)

# 1. Assemble and evaluate a custom cascode receiver chain
topo = ReceiverTopology(name="Ku-Band Front End")
topo.add_block(RxAntennaBlock(id="ant", name="Rx Antenna", noise_temp_k=50.0, gain_dbi=40.0, signal_power_dbw=-120.0, rf_freq_hz=12e9, bandwidth_hz=36e6))
topo.add_block(LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=0.8))
topo.add_block(CableBlock(id="cab", name="Feeder Cable", loss_db=1.5, physical_temp_k=290.0))
topo.add_block(IFAmplifierBlock(id="if1", name="IF Amplifier", gain_db=30.0, noise_figure_db=6.0))
topo.connect("ant", "lna")
topo.connect("lna", "cab")
topo.connect("cab", "if1")

report = validate_topology(topo)
result = analyze_topology(topo)
print(f"Valid={report.is_valid}, T_sys={result.t_sys_k:.2f} K, NF_comp={result.nf_comp_db:.2f} dB, G/T={result.g_over_t_db_k:.2f} dB/K, SNR_out={result.snr_out_db:.2f} dB")

# 2. Solve an inverse LNA gain sizing problem
sizing = solve_lna_gain_sizing(
    antenna_temp_k=150.0,
    signal_power_w=1.0e-11,
    bandwidth_hz=10.0e6,
    line_loss_db=4.0,
    rx_gain_db=10.0,
    rx_nf_db=16.0,
    lna_nf_db=2.0,
    target_delta_snr_db=5.0,
)
print(f"Required G_LNA = {sizing.required_lna_gain_db:.2f} dB (feasible={sizing.is_feasible})")

# 3. Export CSV metrics and standalone HTML lab report
export_analysis_csv(result, Path("analysis.csv"))
export_lab_report_html(Path("lab_report.html"), topo, result, report)
```

---

## Keyboard Shortcuts & Canvas Controls

| Action | macOS | Windows / Linux |
| :--- | :--- | :--- |
| New Empty Topology | `Cmd+N` | `Ctrl+N` |
| Open Project (`JSON`) | `Cmd+O` | `Ctrl+O` |
| Save / Save Project As (`JSON`) | `Cmd+S` / `Cmd+Shift+S` | `Ctrl+S` / `Ctrl+Shift+S` |
| Undo / Redo | `Cmd+Z` / `Cmd+Y` (`Cmd+Shift+Z`) | `Ctrl+Z` / `Ctrl+Y` (`Ctrl+Shift+Z`) |
| Duplicate Selected Block | `Cmd+D` | `Ctrl+D` |
| Export Metrics & Stages (`CSV`) | `Cmd+Shift+E` | `Ctrl+Shift+E` |
| Export Active Chart (`PNG`) | `Cmd+Shift+P` | `Ctrl+Shift+P` |
| Export Schematic (`PNG` / `SVG`) | `Cmd+Shift+I` | `Ctrl+Shift+I` |
| Export Lab Report (`HTML` / `PDF`) | `Cmd+Shift+R` | `Ctrl+Shift+R` |
| Active Circuit Math (LaTeX) | `Cmd+Shift+M` | `Ctrl+Shift+M` |
| Toggle Light / Dark Mode (`Settings` menu) | `Cmd+Shift+T` | `Ctrl+Shift+T` |
| Switch Language (`English` / `Ελληνικά`, saved) | `Settings → Language` | `Settings → Language` |
| Auto-Layout Chain | `Cmd+L` | `Ctrl+L` |
| Move Selected Stage Earlier / Later | `Option+Left` / `Option+Right` | `Alt+Left` / `Alt+Right` |
| Bypass / Enable Selected Block | `Cmd+B` | `Ctrl+B` |
| Delete Selected Block or Wire (on canvas) | `Del` / `Backspace` | `Del` / `Backspace` |
| Fit View / Zoom In / Zoom Out | `Cmd+0` / `Cmd++` / `Cmd+-` | `Ctrl+0` / `Ctrl++` / `Ctrl+-` |
| Switch Bottom Tabs (`1`–`4`) | `Cmd+1`..`Cmd+4` | `Ctrl+1`..`Ctrl+4` |
| Shortcuts Guide / RF Formula Reference (`Math` menu) | `F1` / `F2` | `F1` / `F2` |
| Pan / Zoom Canvas | `Space + Drag` / `Middle-Click + Drag` / Mouse Wheel | `Space + Drag` / `Middle-Click + Drag` / Mouse Wheel |
| Quit Application | `Cmd+Q` | `Ctrl+Q` |

---

## Mathematical Conventions & References

- Boltzmann's constant: $k_B = 1.380649 \times 10^{-23}\text{ J/K}$ ($-228.60\text{ dBW/Hz/K}$), IEEE standard reference temperature $T_0 = 290.0\text{ K}$.
- Active stage noise figure & equivalent noise temperature: $F = 1 + T_e / T_0$, $\text{NF} = 10\log_{10}(F)$.
- Passive lossy line / BPF / Diplexer-OMT at physical temperature $T_{\text{phys}}$: $L = 10^{L_{\text{dB}}/10}$, $T_e = (L - 1)\,T_{\text{phys}}$, $F = 1 + (L - 1)\,(T_{\text{phys}} / T_0)$; polarization mismatch $L_{\text{pol}} = -20\log_{10}(\cos\psi_p)$.
- Friis cascaded noise: $T_{\text{comp}} = \sum_{k=1}^{N} T_{e,k} / \prod_{i=1}^{k-1} G_i$, $T_{\text{sys}} = T_{A,\text{eff}} + T_{\text{comp}}$, $G/T = G_{\text{rx,eff}} - 10\log_{10}(T_{\text{sys}})$.

---

## License & Citation

Released under the **MIT License** — see [LICENSE](LICENSE) for full terms.

If you use **KelvinRF** in university coursework, laboratory assignments, or publications, please cite it using [`CITATION.cff`](CITATION.cff) or as:

```bibtex
@software{kalampoukas2026kelvinrf,
  author  = {Kalampoukas, Alex and Nikolaou, Ioannis Arsenios},
  title   = {KelvinRF: RF Receiver Noise, Linearity \& Satellite Link Margin Workbench},
  version = {1.1.2},
  year    = {2026},
  url     = {https://github.com/AlexKalamp/KelvinRF}
}
```
