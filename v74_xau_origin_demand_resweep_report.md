<!-- Tarih / Saat: 2026-12-04 16:54 (+03:00) -->
# `XAUUSD` Origin Demand / Supply Çoklu Temas & Re-Sweep Raporu (`V7.4` · Zero SMT)

## 1. Kaynak x Tetikleyici Kıyaslaması (`%1.00` Risk Ortalaması)
| TF | Src | Trig | Configs | Avg_TR_N | Avg_TR_Net | Avg_OOS_N | Avg_OOS_Net | Avg_ALL_Net | DualPos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M15 | LTF_ORIGIN | TAP1_MSS | 32 | 338.78 | -2020.20 | 303.84 | 3899.48 | 1879.28 | 0 |
| M5 | LTF_ORIGIN | TAP1_MSS | 32 | 859.91 | -5101.56 | 730.97 | 6534.60 | 1433.03 | 0 |
| M5 | LTF_ORIGIN | RESWEEP_MSS | 32 | 409.12 | -94.04 | 366.59 | 397.98 | 303.94 | 3 |
| M5 | 1H_ORIGIN | TAP1_MSS | 32 | 213.56 | -1754.73 | 171.22 | 1772.13 | 17.39 | 0 |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | 32 | 99.66 | -432.75 | 101.19 | 186.91 | -245.84 | 7 |
| M15 | LTF_ORIGIN | RESWEEP_MSS | 32 | 148.38 | -1141.48 | 141.66 | 605.95 | -535.54 | 2 |
| M5 | 1H_ORIGIN | RESWEEP_MSS | 32 | 170.16 | -2038.56 | 158.91 | 927.59 | -1110.97 | 0 |
| M15 | 1H_ORIGIN | TAP1_MSS | 32 | 145.69 | -1315.74 | 130.12 | -353.75 | -1669.49 | 5 |
| M15 | LTF_ORIGIN | RESWEEP_RECLAIM | 32 | 142.91 | -87.70 | 130.34 | -1655.32 | -1743.02 | 3 |
| M15 | 1H_ORIGIN | RESWEEP_MSS | 32 | 99.22 | -1503.19 | 95.56 | -297.77 | -1800.96 | 0 |
| M5 | 1H_ORIGIN | RESWEEP_RECLAIM | 32 | 161.31 | -2277.05 | 142.12 | -1024.01 | -3301.06 | 0 |
| M5 | LTF_ORIGIN | RESWEEP_RECLAIM | 32 | 372.00 | -1971.45 | 342.78 | -2327.91 | -4299.36 | 0 |

## 2. `NOBE` vs `BE 2.0R` vs `BE 1.5R` Etkisi (`%1.00` Risk)
| Exit | Configs | Avg_ALL_Net | DualPos |
| --- | --- | --- | --- |
| RR30_NOBE | 96 | -750.35 | 4 |
| RR30_BE20 | 96 | -819.37 | 6 |
| RR30_BE15 | 96 | -831.46 | 9 |
| RR25_NOBE | 96 | -1289.68 | 1 |

## 3. En Yüksek Kârlı İki-Dönem Pozitif İlk 20 (`TRAIN > $0` & `OOS > $0`)
| TF | Src | Trig | Sess | HTF | Exit | Risk% | TR_N | TR_Win% | TR_Raw$ | TR_Net$ | TR_PF | TR_MaxDD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_Net$ | OOS_PF | OOS_MaxDD% | ALL_Net$ | BothPos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 296 | 34.46 | 1133.61 | 99.35 | 1.01 | 19.55 | 275 | 33.45 | 5303.00 | 4851.01 | 1.25 | 15.93 | 4950.36 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_NOBE | 1.00 | 93 | 29.03 | 584.93 | 81.82 | 1.01 | 23.44 | 97 | 34.02 | 2958.83 | 2954.34 | 1.40 | 12.58 | 3036.17 | True |
| M15 | LTF_ORIGIN | TAP1_MSS | UTC_07_17 | H4_AND_H1_STRICT | RR25_NOBE | 0.50 | 237 | 33.33 | 259.92 | 15.83 | 1.00 | 11.78 | 202 | 38.12 | 3016.67 | 2979.24 | 1.50 | 4.36 | 2995.07 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE20 | 1.00 | 93 | 26.88 | 805.64 | 278.78 | 1.04 | 20.59 | 97 | 29.90 | 2632.85 | 2582.62 | 1.40 | 11.69 | 2861.39 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE15 | 1.00 | 94 | 25.53 | 706.13 | 166.82 | 1.03 | 21.23 | 97 | 28.87 | 2693.09 | 2638.78 | 1.43 | 11.64 | 2805.60 | True |
| M15 | 1H_ORIGIN | TAP1_MSS | LON+NY | H4_AND_H1_STRICT | RR30_NOBE | 1.00 | 72 | 30.56 | 514.43 | 375.89 | 1.08 | 13.59 | 81 | 35.80 | 2202.35 | 2186.54 | 1.44 | 9.89 | 2562.43 | True |
| M15 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 109 | 28.44 | 680.09 | 483.17 | 1.08 | 12.65 | 107 | 29.91 | 2132.66 | 2027.24 | 1.35 | 8.30 | 2510.40 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 0.50 | 296 | 34.46 | 641.21 | 123.12 | 1.01 | 9.88 | 275 | 33.45 | 2394.55 | 2200.73 | 1.27 | 7.92 | 2323.86 | True |
| M15 | 1H_ORIGIN | TAP1_MSS | LON+NY | H4_STRICT | RR30_NOBE | 1.00 | 104 | 32.69 | 1035.15 | 863.54 | 1.12 | 13.66 | 104 | 32.69 | 1011.35 | 964.77 | 1.15 | 10.23 | 1828.31 | True |
| M15 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 109 | 29.36 | 214.86 | 23.32 | 1.00 | 13.46 | 107 | 31.78 | 1818.83 | 1716.44 | 1.28 | 8.37 | 1739.76 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 56 | 26.79 | 571.35 | 417.75 | 1.12 | 12.83 | 79 | 25.32 | 1259.80 | 1210.48 | 1.25 | 12.54 | 1628.22 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 56 | 26.79 | 474.54 | 321.31 | 1.09 | 13.68 | 79 | 26.58 | 1160.33 | 1115.67 | 1.22 | 12.64 | 1436.99 | True |
| M15 | 1H_ORIGIN | TAP1_MSS | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 104 | 27.88 | 321.94 | 138.55 | 1.02 | 15.05 | 104 | 30.77 | 1330.43 | 1270.28 | 1.22 | 10.83 | 1408.83 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_NOBE | 0.50 | 93 | 29.03 | 337.09 | 90.68 | 1.03 | 12.10 | 97 | 34.02 | 1314.95 | 1314.61 | 1.42 | 5.61 | 1405.29 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | UTC_07_17 | H4_STRICT | RR30_BE15 | 1.00 | 368 | 29.08 | 2144.44 | 927.33 | 1.05 | 32.34 | 315 | 27.30 | 888.25 | 383.99 | 1.02 | 20.80 | 1311.32 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE20 | 0.50 | 93 | 26.88 | 406.12 | 154.21 | 1.05 | 10.46 | 97 | 29.90 | 1147.46 | 1124.71 | 1.40 | 5.03 | 1278.92 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | UTC_07_17 | H4_AND_H1_STRICT | RR30_BE15 | 1.00 | 266 | 28.20 | 1859.71 | 923.70 | 1.07 | 30.24 | 224 | 27.23 | 721.15 | 350.41 | 1.03 | 16.36 | 1274.11 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE15 | 0.50 | 94 | 25.53 | 363.51 | 101.91 | 1.03 | 10.95 | 97 | 28.87 | 1167.96 | 1142.47 | 1.43 | 5.02 | 1244.38 | True |
| M15 | LTF_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 89 | 23.60 | 512.10 | 188.80 | 1.03 | 10.20 | 97 | 24.74 | 1141.56 | 917.30 | 1.16 | 11.43 | 1106.10 | True |
| M15 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE15 | 0.50 | 109 | 28.44 | 341.42 | 245.95 | 1.09 | 6.18 | 107 | 29.91 | 837.16 | 789.11 | 1.30 | 3.88 | 1035.07 | True |

## 4. Saf Re-Sweep (`2. Temas`) Kazananları (`TRAIN > $0` & `OOS > $0`)
| TF | Src | Trig | Sess | HTF | Exit | Risk% | TR_N | TR_Win% | TR_Raw$ | TR_Net$ | TR_PF | TR_MaxDD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_Net$ | OOS_PF | OOS_MaxDD% | ALL_Net$ | BothPos |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M5 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 296 | 34.46 | 1133.61 | 99.35 | 1.01 | 19.55 | 275 | 33.45 | 5303.00 | 4851.01 | 1.25 | 15.93 | 4950.36 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_NOBE | 1.00 | 93 | 29.03 | 584.93 | 81.82 | 1.01 | 23.44 | 97 | 34.02 | 2958.83 | 2954.34 | 1.40 | 12.58 | 3036.17 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE20 | 1.00 | 93 | 26.88 | 805.64 | 278.78 | 1.04 | 20.59 | 97 | 29.90 | 2632.85 | 2582.62 | 1.40 | 11.69 | 2861.39 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE15 | 1.00 | 94 | 25.53 | 706.13 | 166.82 | 1.03 | 21.23 | 97 | 28.87 | 2693.09 | 2638.78 | 1.43 | 11.64 | 2805.60 | True |
| M15 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 109 | 28.44 | 680.09 | 483.17 | 1.08 | 12.65 | 107 | 29.91 | 2132.66 | 2027.24 | 1.35 | 8.30 | 2510.40 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 0.50 | 296 | 34.46 | 641.21 | 123.12 | 1.01 | 9.88 | 275 | 33.45 | 2394.55 | 2200.73 | 1.27 | 7.92 | 2323.86 | True |
| M15 | LTF_ORIGIN | RESWEEP_MSS | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 109 | 29.36 | 214.86 | 23.32 | 1.00 | 13.46 | 107 | 31.78 | 1818.83 | 1716.44 | 1.28 | 8.37 | 1739.76 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 56 | 26.79 | 571.35 | 417.75 | 1.12 | 12.83 | 79 | 25.32 | 1259.80 | 1210.48 | 1.25 | 12.54 | 1628.22 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE20 | 1.00 | 56 | 26.79 | 474.54 | 321.31 | 1.09 | 13.68 | 79 | 26.58 | 1160.33 | 1115.67 | 1.22 | 12.64 | 1436.99 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_NOBE | 0.50 | 93 | 29.03 | 337.09 | 90.68 | 1.03 | 12.10 | 97 | 34.02 | 1314.95 | 1314.61 | 1.42 | 5.61 | 1405.29 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | UTC_07_17 | H4_STRICT | RR30_BE15 | 1.00 | 368 | 29.08 | 2144.44 | 927.33 | 1.05 | 32.34 | 315 | 27.30 | 888.25 | 383.99 | 1.02 | 20.80 | 1311.32 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE20 | 0.50 | 93 | 26.88 | 406.12 | 154.21 | 1.05 | 10.46 | 97 | 29.90 | 1147.46 | 1124.71 | 1.40 | 5.03 | 1278.92 | True |
| M5 | LTF_ORIGIN | RESWEEP_MSS | UTC_07_17 | H4_AND_H1_STRICT | RR30_BE15 | 1.00 | 266 | 28.20 | 1859.71 | 923.70 | 1.07 | 30.24 | 224 | 27.23 | 721.15 | 350.41 | 1.03 | 16.36 | 1274.11 | True |
| M15 | 1H_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_NOCOUNT | RR30_BE15 | 0.50 | 94 | 25.53 | 363.51 | 101.91 | 1.03 | 10.95 | 97 | 28.87 | 1167.96 | 1142.47 | 1.43 | 5.02 | 1244.38 | True |
| M15 | LTF_ORIGIN | RESWEEP_RECLAIM | LON+NY | H4_STRICT | RR30_BE15 | 1.00 | 89 | 23.60 | 512.10 | 188.80 | 1.03 | 10.20 | 97 | 24.74 | 1141.56 | 917.30 | 1.16 | 11.43 | 1106.10 | True |
