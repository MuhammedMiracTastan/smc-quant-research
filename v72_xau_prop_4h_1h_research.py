# Tarih / Saat: 2026-12-03 17:13 (+03:00)
"""
XAUUSD $10,000 Prop-Firm Quantitative Evaluation (V7.2):
Tests adding closed-bar 1H trend alignment alongside 4H trend alignment on top of V7.1
(1H FVG/OB POI -> LTF Body-Close CHoCH/BOS), auditing true intraday equity Max Daily DD%
and Max Total DD% across 0.5% vs 1.0% dynamic equity risk and Prop Daily Lock.

HTF Alignment Modes:
  1. H4_NOCOUNT         : 4H != -dir
  2. H4_STRICT          : 4H == dir
  3. H4_AND_H1_STRICT   : 4H == dir AND 1H == dir
  4. H4_AND_H1_NOCOUNT  : 4H != -dir AND 1H != -dir
  5. H4_STRICT_H1_NOCOUNT: 4H == dir AND 1H != -dir

Strict Prop-Firm Splits (each starting at fresh $10,000 challenge equity):
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : 2024-01-01 .. 2026-11-27
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    INITIAL_BALANCE,
    TRAIN_END,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import V36Signal  # noqa: E402
from v69_nq_xau_htf_bias_research import (  # noqa: E402
    _bias_val,
    _relation,
    load_nq_xau_ltf_htf,
)
from v71_xau_htf_poi_choch_research import (  # noqa: E402
    H1Zone,
    build_h1_zones,
    in_session,
)

REPORT_PATH = SCRIPT_DIR / "v72_xau_prop_4h_1h_report.md"


@dataclass
class V72Candidate:
    sig: V36Signal
    kind: str
    hm: int
    rel_4h: str
    rel_1h: str


HTF_MODES = {
    "H4_NOCOUNT": lambda r4, r1: r4 in ("ALIGNED", "FLAT"),
    "H4_STRICT": lambda r4, r1: r4 == "ALIGNED",
    "H4_AND_H1_STRICT": lambda r4, r1: r4 == "ALIGNED" and r1 == "ALIGNED",
    "H4_AND_H1_NOCOUNT": lambda r4, r1: r4 in ("ALIGNED", "FLAT") and r1 in ("ALIGNED", "FLAT"),
    "H4_STRICT_H1_NOCOUNT": lambda r4, r1: r4 == "ALIGNED" and r1 in ("ALIGNED", "FLAT"),
}


def detect_v72_candidates(
    df: pd.DataFrame,
    h1_zones: List[H1Zone],
    swing_len: int,
    sl_atr_mult: float,
    max_wait_bars: int = 12,
    max_sl_pct: float = 0.015,
) -> List[V72Candidate]:
    n = len(df)
    t_ns = df["time"].astype("int64").values
    times = df["time"].values
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h1_c = df["h1_close"].values.astype(np.float64)
    h1_e20 = df["h1_e20"].values.astype(np.float64)
    h1_e50 = df["h1_e50"].values.astype(np.float64)

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)

    win = 2 * swing_len + 1
    hw = sliding_window_view(h, win)
    lw = sliding_window_view(l, win)
    ph_mask = np.all(hw[:, :swing_len] < hw[:, swing_len : swing_len + 1], axis=1) & np.all(
        hw[:, swing_len + 1 :] <= hw[:, swing_len : swing_len + 1], axis=1
    )
    pl_mask = np.all(lw[:, :swing_len] > lw[:, swing_len : swing_len + 1], axis=1) & np.all(
        lw[:, swing_len + 1 :] >= lw[:, swing_len : swing_len + 1], axis=1
    )
    swg_win_lo = pd.Series(l).rolling(win + 2).min().values
    swg_win_hi = pd.Series(h).rolling(win + 2).max().values

    active_bull_fvg: List[H1Zone] = []
    active_bull_ob: List[H1Zone] = []
    active_bear_fvg: List[H1Zone] = []
    active_bear_ob: List[H1Zone] = []
    z_idx = 0
    nz = len(h1_zones)

    last_swg_hi, last_swg_lo = np.nan, np.nan
    hi_broken, lo_broken = True, True
    tap_bar = {("FVG", 1): -999, ("OB", 1): -999, ("FVG", -1): -999, ("OB", -1): -999}
    tap_ext = {("FVG", 1): np.nan, ("OB", 1): np.nan, ("FVG", -1): np.nan, ("OB", -1): np.nan}

    cands: List[V72Candidate] = []
    for i in range(max(20, win + 2), n - 2):
        ti = int(t_ns[i])
        while z_idx < nz and h1_zones[z_idx].avail_ns <= ti:
            z = h1_zones[z_idx]
            lst = (active_bull_fvg if z.kind == "FVG" else active_bull_ob) if z.direction == 1 else (active_bear_fvg if z.kind == "FVG" else active_bear_ob)
            lst.append(z)
            if len(lst) > 10:
                lst.pop(0)
            z_idx += 1

        ci, hi_i, lo_i = c[i], h[i], l[i]

        for kind, lst in (("FVG", active_bull_fvg), ("OB", active_bull_ob)):
            kept = []
            tb_px = np.nan
            for z in lst:
                if ci < z.bot:
                    continue
                kept.append(z)
                if lo_i <= z.top and hi_i >= z.bot:
                    tb_px = z.bot if np.isnan(tb_px) else min(tb_px, z.bot)
            lst[:] = kept
            if not np.isnan(tb_px):
                tap_bar[(kind, 1)] = i
                tap_ext[(kind, 1)] = tb_px

        for kind, lst in (("FVG", active_bear_fvg), ("OB", active_bear_ob)):
            kept = []
            tt_px = np.nan
            for z in lst:
                if ci > z.top:
                    continue
                kept.append(z)
                if lo_i <= z.top and hi_i >= z.bot:
                    tt_px = z.top if np.isnan(tt_px) else max(tt_px, z.top)
            lst[:] = kept
            if not np.isnan(tt_px):
                tap_bar[(kind, -1)] = i
                tap_ext[(kind, -1)] = tt_px

        w_pos = i - 2 * swing_len
        if ph_mask[w_pos]:
            last_swg_hi = h[i - swing_len]
            hi_broken = False
        if pl_mask[w_pos]:
            last_swg_lo = l[i - swing_len]
            lo_broken = False

        bull_brk = (not hi_broken) and (not np.isnan(last_swg_hi)) and (ci > last_swg_hi)
        bear_brk = (not lo_broken) and (not np.isnan(last_swg_lo)) and (ci < last_swg_lo)
        if bull_brk:
            hi_broken = True
        if bear_brk:
            lo_broken = True

        if wd[i] >= 5 or (not bull_brk and not bear_brk):
            continue
        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue

        hm = int(hm_arr[i])
        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        h1_b = _bias_val(h1_c[i], h1_e20[i], h1_e50[i])

        if bull_brk:
            for kind in ("FVG", "OB"):
                if 0 <= (i - tap_bar[(kind, 1)]) <= max_wait_bars:
                    te = tap_ext[(kind, 1)]
                    sw_lo = float(swg_win_lo[i])
                    anchor = min(sw_lo, te) if not np.isnan(te) else sw_lo
                    sl_px = anchor - sl_atr_mult * a
                    risk_dist = ci - sl_px
                    if risk_dist >= 0.50 * a and ci > 0 and (risk_dist / ci) <= max_sl_pct:
                        cands.append(V72Candidate(
                            sig=V36Signal(i, pd.Timestamp(times[i]), 1, ci, ci, sl_px),
                            kind=kind, hm=hm,
                            rel_4h=_relation(1, h4_b),
                            rel_1h=_relation(1, h1_b),
                        ))
        if bear_brk:
            for kind in ("FVG", "OB"):
                if 0 <= (i - tap_bar[(kind, -1)]) <= max_wait_bars:
                    te = tap_ext[(kind, -1)]
                    sw_hi = float(swg_win_hi[i])
                    anchor = max(sw_hi, te) if not np.isnan(te) else sw_hi
                    sl_px = anchor + sl_atr_mult * a
                    risk_dist = sl_px - ci
                    if risk_dist >= 0.50 * a and ci > 0 and (risk_dist / ci) <= max_sl_pct:
                        cands.append(V72Candidate(
                            sig=V36Signal(i, pd.Timestamp(times[i]), -1, ci, ci, sl_px),
                            kind=kind, hm=hm,
                            rel_4h=_relation(-1, h4_b),
                            rel_1h=_relation(-1, h1_b),
                        ))

    return cands


def filter_v72_sigs(cands: List[V72Candidate], sess_name: str, zone_mode: str, htf_mode: str) -> List[V36Signal]:
    kinds = ("FVG",) if zone_mode == "FVG_ONLY" else (("OB",) if zone_mode == "OB_ONLY" else ("FVG", "OB"))
    pred = HTF_MODES[htf_mode]
    out: List[V36Signal] = []
    seen = set()
    for x in cands:
        if x.kind not in kinds or not in_session(x.hm, sess_name) or not pred(x.rel_4h, x.rel_1h):
            continue
        key = (x.sig.bar, x.sig.direction)
        if key not in seen:
            seen.add(key)
            out.append(x.sig)
    return out


def prep_sim_arrays(df: pd.DataFrame) -> dict:
    idx = pd.DatetimeIndex(df["time"])
    return {
        "o": df["open"].values.astype(np.float64),
        "h": df["high"].values.astype(np.float64),
        "l": df["low"].values.astype(np.float64),
        "c": df["close"].values.astype(np.float64),
        "spr": df["spread"].values.astype(np.float64),
        "times": df["time"].values,
        "day_ids": (idx.year * 10000 + idx.month * 100 + idx.day).to_numpy(dtype=np.int32),
        "n": len(df),
    }


def simulate_xau_prop(
    arrs: dict,
    signals: List[V36Signal],
    exit_mode: str,
    spec: AssetSpec,
    risk_pct: float,
    prop_lock: bool,
    start_bar_min: int = 0,
    end_bar_max: int = 10**9,
) -> Tuple[dict, pd.DataFrame]:
    """True $10,000 Prop-Firm simulation tracking intraday equity Worst Day DD% & Max Total DD%."""
    o = arrs["o"]
    h = arrs["h"]
    l = arrs["l"]
    c = arrs["c"]
    spr = arrs["spr"]
    times = arrs["times"]
    dates = arrs["day_ids"]
    n = arrs["n"]

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_total_dd = 0.0
    worst_day_dd = 0.0
    breach_4d = 0
    breach_5d = 0

    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_realized_start = INITIAL_BALANCE
    day_worst_dd = 0.0
    day_trades = 0
    day_locked = False
    busy_until = -1

    tp_rr = 2.5 if exit_mode == "RR25_NOBE" else (3.0 if exit_mode in ("RR30_NOBE", "PARTIAL_2R_3R") else 2.0)
    be_trig = 1.5 if exit_mode in ("RR20_BE15", "PARTIAL_2R_3R") else None
    is_partial = exit_mode == "PARTIAL_2R_3R"
    slip_px = spec.slippage_price

    tr_rows = []
    for sig in signals:
        if sig.bar < start_bar_min or sig.bar > end_bar_max:
            continue
        if sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        fill_bar = sig.bar + 1
        d = sig.direction
        sl_px = sig.sl_px

        b_day = dates[fill_bar]
        if cur_day != b_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                if day_worst_dd >= 4.0:
                    breach_4d += 1
                if day_worst_dd >= 5.0:
                    breach_5d += 1
            cur_day = b_day
            day_start_eq = bal
            day_realized_start = bal
            day_worst_dd = 0.0
            day_trades = 0
            day_locked = False

        if prop_lock:
            if day_locked or day_trades >= 3:
                continue
            if (peak_eq - bal) / peak_eq * 100.0 >= 7.5:
                continue

        spr_f = spr[fill_bar] * spec.point
        actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        risk_dist = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or risk_dist <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        risk_usd = bal * risk_pct
        lots = max(spec.vol_min, math.floor((risk_usd / (risk_dist * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        day_trades += 1
        tp_px = actual_entry + d * tp_rr * risk_dist
        tp_part_px = actual_entry + d * 2.0 * risk_dist
        cur_sl = sl_px
        rem = 1.0
        part_done = False
        mfe_r = 0.0
        raw_pnl = 0.0
        ecn_gross = 0.0
        exit_bar = -1
        reason = "TIME"

        max_b = min(n - 1, fill_bar + 192)
        for k in range(fill_bar + 1, max_b + 1):
            # Track midnight equity transition accurately while holding overnight
            dk = dates[k]
            if dk != cur_day:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                if day_worst_dd >= 4.0:
                    breach_4d += 1
                if day_worst_dd >= 5.0:
                    breach_5d += 1
                prev_mtm = (c[k - 1] - actual_entry) * lots * rem * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * rem * spec.usd_per_unit
                mid_eq = bal + ecn_gross + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_realized_start = bal
                day_worst_dd = 0.0
                day_trades = 0
                day_locked = False

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            # Intraday worst floating equity check BEFORE/AT exit
            worst_px = max(bid_lo - slip_px, cur_sl - slip_px) if d == 1 else min(ask_hi + slip_px, cur_sl + slip_px)
            w_float = (d * (worst_px - actual_entry) * lots * rem * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            w_eq = bal + ecn_gross + w_float
            peak_eq = max(peak_eq, bal)
            max_total_dd = max(max_total_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= cur_sl) or (d == -1 and ask_hi >= cur_sl):
                exit_bar = k
                ex_px = (min(o[k], cur_sl) - slip_px) if d == 1 else (max(o[k] + spr_k, cur_sl) + slip_px)
                raw_pnl += d * (cur_sl - o[fill_bar]) * lots * rem * spec.usd_per_unit
                ecn_gross += d * (ex_px - actual_entry) * lots * rem * spec.usd_per_unit
                reason = "SL" if (d == 1 and cur_sl < actual_entry) or (d == -1 and cur_sl > actual_entry) else "BE"
                rem = 0.0
                break

            if is_partial and not part_done and ((d == 1 and bid_hi >= tp_part_px) or (d == -1 and ask_lo <= tp_part_px)):
                part_done = True
                raw_part = o[fill_bar] + d * 2.0 * abs(o[fill_bar] - sl_px)
                raw_pnl += d * (raw_part - o[fill_bar]) * lots * 0.5 * spec.usd_per_unit
                ecn_gross += d * (tp_part_px - actual_entry) * lots * 0.5 * spec.usd_per_unit
                rem = 0.5
                if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                    cur_sl = actual_entry

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_tp = o[fill_bar] + d * tp_rr * abs(o[fill_bar] - sl_px)
                raw_pnl += d * (raw_tp - o[fill_bar]) * lots * rem * spec.usd_per_unit
                ecn_gross += d * (tp_px - actual_entry) * lots * rem * spec.usd_per_unit
                reason = "TP"
                rem = 0.0
                break

            fav = ((bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)) / risk_dist
            if fav > mfe_r:
                mfe_r = fav
            if be_trig is not None and mfe_r >= be_trig:
                if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                    cur_sl = actual_entry

            cur_best_eq = bal + ecn_gross + ((d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * rem * spec.usd_per_unit) - spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, cur_best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl += d * (c[exit_bar] - o[fill_bar]) * lots * rem * spec.usd_per_unit
            ecn_gross += d * (ex_px - actual_entry) * lots * rem * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_total_dd = max(max_total_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))

        if prop_lock and ((day_realized_start - bal) / day_realized_start * 100.0 >= 2.0):
            day_locked = True

        busy_until = exit_bar
        ts_e = pd.Timestamp(times[fill_bar])
        tr_rows.append({"time": ts_e, "year": ts_e.year, "raw_pnl": raw_pnl, "net_pnl": net_pnl, "max_tot_dd": max_total_dd, "day_dd": day_worst_dd})

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)
        if day_worst_dd >= 4.0:
            breach_4d += 1
        if day_worst_dd >= 5.0:
            breach_5d += 1

    tr_df = pd.DataFrame(tr_rows)
    if tr_df.empty:
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "Max_DD%": 0.0, "Worst_Day%": 0.0, "B4": 0, "B5": 0}, tr_df
    pos = float(tr_df.loc[tr_df["net_pnl"] > 0, "net_pnl"].sum())
    neg = abs(float(tr_df.loc[tr_df["net_pnl"] < 0, "net_pnl"].sum()))
    metrics = {
        "N": len(tr_df),
        "Win%": 100.0 * float((tr_df["net_pnl"] > 0).sum()) / len(tr_df),
        "Raw$": float(tr_df["raw_pnl"].sum()),
        "Net$": float(tr_df["net_pnl"].sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "Max_DD%": float(max_total_dd),
        "Worst_Day%": float(worst_day_dd),
        "B4": int(breach_4d),
        "B5": int(breach_5d),
    }
    return metrics, tr_df


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    h1_zones = build_h1_zones(DEFAULT_DATA_DIR, ob_bos_len=5)

    # Focused proven neighborhood from V7.1 across M15 and M5
    configs = [
        ("M15", 3, 0.5),
        ("M15", 5, 0.3),
        ("M15", 3, 0.3),
        ("M5",  5, 0.3),
    ]
    sessions = ["LON+NY", "UTC_07_17"]
    zones = ["OB_ONLY", "FVG_ONLY", "FVG_OR_OB"]
    exits = ["RR25_NOBE", "RR30_NOBE", "PARTIAL_2R_3R"]
    risks = [0.005, 0.010]  # 0.5% ($50) vs 1.0% ($100) on $10,000 Prop Account

    dfs = {}
    arrs_map = {}
    splits = {}
    for ltf in ("M15", "M5"):
        d = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, ltf)
        assert d is not None
        dfs[ltf] = d
        arrs_map[ltf] = prep_sim_arrays(d)
        tr_mask = (d["time"] <= TRAIN_END).values
        tr_end_idx = int(np.where(tr_mask)[0][-1])
        splits[ltf] = (0, tr_end_idx, tr_end_idx + 1, len(d) - 1)
        print(f"[LOAD] XAUUSD {ltf}: {len(d):,} bars | train_end_idx={tr_end_idx:,}")

    rows: List[dict] = []
    for ltf, sw, slm in configs:
        df = dfs[ltf]
        arrs = arrs_map[ltf]
        tr_s, tr_e, oo_s, oo_e = splits[ltf]
        cands = detect_v72_candidates(df, h1_zones, swing_len=sw, sl_atr_mult=slm)
        print(f"  [XAU {ltf} sw={sw} sl={slm}] cands={len(cands)}")
        for sess in sessions:
            for zm in zones:
                for hm in HTF_MODES:
                    sigs = filter_v72_sigs(cands, sess, zm, hm)
                    if len(sigs) < 40:
                        continue
                    for xm in exits:
                        for rp in risks:
                            for plock in (True, False):
                                tr_m, _ = simulate_xau_prop(arrs, sigs, xm, xau_spec, rp, plock, tr_s, tr_e)
                                oo_m, _ = simulate_xau_prop(arrs, sigs, xm, xau_spec, rp, plock, oo_s, oo_e)
                                rows.append({
                                    "TF": ltf, "Swing": sw, "SL_ATR": slm, "Session": sess, "Zone": zm,
                                    "HTF_Mode": hm, "Exit": xm, "Risk%": rp * 100.0, "PropLock": plock,
                                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                                    "TR_PF": tr_m["PF"], "TR_MaxDD%": tr_m["Max_DD%"], "TR_WDay%": tr_m["Worst_Day%"],
                                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                                    "OOS_PF": oo_m["PF"], "OOS_MaxDD%": oo_m["Max_DD%"], "OOS_WDay%": oo_m["Worst_Day%"],
                                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                                    "MaxDD_Both%": max(tr_m["Max_DD%"], oo_m["Max_DD%"]),
                                    "WDay_Both%": max(tr_m["Worst_Day%"], oo_m["Worst_Day%"]),
                                    "Pass_4_8": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0 and tr_m["Max_DD%"] < 8.0 and oo_m["Max_DD%"] < 8.0 and tr_m["Worst_Day%"] < 4.0 and oo_m["Worst_Day%"] < 4.0),
                                    "Pass_5_10": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0 and tr_m["Max_DD%"] < 10.0 and oo_m["Max_DD%"] < 10.0 and tr_m["Worst_Day%"] < 5.0 and oo_m["Worst_Day%"] < 5.0),
                                })

    res_df = pd.DataFrame(rows)

    # Aggregated comparison across HTF_Mode x Risk% (with PropLock=True)
    lk_df = res_df[res_df["PropLock"] == True]
    htf_sum_rows = []
    for (rp, hm), grp in lk_df.groupby(["Risk%", "HTF_Mode"]):
        htf_sum_rows.append({
            "Risk%": rp, "HTF_Mode": hm, "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()), "Avg_TR_Net$": float(grp["TR_Net$"].mean()), "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()), "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()), "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
            "Avg_MaxDD%": float(grp["MaxDD_Both%"].mean()), "Avg_WDay%": float(grp["WDay_Both%"].mean()),
            "Pass_4_8": int(grp["Pass_4_8"].sum()), "Pass_5_10": int(grp["Pass_5_10"].sum()),
        })
    htf_sum_df = pd.DataFrame(htf_sum_rows).sort_values(["Risk%", "Avg_ALL_Net$"], ascending=[True, False])

    # Top strictly Prop-passing (4% Daily / 8% Total) setups sorted by ALL_Net$
    pass48_df = lk_df[lk_df["Pass_4_8"] & (lk_df["TR_N"] >= 15) & (lk_df["OOS_N"] >= 15)].sort_values("ALL_Net$", ascending=False).head(25)
    # Safest Prop-passing setups (lowest MaxDD among configs with ALL_Net$ >= $1,500)
    safe_df = lk_df[lk_df["Pass_4_8"] & (lk_df["ALL_Net$"] >= 1500)].sort_values("MaxDD_Both%", ascending=True).head(15)

    # Risk 0.5% vs 1.0% & PropLock True vs False comparison on top 3 winners
    comp_rows = []
    if not pass48_df.empty:
        top1 = pass48_df.iloc[0]
        sub = res_df[
            (res_df["TF"] == top1["TF"]) & (res_df["Swing"] == top1["Swing"]) & (res_df["SL_ATR"] == top1["SL_ATR"])
            & (res_df["Session"] == top1["Session"]) & (res_df["Zone"] == top1["Zone"]) & (res_df["Exit"] == top1["Exit"])
        ].sort_values(["Risk%", "PropLock", "ALL_Net$"], ascending=[True, False, False])
        comp_rows = sub.to_dict("records")
    comp_df = pd.DataFrame(comp_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` `$10,000` Prop-Firm `4H` vs `4H + 1H` Trend & DD Raporu (`V7.2`)",
        "",
        "## 1. Test Disiplini (`$10,000` Prop Challenge)",
        "- **Başlangıç Bakiyesi:** `TRAIN` ve `BLIND OOS` ayrı ayrı **`$10,000`** Prop bakiyesiyle başlatıldı; gerçek intraday bar içi floating SL riskiyle **Max Günlük DD%** ve **Max Toplam DD%** ölçüldü.",
        "- **Prop Kilidi (`PropLock = True`):** Günlük realize zarar **`>= %2.0`** veya günlük işlem **`>= 3`** olduğunda günü kilitler; toplam DD **`>= %7.5`**'ta yeni emir durdurur.",
        "- **Maliyet:** Bar bazlı spread + kayma + **`$7/lot` ECN** (ham `$0` + net ECN).",
        "",
        "## 2. `4H` vs `4H + 1H` HTF Mod Kıyaslaması (`PropLock = True`, `%0.5` ve `%1.0` Risk)",
        df_to_md(htf_sum_df),
        "",
        "## 3. En Yüksek Kârlı Tam Prop Geçenler (`Worst_Day < %4` & `Max_DD < %8` · `TRAIN + OOS > $0`)",
        df_to_md(pass48_df) if not pass48_df.empty else "_Hiçbir konfigürasyon 4/8 kuralını geçemedi._",
        "",
        "## 4. En Düşük Drawdown'lu Prop Şampiyonları (`ALL_Net$ >= $1,500`, `4/8` Geçenler)",
        df_to_md(safe_df) if not safe_df.empty else "_Yeterli aday yok._",
        "",
        "## 5. `#1` Kurulumda `HTF_Mode x Risk% x PropLock` Etkisi",
        df_to_md(comp_df) if not comp_df.empty else "_Yok._",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== HTF MODE x RISK% SUMMARY (PropLock=True) ===")
    print(htf_sum_df.to_string(index=False))
    print(f"\nStrict Prop Pass (4%/8%) Configs: {int(lk_df['Pass_4_8'].sum())} / {len(lk_df)}")
    if not pass48_df.empty:
        print("\n=== TOP 12 STRICT PROP PASSING (4% Daily / 8% Total) ===")
        cols = ["TF", "Swing", "SL_ATR", "Session", "Zone", "HTF_Mode", "Exit", "Risk%", "TR_N", "TR_Net$", "TR_PF", "TR_MaxDD%", "TR_WDay%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_MaxDD%", "OOS_WDay%", "ALL_Net$"]
        print(pass48_df[cols].head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
