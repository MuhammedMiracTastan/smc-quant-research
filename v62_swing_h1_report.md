<!-- Tarih / Saat: 2026-11-27 17:26 (+03:00) -->
# SMC Bot V6.2 Higher-Timeframe (`H1` Swing) 7-Yillik Arastirma Raporu

- **Core Portfoy Sembolleri:** `EURUSD, XAUUSD, USTEC` (ek olarak tespit edilen tum semboller ayri raporlandi)
- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\$7/lot` FX/XAU, `\$2/lot` Index, `%0.06` Crypto) + gece tasima maliyeti (`-0.015R/gece`)
- **Hedef Kriterler:** Blind OOS `Max DD < %6.0` ve `ECN PF >= 1.30`

## 1. TRAIN (`2020–2023`) Core Portfoy Siralamasi

| Strategy | Exit | CoreSyms | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | EURUSD+XAUUSD+USTEC | 595 | 25.21 | -90.74 | -450.01 | 0.93 | -0.05 | 2.08 | -0.76 | 9.66 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | EURUSD+XAUUSD+USTEC | 479 | 34.03 | -520.89 | -820.44 | 0.87 | -0.10 | 1.31 | -0.83 | 12.98 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | EURUSD+XAUUSD+USTEC | 595 | 32.77 | -606.92 | -956.30 | 0.86 | -0.08 | 1.48 | -0.84 | 11.60 |
| S2_H1_Trend_Sweep_Reclaim | X1_TRAIL25_FRI | EURUSD+XAUUSD+USTEC | 479 | 28.81 | -744.97 | -1031.39 | 0.84 | -0.12 | 1.50 | -0.78 | 13.95 |
| S3_H1_Trend_BOS_EMA20 | X2_RR25_BE12_FRI | EURUSD+XAUUSD+USTEC | 584 | 22.60 | -830.15 | -1163.22 | 0.83 | -0.10 | 2.23 | -0.79 | 13.89 |
| S2_H1_Trend_Sweep_Reclaim | X2_RR25_BE12_FRI | EURUSD+XAUUSD+USTEC | 475 | 22.95 | -1033.29 | -1292.88 | 0.79 | -0.12 | 2.09 | -0.77 | 17.81 |
| S1_H1_Trend_FVG_Retest | X1_TRAIL25_FRI | EURUSD+XAUUSD+USTEC | 298 | 26.17 | -697.48 | -829.41 | 0.78 | -0.11 | 1.62 | -0.72 | 10.54 |
| S1_H1_Trend_FVG_Retest | X3_PARTIAL50_TRAIL25 | EURUSD+XAUUSD+USTEC | 298 | 29.19 | -808.08 | -946.24 | 0.75 | -0.12 | 1.40 | -0.75 | 10.98 |
| S1_H1_Trend_FVG_Retest | X2_RR25_BE12_FRI | EURUSD+XAUUSD+USTEC | 294 | 24.83 | -876.32 | -1002.61 | 0.72 | -0.10 | 1.93 | -0.78 | 11.93 |
| S4_H1_NY_FVG_Swing | X1_TRAIL25_FRI | EURUSD+XAUUSD+USTEC | 163 | 24.54 | -619.20 | -695.00 | 0.69 | -0.19 | 1.47 | -0.72 | 7.71 |
| S4_H1_NY_FVG_Swing | X3_PARTIAL50_TRAIL25 | EURUSD+XAUUSD+USTEC | 163 | 26.38 | -634.13 | -711.75 | 0.69 | -0.19 | 1.35 | -0.74 | 7.93 |
| S4_H1_NY_FVG_Swing | X2_RR25_BE12_FRI | EURUSD+XAUUSD+USTEC | 159 | 21.38 | -848.70 | -924.20 | 0.61 | -0.25 | 1.59 | -0.75 | 9.93 |

## 2. TRAIN (`2020–2023`) Sembol Bazli Detay

| Strategy | Exit | Symbol | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1_H1_Trend_FVG_Retest | X1_TRAIL25_FRI | EURUSD | 130 | 23.08 | -419.86 | -493.85 | 0.63 | -0.19 | 1.44 | -0.68 | 6.25 |
| S1_H1_Trend_FVG_Retest | X1_TRAIL25_FRI | XAUUSD | 124 | 28.23 | -98.96 | -132.70 | 0.93 | 0.00 | 1.83 | -0.71 | 3.74 |
| S1_H1_Trend_FVG_Retest | X1_TRAIL25_FRI | GBPUSD | 129 | 26.36 | -360.80 | -420.23 | 0.69 | -0.11 | 1.34 | -0.63 | 5.97 |
| S1_H1_Trend_FVG_Retest | X1_TRAIL25_FRI | USTEC | 44 | 29.55 | -178.67 | -202.87 | 0.69 | -0.20 | 1.45 | -0.89 | 4.05 |
| S1_H1_Trend_FVG_Retest | X2_RR25_BE12_FRI | EURUSD | 128 | 23.44 | -353.75 | -438.10 | 0.74 | -0.14 | 1.96 | -0.78 | 5.88 |
| S1_H1_Trend_FVG_Retest | X2_RR25_BE12_FRI | XAUUSD | 123 | 27.64 | -267.91 | -290.45 | 0.78 | -0.01 | 1.92 | -0.75 | 4.24 |
| S1_H1_Trend_FVG_Retest | X2_RR25_BE12_FRI | GBPUSD | 128 | 25.00 | -318.62 | -375.88 | 0.75 | -0.11 | 1.73 | -0.72 | 6.02 |
| S1_H1_Trend_FVG_Retest | X2_RR25_BE12_FRI | USTEC | 43 | 20.93 | -254.66 | -274.06 | 0.51 | -0.28 | 1.88 | -0.85 | 4.22 |
| S1_H1_Trend_FVG_Retest | X3_PARTIAL50_TRAIL25 | EURUSD | 130 | 26.15 | -414.75 | -495.25 | 0.65 | -0.18 | 1.31 | -0.70 | 5.97 |
| S1_H1_Trend_FVG_Retest | X3_PARTIAL50_TRAIL25 | XAUUSD | 124 | 30.65 | -171.58 | -205.04 | 0.88 | -0.03 | 1.56 | -0.74 | 3.76 |
| S1_H1_Trend_FVG_Retest | X3_PARTIAL50_TRAIL25 | GBPUSD | 129 | 34.11 | -267.61 | -325.85 | 0.75 | -0.07 | 1.16 | -0.70 | 5.25 |
| S1_H1_Trend_FVG_Retest | X3_PARTIAL50_TRAIL25 | USTEC | 44 | 34.09 | -221.74 | -245.94 | 0.62 | -0.21 | 1.20 | -0.94 | 3.99 |
| S2_H1_Trend_Sweep_Reclaim | X1_TRAIL25_FRI | EURUSD | 212 | 28.30 | -620.70 | -783.31 | 0.68 | -0.20 | 1.19 | -0.76 | 9.26 |
| S2_H1_Trend_Sweep_Reclaim | X1_TRAIL25_FRI | XAUUSD | 177 | 33.90 | 471.35 | 405.34 | 1.15 | 0.11 | 1.79 | -0.75 | 4.01 |
| S2_H1_Trend_Sweep_Reclaim | X1_TRAIL25_FRI | GBPUSD | 227 | 32.16 | -46.66 | -197.65 | 0.94 | 0.05 | 1.80 | -0.78 | 4.71 |
| S2_H1_Trend_Sweep_Reclaim | X1_TRAIL25_FRI | USTEC | 90 | 20.00 | -595.62 | -653.42 | 0.42 | -0.36 | 1.60 | -0.85 | 7.39 |
| S2_H1_Trend_Sweep_Reclaim | X2_RR25_BE12_FRI | EURUSD | 206 | 20.87 | -408.45 | -563.22 | 0.79 | -0.17 | 2.03 | -0.75 | 9.21 |
| S2_H1_Trend_Sweep_Reclaim | X2_RR25_BE12_FRI | XAUUSD | 178 | 28.65 | -25.41 | -74.83 | 0.97 | 0.07 | 2.10 | -0.75 | 4.08 |
| S2_H1_Trend_Sweep_Reclaim | X2_RR25_BE12_FRI | GBPUSD | 228 | 27.63 | -171.40 | -306.29 | 0.90 | 0.02 | 2.10 | -0.78 | 4.82 |
| S2_H1_Trend_Sweep_Reclaim | X2_RR25_BE12_FRI | USTEC | 91 | 16.48 | -599.43 | -654.83 | 0.42 | -0.35 | 2.22 | -0.86 | 7.53 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | EURUSD | 212 | 32.55 | -476.97 | -649.59 | 0.75 | -0.16 | 1.17 | -0.80 | 8.33 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | XAUUSD | 177 | 38.98 | 551.46 | 482.93 | 1.18 | 0.08 | 1.49 | -0.81 | 2.93 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | GBPUSD | 227 | 37.89 | 165.21 | -13.64 | 1.00 | 0.02 | 1.44 | -0.85 | 4.20 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | USTEC | 90 | 27.78 | -595.38 | -653.78 | 0.43 | -0.33 | 1.22 | -0.93 | 7.47 |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | EURUSD | 254 | 28.74 | 556.38 | 325.87 | 1.10 | 0.08 | 2.16 | -0.76 | 6.37 |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | XAUUSD | 268 | 24.63 | -415.90 | -478.06 | 0.81 | -0.09 | 1.93 | -0.75 | 6.79 |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | GBPUSD | 244 | 21.31 | -740.92 | -873.92 | 0.66 | -0.23 | 1.75 | -0.76 | 11.93 |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | USTEC | 73 | 15.07 | -231.22 | -297.82 | 0.73 | -0.31 | 2.45 | -0.80 | 7.51 |
| S3_H1_Trend_BOS_EMA20 | X2_RR25_BE12_FRI | EURUSD | 247 | 24.70 | 27.50 | -182.85 | 0.94 | -0.02 | 2.25 | -0.76 | 7.91 |
| S3_H1_Trend_BOS_EMA20 | X2_RR25_BE12_FRI | XAUUSD | 265 | 22.64 | -466.91 | -528.23 | 0.79 | -0.10 | 2.20 | -0.78 | 7.49 |
| S3_H1_Trend_BOS_EMA20 | X2_RR25_BE12_FRI | GBPUSD | 240 | 19.58 | -719.76 | -845.34 | 0.67 | -0.19 | 2.30 | -0.79 | 9.06 |
| S3_H1_Trend_BOS_EMA20 | X2_RR25_BE12_FRI | USTEC | 72 | 15.28 | -390.74 | -452.14 | 0.62 | -0.41 | 2.32 | -0.90 | 7.48 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | EURUSD | 254 | 33.86 | 126.80 | -96.22 | 0.97 | 0.01 | 1.62 | -0.82 | 6.30 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | XAUUSD | 268 | 34.70 | -429.34 | -491.50 | 0.80 | -0.09 | 1.34 | -0.86 | 6.65 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | GBPUSD | 244 | 30.33 | -670.44 | -806.38 | 0.69 | -0.19 | 1.33 | -0.85 | 9.85 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | USTEC | 73 | 21.92 | -304.38 | -368.58 | 0.65 | -0.33 | 1.52 | -0.85 | 7.03 |
| S4_H1_NY_FVG_Swing | X1_TRAIL25_FRI | EURUSD | 75 | 24.00 | -422.45 | -462.28 | 0.52 | -0.30 | 1.25 | -0.80 | 5.63 |
| S4_H1_NY_FVG_Swing | X1_TRAIL25_FRI | XAUUSD | 64 | 23.44 | -244.67 | -259.44 | 0.68 | -0.12 | 1.40 | -0.59 | 3.53 |
| S4_H1_NY_FVG_Swing | X1_TRAIL25_FRI | GBPUSD | 59 | 33.90 | -191.23 | -218.18 | 0.71 | -0.12 | 1.11 | -0.74 | 4.34 |
| S4_H1_NY_FVG_Swing | X1_TRAIL25_FRI | USTEC | 24 | 29.17 | 47.93 | 26.73 | 1.06 | 0.02 | 2.19 | -0.88 | 2.50 |
| S4_H1_NY_FVG_Swing | X2_RR25_BE12_FRI | EURUSD | 74 | 18.92 | -494.00 | -534.46 | 0.49 | -0.38 | 1.40 | -0.80 | 6.43 |
| S4_H1_NY_FVG_Swing | X2_RR25_BE12_FRI | XAUUSD | 62 | 22.58 | -293.41 | -308.25 | 0.66 | -0.14 | 1.57 | -0.64 | 3.40 |
| S4_H1_NY_FVG_Swing | X2_RR25_BE12_FRI | GBPUSD | 59 | 27.12 | -322.32 | -344.72 | 0.54 | -0.24 | 1.20 | -0.77 | 4.96 |
| S4_H1_NY_FVG_Swing | X2_RR25_BE12_FRI | USTEC | 23 | 26.09 | -61.29 | -81.49 | 0.82 | -0.10 | 2.11 | -0.88 | 2.60 |
| S4_H1_NY_FVG_Swing | X3_PARTIAL50_TRAIL25 | EURUSD | 75 | 24.00 | -422.17 | -462.00 | 0.53 | -0.30 | 1.27 | -0.80 | 5.51 |
| S4_H1_NY_FVG_Swing | X3_PARTIAL50_TRAIL25 | XAUUSD | 64 | 25.00 | -201.86 | -218.45 | 0.75 | -0.11 | 1.35 | -0.60 | 2.96 |
| S4_H1_NY_FVG_Swing | X3_PARTIAL50_TRAIL25 | GBPUSD | 59 | 35.59 | -151.60 | -179.53 | 0.78 | -0.10 | 1.10 | -0.76 | 3.84 |
| S4_H1_NY_FVG_Swing | X3_PARTIAL50_TRAIL25 | USTEC | 24 | 37.50 | -10.10 | -31.30 | 0.93 | -0.05 | 1.50 | -0.98 | 2.56 |

## 3. BLIND OOS (`2024–2026`) Dogrulama (En Iyi 3 Train Adayi)

| Strategy | Exit | Scope | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd | GoalPass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | EURUSD | 153 | 32.68 | 104.01 | -90.03 | 0.96 | 0.04 | 1.80 | -0.82 | 4.92 | - |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | XAUUSD | 194 | 29.38 | 674.88 | 632.46 | 1.26 | 0.20 | 2.23 | -0.65 | 4.41 | - |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | GBPUSD | 168 | 25.60 | -69.73 | -221.49 | 0.89 | -0.01 | 2.04 | -0.72 | 5.60 | - |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | USTEC | 180 | 25.00 | 313.59 | 180.19 | 1.07 | -0.02 | 2.49 | -0.85 | 7.20 | - |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | CORE_PORTFOLIO | 527 | 28.84 | 1092.47 | 722.61 | 1.10 | 0.08 | 2.17 | -0.77 | 8.00 | FAIL |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | EURUSD | 142 | 40.14 | 523.35 | 359.69 | 1.18 | 0.12 | 1.44 | -0.77 | 3.77 | - |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | XAUUSD | 113 | 38.05 | 575.53 | 553.27 | 1.33 | 0.18 | 1.76 | -0.78 | 2.42 | - |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | GBPUSD | 153 | 29.41 | -625.55 | -723.41 | 0.55 | -0.23 | 1.20 | -0.83 | 7.62 | - |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | USTEC | 143 | 34.27 | -333.09 | -430.09 | 0.80 | -0.14 | 1.21 | -0.84 | 4.77 | - |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | CORE_PORTFOLIO | 398 | 37.44 | 765.79 | 482.87 | 1.08 | 0.04 | 1.46 | -0.80 | 7.57 | FAIL |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | EURUSD | 153 | 38.56 | 27.09 | -169.54 | 0.94 | 0.01 | 1.44 | -0.89 | 4.09 | - |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | XAUUSD | 200 | 35.50 | 594.09 | 549.43 | 1.20 | 0.17 | 1.74 | -0.69 | 4.16 | - |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | GBPUSD | 168 | 31.55 | -177.86 | -320.45 | 0.83 | -0.06 | 1.50 | -0.78 | 5.31 | - |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | USTEC | 180 | 28.33 | -133.20 | -262.80 | 0.89 | -0.10 | 1.89 | -0.88 | 7.08 | - |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | CORE_PORTFOLIO | 533 | 33.96 | 487.99 | 117.10 | 1.02 | 0.03 | 1.68 | -0.81 | 8.73 | FAIL |

## 4. Yillik ECN Net Dagilimi (`2020–2026`, `$`)

| Strategy | Exit | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Total_ECN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S3_H1_Trend_BOS_EMA20 | X1_TRAIL25_FRI | -608.20 | 203.79 | 58.30 | -103.90 | 1070.80 | -490.44 | 142.25 | 272.60 |
| S2_H1_Trend_Sweep_Reclaim | X3_PARTIAL50_TRAIL25 | 58.43 | -213.15 | -229.87 | -435.85 | -322.83 | 314.74 | 490.96 | -337.57 |
| S3_H1_Trend_BOS_EMA20 | X3_PARTIAL50_TRAIL25 | -589.03 | 81.25 | -146.80 | -301.72 | 588.88 | -429.60 | -42.18 | -839.21 |
