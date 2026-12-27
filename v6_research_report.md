<!-- Tarih / Saat: 2026-11-27 17:03 (+03:00) -->
# SMC Bot V6 Kantitatif Arastirma Raporu

- **Veri Klasoru:** `<MT5_DATA_DIR>/v6_data`
- **Semboller:** EURUSD, GBPUSD, XAUUSD
- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + `\$7/lot` ECN komisyonu (`0.5%` risk)

## 1. TRAIN (2020–2023) Portfoy Siralamasi

| Strategy | Exit | Symbol | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | PORTFOLIO | 212 | 36.79 | 939.83 | 568.27 | 1.10 | 0.05 | 6.45 |
| M1_H4Trend_Sweep | RR15_EOD | PORTFOLIO | 308 | 43.83 | 239.24 | -440.04 | 0.95 | -0.02 | 15.81 |
| M1_H4Trend_Sweep | RR20_EOD | PORTFOLIO | 308 | 36.69 | -11.62 | -690.55 | 0.93 | -0.04 | 16.83 |
| M2_H4Trend_SMC_FVG | RR20_EOD | PORTFOLIO | 211 | 36.02 | -334.21 | -703.32 | 0.90 | -0.07 | 14.79 |
| M2_H4Trend_SMC_FVG | RR15_EOD | PORTFOLIO | 211 | 41.23 | -353.22 | -719.60 | 0.89 | -0.07 | 13.60 |
| M4_H4Trend_Breakout | BE10_TRAIL_EOD | PORTFOLIO | 197 | 30.96 | -987.72 | -1403.80 | 0.75 | -0.14 | 22.75 |
| M1_H4Trend_Sweep | BE10_TRAIL_EOD | PORTFOLIO | 308 | 33.12 | -923.68 | -1594.42 | 0.80 | -0.10 | 19.67 |
| M3b_AMD_H4Trend | RR15_EOD | PORTFOLIO | 409 | 40.59 | -877.32 | -1839.75 | 0.86 | -0.09 | 24.57 |
| M4_H4Trend_Breakout | RR15_EOD | PORTFOLIO | 197 | 35.53 | -1578.69 | -1992.81 | 0.70 | -0.21 | 23.17 |
| M4_H4Trend_Breakout | RR20_EOD | PORTFOLIO | 197 | 28.43 | -1952.53 | -2363.29 | 0.68 | -0.25 | 25.73 |
| M3b_AMD_H4Trend | RR20_EOD | PORTFOLIO | 409 | 32.52 | -1779.61 | -2730.42 | 0.82 | -0.14 | 32.40 |
| M3b_AMD_H4Trend | BE10_TRAIL_EOD | PORTFOLIO | 409 | 31.54 | -1974.75 | -2913.59 | 0.73 | -0.15 | 33.95 |
| M0_V530_Baseline | RR15_EOD | PORTFOLIO | 909 | 40.81 | -1650.86 | -3465.05 | 0.87 | -0.08 | 40.99 |
| M0_V530_Baseline | BE10_TRAIL_EOD | PORTFOLIO | 908 | 33.81 | -1865.18 | -3684.90 | 0.84 | -0.08 | 40.85 |
| M0_V530_Baseline | RR20_EOD | PORTFOLIO | 904 | 34.62 | -2109.83 | -3916.04 | 0.87 | -0.09 | 45.79 |
| M3a_AMD_Raw | RR15_EOD | PORTFOLIO | 724 | 37.15 | -4282.30 | -5825.03 | 0.74 | -0.18 | 62.30 |
| M3a_AMD_Raw | BE10_TRAIL_EOD | PORTFOLIO | 724 | 30.66 | -4870.25 | -6411.30 | 0.67 | -0.20 | 67.36 |
| M3a_AMD_Raw | RR20_EOD | PORTFOLIO | 724 | 30.39 | -4927.46 | -6457.80 | 0.74 | -0.20 | 67.87 |

## 2. BLIND OOS (2024–2026) Dogrulama

| Strategy | Exit | Symbol | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | max_dd | PropPass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_V530_Baseline | RR20_EOD | EURUSD | 656 | 39.02 | 1232.14 | -728.42 | 0.96 | -0.02 | 20.29 | - |
| M0_V530_Baseline | RR20_EOD | GBPUSD | 637 | 34.54 | -2129.61 | -3523.17 | 0.82 | -0.13 | 37.26 | - |
| M0_V530_Baseline | RR20_EOD | XAUUSD | 604 | 34.77 | -1429.89 | -1819.02 | 0.91 | -0.06 | 26.48 | - |
| M0_V530_Baseline | RR20_EOD | PORTFOLIO | 1897 | 36.16 | -2327.35 | -6070.60 | 0.90 | -0.07 | 69.31 | FAIL |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | EURUSD | 164 | 42.07 | 1036.17 | 544.49 | 1.13 | 0.07 | 10.96 | - |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | GBPUSD | 166 | 33.73 | -623.53 | -985.78 | 0.77 | -0.12 | 13.19 | - |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | XAUUSD | 166 | 36.75 | 950.92 | 870.91 | 1.21 | 0.09 | 8.39 | - |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | PORTFOLIO | 496 | 37.50 | 1363.56 | 429.62 | 1.03 | 0.01 | 19.77 | FAIL |

## 3. Yillik ECN Net Kâr/Zarar Dagilimi (`$`)

| Strategy | Exit | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0_V530_Baseline | RR20_EOD | 0.00 | 0.00 | -1618.82 | -2297.23 | -2223.66 | -2219.25 | -1627.69 |
| M2_H4Trend_SMC_FVG | BE10_TRAIL_EOD | 0.00 | 0.00 | 465.77 | 102.50 | 253.46 | -721.44 | 897.59 |
