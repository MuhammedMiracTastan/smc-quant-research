# Tarih / Saat: 2026-12-14 22:45 (+03:00)
"""
V9.6 XAUUSD T6 Daily PDH/PDL Reversal Tier Backtest (M15 & M30)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage + Raw $0.

Tests capturing Asia / earlier-session PDH/PDL wick sweeps followed by London/NY MSS(Q60) + FVG/OB
reversals even while 4H EMA20/50 is still lagging (COUNTER or FLAT):
  - Solo T6 variants (FVG_EDGE vs CLOSE, NON4H vs ANY4H, +OB, +1H Align)
  - Stacked Portfolio (Current V4 Flex A3_CURR_PINE T1_T2_T3 + T6) across EOD_ONLY RR2.0 & UNLIMITED RR2.5
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, df_to_md  # noqa: E402
from v62_swing_h1_research import discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v84_xau_tier_tf_matrix import load_xau_all_tfs  # noqa: E402
from v88_xau_antimanip_research import _close_qual, load_xau_h1_bias  # noqa: E402
from v91_xau_t5_climax_sweep_research import merge_signals  # noqa: E402
from v93_xau_m5_v4flex_research import (  # noqa: E402
    build_v93_signals,
    eval_split_row,
    make_exit_cfg,
    prepare_tf_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v96_xau_t6_daily_reversal_report.md"

SOLO_VARIANTS = [
    ("T6a_FVG_NON4H",    "FVG_EDGE", False, False, True),
    ("T6b_CLS_NON4H",    "CLOSE",    False, False, True),
    ("T6c_FVG_OB_NON4H", "FVG_EDGE", True,  False, True),
    ("T6d_CLS_OB_NON4H", "CLOSE",    True,  False, True),
    ("T6e_FVG_1H",       "FVG_EDGE", False, True,  True),
    ("T6f_CLS_1H",       "CLOSE",    False, True,  True),
    ("T6g_FVG_ANY4H",    "FVG_EDGE", False, False, False),
    ("T6h_CLS_ANY4H",    "CLOSE",    False, False, False),
]


def detect_t6_daily_rev_signals(
    bundle: dict,
    entry_mode: str,
    req_ob: bool,
    req_h1_align: bool,
    non_aligned_4h_only: bool = True,
    mss_len: int = 6,
    ds_bos_len: int = 6,
    ds_disp_atr: float = 0.50,
    max_sl_pct: float = 0.015,
) -> List[SimSignal]:
    """Strictly causal Daily PDH/PDL Reversal detector (Asia/all-day sweep -> London/NY MSS(Q60) + FVG)."""
    df: pd.DataFrame = bundle["df"]
    arrs: dict = bundle["arrs"]
    h1_bias: np.ndarray = bundle["h1_bias"]

    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]
    n = arrs["n"]
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    ds_hi = pd.Series(h).shift(1).rolling(ds_bos_len).max().values
    ds_lo = pd.Series(l).shift(1).rolling(ds_bos_len).min().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.day_of_week.values
    hm_arr = bundle["hm"]
    day_nums = arrs["day_ids"]

    ny_w0, ny_w1 = MT5_PROFILE.ny_win
    lon_w0, lon_w1 = MT5_PROFILE.lon_win

    cur_date = -1
    pdh_swept, pdh_swp_hi, fired_short, day_sup_ob = False, math.nan, False, False
    pdl_swept, pdl_swp_lo, fired_long, day_dem_ob = False, math.nan, False, False

    sigs: List[SimSignal] = []

    for i in range(max(20, mss_len + 3), n - 2):
        d_num = int(day_nums[i])
        hm = int(hm_arr[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

        if d_num != cur_date:
            cur_date = d_num
            pdh_swept, pdh_swp_hi, fired_short, day_sup_ob = False, math.nan, False, False
            pdl_swept, pdl_swp_lo, fired_long, day_dem_ob = False, math.nan, False, False

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
            continue

        pdh_i = float(pdh[i])
        pdl_i = float(pdl[i])

        # Track PDH/PDL wick sweeps across ALL sessions (including Asia)
        if not math.isnan(pdh_i) and hi > pdh_i and cl < pdh_i:
            pdh_swept = True
            pdh_swp_hi = hi if math.isnan(pdh_swp_hi) else max(pdh_swp_hi, hi)
        if pdh_swept and not math.isnan(pdh_swp_hi) and cl > pdh_swp_hi:
            pdh_swept = False
            pdh_swp_hi = math.nan
            day_sup_ob = False

        if not math.isnan(pdl_i) and lo < pdl_i and cl > pdl_i:
            pdl_swept = True
            pdl_swp_lo = lo if math.isnan(pdl_swp_lo) else min(pdl_swp_lo, lo)
        if pdl_swept and not math.isnan(pdl_swp_lo) and cl < pdl_swp_lo:
            pdl_swept = False
            pdl_swp_lo = math.nan
            day_dem_ob = False

        # Track fresh Demand / Supply OB creation while sweep state is active
        if i >= ds_bos_len + 3:
            if pdl_swept and cl > float(ds_hi[i]) and (cl - op) >= ds_disp_atr * a:
                if float(c[i - 1]) < float(o[i - 1]) or float(c[i - 2]) < float(o[i - 2]):
                    day_dem_ob = True
            if pdh_swept and cl < float(ds_lo[i]) and (op - cl) >= ds_disp_atr * a:
                if float(c[i - 1]) > float(o[i - 1]) or float(c[i - 2]) > float(o[i - 2]):
                    day_sup_ob = True

        in_sess = (ny_w0 <= hm < ny_w1) or (lon_w0 <= hm < lon_w1)
        if not in_sess:
            continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
        h1_b = int(h1_bias[i])
        w0 = max(0, i - 5)

        # Bearish Daily PDH Reversal
        if pdh_swept and not fired_short:
            mss_ok = cl < op and (op - cl) >= 0.35 * a and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60
            has_fvg = (float(l[i - 2]) - hi) >= 0.30 * a
            rel_4h = _relation(-1, h4_b)
            htf_ok = (rel_4h != "ALIGNED") if non_aligned_4h_only else True
            ob_ok = (not req_ob) or day_sup_ob
            h1_ok = (not req_h1_align) or (h1_b == -1)

            if mss_ok and has_fvg and htf_ok and ob_ok and h1_ok:
                req = max(hi, cl) if entry_mode == "FVG_EDGE" else cl
                is_lim = entry_mode == "FVG_EDGE"
                raw_sl = float(np.max(h[w0 : i + 1])) + 0.15 * a
                rd = max(raw_sl - req, max(0.60 * a, req * 0.0025))
                if req > 0.0 and (rd / req) <= max_sl_pct:
                    fired_short = True
                    sigs.append(SimSignal(i, -1, float(req), is_lim, float(req + rd)))

        # Bullish Daily PDL Reversal
        if pdl_swept and not fired_long:
            mss_ok = cl > op and (cl - op) >= 0.35 * a and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60
            has_fvg = (lo - float(h[i - 2])) >= 0.30 * a
            rel_4h = _relation(1, h4_b)
            htf_ok = (rel_4h != "ALIGNED") if non_aligned_4h_only else True
            ob_ok = (not req_ob) or day_dem_ob
            h1_ok = (not req_h1_align) or (h1_b == 1)

            if mss_ok and has_fvg and htf_ok and ob_ok and h1_ok:
                req = min(lo, cl) if entry_mode == "FVG_EDGE" else cl
                is_lim = entry_mode == "FVG_EDGE"
                raw_sl = float(np.min(l[w0 : i + 1])) - 0.15 * a
                rd = max(req - raw_sl, max(0.60 * a, req * 0.0025))
                if req > 0.0 and (rd / req) <= max_sl_pct:
                    fired_long = True
                    sigs.append(SimSignal(i, 1, float(req), is_lim, float(req - rd)))

    return sigs


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_df = load_xau_h1_bias(DEFAULT_DATA_DIR)

    bundles = {
        "M15": prepare_tf_bundle("M15", 15, tf_frames["M15"], h1_df),
        "M30": prepare_tf_bundle("M30", 30, tf_frames["M30"], h1_df),
    }

    # Section 1: Solo T6 Variants
    solo_rows: List[dict] = []
    t6_cache: Dict[tuple, List[SimSignal]] = {}
    for tf_name in ("M15", "M30"):
        b = bundles[tf_name]
        for v_name, e_mode, r_ob, r_h1, non_4h in SOLO_VARIANTS:
            sigs = detect_t6_daily_rev_signals(b, e_mode, r_ob, r_h1, non_4h)
            t6_cache[(tf_name, v_name)] = sigs
            for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
                ex_cfg = make_exit_cfg(cap_mode, rr, None)
                solo_rows.append(
                    eval_split_row(
                        b, xau_spec, sigs, ex_cfg,
                        {"TF": tf_name, "Mode": f"{cap_mode}_RR{int(rr * 10)}", "Variant": v_name},
                    )
                )

    solo_df = pd.DataFrame(solo_rows)

    # Section 2: Stacked Portfolio (Current V4 Flex A3_CURR_PINE T1_T2_T3 + T6)
    stack_rows: List[dict] = []
    for tf_name in ("M15", "M30"):
        b = bundles[tf_name]
        base_sigs = build_v93_signals(
            b["evs_6b"], b["arrs"], b["hm"], b["h1_bias"],
            b["recent_bull_clx"], b["recent_bear_clx"],
            "T1_T2_T3", use_m1a=True, use_g1=True, ny_only=False, use_h1_nocnt=False,
        )
        for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
            m_lbl = f"{cap_mode}_RR{int(rr * 10)}"
            ex_cfg = make_exit_cfg(cap_mode, rr, None)
            base_row = eval_split_row(
                b, xau_spec, base_sigs, ex_cfg,
                {"TF": tf_name, "Mode": m_lbl, "Config": "BASE_T1_T2_T3"},
            )
            base_max_dd = max(float(base_row["TR_DD%"]), float(base_row["OOS_DD%"]))
            base_row.update({"dTR_Net$": 0.0, "dOOS_Net$": 0.0, "dALL_Net$": 0.0, "dMaxDD%": 0.0, "Verdict": "BASE"})
            stack_rows.append(base_row)

            for v_name, _, _, _, _ in SOLO_VARIANTS[:6]:
                merged = merge_signals(base_sigs, t6_cache[(tf_name, v_name)])
                r = eval_split_row(
                    b, xau_spec, merged, ex_cfg,
                    {"TF": tf_name, "Mode": m_lbl, "Config": f"+{v_name}"},
                )
                d_tr = round(float(r["TR_Net$"]) - float(base_row["TR_Net$"]), 2)
                d_oo = round(float(r["OOS_Net$"]) - float(base_row["OOS_Net$"]), 2)
                d_all = round(float(r["ALL_Net$"]) - float(base_row["ALL_Net$"]), 2)
                d_dd = round(max(float(r["TR_DD%"]), float(r["OOS_DD%"])) - base_max_dd, 2)
                if bool(r["BothPos"]) and d_tr > 0.0 and d_oo > 0.0:
                    verd = "ADOPT-CANDIDATE"
                elif bool(r["BothPos"]) and d_dd <= -0.5 and d_all >= -0.05 * float(base_row["ALL_Net$"]):
                    verd = "PROP-SAFER"
                elif bool(r["BothPos"]) and (d_tr > 0.0 or d_oo > 0.0):
                    verd = "MIXED"
                else:
                    verd = "REJECT"
                r.update({"dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all, "dMaxDD%": d_dd, "Verdict": verd})
                stack_rows.append(r)

    stack_df = pd.DataFrame(stack_rows)
    p = stack_df[(stack_df["TF"] == "M15") & (stack_df["Mode"] == "EOD_ONLY_RR20") & (stack_df["Config"] == "BASE_T1_T2_T3")].iloc[0]
    print(f"[PARITY XAU M15 EOD T1_T2_T3] TR_Net=${p['TR_Net$']:.2f}, OOS_Net=${p['OOS_Net$']:.2f}, ALL_Net=${p['ALL_Net$']:.2f}")

    lines = [
        "<!-- Tarih / Saat: 2026-12-14 22:45 (+03:00) -->",
        "# `V9.6` `XAUUSD` `T6 · Daily PDH/PDL Reversal` (`Asya/Gün İçi Sweep → London/NY MSS(Q60) + FVG`) Backtest Raporu",
        "",
        "> **Kurallar:** Sıfır lookahead, yalnızca `XAUUSD` (`M15` & `M30`), `%1.00` dinamik risk, gerçek tarihsel spread + kayma + `$7/lot` ECN (`Raw $0` yanında). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.",
        "",
        f"**Parity (`M15 EOD_ONLY_RR20 BASE_T1_T2_T3`):** `TR_Net = ${p['TR_Net$']:.2f}`, `OOS_Net = ${p['OOS_Net$']:.2f}`, `ALL_Net = ${p['ALL_Net$']:.2f}`",
        "",
        "## 1. Bölüm — Tekil (`Solo`) `T6` Varyantları",
        df_to_md(solo_df),
        "",
        "## 2. Bölüm — Birleşik Portföy (`A3_CURR_PINE T1_T2_T3` + `T6`)",
        df_to_md(stack_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
