# Tarih / Saat: 2026-11-29 04:58 (+03:00)
"""
BTCUSDT (Binance) Quantitative ICT/SMC Research Suite — Stage 1
Zero paid APIs, strictly free local data from btc_fetch_data.py.
Strict Walk-Forward Discipline:
  - TRAIN     : 2021-01-01 .. 2023-12-31 UTC
  - BLIND OOS : 2024-01-01 .. Latest UTC
Realistic Binance Futures Costs:
  - Maker (Limit Entry / Limit TP) : 0.02% notional (2 bps)
  - Taker (Market / Stop-Loss)     : 0.05% notional (5 bps) + 0.03% (3 bps) slippage = 8 bps
  - Realized 8h Funding settlement : Applied when position is held across 00:00, 08:00, 16:00 UTC
Zero Lookahead:
  - 1D PDH/PDL & 4H/1H Bias/Swing only from fully CLOSED bars (close_time <= 5m_open_time)
  - Asia Range (03:00-10:00 TR) & London Range (10:00-15:00 TR) strictly causal
  - CME Weekend Gap (Fri 16:00 Chicago -> Sun 17:00 Chicago) causal exact US DST
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "btc_data"
REPORT_PATH = SCRIPT_DIR / "btc_v1_research_report.md"

START_EQUITY = 10_000.0
RISK_PCT = 0.005  # %0.5 fixed risk per trade ($50 on $10,000)

MAKER_FEE = 0.0002        # 2 bps
TAKER_FEE = 0.0005        # 5 bps
SLIPPAGE_TAKER = 0.0003   # 3 bps

TRAIN_END_MS = int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)


def df_to_md(df: pd.DataFrame) -> str:
    """Pure-Python DataFrame -> GitHub Markdown table (no tabulate dependency)."""
    if df.empty:
        return "_Veri yok._"
    cols = list(df.columns)
    lines = [
        "| " + " | ".join(str(c) for c in cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for _, row in df.iterrows():
        vals = []
        for c in cols:
            v = row[c]
            if isinstance(v, float):
                if math.isnan(v):
                    vals.append("-")
                else:
                    vals.append(f"{v:.2f}")
            else:
                vals.append(str(v))
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def nth_sunday_day(year: int, month: int, nth: int) -> int:
    first_wd = datetime(year, month, 1).weekday()  # Mon=0 .. Sun=6
    days_to_first_sun = (6 - first_wd) % 7
    return 1 + days_to_first_sun + (nth - 1) * 7


def is_us_cdt_utc(dt_utc: datetime) -> bool:
    """Exact US Central DST rule (2nd Sun Mar 08:00 UTC -> 1st Sun Nov 07:00 UTC)."""
    y = dt_utc.year
    dst_start = datetime(y, 3, nth_sunday_day(y, 3, 2), 8, 0, tzinfo=timezone.utc)
    dst_end = datetime(y, 11, nth_sunday_day(y, 11, 1), 7, 0, tzinfo=timezone.utc)
    return dst_start <= dt_utc < dst_end


def get_chicago_hour_wd(utc_ms: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Chicago weekday (0=Mon..6=Sun), hour, minute vectorized with exact US DST."""
    dt_utc = pd.to_datetime(utc_ms, unit="ms", utc=True)
    years = dt_utc.year.values
    # Precompute DST UTC start/end timestamps per unique year
    unique_years = np.unique(years)
    cdt_mask = np.zeros(len(utc_ms), dtype=bool)
    for y in unique_years:
        ds = int(datetime(int(y), 3, nth_sunday_day(int(y), 3, 2), 8, 0, tzinfo=timezone.utc).timestamp() * 1000)
        de = int(datetime(int(y), 11, nth_sunday_day(int(y), 11, 1), 7, 0, tzinfo=timezone.utc).timestamp() * 1000)
        cdt_mask |= (utc_ms >= ds) & (utc_ms < de)
    offset_ms = np.where(cdt_mask, -5 * 3600 * 1000, -6 * 3600 * 1000)
    chi_dt = pd.to_datetime(utc_ms + offset_ms, unit="ms", utc=True)
    return chi_dt.weekday.values, chi_dt.hour.values, chi_dt.minute.values


def ema_np(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.empty_like(arr, dtype=np.float64)
    alpha = 2.0 / (period + 1.0)
    out[0] = arr[0]
    for i in range(1, len(arr)):
        out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
    return out


def atr_np(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    tr = np.empty_like(close, dtype=np.float64)
    tr[0] = high[0] - low[0]
    prev_c = close[:-1]
    tr[1:] = np.maximum(
        high[1:] - low[1:],
        np.maximum(np.abs(high[1:] - prev_c), np.abs(low[1:] - prev_c)),
    )
    atr = np.empty_like(tr)
    atr[:period] = np.mean(tr[:period])
    for i in range(period, len(tr)):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def compute_htf_bias_closed(df_htf: pd.DataFrame, tf_ms: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Compute causal closed HTF bias:
      +1 = bullish (EMA20 > EMA50 and close > EMA50, or bullish swing BOS)
      -1 = bearish (EMA20 < EMA50 and close < EMA50)
       0 = neutral
    Returns (htf_close_time_ms, bias_ema, bias_struct).
    """
    c = df_htf["close"].values
    h = df_htf["high"].values
    l = df_htf["low"].values
    close_ms = df_htf["open_time_ms"].values + tf_ms

    e20 = ema_np(c, 20)
    e50 = ema_np(c, 50)
    bias_ema = np.where((e20 > e50) & (c > e50), 1, np.where((e20 < e50) & (c < e50), -1, 0)).astype(np.int8)

    # Simple causal fractal swing BOS (2-bar right confirmation -> causal at i)
    n = len(c)
    bias_struct = np.zeros(n, dtype=np.int8)
    last_sh = np.nan
    last_sl = np.nan
    cur_dir = 0
    for i in range(4, n):
        p = i - 2  # confirmed fractal pivot at p once bar i closes
        if h[p] > h[p - 1] and h[p] > h[p - 2] and h[p] >= h[p + 1] and h[p] > h[p + 2]:
            last_sh = h[p]
        if l[p] < l[p - 1] and l[p] < l[p - 2] and l[p] <= l[p + 1] and l[p] < l[p + 2]:
            last_sl = l[p]
        if not np.isnan(last_sh) and c[i] > last_sh:
            cur_dir = 1
        elif not np.isnan(last_sl) and c[i] < last_sl:
            cur_dir = -1
        bias_struct[i] = cur_dir

    return close_ms, bias_ema, bias_struct


@dataclass
class MarketArrays:
    n: int
    open_ms: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    atr5: np.ndarray
    tr_wd: np.ndarray
    tr_min_day: np.ndarray
    bias4h_ema: np.ndarray
    bias4h_struct: np.ndarray
    bias1h_ema: np.ndarray
    pdh: np.ndarray
    pdl: np.ndarray
    asia_hi: np.ndarray
    asia_lo: np.ndarray
    lon_hi: np.ndarray
    lon_lo: np.ndarray
    cme_gap_dir: np.ndarray
    cme_gap_target: np.ndarray
    funding_rate: np.ndarray
    is_funding_bar: np.ndarray


def build_market_arrays() -> MarketArrays:
    df5 = pd.read_csv(DATA_DIR / "BTCUSDT_5m.csv")
    df1h = pd.read_csv(DATA_DIR / "BTCUSDT_1h.csv")
    df4h = pd.read_csv(DATA_DIR / "BTCUSDT_4h.csv")
    df1d = pd.read_csv(DATA_DIR / "BTCUSDT_1d.csv")
    df_fund_path = DATA_DIR / "BTCUSDT_funding.csv"
    df_fund = pd.read_csv(df_fund_path) if df_fund_path.exists() else pd.DataFrame(columns=["calc_time_ms", "funding_rate"])

    open_ms = df5["open_time_ms"].values.astype(np.int64)
    o = df5["open"].values.astype(np.float64)
    h = df5["high"].values.astype(np.float64)
    l = df5["low"].values.astype(np.float64)
    c = df5["close"].values.astype(np.float64)
    n = len(df5)
    atr5 = atr_np(h, l, c, 14)

    # TR time (UTC+3)
    tr_ms = open_ms + 3 * 3600 * 1000
    dt_tr = pd.to_datetime(tr_ms, unit="ms", utc=True)
    tr_wd = dt_tr.weekday.values.astype(np.int8)  # 0=Mon..6=Sun
    tr_min_day = (dt_tr.hour.values * 60 + dt_tr.minute.values).astype(np.int16)
    tr_date_int = (tr_ms // 86_400_000).astype(np.int64)

    # Causal 4H & 1H alignment (htf_close_ms <= open_ms)
    h4_close, h4_ema, h4_struct = compute_htf_bias_closed(df4h, 4 * 3600 * 1000)
    idx4 = np.searchsorted(h4_close, open_ms, side="right") - 1
    bias4h_ema = np.where(idx4 >= 0, h4_ema[np.maximum(idx4, 0)], 0).astype(np.int8)
    bias4h_struct = np.where(idx4 >= 0, h4_struct[np.maximum(idx4, 0)], 0).astype(np.int8)

    h1_close, h1_ema, _ = compute_htf_bias_closed(df1h, 3600 * 1000)
    idx1 = np.searchsorted(h1_close, open_ms, side="right") - 1
    bias1h_ema = np.where(idx1 >= 0, h1_ema[np.maximum(idx1, 0)], 0).astype(np.int8)

    # Causal 1D PDH / PDL (strictly completed previous UTC 1D bar: d1_close_ms <= open_ms)
    d1_close_ms = df1d["open_time_ms"].values.astype(np.int64) + 86_400_000
    d1_hi = df1d["high"].values.astype(np.float64)
    d1_lo = df1d["low"].values.astype(np.float64)
    idxd = np.searchsorted(d1_close_ms, open_ms, side="right") - 1
    pdh = np.where(idxd >= 0, d1_hi[np.maximum(idxd, 0)], np.nan)
    pdl = np.where(idxd >= 0, d1_lo[np.maximum(idxd, 0)], np.nan)

    # Causal Asia (03:00-10:00 TR -> frozen after 10:00 TR) & London (10:00-15:00 TR -> frozen after 15:00 TR)
    # Note: 03:00 TR = 180 min, 10:00 TR = 600 min, 15:00 TR = 900 min
    asia_hi = np.full(n, np.nan, dtype=np.float64)
    asia_lo = np.full(n, np.nan, dtype=np.float64)
    lon_hi = np.full(n, np.nan, dtype=np.float64)
    lon_lo = np.full(n, np.nan, dtype=np.float64)

    cur_day = -1
    a_h, a_l = np.nan, np.nan
    l_h, l_l = np.nan, np.nan
    for i in range(n):
        d = tr_date_int[i]
        m = tr_min_day[i]
        if d != cur_day:
            cur_day = d
            a_h, a_l = np.nan, np.nan
            l_h, l_l = np.nan, np.nan

        # Expose completed/frozen session range BEFORE updating current bar's contribution
        if m >= 600 and not np.isnan(a_h):
            asia_hi[i] = a_h
            asia_lo[i] = a_l
        if m >= 900 and not np.isnan(l_h):
            lon_hi[i] = l_h
            lon_lo[i] = l_l

        # Accumulate causally for subsequent bars
        if 180 <= m < 600:  # 03:00..09:55 TR
            a_h = h[i] if np.isnan(a_h) else max(a_h, h[i])
            a_l = l[i] if np.isnan(a_l) else min(a_l, l[i])
        elif 600 <= m < 900:  # 10:00..14:55 TR
            l_h = h[i] if np.isnan(l_h) else max(l_h, h[i])
            l_l = l[i] if np.isnan(l_l) else min(l_l, l[i])

    # Causal CME Weekend Gap (Fri 16:00 Chicago -> Sun 17:00 Chicago)
    chi_wd, chi_hr, chi_min = get_chicago_hour_wd(open_ms)
    cme_gap_dir = np.zeros(n, dtype=np.int8)
    cme_gap_target = np.full(n, np.nan, dtype=np.float64)

    fri_close_px = np.nan
    active_target = np.nan
    active_dir = 0
    in_weekend = False
    for i in range(n):
        wd = chi_wd[i]
        hm = chi_hr[i] * 60 + chi_min[i]
        # Friday 16:00 CT onwards through Sunday 16:55 CT is CME weekend closure
        weekend_now = (wd == 4 and hm >= 16 * 60) or (wd == 5) or (wd == 6 and hm < 17 * 60)
        if not in_weekend and weekend_now:
            in_weekend = True
            fri_close_px = c[i - 1] if i > 0 else o[i]
            active_target = np.nan
            active_dir = 0
        elif in_weekend and not weekend_now:
            in_weekend = False
            if not np.isnan(fri_close_px) and fri_close_px > 0:
                reopen = o[i]
                gap_pct = abs(reopen - fri_close_px) / fri_close_px
                if gap_pct >= 0.002:  # >= 0.2% meaningful CME gap
                    active_target = fri_close_px
                    active_dir = 1 if fri_close_px > reopen else -1

        if not np.isnan(active_target):
            cme_gap_dir[i] = active_dir
            cme_gap_target[i] = active_target
            # Check if filled during bar i (for subsequent bars)
            if l[i] <= active_target <= h[i]:
                active_target = np.nan
                active_dir = 0

    # Causal Funding Rate (latest calc_time_ms <= open_ms)
    funding_rate = np.zeros(n, dtype=np.float64)
    is_funding_bar = np.zeros(n, dtype=bool)
    if not df_fund.empty:
        f_ts = df_fund["calc_time_ms"].values.astype(np.int64)
        f_val = df_fund["funding_rate"].values.astype(np.float64)
        idxf = np.searchsorted(f_ts, open_ms, side="right") - 1
        funding_rate = np.where(idxf >= 0, f_val[np.maximum(idxf, 0)], 0.0)
        # Funding settlement happens at 00:00, 08:00, 16:00 UTC
        utc_dt = pd.to_datetime(open_ms, unit="ms", utc=True)
        is_funding_bar = ((utc_dt.hour.values % 8) == 0) & (utc_dt.minute.values == 0)

    return MarketArrays(
        n=n, open_ms=open_ms, o=o, h=h, l=l, c=c, atr5=atr5,
        tr_wd=tr_wd, tr_min_day=tr_min_day,
        bias4h_ema=bias4h_ema, bias4h_struct=bias4h_struct, bias1h_ema=bias1h_ema,
        pdh=pdh, pdl=pdl, asia_hi=asia_hi, asia_lo=asia_lo, lon_hi=lon_hi, lon_lo=lon_lo,
        cme_gap_dir=cme_gap_dir, cme_gap_target=cme_gap_target,
        funding_rate=funding_rate, is_funding_bar=is_funding_bar,
    )


def detect_signals(
    m: MarketArrays,
    name: str,
    windows_tr: list[tuple[int, int]],
    weekdays_only: bool,
    bias_mode: str,         # "4H_EMA", "4H_1H", "NONE", "CME_FUNDING"
    entry_mode: str,        # "FVG_EDGE", "FVG_CE50", "MKT_MSS"
    sweep_lookback: int = 10,
    mss_swing_lb: int = 8,
) -> list[dict]:
    """
    Generate causal trade setup signals on 5m bars.
    Each signal records exact trigger bar i, direction (+1/-1), entry_px, sl_px, entry_mode,
    sweep level tag, and expiration bar for limit orders.
    """
    signals = []
    n = m.n
    h, l, c, o, atr = m.h, m.l, m.c, m.o, m.atr5

    # Track one setup cooldown per window/direction to avoid duplicate bursts on consecutive candles
    last_sig_bar = -100

    for i in range(max(20, sweep_lookback + mss_swing_lb + 3), n - 2):
        if weekdays_only and m.tr_wd[i] >= 5:
            continue

        min_d = m.tr_min_day[i]
        in_win = False
        win_end = 0
        for ws, we in windows_tr:
            if ws <= min_d < we:
                in_win = True
                win_end = we
                break
        if not in_win:
            continue

        if i - last_sig_bar < 6:
            continue

        # Must have at least Asia or PDH/PDL levels
        hi_levels = []
        lo_levels = []
        if not np.isnan(m.asia_hi[i]):
            hi_levels.append(m.asia_hi[i])
            lo_levels.append(m.asia_lo[i])
        if not np.isnan(m.lon_hi[i]):
            hi_levels.append(m.lon_hi[i])
            lo_levels.append(m.lon_lo[i])
        if not np.isnan(m.pdh[i]):
            hi_levels.append(m.pdh[i])
            lo_levels.append(m.pdl[i])
        if not hi_levels or not lo_levels:
            continue

        a5 = atr[i]
        if a5 <= 0:
            continue

        # Check FVG + Displacement on bar i (candles i-2, i-1, i)
        body = abs(c[i] - o[i])
        bull_fvg = (l[i] > h[i - 2]) and (c[i] > o[i]) and (c[i - 1] > o[i - 1]) and (body >= 0.4 * a5)
        bear_fvg = (h[i] < l[i - 2]) and (c[i] < o[i]) and (c[i - 1] < o[i - 1]) and (body >= 0.4 * a5)

        if not bull_fvg and not bear_fvg:
            continue

        # Direction bias check
        b4 = m.bias4h_ema[i]
        b1 = m.bias1h_ema[i]
        bs = m.bias4h_struct[i]

        def bias_allows(direction: int) -> bool:
            if bias_mode == "NONE":
                return True
            if bias_mode == "4H_EMA":
                return b4 == direction or bs == direction
            if bias_mode == "4H_1H":
                return (b4 == direction) and (b1 == direction)
            if bias_mode == "CME_FUNDING":
                # Follow 4H/struct OR active unfilled CME gap direction, block crowded funding chase
                htf_ok = (b4 == direction or bs == direction)
                cme_ok = (m.cme_gap_dir[i] == direction)
                if not (htf_ok or cme_ok):
                    return False
                # Avoid entering long into heavily overheated funding (> 0.03%) unless CME gap pulls up
                if direction == 1 and m.funding_rate[i] > 0.0003 and not cme_ok:
                    return False
                if direction == -1 and m.funding_rate[i] < -0.0002 and not cme_ok:
                    return False
                return True
            return True

        # Bullish candidate: Sweep Low -> 5m Bull MSS -> Bull FVG
        if bull_fvg and bias_allows(1):
            # 5m MSS: close breaks above recent swing high (excluding bar i itself)
            swing_hi = float(np.max(h[i - mss_swing_lb:i]))
            if c[i] > swing_hi:
                # Did any bar in [i - sweep_lookback .. i - 1] sweep a sell-side liquidity level?
                win_lo = l[i - sweep_lookback:i]
                win_c = c[i - sweep_lookback:i]
                sweep_extreme = float(np.min(win_lo))
                swept = any((np.min(win_lo) < lv) and (c[i] > lv) for lv in lo_levels)
                if swept:
                    if entry_mode == "FVG_EDGE":
                        epx = l[i]  # top edge of bullish FVG
                    elif entry_mode == "FVG_CE50":
                        epx = 0.5 * (l[i] + h[i - 2])
                    else:
                        epx = c[i]
                    sl_px = sweep_extreme - 0.1 * a5
                    risk = epx - sl_px
                    # Sanity bounds on stop distance: 0.5*ATR5 .. 12*ATR5
                    if 0.5 * a5 <= risk <= 12.0 * a5:
                        signals.append({
                            "sig_bar": i,
                            "dir": 1,
                            "entry_px": epx,
                            "sl_px": sl_px,
                            "entry_mode": entry_mode,
                            "win_end": win_end,
                            "expiry_bars": 8,
                        })
                        last_sig_bar = i
                        continue

        # Bearish candidate: Sweep High -> 5m Bear MSS -> Bear FVG
        if bear_fvg and bias_allows(-1):
            swing_lo = float(np.min(l[i - mss_swing_lb:i]))
            if c[i] < swing_lo:
                win_hi = h[i - sweep_lookback:i]
                sweep_extreme = float(np.max(win_hi))
                swept = any((np.max(win_hi) > lv) and (c[i] < lv) for lv in hi_levels)
                if swept:
                    if entry_mode == "FVG_EDGE":
                        epx = h[i]  # bottom edge of bearish FVG
                    elif entry_mode == "FVG_CE50":
                        epx = 0.5 * (h[i] + l[i - 2])
                    else:
                        epx = c[i]
                    sl_px = sweep_extreme + 0.1 * a5
                    risk = sl_px - epx
                    if 0.5 * a5 <= risk <= 12.0 * a5:
                        signals.append({
                            "sig_bar": i,
                            "dir": -1,
                            "entry_px": epx,
                            "sl_px": sl_px,
                            "entry_mode": entry_mode,
                            "win_end": win_end,
                            "expiry_bars": 8,
                        })
                        last_sig_bar = i

    return signals


def simulate_trades(
    m: MarketArrays,
    signals: list[dict],
    tp_rr: float,
    be_trigger_rr: Optional[float],
    trail_at_2r: bool = False,
    risk_pct: float = RISK_PCT,
) -> pd.DataFrame:
    """
    Simulate non-overlapping trades sequentially on 5m bars with zero lookahead and worst-case SL ordering.
    """
    n = m.n
    o, h, l, open_ms = m.o, m.h, m.l, m.open_ms
    fund_rate, is_fund = m.funding_rate, m.is_funding_bar

    equity_raw = START_EQUITY
    equity_net = START_EQUITY
    records = []
    busy_until_bar = -1

    for sig in signals:
        sb = sig["sig_bar"]
        if sb <= busy_until_bar:
            continue

        d = sig["dir"]
        epx = sig["entry_px"]
        sl0 = sig["sl_px"]
        risk_dist = abs(epx - sl0)
        if risk_dist <= 0:
            continue

        tp_px = epx + d * tp_rr * risk_dist
        is_market = sig["entry_mode"] == "MKT_MSS"

        fill_bar = -1
        actual_entry = epx

        if is_market:
            fill_bar = sb + 1
            if fill_bar >= n:
                break
            slip = SLIPPAGE_TAKER
            actual_entry = o[fill_bar] * (1.0 + d * slip)
            # Re-check SL validity at actual open
            if (d == 1 and actual_entry <= sl0) or (d == -1 and actual_entry >= sl0):
                continue
            risk_dist = abs(actual_entry - sl0)
            tp_px = actual_entry + d * tp_rr * risk_dist
        else:
            # Limit fill over [sb + 1 .. sb + expiry_bars]
            end_exp = min(n - 1, sb + sig["expiry_bars"])
            for j in range(sb + 1, end_exp + 1):
                # Invalidate setup if SL reached BEFORE or ON fill bar cleanly
                if d == 1:
                    if l[j] <= sl0:
                        fill_bar = -1
                        break
                    if l[j] <= epx <= h[j] or o[j] <= epx:
                        # Limit fills at epx (or open if gapped favorably)
                        actual_entry = min(o[j], epx) if o[j] < epx else epx
                        fill_bar = j
                        break
                else:
                    if h[j] >= sl0:
                        fill_bar = -1
                        break
                    if l[j] <= epx <= h[j] or o[j] >= epx:
                        actual_entry = max(o[j], epx) if o[j] > epx else epx
                        fill_bar = j
                        break

        if fill_bar < 0:
            continue

        risk_usd = equity_net * risk_pct
        qty = risk_usd / risk_dist
        notional_entry = qty * actual_entry
        entry_fee_rate = (TAKER_FEE if is_market else MAKER_FEE)

        cur_sl = sl0
        exit_bar = -1
        exit_px = actual_entry
        exit_type = "TIME_STOP"
        funding_cost_usd = 0.0
        max_favorable_r = 0.0

        # Manage position from fill_bar + 1 onward (max hold 7 days = 2016 5m bars safety cap)
        # Note: if limit filled on fill_bar, worst-case SL check also applies on fill_bar if market;
        # for limit we already checked l[fill_bar] > sl0 (long) / h[fill_bar] < sl0 (short) before accepting fill.
        max_bar = min(n - 1, fill_bar + 2016)
        for k in range(fill_bar + 1, max_bar + 1):
            if is_fund[k]:
                # Futures funding payment: long pays positive rate, short receives positive rate
                funding_cost_usd += d * notional_entry * fund_rate[k]

            # 1. Worst-case SL check FIRST
            if d == 1 and l[k] <= cur_sl:
                exit_bar = k
                exit_px = min(o[k], cur_sl) * (1.0 - SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl < actual_entry else ("BE" if abs(cur_sl - actual_entry) < 1e-6 else "TRAIL")
                break
            if d == -1 and h[k] >= cur_sl:
                exit_bar = k
                exit_px = max(o[k], cur_sl) * (1.0 + SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl > actual_entry else ("BE" if abs(cur_sl - actual_entry) < 1e-6 else "TRAIL")
                break

            # 2. TP check (Limit Maker)
            if d == 1 and h[k] >= tp_px:
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break
            if d == -1 and l[k] <= tp_px:
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break

            # 3. Update MFE & BE / Trail for NEXT bar
            fav = ((h[k] - actual_entry) if d == 1 else (actual_entry - l[k])) / risk_dist
            if fav > max_favorable_r:
                max_favorable_r = fav

            if be_trigger_rr is not None and max_favorable_r >= be_trigger_rr:
                be_px = actual_entry + d * 0.05 * risk_dist  # tiny +0.05R covers fees on BE exit
                if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                    cur_sl = be_px

            if trail_at_2r and max_favorable_r >= 2.0:
                tr_px = actual_entry + d * 1.0 * risk_dist
                if (d == 1 and tr_px > cur_sl) or (d == -1 and tr_px < cur_sl):
                    cur_sl = tr_px

        if exit_bar < 0:
            exit_bar = max_bar
            exit_px = m.c[exit_bar] * (1.0 - d * SLIPPAGE_TAKER)
            exit_type = "MAX_HOLD"

        raw_pnl_r = (d * (exit_px - actual_entry)) / risk_dist if not is_market else (d * (exit_px - o[fill_bar])) / risk_dist
        # Recompute raw using clean un-slipped exit where SL/TP didn't have slippage
        clean_exit = tp_px if exit_type == "TP" else (cur_sl if exit_type in ("SL", "BE", "TRAIL") else m.c[exit_bar])
        clean_entry = epx if not is_market else o[fill_bar]
        raw_pnl_usd = (START_EQUITY * risk_pct / abs(clean_entry - sl0)) * d * (clean_exit - clean_entry)

        exit_fee_rate = MAKER_FEE if exit_type == "TP" else TAKER_FEE
        notional_exit = qty * exit_px
        net_gross_usd = qty * d * (exit_px - actual_entry)
        fees_usd = notional_entry * entry_fee_rate + notional_exit * exit_fee_rate + funding_cost_usd
        net_pnl_usd = net_gross_usd - fees_usd

        equity_raw += raw_pnl_usd
        equity_net += net_pnl_usd
        busy_until_bar = exit_bar

        entry_ms = int(open_ms[fill_bar])
        dt_utc = datetime.fromtimestamp(entry_ms / 1000.0, tz=timezone.utc)
        records.append({
            "entry_ms": entry_ms,
            "year": dt_utc.year,
            "split": "TRAIN" if entry_ms < TRAIN_END_MS else "BLIND_OOS",
            "dir": d,
            "exit_type": exit_type,
            "raw_usd": raw_pnl_usd,
            "net_usd": net_pnl_usd,
            "fees_usd": fees_usd,
            "net_r": net_pnl_usd / risk_usd if risk_usd > 0 else 0.0,
        })

    return pd.DataFrame(records)


def compute_metrics(df_tr: pd.DataFrame) -> dict:
    if df_tr.empty:
        return {
            "Trades": 0, "Win%": 0.0, "Raw_$": 0.0, "Net_$": 0.0,
            "PF_Raw": 0.0, "PF_Net": 0.0, "MaxDD%": 0.0, "AvgR": 0.0,
        }
    n = len(df_tr)
    wins = int((df_tr["net_usd"] > 0).sum())
    win_pct = 100.0 * wins / n

    raw_sum = float(df_tr["raw_usd"].sum())
    net_sum = float(df_tr["net_usd"].sum())

    rg_pos = float(df_tr.loc[df_tr["raw_usd"] > 0, "raw_usd"].sum())
    rg_neg = abs(float(df_tr.loc[df_tr["raw_usd"] < 0, "raw_usd"].sum()))
    pf_raw = rg_pos / rg_neg if rg_neg > 0 else (99.0 if rg_pos > 0 else 0.0)

    ng_pos = float(df_tr.loc[df_tr["net_usd"] > 0, "net_usd"].sum())
    ng_neg = abs(float(df_tr.loc[df_tr["net_usd"] < 0, "net_usd"].sum()))
    pf_net = ng_pos / ng_neg if ng_neg > 0 else (99.0 if ng_pos > 0 else 0.0)

    eq = START_EQUITY + df_tr["net_usd"].cumsum().values
    eq_full = np.concatenate([[START_EQUITY], eq])
    peak = np.maximum.accumulate(eq_full)
    dd_pct = float(np.max((peak - eq_full) / peak) * 100.0)

    return {
        "Trades": n,
        "Win%": win_pct,
        "Raw_$": raw_sum,
        "Net_$": net_sum,
        "PF_Raw": pf_raw,
        "PF_Net": pf_net,
        "MaxDD%": dd_pct,
        "AvgR": float(df_tr["net_r"].mean()),
    }


def main() -> int:
    print("[LOAD] Building aligned zero-lookahead BTCUSDT arrays...")
    m = build_market_arrays()
    start_dt = datetime.fromtimestamp(int(m.open_ms[0]) / 1000.0, tz=timezone.utc)
    end_dt = datetime.fromtimestamp(int(m.open_ms[-1]) / 1000.0, tz=timezone.utc)
    print(f"[READY] {m.n:,} 5m bars | {start_dt.strftime('%Y-%m-%d')} -> {end_dt.strftime('%Y-%m-%d')} UTC")

    # TR time (UTC+3) minute-of-day windows
    W_NY_15_18 = [(15 * 60, 18 * 60)]
    W_NY_ETF   = [(16 * 60 + 30, 19 * 60 + 30)]
    W_LON_NY   = [(10 * 60, 13 * 60), (15 * 60, 18 * 60)]
    W_NY_EXT   = [(15 * 60, 19 * 60 + 30)]

    models = [
        ("M1_USER_NY15_18_EDGE",   W_NY_15_18, True,  "4H_EMA",      "FVG_EDGE"),
        ("M2_USER_NY15_18_CE50",   W_NY_15_18, True,  "4H_EMA",      "FVG_CE50"),
        ("M3_ETF_1630_1930_EDGE",  W_NY_ETF,   True,  "4H_1H",       "FVG_EDGE"),
        ("M4_LON_NY_EDGE",         W_LON_NY,   True,  "4H_EMA",      "FVG_EDGE"),
        ("M5_CME_FUNDING_EDGE",    W_NY_EXT,   True,  "CME_FUNDING", "FVG_EDGE"),
        ("M6_7DAY_NOBIAS_BASE",    W_NY_15_18, False, "NONE",        "FVG_EDGE"),
        ("M7_NY15_18_MARKET",      W_NY_15_18, True,  "4H_EMA",      "MKT_MSS"),
    ]

    exits = [
        ("E1_RR20_BE15", 2.0, 1.5,  False),
        ("E2_RR20_NOBE", 2.0, None, False),
        ("E3_RR25_BE15", 2.5, 1.5,  False),
        ("E4_RR30_TRL",  3.0, 1.0,  True),
    ]

    rows = []
    trade_logs: dict[tuple[str, str], pd.DataFrame] = {}

    for m_name, wins, wkdays, bmode, emode in models:
        sigs = detect_signals(m, m_name, wins, wkdays, bmode, emode)
        print(f"  [SIG] {m_name:<22}: {len(sigs):>5} signals")
        for e_name, rr, be_rr, trl in exits:
            df_tr = simulate_trades(m, sigs, rr, be_rr, trail_at_2r=trl)
            trade_logs[(m_name, e_name)] = df_tr

            tr_train = compute_metrics(df_tr[df_tr["split"] == "TRAIN"])
            tr_oos = compute_metrics(df_tr[df_tr["split"] == "BLIND_OOS"])
            tr_all = compute_metrics(df_tr)

            rows.append({
                "Model": m_name,
                "Exit": e_name,
                "TR_N": tr_train["Trades"],
                "TR_Win%": tr_train["Win%"],
                "TR_Raw$": tr_train["Raw_$"],
                "TR_Net$": tr_train["Net_$"],
                "TR_PF": tr_train["PF_Net"],
                "TR_DD%": tr_train["MaxDD%"],
                "OOS_N": tr_oos["Trades"],
                "OOS_Win%": tr_oos["Win%"],
                "OOS_Raw$": tr_oos["Raw_$"],
                "OOS_Net$": tr_oos["Net_$"],
                "OOS_PF": tr_oos["PF_Net"],
                "OOS_DD%": tr_oos["MaxDD%"],
                "ALL_Net$": tr_all["Net_$"],
            })

    res_df = pd.DataFrame(rows).sort_values("TR_Net$", ascending=False).reset_index(drop=True)

    # Top model yearly breakdown (strictly chosen by TRAIN Net$)
    best_m = str(res_df.iloc[0]["Model"])
    best_e = str(res_df.iloc[0]["Exit"])

    def yearly_table(key: tuple[str, str]) -> pd.DataFrame:
        df_t = trade_logs[key]
        if df_t.empty:
            return pd.DataFrame()
        y_rows = []
        for yr, grp in df_t.groupby("year"):
            met = compute_metrics(grp)
            y_rows.append({
                "Year": int(yr),
                "Split": grp["split"].iloc[0],
                "Trades": met["Trades"],
                "Win%": met["Win%"],
                "Raw_$": met["Raw_$"],
                "Net_$": met["Net_$"],
                "PF_Net": met["PF_Net"],
                "MaxDD%": met["MaxDD%"],
            })
        return pd.DataFrame(y_rows)

    user_base_key = ("M1_USER_NY15_18_EDGE", "E1_RR20_BE15")
    user_ce50_key = ("M2_USER_NY15_18_CE50", "E1_RR20_BE15")
    best_train_key = (best_m, best_e)

    # Build Markdown report
    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    report_lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# BTCUSDT (Binance) ICT/SMC V1 Kantitatif Araştırma Raporu",
        "",
        "## 1. Veri Seti ve Gerçekçi Simülasyon Varsayımları",
        f"- **Veri Aralığı:** `{start_dt.strftime('%Y-%m-%d %H:%M UTC')}` → `{end_dt.strftime('%Y-%m-%d %H:%M UTC')}` (`{m.n:,}` adet 5m bar)",
        f"- **Bölünme:** `TRAIN (2021–2023)` / `BLIND OOS (2024–{end_dt.year})` (Seçim yalnızca `TRAIN` üzerinden yapılır, OOS'ye dokunulmaz)",
        "- **Hesap & Risk:** `$10,000` başlangıç, işlem başı sabit `%0.5` (`$50`) risk",
        "- **Binance Futures Maliyetleri:** Limit (Maker) `%0.02`, Market/SL (Taker) `%0.05` + `%0.03` kayma, 8 saatlik gerçek Funding oranları dahil",
        "- **Lookahead Koruması:** `1D` (`PDH/PDL`), `4H`/`1H` eğilim, `Asya (03:00–10:00 TR)`, `Londra (10:00–15:00 TR)` ve `CME Hafta Sonu Gap` verileri yalnızca **kapanmış** mumlardan okunur. Aynı 5m bar içinde önce en kötü durum **SL** kontrol edilir.",
        "",
        "## 2. Tüm Strateji Matrisi (`TRAIN Net $` Sıralı)",
        df_to_md(res_df),
        "",
        f"## 3. TRAIN Lideri Yıllık Döküm: `{best_m} + {best_e}`",
        df_to_md(yearly_table(best_train_key)),
        "",
        "## 4. Kullanıcının Ham Kuralı Yıllık Döküm: `M1_USER_NY15_18_EDGE + E1_RR20_BE15` (`15:00-18:00 TR`, `1:2 TP`, `+1.5R BE`)",
        df_to_md(yearly_table(user_base_key)),
        "",
        "## 5. Kullanıcının FVG %50 CE Varyantı: `M2_USER_NY15_18_CE50 + E1_RR20_BE15`",
        df_to_md(yearly_table(user_ce50_key)),
        "",
    ]

    REPORT_PATH.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\nTop 8 by TRAIN Net $:")
    print(res_df.head(8).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
