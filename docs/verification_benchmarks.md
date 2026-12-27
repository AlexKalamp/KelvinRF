# KelvinRF Verification Benchmarks

This reference summarizes the analytical closed-form verification checks continuously verified against **`src/engine/`** (`v1.1.6`) by the automated test suite (`tests/`).

---

## 1. Fundamental RF Noise & Friis Cascade Benchmarks

| Benchmark | Topology / Parameters | Analytical Formula | Engine Result | Tolerance |
| :--- | :--- | :--- | :--- | :--- |
| **Table 8.1 ($`T_e \leftrightarrow \mathrm{NF}`$)** | $`T_e \in \{0, 100, 290, 1000\}\,\mathrm{K}`$ at $`T_0 = 290\,\mathrm{K}`$ | $`\mathrm{NF} = 10\log_{10}(1 + T_e/T_0)`$ | $`\{0.00, 1.29, 3.01, 6.48\}\,\mathrm{dB}`$ | $`< 0.01\,\mathrm{dB}`$ |
| **Slides 75–76 (LNA After vs. Before Cable)** | Feeder $`L=2\,\mathrm{dB}`$ ($`T_{\mathrm{phys}}=290\,\mathrm{K}`$) + LNA ($`G=20\,\mathrm{dB}, T_e=5\,\mathrm{K}`$) | $`T_{\mathrm{comp,after}} = (L-1)T_0 + L\,T_{\mathrm{LNA}}`$ vs. $`T_{\mathrm{comp,before}} = T_{\mathrm{LNA}} + \frac{(L-1)T_0}{G_{\mathrm{LNA}}}`$ | $`T_{\mathrm{sys}}: 54.3546\,\mathrm{K} \to 30.7928\,\mathrm{K}`$ ($`G/T: 22.6476 \to 25.1155\,\mathrm{dB/K}`$) | $`< 10^{-4}`$ |
| **Textbook Problem 8.1** | Built-in preset `textbook_problem_8_1` | $`\sum_k T_{e,k}/\prod_{i<k} G_i`$, $`G/T = G_{\mathrm{rx,eff}} - 10\log_{10}(T_{\mathrm{sys}})`$ | $`T_{\mathrm{comp}} = 70.1295\,\mathrm{K}`$, $`\mathrm{NF} = 0.9406\,\mathrm{dB}`$, $`T_{\mathrm{sys}} = 110.1295\,\mathrm{K}`$, $`G/T = 19.5810\,\mathrm{dB/K}`$, $`\mathrm{SNR}_{\mathrm{out}} = 28.1801\,\mathrm{dB}`$ | $`< 10^{-4}`$ |
| **Worked Problem 1** | Three-stage cascade `worked_problem_1` | Direct 3-stage Friis & output SNR | $`T_{\mathrm{comp}} = 2082.0571\,\mathrm{K}`$, $`\mathrm{NF} = 9.1273\,\mathrm{dB}`$, $`\mathrm{SNR}_{\mathrm{out}} = -0.7151\,\mathrm{dB}`$ | $`< 10^{-4}`$ |
| **Worked Problem 2** | Preamplifier front-end comparison `worked_problem_2` | Preamp + lossy line + main Rx | $`T_{\mathrm{comp}} = 1091.9660\,\mathrm{K}`$, $`\mathrm{NF} = 6.7810\,\mathrm{dB}`$, $`\mathrm{SNR}_{\mathrm{out}} = 1.6312\,\mathrm{dB}`$ | $`< 10^{-4}`$ |
| **Worked Problem 3 (Inverse LNA Sizing)** | `T_A=150 K`, `Si=1e-11 W`, `B=10 MHz`, `L=4 dB`, `Rx (10 dB, NF=16 dB)`, target $`\Delta\mathrm{SNR}=5\,\mathrm{dB}`$ | $`G_{\mathrm{LNA}} = \frac{T_{\mathrm{comp,0}}}{T_{\mathrm{sys,target}} - (T_A + T_{e,\mathrm{LNA}})}`$ | $`G_{\mathrm{LNA}} = 5.1322\,\mathrm{dB}`$ ($`\Delta\mathrm{SNR}_{\max} = 19.5566\,\mathrm{dB}`$) | $`< 10^{-4}\,\mathrm{dB}`$ |

---

## 2. Ku-Band GEO Downlink Link Budget & Rain-Fade Sweep (`geo_ku_link_margin`)

Configured Earth station: $`f = 12.0\,\mathrm{GHz}`$, $`B = 25\,\mathrm{MHz}`$, $`G_{\mathrm{rx,eff}} = 41.90\,\mathrm{dBi}`$ (42.0 dBi dish minus 0.1 dB internal feed loss), $`\mathrm{EIRP} = 52.00\,\mathrm{dBW}`$, $`d = 37\,500\,\mathrm{km}`$, $`A_{\mathrm{atm}} = 0.30\,\mathrm{dB}`$, $`A_{\mathrm{rain}} = 1.50\,\mathrm{dB}`$, $`A_{\mathrm{misc}} = 0.50\,\mathrm{dB}`$, $`T_{\mathrm{sky}} = 25\,\mathrm{K}`$, $`T_{\mathrm{ground}} = 25\,\mathrm{K}`$, $`R_b = 20\,\mathrm{Mbps}`$, QPSK 3/4 DVB-S2 ($`\mathrm{Req.}\ E_b/N_0 = 5.50\,\mathrm{dB}`$).

- **Free-Space Path Loss:** $`\mathrm{FSPL} = 20\log_{10}(4\pi d f / c) = 205.5120\,\mathrm{dB}`$
- **Input Signal at Antenna Output:** $`S_i = -113.9120\,\mathrm{dBW}`$
- **System Noise & Figure of Merit:** $`T_{\mathrm{comp}} = 115.1483\,\mathrm{K}`$, $`T_{\mathrm{sys}} = 241.9629\,\mathrm{K}`$, $`G/T = 18.0625\,\mathrm{dB/K}`$
- **Digital Link Margin:** $`C/N_0 = 90.8496\,\mathrm{dB\text{-}Hz}`$, $`E_b/N_0 = 17.8393\,\mathrm{dB}`$, $`M_{\mathrm{link}} = +12.3393\,\mathrm{dB}`$ (`LINK CLOSED`)

### ITU-R Rain Attenuation Sweep (`sweep_rain_fade`)

| $`A_{\mathrm{rain}}`$ (dB) | $`T_{A,\mathrm{eff}}`$ (K) | $`G/T`$ (dB/K) | $`\mathrm{SNR}_{\mathrm{out}}`$ (dB) | $`M_{\mathrm{link}}`$ (dB) |
| ---: | ---: | ---: | ---: | ---: |
| 0.0 | 55.46 | 19.58 | 19.89 | +15.36 |
| 1.0 | 105.71 | 18.46 | 17.77 | +13.24 |
| 3.0 | 177.33 | 17.24 | 14.55 | +10.02 |
| 7.0 | 251.03 | 16.26 | 9.57 | +5.04 |
| 10.0 | 275.34 | 15.98 | 6.29 | +1.76 |
| 12.0 | 284.36 | 15.88 | 4.19 | -0.34 |
| 15.0 | 292.05 | 15.80 | 1.11 | -3.42 |

---

## 3. Cascaded Linearity & Noise-vs-Linearity Trade-off (`geo_ku_link_margin`)

- **Nominal Cascade ($`G_{\mathrm{LNA}} = 25\,\mathrm{dB}`$):**
  - $`\mathrm{IIP}_{3,\mathrm{cas}} = -9.3269\,\mathrm{dBm}`$, $`\mathrm{OIP}_{3,\mathrm{cas}} = +36.1731\,\mathrm{dBm}`$
  - $`P_{1\mathrm{dB,in}} = -19.3269\,\mathrm{dBm}`$, $`\mathrm{MDS} = -100.7823\,\mathrm{dBm}`$, $`\mathrm{SFDR} = 60.9702\,\mathrm{dB}`$, compression margin $`= +64.5851\,\mathrm{dB}`$
- **LNA Gain Sweep (`sweep_lna_noise_linearity_tradeoff`):**

| $`G_{\mathrm{LNA}}`$ (dB) | $`T_{\mathrm{sys}}`$ (K) | $`\mathrm{IIP}_{3,\mathrm{cas}}`$ (dBm) | $`P_{1\mathrm{dB,in}}`$ (dBm) | $`\mathrm{SFDR}`$ (dB) |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 10189.25 | +2.12 | -7.88 | 57.77 |
| 10 | 1208.29 | +0.75 | -9.25 | 63.03 |
| 20 | 310.20 | -4.93 | -14.93 | 63.18 |
| 25 | 241.96 | -9.33 | -19.33 | 60.97 |
| 30 | 220.39 | -14.12 | -24.12 | 58.05 |
| 40 | 211.40 | -24.03 | -34.03 | 51.56 |
