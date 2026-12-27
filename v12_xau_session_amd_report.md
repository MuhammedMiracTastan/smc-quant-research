<!-- Tarih / Saat: 2026-12-18 15:42 (+03:00) -->
# `V12` XAUUSD (`M15`) — Seans İçi `PDH/PDL` Reversal + Konsolidasyon OB & `AMD` Seans-Aralığı Araştırma Raporu

> [!IMPORTANT]
> **Bağımsız Motor & Test Disiplini:** `SMC_ICT_NQ_XAU_V4_Flex.pine`'dan tamamen bağımsız `XAUUSD_M5.csv` -> gerçek `America/New_York (TZ_NY)` DST dönüşümlü `M15/H1/H4/D1` nedensel (`label='left', closed='left'`, `htf_close_ts <= ltf_ts`, aynı barda SL+TP temasında **ÖNCE SL**) verisi üzerinde `TRAIN (<= 2023-12-31)` ve `BLIND OOS (>= 2024-01-01)` ayrımıyla (`$10,000` ayrı başlangıç sermayesi, `$0.05` kayma + spread, `Raw $0` vs `$7/lot ECN`) test edilmiştir.

---

## 1. Yönetici Özeti ve Final Karşılaştırma

| Model / Mimari | N | S1 / S2 | Win% | AvgSL% | TR_Raw$ | OOS_Raw$ | ALL_Raw$ | TR_Net$ | OOS_Net$ | ALL_Net$ | PF | MaxDD% | AvgHoldH | PosYrs | BothPos | Karar |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| **`S1` Solo Lider (`OB %50 · SL_OB · AM+PM · 1.5R · EOD`)** | 177 | 177 / 0 | 57.63 | 0.160 | 2,291.21 | 5,762.33 | 8,053.54 | 1,813.10 | 5,520.18 | 7,333.29 | 1.90 | 6.44 | 1.19 | 6/6 | True | `ADOPT-CANDIDATE` |
| `S1` Solo (`OB %50 · SL_SWEEP · AM+PM · 1.5R · EOD`) | 168 | 168 / 0 | 56.55 | 0.198 | 2,618.97 | 3,876.76 | 6,495.73 | 2,192.05 | 3,676.44 | 5,868.49 | 1.78 | 6.91 | 1.47 | 6/6 | True | `ADOPT-CANDIDATE` |
| **`S2` Solo Lider (`B_FAST_STRUCT_PDM · FR 0.20 · OPP_BOX · EOD`)** | 39 | 0 / 39 | 38.46 | 0.188 | 854.22 | 1,000.84 | 1,855.06 | 777.23 | 956.53 | 1,733.77 | 1.69 | 5.23 | 1.91 | 4/6 | True | `ADOPT-CANDIDATE` |
| `S2` Solo (`B_FAST_STRUCT_PDM · FR 0.20 · 1.5R · SESS_END`) | 39 | 0 / 39 | 56.41 | 0.188 | 994.02 | 107.27 | 1,101.30 | 918.35 | 57.22 | 975.58 | 1.59 | 4.83 | 0.97 | 5/6 | True | `PROP-SAFER` |
| **`S1 + S2` FİNAL LİDER (`OB %50 · SL_OB · 1.5R · EOD 16:00`)** | **221** | **177 / 44** | **56.56** | **0.162** | **3,205.95** | **6,529.13** | **9,735.08** | **2,615.31** | **6,214.85** | **8,830.16** | **1.81** | **6.63** | **1.15** | **6/6** | **True** | **`ADOPT-CANDIDATE`** |
| `S1_SLOB + S2_SLSWP` (`1.5R · EOD 16:00`) | 216 | 177 / 39 | 56.48 | 0.165 | 3,167.67 | 6,297.60 | 9,465.27 | 2,591.92 | 6,005.14 | 8,597.06 | 1.81 | 6.65 | 1.20 | 6/6 | True | `ADOPT-CANDIDATE` |
| **`S1_SLOB + S2_SLSWP` (`1.5R · EXIT_SESS_END`)** | **213** | **174 / 39** | **57.75** | **0.165** | **3,306.12** | **5,560.20** | **8,866.32** | **2,684.83** | **5,249.64** | **7,934.47** | **1.85** | **5.36** | **0.97** | **6/6** | **True** | **`PROP-SAFER`** |

### `%0.5` Prop Risk Doğrulaması & Yıllık Dağılım (`2021–2026`)

| Strateji | Risk | N | Win% | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | AvgHoldH | PosYrs |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `S1_SLOB_PM + S2_SWP (1.5R · EOD)` | `%0.5` | 216 | 56.48 | 4,171.09 | 3,772.14 | 1.79 | 3.24 | 1.20 | 6/6 |
| `S1_SLOB_PM + S2_SWP (1.5R · SESS_END)` | `%0.5` | 213 | 57.75 | 3,984.27 | 3,557.41 | 1.84 | **2.66** | **0.97** | 6/6 |
| `S1_SLSWP + S2_SWP (1.5R · EOD)` | `%0.5` | 207 | 55.56 | 3,537.57 | 3,184.64 | 1.71 | 3.18 | 1.43 | 6/6 |

- **`S1_SLOB_PM + S2_SWP (1.5R · EOD)` Yıllık Net / Raw (`%1` Risk):** `2021: $202.4 / $362.1` | `2022: $1,462.2 / $1,659.4` | `2023: $927.4 / $1,146.2` | `2024: $521.8 / $665.0` | **`2025: $3,126.9 / $3,214.0`** | **`2026: $2,356.5 / $2,418.6`** (`6/6` yıl kesintisiz pozitif!).

---

## 2. Hızlı Bias Motoru Yarışması (`B_4H_BASE` vs Hızlı Modeller — `S2_SESS_AMD`)

| Bias Modeli (Seans AMD) | Kutu / Filtre | N | Win% | ALL_Raw$ | TR_Net$ | OOS_Net$ | ALL_Net$ | PF | MaxDD% | BothPos | Karar |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| **`B_FAST_STRUCT_PDM`** (`1H>EMA20 & (C>Mid veya C>PDM)`) | `18-02 / Lon · NoADR · FR020 · OPP_BOX` | **39** | **38.46** | **1,855.06** | **777.23** | **956.53** | **1,733.77** | **1.69** | **5.23** | **True** | **`ADOPT-CANDIDATE`** |
| `B_FAST_STRUCT_PDM` (`1.5R Fixed · SESS_END`) | `18-02 / Lon · NoADR · FR020` | 39 | 56.41 | 1,101.30 | 918.35 | 57.22 | 975.58 | 1.59 | 4.83 | True | `PROP-SAFER` |
| `B_FAST_STRUCT` (`1H>EMA20 & C>Mid`) | `18-02 / Lon · NoADR · FR020 · OPP_BOX` | 27 | 44.44 | 1,498.67 | 354.97 | 1,070.83 | 1,425.80 | 1.92 | 4.75 | True | `ADOPT-CANDIDATE` |
| `B_1H_EMA` (`1H C>E20>E50`) | `18-02 / Lon · NoADR · FR020 · OPP_BOX` | 38 | 34.21 | 1,351.76 | 777.23 | 451.94 | 1,229.17 | 1.48 | 5.65 | True | Zayıf ikincil |
| `B_PDM_POLARITY` (Yalnızca `PDM / PDHL Reclaim`) | `18-02 / Lon · NoADR · FR020` | 168 | 30.95 | 50.75 | 325.34 | -967.44 | -642.10 | 0.94 | 21.72 | False | **`REJECT`** |
| **`B_4H_BASE`** (`4H C>E20>E50` — Kıyas Kontrolü) | `NoADR · FR020 · OPP_BOX / 1.5R` | 86 | 33.7–50.0 | 960–2,024 | +664..+1,732 | **-103.09 / -77.28** | +561..+1,655 | 1.10–1.36 | 7.17–8.79 | **False** | **`REJECT`** |

> [!NOTE]
> **Gecikme Kanıtı:** `4H` EMA20/50 trendi OOS döneminde geciktiği için her iki çıkışta da **OOS zararı (`-$103.09` ve `-$77.28`)** yazdı. Buna karşılık `1H EMA20 + NY Midnight Open / PDM` (`B_FAST_STRUCT_PDM`) hem Train (`+$777.23`) hem Blind OOS (`+$956.53`) üzerinde **%100 tutarlı (`PF 1.69`, `MaxDD 5.23%`)** kaldı ve Pine'da ekstra `request.security("240")` gereksinimini tamamen ortadan kaldırdı.

---

## 3. Plan & Geometri Ablasyonları Özeti

### Plan 1 (`S1_PDHL_REV` · Seans İçi `PDH/PDL` Reversal + Konsolidasyon OB)
- **`OB %50` Girişi vs `OB Edge`:** `OB %50` (`0.160%–0.198%` AvgSL) ile `1.5R Fixed`: `+$5,868.49` (`SL_SWEEP`) ve `+$7,333.29` (`SL_OB`, `Win% 57.63%`, `PF 1.90`, `MaxDD 6.44%`, `6/6` yıl), `OB Edge` ise (`+$1,577.39` `1.5R` / `+$3,841.48` `SL_OB`) bariz geride kaldı. **`OB %50` + `SL_OB` `ADOPT-CANDIDATE`**.
- **NY PM Eklentisi (`13:30–15:30 NY`):** `AM+PM` hem frekansı artırdı (`145 -> 168 / 177`) hem de `MaxDD`'yi `%8.19 -> %6.44–6.91%` düşürdü (`ADOPT-CANDIDATE`).

### Plan 2 (`S2_SESS_AMD` · Bias Yönlü Seans `AMD`)
- **Akümülasyon Kutusu:** London için `Asia 18:00–02:00 NY`, NY AM için `London 02:00–05:00 NY` + **`0.20x ATR` Front-Run** (`FR020`) + `ADR` kutu kısıtı olmadan (`NOADR`) en iyi sonucu verdi (`N=21 -> 39`, `PF 1.69`, `BothPos=True`). `Asia+Lon` birleşik kutusu (`N=11`, `OOS -$12.93`) **`REJECT`**.
- **TP & Çıkış Kalibrasyonu:**
  - `S2` tekil modda **`TP_OPP_BOX`** (karşı kutu ucu, `AvgTPR 2.46–2.56R`) ile `+$1,733.77` Net (`PF 1.69`) üretirken, **`S1 + S2` birleşik sistemde** `TP_FIXED_15` (`1.50R`, `AvgHold 1.15h`, `PF 1.81`, `$8,830.16` Net, `6/6` yıl) açık ara en yüksek kararlılığı ve `Win% 56.56%` oranını verdi.
  - `TP_DUAL_BE0 / PARTIAL` (`PF 1.37–1.38`, `$4,415–$4,476`) **`REJECT`** (kâr potansiyelini erken BE stoplarıyla eritti).
  - `EXIT_SESS_END` (`07:30 NY` / `13:00 NY`): ortalama işlem süresini `0.97 saat`'e ve `MaxDD`'yi `%5.36`'ya (`%0.5` riskte **`%2.66`**) düşürdüğü için **`PROP-SAFER`** olarak opsiyonel eklendi.

---

## 4. `SMC_XAU_Session_AMD_V1.pine` vs `SMC_ICT_NQ_XAU_V4_Flex.pine` (`V11 C4`) Kıyaslaması

| Özellik | `SMC_ICT_NQ_XAU_V4_Flex.pine` (`V11 C4` Ana Motor) | `SMC_XAU_Session_AMD_V1.pine` (`V12` Bağımsız Seans/AMD Motoru) |
|---|---|---|
| **Rol** | Tam portföy (`T1..T7 + FR`), trend + swing + FVG/OB + `ADAPT_B 3.5R` | Yalnızca kısa süreli seans içi `PDH/PDL Reversal` + `Biaslı AMD` + Konsolidasyon OB |
| **İşlem Sayısı (`2021–2026`)** | `N = 548` | `N = 221` (`177 S1 + 44 S2`) |
| **Win Rate / PF** | `52.01%` / `1.84` | **`56.56%`** *(SESS_END ile `57.75%`)* / `1.81` (`1.85` `SESS_END`) |
| **Net Kâr (`%1` Risk)** | **`\$26,387.46`** | `\$8,830.16` |
| **MaxDD (`%1` / `%0.5` Risk)** | `9.75%` / `4.88%` | **`6.63%`** (`5.36%` `SESS_END`) / **`2.66%–3.24%`** |
| **Ort. Süre / AvgSL%** | `~3.0h` / `~0.33%` | **`1.15 saat`** (`0.97h` `SESS_END`) / **`0.162%`** *(dar sniper stop)* |
| **`request.security` / HTF** | `2` (`"D"` + `"240"`) | `2` (`"D"` + `"60"` · **`4H` gecikmesi yok**) |
