# Tarih / Saat: 2026-11-27 17:03 (+03:00)
"""
SMC Bot V6 Quantitative Multi-Asset Research Engine
Strict 2020-2023 Train / 2024-2026 Blind OOS split with zero-lookahead HTF alignment,
historical MT5 spread + slippage + $7/lot ECN commission, and worst-case intra-bar fills.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

DEFAULT_DATA_DIR = Path(
    os.getenv("MT5_DATA_DIR", str(Path(__file__).resolve().parent / "v6_data"))
)
DEFAULT_REPORT_PATH = Path(__file__).resolve().parent / "v6_research_report.md"

TRAIN_START = pd.Timestamp("2020-01-01 00:00")
TRAIN_END = pd.Timestamp("2023-12-31 23:59")
OOS_START = pd.Timestamp("2024-01-01 00:00")
OOS_END = pd.Timestamp("2026-12-31 23:59")

INITIAL_BALANCE = 10000.0
RISK_PCT = 0.005  # 0.5% per trade


@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    point: float
    pip: float
    contract_size: float
    min_sl_pips: float
    slippage_pips: float
    comm_per_lot: float = 7.0


SPECS: Dict[str, InstrumentSpec] = {
    "EURUSD": InstrumentSpec("EURUSD", point=1e-5, pip=1e-4, contract_size=100000.0, min_sl_pips=10.0, slippage_pips=0.2, comm_per_lot=7.0),
    "GBPUSD": InstrumentSpec("GBPUSD", point=1e-5, pip=1e-4, contract_size=100000.0, min_sl_pips=12.0, slippage_pips=0.3, comm_per_lot=7.0),
    "XAUUSD": InstrumentSpec("XAUUSD", point=0.01, pip=0.10, contract_size=100.0,    min_sl_pips=20.0, slippage_pips=0.5, comm_per_lot=7.0),
}

STRATEGIES = [
    "M0_V530_Baseline",
    "M1_H4Trend_Sweep",
    "M2_H4Trend_SMC_FVG",
    "M3a_AMD_Raw",
    "M3b_AMD_H4Trend",
    "M4_H4Trend_Breakout",
]

EXITS = [
    "RR20_EOD",
    "RR15_EOD",
    "BE10_TRAIL_EOD",
]


@dataclass
class TradeRecord:
    symbol: str
    strategy: str
    exit_mode: str
    direction: int  # +1 Long, -1 Short
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    sl_price: float
    lots: float
    raw_pnl: float
    ecn_pnl: float
    r_raw: float
    r_ecn: float
    reason: str
    year: int


def compute_wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


def load_symbol_data(data_dir: Path, spec: InstrumentSpec) -> Optional[pd.DataFrame]:
    m15_path = data_dir / f"{spec.symbol}_M15.csv"
    h4_path = data_dir / f"{spec.symbol}_H4.csv"
    if not m15_path.exists() or not h4_path.exists():
        return None

    m15 = pd.read_csv(m15_path)
    h4 = pd.read_csv(h4_path)

    m15["time"] = pd.to_datetime(m15["time"], format="%Y.%m.%d %H:%M")
    h4["time"] = pd.to_datetime(h4["time"], format="%Y.%m.%d %H:%M")
    m15 = m15.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    h4 = h4.sort_values("time").drop_duplicates("time").reset_index(drop=True)

    # Strictly closed H4 indicators (causal)
    h4["h4_close"] = h4["close"]
    h4["h4_ema50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_ema200"] = h4["close"].ewm(span=200, adjust=False).mean()
    h4["h4_atr14"] = compute_wilder_atr(h4["high"], h4["low"], h4["close"], 14)
    h4["h4_slope"] = h4["h4_ema50"] - h4["h4_ema50"].shift(3)
    h4["h4_sw_hi"] = h4["high"].rolling(10).max().shift(1)
    h4["h4_sw_lo"] = h4["low"].rolling(10).min().shift(1)
    # Bar at open_time T is closed and known only at T + 4h
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)

    h4_feat = h4[
        [
            "h4_close_time",
            "h4_close",
            "h4_ema50",
            "h4_ema200",
            "h4_atr14",
            "h4_slope",
            "h4_sw_hi",
            "h4_sw_lo",
        ]
    ].dropna().reset_index(drop=True)

    merged = pd.merge_asof(
        m15,
        h4_feat,
        left_on="time",
        right_on="h4_close_time",
        direction="backward",
    )

    # M15 causal indicators
    merged["atr14"] = compute_wilder_atr(merged["high"], merged["low"], merged["close"], 14)
    merged["body"] = (merged["close"] - merged["open"]).abs()
    rng = (merged["high"] - merged["low"]).replace(0.0, np.nan)
    merged["close_pos_bull"] = ((merged["close"] - merged["low"]) / rng).fillna(0.5)
    merged["close_pos_bear"] = ((merged["high"] - merged["close"]) / rng).fillna(0.5)
    merged["sw_hi12"] = merged["high"].rolling(12).max().shift(1)
    merged["sw_lo12"] = merged["low"].rolling(12).min().shift(1)
    merged["sw_hi20"] = merged["high"].rolling(20).max().shift(1)
    merged["sw_lo20"] = merged["low"].rolling(20).min().shift(1)

    # 3-bar FVG ending at current closed bar i
    h_shift2 = merged["high"].shift(2)
    l_shift2 = merged["low"].shift(2)
    c_shift1 = merged["close"].shift(1)
    o_shift1 = merged["open"].shift(1)
    fvg_min = 0.20 * merged["atr14"]

    merged["bull_fvg"] = (
        (merged["low"] > h_shift2)
        & ((merged["low"] - h_shift2) >= fvg_min)
        & (c_shift1 > o_shift1)
    )
    merged["bull_fvg_top"] = merged["low"]
    merged["bull_fvg_bot"] = h_shift2

    merged["bear_fvg"] = (
        (merged["high"] < l_shift2)
        & ((l_shift2 - merged["high"]) >= fvg_min)
        & (c_shift1 < o_shift1)
    )
    merged["bear_fvg_top"] = l_shift2
    merged["bear_fvg_bot"] = merged["high"]

    # Clean fallback for missing spread values
    sp = pd.to_numeric(merged["spread"], errors="coerce").fillna(0.0)
    med_sp = float(sp[sp > 0].median()) if (sp > 0).any() else 10.0
    merged["spread_pts"] = np.where(sp > 0, sp, med_sp)

    merged["hour"] = merged["time"].dt.hour
    merged["minute"] = merged["time"].dt.minute
    merged["dow"] = merged["time"].dt.dayofweek  # 4 = Friday
    merged["date_ord"] = merged["time"].dt.normalize().astype("int64")

    return merged.reset_index(drop=True)


def compute_sl_price(
    direction: int,
    entry_est: float,
    anchor_extreme: float,
    atr_val: float,
    spec: InstrumentSpec,
) -> Optional[float]:
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        return None
    buf = 0.15 * atr_val
    min_sl = max(0.60 * atr_val, spec.min_sl_pips * spec.pip)
    max_sl = max(3.00 * atr_val, min_sl * 1.15)

    if direction == 1:
        raw_sl = anchor_extreme - buf
        dist = entry_est - raw_sl
        if dist <= 0.0:
            dist = min_sl
        if dist < min_sl:
            dist = min_sl
        if dist > max_sl:
            return None
        return entry_est - dist
    else:
        raw_sl = anchor_extreme + buf
        dist = raw_sl - entry_est
        if dist <= 0.0:
            dist = min_sl
        if dist < min_sl:
            dist = min_sl
        if dist > max_sl:
            return None
        return entry_est + dist


def simulate_strategy(
    df: pd.DataFrame,
    spec: InstrumentSpec,
    strategy: str,
    exit_mode: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> Tuple[List[TradeRecord], Dict[str, float]]:
    n = len(df)
    times = df["time"].to_numpy()
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    atrs = df["atr14"].to_numpy(dtype=np.float64)
    bodies = df["body"].to_numpy(dtype=np.float64)
    cp_bull = df["close_pos_bull"].to_numpy(dtype=np.float64)
    cp_bear = df["close_pos_bear"].to_numpy(dtype=np.float64)
    sw_hi12 = df["sw_hi12"].to_numpy(dtype=np.float64)
    sw_lo12 = df["sw_lo12"].to_numpy(dtype=np.float64)
    bull_fvg = df["bull_fvg"].to_numpy(dtype=bool)
    bear_fvg = df["bear_fvg"].to_numpy(dtype=bool)
    bull_fvg_top = df["bull_fvg_top"].to_numpy(dtype=np.float64)
    bear_fvg_bot = df["bear_fvg_bot"].to_numpy(dtype=np.float64)
    spread_pts = df["spread_pts"].to_numpy(dtype=np.float64)

    h4_close = df["h4_close"].to_numpy(dtype=np.float64)
    h4_ema50 = df["h4_ema50"].to_numpy(dtype=np.float64)
    h4_ema200 = df["h4_ema200"].to_numpy(dtype=np.float64)
    h4_atr14 = df["h4_atr14"].to_numpy(dtype=np.float64)
    h4_slope = df["h4_slope"].to_numpy(dtype=np.float64)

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

    # Active position state
    in_pos = False
    pos_dir = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_tp = np.nan
    pos_lots = 0.0
    pos_spread_px = 0.0
    pos_entry_time = None
    pos_be_done = False
    pos_trail_active = False
    pos_max_fav = 0.0

    # Pending entry signaled on bar i -> open[i+1] market OR limit retest (for M2)
    pending_market: Optional[Tuple[int, float, float, str]] = None  # (dir, sl_anchor, sl_dist_ref_close, sess_tag)
    pending_limit: Optional[Tuple[int, float, float, int, str]] = None  # (dir, limit_px, sl_px, expiry_idx, sess_tag)

    # Daily session state
    cur_date = -1
    asia_hi = -1.0
    asia_lo = 1e18
    asia_ready = False
    ldn_ref_hi = -1.0
    ldn_ref_lo = 1e18
    ldn_ref_ready = False
    ldn_trades = 0
    ny_trades = 0
    brk_traded_today = False
    amd_traded_today = False
    recent_pullback_bull_idx = -999
    recent_pullback_bear_idx = -999

    trades: List[TradeRecord] = []
    slip_px = spec.slippage_pips * spec.pip

    def close_position(exit_px: float, exit_idx: int, reason: str, is_limit_exit: bool = False) -> None:
        nonlocal in_pos, balance_ecn, balance_raw, peak_eq_ecn, max_dd_ecn
        exit_slip = 0.0 if is_limit_exit else slip_px
        gross = pos_dir * (exit_px - pos_entry) * spec.contract_size * pos_lots
        spread_cost = pos_spread_px * spec.contract_size * pos_lots
        slip_cost = (slip_px + exit_slip) * spec.contract_size * pos_lots
        raw_pnl = gross - spread_cost - slip_cost
        comm_cost = spec.comm_per_lot * pos_lots
        ecn_pnl = raw_pnl - comm_cost

        init_risk_usd = abs(pos_entry - pos_init_sl) * spec.contract_size * pos_lots
        r_raw = raw_pnl / init_risk_usd if init_risk_usd > 0 else 0.0
        r_ecn = ecn_pnl / init_risk_usd if init_risk_usd > 0 else 0.0

        balance_raw += raw_pnl
        balance_ecn += ecn_pnl
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd_pct = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd_pct > max_dd_ecn:
            max_dd_ecn = dd_pct

        ts_in = pd.Timestamp(pos_entry_time)
        ts_out = pd.Timestamp(times[exit_idx])
        trades.append(
            TradeRecord(
                symbol=spec.symbol,
                strategy=strategy,
                exit_mode=exit_mode,
                direction=pos_dir,
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                sl_price=pos_init_sl,
                lots=pos_lots,
                raw_pnl=raw_pnl,
                ecn_pnl=ecn_pnl,
                r_raw=r_raw,
                r_ecn=r_ecn,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_position(
        direction: int,
        entry_px: float,
        sl_px: float,
        bar_idx: int,
        sess_tag: str,
    ) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots
        nonlocal pos_spread_px, pos_entry_time, pos_be_done, pos_trail_active, pos_max_fav
        nonlocal ldn_trades, ny_trades, brk_traded_today, amd_traded_today

        sl_dist = abs(entry_px - sl_px)
        atr_val = atrs[bar_idx]
        if not np.isfinite(atr_val) or atr_val <= 0.0 or sl_dist <= 0.0:
            return False

        cur_spread_px = spread_pts[bar_idx] * spec.point
        if cur_spread_px > 0.25 * atr_val:
            return False

        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
        risk_usd = risk_base * RISK_PCT
        lots = round(risk_usd / (sl_dist * spec.contract_size), 2)
        if lots < 0.01:
            if 0.01 * sl_dist * spec.contract_size > risk_usd * 1.5:
                return False
            lots = 0.01

        in_pos = True
        pos_dir = direction
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_lots = lots
        pos_spread_px = cur_spread_px
        pos_entry_time = times[bar_idx]
        pos_be_done = False
        pos_trail_active = False
        pos_max_fav = entry_px

        if exit_mode == "RR20_EOD":
            pos_tp = entry_px + direction * 2.0 * sl_dist
        elif exit_mode == "RR15_EOD":
            pos_tp = entry_px + direction * 1.5 * sl_dist
        else:
            pos_tp = np.nan

        if sess_tag == "LDN":
            ldn_trades += 1
        elif sess_tag == "NY":
            ny_trades += 1
        elif sess_tag == "BRK":
            brk_traded_today = True
        elif sess_tag == "AMD":
            amd_traded_today = True
        return True

    for i in range(25, n - 1):
        t_i = times[i]
        d_i = dates[i]
        h_i = int(hours[i])
        m_i = int(mins[i])
        dow_i = int(dows[i])

        if d_i != cur_date:
            cur_date = d_i
            asia_hi = -1.0
            asia_lo = 1e18
            asia_ready = False
            ldn_ref_hi = -1.0
            ldn_ref_lo = 1e18
            ldn_ref_ready = False
            ldn_trades = 0
            ny_trades = 0
            brk_traded_today = False
            amd_traded_today = False
            pending_limit = None

        # Update session ranges (causal on closed bar i -> available only for signals after)
        # First check window bounds
        in_range = (t_i >= start_np) and (t_i <= end_np)

        # 1) Execute pending market entry at open[i] (signaled on i-1)
        if pending_market is not None and not in_pos and in_range:
            p_dir, p_anchor, _, p_sess = pending_market
            pending_market = None
            sl_p = compute_sl_price(p_dir, opens[i], p_anchor, atrs[i - 1], spec)
            if sl_p is not None:
                open_position(p_dir, opens[i], sl_p, i, p_sess)

        # 2) Execute pending limit entry (for M2_H4Trend_SMC_FVG)
        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp, p_sess = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                # Check if SL was invalidated before/on fill
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_position(1, p_lim, p_sl, i, p_sess)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_position(-1, p_lim, p_sl, i, p_sess)
                        pending_limit = None

        # 3) Manage open position on bar i (worst-case SL before TP)
        if in_pos:
            # Update peak drawdown using worst intra-bar mark-to-market
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_worst = pos_dir * (worst_px - pos_entry) * spec.contract_size * pos_lots - (pos_spread_px + spec.comm_per_lot / spec.contract_size) * spec.contract_size * pos_lots
            eq_worst = balance_ecn + float_worst
            dd_intra = (peak_eq_ecn - eq_worst) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_intra > max_dd_ecn:
                max_dd_ecn = dd_intra

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = False
            if np.isfinite(pos_tp):
                hit_tp = (highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp)

            if hit_sl:
                close_position(pos_sl, i, "SL")
            elif hit_tp:
                close_position(pos_tp, i, "TP", is_limit_exit=True)
            else:
                # Check EOD close (Friday 20:30, other days 21:45)
                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_position(closes[i], i, "EOD")
                elif exit_mode == "BE10_TRAIL_EOD":
                    init_risk = abs(pos_entry - pos_init_sl)
                    atr_v = atrs[i]
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_risk if init_risk > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= 1.5 and np.isfinite(atr_v):
                            trail_px = pos_max_fav - 1.5 * atr_v
                            if trail_px > pos_sl:
                                pos_sl = trail_px
                            pos_trail_active = True
                    else:
                        if lows[i] < pos_max_fav:
                            pos_max_fav = lows[i]
                        fav_r = (pos_entry - pos_max_fav) / init_risk if init_risk > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry - 5.0 * spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= 1.5 and np.isfinite(atr_v):
                            trail_px = pos_max_fav + 1.5 * atr_v
                            if trail_px < pos_sl:
                                pos_sl = trail_px
                            pos_trail_active = True

        # 4) Accumulate session ranges using bar i BEFORE next bar
        if 0 <= h_i < 8:
            if asia_hi < 0 or highs[i] > asia_hi:
                asia_hi = highs[i]
            if lows[i] < asia_lo:
                asia_lo = lows[i]
        elif h_i >= 8 and asia_hi > 0:
            asia_ready = True

        if 9 <= h_i < 14:
            if ldn_ref_hi < 0 or highs[i] > ldn_ref_hi:
                ldn_ref_hi = highs[i]
            if lows[i] < ldn_ref_lo:
                ldn_ref_lo = lows[i]
        elif h_i >= 14 and ldn_ref_hi > 0:
            ldn_ref_ready = True

        # 5) Check new signals on closed bar i (only if flat, inside range, before EOD cutoff)
        if not in_range or in_pos or pending_market is not None:
            continue

        eod_cutoff = (dow_i == 4 and (h_i > 19 or (h_i == 19 and m_i >= 30))) or (
            h_i > 20 or (h_i == 20 and m_i >= 45)
        )
        if eod_cutoff:
            continue

        atr_i = atrs[i]
        if not np.isfinite(atr_i) or atr_i <= 0.0:
            continue

        # Causal H4 trend state
        h4_c = h4_close[i]
        h4_e50 = h4_ema50[i]
        h4_e200 = h4_ema200[i]
        h4_atr = h4_atr14[i]
        h4_slp = h4_slope[i]
        if not (np.isfinite(h4_c) and np.isfinite(h4_e50) and np.isfinite(h4_e200) and np.isfinite(h4_atr)):
            continue

        h4_bull = (h4_c > h4_e50) and (h4_e50 > h4_e200) and (h4_slp > 0.0)
        h4_bear = (h4_c < h4_e50) and (h4_e50 < h4_e200) and (h4_slp < 0.0)

        # Track pullbacks for M2
        if np.isfinite(sw_lo12[i]) and lows[i] < sw_lo12[i]:
            recent_pullback_bull_idx = i
        if np.isfinite(sw_hi12[i]) and highs[i] > sw_hi12[i]:
            recent_pullback_bear_idx = i

        # ------------------------------------------------------------------
        # ARCHETYPE M0 & M1: Killzone Sweep Reversal
        # ------------------------------------------------------------------
        if strategy in ("M0_V530_Baseline", "M1_H4Trend_Sweep"):
            use_h4 = strategy == "M1_H4Trend_Sweep"
            in_ldn = (9 <= h_i < 12) and asia_ready and (ldn_trades < 1)
            in_ny = (15 <= h_i < 17) and ldn_ref_ready and (ny_trades < 1)

            ref_hi = asia_hi if in_ldn else (ldn_ref_hi if in_ny else -1.0)
            ref_lo = asia_lo if in_ldn else (ldn_ref_lo if in_ny else 1e18)
            sess_tag = "LDN" if in_ldn else ("NY" if in_ny else "")

            if sess_tag != "" and bodies[i] >= 0.35 * atr_i:
                # Bullish sweep: wick < ref_lo, close > ref_lo, bullish bar
                if (
                    lows[i] < ref_lo
                    and closes[i] > ref_lo
                    and closes[i] > opens[i]
                    and cp_bull[i] >= 0.60
                ):
                    if not use_h4 or h4_bull:
                        pending_market = (1, lows[i], closes[i], sess_tag)
                # Bearish sweep: wick > ref_hi, close < ref_hi, bearish bar
                elif (
                    highs[i] > ref_hi
                    and closes[i] < ref_hi
                    and closes[i] < opens[i]
                    and cp_bear[i] >= 0.60
                ):
                    if not use_h4 or h4_bear:
                        pending_market = (-1, highs[i], closes[i], sess_tag)

        # ------------------------------------------------------------------
        # ARCHETYPE M2: H4 Trend + Liquidity Pullback + Displacement FVG Retest
        # ------------------------------------------------------------------
        elif strategy == "M2_H4Trend_SMC_FVG":
            in_kz = (9 <= h_i < 12) or (14 <= h_i < 17)
            if in_kz and pending_limit is None:
                sess_tag = "LDN" if h_i < 12 else "NY"
                if sess_tag == "LDN" and ldn_trades >= 1:
                    continue
                if sess_tag == "NY" and ny_trades >= 1:
                    continue

                if h4_bull and bull_fvg[i] and (i - recent_pullback_bull_idx <= 6):
                    if bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i:
                        lim_px = bull_fvg_top[i]
                        anchor_lo = min(lows[max(0, i - 5) : i + 1])
                        sl_p = compute_sl_price(1, lim_px, anchor_lo, atr_i, spec)
                        if sl_p is not None:
                            pending_limit = (1, lim_px, sl_p, i + 6, sess_tag)
                elif h4_bear and bear_fvg[i] and (i - recent_pullback_bear_idx <= 6):
                    if bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i:
                        lim_px = bear_fvg_bot[i]
                        anchor_hi = max(highs[max(0, i - 5) : i + 1])
                        sl_p = compute_sl_price(-1, lim_px, anchor_hi, atr_i, spec)
                        if sl_p is not None:
                            pending_limit = (-1, lim_px, sl_p, i + 6, sess_tag)

        # ------------------------------------------------------------------
        # ARCHETYPE M3a & M3b: ICT AMD / Power of 3 (Asia A -> Sweep M -> Re-enter D)
        # ------------------------------------------------------------------
        elif strategy in ("M3a_AMD_Raw", "M3b_AMD_H4Trend"):
            use_h4 = strategy == "M3b_AMD_H4Trend"
            if asia_ready and not amd_traded_today and (8 <= h_i < 16):
                asia_rng = asia_hi - asia_lo
                if 0.25 * h4_atr <= asia_rng <= 2.20 * h4_atr:
                    # Manipulation below Asia Low -> Bullish Distribution toward Asia High
                    if (
                        lows[i] < asia_lo
                        and closes[i] > asia_lo
                        and closes[i] > opens[i]
                        and bodies[i] >= 0.35 * atr_i
                        and cp_bull[i] >= 0.60
                    ):
                        if not use_h4 or (h4_close[i] > h4_ema50[i] and h4_slp > 0.0):
                            pending_market = (1, lows[i], closes[i], "AMD")
                    # Manipulation above Asia High -> Bearish Distribution toward Asia Low
                    elif (
                        highs[i] > asia_hi
                        and closes[i] < asia_hi
                        and closes[i] < opens[i]
                        and bodies[i] >= 0.35 * atr_i
                        and cp_bear[i] >= 0.60
                    ):
                        if not use_h4 or (h4_close[i] < h4_ema50[i] and h4_slp < 0.0):
                            pending_market = (-1, highs[i], closes[i], "AMD")

        # ------------------------------------------------------------------
        # ARCHETYPE M4: H4 Trend + Tight Asia/London Range Continuation Breakout
        # ------------------------------------------------------------------
        elif strategy == "M4_H4Trend_Breakout":
            if asia_ready and not brk_traded_today and (8 <= h_i < 16):
                asia_rng = asia_hi - asia_lo
                asia_mid = 0.5 * (asia_hi + asia_lo)
                ext_dist = abs(closes[i] - h4_e50)
                if (
                    0.20 * h4_atr <= asia_rng <= 1.60 * h4_atr
                    and ext_dist <= 2.50 * h4_atr
                    and bodies[i] >= 0.50 * atr_i
                ):
                    if (
                        h4_bull
                        and closes[i] > asia_hi
                        and opens[i] <= asia_hi
                        and cp_bull[i] >= 0.65
                    ):
                        sl_anchor = max(asia_mid, closes[i] - 1.8 * atr_i)
                        pending_market = (1, sl_anchor, closes[i], "BRK")
                    elif (
                        h4_bear
                        and closes[i] < asia_lo
                        and opens[i] >= asia_lo
                        and cp_bear[i] >= 0.65
                    ):
                        sl_anchor = min(asia_mid, closes[i] + 1.8 * atr_i)
                        pending_market = (-1, sl_anchor, closes[i], "BRK")

    # Summarize metrics
    n_trades = len(trades)
    if n_trades == 0:
        metrics = {
            "trades": 0,
            "win_pct": 0.0,
            "raw_net": 0.0,
            "ecn_net": 0.0,
            "ecn_pf": 0.0,
            "exp_r": 0.0,
            "max_dd": 0.0,
        }
        return trades, metrics

    ecn_arr = np.array([t.ecn_pnl for t in trades], dtype=np.float64)
    raw_arr = np.array([t.raw_pnl for t in trades], dtype=np.float64)
    r_arr = np.array([t.r_ecn for t in trades], dtype=np.float64)

    wins = int((ecn_arr > 0).sum())
    gross_win = float(ecn_arr[ecn_arr > 0].sum())
    gross_loss = float(abs(ecn_arr[ecn_arr < 0].sum()))
    pf = gross_win / gross_loss if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)

    metrics = {
        "trades": n_trades,
        "win_pct": wins / n_trades * 100.0,
        "raw_net": float(raw_arr.sum()),
        "ecn_net": float(ecn_arr.sum()),
        "ecn_pf": pf,
        "exp_r": float(r_arr.mean()),
        "max_dd": max_dd_ecn,
    }
    return trades, metrics


def aggregate_portfolio(all_trades: List[TradeRecord]) -> Dict[str, float]:
    if not all_trades:
        return {
            "trades": 0,
            "win_pct": 0.0,
            "raw_net": 0.0,
            "ecn_net": 0.0,
            "ecn_pf": 0.0,
            "exp_r": 0.0,
            "max_dd": 0.0,
        }
    sorted_tr = sorted(all_trades, key=lambda x: x.exit_time)
    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0
    for tr in sorted_tr:
        bal += tr.ecn_pnl
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    ecn_arr = np.array([t.ecn_pnl for t in sorted_tr], dtype=np.float64)
    raw_arr = np.array([t.raw_pnl for t in sorted_tr], dtype=np.float64)
    r_arr = np.array([t.r_ecn for t in sorted_tr], dtype=np.float64)
    wins = int((ecn_arr > 0).sum())
    gw = float(ecn_arr[ecn_arr > 0].sum())
    gl = float(abs(ecn_arr[ecn_arr < 0].sum()))
    pf = gw / gl if gl > 0 else (99.0 if gw > 0 else 0.0)
    return {
        "trades": len(sorted_tr),
        "win_pct": wins / len(sorted_tr) * 100.0,
        "raw_net": float(raw_arr.sum()),
        "ecn_net": float(ecn_arr.sum()),
        "ecn_pf": pf,
        "exp_r": float(r_arr.mean()),
        "max_dd": max_dd,
    }


def df_to_md(df: pd.DataFrame) -> str:
    cols = [str(c) for c in df.columns]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    rows = []
    for _, row in df.iterrows():
        vals = []
        for c in df.columns:
            v = row[c]
            if isinstance(v, (float, np.floating)):
                vals.append(f"{v:.2f}" if np.isfinite(v) else "-")
            elif pd.isna(v):
                vals.append("-")
            else:
                vals.append(str(v))
        rows.append("| " + " | ".join(vals) + " |")
    return "\n".join([header, sep, *rows])


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6 Multi-Asset Quant Research")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    datasets: Dict[str, pd.DataFrame] = {}
    for sym, spec in SPECS.items():
        df = load_symbol_data(args.data_dir, spec)
        if df is not None and len(df) > 100:
            datasets[sym] = df
            print(
                f"[DATA] {sym}: {len(df):,} M15 bar | "
                f"{df['time'].iloc[0]} -> {df['time'].iloc[-1]}"
            )
        else:
            print(f"[SKIP] {sym}: CSV bulunamadi ({args.data_dir})")

    if not datasets:
        print(
            "\nHATA: Veri seti bulunamadi. MT5'te Scripts -> Export_V6_Dataset "
            "calistirdiktan sonra tekrar deneyin."
        )
        return

    # ======================================================================
    # PHASE 1: TRAIN (2020-2023)
    # ======================================================================
    train_rows = []
    train_portfolios: Dict[Tuple[str, str], Dict[str, float]] = {}

    for strat in STRATEGIES:
        for ex in EXITS:
            port_trades: List[TradeRecord] = []
            for sym, df in datasets.items():
                trs, m = simulate_strategy(df, SPECS[sym], strat, ex, TRAIN_START, TRAIN_END)
                port_trades.extend(trs)
                train_rows.append(
                    {
                        "Strategy": strat,
                        "Exit": ex,
                        "Symbol": sym,
                        **m,
                    }
                )
            pm = aggregate_portfolio(port_trades)
            train_portfolios[(strat, ex)] = pm
            train_rows.append(
                {
                    "Strategy": strat,
                    "Exit": ex,
                    "Symbol": "PORTFOLIO",
                    **pm,
                }
            )

    train_df = pd.DataFrame(train_rows)
    port_train = (
        train_df[train_df["Symbol"] == "PORTFOLIO"]
        .sort_values(["ecn_net", "ecn_pf"], ascending=[False, False])
        .reset_index(drop=True)
    )

    print("\n=== TABLE 1: TRAIN (2020-2023) PORTFOLIO RANKING ($7/lot ECN dahil) ===")
    print(port_train.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    # Select top Train-passing candidates + M0_V530_Baseline for Blind OOS verification
    passing = port_train[
        (port_train["ecn_net"] > 0.0)
        & (port_train["ecn_pf"] >= 1.05)
        & (port_train["trades"] >= 40)
    ][["Strategy", "Exit"]].values.tolist()

    selected: List[Tuple[str, str]] = [("M0_V530_Baseline", "RR20_EOD")]
    for s, e in passing[:5]:
        if (s, e) not in selected:
            selected.append((s, e))
    if len(selected) == 1:
        # Take top 3 from Train even if borderline for diagnostics
        for _, row in port_train.head(3).iterrows():
            pair = (row["Strategy"], row["Exit"])
            if pair not in selected:
                selected.append(pair)

    # ======================================================================
    # PHASE 2: BLIND OOS (2024-2026)
    # ======================================================================
    oos_rows = []
    yearly_rows = []
    for strat, ex in selected:
        port_oos: List[TradeRecord] = []
        port_all: List[TradeRecord] = []
        for sym, df in datasets.items():
            trs_oos, m_oos = simulate_strategy(df, SPECS[sym], strat, ex, OOS_START, OOS_END)
            trs_tr, _ = simulate_strategy(df, SPECS[sym], strat, ex, TRAIN_START, TRAIN_END)
            port_oos.extend(trs_oos)
            port_all.extend(trs_tr + trs_oos)
            oos_rows.append(
                {
                    "Strategy": strat,
                    "Exit": ex,
                    "Symbol": sym,
                    **m_oos,
                }
            )
        pm_oos = aggregate_portfolio(port_oos)
        prop_ok = (
            pm_oos["ecn_net"] > 0.0
            and pm_oos["ecn_pf"] >= 1.15
            and pm_oos["max_dd"] < 7.5
        )
        oos_rows.append(
            {
                "Strategy": strat,
                "Exit": ex,
                "Symbol": "PORTFOLIO",
                **pm_oos,
                "PropPass": "PASS" if prop_ok else "FAIL",
            }
        )

        # Yearly breakdown
        yr_map: Dict[int, float] = {}
        for tr in port_all:
            yr_map[tr.year] = yr_map.get(tr.year, 0.0) + tr.ecn_pnl
        yearly_rows.append(
            {
                "Strategy": strat,
                "Exit": ex,
                **{str(y): round(yr_map.get(y, 0.0), 2) for y in range(2020, 2027)},
            }
        )

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    print("\n=== TABLE 2: BLIND OOS (2024-2026) VERIFICATION ($7/lot ECN dahil) ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — PORTFOLIO ===")
    print(yearly_df.to_string(index=False))

    # Write clean Markdown report
    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 17:03 (+03:00) -->",
        "# SMC Bot V6 Kantitatif Arastirma Raporu",
        "",
        f"- **Veri Klasoru:** `{args.data_dir}`",
        f"- **Semboller:** {', '.join(datasets.keys())}",
        "- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + `\\$7/lot` ECN komisyonu (`0.5%` risk)",
        "",
        "## 1. TRAIN (2020–2023) Portfoy Siralamasi",
        "",
        df_to_md(port_train),
        "",
        "## 2. BLIND OOS (2024–2026) Dogrulama",
        "",
        df_to_md(oos_df),
        "",
        "## 3. Yillik ECN Net Kâr/Zarar Dagilimi (`$`)",
        "",
        df_to_md(yearly_df),
        "",
    ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
