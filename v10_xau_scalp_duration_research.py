# Tarih / Saat: 2026-12-17 16:58 (+03:00)
"""
V10 Faz 4 — Kisa Sureli Session Scalp, Stagnation/Sure Kontrolu & Churn/Sok Korumalari (XAUUSD M15 & M5)
- Part A (M15 Stack): Stagnation Exit (4/6/8 bars without +0.5R MFE), Hard Time-Stop (3h / 4h),
  Max trades per session (1 / 2), SL Cooldown (2/3/4 bars), >2.5x ATR Shock Block (2/3 bars)
- Part B (Session Reversal Scalp on M15 and M5 separately):
  Asia/London H/L sweep -> MSS(Q60) / Engulfing, low SL floor (0.10-0.15x ATR, no %0.25 floor),
  TP in {1.25R, 1.5R, 1.8R, SESS_50EQ}, regime filters (ALL, CHOP_OR_ADR80, INSIDE_OR_CHOP),
  reported Solo on M15 & M5 plus Stacked on M15 V9.9 baseline.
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

from v10_xau_common import (  # noqa: E402
    V10Config,
    detect_session_rev_scalp,
    df_to_md,
    eval_v10_row,
    generate_v10_signals,
    load_v10_xau_bundle,
    merge_v10_signals,
)

REPORT_PATH = SCRIPT_DIR / "v10_xau_scalp_duration_report.md"


def main() -> int:
    spec, b15 = load_v10_xau_bundle("M15")

    base_cfg = V10Config(name="V99_BASE_LOCK2CLS")
    base_sigs15 = generate_v10_signals(b15, base_cfg)
    base_row15 = eval_v10_row(b15, spec, base_sigs15, base_cfg, base_row=None, extra={"Section": "PART_A_DUR"})

    # ── Part A: M15 Duration, Stagnation, Churn & Shock Guards ──
    dur_cfgs: List[V10Config] = [
        V10Config(name="STAG_4B_05R", stag_bars=4, stag_min_mfe_r=0.50),
        V10Config(name="STAG_6B_05R", stag_bars=6, stag_min_mfe_r=0.50),
        V10Config(name="STAG_8B_05R", stag_bars=8, stag_min_mfe_r=0.50),
        V10Config(name="HARD_3H_12B", max_hold_bars=12),
        V10Config(name="HARD_4H_16B", max_hold_bars=16),
        V10Config(name="STAG6_AND_HARD4H", stag_bars=6, max_hold_bars=16),
        V10Config(name="STAG8_AND_HARD4H", stag_bars=8, max_hold_bars=16),
        V10Config(name="MAX_1_PER_SESS", max_trades_per_sess=1),
        V10Config(name="MAX_2_PER_SESS", max_trades_per_sess=2),
        V10Config(name="SL_COOL_2B", sl_cooldown_bars=2),
        V10Config(name="SL_COOL_3B", sl_cooldown_bars=3),
        V10Config(name="SL_COOL_4B", sl_cooldown_bars=4),
        V10Config(name="SHOCK_25ATR_2B", shock_atr_mult=2.5, shock_block_bars=2),
        V10Config(name="SHOCK_25ATR_3B", shock_atr_mult=2.5, shock_block_bars=3),
        V10Config(name="C_STAG8_COOL3_SHOCK2", stag_bars=8, sl_cooldown_bars=3, shock_atr_mult=2.5, shock_block_bars=2),
        V10Config(name="C_MAX1SESS_COOL2_SHOCK2", max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2),
    ]

    dur_rows = [base_row15]
    for cfg in dur_cfgs:
        dur_rows.append(eval_v10_row(b15, spec, base_sigs15, cfg, base_row=base_row15, extra={"Section": "PART_A_DUR"}))
    dur_df = pd.DataFrame(dur_rows)

    # ── Part B1: M15 Session Reversal Scalp (Solo & Stacked on M15 Base) ──
    scalp_specs = [
        ("SCALP_MSS_CLS_012_15R_ALL",      "MSS_Q60",    "CLOSE",    0.12, "1.5R",      "ALL",            "XAU_SPEC"),
        ("SCALP_MSS_CLS_010_125R_ALL",     "MSS_Q60",    "CLOSE",    0.10, "1.25R",     "ALL",            "XAU_SPEC"),
        ("SCALP_MSS_CLS_015_18R_ALL",      "MSS_Q60",    "CLOSE",    0.15, "1.8R",      "ALL",            "XAU_SPEC"),
        ("SCALP_MSS_CLS_012_EQ50_ALL",     "MSS_Q60",    "CLOSE",    0.12, "SESS_50EQ", "ALL",            "XAU_SPEC"),
        ("SCALP_MSS_CLS_012_15R_CHOPADR",  "MSS_Q60",    "CLOSE",    0.12, "1.5R",      "CHOP_OR_ADR80",  "XAU_SPEC"),
        ("SCALP_MSS_CLS_012_15R_INSCHOP",  "MSS_Q60",    "CLOSE",    0.12, "1.5R",      "INSIDE_OR_CHOP", "XAU_SPEC"),
        ("SCALP_ENG_CLS_012_15R_ALL",      "ENGULF_Q60", "CLOSE",    0.12, "1.5R",      "ALL",            "XAU_SPEC"),
        ("SCALP_ENG_CLS_012_15R_CHOPADR",  "ENGULF_Q60", "CLOSE",    0.12, "1.5R",      "CHOP_OR_ADR80",  "XAU_SPEC"),
        ("SCALP_MSS_FVG_012_15R_ALL",      "MSS_Q60",    "FVG_EDGE", 0.12, "1.5R",      "ALL",            "XAU_SPEC"),
        ("SCALP_MSS_FVG_012_EQ50_CHOPADR", "MSS_Q60",    "FVG_EDGE", 0.12, "SESS_50EQ", "CHOP_OR_ADR80",  "XAU_SPEC"),
        ("SCALP_MSS_CLS_012_15R_STDSESS",  "MSS_Q60",    "CLOSE",    0.12, "1.5R",      "ALL",            "STD"),
    ]

    scalp_m15_solo_rows = []
    scalp_m15_stack_rows = [eval_v10_row(b15, spec, base_sigs15, base_cfg, base_row=None, extra={"TF": "M15", "Mode": "STACK"})]
    scalp_eval_cfg = V10Config(name="SCALP_EVAL", lock_mode="NO_BE", lim_bars=8, eod_hm=22 * 60 + 30)

    for nm, cm, em, pad, tpm, rf, ss in scalp_specs:
        s_sigs = detect_session_rev_scalp(b15, confirm_mode=cm, entry_mode=em, sl_pad_atr=pad, tp_mode=tpm, regime_filter=rf, sess_spec=ss)
        sc_cfg = V10Config(name=nm, lock_mode="NO_BE", lim_bars=8)
        scalp_m15_solo_rows.append(eval_v10_row(b15, spec, s_sigs, sc_cfg, base_row=None, extra={"TF": "M15", "Mode": "SOLO"}))
        merged = merge_v10_signals(base_sigs15, s_sigs)
        st_cfg = V10Config(name=f"+{nm}")
        scalp_m15_stack_rows.append(eval_v10_row(b15, spec, merged, st_cfg, base_row=base_row15, extra={"TF": "M15", "Mode": "STACK"}))

    # ── Part B2: M5 Session Reversal Scalp (Focused 11 Variants, Solo vs M5 Base) ──
    _, b5 = load_v10_xau_bundle("M5")
    m5_t1_cfg = V10Config(name="M5_V4_T1_ONLY_REF", tiers=(1,), use_t5=False, lock_mode="NO_BE", fixed_rr=2.0, tp_mode="FIXED")
    m5_t1_row = eval_v10_row(b5, spec, generate_v10_signals(b5, m5_t1_cfg), m5_t1_cfg, base_row=None, extra={"TF": "M5", "Mode": "REF_T1"})

    scalp_m5_rows = [m5_t1_row]
    for nm, cm, em, pad, tpm, rf, ss in scalp_specs:
        s5_sigs = detect_session_rev_scalp(b5, confirm_mode=cm, entry_mode=em, sl_pad_atr=pad, tp_mode=tpm, regime_filter=rf, sess_spec=ss)
        sc5_cfg = V10Config(name=f"M5_{nm}", lock_mode="NO_BE", lim_bars=12)
        scalp_m5_rows.append(eval_v10_row(b5, spec, s5_sigs, sc5_cfg, base_row=None, extra={"TF": "M5", "Mode": "SOLO"}))

    scalp_m15_solo_df = pd.DataFrame(scalp_m15_solo_rows)
    scalp_m15_stack_df = pd.DataFrame(scalp_m15_stack_rows)
    scalp_m5_df = pd.DataFrame(scalp_m5_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` Faz 4 — Süre Kontrolü (`Stagnation` / Hard Cap), Churn/Şok Korumaları & Session Reversal Scalp (`M15` vs `M5`) Raporu",
        "",
        "> **Kapsam:** `XAUUSD` `M15` & `M5` · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `%1.0` dinamik risk · `Raw $0` + `$7/lot` ECN.",
        "",
        "## 1. Bölüm (Part A) — `M15` Stagnation, Hard Time-Stop, Seans Limiti, SL Soğuma & Şok Korumaları",
        df_to_md(dur_df),
        "",
        "## 2. Bölüm (Part B1) — `M15` Session Reversal Scalp (`Solo` Performans)",
        df_to_md(scalp_m15_solo_df),
        "",
        "## 3. Bölüm (Part B1) — `M15` Session Reversal Scalp (`V9.9` Stack Üzerine Eklenmiş)",
        df_to_md(scalp_m15_stack_df),
        "",
        "## 4. Bölüm (Part B2) — `M5` Session Reversal Scalp (`Solo` Performans vs `M5 T1` Referans)",
        df_to_md(scalp_m5_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 4 DONE] Wrote {REPORT_PATH}")
    cols = ["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "dTR_Net$", "dOOS_Net$", "dDD%", "Verdict"]
    print("\n=== FAZ 4 PART A (DURATION / CHURN / SHOCK) ===")
    print(dur_df[cols].to_string(index=False))
    print("\n=== FAZ 4 M15 SCALP SOLO ===")
    print(scalp_m15_solo_df[["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos"]].to_string(index=False))
    print("\n=== FAZ 4 M15 SCALP STACK ===")
    print(scalp_m15_stack_df[cols].to_string(index=False))
    print("\n=== FAZ 4 M5 SCALP SOLO ===")
    print(scalp_m5_df[["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
