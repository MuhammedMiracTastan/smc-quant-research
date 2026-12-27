<!-- Tarih / Saat: 2026-11-29 16:19 (+03:00) -->
# Birleşik Çoklu Piyasa V3.6 İyileştirme Raporu (`MT5 + Binance BTCUSDT` · `M15`)

## 1. Test Kapsamı ve Maliyet Disiplini
- **Varlıklar:** MT5 (`USTEC`, `XAUUSD`, `EURUSD`, `GBPUSD` — Spread + Kayma + **`$7/lot` ECN**) + Binance Futures (`BTCUSDT` — Maker `%0.02`, Taker+Kayma `%0.08`, 8 saatlik Funding).
- **Risk:** Her işlem sabit `%0.5` (`$50` / `$10,000`).
- **V3.6 Düzeltmeleri:** (1) `1`-mumlu CISD yerine `6`-bar yapısal `MSS` + `Displacement` + zorunlu `FVG`; (2) `12:00–15:30` ölü saat bloğu; (3) Sadece major likidite (`Asia/London/PDH-PDL`); (4) Sürtünme koruması (`SL >= 1.0 ATR` MT5 / `>= %0.45` BTC).

## 2. Varlık Bazında TRAIN Liderleri (`TRAIN Net $` Seçimi → `BLIND OOS` Sonucu)
| Symbol | Model | Entry | Exit | TR_N | TR_Win% | TR_Raw$ | TR_Net$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_Net$ | OOS_PF | OOS_DD% | ALL_Net$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR20_BE15 | 189 | 37.57 | 1809.39 | 1340.28 | 1.26 | 3.88 | 167 | 36.53 | 981.52 | 473.54 | 1.10 | 7.24 | 1813.83 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | RR30_NOBE | 73 | 39.73 | 471.84 | 418.89 | 1.23 | 5.12 | 72 | 41.67 | 1103.53 | 1084.25 | 1.65 | 2.03 | 1503.15 |
| GBPUSD | V36_A_MSS_FVG_ALL | FVG_EDGE | RR25_NOBE | 72 | 36.11 | 914.27 | 798.47 | 1.36 | 3.30 | 79 | 29.11 | 38.99 | -272.32 | 0.91 | 6.50 | 526.16 |
| USTEC | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR30_NOBE | 146 | 34.25 | 463.97 | 146.07 | 1.03 | 10.02 | 250 | 33.60 | 535.41 | 98.65 | 1.01 | 9.80 | 244.72 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR20_NOBE | 154 | 45.45 | 2201.76 | 1807.86 | 1.42 | 3.31 | 211 | 33.65 | 154.01 | -609.40 | 0.92 | 11.63 | 1198.45 |

## 3. Hem `TRAIN > $0` Hem `BLIND OOS > $0` Geçen Tüm Konfigürasyonlar
| Symbol | Model | Entry | Exit | TR_N | TR_Win% | TR_Raw$ | TR_Net$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_Net$ | OOS_PF | OOS_DD% | ALL_Net$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR20_NOBE | 188 | 41.49 | 1772.06 | 1312.53 | 1.24 | 4.53 | 165 | 41.21 | 1291.35 | 805.29 | 1.16 | 8.50 | 2117.82 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR20_BE15 | 189 | 37.57 | 1809.39 | 1340.28 | 1.26 | 3.88 | 167 | 36.53 | 981.52 | 473.54 | 1.10 | 7.24 | 1813.83 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR25_NOBE | 182 | 37.36 | 1619.82 | 1161.09 | 1.20 | 4.80 | 162 | 36.42 | 1114.46 | 635.83 | 1.12 | 9.12 | 1796.93 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR30_NOBE | 147 | 38.78 | 1995.99 | 1549.47 | 1.33 | 5.84 | 196 | 30.10 | 924.37 | 179.39 | 1.03 | 13.64 | 1728.86 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | RR30_NOBE | 73 | 39.73 | 471.84 | 418.89 | 1.23 | 5.12 | 72 | 41.67 | 1103.53 | 1084.25 | 1.65 | 2.03 | 1503.15 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | PARTIAL_2R_3R | 182 | 38.46 | 1728.65 | 1261.61 | 1.26 | 3.51 | 162 | 35.80 | 577.71 | 76.32 | 1.02 | 8.39 | 1337.93 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | PARTIAL_2R_3R | 74 | 36.49 | 465.19 | 405.89 | 1.28 | 3.39 | 72 | 41.67 | 882.39 | 865.76 | 1.57 | 2.03 | 1271.66 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | RR25_NOBE | 73 | 39.73 | 246.34 | 192.35 | 1.11 | 5.15 | 72 | 43.06 | 1059.60 | 1043.00 | 1.65 | 2.03 | 1235.35 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR30_NOBE | 181 | 33.70 | 1256.13 | 789.26 | 1.13 | 8.07 | 159 | 33.33 | 832.14 | 351.15 | 1.06 | 9.88 | 1140.41 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | RR20_BE15 | 74 | 36.49 | 383.70 | 325.91 | 1.23 | 2.79 | 73 | 42.47 | 769.42 | 757.73 | 1.50 | 2.03 | 1083.64 |
| XAUUSD | V36_B_NY_ONLY_H4 | CONFIRM_CLOSE | RR20_NOBE | 73 | 41.10 | 207.57 | 158.28 | 1.09 | 3.52 | 73 | 45.21 | 836.87 | 826.23 | 1.53 | 2.03 | 984.51 |
| GBPUSD | V36_C_NY_H4_DISCOUNT | FVG_EDGE | RR25_NOBE | 15 | 60.00 | 687.08 | 666.25 | 3.23 | 1.83 | 13 | 38.46 | 209.62 | 197.95 | 1.48 | 1.50 | 864.20 |
| XAUUSD | V36_B_NY_ONLY_H4 | FVG_EDGE | RR20_NOBE | 39 | 38.46 | 115.95 | 77.21 | 1.07 | 1.89 | 49 | 46.94 | 703.71 | 697.68 | 1.62 | 2.18 | 774.90 |
| XAUUSD | V36_B_NY_ONLY_H4 | FVG_EDGE | RR20_BE15 | 40 | 35.00 | 157.32 | 118.70 | 1.11 | 1.89 | 49 | 42.86 | 571.23 | 563.37 | 1.52 | 2.18 | 682.07 |
| GBPUSD | V36_C_NY_H4_DISCOUNT | FVG_EDGE | RR20_NOBE | 15 | 60.00 | 494.88 | 474.00 | 2.58 | 1.86 | 13 | 38.46 | 90.77 | 75.06 | 1.18 | 1.57 | 549.06 |
| GBPUSD | V36_C_NY_H4_DISCOUNT | FVG_EDGE | RR30_NOBE | 15 | 40.00 | 301.90 | 279.10 | 1.62 | 1.89 | 13 | 38.46 | 269.53 | 261.52 | 1.64 | 1.49 | 540.62 |
| XAUUSD | V36_C_NY_H4_DISCOUNT | CONFIRM_CLOSE | RR25_NOBE | 15 | 40.00 | 173.99 | 165.14 | 1.49 | 2.18 | 25 | 36.00 | 186.18 | 180.87 | 1.29 | 1.38 | 346.01 |
| XAUUSD | V36_C_NY_H4_DISCOUNT | CONFIRM_CLOSE | RR30_NOBE | 15 | 40.00 | 239.08 | 230.68 | 1.68 | 2.17 | 25 | 32.00 | 122.51 | 114.91 | 1.18 | 1.61 | 345.59 |
| GBPUSD | V36_C_NY_H4_DISCOUNT | FVG_EDGE | PARTIAL_2R_3R | 15 | 40.00 | 290.58 | 268.04 | 1.89 | 1.90 | 13 | 30.77 | 61.29 | 45.80 | 1.11 | 2.53 | 313.84 |
| XAUUSD | V36_C_NY_H4_DISCOUNT | CONFIRM_CLOSE | RR20_NOBE | 15 | 46.67 | 227.24 | 220.06 | 1.75 | 1.58 | 25 | 36.00 | 43.59 | 37.82 | 1.06 | 1.42 | 257.88 |
| USTEC | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR30_NOBE | 146 | 34.25 | 463.97 | 146.07 | 1.03 | 10.02 | 250 | 33.60 | 535.41 | 98.65 | 1.01 | 9.80 | 244.72 |
| XAUUSD | V36_A_MSS_FVG_ALL | FVG_EDGE | RR20_BE15 | 75 | 32.00 | 185.50 | 93.95 | 1.05 | 4.96 | 65 | 35.38 | 121.19 | 91.14 | 1.05 | 3.21 | 185.10 |
| USTEC | V36_A_MSS_FVG_ALL | CONFIRM_CLOSE | RR30_NOBE | 80 | 32.50 | 191.02 | 55.82 | 1.02 | 6.12 | 112 | 33.93 | 247.45 | 62.12 | 1.02 | 7.07 | 117.94 |

## 4. Model Mimarisi Kıyaslaması (`V36_A` vs `B` vs `C` vs `D`)
| Model | Configs | Avg_TR_Net$ | Avg_OOS_Net$ | Dual_Pos_Count |
| --- | --- | --- | --- | --- |
| V36_A_MSS_FVG_ALL | 50 | -235.50 | -238.04 | 2 |
| V36_B_NY_ONLY_H4 | 50 | -179.90 | -24.48 | 7 |
| V36_C_NY_H4_DISCOUNT | 50 | 30.91 | 132.32 | 7 |
| V36_D_MAJOR_EXT_REV | 50 | -6.73 | -558.14 | 7 |

## 5. `TRAIN` İlk 15 Strateji (Tüm Piyasalar)
| Symbol | Model | Entry | Exit | TR_N | TR_Win% | TR_Raw$ | TR_Net$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_Net$ | OOS_PF | OOS_DD% | ALL_Net$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR20_NOBE | 154 | 45.45 | 2201.76 | 1807.86 | 1.42 | 3.31 | 211 | 33.65 | 154.01 | -609.40 | 0.92 | 11.63 | 1198.45 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | PARTIAL_2R_3R | 151 | 43.71 | 2171.08 | 1733.70 | 1.45 | 4.20 | 199 | 33.17 | 567.67 | -176.03 | 0.97 | 11.90 | 1557.66 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR25_NOBE | 149 | 41.61 | 2123.21 | 1714.70 | 1.38 | 6.73 | 205 | 31.22 | 539.10 | -237.58 | 0.97 | 12.77 | 1477.12 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR20_BE15 | 156 | 42.95 | 1999.34 | 1579.27 | 1.39 | 3.41 | 213 | 33.33 | 202.21 | -571.87 | 0.92 | 12.46 | 1007.40 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR30_NOBE | 147 | 38.78 | 1995.99 | 1549.47 | 1.33 | 5.84 | 196 | 30.10 | 924.37 | 179.39 | 1.03 | 13.64 | 1728.86 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR20_BE15 | 189 | 37.57 | 1809.39 | 1340.28 | 1.26 | 3.88 | 167 | 36.53 | 981.52 | 473.54 | 1.10 | 7.24 | 1813.83 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR20_NOBE | 188 | 41.49 | 1772.06 | 1312.53 | 1.24 | 4.53 | 165 | 41.21 | 1291.35 | 805.29 | 1.16 | 8.50 | 2117.82 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | PARTIAL_2R_3R | 182 | 38.46 | 1728.65 | 1261.61 | 1.26 | 3.51 | 162 | 35.80 | 577.71 | 76.32 | 1.02 | 8.39 | 1337.93 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR25_NOBE | 182 | 37.36 | 1619.82 | 1161.09 | 1.20 | 4.80 | 162 | 36.42 | 1114.46 | 635.83 | 1.12 | 9.12 | 1796.93 |
| GBPUSD | V36_A_MSS_FVG_ALL | FVG_EDGE | RR25_NOBE | 72 | 36.11 | 914.27 | 798.47 | 1.36 | 3.30 | 79 | 29.11 | 38.99 | -272.32 | 0.91 | 6.50 | 526.16 |
| EURUSD | V36_D_MAJOR_EXT_REV | CONFIRM_CLOSE | RR20_NOBE | 278 | 39.93 | 1259.97 | 789.78 | 1.10 | 6.19 | 279 | 38.71 | 673.71 | -51.93 | 0.99 | 13.78 | 737.85 |
| EURUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR30_NOBE | 181 | 33.70 | 1256.13 | 789.26 | 1.13 | 8.07 | 159 | 33.33 | 832.14 | 351.15 | 1.06 | 9.88 | 1140.41 |
| BTCUSDT | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR25_NOBE | 81 | 37.04 | 1062.11 | 783.83 | 1.28 | 3.94 | 117 | 31.62 | 261.69 | -248.66 | 0.94 | 9.66 | 535.18 |
| GBPUSD | V36_C_NY_H4_DISCOUNT | FVG_EDGE | RR25_NOBE | 15 | 60.00 | 687.08 | 666.25 | 3.23 | 1.83 | 13 | 38.46 | 209.62 | 197.95 | 1.48 | 1.50 | 864.20 |
| GBPUSD | V36_D_MAJOR_EXT_REV | FVG_EDGE | RR30_NOBE | 208 | 30.77 | 1041.19 | 634.06 | 1.09 | 8.65 | 185 | 24.86 | -1031.58 | -1505.69 | 0.78 | 20.27 | -871.63 |

## 6. Geçen Modellerin Yıllık İstikrar Dökümü (`2021–2026`)
### `EURUSD` — `V36_D_MAJOR_EXT_REV + FVG_EDGE + RR20_BE15`
| Year | Split | Trades | Win% | Raw$ | Net$ | PF | DD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2021 | TRAIN | 61 | 34.43 | 356.96 | 179.00 | 1.11 | 3.03 |
| 2022 | TRAIN | 68 | 36.76 | 704.95 | 568.68 | 1.34 | 2.86 |
| 2023 | TRAIN | 60 | 41.67 | 747.48 | 592.60 | 1.35 | 4.15 |
| 2024 | BLIND_OOS | 62 | 40.32 | 565.35 | 396.85 | 1.26 | 3.02 |
| 2025 | BLIND_OOS | 60 | 30.00 | 20.14 | -168.43 | 0.91 | 5.37 |
| 2026 | BLIND_OOS | 45 | 40.00 | 396.03 | 245.12 | 1.19 | 3.30 |
### `XAUUSD` — `V36_B_NY_ONLY_H4 + CONFIRM_CLOSE + RR30_NOBE`
| Year | Split | Trades | Win% | Raw$ | Net$ | PF | DD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2021 | TRAIN | 24 | 37.50 | -11.51 | -24.02 | 0.96 | 2.74 |
| 2022 | TRAIN | 20 | 35.00 | -57.84 | -74.15 | 0.87 | 2.87 |
| 2023 | TRAIN | 29 | 44.83 | 541.19 | 517.07 | 1.83 | 1.45 |
| 2024 | BLIND_OOS | 23 | 43.48 | 394.06 | 386.56 | 1.78 | 2.03 |
| 2025 | BLIND_OOS | 26 | 42.31 | 158.43 | 148.80 | 1.25 | 1.91 |
| 2026 | BLIND_OOS | 23 | 39.13 | 551.05 | 548.90 | 1.96 | 1.63 |
### `GBPUSD` — `V36_C_NY_H4_DISCOUNT + FVG_EDGE + RR25_NOBE`
| Year | Split | Trades | Win% | Raw$ | Net$ | PF | DD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2021 | TRAIN | 5 | 60.00 | 265.15 | 256.77 | 3.55 | 1.00 |
| 2022 | TRAIN | 3 | 100.00 | 259.59 | 255.70 | 99.00 | 0.00 |
| 2023 | TRAIN | 7 | 42.86 | 162.34 | 153.78 | 1.78 | 1.92 |
| 2024 | BLIND_OOS | 1 | 0.00 | -47.45 | -49.16 | 0.00 | 0.49 |
| 2025 | BLIND_OOS | 6 | 50.00 | 205.35 | 210.43 | 2.37 | 1.00 |
| 2026 | BLIND_OOS | 6 | 33.33 | 51.72 | 36.68 | 1.18 | 1.52 |
### `USTEC` — `V36_D_MAJOR_EXT_REV + CONFIRM_CLOSE + RR30_NOBE`
| Year | Split | Trades | Win% | Raw$ | Net$ | PF | DD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2022 | TRAIN | 50 | 38.00 | 281.81 | 181.31 | 1.14 | 3.31 |
| 2023 | TRAIN | 96 | 32.29 | 182.16 | -35.24 | 0.99 | 10.19 |
| 2024 | BLIND_OOS | 90 | 27.78 | -427.52 | -649.13 | 0.77 | 9.38 |
| 2025 | BLIND_OOS | 72 | 41.67 | 878.87 | 751.38 | 1.40 | 5.60 |
| 2026 | BLIND_OOS | 88 | 32.95 | 84.06 | -3.61 | 1.00 | 6.87 |
### `BTCUSDT` — `V36_D_MAJOR_EXT_REV + CONFIRM_CLOSE + RR30_NOBE`
| Year | Split | Trades | Win% | Raw$ | Net$ | PF | DD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2021 | TRAIN | 51 | 31.37 | -8.05 | -170.95 | 0.91 | 5.46 |
| 2022 | TRAIN | 56 | 51.79 | 1886.03 | 1770.67 | 2.34 | 1.48 |
| 2023 | TRAIN | 40 | 30.00 | 118.01 | -50.26 | 0.97 | 6.74 |
| 2024 | BLIND_OOS | 77 | 29.87 | 426.93 | 160.93 | 1.06 | 6.89 |
| 2025 | BLIND_OOS | 70 | 24.29 | -448.64 | -771.30 | 0.72 | 11.63 |
| 2026 | BLIND_OOS | 49 | 38.78 | 946.08 | 789.76 | 1.51 | 4.26 |
