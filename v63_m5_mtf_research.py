# Tarih / Saat: 2026-11-27 17:40 (+03:00)
"""
SMC Bot V6.3 True Multi-Timeframe Intraday Day-Trading Research Engine
3-Layer Architecture:
  1) Bias:      Strictly closed D1 + H4 EMA Trend (zero lookahead)
  2) POI Sweep: Strictly closed H1 12-bar Hi/Lo, PDL/PDH, or Causal Asia/London Session Sweep -> ARMED (12 M5 bars)
  3) LTF Entry: M5 Sniper (CHoCH+FVG Retest | CHoCH Market | iFVG Inversion | NY Sniper) + Intraday EOD Exit
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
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
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v63_m5_mtf_report.md"

MODELS = [
    "L1_M5_CHoCH_FVG_Retest",
    "L2_M5_CHoCH_Market",
    "L3_M5_iFVG_Inversion",
    "L4_M5_NY_Sniper",
]

EXITS = [
    "E1_RR25_BE10_EOD",
    "E2_BE10_TRAIL20_EOD",
    "E3_PARTIAL50_TRAIL_EOD",
]


@dataclass
class M5Trade:
    symbol: str
    model: str
    exit_mode: str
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


def m5_min_sl_price(spec: AssetSpec) -> float:
    if spec.asset_class == "FX":
        return 0.0008  # 8 pips floor
    if spec.asset_class == "XAU":
        return 1.50    # $1.50 floor
    if spec.asset_class == "INDEX":
        return 15.0    # 15 pts floor
    return 120.0       # Crypto floor


def compute_m5_sl(
    direction: int,
    entry_px: float,
    anchor_extreme: float,
    atr_val: float,
    spec: AssetSpec,
) -> Optional[float]:
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        return None
    buf = 0.20 * atr_val
    min_sl = max(1.20 * atr_val, m5_min_sl_price(spec))
    max_sl = max(4.00 * atr_val, min_sl * 1.30)

    if direction == 1:
        dist = entry_px - (anchor_extreme - buf)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return entry_px - dist
    else:
        dist = (anchor_extreme + buf) - entry_px
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return entry_px + dist


def load_m5_mtf_dataset(data_dir: Path, spec: AssetSpec) -> Optional[pd.DataFrame]:
    m5_p = data_dir / f"{spec.symbol}_M5.csv"
    h1_p = data_dir / f"{spec.symbol}_H1.csv"
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (m5_p.exists() and h1_p.exists() and h4_p.exists() and d1_p.exists()):
        return None

    m5 = pd.read_csv(m5_p)
    h1 = pd.read_csv(h1_p)
    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)

    for frame in (m5, h1, h4, d1):
        frame["time"] = pd.to_datetime(frame["time"], format="%Y.%m.%d %H:%M")
        frame.sort_values("time", inplace=True)
        frame.drop_duplicates("time", inplace=True)
        frame.reset_index(drop=True, inplace=True)

    # Strictly closed H1 swing bounds (known only after h1_open + 1h)
    h1["h1_sw_hi12"] = h1["high"].rolling(12).max()
    h1["h1_sw_lo12"] = h1["low"].rolling(12).min()
    h1["h1_close_time"] = h1["time"] + pd.Timedelta(hours=1)
    h1_feat = h1[["h1_close_time", "h1_sw_hi12", "h1_sw_lo12"]].dropna()

    # Strictly closed H4 features (known only after h4_open + 4h)
    h4["h4_close"] = h4["close"]
    h4["h4_ema50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_ema200"] = h4["close"].ewm(span=200, adjust=False).mean()
    h4["h4_slope"] = h4["h4_ema50"] - h4["h4_ema50"].shift(3)
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_ema50", "h4_ema200", "h4_slope"]].dropna()

    # Strictly closed D1 features (known only after d1_open + 1d)
    d1["d1_close"] = d1["close"]
    d1["d1_ema50"] = d1["close"].ewm(span=50, adjust=False).mean()
    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "d1_close", "d1_ema50", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(m5, h1_feat, left_on="time", right_on="h1_close_time", direction="backward")
    m = pd.merge_asof(m, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")

    # M5 causal indicators
    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m["body"] = (m["close"] - m["open"]).abs()
    rng = (m["high"] - m["low"]).replace(0.0, np.nan)
    m["cp_bull"] = ((m["close"] - m["low"]) / rng).fillna(0.5)
    m["cp_bear"] = ((m["high"] - m["close"]) / rng).fillna(0.5)
    m["sw_hi6"] = m["high"].rolling(6).max().shift(1)
    m["sw_lo6"] = m["low"].rolling(6).min().shift(1)

    h2 = m["high"].shift(2)
    l2 = m["low"].shift(2)
    c1 = m["close"].shift(1)
    o1 = m["open"].shift(1)
    fvg_min = 0.20 * m["atr14"]

    m["bull_fvg"] = (m["low"] > h2) & ((m["low"] - h2) >= fvg_min) & (c1 > o1)
    m["bull_fvg_top"] = m["low"]
    m["bull_fvg_bot"] = h2
    m["bear_fvg"] = (m["high"] < l2) & ((l2 - m["high"]) >= fvg_min) & (c1 < o1)
    m["bear_fvg_top"] = l2
    m["bear_fvg_bot"] = m["high"]

    sp = pd.to_numeric(m["spread"], errors="coerce").fillna(0.0)
    med_sp = float(sp[sp > 0].median()) if (sp > 0).any() else 12.0
    m["spread_pts"] = np.where(sp > 0, sp, med_sp)

    m["hour"] = m["time"].dt.hour
    m["minute"] = m["time"].dt.minute
    m["dow"] = m["time"].dt.dayofweek
    m["date_ord"] = m["time"].dt.normalize().astype("int64")
    return m.reset_index(drop=True)


def simulate_m5_mtf(
    df: pd.DataFrame,
    spec: AssetSpec,
    model: str,
    exit_mode: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.0035,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    n = len(df)
    times = df["time"].to_numpy()
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    atrs = df["atr14"].to_numpy(dtype=np.float64)
    bodies = df["body"].to_numpy(dtype=np.float64)
    cp_bull = df["cp_bull"].to_numpy(dtype=np.float64)
    cp_bear = df["cp_bear"].to_numpy(dtype=np.float64)
    sw_hi6 = df["sw_hi6"].to_numpy(dtype=np.float64)
    sw_lo6 = df["sw_lo6"].to_numpy(dtype=np.float64)

    bull_fvg = df["bull_fvg"].to_numpy(dtype=bool)
    bear_fvg = df["bear_fvg"].to_numpy(dtype=bool)
    bull_fvg_top = df["bull_fvg_top"].to_numpy(dtype=np.float64)
    bull_fvg_bot = df["bull_fvg_bot"].to_numpy(dtype=np.float64)
    bear_fvg_top = df["bear_fvg_top"].to_numpy(dtype=np.float64)
    bear_fvg_bot = df["bear_fvg_bot"].to_numpy(dtype=np.float64)
    spread_pts = df["spread_pts"].to_numpy(dtype=np.float64)

    h1_hi12 = df["h1_sw_hi12"].to_numpy(dtype=np.float64)
    h1_lo12 = df["h1_sw_lo12"].to_numpy(dtype=np.float64)
    h4_close = df["h4_close"].to_numpy(dtype=np.float64)
    h4_ema50 = df["h4_ema50"].to_numpy(dtype=np.float64)
    h4_ema200 = df["h4_ema200"].to_numpy(dtype=np.float64)
    h4_slope = df["h4_slope"].to_numpy(dtype=np.float64)
    pdh = df["pdh"].to_numpy(dtype=np.float64)
    pdl = df["pdl"].to_numpy(dtype=np.float64)

    hours = df["hour"].to_numpy(dtype=np.int32)
    mins = df["minute"].to_numpy(dtype=np.int32)
    dows = df["dow"].to_numpy(dtype=np.int32)
    dates = df["date_ord"].to_numpy(dtype=np.int64)

    start_np = np.datetime64(start_ts)
    end_np = np.datetime64(end_ts)

    balance_ecn = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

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
    accum_raw = 0.0
    accum_ecn = 0.0
    init_risk_usd = 0.0

    pending_market: Optional[Tuple[int, float, str]] = None
    pending_limit: Optional[Tuple[int, float, float, int, str]] = None

    cur_date = -1
    asia_hi = -1.0
    asia_lo = 1e18
    asia_ready = False
    ldn_hi = -1.0
    ldn_lo = 1e18
    ldn_ready = False
    ldn_trades = 0
    ny_trades = 0

    armed_bull_until = -1
    armed_bull_anchor = 1e18
    armed_bear_until = -1
    armed_bear_anchor = -1.0

    # Track latest unmitigated opposing FVG for iFVG model
    last_bear_fvg_top = np.nan
    last_bear_fvg_idx = -999
    last_bull_fvg_bot = np.nan
    last_bull_fvg_idx = -999

    trades: List[M5Trade] = []

    def calc_comm(lots_closed: float, px_ref: float) -> float:
        if spec.is_crypto:
            return spec.crypto_bps_rt * px_ref * spec.usd_per_unit * lots_closed
        return spec.comm_per_lot * lots_closed

    def leg_pnl(lots_closed: float, exit_px: float, is_limit_exit: bool) -> Tuple[float, float]:
        exit_slip = 0.0 if is_limit_exit else spec.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * lots_closed
        sp_cost = pos_spread_px * spec.usd_per_unit * lots_closed
        slp_cost = (spec.slippage_price + exit_slip) * spec.usd_per_unit * lots_closed
        raw_p = gross - sp_cost - slp_cost
        comm = calc_comm(lots_closed, pos_entry)
        return raw_p, raw_p - comm

    def close_trade(exit_px: float, exit_idx: int, reason: str, is_limit_exit: bool = False) -> None:
        nonlocal in_pos, balance_ecn, peak_eq_ecn, max_dd_ecn
        r_rem, e_rem = leg_pnl(pos_lots_rem, exit_px, is_limit_exit)
        tot_raw = accum_raw + r_rem
        tot_ecn = accum_ecn + e_rem

        balance_ecn += tot_ecn
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd > max_dd_ecn:
            max_dd_ecn = dd

        r_ecn = tot_ecn / init_risk_usd if init_risk_usd > 0 else 0.0
        ts_in = pd.Timestamp(pos_entry_time)
        ts_out = pd.Timestamp(times[exit_idx])
        trades.append(
            M5Trade(
                symbol=spec.symbol,
                model=model,
                exit_mode=exit_mode,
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

    def open_pos(direction: int, entry_px: float, sl_px: float, bar_idx: int, sess_tag: str) -> bool:
        nonlocal in_pos, pos_dir, pos_sess, pos_entry, pos_sl, pos_init_sl, pos_tp
        nonlocal pos_lots_init, pos_lots_rem, pos_spread_px, pos_entry_time
        nonlocal pos_be_done, pos_partial_done, pos_max_fav, accum_raw, accum_ecn, init_risk_usd
        nonlocal ldn_trades, ny_trades

        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[bar_idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False

        sp_px = spread_pts[bar_idx] * spec.point
        if sp_px > 0.25 * atr_v:
            return False

        cur_dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
        risk_usd = risk_base * eff_risk

        raw_lots = risk_usd / (sl_dist * spec.usd_per_unit)
        step = spec.vol_step if spec.vol_step > 0 else 0.01
        lots = round(np.floor(raw_lots / step + 1e-9) * step, 4)
        if lots < spec.vol_min:
            if spec.vol_min * sl_dist * spec.usd_per_unit > risk_usd * 1.5:
                return False
            lots = spec.vol_min

        in_pos = True
        pos_dir = direction
        pos_sess = sess_tag
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_lots_init = lots
        pos_lots_rem = lots
        pos_spread_px = sp_px
        pos_entry_time = times[bar_idx]
        pos_be_done = False
        pos_partial_done = False
        pos_max_fav = entry_px
        accum_raw = 0.0
        accum_ecn = 0.0
        init_risk_usd = sl_dist * spec.usd_per_unit * lots

        pos_tp = (entry_px + direction * 2.5 * sl_dist) if exit_mode == "E1_RR25_BE10_EOD" else np.nan
        if sess_tag == "LDN":
            ldn_trades += 1
        elif sess_tag == "NY":
            ny_trades += 1
        return True

    for i in range(30, n - 1):
        t_i = times[i]
        d_i = dates[i]
        h_i = int(hours[i])
        m_i = int(mins[i])
        dow_i = int(dows[i])
        in_range = (t_i >= start_np) and (t_i <= end_np)

        if d_i != cur_date:
            cur_date = d_i
            asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
            ldn_hi, ldn_lo, ldn_ready = -1.0, 1e18, False
            ldn_trades = 0
            ny_trades = 0
            armed_bull_until, armed_bear_until = -1, -1
            pending_market = None
            pending_limit = None

        # 1) Execute pending market / limit entry at bar i
        if pending_market is not None and not in_pos and in_range:
            p_dir, p_anchor, p_sess = pending_market
            pending_market = None
            sl_p = compute_m5_sl(p_dir, opens[i], p_anchor, atrs[i - 1], spec)
            if sl_p is not None:
                open_pos(p_dir, opens[i], sl_p, i, p_sess)

        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp, p_sess = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_pos(1, p_lim, p_sl, i, p_sess)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_pos(-1, p_lim, p_sl, i, p_sess)
                        pending_limit = None

        # 2) Manage open position (worst-case SL first + strict EOD close)
        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots_rem - (
                pos_spread_px * spec.usd_per_unit * pos_lots_rem + calc_comm(pos_lots_rem, pos_entry)
            )
            eq_w = balance_ecn + accum_ecn + float_w
            dd_i = (peak_eq_ecn - eq_w) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_i > max_dd_ecn:
                max_dd_ecn = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = np.isfinite(pos_tp) and ((highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp))

            if hit_sl:
                rsn = "BE" if (pos_be_done and abs(pos_sl - pos_entry) <= 15.0 * spec.point) else (
                    "TRAIL" if pos_be_done else "SL"
                )
                close_trade(pos_sl, i, rsn)
            elif hit_tp:
                close_trade(pos_tp, i, "TP25", is_limit_exit=True)
            else:
                init_dist = abs(pos_entry - pos_init_sl)
                if (
                    exit_mode == "E3_PARTIAL50_TRAIL_EOD"
                    and not pos_partial_done
                    and pos_lots_rem >= 2.0 * spec.vol_min
                ):
                    ptp_px = pos_entry + pos_dir * 1.5 * init_dist
                    hit_ptp = (highs[i] >= ptp_px) if pos_dir == 1 else (lows[i] <= ptp_px)
                    if hit_ptp:
                        step = spec.vol_step if spec.vol_step > 0 else 0.01
                        c_lots = round(np.floor((pos_lots_rem * 0.50) / step + 1e-9) * step, 4)
                        c_lots = max(spec.vol_min, min(c_lots, round(pos_lots_rem - spec.vol_min, 4)))
                        if c_lots >= spec.vol_min:
                            rp, ep = leg_pnl(c_lots, ptp_px, is_limit_exit=True)
                            accum_raw += rp
                            accum_ecn += ep
                            pos_lots_rem = round(pos_lots_rem - c_lots, 4)
                            pos_partial_done = True
                            be_px = pos_entry + pos_dir * 5.0 * spec.point
                            if (pos_dir == 1 and be_px > pos_sl) or (pos_dir == -1 and be_px < pos_sl):
                                pos_sl = be_px
                            pos_be_done = True

                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_trade(closes[i], i, "EOD")
                else:
                    atr_v = atrs[i]
                    use_trail = exit_mode in ("E2_BE10_TRAIL20_EOD", "E3_PARTIAL50_TRAIL_EOD")
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            tr_px = pos_max_fav - 2.0 * atr_v
                            if tr_px > pos_sl:
                                pos_sl = tr_px
                    else:
                        if lows[i] < pos_max_fav:
                            pos_max_fav = lows[i]
                        fav_r = (pos_entry - pos_max_fav) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry - 5.0 * spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            tr_px = pos_max_fav + 2.0 * atr_v
                            if tr_px < pos_sl:
                                pos_sl = tr_px

        # 3) Update causal intraday session boxes BEFORE checking new signals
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

        # Save previous bar's latest opposing FVG BEFORE updating with bar i
        prev_bear_fvg_top = last_bear_fvg_top
        prev_bear_fvg_idx = last_bear_fvg_idx
        prev_bull_fvg_bot = last_bull_fvg_bot
        prev_bull_fvg_idx = last_bull_fvg_idx

        if bear_fvg[i]:
            last_bear_fvg_top = bear_fvg_top[i]
            last_bear_fvg_idx = i
        if bull_fvg[i]:
            last_bull_fvg_bot = bull_fvg_bot[i]
            last_bull_fvg_idx = i

        if not in_range or in_pos or pending_market is not None or pending_limit is not None:
            continue

        eod_cutoff = (dow_i == 4 and (h_i > 19 or (h_i == 19 and m_i >= 30))) or (
            h_i > 20 or (h_i == 20 and m_i >= 45)
        )
        if eod_cutoff:
            continue

        atr_i = atrs[i]
        h4_c, h4_e50, h4_e200, h4_slp = h4_close[i], h4_ema50[i], h4_ema200[i], h4_slope[i]
        if not (
            np.isfinite(atr_i)
            and atr_i > 0.0
            and np.isfinite(h4_c)
            and np.isfinite(h4_e50)
            and np.isfinite(h4_e200)
            and np.isfinite(h1_lo12[i])
            and np.isfinite(pdl[i])
        ):
            continue

        h4_bull = (h4_c > h4_e50) and (h4_e50 > h4_e200) and (h4_slp > 0.0)
        h4_bear = (h4_c < h4_e50) and (h4_e50 < h4_e200) and (h4_slp < 0.0)

        # Active Killzone check
        if model == "L4_M5_NY_Sniper":
            in_ldn = False
            in_ny = (h_i == 14 and m_i >= 30) or (15 <= h_i < 19)
        else:
            in_ldn = (h_i == 8 and m_i >= 30) or (9 <= h_i < 12)
            in_ny = (h_i == 14 and m_i >= 30) or (15 <= h_i < 18)

        if not (in_ldn or in_ny):
            continue
        sess_tag = "LDN" if in_ldn else "NY"
        if sess_tag == "LDN" and ldn_trades >= 1:
            continue
        if sess_tag == "NY" and ny_trades >= 1:
            continue

        # Layer 2: POI Sweep detection -> ARMED for 12 M5 bars (60 min)
        sweep_lo = (lows[i] < h1_lo12[i]) or (lows[i] < pdl[i]) or (asia_ready and lows[i] < asia_lo) or (ldn_ready and lows[i] < ldn_lo)
        sweep_hi = (highs[i] > h1_hi12[i]) or (highs[i] > pdh[i]) or (asia_ready and highs[i] > asia_hi) or (ldn_ready and highs[i] > ldn_hi)

        if h4_bull and sweep_lo:
            if i > armed_bull_until:
                armed_bull_anchor = lows[i]
            else:
                armed_bull_anchor = min(armed_bull_anchor, lows[i])
            armed_bull_until = i + 12

        if h4_bear and sweep_hi:
            if i > armed_bear_until:
                armed_bear_anchor = highs[i]
            else:
                armed_bear_anchor = max(armed_bear_anchor, highs[i])
            armed_bear_until = i + 12

        # Layer 3: M5 Sniper Trigger
        bull_armed = h4_bull and (i <= armed_bull_until)
        bear_armed = h4_bear and (i <= armed_bear_until)
        anchor_lo_6 = min(lows[max(0, i - 5) : i + 1])
        anchor_hi_6 = max(highs[max(0, i - 5) : i + 1])

        if model == "L1_M5_CHoCH_FVG_Retest":
            if bull_armed and np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i] and bull_fvg[i]:
                lim_px = bull_fvg_top[i]
                sl_p = compute_m5_sl(1, lim_px, min(armed_bull_anchor, anchor_lo_6), atr_i, spec)
                if sl_p is not None and sl_p < lim_px:
                    pending_limit = (1, lim_px, sl_p, i + 6, sess_tag)
                    armed_bull_until = -1
            elif bear_armed and np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i] and bear_fvg[i]:
                lim_px = bear_fvg_bot[i]
                sl_p = compute_m5_sl(-1, lim_px, max(armed_bear_anchor, anchor_hi_6), atr_i, spec)
                if sl_p is not None and sl_p > lim_px:
                    pending_limit = (-1, lim_px, sl_p, i + 6, sess_tag)
                    armed_bear_until = -1

        elif model in ("L2_M5_CHoCH_Market", "L4_M5_NY_Sniper"):
            if (
                bull_armed
                and np.isfinite(sw_hi6[i])
                and closes[i] > sw_hi6[i]
                and closes[i] > opens[i]
                and bodies[i] >= 0.35 * atr_i
                and cp_bull[i] >= 0.55
            ):
                pending_market = (1, min(armed_bull_anchor, anchor_lo_6), sess_tag)
                armed_bull_until = -1
            elif (
                bear_armed
                and np.isfinite(sw_lo6[i])
                and closes[i] < sw_lo6[i]
                and closes[i] < opens[i]
                and bodies[i] >= 0.35 * atr_i
                and cp_bear[i] >= 0.55
            ):
                pending_market = (-1, max(armed_bear_anchor, anchor_hi_6), sess_tag)
                armed_bear_until = -1

        elif model == "L3_M5_iFVG_Inversion":
            if (
                bull_armed
                and (i - prev_bear_fvg_idx <= 24)
                and np.isfinite(prev_bear_fvg_top)
                and closes[i] > prev_bear_fvg_top
                and closes[i - 1] <= prev_bear_fvg_top
                and bodies[i] >= 0.35 * atr_i
                and cp_bull[i] >= 0.55
            ):
                pending_market = (1, min(armed_bull_anchor, anchor_lo_6), sess_tag)
                armed_bull_until = -1
            elif (
                bear_armed
                and (i - prev_bull_fvg_idx <= 24)
                and np.isfinite(prev_bull_fvg_bot)
                and closes[i] < prev_bull_fvg_bot
                and closes[i - 1] >= prev_bull_fvg_bot
                and bodies[i] >= 0.35 * atr_i
                and cp_bear[i] >= 0.55
            ):
                pending_market = (-1, max(armed_bear_anchor, anchor_hi_6), sess_tag)
                armed_bear_until = -1

    return trades, summarize_m5(trades, max_dd_ecn)


def summarize_m5(trades: List[M5Trade], max_dd_override: Optional[float] = None) -> Dict[str, float]:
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
    w_mask = ecn_arr > 0
    l_mask = ecn_arr < 0
    gw = float(ecn_arr[w_mask].sum())
    gl = float(abs(ecn_arr[l_mask].sum()))
    pf = gw / gl if gl > 0 else (99.0 if gw > 0 else 0.0)
    return {
        "trades": len(sorted_tr),
        "win_pct": float(w_mask.mean() * 100.0),
        "raw_net": float(raw_arr.sum()),
        "ecn_net": float(ecn_arr.sum()),
        "ecn_pf": pf,
        "exp_r": float(r_arr.mean()),
        "avg_win_r": float(r_arr[w_mask].mean()) if w_mask.any() else 0.0,
        "avg_loss_r": float(r_arr[l_mask].mean()) if l_mask.any() else 0.0,
        "max_dd": max(calc_dd, max_dd_override) if max_dd_override is not None else calc_dd,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6.3 M5 Sniper MTF Intraday Research")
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
            print(
                f"[DATA] {sym:10s} ({sp.asset_class:6s} | usd/unit={sp.usd_per_unit:,.2f}): "
                f"{len(df):,} M5 bars | {df['time'].iloc[0]} -> {df['time'].iloc[-1]}"
            )

    if not datasets:
        print("HATA: *_M5.csv dosyalari bulunamadi. MT5'te Kodlar -> Export_V6_Dataset calistirin.")
        return

    train_end = OOS_START - pd.Timedelta(minutes=1)
    core_syms = [s for s in datasets if "GBPUSD" not in s.upper()]
    if not core_syms:
        core_syms = list(datasets.keys())

    # ======================================================================
    # TABLE 1: TRAIN (< 2024-01-01) RANKING
    # ======================================================================
    train_rows = []
    train_sym_rows = []
    for mdl in MODELS:
        for ex in EXITS:
            port_tr: List[M5Trade] = []
            for sym, df in datasets.items():
                trs, m = simulate_m5_mtf(df, valid_specs[sym], mdl, ex, TRAIN_START, train_end)
                train_sym_rows.append({"Model": mdl, "Exit": ex, "Symbol": sym, **m})
                if sym in core_syms:
                    port_tr.extend(trs)
            pm = summarize_m5(port_tr)
            train_rows.append({"Model": mdl, "Exit": ex, "CoreSyms": "+".join(core_syms), **pm})

    train_port_df = pd.DataFrame(train_rows).sort_values(["ecn_pf", "ecn_net"], ascending=[False, False]).reset_index(drop=True)
    train_sym_df = pd.DataFrame(train_sym_rows)

    print("\n=== TABLE 1: TRAIN (< 2024-01-01) CORE PORTFOLIO RANKING (M5 Sniper Intraday) ===")
    print(train_port_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    eligible = train_port_df[train_port_df["trades"] >= 40]
    if eligible.empty:
        eligible = train_port_df
    top3 = [(r["Model"], r["Exit"]) for _, r in eligible.head(3).iterrows()]

    # ======================================================================
    # TABLE 2: BLIND OOS (2024-2026) VERIFICATION
    # ======================================================================
    oos_rows = []
    yearly_rows = []
    min_year = min(int(df["time"].dt.year.min()) for df in datasets.values())
    max_year = max(int(df["time"].dt.year.max()) for df in datasets.values())

    for mdl, ex in top3:
        port_oos: List[M5Trade] = []
        port_all: List[M5Trade] = []
        for sym, df in datasets.items():
            trs_o, mo = simulate_m5_mtf(df, valid_specs[sym], mdl, ex, OOS_START, OOS_END)
            trs_t, _ = simulate_m5_mtf(df, valid_specs[sym], mdl, ex, TRAIN_START, train_end)
            oos_rows.append({"Model": mdl, "Exit": ex, "Scope": sym, **mo, "GoalPass": "-"})
            if sym in core_syms:
                port_oos.extend(trs_o)
                port_all.extend(trs_t + trs_o)

        pm_o = summarize_m5(port_oos)
        prop_ok = (pm_o["ecn_net"] > 0.0) and (pm_o["ecn_pf"] >= 1.30) and (pm_o["max_dd"] < 6.0)
        oos_rows.append(
            {
                "Model": mdl,
                "Exit": ex,
                "Scope": "CORE_PORTFOLIO",
                **pm_o,
                "GoalPass": "PASS" if prop_ok else "FAIL",
            }
        )

        ymap: Dict[int, float] = {}
        for tr in port_all:
            ymap[tr.year] = ymap.get(tr.year, 0.0) + tr.ecn_pnl
        yearly_rows.append(
            {
                "Model": mdl,
                "Exit": ex,
                **{str(y): round(ymap.get(y, 0.0), 2) for y in range(min_year, max_year + 1)},
                "Total_ECN": round(sum(ymap.values()), 2),
            }
        )

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    print("\n=== TABLE 2: BLIND OOS (2024-2026) VERIFICATION (TOP 3 TRAIN) ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — CORE PORTFOLIO ===")
    print(yearly_df.to_string(index=False))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 17:40 (+03:00) -->",
        "# SMC Bot V6.3 M5 Sniper Intraday MTF Arastirma Raporu",
        "",
        f"- **Core Portfoy Sembolleri:** `{', '.join(core_syms)}` (ek olarak tespit edilen tum semboller ayri raporlandi)",
        "- **Mimari:** `D1/H4 Trend Bias -> H1/PDH-PDL/Seans Sweep POI -> M5 Sniper CHoCH/FVG/iFVG + EOD`",
        "- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\\$7/lot` FX/XAU, `\\$2/lot` Index), `%0.35` risk + `%3` DD'de yari risk",
        "",
        "## 1. TRAIN (`< 2024-01-01`) Core Portfoy Siralamasi",
        "",
        df_to_md(train_port_df),
        "",
        "## 2. TRAIN (`< 2024-01-01`) Sembol Bazli Detay",
        "",
        df_to_md(train_sym_df),
        "",
        "## 3. BLIND OOS (`2024–2026`) Dogrulama (En Iyi 3 Train Adayi)",
        "",
        df_to_md(oos_df),
        "",
        "## 4. Yillik ECN Net Dagilimi (`$`)",
        "",
        df_to_md(yearly_df),
        "",
    ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
