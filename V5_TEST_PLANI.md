<!-- Tarih / Saat: 2026-11-26 16:33 (+03:00) -->
# SMC Structure Bot V5.30 (Prop Edition) — Test Sonuçları ve Çoklu Varlık Planı

## 1. Doğrulanmış EURUSD M15 Sonuçları (`2024.01.01 – 2026.11.26`)

| Test | Açıklama | İşlem | Kazanma % | Buy % / Sell % | Ham Net (`$0`) | PF | Max Varlık DD | Recovery | Sharpe | Tahmini Net (`$7/lot`) |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| V5.20 Baz | `0.6 ATR` (`MinSL` yok) | 663 | %38.3 | Dengesiz | +\$4,152 | 1.19 | %13.77 | — | — | +\$890 *(466 lot)* |
| V5.20 Test A | `1.2 ATR` (`MinSL` yok) | 520 | %39.62 | %41.7 / %37.5 | +\$4,409.26 | 1.23 | %9.13 | 3.16 | 5.71 | ~+\$2,100 |
| **V5.20 Test B** | **`Min SL = 10 pip` (Sabit Mod)** | **300** | **%45.67** | **%46.15 / %45.14** | **+\$5,061.41** | **1.54** | **%5.51** | **6.11** | **9.53** | **~+\$4,095** *(~138 lot)* |

### Test B Yıllık Dağılımı (`10,000$` başlangıç, `%0.5` risk, `2:1 R:R`)
- **2024 (`90` işlem):** `\$10,000 → \$11,322.20` (`+\$1,322` ham)
- **2025 (`138` işlem):** `\$11,322.20 → \$13,853.34` (`+\$2,531` ham)
- **2026 (`72` işlem, 11 ay):** `\$13,853.34 → \$15,061.41` (`+\$1,208` ham)

> [!IMPORTANT]
> **Ana Yapısal Çıkarım:** `< 10 pip` SL mesafeli işlemler hem sahte düşük-volatilite sweep'leri olduğu için hem de sabit riskte aşırı büyük lot (`1.0–2.1 lot`) açıp ECN komisyonunu katladığı için kârı eritiyordu. V5.30'daki **Hibrit SL Tabanı (`InpUseMinSLPipFloor = true`, `max(ATR * Mult, MinSLPips)`)** düşük volatilite gürültüsünü keserken, yüksek volatilite dönemlerinde ATR üst sınırıyla (`3.0 ATR`) uyum sağlar.

---

## 2. V5.30 Prop Edition Kalkan Ayarları

| Ayar Grubu | Parametre | Statik DD (FTMO / FundedNext / 5ers) | Trailing DD (Apex / E8 / Custom) |
|---|---|---|---|
| **Giriş Motoru** | `InpEntryMode` | `ENTRY_SWEEP_DISPLACEMENT` (`1`) | `ENTRY_SWEEP_DISPLACEMENT` (`1`) |
| **Risk Tabanı** | `InpRiskBase` | `RISK_MIN_BAL_EQ` (`2`) | `RISK_MIN_BAL_EQ` (`2`) |
| **İşlem Başına Risk** | `InpRiskPercent` | `%0.5` (3 paritede `%0.35–%0.5`) | `%0.35–%0.5` |
| **Prop DD Modu** | `InpPropDDMode` | `PROP_DD_STATIC` (`0`) | `PROP_DD_TRAILING` (`1`) |
| **Günlük Limitler** | `Soft / Hard` | `-%2.0 / -%3.5` (Firma `-%5`) | `-%2.0 / -%3.0` (Firma `-%4/-%5`) |
| **Toplam DD Kill-Switch** | `InpPropMaxTotalDDPct` | `-%7.5` (Firma `-%10`) | `-%4.5` veya `-%6.0` (Firma `-%6/-%8`) |
| **DD'de Risk Kısma** | `ReduceRiskInDD` | `true` (`%3.0` DD'de `x0.5`) | `true` (`%2.0` DD'de `x0.5`) |
| **Portföy Tavanı** | `MaxPos / MaxOpenRisk` | `2` pozisyon / `%1.5` | `2` pozisyon / `%1.0–%1.2` |
| **Cuma Koruması** | `UseFridayEarlyEOD` | `true` (`20:30`) | `true` (`20:30`) |
| **Haber Filtresi** | `InpUseNewsFilter` | `true` (`±15 dk` Kırmızı Haber) | `true` (`±15 dk` Kırmızı Haber) |
| **Emir Yorumu** | `InpUseBlankComment` | Canlı prop'ta `true` önerilir | Canlı prop'ta `true` önerilir |

> [!NOTE]
> **Çoklu Parite Kullanımında Magic Number:** Aynı hesapta `EURUSD + XAUUSD + NQ` çalıştırırken tüm grafiklerde aynı `InpMagicNumber` (`202650`) kullanıldığında Kill-Switch (`InpPropCloseAllOnKill = true`) acil durumda tüm paritelerdeki açık pozisyonları tek hamlede kapatır. `InpMaxAccountOpenRiskPct` ise hesap genelindeki (`PositionsTotal()`) tüm açık riski kontrol eder.

---

## 3. Sıradaki Doğrulama Adımları

1. **EURUSD M15 Gerçek Tik Stres Testi (V5.30):**
   - `2024.01.01 – 2026.11.26` | Modelleme: **`Her tik gerçek tiklere dayalı`** | Gecikme: **`10 ms`**
   - Varsayılan V5.30 ayarları (`InpUseATR_SL = true`, `InpUseMinSLPipFloor = true`, `InpMinSLPips = 10.0`) ve ayrıca `InpUseATR_SL = false` (saf Test B) karşılaştırması.
2. **XAUUSD (Altın) & NQ / NAS100 Geçiş Ayarları (İlk Test Presetleri):**

| Parametre | EURUSD | XAUUSD (Altın) | NQ / NAS100 |
|---|---|---|---|
| `InpSignalTF` | `M15` | `M15` (veya `M5`) | `M15` (veya `M5`) |
| `InpEntryMode` | `1` (Tek Mum Sweep) | `1` (Tek Mum Sweep) | `1` (Tek Mum Sweep) |
| `InpUseATR_SL` | `true` (Hibrit) | `true` (Hibrit) | `true` (Hibrit) |
| `InpMinSLPips` | `10.0` (`0.0010`) | `15.0 – 25.0` (`$1.5 – $2.5`) | `15.0 – 25.0` (`15–25 puan`) |
| `InpUseLondonKillzone` | `true` (`09–12`) | `true` (`09–12`) | `false` (ana hacim NY açılışı) |
| `InpUseNYKillzone` | `true` (`Ref 09–14`, `15–17`) | `true` (`Ref 09–14`, `15–18`) | `true` (`Ref 09–15`, **NY Açılışı `16–19`** sunucu saati) |
| `InpMaxSpreadATR` | `0.25` | `0.25 – 0.30` | `0.25 – 0.35` |
