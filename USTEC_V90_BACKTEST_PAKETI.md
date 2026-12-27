<!-- Tarih / Saat: 2026-12-11 17:13 (+03:00) -->
# `USTEC (NQ100)` Bağımsız Sıfır-Lookahead Backtest Paketi (`V9.0`)

> Bu doküman **yalnızca `USTEC / NAS100 (NQ)`** için sıfır-lookahead, gerçekçi sürtünme maliyetli ve bağımsız tek-tur backtest doğrulaması çalıştırmak üzere hazırlanmıştır. `XAUUSD` için zaten elenen yapılar (`W3_ALL_WICK`, Londra/Asya NQ, `UNLIMITED` gece taşıma) bu paketten çıkarılmıştır.

---

## 1. Bağımsız Doğrulama Protokolü (`USTEC / NAS100`)

Aşağıdaki spesifikasyon bağımsız tek-tur doğrulama çalışmasında referans olarak kullanılır:

```text
Ekli dokümandaki USTEC / NAS100 (NQ100) hipotezlerini Python'da TEK kompakt script ile bağımsız olarak backtest et. Kota/zaman israfını önlemek için şu kurallara kesinlikle uy:

VERİ & DİSİPLİN:
1. Dukascopy ile ZAMAN KAYBETME (timeout veriyor). Ortamda varsa yerel `USTEC_M5.csv` (veya açık kaynak 5m `NAS100/NQ100` verisi) kullan.
2. M15, M30, 4H, D1 mumlarını M5'ten `label='left', closed='left'` ile nedensel üret. Yalnızca `htf_close_time <= current_ltf_time` olan kapanmış HTF mumlarını kullan (sıfır lookahead).
3. Sinyal bar [i] kapanışında oluşur; piyasa emri [i+1] açılışında, Limit/FVG Edge emri [i+1..i+8] barlarında dolar. Bar içi aynı mumda SL ve TP birlikte görülürse istisnasız ÖNCE SL yaz.
4. Veriyi izole iki döneme böl ve her ikisini ayrı ayrı $10,000 başlangıç bakiyesiyle koştur:
   - TRAIN: <= 2023-12-31
   - BLIND OOS: >= 2024-01-01
5. NQ'da komisyon/sürtünme belirleyici olduğu için HER varyantı şu 3 maliyet sütunuyla raporla (usd_per_unit = 1):
   - Raw ($0 komisyon, $0 slippage)
   - MT5 CFD ECN ($7.00/lot round-trip + spread + 0.50 pt slippage)
   - Low-Cost Prop / Futures Eşdeğeri ($1.50/lot round-trip + spread + 0.50 pt slippage)
6. Parametre grid taraması (overfitting) YAPMA! Yalnızca aşağıdaki 4 odaklı hipotezi koştur:

TEST EDİLECEK 4 ODAKLI HİPOTEZ (SADECE BUNLAR):
1. Hipotez 1 — `V4 Flex NQ` (`W1_PDHL_WICK + T1/T2 PD %50 + V8.8 M1a`) + Cash Open & SL Kalkanı (M15 & M30, %1.00 risk):
   - Bölüm 3.A'daki kurallarla `EOD_ONLY (16:00 NY, RR 2.0)` ve `MAX_4H_EOD (RR 2.0)` altında `T1_T2_PD` ve `T1_T2_T3` için yalnızca şu 4 kademeyi kıyasla:
     (i)   `H1_BASE`        : `08:30–13:00 NY`, `W1_PDHL_WICK`, `min_sl = max(0.60*ATR14, 0.25%)`
     (ii)  `H1a_CASH_OPEN`  : Sadece likit ABD Cash Open `09:30–12:30 NY` (`08:30–09:30` haber/pre-open dışarıda)
     (iii) `H1b_M1a_CLOSE60`: `H1a` + `V8.8 M1a` (MSS barında kapanış kalitesi >= %60 / Short <= %40)
     (iv)  `H1c_SL_SHIELD40`: `H1b` + `min_sl_pct = %0.40` (dar SL lot patlaması & komisyon vergisini engellemek için)
2. Hipotez 2 — `NY Cash Open ORB (15dk / 30dk) + Retest / FVG` (M5 & M15, %1.00 risk):
   - `09:30–09:45 NY` (`ORB15`) ve `09:30–10:00 NY` (`ORB30`) ilk açılış aralığını çıkar.
   - `09:45–12:00 NY` içinde kırılım yönü `4H No-Counter` ve `M1a >= %60` ise (günde max 1 işlem, zorunlu `EOD 16:00 NY`):
     (i)  Kırılım barı `Close` piyasa girişi
     (ii) `ORB` kenarına / `FVG`'ye `Limit Retest` girişi
   - `RR 1.5` ve `RR 2.0` kıyasla (`SL` = karşı ORB kenarı veya `max(1.0*ATR14, %0.35)`).
3. Hipotez 3 — `Model #4` Çapraz Doğrulama (`Close` vs `FVG Edge`, `UNL` vs `EOD`, %0.50 risk):
   - `USTEC M15`, `08:30–13:00 NY`, `4H Strict`, `LQ Sweep + MSS + FVG >= 0.30*ATR`:
   - Yerel MT5'te `Close + RR 3.0` ile `+$1,514 Net`, bağımsız OANDA'da eksi çıkmıştı. `Close` vs `FVG Edge`, `EOD 16:00 NY` vs `UNLIMITED`, ve `M1a >= %60` ekli/eksiz halini yan yana kıyasla.
4. Hipotez 4 — `NQ ↔ SPX500` `SMT Divergence` Ablasyonu (Opsiyonel — yalnızca ortamda `SPX500/US500` verisi varsa):
   - `Hipotez 1`'in en iyi varyantına nedensel `Zero-Repaint Pivot(3)` `NQ↔SPX` SMT onayı eklemek OOS `PF` ve `Net$` değerini gerçekten artırıyor mu?

İSTENEN ÇIKTI (KISA VE ÖZ):
- Tek karşılaştırma tablosu: Hipotez/Mod, TF, Maliyet Profili, TRAIN (N, Win%, Raw$, Net$, PF, MaxDD%), OOS (N, Win%, Raw$, Net$, PF, MaxDD%), ALL_Net$, Pozitif Yıl (örn. 4/5) ve R `t-stat`.
- En altta 5 maddelik dürüst yargı: "USTEC tam otomasyona geçebilir mi, yoksa Low-Cost Futures'ta mı kârlı, yoksa V4 Flex ile `SEMI_AUTO_BIAS`/manuel mi kalmalı?"
```

---

## 2. Yerel MT5 `USTEC` Referans Tablosu & Sürtünme Teşhisi (`V6.4` & `V8.6` Doğrulanmış)

> Aşağıdaki değerler `2022–2026` MT5 Demo `USTEC` (`M5/M15/H4/D1`, `298k` `M5` barı) verisi üzerinde sıfır lookahead ve tam ECN maliyetleriyle ölçülmüştür.

### A. Neden `USTEC` Zor? (Saatlik Likidite & Sürtünme Vergisi — `V6.4`)
- **`M5` Sürtünme Vergisi (`%0.5` = `$50` Risk Başına):** `Med_M5_ATR = 13.61` puan, `Typical_SL = 16.34` puan, `3.06` lot → **`$21.42` toplam maliyet (`1R` riskin `%42.84`'ü!)**. Bu nedenle dar SL'li `M5` scalpları ham kâr yazsa bile komisyon+slippage'e erir.
- **Saatlik Spread / ATR Oranı:**
  - **Londra / Asya (`06:00–15:00` sunucu):** `Spread/ATR = %9.37 – %14.46` *(likit değil — tamamen elendi)*.
  - **ABD Cash Open (`17:00–21:00` sunucu · `~09:30–14:00 NY`):** `Spread/ATR = %2.76 – %3.59` *(tek likit pencere)*.

### B. Güncel `V4 Flex NQ` & `Model #4` Referans Sonuçları
| Model / Konfig | TF & Seans | Risk% | `TRAIN` (`N` · `Raw` → **`ECN Net`** · `PF` · `DD%`) | `BLIND OOS` (`N` · `Raw` → **`ECN Net`** · `PF` · `DD%`) | Toplam `Raw` → **`ECN Net`** |
|---|---|---|---|---|---|
| **`V8.6 B0_BASE` · `EOD RR2.0` · `T1_T2_T3`** | `M15 NY` | `%1.00` | `67` · `+$37.89` → **`-$1,093.81`** (`0.74` · `%15.77`) | `132` · `+$1,568.43` → **`+$156.62`** (`1.02` · `%14.26`) | `+$1,606.32` → **`-$937.19`** |
| **`V8.6 W1_PDHL_WICK` · `EOD RR2.0` · `T1_T2_T3`** | `M15 NY` | `%1.00` | `66` · `+$268.43` → **`-$835.57`** (`0.79` · `%15.12`) | `125` · **`+$2,003.63`** → **`+$666.23`** (`1.11` · `%13.64`) | **`+$2,272.06`** → **`-$169.34`** |
| **`V8.6 W1_PDHL_WICK` · `EOD RR2.0` · `T1_T2_PD`** | `M15 NY` | `%1.00` | `22` · `+$170.19` → **`-$210.11`** (`0.84` · `%8.26`) | `50` · `+$965.52` → **`+$485.03`** (`1.22` · **`%6.30`**) | `+$1,135.71` → **`+$274.92`** |
| **`V8.6 B0_BASE` · `UNL RR2.5` · `T1_T2_T3`** *(ELENDİ)* | `M15 NY` | `%1.00` | `62` · `-$802.81` → **`-$1,711.76`** (`0.65`) | `124` · `+$507.16` → **`-$759.66`** (`0.91`) | `-$295.65` → **`-$2,471.43`** |
| **`Model #4` · `4H Strict + Close + RR 3.0`** | `M15 NY` | `%0.50` | `103` · `+$1,157.09` → **`+$983.37`** (`1.34` · `%3.65`) | `173` · `+$927.80` → **`+$530.69`** (`1.11` · `%6.13`) | `+$2,084.89` → **`+$1,514.07`** |

> **Önemli Çıkarım:** `V8.6 W1_PDHL_WICK` ham fiyatta `OOS +$2,003.63` (`T1..T3`) üretmesine rağmen `TRAIN` ve `$7/lot` komisyon yüzünden `ALL_Net -$169.34`'te kaldı; yalnızca `T1_T2_PD` net artı (`+$274.92`) kapattı. `V9.0` paketinin amacı `09:30–12:30 NY` Cash Open + `V8.8 M1a` + `%0.40 SL` kalkanının veya `ORB`'nin bu sürtünme açığını kapatıp kapatmadığını ölçmektir.

---

## 3. Kesin Sıfır-Lookahead Matematiksel Kurallar (`USTEC` Özel)

### Ortak Tanımlar & Maliyet Modeli
- **Wilder ATR(14):** LTF (`M5/M15/M30`) üzerinde `14` periyotluk Wilder RMA ATR.
- **Nedensel `4H` Bias (`h4_close_time <= current_ltf_time`):** Yalnızca kapanmış `4H` barlarından `EMA(close, 20)`, `EMA(close, 50)` ve `close`:
  - `BULL (+1)`: `EMA20 > EMA50` ve `close > EMA50`
  - `BEAR (-1)`: `EMA20 < EMA50` ve `close < EMA50`
  - `FLAT (0)`: Diğer tüm durumlar
- **Likidite Havuzları (`persist`, NY DST dahil):**
  - Aynı gün içinde kapanmış `Asia (20:00–00:00 NY)`, `London (02:00–05:00 NY)`, `NY AM (08:30–11:30 NY)` high/low'ları + kapanmış önceki gün `PDH / PDL`. İlk temasta silinmez; yeni günde sıfırlanır.
- **Gün İçi Prop Çıkışı (`EOD_ONLY` / `MAX_4H_EOD`):**
  - `EOD_ONLY`: İşlem aynı gün **`16:00 NY`** barı kapanışında zorla kapatılır (`15:30 NY` sonrası veya dolum `>= 16:00 NY` ise giriş yok).
  - `MAX_4H_EOD`: Açılıştan itibaren en fazla `4.0` saat **veya** `16:00 NY` (hangisi önce gelirse).
- **Lot & Maliyetler (`usd_per_unit = 1`, `vol_step = 0.01`):**
  - `lots = floor((equity * risk_pct) / (risk_dist * 1.0) / 0.01) * 0.01`
  - **MT5 CFD ECN:** Giriş/çıkış tarihsel spread (veya `~0.90` pt) + `0.50` pt slippage + **`$7.00/lot`** round-trip komisyon.
  - **Low-Cost Prop / Futures:** Aynı spread + `0.50` pt slippage + **`$1.50/lot`** round-trip komisyon.

---

### A. Hipotez 1: `V4 Flex NQ` (`W1_PDHL_WICK + T1/T2 PD %50 + V8.8 M1a`)
1. **Sweep (`W1_PDHL_WICK`):**
   - `Asia/London/NY` havuzları: Tek mumda seviye dışı fitil + aynı mumda güçlü gövdeli geri dönüş (`close > level`, `close - open >= 0.25 * ATR14`; Short simetrik).
   - `PDH / PDL` seviyeleri: **`W1`** kuralıyla yeşil `PDH` üstü fitil + altında kapanış (`high > pdh and close < pdh`) veya kırmızı `PDL` altı fitil + üstünde kapanış (`low < pdl and close > pdl`) gövde yönü şartı olmadan da `Sweep` sayılır.
2. **MSS + `V8.8 M1a` Kapanış Kalitesi (`valid_bars = 12`):**
   - `LONG`: `close > open` ve `(close - open) >= 0.35 * ATR14` ve `close > max(high[i-6:i])`. **`H1b/H1c` modunda ek şart:** `(close - low) / max(high - low, 1e-9) >= 0.60`.
   - `SHORT`: `close < open` ve `(open - close) >= 0.35 * ATR14` ve `close < min(low[i-6:i])`. **`H1b/H1c` modunda ek şart:** `(high - close) / max(high - low, 1e-9) >= 0.60`.
3. **Kademeler (`T1`, `T2`, `T3`):**
   - `FVG`: Sweep sonrası `<= 12` bar içinde `low[i] - high[i-2] >= 0.30 * ATR14` (Short simetrik).
   - **Inducement Guard (`1.5R`):** `LONG`'da `SL` altında gün içi dokunulmamış `PDL` varsa `(SL - PDL) / Risk_Dist > 1.50` şartı (`SHORT` için `PDH` simetrik).
   - **`PD %50` (`T1_T2_PD` ve `T3`):** `pd_mid = 0.5 * (PDH + PDL)`. `LONG` yalnızca `entry <= pd_mid`, `SHORT` yalnızca `entry >= pd_mid`.
   - **`T1_T2`:** `4H ALIGNED + FVG + Ind > 1.5R` → `FVG Edge` limit (`[i+1..i+8]`).
   - **`T3` (yalnızca `T1_T2_T3`):** `4H ALIGNED + FVG yok + bars_since_mss >= 2` → Smart Limit (`PDH/PDL` sweep ise `PDH/PDL`, aksi halde `0.5 * (swp_anchor + close)`) + `Ind > 1.5R` + `PD %50`.
4. **SL Formülü:** `raw_sl = swp_anchor ± 0.15 * ATR14`; minimum risk `max(0.60 * ATR14, entry * min_sl_pct)` (`H1_BASE/H1a/H1b`: `%0.25`, **`H1c`**: **`%0.40`**), maksimum `%1.50`.

---

### B. Hipotez 2: `NY Cash Open ORB15 / ORB30` (`M5` & `M15`)
1. **Aralık:** `09:30–09:45 NY` (`ORB15`) veya `09:30–10:00 NY` (`ORB30`) `ORB_H` ve `ORB_L` kaydedilir (gün başı sıfırlanır).
2. **Tetik (`09:45–12:00 NY`, günde max 1 işlem):** İlk gövde kapanışlı kırılım (`close > ORB_H` / `close < ORB_L`), `4H No-Counter` ve `M1a Close >= 0.60`.
3. **Giriş & SL:** (i) Kırılım barı `Close` piyasa emri veya (ii) `[i+1..i+8]` içinde `ORB_H`/`ORB_L` veya varsa `FVG Edge` limit retesti. `SL` = karşı ORB kenarı (en az `max(1.0 * ATR14, entry * 0.0035)`, en fazla `%1.50`). Çıkış: `RR 1.5` veya `RR 2.0` + zorunlu `EOD 16:00 NY`.

---

## 4. Zaten Elenenler (Tekrar Test Etme)
- **Londra / Asya `USTEC` seansları:** `Spread/ATR %9.4–%14.5` nedeniyle negatif beklenti.
- **`V4 Flex` üzerinde `UNLIMITED RR 2.5`:** `T1..T3` `-$2,471.43`, `T1..T4` `-$3,648.25` ECN zararı.
- **`W3_ALL_WICK` (tüm havuzlarda renksiz fitil):** `V8.6`'da `T1_T2` netini `-$1,187`, `T1_T2_PD`'yi `-$1,490` bozdu.
- **`M5`'te `%0.25` altı dar SL:** `1R`'nin `%42.84`'ü maliyete gidiyor.
