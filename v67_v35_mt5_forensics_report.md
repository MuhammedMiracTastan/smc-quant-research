<!-- Tarih / Saat: 2026-11-29 16:15 (+03:00) -->
# MT5 V3.5 Checklist & Akıllı Trade Plan Forensics Raporu (`M15`)

## 1. Varsayımlar ve Gerçekçi MT5 Maliyetleri
- **Veri:** Gerçek MT5 `MQL5\Files\v6_data\` (`M5`'ten üretilmiş `M15` + kapalı `H1` & `D1`).
- **Maliyet:** Geçmiş bar-bazlı gerçek MT5 `Spread` + kayma + **`$7/lot` ECN komisyonu**, sabit **`%0.5` (`$50`)** risk.
- **Sıralama:** Strateji seçimi yalnızca **`TRAIN (≤ 2023)`** ile yapılır ve **`BLIND OOS (2024–2026)`** üzerinde kör test edilir. *(Not: Yerel MT5 veri setinde US500 olmadığından `SMT` hariç 5 checklist kriteriyle ölçülmüştür.)*

## 2. Varlık Bazında TRAIN Liderleri vs BLIND OOS
| Symbol | Entry | Exit | Filter | TR_N | TR_Win% | TR_Raw$ | TR_ECN$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_ECN$ | OOS_PF | OOS_DD% | ALL_ECN$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FVG_CE50 | RR25_NOBE | DUAL_ALL | 483 | 25.88 | -2413.87 | -4545.32 | 0.76 | 50.02 | 480 | 26.88 | -1483.50 | -4512.12 | 0.77 | 49.21 | -9057.44 |
| XAUUSD | CONFIRM_CLOSE | RR20_NOBE | DUAL_ALL | 530 | 31.32 | -1751.06 | -3000.90 | 0.84 | 39.43 | 446 | 30.94 | -2150.68 | -2556.36 | 0.82 | 28.55 | -5557.26 |
| GBPUSD | FVG_EDGE | RR30_BE15 | DUAL_ALL | 500 | 19.40 | -1536.95 | -3878.45 | 0.78 | 39.69 | 483 | 18.22 | -2643.27 | -5100.40 | 0.70 | 51.00 | -8978.86 |
| USTEC | CONFIRM_CLOSE | RR20_NOBE | DUAL_ALL | 321 | 31.46 | -1046.43 | -2928.04 | 0.75 | 33.79 | 545 | 34.50 | 571.92 | -1610.71 | 0.91 | 20.87 | -4538.75 |

## 3. Giriş Emri Türü Forensics (`FVG_EDGE` vs `FVG_CE50` vs `CONFIRM_CLOSE` · `RR20_BE15`)
| Symbol | Entry | Setups | Fill% | Missed% | Invalid% | Exp% | ALL_Raw$ | ALL_ECN$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| EURUSD | FVG_EDGE | 1073 | 94.78 | 2.05 | 0.28 | 0.65 | -3931.58 | -9469.79 |
| EURUSD | FVG_CE50 | 1077 | 92.85 | 3.62 | 0.09 | 0.74 | -4035.33 | -9546.92 |
| EURUSD | CONFIRM_CLOSE | 1050 | 97.90 | 0.00 | 0.00 | 0.00 | -5171.01 | -10729.38 |
| XAUUSD | FVG_EDGE | 1016 | 96.26 | 2.76 | 0.39 | 0.59 | -5195.45 | -7157.91 |
| XAUUSD | FVG_CE50 | 1020 | 93.04 | 6.18 | 0.29 | 0.49 | -5632.86 | -7554.05 |
| XAUUSD | CONFIRM_CLOSE | 996 | 100.00 | 0.00 | 0.00 | 0.00 | -5050.39 | -6962.16 |
| GBPUSD | FVG_EDGE | 1071 | 94.68 | 3.17 | 0.19 | 1.49 | -5678.11 | -10350.56 |
| GBPUSD | FVG_CE50 | 1081 | 91.67 | 6.11 | 0.19 | 1.11 | -5741.60 | -10331.38 |
| GBPUSD | CONFIRM_CLOSE | 1040 | 99.52 | 0.00 | 0.00 | 0.00 | -6657.95 | -11365.11 |
| USTEC | FVG_EDGE | 924 | 95.24 | 3.14 | 0.22 | 1.30 | -1416.30 | -6073.25 |
| USTEC | FVG_CE50 | 932 | 92.70 | 5.58 | 0.32 | 1.18 | -1945.19 | -6609.56 |
| USTEC | CONFIRM_CLOSE | 886 | 99.89 | 0.00 | 0.00 | 0.00 | -906.39 | -5455.80 |

## 4. `USTEC` Çıkış & `2R–3R Hold Zone` Ablasyonu (`FVG_EDGE + DUAL_ALL`)
| Symbol | Entry | Exit | Filter | TR_N | TR_Win% | TR_Raw$ | TR_ECN$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_ECN$ | OOS_PF | OOS_DD% | ALL_ECN$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| USTEC | FVG_EDGE | RR20_BE15 | DUAL_ALL | 336 | 27.38 | -1472.31 | -3649.33 | 0.69 | 39.10 | 544 | 30.33 | 56.01 | -2423.92 | 0.86 | 28.59 | -6073.25 |
| USTEC | FVG_EDGE | RR20_NOBE | DUAL_ALL | 328 | 31.40 | -1002.34 | -2953.55 | 0.76 | 33.16 | 533 | 33.40 | -108.70 | -2363.21 | 0.87 | 28.19 | -5316.76 |
| USTEC | FVG_EDGE | RR25_NOBE | DUAL_ALL | 322 | 27.02 | -1116.11 | -3114.97 | 0.76 | 37.10 | 517 | 29.01 | -4.99 | -2264.14 | 0.88 | 27.06 | -5379.12 |
| USTEC | FVG_EDGE | RR30_BE15 | DUAL_ALL | 327 | 19.27 | -1228.71 | -3610.16 | 0.70 | 40.83 | 532 | 22.93 | 1419.79 | -1222.97 | 0.93 | 17.56 | -4833.13 |
| USTEC | FVG_EDGE | PARTIAL_2R_3R | DUAL_ALL | 327 | 26.91 | -1420.23 | -3689.01 | 0.68 | 40.56 | 532 | 29.89 | 568.52 | -1970.76 | 0.89 | 24.52 | -5659.77 |

## 5. `XAUUSD` Çıkış & `2R–3R Hold Zone` Ablasyonu (`FVG_EDGE + DUAL_ALL`)
| Symbol | Entry | Exit | Filter | TR_N | TR_Win% | TR_Raw$ | TR_ECN$ | TR_PF | TR_DD% | OOS_N | OOS_Win% | OOS_Raw$ | OOS_ECN$ | OOS_PF | OOS_DD% | ALL_ECN$ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| XAUUSD | FVG_EDGE | RR20_BE15 | DUAL_ALL | 529 | 27.22 | -2347.08 | -3781.24 | 0.78 | 48.88 | 449 | 27.17 | -2848.36 | -3376.68 | 0.76 | 35.12 | -7157.91 |
| XAUUSD | FVG_EDGE | RR20_NOBE | DUAL_ALL | 518 | 30.31 | -2312.96 | -3598.97 | 0.80 | 48.11 | 440 | 30.45 | -2273.92 | -2705.72 | 0.81 | 29.34 | -6304.68 |
| XAUUSD | FVG_EDGE | RR25_NOBE | DUAL_ALL | 502 | 25.30 | -3029.22 | -4289.94 | 0.77 | 46.17 | 434 | 26.50 | -1926.08 | -2364.23 | 0.84 | 26.77 | -6654.17 |
| XAUUSD | FVG_EDGE | RR30_BE15 | DUAL_ALL | 512 | 17.19 | -3223.07 | -4684.62 | 0.72 | 51.53 | 443 | 19.86 | -2015.43 | -2539.58 | 0.82 | 27.36 | -7224.19 |
| XAUUSD | FVG_EDGE | PARTIAL_2R_3R | DUAL_ALL | 512 | 26.76 | -2930.92 | -4329.82 | 0.74 | 50.48 | 443 | 27.09 | -2480.42 | -3003.59 | 0.78 | 31.56 | -7333.40 |

## 6. Detaylı Zayıf Nokta Dökümü
### EURUSD Zayıf Nokta Analizi (`FVG_EDGE + RR20_BE15 + DUAL_ALL`)
**HTF Yön Uyumu vs Ters Yön:**
| Slice | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| HTF_ALIGNED | 495 | -6032.20 | 0.66 | 497 | -3696.77 | 0.79 |
| COUNTER_HTF | 16 | 293.30 | 1.79 | 9 | -34.12 | 0.89 |
**Seans Dağılımı (MT5 Sunucu Saati):**
| Session | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| 07:00-12:00_LDN | 220 | -2489.78 | 0.69 | 203 | -1670.13 | 0.77 |
| 12:00-15:30_MID | 148 | -1936.55 | 0.64 | 145 | -2627.14 | 0.56 |
| 15:30-20:00_NY | 139 | -1156.16 | 0.76 | 154 | 449.48 | 1.10 |
| 20:00-07:00_ASIA | 4 | -156.41 | 0.00 | 4 | 116.90 | 2.55 |
**Stop Genişliği (ATR Katı) Etkisi:**
| SL_ATR | Trades | Win% | Raw$ | ECN$ | PF |
| --- | --- | --- | --- | --- | --- |
| <1.0_ATR | 34 | 35.29 | 162.99 | -154.48 | 0.88 |
| 1.0-2.0_ATR | 651 | 26.57 | -3719.78 | -7902.03 | 0.68 |
| 2.0-3.5_ATR | 298 | 30.20 | -271.49 | -1244.44 | 0.87 |
| >3.5_ATR | 34 | 29.41 | -103.29 | -168.84 | 0.84 |
### XAUUSD Zayıf Nokta Analizi (`FVG_EDGE + RR20_BE15 + DUAL_ALL`)
**HTF Yön Uyumu vs Ters Yön:**
| Slice | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| HTF_ALIGNED | 503 | -4003.35 | 0.76 | 428 | -3592.30 | 0.73 |
| COUNTER_HTF | 26 | 222.12 | 1.30 | 21 | 215.63 | 1.43 |
**Seans Dağılımı (MT5 Sunucu Saati):**
| Session | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| 07:00-12:00_LDN | 178 | -2587.28 | 0.59 | 137 | -1138.33 | 0.74 |
| 12:00-15:30_MID | 165 | -442.23 | 0.91 | 138 | -890.62 | 0.79 |
| 15:30-20:00_NY | 186 | -751.73 | 0.87 | 173 | -1301.51 | 0.75 |
| 20:00-07:00_ASIA | 0 | 0.00 | 0.00 | 1 | -46.21 | 0.00 |
**Stop Genişliği (ATR Katı) Etkisi:**
| SL_ATR | Trades | Win% | Raw$ | ECN$ | PF |
| --- | --- | --- | --- | --- | --- |
| <1.0_ATR | 57 | 29.82 | -129.76 | -407.26 | 0.80 |
| 1.0-2.0_ATR | 620 | 25.16 | -4587.29 | -5979.80 | 0.71 |
| 2.0-3.5_ATR | 279 | 30.82 | -588.15 | -874.94 | 0.90 |
| >3.5_ATR | 22 | 31.82 | 109.76 | 104.09 | 1.21 |
### GBPUSD Zayıf Nokta Analizi (`FVG_EDGE + RR20_BE15 + DUAL_ALL`)
**HTF Yön Uyumu vs Ters Yön:**
| Slice | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| HTF_ALIGNED | 489 | -5442.95 | 0.69 | 466 | -5115.56 | 0.69 |
| COUNTER_HTF | 29 | 297.74 | 1.39 | 30 | -89.79 | 0.91 |
**Seans Dağılımı (MT5 Sunucu Saati):**
| Session | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| 07:00-12:00_LDN | 234 | -2270.03 | 0.72 | 198 | -2500.69 | 0.65 |
| 12:00-15:30_MID | 142 | -1021.54 | 0.79 | 153 | -2271.40 | 0.61 |
| 15:30-20:00_NY | 141 | -1801.90 | 0.64 | 142 | -467.50 | 0.90 |
| 20:00-07:00_ASIA | 1 | -51.74 | 0.00 | 3 | 34.23 | 1.55 |
**Stop Genişliği (ATR Katı) Etkisi:**
| SL_ATR | Trades | Win% | Raw$ | ECN$ | PF |
| --- | --- | --- | --- | --- | --- |
| <1.0_ATR | 51 | 41.18 | 806.12 | 411.98 | 1.26 |
| 1.0-2.0_ATR | 634 | 23.82 | -5617.38 | -9056.63 | 0.62 |
| 2.0-3.5_ATR | 299 | 29.10 | -481.28 | -1247.33 | 0.87 |
| >3.5_ATR | 30 | 23.33 | -385.57 | -458.57 | 0.46 |
### USTEC Zayıf Nokta Analizi (`FVG_EDGE + RR20_BE15 + DUAL_ALL`)
**HTF Yön Uyumu vs Ters Yön:**
| Slice | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| HTF_ALIGNED | 325 | -3538.12 | 0.69 | 529 | -2518.46 | 0.85 |
| COUNTER_HTF | 11 | -111.21 | 0.71 | 15 | 94.53 | 1.22 |
**Seans Dağılımı (MT5 Sunucu Saati):**
| Session | TR_N | TR_ECN$ | TR_PF | OOS_N | OOS_ECN$ | OOS_PF |
| --- | --- | --- | --- | --- | --- | --- |
| 07:00-12:00_LDN | 94 | -1309.97 | 0.64 | 155 | -362.26 | 0.93 |
| 12:00-15:30_MID | 100 | -737.30 | 0.79 | 156 | -1666.56 | 0.70 |
| 15:30-20:00_NY | 138 | -1454.86 | 0.68 | 225 | -433.79 | 0.93 |
| 20:00-07:00_ASIA | 4 | -147.20 | 0.00 | 8 | 38.69 | 1.17 |
**Stop Genişliği (ATR Katı) Etkisi:**
| SL_ATR | Trades | Win% | Raw$ | ECN$ | PF |
| --- | --- | --- | --- | --- | --- |
| <1.0_ATR | 48 | 29.17 | -50.86 | -556.22 | 0.70 |
| 1.0-2.0_ATR | 507 | 28.80 | -701.94 | -3861.78 | 0.78 |
| 2.0-3.5_ATR | 271 | 29.52 | -337.44 | -1184.91 | 0.86 |
| >3.5_ATR | 54 | 31.48 | -326.06 | -470.35 | 0.71 |
