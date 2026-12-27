# Tarih / Saat: 2026-12-17 17:04 (+03:00)
"""
V10 Faz 5 — Birlestirilmis Stack Dogrulamasi & Final Karar Tablosu (XAUUSD M15)
Tests progressive & combined stacks of all ADOPT-CANDIDATE rules from Phases 1-4:
  - Faz 1: KER10_025_AND_DV_T3, H4_ATR_k020, T3_STRONG_SWP_PD50
  - Faz 2: ds_disp_atr = 0.75 (T1 precision upgrade)
  - Faz 3: SESS_COMEX_KEEP_LON (PROP-SAFER reference)
  - Faz 4: C_MAX1SESS_COOL2_SHOCK2, SHOCK_25ATR_2B, SCALP_MSS_FVG_012_15R_ALL (plus STD-session & LOCK_2CLS checks)
Verifies BOTH LOCK_2CLS (V9.9 default) and NO_BE reference.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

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

REPORT_PATH = SCRIPT_DIR / "v10_xau_master_report.md"


def run_combo(
    spec,
    b,
    cfg: V10Config,
    add_scalp: bool = False,
    scalp_sess: str = "XAU_SPEC",
    scalp_pad: float = 0.12,
    scalp_tp: str = "1.5R",
    scalp_regime: str = "ALL",
    base_row: Optional[dict] = None,
    extra: Optional[dict] = None,
) -> dict:
    sigs = generate_v10_signals(b, cfg)
    if add_scalp:
        sc_sigs = detect_session_rev_scalp(
            b,
            confirm_mode="MSS_Q60",
            entry_mode="FVG_EDGE",
            sl_pad_atr=scalp_pad,
            tp_mode=scalp_tp,
            regime_filter=scalp_regime,
            sess_spec=scalp_sess,
        )
        sigs = merge_v10_signals(sigs, sc_sigs)
    return eval_v10_row(b, spec, sigs, cfg, base_row=base_row, extra=extra)


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")

    # ── 1. LOCK_2CLS (V9.9 Default) Progressive & Combined Stack ──
    base_cfg = V10Config(name="V99_BASE_LOCK2CLS")
    base_row = run_combo(spec, b, base_cfg, extra={"LockMode": "LOCK_2CLS"})

    rows_lock = [base_row]

    # Single-factor ADOPT-CANDIDATE / PROP-SAFER checks
    single_defs = [
        ("F1_KER10_025_DV_T3",     V10Config(name="F1_KER10_025_DV_T3", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,)), False, "XAU_SPEC"),
        ("F1_H4_ATR_k020",         V10Config(name="F1_H4_ATR_k020", h4_flat_atr_k=0.20), False, "XAU_SPEC"),
        ("F1_T3_STRONG_SWP",       V10Config(name="F1_T3_STRONG_SWP", t3_mode="LON_NY_STRONG_SWP"), False, "XAU_SPEC"),
        ("F2_DISP_075",            V10Config(name="F2_DISP_075", ds_disp_atr=0.75), False, "XAU_SPEC"),
        ("F3_COMEX_KEEP_LON",      V10Config(name="F3_COMEX_KEEP_LON", sess_mode="COMEX_KEEP_LON"), False, "XAU_SPEC"),
        ("F4_SHOCK25_2B",          V10Config(name="F4_SHOCK25_2B", shock_atr_mult=2.5, shock_block_bars=2), False, "XAU_SPEC"),
        ("F4_MAX1SESS_COOL2_SHK2", V10Config(name="F4_MAX1SESS_COOL2_SHK2", max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2), False, "XAU_SPEC"),
        ("F4_SCALP_FVG_XAU_15R",   V10Config(name="F4_SCALP_FVG_XAU_15R"), True, "XAU_SPEC"),
        ("F4_SCALP_FVG_STD_15R",   V10Config(name="F4_SCALP_FVG_STD_15R"), True, "STD"),
    ]
    for _, c, add_sc, sc_sess in single_defs:
        rows_lock.append(run_combo(spec, b, c, add_scalp=add_sc, scalp_sess=sc_sess, base_row=base_row, extra={"LockMode": "LOCK_2CLS"}))

    # Progressive Combined Stacks (Core filters without Scalp, then WITH Scalp)
    combo_defs = [
        # Core Stack A: F1(KER+DV on T3) + F2(disp 0.75)
        ("STK_A_KER_DV_DISP075",
         V10Config(name="STK_A_KER_DV_DISP075", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75),
         False, "XAU_SPEC"),
        # Core Stack B: + H4_ATR_k020
        ("STK_B_A_PLUS_H4k020",
         V10Config(name="STK_B_A_PLUS_H4k020", h4_flat_atr_k=0.20, ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75),
         False, "XAU_SPEC"),
        # Core Stack C: Stack A + T3_STRONG_SWP
        ("STK_C_A_PLUS_T3STRONG",
         V10Config(name="STK_C_A_PLUS_T3STRONG", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), t3_mode="LON_NY_STRONG_SWP", ds_disp_atr=0.75),
         False, "XAU_SPEC"),
        # Core Stack D: Stack A + F4_MAX1SESS_COOL2_SHK2
        ("STK_D_A_PLUS_MAX1_SHK2",
         V10Config(name="STK_D_A_PLUS_MAX1_SHK2", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2),
         False, "XAU_SPEC"),
        # Core Stack E: Stack B (H4k020 + KER/DV + DISP075) + F4_MAX1SESS_COOL2_SHK2
        ("STK_E_B_PLUS_MAX1_SHK2",
         V10Config(name="STK_E_B_PLUS_MAX1_SHK2", h4_flat_atr_k=0.20, ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2),
         False, "XAU_SPEC"),
        # Core Stack F: Stack A + SHOCK25_2B (only shock guard, no max1sess)
        ("STK_F_A_PLUS_SHK2",
         V10Config(name="STK_F_A_PLUS_SHK2", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, shock_atr_mult=2.5, shock_block_bars=2),
         False, "XAU_SPEC"),
        # Full Stack with Session Rev Scalp (XAU_SPEC vs STD)
        ("FULL_A_PLUS_SCALP_XAU",
         V10Config(name="FULL_A_PLUS_SCALP_XAU", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75),
         True, "XAU_SPEC"),
        ("FULL_D_PLUS_SCALP_XAU",
         V10Config(name="FULL_D_PLUS_SCALP_XAU", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2),
         True, "XAU_SPEC"),
        ("FULL_E_PLUS_SCALP_XAU",
         V10Config(name="FULL_E_PLUS_SCALP_XAU", h4_flat_atr_k=0.20, ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, max_trades_per_sess=1, sl_cooldown_bars=2, shock_atr_mult=2.5, shock_block_bars=2),
         True, "XAU_SPEC"),
        ("FULL_F_PLUS_SCALP_XAU",
         V10Config(name="FULL_F_PLUS_SCALP_XAU", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, shock_atr_mult=2.5, shock_block_bars=2),
         True, "XAU_SPEC"),
        ("FULL_A_PLUS_SCALP_STD",
         V10Config(name="FULL_A_PLUS_SCALP_STD", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75),
         True, "STD"),
        ("FULL_F_PLUS_SCALP_STD",
         V10Config(name="FULL_F_PLUS_SCALP_STD", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, shock_atr_mult=2.5, shock_block_bars=2),
         True, "STD"),
        # Prop-Safer COMEX variant on Stack A
        ("PROP_COMEX_STK_A",
         V10Config(name="PROP_COMEX_STK_A", sess_mode="COMEX_KEEP_LON", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75),
         False, "XAU_SPEC"),
        ("PROP_COMEX_FULL_F_SCALP",
         V10Config(name="PROP_COMEX_FULL_F_SCALP", sess_mode="COMEX_KEEP_LON", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75, shock_atr_mult=2.5, shock_block_bars=2),
         True, "XAU_SPEC"),
    ]
    for _, c, add_sc, sc_sess in combo_defs:
        rows_lock.append(run_combo(spec, b, c, add_scalp=add_sc, scalp_sess=sc_sess, base_row=base_row, extra={"LockMode": "LOCK_2CLS"}))

    # ── 2. NO_BE Reference Verification for Top Candidates ──
    nobe_base_cfg = V10Config(name="V99_REF_NOBE", lock_mode="NO_BE")
    nobe_base_row = run_combo(spec, b, nobe_base_cfg, extra={"LockMode": "NO_BE"})
    rows_nobe = [nobe_base_row]
    for nm, c, add_sc, sc_sess in combo_defs:
        c_nb = V10Config(**{**c.__dict__, "name": f"{nm}_NOBE", "lock_mode": "NO_BE"})
        rows_nobe.append(run_combo(spec, b, c_nb, add_scalp=add_sc, scalp_sess=sc_sess, base_row=nobe_base_row, extra={"LockMode": "NO_BE"}))

    df_lock = pd.DataFrame(rows_lock)
    df_nobe = pd.DataFrame(rows_nobe)

    cols = ["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "dTR_Net$", "dOOS_Net$", "dDD%", "Verdict"]
    print("\n=== FAZ 5 COMBINED VERIFICATION (LOCK_2CLS) ===")
    print(df_lock[cols].to_string(index=False))
    print("\n=== FAZ 5 COMBINED VERIFICATION (NO_BE REF) ===")
    print(df_nobe[cols].to_string(index=False))

    # Write preliminary master data file (will be enriched into v10_xau_master_report.md)
    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` Faz 5 — Birleşik Stack Doğrulama Sonuçları (`XAUUSD M15`)",
        "",
        "## 1. `LOCK_15R_2CLS` (`V9.9` Varsayılanı) Üzerinde Birleşik Stack Matrisi",
        df_to_md(df_lock),
        "",
        "## 2. `NO_BE` Referans Doğrulaması",
        df_to_md(df_nobe),
        "",
    ]
    (SCRIPT_DIR / "v10_xau_combined_verify.md").write_text("\n".join(lines), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
