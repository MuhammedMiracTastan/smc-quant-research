<!-- Tarih / Saat: 2026-11-27 17:19 (+03:00) -->
# SMC Bot V6.1 Rafinasyon ve Ablasyon Raporu (`EURUSD + XAUUSD`)

- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + `\$7/lot` ECN komisyonu
- **Hedef Kriterler:** Blind OOS `Max DD < %6.0` ve `ECN PF >= 1.30`

## 1. TRAIN (`2022–2023`) Tek Faktorlu Ablasyon Sonuclari

| Config | Trades | Win% | EU_ECN | XAU_ECN | Port_Raw | Port_ECN | ECN_PF | ExpR | AvgWinR | AvgLossR | MaxDD% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| H3_ANTI_EXT20 | 67 | 40.30 | -397.33 | 1152.57 | 879.56 | 755.24 | 1.42 | 0.21 | 1.82 | -0.87 | 3.72 |
| H5b_NY_ONLY | 58 | 43.10 | -228.25 | 502.47 | 367.25 | 274.22 | 1.19 | 0.09 | 1.33 | -0.85 | 2.93 |
| BASE | 145 | 36.55 | -649.41 | 761.56 | 359.88 | 112.15 | 1.03 | 0.01 | 1.60 | -0.90 | 8.29 |
| P1_PROP_RISK035_SCALE | 145 | 36.55 | -441.36 | 586.95 | 58.97 | -30.07 | 0.98 | -0.02 | 1.17 | -0.70 | 4.45 |
| H5a_EARLY_LDN_NY | 151 | 34.44 | -857.36 | 695.50 | 110.30 | -161.86 | 0.96 | -0.02 | 1.60 | -0.87 | 11.12 |
| T2_PARTIAL40_TRAIL | 145 | 36.55 | -754.73 | 417.87 | -92.00 | -336.86 | 0.92 | -0.05 | 1.43 | -0.90 | 9.20 |
| T1_WIDE_TRAIL | 145 | 31.72 | -885.23 | 459.51 | -180.57 | -425.71 | 0.90 | -0.06 | 1.70 | -0.88 | 11.28 |
| T3_BE10_TRAIL25_CAP4R | 145 | 34.48 | -784.37 | 275.71 | -263.58 | -508.65 | 0.88 | -0.07 | 1.45 | -0.88 | 10.79 |
| H4_STRONG_H4 | 107 | 32.71 | -300.53 | -232.00 | -357.04 | -532.53 | 0.83 | -0.09 | 1.55 | -0.89 | 9.42 |
| H1_CE50 | 136 | 29.41 | -989.55 | -72.48 | -819.48 | -1062.03 | 0.73 | -0.16 | 1.44 | -0.83 | 17.02 |
| H2_FVG030_BOS | 42 | 26.19 | -300.68 | -338.86 | -580.04 | -639.54 | 0.53 | -0.31 | 1.35 | -0.89 | 8.13 |

## 2. Secilen Aday Konfigurasyonlar (Yalnizca TRAIN Verisiyle)

```text
M2Config(name='BASE', entry_mode='EDGE', min_fvg_atr=0.2, require_micro_bos=False, max_h4_ext_atr=99.0, h4_ema_mode='EMA50_200', sessions='LDN_NY', exit_profile='T0_BASE', risk_pct=0.005, use_prop_dd_scale=False)
M2Config(name='C1_TRAIN_BEST_RAW', entry_mode='EDGE', min_fvg_atr=0.2, require_micro_bos=False, max_h4_ext_atr=2.0, h4_ema_mode='EMA50_200', sessions='LDN_NY', exit_profile='T0_BASE', risk_pct=0.005, use_prop_dd_scale=False)
M2Config(name='C2_TRAIN_BEST_PROP', entry_mode='EDGE', min_fvg_atr=0.2, require_micro_bos=False, max_h4_ext_atr=2.0, h4_ema_mode='EMA50_200', sessions='LDN_NY', exit_profile='T0_BASE', risk_pct=0.0035, use_prop_dd_scale=True)
M2Config(name='C3_CONSERVATIVE_PROP', entry_mode='EDGE', min_fvg_atr=0.2, require_micro_bos=False, max_h4_ext_atr=2.0, h4_ema_mode='EMA50_200', sessions='LDN_NY', exit_profile='T0_BASE', risk_pct=0.0035, use_prop_dd_scale=True)
```

### Adaylarin TRAIN (`2022–2023`) Ozeti

| Config | Trades | Win% | EU_ECN | XAU_ECN | Port_ECN | ECN_PF | MaxDD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BASE | 145 | 36.55 | -649.41 | 761.56 | 112.15 | 1.03 | 8.29 |
| C1_TRAIN_BEST_RAW | 67 | 40.30 | -397.33 | 1152.57 | 755.24 | 1.42 | 3.72 |
| C2_TRAIN_BEST_PROP | 67 | 40.30 | -266.43 | 786.56 | 520.14 | 1.42 | 2.60 |
| C3_CONSERVATIVE_PROP | 67 | 40.30 | -266.43 | 786.56 | 520.14 | 1.42 | 2.60 |

## 3. BLIND OOS (`2024–2026`) Dogrulama (`EURUSD + XAUUSD`)

| Config | Scope | Trades | Win% | Raw_Net | ECN_Net | ECN_PF | ExpR | AvgWinR | AvgLossR | MaxDD% | GoalPass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BASE | EURUSD | 164 | 42.07 | 1036.17 | 544.49 | 1.13 | 0.07 | 1.38 | -0.89 | 10.96 | - |
| BASE | XAUUSD | 166 | 36.75 | 950.92 | 870.91 | 1.21 | 0.09 | 1.59 | -0.78 | 8.39 | - |
| BASE | PORTFOLIO | 330 | 39.39 | 1987.09 | 1415.40 | 1.17 | 0.08 | 1.48 | -0.83 | 15.67 | FAIL |
| C1_TRAIN_BEST_RAW | EURUSD | 102 | 39.22 | 201.33 | -87.84 | 0.97 | -0.01 | 1.30 | -0.86 | 11.43 | - |
| C1_TRAIN_BEST_RAW | XAUUSD | 95 | 34.74 | 179.87 | 134.16 | 1.06 | 0.03 | 1.52 | -0.77 | 5.41 | - |
| C1_TRAIN_BEST_RAW | PORTFOLIO | 197 | 37.06 | 381.19 | 46.31 | 1.01 | 0.01 | 1.40 | -0.82 | 13.74 | FAIL |
| C2_TRAIN_BEST_PROP | EURUSD | 102 | 39.22 | 125.27 | -21.24 | 0.98 | -0.01 | 1.30 | -0.86 | 5.69 | - |
| C2_TRAIN_BEST_PROP | XAUUSD | 95 | 34.74 | 47.48 | 15.84 | 1.01 | 0.03 | 1.52 | -0.77 | 3.42 | - |
| C2_TRAIN_BEST_PROP | PORTFOLIO | 197 | 37.06 | 141.75 | 15.64 | 1.01 | 0.01 | 0.90 | -0.52 | 5.95 | FAIL |
| C3_CONSERVATIVE_PROP | EURUSD | 102 | 39.22 | 125.27 | -21.24 | 0.98 | -0.01 | 1.30 | -0.86 | 5.69 | - |
| C3_CONSERVATIVE_PROP | XAUUSD | 95 | 34.74 | 47.48 | 15.84 | 1.01 | 0.03 | 1.52 | -0.77 | 3.42 | - |
| C3_CONSERVATIVE_PROP | PORTFOLIO | 197 | 37.06 | 141.75 | 15.64 | 1.01 | 0.01 | 0.90 | -0.52 | 5.95 | FAIL |

## 4. Yillik ECN Net Dagilimi (`EURUSD + XAUUSD` Portfoyu, `$`)

| Config | 2022 | 2023 | 2024 | 2025 | 2026 | Total_ECN |
| --- | --- | --- | --- | --- | --- | --- |
| BASE | 404.14 | -291.98 | 597.91 | -127.65 | 945.14 | 1527.55 |
| C1_TRAIN_BEST_RAW | 477.64 | 277.60 | 154.36 | -562.71 | 454.66 | 801.56 |
| C2_TRAIN_BEST_PROP | 338.67 | 181.47 | 76.47 | -144.27 | 83.44 | 535.78 |
| C3_CONSERVATIVE_PROP | 338.67 | 181.47 | 76.47 | -144.27 | 83.44 | 535.78 |

## 5. Ek Genelleme Testi: `GBPUSD` Holdout (`2024–2026`)

| Config | Scope | Trades | Win% | Raw_Net | ECN_Net | ECN_PF | MaxDD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BASE | GBPUSD_HOLDOUT | 166 | 33.73 | -623.53 | -985.78 | 0.77 | 13.19 |
| C1_TRAIN_BEST_RAW | GBPUSD_HOLDOUT | 95 | 28.42 | -797.21 | -1011.62 | 0.59 | 12.81 |
| C2_TRAIN_BEST_PROP | GBPUSD_HOLDOUT | 95 | 28.42 | -348.15 | -463.37 | 0.64 | 6.16 |
| C3_CONSERVATIVE_PROP | GBPUSD_HOLDOUT | 95 | 28.42 | -348.15 | -463.37 | 0.64 | 6.16 |
