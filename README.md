<!-- Tarih / Saat: 2026-12-19 01:22 (+03:00) -->
# smc-quant-research — XAUUSD & USTEC (NQ) Kantitatif İşlem Araştırma Portföyü

`XAUUSD` ve `USTEC (NQ)` piyasalarında **Zero-Strategy EDA (sıfır strateji ham veri keşfi)** ile gürültüyü eleyip prop-firm uyumlu, kurallı ve nedensel sistematik işlem stratejileri geliştirme ve forward-test doğrulama deposu.

> Aktif kullanım TradingView grafiklerinde sade işlem planı kutuları (`Entry / SL / Lock / 2R–3R`) ve MT5/Prop lot hesaplayıcı ile manuel/yarı-sistemik karar desteğine odaklıdır. MT5 EA otomasyonu ve OpenMarket (`.ts`) portları arşivde tutulmaktadır.

---

## Forensic Audit Update (11Y Real M1 Bid/Ask + True Backward Blind OOS): Both Strategies REJECTED

> **Important Transparency Notice:** The original MT5 M5/M15 backtests listed in Section 2 below are preserved strictly as **historical research records**. Independent 11-year (`2016–2026`) real Dukascopy Bid+Ask M1 forensic auditing executed via [`quant-strategy-lab`](https://github.com/MuhammedMiracTastan/quant-strategy-lab) **rejected both strategies** — neither is deployed to live or funded capital.

| Strategy | Legacy M5/M15 Claim | Real M1 Ask Reference | True Backward Blind OOS | Full 11Y (`2016–2026`) | Root Cause | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| **XAU Core Pro V2** (`V2_T4_CLEAN`, `LOCK15_3R`, `1.0%`) | `PF 1.59–1.60`, `+$25,198` (`$26,179` T4) | `2021–26 ECN7`: `N=600`, `PF 1.13`, `+$5,458`, `BE 0.93 bps/side` | `2016–20`: `0.0x PF 0.76 (-$5,205)` · `1.0x ECN7 PF 0.58 (-$7,506)`, `0/5 yrs` | `N=1,090`, `PF 0.77 (-$6,252)`, `DSR 0.000`, `MaxUW >3,925d` | Legacy `v13` `SL_BEFORE_FILL` bug (`68–122` hidden `-1R` losses) + regime overfit + low-vol `Spread/SL` drag | **`REJECTED (Archived for Research Transparency)`** |
| **NQ ORB Pro V1 / V11** (`T2_65`, `LOCK15_3R`, `1.0%`) | `PF 1.39`, `+$7,967` ECN (`+$12,661` Low) | `2022–26 FTMO$0`: `N=432`, `PF 1.29`, `+$11,046` (`Low$1.5`: `PF 1.24`, `+$8,690`) | `2016–21`: `0.0x PF 0.92 (-$2,314)` · `FTMO$0 PF 0.77 (-$5,335)`, `1/6 yrs` | `N=943`, `FTMO$0 PF 1.00 (-$188)`, `DSR 0.001`, `MaxUW 3,644d` (`Low$1.5`: `PF 0.87, -$4,156`) | Legacy `v11` `SL_BEFORE_FILL` bug (`30–73` hidden `-1R` losses) + regime overfit (`9/9` tercile sign flip; `44.8%` of `2022–26` net from `2024`) + low-price `Spread/SL` drag | **`REJECTED (Archived for Research Transparency)`** |

- **Full 11Y Forensic Audit Reports:**
  - [`reports/forensic_audits/xau_core_v2_forensic_report.md`](reports/forensic_audits/xau_core_v2_forensic_report.md)
  - [`reports/forensic_audits/nq_orb_v1_forensic_report.md`](reports/forensic_audits/nq_orb_v1_forensic_report.md)
- **Audit Engine:** [`quant-strategy-lab`](https://github.com/MuhammedMiracTastan/quant-strategy-lab) (hybrid C++20/Python side-aware Bid/Ask M1 simulator, conservative same-M1-bar priorities, DSR/BH-FDR, Breakeven Slippage, and C++20 `10,000`-iter Circular Block Bootstrap).

---

## 1. Metodoloji & Anti-Overfitting Protokolü

- **Sıfır Lookahead & Nedensel MTF Hizalama:** Ham M5 barları `Europe/Athens -> UTC -> America/New_York (TZ_NY, DST uyumlu)` zaman dilimine çevrilir. `M15`, `H1`, `H4` ve `D1` barları `label='left', closed='left'` kuralıyla üretilir ve `htf_close_ts <= ltf_ts` koşuluyla birleştirilir.
- **Muhafazakâr Dolum Varsayımı:** Aynı barda hem Stop Loss (SL) hem Take Profit (TP) seviyesine temas edildiğinde işlem istisnasız **önce SL** sayılır.
- **Kör OOS Ayrımı:**
  - `TRAIN`: `<= 2023-12-31`
  - `BLIND OOS`: `>= 2024-01-01`
  - Sermaye: Her strateji için ayrı `$10,000` başlangıç bakiyesi (`%1.0` baz risk; prop referansı olarak `%0.5` riskte `MaxDD%`).
- **Veri Kapsamı:** Yerel `XAUUSD M5 -> TZ_NY M15` serisi `2021-01-03 18:00:00-05:00` → `2026-11-27 09:45:00-05:00` (`307.7` hafta, `138912` M15 barı) aralığını kapsar. Yerel CSV dışa aktarımında Aralık 2026 barı bulunmamaktadır.
- **Gerçekçi Maliyet Eşikleri (Tradability Hurdle):**
  - **`XAUUSD`:** Medyan spread `0.080` + `$0.07` ECN + `$0.05` kayma = **`0.200` pt/oz** (`Raw $0` ile yan yana raporlanır).
  - **`USTEC (NQ)`:** Medyan spread `1.00` + `$7.00` ECN + `0.50` kayma = **`8.50` pt ECN** | **`3.00` pt Futures** (`$1.50/lot` + spread + `0.50` kayma; `Raw $0` ile yan yana raporlanır).
- **Pine v6 Güvenliği:** Sıfır repaint (`[1] + lookahead_on`), sınırlı `request.security` (`XAU Core: 2`, `NQ ORB / Swing: 3`), `TZ_NY` seans yönetimi.

---

## 2. Final Strateji Portföyü (Doğrulanmış Backtest Özeti)

> _Tarihsel Arşiv Notu: Aşağıdaki tablo orijinal MT5 M5/M15 faz çıktılarını korur. `XAU Core Pro V2` ve `NQ ORB Pro V1 / V11`, yukarıdaki **Forensic Audit Update** kapsamında 11 yıllık gerçek M1 Bid/Ask kör OOS denetiminden **geçemeyip reddedilmiştir**._

Aşağıdaki tüm metrikler proje içi rapor dosyalarından birebir alınmıştır (`$10,000` ayrı bakiye, `$7/lot` ECN dahil):

| Strateji | Dosya | Dönem / Yıl | `N` | Haftalık | `Win%` | `PF` | ECN `Net$` (`%1.0`) | `Raw$` (`%1.0`) | `MaxDD%` (`%1.0`) | `MaxDD%` (`%0.5`) |
|---|---|---|---|---|---|---|---|---|---|---|
| **XAU Core Pro V1** | `SMC_XAU_Core_Pro_V1.pine` | `2021–2026` (`6/6`) | `310` | `1.01/hf` | `46.45%` | `1.48` | `$8,959.01` | `$10,468.09` | `10.58%` | `5.36%` |
| **XAU Core Pro V2** (`X_LOCK15_3R`) | `SMC_XAU_Core_Pro_V2.pine` | `2021–2026` (`6/6`) | `750` | `2.44/hf` | `46.67%` | `1.46` | `$27,269.53` | `$31,414.11` | `14.68%` | `7.47%` |
| **NQ ORB Pro V1** (`T2_65_EXT_LOCK15_3R`) | `SMC_NQ_SPX_ORB_Pro_V1.pine` | `2022–2026` (`5/5`) | `317` | — | `TR 51.28% / OOS 45.00%` | `1.39` | `$7,966.80` *(Low: `$12,661.00`)* | `$13,794.90` | `13.45%` *(Low: `11.85%`)* | `6.17%–6.34%` *(Low: `5.31%–5.51%`)* |
| **XAU Intraday Swing V1** | `SMC_XAU_Intraday_Swing_V1.pine` | `2021–2026` (`6/6`) | `83` | `0.27/hf` | `39.76%` | `2.39` | `$7,671.35` | `$7,932.09` | `10.96%` | `5.37%` |

### Ek Portföy ve Referans Notları

- **XAU Core Pro V1 (`%0.5` Prop Risk):** `ALL_Raw=$4,726.48`, `ALL_Net=$4,051.50`, `PF=1.49`, `MaxDD%=5.36%`, `6/6` yıl.
- **XAU Core Pro V2 (`%0.5` Prop Risk):** `ALL_Raw=$12,031.20`, `ALL_Net=$10,406.30`, `PF=1.46`, `MaxDD%=7.47%`, `6/6` yıl (`%1.0` `MaxDailyDD%=2.04%`).
- **XAU Core Pro V2 (`X_FIX_2R` Prop-Safer):** `N=752` (`2.44/hf`), `%1.0 Net=$23,617.43`, `PF=1.41`, `DD=13.34%`; `%0.5 Net=$9,400.70`, `DD=6.65%`.
- **V13 DD Autopsy & FTMO 2-Step Phase 1 (`%1.0`):**
  - `BASE_1.0%`: `FTMO Roll_Pass=92.79%`, `Roll_FailTot=5.11%`, `Roll_FailDay=0.00%`, `97.8d / 47.9 trd`.
  - `T4_NO_0830_WIN` (`08:15–08:45 NY` hariç): `N=561`, `Win 50.27%`, `ALL_Net $26,178.87`, `PF 1.60`, `MaxDD 11.44%`, `6/6` yıl, `FTMO Roll_Pass=92.66%`, `Roll_FailTot=0.26%`.
  - `H1_STEP_DD4`: `N=750`, `ALL_Net $18,005.84`, `PF 1.48`, `MaxDD 9.43%`, `6/6` yıl, `FTMO Roll_Pass=97.84%`, `Roll_FailTot=0.00%`, `Roll_FailDay=0.00%`, `135.8d / 66.6 trd`.
- **NQ ORB Pro V1 Alternatif Plan (`ORB50_EXT_LOCK15_3R`):** `N=228`, `ALL_Raw=$8,817.20`, `ALL_ECN=$3,793.30`, `ALL_Low=$7,498.30`, `PF_ECN=1.26`, `MaxDD_E%=11.36%`, `MaxDD_L%=8.30%`, `4/5` ECN / `5/5` Low.
- **XAU Intraday Swing V1 Çeşitlendirme:** `XAU Core V1` ile korelasyon tüm günlerde `0.083` (`18` ortak aktif günde `0.582`). Birleşik `%0.5 + %0.5` portföy: `N=393`, `Net=$7,468.02`, `PF=1.70`, `MaxDD=5.33%`, `6/6` yıl.
- **Çok Kademeli Referans (`V4 Flex V11 C4`):** `SMC_ICT_NQ_XAU_V4_Flex.pine` — `N=548`, `Win%=52.01%`, `ALL_Raw=$28,396.35`, `ALL_Net=$26,387.46`, `PF=1.84`, `%1.0 MaxDD=9.75%`, `%0.5 Net=$10,094.96` / `MaxDD=4.88%`, `6/6` yıl.
- **Otomatik Lot Hesaplayıcı:** `SMC_XAU_Core_Pro_V1.pine`, `SMC_NQ_SPX_ORB_Pro_V1.pine` ve `SMC_ICT_NQ_XAU_V4_Flex.pine` dosyalarında aşağı yuvarlamalı MT5 / Prop lot hesaplayıcısı ve `[SMC_SIGNAL]` dinamik `alert()` metinleri yer alır.

---

## 3. Proje Dizin Yapısı

```text
smc-quant-research/
├── README.md                        # Portföy özeti ve mimari doküman
├── reports/forensic_audits/         # 11Y real-Ask M1 forensic audit reports (XAU V2 & NQ V11)
├── RESEARCH_LOG.md                  # Faz 0–5 kabul/ret ve forward-test günlüğü
├── .gitignore                       # Ham veri, gizli anahtar ve derleme artıkları
│
├── SMC_XAU_Core_Pro_V1.pine         # Düşük frekanslı XAU çekirdek stratejisi
├── SMC_XAU_Core_Pro_V2.pine         # Ana NY AM XAU day-trade motoru
├── SMC_XAU_Intraday_Swing_V1.pine   # Düşük korelasyonlu sabah XAU swing modülü
├── SMC_NQ_SPX_ORB_Pro_V1.pine       # NQ NY Cash ORB15 + Judas Flip motoru
├── SMC_ICT_NQ_XAU_V4_Flex.pine      # Çok kademeli XAU referans indikatörü
├── SMC_XAU_M5_Scalp_V1.pine         # XAU M5 scalp modülü
├── SMC_XAU_Session_AMD_V1.pine      # Bağımsız seans AMD deneysel modülü
├── SMC_BTC_Futures_Pro_V1.pine      # BTC vadeli çalışma dosyası
│
├── quant_eda_xau_nq.py / _report.md # Faz 0: Zero-Strategy EDA
├── v10_nq_*.py / *_report.md        # NQ Judas Swing araştırmaları
├── v11_nq_stophunt_orb50_*          # NQ stop-hunt & ORB %50 uzatma
├── v10_xau_* / v11_xau_*            # XAU V10–V11 ablasyon ve raporları
├── v12_xau_core_*                   # XAU Core Pro V1 araştırma ve rapor
├── v12_xau_session_amd_*            # XAU seans AMD araştırması
├── v13_xau_core_v2_*                # XAU Core Pro V2 araştırma ve rapor
├── v13_dd_autopsy_*                 # V13 drawdown otopsisi ve FTMO simülasyonu
├── v14_xau_swing_*                  # XAU Intraday Swing V1 araştırma ve rapor
├── v6_* .. v96_* / btc_*            # Tarihsel araştırma arşivi
│
├── SMC_Structure_Bot_V5/V6/V7.mq5   # MT5 EA arşivi (beklemede)
├── Export_V6_Dataset.mq5            # MT5 tarihsel veri dışa aktarım betiği
├── *_OpenMarket_V1.ts               # OpenMarket TypeScript port arşivi (beklemede)
├── quant-terminal/                  # Yerel FastAPI + React/Lightweight Charts terminali
├── btc_data/                        # BTC veri klasörü (.gitignore kapsamında)
└── v80_data/                        # Ham araştırma veri klasörü (.gitignore kapsamında)
```

## Yasal Uyarı (Disclaimer)

Bu depoda yer alan tüm kodlar, istatistiksel analizler ve Pine Script göstergeleri yalnızca **eğitim ve nicel araştırma** amaçlıdır; **yatırım tavsiyesi değildir**. Geçmiş backtest sonuçları gelecekteki performansı garanti etmez. Canlı piyasalarda kaldıraçlı işlem yapmak yüksek sermaye kaybı riski taşır.
