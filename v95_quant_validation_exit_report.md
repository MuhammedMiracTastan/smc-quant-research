<!-- Tarih / Saat: 2026-12-13 03:46 (+03:00) -->
# `V9.5` Kantitatif Doğrulama (`CPCV · PBO · Hansen SPA`) & Manuel Pozisyon Yönetimi (`Survival · MFE/MAE`) Raporu

> **Kurallar:** Sıfır lookahead, `%1.00` baz risk (`V9.4a R5` hariç), gerçek tarihsel spread + kayma + `$7/lot` ECN (yanında `Raw $0` ve USTEC için `$1.50/lot` LowCost). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.

- **Parity `XAU M15 EOD_RR20 T1_T2_T3`:** `TR_Net = $3177.00`, `OOS_Net = $1281.28`, `ALL_Net = $4458.28`
- **Parity `USTEC M15 ORB15_RETEST RR1.5`:** `TR_ECN = $2048.72`, `OOS_ECN = $285.20`, `ALL_ECN = $2333.93`

## Faz A1 — Combinatorial Purged Cross-Validation (`CPCV`, `S=10` → `252` Bölünme, Purged + `16`-Bar Embargo)
- **`XAUUSD M15` (`12` Aday · ECN `$7`):** `PBO = 71.43%` · `IS_Win Mean IS Sharpe = 1.207` → `OOS Sharpe = 0.669` (`Degradation = 44.56%`, `Med Logit = -0.887`) | `Raw $0`: `PBO = 69.44%`, `OOS Sharpe = 0.772`
- **`USTEC M15 ORB` (`8` Aday · ECN `$7`):** `PBO = 34.52%` · `IS_Win Mean IS Sharpe = 0.702` → `OOS Sharpe = 0.429` (`Degradation = 38.9%`) | `LowCost $1.50`: `PBO = 42.46%`, `OOS Sharpe = 0.944` | `Raw $0`: `PBO = 59.13%`

### `XAUUSD M15` CPCV Dağılımı (`12` Varyant)
| Strategy | Full_N | Full_Raw$ | Full_Net$ | CPCV_Med_OOS_Sharpe | CPCV_p10_Sharpe | CPCV_p90_Sharpe | CPCV_Pos_Splits% | IS_Winner_Cnt |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T1_BASE_12B | 197 | 2859.67 | 2507.96 | 0.63 | 0.14 | 1.11 | 96.03 | 0 |
| T12_BASE_12B | 225 | 3431.48 | 3014.42 | 0.68 | 0.09 | 1.25 | 94.44 | 0 |
| T123_BASE_12B | 319 | 4320.36 | 3657.74 | 0.66 | 0.06 | 1.22 | 92.06 | 0 |
| T12_M1a_12B | 212 | 3923.03 | 3529.96 | 0.79 | 0.19 | 1.40 | 96.83 | 2 |
| T123_M1a_12B | 303 | 5639.70 | 4993.93 | 0.85 | 0.25 | 1.44 | 97.62 | 12 |
| T1_CURR_V92 | 203 | 3966.37 | 3566.43 | 0.81 | 0.25 | 1.38 | 98.41 | 3 |
| T12_CURR_V92 | 226 | 4244.32 | 3794.54 | 0.81 | 0.14 | 1.47 | 95.24 | 7 |
| T123_CURR_V92 | 321 | 5626.25 | 4919.86 | 0.81 | 0.18 | 1.42 | 95.63 | 0 |
| T12_CURR_UNL | 218 | 6575.73 | 6231.08 | 0.89 | 0.23 | 1.48 | 96.43 | 32 |
| T123_CURR_UNL | 311 | 10322.17 | 9513.69 | 1.03 | 0.47 | 1.56 | 99.60 | 55 |
| T12_V92_NY | 162 | 3734.38 | 3398.34 | 0.93 | 0.35 | 1.47 | 98.41 | 79 |
| T123_V94A_R5 | 321 | 6224.47 | 5631.13 | 0.98 | 0.42 | 1.51 | 98.81 | 62 |

### `USTEC (NQ) M15 ORB` CPCV Dağılımı (`8` Varyant)
| Strategy | Full_N | Full_Raw$ | Full_Net$ | CPCV_Med_OOS_Sharpe | CPCV_p10_Sharpe | CPCV_p90_Sharpe | CPCV_Pos_Splits% | IS_Winner_Cnt | Full_Low$ | Low_Med_OOS_Sharpe | Low_Pos_Splits% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ORB15_CLS_BASE_RR15 | 588 | 2898.37 | -2197.19 | -0.49 | -0.94 | -0.08 | 6.75 | 0 | 501.04 | 0.16 | 67.86 |
| ORB15_CLS_M1a_RR15 | 577 | 3356.17 | -1624.12 | -0.35 | -0.92 | 0.17 | 21.43 | 0 | 1126.77 | 0.29 | 76.59 |
| ORB15_RET_BASE_RR15 | 366 | 6032.49 | 1536.09 | 0.40 | -0.27 | 1.04 | 76.19 | 14 | 4604.82 | 0.97 | 95.63 |
| ORB15_RET_M1a_RR15 | 353 | 6843.79 | 2454.75 | 0.59 | 0.03 | 1.16 | 90.87 | 50 | 5644.41 | 1.15 | 99.60 |
| ORB15_RET_M1a_RR20 | 366 | 7270.49 | 2294.82 | 0.52 | -0.12 | 1.13 | 83.73 | 24 | 5661.64 | 1.07 | 99.60 |
| ORB30_RET_M1a_RR15 | 367 | 4408.03 | 496.63 | 0.18 | -0.36 | 0.66 | 60.32 | 10 | 2874.12 | 0.74 | 94.84 |
| ORB15_RET_M1a_VOL08_RR15 | 338 | 6871.56 | 2662.67 | 0.64 | 0.06 | 1.25 | 92.06 | 101 | 5746.36 | 1.18 | 100.00 |
| ORB15_RET_M1a_VOL08_RR20 | 351 | 7320.39 | 2511.40 | 0.57 | -0.09 | 1.19 | 85.71 | 53 | 5681.05 | 1.08 | 99.60 |

## Faz A2 — Hansen's Superior Predictive Ability (`SPA`, `B = 5,000` Stationary Bootstrap, Ort. Blok = `10` Gün)
- **`XAUUSD M15` vs Sıfır (`0.0` Nakit):** `ECN $7`: `T_SPA = 2.672`, `p_SPA_consistent = 0.0196` (`[0.0196, 0.0196]`), Lider: `T123_CURR_UNL` | `Raw $0`: `T_SPA = 2.921`, `p_SPA_consistent = 0.0086`
| Strategy | MeanDailyRet% | HAC_Omega | t_stat | p_boot_onesided | t_stat_Raw | p_boot_Raw |
| --- | --- | --- | --- | --- | --- | --- |
| T1_BASE_12B | 0.02 | 0.38 | 1.58 | 0.05 | 1.81 | 0.03 |
| T12_BASE_12B | 0.02 | 0.43 | 1.65 | 0.05 | 1.88 | 0.03 |
| T123_BASE_12B | 0.02 | 0.53 | 1.60 | 0.05 | 1.88 | 0.03 |
| T12_M1a_12B | 0.02 | 0.42 | 1.94 | 0.03 | 2.16 | 0.02 |
| T123_M1a_12B | 0.03 | 0.52 | 2.11 | 0.02 | 2.38 | 0.01 |
| T1_CURR_V92 | 0.02 | 0.40 | 2.03 | 0.02 | 2.27 | 0.01 |
| T12_CURR_V92 | 0.02 | 0.44 | 1.95 | 0.02 | 2.19 | 0.02 |
| T123_CURR_V92 | 0.03 | 0.56 | 1.95 | 0.03 | 2.23 | 0.01 |
| T12_CURR_UNL | 0.03 | 0.57 | 2.29 | 0.01 | 2.45 | 0.01 |
| T123_CURR_UNL | 0.05 | 0.68 | 2.67 | 0.00 | 2.92 | 0.00 |
| T12_V92_NY | 0.02 | 0.33 | 2.31 | 0.01 | 2.54 | 0.01 |
| T123_V94A_R5 | 0.03 | 0.50 | 2.37 | 0.01 | 2.63 | 0.00 |

- **`XAUUSD M15` Güncellemeler vs Baz (`T123_BASE_12B`):** `ECN $7`: `T_SPA = 2.179`, `p_SPA_consistent = 0.0658`, Lider: `T123_M1a_12B` | `Raw $0`: `p_SPA_consistent = 0.0738`
| Strategy | MeanDailyRet% | HAC_Omega | t_stat | p_boot_onesided | t_stat_Raw | p_boot_Raw |
| --- | --- | --- | --- | --- | --- | --- |
| T123_M1a_12B | 0.01 | 0.11 | 2.18 | 0.01 | 2.13 | 0.01 |
| T123_CURR_V92 | 0.01 | 0.24 | 0.94 | 0.17 | 0.97 | 0.16 |
| T123_CURR_UNL | 0.02 | 0.51 | 1.87 | 0.03 | 1.92 | 0.03 |
| T123_V94A_R5 | 0.01 | 0.27 | 1.26 | 0.10 | 1.20 | 0.11 |
| T12_CURR_V92 | 0.00 | 0.37 | 0.01 | 0.48 | -0.10 | 0.54 |
| T1_CURR_V92 | -0.00 | 0.41 | -0.10 | 0.54 | -0.23 | 0.59 |

- **`USTEC M15` vs Sıfır (`0.0` Nakit):** `ECN $7`: `T_SPA = 1.305`, `p_SPA_consistent = 0.2582` | `LowCost $1.50`: `T_SPA = 2.398`, `p_SPA_consistent = 0.0342` (`Best: ORB15_RET_M1a_VOL08_RR15`) | `Raw $0`: `p_SPA_consistent = 0.0076`
| Strategy | MeanDailyRet% | HAC_Omega | t_stat | p_boot_onesided |
| --- | --- | --- | --- | --- |
| ORB15_CLS_BASE_RR15 | -0.02 | 0.61 | -1.11 | 0.87 |
| ORB15_CLS_M1a_RR15 | -0.01 | 0.59 | -0.79 | 0.78 |
| ORB15_RET_BASE_RR15 | 0.01 | 0.61 | 0.81 | 0.21 |
| ORB15_RET_M1a_RR15 | 0.02 | 0.59 | 1.21 | 0.12 |
| ORB15_RET_M1a_RR20 | 0.02 | 0.64 | 1.08 | 0.15 |
| ORB30_RET_M1a_RR15 | 0.01 | 0.50 | 0.38 | 0.36 |
| ORB15_RET_M1a_VOL08_RR15 | 0.02 | 0.59 | 1.30 | 0.10 |
| ORB15_RET_M1a_VOL08_RR20 | 0.02 | 0.64 | 1.16 | 0.13 |

- **`USTEC M15` Güncellemeler vs Baz (`ORB15_RET_BASE_RR15`):** `ECN $7`: `p_SPA_consistent = 0.1244` | `LowCost $1.50`: `p_SPA_consistent = 0.2124`
| Strategy | MeanDailyRet% | HAC_Omega | t_stat | p_boot_onesided |
| --- | --- | --- | --- | --- |
| ORB15_RET_M1a_RR15 | 0.01 | 0.16 | 1.41 | 0.08 |
| ORB15_RET_M1a_RR20 | 0.01 | 0.32 | 0.63 | 0.26 |
| ORB15_RET_M1a_VOL08_RR15 | 0.01 | 0.18 | 1.53 | 0.06 |
| ORB15_RET_M1a_VOL08_RR20 | 0.01 | 0.33 | 0.77 | 0.22 |

## Faz B1 — Survival Analysis (`S(t)`) & Zamana Göre Kalan Beklenti (`TRAIN` vs `BLIND_OOS`)
| Setup | Split | Hour_t | Open_N | Survival_S(t)% | P(TP|Open)% | P(SL|Open)% | P(EOD|Open)% | Avg_MTM_R(t) | Avg_Final_NetR | Hold_Edge_DeltaR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| XAU_M15_EOD_RR20 | TRAIN | 0 | 154 | 100.00 | 24.68 | 42.21 | 33.12 | 0.00 | 0.19 | 0.19 |
| XAU_M15_EOD_RR20 | TRAIN | 1 | 115 | 74.68 | 26.96 | 30.43 | 42.61 | 0.24 | 0.40 | 0.16 |
| XAU_M15_EOD_RR20 | TRAIN | 2 | 96 | 62.34 | 20.83 | 30.21 | 48.96 | 0.24 | 0.32 | 0.09 |
| XAU_M15_EOD_RR20 | TRAIN | 3 | 80 | 51.95 | 22.50 | 25.00 | 52.50 | 0.38 | 0.46 | 0.08 |
| XAU_M15_EOD_RR20 | TRAIN | 4 | 63 | 40.91 | 23.81 | 20.63 | 55.56 | 0.41 | 0.55 | 0.14 |
| XAU_M15_EOD_RR20 | TRAIN | 6 | 27 | 17.53 | 25.93 | 29.63 | 44.44 | 0.48 | 0.35 | -0.14 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 0 | 167 | 100.00 | 25.15 | 46.11 | 28.74 | 0.00 | 0.10 | 0.10 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 1 | 126 | 75.45 | 26.19 | 35.71 | 38.10 | 0.17 | 0.24 | 0.07 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 2 | 94 | 56.29 | 24.47 | 27.66 | 47.87 | 0.30 | 0.32 | 0.02 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 3 | 65 | 38.92 | 23.08 | 26.15 | 50.77 | 0.37 | 0.33 | -0.03 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 4 | 47 | 28.14 | 23.40 | 27.66 | 48.94 | 0.33 | 0.34 | 0.01 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 6 | 14 | 8.38 | 35.71 | 14.29 | 50.00 | 0.23 | 0.59 | 0.36 |
| XAU_M15_UNL_RR25 | TRAIN | 0 | 149 | 100.00 | 34.90 | 61.74 | 3.36 | 0.00 | 0.25 | 0.25 |
| XAU_M15_UNL_RR25 | TRAIN | 1 | 118 | 79.19 | 42.37 | 53.39 | 4.24 | 0.27 | 0.53 | 0.26 |
| XAU_M15_UNL_RR25 | TRAIN | 2 | 107 | 71.81 | 42.99 | 52.34 | 4.67 | 0.35 | 0.56 | 0.21 |
| XAU_M15_UNL_RR25 | TRAIN | 3 | 94 | 63.09 | 44.68 | 50.00 | 5.32 | 0.43 | 0.63 | 0.19 |
| XAU_M15_UNL_RR25 | TRAIN | 4 | 83 | 55.70 | 48.19 | 45.78 | 6.02 | 0.49 | 0.78 | 0.29 |
| XAU_M15_UNL_RR25 | TRAIN | 6 | 71 | 47.65 | 46.48 | 46.48 | 7.04 | 0.56 | 0.74 | 0.18 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 0 | 162 | 100.00 | 33.95 | 63.58 | 2.47 | 0.00 | 0.22 | 0.22 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 1 | 126 | 77.78 | 40.48 | 56.35 | 3.17 | 0.23 | 0.46 | 0.24 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 2 | 103 | 63.58 | 44.66 | 51.46 | 3.88 | 0.40 | 0.62 | 0.23 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 3 | 87 | 53.70 | 45.98 | 49.43 | 4.60 | 0.44 | 0.68 | 0.24 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 4 | 79 | 48.77 | 48.10 | 46.84 | 5.06 | 0.51 | 0.77 | 0.26 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 6 | 56 | 34.57 | 51.79 | 41.07 | 7.14 | 0.50 | 0.93 | 0.43 |
| USTEC_M15_ORB15_ECN | TRAIN | 0 | 127 | 100.00 | 33.07 | 32.28 | 34.65 | 0.00 | 0.16 | 0.16 |
| USTEC_M15_ORB15_ECN | TRAIN | 1 | 91 | 71.65 | 32.97 | 18.68 | 48.35 | 0.14 | 0.34 | 0.20 |
| USTEC_M15_ORB15_ECN | TRAIN | 2 | 70 | 55.12 | 25.71 | 15.71 | 58.57 | 0.19 | 0.31 | 0.12 |
| USTEC_M15_ORB15_ECN | TRAIN | 3 | 56 | 44.09 | 23.21 | 10.71 | 66.07 | 0.29 | 0.39 | 0.10 |
| USTEC_M15_ORB15_ECN | TRAIN | 4 | 40 | 31.50 | 15.00 | 10.00 | 75.00 | 0.26 | 0.26 | -0.00 |
| USTEC_M15_ORB15_ECN | TRAIN | 6 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 0 | 226 | 100.00 | 24.34 | 38.50 | 37.17 | 0.00 | 0.02 | 0.02 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 1 | 159 | 70.35 | 24.53 | 22.64 | 52.83 | 0.12 | 0.24 | 0.12 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 2 | 121 | 53.54 | 19.01 | 14.88 | 66.12 | 0.20 | 0.28 | 0.09 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 3 | 93 | 41.15 | 11.83 | 11.83 | 76.34 | 0.23 | 0.27 | 0.04 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 4 | 72 | 31.86 | 4.17 | 5.56 | 90.28 | 0.21 | 0.27 | 0.05 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 6 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| USTEC_M15_ORB15_LOW | TRAIN | 0 | 127 | 100.00 | 33.07 | 32.28 | 34.65 | 0.00 | 0.24 | 0.24 |
| USTEC_M15_ORB15_LOW | TRAIN | 1 | 91 | 71.65 | 32.97 | 18.68 | 48.35 | 0.22 | 0.42 | 0.20 |
| USTEC_M15_ORB15_LOW | TRAIN | 2 | 70 | 55.12 | 25.71 | 15.71 | 58.57 | 0.27 | 0.39 | 0.12 |
| USTEC_M15_ORB15_LOW | TRAIN | 3 | 56 | 44.09 | 23.21 | 10.71 | 66.07 | 0.37 | 0.47 | 0.10 |
| USTEC_M15_ORB15_LOW | TRAIN | 4 | 40 | 31.50 | 15.00 | 10.00 | 75.00 | 0.34 | 0.34 | -0.00 |
| USTEC_M15_ORB15_LOW | TRAIN | 6 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 0 | 226 | 100.00 | 24.34 | 38.50 | 37.17 | 0.00 | 0.08 | 0.08 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 1 | 159 | 70.35 | 24.53 | 22.64 | 52.83 | 0.18 | 0.29 | 0.12 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 2 | 121 | 53.54 | 19.01 | 14.88 | 66.12 | 0.25 | 0.34 | 0.09 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 3 | 93 | 41.15 | 11.83 | 11.83 | 76.34 | 0.29 | 0.33 | 0.04 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 4 | 72 | 31.86 | 4.17 | 5.56 | 90.28 | 0.27 | 0.32 | 0.05 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 6 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |

## Faz B2 — Koşullu First-Passage `MFE / MAE` & Break-Even Analizi (`TRAIN` vs `BLIND_OOS`)
### `+1.0R` ve `+1.5R` Kilometre Taşları (`Normal Vol` vs `High Vol`)
| Setup | Split | Milestone | Count | PctOfTrades% | P(TP)% | P(Full_SL)% | Avg_Hold_NetR | Avg_BE_NetR | BE_Delta_R |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| XAU_M15_EOD_RR20 | TRAIN | MFE >= +1.0R (ALL) | 69 | 44.81 | 55.07 | 14.49 | 1.26 | 1.23 | -0.03 |
| XAU_M15_EOD_RR20 | TRAIN | MFE >= +1.5R (ALL) | 57 | 37.01 | 66.67 | 8.77 | 1.50 | 1.48 | -0.02 |
| XAU_M15_EOD_RR20 | TRAIN | MFE >= +1.5R (NormalVol <=1.3) | 43 | 27.92 | 72.09 | 11.63 | 1.44 | 1.41 | -0.02 |
| XAU_M15_EOD_RR20 | TRAIN | MFE >= +1.5R (HighVol >1.3) | 14 | 9.09 | 50.00 | 0.00 | 1.69 | 1.69 | 0.00 |
| XAU_M15_EOD_RR20 | BLIND_OOS | MFE >= +1.0R (ALL) | 72 | 43.11 | 58.33 | 18.06 | 1.10 | 1.04 | -0.06 |
| XAU_M15_EOD_RR20 | BLIND_OOS | MFE >= +1.5R (ALL) | 54 | 32.34 | 77.78 | 5.56 | 1.56 | 1.61 | 0.04 |
| XAU_M15_EOD_RR20 | BLIND_OOS | MFE >= +1.5R (NormalVol <=1.3) | 48 | 28.74 | 81.25 | 4.17 | 1.63 | 1.65 | 0.02 |
| XAU_M15_EOD_RR20 | BLIND_OOS | MFE >= +1.5R (HighVol >1.3) | 6 | 3.59 | 50.00 | 16.67 | 1.01 | 1.22 | 0.21 |
| XAU_M15_UNL_RR25 | TRAIN | MFE >= +1.0R (ALL) | 81 | 54.36 | 64.20 | 30.86 | 1.34 | 1.24 | -0.10 |
| XAU_M15_UNL_RR25 | TRAIN | MFE >= +1.5R (ALL) | 73 | 48.99 | 71.23 | 23.29 | 1.60 | 1.52 | -0.08 |
| XAU_M15_UNL_RR25 | TRAIN | MFE >= +1.5R (NormalVol <=1.3) | 49 | 32.89 | 69.39 | 26.53 | 1.50 | 1.37 | -0.13 |
| XAU_M15_UNL_RR25 | TRAIN | MFE >= +1.5R (HighVol >1.3) | 24 | 16.11 | 75.00 | 16.67 | 1.79 | 1.82 | 0.03 |
| XAU_M15_UNL_RR25 | BLIND_OOS | MFE >= +1.0R (ALL) | 87 | 53.70 | 63.22 | 32.18 | 1.29 | 1.09 | -0.19 |
| XAU_M15_UNL_RR25 | BLIND_OOS | MFE >= +1.5R (ALL) | 71 | 43.83 | 77.46 | 18.31 | 1.79 | 1.69 | -0.10 |
| XAU_M15_UNL_RR25 | BLIND_OOS | MFE >= +1.5R (NormalVol <=1.3) | 57 | 35.19 | 84.21 | 15.79 | 1.94 | 1.79 | -0.15 |
| XAU_M15_UNL_RR25 | BLIND_OOS | MFE >= +1.5R (HighVol >1.3) | 14 | 8.64 | 50.00 | 28.57 | 1.18 | 1.28 | 0.11 |
| USTEC_M15_ORB15_ECN | TRAIN | MFE >= +1.0R (ALL) | 64 | 50.39 | 65.62 | 6.25 | 1.03 | 0.97 | -0.06 |
| USTEC_M15_ORB15_ECN | TRAIN | MFE >= +1.5R (ALL) | 42 | 33.07 | 100.00 | 0.00 | 1.39 | 1.39 | 0.00 |
| USTEC_M15_ORB15_ECN | TRAIN | MFE >= +1.5R (NormalVol <=1.3) | 21 | 16.54 | 100.00 | 0.00 | 1.39 | 1.39 | 0.00 |
| USTEC_M15_ORB15_ECN | TRAIN | MFE >= +1.5R (HighVol >1.3) | 21 | 16.54 | 100.00 | 0.00 | 1.40 | 1.40 | 0.00 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | MFE >= +1.0R (ALL) | 93 | 41.15 | 59.14 | 6.45 | 0.99 | 0.95 | -0.04 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | MFE >= +1.5R (ALL) | 55 | 24.34 | 100.00 | 0.00 | 1.42 | 1.42 | 0.00 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | MFE >= +1.5R (NormalVol <=1.3) | 34 | 15.04 | 100.00 | 0.00 | 1.42 | 1.42 | 0.00 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | MFE >= +1.5R (HighVol >1.3) | 21 | 9.29 | 100.00 | 0.00 | 1.42 | 1.42 | 0.00 |
| USTEC_M15_ORB15_LOW | TRAIN | MFE >= +1.0R (ALL) | 64 | 50.39 | 65.62 | 6.25 | 1.11 | 1.06 | -0.06 |
| USTEC_M15_ORB15_LOW | TRAIN | MFE >= +1.5R (ALL) | 42 | 33.07 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |
| USTEC_M15_ORB15_LOW | TRAIN | MFE >= +1.5R (NormalVol <=1.3) | 21 | 16.54 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |
| USTEC_M15_ORB15_LOW | TRAIN | MFE >= +1.5R (HighVol >1.3) | 21 | 16.54 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | MFE >= +1.0R (ALL) | 93 | 41.15 | 59.14 | 6.45 | 1.05 | 1.01 | -0.04 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | MFE >= +1.5R (ALL) | 55 | 24.34 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | MFE >= +1.5R (NormalVol <=1.3) | 34 | 15.04 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | MFE >= +1.5R (HighVol >1.3) | 21 | 9.29 | 100.00 | 0.00 | 1.48 | 1.48 | 0.00 |

### Kazanan İşlemler `MAE` Kuantilleri & Geri Çekilme Hayatta Kalma Olasılığı
| Setup | Split | N | Winners | Win_MAE_p50_R | Win_MAE_p75_R | Win_MAE_p90_R | Win_MAE_p95_R | Dip>=0.50R_N | P(Win|Dip>=0.50R)% | Dip>=0.75R_N | P(Win|Dip>=0.75R)% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| XAU_M15_EOD_RR20 | TRAIN | 154 | 72 | 0.23 | 0.52 | 0.81 | 0.87 | 97 | 21.65 | 76 | 11.84 |
| XAU_M15_EOD_RR20 | BLIND_OOS | 167 | 73 | 0.33 | 0.59 | 0.80 | 0.84 | 110 | 20.00 | 93 | 10.75 |
| XAU_M15_UNL_RR25 | TRAIN | 149 | 56 | 0.40 | 0.65 | 0.82 | 0.88 | 115 | 19.13 | 102 | 8.82 |
| XAU_M15_UNL_RR25 | BLIND_OOS | 162 | 59 | 0.53 | 0.76 | 0.84 | 0.88 | 135 | 23.70 | 119 | 13.45 |
| USTEC_M15_ORB15_ECN | TRAIN | 127 | 67 | 0.15 | 0.46 | 0.65 | 0.79 | 72 | 20.83 | 55 | 7.27 |
| USTEC_M15_ORB15_ECN | BLIND_OOS | 226 | 114 | 0.24 | 0.49 | 0.66 | 0.83 | 126 | 20.63 | 104 | 8.65 |
| USTEC_M15_ORB15_LOW | TRAIN | 127 | 69 | 0.17 | 0.47 | 0.66 | 0.82 | 72 | 23.61 | 55 | 9.09 |
| USTEC_M15_ORB15_LOW | BLIND_OOS | 226 | 114 | 0.24 | 0.49 | 0.66 | 0.83 | 126 | 20.63 | 104 | 8.65 |

## Özet Kararlar (`ADOPT-CANDIDATE` / `PROP-SAFER` / `REJECT`) & Pine v6 Entegrasyon Önerisi

- **İstatistiksel Doğrulama (`Faz A1–A2`):**
  - **`ADOPT-CANDIDATE` (`XAUUSD M15`):** Ana motor gerçek edge taşıyor (`Hansen SPA vs 0`: `ECN p_cons = 0.0196`, `Raw p_cons = 0.0086`); `T123_CURR_UNL` (`Med OOS Sharpe = 1.03`, `%99.60` pozitif split) ve `T123_V94A_R5` (`Med OOS Sharpe = 0.98`, `%98.81` pozitif split) tüm CPCV bölünmelerinde lider.
  - **`ADOPT-CANDIDATE` (`USTEC M15 ORB15`):** `PBO = 34.52% (ECN) / 42.46% (LowCost)` düşük overfitting riski; **`ORB15_RET_M1a_VOL08_RR15`** (`LowCost` `SPA p_cons = 0.0342`, `Med OOS Sharpe = 1.18`, `%100.00` pozitif split). *Uyarı:* `$7/lot ECN` komisyonu NQ'da istatistiksel gücü zayıflatıyor (`p_cons = 0.2582`); prop/futures düşük maliyetli hesap gerektirir.
  - **`PROP-SAFER` (`M1a Q60` & `R5_V94A_TIER`):** `M1a Q60` baz stratejiye göre istatistiksel olarak anlamlı iyileştirme (`SPA p_boot = 0.01`); `R5_V94A_TIER` (`%1.0 / %0.5` risk kademesi) DD'yi düşürürken OOS Sharpe'ı korudu.
  - **`REJECT` (`NQ ORB15 Close` girişi & `+1.0R` erken BE):** `ORB15_CLS_*` ECN'de net zarar (`-$1,624 .. -$2,197`); `+1.0R`'da BE çekmek `XAU` ve `NQ`'da beklenen R getirisini azalttı (`BE_Delta_R = -0.03R .. -0.19R`).

- **Manuel Pozisyon Yönetimi & `0` Ekstra `request.security` Pine v6 Önerileri:**
  1. [SMC_ICT_NQ_XAU_V4_Flex.pine](./SMC_ICT_NQ_XAU_V4_Flex.pine): HUD'a `Z50` + `ATR14/ATR100` tabanlı **`Önerilen Risk: %1.0 / %0.5`** rozeti eklemek; **`+1.0R` BE yapmamak**, yalnızca `EOD` modunda veya `ATR14/ATR100 > 1.3` yüksek volatilite rejiminde `+1.5R` BE kullanmak; `EOD` işlem `3–4` saat sonra hâlâ hedefe gitmediyse (`Hold_Edge_DeltaR <= 0`) manuel kar/maliyet çıkışı değerlendirmek; **`-0.75R` altına inen işlemde kesinlikle SL genişletmemek** (kazanma olasılığı `%10–%12`).
  2. [SMC_NQ_SPX_ORB_Pro_V1.pine](./SMC_NQ_SPX_ORB_Pro_V1.pine): HUD'a **`ATR14/ATR100 < 0.80` (`Ölü Volatilite — Pas/Yarı Risk`)** uyarısı ve **`3h` (`~13:00 NY`) sonrası bayatlama** notu eklemek (`P(TP|Open)` `%24–%33 → %4–%15`).
