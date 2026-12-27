# Tarih / Saat: 2026-12-17 16:58 (+03:00)
"""
V10 Faz 2 — T1 Hacimsiz Konsolidasyon & Bayat OB Duzeltmesi (XAUUSD M15)
- RVOL >= {1.15, 1.25, 1.40} (MSS_OR_FVG / MSS_ONLY / FVG_ONLY, BLOCK vs DOWNGRADE_T1_TO_T2, T1 vs T123)
- ds_disp_atr in {0.50, 0.75, 0.90, 1.10}
- ob_first_touch (visit_cnt == 1) & ob_tap_win in {24, 10, 8, 6}
- Tested on BOTH SOLO T1 and STACK (T1..T3 + T5 %65 SL)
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
    df_to_md,
    eval_v10_row,
    generate_v10_signals,
    load_v10_xau_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v10_xau_t1_vol_ob_report.md"


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")

    base_cfg = V10Config(name="V99_BASE_LOCK2CLS")
    base_row = eval_v10_row(b, spec, generate_v10_signals(b, base_cfg), base_cfg, base_row=None, extra={"Scope": "STACK"})

    solo_t1_base_cfg = V10Config(name="SOLO_T1_BASE", tiers=(1,), use_t5=False)
    solo_t1_base = eval_v10_row(b, spec, generate_v10_signals(b, solo_t1_base_cfg), solo_t1_base_cfg, base_row=None, extra={"Scope": "SOLO_T1"})

    stack_cfgs: List[V10Config] = [
        # 1. RVOL on T1 (BLOCK vs DOWNGRADE)
        V10Config(name="RVOL115_MSSFVG_BLK_T1", rvol_min=1.15, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL125_MSSFVG_BLK_T1", rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL140_MSSFVG_BLK_T1", rvol_min=1.40, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL115_MSS_BLK_T1", rvol_min=1.15, rvol_check_mode="MSS_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL125_MSS_BLK_T1", rvol_min=1.25, rvol_check_mode="MSS_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL140_MSS_BLK_T1", rvol_min=1.40, rvol_check_mode="MSS_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL115_FVG_BLK_T1", rvol_min=1.15, rvol_check_mode="FVG_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL125_FVG_BLK_T1", rvol_min=1.25, rvol_check_mode="FVG_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="RVOL115_MSSFVG_DOWN_T1", rvol_min=1.15, rvol_check_mode="MSS_OR_FVG", rvol_action="DOWNGRADE_T1_TO_T2", rvol_apply_to=(1,)),
        V10Config(name="RVOL125_MSSFVG_DOWN_T1", rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="DOWNGRADE_T1_TO_T2", rvol_apply_to=(1,)),
        V10Config(name="RVOL140_MSSFVG_DOWN_T1", rvol_min=1.40, rvol_check_mode="MSS_OR_FVG", rvol_action="DOWNGRADE_T1_TO_T2", rvol_apply_to=(1,)),
        # RVOL on T123
        V10Config(name="RVOL115_MSSFVG_T123", rvol_min=1.15, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1, 2, 3)),
        V10Config(name="RVOL125_MSSFVG_T123", rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1, 2, 3)),
        V10Config(name="RVOL140_MSSFVG_T123", rvol_min=1.40, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1, 2, 3)),
        # 2. OB Displacement & Freshness
        V10Config(name="DISP_075", ds_disp_atr=0.75),
        V10Config(name="DISP_090", ds_disp_atr=0.90),
        V10Config(name="DISP_110", ds_disp_atr=1.10),
        V10Config(name="OB_FIRST_TOUCH", ob_first_touch=True),
        V10Config(name="OB_WIN_10", ob_tap_win=10),
        V10Config(name="OB_WIN_8", ob_tap_win=8),
        V10Config(name="OB_WIN_6", ob_tap_win=6),
        # 3. Combos
        V10Config(name="OB_DISP075_FIRST_WIN8", ds_disp_atr=0.75, ob_first_touch=True, ob_tap_win=8),
        V10Config(name="OB_DISP090_WIN10", ds_disp_atr=0.90, ob_tap_win=10),
        V10Config(name="C_RVOL125_DISP075_WIN8", rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="DOWNGRADE_T1_TO_T2", rvol_apply_to=(1,), ds_disp_atr=0.75, ob_tap_win=8),
        V10Config(name="C_RVOL125_BLK_DISP075_FIRST", rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,), ds_disp_atr=0.75, ob_first_touch=True, ob_tap_win=8),
    ]

    stack_rows = [base_row]
    for cfg in stack_cfgs:
        sigs = generate_v10_signals(b, cfg)
        stack_rows.append(eval_v10_row(b, spec, sigs, cfg, base_row=base_row, extra={"Scope": "STACK"}))

    solo_cfgs: List[V10Config] = [
        V10Config(name="S1_RVOL115_MSSFVG", tiers=(1,), use_t5=False, rvol_min=1.15, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="S1_RVOL125_MSSFVG", tiers=(1,), use_t5=False, rvol_min=1.25, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="S1_RVOL140_MSSFVG", tiers=(1,), use_t5=False, rvol_min=1.40, rvol_check_mode="MSS_OR_FVG", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="S1_RVOL125_MSS", tiers=(1,), use_t5=False, rvol_min=1.25, rvol_check_mode="MSS_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="S1_RVOL125_FVG", tiers=(1,), use_t5=False, rvol_min=1.25, rvol_check_mode="FVG_ONLY", rvol_action="BLOCK", rvol_apply_to=(1,)),
        V10Config(name="S1_DISP_075", tiers=(1,), use_t5=False, ds_disp_atr=0.75),
        V10Config(name="S1_DISP_090", tiers=(1,), use_t5=False, ds_disp_atr=0.90),
        V10Config(name="S1_DISP_110", tiers=(1,), use_t5=False, ds_disp_atr=1.10),
        V10Config(name="S1_FIRST_TOUCH", tiers=(1,), use_t5=False, ob_first_touch=True),
        V10Config(name="S1_WIN_10", tiers=(1,), use_t5=False, ob_tap_win=10),
        V10Config(name="S1_WIN_8", tiers=(1,), use_t5=False, ob_tap_win=8),
        V10Config(name="S1_WIN_6", tiers=(1,), use_t5=False, ob_tap_win=6),
        V10Config(name="S1_DISP075_FIRST_WIN8", tiers=(1,), use_t5=False, ds_disp_atr=0.75, ob_first_touch=True, ob_tap_win=8),
        V10Config(name="S1_RVOL125_DISP075_WIN8", tiers=(1,), use_t5=False, rvol_min=1.25, ds_disp_atr=0.75, ob_tap_win=8),
    ]

    solo_rows = [solo_t1_base]
    for cfg in solo_cfgs:
        sigs = generate_v10_signals(b, cfg)
        solo_rows.append(eval_v10_row(b, spec, sigs, cfg, base_row=solo_t1_base, extra={"Scope": "SOLO_T1"}))

    stack_df = pd.DataFrame(stack_rows)
    solo_df = pd.DataFrame(solo_rows)

    adopts = stack_df[stack_df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)
    safers = stack_df[stack_df["Verdict"] == "PROP-SAFER"].sort_values("dDD%")

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` Faz 2 — `XAUUSD M15` `T1` Göreceli Hacim (`RVOL`) & Taze/Sert `OB` Raporu",
        "",
        "> **Kapsam:** Yalnızca `XAUUSD M15` · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `%1.0` dinamik risk · `Raw $0` + `$7/lot` ECN.",
        "",
        "## 1. Bölüm — Stack `ADOPT-CANDIDATE` (`vs V99_BASE_LOCK2CLS`)",
        df_to_md(adopts) if not adopts.empty else "_Strict `ADOPT-CANDIDATE` geçen varyant yok._",
        "",
        "## 2. Bölüm — Stack `PROP-SAFER` (`dDD <= -1.0%` + `>= %90 ALL_Net$`)",
        df_to_md(safers) if not safers.empty else "_`PROP-SAFER` geçen varyant yok._",
        "",
        "## 3. Bölüm — Tüm Birleşik Stack (`T1..T3 + T5`) Testleri",
        df_to_md(stack_df),
        "",
        "## 4. Bölüm — Tekil (`Solo`) `T1` Testleri",
        df_to_md(solo_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 2 DONE] Wrote {REPORT_PATH}")
    cols = ["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "dTR_Net$", "dOOS_Net$", "dDD%", "Verdict"]
    print("\n=== FAZ 2 STACK SUMMARY ===")
    print(stack_df[cols].to_string(index=False))
    print("\n=== FAZ 2 SOLO T1 SUMMARY ===")
    print(solo_df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
