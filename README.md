<img src="assets/icon.svg" width="64" height="64" alt="Project Satellite">

# Project Satellite — RF Receiver Noise & Link Margin Workbench

A cross-platform (**macOS** & **Windows**) desktop RF workbench written in Python for modeling **cascode satellite receiver topologies**, computing electronic and thermal noise along the receive chain, tracking frequency downconversion, diagnosing design flaws, and solving worked theory & inverse LNA sizing problems in real time.

> **Scope note:** This simulator focuses strictly on the **receiver chain** (Single Downconversion and Dual Downconversion architectures, with or without a front-end LNA). Transmitter High-Power Amplifier (HPA / TWTA / SSPA, Saleh/Rapp, IBO/OBO) models are intentionally out of scope.

---

## Key Features

- **Interactive Drag-and-Drop Cascode Canvas (`PySide6`):**
  - Snap-to-grid schematic canvas supporting `Rx Antenna`, `Cable / Lossy Line`, `LNA`, `Mixer`, `Local Oscillator (LO)`, and `IF Amplifier`.
  - Drag-and-drop block placement, wire drawing between Signal and LO ports, automatic inline wire splitting when dropping blocks onto wires, auto-LO connection, stage reordering, per-block bypass toggling, zoom/pan, and auto-layout.
- **Pure-Python Friis & Link Noise Engine (`src/engine/`):**
  - Real-time calculation of $\text{NF} \leftrightarrow T_e$, Composite Noise Temperature ($T_{\text{comp}}$), Composite Noise Factor ($F_{\text{comp}}$ / $\text{NF}_{\text{comp}}$), System Noise Temperature ($T_{\text{sys}}$), Figure of Merit ($G/T$), Noise Spectral Density ($N_0$), Total Noise Power ($N$), $\text{SNR}_{\text{in}}$ / $\text{SNR}_{\text{out}}$, Chain $\Delta\text{SNR}$, Net Chain Gain ($G/L$), and stage-by-stage metrics including frequency tracking & image frequency.
  - Automatic With-LNA vs. Without-LNA comparison ($\Delta\text{SNR}$, $\Delta T_{\text{sys}}$, $\Delta\text{NF}$, $\Delta(G/T)$).
- **Topology & Sanity Diagnostics:**
  - Real-time detection of misplaced LNAs (e.g., after an IF Amplifier or Mixer, or after a lossy feed line), LNA input saturation/overdrive risk, IF amplifiers placed before Mixers, missing/multiple LOs, disconnected paths, branching/cycles, and non-physical parameters—with **Locate on Canvas** navigation.
- **Parameter Inspector & Live KPI Dashboard:**
  - Bidirectional $\text{NF (dB)} \leftrightarrow T_e\text{ (K)}$ editing, multi-unit support (`dBW`/`dBm`/`W` and `GHz`/`MHz`/`kHz`/`Hz`), Sky/Ground/Rain $T_A$ calculator, 4×2 KPI cards, LNA comparison card, and 15-column interactive stage table.
- **Embedded Matplotlib Analytics (`Charts` tab):**
  - Per-stage Friis noise contribution & cumulative $T_{\text{comp}}/T_{\text{sys}}$ cascade.
  - SNR & Signal/Noise power progression.
  - Non-mutating LNA Gain Sweep ($0\text{–}40\text{ dB}$) with hypothetical-LNA mode when no LNA is in the chain.
  - With-LNA vs. Without-LNA comparative bar charts.
- **Interactive Theory Scenarios & Inverse Solvers (`Theory Scenarios` tab):**
  1. Cascaded Amplifier Stages ($T_{\text{comp}}$ and inverse Stage-1 gain $G_1$ sizing).
  2. Preamplifier (LNA) vs. Lossy Transmission Line 3-way comparison.
  3. $\text{SNR}_{\text{out}}$ & Inverse LNA Gain Sizing (with physical ceiling feasibility check) and one-click canvas loading.
- **11 Built-in Presets & Project Export:**
  - Includes Single & Dual Downconversion presets (with/without LNA), Textbook Problem 8.1, Lecture Slides 75–76, Worked Problems 1–3, and the Faulty LNA Diagnostics Demo.
  - Full JSON project Save/Open, structured CSV report export, and high-DPI PNG chart export.

---

## Project Architecture

```text
project-satellite/
├── main.py                       # Cross-platform HiDPI launcher
├── requirements.txt              # Python dependencies
├── assets/icon.svg               # Application icon
├── src/
│   ├── engine/                   # 100% GUI-free scientific calculation core
│   │   ├── constants.py          # Physical constants, dB/power/NF/Te/rain conversions
│   │   ├── models.py             # Receiver block dataclasses & cascode topology graph
│   │   ├── calculator.py         # Friis cascade, SNR, G/T, LNA comparison, freq tracking
│   │   ├── validator.py          # Structural, parametric, RF placement & overdrive checks
│   │   ├── scenarios.py          # Course theory & inverse-problem solvers
│   │   ├── presets.py            # 11 built-in receiver architectures & textbook examples
│   │   └── serialization.py      # Schema-versioned JSON project I/O & CSV export
│   └── gui/                      # PySide6 + Matplotlib desktop interface
│       ├── theme.py              # Dark workbench theme, Qt stylesheet & OS fonts
│       ├── canvas/               # QGraphicsScene/View schematic editor, blocks, ports, wires
│       ├── panels/               # Palette, Inspector, Metrics, Diagnostics, Charts, Scenarios
│       └── main_window.py        # Main workbench, menus, toolbar, shortcuts & file dialogs
└── tests/                        # Unit & offscreen PySide6 GUI test suite
```

---

## Installation & Running

**Requirements:** Python **3.10+** (tested on Python 3.12).

### macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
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

## Keyboard Shortcuts & Canvas Controls

| Action | macOS | Windows / Linux |
| :--- | :--- | :--- |
| New Empty Topology | `Cmd+N` | `Ctrl+N` |
| Open Project (`JSON`) | `Cmd+O` | `Ctrl+O` |
| Save / Save Project As (`JSON`) | `Cmd+S` / `Cmd+Shift+S` | `Ctrl+S` / `Ctrl+Shift+S` |
| Export Metrics & Stages (`CSV`) | `Cmd+Shift+E` | `Ctrl+Shift+E` |
| Export Active Chart (`PNG`) | `Cmd+Shift+P` | `Ctrl+Shift+P` |
| Auto-Layout Chain | `Cmd+L` | `Ctrl+L` |
| Move Selected Stage Earlier / Later | `Option+Left` / `Option+Right` | `Alt+Left` / `Alt+Right` |
| Bypass / Enable Selected Block | `Cmd+B` | `Ctrl+B` |
| Delete Selected Block or Wire (on canvas) | `Del` / `Backspace` | `Del` / `Backspace` |
| Fit View / Zoom In / Zoom Out | `Cmd+0` / `Cmd++` / `Cmd+-` | `Ctrl+0` / `Ctrl++` / `Ctrl+-` |
| Switch Bottom Tabs (`1`–`4`) | `Cmd+1`..`Cmd+4` | `Ctrl+1`..`Ctrl+4` |
| Shortcuts & Quick Guide | `F1` | `F1` |
| Pan / Zoom Canvas | `Space + Drag` / Mouse Wheel | `Space + Drag` / Mouse Wheel |
