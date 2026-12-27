# Tarih / Saat: 2026-12-04 16:25 (+03:00)
"""
XAUUSD Priority-Ordered Confirmation Peel Backtest (V7.3 — Zero SMT):
Evaluates peeling one confirmation at a time in priority order on XAUUSD (M15 & M5,
2021-2026, $10,000 per split, PropLock=False, $0 Raw + $7/lot ECN + spread + slippage):

Tiers (Zero SMT):
  T1_FULL_OB       : Sweep + MSS + 4H Strict + LON+NY + FVG + IndGuard 1.5R + LTF Demand/Supply OB
  T2_STD_NO_OB     : Sweep + MSS + 4H Strict + LON+NY + FVG + IndGuard 1.5R (OB peeled)
  T3_FLEX_NO_FVG   : Sweep + MSS + 4H Strict + LON+NY + IndGuard 1.5R (OB + FVG peeled -> wait 2 bars, else Close)
  T3_ONLY_CLOSE    : Marginal Close-only trades added when FVG is absent after 2-bar wait
  T4_NOCOUNT_IND   : Sweep + MSS + 4H No-Counter (Flat OK) + LON+NY + FVG/Close + IndGuard 1.5R
  T5_NO_IND_GUARD  : Sweep + MSS + 4H Strict + LON+NY + FVG (IndGuard peeled)
  T6_NOCOUNT_NO_IND: Sweep + MSS + 4H No-Counter + LON+NY + FVG (4H Strict & IndGuard peeled)
  T7_NO_SESS_24_5  : Sweep + MSS + 4H No-Counter + 24/5 (Session peeled)
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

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
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v73_xau_tiered_confirm_report.md"


@dataclass
class TierEvent:
    bar: int
    direction: int
    swp_bar: int
    rel_4h: str
    in_sess: bool
    has_fvg: bool
    has_ob: bool
    ind_dist_r: float
    bars_since_mss: int
    entry_edge: Optional[float]
    entry_close: float
    sl_px: float


@dataclass
class SimSignal:
    bar: int
    direction: int
    entry_req: float
    is_limit: bool
    sl_px: float


def detect_xau_all_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    valid_bars: int = 12,
    mss_len: int = 6,
    ds_bos_len: int = 6,
    max_sl_pct: float = 0.015,
) -> List[TierEvent]:
    """Emits non-lookahead bar-close events with full confirmation flags (NO SMT)."""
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
    ds_hi = pd.Series(h).shift(1).rolling(ds_bos_len).max().values
    ds_lo = pd.Series(l).shift(1).rolling(ds_bos_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    dates = dt_idx.date

    cur_date = None
    day_hi, day_lo = np.nan, np.nan
    acc_ah, acc_al = np.nan, np.nan
    asia_h, asia_l = np.nan, np.nan
    acc_lh, acc_ll = np.nan, np.nan
    lon_h, lon_l = np.nan, np.nan

    # Active LTF Demand/Supply OBs (matching Pine V4 Flex)
    bull_obs: List[Tuple[float, float]] = []
    bear_obs: List[Tuple[float, float]] = []
    ds_bull_tap = -999
    ds_bear_tap = -999

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = np.nan, np.nan
    bull_fvg_top, bear_fvg_bot = np.nan, np.nan

    events: List[TierEvent] = []

    for i in range(max(20, valid_bars + 2), n - 2):
        d = dates[i]
        hm = int(hm_arr[i])
        if d != cur_date:
            cur_date = d
            day_hi, day_lo = h[i], l[i]
            acc_ah, acc_al = np.nan, np.nan
            asia_h, asia_l = np.nan, np.nan
            acc_lh, acc_ll = np.nan, np.nan
            lon_h, lon_l = np.nan, np.nan
        else:
            day_hi = max(day_hi, h[i])
            day_lo = min(day_lo, l[i])

        if hm >= prof.asia_range[1] and not np.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm >= prof.lon_range[1] and not np.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll

        if prof.asia_range[0] <= hm < prof.asia_range[1]:
            acc_ah = h[i] if np.isnan(acc_ah) else max(acc_ah, h[i])
            acc_al = l[i] if np.isnan(acc_al) else min(acc_al, l[i])
        elif prof.lon_range[0] <= hm < prof.lon_range[1]:
            acc_lh = h[i] if np.isnan(acc_lh) else max(acc_lh, h[i])
            acc_ll = l[i] if np.isnan(acc_ll) else min(acc_ll, l[i])

        if wd[i] >= 5:
            continue

        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue

        # 1. Demand/Supply OB creation + invalidation + tap
        if c[i] > ds_hi[i] and (c[i] - o[i]) >= a * 0.50:
            for k_b in (1, 2):
                if c[i - k_b] < o[i - k_b]:
                    bull_obs.append((float(h[i - k_b]), float(l[i - k_b])))
                    if len(bull_obs) > 4:
                        bull_obs.pop(0)
                    break
        if c[i] < ds_lo[i] and (o[i] - c[i]) >= a * 0.50:
            for k_b in (1, 2):
                if c[i - k_b] > o[i - k_b]:
                    bear_obs.append((float(h[i - k_b]), float(l[i - k_b])))
                    if len(bear_obs) > 4:
                        bear_obs.pop(0)
                    break

        kept_b = []
        for zt, zb in bull_obs:
            if c[i] < zb:
                continue
            kept_b.append((zt, zb))
            if l[i] <= zt and h[i] >= zb:
                ds_bull_tap = i
        bull_obs = kept_b

        kept_s = []
        for zt, zb in bear_obs:
            if c[i] > zt:
                continue
            kept_s.append((zt, zb))
            if l[i] <= zt and h[i] >= zb:
                ds_bear_tap = i
        bear_obs = kept_s

        # 2. LQ Sweep + MSS + FVG
        lo_lvs = [lv for lv in (asia_l, lon_l, pdl[i]) if not np.isnan(lv)]
        hi_lvs = [lv for lv in (asia_h, lon_h, pdh[i]) if not np.isnan(lv)]

        if c[i] > o[i] and (c[i] - o[i]) >= a * 0.25 and any(l[i] < lv and c[i] > lv for lv in lo_lvs):
            bull_swp_bar = i
            bull_swp_low = l[i]
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = np.nan

        if c[i] < o[i] and (o[i] - c[i]) >= a * 0.25 and any(h[i] > lv and c[i] < lv for lv in hi_lvs):
            bear_swp_bar = i
            bear_swp_high = h[i]
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = np.nan

        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar < bull_swp_bar:
            if c[i] > o[i] and (c[i] - o[i]) >= a * 0.35 and c[i] > mss_hi[i]:
                bull_shift_bar = i

        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar < bear_swp_bar:
            if c[i] < o[i] and (o[i] - c[i]) >= a * 0.35 and c[i] < mss_lo[i]:
                bear_shift_bar = i

        if (i - bull_swp_bar) <= valid_bars and c[i] > o[i] and (l[i] - h[i - 2]) >= a * 0.30:
            bull_fvg_bar = i
            bull_fvg_top = l[i]
        if (i - bear_swp_bar) <= valid_bars and c[i] < o[i] and (l[i - 2] - h[i]) >= a * 0.30:
            bear_fvg_bar = i
            bear_fvg_bot = h[i]

        in_sess = (prof.ny_win[0] <= hm < prof.ny_win[1]) or (prof.lon_win[0] <= hm < prof.lon_win[1])
        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        pdl_unt = day_lo > pdl[i]
        pdh_unt = day_hi < pdh[i]

        # Emit Bullish state when Sweep + MSS active
        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar >= bull_swp_bar:
            has_fvg = bull_fvg_bar >= bull_swp_bar and not np.isnan(bull_fvg_top)
            e_edge = min(bull_fvg_top, c[i]) if has_fvg else None
            e_ref = e_edge if e_edge is not None else c[i]
            swp_anc = min(bull_swp_low, swp_lo_win[i]) if not np.isnan(bull_swp_low) else swp_lo_win[i]
            raw_sl = swp_anc - 0.15 * a
            risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref - risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdl_unt and not np.isnan(pdl[i]) and pdl[i] < sl_px)
                mag_r = float((sl_px - pdl[i]) / risk_d) if unt else float("inf")
                events.append(TierEvent(
                    bar=i, direction=1, swp_bar=bull_swp_bar,
                    rel_4h=_relation(1, h4_b), in_sess=in_sess,
                    has_fvg=has_fvg, has_ob=(i - ds_bull_tap) <= (valid_bars * 2),
                    ind_dist_r=mag_r, bars_since_mss=i - bull_shift_bar,
                    entry_edge=e_edge, entry_close=float(c[i]), sl_px=float(sl_px),
                ))

        # Emit Bearish state when Sweep + MSS active
        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar >= bear_swp_bar:
            has_fvg = bear_fvg_bar >= bear_swp_bar and not np.isnan(bear_fvg_bot)
            e_edge = max(bear_fvg_bot, c[i]) if has_fvg else None
            e_ref = e_edge if e_edge is not None else c[i]
            swp_anc = max(bear_swp_high, swp_hi_win[i]) if not np.isnan(bear_swp_high) else swp_hi_win[i]
            raw_sl = swp_anc + 0.15 * a
            risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref + risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdh_unt and not np.isnan(pdh[i]) and pdh[i] > sl_px)
                mag_r = float((pdh[i] - sl_px) / risk_d) if unt else float("inf")
                events.append(TierEvent(
                    bar=i, direction=-1, swp_bar=bear_swp_bar,
                    rel_4h=_relation(-1, h4_b), in_sess=in_sess,
                    has_fvg=has_fvg, has_ob=(i - ds_bear_tap) <= (valid_bars * 2),
                    ind_dist_r=mag_r, bars_since_mss=i - bear_shift_bar,
                    entry_edge=e_edge, entry_close=float(c[i]), sl_px=float(sl_px),
                ))

    return events


def build_tier_signals(events: List[TierEvent], tier_name: str, fvg_wait_bars: int = 2) -> List[SimSignal]:
    """Selects first qualifying bar per (direction, swp_bar) matching the tier's peel rule."""
    out: List[SimSignal] = []
    seen = set()

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen:
            continue

        ok = False
        use_limit = False

        if tier_name == "T1_FULL_OB":
            ok = (ev.rel_4h == "ALIGNED") and ev.in_sess and ev.has_fvg and (ev.ind_dist_r > 1.5) and ev.has_ob
            use_limit = True
        elif tier_name == "T2_STD_NO_OB":
            ok = (ev.rel_4h == "ALIGNED") and ev.in_sess and ev.has_fvg and (ev.ind_dist_r > 1.5)
            use_limit = True
        elif tier_name == "T3_FLEX_NO_FVG":
            if (ev.rel_4h == "ALIGNED") and ev.in_sess and (ev.ind_dist_r > 1.5):
                if ev.has_fvg:
                    ok, use_limit = True, True
                elif ev.bars_since_mss >= fvg_wait_bars:
                    ok, use_limit = True, False
        elif tier_name == "T3_ONLY_CLOSE":
            if (ev.rel_4h == "ALIGNED") and ev.in_sess and (ev.ind_dist_r > 1.5):
                if ev.has_fvg:
                    seen.add(key)  # already handled by T1/T2
                elif ev.bars_since_mss >= fvg_wait_bars:
                    ok, use_limit = True, False
        elif tier_name == "T4_NOCOUNT_IND":
            if (ev.rel_4h in ("ALIGNED", "FLAT")) and ev.in_sess and (ev.ind_dist_r > 1.5):
                if ev.has_fvg:
                    ok, use_limit = True, True
                elif ev.bars_since_mss >= fvg_wait_bars:
                    ok, use_limit = True, False
        elif tier_name == "T5_NO_IND_GUARD":
            ok = (ev.rel_4h == "ALIGNED") and ev.in_sess and ev.has_fvg
            use_limit = True
        elif tier_name == "T6_NOCOUNT_NO_IND":
            ok = (ev.rel_4h in ("ALIGNED", "FLAT")) and ev.in_sess and ev.has_fvg
            use_limit = True
        elif tier_name == "T7_NO_SESS_24_5":
            ok = (ev.rel_4h in ("ALIGNED", "FLAT")) and ev.has_fvg
            use_limit = True

        if ok:
            seen.add(key)
            req = ev.entry_edge if (use_limit and ev.entry_edge is not None) else ev.entry_close
            out.append(SimSignal(ev.bar, ev.direction, float(req), use_limit and ev.entry_edge is not None, ev.sl_px))

    return out


def simulate_tier_xau(
    arrs: dict,
    signals: List[SimSignal],
    tp_rr: float,
    spec: AssetSpec,
    risk_pct: float,
    start_bar_min: int,
    end_bar_max: int,
) -> dict:
    """Realistic $10k intraday compounding simulator supporting both Limit (FVG Edge) & Market (Close) entries."""
    o = arrs["o"]
    h = arrs["h"]
    l = arrs["l"]
    c = arrs["c"]
    spr = arrs["spr"]
    dates = arrs["day_ids"]
    n = arrs["n"]

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_total_dd = 0.0
    worst_day_dd = 0.0

    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_worst_dd = 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    raw_list: List[float] = []
    net_list: List[float] = []

    for sig in signals:
        if sig.bar < start_bar_min or sig.bar > end_bar_max:
            continue
        if sig.bar <= busy_until or sig.bar + 1 >= n:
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
            for j in range(sig.bar + 1, min(end_bar_max, sig.bar + 8) + 1):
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
        risk_dist = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or risk_dist <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        b_day = dates[fill_bar]
        if cur_day != b_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = b_day
            day_start_eq = bal
            day_worst_dd = 0.0

        risk_usd = bal * risk_pct
        lots = max(spec.vol_min, math.floor((risk_usd / (risk_dist * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        tp_px = actual_entry + d * tp_rr * risk_dist
        raw_pnl = 0.0
        ecn_gross = 0.0
        exit_bar = -1

        max_b = min(n - 1, fill_bar + 192)
        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (c[k - 1] - actual_entry) * lots * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_px - slip_px) if d == 1 else min(ask_hi + slip_px, sl_px + slip_px)
            w_float = (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            w_eq = bal + w_float
            peak_eq = max(peak_eq, bal)
            max_total_dd = max(max_total_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_tp = raw_entry + d * tp_rr * abs(raw_entry - sl_px)
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - spec.comm_per_lot * lots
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
        max_total_dd = max(max_total_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))

        busy_until = exit_bar
        raw_list.append(raw_pnl)
        net_list.append(net_pnl)

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)

    if not net_list:
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "MaxDD%": 0.0, "WDay%": 0.0}
    arr_net = np.array(net_list, dtype=np.float64)
    pos = float(arr_net[arr_net > 0].sum())
    neg = abs(float(arr_net[arr_net < 0].sum()))
    return {
        "N": len(net_list),
        "Win%": 100.0 * float((arr_net > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)),
        "Net$": float(arr_net.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_total_dd),
        "WDay%": float(worst_day_dd),
    }


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    tiers = [
        "T1_FULL_OB",
        "T2_STD_NO_OB",
        "T3_FLEX_NO_FVG",
        "T3_ONLY_CLOSE",
        "T4_NOCOUNT_IND",
        "T5_NO_IND_GUARD",
        "T6_NOCOUNT_NO_IND",
        "T7_NO_SESS_24_5",
    ]
    rows: List[dict] = []

    for ltf in ("M15", "M5"):
        df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, ltf)
        assert df is not None
        arrs = prep_sim_arrays(df)
        tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
        events = detect_xau_all_events(df, MT5_PROFILE)
        print(f"[LOAD] XAUUSD {ltf}: {len(df):,} bars | events={len(events):,}")

        for tier in tiers:
            sigs = build_tier_signals(events, tier, fvg_wait_bars=2)
            for rr in (2.5, 3.0):
                for rp in (0.005, 0.010):
                    tr_m = simulate_tier_xau(arrs, sigs, rr, xau_spec, rp, 0, tr_end)
                    oo_m = simulate_tier_xau(arrs, sigs, rr, xau_spec, rp, tr_end + 1, len(df) - 1)
                    tot_n = tr_m["N"] + oo_m["N"]
                    rows.append({
                        "TF": ltf, "Tier": tier, "RR": rr, "Risk%": rp * 100.0,
                        "Tr_Mo": tot_n / 70.0,
                        "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                        "TR_PF": tr_m["PF"], "TR_MaxDD%": tr_m["MaxDD%"], "TR_WDay%": tr_m["WDay%"],
                        "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                        "OOS_PF": oo_m["PF"], "OOS_MaxDD%": oo_m["MaxDD%"], "OOS_WDay%": oo_m["WDay%"],
                        "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                    })

    res_df = pd.DataFrame(rows)
    m15_05 = res_df[(res_df["TF"] == "M15") & (res_df["Risk%"] == 0.5) & (res_df["RR"] == 3.0)]
    m15_10 = res_df[(res_df["TF"] == "M15") & (res_df["Risk%"] == 1.0) & (res_df["RR"] == 2.5)]
    m5_05 = res_df[(res_df["TF"] == "M5") & (res_df["Risk%"] == 0.5) & (res_df["RR"] == 2.5)]
    top_pos = res_df[res_df["BothPos"]].sort_values("ALL_Net$", ascending=False).head(20)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` Kademeli Konfirmasyon Kapatma Backtesti (`V7.3` · Zero SMT)",
        "",
        "## 1. Test Protokolü",
        "- **SMT Tamamen Kaldırıldı:** XAUUSD için sıfır SMT kullanıldı.",
        "- **FVG Anti-Shift Kuralı:** `T3_FLEX_NO_FVG` ve `T4_NOCOUNT_IND` modları MSS sonrası `2` bar FVG bekler; FVG oluşursa `FVG Edge`, oluşmazsa `Close` girişi alır.",
        "- **Maliyet & Split:** `TRAIN (2021–2023)` ve `BLIND OOS (2024–2026)` ayrı ayrı `$10,000` (Prop kilidi yok), gerçek spread + kayma + `$7/lot` ECN.",
        "",
        "## 2. `M15` Kademeli Kapatma (`%0.50` Risk · `RR 3.0`)",
        df_to_md(m15_05),
        "",
        "## 3. `M15` Kademeli Kapatma (`%1.00` Risk · `RR 2.5`)",
        df_to_md(m15_10),
        "",
        "## 4. `M5` Kademeli Kapatma (`%0.50` Risk · `RR 2.5`)",
        df_to_md(m5_05),
        "",
        "## 5. İki Dönemde de Pozitif En İyi 20 Kademe (`TRAIN > $0` & `OOS > $0`)",
        df_to_md(top_pos) if not top_pos.empty else "_Hiçbiri._",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report written to {REPORT_PATH}")
    print("\n=== M15 TIER PEEL (0.5% Risk, RR 3.0) ===")
    cols = ["Tier", "Tr_Mo", "TR_N", "TR_Net$", "TR_PF", "TR_MaxDD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_MaxDD%", "ALL_Net$", "BothPos"]
    print(m15_05[cols].to_string(index=False))
    print("\n=== M15 TIER PEEL (1.0% Risk, RR 2.5) ===")
    print(m15_10[cols].to_string(index=False))
    print("\n=== M5 TIER PEEL (0.5% Risk, RR 2.5) ===")
    print(m5_05[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
