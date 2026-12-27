# Tarih / Saat: 2026-12-11 18:08 (+03:00)
"""
V9.2 XAUUSD Smart Structural TP / Tight SL Anchor / EMA-Fib Range Backtest (M15 & M30)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Evaluates 12 variants across T1_T2, T1_T2_T3, T1_T2_T3_T4 and EOD_ONLY RR2.0 / UNLIMITED RR2.5:
  - B0_BASE_M1a      : Baseline M1a_MSS_CLOSE60
  - S1_TIGHT_SL_6B   : Tight SL using min(swp_anchor, 6-bar ext) + original atr pad
  - S2_SWEEP_BAR_SL  : Tight SL using exact [swp_bar..sig_bar] extremum + original atr pad
  - T1_CAP_PDHL      : Cap TP at opposing PDH/PDL when 1.2R <= dist < nominal TP
  - T2_CAP_PDHL_ROOM : T1_CAP_PDHL + skip entries with opposing PDH/PDL strictly < 1.2R ahead
  - T3_CAP_FIB_SWG30 : Cap TP at opposing 30-bar Swing / 1.272 Fib extension when >= 1.2R
  - T4_CAP_ATR45     : Cap TP distance at 4.5 * ATR14 when >= 1.2R
  - T5_EMA_CHOP_15R  : Use 1.5R TP during EMA20/EMA50 compression chop (|EMA20-EMA50| <= 0.40*ATR)
  - T6_EMA_CHOP_SKIP : Skip entries during EMA20/EMA50 compression chop
  - C1_S2_PDHL       : S2_SWEEP_BAR_SL + T1_CAP_PDHL
  - C2_S2_FIB30      : S2_SWEEP_BAR_SL + T3_CAP_FIB_SWG30
  - C3_S2_ATR45      : S2_SWEEP_BAR_SL + T4_CAP_ATR45
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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
from v84_xau_tier_tf_matrix import FlexTierEvent, detect_v4flex_events, load_xau_all_tfs  # noqa: E402
from v87_dxy_xau_correlation_research import load_dxy_proxy_features  # noqa: E402
from v88_xau_antimanip_research import build_antimanip_signals, load_xau_h1_bias  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v92_xau_smart_tp_sl_report.md"
TIER_CFGS = ["T1_T2", "T1_T2_T3", "T1_T2_T3_T4"]

VARIANTS = [
    ("B0_BASE_M1a", "BASE", "NONE"),
    ("S1_TIGHT_SL_6B", "S1", "NONE"),
    ("S2_SWEEP_BAR_SL", "S2", "NONE"),
    ("T1_CAP_PDHL", "BASE", "PDHL"),
    ("T2_CAP_PDHL_ROOM", "BASE", "PDHL_ROOM"),
    ("T3_CAP_FIB_SWG30", "BASE", "FIB30"),
    ("T4_CAP_ATR45", "BASE", "ATR45"),
    ("T5_EMA_CHOP_15R", "BASE", "EMA_CHOP_15R"),
    ("T6_EMA_CHOP_SKIP", "BASE", "EMA_CHOP_SKIP"),
    ("C1_S2_PDHL", "S2", "PDHL"),
    ("C2_S2_FIB30", "S2", "FIB30"),
    ("C3_S2_ATR45", "S2", "ATR45"),
]


def rebuild_tight_sl_events(
    events: List[FlexTierEvent],
    arrs: dict,
    mode: str,
    max_sl_pct: float = 0.015,
) -> List[FlexTierEvent]:
    """Rebuilds FlexTierEvent copies with tighter structural SL anchors (strictly causal)."""
    if mode == "BASE":
        return events

    h, l = arrs["h"], arrs["l"]
    out: List[FlexTierEvent] = []
    for ev in events:
        i = ev.bar
        d = ev.direction
        pad = max(0.0, d * (ev.raw_sl - ev.sl_px))
        if mode == "S1":
            w0 = max(0, i - 5)
            if d == 1:
                w_ext = float(np.min(l[w0 : i + 1]))
                new_raw = min(ev.swp_anchor, w_ext) if not math.isnan(ev.swp_anchor) else w_ext
                new_sl = new_raw - pad
            else:
                w_ext = float(np.max(h[w0 : i + 1]))
                new_raw = max(ev.swp_anchor, w_ext) if not math.isnan(ev.swp_anchor) else w_ext
                new_sl = new_raw + pad
        elif mode == "S2":
            s0 = max(0, min(ev.swp_bar, i))
            if d == 1:
                new_raw = float(np.min(l[s0 : i + 1]))
                new_sl = new_raw - pad
            else:
                new_raw = float(np.max(h[s0 : i + 1]))
                new_sl = new_raw + pad
        else:
            raise ValueError(mode)

        if d == 1 and new_sl >= ev.entry_close:
            continue
        if d == -1 and new_sl <= ev.entry_close:
            continue
        if abs(ev.entry_close - new_sl) / max(ev.entry_close, 1e-9) > max_sl_pct:
            continue

        ref_ent = ev.entry_edge if (ev.entry_edge is not None and not math.isnan(ev.entry_edge)) else ev.entry_close
        old_rd = abs(ref_ent - ev.sl_px)
        new_rd = abs(ref_ent - new_sl)
        if new_rd <= 1e-9:
            continue
        new_ind = ev.ind_dist_r * (old_rd / new_rd) if old_rd > 1e-9 else ev.ind_dist_r
        out.append(replace(ev, raw_sl=new_raw, sl_px=new_sl, ind_dist_r=new_ind))
    return out


def apply_tp_sl_policy(
    sigs: List[SimSignal],
    policy: str,
    feats: dict,
) -> Tuple[List[SimSignal], List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """Filters signals and attaches causal per-signal (tp_cap_px, tp_cap_dist, tp_rr_ov)."""
    pdh = feats["pdh"]
    pdl = feats["pdl"]
    atr = feats["atr"]
    swg_hi30 = feats["swg_hi30"]
    swg_lo30 = feats["swg_lo30"]
    chop = feats["chop"]

    kept: List[SimSignal] = []
    cap_px_list: List[Optional[float]] = []
    cap_dist_list: List[Optional[float]] = []
    rr_ov_list: List[Optional[float]] = []

    for sig in sigs:
        b = sig.bar
        d = sig.direction
        rd_req = abs(sig.entry_req - sig.sl_px)

        if policy == "NONE":
            kept.append(sig)
            cap_px_list.append(None)
            cap_dist_list.append(None)
            rr_ov_list.append(None)
        elif policy in ("PDHL", "PDHL_ROOM"):
            opp = float(pdh[b]) if d == 1 else float(pdl[b])
            room_dist = d * (opp - sig.entry_req) if not math.isnan(opp) else math.nan
            if policy == "PDHL_ROOM" and not math.isnan(room_dist) and 0.0 < room_dist < 1.2 * rd_req:
                continue
            kept.append(sig)
            cap_px_list.append(opp if not math.isnan(opp) else None)
            cap_dist_list.append(None)
            rr_ov_list.append(None)
        elif policy == "FIB30":
            hi30 = float(swg_hi30[b])
            lo30 = float(swg_lo30[b])
            rng30 = hi30 - lo30
            if math.isnan(hi30) or math.isnan(lo30) or rng30 <= 0.0:
                target = None
            else:
                opp_swg = hi30 if d == 1 else lo30
                fib127 = (lo30 + 1.272 * rng30) if d == 1 else (hi30 - 1.272 * rng30)
                if d * (opp_swg - sig.entry_req) >= 1.2 * rd_req:
                    target = opp_swg
                elif d * (fib127 - sig.entry_req) >= 1.2 * rd_req:
                    target = fib127
                else:
                    target = None
            kept.append(sig)
            cap_px_list.append(target)
            cap_dist_list.append(None)
            rr_ov_list.append(None)
        elif policy == "ATR45":
            a = float(atr[b])
            kept.append(sig)
            cap_px_list.append(None)
            cap_dist_list.append(4.5 * a if (not math.isnan(a) and a > 0.0) else None)
            rr_ov_list.append(None)
        elif policy == "EMA_CHOP_15R":
            is_c = bool(chop[b])
            kept.append(sig)
            cap_px_list.append(None)
            cap_dist_list.append(None)
            rr_ov_list.append(1.5 if is_c else None)
        elif policy == "EMA_CHOP_SKIP":
            if bool(chop[b]):
                continue
            kept.append(sig)
            cap_px_list.append(None)
            cap_dist_list.append(None)
            rr_ov_list.append(None)
        else:
            raise ValueError(policy)

    return kept, cap_px_list, cap_dist_list, rr_ov_list


def sim_xau_custom_tp(
    arrs: dict,
    hm_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    cap_px_list: List[Optional[float]],
    cap_dist_list: List[Optional[float]],
    rr_ov_list: List[Optional[float]],
    tp_rr: float,
    cap_mode: str,
    spec: AssetSpec,
    risk_pct: float,
    start_bar: int,
    end_bar: int,
) -> dict:
    """Exact sim_eod_xau parity simulator with optional per-signal TP cap / RR override."""
    o = arrs["o"]
    h = arrs["h"]
    l = arrs["l"]
    c = arrs["c"]
    spr = arrs["spr"]
    dates = arrs["day_ids"]
    n = arrs["n"]

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    worst_day_dd = 0.0
    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_worst_dd = 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    use_eod = cap_mode != "UNLIMITED"
    max_bars_cap = 192
    eod_hm = 22 * 60 + 30

    raw_list: List[float] = []
    net_list: List[float] = []
    sl_pcts: List[float] = []
    tp_pcts: List[float] = []

    for sig, cap_px, cap_dist, rr_ov in zip(signals, cap_px_list, cap_dist_list, rr_ov_list):
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d = sig.direction
        sl_px = sig.sl_px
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

        eff_rr = rr_ov if rr_ov is not None else tp_rr
        nom_dist = eff_rr * rd
        tp_px = actual_entry + d * nom_dist
        raw_tp = raw_entry + d * eff_rr * raw_rd

        if cap_dist is not None and 1.2 * rd <= cap_dist < nom_dist:
            tp_px = actual_entry + d * cap_dist
            raw_tp = raw_entry + d * min(eff_rr * raw_rd, cap_dist)
        elif cap_px is not None:
            px_dist = d * (cap_px - actual_entry)
            if 1.2 * rd <= px_dist < nom_dist:
                tp_px = cap_px
                raw_cap_d = d * (cap_px - raw_entry)
                raw_tp = raw_entry + d * min(eff_rr * raw_rd, max(1.2 * raw_rd, raw_cap_d))

        sl_pcts.append(rd / max(actual_entry, 1e-9) * 100.0)
        tp_pcts.append(abs(tp_px - actual_entry) / max(actual_entry, 1e-9) * 100.0)

        raw_pnl = 0.0
        ecn_gross = 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (
                    (c[k - 1] - actual_entry) * lots * spec.usd_per_unit
                    if d == 1
                    else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                )
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_px - slip_px) if d == 1 else min(ask_hi + slip_px, sl_px + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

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
            "MaxDD%": 0.0, "WDay%": 0.0, "AvgSL%": 0.0, "AvgTP%": 0.0,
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
        "AvgSL%": float(np.mean(sl_pcts)),
        "AvgTP%": float(np.mean(tp_pcts)),
    }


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

    c_ser = pd.Series(m["close"].values.astype(np.float64))
    ema20 = c_ser.ewm(span=20, adjust=False).mean().values
    ema50 = c_ser.ewm(span=50, adjust=False).mean().values
    swg_hi30 = pd.Series(m["high"].values.astype(np.float64)).rolling(30).max().values
    swg_lo30 = pd.Series(m["low"].values.astype(np.float64)).rolling(30).min().values
    chop = np.where(atr_arr > 0, np.abs(ema20 - ema50) <= 0.40 * atr_arr, False)

    feats = {
        "pdh": m["pdh"].values.astype(np.float64),
        "pdl": m["pdl"].values.astype(np.float64),
        "atr": atr_arr,
        "swg_hi30": swg_hi30,
        "swg_lo30": swg_lo30,
        "chop": chop,
    }

    base_events = detect_v4flex_events(m, MT5_PROFILE)
    ev_sets = {
        "BASE": base_events,
        "S1": rebuild_tight_sl_events(base_events, arrs, "S1"),
        "S2": rebuild_tight_sl_events(base_events, arrs, "S2"),
    }

    rows = []
    for tier_cfg in TIER_CFGS:
        sig_cache: Dict[str, List[SimSignal]] = {
            k: build_antimanip_signals(evs, arrs, atr_arr, h1_arr, dxy_arr, tier_cfg, "M1a_MSS_CLOSE60")
            for k, evs in ev_sets.items()
        }
        for v_name, sl_src, policy in VARIANTS:
            sigs, cap_pxs, cap_dists, rr_ovs = apply_tp_sl_policy(sig_cache[sl_src], policy, feats)
            for cap_mode, tp_rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
                tr_m = sim_xau_custom_tp(
                    arrs, hm, bar_mins, sigs, cap_pxs, cap_dists, rr_ovs, tp_rr, cap_mode, spec, 0.010, 0, tr_end
                )
                oo_m = sim_xau_custom_tp(
                    arrs, hm, bar_mins, sigs, cap_pxs, cap_dists, rr_ovs, tp_rr, cap_mode, spec, 0.010, tr_end + 1, max_idx
                )
                avg_sl_all = (
                    (tr_m["AvgSL%"] * tr_m["N"] + oo_m["AvgSL%"] * oo_m["N"]) / max(tr_m["N"] + oo_m["N"], 1)
                )
                avg_tp_all = (
                    (tr_m["AvgTP%"] * tr_m["N"] + oo_m["AvgTP%"] * oo_m["N"]) / max(tr_m["N"] + oo_m["N"], 1)
                )
                rows.append({
                    "TF": tf_name,
                    "Tier": tier_cfg,
                    "Mode": f"{cap_mode}_RR{int(tp_rr * 10)}",
                    "Variant": v_name,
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
                    "WDay%": max(tr_m["WDay%"], oo_m["WDay%"]),
                    "AvgSL%": avg_sl_all,
                    "AvgTP%": avg_tp_all,
                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                })

    return pd.DataFrame(rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_feat = load_xau_h1_bias(DEFAULT_DATA_DIR)
    dxy_h4_feat, _, _ = load_dxy_proxy_features(DEFAULT_DATA_DIR)

    df_m15 = eval_tf("M15", 15, xau_tfs["M15"], h1_feat, dxy_h4_feat, xau_spec)
    df_m30 = eval_tf("M30", 30, xau_tfs["M30"], h1_feat, dxy_h4_feat, xau_spec)

    chk_eod = df_m15[(df_m15["Tier"] == "T1_T2_T3") & (df_m15["Mode"] == "EOD_ONLY_RR20") & (df_m15["Variant"] == "B0_BASE_M1a")].iloc[0]
    chk_unl = df_m15[(df_m15["Tier"] == "T1_T2_T3") & (df_m15["Mode"] == "UNLIMITED_RR25") & (df_m15["Variant"] == "B0_BASE_M1a")].iloc[0]

    assert abs(chk_eod["TR_Net$"] - 3222.23) <= 0.10 and abs(chk_eod["OOS_Net$"] - 1318.21) <= 0.10, (
        f"EOD Anchor mismatch: TR={chk_eod['TR_Net$']:.2f}, OOS={chk_eod['OOS_Net$']:.2f}"
    )
    assert abs(chk_unl["TR_Net$"] - 5203.05) <= 0.10 and abs(chk_unl["OOS_Net$"] - 2803.02) <= 0.10, (
        f"UNL Anchor mismatch: TR={chk_unl['TR_Net$']:.2f}, OOS={chk_unl['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] EOD: TR={chk_eod['TR_Net$']:.2f}, OOS={chk_eod['OOS_Net$']:.2f} | UNL: TR={chk_unl['TR_Net$']:.2f}, OOS={chk_unl['OOS_Net$']:.2f}")

    all_df = pd.concat([df_m15, df_m30], ignore_index=True)

    verdicts = []
    for (tf, tier, mode), grp in all_df.groupby(["TF", "Tier", "Mode"]):
        b = grp[grp["Variant"] == "B0_BASE_M1a"].iloc[0]
        for _, r in grp[grp["Variant"] != "B0_BASE_M1a"].iterrows():
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = r["MaxDD%"] - b["MaxDD%"]
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            prop_safer = bool(r["BothPos"] and d_dd <= -1.0 and r["ALL_Net$"] >= 0.90 * b["ALL_Net$"])
            verdict = "ADOPT-CANDIDATE" if adopt else ("PROP-SAFER" if prop_safer else "REJECT")
            verdicts.append({
                "TF": tf,
                "Tier": tier,
                "Mode": mode,
                "Variant": r["Variant"],
                "Base_ALL$": b["ALL_Net$"],
                "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr,
                "dOOS_Net$": d_oo,
                "dALL_Net$": d_all,
                "BaseDD%": b["MaxDD%"],
                "NewDD%": r["MaxDD%"],
                "dMaxDD%": d_dd,
                "BaseSL%": b["AvgSL%"],
                "NewSL%": r["AvgSL%"],
                "NewTP%": r["AvgTP%"],
                "BothPos": bool(r["BothPos"]),
                "Verdict": verdict,
            })

    vdf = pd.DataFrame(verdicts)
    adopt_df = vdf[vdf["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)
    safer_df = vdf[vdf["Verdict"] == "PROP-SAFER"].sort_values("dMaxDD%")

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V9.2` `XAUUSD` Akıllı Yapısal `TP` / Dar `SL` Anchor / `EMA–Fib` Range Backtest Raporu (`M15` & `M30`)",
        "",
        "> **Kapsam:** `XAUUSD` `M15` & `M30` · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `%1.0` dinamik risk · `Raw$` (`$0`) ve `$7/lot` ECN `Net$` (gerçek tarihsel spread + kayma) birlikte raporlanır.",
        f"> **Doğrulanan Anchorlar:** `M15 T1_T2_T3 EOD RR2.0` -> `TR ${chk_eod['TR_Net$']:.2f} / OOS ${chk_eod['OOS_Net$']:.2f}` · `UNL RR2.5` -> `TR ${chk_unl['TR_Net$']:.2f} / OOS ${chk_unl['OOS_Net$']:.2f}`",
        "",
        "## 1. `ADOPT-CANDIDATE` (`BothPos` + `dTR >= 0` + `dOOS >= 0` + `dMaxDD <= +1.0%`)",
        df_to_md(adopt_df) if not adopt_df.empty else "_Strict ADOPT-CANDIDATE kriterini geçen varyant yok._",
        "",
        "## 2. `PROP-SAFER` (`BothPos` + `dMaxDD <= -1.0%` + `New_ALL >= 0.90 * Base_ALL`)",
        df_to_md(safer_df) if not safer_df.empty else "_PROP-SAFER kriterini geçen varyant yok._",
        "",
        "## 3. Tüm Karşılaştırma Tablosu (`vs B0_BASE_M1a`)",
        df_to_md(vdf),
        "",
        "## 4. `XAUUSD M15` Detay Sonuçları (`Raw$` + `$7/lot ECN Net$` + `AvgSL%/TP%`)",
        df_to_md(df_m15),
        "",
        "## 5. `XAUUSD M30` Detay Sonuçları (`Raw$` + `$7/lot ECN Net$` + `AvgSL%/TP%`)",
        df_to_md(df_m30),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== ADOPT-CANDIDATES ===")
    print(adopt_df.to_string(index=False) if not adopt_df.empty else "NONE")
    print("\n=== PROP-SAFER ===")
    print(safer_df.to_string(index=False) if not safer_df.empty else "NONE")
    print("\n=== M15 T1_T2_T3 EOD_ONLY_RR20 SUMMARY ===")
    sub15 = df_m15[(df_m15["Tier"] == "T1_T2_T3") & (df_m15["Mode"] == "EOD_ONLY_RR20")]
    cols = ["Variant", "TR_N", "TR_Win%", "TR_Raw$", "TR_Net$", "OOS_N", "OOS_Win%", "OOS_Raw$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgSL%", "AvgTP%", "BothPos"]
    print(sub15[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
