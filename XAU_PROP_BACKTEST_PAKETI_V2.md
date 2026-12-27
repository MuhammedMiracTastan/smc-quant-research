<!-- Tarih / Saat: 2026-12-04 17:30 (+03:00) -->
# `XAUUSD` Prop & Swing Bağımsız Sıfır-Lookahead Backtest Paketi (`V2`)

> Bu doküman **yalnızca `XAUUSD` (Altın)** üzerine sıfır-lookahead, yüksek verimli bağımsız doğrulama ve iyileştirme testi gerçekleştirmek için hazırlanmıştır. Önceki testlerde elenen **`USTEC (#4)`**, **`1H FVG+OB (#2b)`**, **`SMT`**, **`NO_HTF`** ve **Model C günlük EOD** bu paketten tamamen çıkarılmıştır.

---

## 1. Bağımsız Doğrulama Protokolü (`XAUUSD`)

Aşağıdaki spesifikasyon bağımsız tek-tur doğrulama çalışmasında referans olarak kullanılır:

```text
Ekli dokümandaki XAUUSD modellerini Python'da TEK kompakt script ile bağımsız olarak backtest et. Kota/zaman israfını önlemek için şu kurallara kesinlikle uy:

VERİ & DİSİPLİN:
1. Dukascopy ile ZAMAN KAYBETME (timeout veriyor). Doğrudan Hugging Face açık kaynak `bunqi/OANDA_XAUUSD_Gold` M5 Parquet dosyalarını (2019-11 .. 2026-12 UTC) veya ortamda varsa yerel `XAUUSD_M5.csv` verisini kullan.
2. M15, 1H, 4H, D1 mumlarını M5'ten `label='left', closed='left'` ile nedensel üret. Yalnızca `htf_close_time <= current_ltf_time` olan kapanmış HTF mumlarını kullan (sıfır lookahead).
3. Bar içi aynı mumda SL ve TP birlikte görülürse istisnasız ÖNCE SL yaz.
4. Veriyi izole iki döneme böl ve her ikisini ayrı ayrı $10,000 başlangıç bakiyesiyle koştur:
   - TRAIN: <= 2023-12-31
   - BLIND OOS: >= 2024-01-01
5. Gerçekçi ECN maliyetlerini hem Raw ($0) hem ECN Net ($7.00/lot round-trip + $0.20 spread + $0.15 slippage, 100 birim/lot) olarak raporla.
6. Parametre grid taraması (overfitting) YAPMA! Yalnızca aşağıdaki 3 odaklı hipotezi koştur:

TEST EDİLECEK 3 ODAKLI HİPOTEZ (SADECE BUNLAR):
1. Model A — Prop Gün İçi `LQ Sweep + MSS + FVG Edge + Inducement 1.5R` (XAUUSD M15, %1.00 risk):
   - Bölüm 3.A'daki KESİN kurallarla (seans havuzları gün içinde `persist` kalır, `reclaim_bars=1`, `SL = anchor ± 0.15*ATR14`, `min_dist = max(0.60*ATR14, entry*0.0025)`):
   - Yalnızca 3 çıkış modu kıyasla: `UNLIMITED (RR 2.5)`, `EOD_ONLY (16:30 NY, RR 2.0)` ve `MAX_6H_EOD (maks 6 saat veya 16:30 NY, RR 3.0)`.
2. Model B — Prop Gün İçi `1H OB Only + 4H & 1H Strict, Sw=5, SL=0.30 ATR` (XAUUSD M15, %1.00 risk):
   - Önceki bağımsız OANDA testinde UNLIMITED modda OOS zayıf kalmıştı (+$924, t=0.58), fakat MT5 V7.6 testinde gün içi EOD ile `+$2,370` ve 4H Time-Stop ile `OOS PF 1.51 / DD %4.21` çıktı.
   - Bağımsız veride de `EOD_ONLY (16:30 NY)` ve `MAX_4H_EOD` (hem `RR 2.5` hem `RR 3.0`) OOS tutarlılığını kurtarıyor mu test et.
3. Model C — Swing Lideri `1H OB Only + 4H No-Counter, Sw=3, SL=0.50 ATR, RR 3.0` (XAUUSD M15, %1.00 risk):
   - Günlük EOD altında çöktüğü zaten kanıtlandı (tekrar deneme). Bunun yerine yalnızca şu 3 swing iyileştirme fikrini kıyasla:
     (i) Baseline `UNLIMITED`
     (ii) `Friday EOD Only` (hafta içi overnight serbest, sadece Cuma `16:30 NY` hafta sonu gap koruması için kapat)
     (iii) `50% Partial @ +1.5R + BE` (yarısı +1.5R'de kapat + kalan SL'yi BE'ye çek, hedef `3.0R`)
     (iv) `Tighter SL Cap %1.00` (max_sl_pct = %1.50 yerine %1.00 — yüksek altın fiyatında $4,000+ min 0.01 lot sorununu ve DD'yi azaltıyor mu?)

İSTENEN ÇIKTI (KISA VE ÖZ):
- Tek bir karşılaştırma tablosu: Model/Mod, AvgHoldHr, Overnight%, TRAIN (N, Win%, Raw$, ECN Net$, PF, MaxDD%), OOS (N, Win%, Raw$, ECN Net$, PF, MaxDD%), ALL_Net$, Yıllık Pozitif Yıl Sayısı (örn. 6/6) ve R `t-stat`.
- En altta: Veriden çıkan net 5 maddelik dürüst yargı ("hangisi Prop'ta, hangisi Swing'de kullanılır, yeni bir edge var mı?").
```

---

## 2. Yerel MT5 Referans Sonuç Tablosu (`V7.5` & `V7.6` Doğrulanmış Metrikler)

> Aşağıdaki rakamlar MT5 Demo `2021–2026` `XAUUSD` M5/M15/H1/H4/D1 verisi üzerinde sıfır-lookahead ve tam ECN maliyetleriyle ölçülmüştür.

| Model & Çıkış Modu | Risk% | Ort. / Maks Süre | Overnight | `TRAIN` (`N` · `Raw` → **`ECN Net`** · `PF` · `DD%`) | `BLIND OOS` (`N` · `Raw` → **`ECN Net`** · `PF` · `DD%`) | Toplam `ECN Net` |
|---|---|---|---|---|---|---|
| **Model A · `UNLIMITED` (`RR 2.5`)** | `%1.00` | `13.01h / 48.00h` | `%46.01` | `98` · `+$2,220.43` → **`+$2,008.45`** (`1.31` · `DD %10.62`) | `115` · `+$3,665.84` → **`+$3,518.23`** (`1.51` · `DD %16.23`) | **`+$5,526.68`** |
| **Model A · `EOD_ONLY` (`RR 2.0`)** | `%1.00` | `3.65h / 12.50h` | **`%0.00`** | `+$1,927.88` → **`+$1,715.83`** (`1.37` · `DD %8.84`) | `+$1,229.23` → **`+$1,055.45`** (`1.22` · `DD %13.55`) | **`+$2,771.28`** |
| **Model A · `MAX_6H_EOD` (`RR 3.0`)** | `%1.00` | `3.76h / 6.00h` | **`%0.00`** | `+$1,528.76` → **`+$1,263.93`** (`1.30` · `DD %8.80`) | `+$1,321.81` → **`+$1,136.41`** (`1.23` · `DD %12.64`) | **`+$2,400.35`** |
| **Model B · `EOD_ONLY` (`RR 3.0`)** | `%1.00` | `6.92h / 15.25h` | **`%0.00`** | `123` (`52.0%`) · `+$1,675.39` → **`+$1,421.09`** (`1.34` · `DD %6.31`) | `131` (`47.3%`) · `+$1,123.02` → **`+$949.04`** (`1.24` · `DD %6.57`) | **`+$2,370.13`** |
| **Model B · `EOD_ONLY` (`RR 2.5`)** | `%1.00` | `6.88h / 15.25h` | **`%0.00`** | `123` (`52.0%`) · `+$1,315.18` → **`+$1,062.71`** (`1.26` · `DD %7.16`) | `131` (`48.1%`) · `+$1,433.53` → **`+$1,275.33`** (`1.32` · `DD %6.60`) | **`+$2,338.05`** |
| **Model B · `MAX_4H_EOD` (`RR 3.0`)** | `%1.00` | **`3.74h / 4.00h`** | **`%0.00`** | `134` (`54.5%`) · `+$1,090.23` → **`+$826.05`** (`1.30` · `DD %5.41`) | `140` (`52.9%`) · `+$1,527.52` → **`+$1,318.41`** (`1.51` · **`DD %4.21`**) | **`+$2,144.46`** |
| **Model B · `MAX_4H_EOD` (`RR 2.5`)** | `%1.00` | `3.74h / 4.00h` | **`%0.00`** | `134` (`54.5%`) · `+$974.91` → **`+$712.13`** (`1.26` · `DD %5.70`) | `140` (`52.9%`) · `+$1,525.13` → **`+$1,333.96`** (`1.51` · `DD %4.21`) | **`+$2,046.09`** |
| **Model C · `UNLIMITED` (`RR 3.0`)** | `%1.00` | `25.11h / 48.00h` | `%70.99` | `246` (`39.0%`) · `+$3,403.99` → **`+$3,033.86`** (`1.20` · `DD %12.55`) | `247` (`38.5%`) · `+$3,831.00` → **`+$3,504.15`** (`1.23` · `DD %15.84`) | **`+$6,538.01`** |
| **Model C · `EOD_ONLY` (`RR 3.0`)** *(ELENDİ)* | `%1.00` | `6.70h / 15.25h` | `%0.00` | `340` · `+$618.63` → `-$44.90` (`1.00` · `DD %17.86`) | `340` · `-$1,310.78` → `-$1,721.45` (`0.83` · `DD %29.07`) | **`-$1,766.34`** |

---

## 3. Kesin Sıfır-Lookahead Matematiksel Kurallar (Sıfır Belirsizlik)

### Ortak Tanımlar & Maliyet Modeli (`XAUUSD`)
- **Wilder ATR(14):** LTF (`M15`) üzerinde `14` periyotluk Wilder RMA ATR.
- **Nedensel HTF Bias (`htf_close_time <= current_ltf_time`):** Yalnızca kapanmış `4H` ve `1H` mumlarından `EMA(close, 20)`, `EMA(close, 50)` ve `close` alınır:
  - `BULL (+1)`: `EMA20 > EMA50` **ve** `close > EMA50`
  - `BEAR (-1)`: `EMA20 < EMA50` **ve** `close < EMA50`
  - `FLAT (0)`: Diğer tüm durumlar
- **Seans (`LON+NY` · `America/New_York` DST dahil):** Londra `02:00–05:00 NY` veya New York `08:30–13:00 NY` (hafta sonu hariç).
- **Gün İçi Prop Çıkışları:**
  - `EOD_ONLY`: İşlem dolum saatinden aynı gün **`16:30 NY`** barı kapanışına kadar açık kalır; henüz SL/TP görmediyse `16:30 NY` barının kapanış fiyatından (spread + slippage düşülerek) zorla kapatılır. `16:00 NY` sonrası veya limit dolumu `>= 16:30 NY` ise yeni işlem alınmaz.
  - `MAX_4H_EOD` / `MAX_6H_EOD`: Pozisyon açılışından itibaren en fazla `4.0` saat (`16` adet `M15` barı) veya `6.0` saat (`24` adet `M15` barı) **VEYA** `16:30 NY` hangisi önce gelirse o noktada piyasa kapanışıyla sonlandırılır.
- **Lot Hesabı ve `$4,000+` Altın Notu:**
  - `lots = floor((equity * risk_pct) / (risk_dist * 100) / 0.01) * 0.01`
  - Hesaplanan lot `< 0.01` olursa işlem **atlanır** (veya gerçek MT5 `vol_min=0.01` davranışı için not düşülür).
- **ECN Maliyet:** `$7.00/lot` round-trip komisyon + `$0.20` spread (`$0.10` giriş + `$0.10` çıkış) + `$0.15` slippage (`usd_per_unit = 100`).

---

### A. Model A: `LQ Sweep + MSS + FVG Edge + Inducement 1.5R` (`4H No-Counter`)
1. **Dış Likidite Havuzları (`persist`):** Aynı gün içinde kapanmış önceki `Asia (20:00–00:00 NY)` ve `London (02:00–05:00 NY)` seans high/low değerleri ile kapanmış önceki gün `PDH / PDL` takip edilir. Seviyeler ilk iğne temasında silinmez (`persist`); yalnızca yeni gün başlayınca sıfırlanır.
2. **Sweep (`reclaim_bars = 1`):** Tek `M15` mumunda seviye altı/üstü iğne + aynı mumda güçlü gövdeli geri kapanış (`close > level`, `close > open` ve `close - open >= 0.25 * ATR14`; Short simetrik).
3. **MSS + Zorunlu FVG (`valid_bars = 12`):**
   - **MSS:** Sweep sonrası `<= 12` bar içinde gövde `>= 0.35 * ATR14` ve `close > max(high[i-6:i])` (Short simetrik).
   - **FVG:** Sweep sonrası `<= 12` bar içinde `low[i] - high[i-2] >= 0.30 * ATR14` (Short simetrik).
4. **Giriş, Inducement & SL:**
   - **HTF Filtresi:** `4H No-Counter` (`4H` bias zıt yönde olmayacak; `FLAT` serbest).
   - **Giriş:** `FVG Edge` limit emri (`min(fvg_top, close)` / `max(fvg_bot, close)`), `[i+1 .. i+8]` barlarında dolar (dolmadan SL veya `2R` görürse ya da `EOD` gelirse iptal).
   - **Inducement Guard (`1.5R`):** `LONG` işlemde `SL` altında gün içinde dokunulmamış `PDL` varsa ve `(SL - PDL) / Risk_Dist <= 1.50R` ise blokla (`SHORT` için `PDH` simetrik).
   - **SL:** `swp_anchor = min(low[i-11..i], swp_low)` → `raw_sl = swp_anchor - 0.15 * ATR14`; minimum risk `min_dist = max(0.60 * ATR14, entry * 0.0025)`, maksimum `%1.50`.

---

### B. Model B & C: `1H OB Only → LTF Gövde Kapanışlı CHoCH/BOS`
1. **Kapanmış `1H OB` (`ob_bos_len = 5`, yön başına maks `10` bölge):**
   - `1H` bar `[k]` kapanışı `close[k] > max(high[k-5:k])` ve gövde `(close[k] - open[k]) >= 0.50 * H1_ATR14[k]` kırılımı yaptığında, `[k-1 .. k-3]` aralığındaki ilk ters renkli mum `Bullish OB` (`[high[j], low[j]]`) olarak kaydedilir (Bearish simetrik).
   - LTF kapanışı `close < zone_bot` (Bullish) / `close > zone_top` (Bearish) olursa bölge geçersiz sayılır ve silinir.
2. **Temas ve `CHoCH/BOS` (`max_wait_bars = 12`):**
   - LTF mum bölgeye değdiğinde (`low <= zone_top and high >= zone_bot`) tetik penceresi başlar (`<= 12` bar).
   - Teyitli son kırılmamış Swing High/Low seviyesi (`Swing = 5` Model B için, `Swing = 3` Model C için; sağda `Swing` bar geçtikten sonra teyitli — sıfır lookahead) **mum gövdesi kapanışıyla** kırıldığında sinyal oluşur.
3. **HTF, Giriş & SL:**
   - **Model B (`Prop Gün İçi`):** **`4H + 1H Strict`** (`h4_bias == dir and h1_bias == dir`), `Swing = 5`, **`SL_ATR = 0.30`**.
   - **Model C (`Swing`):** **`4H No-Counter`** (`h4_bias != -dir`), `Swing = 3`, **`SL_ATR = 0.50`**.
   - **Giriş:** Sinyal barı `[i]` kapanışında piyasa emri (`[i+1].open` + spread + slippage).
   - **SL:** `SL_long = min(min_low_last_(2*Swing+2), tapped_zone_bot) - SL_ATR * ATR14`; minimum `>= 0.50 * ATR14`, maksimum `%1.50` *(Model C `(iv)` varyantında `%1.00`)*.

---

## 4. Zaten Elenenler (Kota İsrafını Önlemek İçin Test Etme)
- **`USTEC / NAS100 (#4)`:** Bağımsız OANDA verisinde 16/16 varyant OOS negatif çıktı (`PF 0.38–0.69`); `USTEC` ayrı çalışmada çözümlenecek.
- **`1H FVG+OB (#2b)`:** Saat dilimine göre işaret değiştirdiği (`UTC -$748` / `MT5 +$501`) için kırılgan bulunup elendi.
- **Model C Günlük EOD:** `%71` overnight gerektirdiği için günlük zorunlu kapanışta `-$1,766` zarar yazdığı MT5 `V7.6` ile kanıtlandı.
- **`NO_HTF` & Tek Başına `SMT`:** Tüm alt katmanlarda beklentiyi düşürdüğü için elendi.
