# Tarih / Saat: 2026-12-11 17:18 (+03:00)
"""
V8.9 XAUUSD Exit & Position Management Backtest (V4 Flex + V8.8 M1a_MSS_CLOSE60)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Evaluates Break-Even (+1.0R / +1.5R), 2R-3R Hold Zone, Partial Take-Profit (50% @ 1.5R/2.0R -> 3R/4R + BE),
ATR Trailing Stops, and Max-Hold Time-Stops (4H / 6H + EOD) on XAUUSD M15 and M30 across T1_T2, T1_T2_T3, T1_T2_T3_T4.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v84_xau_tier_tf_matrix import detect_v4flex_events, load_xau_all_tfs  # noqa: E402
from v87_dxy_xau_correlation_research import load_dxy_proxy_features  # noqa: E402
from v88_xau_antimanip_research import build_antimanip_signals, load_xau_h1_bias  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v89_xau_exit_mgmt_report.md"
TIER_CFGS = ["T1_T2", "T1_T2_T3", "T1_T2_T3_T4"]

EXITS: List[dict] = [
    {"name": "X0_EOD_RR20", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 2.0, "be_rr": None, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X1_EOD_RR20_BE10", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 2.0, "be_rr": 1.0, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X2_EOD_RR20_BE15", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 2.0, "be_rr": 1.5, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X3_EOD_RR30_BE15", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 3.0, "be_rr": 1.5, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X4_EOD_P50@2R_RUN3R_BE", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 3.0, "be_rr": None, "part_rr": 2.0, "part_frac": 0.50, "part_be": True, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X5_EOD_P50@1.5R_RUN3R_BE", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 3.0, "be_rr": None, "part_rr": 1.5, "part_frac": 0.50, "part_be": True, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "X6_EOD_BE15_TRAIL2ATR", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": None, "be_rr": 1.5, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": 1.5, "trail_atr": 2.0, "max_hold_h": None},
    {"name": "X7_MAX4H_EOD_RR20", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 2.0, "be_rr": None, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": 4.0},
    {"name": "X8_MAX6H_EOD_RR25", "family": "EOD", "cap": "EOD_ONLY", "tp_rr": 2.5, "be_rr": None, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": 6.0},
    {"name": "U0_UNL_RR25", "family": "UNL", "cap": "UNLIMITED", "tp_rr": 2.5, "be_rr": None, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "U1_UNL_RR25_BE15", "family": "UNL", "cap": "UNLIMITED", "tp_rr": 2.5, "be_rr": 1.5, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "U2_UNL_P50@2R_RUN4R_BE", "family": "UNL", "cap": "UNLIMITED", "tp_rr": 4.0, "be_rr": None, "part_rr": 2.0, "part_frac": 0.50, "part_be": True, "trail_start_rr": None, "trail_atr": None, "max_hold_h": None},
    {"name": "U3_UNL_BE15_TRAIL25ATR", "family": "UNL", "cap": "UNLIMITED", "tp_rr": None, "be_rr": 1.5, "part_rr": None, "part_frac": 0.0, "part_be": False, "trail_start_rr": 2.0, "trail_atr": 2.5, "max_hold_h": None},
]


def sim_exit_xau(
    arrs: dict,
    hm_arr: np.ndarray,
    atr_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    spec: AssetSpec,
    risk_pct: float,
    start_bar: int,
    end_bar: int,
    ex: dict,
) -> dict:
    """Extended XAUUSD simulator supporting BE, partial TP, ATR trailing stop, and max-hold + EOD."""
    o, h, l, c, spr, dates, n = (
        arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    )
    bal, peak_eq = INITIAL_BALANCE, INITIAL_BALANCE
    max_tot_dd, worst_day_dd = 0.0, 0.0
    cur_day, day_start_eq, day_worst_dd = None, INITIAL_BALANCE, 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    use_eod = ex["cap"] != "UNLIMITED"
    max_hold_h = ex.get("max_hold_h")
    max_bars_cap = 192 if max_hold_h is None else int(round(max_hold_h * 60.0 / bar_mins))
    eod_hm = 22 * 60 + 30

    tp_rr: Optional[float] = ex.get("tp_rr")
    be_rr: Optional[float] = ex.get("be_rr")
    part_rr: Optional[float] = ex.get("part_rr")
    part_frac: float = float(ex.get("part_frac", 0.0))
    part_be: bool = bool(ex.get("part_be", False))
    trail_start_rr: Optional[float] = ex.get("trail_start_rr")
    trail_atr: Optional[float] = ex.get("trail_atr")

    raw_list, net_list, hold_hrs = [], [], []
    overnight_cnt = 0
    be_exits = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d, sl_px = sig.direction, sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = o[fill_bar]
            actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        else:
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + 8) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                if d == 1 and (l[j] + spr_j <= sig.entry_req <= h[j] + spr_j or o[j] + spr_j <= sig.entry_req):
                    raw_entry = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    actual_entry = raw_entry + slip_px * 0.5
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    raw_entry = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    actual_entry = raw_entry - slip_px * 0.5
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue
        if use_eod and hm_arr[fill_bar] >= eod_hm:
            continue

        rd = abs(actual_entry - sl_px)
        raw_rd = abs(raw_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        fill_day = dates[fill_bar]
        if cur_day != fill_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        can_partial = False
        lots_p = 0.0
        if part_rr is not None and part_frac > 0.0:
            lots_p = math.floor((lots * part_frac) / spec.vol_step) * spec.vol_step
            if lots_p >= spec.vol_min and round(lots - lots_p, 6) >= spec.vol_min:
                can_partial = True

        rem_lots = lots
        part_taken = False
        sl_cur = sl_px
        be_done = False
        max_fav = 0.0

        tp_px = (actual_entry + d * tp_rr * rd) if tp_rr is not None else math.nan
        part_px = (actual_entry + d * part_rr * rd) if can_partial else math.nan

        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        closed_by_be = False
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl += d * (c[exit_bar] - raw_entry) * rem_lots * spec.usd_per_unit
                    ecn_gross += d * (ex_px - actual_entry) * rem_lots * spec.usd_per_unit
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (
                    (c[k - 1] - actual_entry) * rem_lots * spec.usd_per_unit
                    if d == 1
                    else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * rem_lots * spec.usd_per_unit
                )
                mid_eq = bal + ecn_gross + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_cur - slip_px) if d == 1 else min(ask_hi + slip_px, sl_cur + slip_px)
            w_eq = bal + ecn_gross + (d * (worst_px - actual_entry) * rem_lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            # 1) SL first (conservative intrabar ordering)
            if (d == 1 and bid_lo <= sl_cur) or (d == -1 and ask_hi >= sl_cur):
                exit_bar = k
                ex_px = (min(o[k], sl_cur) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_cur) + slip_px)
                raw_pnl += d * (sl_cur - raw_entry) * rem_lots * spec.usd_per_unit
                ecn_gross += d * (ex_px - actual_entry) * rem_lots * spec.usd_per_unit
                if be_done and ((d == 1 and sl_cur >= actual_entry) or (d == -1 and sl_cur <= actual_entry)):
                    closed_by_be = True
                break

            # 2) Partial TP (if enabled & not yet booked)
            pending_part_be = False
            if can_partial and not part_taken:
                if (d == 1 and bid_hi >= part_px) or (d == -1 and ask_lo <= part_px):
                    raw_part = raw_entry + d * float(part_rr) * raw_rd
                    raw_pnl += d * (raw_part - raw_entry) * lots_p * spec.usd_per_unit
                    ecn_gross += d * (part_px - actual_entry) * lots_p * spec.usd_per_unit
                    rem_lots = round(lots - lots_p, 6)
                    part_taken = True
                    if part_be:
                        pending_part_be = True

            # 3) Final TP
            if tp_rr is not None:
                if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                    exit_bar = k
                    raw_tp = raw_entry + d * tp_rr * raw_rd
                    raw_pnl += d * (raw_tp - raw_entry) * rem_lots * spec.usd_per_unit
                    ecn_gross += d * (tp_px - actual_entry) * rem_lots * spec.usd_per_unit
                    break

            # 4) EOD forced exit
            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                raw_pnl += d * (c[exit_bar] - raw_entry) * rem_lots * spec.usd_per_unit
                ecn_gross += d * (ex_px - actual_entry) * rem_lots * spec.usd_per_unit
                break

            best_eq = bal + ecn_gross + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * rem_lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

            # 5) End-of-bar BE & Trail updates (effective from bar k+1)
            fav_k = (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)
            if fav_k > max_fav:
                max_fav = fav_k

            if pending_part_be or (be_rr is not None and not be_done and fav_k >= be_rr * rd):
                be_buf = spr_k + slip_px
                new_sl = actual_entry + d * be_buf
                sl_cur = max(sl_cur, new_sl) if d == 1 else min(sl_cur, new_sl)
                be_done = True

            if trail_atr is not None and trail_start_rr is not None and max_fav >= trail_start_rr * rd:
                atr_k = float(atr_arr[k])
                tr_sl = (c[k] - trail_atr * atr_k) if d == 1 else (c[k] + spr_k + trail_atr * atr_k)
                sl_cur = max(sl_cur, tr_sl) if d == 1 else min(sl_cur, tr_sl)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl += d * (c[exit_bar] - raw_entry) * rem_lots * spec.usd_per_unit
            ecn_gross += d * (ex_px - actual_entry) * rem_lots * spec.usd_per_unit

        if dates[exit_bar] != fill_day:
            overnight_cnt += 1
        if closed_by_be:
            be_exits += 1
        hold_hrs.append((exit_bar - fill_bar) * bar_mins / 60.0)

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))
        busy_until = exit_bar
        raw_list.append(raw_pnl)
        net_list.append(net_pnl)

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)
    if not net_list:
        return {
            "N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0,
            "MaxDD%": 0.0, "WDay%": 0.0, "AvgHoldHr": 0.0, "MaxHoldHr": 0.0,
            "Overnight%": 0.0, "BE%": 0.0,
        }
    arr_n = np.array(net_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    return {
        "N": len(net_list),
        "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)),
        "Net$": float(arr_n.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd),
        "WDay%": float(worst_day_dd),
        "AvgHoldHr": float(np.mean(hold_hrs)),
        "MaxHoldHr": float(np.max(hold_hrs)),
        "Overnight%": 100.0 * overnight_cnt / len(net_list),
        "BE%": 100.0 * be_exits / len(net_list),
    }


def eval_tf(
    tf_name: str,
    bar_mins: int,
    df: pd.DataFrame,
    h1_feat: pd.DataFrame,
    dxy_h4_feat: pd.DataFrame,
    spec: AssetSpec,
) -> tuple[pd.DataFrame, Optional[dict]]:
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

    b0_anchor = None
    if tf_name == "M15":
        b0_sigs = build_antimanip_signals(evs, arrs, atr_arr, h1_arr, dxy_arr, "T1_T2", "B0_BASE")
        ex0 = EXITS[0]
        tr0 = sim_exit_xau(arrs, hm, atr_arr, bar_mins, b0_sigs, spec, 0.010, 0, tr_end, ex0)
        oo0 = sim_exit_xau(arrs, hm, atr_arr, bar_mins, b0_sigs, spec, 0.010, tr_end + 1, max_idx, ex0)
        b0_anchor = {"TR_Net$": tr0["Net$"], "OOS_Net$": oo0["Net$"]}

    rows = []
    for cfg in TIER_CFGS:
        sigs = build_antimanip_signals(evs, arrs, atr_arr, h1_arr, dxy_arr, cfg, "M1a_MSS_CLOSE60")
        for ex in EXITS:
            tr_m = sim_exit_xau(arrs, hm, atr_arr, bar_mins, sigs, spec, 0.010, 0, tr_end, ex)
            oo_m = sim_exit_xau(arrs, hm, atr_arr, bar_mins, sigs, spec, 0.010, tr_end + 1, max_idx, ex)
            rows.append({
                "TF": tf_name,
                "Family": ex["family"],
                "Config": cfg,
                "Exit": ex["name"],
                "TR_N": tr_m["N"],
                "TR_Win%": tr_m["Win%"],
                "TR_Raw$": tr_m["Raw$"],
                "TR_Net$": tr_m["Net$"],
                "TR_PF": tr_m["PF"],
                "TR_DD%": tr_m["MaxDD%"],
                "TR_WDay%": tr_m["WDay%"],
                "OOS_N": oo_m["N"],
                "OOS_Win%": oo_m["Win%"],
                "OOS_Raw$": oo_m["Raw$"],
                "OOS_Net$": oo_m["Net$"],
                "OOS_PF": oo_m["PF"],
                "OOS_DD%": oo_m["MaxDD%"],
                "OOS_WDay%": oo_m["WDay%"],
                "AvgHoldHr": 0.5 * (tr_m["AvgHoldHr"] + oo_m["AvgHoldHr"]),
                "BE%": 0.5 * (tr_m["BE%"] + oo_m["BE%"]),
                "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                "MaxDD%": max(tr_m["MaxDD%"], oo_m["MaxDD%"]),
                "WDay%": max(tr_m["WDay%"], oo_m["WDay%"]),
                "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
            })
    return pd.DataFrame(rows), b0_anchor


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    v_rows = []
    for (tf, fam, cfg), grp in df.groupby(["TF", "Family", "Config"]):
        by_ex = grp.set_index("Exit")
        base_name = "X0_EOD_RR20" if fam == "EOD" else "U0_UNL_RR25"
        b = by_ex.loc[base_name]
        for ex_name, r in by_ex.iterrows():
            if ex_name == base_name:
                continue
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = r["MaxDD%"] - b["MaxDD%"]
            d_wd = r["WDay%"] - b["WDay%"]
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            prop_safer = bool(
                r["BothPos"]
                and d_dd <= -1.0
                and d_wd <= 0.0
                and r["ALL_Net$"] >= 0.90 * b["ALL_Net$"]
            )
            v_rows.append({
                "TF": tf,
                "Family": fam,
                "Config": cfg,
                "Exit": ex_name,
                "Base_ALL$": b["ALL_Net$"],
                "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr,
                "dOOS_Net$": d_oo,
                "dALL_Net$": d_all,
                "Base_DD%": b["MaxDD%"],
                "New_DD%": r["MaxDD%"],
                "dMaxDD%": d_dd,
                "dWDay%": d_wd,
                "BothPos": bool(r["BothPos"]),
                "PROP-SAFER": prop_safer,
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_feat = load_xau_h1_bias(DEFAULT_DATA_DIR)
    dxy_h4_feat, _, _ = load_dxy_proxy_features(DEFAULT_DATA_DIR)

    df_m15, b0_anc = eval_tf("M15", 15, xau_tfs["M15"], h1_feat, dxy_h4_feat, xau_spec)
    df_m30, _ = eval_tf("M30", 30, xau_tfs["M30"], h1_feat, dxy_h4_feat, xau_spec)

    assert b0_anc is not None
    assert abs(b0_anc["TR_Net$"] - 1715.83) <= 0.10 and abs(b0_anc["OOS_Net$"] - 1055.45) <= 0.10, (
        f"Anchor1 mismatch: {b0_anc}"
    )
    a2 = df_m15[(df_m15["Config"] == "T1_T2_T3") & (df_m15["Exit"] == "X0_EOD_RR20")].iloc[0]
    assert abs(a2["TR_Net$"] - 3222.23) <= 0.10 and abs(a2["OOS_Net$"] - 1318.21) <= 0.10, (
        f"Anchor2 mismatch: TR={a2['TR_Net$']:.2f}, OOS={a2['OOS_Net$']:.2f}"
    )
    a3 = df_m15[(df_m15["Config"] == "T1_T2_T3") & (df_m15["Exit"] == "U0_UNL_RR25")].iloc[0]
    assert abs(a3["TR_Net$"] - 5203.05) <= 0.10 and abs(a3["OOS_Net$"] - 2803.02) <= 0.10, (
        f"Anchor3 mismatch: TR={a3['TR_Net$']:.2f}, OOS={a3['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] B0 T1_T2 EOD: TR={b0_anc['TR_Net$']:.2f}, OOS={b0_anc['OOS_Net$']:.2f}")
    print(f"[ANCHOR OK] M1a T1_T2_T3 EOD: TR={a2['TR_Net$']:.2f}, OOS={a2['OOS_Net$']:.2f}")
    print(f"[ANCHOR OK] M1a T1_T2_T3 UNL: TR={a3['TR_Net$']:.2f}, OOS={a3['OOS_Net$']:.2f}")

    all_df = pd.concat([df_m15, df_m30], ignore_index=True)
    verdicts_df = compute_verdicts(all_df)
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)
    safer = verdicts_df[verdicts_df["PROP-SAFER"]].sort_values("dMaxDD%", ascending=True)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    anchor_df = pd.DataFrame([
        {"Anchor": "M15 B0_BASE T1_T2 EOD RR2.0", "TR_Net$": round(b0_anc["TR_Net$"], 2), "OOS_Net$": round(b0_anc["OOS_Net$"], 2)},
        {"Anchor": "M15 M1a T1_T2_T3 EOD RR2.0", "TR_Net$": round(float(a2["TR_Net$"]), 2), "OOS_Net$": round(float(a2["OOS_Net$"]), 2)},
        {"Anchor": "M15 M1a T1_T2_T3 UNL RR2.5", "TR_Net$": round(float(a3["TR_Net$"]), 2), "OOS_Net$": round(float(a3["OOS_Net$"]), 2)},
    ])

    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.9` `XAUUSD` Çıkış & Pozisyon Yönetimi Backtest Raporu (`V4 Flex + V8.8 M1a`)",
        "",
        "> **Sinyal Çekirdeği:** `M1a_MSS_CLOSE60` (`Close >= %60`), `%1.0` dinamik risk, gerçek tarihsel spread + broker kayması + `$7/lot` ECN komisyonu (`Raw$` ve `Net$` birlikte). BE ve Trail güncellemeleri bar kapanışında hesaplanır, bir sonraki bardan (`k+1`) itibaren uygulanır; aynı barda `SL` önceliklidir.",
        "",
        "## 1. Çapa Doğrulama Tablosu",
        df_to_md(anchor_df),
        "",
        "## 2. `ADOPT-CANDIDATE` Çıkış Modları (`BothPos == True`, `dTR >= 0`, `dOOS >= 0`, `dMaxDD <= +1.0pp`)",
        df_to_md(cands) if not cands.empty else "_Strict kuralı geçen aday yok._",
        "",
        "## 3. `PROP-SAFER` Çıkış Modları (`dMaxDD <= -1.0pp`, `dWDay <= 0`, `ALL_Net >= %90 * Baz`)",
        df_to_md(safer) if not safer.empty else "_PROP-SAFER kriterini geçen aday yok._",
        "",
        "## 4. Tüm Karar Tablosu (`Exit` vs `X0` / `U0`)",
        df_to_md(verdicts_df),
        "",
        "## 5. `XAUUSD M15` Detay Sonuçları (`M1a_MSS_CLOSE60`)",
        df_to_md(df_m15),
        "",
        "## 6. `XAUUSD M30` Detay Sonuçları (`M1a_MSS_CLOSE60`)",
        df_to_md(df_m30),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== ADOPT-CANDIDATES ===")
    print(cands.to_string(index=False) if not cands.empty else "None passed strict rule.")
    print("\n=== PROP-SAFER ===")
    print(safer.to_string(index=False) if not safer.empty else "None passed PROP-SAFER rule.")
    print("\n=== XAUUSD M15 T1_T2_T3 EXIT SUMMARY ===")
    cols = ["Family", "Exit", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "MaxDD%", "WDay%", "AvgHoldHr", "BE%", "BothPos"]
    print(df_m15[df_m15["Config"] == "T1_T2_T3"][cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
