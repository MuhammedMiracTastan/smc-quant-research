<!-- Tarih / Saat: 2026-12-18 15:28 (+03:00) -->
# `V11` XAUUSD (`M15`) Master Araştırma & Pine v6 Karar Raporu

> [!IMPORTANT]
> **Test Disiplini:** Sıfır lookahead (`htf_close_time <= ltf_time`, aynı barda SL+TP temasında istisnasız **ÖNCE SL**), gerçek tarihsel spread + `$0.05` kayma, `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01`, `$10,000` ayrı başlangıç sermayesi, `Raw $0` & `$7/lot ECN` yan yana raporlanmıştır.
> **Baz Çizgi (`V10_LIVE_BASE` = `V10+M1b_HYB+M2a_035_FLT`):** `N=695`, `Win%=48.63%`, `AvgSL%=0.33%`, `ALL_Raw=$25,212.48` (`RawPF 1.65`), `TR_Net=$13,695.34 / OOS_Net=$9,450.22 = $23,145.55`, `PF=1.58`, `MaxDD=10.20%`, `AvgHold=3.08h`, `6/6` yıl (`2025` yalnızca `+$277.5` zayıftı), `%0.5 Prop Risk`: `$9,020.84 Net / MaxDD 5.05%`.

---

## 1. Yönetici Özeti ve Final Karşılaştırma Tablosu

| Paket / Mimari | N | Win% | TR_Raw$ | OOS_Raw$ | ALL_Raw$ | TR_Net$ | OOS_Net$ | ALL_Net$ | PF | MaxDD% | PosYrs | BothPos | ΔNet$ | ΔDD% | Karar |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| **`V10_LIVE_BASE` (Baz)** | 695 | 48.63 | 15,054.52 | 10,157.96 | 25,212.48 | 13,695.34 | 9,450.22 | 23,145.55 | 1.58 | 10.20 | 6/6 | True | 0.00 | 0.00 | `BASE` |
| `C3`: `+ T5 (1-Bar, FVG %50, %65 SL)` | 661 | 50.68 | 16,908.83 | 10,913.27 | 27,822.10 | 15,545.05 | 10,243.99 | 25,789.05 | 1.67 | 10.72 | 6/6 | True | +2,643.50 | +0.52 | `ADOPT-CANDIDATE` |
| `C1`: `+ T5 FVG %50 + T6 (4H/M1b Bias · 2.5R)` | 548 | 51.28 | 12,998.46 | 14,695.74 | 27,694.21 | 11,872.62 | 14,092.00 | 25,964.62 | 1.83 | 9.84 | 6/6 | True | +2,819.07 | -0.36 | `ADOPT-CANDIDATE` |
| `C2`: `T5 (2-Bar, FVG %50) + T6 (4H/M1b · 2.5R)` | 549 | 51.18 | 12,989.53 | 14,480.50 | 27,470.03 | 11,868.69 | 13,876.49 | 25,745.18 | 1.82 | 9.85 | 6/6 | True | +2,599.63 | -0.35 | `ADOPT-CANDIDATE` |
| **`C4` (FİNAL LİDER): `C1 + ADAPT_B (KER>=0.35 & Vol>=1.0 -> +1.5R Kilit & 3.5R)`** | **548** | **52.01** | **13,587.65** | **14,808.70** | **28,396.35** | **12,389.55** | **13,997.92** | **26,387.46** | **1.84** | **9.75** | **6/6** | **True** | **+3,241.91** | **-0.45** | **`ADOPT-CANDIDATE`** |
| `C5`: `C2 + ADAPT_B` | 549 | 51.91 | 13,565.20 | 14,636.97 | 28,202.17 | 12,368.85 | 13,825.89 | 26,194.74 | 1.84 | 9.74 | 6/6 | True | +3,049.19 | -0.46 | `ADOPT-CANDIDATE` |

### `%0.5` Prop Risk Doğrulaması (`$10,000` Hesap · `V10` vs `V11`)

| Strateji (`%0.5` Risk) | N | Win% | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | PosYrs | BothPos |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `V10_LIVE_BASE (0.5% Prop)` | 695 | 48.63 | 9,898.97 | 9,020.84 | 1.55 | 5.05 | 6/6 | True |
| `C1: T5 FVG %50 + T6 (4H/M1b · 2.5R)` | 548 | 51.28 | 10,692.52 | 9,965.03 | 1.77 | 4.91 | 6/6 | True |
| **`C4: C1 + ADAPT_B_35`** | **548** | **52.01** | **10,938.25** | **10,094.96** | **1.79** | **4.88** | **6/6** | **True** |

### Yıllık Kırılım (`2021–2026` · Net$ / Raw$)

| Model | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---:|---:|---:|---:|---:|---:|
| `V10_LIVE_BASE` | \$988 / \$1,361 | \$1,820 / \$2,225 | \$10,887 / \$11,469 | \$2,464 / \$2,861 | \$278 / \$483 | \$6,709 / \$6,814 |
| `C1` | \$1,464 / \$1,736 | \$2,905 / \$3,255 | \$7,504 / \$8,007 | \$2,304 / \$2,646 | \$2,030 / \$2,189 | \$9,758 / \$9,861 |
| **`C4` (`V11` Lider)** | **\$1,412 / \$1,707** | **\$3,304 / \$3,689** | **\$7,673 / \$8,192** | **\$2,336 / \$2,734** | **\$1,784 / \$2,044** | **\$9,878 / \$10,031** |

> `2025` gibi zor yatay/kırılımlı yılda bile `V11 C4` net kârı `\$278 -> \$1,784` (`6.4x`) seviyesine yükseldi; 6 yılın tamamı `>= +\$1,412` Net üretti.

---

## 2. Modül Bazlı Ayrıntılı Bulgular & Etiketler

### Modül 1 — Global Konsolidasyon Kilidi & `no_overlap` Paritesi ([v11_xau_chop_t6_report.md](./v11_xau_chop_t6_report.md))

| Kural / Varyant | N | Win% | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | BothPos | ΔNet$ | ΔDD% | Etiket |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| `PINE_T1_6_ALLOW_OVERLAP` (Pine mevcut açık pozisyonda yeni sinyal) | 779 | 47.50 | 23,165.30 | 20,869.03 | 1.47 | 15.55 | True | -2,276.52 | +5.35 | **`REJECT`** (Pine'a `not plan_active` eklenmeli!) |
| `GC1_GLOBAL_VOL>=0.75` | 652 | 49.39 | 23,820.85 | 21,975.59 | 1.59 | 9.49 | True | -1,169.96 | -0.71 | `REJECT` |
| `GC1_GLOBAL_VOL>=0.80` | 622 | 48.71 | 16,578.60 | 14,968.37 | 1.44 | 11.47 | True | -8,177.18 | +1.27 | `REJECT` |
| `GC2_ALL_KER>=0.25` | 496 | 50.81 | 20,715.90 | 19,147.60 | 1.71 | 9.35 | True | -3,997.95 | -0.85 | `REJECT` |
| `GC2_NONREV_KER>=0.25 (T3,T6,T7)` | 608 | 49.51 | 23,872.59 | 22,038.02 | 1.64 | 8.87 | True | -1,107.53 | -1.33 | `REJECT` *(İsteğe bağlı DD düşürücü)* |
| `GC3_ALL_COMP<2.2_RVOL<1.0` | 688 | 48.84 | 23,203.54 | 21,146.35 | 1.54 | 10.08 | True | -1,999.20 | -0.12 | `REJECT` |
| `GC4_GC1(0.80)+GC3_ALL` | 618 | 48.87 | 16,626.43 | 15,018.74 | 1.44 | 9.95 | True | -8,126.81 | -0.25 | `REJECT` |

**Teşhis:**
1. **`T1..T6` Tek Aktif İşlem Kilidi (`not plan_active`):** Python simülatörü her zaman tek açık pozisyon kuralıyla (`busy_until`) çalıştığı hâlde Pine tarafında `T1..T6` açık pozisyon varken yeni kutu çizebiliyordu. Çakışmaya izin verildiğinde Net kâr `-\$2,276.52` düşüp `MaxDD` `%10.20 -> %15.55` fırladığı için Pine'a **`not plan_active` opsiyonu (varsayılan açık)** eklendi.
2. **Global `vol_ratio >= 0.80` & `KER >= 0.25` Neden `REJECT` Oldu?** Altın'da en kaliteli `T1/T2/T5/FR` likidite süpürmeleri sıkça düşük hacimli Asya/Londra başı cep bölgelerinden kalktığı için `GC1/GC2` tersine dönüşleri boğdu. `vol_ratio < 0.80 / KER < 0.25` kilidinin yalnızca `T3`'te kalması doğrudur.

---

### Modül 2 — `T6 SCALP` Stop Yarılama, Bias Hizalaması & Yüksek RR

- **Baseline `T6` MAE Teşhisi (`380` işlem / `190` Net kazanan):** Ortalama SL `%0.326`, Maks SL `%1.181`. Kazananlarda ortalama MAE `0.361R`, P75 `0.588R`, P90 `0.737R`. Stop `0.75x` yapıldığında kazananların `%90.53`'ü, `0.65x`'te `%82.11`'i, `0.50x`'te `%71.05`'i hayatta kalsa da, daralan stop lotu büyüttüğü için `$7/lot` ECN vergisi `\$967.60 -> \$1,138-\$1,172` bandına fırlıyor ve erken iğneler Solo kârı `-\$740`..`-\$3,651`, Portföy kârını `-\$3,581`..`-\$6,810` düşürüyor.

| `T6` Varyantı (Solo & Portföy) | N | Win% | AvgSL% | ALL_Raw$ | ALL_Net$ | ECN_Tax$ | PF | MaxDD% | BothPos | ΔNet$ | Etiket |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `T6_SOLO_BASE (1.0x, 1.5R, NoBias)` | 380 | 50.00 | 0.33 | 6,181.45 | 5,213.85 | 967.60 | 1.31 | 11.47 | True | 0.00 | `BASE` |
| `T6_SL_0.75x` / `0.65x` / `0.50x` (Solo) | 232–332 | 46.5–49.7 | 0.19–0.26 | 2,701–5,600 | 1,563–4,474 | 915–1,139 | 1.10–1.28 | 11.5–12.6 | True | -740..-3,651 | **`REJECT`** |
| `T6_SL1.00_BIAS_4H_OR_M1B_ANY` (Solo, 1.5R) | 253 | 55.34 | 0.36 | 6,451.09 | 5,771.61 | 679.49 | 1.58 | 8.59 | True | +557.76 | `ADOPT-CANDIDATE` |
| **`T6_SL1.00_4H_OR_M1B_ANY_RR2.5` (Solo)** | **252** | **51.98** | **0.36** | **7,577.50** | **6,828.05** | **749.45** | **1.64** | **9.32** | **True** | **+1,614.20** | **`ADOPT-CANDIDATE`** |
| `T6_SL1.00_4H_OR_M1B_ANY_LOCK15_3R` (Solo) | 251 | 51.39 | 0.36 | 7,483.76 | 6,288.27 | 1,195.48 | 1.61 | 9.63 | True | +1,074.42 | `ADOPT-CANDIDATE` |
| `T6_SL1.00_4H_OR_M1B_ANY_RR2.0_2h` (Solo) | 259 | 56.37 | 0.36 | 5,912.14 | 5,196.87 | 715.27 | 1.65 | 7.95 | True | -16.98 | **`PROP-SAFER`** |
| **`PORT_T6_SL1.00_4H_M1B_RR2.5`** (Portföy) | **581** | **48.88** | **0.34** | **25,598.82** | **23,825.65** | **1,773.17** | **1.72** | **9.83** | **True** | **+680.10** | **`ADOPT-CANDIDATE`** |
| `PORT_T6_SL0.65_4H_M1B_RR2.0` (Portföy) | 569 | 46.75 | 0.31 | 20,474.99 | 18,674.93 | 1,800.06 | 1.56 | 10.99 | True | -4,470.62 | **`REJECT`** |

**Teşhis:** `T6` için gereken değişiklik stopu kısmak değil, **`4H` veya `M1b PDHL Orderflow` biasıyla uyumlu yönde çalışıp (`128` ters scalp'ı eleyip) hedefi `2.5R`'a uzatmaktır**. Bu değişiklik Solo `T6` kârını `+$1,614.20`, ana portföy `PF`'ini `1.58 -> 1.72` ve OOS net kârını `+$9,450 -> +$13,419` seviyesine çıkardı. (`2h` zaman sınırı ise DD'yi `7.95%`'e çektiği için opsiyonel `PROP-SAFER` olarak işaretlendi.)

---

### Modül 3 — `LQ Sweep + PDH/PDL` Reversal Yenileme (`T5`)

- **`T5` Solo MAE Teşhisi (`83` kazanan / `201` işlem):** Ortalama MAE `0.388R`, P75 `0.530R`, P90 `0.810R`.

| `T5` / Reversal Varyantı | N | Win% | AvgSL% | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | BothPos | ΔNet$ | Etiket |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `T5_SOLO_BASE (1-Bar, FVG_EDGE, 0.65)` | 201 | 41.29 | 0.33 | 1,839.35 | 1,389.46 | 1.14 | 17.18 | False | 0.00 | `BASE` |
| `T5_1BAR_FVG_50_0.65` (Solo) | 160 | 45.00 | 0.30 | 2,599.43 | 2,225.37 | 1.28 | 11.82 | False | +835.91 | `ADOPT (Port)` |
| `T5_1BAR_OTE50_0.65` / `0.75` (Solo) | 270–285 | 35.9–36.8 | 0.21–0.25 | -1,406..-1,008 | -2,118..-1,768 | 0.87–0.89 | 26.1–26.9 | False | -3,507..-3,157 | **`REJECT`** |
| `M3_PORT_2BAR_T123_ONLY` | 695 | 48.63 | 0.33 | 25,212.48 | 23,145.55 | 1.58 | 10.20 | True | 0.00 | Nötr |
| `M3_PORT_REP_T5_2BAR_FVG_EDGE_0.65` | 699 | 49.21 | 0.33 | 26,158.20 | 24,063.24 | 1.61 | 11.48 | True | +917.69 | `ADOPT-CANDIDATE` |
| **`M3_PORT_REP_T5_1BAR_FVG_50_0.65`** | **661** | **50.68** | **0.33** | **27,822.10** | **25,789.05** | **1.67** | **10.72** | **True** | **+2,643.50** | **`ADOPT-CANDIDATE`** |
| `M3_PORT_REP_T5_2BAR_FVG_50_0.65` | 662 | 50.60 | 0.33 | 27,483.34 | 25,453.19 | 1.66 | 10.65 | True | +2,307.64 | `ADOPT-CANDIDATE` |
| `M3_PORT_ADD_T5_2BAR_LQ_PDHL_OTE50_0.65` | 1135 | 44.67 | 0.25 | 39,438.87 | 35,207.59 | 1.41 | 24.13 | True | +12,062.04 | **`REJECT` (`MaxDD +13.93pp`!)** |

**Teşhis:** `T5` girişini `FVG Edge` yerine **`FVG %50` (orta nokta)** derin limite çekmek sahte fitil iğnelerinde dolumu keserek `T5` Solo kazanma oranını `%41.29 -> %45.00`'e, Solo DD'yi `%17.18 -> %11.82`'ye, portföy net kârını ise **`+$2,643.50`** yükseltti (`BothPos=True`). `OTE %50` ve `Asia/Lon` ekleyip hacmi `1135` işleme şişirmek `MaxDD`'yi `%24` üzerine taşıdığı için reddedildi.

---

### Modül 4 — Altın Seans İçi Giriş & Dinamik Range Genişletme (`ADAPT_A / ADAPT_B`)

| Varyant | N | Win% | ALL_Raw$ | ALL_Net$ | PF | MaxDD% | AvgHoldH | AdaptN | BothPos | ΔNet$ | ΔDD% | Etiket |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| `M4_GOLD_SESS_ONLY` (`02-05` + `08:15-12:00 NY`) | 578 | 48.10 | 17,618.87 | 16,177.88 | 1.53 | 12.87 | 3.03 | 0 | True | -6,967.67 | +2.67 | **`REJECT`** |
| `STD_ADAPT_A_4b_L1.5_TP3.5R` | 696 | 48.85 | 23,290.04 | 20,775.02 | 1.55 | 10.29 | 3.02 | 29 | True | -2,370.53 | +0.09 | **`REJECT`** |
| `STD_ADAPT_A_4b_L1.5_TRAIL_EOD1630` | 696 | 48.85 | 22,768.40 | 20,265.45 | 1.53 | 10.29 | 3.02 | 29 | True | -2,880.10 | +0.09 | **`REJECT`** |
| **`STD_ADAPT_B_KER35_VOL10_TP3.5R`** | **696** | **49.28** | **26,716.97** | **24,132.70** | **1.60** | **11.67** | **3.03** | **47** | **True** | **+987.15** | **+1.47** | **`ADOPT-CANDIDATE`** *(C4 ile DD -0.45pp)* |
| `STD_ADAPT_B_KER35_VOL10_TRAIL_EOD1630` | 694 | 48.99 | 24,961.67 | 22,091.56 | 1.57 | 11.62 | 3.06 | 46 | True | -1,053.99 | +1.42 | **`REJECT`** |

**Teşhis:**
- Giriş saatlerini daraltmak (`02-05` + `08:15-12:00 NY`) karlı erken Londra ve geç NY fırsatlarını kestiği için reddedildi; mevcut `V10` penceresi korunmalıdır.
- Hız bazlı `ADAPT_A` erken sıçramada gereksiz geri çekilmelerde `+1.5R` kilidine çarpıp `3.5R` yerine erken kapandı. Buna karşılık **`ADAPT_B` (`+1.5R` anında `KER10 >= 0.35` VE `vol_ratio >= 1.0` ise SL'i `+1.5R`'a çek + TP'yi `3.5R`'a genişlet)**: hem `V10` bazını (`+$987`) hem de final `C4` portföyünü (`$25,964.62 -> $26,387.46`, `Win% %52.01`, `PF 1.84`, `MaxDD %9.75`, `0` ek `security`) iyileştirdi!

---

## 3. `SMC_ICT_NQ_XAU_V4_Flex.pine` Entegrasyon Planı (`request.security == 2`)

1. **`use_no_overlap` (`T1..T6` Tek Aktif İşlem Kilidi — Varsayılan: `true`):** Python simülatörüyle pariteyi sağlar; açık `plan_active` varken yeni `T1..T6` açılmasını önler (`MaxDD` `%15.55 -> %10.20`).
2. **`t5_entry_mode` (`"FVG %50 (V11)"` Varsayılan | `"FVG Edge"` | `"MSS Close"`):** `T5` limiti FVG orta noktasına çekilerek `+$2,643.50` Net ve `+2.05pp` Win Rate kazanımı sağlar. (`t5_2bar_reclaim` opsiyonel `false` varsayılanlı input olarak korunur.)
3. **`t6_bias_mode` (`"4H veya M1b Bias (V11)"` Varsayılan | `"Serbest"`) + `t6_tp_rr = 2.50` (Varsayılan):** `T6` ters yönlü zayıf scalpları keser, TP'yi `2.5R`'a taşır (`PF 1.58 -> 1.72`). Opsiyonel `t6_max_hold_bars` (`0` kapalı, `8` = `2h` `PROP-SAFER`) eklenir.
4. **`use_adapt_b_tp` (`ADAPT_B: KER>=0.35 & Vol>=1.0 -> +1.5R Kilit & 3.5R TP` — Varsayılan: `true`):** `T1..T5` ve `FR` pozisyonları `+1.5R` gördüğü anda `ker10 >= 0.35 and vol_ratio >= 1.0` ise stopu `+1.5R`'a kilitler ve Swing hedefi `3.5R`'a genişletir (`$26,387.46` Net, `6/6` yıl, `PF 1.84`).
5. **Elenenler (`GC1..GC4` Global Chop, `T6` Stop Yarılama, `T5 OTE %50`, `ADAPT_A`, `GOLD_SESS_ONLY`)** entegre edilmez / varsayılan kapalı tutulur.
