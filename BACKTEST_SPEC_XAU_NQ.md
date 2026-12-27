<!-- Tarih / Saat: 2026-12-04 17:26 (+03:00) -->
# Bağımsız Backtest Spesifikasyonu — `XAUUSD` & `USTEC (NQ)` ICT/SMC Modelleri

> Bu doküman bağımsız sıfır-lookahead backtest ve çapraz doğrulama amacıyla hazırlanmıştır. İçindeki tüm kurallar ve referans sonuçlar `2020–2026` M5/M15/H1/H4/D1 MT5 verisi üzerinde hem `$0` ham hem **`$7/lot` ECN komisyon + gerçek spread + broker slippage** dahil edilerek doğrulanmıştır.

---

## 1. Bağımsız Doğrulama Protokolü

```text
Ekteki dokümandaki 4 adet ICT/SMC modelini (XAUUSD ve USTEC/NQ için) sıfır-lookahead (future leakage olmadan) kuralıyla Python'da bağımsız olarak backtest et:

ZORUNLU TEST DİSİPLİNİ:
1. HTF (4H / 1H / Daily) verilerinde yalnızca barı kapanmış mumları kullan (close_time <= current_ltf_time). Hiçbir koşulda açık barın high/low/close/EMA değerine bakma.
2. Sinyal bar [i] kapanışında oluşur, piyasa girişi bar [i+1] açılışında (spread + slippage uygulanarak) veya Limit/FVG Edge modunda i+1..i+k barlarında alınır. Aynı bar içinde hem SL hem TP görülürse istisnasız önce SL yaz.
3. Maliyetleri iki sütunda raporla:
   - Raw ($0 komisyon)
   - Gerçekçi ECN Net ($7/lot round-trip + spread + slippage)
4. Veriyi iki döneme böl ve her ikisini ayrı ayrı $10,000 başlangıç bakiyesiyle koştur:
   - TRAIN: <= 2023-12-31
   - BLIND OOS: >= 2024-01-01
5. Hem dinamik %0.50 risk hem %1.00 risk için ölç ve şunları raporla: Trade Sayısı (N), Win%, Raw$, Net$, Profit Factor (PF), intraday Max Total DD% ve Worst Daily DD%. (Prop kilidi olmadan saf performansı ölç; ek olarak Prop Guard'lı karşılaştırma sunabilirsin.)
6. Çıktıyı dokümandaki "Referans Sonuç Tablosu" ile satır satır kıyasla; fark varsa tam olarak nedenini (ör. saat dilimi UTC vs EET/MT5, ATR tanımı veya fill varsayımı) açıkla.
```

### Kompakt Doğrulama Kapsamı (Yalnızca `XAUUSD` — `USTEC` Hariç)

> Yerel `V7.6` testinde `#2` gün içi kapanışta elendiği ve `USTEC` ayrı çözümleneceği için `#2`, `#2b` ve `USTEC (#4)` kapsam dışı bırakılarak yalnızca `XAUUSD` üzerindeki şu `2` doğrulama maddesi koşulabilir:

```text
Ekteki dokümandan daha önce test edilen #2 / #2b ve şimdilik kapsam dışı bırakılan USTEC (#4) modellerini TAMAMEN ATLA. Yalnızca XAUUSD M15 verisinde (sıfır-lookahead), çoklu grid taraması yapmadan TEK kompakt Python scripti ile sadece şu 2 maddeyi test et:

1. Model #1 Prop Gün İçi Kontrolü (XAUUSD M15, 1H OB Only + 4H & 1H Strict, Sw=5, SL=0.30 ATR, RR 2.5 ve 3.0, %1.00 risk):
   - Yerel MT5 testinde #2 gece kapanışında çökerken #1 geçti. Bağımsız OANDA verisinde de EOD 16:30 NY (%0 overnight) ve MAX_4H_EOD (maks 4 saat veya EOD) kurallarıyla #1 kârlı kalıyor mu?
2. Model #3 Kesin Kural Kontrolü (XAUUSD M15, Sweep + MSS + FVG Edge + Inducement 1.5R, %0.50 risk):
   - Bölüm 3.C'deki kesin kurallarla (seans havuzları gün içinde persist kalır, reclaim_bars=1, SL = min/max_anchor ± 0.15*ATR14, min_dist = max(0.60*ATR14, entry*0.0025)) hem UNLIMITED hem EOD 16:30 NY sonucu.

Çıktı formatı: TRAIN/OOS (N, Win%, Raw$, ECN Net$, PF, MaxDD%, Overnight%) + kısa 5 satır yorum.
```

---

## 2. Referans Sonuç Tablosu — En Kârlı 4 Kanıtlanmış Model

| Model | Sembol & TF | Çalışma Mantığı | Risk% | `TRAIN` (N · Raw → **ECN Net** · PF · DD%) | `BLIND OOS` (N · Raw → **ECN Net** · PF · DD%) | 6 Yıl Net Kâr | Aylık Ort. |
|---|---|---|---|---|---|---|---|
| **#1 Prop / En Temiz** | `XAUUSD` `M15` | `1H OB Only` + **`4H + 1H Strict`** + `Sw=5` + `SL=0.30 ATR` + `RR 2.5` | **`%1.00`** *(Kilitsiz)* | `99` · `+$2,605.79` → **`+$2,453.02`** (`1.43` · `DD %6.55`, `WDay %1.95`) | `109` · `+$2,800.78` → **`+$2,725.48`** (`1.42` · `DD %7.51`, `WDay %2.17`) | **`+$5,178.50`** | `~3.0` |
| **#1b Ultra Düşük DD** | `XAUUSD` `M15` | Aynı kurulum (`#1`) düşük risk | `%0.50` | `99` · `+$1,153.11` → **`+$1,087.47`** (`1.43` · `DD %3.16`, `WDay %1.00`) | `109` · `+$1,105.13` → **`+$1,071.05`** (`1.37` · `DD %3.79`, `WDay %1.00`) | **`+$2,158.52`** | `~3.0` |
| **#2 Maksimum Kâr** | `XAUUSD` `M15` | `1H OB Only` + **`4H No-Counter`** + `Sw=3` + `SL=0.50 ATR` + `RR 3.0` | **`%1.00`** *(Kilitsiz)* | `246` · `+$3,403.99` → **`+$3,033.86`** (`1.20` · `DD %12.55`, `WDay %3.16`) | `247` · `+$3,831.00` → **`+$3,504.15`** (`1.23` · `DD %15.84`, `WDay %2.36`) | **`+$6,538.01`** | `~7.0` |
| **#2b Daha Sık (M15)** | `XAUUSD` `M15` | `1H FVG + OB` + **`4H No-Counter`** + `Sw=3` + `SL=0.50 ATR` + `RR 3.0` | **`%1.00`** | `354` · `+$2,316.48` → **`+$1,664.95`** (`1.07` · `DD %21.26`) | `346` · `+$5,374.01` → **`+$4,863.88`** (`1.22` · `DD %15.13`) | **`+$6,528.83`** | `~10.0` |
| **#3 Sweep + Ind. Guard** | `XAUUSD` `M15` | `LQ Sweep + MSS + FVG Edge` + `4H No-Counter` + **`Inducement 1.5R`** + `RR 3.0` | `%0.50` | `120` · `+$852.53` → **`+$735.64`** (`1.20` · `DD %6.47`) | `146` · `+$1,497.35` → **`+$1,370.88`** (`1.33` · `DD %8.98`) | **`+$2,106.52`** | `~3.8` |
| **#4 En Kârlı Nasdaq** | `USTEC` `M15` | **`NY Only`** + **`4H Strict`** + `LQ Sweep + MSS` + `Close Giriş` + `RR 3.0` | `%0.50` | `103` · `+$1,157.09` → **`+$983.37`** (`1.34` · `DD %3.65`) | `173` · `+$927.80` → **`+$530.69`** (`1.11` · `DD %6.13`) | **`+$1,514.07`** | `~4.7` |

> *Notlar:* Model `#4` (`USTEC`) `2022–2026` arası `59` aylık veri üzerindedir; `RR 2.5` varyantı `+$1,112.05 Net` (`PF 1.24 / 1.08`) üretir. Model `#1`'de `Sadece 4H Strict` seçilirse işlem sayısı biraz artar (`129 + 140` işlem) ve `%1.00` riskle `+$5,450.11 Net` (`DD %10.00`) verir.

---

## 3. Tüm Modeller İçin Kesin Matematiksel Kurallar

### A. Ortak HTF Bias ve Seans Tanımları (Sıfır Lookahead)
- **Wilder ATR(14):** LTF üzerinde `14` periyotluk Wilder ATR (`RMA`).
- **Nedensel `4H` / `1H` Bias:** İlgili HTF mumunun kapanış zamanı `<= current_ltf_time` koşuluyla yalnızca son kapanmış HTF barının `EMA(close, 20)`, `EMA(close, 50)` ve `close` değerleri alınır:
  - `BULL (+1)`: `EMA20 > EMA50` **ve** `close > EMA50`
  - `BEAR (-1)`: `EMA20 < EMA50` **ve** `close < EMA50`
  - `FLAT (0)`: Diğer tüm durumlar
- **Mod Karşılaştırması:**
  - `Strict`: Yalnızca yön ile aynı `HTF (+1/+1 veya -1/-1)`.
  - `No-Counter`: Yönle aynı **veya** `FLAT (0)` serbest; yalnızca zıt yön engellenir.
- **Likidite Seansları (New York Saati / EST-EDT):**
  - `LON+NY`: Londra (`02:00–05:00 NY`) veya New York (`08:30–13:00 NY`), hafta sonu hariç.
  - `NY Only` (`USTEC` için şart): Yalnızca `08:30–13:00 NY`.
  - *(Alternatif sabit `XAU` penceresi: `07:00–17:00 UTC`.)*

---

### B. Model #1 & #2: `1H` POI (Order Block / FVG) → LTF Gövde Kapanışlı `CHoCH/BOS` (`XAUUSD`)
1. **Kapanmış `1H` Bölge Üretimi (`max 10` aktif bölge/yön):**
   - **`1H OB` (`ob_bos_len = 5`):** `1H` bar `[k]` kapanışı önceki `5` adet `1H` barın en yüksek `high` değerini yukarı kırarsa (`close[k] > max(high[k-5:k])`) ve gövde itkisi `(close[k] - open[k]) >= 0.50 * H1_ATR14[k]` ise, `[k-1 .. k-3]` arasındaki ilk ters renkli (bearish) mum `Bullish OB` (`[high[j], low[j]]`) olarak eklenir. Bearish için birebir simetriktir.
   - **`1H FVG` (Yalnızca `FVG+OB` veya `FVG Only` modlarında):** `low[k] - high[k-2] >= 0.20 * H1_ATR14[k]` ve `close[k-1] > open[k-1]` → `Bullish FVG [low[k], high[k-2]]`. Bearish simetrik.
2. **Geçersiz Kılma & Temas (Mitigation / Tap):**
   - LTF (`M15`/`M5`) bar kapanışı aktif `Bullish` bölgenin altını (`close < zone_bot`) veya aktif `Bearish` bölgenin üstünü (`close > zone_top`) geçerse o bölge listeden silinir.
   - Aktif bölgeye iğne/gövde teması (`low <= zone_top and high >= zone_bot`) gerçekleştiğinde `tap_bar = i` ve `tap_ext` kaydedilir.
3. **LTF Gövde Kapanışlı `CHoCH / BOS` Tetikleyicisi (`max_wait_bars = 12`):**
   - LTF pivot uzunluğu `Swing = 5` (Model `#1`) veya `Swing = 3` (Model `#2`). Pivot teyidi sağ tarafa `Swing` bar geçtikten sonra (`bar - Swing`) aktif olur (sıfır lookahead).
   - Temastan itibaren `<= 12` bar içinde, teyitli son kırılmamış Swing High/Low seviyesi **fitil (wick) ile değil, mum gövdesi kapanışı (`close > pivHi` / `close < pivLo`)** ile kırıldığında sinyal oluşur.
4. **Giriş, SL ve TP:**
   - **Giriş:** Sinyal barı `[i]` kapanışında piyasa emri (`[i+1].open` + spread + slippage).
   - **SL:** Son `(2 * Swing + 2)` barın en düşük/yüksek fitili ile dokunulan `1H` bölge sınırı birleştirilir:
     - `SL_long = min(lowest_swing_wick, tapped_zone_bot) - SL_ATR * LTF_ATR14`
     - Minimum risk `>= 0.50 * LTF_ATR14`, maksimum yapısal mesafe `<= %1.50`.
   - **TP:** Model `#1` için **`2.5R`** (`BE yok`), Model `#2` için **`3.0R`** (`BE yok`).

---

### C. Model #3 (`XAUUSD`) & #4 (`USTEC/NQ`): `LQ Sweep → LTF MSS → FVG → Giriş`
1. **Dış Likidite Süpürmesi (`LQ Sweep`, `persist` Havuz & `reclaim_bars = 1`):**
   - Takip edilen seviyeler: Aynı gün içinde kapanmış önceki seans high/low değerleri (`Asia 20:00–00:00`, `London 02:00–05:00`, `NY AM 08:30–11:30 NY` veya profillerdeki saatler) ve kapanmış `PDH / PDL`.
   - **Havuz Ömrü (`persist`):** Aktif gün içindeki seans ve `PDH/PDL` seviyeleri ilk iğne temasında silinmez, yeni güne geçilene kadar havuzda kalır (`persist`); yalnızca yeni gün başladığında sıfırlanıp yeniden biriktirilir.
   - **Bullish Sweep (`reclaim_bars = 1`):** Tek mumda seviye altı iğne (`low < level`) + aynı mumda üstünde güçlü gövdeli geri kapanış (`close > level`, `close > open` ve `close - open >= 0.25 * ATR14`). Bearish simetrik.
2. **Yapı Değişimi (`MSS`) ve Zorunlu `FVG` (`valid_bars = 12`):**
   - **MSS:** Sweep sonrası `<= 12` bar içinde önceki `6` barın en yükseğini/düşüğünü gövdeyle (`body >= 0.35 * ATR14` ve `close > highest(high[1], 6)`) kıran ilk mum.
   - **FVG (Model `#3` VE Model `#4` İkisi İçin de Zorunlu):** Sweep sonrası `<= 12` bar içinde `>= 0.30 * ATR14` boyutunda displacement boşluğu oluşması gerekir (`low[i] - high[i-2] >= 0.30 * ATR14` bullish; `low[i-2] - high[i] >= 0.30 * ATR14` bearish). Sinyal yalnızca **`sweep_valid and mss_ok and fvg_ok`** sağlandığında aktif olur.
3. **Giriş Şekli ve Ortak SL Formülü:**
   - **Ortak SL Formülü (`#3` ve `#4`):** `swp_anchor = min(low[i-11 .. i], swp_low)` (Bearish için `max(high[i-11 .. i], swp_high)`), `raw_sl = swp_anchor - 0.15 * ATR14` (Bearish `+ 0.15 * ATR14`). Minimum risk mesafesi `min_dist = max(0.60 * ATR14, entry * 0.0025)` ile korunur (`max_sl_pct = %1.50`).
   - **Model #3 (`XAUUSD M15`):** `4H No-Counter` + yukarıdaki koşullarla **`FVG Edge`** (`min(fvg_top, close)` / `max(fvg_bot, close)`) limit girişi + **`Inducement Guard (1.5R)`**, `RR 3.0`, `BE yok`.
   - **Inducement Guard (`1.5R`) Kuralı:** `SHORT` işlemde `SL`'nin üstünde gün içinde henüz dokunulmamış `PDH` varsa ve `(PDH - SL) / Risk_Dist <= 1.50R` ise işlemi **blokla** (`LONG` için `SL` altında dokunulmamış `PDL <= 1.50R` ise blokla).
   - **Model #4 (`USTEC M15`):** **`NY Only (08:30–13:00 NY)` + `4H Strict`** + Sweep + `MSS` + **zorunlu `FVG >= 0.30 * ATR14`** koşulları tamamlandıktan sonra sinyal barı `Close` tetiğiyle piyasa girişi (`[i+1].open` + spread + slippage), `RR 3.0` (veya `RR 2.5`), `BE yok`.

---

### D. Pozisyon Boyutu ve Gerçekçi İşlem Maliyetleri
- **Lot Hesabı:** `lots = floor((equity * risk_pct) / (risk_dist * usd_per_unit) / vol_step) * vol_step`
- **Referans Maliyet Parametreleri:**
  - `XAUUSD`: Gerçek tarihsel M5/M15 spread + `$0.15` (`15` puan) slippage + **`$7/lot` ECN** (`usd_per_unit = 100`: `1` standart lot, fiyat `$1` oynadığında `$100` PnL).
  - `USTEC`: Gerçek tarihsel M5/M15 spread + `0.50` endeks puanı slippage + **`$7/lot` ECN** (`usd_per_unit = 1`: `1` CFD lotu, `1` endeks puanında `$1` PnL).

---

## 4. Elenen Yaklaşımlar (Referans)
- **`NO_HTF` (`4H/1H` Filtresiz):** `XAUUSD`'de `PropLock` yokken `%0.5` riskte `-$761.23 Net` (`MaxDD %20.96`), `%1.0` riskte `-$1,913.92 Net` (`MaxDD %39.10`) ile tüm alt katmanlarda çöktü.
- **Sweep Olmadan Tek Başına LTF Demand/Supply OB:** Likidite yakıtı toplanmadığı için konsolidasyona girip kendi dibini/tepesini stop ettikten sonra hareket etti.
- **`USTEC` Londra Saatleri & `M5`:** Londra (`06:00–15:00`) saatlerinde `Spread/ATR` `%9.4–%14.5` olduğu için sürtünme kârı sildi; `USTEC` yalnızca `16:30–21:00 TR` (`08:30–13:00 NY`) ve `M15`'te geçerli edge verdi.
- **`XAUUSD`'de Tek Başına `SMT` Filtresi:** Korelasyonlu altın/DXY bazlı `SMT` tek başına kazancı düşürdü (`All_Net +$47.90`); yalnızca ana sinyali güçlendiren bonus (`A+ / A++`) olarak kullanılmalı.

---

## 5. TradingView'da Doğrulama İçin İlgili `.pine` Dosyaları (İsteğe Bağlı)
Referans alınan iki TradingView dosyası:
- **Strategy Tester Backtest Kodu (`XAUUSD` Model #1 & #2):** `XAU_MTF_1H_POI_CHoCH_Strategy_V1.pine` (`15m`, `Prop Guard = Kapalı`, Model `#1` için `1H FVG = false`, `Swing = 5`, `SL ATR = 0.30`, `RR = 2.5`)
- **Görsel Trade Plan & Konfluens İndikatörü (`NQ` & `XAU` Model #3 & #4):** `SMC_ICT_NQ_XAU_V4_Flex.pine` (`LQ Sweep` zorunlu + aktif Turkuaz `DEMAND` / Mor `SUPPLY` OB çakışınca renkli `★ A+` / `★★ A++`)
