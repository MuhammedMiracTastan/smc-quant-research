<!-- Tarih / Saat: 2026-12-17 17:57 (+03:00) -->
# V10 Faz 6–8 Master Karar Raporu — Tükenme, V-Reclaim ve `T_CONT` Trend Devamı (XAUUSD M15)

## 1. Nihai Kural Karar Matrisi

| Faz | Kural | V9.9 Baz | V10 Stack | Pine v6 Kararı |
| --- | --- | --- | --- | --- |
| Faz 6 | E1 Post-TP Cooldown (8/12b) | ADOPT-CANDIDATE (+$557 Net, DD -0.96pp) | ADOPT-CANDIDATE (T6 hariç +$150 Net, +$141 Raw, Win %47.35; T6 dahil -) | KABUL · Varsayılan Açık (`use_post_tp_cd = true, 12b`, T6 hariç) |
| Faz 6 | E2 V-Reclaim OB İptali (%60/%70) | REJECT (0$ delta; TRAP6 -$1,346) | REJECT (SOLO T1 -$319, TRAP -$3,224) | ELENDİ (Eklenmez / Varsayılan Kapalı) |
| Faz 6 | E3 Climax Patlama Kovalama Engeli (2.0x/2.2x) | REJECT (-$328 .. -$836) | REJECT (2.5x ATR 2b mevcut kural üstün) | ELENDİ (Mevcut 2.5x ATR 2b korunur) |
| Faz 6 | E4 4H EMA Gecikme Kilidi (Block/Half) | REJECT (-$289 .. -$890) | REJECT (-$248 .. -$806) | ELENDİ |
| Faz 7 | T_CONT C1 (BOS + FVG / %50) | REJECT (OOS+ ama TR negatif) | REJECT | ELENDİ |
| Faz 7 | T_CONT C2 (Internal IDM Sweep · KER>=0.35 + X2 Structural LH/HL Trail) | ADOPT-CANDIDATE (+$5,352 Net, DD -2.38pp) | ADOPT-CANDIDATE (+$6,803 Net, OOS 2x, PF 1.51, 6/6 yıl) | KABUL · Pine v6'ya Varsayılan Açık Entegre (`T_CONT`) |
| Faz 7 | T_CONT X3 Chandelier Trailing (2.0x/2.5x ATR) | ADOPT (+$3,396, daha düşük kâr) | REJECT (TR -$190; X2 Yapısal LH/HL üstün) | İkincil Seçenek (Varsayılan X2 Structural LH/HL) |

## 2. Birleşik Portföy Doğrulaması (`Raw $0` + `$7/lot` ECN)

| Variant | N | T7_N | Win% | TR_Raw$ | OOS_Raw$ | ALL_Raw$ | RawPF | TR_Net$ | OOS_Net$ | ALL_Net$ | PF | MaxDD% | AvgHoldH | AvgR | PosYrs | BothPos | dTR_Net$ | dOOS_Net$ | dALL_Net$ | dALL_Raw$ | dDD% | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BASE_V10 | 702 | 0 | 47.15 | 10791.07 | 5106.80 | 15897.87 | 1.44 | 9680.00 | 4454.69 | 14134.69 | 1.38 | 12.44 | 2.97 | 0.16 | 6/6 | True | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | SOLO-VALID |
| V10_E1_T15ONLY_CD8 | 697 | 0 | 47.35 | 10841.73 | 5197.09 | 16038.82 | 1.44 | 9733.88 | 4551.17 | 14285.05 | 1.38 | 12.44 | 2.97 | 0.16 | 6/6 | True | 53.88 | 96.48 | 150.36 | 140.95 | 0.00 | ADOPT-CANDIDATE |
| V10_E1_T15ONLY_CD12 | 697 | 0 | 47.35 | 10841.73 | 5197.09 | 16038.82 | 1.44 | 9733.88 | 4551.17 | 14285.05 | 1.38 | 12.44 | 2.97 | 0.16 | 6/6 | True | 53.88 | 96.48 | 150.36 | 140.95 | 0.00 | ADOPT-CANDIDATE |
| V10+TCONT_C2_K35_ST | 750 | 52 | 47.20 | 13464.29 | 9579.20 | 23043.49 | 1.58 | 12088.82 | 8848.76 | 20937.59 | 1.51 | 12.44 | 3.10 | 0.20 | 6/6 | True | 2408.82 | 4394.07 | 6802.90 | 7145.62 | 0.00 | ADOPT-CANDIDATE |
| V10+TCONT_C2_K35_ST_1530 | 750 | 52 | 47.20 | 13553.20 | 9475.74 | 23028.94 | 1.57 | 12175.79 | 8743.70 | 20919.48 | 1.50 | 12.44 | 3.09 | 0.20 | 6/6 | True | 2495.79 | 4289.01 | 6784.79 | 7131.07 | 0.00 | ADOPT-CANDIDATE |
| V10+TCONT_C2_K30_ST | 766 | 68 | 47.00 | 13457.02 | 9236.38 | 22693.39 | 1.55 | 12022.45 | 8478.96 | 20501.41 | 1.48 | 11.77 | 3.13 | 0.19 | 6/6 | True | 2342.45 | 4024.27 | 6366.72 | 6795.52 | -0.67 | ADOPT-CANDIDATE |
| V10+TCONT_C2_K40_ST | 734 | 35 | 47.55 | 13155.14 | 9106.14 | 22261.27 | 1.57 | 11805.86 | 8396.97 | 20202.83 | 1.50 | 12.44 | 3.09 | 0.20 | 6/6 | True | 2125.86 | 3942.28 | 6068.14 | 6363.40 | 0.00 | ADOPT-CANDIDATE |
| V10+TCONT_K35+E1_CD12 | 741 | 52 | 47.10 | 13162.31 | 8867.24 | 22029.55 | 1.56 | 11805.26 | 8158.34 | 19963.59 | 1.49 | 12.44 | 3.09 | 0.20 | 6/6 | True | 2125.26 | 3703.65 | 5828.90 | 6131.68 | 0.00 | ADOPT-CANDIDATE |
| V10+TCONT_K35+E1_T15_CD12 | 744 | 52 | 47.31 | 13416.45 | 9595.84 | 23012.29 | 1.58 | 12050.61 | 8872.63 | 20923.24 | 1.51 | 12.44 | 3.10 | 0.20 | 6/6 | True | 2370.61 | 4417.94 | 6788.55 | 7114.42 | 0.00 | ADOPT-CANDIDATE |
| PROP_COMEX_V10 | 651 | 0 | 47.16 | 10367.26 | 4978.87 | 15346.13 | 1.44 | 9323.34 | 4391.87 | 13715.22 | 1.38 | 10.35 | 3.04 | 0.16 | 6/6 | True | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | SOLO-VALID |
| PROP_COMEX_V10+TCONT_K35 | 700 | 52 | 47.29 | 13120.51 | 9784.41 | 22904.92 | 1.60 | 11810.60 | 9114.81 | 20925.41 | 1.53 | 11.31 | 3.17 | 0.21 | 6/6 | True | 2487.26 | 4722.94 | 7210.19 | 7558.79 | 0.96 | ADOPT-CANDIDATE |
| V10+TCONT_K35_RISK05 | 750 | 52 | 47.20 | 5530.36 | 3785.39 | 9315.75 | 1.54 | 4936.87 | 3457.40 | 8394.28 | 1.47 | 6.27 | 3.10 | 0.19 | 6/6 | True | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | BASE |

## 3. Yıllık Kırılım (`2021–2026`)

| Variant | 2021_Net | 2021_Raw | 2022_Net | 2022_Raw | 2023_Net | 2023_Raw | 2024_Net | 2024_Raw | 2025_Net | 2025_Raw | 2026_Net | 2026_Raw |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BASE_V10 | $900 | $1,263 | $2,025 | $2,374 | $6,754 | $7,154 | $574 | $968 | $1,442 | $1,618 | $2,439 | $2,521 |
| V10+TCONT_C2_K35_ST | $307 | $687 | $1,580 | $2,025 | $10,201 | $10,752 | $1,374 | $1,781 | $767 | $971 | $6,708 | $6,827 |
| V10+TCONT_C2_K30_ST | $675 | $1,069 | $1,402 | $1,870 | $9,946 | $10,519 | $1,279 | $1,707 | $807 | $1,012 | $6,394 | $6,517 |
| PROP_COMEX_V10+TCONT_K35 | $530 | $900 | $912 | $1,346 | $10,369 | $10,875 | $1,455 | $1,827 | $571 | $768 | $7,089 | $7,190 |

## 4. `SMC_ICT_NQ_XAU_V4_Flex.pine` Entegrasyon Özeti (`request.security == 2`)

- Mevcut `"D"` çağrısına `d1Adr14 = ta.sma(high - low, 14)[1]`, mevcut `chk_htf` çağrısına `htfAtr14 = ta.atr(14)[1]` ve `htfE20Prev = ta.ema(close, 20)[4]` paketlendi (`0` ek `request.security`, tümü `[1]`+`lookahead_on`).
- **`T_CONT` (`C2 Internal IDM Sweep + X2 Structural LH/HL Trail`):** Sıkı trend rejimi (`4H |EMA20-EMA50| >= 0.25*4H_ATR + eğim`, M15 `close >/< EMA20 & EMA50`, `KER(10) >= 0.35`, `dayRng < 0.75*ADR`, London/NY) altında `3-5` barlık karşı çekilme ucunu fitille süpürüp `Q60 + >=0.40 ATR` gövdeyle trend yönünde kapatan mumda tetiklenir. `2R` temasında stop `+1.5R`'a kilitlenir, ardından her yeni M15 `BOS` kapanışında stop onaylı `HL/LH ± 0.15x ATR`'a çekilir.
- **`E1 Post-TP Cooldown`:** `T6 Scalp` hariç `T1..T5/T7` TP aldıktan sonra `12` bar aynı yönde tekrar girişi engelleyerek hem `V9.9` (`+$557 Net / -0.96pp DD`) hem `V10` (`+$150 Net / +$141 Raw`) üzerinde `ADOPT-CANDIDATE` olduğu için varsayılan açık (`use_post_tp_cd = true, 12b`) olarak eklendi.
- **Elenen Kurallar (`E2 V-Reclaim`, `E3 2.0/2.2x Burst`, `E4 4H Lag`, `T_CONT C1 BOS+FVG`):** Hem `Raw $0` hem `$7/lot` ECN'de `BothPos` pozitif değer katamadığı için koda eklenmedi.
