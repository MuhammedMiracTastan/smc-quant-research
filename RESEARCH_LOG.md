<!-- Tarih / Saat: 2026-12-18 23:48 (+03:00) -->
# RESEARCH_LOG.md — Karar, İterasyon ve Forward-Test Arşivi

Bu dosya, `smc-quant-research` projesinde test edilen hipotezlerin neden kabul edilip neden reddedildiğini gerçek rapor rakamlarıyla kronolojik olarak kaydeder.

> **Ortak Veri & Maliyet Zemini:** `XAUUSD M5 -> TZ_NY M15` (`2021-01-03 18:00:00-05:00` → `2026-11-27 09:45:00-05:00`, `307.7` hafta, `138912` M15 barı; yerel CSV'de Aralık 2026 barı yok). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, ayrı `$10,000` bakiye. `XAUUSD` maliyet: medyan spread `0.080` + `$0.07` ECN + `$0.05` slip = `0.200` pt/oz. `USTEC` maliyet: `8.50` pt ECN | `3.00` pt Futures.

---

## Faz 0 — Zero-Strategy EDA (`quant_eda_xau_nq_report.md`)

**Amaç:** Strateji, SL/TP veya limit emri kurmadan ham fiyat olaylarının yönlü beklentisini ve maliyet üstü anlamlılığını ölçmek.

- **Kabul Edilen Yapısal Bulgular:**
  - `XAUUSD ASIA_HL_BREAK_NYAM +4b`: `N=1059`, `Mean_ATR=0.14`, `t=2.21` → NY AM oturumunda Asya kutu kırılım devamı birincil day-trade adayı seçildi.
  - `PDHL_1B_RECLAIM +4b`: `t=2.27`, ancak `Net_ECN_t=0.08` → ham istatistiksel tepki mevcut fakat ECN maliyeti sonrası tek başına zayıf (dar/dikkatli seçicilik gerekir).
  - `PDM_TOUCH_CONT +8b`: `t=2.10`.
  - Sabah bias → gün sonu (`16:00 NY`) yön kenarı:
    - `London_02:00_NY -> 16:00 NY`: `4H EMA t=2.52`, `1H EMA t=2.35`, `Midnight Open t=1.99` → `XAU Intraday Swing V1` araştırmasının temelini oluşturdu.
    - `NY_AM_08:30_NY -> 16:00 NY`: `1H EMA t=2.13`, `Midnight Open t=1.94`.
- **Reddedilen / İllüzyon Bulgular:**
  - `ASIA_HL_RECLAIM_NYAM` (`t=-1.44`): NY AM'de Asya ucu geri alımı ters çalışmaktadır.
  - `PDHL_BODY_ACCEPT__NYAM` (`SignMatch=False`): Train/OOS işaret tutarsızlığı.
  - `CLIMAX_20_FADE` (`SignMatch=False`): Büyük mum sonrası kör ters dönüşte dönem tutarlılığı yok.

---

## Faz 1 — `XAU Core Pro V1` (`v12_xau_core_report.md`)

**Hedef:** EDA bulgularına dayalı sade, düşük frekanslı ve yüksek simetrili `XAUUSD M15` çekirdek motoru.

- **KABUL — `SL_BAR+ATR12 · F_RVOL_090 · LOCK15_3R` (`SMC_XAU_Core_Pro_V1.pine`):**
  - `%1.0` Risk: `N=310` (`1.01/hf`), `Win%=46.45%`, `AvgSL%=0.223%`, `2R/3R/4R=33.2%/12.9%/0.0%`, `TR_Net=$4,289.87`, `OOS_Net=$4,669.14`, `ALL_Raw=$10,468.09`, `ALL_Net=$8,959.01`, `PF=1.48`, `MaxDD%=10.58%`, `AvgHoldH=2.16h`, `6/6` pozitif yıl.
  - Yıllık kırılım (`Net / Raw`): `2021: $478/$746 | 2022: $2,166/$2,550 | 2023: $1,646/$1,916 | 2024: $2,676/$2,875 | 2025: $564/$772 | 2026: $1,430/$1,609`.
  - `%0.5` Prop Risk: `ALL_Raw=$4,726.48`, `ALL_Net=$4,051.50`, `PF=1.49`, `MaxDD%=5.36%`, `6/6` yıl.
- **RET — Elenen Varyantlar:**
  - `C3_PDM_CONT`: 12 varyantın tamamı `BothPos=False` (`-$63.71` ila `-$2,118.91`).
  - `C4_PDHL_1B_REV`: `Close` girişleri `-$3,462 / -$3,951`; `FVG Edge RR1.5` `TR -$63.49 / OOS +$467.38` (`BothPos=False`).
  - Çıplak `CLOSE` kovalama: `C1_CLOSE` `TR -$515.39 / -$405.44 / -$2,989.94`.

---

## Faz 2 — `NQ ORB Pro V1` (`v10_nq_judas_master_report.md` & `v11_nq_stophunt_orb50_report.md`)

**Hedef:** `USTEC (NQ)` `M15 ORB15 (09:30–09:45 NY)` için `TZ_NY` düzeltmesi, Judas Flip ve stop-hunt koruması.

- **KABUL — `V11 T2_65_EXT_LOCK15_3R` (`SMC_NQ_SPX_ORB_Pro_V1.pine`):**
  - Parametre çerçevesi: `TZ_NY`, `D3 >= %0.15`, `Hibrit A1b Judas Flip`, `2R->+1.5R Kilit · 3R`, `2022–2026`.
  - `%1.0` Risk: `N=317` (`TR 117 Win 51.28%`, `OOS 200 Win 45.00%`), `ALL_Raw=$13,794.90`, `TR_ECN=$3,822.90 / OOS_ECN=$4,143.90 = $7,966.80`, `TR_Low=$5,883.80 / OOS_Low=$6,777.20 = $12,661.00`, `PF_ECN=1.39`, `MaxDD_E%=13.45%`, `MaxDD_L%=11.85%`, `AvgHoldH=2.40h`, `DblStopD=0`, `5/5` pozitif yıl (`ECN` ve `Low`).
  - `%0.5` Prop Referansı (`V10 HYB1_ORBPCT_65` / `V11 BASE_HYB1_T2_65`): `MaxDD_E%=6.17%–6.34%`, `MaxDD_L%=5.31%–5.51%`, `5/5` yıl.
  - İkinci Plan (`ORB50_EXT_LOCK15_3R`): `N=228`, `ALL_Raw=$8,817.20`, `ALL_ECN=$3,793.30`, `ALL_Low=$7,498.30`, `PF_ECN=1.26`, `MaxDD_E%=11.36%`, `MaxDD_L%=8.30%`, `4/5` ECN / `5/5` Low.
- **RET — Elenen Varyantlar:**
  - `D2a`, `A1a`, `A3`, `L1a`, `SH1b %50`, `SH2 10:15 NY`, `SH3 Re-Entry`, `RR 4.0 Fixed`.

---

## Faz 3 — `XAU Core Pro V2` (`v13_xau_core_v2_report.md`)

**Hedef:** `V1` çekirdek kalitesini bozmadan haftalık işlem sıklığını `~1.0/hf` seviyesinden `~2.4+/hf` bandına taşımak.

- **KABUL — `V2_C1FP+C2+M3A_K+M3B | Max3_Free | X_LOCK15_3R` (`SMC_XAU_Core_Pro_V2.pine`):**
  - `%1.0` Risk: `N=750` (`2.44/hf`), `Win%=46.67%`, `AvgSL%=0.238%`, `ALL_Raw=$31,414.11`, `TR_Net=$9,226.01`, `OOS_Net=$18,043.52`, `ALL_Net=$27,269.53`, `PF=1.46`, `MaxDD%=14.68%`, `MaxDailyDD%=2.04%`, `6/6` pozitif yıl.
  - Yıllık kırılım (`Net / Raw`): `2021: $1,150/$1,719 | 2022: $6,768/$7,899 | 2023: $1,308/$2,153 | 2024: $4,947/$5,603 | 2025: $2,763/$3,363 | 2026: $10,333/$10,676`.
  - `%0.5` Prop Risk: `ALL_Raw=$12,031.20`, `ALL_Net=$10,406.30`, `PF=1.46`, `MaxDD%=7.47%`, `6/6` yıl.
  - Prop-Safer Çıkış (`X_FIX_2R`): `N=752` (`2.44/hf`), `%1.0 Net=$23,617.43`, `PF=1.41`, `DD=13.34%`; `%0.5 Net=$9,400.70`, `DD=6.65%`.
  - Tekil Geçen Yeni Modüller:
    - `M3A_LON_BO [G_RVOL_KER_H1SP | X_LOCK15_4R]`: `N=272`, `0.88/hf`, `ALL_Net=$7,631.60`, `PF=1.46`, `5/6` yıl (`G_RVOL_KER`: `N=369`, `ALL_Net=$10,236.59`, `PF=1.42`, `DD=11.08%`).
    - `M3B_NY_PULL [G_RVOL_H1SP | X_LOCK15_3R]`: `N=368`, `1.20/hf`, `ALL_Net=$6,602.78`, `PF=1.34`, `5/6` yıl.
- **RET — Elenen Londra M15 Modülleri:**
  - `M2A_LON_PULL [G_RVOL | X_FIX_2R]`: `N=183`, `PF=0.92`, `ALL_Net=-$1,001.25`, `BothPos=False`.
  - `M2B_LON_SWP [G_RVOL_H1SP | X_STEP_4R]`: `N=319`, `PF=0.99`, `ALL_Net=-$260.66`, `OOS=-$2,181.16`, `BothPos=False`.

---

## Faz 4 — `XAU Intraday Swing V1` (`v14_xau_swing_report.md`)

**Hedef:** Faz 0 EDA'daki `London 02:00 NY -> 16:00 NY` sabah bias kenarını düşük frekanslı ve düşük korelasyonlu yan modüle dönüştürmek.

- **KABUL — `SW2_EQ50 | B_VOTE_2OF3+F_H1SP+W_02_05 | SL_H1_085 | T_1600 | E_TIME_ONLY` (`SMC_XAU_Intraday_Swing_V1.pine`):**
  - `%1.0` Risk: `N=83` (`0.27/hf`), `Win%=39.76%`, `AvgSL%=0.271%`, `Hold=7.13h`, `ALL_Raw=$7,932.09`, `TR_Net=$6,185.22`, `OOS_Net=$1,486.13`, `ALL_Net=$7,671.35`, `PF=2.39`, `MaxDD%=10.96%`, `6/6` pozitif yıl.
  - Yıllık kırılım (`Net / Raw`): `2021: $393/$449 | 2022: $1,618/$1,690 | 2023: $4,174/$4,250 | 2024: $1,022/$1,039 | 2025: $283/$313 | 2026: $181/$191`.
  - `%0.5` Prop Risk: `ALL_Raw=$3,535.15`, `ALL_Net=$3,416.53`, `PF=2.35`, `MaxDD%=5.37%`, `6/6` yıl.
  - Korelasyon (`vs XAU Core V1`): tüm günlerde `0.083` (`18` ortak aktif günde `0.582`).
  - Birleşik Portföy (`%0.5 Core V1 + %0.5 Swing V1`): `N=393`, `Net=$7,468.02`, `PF=1.70`, `MaxDD=5.33%`, `6/6` yıl.

---

## Faz 5 — `V13` Drawdown Otopsisi & FTMO 2-Step Phase 1 (`v13_dd_autopsy_report.md`)

**Hedef:** `XAU Core Pro V2` (`%1.0` risk) drawdown çukurlarının kök nedenlerini ve FTMO `%5` günlük / `%10` toplam DD uyumluluğunu ölçmek.

- **En Kötü DD Çukurları (`BASE_1.0%`):**
  - En kötü `TRAIN` DD: `2021-04-21 → 2021-09-02` (`-14.68%` IB / `-13.80%` CL, `-13.30R`, `11` ardışık SL).
  - En kötü `OOS` DD: `2025-06-04 → 2025-08-27` (`-13.68%` IB / `-13.56%` CL, `-11.92R`, `6` ardışık SL).
- **Kök Neden Bulguları:**
  - `08:15–08:45 NY` (ABD makro haber penceresi): `TR N=120, Win 40.0%, PF 1.08, DD_LossR -42.72R`; `OOS N=96, Win 36.5%, PF 1.17, DD_LossR -24.49R`.
  - Hem `TR` hem `OOS`'ta zayıf (`Both_Toxic`) alt-giriş: `M3A_FVG` (`TR PF 0.71 / -0.90R`, `OOS PF 0.93 / -0.27R`; `N=14`).
- **FTMO 2-Step Phase 1 Karşılaştırması:**

| Profil | `N` | `Win%` | `ALL_Net$` | `PF` | `MaxDD%` | `FTMO Roll_Pass` | `Roll_FailTot` | `Roll_FailDay` | Ort. Süre | `Boot_Pass` | `Boot_FailTot` | `p95_MaxDD` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `BASE_1.0%` | `750` | `46.67%` | `$27,269.53` | `1.46` | `14.68%` | `92.79%` | `5.11%` | `0.00%` | `97.8d / 47.9 trd` | `92.35%` | `6.00%` | `11.96%` |
| `T4_NO_0830_WIN` | `561` | `50.27%` | `$26,178.87` | `1.60` | `11.44%` | `92.66%` | `0.26%` | `—` | `98.0d / 35.3 trd` | `95.15%` | `1.95%` | `10.18%` |
| `H1_STEP_DD4` | `750` | `—` | `$18,005.84` | `1.48` | `9.43%` | `97.84%` | `0.00%` | `0.00%` | `135.8d / 66.6 trd` | `87.40%` | `0.75%` | `9.09%` |

*(Tüm profiller `6/6` pozitif yıl üretmiştir. `T4_NO_0830_WIN`: `TR $9,643.30 / OOS $16,535.57`.)*

---

## Referans Notu — `V4 Flex V11 C4` (`v11_xau_master_report.md`)

- Çok kademeli `SMC_ICT_NQ_XAU_V4_Flex.pine` referans performansı: `N=548`, `Win%=52.01%`, `ALL_Raw=$28,396.35`, `ALL_Net=$26,387.46`, `PF=1.84`, `%1.0 MaxDD=9.75%`, `%0.5 Net=$10,094.96` / `MaxDD=4.88%`, `6/6` yıl.

---

## Canlı FTMO Forward-Test Parite Günlüğü (Boş Şablon)

Canlı / Free Trial aşamasında hedef: `30–50` işlem boyunca sinyal paritesi, slippage ve disiplin skorunu kayıt altına almak.

| # | Tarih (NY) | Strateji | Yön | Planlanan Giriş | Gerçek Fill | Slippage | `SL%` | Lot | Çıkış | `Net R` | Backtest Eşleşme | Disiplin / Not |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 |  |  |  |  |  |  |  |  |  |  |  |  |
| 2 |  |  |  |  |  |  |  |  |  |  |  |  |
| 3 |  |  |  |  |  |  |  |  |  |  |  |  |
