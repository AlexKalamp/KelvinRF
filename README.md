<img src="src/assets/icon.svg" width="64" height="64" alt="KelvinRF">

# KelvinRF — RF Receiver Noise, Linearity & Satellite Link Margin Workbench

[![Version](https://img.shields.io/badge/version-v1.1.6-0EA5E9)](https://github.com/AlexKalamp/KelvinRF/releases)
[![CI & Release](https://github.com/AlexKalamp/KelvinRF/actions/workflows/ci-release.yml/badge.svg)](https://github.com/AlexKalamp/KelvinRF/actions/workflows/ci-release.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)](https://www.python.org/)
[![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20%7C%20Linux-10B981)](https://github.com/AlexKalamp/KelvinRF/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-A78BFA)](LICENSE)

[Screenshots](#screenshots) · [Features](#key-features) · [Installation & Releases](#installation-releases--packaging) · [Python Engine API](#reusable-python-engine-api-srcengine) · [Shortcuts](#keyboard-shortcuts--canvas-controls) · [Math Reference](#mathematical-conventions--references) · [Citation](#license--citation)

A cross-platform (**macOS**, **Windows**, & **Linux**) desktop RF workbench and reusable pure-Python scientific engine for modeling **cascode satellite receiver topologies**, computing electronic/thermal noise, **cascaded nonlinearity** ($`\mathrm{IIP}_3`$, $`P_{1\mathrm{dB}}`$, $`\mathrm{MDS}`$, $`\mathrm{SFDR}`$), and **downlink link margins** ($`\mathrm{FSPL}`$, $`C/N_0`$, $`E_b/N_0`$, $`\mathrm{MODCOD}`$), diagnosing RF design flaws, exporting publication-ready lab reports, and solving worked theory & inverse LNA sizing problems in real time.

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
  - Live compatible-port highlighting, non-invasive wiring rejection tips, wire error/warning highlighting, automatic inline wire splitting when dropping blocks onto wires, auto-LO connection, stage reordering, per-block bypass toggling, duplication (`Ctrl/Cmd+D`), zoom/pan, and auto-layout.
  - Full snapshot **Undo / Redo** (`Ctrl/Cmd+Z`, `Ctrl/Cmd+Y` / `Ctrl/Cmd+Shift+Z`) with parameter-edit coalescing and an **unsaved-changes confirmation guard** when closing or switching projects.
- **Pure-Python Friis, Linearity & Downlink Engine (`src/engine/`):**
  - Zero-GUI scientific core reusable directly in headless Python scripts and automated test benches.
  - Real-time calculation of $`\mathrm{NF} \leftrightarrow T_e`$, $`T_{\mathrm{comp}}`$, $`F_{\mathrm{comp}}`$ / $`\mathrm{NF}_{\mathrm{comp}}`$, $`T_{\mathrm{sys}}`$, $`G/T`$, $`N_0`$, total noise power $`N`$, $`\mathrm{SNR}_{\mathrm{in}}`$ / $`\mathrm{SNR}_{\mathrm{out}}`$, chain $`\Delta\mathrm{SNR}`$, net gain $`G/L`$, effective BPF bandwidth $`B_{\mathrm{eff}}`$, and polarization mismatch loss $`L_{\mathrm{pol}}`$.
  - **Cascaded linearity:** $`\mathrm{IIP}_3`$, $`\mathrm{OIP}_3`$, $`P_{1\mathrm{dB,in}}`$, $`P_{1\mathrm{dB,out}}`$, $`\mathrm{MDS}`$, $`\mathrm{SFDR}`$, 1-dB compression margin, and limiting nonlinear stage identification.
  - **Downlink link budget:** $`\mathrm{EIRP}`$, $`\mathrm{FSPL}`$, atmospheric/rain/misc attenuation, $`C/N_0`$, $`E_b/N_0`$, and `MODCOD` margin closure—plus With-LNA/LNB vs. Without comparison ($`\Delta\mathrm{SNR}`$, $`\Delta T_{\mathrm{sys}}`$, $`\Delta\mathrm{NF}`$, $`\Delta(G/T)`$) and live step-by-step LaTeX derivations (`build_circuit_derivation`).
  - Analytical benchmarks verified in [`docs/verification_benchmarks.md`](docs/verification_benchmarks.md).
- **Topology & Sanity Diagnostics with Pinpoint Guidance:**
  - Real-time detection of bypassed Rx Antennas (`ANTENNA_BYPASSED`), split signal chains (`SPLIT_SIGNAL_CHAIN`), misplaced LNAs/LNBs (after IF Amp, Mixer, or lossy cable), LNA/LNB input overdrive (`Pin,max`), cascaded compression overdrive (`CHAIN_COMPRESSION_OVERDRIVE`), $`P_{1\mathrm{dB}} > \mathrm{IIP}_3`$ warnings, negative downlink margins (`NEGATIVE_LINK_MARGIN`), BPF/image-frequency/aliasing checks ($`0 < f_{\mathrm{IF}} < B_{\mathrm{eff}}/2`$), narrow RF fractional bandwidth ($`B/f_c < 1\%`$), Diplexer/OMT checks, and LO wiring errors.
  - Pinpoints **Location** & computed **Suggested Fix**, highlights faulty blocks/wires with multi-item **Locate on Canvas**, and surfaces a dismissible **Canvas Guidance Bar**.
- **Live LaTeX Circuit Math, Formula Reference & Localization:**
  - **`Active Circuit Math (LaTeX)` (`Ctrl/Cmd+Shift+M`)** renders live derivations with one-click **`Copy LaTeX`**.
  - Offline HiDPI STIX LaTeX rendering across `Active Circuit Math`, the 3-tab **`Formula Reference` (`F2`)**, `Theory Scenarios`, exported lab reports, and 45+ hover glossary tooltips.
  - Persistent Dark/Light Mode (`Settings → Light Mode`, `Cmd/Ctrl+Shift+T`) and live **English / Ελληνικά** switching (`Settings → Language`).
- **Parameter Inspector & Live KPI Dashboard:**
  - Bidirectional $`\mathrm{NF\ (dB)} \leftrightarrow T_e\text{ (K)}`$ editing, `dBW`/`dBm`/`W` and `GHz`/`MHz`/`kHz`/`Hz` unit selectors, toggleable **Downlink Link Budget** card on `Rx Antenna` (`GEO`/`MEO`/`LEO` range presets, DVB-S2/CCSDS `MODCOD`), optional $`\mathrm{IIP}_3`$ / $`P_{1\mathrm{dB,in}}`$ inputs, Sky/Ground/Rain $`T_A`$ helper, BPF $`B_{\mathrm{eff}}`$ controls, Diplexer/OMT AR $`\to`$ XPD helper, 4×2 KPI cards, LNA comparison / Cascaded Linearity / Link Margin cards, and 15-column interactive stage table.
- **Embedded Matplotlib Analytics (`Charts` tab — 7 interactive views):**
  - Noise contribution & cumulative $`T_{\mathrm{comp}}/T_{\mathrm{sys}}`$ cascade, SNR & Signal/Noise progression, LNA/LNB Gain Sweep (with hypothetical-LNA mode), With-LNA vs. Without-LNA comparison, **Noise vs. Linearity Trade-off ($`T_{\mathrm{sys}}`$ vs. $`\mathrm{IIP}_3`$ & $`\mathrm{SFDR}`$)**, **Rain-Fade Sweep ($`T_{A,\mathrm{eff}}`$, $`G/T`$, $`\mathrm{SNR}_{\mathrm{out}}`$, Margin)**, and **RF / Image / LO / IF Frequency Plan & BPF Mask**.
- **Interactive Theory Scenarios & Inverse Solvers (`Theory Scenarios` tab):**
  1. Cascaded Amplifier Stages ($`T_{\mathrm{comp}}`$ and inverse Stage-1 gain $`G_1`$ sizing).
  2. Preamplifier (LNA) vs. Lossy Transmission Line 3-way comparison.
  3. $`\mathrm{SNR}_{\mathrm{out}}`$ & Inverse LNA Gain Sizing (with physical feasibility ceiling check) and one-click canvas loading.
- **14 Built-in Presets & Publication-Grade Exports:**
  - Single & Dual Downconversion, Ku-Band VSAT/DTH (OMT + LNB + IFL), Ku-Band GEO Downlink + Linearity (`geo_ku_link_margin`), Textbook Problem 8.1 & Fig. 8.18 Superhet, Lecture Slides 75–76, Worked Problems 1–3, and Faulty LNA Demo.
  - Export **JSON**, **CSV**, high-DPI **PNG** charts, **PNG & Vector SVG** schematics, and self-contained **HTML / 300 DPI vector A4 PDF Lab Reports (light-paper print layout)**.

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
│   ├── __init__.py               # App metadata (v1.1.6) & wheel/frozen asset resolver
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
│       ├── __init__.py           # Qt plugin resolver & raster SVG icon helper
│       ├── theme.py              # Dark/Light theme, Qt stylesheet & OS fonts
│       ├── history.py            # Snapshot Undo/Redo stack & clean-state tracking
│       ├── math_render.py        # Offline Matplotlib STIX LaTeX-to-HiDPI-PNG renderer
│       ├── glossary.py           # Educational RF glossary & LaTeX hover tooltip cards
│       ├── dialogs.py            # Active Circuit Math, Formula Reference & About dialogs
│       ├── pdf_report.py         # 300 DPI vector A4 PDF lab report renderer
│       ├── canvas/               # QGraphicsScene/View schematic editor, PNG/SVG export
│       ├── panels/               # Palette, Inspector, Metrics, Diagnostics, Charts, Scenarios
│       └── main_window.py        # Main workbench, menus, toolbar, shortcuts & exports
└── tests/                        # Comprehensive unit & offscreen PySide6 GUI test suite
```

---

## Installation, Releases & Packaging

### Option A — Prebuilt Desktop Installers & Portable Releases (macOS, Windows & Linux)

Download ready-to-run installers or portable archives (plus `SHA256SUMS.txt` checksums) from [GitHub Releases](https://github.com/AlexKalamp/KelvinRF/releases) — built automatically via [`.github/workflows/ci-release.yml`](.github/workflows/ci-release.yml) for both **versioned releases (`v*`)** and the rolling **`latest` pre-release** (updated on every `main` push):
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

#### macOS / Linux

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

Works from either a cloned repository or an extracted GitHub **Download ZIP** source archive (no `git` required; **Python 3.10+** required). Icons (`.ico` / `.icns`) are generated automatically from `src/assets/icon.svg` during the build.

#### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python3 packaging/build.py --check-only   # Preflight validation
python3 packaging/build.py                # Builds dist/KelvinRF.app (macOS) or dist/KelvinRF/KelvinRF (Linux)
```

#### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python packaging/build.py --check-only    # Preflight validation
python packaging/build.py                 # Builds dist/KelvinRF/KelvinRF.exe
```

> **Note:** PyInstaller builds **native binaries for the host OS only** (no cross-compilation — build `.exe` on Windows, `.app` on macOS, and the Linux binary on Linux). To also produce a Windows Setup wizard, run Inno Setup 6 on `packaging/installer.iss`.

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

`src/engine/` contains zero GUI or Matplotlib imports and can be imported directly into Python scripts, grading pipelines, or automated link-budget studies:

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
    get_preset,
    solve_lna_gain_sizing,
    sweep_rain_fade,
    export_analysis_csv,
    export_lab_report_html,
)

# 1. Assemble and evaluate a custom cascode receiver chain
topo = ReceiverTopology(name="Ku-Band Front End")
topo.add_block(RxAntennaBlock(id="ant", name="Rx Antenna", noise_temp_k=50.0, gain_dbi=40.0, signal_power_dbw=-120.0, rf_freq_hz=12e9, bandwidth_hz=36e6))
topo.add_block(LNABlock(id="lna", name="LNA", gain_db=25.0, noise_figure_db=0.8, iip3_dbm=0.0, p1db_in_dbm=-10.0))
topo.add_block(CableBlock(id="cab", name="Feeder Cable", loss_db=1.5, physical_temp_k=290.0))
topo.add_block(IFAmplifierBlock(id="if1", name="IF Amplifier", gain_db=30.0, noise_figure_db=6.0, iip3_dbm=15.0))
topo.connect("ant", "lna")
topo.connect("lna", "cab")
topo.connect("cab", "if1")

report = validate_topology(topo)
result = analyze_topology(topo)
print(f"Valid={report.is_valid}, T_sys={result.t_sys_k:.2f} K, NF_comp={result.nf_comp_db:.2f} dB, IIP3={result.linearity.iip3_dbm:.2f} dBm, SFDR={result.linearity.sfdr_db:.2f} dB")

# 2. Evaluate GEO Ku-band link budget & rain-fade sweep
geo = get_preset("geo_ku_link_margin")
geo_res = analyze_topology(geo)
print(f"FSPL={geo_res.link_budget.fspl_db:.2f} dB, Eb/N0={geo_res.link_budget.eb_n0_db:.2f} dB, Margin={geo_res.link_budget.link_margin_db:+.2f} dB")
fade_curve = sweep_rain_fade(geo)

# 3. Solve an inverse LNA gain sizing problem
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

# 4. Export CSV metrics and standalone HTML lab report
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

- **Physical constants:** Boltzmann's constant $`k_B = 1.380649 \times 10^{-23}\ \mathrm{J/K}`$ ($`-228.60\ \mathrm{dBW/Hz/K}`$), IEEE reference temperature $`T_0 = 290.0\ \mathrm{K}`$.
- **Active stage noise figure & equivalent temperature:**

$$
F = 1 + \frac{T_e}{T_0}, \qquad \mathrm{NF} = 10\log_{10}(F) \quad [\mathrm{dB}]
$$

- **Passive lossy line / BPF / Diplexer-OMT & polarization mismatch:**

$$
L = 10^{L_{\mathrm{dB}}/10}, \qquad T_e = (L - 1)\,T_{\mathrm{phys}}, \qquad F = 1 + (L - 1)\frac{T_{\mathrm{phys}}}{T_0}, \qquad L_{\mathrm{pol}} = -20\log_{10}(\cos\psi_p)
$$

- **Friis cascaded noise & figure of merit:**

$$
T_{\mathrm{comp}} = \sum_{k=1}^{N} \frac{T_{e,k}}{\prod_{i=1}^{k-1} G_i}, \qquad T_{\mathrm{sys}} = T_{A,\mathrm{eff}} + T_{\mathrm{comp}}, \qquad \frac{G}{T} = G_{\mathrm{rx,eff}} - 10\log_{10}(T_{\mathrm{sys}}) \quad [\mathrm{dB/K}]
$$

- **Cascaded linearity & spurious-free dynamic range:**

$$
\frac{1}{\mathrm{IIP}_{3,\mathrm{cas}}} = \sum_{k} \frac{G_{\mathrm{prev},k}}{\mathrm{IIP}_{3,k}}, \qquad \mathrm{MDS} = 10\log_{10}(k_B\,T_{\mathrm{sys}}\,B_{\mathrm{eff}}) + 30 \quad [\mathrm{dBm}], \qquad \mathrm{SFDR} = \frac{2}{3}\left(\mathrm{IIP}_{3,\mathrm{cas}} - \mathrm{MDS}\right)
$$

- **Satellite downlink path loss & digital link margin:**

$$
\mathrm{FSPL} = 20\log_{10}\!\left(\frac{4\pi d f}{c}\right), \qquad \frac{E_b}{N_0} = \frac{C}{N_0} - 10\log_{10}(R_b), \qquad M_{\mathrm{link}} = \frac{E_b}{N_0} - \left(\frac{E_b}{N_0}\right)_{\mathrm{req}}
$$

---

## License & Citation

Released under the **MIT License** — see [LICENSE](LICENSE) for full terms.

If you use **KelvinRF** in university coursework, laboratory assignments, or publications, please cite it using [`CITATION.cff`](CITATION.cff) or as:

```bibtex
@software{kalampoukas2026kelvinrf,
  author  = {Kalampoukas, Alex and Nikolaou, Ioannis Arsenios},
  title   = {KelvinRF: RF Receiver Noise, Linearity \& Satellite Link Margin Workbench},
  version = {1.1.6},
  year    = {2026},
  url     = {https://github.com/AlexKalamp/KelvinRF}
}
```
