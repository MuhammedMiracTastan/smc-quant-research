<!-- Tarih / Saat: 2026-11-27 18:11 (+03:00) -->
# SMC Bot V6.5 Varliga Ozel (Asset-Specialized) Arastirma Raporu

- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\$7/lot` FX/XAU, `\$2/lot` USTEC)
- **Secim Kurali:** Yalnizca `TRAIN (2021–2023)` uzerinde en yuksek `ECN PF` alan model secilip `BLIND OOS (2024–2026)` uzerinde tek atista dogrulandi.

## 1. TRAIN (`2021–2023`) Tum Uzmanlasmis Motorlar (`%0.50` Risk)

| Engine | Symbol | Strategy | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| FX_REGIME_M15 | EURUSD | FX1a_REGIME_SWEEP_RR15 | 635 | 32.13 | -1216.47 | -2055.70 | 0.75 | -0.14 | 1.37 | -0.85 | 20.77 |
| FX_REGIME_M15 | EURUSD | FX1b_REGIME_SWEEP_RR20 | 632 | 35.60 | -646.72 | -1513.39 | 0.85 | -0.10 | 1.74 | -1.12 | 16.93 |
| FX_REGIME_M15 | EURUSD | FX2_PDH_PDL_RECLAIM_RR15 | 316 | 30.70 | -914.18 | -1387.03 | 0.70 | -0.18 | 1.33 | -0.85 | 15.98 |
| FX_REGIME_M15 | EURUSD | FX3_ASIA_JUDAS_RR15 | 367 | 40.05 | -571.54 | -1149.25 | 0.81 | -0.13 | 1.38 | -1.14 | 14.48 |
| FX_REGIME_M15 | GBPUSD | FX1a_REGIME_SWEEP_RR15 | 679 | 37.11 | 454.93 | -352.80 | 0.96 | -0.03 | 1.37 | -0.85 | 12.88 |
| FX_REGIME_M15 | GBPUSD | FX1b_REGIME_SWEEP_RR20 | 677 | 35.89 | 274.82 | -555.45 | 0.95 | -0.05 | 1.79 | -1.09 | 19.19 |
| FX_REGIME_M15 | GBPUSD | FX2_PDH_PDL_RECLAIM_RR15 | 344 | 35.76 | -436.16 | -857.70 | 0.83 | -0.07 | 1.38 | -0.87 | 10.44 |
| FX_REGIME_M15 | GBPUSD | FX3_ASIA_JUDAS_RR15 | 375 | 43.73 | 459.53 | -96.20 | 0.99 | -0.02 | 1.39 | -1.12 | 10.47 |
| GOLD_M5_M15 | XAUUSD | XAU1_M5_L1_FRI_SWING | 136 | 36.76 | 741.24 | 632.74 | 1.25 | 0.09 | 1.65 | -0.82 | 5.24 |
| GOLD_M5_M15 | XAUUSD | XAU2_M15_TREND_SWEEP_PARTIAL | 307 | 32.90 | -664.44 | -844.13 | 0.80 | -0.07 | 1.53 | -0.85 | 11.63 |
| GOLD_M5_M15 | XAUUSD | XAU3_M15_ASIA_BRK_CONT | 260 | 27.31 | -1056.08 | -1177.53 | 0.68 | -0.20 | 1.43 | -0.81 | 13.60 |
| USTEC_NY_CASH | USTEC | NQ1a_M5_ORB15_FVG_RR25 | 101 | 31.68 | 270.51 | 61.39 | 1.03 | -0.01 | 1.53 | -0.72 | 5.16 |
| USTEC_NY_CASH | USTEC | NQ1b_M5_ORB15_FVG_WIDE | 101 | 35.64 | 17.98 | -162.48 | 0.92 | -0.02 | 1.30 | -0.76 | 5.24 |
| USTEC_NY_CASH | USTEC | NQ2_M15_ORB30_MOMENTUM | 182 | 40.11 | 356.00 | 92.94 | 1.03 | 0.00 | 1.05 | -0.69 | 5.69 |
| USTEC_NY_CASH | USTEC | NQ3_M15_NY_EMA20_VWAP | 194 | 36.60 | 362.62 | 128.76 | 1.05 | -0.00 | 1.29 | -0.75 | 7.17 |

## 2. TRAIN vs BLIND OOS (`2024–2026`) & Birlesik Prop Portfoyu

| Symbol | Selected_Model | Period | Status | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FX1b_REGIME_SWEEP_RR20 | TRAIN | EXCLUDED_TRAIN | 632 | 35.60 | -646.72 | -1513.39 | 0.85 | -0.10 | 1.74 | -1.12 | 16.93 |
| EURUSD | FX1b_REGIME_SWEEP_RR20 | BLIND_OOS | EXCLUDED_TRAIN | 541 | 39.56 | 890.14 | 4.36 | 1.00 | -0.01 | 1.67 | -1.11 | 10.82 |
| GBPUSD | FX3_ASIA_JUDAS_RR15 | TRAIN | EXCLUDED_TRAIN | 375 | 43.73 | 459.53 | -96.20 | 0.99 | -0.02 | 1.39 | -1.12 | 10.47 |
| GBPUSD | FX3_ASIA_JUDAS_RR15 | BLIND_OOS | EXCLUDED_TRAIN | 299 | 40.47 | -363.10 | -797.38 | 0.84 | -0.12 | 1.37 | -1.13 | 12.39 |
| XAUUSD | XAU1_M5_L1_FRI_SWING | TRAIN | PORTFOLIO_IN | 136 | 36.76 | 741.24 | 632.74 | 1.25 | 0.09 | 1.65 | -0.82 | 5.24 |
| XAUUSD | XAU1_M5_L1_FRI_SWING | BLIND_OOS | PORTFOLIO_IN | 118 | 39.83 | 384.24 | 335.80 | 1.15 | 0.10 | 1.47 | -0.80 | 4.27 |
| USTEC | NQ3_M15_NY_EMA20_VWAP | TRAIN | PORTFOLIO_IN | 194 | 36.60 | 362.62 | 128.76 | 1.05 | -0.00 | 1.29 | -0.75 | 7.17 |
| USTEC | NQ3_M15_NY_EMA20_VWAP | BLIND_OOS | PORTFOLIO_IN | 333 | 31.83 | -202.31 | -505.19 | 0.89 | -0.05 | 1.45 | -0.75 | 11.89 |
| XAUUSD+USTEC | COMBINED_0.35% | TRAIN | PASS | 330 | 36.67 | 766.55 | 599.09 | 1.21 | 0.05 | 1.01 | -0.50 | 5.65 |
| XAUUSD+USTEC | COMBINED_0.35% | BLIND_OOS | FAIL | 452 | 33.85 | 80.60 | -85.05 | 0.97 | -0.01 | 0.80 | -0.42 | 6.46 |

## 3. Yillik ECN Net Dagilimi (`2021–2026`, `$`)

| Symbol | Model | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Total_ECN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FX1b_REGIME_SWEEP_RR20 | -805.08 | -215.74 | -492.56 | -281.80 | 286.12 | 0.04 | -1509.03 |
| GBPUSD | FX3_ASIA_JUDAS_RR15 | 69.95 | 198.13 | -364.28 | -583.12 | 32.28 | -246.54 | -893.58 |
| XAUUSD | XAU1_M5_L1_FRI_SWING | -198.47 | 936.90 | -105.69 | 298.04 | -253.21 | 290.97 | 968.54 |
| USTEC | NQ3_M15_NY_EMA20_VWAP | 0.00 | 521.44 | -392.68 | -450.04 | -282.24 | 227.09 | -376.43 |
