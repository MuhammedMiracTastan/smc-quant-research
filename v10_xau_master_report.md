<!-- Tarih / Saat: 2026-12-17 17:06 (+03:00) -->
# `V10` `XAUUSD` Master Kantitatif Araştırma, Konsolidasyon, Hacim, Seans ve Kısa Süreli Scalp Raporu (`M15` & `M5`)

> **Kapsam & Kurallar:** Yalnızca `XAUUSD` · Sıfır lookahead · Gerçek tarihsel spread + kayma + `$7/lot` ECN (`Raw $0` yanında raporlanır) · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `$10,000` ayrı başlangıç sermayesi · `%1.0` dinamik risk · `V9.9` baz çizgisi (`T1..T3 + T5 %65 SL`, `LB=24`, `plan_sl_bars=6`, `Yapısal Havuz TP [1.5–3.0R]`, `+1.5R Kâr Kilidi [2+ Kapanış]`).

---

## 0. Faz 0 — Baz Doğrulama & Teknik Bugfix Tespiti

- **`V9.9` Baz Çizgisi (`V99_BASE_LOCK2CLS` — `M15`):**
  - `N = 537`, `Win% = 42.09%`, `ALL_Raw$ = +$6,871.66`, `TR_Net$ = +$4,286.21`, `OOS_Net$ = +$1,413.37`, `ALL_Net$ = +$5,699.57`, `MaxDD% = 16.57%`, `AvgHoldH = 3.24h`, `PosYrs = 5/6`.
- **`NO_BE` Referansı (`V99_REF_NOBE` — `M15`):**
  - `N = 535`, `Win% = 41.31%`, `ALL_Raw$ = +$8,568.39`, `TR_Net$ = +$6,017.41`, `OOS_Net$ = +$1,307.05`, `ALL_Net$ = +$7,324.46`, `MaxDD% = 17.61%`, `AvgHoldH = 3.53h`, `PosYrs = 5/6`.
- **Bileşen Ayrıştırması (`M15`):**
  - **`COMP_T1_T2_ONLY`:** `N = 254`, `Win% = 49.61%`, `ALL_Raw$ = +$6,524.78`, `TR_Net$ = +$2,329.94`, `OOS_Net$ = +$3,750.15`, `ALL_Net$ = +$6,080.10`, `MaxDD% = 9.65%`, `PosYrs = 6/6`.
  - **`COMP_T3_SOLO`:** `N = 119`, `Win% = 36.97%`, `TR_Net$ = +$843.69`, `OOS_Net$ = -$752.12`, `ALL_Net$ = +$91.57`, `MaxDD% = 11.19%`, `PosYrs = 3/6` → Filtresiz `T3` konsolidasyon dönemlerinde `OOS` performansını ve DD'yi bozuyor.
  - **`COMP_T5_SOLO`:** `N = 208`, `Win% = 36.54%`, `TR_Net$ = +$673.93`, `OOS_Net$ = -$969.51`, `ALL_Net$ = -$295.58`, `MaxDD% = 14.03%`, `PosYrs = 2/6`.
- **Teknik Hata (Bugfix):** [SMC_ICT_NQ_XAU_V4_Flex.pine](./SMC_ICT_NQ_XAU_V4_Flex.pine) içindeki `bool isNewDay = ta.change(time("D")) != 0` broker sunucu saatine göre sıfırlanıyordu (`TZ_NY` eksikliği). `year(time, TZ_NY)*10000 + month(time, TZ_NY)*100 + dayofmonth(time, TZ_NY)` değişimi ile `0` ek `request.security` harcamadan düzeltildi.

---

## 1. Faz Özeti — Tüm Kurallar ve Karar Etiketleri (`ADOPT-CANDIDATE` / `PROP-SAFER` / `REJECT`)

| Faz | Kural / Varyant | `N` | `Win%` | `ALL_Raw$` | `TR_Net$` | `OOS_Net$` | `ALL_Net$` | `MaxDD%` | `AvgHoldH` | `PosYrs` | Karar |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Faz 0** | `V99_BASE_LOCK2CLS` (`M15` Baz) | 537 | 42.09 | 6,871.66 | 4,286.21 | 1,413.37 | 5,699.57 | 16.57% | 3.24h | 5/6 | `BASE` |
| **Faz 1** | `KER10_025_AND_DV_T3` (`T3`: `KER10>=0.25` & `Vol>=0.80x`) | 498 | 43.98 | 8,153.68 | 4,685.95 | 2,419.30 | 7,105.25 | 14.20% | 3.27h | 5/6 | **`ADOPT-CANDIDATE`** *(Stack'te korundu)* |
| **Faz 1** | `T3_STRONG_SWP_PD50` (`T3` güçlü sweep `Q60` + `0.45 ATR`) | 526 | 42.78 | 7,842.84 | 5,111.75 | 1,569.70 | 6,681.46 | 14.98% | 3.22h | 5/6 | **`ADOPT-CANDIDATE`** *(Core Stack `C`)* |
| **Faz 1** | `H4_ATR_k020` (`|E20-E50| < 0.20*4H_ATR` → `FLAT`) | 511 | 42.27 | 7,107.40 | 4,554.64 | 1,421.39 | 5,976.03 | 16.10% | 3.25h | 5/6 | `ADOPT` *(Tekil)* → **Birleşik Stack'te ELENDİ** (`STK_B < STK_A`) |
| **Faz 1** | `T3_OFF` (`T3` tamamen kapalı) | 440 | 43.86 | 6,939.74 | 3,692.32 | 2,333.70 | 6,026.02 | 13.55% | 3.37h | 6/6 | **`PROP-SAFER`** |
| **Faz 1** | `H4_SLOPE_FLAT`, `H4_ATR_k025/035`, `KER/DV` on `T1/T2` | 425–509 | 40.2–42.5 | 2,985–7,058 | 1,980–4,552 | -95–1,618 | 2,985–5,931 | 14.9–18.5% | 3.10–3.23h | 4/6–5/6 | **`REJECT`** |
| **Faz 2** | `S1_DISP_075` (`SOLO T1`: `ds_disp_atr = 0.75` vs `0.50`) | 217 | 52.07 | 7,585.57 | 2,293.15 | 4,911.18 | 7,204.33 | 9.18% | 3.82h | 5/6 | **`ADOPT-CANDIDATE`** *(`T1` kalite ayarı, stack `0` kayıp)* |
| **Faz 2** | `RVOL >= 1.15/1.25/1.40` (`MSS`/`FVG`/`T1`/`T123`) | 347–482 | 38.6–41.6 | 1,957–5,324 | 1,960–4,115 | -776–1,042 | 1,185–4,349 | 12.9–19.9% | 3.03–3.24h | 3/6–5/6 | **`REJECT`** |
| **Faz 2** | `OB_FIRST_TOUCH` / `OB_WIN_6/8/10` (`SOLO T1`) | 125–196 | 49.5–52.8 | 4,623–5,342 | 910–1,135 | 3,455–3,923 | 4,372–5,045 | 6.24–9.22% | 3.65–4.06h | 5/6–6/6 | **`REJECT`** *(kâr düştü; `DD` azaldı)* |
| **Faz 3** | `SESS_COMEX_KEEP_LON` (`08:15–11:30 NY` + Std Lon) | 474 | 42.19 | 6,399.66 | 3,223.59 | 2,174.36 | 5,397.94 | 12.67% | 3.31h | 4/6 | **`PROP-SAFER`** (`DD -3.90%`, `OOS +$761`) |
| **Faz 3** | `ASIA_ADR` / `DAILY_ADR` / `CANCEL_PRE_SESS` / `NYPM` / `2BAR` | 327–621 | 38.5–44.3 | 979–7,046 | 1,844–4,525 | -1,508–1,201 | 337–5,667 | 12.6–20.2% | 2.79–3.58h | 2/6–5/6 | **`REJECT`** |
| **Faz 4** | `F4_SCALP_FVG_XAU_15R` (`M15` Solo: `Asia 18-02 / Lon 02-05`, `FVG Edge`, `0.12 ATR` SL, `1.5R`) | 381 | 46.98 | 4,057.76 | 2,081.75 | 1,047.18 | 3,128.94 | 13.76% | 2.79h | 4/6 | **`ADOPT-CANDIDATE`** *(Stack: `+$11,029.35`, `DD -1.44%`)* |
| **Faz 4** | `C_MAX1SESS_COOL2_SHOCK2` (`1/seans` + `2b SL cool` + `2.5x ATR 2b şok`) | 498 | 42.97 | 7,603.56 | 4,790.56 | 1,687.83 | 6,478.39 | 13.99% | 3.29h | 5/6 | **`ADOPT-CANDIDATE`** (`DD -2.58%`) |
| **Faz 4** | `SHOCK_25ATR_2B` (`>2.5x ATR` şok mumu 2 bar engeli) | 516 | 42.83 | 7,188.23 | 4,722.82 | 1,310.53 | 6,033.36 | 14.33% | 3.27h | 5/6 | **`PROP-SAFER`** (`DD -2.24%`) |
| **Faz 4** | `STAG_4B/6B/8B` / `HARD_3H/4H` / `SL_COOL` tek başına | 531–549 | 40.0–44.2 | 3,055–6,777 | 1,531–4,453 | -456–1,413 | 1,794–5,615 | 13.9–17.9% | 1.99–3.25h | 3/6–5/6 | **`REJECT`** |
| **Faz 4** | `M15` `CLOSE` / `ENGULF` Scalp & **`M5` Scalp (11 varyant tamamı)** | 655–3,964 | 36.5–43.5 | -9,619–1,847 | -9,436–2,127 | -6,711–1,202 | -15,835–-604 | 31.1–94.6% | 0.79–3.30h | 0/6–2/6 | **`REJECT`** *(`M5` spread+ECN altında ezildi)* |

---

## 2. Faz 5 — Birleşik Stack Doğrulama Sonuçları (`LOCK_2CLS` & `NO_BE`)

Tekil olarak `ADOPT-CANDIDATE` çıkan kuralların birleşik performansını doğrulamak için yapılan `v10_xau_master_verify.py` testi net sonuç verdi:

1. **Pure `T1..T3 + T5` Core Yükseltmeleri (Scalp olmadan):**
   - **`STK_C_A_PLUS_T3STRONG`** (`KER10 >= 0.25` & `Vol >= 0.80x` on `T3` + `T3 Strong Sweep` + `ds_disp_atr = 0.75`):
     - `LOCK_2CLS`: `N = 493`, `Win% = 44.22%`, `ALL_Raw$ = +$8,492.59`, `TR_Net$ = +$4,804.92 (+$518.71)`, `OOS_Net$ = +$2,651.02 (+$1,237.65)`, `ALL_Net$ = +$7,455.94 (+$1,756.37)`, `MaxDD% = 13.41% (-3.16%)`.
     - `NO_BE`: `ALL_Raw$ = +$10,169.19`, `ALL_Net$ = +$9,078.46 (+$1,754.00)`, `MaxDD% = 14.13% (-3.48%)`.
   - **`STK_D_A_PLUS_MAX1_SHK2`** (`KER10+Vol on T3` + `ds_disp_atr=0.75` + `Max 1/seans` + `2b SL Cool` + `>2.5x ATR Shock 2b`):
     - `LOCK_2CLS`: `N = 459`, `ALL_Net$ = +$7,109.84`, **`MaxDD% = 11.13% (-5.44%)`**, **`PosYrs = 6/6`**.
   - *Elendi (`Combined Drop`):* **`H4_ATR_k020`** tekil `ADOPT` olsa da `STK_A` üzerine eklendiğinde (`STK_B`) hem `TR` hem `OOS` toplamını düşürdüğü için (`$7,105.25 → $6,696.95`; `NO_BE` `TR -$59.77`) Pine'a zorunlu kural olarak alınmadı.

2. **Tam Birleşik Stack (`M15` Session Reversal Scalp Dahil):**
   - **`FULL_F_PLUS_SCALP_XAU`** (`KER10+Vol on T3` + `ds_disp_atr = 0.75` + `>2.5x ATR Shock 2b` + `M15 Session Scalp FVG Edge [XAU_SPEC, 0.12x ATR SL, 1.5R TP]`):
     - **`LOCK_2CLS`:** `N = 702`, `Win% = 47.15%`, `ALL_Raw$ = +$15,897.87` (`+$9,026`), `TR_Net$ = +$9,680.00 (+$5,393.79)`, `OOS_Net$ = +$4,454.69 (+$3,041.32)`, `ALL_Net$ = +$14,134.69 (+$8,435.12)`, `MaxDD% = 12.44% (-4.13%)`, `AvgHoldH = 2.97h`, **`PosYrs = 6/6`**.
     - **`NO_BE`:** `N = 700`, `ALL_Raw$ = +$18,287.77`, `TR_Net$ = +$11,401.46`, `OOS_Net$ = +$5,036.09`, `ALL_Net$ = +$16,437.54 (+$9,113.08)`, `MaxDD% = 12.44% (-5.17%)`, **`PosYrs = 6/6`**.
   - **`PROP_COMEX_FULL_F_SCALP`** (Üzerine `COMEX 08:15–11:30 NY` penceresi eklendiğinde):
     - **`LOCK_2CLS`:** `N = 651`, `Win% = 47.16%`, `ALL_Raw$ = +$15,346.13`, `TR_Net$ = +$9,323.34 (+$5,037.13)`, `OOS_Net$ = +$4,391.87 (+$2,978.50)`, `ALL_Net$ = +$13,715.22 (+$8,015.65)`, **`MaxDD% = 10.35% (-6.22%)`**, **`PosYrs = 6/6`**.

---

## 3. TradingView Pine v6 (`SMC_ICT_NQ_XAU_V4_Flex.pine`) Entegrasyon Kararı

`M5` üzerinde hiçbir `Session Reversal Scalp` varyantı pozitif çıkmadığı için (`0/11` `BothPos`), `SMC_XAU_M5_Scalp_V1.pine` tarafına ekstra kural eklenmesine gerek kalmamıştır (mevcut `V8.5` korundu). Buna karşılık `M15` tarafında birleşik doğrulamayı geçen şu **5 somut iyileştirme** `0` ek `request.security` (`2` sabit) ile [SMC_ICT_NQ_XAU_V4_Flex.pine](./SMC_ICT_NQ_XAU_V4_Flex.pine) dosyasına açılıp kapatılabilir `input` ayarları olarak entegre edilir:

1. **`isNewDay` `TZ_NY` Bugfix:** `ta.change(time("D"))` yerine `year/month/dayofmonth(time, TZ_NY)` değişimi.
2. **`T3` Konsolidasyon Kilidi (`KER10 < 0.25` veya `Vol Ratio < 0.80`) + Opsiyonel `T3` Güçlü Sweep Filtresi:** Yalnızca `T3` sinyallerini chop ortamında bloklar (`T1/T2` korunur).
3. **`T1` OB İtki Kalibrasyonu (`ds_disp_atr = 0.75`):** `T1` OB doğruluk oranını `%50.43 → %52.07` bandına çeker (`T2` yedeklediği için toplam fırsattan kayıp olmaz).
4. **Şok Mumu Soğuması (`> 2.5x ATR` gövde sonrası 2 bar blok) & Opsiyonel COMEX Prop Penceresi (`08:15–11:30 NY`):** Büyük haber/spike barlarının hemen ardından kör girişleri durdurur ve `MaxDD`'yi `%10.35–%12.44` bandına indirir.
5. **`T6 · M15 Seans H/L Scalp` (`Asia 18:00–02:00 NY / London 02:00–05:00 NY` Sweep → `MSS(Q60) + FVG Edge`, Dar `0.12x ATR` SL, `1.5R` TP):** `V9.9` stack net kârını `$5,699.57 → $14,134.69` (`+%148`) çıkarırken ortalama işlem süresini `2.97h`'e ve DD'yi `%12.44`'e indirir.

---

## İlgili Faz Raporları
- Faz 0 & 1: [v10_xau_chop_t3_report.md](./v10_xau_chop_t3_report.md)
- Faz 2: [v10_xau_t1_vol_ob_report.md](./v10_xau_t1_vol_ob_report.md)
- Faz 3: [v10_xau_sessions_adr_report.md](./v10_xau_sessions_adr_report.md)
- Faz 4: [v10_xau_scalp_duration_report.md](./v10_xau_scalp_duration_report.md)
- Faz 5 Birleşik Veri: [v10_xau_combined_verify.md](./v10_xau_combined_verify.md)
