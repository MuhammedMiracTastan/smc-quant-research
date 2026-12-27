# Tarih / Saat: 2026-12-17 17:37 (+03:00)
"""
V10 NQ Faz 4 — Birlestirilmis Stack Dogrulamasi & Master Rapor Ureticisi (USTEC M15, TZ_NY)
Compares V9.7 Baseline vs Best Defensive vs Best Aggressive Solo vs Best Hybrid
across Raw ($0), MT5 ECN ($7/lot), LowCost ($1.50/lot), %1.0 & %0.5 risk, 2022-2026 yearly breakdown.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v10_nq_common import (  # noqa: E402
    NQConfig,
    df_to_md,
    eval_v10_nq_row,
    generate_nq_signals,
    load_v10_nq_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v10_nq_judas_master_report.md"


def main() -> int:
    b = load_v10_nq_bundle("M15", slip_override=0.50)

    # ── 1. Combined Head-to-Head Matrix on T2_65 RR2.0 & T2_75 RR2.0 ──
    specs_65: List[Tuple[str, str, NQConfig]] = [
        ("BASE",      "V9.7 Baz (T2 %65 SL · TZ_NY)",
         NQConfig(name="BASE_T2_65_RR20", sl_tier="T2_65", rr=2.0)),
        ("DEF_1",     "Savunmacı #1: D3_ORBPCT_015 (Dar ORB < %0.15 Pas)",
         NQConfig(name="DEF_ORBPCT015_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015)),
        ("DEF_2",     "Savunmacı #2: ORBPCT_015 + L1b (Ters Likidite Süpürme Şartı)",
         NQConfig(name="DEF_ORBPCT_L1b_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015, req_opp_sweep=True)),
        ("DEF_3",     "Savunmacı #3 (Prop): D1b (10:15 NY) + D3_ORBPCT_015 (RR1.5)",
         NQConfig(name="DEF_D1b_ORBPCT_75_RR15", sl_tier="T2_75", rr=1.5, trd_start_ny=615, min_orb_pct=0.0015)),
        ("AGGR_1",    "Saldırgan Solo #1: A2 Sweep-First ORB (10:30 NY)",
         NQConfig(name="AGGR_A2_SWPFIRST_65", arch_mode="SWEEP_FIRST_ORB", judas_win_end=630, sl_tier="T2_65", rr=2.0)),
        ("AGGR_2",    "Saldırgan Solo #2: A1b Judas Flip Tekil (11:00 NY)",
         NQConfig(name="AGGR_A1b_JUDAS_65", arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", rr=2.0)),
        ("HYB_1",     "Hibrit #1: ORB + A1b Judas Flip (1 İşlem/Gün, <=10:30 NY)",
         NQConfig(name="HYB_1T_A1b_1030_65", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0)),
        ("HYB_2",     "Hibrit #2: ORB + A1b Judas Flip (2 İşlem/Gün, <=11:00 NY)",
         NQConfig(name="HYB_2T_A1b_1100_65", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0)),
        ("HYB_COMB1", "Hibrit Birleşik #1: HYB_1T + ORBPCT_015",
         NQConfig(name="HYB1_ORBPCT_65", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015)),
        ("HYB_COMB2", "Hibrit Birleşik #2: HYB_2T + ORBPCT_015",
         NQConfig(name="HYB2_ORBPCT_65", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015)),
        ("HYB_COMB3", "Hibrit Birleşik #3 (Prop): HYB_1T + ORBPCT_015 + L1b OppSweep",
         NQConfig(name="HYB1_ORBPCT_L1b_65", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015, req_opp_sweep=True)),
        ("HYB_COMB4", "Hibrit Birleşik #4 (Prop): HYB_2T + ORBPCT_015 + L1b OppSweep",
         NQConfig(name="HYB2_ORBPCT_L1b_65", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0, min_orb_pct=0.0015, req_opp_sweep=True)),
    ]

    # Also test T2_75 RR2.0 + ORB_50 RR2.0 best combos
    specs_75: List[Tuple[str, str, NQConfig]] = [
        ("BASE_75",   "V9.7 Baz (T2 %75 SL · TZ_NY)",
         NQConfig(name="BASE_T2_75_RR20", sl_tier="T2_75", rr=2.0)),
        ("DEF_75",    "T2_75 + D3_ORBPCT_015",
         NQConfig(name="DEF_ORBPCT015_75", sl_tier="T2_75", rr=2.0, min_orb_pct=0.0015)),
        ("PROP_75",   "T2_75 + D3_ORBPCT_015 + L1b OppSweep",
         NQConfig(name="PROP_ORBPCT_L1b_75", sl_tier="T2_75", rr=2.0, min_orb_pct=0.0015, req_opp_sweep=True)),
        ("HYB_75",    "T2_75 + HYB_2T_A1b_1100 + D3_ORBPCT_015",
         NQConfig(name="HYB2_ORBPCT_75", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0, min_orb_pct=0.0015)),
        ("ORB50_BASE", "V9.7 ORB %50 SL Baz",
         NQConfig(name="ORB50_BASE", sl_tier="ORB_50", rr=2.0)),
        ("ORB50_L1b",  "ORB %50 + D3_ORBPCT_015 + L1b OppSweep",
         NQConfig(name="ORB50_ORBPCT_L1b", sl_tier="ORB_50", rr=2.0, min_orb_pct=0.0015, req_opp_sweep=True)),
    ]

    rows_65 = []
    prop05_rows = []
    base_65_row = None
    for code, desc, cfg in specs_65:
        sigs = generate_nq_signals(b, cfg)
        row = eval_v10_nq_row(b, sigs, cfg, base_row=base_65_row, extra={"Role": code, "Description": desc})
        if base_65_row is None:
            base_65_row = row
        rows_65.append(row)
        r05 = eval_v10_nq_row(b, sigs, cfg, base_row=None, extra={"Role": code, "Risk": "0.5%"}, risk_pct=0.005)
        prop05_rows.append(r05)

    rows_75 = []
    base_75_row = eval_v10_nq_row(b, generate_nq_signals(b, specs_75[0][2]), specs_75[0][2], base_row=None, extra={"Role": "BASE_75", "Description": specs_75[0][1]})
    rows_75.append(base_75_row)
    base_50_row = None
    for code, desc, cfg in specs_75[1:]:
        sigs = generate_nq_signals(b, cfg)
        if code.startswith("ORB50"):
            r = eval_v10_nq_row(b, sigs, cfg, base_row=base_50_row, extra={"Role": code, "Description": desc})
            if base_50_row is None:
                base_50_row = r
            rows_75.append(r)
        else:
            rows_75.append(eval_v10_nq_row(b, sigs, cfg, base_row=base_75_row, extra={"Role": code, "Description": desc}))

    df_65 = pd.DataFrame(rows_65)
    df_75 = pd.DataFrame(rows_75)
    df_p05 = pd.DataFrame(prop05_rows)

    cols = ["Variant", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "TR_ECN$", "OOS_ECN$", "MaxDD_E%", "MaxDD_L%", "DblStopD", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L", "Verdict"]
    print("\n=== MASTER SUMMARY (T2_65 CORE ARCHITECTURES) ===")
    print(df_65[cols].to_string(index=False))
    print("\n=== MASTER SUMMARY (T2_75 & ORB_50) ===")
    print(df_75[cols].to_string(index=False))
    print("\n=== MASTER 0.5% RISK PROP DD ===")
    print(df_p05[["Variant", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "PosYrs_E", "PosYrs_L"]].to_string(index=False))

    # Build Master Verdict Table covering all Phase 0-3 tested rules
    verdicts_summary = pd.DataFrame([
        {"Faz": "Faz 0", "Kural": "TZ_NY Gerçek DST Saat Dilimi (09:30–09:45 NY) + isNewDay Bugfix", "Etki": "79 DST geçiş gününde 1 saatlik kaymayı giderir; T2_65 5/5 yıl pozitif ($6,169 ECN / $10,668 Low)", "Karar": "ADOPT-CANDIDATE (Pine Zorunlu)"},
        {"Faz": "Faz 1", "Kural": "D3_ORBPCT_015 (ORB15 % < %0.15 ultra-dar kutu pas)", "Etki": "4/4 ana T2 modda ADOPT: T2_65 Raw +$849, ECN +$1,025 ($7,194), Low +$972 ($11,640), DD -1.00pp", "Karar": "ADOPT-CANDIDATE (Pine Varsayılan)"},
        {"Faz": "Faz 1", "Kural": "D1a / D1b (10:00 / 10:15 NY Post-Judas Başlangıcı)", "Etki": "T2_75 RR1.5'te DD %14.96->%11.49 (5/5 yıl); RR2.0'da momentum kaçırıp kâr düşürür", "Karar": "PROP-SAFER (Savunmacı Mod Opsiyonu)"},
        {"Faz": "Faz 1", "Kural": "D2b_2BAR_ACCEPT (+ VOL08)", "Etki": "T2_75 RR1.5'te MaxDD %8.75 ECN / %7.83 Low (5/5 yıl); toplam kârda ~%15-45 düşüş", "Karar": "PROP-SAFER (Savunmacı Opsiyon)"},
        {"Faz": "Faz 1", "Kural": "D2a_CONFIRM_REJECT (Tepki Kapanışı Bekleme)", "Etki": "Hızlı retest impulslarını kaçırdı (T2_75 RR2.0 ECN $5,795 -> $571)", "Karar": "REJECT"},
        {"Faz": "Faz 1", "Kural": "D3_VOL08 Tek Başına (RR2.0) / ORB_ATR 0.50–0.80", "Etki": "VOL08 RR2.0'da DD artırıp Raw düşürdü; HUD/Prop uyarı/opsiyonel filtre olarak bırakıldı", "Karar": "REJECT (Sert Zorunlu Filtre)"},
        {"Faz": "Faz 2", "Kural": "A1b_ORB_EDGE Judas Flip (Q60 + Retest + 4H No-Counter)", "Etki": "T2_65 Hibrit (1/2 işlem): ECN +$514/$397, Low +$904/$1,201, DblStopD=0, 5/5 yıl pozitif", "Karar": "ADOPT-CANDIDATE (Judas / Hibrit Modu)"},
        {"Faz": "Faz 2", "Kural": "A2 Sweep-First ORB (Önce Ters Uç Süpür Sonra Kır)", "Etki": "Solo 128 işlemde MaxDD %8.80 ECN / %7.82 Low, ECN $3,764 / Low $5,505", "Karar": "PROP-SAFER (Kalite Etiketi / Solo)"},
        {"Faz": "Faz 2", "Kural": "A1a (ORB %50 Flip) & A3 SWEEP_WICK_015 SL", "Etki": "A1a chop içinde kaldı (ECN -$236..-1,376, DD %23.4); fitil SL geniş kaldı", "Karar": "REJECT"},
        {"Faz": "Faz 3", "Kural": "L1b_REQ_OPP_SWP (Kırılım Öncesi Ters PM/Lon/Mid/PDH-L Süpürmesi)", "Etki": "Ters süpürme olmayan 38-40 işlem OOS %22.7-%32 Win ile kârsız; filtresi MaxDD -3.15pp ECN / -2.17pp Low düşürdü", "Karar": "PROP-SAFER (Pine Filtre + HUD Onayı)"},
        {"Faz": "Faz 3", "Kural": "L1a Front-Wall Guard (< 0.75R / < 1.0R Ön Duvar Engeli)", "Etki": "NQ trend günlerinde Pre-Market/London uçlarını kırdığı için kârı %45 düşürdü", "Karar": "REJECT"},
        {"Faz": "Faz 3", "Kural": "NQ ↔ SPX ORB-SMT Trap / Onay (0 Ek security)", "Etki": "v6_data'da yerel SPX CSV yok (dış indirme yok); mevcut 3. security üzerinden spxOrbHi/Lo opsiyonel eklendi", "Karar": "PINE TASARIM (Varsayılan Pasif Uyarı)"},
    ])

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` NQ (`USTEC / NAS100`) Judas Swing, Stop-Hunting Koruması & Likidite Bağlamı Master Raporu",
        "",
        "> **Kapsam & Maliyet:** Yalnızca `USTEC M15` (`TZ_NY`) · Sıfır lookahead (aynı barda SL önce) · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `$10,000` ayrı sermaye · `Raw ($0)` + `MT5 ECN ($7.00/lot + spread + 0.50 pt)` + `Low-Cost Futures ($1.50/lot + spread + 0.50 pt)` · Yerel `SPX500/US500` CSV verisi `v6_data/` içinde bulunmadığı için SPX ORB-SMT backtesti yerine `0` ek `request.security` ile Pine v6 opsiyonel kuralı tasarlandı.",
        "",
        "## 1. Yönetici Özeti — `V9.7 Baz` vs `En İyi Savunmacı` vs `En İyi Saldırgan` vs `En İyi Hibrit` (`%1.0` Risk)",
        df_to_md(df_65),
        "",
        "## 2. `T2 %75 SL` & `ORB %50 SL` Karşılaştırma Özeti (`%1.0` Risk)",
        df_to_md(df_75),
        "",
        "## 3. Prop Firm `%0.5` Risk Referansı (`T2 %65 SL` Mimarileri — MaxDD% Kıyaslaması)",
        df_to_md(df_p05[["Variant", "N", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "TR_ECN$", "OOS_ECN$", "MaxDD_E%", "MaxDD_L%", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L"]]),
        "",
        "## 4. Faz Bazlı Kesin Karar Tablosu (`ADOPT-CANDIDATE` / `PROP-SAFER` / `REJECT`)",
        df_to_md(verdicts_summary),
        "",
        "## 5. Pine v6 (`SMC_NQ_SPX_ORB_Pro_V1.pine`) Entegrasyon Kararları",
        "- **`request.security` sınırı `3` olarak korundu** (`D`, `4H`, `SPX500`).",
        "- **Varsayılan aktif (`ADOPT-CANDIDATE`):**",
        "  1. `isNewDay` `TZ_NY` bugfix (`nyDate != nz(nyDate[1], nyDate)`) + `short_title = \"NQ ORB V1\"`.",
        "  2. **`ORB % >= %0.15` Dar Kutu Koruması (`D3_ORBPCT_015`):** `HYB1_ORBPCT_65` / `HYB2_ORBPCT_65` birleşik stacklerinde `Raw +$12,985.8 / +$13,219.8`, `ECN +$7,913.9 / +$7,909.6`, `LowCost +$12,648.9 / +$12,929.8`, `5/5` yıl pozitif (`DblStopD=0`) sağlayan ana kazananlar.",
        "  3. **Tek Seçiciden `ORB Modu`:** `Standart (V9.7)` / `Savunmacı (10:15 NY / 2-Bar Kabul)` / `Judas Flip (A1b)` / `Hibrit (ORB + Judas Flip · A1b)` (`Hibrit` modunda ilk kırılım `Counter-4H` veya `INVALID` olursa `<=11:00 NY` arası karşı ORB kenarında `Q60` + Retest `Judas Flip` kurulur; `4H No-Counter` sayesinde ardışık çift stop günleri `0`).",
        "- **Açılıp Kapatılabilir `PROP-SAFER` & Likidite Özellikleri:**",
        "  4. **Gün İçi Likidite Bağlamı (`L1b`):** `NY Midnight Open (00:00 NY)`, `London H/L (02:00–05:00 NY)`, `Pre-Market H/L (08:00–09:30 NY)` ve `PDH/PDL` takibi (`0` ek `security`); ters havuz süpürülmeden kırılımları bloklama opsiyonu (`L1b`: `MaxDD %14.11 -> %10.96` ECN / `%11.94 -> %9.77` LowCost) + HUD & `alert()` etiketi (`PRE-MKT SWEEP ✓`).",
        "  5. **`SPX ORB-SMT Trap` (0 Ek `security`):** Mevcut 3. `request.security` üzerinden `spxOrbHi / spxOrbLo` eşzamanlı ayrışma tespiti (varsayılan yalnızca HUD/alert uyarısı `SMT TRAP`; istenirse giriş engelleme açılabilir).",
        "- **Elenenler (`REJECT` — Varsayılan Kapalı):** `D2a` Tepki Kapanışı bekleme, `A1a` `ORB %50` Flip, `A3` Fitil SL, `L1a` Ön Duvar Engeli.",
        "",
        "## İlgili Faz Raporları",
        "- Faz 0: [v10_nq_phase0_report.md](./v10_nq_phase0_report.md)",
        "- Faz 1: [v10_nq_judas_defensive_report.md](./v10_nq_judas_defensive_report.md)",
        "- Faz 2: [v10_nq_judas_aggressive_report.md](./v10_nq_judas_aggressive_report.md)",
        "- Faz 3: [v10_nq_liquidity_smt_report.md](./v10_nq_liquidity_smt_report.md)",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[MASTER DONE] Wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
