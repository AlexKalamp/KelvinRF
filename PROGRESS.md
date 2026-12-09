# Project Satellite — Receiver Noise & Link Margin Workbench

## Implementation Progress

- [x] **Stage 1:** Project setup, core data models (`RxAntenna`, `Cable`, `LNA`, `Mixer`, `LocalOscillator`, `IFAmplifier`), unit/noise conversions, and real-time Friis / SNR / G/T / stage-by-stage calculator (`src/engine/`)
- [ ] **Stage 2:** Topology & sanity validator, worked theory & inverse-problem solvers, built-in presets, and JSON serialization
- [ ] **Stage 3:** Cross-platform PySide6 GUI shell, modern RF theme, block palette, and interactive drag-and-drop cascode canvas
- [ ] **Stage 4:** Parameter inspector, live KPI dashboard, stage-by-stage breakdown table, LNA comparison card, and diagnostics panel
- [ ] **Stage 5:** Embedded Matplotlib charts and interactive theory/inverse-problem solver workspace
- [ ] **Stage 6:** Project export (JSON/CSV), keyboard shortcuts, Windows/macOS cross-platform verification, and final documentation

## Stage 1 Deliverables

- `requirements.txt` — Python dependencies (`PySide6`, `numpy`, `matplotlib`, `pytest`)
- `src/engine/constants.py` — Physical constants ($k_B$, $T_0=290\text{ K}$) and RF unit/noise/attenuator conversions
- `src/engine/models.py` — Dataclasses for receiver blocks, connections, and cascode topology traversal
- `src/engine/calculator.py` — Pure RF calculation engine (Friis chain, $T_{\text{comp}}$, $F_{\text{comp}}$, $T_{\text{sys}}$, $N_0$, $N$, $\text{SNR}_{\text{in/out}}$, $\Delta\text{SNR}$ with/without LNA, $G/T$, $G/L$, stage-by-stage KPIs, frequency tracking)
- `tests/test_engine_core.py` — Unit tests verified against textbook & lecture benchmarks

## Running Tests

```bash
pytest -v
```
