# Tarih / Saat: 2026-11-27 17:19 (+03:00)
"""
SMC Bot V6.1 Hypothesis-Driven Refinement & Ablation Engine
Target core: M2_H4Trend_SMC_FVG + BE10_TRAIL_EOD on EURUSD + XAUUSD
(with GBPUSD held out as an extra untouched generalization check).
Strict Train (2022-2023) vs Blind OOS (2024-2026) discipline.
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
    SPECS,
    TRAIN_END,
    TRAIN_START,
    InstrumentSpec,
    compute_sl_price,
    df_to_md,
    load_symbol_data,
)

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v61_refinement_report.md"


@dataclass(frozen=True)
class M2Config:
    name: str
    entry_mode: str = "EDGE"               # EDGE | CE50
    min_fvg_atr: float = 0.20              # 0.20 | 0.30
    require_micro_bos: bool = False        # displacement close breaks prior 6-bar hi/lo
    max_h4_ext_atr: float = 99.0           # 99.0 (off) | 2.0
    h4_ema_mode: str = "EMA50_200"         # EMA50_200 | STRONG_TREND
    sessions: str = "LDN_NY"               # LDN_NY | EARLY_LDN_NY | NY_ONLY
    exit_profile: str = "T0_BASE"          # T0_BASE | T1_WIDE_TRAIL | T2_PARTIAL40_TRAIL | T3_BE10_TRAIL25_CAP4R
    risk_pct: float = 0.005                # 0.005 (0.50%) | 0.0035 (0.35%)
    use_prop_dd_scale: bool = False        # halve risk when DD >= 3.0%


@dataclass
class M2Trade:
    symbol: str
    config_name: str
    direction: int
    session: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    lots_init: float
    raw_pnl: float
    ecn_pnl: float
    r_ecn: float
    reason: str
    year: int


def enrich_m2_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["sw_hi6"] = out["high"].rolling(6).max().shift(1)
    out["sw_lo6"] = out["low"].rolling(6).min().shift(1)

    h_shift2 = out["high"].shift(2)
    l_shift2 = out["low"].shift(2)
    bull_gap = np.where(out["bull_fvg"], (out["low"] - h_shift2) / out["atr14"], 0.0)
    bear_gap = np.where(out["bear_fvg"], (l_shift2 - out["high"]) / out["atr14"], 0.0)
    out["fvg_size_atr"] = np.maximum(np.nan_to_num(bull_gap), np.nan_to_num(bear_gap))

    out["bull_fvg_ce"] = 0.5 * (out["bull_fvg_top"] + out["bull_fvg_bot"])
    out["bear_fvg_ce"] = 0.5 * (out["bear_fvg_top"] + out["bear_fvg_bot"])
    out["h4_dist_atr"] = (out["h4_close"] - out["h4_ema50"]).abs() / out["h4_atr14"]
    return out


def simulate_m2(
    df: pd.DataFrame,
    spec: InstrumentSpec,
    cfg: M2Config,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> Tuple[List[M2Trade], Dict[str, float]]:
    n = len(df)
    times = df["time"].to_numpy()
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    atrs = df["atr14"].to_numpy(dtype=np.float64)
    bodies = df["body"].to_numpy(dtype=np.float64)
    sw_hi12 = df["sw_hi12"].to_numpy(dtype=np.float64)
    sw_lo12 = df["sw_lo12"].to_numpy(dtype=np.float64)
    sw_hi6 = df["sw_hi6"].to_numpy(dtype=np.float64)
    sw_lo6 = df["sw_lo6"].to_numpy(dtype=np.float64)
    bull_fvg = df["bull_fvg"].to_numpy(dtype=bool)
    bear_fvg = df["bear_fvg"].to_numpy(dtype=bool)
    bull_fvg_top = df["bull_fvg_top"].to_numpy(dtype=np.float64)
    bear_fvg_bot = df["bear_fvg_bot"].to_numpy(dtype=np.float64)
    bull_fvg_ce = df["bull_fvg_ce"].to_numpy(dtype=np.float64)
    bear_fvg_ce = df["bear_fvg_ce"].to_numpy(dtype=np.float64)
    fvg_size_atr = df["fvg_size_atr"].to_numpy(dtype=np.float64)
    spread_pts = df["spread_pts"].to_numpy(dtype=np.float64)

    h4_close = df["h4_close"].to_numpy(dtype=np.float64)
    h4_ema50 = df["h4_ema50"].to_numpy(dtype=np.float64)
    h4_ema200 = df["h4_ema200"].to_numpy(dtype=np.float64)
    h4_atr14 = df["h4_atr14"].to_numpy(dtype=np.float64)
    h4_slope = df["h4_slope"].to_numpy(dtype=np.float64)
    h4_dist_atr = df["h4_dist_atr"].to_numpy(dtype=np.float64)

    hours = df["hour"].to_numpy(dtype=np.int32)
    mins = df["minute"].to_numpy(dtype=np.int32)
    dows = df["dow"].to_numpy(dtype=np.int32)
    dates = df["date_ord"].to_numpy(dtype=np.int64)

    start_np = np.datetime64(start_ts)
    end_np = np.datetime64(end_ts)

    balance_ecn = INITIAL_BALANCE
    balance_raw = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

    # Active position
    in_pos = False
    pos_dir = 0
    pos_sess = ""
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_tp = np.nan
    pos_lots_init = 0.0
    pos_lots_rem = 0.0
    pos_spread_px = 0.0
    pos_entry_time = None
    pos_be_done = False
    pos_partial_done = False
    pos_max_fav = 0.0
    accum_raw_pnl = 0.0
    accum_ecn_pnl = 0.0
    init_risk_usd = 0.0

    # Pending limit order: (dir, limit_px, sl_px, expiry_idx, sess_tag)
    pending_limit: Optional[Tuple[int, float, float, int, str]] = None

    cur_date = -1
    ldn_trades = 0
    ny_trades = 0
    recent_pullback_bull_idx = -999
    recent_pullback_bear_idx = -999

    trades: List[M2Trade] = []
    slip_px = spec.slippage_pips * spec.pip

    def leg_pnl(lots_closed: float, exit_px: float, is_limit_exit: bool) -> Tuple[float, float]:
        exit_slip = 0.0 if is_limit_exit else slip_px
        gross = pos_dir * (exit_px - pos_entry) * spec.contract_size * lots_closed
        spread_cost = pos_spread_px * spec.contract_size * lots_closed
        slip_cost = (slip_px + exit_slip) * spec.contract_size * lots_closed
        raw_p = gross - spread_cost - slip_cost
        comm = spec.comm_per_lot * lots_closed
        return raw_p, raw_p - comm

    def finalize_trade(exit_px: float, exit_idx: int, reason: str, is_limit_exit: bool = False) -> None:
        nonlocal in_pos, balance_ecn, balance_raw, peak_eq_ecn, max_dd_ecn
        raw_rem, ecn_rem = leg_pnl(pos_lots_rem, exit_px, is_limit_exit)
        tot_raw = accum_raw_pnl + raw_rem
        tot_ecn = accum_ecn_pnl + ecn_rem

        balance_raw += tot_raw
        balance_ecn += tot_ecn
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd_pct = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd_pct > max_dd_ecn:
            max_dd_ecn = dd_pct

        r_ecn = tot_ecn / init_risk_usd if init_risk_usd > 0 else 0.0
        ts_in = pd.Timestamp(pos_entry_time)
        ts_out = pd.Timestamp(times[exit_idx])
        trades.append(
            M2Trade(
                symbol=spec.symbol,
                config_name=cfg.name,
                direction=pos_dir,
                session=pos_sess,
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots_init,
                raw_pnl=tot_raw,
                ecn_pnl=tot_ecn,
                r_ecn=r_ecn,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_limit_fill(direction: int, entry_px: float, sl_px: float, bar_idx: int, sess_tag: str) -> bool:
        nonlocal in_pos, pos_dir, pos_sess, pos_entry, pos_sl, pos_init_sl, pos_tp
        nonlocal pos_lots_init, pos_lots_rem, pos_spread_px, pos_entry_time
        nonlocal pos_be_done, pos_partial_done, pos_max_fav, accum_raw_pnl, accum_ecn_pnl, init_risk_usd
        nonlocal ldn_trades, ny_trades

        sl_dist = abs(entry_px - sl_px)
        atr_val = atrs[bar_idx]
        if not np.isfinite(atr_val) or atr_val <= 0.0 or sl_dist <= 0.0:
            return False

        cur_spread_px = spread_pts[bar_idx] * spec.point
        if cur_spread_px > 0.25 * atr_val:
            return False

        cur_dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        eff_risk_pct = cfg.risk_pct
        if cfg.use_prop_dd_scale and cur_dd >= 3.0:
            eff_risk_pct *= 0.5

        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
        risk_usd = risk_base * eff_risk_pct
        lots = round(risk_usd / (sl_dist * spec.contract_size), 2)
        if lots < 0.01:
            if 0.01 * sl_dist * spec.contract_size > risk_usd * 1.5:
                return False
            lots = 0.01

        in_pos = True
        pos_dir = direction
        pos_sess = sess_tag
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_lots_init = lots
        pos_lots_rem = lots
        pos_spread_px = cur_spread_px
        pos_entry_time = times[bar_idx]
        pos_be_done = False
        pos_partial_done = False
        pos_max_fav = entry_px
        accum_raw_pnl = 0.0
        accum_ecn_pnl = 0.0
        init_risk_usd = sl_dist * spec.contract_size * lots

        if cfg.exit_profile == "T3_BE10_TRAIL25_CAP4R":
            pos_tp = entry_px + direction * 4.0 * sl_dist
        else:
            pos_tp = np.nan

        if sess_tag == "LDN":
            ldn_trades += 1
        elif sess_tag == "NY":
            ny_trades += 1
        return True

    for i in range(25, n - 1):
        t_i = times[i]
        d_i = dates[i]
        h_i = int(hours[i])
        m_i = int(mins[i])
        dow_i = int(dows[i])

        if d_i != cur_date:
            cur_date = d_i
            ldn_trades = 0
            ny_trades = 0
            pending_limit = None

        in_range = (t_i >= start_np) and (t_i <= end_np)

        # 1) Check pending limit fill at bar i
        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp, p_sess = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_limit_fill(1, p_lim, p_sl, i, p_sess)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_limit_fill(-1, p_lim, p_sl, i, p_sess)
                        pending_limit = None

        # 2) Manage open position (worst-case SL before partial/TP)
        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_worst = pos_dir * (worst_px - pos_entry) * spec.contract_size * pos_lots_rem - (
                pos_spread_px * spec.contract_size + spec.comm_per_lot
            ) * pos_lots_rem
            eq_worst = balance_ecn + accum_ecn_pnl + float_worst
            dd_intra = (peak_eq_ecn - eq_worst) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_intra > max_dd_ecn:
                max_dd_ecn = dd_intra

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = False
            if np.isfinite(pos_tp):
                hit_tp = (highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp)

            if hit_sl:
                reason = "BE" if (pos_be_done and abs(pos_sl - pos_entry) <= 10.0 * spec.point) else (
                    "TRAIL" if pos_be_done else "SL"
                )
                finalize_trade(pos_sl, i, reason)
            elif hit_tp:
                finalize_trade(pos_tp, i, "TP4R", is_limit_exit=True)
            else:
                # Partial TP at +1.5R for T2 (SL already checked first!)
                init_dist = abs(pos_entry - pos_init_sl)
                if (
                    cfg.exit_profile == "T2_PARTIAL40_TRAIL"
                    and not pos_partial_done
                    and pos_lots_rem >= 0.02
                ):
                    ptp_px = pos_entry + pos_dir * 1.5 * init_dist
                    hit_ptp = (highs[i] >= ptp_px) if pos_dir == 1 else (lows[i] <= ptp_px)
                    if hit_ptp:
                        close_lots = round(pos_lots_rem * 0.40, 2)
                        close_lots = max(0.01, min(close_lots, round(pos_lots_rem - 0.01, 2)))
                        if close_lots >= 0.01:
                            r_p, e_p = leg_pnl(close_lots, ptp_px, is_limit_exit=True)
                            accum_raw_pnl += r_p
                            accum_ecn_pnl += e_p
                            pos_lots_rem = round(pos_lots_rem - close_lots, 2)
                            pos_partial_done = True
                            be_px = pos_entry + pos_dir * 5.0 * spec.point
                            if (pos_dir == 1 and be_px > pos_sl) or (pos_dir == -1 and be_px < pos_sl):
                                pos_sl = be_px
                            pos_be_done = True

                # EOD check
                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    finalize_trade(closes[i], i, "EOD")
                else:
                    # Update BE & Trailing parameters per exit_profile
                    if cfg.exit_profile == "T1_WIDE_TRAIL":
                        be_trig, tr_trig, tr_mult = 1.2, 1.8, 2.0
                    elif cfg.exit_profile == "T2_PARTIAL40_TRAIL":
                        be_trig, tr_trig, tr_mult = 1.0, 1.5, 2.0
                    elif cfg.exit_profile == "T3_BE10_TRAIL25_CAP4R":
                        be_trig, tr_trig, tr_mult = 1.0, 1.5, 2.5
                    else:  # T0_BASE
                        be_trig, tr_trig, tr_mult = 1.0, 1.5, 1.5

                    atr_v = atrs[i]
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= be_trig:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= tr_trig and np.isfinite(atr_v):
                            trail_px = pos_max_fav - tr_mult * atr_v
                            if trail_px > pos_sl:
                                pos_sl = trail_px
                    else:
                        if lows[i] < pos_max_fav:
                            pos_max_fav = lows[i]
                        fav_r = (pos_entry - pos_max_fav) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= be_trig:
                            be_px = pos_entry - 5.0 * spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= tr_trig and np.isfinite(atr_v):
                            trail_px = pos_max_fav + tr_mult * atr_v
                            if trail_px < pos_sl:
                                pos_sl = trail_px

        # 3) Signal detection on closed bar i
        if not in_range or in_pos or pending_limit is not None:
            continue

        eod_cutoff = (dow_i == 4 and (h_i > 19 or (h_i == 19 and m_i >= 30))) or (
            h_i > 20 or (h_i == 20 and m_i >= 45)
        )
        if eod_cutoff:
            continue

        atr_i = atrs[i]
        if not np.isfinite(atr_i) or atr_i <= 0.0:
            continue

        h4_c = h4_close[i]
        h4_e50 = h4_ema50[i]
        h4_e200 = h4_ema200[i]
        h4_atr = h4_atr14[i]
        h4_slp = h4_slope[i]
        h4_d = h4_dist_atr[i]
        if not (np.isfinite(h4_c) and np.isfinite(h4_e50) and np.isfinite(h4_e200) and np.isfinite(h4_atr)):
            continue

        if np.isfinite(sw_lo12[i]) and lows[i] < sw_lo12[i]:
            recent_pullback_bull_idx = i
        if np.isfinite(sw_hi12[i]) and highs[i] > sw_hi12[i]:
            recent_pullback_bear_idx = i

        # Session filter
        if cfg.sessions == "EARLY_LDN_NY":
            in_ldn = 8 <= h_i < 11
            in_ny = 14 <= h_i < 17
        elif cfg.sessions == "NY_ONLY":
            in_ldn = False
            in_ny = 14 <= h_i < 17
        else:  # LDN_NY
            in_ldn = 9 <= h_i < 12
            in_ny = 14 <= h_i < 17

        if not (in_ldn or in_ny):
            continue
        sess_tag = "LDN" if in_ldn else "NY"
        if sess_tag == "LDN" and ldn_trades >= 1:
            continue
        if sess_tag == "NY" and ny_trades >= 1:
            continue

        # H4 trend & anti-extension filter
        if cfg.h4_ema_mode == "STRONG_TREND":
            h4_bull = (h4_c > h4_e50) and (h4_e50 > h4_e200) and (h4_slp > 0.15 * h4_atr)
            h4_bear = (h4_c < h4_e50) and (h4_e50 < h4_e200) and (h4_slp < -0.15 * h4_atr)
        else:
            h4_bull = (h4_c > h4_e50) and (h4_e50 > h4_e200) and (h4_slp > 0.0)
            h4_bear = (h4_c < h4_e50) and (h4_e50 < h4_e200) and (h4_slp < 0.0)

        if np.isfinite(h4_d) and h4_d > cfg.max_h4_ext_atr:
            continue

        # Bullish setup
        if (
            h4_bull
            and bull_fvg[i]
            and fvg_size_atr[i] >= cfg.min_fvg_atr
            and (i - recent_pullback_bull_idx <= 6)
            and (bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i)
        ):
            if (not cfg.require_micro_bos) or (np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i]):
                lim_px = bull_fvg_ce[i] if cfg.entry_mode == "CE50" else bull_fvg_top[i]
                anchor_lo = min(lows[max(0, i - 5) : i + 1])
                sl_p = compute_sl_price(1, lim_px, anchor_lo, atr_i, spec)
                if sl_p is not None and sl_p < lim_px:
                    pending_limit = (1, lim_px, sl_p, i + 6, sess_tag)

        # Bearish setup
        elif (
            h4_bear
            and bear_fvg[i]
            and fvg_size_atr[i] >= cfg.min_fvg_atr
            and (i - recent_pullback_bear_idx <= 6)
            and (bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i)
        ):
            if (not cfg.require_micro_bos) or (np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i]):
                lim_px = bear_fvg_ce[i] if cfg.entry_mode == "CE50" else bear_fvg_bot[i]
                anchor_hi = max(highs[max(0, i - 5) : i + 1])
                sl_p = compute_sl_price(-1, lim_px, anchor_hi, atr_i, spec)
                if sl_p is not None and sl_p > lim_px:
                    pending_limit = (-1, lim_px, sl_p, i + 6, sess_tag)

    return trades, summarize_trades(trades, max_dd_ecn)


def summarize_trades(trades: List[M2Trade], max_dd_override: Optional[float] = None) -> Dict[str, float]:
    if not trades:
        return {
            "trades": 0,
            "win_pct": 0.0,
            "raw_net": 0.0,
            "ecn_net": 0.0,
            "ecn_pf": 0.0,
            "exp_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "max_dd": 0.0,
        }
    sorted_tr = sorted(trades, key=lambda x: x.exit_time)
    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    calc_dd = 0.0
    for tr in sorted_tr:
        bal += tr.ecn_pnl
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > calc_dd:
            calc_dd = dd

    ecn_arr = np.array([t.ecn_pnl for t in sorted_tr], dtype=np.float64)
    raw_arr = np.array([t.raw_pnl for t in sorted_tr], dtype=np.float64)
    r_arr = np.array([t.r_ecn for t in sorted_tr], dtype=np.float64)
    wins_mask = ecn_arr > 0
    loss_mask = ecn_arr < 0
    gw = float(ecn_arr[wins_mask].sum())
    gl = float(abs(ecn_arr[loss_mask].sum()))
    pf = gw / gl if gl > 0 else (99.0 if gw > 0 else 0.0)
    return {
        "trades": len(sorted_tr),
        "win_pct": float(wins_mask.mean() * 100.0),
        "raw_net": float(raw_arr.sum()),
        "ecn_net": float(ecn_arr.sum()),
        "ecn_pf": pf,
        "exp_r": float(r_arr.mean()),
        "avg_win_r": float(r_arr[wins_mask].mean()) if wins_mask.any() else 0.0,
        "avg_loss_r": float(r_arr[loss_mask].mean()) if loss_mask.any() else 0.0,
        "max_dd": max(calc_dd, max_dd_override) if max_dd_override is not None else calc_dd,
    }


def eval_portfolio(
    datasets: Dict[str, pd.DataFrame],
    symbols: List[str],
    cfg: M2Config,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> Tuple[List[M2Trade], Dict[str, Dict[str, float]]]:
    by_sym: Dict[str, Dict[str, float]] = {}
    all_tr: List[M2Trade] = []
    for sym in symbols:
        if sym not in datasets:
            continue
        trs, m = simulate_m2(datasets[sym], SPECS[sym], cfg, start_ts, end_ts)
        by_sym[sym] = m
        all_tr.extend(trs)

    # True synchronized portfolio DD with optional Prop DD halving simulation at portfolio level
    if cfg.use_prop_dd_scale and all_tr:
        sorted_tr = sorted(all_tr, key=lambda x: x.exit_time)
        bal = INITIAL_BALANCE
        peak = INITIAL_BALANCE
        max_dd = 0.0
        scaled_tr: List[M2Trade] = []
        for tr in sorted_tr:
            cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
            scale = (0.5 if cur_dd >= 3.0 else 1.0) * (bal / INITIAL_BALANCE if bal > 0 else 0.0)
            # Adjust only by portfolio DD factor relative to standalone 10k risk
            dd_factor = 0.5 if cur_dd >= 3.0 else 1.0
            adj_raw = tr.raw_pnl * dd_factor
            adj_ecn = tr.ecn_pnl * dd_factor
            bal += adj_ecn
            if bal > peak:
                peak = bal
            dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
            scaled_tr.append(replace(tr, raw_pnl=adj_raw, ecn_pnl=adj_ecn, r_ecn=tr.r_ecn * dd_factor))
        by_sym["PORTFOLIO"] = summarize_trades(scaled_tr, max_dd)
        return scaled_tr, by_sym

    by_sym["PORTFOLIO"] = summarize_trades(all_tr)
    return all_tr, by_sym


def print_base_diagnostics(trades: List[M2Trade]) -> str:
    if not trades:
        return "No trades."
    df = pd.DataFrame([t.__dict__ for t in trades])
    df["dir_str"] = np.where(df["direction"] == 1, "BUY", "SELL")
    lines = []
    for col in ["symbol", "dir_str", "session", "reason"]:
        grp = (
            df.groupby(col)
            .agg(
                trades=("ecn_pnl", "count"),
                win_pct=("ecn_pnl", lambda s: (s > 0).mean() * 100.0),
                ecn_net=("ecn_pnl", "sum"),
                avg_r=("r_ecn", "mean"),
            )
            .reset_index()
        )
        lines.append(f"\n--- TRAIN BASE BY {col.upper()} ---")
        lines.append(grp.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    txt = "\n".join(lines)
    print(txt)
    return txt


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6.1 Ablation & Refinement")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    datasets: Dict[str, pd.DataFrame] = {}
    for sym, spec in SPECS.items():
        df = load_symbol_data(args.data_dir, spec)
        if df is not None and len(df) > 100:
            datasets[sym] = enrich_m2_features(df)
            print(f"[DATA] {sym}: {len(df):,} M15 bar | {df['time'].iloc[0]} -> {df['time'].iloc[-1]}")

    core_syms = [s for s in ("EURUSD", "XAUUSD") if s in datasets]
    if len(core_syms) < 2:
        print("HATA: EURUSD ve XAUUSD CSV dosyalari gerekli.")
        return

    # 1) Single-factor hypotheses on TRAIN ONLY (2022-2023)
    ablations: List[M2Config] = [
        M2Config(name="BASE"),
        M2Config(name="H1_CE50", entry_mode="CE50"),
        M2Config(name="H2_FVG030_BOS", min_fvg_atr=0.30, require_micro_bos=True),
        M2Config(name="H3_ANTI_EXT20", max_h4_ext_atr=2.0),
        M2Config(name="H4_STRONG_H4", h4_ema_mode="STRONG_TREND"),
        M2Config(name="H5a_EARLY_LDN_NY", sessions="EARLY_LDN_NY"),
        M2Config(name="H5b_NY_ONLY", sessions="NY_ONLY"),
        M2Config(name="T1_WIDE_TRAIL", exit_profile="T1_WIDE_TRAIL"),
        M2Config(name="T2_PARTIAL40_TRAIL", exit_profile="T2_PARTIAL40_TRAIL"),
        M2Config(name="T3_BE10_TRAIL25_CAP4R", exit_profile="T3_BE10_TRAIL25_CAP4R"),
        M2Config(name="P1_PROP_RISK035_SCALE", risk_pct=0.0035, use_prop_dd_scale=True),
    ]

    train_rows = []
    base_train_trades: List[M2Trade] = []
    ablation_metrics: Dict[str, Dict[str, float]] = {}

    for cfg in ablations:
        trs, by_sym = eval_portfolio(datasets, core_syms, cfg, TRAIN_START, TRAIN_END)
        if cfg.name == "BASE":
            base_train_trades = trs
        pm = by_sym["PORTFOLIO"]
        ablation_metrics[cfg.name] = pm
        eu = by_sym["EURUSD"]
        xa = by_sym["XAUUSD"]
        train_rows.append(
            {
                "Config": cfg.name,
                "Trades": pm["trades"],
                "Win%": pm["win_pct"],
                "EU_ECN": eu["ecn_net"],
                "XAU_ECN": xa["ecn_net"],
                "Port_Raw": pm["raw_net"],
                "Port_ECN": pm["ecn_net"],
                "ECN_PF": pm["ecn_pf"],
                "ExpR": pm["exp_r"],
                "AvgWinR": pm["avg_win_r"],
                "AvgLossR": pm["avg_loss_r"],
                "MaxDD%": pm["max_dd"],
            }
        )

    train_df = pd.DataFrame(train_rows).sort_values(["ECN_PF", "Port_ECN"], ascending=[False, False]).reset_index(drop=True)
    print("\n=== STAGE 1: TRAIN (2022-2023) SINGLE-FACTOR ABLATION (EURUSD + XAUUSD) ===")
    print(train_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print_base_diagnostics(base_train_trades)

    # 2) Programmatic Train-Only Candidate Assembly (zero OOS peeking)
    base_pf = ablation_metrics["BASE"]["ecn_pf"]

    entry_mode = "CE50" if (ablation_metrics["H1_CE50"]["ecn_pf"] > base_pf and ablation_metrics["H1_CE50"]["trades"] >= 60) else "EDGE"
    use_fvg_bos = ablation_metrics["H2_FVG030_BOS"]["ecn_pf"] > base_pf and ablation_metrics["H2_FVG030_BOS"]["trades"] >= 60
    use_anti_ext = ablation_metrics["H3_ANTI_EXT20"]["ecn_pf"] > base_pf and ablation_metrics["H3_ANTI_EXT20"]["trades"] >= 60
    use_strong_h4 = ablation_metrics["H4_STRONG_H4"]["ecn_pf"] > base_pf and ablation_metrics["H4_STRONG_H4"]["trades"] >= 60

    best_sess = "LDN_NY"
    best_sess_pf = base_pf
    for s_name, s_val in [("H5a_EARLY_LDN_NY", "EARLY_LDN_NY"), ("H5b_NY_ONLY", "NY_ONLY")]:
        m = ablation_metrics[s_name]
        if m["ecn_pf"] > best_sess_pf and m["trades"] >= 60:
            best_sess_pf = m["ecn_pf"]
            best_sess = s_val

    best_exit = "T0_BASE"
    best_exit_pf = base_pf
    for e_name in ("T1_WIDE_TRAIL", "T2_PARTIAL40_TRAIL", "T3_BE10_TRAIL25_CAP4R"):
        m = ablation_metrics[e_name]
        if m["ecn_pf"] > best_exit_pf and m["ecn_net"] > 0:
            best_exit_pf = m["ecn_pf"]
            best_exit = e_name

    c1 = M2Config(
        name="C1_TRAIN_BEST_RAW",
        entry_mode=entry_mode,
        min_fvg_atr=0.30 if use_fvg_bos else 0.20,
        require_micro_bos=use_fvg_bos,
        max_h4_ext_atr=2.0 if use_anti_ext else 99.0,
        h4_ema_mode="STRONG_TREND" if use_strong_h4 else "EMA50_200",
        sessions=best_sess,
        exit_profile=best_exit,
        risk_pct=0.005,
        use_prop_dd_scale=False,
    )
    c2 = replace(c1, name="C2_TRAIN_BEST_PROP", risk_pct=0.0035, use_prop_dd_scale=True)

    # C3: Conservative clean combo (only top 2 entry improvements ranked by Train PF + best_exit + Prop risk)
    filter_ranked = sorted(
        [
            ("H1_CE50", ablation_metrics["H1_CE50"]["ecn_pf"]),
            ("H2_FVG030_BOS", ablation_metrics["H2_FVG030_BOS"]["ecn_pf"]),
            ("H3_ANTI_EXT20", ablation_metrics["H3_ANTI_EXT20"]["ecn_pf"]),
            ("H4_STRONG_H4", ablation_metrics["H4_STRONG_H4"]["ecn_pf"]),
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    top2 = {k for k, pf in filter_ranked[:2] if pf > base_pf and ablation_metrics[k]["trades"] >= 60}
    c3 = M2Config(
        name="C3_CONSERVATIVE_PROP",
        entry_mode="CE50" if "H1_CE50" in top2 else "EDGE",
        min_fvg_atr=0.30 if "H2_FVG030_BOS" in top2 else 0.20,
        require_micro_bos=("H2_FVG030_BOS" in top2),
        max_h4_ext_atr=2.0 if "H3_ANTI_EXT20" in top2 else 99.0,
        h4_ema_mode="STRONG_TREND" if "H4_STRONG_H4" in top2 else "EMA50_200",
        sessions=best_sess,
        exit_profile=best_exit,
        risk_pct=0.0035,
        use_prop_dd_scale=True,
    )

    candidates = [M2Config(name="BASE"), c1, c2, c3]
    print("\n=== STAGE 2: SELECTED TRAIN-ONLY CANDIDATES ===")
    for c in candidates:
        print(" ", c)

    # Check candidates on TRAIN first (without touching OOS to select)
    cand_train_rows = []
    for c in candidates:
        _, by_sym = eval_portfolio(datasets, core_syms, c, TRAIN_START, TRAIN_END)
        pm = by_sym["PORTFOLIO"]
        cand_train_rows.append(
            {
                "Config": c.name,
                "Trades": pm["trades"],
                "Win%": pm["win_pct"],
                "EU_ECN": by_sym["EURUSD"]["ecn_net"],
                "XAU_ECN": by_sym["XAUUSD"]["ecn_net"],
                "Port_ECN": pm["ecn_net"],
                "ECN_PF": pm["ecn_pf"],
                "MaxDD%": pm["max_dd"],
            }
        )
    cand_train_df = pd.DataFrame(cand_train_rows)
    print("\n=== CANDIDATES ON TRAIN (2022-2023) ===")
    print(cand_train_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    # 3) Single-Shot BLIND OOS (2024-2026) + GBPUSD untouched holdout check
    oos_rows = []
    yearly_rows = []
    gbp_rows = []

    for c in candidates:
        trs_oos, by_sym_oos = eval_portfolio(datasets, core_syms, c, OOS_START, OOS_END)
        trs_tr, _ = eval_portfolio(datasets, core_syms, c, TRAIN_START, TRAIN_END)
        for label in ("EURUSD", "XAUUSD", "PORTFOLIO"):
            m = by_sym_oos[label]
            prop_ok = (m["ecn_pf"] >= 1.30 and m["max_dd"] < 6.0 and m["ecn_net"] > 0) if label == "PORTFOLIO" else None
            oos_rows.append(
                {
                    "Config": c.name,
                    "Scope": label,
                    "Trades": m["trades"],
                    "Win%": m["win_pct"],
                    "Raw_Net": m["raw_net"],
                    "ECN_Net": m["ecn_net"],
                    "ECN_PF": m["ecn_pf"],
                    "ExpR": m["exp_r"],
                    "AvgWinR": m["avg_win_r"],
                    "AvgLossR": m["avg_loss_r"],
                    "MaxDD%": m["max_dd"],
                    "GoalPass": ("PASS" if prop_ok else "FAIL") if prop_ok is not None else "-",
                }
            )

        ymap: Dict[int, float] = {}
        for tr in trs_tr + trs_oos:
            ymap[tr.year] = ymap.get(tr.year, 0.0) + tr.ecn_pnl
        yearly_rows.append(
            {
                "Config": c.name,
                **{str(y): round(ymap.get(y, 0.0), 2) for y in range(2022, 2027)},
                "Total_ECN": round(sum(ymap.values()), 2),
            }
        )

        if "GBPUSD" in datasets:
            _, gm = simulate_m2(datasets["GBPUSD"], SPECS["GBPUSD"], c, OOS_START, OOS_END)
            gbp_rows.append(
                {
                    "Config": c.name,
                    "Scope": "GBPUSD_HOLDOUT",
                    "Trades": gm["trades"],
                    "Win%": gm["win_pct"],
                    "Raw_Net": gm["raw_net"],
                    "ECN_Net": gm["ecn_net"],
                    "ECN_PF": gm["ecn_pf"],
                    "MaxDD%": gm["max_dd"],
                }
            )

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)
    gbp_df = pd.DataFrame(gbp_rows)

    print("\n=== STAGE 3: BLIND OOS (2024-2026) VERIFICATION (EURUSD + XAUUSD) ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — EURUSD + XAUUSD PORTFOLIO ===")
    print(yearly_df.to_string(index=False))
    if not gbp_df.empty:
        print("\n=== UNTOUCHED HOLDOUT CHECK: GBPUSD (2024-2026) ===")
        print(gbp_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 17:19 (+03:00) -->",
        "# SMC Bot V6.1 Rafinasyon ve Ablasyon Raporu (`EURUSD + XAUUSD`)",
        "",
        "- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + `\\$7/lot` ECN komisyonu",
        "- **Hedef Kriterler:** Blind OOS `Max DD < %6.0` ve `ECN PF >= 1.30`",
        "",
        "## 1. TRAIN (`2022–2023`) Tek Faktorlu Ablasyon Sonuclari",
        "",
        df_to_md(train_df),
        "",
        "## 2. Secilen Aday Konfigurasyonlar (Yalnizca TRAIN Verisiyle)",
        "",
        "```text",
        *[repr(c) for c in candidates],
        "```",
        "",
        "### Adaylarin TRAIN (`2022–2023`) Ozeti",
        "",
        df_to_md(cand_train_df),
        "",
        "## 3. BLIND OOS (`2024–2026`) Dogrulama (`EURUSD + XAUUSD`)",
        "",
        df_to_md(oos_df),
        "",
        "## 4. Yillik ECN Net Dagilimi (`EURUSD + XAUUSD` Portfoyu, `$`)",
        "",
        df_to_md(yearly_df),
        "",
    ]
    if not gbp_df.empty:
        report_lines += [
            "## 5. Ek Genelleme Testi: `GBPUSD` Holdout (`2024–2026`)",
            "",
            df_to_md(gbp_df),
            "",
        ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
