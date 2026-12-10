# KelvinRF — Receiver Noise & Link Margin Workbench

## Implementation Progress

- [x] **Stage 1:** Project setup, core data models (`RxAntenna`, `Cable`, `LNA`, `Mixer`, `LocalOscillator`, `IFAmplifier`), unit/noise conversions, and real-time Friis / SNR / G/T / stage-by-stage calculator (`src/engine/`)
- [x] **Stage 2:** Topology & sanity validator, worked theory & inverse-problem solvers, built-in presets, and JSON serialization
- [x] **Stage 3:** Cross-platform PySide6 GUI shell, modern RF theme, block palette, and interactive drag-and-drop cascode canvas
- [x] **Stage 4:** Parameter inspector, live KPI dashboard, stage-by-stage breakdown table, LNA comparison card, and diagnostics panel
- [x] **Stage 5:** Embedded Matplotlib charts and interactive theory/inverse-problem solver workspace
- [x] **Stage 6:** Project export (JSON/CSV), keyboard shortcuts, Windows/macOS cross-platform verification, and final documentation
- [x] **Stage 7:** University release polish — Undo/Redo, duplicate block, unsaved-changes guard, PNG/SVG schematic export, HTML/PDF lab reports, formula tooltips & reference dialog, PyInstaller packaging, CI/release workflow, MIT license, and screenshots
- [x] **Stage 8:** Extended RF Front-End Components — `BandPassFilterBlock` (RF/IF selectivity, $B_{\text{eff}}$, image-rejection checks), `LNBBlock` (integrated LNA + LO + downconverter), `DiplexerOMTBlock` (feed loss, polarization mismatch $L_{\text{pol}}$, AR $\to$ XPD helper), 2 new presets, and full GUI/validation/report integration

## Stage 1 Deliverables

- `requirements.txt` — Python dependencies (`PySide6`, `numpy`, `matplotlib`, `pytest`)
- `src/engine/constants.py` — Physical constants ($k_B$, $T_0=290\text{ K}$) and RF unit/noise/attenuator conversions
- `src/engine/models.py` — Dataclasses for receiver blocks, connections, and cascode topology traversal
- `src/engine/calculator.py` — Pure RF calculation engine (Friis chain, $T_{\text{comp}}$, $F_{\text{comp}}$, $T_{\text{sys}}$, $N_0$, $N$, $\text{SNR}_{\text{in/out}}$, $\Delta\text{SNR}$ with/without LNA, $G/T$, $G/L$, stage-by-stage KPIs, frequency tracking)
- `tests/test_engine_core.py` — Unit tests verified against textbook & lecture benchmarks

## Stage 2 Deliverables

- `src/engine/validator.py` — Topology, connectivity, parametric, RF placement (`LNA_AFTER_IF`, `LNA_AFTER_MIXER`, `LNA_AFTER_LOSSY_LINE`, `IF_AMP_BEFORE_MIXER`), LNA overdrive, and frequency sanity validator
- `src/engine/scenarios.py` — Solvers & topology builders for cascaded stages (inverse $G_1$), preamp vs lossy line comparison, $\text{SNR}_{\text{out}}$ & inverse LNA gain sizing (with physical feasibility ceiling), and gain-sweep helper
- `src/engine/presets.py` — 11 built-in receiver presets (Single/Dual conversion with/without LNA, Textbook Problem 8.1, Lecture Slides 75–76, Worked Problems 1–3, Faulty LNA diagnostics demo)
- `src/engine/serialization.py` — Schema-versioned JSON serialization/deserialization (`save_topology_json`, `load_topology_json`)
- `tests/test_validator.py` & `tests/test_scenarios_and_presets.py` — Comprehensive tests for validation rules, worked problems, presets, and JSON round-tripping

## Stage 3 Deliverables

- `src/gui/theme.py` — Dark RF-workbench color tokens, cross-platform Windows/macOS fonts, and Qt Fusion stylesheet
- `src/gui/canvas/wire_item.py` — Bezier signal/LO connection items with directional arrows and frequency badges
- `src/gui/canvas/block_item.py` — Draggable vector RF block cards with schematic symbols, ports, bypass mode, context menus, and error/warning badges
- `src/gui/canvas/scene.py` & `src/gui/canvas/view.py` — Snap-to-grid dot-grid canvas with drag-and-drop insertion, inline wire splitting, auto-LO connection, stage reordering, zoom/pan, and auto-layout
- `src/gui/panels/palette_panel.py` — Left component palette with drag previews and grouped quick-preset buttons
- `src/gui/main_window.py` & `main.py` — Main workbench window, toolbar, live recalculation pipeline, HiDPI app launcher, and clean extension slots for Stages 4–5
- `tests/test_gui_canvas.py` — Offscreen PySide6 GUI & interactive canvas unit tests

## Stage 4 Deliverables

- `src/gui/panels/inspector_panel.py` — Context-sensitive parameter editor for all RF block types with bidirectional $\text{NF} \leftrightarrow T_e$ sync, unit selectors ($\text{dBW}/\text{dBm}/\text{W}$ and $\text{Hz}/\text{kHz}/\text{MHz}/\text{GHz}$), Sky/Ground/Rain $T_A$ helper, LO/Mixer readouts, and quick converter
- `src/gui/panels/metrics_panel.py` — 4×2 live KPI dashboard ($T_{\text{comp}}, NF_{\text{comp}}, T_{\text{sys}}, G/T, N_0, N, \text{SNR}/\Delta\text{SNR}, G/L$), With-LNA vs. Without-LNA impact card, and 15-column interactive stage-by-stage Friis breakdown table
- `src/gui/panels/diagnostics_panel.py` — Severity-sorted topology/parameter diagnostic cards (`ERROR` → `WARNING` → `INFO`) with `"Locate on Canvas →"` navigation
- `src/gui/theme.py` & `src/gui/main_window.py` — Dark table/form styling and live bidirectional wiring between canvas, inspector, KPI dashboard, and diagnostics
- `tests/test_gui_stage4.py` — Offscreen PySide6 GUI tests for Stage 4 panels

## Stage 5 Deliverables

- `src/gui/panels/charts_panel.py` — Embedded dark-theme Matplotlib analytics (`FigureCanvasQTAgg`) with 4 interactive views: per-stage Friis noise contribution & cumulative $T_{\text{comp}}/T_{\text{sys}}$, SNR & Signal/Noise power cascade, non-mutating LNA gain sweep (with hypothetical-LNA support), and With-LNA vs. Without-LNA comparison
- `src/gui/panels/scenarios_panel.py` — 3-tab interactive solver for Cascaded Stages ($T_{\text{comp}}$ & $G_1$ sizing), Preamp vs. Lossy Line 3-way comparison (Worked Problem 2 & Slides 75–76), and $\text{SNR}_{\text{out}}$ / Inverse LNA Gain Sizing (with physical feasibility ceiling & one-click canvas loading)
- `src/gui/main_window.py` & `src/gui/theme.py` — Integrated `Charts` and `Theory Scenarios` tabs into the live recalculation & canvas loading pipeline, plus dark monospace `QPlainTextEdit` styling
- `tests/test_gui_stage5.py` — Offscreen PySide6 GUI tests covering all chart views, edge cases, and interactive theory scenarios

## Stage 6 Deliverables

- `src/engine/models.py`, `src/engine/validator.py`, `src/engine/serialization.py` & `src/engine/__init__.py` — Optional LNA saturation limit (`max_input_power_dbm: Optional[float]`) safety & JSON preservation, plus pure-Python structured `export_analysis_csv` (System Summary, optional LNA Impact Comparison, and 19-column Stage-by-Stage Breakdown)
- `src/gui/panels/charts_panel.py` — `Export PNG...` action and high-DPI `save_figure_png` helper
- `src/gui/main_window.py` & `src/gui/theme.py` — Full native menu bar (`File`, `Edit`, `View`, grouped `Presets`, `Help`), JSON Open/Save/Save As, CSV/PNG export workflows, cross-platform `QKeySequence` shortcuts, dynamic window titles, and dark `QMenuBar`/`QMessageBox` styling
- `tests/test_gui_stage6.py` & `README.md` — Stage 6 unit/GUI verification tests and cross-platform macOS/Windows documentation

## Stage 7 Deliverables

- `src/__init__.py`, `src/gui/__init__.py`, `main.py` & `LICENSE` — Application version/author/lab metadata (`v1.0.0`), PyInstaller frozen-bundle asset & plugin resolution, and MIT License
- `src/gui/history.py`, `src/gui/canvas/block_item.py` & `src/gui/canvas/scene.py` — Snapshot-based `TopologyHistory` Undo/Redo with edit coalescing, block drag-move tracking, `Duplicate Block` (`Ctrl/Cmd+D`), and clean PNG/SVG schematic export
- `src/engine/report.py`, `src/engine/__init__.py` & `src/gui/panels/charts_panel.py` — Pure-Python HTML lab report builder (`build_lab_report_html`, `export_lab_report_html` with A4 `qt_pdf_mode`) and non-mutating multi-view Matplotlib chart capture (`render_views_png_bytes`)
- `src/gui/panels/metrics_panel.py`, `src/gui/dialogs.py` & `src/gui/main_window.py` — KPI & 15-column formula tooltips, 3-tab `FormulaReferenceDialog` (`F2`), enhanced `AboutDialog`, unsaved-changes confirmation guard (`*` dirty title), HTML/PDF Lab Report export (`QPdfWriter`), and PNG/SVG Schematic export
- `requirements-dev.txt`, `packaging/kelvinrf.spec`, `packaging/build.py`, `.github/workflows/ci-release.yml`, `packaging/generate_screenshots.py`, `docs/screenshots/` & `README.md` — PyInstaller cross-platform bundling, GitHub Actions CI & tag release automation, showcase screenshots, and university-release documentation
- `tests/test_gui_stage7.py` — Comprehensive Stage 7 unit and offscreen PySide6 verification tests

## Stage 8 Deliverables

- `src/engine/constants.py`, `src/engine/models.py` & `src/engine/__init__.py` — Polarization mismatch ($L_{\text{pol}}$) & XPD helpers, shared `PassiveStageBlock` base class, and three new RF block dataclasses (`BandPassFilterBlock`, `DiplexerOMTBlock`, `LNBBlock`)
- `src/engine/calculator.py` — Effective noise bandwidth $B_{\text{eff}} = \min(B_{\text{ant}}, B_{\text{BPF}})$, polarization mismatch signal/$G/T$ attenuation, integrated LNB frequency conversion, and automatic With-LNA/LNB vs. Without comparison
- `src/engine/validator.py` — Parametric, placement, Q-factor ($B/f_c < 1\%$ at RF), passband mismatch, pre-Mixer image-rejection (`BPF_PASSES_IMAGE_FREQ`, `MIXER_NO_IMAGE_FILTER`), LNB overdrive/placement, and Diplexer/OMT isolation/polarization diagnostics
- `src/engine/serialization.py`, `src/engine/report.py` & `src/engine/presets.py` — Backward-compatible JSON serialization, lab report labels/equations, and 2 new presets (`Ku-Band VSAT / DTH (OMT + LNB + IFL)` and `Textbook Fig. 8.18 Superhet (RF & IF BPFs)`)
- `src/gui/` (`theme.py`, `palette_panel.py`, `block_item.py`, `scene.py`, `inspector_panel.py`, `charts_panel.py`, `metrics_panel.py`, `dialogs.py`) — Palette entries, schematic symbols, inline wire splitting, dedicated BPF/OMT/LNB inspector forms & LO quick presets, LNB gain sweep auto-scaling, and updated `FormulaReferenceDialog`
- `tests/test_stage8_rf_blocks.py`, `tests/test_gui_canvas.py` & `tests/test_scenarios_and_presets.py` — Stage 8 engine physics, validation, serialization/report, and offscreen PySide6 GUI verification tests (92 passing tests total)

## Running Tests

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```
