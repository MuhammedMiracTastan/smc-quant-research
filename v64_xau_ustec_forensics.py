# Tarih / Saat: 2026-11-27 17:58 (+03:00)
"""
SMC Bot V6.4 Failure Forensics + XAUUSD M5 Refinement + USTEC NY Cash Open Study
- Section A: Hard quantitative root-cause diagnostics (Friction % of 1R, hourly USTEC profile, XAUUSD breakdown)
- Section B: XAUUSD M5 V6.4 Single-Factor Ablation (Train 2021-2023) -> Single-shot Blind OOS (2024-2026)
- Section C: USTEC NY Cash Open (15:30-19:30 server) Study (Train 2022-2023 -> Blind OOS 2024-2026)
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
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
    OOS_END,
    OOS_START,
    TRAIN_START,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v63_m5_mtf_research import M5Trade, load_m5_mtf_dataset, m5_min_sl_price, summarize_m5  # noqa: E402

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v64_xau_ustec_report.md"


@dataclass(frozen=True)
class XauConfig:
    name: str
    use_d1_align: bool = False
    sessions: str = "LDN_NY"          # LDN_NY | NY_ONLY | LDN_ONLY
    entry_mode: str = "EDGE"          # EDGE | CE50
    min_sl_usd: float = 1.50
    be_trig: float = 1.0
    trail_trig: float = 1.5
    trail_mult: float = 2.0
    daily_eod: bool = True
    risk_pct: float = 0.005


def slice_for_window(df: pd.DataFrame, start_ts: pd.Timestamp, end_ts: pd.Timestamp) -> pd.DataFrame:
    times = df["time"]
    idx0 = int(times.searchsorted(start_ts, side="left"))
    idx1 = int(times.searchsorted(end_ts, side="right"))
    lo = max(0, idx0 - 300)
    hi = min(len(df), idx1 + 2)
    return df.iloc[lo:hi].reset_index(drop=True)


def run_xau_sim(
    df_full: pd.DataFrame,
    spec: AssetSpec,
    cfg: XauConfig,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    df = slice_for_window(df_full, start_ts, end_ts)
    n = len(df)
    if n < 50:
        return [], summarize_m5([])

    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    sw_hi6 = df["sw_hi6"].astype(float).tolist()
    sw_lo6 = df["sw_lo6"].astype(float).tolist()
    bull_fvg = df["bull_fvg"].astype(bool).tolist()
    bear_fvg = df["bear_fvg"].astype(bool).tolist()
    bf_top = df["bull_fvg_top"].astype(float).tolist()
    bf_bot = df["bull_fvg_bot"].astype(float).tolist()
    sf_top = df["bear_fvg_top"].astype(float).tolist()
    sf_bot = df["bear_fvg_bot"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h1_hi12 = df["h1_sw_hi12"].astype(float).tolist()
    h1_lo12 = df["h1_sw_lo12"].astype(float).tolist()
    h4_c = df["h4_close"].astype(float).tolist()
    h4_e50 = df["h4_ema50"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_slp = df["h4_slope"].astype(float).tolist()
    d1_c = df["d1_close"].astype(float).tolist()
    d1_e50 = df["d1_ema50"].astype(float).tolist()
    pdh = df["pdh"].astype(float).tolist()
    pdl = df["pdl"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    balance_ecn = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

    in_pos = False
    pos_dir = 0
    pos_sess = ""
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_lots = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_max_fav = 0.0
    init_risk_usd = 0.0

    pending_limit: Optional[Tuple[int, float, float, int, str]] = None
    cur_date = -1
    asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
    ldn_hi, ldn_lo, ldn_ready = -1.0, 1e18, False
    ldn_trades = 0
    ny_trades = 0
    armed_bull_until, armed_bull_anchor = -1, 1e18
    armed_bear_until, armed_bear_anchor = -1, -1.0
    trades: List[M5Trade] = []

    def calc_sl(direction: int, lim_px: float, anchor_ext: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        min_sl = max(1.20 * atr_v, cfg.min_sl_usd)
        max_sl = max(4.00 * atr_v, min_sl * 1.30)
        buf = 0.20 * atr_v
        dist = (lim_px - (anchor_ext - buf)) if direction == 1 else ((anchor_ext + buf) - lim_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (lim_px - dist) if direction == 1 else (lim_px + dist)

    def close_tr(exit_px: float, idx: int, reason: str) -> None:
        nonlocal in_pos, balance_ecn, peak_eq_ecn, max_dd_ecn
        ts_in = pos_entry_time
        ts_out = times[idx]
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * pos_lots
        sp_c = pos_sp_px * spec.usd_per_unit * pos_lots
        slp_c = 2.0 * spec.slippage_price * spec.usd_per_unit * pos_lots
        raw_p = gross - sp_c - slp_c
        comm = spec.comm_per_lot * pos_lots
        swap = 0.0
        if not cfg.daily_eod:
            nights = max(0, (ts_out.normalize() - ts_in.normalize()).days)
            swap = nights * 0.015 * init_risk_usd
        raw_p -= swap
        ecn_p = raw_p - comm
        balance_ecn += ecn_p
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd > max_dd_ecn:
            max_dd_ecn = dd
        trades.append(
            M5Trade(
                symbol=spec.symbol,
                model=cfg.name,
                exit_mode="XAU_E2",
                direction=pos_dir,
                session=pos_sess,
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots,
                raw_pnl=raw_p,
                ecn_pnl=ecn_p,
                r_ecn=ecn_p / init_risk_usd if init_risk_usd > 0 else 0.0,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int, sess_tag: str) -> bool:
        nonlocal in_pos, pos_dir, pos_sess, pos_entry, pos_sl, pos_init_sl, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk_usd
        nonlocal ldn_trades, ny_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * spec.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        eff_risk = cfg.risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
        risk_usd = risk_base * eff_risk
        lots = round(np.floor((risk_usd / (sl_dist * spec.usd_per_unit)) / 0.01 + 1e-9) * 0.01, 2)
        if lots < 0.01:
            if 0.01 * sl_dist * spec.usd_per_unit > risk_usd * 1.5:
                return False
            lots = 0.01
        in_pos = True
        pos_dir = direction
        pos_sess = sess_tag
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk_usd = sl_dist * spec.usd_per_unit * lots
        if sess_tag == "LDN":
            ldn_trades += 1
        else:
            ny_trades += 1
        return True

    for i in range(30, n - 1):
        t_i = times[i]
        d_i = dates[i]
        h_i = hours[i]
        m_i = mins[i]
        dow_i = dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
            ldn_hi, ldn_lo, ldn_ready = -1.0, 1e18, False
            ldn_trades = 0
            ny_trades = 0
            armed_bull_until, armed_bear_until = -1, -1
            pending_limit = None

        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp, p_sess = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_tr(1, p_lim, p_sl, i, p_sess)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_tr(-1, p_lim, p_sl, i, p_sess)
                        pending_limit = None

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots - (
                pos_sp_px * spec.usd_per_unit + spec.comm_per_lot
            ) * pos_lots
            eq_w = balance_ecn + float_w
            dd_i = (peak_eq_ecn - eq_w) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_i > max_dd_ecn:
                max_dd_ecn = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            if hit_sl:
                rsn = "BE" if (pos_be_done and abs(pos_sl - pos_entry) <= 15.0 * spec.point) else (
                    "TRAIL" if pos_be_done else "SL"
                )
                close_tr(pos_sl, i, rsn)
            else:
                eod_hit = (
                    (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30)))
                    or (cfg.daily_eod and (h_i > 21 or (h_i == 21 and m_i >= 45)))
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD" if cfg.daily_eod else "FRI_EOD")
                else:
                    init_dist = abs(pos_entry - pos_init_sl)
                    atr_v = atrs[i]
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= cfg.be_trig:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= cfg.trail_trig and np.isfinite(atr_v):
                            tr_px = pos_max_fav - cfg.trail_mult * atr_v
                            if tr_px > pos_sl:
                                pos_sl = tr_px
                    else:
                        if lows[i] < pos_max_fav:
                            pos_max_fav = lows[i]
                        fav_r = (pos_entry - pos_max_fav) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= cfg.be_trig:
                            be_px = pos_entry - 5.0 * spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= cfg.trail_trig and np.isfinite(atr_v):
                            tr_px = pos_max_fav + cfg.trail_mult * atr_v
                            if tr_px < pos_sl:
                                pos_sl = tr_px

        # Causal session boxes
        if 0 <= h_i < 8:
            if asia_hi < 0 or highs[i] > asia_hi:
                asia_hi = highs[i]
            if lows[i] < asia_lo:
                asia_lo = lows[i]
        elif h_i >= 8 and asia_hi > 0:
            asia_ready = True

        if 8 <= h_i < 14:
            if ldn_hi < 0 or highs[i] > ldn_hi:
                ldn_hi = highs[i]
            if lows[i] < ldn_lo:
                ldn_lo = lows[i]
        elif h_i >= 14 and ldn_hi > 0:
            ldn_ready = True

        if not in_range or in_pos or pending_limit is not None:
            continue

        eod_cut = (dow_i == 4 and (h_i > 19 or (h_i == 19 and m_i >= 30))) or (
            h_i > 20 or (h_i == 20 and m_i >= 45)
        )
        if eod_cut:
            continue

        atr_i = atrs[i]
        if not (
            np.isfinite(atr_i)
            and atr_i > 0.0
            and np.isfinite(h4_c[i])
            and np.isfinite(h4_e50[i])
            and np.isfinite(h4_e200[i])
            and np.isfinite(h1_lo12[i])
            and np.isfinite(pdl[i])
        ):
            continue

        h4_bull = (h4_c[i] > h4_e50[i]) and (h4_e50[i] > h4_e200[i]) and (h4_slp[i] > 0.0)
        h4_bear = (h4_c[i] < h4_e50[i]) and (h4_e50[i] < h4_e200[i]) and (h4_slp[i] < 0.0)
        if cfg.use_d1_align:
            if not (np.isfinite(d1_c[i]) and np.isfinite(d1_e50[i])):
                continue
            h4_bull = h4_bull and (d1_c[i] > d1_e50[i])
            h4_bear = h4_bear and (d1_c[i] < d1_e50[i])

        in_ldn = (cfg.sessions in ("LDN_NY", "LDN_ONLY")) and ((h_i == 8 and m_i >= 30) or (9 <= h_i < 12))
        ny_end = 19 if cfg.sessions == "NY_ONLY" else 18
        in_ny = (cfg.sessions in ("LDN_NY", "NY_ONLY")) and ((h_i == 14 and m_i >= 30) or (15 <= h_i < ny_end))

        if not (in_ldn or in_ny):
            continue
        sess_tag = "LDN" if in_ldn else "NY"
        if (sess_tag == "LDN" and ldn_trades >= 1) or (sess_tag == "NY" and ny_trades >= 1):
            continue

        sweep_lo = (lows[i] < h1_lo12[i]) or (lows[i] < pdl[i]) or (asia_ready and lows[i] < asia_lo) or (ldn_ready and lows[i] < ldn_lo)
        sweep_hi = (highs[i] > h1_hi12[i]) or (highs[i] > pdh[i]) or (asia_ready and highs[i] > asia_hi) or (ldn_ready and highs[i] > ldn_hi)

        if h4_bull and sweep_lo:
            armed_bull_anchor = lows[i] if i > armed_bull_until else min(armed_bull_anchor, lows[i])
            armed_bull_until = i + 12
        if h4_bear and sweep_hi:
            armed_bear_anchor = highs[i] if i > armed_bear_until else max(armed_bear_anchor, highs[i])
            armed_bear_until = i + 12

        a_lo = min(lows[max(0, i - 5) : i + 1])
        a_hi = max(highs[max(0, i - 5) : i + 1])

        if h4_bull and (i <= armed_bull_until) and np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i] and bull_fvg[i]:
            lim = 0.5 * (bf_top[i] + bf_bot[i]) if cfg.entry_mode == "CE50" else bf_top[i]
            sl_p = calc_sl(1, lim, min(armed_bull_anchor, a_lo), atr_i)
            if sl_p is not None and sl_p < lim:
                pending_limit = (1, lim, sl_p, i + 6, sess_tag)
                armed_bull_until = -1
        elif h4_bear and (i <= armed_bear_until) and np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i] and bear_fvg[i]:
            lim = 0.5 * (sf_top[i] + sf_bot[i]) if cfg.entry_mode == "CE50" else sf_bot[i]
            sl_p = calc_sl(-1, lim, max(armed_bear_anchor, a_hi), atr_i)
            if sl_p is not None and sl_p > lim:
                pending_limit = (-1, lim, sl_p, i + 6, sess_tag)
                armed_bear_until = -1

    return trades, summarize_m5(trades, max_dd_ecn)


def run_ustec_ny_sim(
    df_full: pd.DataFrame,
    spec: AssetSpec,
    strat: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.005,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    df = slice_for_window(df_full, start_ts, end_ts)
    n = len(df)
    if n < 50:
        return [], summarize_m5([])

    nq_spec = replace(spec, slippage_price=0.5)  # realistic 0.5 index pt slippage during NY Cash Open
    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    bodies = df["body"].astype(float).tolist()
    cp_bull = df["cp_bull"].astype(float).tolist()
    cp_bear = df["cp_bear"].astype(float).tolist()
    sw_hi6 = df["sw_hi6"].astype(float).tolist()
    sw_lo6 = df["sw_lo6"].astype(float).tolist()
    bull_fvg = df["bull_fvg"].astype(bool).tolist()
    bear_fvg = df["bear_fvg"].astype(bool).tolist()
    bf_top = df["bull_fvg_top"].astype(float).tolist()
    sf_bot = df["bear_fvg_bot"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h1_hi12 = df["h1_sw_hi12"].astype(float).tolist()
    h1_lo12 = df["h1_sw_lo12"].astype(float).tolist()
    h4_c = df["h4_close"].astype(float).tolist()
    h4_e50 = df["h4_ema50"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_slp = df["h4_slope"].astype(float).tolist()
    pdh = df["pdh"].astype(float).tolist()
    pdl = df["pdl"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    balance_ecn = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

    in_pos = False
    pos_dir = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_tp = np.nan
    pos_lots = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_max_fav = 0.0
    init_risk_usd = 0.0

    pending_mkt: Optional[Tuple[int, float]] = None
    pending_lim: Optional[Tuple[int, float, float, int]] = None

    cur_date = -1
    pre_ny_hi, pre_ny_lo, pre_ny_ready = -1.0, 1e18, False
    orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
    ny_trades = 0
    armed_bull_until, armed_bull_anchor = -1, 1e18
    armed_bear_until, armed_bear_anchor = -1, -1.0
    trades: List[M5Trade] = []

    def calc_nq_sl(direction: int, entry_px: float, anchor_ext: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        min_sl = max(1.20 * atr_v, 15.0)
        max_sl = max(4.50 * atr_v, min_sl * 1.40)
        buf = 0.20 * atr_v
        dist = (entry_px - (anchor_ext - buf)) if direction == 1 else ((anchor_ext + buf) - entry_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (entry_px - dist) if direction == 1 else (entry_px + dist)

    def close_tr(exit_px: float, idx: int, reason: str, lim_exit: bool = False) -> None:
        nonlocal in_pos, balance_ecn, peak_eq_ecn, max_dd_ecn
        ts_in, ts_out = pos_entry_time, times[idx]
        ex_slip = 0.0 if lim_exit else nq_spec.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * nq_spec.usd_per_unit * pos_lots
        raw_p = gross - (pos_sp_px + nq_spec.slippage_price + ex_slip) * nq_spec.usd_per_unit * pos_lots
        ecn_p = raw_p - nq_spec.comm_per_lot * pos_lots
        balance_ecn += ecn_p
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd > max_dd_ecn:
            max_dd_ecn = dd
        trades.append(
            M5Trade(
                symbol=nq_spec.symbol,
                model=strat,
                exit_mode="NQ_NY",
                direction=pos_dir,
                session="NY_CASH",
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots,
                raw_pnl=raw_p,
                ecn_pnl=ecn_p,
                r_ecn=ecn_p / init_risk_usd if init_risk_usd > 0 else 0.0,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk_usd, ny_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * nq_spec.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
        risk_usd = risk_base * eff_risk
        lots = round(np.floor((risk_usd / (sl_dist * nq_spec.usd_per_unit)) / 0.01 + 1e-9) * 0.01, 2)
        if lots < 0.01:
            if 0.01 * sl_dist * nq_spec.usd_per_unit > risk_usd * 1.5:
                return False
            lots = 0.01
        in_pos = True
        pos_dir = direction
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_tp = (entry_px + direction * 2.5 * sl_dist) if strat == "NQ3a_NY_JUDAS_RR25" else np.nan
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk_usd = sl_dist * nq_spec.usd_per_unit * lots
        ny_trades += 1
        return True

    for i in range(30, n - 1):
        t_i, d_i, h_i, m_i, dow_i = times[i], dates[i], hours[i], mins[i], dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            pre_ny_hi, pre_ny_lo, pre_ny_ready = -1.0, 1e18, False
            orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
            ny_trades = 0
            armed_bull_until, armed_bear_until = -1, -1
            pending_mkt, pending_lim = None, None

        if pending_mkt is not None and not in_pos and in_range:
            p_dir, p_anch = pending_mkt
            pending_mkt = None
            sl_p = calc_nq_sl(p_dir, opens[i], p_anch, atrs[i - 1])
            if sl_p is not None:
                open_tr(p_dir, opens[i], sl_p, i)

        if pending_lim is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp = pending_lim
            if i > p_exp:
                pending_lim = None
            else:
                if (p_dir == 1 and lows[i] <= p_sl) or (p_dir == -1 and highs[i] >= p_sl):
                    pending_lim = None
                elif lows[i] <= p_lim <= highs[i]:
                    open_tr(p_dir, p_lim, p_sl, i)
                    pending_lim = None

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * nq_spec.usd_per_unit * pos_lots - (
                pos_sp_px * nq_spec.usd_per_unit + nq_spec.comm_per_lot
            ) * pos_lots
            eq_w = balance_ecn + float_w
            dd_i = (peak_eq_ecn - eq_w) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_i > max_dd_ecn:
                max_dd_ecn = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = np.isfinite(pos_tp) and ((highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp))
            if hit_sl:
                close_tr(pos_sl, i, "TRAIL" if pos_be_done else "SL")
            elif hit_tp:
                close_tr(pos_tp, i, "TP25", lim_exit=True)
            else:
                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD")
                else:
                    init_dist = abs(pos_entry - pos_init_sl)
                    atr_v = atrs[i]
                    use_trail = strat != "NQ3a_NY_JUDAS_RR25"
                    tr_mult = 2.5 if strat == "NQ2_ORB_FVG_CONT" else 2.0
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry + 5.0 * nq_spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            tr_px = pos_max_fav - tr_mult * atr_v
                            if tr_px > pos_sl:
                                pos_sl = tr_px
                    else:
                        if lows[i] < pos_max_fav:
                            pos_max_fav = lows[i]
                        fav_r = (pos_entry - pos_max_fav) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry - 5.0 * nq_spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            tr_px = pos_max_fav + tr_mult * atr_v
                            if tr_px < pos_sl:
                                pos_sl = tr_px

        # Pre-NY box: 08:00 - 15:25; ORB box: 16:30 - 16:45 (3 M5 bars around US Cash Open)
        if (8 <= h_i < 15) or (h_i == 15 and m_i < 30):
            if pre_ny_hi < 0 or highs[i] > pre_ny_hi:
                pre_ny_hi = highs[i]
            if lows[i] < pre_ny_lo:
                pre_ny_lo = lows[i]
        elif (h_i == 15 and m_i >= 30) or h_i >= 16:
            if pre_ny_hi > 0:
                pre_ny_ready = True

        if h_i == 16 and 30 <= m_i < 45:
            if orb_hi < 0 or highs[i] > orb_hi:
                orb_hi = highs[i]
            if lows[i] < orb_lo:
                orb_lo = lows[i]
        elif (h_i == 16 and m_i >= 45) or h_i >= 17:
            if orb_hi > 0:
                orb_ready = True

        if not in_range or in_pos or pending_mkt is not None or pending_lim is not None or ny_trades >= 1:
            continue

        # Active NY Cash Open window: 15:30 - 19:30 server
        in_ny_win = (h_i == 15 and m_i >= 30) or (16 <= h_i < 19) or (h_i == 19 and m_i <= 30)
        if not in_ny_win:
            continue

        atr_i = atrs[i]
        if not (
            np.isfinite(atr_i)
            and atr_i > 0.0
            and np.isfinite(h4_c[i])
            and np.isfinite(h4_e50[i])
            and np.isfinite(h4_e200[i])
            and np.isfinite(h1_lo12[i])
            and np.isfinite(pdl[i])
        ):
            continue

        h4_bull = (h4_c[i] > h4_e50[i]) and (h4_e50[i] > h4_e200[i]) and (h4_slp[i] > 0.0)
        h4_bear = (h4_c[i] < h4_e50[i]) and (h4_e50[i] < h4_e200[i]) and (h4_slp[i] < 0.0)

        if strat == "NQ1_NY_CHOCH_FVG":
            sw_lo = (lows[i] < h1_lo12[i]) or (lows[i] < pdl[i]) or (pre_ny_ready and lows[i] < pre_ny_lo)
            sw_hi = (highs[i] > h1_hi12[i]) or (highs[i] > pdh[i]) or (pre_ny_ready and highs[i] > pre_ny_hi)
            if h4_bull and sw_lo:
                armed_bull_anchor = lows[i] if i > armed_bull_until else min(armed_bull_anchor, lows[i])
                armed_bull_until = i + 12
            if h4_bear and sw_hi:
                armed_bear_anchor = highs[i] if i > armed_bear_until else max(armed_bear_anchor, highs[i])
                armed_bear_until = i + 12

            a_lo = min(lows[max(0, i - 5) : i + 1])
            a_hi = max(highs[max(0, i - 5) : i + 1])
            if h4_bull and i <= armed_bull_until and np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i] and bull_fvg[i]:
                sl_p = calc_nq_sl(1, bf_top[i], min(armed_bull_anchor, a_lo), atr_i)
                if sl_p is not None and sl_p < bf_top[i]:
                    pending_lim = (1, bf_top[i], sl_p, i + 6)
                    armed_bull_until = -1
            elif h4_bear and i <= armed_bear_until and np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i] and bear_fvg[i]:
                sl_p = calc_nq_sl(-1, sf_bot[i], max(armed_bear_anchor, a_hi), atr_i)
                if sl_p is not None and sl_p > sf_bot[i]:
                    pending_lim = (-1, sf_bot[i], sl_p, i + 6)
                    armed_bear_until = -1

        elif strat == "NQ2_ORB_FVG_CONT":
            after_orb = (h_i == 16 and m_i >= 45) or (17 <= h_i <= 19)
            if after_orb and orb_ready:
                a_lo = min(lows[max(0, i - 4) : i + 1])
                a_hi = max(highs[max(0, i - 4) : i + 1])
                if h4_bull and bull_fvg[i] and closes[i] > orb_hi:
                    sl_p = calc_nq_sl(1, bf_top[i], a_lo, atr_i)
                    if sl_p is not None and sl_p < bf_top[i]:
                        pending_lim = (1, bf_top[i], sl_p, i + 6)
                elif h4_bear and bear_fvg[i] and closes[i] < orb_lo:
                    sl_p = calc_nq_sl(-1, sf_bot[i], a_hi, atr_i)
                    if sl_p is not None and sl_p > sf_bot[i]:
                        pending_lim = (-1, sf_bot[i], sl_p, i + 6)

        elif strat in ("NQ3a_NY_JUDAS_RR25", "NQ3b_NY_JUDAS_TRAIL"):
            if pre_ny_ready and (h_i < 18) and bodies[i] >= 0.45 * atr_i:
                if h4_bull and lows[i] < pre_ny_lo and closes[i] > pre_ny_lo and closes[i] > opens[i] and cp_bull[i] >= 0.65:
                    pending_mkt = (1, lows[i])
                elif h4_bear and highs[i] > pre_ny_hi and closes[i] < pre_ny_hi and closes[i] < opens[i] and cp_bear[i] >= 0.65:
                    pending_mkt = (-1, highs[i])

    return trades, summarize_m5(trades, max_dd_ecn)


def compute_friction_forensics(datasets: Dict[str, pd.DataFrame], specs: Dict[str, AssetSpec]) -> pd.DataFrame:
    rows = []
    for sym, df in datasets.items():
        sp = specs[sym]
        med_atr = float(df["atr14"].dropna().median())
        med_sp_pts = float(df["spread_pts"].median())
        med_sp_px = med_sp_pts * sp.point
        typ_sl = max(1.20 * med_atr, m5_min_sl_price(sp))
        risk_usd = 50.0  # 0.5% on $10,000
        lots = max(0.01, round(risk_usd / (typ_sl * sp.usd_per_unit), 2))
        sp_cost = med_sp_px * sp.usd_per_unit * lots
        slp_cost = 2.0 * sp.slippage_price * sp.usd_per_unit * lots
        comm_cost = sp.comm_per_lot * lots
        tot_fric = sp_cost + slp_cost + comm_cost
        rows.append(
            {
                "Symbol": sym,
                "Med_M5_ATR": med_atr,
                "Med_Spread_Pts": med_sp_pts,
                "Spread/ATR_%": (med_sp_px / med_atr * 100.0) if med_atr > 0 else 0.0,
                "Typical_SL": typ_sl,
                "Lots(@$50)": lots,
                "Spread_$": sp_cost,
                "Slip_2x_$": slp_cost,
                "ECN_Comm_$": comm_cost,
                "Total_Cost_$": tot_fric,
                "Friction_%_of_1R": tot_fric / risk_usd * 100.0,
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6.4 Forensics + XAU/USTEC Study")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    specs = discover_assets(args.data_dir)
    datasets: Dict[str, pd.DataFrame] = {}
    valid_specs: Dict[str, AssetSpec] = {}
    for sym, sp in specs.items():
        df = load_m5_mtf_dataset(args.data_dir, sp)
        if df is not None and len(df) > 500:
            datasets[sym] = df
            valid_specs[sym] = sp
            print(f"[DATA] {sym:8s}: {len(df):,} M5 bars ({df['time'].iloc[0]} -> {df['time'].iloc[-1]})")

    train_end = OOS_START - pd.Timedelta(minutes=1)

    # ======================================================================
    # SECTION A: QUANTITATIVE FAILURE FORENSICS
    # ======================================================================
    fric_df = compute_friction_forensics(datasets, valid_specs)
    print("\n=== SECTION A1: M5 COST / FRICTION % OF 1R ($50 RISK = 0.5%) ===")
    print(fric_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    ustec_hourly_df = pd.DataFrame()
    if "USTEC" in datasets:
        udf = datasets["USTEC"].copy()
        udf["sp_px"] = udf["spread_pts"] * valid_specs["USTEC"].point
        ustec_hourly_df = (
            udf.groupby("hour")
            .agg(
                Mean_M5_ATR=("atr14", "mean"),
                Mean_TickVol=("tick_volume", "mean"),
                Mean_Spread_Pts=("sp_px", "mean"),
            )
            .reset_index()
        )
        ustec_hourly_df["Spread/ATR_%"] = ustec_hourly_df["Mean_Spread_Pts"] / ustec_hourly_df["Mean_M5_ATR"] * 100.0
        print("\n=== SECTION A2: USTEC HOURLY LIQUIDITY & SPREAD/ATR PROFILE ===")
        print(ustec_hourly_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    # ======================================================================
    # SECTION B: XAUUSD M5 V6.4 SINGLE-FACTOR ABLATION (0.50% RISK)
    # ======================================================================
    xau_df = datasets["XAUUSD"]
    xau_spec = valid_specs["XAUUSD"]
    xau_configs = [
        XauConfig(name="XAU_BASE"),
        XauConfig(name="XAU_H1_D1_ALIGN", use_d1_align=True),
        XauConfig(name="XAU_H2_NY_ONLY", sessions="NY_ONLY"),
        XauConfig(name="XAU_H3_LDN_ONLY", sessions="LDN_ONLY"),
        XauConfig(name="XAU_H4_FVG_CE50", entry_mode="CE50"),
        XauConfig(name="XAU_H5_SL_FLOOR250", min_sl_usd=2.50),
        XauConfig(name="XAU_H6_TRAIL25_BE12", be_trig=1.2, trail_trig=1.8, trail_mult=2.5),
        XauConfig(name="XAU_H7_FRI_SWING", daily_eod=False),
    ]

    xau_tr_rows = []
    xau_tr_map: Dict[str, Dict[str, float]] = {}
    xau_base_trs: List[M5Trade] = []
    for cfg in xau_configs:
        trs, m = run_xau_sim(xau_df, xau_spec, cfg, TRAIN_START, train_end)
        if cfg.name == "XAU_BASE":
            xau_base_trs = trs
        xau_tr_map[cfg.name] = m
        xau_tr_rows.append({"Config": cfg.name, **m})

    xau_tr_df = pd.DataFrame(xau_tr_rows).sort_values(["ecn_pf", "ecn_net"], ascending=[False, False]).reset_index(drop=True)
    print("\n=== SECTION B1: XAUUSD TRAIN (2021-2023) V6.4 ABLATION (0.50% RISK) ===")
    print(xau_tr_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    bdf = pd.DataFrame([t.__dict__ for t in xau_base_trs])
    bdf["dir_str"] = np.where(bdf["direction"] == 1, "BUY", "SELL")
    diag_lines = []
    for col in ("dir_str", "session", "reason"):
        g = bdf.groupby(col).agg(trades=("ecn_pnl", "count"), win_pct=("ecn_pnl", lambda s: (s > 0).mean() * 100.0), ecn_net=("ecn_pnl", "sum"), avg_r=("r_ecn", "mean")).reset_index()
        diag_lines.append(f"\n--- XAU_BASE TRAIN BY {col.upper()} ---\n" + g.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n".join(diag_lines))

    # Assemble Train-only XAU_BEST_TRAIN
    base_pf = xau_tr_map["XAU_BASE"]["ecn_pf"]
    best_sess = "LDN_NY"
    best_sess_pf = base_pf
    for s_cfg, s_val in [("XAU_H2_NY_ONLY", "NY_ONLY"), ("XAU_H3_LDN_ONLY", "LDN_ONLY")]:
        if xau_tr_map[s_cfg]["ecn_pf"] > best_sess_pf and xau_tr_map[s_cfg]["trades"] >= 50:
            best_sess_pf = xau_tr_map[s_cfg]["ecn_pf"]
            best_sess = s_val

    xau_best = XauConfig(
        name="XAU_BEST_TRAIN",
        use_d1_align=(xau_tr_map["XAU_H1_D1_ALIGN"]["ecn_pf"] > base_pf and xau_tr_map["XAU_H1_D1_ALIGN"]["trades"] >= 60),
        sessions=best_sess,
        entry_mode="CE50" if (xau_tr_map["XAU_H4_FVG_CE50"]["ecn_pf"] > base_pf and xau_tr_map["XAU_H4_FVG_CE50"]["trades"] >= 60) else "EDGE",
        min_sl_usd=2.50 if (xau_tr_map["XAU_H5_SL_FLOOR250"]["ecn_pf"] > base_pf and xau_tr_map["XAU_H5_SL_FLOOR250"]["trades"] >= 60) else 1.50,
        be_trig=1.2 if xau_tr_map["XAU_H6_TRAIL25_BE12"]["ecn_pf"] > base_pf else 1.0,
        trail_trig=1.8 if xau_tr_map["XAU_H6_TRAIL25_BE12"]["ecn_pf"] > base_pf else 1.5,
        trail_mult=2.5 if xau_tr_map["XAU_H6_TRAIL25_BE12"]["ecn_pf"] > base_pf else 2.0,
        daily_eod=not (xau_tr_map["XAU_H7_FRI_SWING"]["ecn_pf"] > base_pf and xau_tr_map["XAU_H7_FRI_SWING"]["trades"] >= 60),
        risk_pct=0.005,
    )
    print(f"\nSelected Train-Only XAU Best Config: {xau_best}")

    xau_oos_rows = []
    xau_yearly_rows = []
    for cfg in [XauConfig(name="XAU_BASE"), xau_best]:
        trs_t, mt = run_xau_sim(xau_df, xau_spec, cfg, TRAIN_START, train_end)
        trs_o, mo = run_xau_sim(xau_df, xau_spec, cfg, OOS_START, OOS_END)
        xau_oos_rows.append({"Config": cfg.name, "Period": "TRAIN (2021-2023)", **mt})
        xau_oos_rows.append({"Config": cfg.name, "Period": "BLIND_OOS (2024-2026)", **mo})
        ymap: Dict[int, float] = {}
        for tr in trs_t + trs_o:
            ymap[tr.year] = ymap.get(tr.year, 0.0) + tr.ecn_pnl
        xau_yearly_rows.append(
            {
                "Config": cfg.name,
                **{str(y): round(ymap.get(y, 0.0), 2) for y in range(2021, 2027)},
                "Total_ECN": round(sum(ymap.values()), 2),
            }
        )

    xau_oos_df = pd.DataFrame(xau_oos_rows)
    xau_yearly_df = pd.DataFrame(xau_yearly_rows)
    print("\n=== SECTION B2: XAUUSD TRAIN vs BLIND OOS (0.50% RISK) ===")
    print(xau_oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== XAUUSD YEARLY ECN PnL ($) ===")
    print(xau_yearly_df.to_string(index=False))

    # ======================================================================
    # SECTION C: USTEC DEDICATED NY CASH OPEN STUDY
    # ======================================================================
    nq_tr_df = pd.DataFrame()
    nq_oos_df = pd.DataFrame()
    if "USTEC" in datasets:
        nq_df = datasets["USTEC"]
        nq_spec = valid_specs["USTEC"]
        nq_strats = ["NQ1_NY_CHOCH_FVG", "NQ2_ORB_FVG_CONT", "NQ3a_NY_JUDAS_RR25", "NQ3b_NY_JUDAS_TRAIL"]
        nq_tr_rows = []
        for s in nq_strats:
            _, m = run_ustec_ny_sim(nq_df, nq_spec, s, TRAIN_START, train_end, risk_pct=0.005)
            nq_tr_rows.append({"Strategy": s, **m})
        nq_tr_df = pd.DataFrame(nq_tr_rows).sort_values(["ecn_pf", "ecn_net"], ascending=[False, False]).reset_index(drop=True)
        print("\n=== SECTION C1: USTEC NY CASH OPEN TRAIN (2022-2023) ===")
        print(nq_tr_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

        top_nq = nq_tr_df["Strategy"].head(2).tolist()
        nq_oos_rows = []
        for s in top_nq:
            _, mt = run_ustec_ny_sim(nq_df, nq_spec, s, TRAIN_START, train_end, risk_pct=0.005)
            _, mo = run_ustec_ny_sim(nq_df, nq_spec, s, OOS_START, OOS_END, risk_pct=0.005)
            nq_oos_rows.append({"Strategy": s, "Period": "TRAIN (2022-2023)", **mt})
            nq_oos_rows.append({"Strategy": s, "Period": "BLIND_OOS (2024-2026)", **mo})
        nq_oos_df = pd.DataFrame(nq_oos_rows)
        print("\n=== SECTION C2: USTEC NY CASH OPEN BLIND OOS (2024-2026) ===")
        print(nq_oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 17:58 (+03:00) -->",
        "# SMC Bot V6.4 Basarisizlik Analizi, XAUUSD Rafinasyon ve USTEC NY Cash Open Raporu",
        "",
        "## 1. Kantitatif Surtunme Analizi (`M5`, `$50` = `%0.5` Risk Basina Maliyet)",
        "",
        df_to_md(fric_df),
        "",
        "## 2. XAUUSD `M5` V6.4 Ablasyon (TRAIN `2021–2023`, `%0.5` Risk)",
        "",
        df_to_md(xau_tr_df),
        "",
        "## 3. XAUUSD TRAIN vs BLIND OOS (`2024–2026`)",
        "",
        df_to_md(xau_oos_df),
        "",
        "### XAUUSD Yillik ECN Net Dagilimi (`$`)",
        "",
        df_to_md(xau_yearly_df),
        "",
    ]
    if not ustec_hourly_df.empty:
        report_lines += [
            "## 4. USTEC Saatlik Volatilite ve Spread/ATR Profili",
            "",
            df_to_md(ustec_hourly_df),
            "",
        ]
    if not nq_tr_df.empty:
        report_lines += [
            "## 5. USTEC NY Cash Open (`15:30–19:30`) TRAIN vs BLIND OOS",
            "",
            "### TRAIN (`2022–2023`)",
            "",
            df_to_md(nq_tr_df),
            "",
            "### BLIND OOS (`2024–2026`)",
            "",
            df_to_md(nq_oos_df),
            "",
        ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
