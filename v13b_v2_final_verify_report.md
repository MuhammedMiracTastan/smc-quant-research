<!-- Tarih / Saat: 2026-12-18 23:58 (+03:00) -->
# `V13b` — `XAU Core Pro V2` Son Doğrulama ve FTMO 2-Step Raporu

> [!IMPORTANT]
> **Taban Parite Doğrulaması (`BASE_1.0%`):** `N=750`, `TR_Net=$9,226.01`, `OOS_Net=$18,043.52`, **`ALL_Net=$27,269.53`**, `PF=1.46`, **`MaxDD=14.68%`**, `MaxDailyDD=2.04%` (`6/6` yıl).
> **Doğrulama Kapısı (`6/6` Yıl & `PF >= 1.55` · Exact Pine News-Consume Paritesi):** **`PASS — Pine v6 Güncellemesi Onaylı`** (`V2_T4_CLEAN`: `PosYrs=6/6`, `PF=1.59`, `MaxDD=11.36%`, `FTMO Roll_Pass=94.16%`).
> **Veri & Maliyet Standardı:** `XAUUSD M5 -> TZ_NY M15` (`307.7` hafta), `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, `$10,000` ayrı bakiye, `Raw $0` + `$7/lot ECN + $0.05` kayma, aynı barda **ÖNCE SL**. Sıfır grid taraması.

## 1. Performans & Drawdown Özeti (5 Kesin Konfigürasyon)

| Variant | N | Tr/Wk | Win% | AvgSL% | TR_Net$ | OOS_Net$ | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | MaxDailyDD% | PosYrs | BothPos | Brake_Triggers | Brake_Trades |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BASE_1.0% | 750 | 2.44 | 46.67 | 0.24 | 9226.01 | 18043.52 | 31414.11 | 27269.53 | 1.46 | 14.68 | 2.04 | 6/6 | True | 0 | 0 (0.0%) |
| V2_T4 | 561 | 1.82 | 50.27 | 0.24 | 9643.30 | 16535.57 | 29581.86 | 26178.87 | 1.60 | 11.44 | 2.02 | 6/6 | True | 0 | 0 (0.0%) |
| V2_T4_CLEAN | 549 | 1.78 | 49.91 | 0.24 | 9337.72 | 15860.60 | 28501.25 | 25198.32 | 1.59 | 11.36 | 2.03 | 6/6 | True | 0 | 0 (0.0%) |
| V2_T4_H1 | 561 | 1.82 | 50.27 | 0.24 | 6299.68 | 12331.88 | 20968.88 | 18631.56 | 1.63 | 8.06 | 1.79 | 6/6 | True | 14 | 265 (47.2%) |
| V2_T4_CLEAN_H1 | 549 | 1.78 | 49.91 | 0.24 | 5855.97 | 10734.85 | 18835.97 | 16590.81 | 1.59 | 8.15 | 1.78 | 6/6 | True | 15 | 268 (48.8%) |

### 1B. Naif `08:45` Pencere Kaydırması Kontrolü (Haber Bayrağı Harcanmadan)

> `08:15–08:45 NY` penceresinde `seen_day` / `*Fired` bayrakları harcanmazsa `+126` bayat haber-sonrası işlem sızar (`PINE_V2_T4_CLEAN`: `N=675`, `PF=1.50`, `MaxDD=10.72%`, `|ΔPF|=0.09`, `|ΔMaxDD|=0.64pp`). Bu nedenle `SMC_XAU_Core_Pro_V2.pine`, `08:15–08:45 NY` içinde ilk tetiklenen kurulumların `*Fired` bayraklarını işlem/alert açmadan harcayan **tam `V2_T4_CLEAN` haber-tüketme paritesiyle** güncellenir.

| Variant | N | Tr/Wk | Win% | AvgSL% | TR_Net$ | OOS_Net$ | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | MaxDailyDD% | PosYrs | BothPos | Brake_Triggers | Brake_Trades |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PINE_V2_T4 | 676 | 2.20 | 49.26 | 0.25 | 8366.47 | 16152.26 | 28207.93 | 24518.72 | 1.49 | 11.63 | 2.00 | 6/6 | True | 0 | 0 (0.0%) |
| PINE_V2_T4_CLEAN | 675 | 2.19 | 49.19 | 0.25 | 9008.18 | 16288.11 | 29005.79 | 25296.29 | 1.50 | 10.72 | 2.03 | 6/6 | True | 0 | 0 (0.0%) |
| PINE_V2_T4_CLEAN_H1 | 675 | 2.19 | 49.19 | 0.25 | 4787.51 | 10098.93 | 17359.74 | 14886.44 | 1.45 | 7.60 | 1.63 | 6/6 | True | 18 | 354 (52.4%) |

## 2. `2021–2026` Yıllık Kırılımı (`V2_T4_CLEAN` ve `V2_T4_CLEAN_H1`)

### 2A. `V2_T4_CLEAN` (`%1.0` Sabit Risk · `08:45–11:30 NY` · `M3A_FVG` Kapalı)

| Year | N | Win% | Raw$ | Net$ | Yr_MaxDD% |
| --- | --- | --- | --- | --- | --- |
| 2021.00 | 88.00 | 54.55 | 1954.60 | 1520.40 | 6.91 |
| 2022.00 | 93.00 | 51.61 | 6681.29 | 5721.62 | 6.87 |
| 2023.00 | 94.00 | 43.62 | 2729.08 | 2095.70 | 9.43 |
| 2024.00 | 109.00 | 53.21 | 6533.09 | 6122.61 | 5.24 |
| 2025.00 | 89.00 | 44.94 | 3353.16 | 2780.69 | 10.53 |
| 2026.00 | 76.00 | 51.32 | 7250.03 | 6957.30 | 3.86 |

### 2B. `V2_T4_CLEAN_H1` (`H1_STEP_DD4`: `-%4.0 DD → %0.50` · `>-2.0% → %1.0`)

| Year | N | Win% | Raw$ | Net$ | Yr_MaxDD% |
| --- | --- | --- | --- | --- | --- |
| 2021.00 | 88.00 | 54.55 | 1337.85 | 1034.30 | 4.92 |
| 2022.00 | 93.00 | 51.61 | 4636.59 | 3914.91 | 5.14 |
| 2023.00 | 94.00 | 43.62 | 1278.55 | 906.76 | 6.48 |
| 2024.00 | 109.00 | 53.21 | 5700.77 | 5331.66 | 4.60 |
| 2025.00 | 89.00 | 44.94 | 2134.01 | 1836.88 | 7.28 |
| 2026.00 | 76.00 | 51.32 | 3748.19 | 3566.31 | 3.42 |

## 3. FTMO 2-Step Phase 1 (`$10,000` · `+%10` Hedef / `-%5` Günlük / `-%10` Toplam)

> **Rolling Start:** `1525` hafta içi başlangıç günü | **Block Bootstrap:** `2,000` simülasyon (`5` günlük bloklar, maks `250` işlem günü).

| Variant | Roll_Starts | Roll_Pass% | Roll_FailTot% | Roll_FailDay% | Roll_AvgPassDays | Roll_MedPassDays | Roll_AvgPassTrd | Boot_Pass% | Boot_FailTot% | Boot_FailDay% | Boot_p95_MaxDD% | Boot_AvgPassDays | Boot_MedPassDays | Boot_AvgPassTrd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BASE_1.0% | 1525 | 92.79 | 5.11 | 0.00 | 97.80 | 71.00 | 47.90 | 92.35 | 6.00 | 0.00 | 11.96 | 75.10 | 61.00 | 37.00 |
| V2_T4 | 1525 | 92.66 | 0.26 | 0.00 | 98.00 | 78.00 | 35.30 | 95.15 | 1.95 | 0.00 | 10.18 | 82.70 | 69.00 | 30.50 |
| V2_T4_CLEAN | 1525 | 94.16 | 0.26 | 0.00 | 97.50 | 79.00 | 34.50 | 94.65 | 2.20 | 0.00 | 10.31 | 83.80 | 70.00 | 30.30 |
| V2_T4_H1 | 1525 | 92.79 | 0.00 | 0.00 | 119.30 | 83.00 | 42.90 | 89.30 | 0.30 | 0.00 | 7.66 | 88.80 | 71.00 | 32.90 |
| V2_T4_CLEAN_H1 | 1525 | 94.10 | 0.00 | 0.00 | 119.00 | 82.00 | 42.00 | 89.00 | 0.30 | 0.00 | 7.67 | 90.00 | 72.00 | 32.60 |

### 3B. Naif `08:45` Pencere Kaydırması FTMO Referansı

| Variant | Roll_Starts | Roll_Pass% | Roll_FailTot% | Roll_FailDay% | Roll_AvgPassDays | Roll_MedPassDays | Roll_AvgPassTrd | Boot_Pass% | Boot_FailTot% | Boot_FailDay% | Boot_p95_MaxDD% | Boot_AvgPassDays | Boot_MedPassDays | Boot_AvgPassTrd |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PINE_V2_T4_CLEAN | 1525 | 92.79 | 0.00 | 0.00 | 91.40 | 72.00 | 41.00 | 93.20 | 3.90 | 0.00 | 11.21 | 81.00 | 68.00 | 36.10 |
| PINE_V2_T4_CLEAN_H1 | 1525 | 92.79 | 0.00 | 0.00 | 130.80 | 93.00 | 58.20 | 86.95 | 0.40 | 0.00 | 8.35 | 89.00 | 72.00 | 39.70 |
