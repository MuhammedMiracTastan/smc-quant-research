# Tarih / Saat: 2026-12-17 17:52 (+03:00)
"""
V10 Faz 7 — Tek Yönlü Trend Günleri İçin T_CONT (BOS + IDM + Swing Intraday Trailing) Araştırması (XAUUSD M15)
- Zero lookahead, $10,000 separate TRAIN (<=2023-12-31) & BLIND OOS (>=2024-01-01)
- Strict Trend Regime Gate: 4H |EMA20-EMA50|>=0.25*4H_ATR + slope, M15 EMA20/50 align, KER>=0.30/0.35/0.40, day_rng<0.75*ADR
- Compares C1 (BOS+FVG/50%) vs C2 (Internal IDM Sweep) and Exits X1 (Struct/2R/3R) vs X2 (Structural LH/HL Trail) vs X3 (Chandelier ATR Trail)
- Evaluates Solo T_CONT AND non-overlapping portfolio merge onto BASE_V99 and BASE_V10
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

from v6_research import INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v10_xau_common import (  # noqa: E402
    XAU_COMEX_WIN,
    XAU_LON_SPEC,
    V10Config,
    V10Signal,
    _resolve_struct_pool_rr,
    detect_session_rev_scalp,
    generate_v10_signals,
    load_v10_xau_bundle,
    merge_v10_signals,
)
from v10_xau_exhaustion_vreclaim import add_m15_emas  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v10_xau_tcont_swing_report.md"


@dataclass
class TContSignal:
    bar: int
    direction: int
    entry_req: float
    is_limit: bool
    sl_px: float
    tier: int  # 1..6 (existing), 7 (T_CONT)
    custom_tp_px: Optional[float] = None
    custom_tp_rr: Optional[float] = None
    sess_tag: int = 0
    exit_mode: str = "POOL"       # POOL | FIXED_2R | FIXED_3R | STRUCT_TRAIL | STRUCT_TRAIL_IMM | CHAND_20 | CHAND_25 | CHAND_20_POST2R
    lim_bars: int = 24
    eod_hm: int = 22 * 60 + 30


@dataclass
class TContConfig:
    name: str
    trigger: str = "C1_FVG"       # C1_FVG | C1_50 | C2_IDM_CLS | C2_IDM_LIM50 | C2_IDM_FVG
    bos_len: int = 6              # 6 or 8 for C1
    idm_len: int = 4              # 3 or 5 for C2
    ker_len: int = 10             # 10 or 12
    ker_min: float = 0.35         # 0.30, 0.35, 0.40
    adr_cap: float = 0.75         # < 0.75 ADR(14)
    h4_atr_k: float = 0.25        # |4H EMA20 - EMA50| >= k * 4H_ATR14
    sess_spec: str = "STD"        # STD (Lon 420-690, NY 930-1200) | XAU_SPEC (Lon 540-720, COMEX 915-1110)
    lim_bars: int = 8             # 6 or 8
    exit_mode: str = "STRUCT_TRAIL"
    eod_hm: int = 23 * 60         # 1380 (16:00 NY) or 1410 (16:30 NY)
    min_sig_gap: int = 4


def detect_tcont_signals(bundle: dict, tcfg: TContConfig) -> List[TContSignal]:
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    ker_arr = bundle["ker10"] if tcfg.ker_len == 10 else bundle["ker12"]
    h4_c = bundle["h4_c"]
    h4_e20 = bundle["h4_e20"]
    h4_e50 = bundle["h4_e50"]
    h4_atr14 = bundle["h4_atr14"]
    h4_e20_slope = bundle["h4_e20_slope"]
    d1_adr14 = bundle["d1_adr14"]
    m15_e20 = bundle["m15_e20"]
    m15_e50 = bundle["m15_e50"]

    bos_hi = pd.Series(h).shift(1).rolling(tcfg.bos_len).max().values
    bos_lo = pd.Series(l).shift(1).rolling(tcfg.bos_len).min().values
    leg_lo_win = pd.Series(l).rolling(tcfg.bos_len + 1).min().values
    leg_hi_win = pd.Series(h).rolling(tcfg.bos_len + 1).max().values
    sl6_lo = pd.Series(l).rolling(6).min().values
    sl6_hi = pd.Series(h).rolling(6).max().values

    idm_lo = pd.Series(l).shift(1).rolling(tcfg.idm_len).min().values
    idm_hi = pd.Series(h).shift(1).rolling(tcfg.idm_len).max().values
    bear_pb_cnt = pd.Series((c < o).astype(np.int32)).shift(1).rolling(tcfg.idm_len).sum().values
    bull_pb_cnt = pd.Series((c > o).astype(np.int32)).shift(1).rolling(tcfg.idm_len).sum().values

    if tcfg.sess_spec == "XAU_SPEC":
        sess_wins = (XAU_LON_SPEC, XAU_COMEX_WIN)
    else:
        sess_wins = (MT5_PROFILE.lon_win, MT5_PROFILE.ny_win)

    cur_date = None
    day_hi, day_lo = math.nan, math.nan
    last_sig_bar = -999
    out: List[TContSignal] = []
    max_sl_pct = 0.015

    for i in range(max(55, tcfg.bos_len + 3, tcfg.idm_len + 3), n - 2):
        d_id = day_ids[i]
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        if d_id != cur_date:
            cur_date = d_id
            day_hi, day_lo = hi, lo
        else:
            if hi > day_hi:
                day_hi = hi
            if lo < day_lo:
                day_lo = lo

        if wd[i] >= 5:
            continue
        hm_i = int(hm[i])
        in_sess = any(w0 <= hm_i < w1 for w0, w1 in sess_wins)
        if not in_sess:
            continue
        sess_tag = 2 if hm_i >= sess_wins[1][0] else 1

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
            continue

        # Strict Trend Regime Gate
        ker_v = float(ker_arr[i]) if not math.isnan(ker_arr[i]) else 0.0
        if ker_v < tcfg.ker_min:
            continue
        adr_i = float(d1_adr14[i])
        if adr_i <= 1e-12 or (day_hi - day_lo) >= tcfg.adr_cap * adr_i:
            continue

        h4_c_i, h4_20_i, h4_50_i = float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i])
        h4_a_i, h4_slp_i = float(h4_atr14[i]), float(h4_e20_slope[i])
        if h4_a_i <= 1e-12 or abs(h4_20_i - h4_50_i) < tcfg.h4_atr_k * h4_a_i:
            continue

        trend_dir = 0
        if h4_c_i > h4_20_i > h4_50_i and h4_slp_i > 0.0 and cl > float(m15_e20[i]) and cl > float(m15_e50[i]):
            trend_dir = 1
        elif h4_c_i < h4_20_i < h4_50_i and h4_slp_i < 0.0 and cl < float(m15_e20[i]) and cl < float(m15_e50[i]):
            trend_dir = -1
        if trend_dir == 0:
            continue

        if (i - last_sig_bar) < tcfg.min_sig_gap:
            continue

        entry_req = math.nan
        is_lim = True
        sl_anc = math.nan

        if tcfg.trigger in ("C1_FVG", "C1_50"):
            if trend_dir == 1:
                bos_ok = cl > op and (cl - op) >= 0.60 * a and cl > float(bos_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60
                fvg_gap = lo - float(h[i - 2])
                if not (bos_ok and fvg_gap >= 0.30 * a):
                    continue
                if tcfg.trigger == "C1_FVG":
                    entry_req = min(lo, cl)
                else:
                    entry_req = 0.5 * (float(leg_lo_win[i]) + cl)
                sl_anc = min(float(leg_lo_win[i]), float(sl6_lo[i]))
            else:
                bos_ok = cl < op and (op - cl) >= 0.60 * a and cl < float(bos_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60
                fvg_gap = float(l[i - 2]) - hi
                if not (bos_ok and fvg_gap >= 0.30 * a):
                    continue
                if tcfg.trigger == "C1_FVG":
                    entry_req = max(hi, cl)
                else:
                    entry_req = 0.5 * (float(leg_hi_win[i]) + cl)
                sl_anc = max(float(leg_hi_win[i]), float(sl6_hi[i]))
        else:
            # C2 Internal Inducement (IDM) Sweep
            if trend_dir == 1:
                mlo = float(idm_lo[i])
                pb_ok = float(bear_pb_cnt[i]) >= 1
                idm_ok = pb_ok and cl > op and (cl - op) >= 0.40 * a and lo < mlo and cl > mlo and _close_qual(o, h, l, c, i, 1) >= 0.60
                if not idm_ok:
                    continue
                if tcfg.trigger == "C2_IDM_CLS":
                    entry_req = cl
                    is_lim = False
                elif tcfg.trigger == "C2_IDM_FVG":
                    if (lo - float(h[i - 2])) < 0.20 * a:
                        continue
                    entry_req = min(lo, cl)
                    is_lim = True
                else:  # C2_IDM_LIM50
                    entry_req = 0.5 * (lo + cl)
                    is_lim = True
                sl_anc = min(lo, float(sl6_lo[i]))
            else:
                mhi = float(idm_hi[i])
                pb_ok = float(bull_pb_cnt[i]) >= 1
                idm_ok = pb_ok and cl < op and (op - cl) >= 0.40 * a and hi > mhi and cl < mhi and _close_qual(o, h, l, c, i, -1) >= 0.60
                if not idm_ok:
                    continue
                if tcfg.trigger == "C2_IDM_CLS":
                    entry_req = cl
                    is_lim = False
                elif tcfg.trigger == "C2_IDM_FVG":
                    if (float(l[i - 2]) - hi) < 0.20 * a:
                        continue
                    entry_req = max(hi, cl)
                    is_lim = True
                else:
                    entry_req = 0.5 * (hi + cl)
                    is_lim = True
                sl_anc = max(hi, float(sl6_hi[i]))

        if math.isnan(entry_req) or entry_req <= 0.0:
            continue
        raw_sl = sl_anc - 0.15 * a if trend_dir == 1 else sl_anc + 0.15 * a
        rd = max(trend_dir * (entry_req - raw_sl), max(0.60 * a, entry_req * 0.0025))
        if (rd / entry_req) > max_sl_pct:
            continue
        sl_px = entry_req - trend_dir * rd

        last_sig_bar = i
        out.append(TContSignal(
            bar=i, direction=trend_dir, entry_req=float(entry_req),
            is_limit=is_lim, sl_px=float(sl_px), tier=7, sess_tag=sess_tag,
            exit_mode=tcfg.exit_mode, lim_bars=tcfg.lim_bars, eod_hm=tcfg.eod_hm,
        ))
    return out


def sim_tcont_portfolio(
    bundle: dict,
    signals: List[TContSignal],
    spec: AssetSpec,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
    base_lock_mode: str = "LOCK_2CLS",
    base_shock_atr: Optional[float] = None,
    base_shock_bars: int = 0,
    e1_tp_cd_bars: int = 0,
) -> dict:
    """Zero-lookahead simulator supporting T1..T6 AND T_CONT (tier 7) with Structural LH/HL & Chandelier trailing."""
    arrs = bundle["arrs"]
    o, h, l, c, spr, day_ids, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    hm_arr = bundle["hm"]
    years = bundle["years"]
    atr = bundle["atr"]
    bar_mins = bundle["bar_mins"]
    slip_px = spec.slippage_price

    # 6-bar BOS arrays for X2 structural LH/HL trail
    bos6_hi = pd.Series(h).shift(1).rolling(6).max().values
    bos6_lo = pd.Series(l).shift(1).rolling(6).min().values

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    busy_until = -1
    tp_cd_until = {1: -1, -1: -1}

    shock_active = np.zeros(n, dtype=bool)
    if base_shock_atr is not None and base_shock_bars > 0:
        sb_until = -1
        for idx in range(n):
            a_idx = float(atr[idx])
            if a_idx > 1e-12 and abs(float(c[idx]) - float(o[idx])) >= base_shock_atr * a_idx:
                sb_until = max(sb_until, idx + base_shock_bars)
            if idx <= sb_until:
                shock_active[idx] = True

    raw_pnls: List[float] = []
    net_pnls: List[float] = []
    r_mults: List[float] = []
    raw_r_mults: List[float] = []
    hold_hrs: List[float] = []
    trade_years: List[int] = []
    t7_cnt = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue
        if sig.tier != 7 and shock_active[sig.bar]:
            continue
        d = sig.direction
        if e1_tp_cd_bars > 0 and sig.bar <= tp_cd_until[d]:
            continue

        eod_hm = sig.eod_hm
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
            for j in range(sig.bar + 1, min(end_bar, sig.bar + sig.lim_bars) + 1):
                if hm_arr[j] >= eod_hm:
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

        if fill_bar < 0 or hm_arr[fill_bar] >= eod_hm:
            continue
        if sig.tier != 7 and shock_active[fill_bar]:
            continue

        rd = abs(actual_entry - sl_px)
        raw_rd = abs(raw_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        # Target resolution
        em = sig.exit_mode
        has_fixed_tp = True
        if sig.custom_tp_px is not None:
            tp_px = sig.custom_tp_px
            raw_tp_px = sig.custom_tp_px
        elif sig.custom_tp_rr is not None:
            tp_px = actual_entry + d * sig.custom_tp_rr * rd
            raw_tp_px = raw_entry + d * sig.custom_tp_rr * raw_rd
        elif em == "POOL":
            tmp = V10Signal(bar=sig.bar, direction=d, entry_req=sig.entry_req, is_limit=sig.is_limit, sl_px=sl_px, tier=sig.tier)
            tp_rr = _resolve_struct_pool_rr(bundle, tmp, actual_entry, rd, min_rr=1.50, max_rr=3.00)
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd
        elif em == "FIXED_2R":
            tp_px = actual_entry + d * 2.0 * rd
            raw_tp_px = raw_entry + d * 2.0 * raw_rd
        elif em == "FIXED_3R":
            tp_px = actual_entry + d * 3.0 * rd
            raw_tp_px = raw_entry + d * 3.0 * raw_rd
        else:
            has_fixed_tp = False
            tp_px = math.nan
            raw_tp_px = math.nan

        risk_usd = bal * risk_pct
        lots = math.floor((risk_usd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step
        lots = round(max(spec.vol_min, lots), 6)

        sl_cur = sl_px
        raw_sl_cur = sl_px
        exit_bar = -1
        lock_cnt = 0
        locked = False
        max_fav = 0.0
        raw_pnl = 0.0
        ecn_gross = 0.0
        hit_tp_or_lock = False

        # Trail state for T_CONT X2/X3
        highest_since = actual_entry
        lowest_since = actual_entry
        last_struct_anchor_bar = fill_bar

        max_k = min(end_bar, fill_bar + 192)
        for k in range(fill_bar, max_k + 1):
            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = float(l[k]), float(h[k])
            ask_lo, ask_hi = bid_lo + spr_k, bid_hi + spr_k

            worst_px = max(bid_lo - slip_px, sl_cur - slip_px) if d == 1 else min(ask_hi + slip_px, sl_cur + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)

            # 1) SL first
            if (d == 1 and bid_lo <= sl_cur) or (d == -1 and ask_hi >= sl_cur):
                exit_bar = k
                ex_px = (min(float(o[k]), sl_cur) - slip_px) if d == 1 else (max(float(o[k]) + spr_k, sl_cur) + slip_px)
                raw_pnl = d * (raw_sl_cur - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                if locked or (d * (sl_cur - actual_entry) > 0):
                    hit_tp_or_lock = True
                break

            # 2) Fixed TP (if any)
            if has_fixed_tp and ((d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px)):
                exit_bar = k
                raw_pnl = d * (raw_tp_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                hit_tp_or_lock = True
                break

            # 3) EOD forced exit
            if hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spr_k + slip_px)
                raw_pnl = d * (float(c[k]) - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            fav_k = (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)
            if fav_k > max_fav:
                max_fav = fav_k
            if bid_hi > highest_since:
                highest_since = bid_hi
            if ask_lo < lowest_since:
                lowest_since = ask_lo

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

            # 4) Exit / Trail updates (effective from k+1)
            ak = float(atr[k]) if float(atr[k]) > 0 else 1.0
            if em in ("POOL", "FIXED_2R", "FIXED_3R"):
                if not locked:
                    if base_lock_mode == "LOCK_2CLS":
                        if d * (float(c[k]) - actual_entry) >= 1.5 * rd:
                            lock_cnt += 1
                            if lock_cnt >= 2:
                                sl_cur = actual_entry + d * 1.5 * rd
                                raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                                locked = True
                    elif base_lock_mode == "LOCK_ON_2R":
                        if max_fav >= 2.0 * rd:
                            sl_cur = actual_entry + d * 1.5 * rd
                            raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                            locked = True
            else:
                # 2R touch -> lock +1.5R minimum
                if not locked and max_fav >= 2.0 * rd:
                    cand_sl = actual_entry + d * 1.5 * rd
                    cand_rsl = raw_entry + d * 1.5 * raw_rd
                    if (d == 1 and cand_sl > sl_cur) or (d == -1 and cand_sl < sl_cur):
                        sl_cur = cand_sl
                        raw_sl_cur = cand_rsl
                    locked = True

                if em in ("STRUCT_TRAIL", "STRUCT_TRAIL_IMM"):
                    trail_active = locked if em == "STRUCT_TRAIL" else True
                    if trail_active and k > fill_bar:
                        if d == 1 and float(c[k]) > float(bos6_hi[k]):
                            seg_lo = float(np.min(l[last_struct_anchor_bar : k + 1]))
                            cand_tr = seg_lo - 0.15 * ak
                            if cand_tr > sl_cur and cand_tr < float(c[k]):
                                sl_cur = cand_tr
                                raw_sl_cur = cand_tr
                            last_struct_anchor_bar = k
                        elif d == -1 and float(c[k]) < float(bos6_lo[k]):
                            seg_hi = float(np.max(h[last_struct_anchor_bar : k + 1]))
                            cand_tr = seg_hi + 0.15 * ak
                            if cand_tr < sl_cur and cand_tr > float(c[k]) + spr_k:
                                sl_cur = cand_tr
                                raw_sl_cur = cand_tr
                            last_struct_anchor_bar = k
                elif em in ("CHAND_20", "CHAND_25", "CHAND_20_POST2R"):
                    m_atr = 2.5 if em == "CHAND_25" else 2.0
                    trail_active = locked if em == "CHAND_20_POST2R" else True
                    if trail_active:
                        cand_tr = (highest_since - m_atr * ak) if d == 1 else (lowest_since + m_atr * ak)
                        if d == 1 and cand_tr > sl_cur and cand_tr < float(c[k]):
                            sl_cur = cand_tr
                            raw_sl_cur = cand_tr
                        elif d == -1 and cand_tr < sl_cur and cand_tr > float(c[k]) + spr_k:
                            sl_cur = cand_tr
                            raw_sl_cur = cand_tr

        if exit_bar < 0:
            exit_bar = max_k
            spr_k = spr[exit_bar] * spec.point
            ex_px = (float(c[exit_bar]) - slip_px) if d == 1 else (float(c[exit_bar]) + spr_k + slip_px)
            raw_pnl = d * (float(c[exit_bar]) - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        hold_h = (exit_bar - fill_bar) * bar_mins / 60.0

        r_m = (net_pnl / risk_usd) if risk_usd > 1e-9 else 0.0
        raw_r_m = (raw_pnl / risk_usd) if risk_usd > 1e-9 else 0.0

        raw_pnls.append(raw_pnl)
        net_pnls.append(net_pnl)
        r_mults.append(r_m)
        raw_r_mults.append(raw_r_m)
        hold_hrs.append(hold_h)
        trade_years.append(int(years[fill_bar]))
        if sig.tier == 7:
            t7_cnt += 1

        busy_until = exit_bar
        if e1_tp_cd_bars > 0 and (hit_tp_or_lock or max_fav >= 2.0 * rd):
            tp_cd_until[d] = max(tp_cd_until[d], exit_bar + e1_tp_cd_bars)

    n_tr = len(net_pnls)
    wins = sum(1 for x in net_pnls if x > 0)
    gp = sum(x for x in net_pnls if x > 0)
    gl = -sum(x for x in net_pnls if x < 0)
    rgp = sum(x for x in raw_pnls if x > 0)
    rgl = -sum(x for x in raw_pnls if x < 0)

    yr_net: Dict[int, float] = {}
    yr_raw: Dict[int, float] = {}
    for yr, npnl, rpnl in zip(trade_years, net_pnls, raw_pnls):
        yr_net[yr] = yr_net.get(yr, 0.0) + npnl
        yr_raw[yr] = yr_raw.get(yr, 0.0) + rpnl

    return {
        "N": n_tr,
        "T7_N": t7_cnt,
        "Win%": (wins / n_tr * 100.0) if n_tr else 0.0,
        "Raw$": float(sum(raw_pnls)),
        "Net$": float(sum(net_pnls)),
        "PF": (gp / gl) if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": (rgp / rgl) if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "AvgR": float(np.mean(r_mults)) if r_mults else 0.0,
        "RawAvgR": float(np.mean(raw_r_mults)) if raw_r_mults else 0.0,
        "MaxDD%": float(max_tot_dd),
        "AvgHoldH": float(np.mean(hold_hrs)) if hold_hrs else 0.0,
        "yr_net": yr_net,
        "yr_raw": yr_raw,
        "gp": gp,
        "gl": gl,
        "rgp": rgp,
        "rgl": rgl,
    }


def eval_tcont_row(
    bundle: dict,
    spec: AssetSpec,
    signals: List[TContSignal],
    name: str,
    group: str,
    base_row: Optional[dict] = None,
    base_shock_atr: Optional[float] = None,
    base_shock_bars: int = 0,
    e1_tp_cd_bars: int = 0,
) -> Tuple[dict, dict, dict]:
    tr_end = bundle["tr_end"]
    n = bundle["arrs"]["n"]
    tr = sim_tcont_portfolio(
        bundle, signals, spec, 0, tr_end, risk_pct=0.01,
        base_shock_atr=base_shock_atr, base_shock_bars=base_shock_bars, e1_tp_cd_bars=e1_tp_cd_bars,
    )
    oo = sim_tcont_portfolio(
        bundle, signals, spec, tr_end + 1, n - 2, risk_pct=0.01,
        base_shock_atr=base_shock_atr, base_shock_bars=base_shock_bars, e1_tp_cd_bars=e1_tp_cd_bars,
    )

    tot_n = tr["N"] + oo["N"]
    tot_t7 = tr["T7_N"] + oo["T7_N"]
    tot_wins = (tr["Win%"] / 100.0 * tr["N"]) + (oo["Win%"] / 100.0 * oo["N"])
    all_raw = tr["Raw$"] + oo["Raw$"]
    all_net = tr["Net$"] + oo["Net$"]
    max_dd = max(tr["MaxDD%"], oo["MaxDD%"])
    avg_hold = ((tr["AvgHoldH"] * tr["N"]) + (oo["AvgHoldH"] * oo["N"])) / tot_n if tot_n else 0.0
    avg_r = ((tr["AvgR"] * tr["N"]) + (oo["AvgR"] * oo["N"])) / tot_n if tot_n else 0.0

    all_gp = tr["gp"] + oo["gp"]
    all_gl = tr["gl"] + oo["gl"]
    all_pf = (all_gp / all_gl) if all_gl > 0 else (99.0 if all_gp > 0 else 0.0)
    all_rgp = tr["rgp"] + oo["rgp"]
    all_rgl = tr["rgl"] + oo["rgl"]
    all_rpf = (all_rgp / all_rgl) if all_rgl > 0 else (99.0 if all_rgp > 0 else 0.0)

    yr_all: Dict[int, float] = {}
    for y in range(2021, 2027):
        v = tr["yr_net"].get(y, 0.0) + oo["yr_net"].get(y, 0.0)
        if y in tr["yr_net"] or y in oo["yr_net"]:
            yr_all[y] = v
    pos_yrs = sum(1 for v in yr_all.values() if v > 0)
    tot_yrs = len(yr_all)
    both_pos = bool(tr["Net$"] > 0 and oo["Net$"] > 0)

    row: Dict[str, object] = {
        "Group": group,
        "Variant": name,
        "N": tot_n,
        "T7_N": tot_t7,
        "Win%": round((tot_wins / tot_n * 100.0) if tot_n else 0.0, 2),
        "TR_Raw$": round(tr["Raw$"], 2),
        "OOS_Raw$": round(oo["Raw$"], 2),
        "ALL_Raw$": round(all_raw, 2),
        "RawPF": round(all_rpf, 2),
        "TR_Net$": round(tr["Net$"], 2),
        "OOS_Net$": round(oo["Net$"], 2),
        "ALL_Net$": round(all_net, 2),
        "TR_PF": round(tr["PF"], 2),
        "OOS_PF": round(oo["PF"], 2),
        "PF": round(all_pf, 2),
        "TR_DD%": round(tr["MaxDD%"], 2),
        "OOS_DD%": round(oo["MaxDD%"], 2),
        "MaxDD%": round(max_dd, 2),
        "AvgHoldH": round(avg_hold, 2),
        "AvgR": round(avg_r, 3),
        "PosYrs": f"{pos_yrs}/{tot_yrs}",
        "BothPos": both_pos,
    }

    if base_row is not None:
        d_tr = float(row["TR_Net$"]) - float(base_row["TR_Net$"])
        d_oo = float(row["OOS_Net$"]) - float(base_row["OOS_Net$"])
        d_all = float(row["ALL_Net$"]) - float(base_row["ALL_Net$"])
        d_raw = float(row["ALL_Raw$"]) - float(base_row["ALL_Raw$"])
        d_dd = float(row["MaxDD%"]) - float(base_row["MaxDD%"])
        row.update({
            "dTR_Net$": round(d_tr, 2),
            "dOOS_Net$": round(d_oo, 2),
            "dALL_Net$": round(d_all, 2),
            "dALL_Raw$": round(d_raw, 2),
            "dDD%": round(d_dd, 2),
        })
        if both_pos and d_tr > 0 and d_oo > 0 and d_raw > 0 and d_dd <= 1.0:
            verdict = "ADOPT-CANDIDATE"
        elif both_pos and d_dd <= -1.0 and float(row["ALL_Net$"]) >= 0.90 * float(base_row["ALL_Net$"]):
            verdict = "PROP-SAFER"
        else:
            verdict = "REJECT"
        row["Verdict"] = verdict
    else:
        # Solo rating
        if both_pos and all_raw > 0 and all_net > 0 and max_dd <= 15.0:
            verdict = "SOLO-VALID"
        else:
            verdict = "REJECT"
        row.update({"dTR_Net$": 0.0, "dOOS_Net$": 0.0, "dALL_Net$": 0.0, "dALL_Raw$": 0.0, "dDD%": 0.0, "Verdict": verdict})

    return row, tr, oo


def to_tcont_sigs(sigs: List[V10Signal], eod_hm: int = 22 * 60 + 30) -> List[TContSignal]:
    return [
        TContSignal(
            bar=s.bar, direction=s.direction, entry_req=s.entry_req,
            is_limit=s.is_limit, sl_px=s.sl_px, tier=s.tier,
            custom_tp_px=s.custom_tp_px, custom_tp_rr=s.custom_tp_rr,
            sess_tag=s.sess_tag, exit_mode="POOL", lim_bars=24, eod_hm=eod_hm,
        )
        for s in sigs
    ]


def merge_t1_to_t7(base_sigs: List[TContSignal], tcont_sigs: List[TContSignal]) -> List[TContSignal]:
    by_bar: Dict[int, TContSignal] = {}
    for s in base_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    for s in tcont_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    return [by_bar[k] for k in sorted(by_bar)]


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")
    b = add_m15_emas(b)

    # ── Part A: Solo T_CONT Grid (Trigger x KER x Exit x EOD) ──
    solo_defs: List[TContConfig] = [
        # Trigger comparison on KER=0.35, STRUCT_TRAIL, 16:00 NY (1380)
        TContConfig(name="TC_C1_FVG_K35_ST", trigger="C1_FVG", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_50_K35_ST", trigger="C1_50", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C2_IDM_CLS_K35_ST", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C2_IDM_50_K35_ST", trigger="C2_IDM_LIM50", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C2_IDM_FVG_K35_ST", trigger="C2_IDM_FVG", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        # Exit mode comparison on C1_FVG and C2_IDM_CLS
        TContConfig(name="TC_C1_FVG_K35_POOL", trigger="C1_FVG", ker_min=0.35, exit_mode="POOL"),
        TContConfig(name="TC_C1_FVG_K35_2R", trigger="C1_FVG", ker_min=0.35, exit_mode="FIXED_2R"),
        TContConfig(name="TC_C1_FVG_K35_3R", trigger="C1_FVG", ker_min=0.35, exit_mode="FIXED_3R"),
        TContConfig(name="TC_C1_FVG_K35_STIMM", trigger="C1_FVG", ker_min=0.35, exit_mode="STRUCT_TRAIL_IMM"),
        TContConfig(name="TC_C1_FVG_K35_CH20", trigger="C1_FVG", ker_min=0.35, exit_mode="CHAND_20"),
        TContConfig(name="TC_C1_FVG_K35_CH25", trigger="C1_FVG", ker_min=0.35, exit_mode="CHAND_25"),
        TContConfig(name="TC_C1_FVG_K35_CH20P2", trigger="C1_FVG", ker_min=0.35, exit_mode="CHAND_20_POST2R"),
        TContConfig(name="TC_C2_IDM_K35_POOL", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="POOL"),
        TContConfig(name="TC_C2_IDM_K35_2R", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="FIXED_2R"),
        TContConfig(name="TC_C2_IDM_K35_CH20", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="CHAND_20"),
        TContConfig(name="TC_C2_IDM_K35_CH25", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="CHAND_25"),
        # KER sensitivity (0.30, 0.40) & KER12 & BOS8 & COMEX session & EOD 16:30 NY
        TContConfig(name="TC_C1_FVG_K30_ST", trigger="C1_FVG", ker_min=0.30, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_FVG_K40_ST", trigger="C1_FVG", ker_min=0.40, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_FVG_K30_POOL", trigger="C1_FVG", ker_min=0.30, exit_mode="POOL"),
        TContConfig(name="TC_C1_FVG_K30_CH25", trigger="C1_FVG", ker_min=0.30, exit_mode="CHAND_25"),
        TContConfig(name="TC_C1_FVG_KER12_K35_ST", trigger="C1_FVG", ker_len=12, ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_FVG_BOS8_K35_ST", trigger="C1_FVG", bos_len=8, ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_FVG_XAU_SESS_ST", trigger="C1_FVG", sess_spec="XAU_SPEC", ker_min=0.35, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C1_FVG_EOD1630_ST", trigger="C1_FVG", ker_min=0.35, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60 + 30),
        TContConfig(name="TC_C2_IDM_K30_ST", trigger="C2_IDM_CLS", ker_min=0.30, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C2_IDM_K40_ST", trigger="C2_IDM_CLS", ker_min=0.40, exit_mode="STRUCT_TRAIL"),
        TContConfig(name="TC_C2_IDM_K30_POOL", trigger="C2_IDM_CLS", ker_min=0.30, exit_mode="POOL"),
    ]

    solo_rows: List[dict] = []
    solo_sigs_map: Dict[str, List[TContSignal]] = {}
    solo_res_map: Dict[str, Tuple[dict, dict, dict]] = {}
    for tc in solo_defs:
        sigs = detect_tcont_signals(b, tc)
        solo_sigs_map[tc.name] = sigs
        row, tr, oo = eval_tcont_row(b, spec, sigs, tc.name, "SOLO")
        solo_rows.append(row)
        solo_res_map[tc.name] = (row, tr, oo)

    # Select top solo candidates (prioritize BothPos + highest Net$)
    top_solo = sorted(
        solo_rows,
        key=lambda r: (r["BothPos"], r["ALL_Net$"] if r["N"] >= 20 else -99999.0),
        reverse=True,
    )[:5]

    # ── Part B: Portfolio Merge onto BASE_V99 and BASE_V10 ──
    v99_cfg = V10Config(name="V99_BASE")
    v99_base_sigs = to_tcont_sigs(generate_v10_signals(b, v99_cfg))
    b99_row, b99_tr, b99_oo = eval_tcont_row(b, spec, v99_base_sigs, "BASE_V99", "PORT_V99")

    v10_cfg = V10Config(
        name="V10_BASE",
        ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,),
        ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    v10_raw = merge_v10_signals(
        generate_v10_signals(b, v10_cfg),
        detect_session_rev_scalp(b, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC"),
    )
    v10_base_sigs = to_tcont_sigs(v10_raw)
    b10_row, b10_tr, b10_oo = eval_tcont_row(
        b, spec, v10_base_sigs, "BASE_V10", "PORT_V10",
        base_shock_atr=2.5, base_shock_bars=2,
    )

    port_v99_rows = [b99_row]
    port_v10_rows = [b10_row]
    port_res_map: Dict[str, Tuple[dict, dict, dict]] = {"BASE_V99": (b99_row, b99_tr, b99_oo), "BASE_V10": (b10_row, b10_tr, b10_oo)}

    for cand in top_solo:
        cnm = str(cand["Variant"])
        csigs = solo_sigs_map[cnm]
        m99 = merge_t1_to_t7(v99_base_sigs, csigs)
        r99, tr99, oo99 = eval_tcont_row(b, spec, m99, f"V99+{cnm}", "PORT_V99", base_row=b99_row)
        port_v99_rows.append(r99)

        m10 = merge_t1_to_t7(v10_base_sigs, csigs)
        r10, tr10, oo10 = eval_tcont_row(
            b, spec, m10, f"V10+{cnm}", "PORT_V10", base_row=b10_row,
            base_shock_atr=2.5, base_shock_bars=2,
        )
        port_v10_rows.append(r10)
        port_res_map[f"V10+{cnm}"] = (r10, tr10, oo10)

    df_solo = pd.DataFrame(solo_rows)
    df_p99 = pd.DataFrame(port_v99_rows)
    df_p10 = pd.DataFrame(port_v10_rows)

    cols_s = [
        "Variant", "N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF",
        "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "AvgR", "PosYrs", "BothPos", "Verdict"
    ]
    cols_p = [
        "Variant", "N", "T7_N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF",
        "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "AvgR", "PosYrs", "BothPos",
        "dTR_Net$", "dOOS_Net$", "dALL_Net$", "dALL_Raw$", "dDD%", "Verdict"
    ]

    print("\n=== FAZ 7 SOLO T_CONT RESULTS ===")
    print(df_solo[cols_s].to_string(index=False))
    print("\n=== FAZ 7 PORTFOLIO MERGE ON BASE_V99 ===")
    print(df_p99[cols_p].to_string(index=False))
    print("\n=== FAZ 7 PORTFOLIO MERGE ON BASE_V10 ===")
    print(df_p10[cols_p].to_string(index=False))

    yr_rows = []
    yr_list = [("BASE_V10", b10_tr, b10_oo)]
    for cand in top_solo[:3]:
        cnm = str(cand["Variant"])
        _, st, so = solo_res_map[cnm]
        yr_list.append((f"SOLO_{cnm}", st, so))
        _, pt, po = port_res_map[f"V10+{cnm}"]
        yr_list.append((f"V10+{cnm}", pt, po))
    for nm, td, od in yr_list:
        rec = {"Variant": nm}
        for y in range(2021, 2027):
            net_y = td["yr_net"].get(y, 0.0) + od["yr_net"].get(y, 0.0)
            raw_y = td["yr_raw"].get(y, 0.0) + od["yr_raw"].get(y, 0.0)
            rec[f"{y}_Net"] = f"${net_y:,.0f}"
            rec[f"{y}_Raw"] = f"${raw_y:,.0f}"
        yr_rows.append(rec)
    df_yr = pd.DataFrame(yr_rows)

    now_str = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M")
    md_parts = [
        f"<!-- Tarih / Saat: {now_str} (+03:00) -->",
        "# V10 Faz 7 — Tek Yönlü Trend Günleri İçin `T_CONT` (BOS + IDM + Swing Intraday Trailing) (XAUUSD M15)",
        "",
        "- **Kapsam:** `XAUUSD M15`, `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, `$10,000` ayrı başlangıç sermayesi, `%1.0` risk, sıfır lookahead (aynı bar SL önce).",
        "- **Rejim Kapısı (0 ek `security`):** `4H |EMA20-EMA50| >= 0.25*4H_ATR + eğim`, M15 `EMA20/50` hizası, `KER(10/12) >= 0.30/0.35/0.40`, `day_rng < 0.75 * ADR(14)`, `London + NY/COMEX`.",
        "",
        "## 1. Tekil (`SOLO`) `T_CONT` Sonuçları (`C1` BOS+FVG/%50 vs `C2` IDM Sweep × `X1/X2/X3`)",
        "",
        df_to_md(df_solo[cols_s]),
        "",
        "## 2. Çakışmasız Portföy Birleşimi (`BASE_V99` Üzerinde)",
        "",
        df_to_md(df_p99[cols_p]),
        "",
        "## 3. Çakışmasız Portföy Birleşimi (`BASE_V10` Üzerinde)",
        "",
        df_to_md(df_p10[cols_p]),
        "",
        "## 4. Yıllık Kırılım (`2021–2026`)",
        "",
        df_to_md(df_yr),
        "",
    ]
    REPORT_PATH.write_text("\n".join(md_parts), encoding="utf-8")
    print(f"\nReport written to: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
