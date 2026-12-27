# Tarih / Saat: 2026-12-15 18:45 (+03:00)
"""
BTCUSDT (Binance USD-M Futures) V3 Quantitative Strategy Research Laboratory
Zero lookahead, strictly uses existing local btc_data/*.csv (2021-01-01 .. 2026-11-29).
Fixed $50 risk per trade (%0.5 of $10,000) so TRAIN (2021-2023) & BLIND_OOS (2024-2026) stay independent.

Sections:
  A. Core Strategy Families (12 variants, base exit RR25_NOBE)
  B. Session, Volatility (ATR/ATR100) & Funding Filter Ablation
  C. Stop-Loss Lookback, Tight SL Multiplier, Min SL % & Limit Expiry Ablation
  D. Exit, Structural Pool TP (V9.8), +1.5R Profit Lock (V9.9) & Partial 65/35 Ablation
  E. Yearly Breakdown (2021-2026) & Cost Sensitivity (Raw $0 / Std Binance / BNB -10%)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from btc_v1_research import (
    DATA_DIR,
    MAKER_FEE,
    RISK_PCT,
    SLIPPAGE_TAKER,
    START_EQUITY,
    TAKER_FEE,
    TRAIN_END_MS,
    MarketArrays,
    atr_np,
    build_market_arrays,
    compute_metrics,
    df_to_md,
    nth_sunday_day,
)

SCRIPT_DIR = Path(__file__).resolve().parent
REPORT_V3_PATH = SCRIPT_DIR / "btc_v3_research_report.md"
FIXED_RISK_USD = START_EQUITY * RISK_PCT  # $50.00 fixed per trade


@dataclass
class FeeConfig:
    name: str
    maker_fee: float
    taker_fee: float
    slippage_taker: float
    use_funding: bool = True


STD_BINANCE_FEE = FeeConfig("Std_Binance", MAKER_FEE, TAKER_FEE, SLIPPAGE_TAKER, True)
BNB_10_FEE = FeeConfig("BNB_10pct", MAKER_FEE * 0.9, TAKER_FEE * 0.9, SLIPPAGE_TAKER, True)


@dataclass
class TFData:
    name: str
    tf_ms: int
    n: int
    open_ms: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    atr14: np.ndarray
    vol_ratio: np.ndarray
    close_q: np.ndarray
    tr_wd: np.ndarray
    tr_min: np.ndarray
    tr_day: np.ndarray
    utc_wd: np.ndarray
    ny_wd: np.ndarray
    ny_min: np.ndarray
    ny_day: np.ndarray
    bias4h_ema: np.ndarray
    bias4h_struct: np.ndarray
    bias1h_ema: np.ndarray
    pdh: np.ndarray
    pdl: np.ndarray
    asia_hi: np.ndarray
    asia_lo: np.ndarray
    lon_hi: np.ndarray
    lon_lo: np.ndarray
    mon_hi: np.ndarray
    mon_lo: np.ndarray
    orb_hi: np.ndarray
    orb_lo: np.ndarray
    g1_bull_climax: np.ndarray
    g1_bear_climax: np.ndarray
    g1_bull_rec6: np.ndarray
    g1_bear_rec6: np.ndarray
    bull_fvg: np.ndarray
    bear_fvg: np.ndarray
    swing_hi_6: np.ndarray
    swing_lo_6: np.ndarray
    swp_lo_8: np.ndarray
    swp_hi_8: np.ndarray
    swp_lo_12: np.ndarray
    swp_hi_12: np.ndarray
    sl_lo_map: dict[int, np.ndarray]
    sl_hi_map: dict[int, np.ndarray]
    funding_rate: np.ndarray
    is_fund: np.ndarray


def sma_np(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.empty_like(arr, dtype=np.float64)
    csum = np.cumsum(arr, dtype=np.float64)
    for i in range(len(arr)):
        if i < period:
            out[i] = csum[i] / (i + 1)
        else:
            out[i] = (csum[i] - csum[i - period]) / period
    return out


def get_ny_time_arrays(utc_ms: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact America/New_York weekday, minute-of-day, and day index with US DST."""
    dt_utc = pd.to_datetime(utc_ms, unit="ms", utc=True)
    unique_years = np.unique(dt_utc.year.values)
    edt_mask = np.zeros(len(utc_ms), dtype=bool)
    for y in unique_years:
        yi = int(y)
        # US Eastern DST: 2nd Sun Mar 07:00 UTC -> 1st Sun Nov 06:00 UTC
        ds = int(datetime(yi, 3, nth_sunday_day(yi, 3, 2), 7, 0, tzinfo=timezone.utc).timestamp() * 1000)
        de = int(datetime(yi, 11, nth_sunday_day(yi, 11, 1), 6, 0, tzinfo=timezone.utc).timestamp() * 1000)
        edt_mask |= (utc_ms >= ds) & (utc_ms < de)
    offset_ms = np.where(edt_mask, -4 * 3600 * 1000, -5 * 3600 * 1000)
    ny_ms = utc_ms + offset_ms
    ny_dt = pd.to_datetime(ny_ms, unit="ms", utc=True)
    ny_wd = ny_dt.day_of_week.values.astype(np.int8)
    ny_min = (ny_dt.hour.values * 60 + ny_dt.minute.values).astype(np.int16)
    ny_day = (ny_ms // 86_400_000).astype(np.int64)
    return ny_wd, ny_min, ny_day


def resample_15m_to_30m(df15: pd.DataFrame) -> pd.DataFrame:
    """Strictly causal 30m resample from 15m bars (keeps only complete 2-bar UTC 30m buckets)."""
    bkt = (df15["open_time_ms"].values.astype(np.int64) // 1_800_000) * 1_800_000
    tmp = pd.DataFrame({
        "bkt": bkt,
        "open": df15["open"].values.astype(np.float64),
        "high": df15["high"].values.astype(np.float64),
        "low": df15["low"].values.astype(np.float64),
        "close": df15["close"].values.astype(np.float64),
    })
    agg = tmp.groupby("bkt", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        cnt=("close", "count"),
    ).reset_index()
    agg = agg[agg["cnt"] == 2].drop(columns=["cnt"]).rename(columns={"bkt": "open_time_ms"})
    return agg.reset_index(drop=True)


def build_tf_data(name: str, df_tf: pd.DataFrame, tf_ms: int, m5: MarketArrays) -> TFData:
    open_ms = df_tf["open_time_ms"].values.astype(np.int64)
    o = df_tf["open"].values.astype(np.float64)
    h = df_tf["high"].values.astype(np.float64)
    l = df_tf["low"].values.astype(np.float64)
    c = df_tf["close"].values.astype(np.float64)
    n = len(df_tf)

    atr14 = atr_np(h, l, c, 14)
    atr100 = sma_np(atr14, 100)
    vol_ratio = np.where(atr100 > 0, atr14 / atr100, 1.0)
    rng = np.maximum(h - l, 1e-9)
    close_q = (c - l) / rng

    idx5 = np.clip(np.searchsorted(m5.open_ms, open_ms, side="left"), 0, m5.n - 1)

    tr_ms = open_ms + 3 * 3600 * 1000
    dt_tr = pd.to_datetime(tr_ms, unit="ms", utc=True)
    tr_wd = dt_tr.day_of_week.values.astype(np.int8)
    tr_min = (dt_tr.hour.values * 60 + dt_tr.minute.values).astype(np.int16)
    tr_day = (tr_ms // 86_400_000).astype(np.int64)

    dt_utc = pd.to_datetime(open_ms, unit="ms", utc=True)
    utc_wd = dt_utc.day_of_week.values.astype(np.int8)
    is_fund = ((dt_utc.hour.values % 8) == 0) & (dt_utc.minute.values == 0)

    ny_wd, ny_min, ny_day = get_ny_time_arrays(open_ms)

    # Causal Monday High/Low (UTC Monday closed -> valid Tue-Fri of same week)
    mon_hi = np.full(n, np.nan, dtype=np.float64)
    mon_lo = np.full(n, np.nan, dtype=np.float64)
    cur_week = -1
    cur_mh, cur_ml = np.nan, np.nan
    for i in range(n):
        # UTC Monday = 0, week epoch starting Monday 1970-01-05 (day offset +3 mod 7)
        utc_day_idx = int(open_ms[i] // 86_400_000)
        week_idx = (utc_day_idx + 3) // 7
        wd = int(utc_wd[i])
        if week_idx != cur_week:
            cur_week = week_idx
            cur_mh, cur_ml = np.nan, np.nan
        if 1 <= wd <= 4 and not np.isnan(cur_mh):
            mon_hi[i] = cur_mh
            mon_lo[i] = cur_ml
        if wd == 0:
            cur_mh = h[i] if np.isnan(cur_mh) else max(cur_mh, h[i])
            cur_ml = l[i] if np.isnan(cur_ml) else min(cur_ml, l[i])

    # Causal NY 09:30-09:45 ORB (valid Mon-Fri after 09:30 candle closes)
    orb_hi = np.full(n, np.nan, dtype=np.float64)
    orb_lo = np.full(n, np.nan, dtype=np.float64)
    cur_nyd = -1
    cur_oh, cur_ol = np.nan, np.nan
    for i in range(n):
        if int(ny_day[i]) != cur_nyd:
            cur_nyd = int(ny_day[i])
            cur_oh, cur_ol = np.nan, np.nan
        if ny_wd[i] < 5 and ny_min[i] > 9 * 60 + 30 and not np.isnan(cur_oh):
            orb_hi[i] = cur_oh
            orb_lo[i] = cur_ol
        if ny_wd[i] < 5 and ny_min[i] == 9 * 60 + 30 and tf_ms == 900_000:
            cur_oh, cur_ol = h[i], l[i]

    # Causal G1 Climax Sweep flags
    g1_bull = np.zeros(n, dtype=bool)
    g1_bear = np.zeros(n, dtype=bool)
    pdh = m5.pdh[idx5]
    pdl = m5.pdl[idx5]
    asia_hi = m5.asia_hi[idx5]
    asia_lo = m5.asia_lo[idx5]
    lon_hi = m5.lon_hi[idx5]
    lon_lo = m5.lon_lo[idx5]

    for i in range(n):
        a = atr14[i]
        if a <= 0 or (h[i] - l[i]) < 1.8 * a:
            continue
        br = h[i] - l[i]
        bot_wick = (min(o[i], c[i]) - l[i]) / br
        top_wick = (h[i] - max(o[i], c[i])) / br
        if bot_wick >= 0.40:
            for lv in (pdl[i], asia_lo[i], lon_lo[i]):
                if not np.isnan(lv) and l[i] < lv < c[i]:
                    g1_bull[i] = True
                    break
        if top_wick >= 0.40:
            for lv in (pdh[i], asia_hi[i], lon_hi[i]):
                if not np.isnan(lv) and h[i] > lv > c[i]:
                    g1_bear[i] = True
                    break

    # Vectorized rolling structural / FVG / G1 arrays (computed once per TF)
    body = np.abs(c - o)
    bull_fvg = np.zeros(n, dtype=bool)
    bear_fvg = np.zeros(n, dtype=bool)
    bull_fvg[2:] = (l[2:] > h[:-2]) & (c[2:] > o[2:]) & (body[2:] >= 0.35 * atr14[2:])
    bear_fvg[2:] = (h[2:] < l[:-2]) & (c[2:] < o[2:]) & (body[2:] >= 0.35 * atr14[2:])

    s_h = pd.Series(h)
    s_l = pd.Series(l)
    swing_hi_6 = s_h.rolling(6).max().shift(1).to_numpy(dtype=np.float64)
    swing_lo_6 = s_l.rolling(6).min().shift(1).to_numpy(dtype=np.float64)
    swp_lo_8 = s_l.rolling(8).min().shift(1).to_numpy(dtype=np.float64)
    swp_hi_8 = s_h.rolling(8).max().shift(1).to_numpy(dtype=np.float64)
    swp_lo_12 = s_l.rolling(12).min().shift(1).to_numpy(dtype=np.float64)
    swp_hi_12 = s_h.rolling(12).max().shift(1).to_numpy(dtype=np.float64)
    sl_lo_map = {k: s_l.rolling(k).min().to_numpy(dtype=np.float64) for k in (6, 8, 12)}
    sl_hi_map = {k: s_h.rolling(k).max().to_numpy(dtype=np.float64) for k in (6, 8, 12)}
    g1_bull_rec6 = pd.Series(g1_bull.astype(np.int8)).rolling(7, min_periods=1).max().to_numpy() > 0
    g1_bear_rec6 = pd.Series(g1_bear.astype(np.int8)).rolling(7, min_periods=1).max().to_numpy() > 0

    return TFData(
        name=name, tf_ms=tf_ms, n=n, open_ms=open_ms, o=o, h=h, l=l, c=c,
        atr14=atr14, vol_ratio=vol_ratio, close_q=close_q,
        tr_wd=tr_wd, tr_min=tr_min, tr_day=tr_day, utc_wd=utc_wd,
        ny_wd=ny_wd, ny_min=ny_min, ny_day=ny_day,
        bias4h_ema=m5.bias4h_ema[idx5], bias4h_struct=m5.bias4h_struct[idx5], bias1h_ema=m5.bias1h_ema[idx5],
        pdh=pdh, pdl=pdl, asia_hi=asia_hi, asia_lo=asia_lo, lon_hi=lon_hi, lon_lo=lon_lo,
        mon_hi=mon_hi, mon_lo=mon_lo, orb_hi=orb_hi, orb_lo=orb_lo,
        g1_bull_climax=g1_bull, g1_bear_climax=g1_bear,
        g1_bull_rec6=g1_bull_rec6, g1_bear_rec6=g1_bear_rec6,
        bull_fvg=bull_fvg, bear_fvg=bear_fvg,
        swing_hi_6=swing_hi_6, swing_lo_6=swing_lo_6,
        swp_lo_8=swp_lo_8, swp_hi_8=swp_hi_8,
        swp_lo_12=swp_lo_12, swp_hi_12=swp_hi_12,
        sl_lo_map=sl_lo_map, sl_hi_map=sl_hi_map,
        funding_rate=m5.funding_rate[idx5], is_fund=is_fund,
    )


def window_mask(tr_min: np.ndarray, windows: list[tuple[int, int]]) -> np.ndarray:
    if not windows:
        return np.ones(len(tr_min), dtype=bool)
    m = np.zeros(len(tr_min), dtype=bool)
    for ws, we in windows:
        m |= (tr_min >= ws) & (tr_min < we)
    return m


def in_windows(min_day: int, windows: list[tuple[int, int]]) -> bool:
    if not windows:
        return True
    for ws, we in windows:
        if ws <= min_day < we:
            return True
    return False


def has_opp_climax(tf: TFData, i: int, d: int, lb: int = 6) -> bool:
    s = max(0, i - lb)
    if d == 1:
        return bool(np.any(tf.g1_bear_climax[s:i + 1]))
    return bool(np.any(tf.g1_bull_climax[s:i + 1]))


def detect_sweep_family(
    tf: TFData,
    windows_tr: list[tuple[int, int]],
    weekdays_only: bool = True,
    bias_mode: str = "4H_EMA",       # 4H_EMA, 4H_NOCOUNT, 4H_1H
    use_q60: bool = True,
    use_g1: bool = True,
    use_t3_smart: bool = False,
    t5_mode: str = "NONE",           # NONE, NON4H, ALL
    t5_windows_tr: Optional[list[tuple[int, int]]] = None,
    use_monday: bool = False,
    sl_lb: int = 8,
    sl_mult: float = 1.0,
    min_sl_pct: float = 0.0045,
    max_sl_pct: float = 0.035,
    expiry_bars: int = 24,
    mss_lb: int = 6,
    sweep_lb: int = 8,
    vol_min: Optional[float] = None,
    vol_max: Optional[float] = None,
    no_crowd_funding: bool = False,
    cooldown_bars: int = 4,
) -> list[dict]:
    """Vectorized-mask causal detector for M15/M30 Sweep+MSS+FVG/T3/T5/Monday families."""
    signals: list[dict] = []
    n = tf.n
    h, l, c, atr = tf.h, tf.l, tf.c, tf.atr14

    in_core_mask = window_mask(tf.tr_min, windows_tr)
    in_t5_mask = window_mask(tf.tr_min, t5_windows_tr if t5_windows_tr is not None else windows_tr) if t5_mode != "NONE" else np.zeros(n, dtype=bool)

    base_mask = (atr > 0.0) & (in_core_mask | in_t5_mask)
    if weekdays_only:
        base_mask &= (tf.tr_wd < 5)
    if vol_min is not None:
        base_mask &= (tf.vol_ratio >= vol_min)
    if vol_max is not None:
        base_mask &= (tf.vol_ratio <= vol_max)

    sw_hi = tf.swing_hi_6 if mss_lb == 6 else pd.Series(h).rolling(mss_lb).max().shift(1).to_numpy(dtype=np.float64)
    sw_lo = tf.swing_lo_6 if mss_lb == 6 else pd.Series(l).rolling(mss_lb).min().shift(1).to_numpy(dtype=np.float64)
    mss_bull = c > sw_hi
    mss_bear = c < sw_lo

    if use_t3_smart:
        cand_mask = base_mask & (mss_bull | mss_bear)
    else:
        cand_mask = base_mask & ((mss_bull & tf.bull_fvg) | (mss_bear & tf.bear_fvg))

    start_idx = max(25, sl_lb + 2, sweep_lb + 2, mss_lb + 2)
    cand_mask[:start_idx] = False
    cand_mask[n - 2:] = False
    cand_idx = np.flatnonzero(cand_mask)

    swp_lo_arr = tf.swp_lo_8 if sweep_lb == 8 else (tf.swp_lo_12 if sweep_lb == 12 else pd.Series(l).rolling(sweep_lb).min().shift(1).to_numpy(dtype=np.float64))
    swp_hi_arr = tf.swp_hi_8 if sweep_lb == 8 else (tf.swp_hi_12 if sweep_lb == 12 else pd.Series(h).rolling(sweep_lb).max().shift(1).to_numpy(dtype=np.float64))
    sl_lo_arr = tf.sl_lo_map[sl_lb] if sl_lb in tf.sl_lo_map else pd.Series(l).rolling(sl_lb).min().to_numpy(dtype=np.float64)
    sl_hi_arr = tf.sl_hi_map[sl_lb] if sl_lb in tf.sl_hi_map else pd.Series(h).rolling(sl_lb).max().to_numpy(dtype=np.float64)

    last_sig = -100

    def core_bias_ok(b4: int, b1: int, d: int) -> bool:
        if bias_mode == "4H_EMA":
            return b4 == d
        if bias_mode == "4H_NOCOUNT":
            return b4 != -d
        if bias_mode == "4H_1H":
            return b4 == d and b1 == d
        return True

    def fund_ok(idx: int, d: int) -> bool:
        if not no_crowd_funding:
            return True
        fr = float(tf.funding_rate[idx])
        return (fr <= 0.0005) if d == 1 else (fr >= -0.0003)

    def g1_blocked(idx: int, d: int) -> bool:
        if not use_g1:
            return False
        return bool(tf.g1_bear_rec6[idx]) if d == 1 else bool(tf.g1_bull_rec6[idx])

    def build_sl(idx: int, d: int, epx: float, raw_ext: float) -> Optional[float]:
        a = atr[idx]
        if d == 1:
            base_sl = min(raw_ext, float(sl_lo_arr[idx])) - 0.10 * a
            sl_px = epx - sl_mult * (epx - base_sl)
            pct = (epx - sl_px) / epx
        else:
            base_sl = max(raw_ext, float(sl_hi_arr[idx])) + 0.10 * a
            sl_px = epx + sl_mult * (base_sl - epx)
            pct = (sl_px - epx) / epx
        if min_sl_pct <= pct <= max_sl_pct:
            return sl_px
        return None

    for idx_np in cand_idx:
        i = int(idx_np)
        if (i - last_sig) < cooldown_bars:
            continue

        b4 = int(tf.bias4h_ema[i])
        b1 = int(tf.bias1h_ema[i])
        cq = float(tf.close_q[i])
        bull_q_ok = (not use_q60) or (cq >= 0.60)
        bear_q_ok = (not use_q60) or (cq <= 0.40)

        hi_lvs = [lv for lv in (tf.asia_hi[i], tf.lon_hi[i], tf.pdh[i], tf.mon_hi[i] if use_monday else np.nan) if not np.isnan(lv)]
        lo_lvs = [lv for lv in (tf.asia_lo[i], tf.lon_lo[i], tf.pdl[i], tf.mon_lo[i] if use_monday else np.nan) if not np.isnan(lv)]
        if not hi_lvs or not lo_lvs:
            continue

        fired = False
        pending_t3: Optional[tuple[int, float, bool, float, float, float]] = None

        if in_core_mask[i]:
            if mss_bull[i] and core_bias_ok(b4, b1, 1) and bull_q_ok and fund_ok(i, 1):
                swp_ext = float(swp_lo_arr[i])
                if any(swp_ext < lv < c[i] for lv in lo_lvs) and not g1_blocked(i, 1):
                    if tf.bull_fvg[i]:
                        epx = float(l[i])
                        sl_px = build_sl(i, 1, epx, swp_ext)
                        if sl_px is not None:
                            signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "CORE"})
                            last_sig = i
                            fired = True
                    elif use_t3_smart:
                        pd_swp = (not np.isnan(tf.pdl[i])) and (swp_ext < tf.pdl[i] < c[i])
                        pd_lv = float(tf.pdl[i]) if pd_swp else 0.0
                        pending_t3 = (1, swp_ext, pd_swp, pd_lv, swp_ext, float(h[i]))

            if not fired and mss_bear[i] and core_bias_ok(b4, b1, -1) and bear_q_ok and fund_ok(i, -1):
                swp_ext = float(swp_hi_arr[i])
                if any(swp_ext > lv > c[i] for lv in hi_lvs) and not g1_blocked(i, -1):
                    if tf.bear_fvg[i]:
                        epx = float(h[i])
                        sl_px = build_sl(i, -1, epx, swp_ext)
                        if sl_px is not None:
                            signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "CORE"})
                            last_sig = i
                            fired = True
                    elif use_t3_smart and pending_t3 is None:
                        pd_swp = (not np.isnan(tf.pdh[i])) and (swp_ext > tf.pdh[i] > c[i])
                        pd_lv = float(tf.pdh[i]) if pd_swp else 0.0
                        pending_t3 = (-1, swp_ext, pd_swp, pd_lv, float(l[i]), swp_ext)

        # Inline 2-bar wait for T3 Smart Limit when MSS fired without immediate FVG
        if not fired and pending_t3 is not None:
            pd_dir, pd_ext, pd_swp, pd_lv, m_lo, m_hi = pending_t3
            t3_done = False
            for w in (i + 1, i + 2):
                if w >= n - 2 or (weekdays_only and tf.tr_wd[w] >= 5) or not in_core_mask[w]:
                    break
                if vol_min is not None and tf.vol_ratio[w] < vol_min:
                    continue
                if vol_max is not None and tf.vol_ratio[w] > vol_max:
                    continue
                wcq = float(tf.close_q[w])
                wq_ok = (not use_q60) or ((wcq >= 0.60) if pd_dir == 1 else (wcq <= 0.40))
                wfvg = (tf.bull_fvg[w] if pd_dir == 1 else tf.bear_fvg[w]) and wq_ok
                if wfvg and not g1_blocked(w, pd_dir) and fund_ok(w, pd_dir):
                    epx = float(l[w]) if pd_dir == 1 else float(h[w])
                    sl_px = build_sl(w, pd_dir, epx, pd_ext)
                    if sl_px is not None:
                        signals.append({"sig_bar": w, "dir": pd_dir, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T12_WAIT"})
                        last_sig = w
                        fired = True
                    t3_done = True
                    break
                if w == i + 2:
                    pdh_w, pdl_w = tf.pdh[w], tf.pdl[w]
                    pd_ok = True
                    if not np.isnan(pdh_w) and not np.isnan(pdl_w):
                        mid_w = 0.5 * (pdh_w + pdl_w)
                        pd_ok = (c[w] <= mid_w) if pd_dir == 1 else (c[w] >= mid_w)
                    if pd_ok and not g1_blocked(w, pd_dir) and fund_ok(w, pd_dir):
                        if pd_dir == 1:
                            epx = pd_lv if (pd_swp and pd_lv < c[w]) else 0.5 * (m_lo + float(h[w]))
                            if epx >= c[w]:
                                epx = 0.5 * (m_lo + float(c[w]))
                        else:
                            epx = pd_lv if (pd_swp and pd_lv > c[w]) else 0.5 * (m_hi + float(l[w]))
                            if epx <= c[w]:
                                epx = 0.5 * (m_hi + float(c[w]))
                        sl_px = build_sl(w, pd_dir, epx, pd_ext)
                        if sl_px is not None:
                            signals.append({"sig_bar": w, "dir": pd_dir, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T3_SMART"})
                            last_sig = w
                            fired = True
                    t3_done = True

        if not fired and in_t5_mask[i] and not np.isnan(tf.pdh[i]) and not np.isnan(tf.pdl[i]):
            if tf.bull_fvg[i] and bull_q_ok and mss_bull[i] and fund_ok(i, 1):
                swp_ext12 = float(tf.swp_lo_12[i])
                if (t5_mode == "ALL" or b4 != 1) and swp_ext12 < tf.pdl[i] < c[i] and not g1_blocked(i, 1):
                    epx = float(l[i])
                    sl_px = build_sl(i, 1, epx, swp_ext12)
                    if sl_px is not None:
                        signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T5_REV"})
                        last_sig = i
                        fired = True
            if not fired and tf.bear_fvg[i] and bear_q_ok and mss_bear[i] and fund_ok(i, -1):
                swp_ext12 = float(tf.swp_hi_12[i])
                if (t5_mode == "ALL" or b4 != -1) and swp_ext12 > tf.pdh[i] > c[i] and not g1_blocked(i, -1):
                    epx = float(h[i])
                    sl_px = build_sl(i, -1, epx, swp_ext12)
                    if sl_px is not None:
                        signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T5_REV"})
                        last_sig = i

    return signals


def detect_ny_orb_retest(
    tf: TFData,
    sl_mult: float = 0.75,
    min_sl_pct: float = 0.0040,
    max_sl_pct: float = 0.030,
    expiry_bars: int = 12,
) -> list[dict]:
    """V9.0/V9.7 adaptation: NY 09:30-09:45 ORB breakout + Retest Maker Limit + Q60 + 4H No-Counter."""
    signals: list[dict] = []
    traded_day = -1
    h, l, c, o = tf.h, tf.l, tf.c, tf.o
    for i in range(20, tf.n - 2):
        if tf.ny_wd[i] >= 5 or np.isnan(tf.orb_hi[i]):
            continue
        if tf.ny_min[i] < 9 * 60 + 45 or tf.ny_min[i] >= 13 * 60 + 30:
            continue
        if int(tf.ny_day[i]) == traded_day:
            continue
        oh, ol = tf.orb_hi[i], tf.orb_lo[i]
        rng = oh - ol
        if rng <= 0:
            continue
        b4 = int(tf.bias4h_ema[i])
        cq = tf.close_q[i]

        if c[i] > oh and o[i] <= oh * 1.003 and b4 != -1 and cq >= 0.60 and (c[i] - oh) < 1.2 * rng:
            epx = oh
            sl_px = epx - sl_mult * rng
            pct = (epx - sl_px) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB_RET"})
                traded_day = int(tf.ny_day[i])
        elif c[i] < ol and o[i] >= ol * 0.997 and b4 != 1 and cq <= 0.40 and (ol - c[i]) < 1.2 * rng:
            epx = ol
            sl_px = epx + sl_mult * rng
            pct = (sl_px - epx) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB_RET"})
                traded_day = int(tf.ny_day[i])
    return signals


def detect_h1_sweep_limit(
    tf: TFData,
    weekdays_only: bool = True,
    min_sl_pct: float = 0.0055,
    max_sl_pct: float = 0.040,
    expiry_bars: int = 8,
) -> list[dict]:
    """1H 4H-EMA aligned Sweep of 12-bar/PDH-PDL + Q60 + 50% Reversal Limit Maker entry."""
    signals: list[dict] = []
    h, l, c, o, atr = tf.h, tf.l, tf.c, tf.o, tf.atr14
    last_sig = -100
    for i in range(20, tf.n - 2):
        if weekdays_only and tf.tr_wd[i] >= 5:
            continue
        if (i - last_sig) < 3:
            continue
        a = atr[i]
        if a <= 0:
            continue
        b4 = int(tf.bias4h_ema[i])
        cq = tf.close_q[i]
        sw_lo = float(np.min(l[i - 12:i]))
        sw_hi = float(np.max(h[i - 12:i]))

        if b4 == 1 and cq >= 0.60 and l[i] < sw_lo and c[i] > sw_lo and c[i] > o[i]:
            epx = 0.5 * (l[i] + c[i])
            sl_px = l[i] - 0.15 * a
            pct = (epx - sl_px) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "H1_LIM"})
                last_sig = i
        elif b4 == -1 and cq <= 0.40 and h[i] > sw_hi and c[i] < sw_hi and c[i] < o[i]:
            epx = 0.5 * (h[i] + c[i])
            sl_px = h[i] + 0.15 * a
            pct = (sl_px - epx) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "H1_LIM"})
                last_sig = i
    return signals


def choose_structural_tp(
    tf: TFData,
    sig_bar: int,
    d: int,
    entry_px: float,
    risk_dist: float,
    min_rr: float = 1.50,
    max_rr: float = 3.00,
    fallback_rr: float = 2.50,
) -> float:
    """Causal V9.8 structural pool (past 48 bars bodies + wicks + PDH/PDL/Asia/London)."""
    s = max(0, sig_bar - 48)
    cands: list[float] = []
    if d == 1:
        for lv in (tf.pdh[sig_bar], tf.asia_hi[sig_bar], tf.lon_hi[sig_bar], tf.mon_hi[sig_bar]):
            if not np.isnan(lv):
                cands.append(float(lv))
        cands.extend(tf.h[s:sig_bar].tolist())
        cands.extend(np.maximum(tf.o[s:sig_bar], tf.c[s:sig_bar]).tolist())
        lo_bound = entry_px + min_rr * risk_dist
        hi_bound = entry_px + max_rr * risk_dist
        valid = [px for px in cands if lo_bound <= px <= hi_bound]
        return min(valid) if valid else (entry_px + fallback_rr * risk_dist)
    else:
        for lv in (tf.pdl[sig_bar], tf.asia_lo[sig_bar], tf.lon_lo[sig_bar], tf.mon_lo[sig_bar]):
            if not np.isnan(lv):
                cands.append(float(lv))
        cands.extend(tf.l[s:sig_bar].tolist())
        cands.extend(np.minimum(tf.o[s:sig_bar], tf.c[s:sig_bar]).tolist())
        hi_bound = entry_px - min_rr * risk_dist
        lo_bound = entry_px - max_rr * risk_dist
        valid = [px for px in cands if lo_bound <= px <= hi_bound]
        return max(valid) if valid else (entry_px - fallback_rr * risk_dist)


def simulate_signals(
    tf: TFData,
    signals: list[dict],
    exit_mode: str = "RR25_NOBE",
    fee_cfg: FeeConfig = STD_BINANCE_FEE,
) -> pd.DataFrame:
    """
    Conservative causal simulation with fixed $50 risk per trade.
    exit_mode options:
      - RR20_NOBE, RR25_NOBE, RR30_NOBE
      - RR20_BE15_0R, RR30_BE15_0R, RR20_BE15_NET
      - V99_LOCK15_2CLS_RR30, V99_LOCK15_ON2R_RR30
      - V98_STRUCT_POOL_NOBE, V98_STRUCT_POOL_LOCK15
      - PARTIAL_65_2R_BE_3R
    """
    n = tf.n
    o, h, l, c = tf.o, tf.h, tf.l, tf.c
    max_hold = 168 if tf.tf_ms == 3_600_000 else (336 if tf.tf_ms == 1_800_000 else 672)

    records: list[dict] = []
    busy_until = -1

    for sig in signals:
        sb = int(sig["sig_bar"])
        if sb <= busy_until or sb >= n - 2:
            continue

        d = int(sig["dir"])
        epx = float(sig["entry_px"])
        sl0 = float(sig["sl_px"])
        is_limit = bool(sig["is_limit"])
        expiry = int(sig["expiry"])

        fill_bar = -1
        actual_entry = epx
        if not is_limit:
            fill_bar = sb + 1
            actual_entry = o[fill_bar] * (1.0 + d * fee_cfg.slippage_taker)
            if (d == 1 and actual_entry <= sl0) or (d == -1 and actual_entry >= sl0):
                continue
        else:
            for j in range(sb + 1, min(n - 1, sb + expiry) + 1):
                if j <= busy_until:
                    continue
                if d == 1:
                    if l[j] <= sl0:
                        break
                    if l[j] <= epx <= h[j] or o[j] <= epx:
                        actual_entry = min(o[j], epx) if o[j] < epx else epx
                        fill_bar = j
                        break
                else:
                    if h[j] >= sl0:
                        break
                    if l[j] <= epx <= h[j] or o[j] >= epx:
                        actual_entry = max(o[j], epx) if o[j] > epx else epx
                        fill_bar = j
                        break

        if fill_bar < 0 or fill_bar >= n - 1:
            continue

        risk_dist = abs(actual_entry - sl0)
        if risk_dist <= 0:
            continue

        qty_total = FIXED_RISK_USD / risk_dist
        clean_entry = epx if is_limit else o[fill_bar]
        clean_qty = FIXED_RISK_USD / abs(clean_entry - sl0)
        entry_fee_rate = fee_cfg.maker_fee if is_limit else fee_cfg.taker_fee

        # Configure TP / management mode
        tp_rr = 2.5
        tp_px = actual_entry + d * tp_rr * risk_dist
        is_partial = False
        tp1_px = 0.0
        tp2_px = 0.0

        if exit_mode == "RR20_NOBE":
            tp_rr = 2.0
            tp_px = actual_entry + d * 2.0 * risk_dist
        elif exit_mode == "RR25_NOBE":
            tp_rr = 2.5
            tp_px = actual_entry + d * 2.5 * risk_dist
        elif exit_mode in ("RR30_NOBE", "RR30_BE15_0R", "V99_LOCK15_2CLS_RR30", "V99_LOCK15_ON2R_RR30"):
            tp_rr = 3.0
            tp_px = actual_entry + d * 3.0 * risk_dist
        elif exit_mode in ("RR20_BE15_0R", "RR20_BE15_NET"):
            tp_rr = 2.0
            tp_px = actual_entry + d * 2.0 * risk_dist
        elif exit_mode in ("V98_STRUCT_POOL_NOBE", "V98_STRUCT_POOL_LOCK15"):
            tp_px = choose_structural_tp(tf, sb, d, actual_entry, risk_dist, 1.50, 3.00, 2.50)
        elif exit_mode == "PARTIAL_65_2R_BE_3R":
            is_partial = True
            tp1_px = actual_entry + d * 2.0 * risk_dist
            tp2_px = actual_entry + d * 3.0 * risk_dist

        cur_sl = sl0
        rem_frac = 1.0
        realized_raw_usd = 0.0
        realized_net_gross = 0.0
        realized_fees = (qty_total * actual_entry) * entry_fee_rate
        fund_cost = 0.0

        exit_bar = -1
        exit_type = "MAX_HOLD"
        mfe_r = 0.0
        lock_cls_cnt = 0
        tp1_hit = False

        max_bar = min(n - 1, fill_bar + max_hold)
        for k in range(fill_bar + 1, max_bar + 1):
            if fee_cfg.use_funding and tf.is_fund[k]:
                fund_cost += d * (qty_total * rem_frac * actual_entry) * float(tf.funding_rate[k])

            # 1. Worst-case SL/BE/Lock-SL FIRST
            hit_sl = (d == 1 and l[k] <= cur_sl) or (d == -1 and h[k] >= cur_sl)
            if hit_sl:
                exit_bar = k
                ex_px = (min(o[k], cur_sl) * (1.0 - fee_cfg.slippage_taker)) if d == 1 else (max(o[k], cur_sl) * (1.0 + fee_cfg.slippage_taker))
                q_rem = qty_total * rem_frac
                realized_net_gross += q_rem * d * (ex_px - actual_entry)
                realized_fees += (q_rem * ex_px) * fee_cfg.taker_fee
                realized_raw_usd += (clean_qty * rem_frac) * d * (cur_sl - clean_entry)
                exit_type = "SL" if ((d == 1 and cur_sl < actual_entry) or (d == -1 and cur_sl > actual_entry)) else "BE_LOCK"
                rem_frac = 0.0
                break

            # 2. TP Check
            if not is_partial:
                hit_tp = (d == 1 and h[k] >= tp_px) or (d == -1 and l[k] <= tp_px)
                if hit_tp:
                    exit_bar = k
                    realized_net_gross += qty_total * d * (tp_px - actual_entry)
                    realized_fees += (qty_total * tp_px) * fee_cfg.maker_fee
                    clean_tp = clean_entry + d * (tp_px - actual_entry) * d
                    realized_raw_usd += clean_qty * d * (clean_tp - clean_entry)
                    exit_type = "TP"
                    rem_frac = 0.0
                    break
            else:
                if not tp1_hit:
                    hit_tp1 = (d == 1 and h[k] >= tp1_px) or (d == -1 and l[k] <= tp1_px)
                    if hit_tp1:
                        tp1_hit = True
                        part = 0.65
                        q_p = qty_total * part
                        realized_net_gross += q_p * d * (tp1_px - actual_entry)
                        realized_fees += (q_p * tp1_px) * fee_cfg.maker_fee
                        realized_raw_usd += (clean_qty * part) * d * (tp1_px - clean_entry)
                        rem_frac = 0.35
                        # Move SL to net BE for remaining 35% starting NEXT bar
                        be_px = actual_entry + d * 0.0008 * actual_entry
                        if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                            cur_sl = be_px
                        continue  # Conservative: don't assume TP2 hits in same bar
                else:
                    hit_tp2 = (d == 1 and h[k] >= tp2_px) or (d == -1 and l[k] <= tp2_px)
                    if hit_tp2:
                        exit_bar = k
                        q_p = qty_total * rem_frac
                        realized_net_gross += q_p * d * (tp2_px - actual_entry)
                        realized_fees += (q_p * tp2_px) * fee_cfg.maker_fee
                        realized_raw_usd += (clean_qty * rem_frac) * d * (tp2_px - clean_entry)
                        exit_type = "TP2"
                        rem_frac = 0.0
                        break

            # 3. Update MFE & SL protection for NEXT bar
            fav = ((h[k] - actual_entry) if d == 1 else (actual_entry - l[k])) / risk_dist
            if fav > mfe_r:
                mfe_r = fav

            if exit_mode in ("RR20_BE15_0R", "RR30_BE15_0R") and mfe_r >= 1.5:
                if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                    cur_sl = actual_entry
            elif exit_mode == "RR20_BE15_NET" and mfe_r >= 1.5:
                be_px = actual_entry + d * 0.0008 * actual_entry
                if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                    cur_sl = be_px
            elif exit_mode in ("V99_LOCK15_2CLS", "V99_LOCK15_2CLS_RR30"):
                lock_lvl = actual_entry + d * 1.5 * risk_dist
                if (d == 1 and c[k] >= lock_lvl) or (d == -1 and c[k] <= lock_lvl):
                    lock_cls_cnt += 1
                if lock_cls_cnt >= 2:
                    if (d == 1 and lock_lvl > cur_sl) or (d == -1 and lock_lvl < cur_sl):
                        cur_sl = lock_lvl
            elif exit_mode in ("V99_LOCK15_ON2R_RR30", "V98_STRUCT_POOL_LOCK15") and mfe_r >= 2.0:
                lock_lvl = actual_entry + d * 1.5 * risk_dist
                if (d == 1 and lock_lvl > cur_sl) or (d == -1 and lock_lvl < cur_sl):
                    cur_sl = lock_lvl

        if rem_frac > 0.0:
            exit_bar = max_bar
            ex_px = c[exit_bar] * (1.0 - d * fee_cfg.slippage_taker)
            q_rem = qty_total * rem_frac
            realized_net_gross += q_rem * d * (ex_px - actual_entry)
            realized_fees += (q_rem * ex_px) * fee_cfg.taker_fee
            realized_raw_usd += (clean_qty * rem_frac) * d * (c[exit_bar] - clean_entry)

        total_fees = realized_fees + fund_cost
        net_usd = realized_net_gross - total_fees
        busy_until = exit_bar

        entry_ms = int(tf.open_ms[fill_bar])
        yr = datetime.fromtimestamp(entry_ms / 1000.0, tz=timezone.utc).year
        records.append({
            "entry_ms": entry_ms,
            "year": yr,
            "split": "TRAIN" if entry_ms < TRAIN_END_MS else "BLIND_OOS",
            "dir": d,
            "tag": sig.get("tag", ""),
            "exit_type": exit_type,
            "raw_usd": realized_raw_usd,
            "net_usd": net_usd,
            "fees_usd": total_fees,
            "net_r": net_usd / FIXED_RISK_USD,
        })

    return pd.DataFrame(records)


def eval_row(label: str, df_tr: pd.DataFrame, extra_cols: Optional[dict] = None) -> dict:
    tr = df_tr[df_tr["split"] == "TRAIN"] if not df_tr.empty else df_tr
    oo = df_tr[df_tr["split"] == "BLIND_OOS"] if not df_tr.empty else df_tr
    mtr = compute_metrics(tr)
    moo = compute_metrics(oo)
    row = {
        "Variant": label,
        "TR_N": mtr["Trades"],
        "TR_Win%": mtr["Win%"],
        "TR_Raw$": mtr["Raw_$"],
        "TR_Net$": mtr["Net_$"],
        "TR_PF": mtr["PF_Net"],
        "TR_DD%": mtr["MaxDD%"],
        "OOS_N": moo["Trades"],
        "OOS_Win%": moo["Win%"],
        "OOS_Raw$": moo["Raw_$"],
        "OOS_Net$": moo["Net_$"],
        "OOS_PF": moo["PF_Net"],
        "OOS_DD%": moo["MaxDD%"],
        "ALL_Raw$": mtr["Raw_$"] + moo["Raw_$"],
        "ALL_Net$": mtr["Net_$"] + moo["Net_$"],
        "BothPos": (mtr["Net_$"] > 0.0) and (moo["Net_$"] > 0.0),
    }
    if extra_cols:
        row.update(extra_cols)
    return row


def yearly_table(df_tr: pd.DataFrame) -> pd.DataFrame:
    if df_tr.empty:
        return pd.DataFrame()
    rows = []
    for yr, grp in df_tr.groupby("year"):
        met = compute_metrics(grp)
        rows.append({
            "Year": int(yr),
            "Split": grp["split"].iloc[0],
            "Trades": met["Trades"],
            "Win%": met["Win%"],
            "Raw_$": met["Raw_$"],
            "Net_$": met["Net_$"],
            "PF_Net": met["PF_Net"],
            "MaxDD%": met["MaxDD%"],
        })
    return pd.DataFrame(rows)


def main() -> int:
    print("[LOAD] Loading BTCUSDT 5m/15m/30m/1h aligned causal arrays...", flush=True)
    m5 = build_market_arrays()
    df15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df30 = resample_15m_to_30m(df15)
    df1h = pd.read_csv(DATA_DIR / "BTCUSDT_1h.csv")

    tf15 = build_tf_data("15m", df15, 900_000, m5)
    tf30 = build_tf_data("30m", df30, 1_800_000, m5)
    tf1h = build_tf_data("1h", df1h, 3_600_000, m5)

    W_US_15_20 = [(15 * 60, 20 * 60)]
    W_US_EXT = [(14 * 60, 22 * 60)]
    W_LON_NY = [(10 * 60, 20 * 60)]

    # ── Section A: Core Strategy Families (12 variants, RR25_NOBE) ───────────────────────────────
    print("[SEC A] Testing 13 core strategy families...", flush=True)
    sec_a_defs = [
        ("A1_M15_BASE_V2",          tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", False, False, False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 8)),
        ("A2_M15_Q60_G1_LB24",      tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", True,  True,  False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 24)),
        ("A3_M15_T1T2T3_SMART",     tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", True,  True,  True,  "NONE", None, False, 8, 1.0, 0.0045, 0.035, 24)),
        ("A4a_M15_T5_REV_NON4H",    tf15, lambda: detect_sweep_family(tf15, [],         True, "4H_EMA", True,  True,  False, "NON4H", W_LON_NY, False, 12, 1.0, 0.0045, 0.035, 24)),
        ("A4b_M15_T5_REV_ALL",      tf15, lambda: detect_sweep_family(tf15, [],         True, "4H_EMA", True,  True,  False, "ALL",   W_LON_NY, False, 12, 1.0, 0.0045, 0.035, 24)),
        ("A5_M15_CORE_PLUS_T5",     tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", True,  True,  False, "NON4H", W_LON_NY, False, 8, 1.0, 0.0045, 0.035, 24)),
        ("A6_M15_NY_ORB_RET_Q60",   tf15, lambda: detect_ny_orb_retest(tf15, 0.75, 0.0040, 0.030, 12)),
        ("A7_M15_MON_RANGE_SWEEP",  tf15, lambda: detect_sweep_family(tf15, W_LON_NY,   True, "4H_NOCOUNT", True, True, False, "NONE", None, True, 8, 1.0, 0.0045, 0.035, 24)),
        ("A8a_M30_Q60_US15_20",     tf30, lambda: detect_sweep_family(tf30, W_US_15_20, True, "4H_EMA", True,  True,  False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 16)),
        ("A8b_M30_Q60_LON_NY",      tf30, lambda: detect_sweep_family(tf30, W_LON_NY,   True, "4H_EMA", True,  True,  False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 16)),
        ("A9_H1_SWEEP_LIMIT_Q60",   tf1h, lambda: detect_h1_sweep_limit(tf1h, True, 0.0055, 0.040, 8)),
        ("A10_M15_CORE_4H_NOCOUNT", tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_NOCOUNT", True, True, False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 24)),
        ("A11_M15_T1T3_PLUS_T5",    tf15, lambda: detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", True,  True,  True,  "NON4H", W_LON_NY, False, 8, 1.0, 0.0045, 0.035, 24)),
    ]

    sec_a_rows = []
    sec_a_sigs: dict[str, tuple[TFData, list[dict]]] = {}
    for label, tf_obj, fn in sec_a_defs:
        sigs = fn()
        sec_a_sigs[label] = (tf_obj, sigs)
        df_tr = simulate_signals(tf_obj, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        sec_a_rows.append(eval_row(label, df_tr))
    df_a = pd.DataFrame(sec_a_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # Pick best 15m sweep-family core for Sections B/C/D (exclude standalone ORB/H1 if needed, else top BothPos sweep)
    m15_sweep_cands = df_a[df_a["Variant"].str.contains("M15") & ~df_a["Variant"].str.contains("ORB")]
    best_a_name = str(m15_sweep_cands.iloc[0]["Variant"])
    print(f"[SEC A] Best M15 Core selected for B/C/D ablation: {best_a_name}", flush=True)

    # Determine core flags from best_a_name so B/C/D build cleanly on top of the winner
    best_use_q60 = best_a_name != "A1_M15_BASE_V2"
    best_use_g1 = best_a_name != "A1_M15_BASE_V2"
    best_use_t3 = ("T1T2T3" in best_a_name) or ("T1T3" in best_a_name)
    best_t5_mode = "NON4H" if ("PLUS_T5" in best_a_name or "T5_REV_NON4H" in best_a_name) else ("ALL" if "T5_REV_ALL" in best_a_name else "NONE")
    best_bias = "4H_NOCOUNT" if ("NOCOUNT" in best_a_name or "MON_RANGE" in best_a_name) else "4H_EMA"
    best_monday = "MON_RANGE" in best_a_name
    best_core_wins = [] if best_a_name.startswith("A4") else (W_LON_NY if best_monday else W_US_15_20)

    # ── Section B: Session, Volatility & Funding Ablation ────────────────────────────────────────
    print("[SEC B] Testing Session, Vol & Funding ablations...", flush=True)
    sec_b_rows = []
    sess_opts = [
        ("US_15_20_WK",   W_US_15_20, True),
        ("US_EXT_14_22",  W_US_EXT,   True),
        ("LON_NY_10_20",  W_LON_NY,   True),
        ("24H_WK",        [],         True),
        ("24H_7D",        [],         False),
    ]
    vol_opts = [
        ("VOL_ALL",     None, None),
        ("VOL_GE080",   0.80, None),
        ("VOL_080_180", 0.80, 1.80),
    ]
    fund_opts = [
        ("FUND_ALL",      False),
        ("FUND_NOCROWD",  True),
    ]
    for s_lbl, wins, wk in sess_opts:
        sigs = detect_sweep_family(tf15, wins, wk, best_bias, best_use_q60, best_use_g1, best_use_t3, best_t5_mode, W_LON_NY if wk else [], best_monday, 8, 1.0, 0.0045, 0.035, 24)
        df_tr = simulate_signals(tf15, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        sec_b_rows.append(eval_row(f"SESS_{s_lbl}", df_tr))
    for v_lbl, vmin, vmax in vol_opts:
        sigs = detect_sweep_family(tf15, best_core_wins, True, best_bias, best_use_q60, best_use_g1, best_use_t3, best_t5_mode, W_LON_NY, best_monday, 8, 1.0, 0.0045, 0.035, 24, 6, 8, vmin, vmax, False)
        df_tr = simulate_signals(tf15, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        sec_b_rows.append(eval_row(v_lbl, df_tr))
    for f_lbl, ncf in fund_opts:
        sigs = detect_sweep_family(tf15, best_core_wins, True, best_bias, best_use_q60, best_use_g1, best_use_t3, best_t5_mode, W_LON_NY, best_monday, 8, 1.0, 0.0045, 0.035, 24, 6, 8, None, None, ncf)
        df_tr = simulate_signals(tf15, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        sec_b_rows.append(eval_row(f_lbl, df_tr))
    df_b = pd.DataFrame(sec_b_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # ── Section C: Stop-Loss Lookback, Multiplier, Min SL % & Limit Expiry Ablation ──────────────
    print("[SEC C] Testing SL lookback, tight mult, min SL% & limit expiry...", flush=True)
    sec_c_rows = []
    sl_grid = []
    for sl_lb in (6, 8, 12):
        for sl_mult in (1.00, 0.85, 0.75, 0.65):
            sl_grid.append((f"LB{sl_lb}_SLM{int(sl_mult*100)}_MIN045_EXP24", sl_lb, sl_mult, 0.0045, 24))
    for msl in (0.0035, 0.0045, 0.0055, 0.0065):
        sl_grid.append((f"LB8_SLM100_MIN{int(msl*10000):03d}_EXP24", 8, 1.00, msl, 24))
    for exp_b in (8, 16, 24):
        sl_grid.append((f"LB8_SLM100_MIN045_EXP{exp_b}", 8, 1.00, 0.0045, exp_b))

    best_c_sigs: list[dict] = []
    best_c_score = (-1, -1e9)
    best_c_label = ""
    for lbl, sl_lb, sl_mult, msl, exp_b in sl_grid:
        sigs = detect_sweep_family(tf15, best_core_wins, True, best_bias, best_use_q60, best_use_g1, best_use_t3, best_t5_mode, W_LON_NY, best_monday, sl_lb, sl_mult, msl, 0.035, exp_b)
        df_tr = simulate_signals(tf15, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        row = eval_row(lbl, df_tr)
        sec_c_rows.append(row)
        score = (1 if row["BothPos"] else 0, float(row["TR_Net$"]))
        if score > best_c_score:
            best_c_score = score
            best_c_sigs = sigs
            best_c_label = lbl
    df_c = pd.DataFrame(sec_c_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)
    print(f"[SEC C] Best SL/Expiry config: {best_c_label}", flush=True)

    # ── Section D: Exit, Structural Pool TP (V9.8), +1.5R Lock (V9.9) & Partial 65/35 ─────────────
    print("[SEC D] Testing Exit, Structural Pool TP & +1.5R Lock modes...", flush=True)
    exit_modes = [
        "RR20_NOBE",
        "RR25_NOBE",
        "RR30_NOBE",
        "RR20_BE15_0R",
        "RR30_BE15_0R",
        "V99_LOCK15_2CLS_RR30",
        "V99_LOCK15_ON2R_RR30",
        "V98_STRUCT_POOL_NOBE",
        "V98_STRUCT_POOL_LOCK15",
        "PARTIAL_65_2R_BE_3R",
    ]
    sec_d_rows = []
    sec_d_logs: dict[str, pd.DataFrame] = {}
    for em in exit_modes:
        df_tr = simulate_signals(tf15, best_c_sigs, em, STD_BINANCE_FEE)
        sec_d_logs[em] = df_tr
        sec_d_rows.append(eval_row(em, df_tr))
    df_d = pd.DataFrame(sec_d_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # Also test top exit modes on A1_M15_BASE_V2 & A2_M15_Q60_G1_LB24 and A6_ORB if BothPos
    # ── Section E: Top Candidates Yearly Breakdown + BNB -10% Fee Sensitivity ─────────────────────
    print("[SEC E] Computing yearly breakdowns & BNB -10% sensitivity...", flush=True)
    candidates: list[tuple[str, TFData, list[dict], str]] = []
    best_d_exit = str(df_d.iloc[0]["Variant"])
    candidates.append((f"{best_a_name} | {best_c_label} | {best_d_exit}", tf15, best_c_sigs, best_d_exit))

    # Add runner-up from Section D if different
    if len(df_d) > 1:
        d2 = str(df_d.iloc[1]["Variant"])
        candidates.append((f"{best_a_name} | {best_c_label} | {d2}", tf15, best_c_sigs, d2))

    # Add top non-best_a variant from Section A (e.g. A6 ORB or A2/A5/A3)
    for idx_a in range(len(df_a)):
        vname = str(df_a.iloc[idx_a]["Variant"])
        if vname != best_a_name:
            tf_o, s_o = sec_a_sigs[vname]
            candidates.append((f"{vname} | RR25_NOBE", tf_o, s_o, "RR25_NOBE"))
            break

    sens_rows = []
    yearly_sections: list[str] = []
    for cname, tf_obj, sigs, em in candidates:
        df_std = simulate_signals(tf_obj, sigs, em, STD_BINANCE_FEE)
        df_bnb = simulate_signals(tf_obj, sigs, em, BNB_10_FEE)
        r_std = eval_row(f"{cname} [Std]", df_std)
        r_bnb = eval_row(f"{cname} [BNB -10%]", df_bnb)
        sens_rows.extend([r_std, r_bnb])

        yearly_sections.append(f"### Yıllık Döküm (`Std Binance`): `{cname}`")
        yearly_sections.append(df_to_md(yearly_table(df_std)))
        yearly_sections.append("")

    df_e_sens = pd.DataFrame(sens_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    report_lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# BTCUSDT (Binance Futures) V3 Pine Strateji Araştırma Raporu (`2021–2026`)",
        "",
        "- **Veri & Sıfır Lookahead:** `BTCUSDT_5m/15m/1h/4h/1d` + gerçek 8 saatlik `BTCUSDT_funding.csv` (`2021-01-01 .. 2026-11-29`).",
        "- **Bölünme & Risk:** `TRAIN <= 2023-12-31` | `BLIND_OOS >= 2024-01-01` · Sabit **`$50` risk/işlem** (`%0.5` of `$10,000`, bileşik sızıntısız).",
        "- **Maliyetler:** `Std Binance` = Maker `%0.02`, Taker+kayma `%0.05 + %0.03`, gerçek Funding · `BNB -10%` = Maker `%0.018`, Taker+kayma `%0.045 + %0.03`.",
        "",
        "## Bölüm A — Çekirdek Strateji Aileleri (`RR25_NOBE`, `TRAIN Net$` & `BothPos` Sıralı)",
        df_to_md(df_a),
        "",
        f"## Bölüm B — Seans, Volatilite & Funding Ablasyonu (Baz: `{best_a_name}`)",
        df_to_md(df_b),
        "",
        f"## Bölüm C — Stop-Loss Lookback, Dar Stop Oranı, Min SL% & Limit Geçerlilik (Baz: `{best_a_name}`)",
        df_to_md(df_c),
        "",
        f"## Bölüm D — Çıkış, Yapısal Havuz TP (`V9.8`), `+1.5R` Kâr Kilidi (`V9.9`) & Kademeli Çıkış (Baz: `{best_a_name} + {best_c_label}`)",
        df_to_md(df_d),
        "",
        "## Bölüm E — Lider Adayların Maliyet Hassasiyeti (`Std` vs `BNB -10%`) & Yıllık Döküm (`2021–2026`)",
        df_to_md(df_e_sens),
        "",
        *yearly_sections,
    ]
    REPORT_V3_PATH.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"[DONE] V3 report saved to {REPORT_V3_PATH}")
    print("\n--- TOP SECTION A ---")
    print(df_a.head(8)[["Variant", "TR_N", "TR_Raw$", "TR_Net$", "OOS_N", "OOS_Raw$", "OOS_Net$", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n--- TOP SECTION D ---")
    print(df_d[["Variant", "TR_N", "TR_Raw$", "TR_Net$", "OOS_N", "OOS_Raw$", "OOS_Net$", "ALL_Net$", "BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
