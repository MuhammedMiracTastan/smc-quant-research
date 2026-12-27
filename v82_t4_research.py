# Tarih / Saat: 2026-12-10 16:54 (+03:00)
"""
V8.2 T4 Structural Gap Analysis & Ablation Backtest (XAUUSD M15 & USTEC M15)
Zero lookahead, zero paid APIs, $7/lot ECN + historical spread + broker slippage.

Evaluates current T4 weaknesses in SMC_ICT_NQ_XAU_V4_Flex.pine and tests
candidate T4 upgrades both standalone (on T4-only events) and combined with T2:
  - D1_T4_ONLY_4HFLAT   : Isolate 4H == FLAT (with Inducement Guard ON)
  - D2_T4_ONLY_INDVIOL  : Isolate 4H == ALIGNED with Inducement Guard OFF (ind <= 1.5R)
  - F1_T4_FVG_ONLY      : Require FVG (drop Market Close / 2-bar wait)
  - F2_T4_PREMDISC      : Require PDH-PDL 50% Prem/Disc
  - F3_T4_SMARTLIM      : Use F3a Smart Limit (PDH/PDL -> 50% OTE) instead of Close
  - F4_T4_OB_REQ        : Require Demand/Supply OB confluence
  - F5_FLAT_PD_FVG      : 4H == FLAT + Ind Guard ON + PDH-PDL 50% + FVG
  - F6_FLAT_PD_SMART    : 4H == FLAT + Ind Guard ON + PDH-PDL 50% + (FVG or Smart Limit)
  - F7_FLAT_OB_PD       : 4H == FLAT + Ind Guard ON + OB + PDH-PDL 50%
  - F8_FLAT_H1_FVG      : 4H == FLAT + Ind Guard ON + 1H ALIGNED + FVG
  - F9_IND_SL_EXT_FVG   : 4H == ALIGNED + ind <= 1.5R + FVG, extending SL past PDH/PDL magnet (<= 1.5% SL)
  - F10_T4_PDHLSWP_PD   : Current T4 restricted to PDH/PDL sweeps + Prem/Disc + (FVG or Smart Limit)
  - Plus combined T2 + best T4 portfolio comparisons vs B0_T2_BASE.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v82_t4_research_report.md"


@dataclass
class T4Event:
    bar: int
    direction: int
    swp_bar: int
    rel_4h: str
    rel_1h: str
    in_sess: bool
    has_fvg: bool
    has_ob: bool
    ind_dist_r: float
    bars_since_mss: int
    entry_edge: Optional[float]
    entry_close: float
    sl_px: float
    swp_anchor: float
    raw_sl: float
    atr: float
    pdh: float
    pdl: float
    pd_mid: float
    day_hi: float
    day_lo: float
    is_pdhl_swp: bool


def detect_t4_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    ny_only: bool,
    valid_bars: int = 12,
    mss_len: int = 6,
    ds_bos_len: int = 6,
    ds_disp_atr: float = 0.50,
    ds_max_zones: int = 4,
    max_sl_pct: float = 0.015,
) -> List[T4Event]:
    """Causal zero-lookahead detector mirroring SMC_ICT_NQ_XAU_V4_Flex.pine."""
    n = len(df)
    o = df["open"].values.astype(np.float64)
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

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = np.nan, np.nan
    bull_fvg_top, bear_fvg_bot = np.nan, np.nan
    is_bull_pdhl, is_bear_pdhl = False, False

    # Demand / Supply OB zones matching V4 Flex lines 201-271
    ds_zones: List[Tuple[int, float, float]] = []  # (dir, top, bot)
    ds_bull_tap_bar = -999
    ds_bear_tap_bar = -999

    events: List[T4Event] = []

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

        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue

        # Update Demand / Supply OB tracking on every confirmed bar (matches Pine)
        if i >= ds_bos_len + 3:
            if c[i] > ds_hi[i] and (c[i] - o[i]) >= a * ds_disp_atr:
                if c[i - 1] < o[i - 1] and h[i - 1] > l[i - 1]:
                    ds_zones.append((1, float(h[i - 1]), float(l[i - 1])))
                elif c[i - 2] < o[i - 2] and h[i - 2] > l[i - 2]:
                    ds_zones.append((1, float(h[i - 2]), float(l[i - 2])))
                b_cnt = sum(1 for zd, _, _ in ds_zones if zd == 1)
                if b_cnt > ds_max_zones:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == 1:
                            ds_zones.pop(idx_z)
                            break
            if c[i] < ds_lo[i] and (o[i] - c[i]) >= a * ds_disp_atr:
                if c[i - 1] > o[i - 1] and h[i - 1] > l[i - 1]:
                    ds_zones.append((-1, float(h[i - 1]), float(l[i - 1])))
                elif c[i - 2] > o[i - 2] and h[i - 2] > l[i - 2]:
                    ds_zones.append((-1, float(h[i - 2]), float(l[i - 2])))
                s_cnt = sum(1 for zd, _, _ in ds_zones if zd == -1)
                if s_cnt > ds_max_zones:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == -1:
                            ds_zones.pop(idx_z)
                            break

        kept: List[Tuple[int, float, float]] = []
        for zd, zt, zb in ds_zones:
            inv = (zd == 1 and c[i] < zb) or (zd == -1 and c[i] > zt)
            if inv:
                continue
            kept.append((zd, zt, zb))
            if l[i] <= zt and h[i] >= zb:
                if zd == 1:
                    ds_bull_tap_bar = i
                else:
                    ds_bear_tap_bar = i
        ds_zones = kept

        if wd[i] >= 5:
            continue

        lo_lvs = [lv for lv in (asia_l, lon_l, pdl[i]) if not np.isnan(lv)]
        hi_lvs = [lv for lv in (asia_h, lon_h, pdh[i]) if not np.isnan(lv)]

        swp_b1 = c[i] > o[i] and (c[i] - o[i]) >= a * 0.25 and any(l[i] < lv and c[i] > lv for lv in lo_lvs)
        swp_s1 = c[i] < o[i] and (o[i] - c[i]) >= a * 0.25 and any(h[i] > lv and c[i] < lv for lv in hi_lvs)

        if swp_b1:
            bull_swp_bar = i
            bull_swp_low = l[i]
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = np.nan
            is_bull_pdhl = bool(not np.isnan(pdl[i]) and l[i] < pdl[i] and c[i] > pdl[i])

        if swp_s1:
            bear_swp_bar = i
            bear_swp_high = h[i]
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = np.nan
            is_bear_pdhl = bool(not np.isnan(pdh[i]) and h[i] > pdh[i] and c[i] < pdh[i])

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

        if ny_only:
            in_sess = (prof.ny_win[0] <= hm < prof.ny_win[1])
        else:
            in_sess = (prof.ny_win[0] <= hm < prof.ny_win[1]) or (prof.lon_win[0] <= hm < prof.lon_win[1])

        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        h1_b = _bias_val(h1_c[i], h1_e20[i], h1_e50[i])
        pdl_unt = day_lo > pdl[i]
        pdh_unt = day_hi < pdh[i]
        pd_mid = 0.5 * (pdh[i] + pdl[i]) if (not np.isnan(pdh[i]) and not np.isnan(pdl[i])) else np.nan
        bull_ob = (i - ds_bull_tap_bar) <= (valid_bars * 2)
        bear_ob = (i - ds_bear_tap_bar) <= (valid_bars * 2)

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
                events.append(T4Event(
                    bar=i, direction=1, swp_bar=bull_swp_bar,
                    rel_4h=_relation(1, h4_b), rel_1h=_relation(1, h1_b),
                    in_sess=in_sess, has_fvg=has_fvg, has_ob=bull_ob, ind_dist_r=mag_r,
                    bars_since_mss=i - bull_shift_bar, entry_edge=e_edge,
                    entry_close=float(c[i]), sl_px=float(sl_px),
                    swp_anchor=float(swp_anc), raw_sl=float(raw_sl), atr=float(a),
                    pdh=float(pdh[i]), pdl=float(pdl[i]), pd_mid=float(pd_mid),
                    day_hi=float(day_hi), day_lo=float(day_lo), is_pdhl_swp=is_bull_pdhl,
                ))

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
                events.append(T4Event(
                    bar=i, direction=-1, swp_bar=bear_swp_bar,
                    rel_4h=_relation(-1, h4_b), rel_1h=_relation(-1, h1_b),
                    in_sess=in_sess, has_fvg=has_fvg, has_ob=bear_ob, ind_dist_r=mag_r,
                    bars_since_mss=i - bear_shift_bar, entry_edge=e_edge,
                    entry_close=float(c[i]), sl_px=float(sl_px),
                    swp_anchor=float(swp_anc), raw_sl=float(raw_sl), atr=float(a),
                    pdh=float(pdh[i]), pdl=float(pdl[i]), pd_mid=float(pd_mid),
                    day_hi=float(day_hi), day_lo=float(day_lo), is_pdhl_swp=is_bear_pdhl,
                ))

    return events


def _smart_limit_geom(ev: T4Event, max_sl_pct: float = 0.015) -> Optional[Tuple[float, float]]:
    ote50 = 0.5 * (ev.swp_anchor + ev.entry_close)
    if ev.is_pdhl_swp:
        if ev.direction == 1 and not np.isnan(ev.pdl) and ev.pdl < ev.entry_close and ev.pdl > ev.raw_sl:
            cand_e = ev.pdl
        elif ev.direction == -1 and not np.isnan(ev.pdh) and ev.pdh > ev.entry_close and ev.pdh < ev.raw_sl:
            cand_e = ev.pdh
        else:
            cand_e = ote50
    else:
        cand_e = ote50
    if cand_e <= 0:
        return None
    raw_dist = (cand_e - ev.raw_sl) if ev.direction == 1 else (ev.raw_sl - cand_e)
    risk_d = max(raw_dist, max(0.60 * ev.atr, cand_e * 0.0025))
    if (risk_d / cand_e) > max_sl_pct:
        return None
    return float(cand_e), float(cand_e - ev.direction * risk_d)


def _pd_ok(ev: T4Event, req: float) -> bool:
    if np.isnan(ev.pd_mid):
        return True
    return req <= ev.pd_mid if ev.direction == 1 else req >= ev.pd_mid


def _try_t4_variant(ev: T4Event, vname: str, max_sl_pct: float = 0.015) -> Optional[Tuple[float, bool, float]]:
    """Returns (entry_px, is_limit, sl_px) if ev triggers under T4 variant vname (excluding T2)."""
    if ev.rel_4h == "COUNTER" or not ev.in_sess:
        return None
    is_t2_eligible = (ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5)
    if is_t2_eligible:
        return None

    is_t4_base = (ev.rel_4h == "FLAT") or (ev.ind_dist_r <= 1.5)
    if not is_t4_base:
        return None

    # Wait rule matches Pine: either FVG exists or bars_since_mss >= 2
    if not ev.has_fvg and ev.bars_since_mss < 2:
        return None

    if vname == "B0_T4_RAW":
        if ev.has_fvg and ev.entry_edge is not None:
            return ev.entry_edge, True, ev.sl_px
        return ev.entry_close, False, ev.sl_px

    if vname == "D1_T4_ONLY_4HFLAT":
        if not (ev.rel_4h == "FLAT" and ev.ind_dist_r > 1.5):
            return None
        if ev.has_fvg and ev.entry_edge is not None:
            return ev.entry_edge, True, ev.sl_px
        return ev.entry_close, False, ev.sl_px

    if vname == "D2_T4_ONLY_INDVIOL":
        if not (ev.rel_4h == "ALIGNED" and ev.ind_dist_r <= 1.5):
            return None
        if ev.has_fvg and ev.entry_edge is not None:
            return ev.entry_edge, True, ev.sl_px
        return ev.entry_close, False, ev.sl_px

    if vname == "F1_T4_FVG_ONLY":
        if not (ev.has_fvg and ev.entry_edge is not None):
            return None
        return ev.entry_edge, True, ev.sl_px

    if vname == "F2_T4_PREMDISC":
        req = ev.entry_edge if (ev.has_fvg and ev.entry_edge is not None) else ev.entry_close
        isl = bool(ev.has_fvg and ev.entry_edge is not None)
        return (req, isl, ev.sl_px) if _pd_ok(ev, req) else None

    if vname == "F3_T4_SMARTLIM":
        if ev.has_fvg and ev.entry_edge is not None:
            return ev.entry_edge, True, ev.sl_px
        g = _smart_limit_geom(ev, max_sl_pct)
        return (g[0], True, g[1]) if g is not None else None

    if vname == "F4_T4_OB_REQ":
        if not ev.has_ob:
            return None
        if ev.has_fvg and ev.entry_edge is not None:
            return ev.entry_edge, True, ev.sl_px
        return ev.entry_close, False, ev.sl_px

    if vname == "F5_FLAT_PD_FVG":
        if not (ev.rel_4h == "FLAT" and ev.ind_dist_r > 1.5 and ev.has_fvg and ev.entry_edge is not None):
            return None
        return (ev.entry_edge, True, ev.sl_px) if _pd_ok(ev, ev.entry_edge) else None

    if vname == "F6_FLAT_PD_SMART":
        if not (ev.rel_4h == "FLAT" and ev.ind_dist_r > 1.5):
            return None
        if ev.has_fvg and ev.entry_edge is not None:
            req, slp = ev.entry_edge, ev.sl_px
        else:
            g = _smart_limit_geom(ev, max_sl_pct)
            if g is None:
                return None
            req, slp = g
        return (req, True, slp) if _pd_ok(ev, req) else None

    if vname == "F7_FLAT_OB_PD":
        if not (ev.rel_4h == "FLAT" and ev.ind_dist_r > 1.5 and ev.has_ob):
            return None
        req = ev.entry_edge if (ev.has_fvg and ev.entry_edge is not None) else ev.entry_close
        isl = bool(ev.has_fvg and ev.entry_edge is not None)
        return (req, isl, ev.sl_px) if _pd_ok(ev, req) else None

    if vname == "F8_FLAT_H1_FVG":
        if not (ev.rel_4h == "FLAT" and ev.rel_1h == "ALIGNED" and ev.ind_dist_r > 1.5 and ev.has_fvg and ev.entry_edge is not None):
            return None
        return ev.entry_edge, True, ev.sl_px

    if vname == "F9_IND_SL_EXT_FVG":
        if not (ev.rel_4h == "ALIGNED" and ev.ind_dist_r <= 1.5 and ev.has_fvg and ev.entry_edge is not None):
            return None
        req = ev.entry_edge
        if ev.direction == 1 and not np.isnan(ev.pdl) and ev.pdl < req:
            ext_raw = min(ev.raw_sl, ev.pdl - 0.15 * ev.atr)
            rd = max(req - ext_raw, max(0.60 * ev.atr, req * 0.0025))
            if (rd / req) > max_sl_pct:
                return None
            return req, True, float(req - rd)
        if ev.direction == -1 and not np.isnan(ev.pdh) and ev.pdh > req:
            ext_raw = max(ev.raw_sl, ev.pdh + 0.15 * ev.atr)
            rd = max(ext_raw - req, max(0.60 * ev.atr, req * 0.0025))
            if (rd / req) > max_sl_pct:
                return None
            return req, True, float(req + rd)
        return None

    if vname == "F10_T4_PDHLSWP_PD":
        if not ev.is_pdhl_swp:
            return None
        if ev.has_fvg and ev.entry_edge is not None:
            req, slp = ev.entry_edge, ev.sl_px
        else:
            g = _smart_limit_geom(ev, max_sl_pct)
            if g is None:
                return None
            req, slp = g
        return (req, True, slp) if _pd_ok(ev, req) else None

    raise ValueError(f"Unknown T4 variant: {vname}")


def build_signals(events: List[T4Event], mode_name: str, include_t2: bool, t4_variant: Optional[str]) -> Tuple[List[SimSignal], float]:
    out: List[SimSignal] = []
    seen = set()
    sl_pcts: List[float] = []

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen:
            continue

        # Always keep T2 priority if ALIGNED + FVG + IND > 1.5 (prevents T4 from stealing T2 sweeps)
        t2_hit = (ev.rel_4h == "ALIGNED" and ev.in_sess and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None)
        if t2_hit:
            seen.add(key)
            if include_t2:
                sl_pcts.append(100.0 * abs(ev.entry_edge - ev.sl_px) / ev.entry_edge)
                out.append(SimSignal(ev.bar, ev.direction, float(ev.entry_edge), True, float(ev.sl_px)))
            continue

        if t4_variant is not None:
            res = _try_t4_variant(ev, t4_variant)
            if res is not None:
                req, isl, slp = res
                seen.add(key)
                sl_pcts.append(100.0 * abs(req - slp) / req)
                out.append(SimSignal(ev.bar, ev.direction, float(req), isl, float(slp)))

    avg_sl_pct = float(np.mean(sl_pcts)) if sl_pcts else 0.0
    return out, avg_sl_pct


VARIANTS: List[Tuple[str, str, bool, Optional[str]]] = [
    ("B0_T2_BASE",         "ANCHOR",    True,  None),
    ("B0_T4_RAW",          "T4_ONLY",   False, "B0_T4_RAW"),
    ("D1_T4_ONLY_4HFLAT",  "T4_DECOMP", False, "D1_T4_ONLY_4HFLAT"),
    ("D2_T4_ONLY_INDVIOL", "T4_DECOMP", False, "D2_T4_ONLY_INDVIOL"),
    ("F1_T4_FVG_ONLY",     "T4_FIX",    False, "F1_T4_FVG_ONLY"),
    ("F2_T4_PREMDISC",     "T4_FIX",    False, "F2_T4_PREMDISC"),
    ("F3_T4_SMARTLIM",     "T4_FIX",    False, "F3_T4_SMARTLIM"),
    ("F4_T4_OB_REQ",       "T4_FIX",    False, "F4_T4_OB_REQ"),
    ("F5_FLAT_PD_FVG",     "T4_FIX",    False, "F5_FLAT_PD_FVG"),
    ("F6_FLAT_PD_SMART",   "T4_FIX",    False, "F6_FLAT_PD_SMART"),
    ("F7_FLAT_OB_PD",      "T4_FIX",    False, "F7_FLAT_OB_PD"),
    ("F8_FLAT_H1_FVG",     "T4_FIX",    False, "F8_FLAT_H1_FVG"),
    ("F9_IND_SL_EXT_FVG",  "T4_FIX",    False, "F9_IND_SL_EXT_FVG"),
    ("F10_T4_PDHLSWP_PD",  "T4_FIX",    False, "F10_T4_PDHLSWP_PD"),
    ("P_T2_PLUS_T4RAW",    "PORTFOLIO", True,  "B0_T4_RAW"),
    ("P_T2_PLUS_F5",       "PORTFOLIO", True,  "F5_FLAT_PD_FVG"),
    ("P_T2_PLUS_F6",       "PORTFOLIO", True,  "F6_FLAT_PD_SMART"),
    ("P_T2_PLUS_F8",       "PORTFOLIO", True,  "F8_FLAT_H1_FVG"),
    ("P_T2_PLUS_F9",       "PORTFOLIO", True,  "F9_IND_SL_EXT_FVG"),
]


def eval_asset(sym: str, spec: AssetSpec, ny_only: bool) -> pd.DataFrame:
    df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec, "M15")
    assert df is not None, f"Failed loading {sym} M15"
    arrs = prep_sim_arrays(df)
    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(df) - 1

    evs = detect_t4_events(df, MT5_PROFILE, ny_only=ny_only)
    rows = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        for vname, grp, inc_t2, t4v in VARIANTS:
            sigs, avg_sl_pct = build_signals(evs, vname, inc_t2, t4v)
            tr_m = sim_eod_xau(arrs, hm, 15, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
            oo_m = sim_eod_xau(arrs, hm, 15, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
            rows.append({
                "Symbol": sym,
                "Mode": f"{cap_mode}_RR{int(rr*10)}",
                "Variant": vname,
                "Group": grp,
                "SigCnt": len(sigs),
                "AvgSL%": avg_sl_pct,
                "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
            })
    return pd.DataFrame(rows)


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    v_rows = []
    for (sym, mode), grp in df.groupby(["Symbol", "Mode"]):
        by_v = grp.set_index("Variant")
        for _, r in grp.iterrows():
            v = r["Variant"]
            if v in ("B0_T2_BASE", "B0_T4_RAW"):
                continue
            base_name = "B0_T2_BASE" if r["Group"] == "PORTFOLIO" else "B0_T4_RAW"
            b = by_v.loc[base_name]
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = max(r["TR_DD%"], r["OOS_DD%"]) - max(b["TR_DD%"], b["OOS_DD%"])
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            v_rows.append({
                "Symbol": sym, "Mode": mode, "Variant": v, "Baseline": base_name,
                "dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all,
                "dMaxDD%": d_dd, "New_BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_spec = replace(specs["USTEC"], comm_per_lot=7.0)

    df_xau = eval_asset("XAUUSD", xau_spec, ny_only=False)
    df_nq = eval_asset("USTEC", ustec_spec, ny_only=True)
    all_df = pd.concat([df_xau, df_nq], ignore_index=True)

    chk = df_xau[(df_xau["Mode"] == "EOD_ONLY_RR20") & (df_xau["Variant"] == "B0_T2_BASE")].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"XAU B0_T2_BASE anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD B0_T2_BASE EOD RR2.0: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    verdicts_df = compute_verdicts(all_df)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.2` `T4` (Agresif Kademe) Eksik Yönler & İyileştirme Ablasyon Raporu (`XAUUSD` & `USTEC`, `M15`)",
        "",
        "> **Kapsam:** Mevcut `B0_T4_RAW` (`4H FLAT` veya `Ind <= 1.5R`, Close fallback), tek tek kaynak ayrıştırması (`4H FLAT` vs `Ind Viol`) ve 10 farklı `T4` geliştirme adayı + `T2+T4` portföy birleşimi. Tüm testler `%1.00` dinamik risk, `$7/lot` ECN + gerçek spread + broker kayması iledir.",
        "",
        "## 1. `XAUUSD M15` (`LON+NY`) — `EOD_ONLY (RR 2.0)`",
        df_to_md(df_xau[df_xau["Mode"] == "EOD_ONLY_RR20"]),
        "",
        "## 2. `XAUUSD M15` (`LON+NY`) — `UNLIMITED (RR 2.5)`",
        df_to_md(df_xau[df_xau["Mode"] == "UNLIMITED_RR25"]),
        "",
        "## 3. `USTEC M15` (`NY_ONLY`) — `EOD_ONLY (RR 2.0)`",
        df_to_md(df_nq[df_nq["Mode"] == "EOD_ONLY_RR20"]),
        "",
        "## 4. `USTEC M15` (`NY_ONLY`) — `UNLIMITED (RR 2.5)`",
        df_to_md(df_nq[df_nq["Mode"] == "UNLIMITED_RR25"]),
        "",
        "## 5. Karar Tablosu (Her İki Dönemde Artış + Pozitiflik Şartı)",
        df_to_md(verdicts_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== XAUUSD EOD RR2.0 ===")
    print(df_xau[df_xau["Mode"] == "EOD_ONLY_RR20"][["Variant", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n=== XAUUSD UNL RR2.5 ===")
    print(df_xau[df_xau["Mode"] == "UNLIMITED_RR25"][["Variant", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n=== ADOPTION CANDIDATES ===")
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"]
    print(cands.to_string(index=False) if not cands.empty else "None passed strict both-split improvement rule.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
