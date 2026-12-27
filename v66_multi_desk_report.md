<!-- Tarih / Saat: 2026-11-27 18:20 (+03:00) -->
# SMC Bot V6.6 Coklu Strateji Masasi (Multi-Desk) Arastirma Raporu

## 1. Major FX `H4 / D1` Surtunme Dususu (`$50` = `%0.50` Risk)

| Symbol | TF | Med_ATR_Pips | Typical_SL_Pips | Lots(@$50) | Total_Cost_$ | Friction_%_of_1R |
| --- | --- | --- | --- | --- | --- | --- |
| EURUSD | H4 | 27.41 | 41.11 | 0.12 | 1.68 | 3.36 |
| EURUSD | D1 | 73.56 | 110.34 | 0.05 | 0.65 | 1.30 |
| GBPUSD | H4 | 35.69 | 53.54 | 0.09 | 1.35 | 2.70 |
| GBPUSD | D1 | 94.41 | 141.62 | 0.04 | 0.56 | 1.12 |

## 2. TRAIN (`2020–2023`) Desk 2 (FX Makro) & Desk 3 (USTEC)

| Desk | Symbol | Strategy | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| DESK2_FX | EURUSD | FX_M1_D1_DONCHIAN_TREND | 34 | 44.12 | -298.27 | -303.03 | 0.46 | -0.29 | 0.52 | -0.93 | 4.33 |
| DESK2_FX | EURUSD | FX_M2_H4_WEEKLY_SWEEP_RR20 | 159 | 27.04 | -262.70 | -340.47 | 0.85 | -0.03 | 1.92 | -0.75 | 6.62 |
| DESK2_FX | EURUSD | FX_M3a_H4_TREND_PB_RR20 | 142 | 28.87 | -57.78 | -129.46 | 0.95 | 0.00 | 1.91 | -0.77 | 5.44 |
| DESK2_FX | EURUSD | FX_M3b_H4_TREND_PB_TRAIL | 148 | 30.41 | 243.29 | 180.92 | 1.09 | 0.06 | 1.96 | -0.77 | 5.96 |
| DESK2_FX | EURUSD | FX_M4_H4_FVG_RETEST_RR20 | 24 | 25.00 | -64.68 | -80.36 | 0.87 | -0.07 | 1.90 | -0.73 | 3.00 |
| DESK2_FX | GBPUSD | FX_M1_D1_DONCHIAN_TREND | 39 | 33.33 | -392.63 | -396.27 | 0.39 | -0.29 | 0.73 | -0.81 | 4.38 |
| DESK2_FX | GBPUSD | FX_M2_H4_WEEKLY_SWEEP_RR20 | 166 | 21.08 | -573.75 | -636.05 | 0.76 | -0.15 | 1.93 | -0.71 | 8.57 |
| DESK2_FX | GBPUSD | FX_M3a_H4_TREND_PB_RR20 | 153 | 26.80 | -97.82 | -154.03 | 0.93 | 0.04 | 1.92 | -0.64 | 4.76 |
| DESK2_FX | GBPUSD | FX_M3b_H4_TREND_PB_TRAIL | 161 | 31.06 | 82.81 | 18.62 | 1.01 | 0.10 | 1.84 | -0.69 | 5.09 |
| DESK2_FX | GBPUSD | FX_M4_H4_FVG_RETEST_RR20 | 18 | 33.33 | 127.37 | 120.09 | 1.30 | 0.12 | 1.86 | -0.75 | 2.12 |
| DESK3_NQ | USTEC | NQ_S1_H1_NY_DIP_D1_ADAPT | 101 | 19.80 | -296.69 | -408.61 | 0.82 | -0.10 | 2.43 | -0.72 | 6.32 |
| DESK3_NQ | USTEC | NQ_S2_M15_ORB15_BRK_RR20 | 191 | 48.69 | 160.40 | 1.10 | 1.00 | 0.04 | 1.05 | -0.92 | 5.19 |
| DESK3_NQ | USTEC | NQ_S3_H4_DONCHIAN_MACRO | 58 | 29.31 | -229.45 | -249.03 | 0.72 | -0.06 | 1.28 | -0.62 | 4.59 |
| DESK3_NQ | USTEC | NQ_S4_M15_ORB30_STOPHUNT_RR20 | 120 | 38.33 | 39.48 | -133.18 | 0.94 | -0.04 | 1.43 | -0.96 | 5.76 |

## 3. TRAIN vs BLIND OOS (`2024–2026`) & Birlesik Prop Portfoyu

| Desk | Model | Period | Status | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FX_M3b_H4_TREND_PB_TRAIL | TRAIN | PASS_TRAIN | 148 | 30.41 | 243.29 | 180.92 | 1.09 | 0.06 | 1.96 | -0.77 | 5.96 |
| EURUSD | FX_M3b_H4_TREND_PB_TRAIL | BLIND_OOS | PASS_TRAIN | 129 | 25.58 | -786.29 | -848.80 | 0.54 | -0.23 | 1.39 | -0.78 | 9.10 |
| GBPUSD | FX_M3b_H4_TREND_PB_TRAIL | TRAIN | FAIL_TRAIN | 161 | 31.06 | 82.81 | 18.62 | 1.01 | 0.10 | 1.84 | -0.69 | 5.09 |
| GBPUSD | FX_M3b_H4_TREND_PB_TRAIL | BLIND_OOS | FAIL_TRAIN | 137 | 23.36 | -836.60 | -886.37 | 0.57 | -0.22 | 1.80 | -0.83 | 9.13 |
| USTEC | NQ_S2_M15_ORB15_BRK_RR20 | TRAIN | FAIL_TRAIN | 191 | 48.69 | 160.40 | 1.10 | 1.00 | 0.04 | 1.05 | -0.92 | 5.19 |
| USTEC | NQ_S2_M15_ORB15_BRK_RR20 | BLIND_OOS | FAIL_TRAIN | 348 | 49.14 | 44.81 | -169.95 | 0.96 | -0.01 | 0.93 | -0.91 | 6.76 |
| XAUUSD_H1 | S2_H1_Trend_Sweep_X3 | TRAIN | DESK1_GOLD | 177 | 38.98 | 450.01 | 361.60 | 1.10 | 0.08 | 1.48 | -0.81 | 4.25 |
| XAUUSD_H1 | S2_H1_Trend_Sweep_X3 | BLIND_OOS | DESK1_GOLD | 114 | 39.47 | 596.47 | 565.95 | 1.24 | 0.20 | 1.73 | -0.79 | 3.59 |
| XAUUSD_M5 | L1_M5_CHoCH_FVG_FRI | TRAIN | DESK1_GOLD | 136 | 36.76 | 741.24 | 632.74 | 1.25 | 0.09 | 1.65 | -0.82 | 5.24 |
| XAUUSD_M5 | L1_M5_CHoCH_FVG_FRI | BLIND_OOS | DESK1_GOLD | 118 | 39.83 | 384.24 | 335.80 | 1.15 | 0.10 | 1.47 | -0.80 | 4.27 |
| GOLD_M5+EURUSD | PORTFOLIO_0.35% | TRAIN | PASS | 284 | 33.45 | 418.61 | 324.14 | 1.13 | 0.04 | 1.19 | -0.54 | 4.76 |
| GOLD_M5+EURUSD | PORTFOLIO_0.35% | BLIND_OOS | FAIL | 248 | 32.26 | -196.78 | -252.85 | 0.87 | -0.05 | 0.83 | -0.47 | 5.55 |
| GOLD_H1+EURUSD | PORTFOLIO_0.35% | TRAIN | PASS | 325 | 35.08 | 411.96 | 339.41 | 1.12 | 0.04 | 1.01 | -0.48 | 5.13 |
| GOLD_H1+EURUSD | PORTFOLIO_0.35% | BLIND_OOS | FAIL | 242 | 31.40 | -270.81 | -311.34 | 0.83 | -0.06 | 0.83 | -0.46 | 5.35 |

## 4. Yillik ECN Net Dagilimi (`2020–2026`, `$`)

| Desk | Model | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Total_ECN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FX_M3b_H4_TREND_PB_TRAIL | 122.94 | 4.27 | -95.50 | 149.21 | -423.89 | -152.37 | -272.54 | -667.88 |
| GBPUSD | FX_M3b_H4_TREND_PB_TRAIL | 46.90 | 27.78 | -20.83 | -35.22 | -598.90 | 17.37 | -304.85 | -867.75 |
| USTEC | NQ_S2_M15_ORB15_BRK_RR20 | 0.00 | 0.00 | -55.39 | 56.49 | -351.90 | 79.71 | 102.24 | -168.85 |
