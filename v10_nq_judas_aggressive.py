# Tarih / Saat: 2026-12-17 17:26 (+03:00)
"""
V10 NQ Faz 2 — Saldirgan Cozumler: Judas Flip, Sweep-First & Hibrit Mimari (USTEC M15, TZ_NY)
- A1a (ORB %50 Q60 flip) & A1b (Opposite ORB edge Q60 flip), 10:30 vs 11:00 NY, CLOSE vs RETEST, 4H ON vs OFF
- A2  (Sweep-First Judas ORB solo quality)
- A3  (Judas SL calibration: T2_75, T2_65, SWEEP_WICK_015 x RR 1.5 & RR 2.0)
- A4  (4-Architecture Head-to-Head: Baseline vs Defensive vs Aggressive Solo vs Hybrid 1-Trade / 2-Trade + DblStopDays)
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List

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

REPORT_PATH = SCRIPT_DIR / "v10_nq_judas_aggressive_report.md"


def main() -> int:
    b = load_v10_nq_bundle("M15", slip_override=0.50)

    # ── A1–A3: Aggressive Solo Tests ──
    base_75_20 = NQConfig(name="BASE_T2_75_RR20", sl_tier="T2_75", rr=2.0)
    base_row_75 = eval_v10_nq_row(b, generate_nq_signals(b, base_75_20), base_75_20, base_row=None, extra={"Group": "BASE"})

    base_65_20 = NQConfig(name="BASE_T2_65_RR20", sl_tier="T2_65", rr=2.0)
    base_row_65 = eval_v10_nq_row(b, generate_nq_signals(b, base_65_20), base_65_20, base_row=None, extra={"Group": "BASE"})

    solo_cfgs: List[NQConfig] = [
        # A1a / A1b with RETEST vs CLOSE, 10:30 vs 11:00 NY, 4H ON vs OFF
        NQConfig(name="A1a_ORB50_1030_RET_4H",     arch_mode="JUDAS_SOLO", judas_trigger="A1A_ORB50",    judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1a_ORB50_1030_CLS_4H",     arch_mode="JUDAS_SOLO", judas_trigger="A1A_ORB50",    judas_win_end=630, judas_entry="CLOSE",  judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1a_ORB50_1030_RET_NO4H",   arch_mode="JUDAS_SOLO", judas_trigger="A1A_ORB50",    judas_win_end=630, judas_entry="RETEST", judas_use_htf=False, judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1b_EDGE_1030_RET_4H",      arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1b_EDGE_1030_CLS_4H",      arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="CLOSE",  judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1b_EDGE_1030_RET_NO4H",    arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=False, judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1a_ORB50_1100_RET_4H",     arch_mode="JUDAS_SOLO", judas_trigger="A1A_ORB50",    judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1b_EDGE_1100_RET_4H",      arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", rr=2.0),
        NQConfig(name="A1b_EDGE_1100_RET_NO4H",    arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=False, judas_sl_mode="T2_75", rr=2.0),

        # A3: Judas SL Calibration (T2_65, SWEEP_WICK_015 x RR 1.5 / 2.0)
        NQConfig(name="A3_A1b_1100_RET_65_RR20",   arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", rr=2.0),
        NQConfig(name="A3_A1b_1100_RET_65_RR15",   arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", rr=1.5),
        NQConfig(name="A3_A1b_1100_RET_SWP_RR20",  arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", rr=2.0),
        NQConfig(name="A3_A1b_1100_RET_SWP_RR15",  arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", rr=1.5),
        NQConfig(name="A3_A1a_1100_RET_SWP_RR20",  arch_mode="JUDAS_SOLO", judas_trigger="A1A_ORB50",    judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", rr=2.0),
        NQConfig(name="A3_A1b_1100_CLS_SWP_RR20",  arch_mode="JUDAS_SOLO", judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="CLOSE",  judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", rr=2.0),

        # A2: Sweep-First Judas ORB Solo
        NQConfig(name="A2_SWPFIRST_1030_75_RR20",  arch_mode="SWEEP_FIRST_ORB", judas_win_end=630, sl_tier="T2_75", rr=2.0),
        NQConfig(name="A2_SWPFIRST_1030_65_RR20",  arch_mode="SWEEP_FIRST_ORB", judas_win_end=630, sl_tier="T2_65", rr=2.0),
        NQConfig(name="A2_SWPFIRST_1100_65_RR20",  arch_mode="SWEEP_FIRST_ORB", judas_win_end=660, sl_tier="T2_65", rr=2.0),
        NQConfig(name="A2_SWPFIRST_1030_65_RR15",  arch_mode="SWEEP_FIRST_ORB", judas_win_end=630, sl_tier="T2_65", rr=1.5),
    ]

    solo_rows = [base_row_75, base_row_65]
    for cfg in solo_cfgs:
        solo_rows.append(eval_v10_nq_row(b, generate_nq_signals(b, cfg), cfg, base_row=None, extra={"Group": "AGGR_SOLO"}))

    # ── A4: Hybrid Architectures vs V9.7 Baseline ──
    hyb_cfgs_75: List[NQConfig] = [
        NQConfig(name="HYB_1T_A1b_1030_RET_75_RR20", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_1T_A1b_1100_RET_75_RR20", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1030_RET_75_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_RET_75_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_A1a_1100_RET_75_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1A_ORB50",    judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_SWP_75_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_NO4H_75",     arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=False, judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
        NQConfig(name="HYB_2T_D1a1000_A1b_75_RR20",  arch_mode="HYBRID", hybrid_max_trades=2, trd_start_ny=600, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_75", sl_tier="T2_75", rr=2.0),
    ]

    hyb_cfgs_65: List[NQConfig] = [
        NQConfig(name="HYB_1T_A1b_1030_RET_65_RR20", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_1T_A1b_1100_RET_65_RR20", arch_mode="HYBRID", hybrid_max_trades=1, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1030_RET_65_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=630, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_RET_65_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_2T_A1a_1100_RET_65_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1A_ORB50",    judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_SWP_65_RR20", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="SWEEP_WICK_015", sl_tier="T2_65", rr=2.0),
        NQConfig(name="HYB_2T_A1b_1100_RET_65_RR15", arch_mode="HYBRID", hybrid_max_trades=2, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True,  judas_sl_mode="T2_65", sl_tier="T2_65", rr=1.5),
        NQConfig(name="HYB_2T_D1a1000_A1b_65_RR20",  arch_mode="HYBRID", hybrid_max_trades=2, trd_start_ny=600, judas_trigger="A1B_ORB_EDGE", judas_win_end=660, judas_entry="RETEST", judas_use_htf=True, judas_sl_mode="T2_65", sl_tier="T2_65", rr=2.0),
    ]

    hyb_rows = [base_row_75]
    for cfg in hyb_cfgs_75:
        hyb_rows.append(eval_v10_nq_row(b, generate_nq_signals(b, cfg), cfg, base_row=base_row_75, extra={"Group": "HYB_75"}))
    hyb_rows.append(base_row_65)
    for cfg in hyb_cfgs_65:
        hyb_rows.append(eval_v10_nq_row(b, generate_nq_signals(b, cfg), cfg, base_row=base_row_65, extra={"Group": "HYB_65"}))

    solo_df = pd.DataFrame(solo_rows)
    hyb_df = pd.DataFrame(hyb_rows)

    # Prop 0.5% risk reference on winners
    prop05_rows = []
    for cfg in [base_75_20, base_65_20] + [c for c, r in zip(hyb_cfgs_75 + hyb_cfgs_65, hyb_rows[1:len(hyb_cfgs_75)+1] + hyb_rows[len(hyb_cfgs_75)+2:]) if r["Verdict"] in ("ADOPT-CANDIDATE", "PROP-SAFER")]:
        prop05_rows.append(eval_v10_nq_row(b, generate_nq_signals(b, cfg), cfg, base_row=None, extra={"Risk": "0.5%"}, risk_pct=0.005))
    p05_df = pd.DataFrame(prop05_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` NQ (`USTEC`) Faz 2 — Saldırgan Çözümler (`Judas Flip` / `Sweep-First` / `Hibrit`) Raporu",
        "",
        "> **Kapsam:** `USTEC M15` (`TZ_NY`) · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `Raw ($0)` / `ECN ($7/lot)` / `LowCost ($1.50/lot)` · `0.50 pt` slippage.",
        "",
        "## 1. Bölüm — Tekil (`Solo`) Saldırgan Judas Modelleri (`A1–A3`)",
        df_to_md(solo_df),
        "",
        "## 2. Bölüm — Hibrit Mimari (`V9.7` ORB + `Judas Flip`, `1` vs `2` İşlem/Gün & Ardışık Çift Stop Günleri)",
        df_to_md(hyb_df),
        "",
        "## 3. Bölüm — `%0.5` Risk Prop DD Referansı (Baz & Kazananlar)",
        df_to_md(p05_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 2 DONE] Wrote {REPORT_PATH}")
    cols = ["Variant", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "DblStopD", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L", "Verdict"]
    print("\n=== FAZ 2 AGGRESSIVE SOLO ===")
    print(solo_df[["Variant", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L"]].to_string(index=False))
    print("\n=== FAZ 2 HYBRID VS BASE ===")
    print(hyb_df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
