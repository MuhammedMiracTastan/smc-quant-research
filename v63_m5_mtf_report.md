<!-- Tarih / Saat: 2026-11-27 17:40 (+03:00) -->
# SMC Bot V6.3 M5 Sniper Intraday MTF Arastirma Raporu

- **Core Portfoy Sembolleri:** `EURUSD, XAUUSD, USTEC` (ek olarak tespit edilen tum semboller ayri raporlandi)
- **Mimari:** `D1/H4 Trend Bias -> H1/PDH-PDL/Seans Sweep POI -> M5 Sniper CHoCH/FVG/iFVG + EOD`
- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\$7/lot` FX/XAU, `\$2/lot` Index), `%0.35` risk + `%3` DD'de yari risk

## 1. TRAIN (`< 2024-01-01`) Core Portfoy Siralamasi

| Model | Exit | CoreSyms | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | EURUSD+XAUUSD+USTEC | 397 | 34.26 | -480.39 | -863.15 | 0.82 | -0.10 | 1.32 | -0.84 | 11.62 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | EURUSD+XAUUSD+USTEC | 397 | 35.52 | -482.10 | -867.82 | 0.82 | -0.10 | 1.28 | -0.86 | 11.05 |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | EURUSD+XAUUSD+USTEC | 397 | 25.44 | -537.59 | -914.05 | 0.82 | -0.09 | 1.86 | -0.76 | 11.00 |
| L3_M5_iFVG_Inversion | E2_BE10_TRAIL20_EOD | EURUSD+XAUUSD+USTEC | 983 | 35.61 | -1204.20 | -2012.64 | 0.80 | -0.10 | 1.32 | -0.88 | 21.27 |
| L3_M5_iFVG_Inversion | E3_PARTIAL50_TRAIL_EOD | EURUSD+XAUUSD+USTEC | 983 | 35.91 | -1190.30 | -1980.38 | 0.79 | -0.10 | 1.31 | -0.88 | 20.83 |
| L3_M5_iFVG_Inversion | E1_RR25_BE10_EOD | EURUSD+XAUUSD+USTEC | 979 | 23.90 | -1240.40 | -2013.71 | 0.79 | -0.11 | 1.98 | -0.76 | 20.98 |
| L4_M5_NY_Sniper | E2_BE10_TRAIL20_EOD | EURUSD+XAUUSD+USTEC | 691 | 36.61 | -1169.97 | -1651.12 | 0.78 | -0.11 | 1.19 | -0.86 | 17.27 |
| L4_M5_NY_Sniper | E1_RR25_BE10_EOD | EURUSD+XAUUSD+USTEC | 691 | 30.25 | -1173.39 | -1650.73 | 0.78 | -0.11 | 1.46 | -0.80 | 17.31 |
| L2_M5_CHoCH_Market | E2_BE10_TRAIL20_EOD | EURUSD+XAUUSD+USTEC | 1037 | 34.62 | -1688.13 | -2439.97 | 0.77 | -0.12 | 1.30 | -0.88 | 24.84 |
| L4_M5_NY_Sniper | E3_PARTIAL50_TRAIL_EOD | EURUSD+XAUUSD+USTEC | 691 | 36.76 | -1344.29 | -1825.28 | 0.76 | -0.12 | 1.15 | -0.86 | 18.90 |
| L2_M5_CHoCH_Market | E3_PARTIAL50_TRAIL_EOD | EURUSD+XAUUSD+USTEC | 1037 | 34.72 | -1796.35 | -2551.30 | 0.76 | -0.13 | 1.29 | -0.88 | 25.99 |
| L2_M5_CHoCH_Market | E1_RR25_BE10_EOD | EURUSD+XAUUSD+USTEC | 1035 | 24.44 | -1947.28 | -2681.29 | 0.74 | -0.13 | 1.86 | -0.77 | 27.22 |

## 2. TRAIN (`< 2024-01-01`) Sembol Bazli Detay

| Model | Exit | Symbol | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | EURUSD | 175 | 27.43 | -161.33 | -340.39 | 0.80 | -0.07 | 1.79 | -0.77 | 6.22 |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | XAUUSD | 137 | 27.74 | 168.64 | 80.44 | 1.04 | 0.05 | 1.99 | -0.70 | 3.88 |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | GBPUSD | 180 | 22.22 | -271.71 | -432.15 | 0.77 | -0.15 | 1.85 | -0.73 | 8.18 |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | USTEC | 85 | 17.65 | -544.91 | -654.11 | 0.44 | -0.38 | 1.78 | -0.84 | 7.09 |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | EURUSD | 175 | 34.29 | -354.94 | -536.66 | 0.69 | -0.13 | 1.23 | -0.84 | 6.34 |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | XAUUSD | 137 | 37.23 | 351.43 | 263.79 | 1.14 | 0.06 | 1.51 | -0.80 | 3.92 |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | GBPUSD | 180 | 33.33 | -203.34 | -364.76 | 0.80 | -0.11 | 1.32 | -0.83 | 6.78 |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | USTEC | 85 | 29.41 | -476.87 | -590.27 | 0.48 | -0.32 | 1.13 | -0.93 | 6.75 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | EURUSD | 175 | 34.86 | -322.04 | -503.83 | 0.71 | -0.12 | 1.24 | -0.84 | 6.27 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | XAUUSD | 137 | 38.69 | 257.53 | 175.00 | 1.10 | 0.04 | 1.39 | -0.81 | 4.03 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | GBPUSD | 180 | 34.44 | -185.77 | -347.40 | 0.81 | -0.11 | 1.29 | -0.84 | 6.66 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | USTEC | 85 | 31.76 | -417.59 | -538.99 | 0.56 | -0.29 | 1.14 | -0.96 | 6.26 |
| L2_M5_CHoCH_Market | E1_RR25_BE10_EOD | EURUSD | 449 | 24.05 | -618.13 | -1025.18 | 0.76 | -0.12 | 1.93 | -0.77 | 11.05 |
| L2_M5_CHoCH_Market | E1_RR25_BE10_EOD | XAUUSD | 394 | 24.62 | -693.73 | -823.09 | 0.77 | -0.08 | 1.87 | -0.72 | 8.34 |
| L2_M5_CHoCH_Market | E1_RR25_BE10_EOD | GBPUSD | 442 | 23.08 | -1101.53 | -1405.40 | 0.67 | -0.19 | 1.72 | -0.76 | 15.87 |
| L2_M5_CHoCH_Market | E1_RR25_BE10_EOD | USTEC | 192 | 25.00 | -635.42 | -833.02 | 0.65 | -0.24 | 1.69 | -0.88 | 9.36 |
| L2_M5_CHoCH_Market | E2_BE10_TRAIL20_EOD | EURUSD | 450 | 36.00 | -448.09 | -861.72 | 0.80 | -0.10 | 1.32 | -0.90 | 9.28 |
| L2_M5_CHoCH_Market | E2_BE10_TRAIL20_EOD | XAUUSD | 395 | 33.92 | -581.91 | -730.52 | 0.82 | -0.09 | 1.33 | -0.81 | 8.53 |
| L2_M5_CHoCH_Market | E2_BE10_TRAIL20_EOD | GBPUSD | 443 | 33.63 | -895.41 | -1206.07 | 0.72 | -0.16 | 1.24 | -0.87 | 13.70 |
| L2_M5_CHoCH_Market | E2_BE10_TRAIL20_EOD | USTEC | 192 | 32.81 | -658.13 | -847.73 | 0.60 | -0.24 | 1.21 | -0.95 | 9.34 |
| L2_M5_CHoCH_Market | E3_PARTIAL50_TRAIL_EOD | EURUSD | 450 | 36.00 | -478.50 | -892.62 | 0.79 | -0.10 | 1.31 | -0.90 | 9.72 |
| L2_M5_CHoCH_Market | E3_PARTIAL50_TRAIL_EOD | XAUUSD | 395 | 33.92 | -668.09 | -817.12 | 0.80 | -0.10 | 1.30 | -0.81 | 8.71 |
| L2_M5_CHoCH_Market | E3_PARTIAL50_TRAIL_EOD | GBPUSD | 443 | 33.63 | -872.64 | -1182.18 | 0.72 | -0.15 | 1.26 | -0.87 | 13.03 |
| L2_M5_CHoCH_Market | E3_PARTIAL50_TRAIL_EOD | USTEC | 192 | 33.33 | -649.76 | -841.56 | 0.61 | -0.25 | 1.18 | -0.96 | 9.12 |
| L3_M5_iFVG_Inversion | E1_RR25_BE10_EOD | EURUSD | 417 | 23.02 | -344.69 | -764.55 | 0.80 | -0.10 | 2.01 | -0.73 | 9.83 |
| L3_M5_iFVG_Inversion | E1_RR25_BE10_EOD | XAUUSD | 381 | 25.98 | -124.43 | -269.68 | 0.93 | -0.03 | 1.95 | -0.72 | 6.71 |
| L3_M5_iFVG_Inversion | E1_RR25_BE10_EOD | GBPUSD | 441 | 22.45 | -849.64 | -1207.55 | 0.72 | -0.16 | 1.92 | -0.76 | 13.63 |
| L3_M5_iFVG_Inversion | E1_RR25_BE10_EOD | USTEC | 181 | 21.55 | -771.28 | -979.48 | 0.54 | -0.29 | 1.99 | -0.91 | 11.08 |
| L3_M5_iFVG_Inversion | E2_BE10_TRAIL20_EOD | EURUSD | 419 | 36.75 | -195.81 | -627.57 | 0.84 | -0.07 | 1.29 | -0.86 | 7.78 |
| L3_M5_iFVG_Inversion | E2_BE10_TRAIL20_EOD | XAUUSD | 381 | 37.01 | -140.02 | -309.70 | 0.92 | -0.01 | 1.39 | -0.84 | 5.96 |
| L3_M5_iFVG_Inversion | E2_BE10_TRAIL20_EOD | GBPUSD | 442 | 34.62 | -639.88 | -1003.95 | 0.77 | -0.13 | 1.31 | -0.89 | 11.46 |
| L3_M5_iFVG_Inversion | E2_BE10_TRAIL20_EOD | USTEC | 183 | 30.05 | -868.37 | -1075.37 | 0.48 | -0.34 | 1.22 | -1.00 | 11.56 |
| L3_M5_iFVG_Inversion | E3_PARTIAL50_TRAIL_EOD | EURUSD | 419 | 36.75 | -155.14 | -587.18 | 0.85 | -0.06 | 1.30 | -0.86 | 7.31 |
| L3_M5_iFVG_Inversion | E3_PARTIAL50_TRAIL_EOD | XAUUSD | 381 | 37.01 | -181.07 | -331.71 | 0.91 | -0.02 | 1.37 | -0.84 | 6.12 |
| L3_M5_iFVG_Inversion | E3_PARTIAL50_TRAIL_EOD | GBPUSD | 442 | 34.62 | -647.27 | -1009.80 | 0.77 | -0.13 | 1.31 | -0.89 | 11.55 |
| L3_M5_iFVG_Inversion | E3_PARTIAL50_TRAIL_EOD | USTEC | 183 | 31.69 | -854.09 | -1061.49 | 0.49 | -0.33 | 1.17 | -1.02 | 11.24 |
| L4_M5_NY_Sniper | E1_RR25_BE10_EOD | EURUSD | 268 | 28.73 | -407.72 | -632.49 | 0.75 | -0.12 | 1.55 | -0.79 | 7.90 |
| L4_M5_NY_Sniper | E1_RR25_BE10_EOD | XAUUSD | 268 | 33.58 | -167.14 | -284.11 | 0.91 | -0.03 | 1.38 | -0.75 | 5.12 |
| L4_M5_NY_Sniper | E1_RR25_BE10_EOD | GBPUSD | 275 | 32.00 | -314.04 | -508.08 | 0.82 | -0.08 | 1.41 | -0.79 | 7.84 |
| L4_M5_NY_Sniper | E1_RR25_BE10_EOD | USTEC | 155 | 27.10 | -598.53 | -734.13 | 0.57 | -0.25 | 1.45 | -0.88 | 8.07 |
| L4_M5_NY_Sniper | E2_BE10_TRAIL20_EOD | EURUSD | 268 | 35.45 | -514.99 | -739.34 | 0.71 | -0.14 | 1.17 | -0.86 | 8.43 |
| L4_M5_NY_Sniper | E2_BE10_TRAIL20_EOD | XAUUSD | 268 | 39.18 | -131.09 | -247.29 | 0.93 | -0.02 | 1.21 | -0.81 | 5.19 |
| L4_M5_NY_Sniper | E2_BE10_TRAIL20_EOD | GBPUSD | 275 | 38.55 | -175.01 | -381.30 | 0.87 | -0.07 | 1.20 | -0.86 | 6.71 |
| L4_M5_NY_Sniper | E2_BE10_TRAIL20_EOD | USTEC | 155 | 34.19 | -523.89 | -664.49 | 0.62 | -0.22 | 1.17 | -0.95 | 7.34 |
| L4_M5_NY_Sniper | E3_PARTIAL50_TRAIL_EOD | EURUSD | 268 | 35.45 | -538.51 | -764.12 | 0.70 | -0.14 | 1.17 | -0.86 | 8.80 |
| L4_M5_NY_Sniper | E3_PARTIAL50_TRAIL_EOD | XAUUSD | 268 | 39.18 | -276.36 | -390.74 | 0.88 | -0.04 | 1.14 | -0.81 | 5.39 |
| L4_M5_NY_Sniper | E3_PARTIAL50_TRAIL_EOD | GBPUSD | 275 | 38.55 | -266.06 | -468.71 | 0.83 | -0.08 | 1.18 | -0.86 | 6.98 |
| L4_M5_NY_Sniper | E3_PARTIAL50_TRAIL_EOD | USTEC | 155 | 34.84 | -529.43 | -670.43 | 0.62 | -0.23 | 1.13 | -0.96 | 7.48 |

## 3. BLIND OOS (`2024–2026`) Dogrulama (En Iyi 3 Train Adayi)

| Model | Exit | Scope | trades | win_pct | raw_net | ecn_net | ecn_pf | exp_r | avg_win_r | avg_loss_r | max_dd | GoalPass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | EURUSD | 158 | 35.44 | -155.55 | -411.12 | 0.80 | -0.09 | 1.29 | -0.85 | 5.63 | - |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | XAUUSD | 118 | 41.53 | 331.09 | 295.25 | 1.18 | 0.09 | 1.36 | -0.82 | 3.41 | - |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | GBPUSD | 137 | 35.04 | -241.27 | -437.90 | 0.78 | -0.13 | 1.22 | -0.86 | 5.20 | - |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | USTEC | 109 | 38.53 | -362.30 | -472.30 | 0.65 | -0.19 | 1.10 | -0.99 | 5.37 | - |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | CORE_PORTFOLIO | 385 | 38.18 | -186.76 | -588.17 | 0.88 | -0.06 | 1.26 | -0.88 | 10.52 | FAIL |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | EURUSD | 158 | 35.44 | -151.28 | -404.33 | 0.80 | -0.10 | 1.29 | -0.85 | 6.14 | - |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | XAUUSD | 119 | 41.18 | 314.78 | 277.26 | 1.16 | 0.07 | 1.33 | -0.82 | 3.17 | - |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | GBPUSD | 137 | 35.04 | -258.11 | -451.66 | 0.77 | -0.13 | 1.20 | -0.86 | 5.39 | - |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | USTEC | 109 | 40.37 | -326.81 | -435.61 | 0.68 | -0.16 | 1.10 | -1.01 | 5.11 | - |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | CORE_PORTFOLIO | 386 | 38.60 | -163.31 | -562.68 | 0.89 | -0.06 | 1.24 | -0.89 | 10.26 | FAIL |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | EURUSD | 158 | 24.05 | -173.50 | -436.42 | 0.79 | -0.11 | 1.90 | -0.74 | 5.96 | - |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | XAUUSD | 119 | 33.61 | 310.14 | 276.05 | 1.17 | 0.08 | 1.69 | -0.73 | 3.99 | - |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | GBPUSD | 137 | 24.82 | -360.53 | -532.17 | 0.69 | -0.16 | 1.64 | -0.76 | 5.80 | - |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | USTEC | 109 | 26.61 | -362.36 | -470.76 | 0.65 | -0.19 | 1.64 | -0.86 | 5.38 | - |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | CORE_PORTFOLIO | 386 | 27.72 | -225.72 | -631.13 | 0.88 | -0.07 | 1.75 | -0.77 | 8.61 | FAIL |

## 4. Yillik ECN Net Dagilimi (`$`)

| Model | Exit | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Total_ECN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1_M5_CHoCH_FVG_Retest | E2_BE10_TRAIL20_EOD | -568.06 | 207.00 | -502.09 | -217.95 | -527.39 | 157.17 | -1451.31 |
| L1_M5_CHoCH_FVG_Retest | E3_PARTIAL50_TRAIL_EOD | -508.06 | 141.87 | -501.62 | -224.05 | -498.67 | 160.04 | -1430.50 |
| L1_M5_CHoCH_FVG_Retest | E1_RR25_BE10_EOD | -560.12 | 1.24 | -355.17 | -229.25 | -529.12 | 127.24 | -1545.18 |
