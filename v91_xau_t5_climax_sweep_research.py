# Tarih / Saat: 2026-12-11 17:48 (+03:00)
"""
V9.1 XAUUSD T5 High-Volume Climax Sweep Reversal Backtest (M15 & M30)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Tests:
  1. Standalone T5 Climax Rejection Sweep (PDHL_ONLY vs ALL_POOLS, 1.8x vs 2.2x ATR, Limit vs MSS Close, COUNTER_4H_ONLY vs ANY_4H)
  2. Stacked Portfolio: M1a T1_T2_T3 + T5
  3. G1_BLOCK_OPP_CLIMAX: Blocking T1_T2_T3 entries against a fresh (<=6 bar) opposite climax sweep
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402
from v84_xau_tier_tf_matrix import detect_v4flex_events, load_xau_all_tfs  # noqa: E402
from v87_dxy_xau_correlation_research import load_dxy_proxy_features  # noqa: E402
from v88_xau_antimanip_research import build_antimanip_signals, load_xau_h1_bias  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v91_xau_t5_climax_sweep_report.md"


def _close_qual(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, idx: int, d: int) -> float:
    rng = max(float(h[idx] - l[idx]), 1e-9)
    return float(c[idx] - l[idx]) / rng if d == 1 else float(h[idx] - c[idx]) / rng


def detect_climax_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    pool_scope: str,      # PDHL_ONLY | ALL_POOLS
    atr_mult: float,      # 1.8 | 2.2
    min_wick: float,      # 0.40 | 0.45
    entry_mode: str,      # LIMIT | CLOSE
    htf_scope: str,       # COUNTER_4H_ONLY | ANY_4H
    valid_bars: int = 12,
    mss_len: int = 6,
    max_sl_pct: float = 0.020,
) -> Tuple[List[SimSignal], np.ndarray, np.ndarray]:
    """Returns (t5_signals, recent_bull_clx_arr, recent_bear_clx_arr) strictly causally."""
    n = len(df)
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.day_of_week.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    day_nums = (dt_idx.year.values * 10000 + dt_idx.month.values * 100 + dt_idx.day.values).astype(np.int32)

    cur_date = -1
    acc_ah, acc_al = math.nan, math.nan
    asia_h, asia_l = math.nan, math.nan
    acc_lh, acc_ll = math.nan, math.nan
    lon_h, lon_l = math.nan, math.nan

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = math.nan, math.nan
    bull_fvg_top, bear_fvg_bot = math.nan, math.nan
    is_bull_pdhl, is_bear_pdhl = False, False

    a_s0, a_s1 = prof.asia_range
    l_s0, l_s1 = prof.lon_range
    ny_w0, ny_w1 = prof.ny_win
    lon_w0, lon_w1 = prof.lon_win

    sigs: List[SimSignal] = []
    seen = set()
    recent_bull_clx = np.zeros(n, dtype=bool)
    recent_bear_clx = np.zeros(n, dtype=bool)

    for i in range(max(20, valid_bars + 2), n - 2):
        d = int(day_nums[i])
        hm = int(hm_arr[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

        if d != cur_date:
            cur_date = d
            acc_ah, acc_al = math.nan, math.nan
            asia_h, asia_l = math.nan, math.nan
            acc_lh, acc_ll = math.nan, math.nan
            lon_h, lon_l = math.nan, math.nan

        if hm >= a_s1 and not math.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm >= l_s1 and not math.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll

        if a_s0 <= hm < a_s1:
            acc_ah = hi if math.isnan(acc_ah) else max(acc_ah, hi)
            acc_al = lo if math.isnan(acc_al) else min(acc_al, lo)
        elif l_s0 <= hm < l_s1:
            acc_lh = hi if math.isnan(acc_lh) else max(acc_lh, hi)
            acc_ll = lo if math.isnan(acc_ll) else min(acc_ll, lo)

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
            continue

        rng = max(hi - lo, 1e-9)
        is_clx_bar = (hi - lo) >= atr_mult * a
        bull_wick = (min(op, cl) - lo) / rng
        bear_wick = (hi - max(op, cl)) / rng

        pdh_i = float(pdh[i])
        pdl_i = float(pdl[i])

        pdl_hit = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
        pdh_hit = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)

        if pool_scope == "PDHL_ONLY":
            b_pool = pdl_hit
            s_pool = pdh_hit
        else:
            asia_l_hit = (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
            lon_l_hit = (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
            asia_h_hit = (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
            lon_h_hit = (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
            b_pool = pdl_hit or asia_l_hit or lon_l_hit
            s_pool = pdh_hit or asia_h_hit or lon_h_hit

        if is_clx_bar and b_pool and bull_wick >= min_wick:
            bull_swp_bar = i
            bull_swp_low = lo
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = math.nan
            is_bull_pdhl = pdl_hit

        if is_clx_bar and s_pool and bear_wick >= min_wick:
            bear_swp_bar = i
            bear_swp_high = hi
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = math.nan
            is_bear_pdhl = pdh_hit

        recent_bull_clx[i] = (i - bull_swp_bar) <= 6
        recent_bear_clx[i] = (i - bear_swp_bar) <= 6

        # Opposite-direction MSS with M1a >= 0.60 close quality
        if (i - bull_swp_bar) <= valid_bars:
            if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
                bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                bull_fvg_bar = i
                bull_fvg_top = lo

        if (i - bear_swp_bar) <= valid_bars:
            if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
                bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                bear_fvg_bar = i
                bear_fvg_bot = hi

        in_sess = (ny_w0 <= hm < ny_w1) or (lon_w0 <= hm < lon_w1)
        if not in_sess:
            continue

        bull_ready = (i - bull_swp_bar) <= valid_bars and bull_shift_bar >= bull_swp_bar
        bear_ready = (i - bear_swp_bar) <= valid_bars and bear_shift_bar >= bear_swp_bar
        if not (bull_ready or bear_ready):
            continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))

        if bull_ready and (1, bull_swp_bar) not in seen:
            rel = _relation(1, h4_b)
            if htf_scope == "ANY_4H" or rel != "ALIGNED":
                has_fvg = bull_fvg_bar >= bull_swp_bar and not math.isnan(bull_fvg_top)
                swp_w = float(swp_lo_win[i])
                swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                raw_sl = swp_anc - 0.15 * a
                if entry_mode == "CLOSE":
                    req = cl
                    is_lim = False
                else:
                    is_lim = True
                    if has_fvg:
                        req = min(bull_fvg_top, cl)
                    elif is_bull_pdhl and not math.isnan(pdl_i) and pdl_i < cl and pdl_i > raw_sl:
                        req = pdl_i
                    else:
                        req = 0.5 * (swp_anc + cl)
                rd = max(req - raw_sl, max(0.60 * a, req * 0.0025))
                if req > 0 and (rd / req) <= max_sl_pct:
                    seen.add((1, bull_swp_bar))
                    sigs.append(SimSignal(i, 1, float(req), is_lim, float(req - rd)))

        if bear_ready and (-1, bear_swp_bar) not in seen:
            rel = _relation(-1, h4_b)
            if htf_scope == "ANY_4H" or rel != "ALIGNED":
                has_fvg = bear_fvg_bar >= bear_swp_bar and not math.isnan(bear_fvg_bot)
                swp_w = float(swp_hi_win[i])
                swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                raw_sl = swp_anc + 0.15 * a
                if entry_mode == "CLOSE":
                    req = cl
                    is_lim = False
                else:
                    is_lim = True
                    if has_fvg:
                        req = max(bear_fvg_bot, cl)
                    elif is_bear_pdhl and not math.isnan(pdh_i) and pdh_i > cl and pdh_i < raw_sl:
                        req = pdh_i
                    else:
                        req = 0.5 * (swp_anc + cl)
                rd = max(raw_sl - req, max(0.60 * a, req * 0.0025))
                if req > 0 and (rd / req) <= max_sl_pct:
                    seen.add((-1, bear_swp_bar))
                    sigs.append(SimSignal(i, -1, float(req), is_lim, float(req + rd)))

    return sigs, recent_bull_clx, recent_bear_clx


def merge_signals(base_sigs: List[SimSignal], extra_sigs: List[SimSignal]) -> List[SimSignal]:
    """Chronologically merges T1..T3 signals with additive T5 signals without duplicating exact bar/dir."""
    by_bar: Dict[Tuple[int, int], SimSignal] = {(s.bar, s.direction): s for s in base_sigs}
    for s in extra_sigs:
        if (s.bar, s.direction) not in by_bar:
            by_bar[(s.bar, s.direction)] = s
    return [by_bar[k] for k in sorted(by_bar.keys())]


VARIANTS = [
    ("T5a_PDHL_18_LIM", "PDHL_ONLY", 1.8, 0.40, "LIMIT"),
    ("T5b_PDHL_18_CLS", "PDHL_ONLY", 1.8, 0.40, "CLOSE"),
    ("T5c_ALL_18_LIM", "ALL_POOLS", 1.8, 0.40, "LIMIT"),
    ("T5d_ALL_18_CLS", "ALL_POOLS", 1.8, 0.40, "CLOSE"),
    ("T5e_ALL_22_LIM", "ALL_POOLS", 2.2, 0.45, "LIMIT"),
    ("T5f_ALL_22_CLS", "ALL_POOLS", 2.2, 0.45, "CLOSE"),
]


def eval_tf(
    tf_name: str,
    bar_mins: int,
    df: pd.DataFrame,
    h1_feat: pd.DataFrame,
    dxy_h4_feat: pd.DataFrame,
    spec: AssetSpec,
) -> pd.DataFrame:
    m = pd.merge_asof(df, h1_feat, left_on="time", right_on="h1_close_time", direction="backward")
    m = pd.merge_asof(
        m,
        dxy_h4_feat[["dxy_h4_close_time", "dxy_h4_bias"]],
        left_on="time",
        right_on="dxy_h4_close_time",
        direction="backward",
    )
    m["h1_bias"] = m["h1_bias"].fillna(0).astype(np.int32)
    m["dxy_h4_bias"] = m["dxy_h4_bias"].fillna(0).astype(np.int32)

    h1_arr = m["h1_bias"].values
    dxy_arr = m["dxy_h4_bias"].values
    atr_arr = m["atr14"].values.astype(np.float64)
    arrs = prep_sim_arrays(m)
    dt = pd.DatetimeIndex(m["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((m["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(m) - 1

    evs = detect_v4flex_events(m, MT5_PROFILE)
    base_t123 = build_antimanip_signals(evs, arrs, atr_arr, h1_arr, dxy_arr, "T1_T2_T3", "M1a_MSS_CLOSE60")

    # Precompute recent climax arrays using ALL_POOLS 1.8x for G1 guard
    _, rec_bull_clx, rec_bear_clx = detect_climax_events(
        m, MT5_PROFILE, "ALL_POOLS", 1.8, 0.40, "LIMIT", "COUNTER_4H_ONLY"
    )
    guarded_t123 = [
        s for s in base_t123
        if not ((s.direction == 1 and rec_bear_clx[s.bar]) or (s.direction == -1 and rec_bull_clx[s.bar]))
    ]

    rows = []

    def _run(tag: str, setup: str, sigs: List[SimSignal], rr: float, cap: str) -> None:
        tr_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap, spec, 0.010, 0, tr_end)
        oo_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap, spec, 0.010, tr_end + 1, max_idx)
        rows.append({
            "TF": tf_name,
            "Mode": f"{cap}_RR{int(rr * 10)}",
            "Role": tag,
            "Variant": setup,
            "SigCnt": len(sigs),
            "TR_N": tr_m["N"],
            "TR_Win%": tr_m["Win%"],
            "TR_Raw$": tr_m["Raw$"],
            "TR_Net$": tr_m["Net$"],
            "TR_PF": tr_m["PF"],
            "TR_DD%": tr_m["MaxDD%"],
            "OOS_N": oo_m["N"],
            "OOS_Win%": oo_m["Win%"],
            "OOS_Raw$": oo_m["Raw$"],
            "OOS_Net$": oo_m["Net$"],
            "OOS_PF": oo_m["PF"],
            "OOS_DD%": oo_m["MaxDD%"],
            "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
            "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
            "MaxDD%": max(tr_m["MaxDD%"], oo_m["MaxDD%"]),
            "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
        })

    for cap, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        _run("BASE", "M1a_T1_T2_T3", base_t123, rr, cap)
        _run("GUARD", "G1_BLOCK_OPP_CLIMAX", guarded_t123, rr, cap)

    for v_name, scope, mult, wick, ent_m in VARIANTS:
        for htf_sc in ("COUNTER_4H_ONLY", "ANY_4H"):
            t5_sigs, _, _ = detect_climax_events(m, MT5_PROFILE, scope, mult, wick, ent_m, htf_sc)
            for cap, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
                _run(f"SOLO_{htf_sc}", v_name, t5_sigs, rr, cap)
                if htf_sc == "COUNTER_4H_ONLY":
                    merged = merge_signals(base_t123, t5_sigs)
                    _run("STACK_T123+T5", v_name, merged, rr, cap)
                    merged_g = merge_signals(guarded_t123, t5_sigs)
                    _run("STACK_G1+T5", v_name, merged_g, rr, cap)

    return pd.DataFrame(rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_feat = load_xau_h1_bias(DEFAULT_DATA_DIR)
    dxy_h4_feat, _, _ = load_dxy_proxy_features(DEFAULT_DATA_DIR)

    df_m15 = eval_tf("M15", 15, xau_tfs["M15"], h1_feat, dxy_h4_feat, xau_spec)
    df_m30 = eval_tf("M30", 30, xau_tfs["M30"], h1_feat, dxy_h4_feat, xau_spec)

    chk = df_m15[(df_m15["Mode"] == "EOD_ONLY_RR20") & (df_m15["Role"] == "BASE")].iloc[0]
    assert abs(chk["TR_Net$"] - 3222.23) <= 0.10 and abs(chk["OOS_Net$"] - 1318.21) <= 0.10, (
        f"Anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] M15 M1a T1_T2_T3 EOD: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    all_df = pd.concat([df_m15, df_m30], ignore_index=True)

    # Compare stacks vs BASE
    stack_rows = []
    for (tf, mode), grp in all_df.groupby(["TF", "Mode"]):
        b = grp[grp["Role"] == "BASE"].iloc[0]
        for _, r in grp[grp["Role"].isin(["GUARD", "STACK_T123+T5", "STACK_G1+T5"])].iterrows():
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = r["MaxDD%"] - b["MaxDD%"]
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            stack_rows.append({
                "TF": tf, "Mode": mode, "Role": r["Role"], "Variant": r["Variant"],
                "Base_ALL$": b["ALL_Net$"], "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all,
                "dMaxDD%": d_dd, "BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    verdicts_df = pd.DataFrame(stack_rows)
    solo_pos = all_df[all_df["Role"].str.startswith("SOLO_") & all_df["BothPos"]].sort_values("ALL_Net$", ascending=False)
    adopt_stacks = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V9.1` `XAUUSD` `T5` Yüksek Hacimli Climax Sweep Dönüş Backtest Raporu (`M15` & `M30`)",
        "",
        "> **Soru:** `4H` geciktiğinde `PDH/PDL` veya Seans dış likiditesini yüksek hacimli fitille süpüren mumlarda (`1.8x–2.2x ATR`, `>= %40` fitil) ters yönlü `MSS (M1a Q60)` ile **`T5 · CLIMAX SWEEP`** açmak (`Standalone` + `T1..T3` üstüne ekleme + `G1` Ters Climax Blokajı) net kârı artırıyor mu? `%1.0` risk, `Raw$` ve `$7/lot` ECN `Net$` birlikte.",
        "",
        "## 1. `SOLO T5` Hem `TRAIN` Hem `OOS` Pozitif Geçenler",
        df_to_md(solo_pos) if not solo_pos.empty else "_Hiçbir SOLO T5 varyantı BothPos geçmedi._",
        "",
        "## 2. `STACK` & `GUARD` (`ADOPT-CANDIDATE` vs `M1a T1_T2_T3`)",
        df_to_md(adopt_stacks) if not adopt_stacks.empty else "_Strict kuralı geçen ekleme yok._",
        "",
        "## 3. Tüm `STACK` & `GUARD` Karar Tablosu",
        df_to_md(verdicts_df),
        "",
        "## 4. `XAUUSD M15` Detay Sonuçları",
        df_to_md(df_m15),
        "",
        "## 5. `XAUUSD M30` Detay Sonuçları",
        df_to_md(df_m30),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== SOLO T5 BothPos ===")
    s_cols = ["TF", "Mode", "Role", "Variant", "TR_N", "TR_Raw$", "TR_Net$", "OOS_N", "OOS_Raw$", "OOS_Net$", "ALL_Net$", "MaxDD%"]
    print(solo_pos[s_cols].to_string(index=False) if not solo_pos.empty else "NONE")
    print("\n=== STACK / GUARD ADOPT-CANDIDATES ===")
    print(adopt_stacks.to_string(index=False) if not adopt_stacks.empty else "NONE")
    print("\n=== M15 EOD RR2.0 GUARD & STACK SUMMARY ===")
    m15_sub = all_df[(all_df["TF"] == "M15") & (all_df["Mode"] == "EOD_ONLY_RR20") & (all_df["Role"].isin(["BASE", "GUARD", "STACK_T123+T5", "SOLO_COUNTER_4H_ONLY", "SOLO_ANY_4H"]))]
    print(m15_sub[s_cols + ["BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
