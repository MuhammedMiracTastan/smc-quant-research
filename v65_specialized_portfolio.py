# Tarih / Saat: 2026-11-27 18:11 (+03:00)
"""
SMC Bot V6.5 Asset-Specialized Multi-Engine Quantitative Research
Separates strategy logic by market microstructure instead of forcing one rule across all assets:
  - Engine 1 (EURUSD / GBPUSD on 6y M15): Regime-Gated (H4 ADX/EMA200) Sweep & Reclaim
  - Engine 2 (XAUUSD on 6y M5 & M15):    Trend-Aligned Sweep FVG / Partial / Asia Compression Breakout
  - Engine 3 (USTEC on M5 & M15):        NY Cash Open (16:30-20:00) ORB FVG / ORB Momentum / VWAP-EMA20
Strict TRAIN (< 2024-01-01) selection -> Single-shot BLIND OOS (2024-2026) verification.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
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
from v63_m5_mtf_research import M5Trade, load_m5_mtf_dataset, summarize_m5  # noqa: E402
from v64_xau_ustec_forensics import XauConfig, run_xau_sim, slice_for_window  # noqa: E402

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v65_specialized_report.md"


def compute_adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False).mean().replace(0.0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=high.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    minus_di = 100.0 * pd.Series(minus_dm, index=high.index).ewm(alpha=1.0 / period, adjust=False).mean() / atr
    denom = (plus_di + minus_di).replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / denom
    return dx.ewm(alpha=1.0 / period, adjust=False).mean()


def load_m15_from_m5(data_dir: Path, spec: AssetSpec) -> Optional[pd.DataFrame]:
    m5_p = data_dir / f"{spec.symbol}_M5.csv"
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (m5_p.exists() and h4_p.exists() and d1_p.exists()):
        return None

    m5 = pd.read_csv(m5_p)
    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)

    for frame in (m5, h4, d1):
        frame["time"] = pd.to_datetime(frame["time"], format="%Y.%m.%d %H:%M")
        frame.sort_values("time", inplace=True)
        frame.drop_duplicates("time", inplace=True)
        frame.reset_index(drop=True, inplace=True)

    m15 = (
        m5.set_index("time")
        .resample("15min", label="left", closed="left")
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "tick_volume": "sum",
                "spread": "median",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()
    )

    # Strictly closed H4 indicators (known at h4_open + 4h)
    h4["h4_close"] = h4["close"]
    h4["h4_ema50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_ema200"] = h4["close"].ewm(span=200, adjust=False).mean()
    h4["h4_adx14"] = compute_adx(h4["high"], h4["low"], h4["close"], 14)
    h4["h4_slope"] = h4["h4_ema50"] - h4["h4_ema50"].shift(3)
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_ema50", "h4_ema200", "h4_adx14", "h4_slope"]].dropna()

    # Strictly closed D1 indicators (known at d1_open + 1d)
    d1["d1_close"] = d1["close"]
    d1["d1_ema50"] = d1["close"].ewm(span=50, adjust=False).mean()
    d1["d1_atr14"] = compute_wilder_atr(d1["high"], d1["low"], d1["close"], 14)
    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "d1_close", "d1_ema50", "d1_atr14", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(m15, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")

    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m["ema20"] = m["close"].ewm(span=20, adjust=False).mean()
    m["body"] = (m["close"] - m["open"]).abs()
    rng = (m["high"] - m["low"]).replace(0.0, np.nan)
    m["cp_bull"] = ((m["close"] - m["low"]) / rng).fillna(0.5)
    m["cp_bear"] = ((m["high"] - m["close"]) / rng).fillna(0.5)
    m["sw_hi12"] = m["high"].rolling(12).max().shift(1)
    m["sw_lo12"] = m["low"].rolling(12).min().shift(1)

    sp = pd.to_numeric(m["spread"], errors="coerce").fillna(0.0)
    med_sp = float(sp[sp > 0].median()) if (sp > 0).any() else 10.0
    m["spread_pts"] = np.where(sp > 0, sp, med_sp)

    m["hour"] = m["time"].dt.hour
    m["minute"] = m["time"].dt.minute
    m["dow"] = m["time"].dt.dayofweek
    m["date_ord"] = m["time"].dt.normalize().astype("int64")
    return m.reset_index(drop=True)


# ==============================================================================
# ENGINE 1: MAJOR FX (EURUSD / GBPUSD on 6y M15) — H4 ADX/EMA200 Regime-Gated
# ==============================================================================
def run_fx_regime_sim(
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

    min_sl_px = 0.0010 if "EURUSD" in spec.symbol.upper() else 0.0012
    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    bodies = df["body"].astype(float).tolist()
    cp_bull = df["cp_bull"].astype(float).tolist()
    cp_bear = df["cp_bear"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h4_c = df["h4_close"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_adx = df["h4_adx14"].astype(float).tolist()
    pdh = df["pdh"].astype(float).tolist()
    pdl = df["pdl"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0

    in_pos = False
    pos_dir = 0
    pos_sess = ""
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_tp = np.nan
    pos_lots = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_max_fav = 0.0
    init_risk = 0.0

    pending_mkt: Optional[Tuple[int, float, str]] = None
    cur_date = -1
    asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
    ldn_ref_hi, ldn_ref_lo, ldn_ref_ready = -1.0, 1e18, False
    ldn_trades = 0
    ny_trades = 0
    day_trades = 0
    trades: List[M5Trade] = []

    def calc_sl(direction: int, entry_px: float, anchor_ext: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        min_sl = max(0.60 * atr_v, min_sl_px)
        max_sl = max(3.00 * atr_v, min_sl * 1.15)
        buf = 0.15 * atr_v
        dist = (entry_px - (anchor_ext - buf)) if direction == 1 else ((anchor_ext + buf) - entry_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (entry_px - dist) if direction == 1 else (entry_px + dist)

    def close_tr(exit_px: float, idx: int, reason: str, lim_ex: bool = False) -> None:
        nonlocal in_pos, bal, peak, max_dd
        ex_slip = 0.0 if lim_ex else spec.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * pos_lots
        raw_p = gross - (pos_sp_px + spec.slippage_price + ex_slip) * spec.usd_per_unit * pos_lots
        ecn_p = raw_p - spec.comm_per_lot * pos_lots
        bal += ecn_p
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        trades.append(
            M5Trade(
                symbol=spec.symbol,
                model=strat,
                exit_mode="FX_REGIME",
                direction=pos_dir,
                session=pos_sess,
                entry_time=pos_entry_time,
                exit_time=times[idx],
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots,
                raw_pnl=raw_p,
                ecn_pnl=ecn_p,
                r_ecn=ecn_p / init_risk if init_risk > 0 else 0.0,
                reason=reason,
                year=pos_entry_time.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int, sess_tag: str) -> bool:
        nonlocal in_pos, pos_dir, pos_sess, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk
        nonlocal ldn_trades, ny_trades, day_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * spec.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(bal, INITIAL_BALANCE) if bal < INITIAL_BALANCE else bal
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
        rr_tgt = 2.0 if strat == "FX1b_REGIME_SWEEP_RR20" else 1.5
        pos_tp = entry_px + direction * rr_tgt * sl_dist
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk = sl_dist * spec.usd_per_unit * lots
        day_trades += 1
        if sess_tag == "LDN":
            ldn_trades += 1
        else:
            ny_trades += 1
        return True

    for i in range(25, n - 1):
        t_i, d_i, h_i, m_i, dow_i = times[i], dates[i], hours[i], mins[i], dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
            ldn_ref_hi, ldn_ref_lo, ldn_ref_ready = -1.0, 1e18, False
            ldn_trades = 0
            ny_trades = 0
            day_trades = 0
            pending_mkt = None

        if pending_mkt is not None and not in_pos and in_range:
            p_dir, p_anch, p_sess = pending_mkt
            pending_mkt = None
            sl_p = calc_sl(p_dir, opens[i], p_anch, atrs[i - 1])
            if sl_p is not None:
                open_tr(p_dir, opens[i], sl_p, i, p_sess)

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots - (
                pos_sp_px * spec.usd_per_unit + spec.comm_per_lot
            ) * pos_lots
            dd_i = (peak - (bal + float_w)) / peak * 100.0 if peak > 0 else 0.0
            if dd_i > max_dd:
                max_dd = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = (highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp)
            if hit_sl:
                close_tr(pos_sl, i, "BE" if pos_be_done else "SL")
            elif hit_tp:
                close_tr(pos_tp, i, "TP", lim_ex=True)
            else:
                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD")
                elif strat in ("FX1a_REGIME_SWEEP_RR15", "FX2_PDH_PDL_RECLAIM_RR15"):
                    init_dist = abs(pos_entry - pos_init_sl)
                    if pos_dir == 1:
                        pos_max_fav = max(pos_max_fav, highs[i])
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                    else:
                        pos_max_fav = min(pos_max_fav, lows[i])
                        fav_r = (pos_entry - pos_max_fav) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry - 5.0 * spec.point
                            if be_px < pos_sl:
                                pos_sl = be_px
                            pos_be_done = True

        # Causal session accumulation
        if 0 <= h_i < 8:
            asia_hi = highs[i] if (asia_hi < 0 or highs[i] > asia_hi) else asia_hi
            asia_lo = lows[i] if lows[i] < asia_lo else asia_lo
        elif h_i >= 8 and asia_hi > 0:
            asia_ready = True

        if 9 <= h_i < 14:
            ldn_ref_hi = highs[i] if (ldn_ref_hi < 0 or highs[i] > ldn_ref_hi) else ldn_ref_hi
            ldn_ref_lo = lows[i] if lows[i] < ldn_ref_lo else ldn_ref_lo
        elif h_i >= 14 and ldn_ref_hi > 0:
            ldn_ref_ready = True

        if not in_range or in_pos or pending_mkt is not None:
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
            and np.isfinite(h4_e200[i])
            and np.isfinite(h4_adx[i])
            and np.isfinite(pdl[i])
        ):
            continue

        # H4 Regime Gate: ADX < 28 allows both sides; ADX >= 28 strictly trend-aligned with H4 EMA200
        if h4_adx[i] < 28.0:
            allow_buy, allow_sell = True, True
        else:
            allow_buy = h4_c[i] > h4_e200[i]
            allow_sell = h4_c[i] < h4_e200[i]

        if strat in ("FX1a_REGIME_SWEEP_RR15", "FX1b_REGIME_SWEEP_RR20"):
            in_ldn = (9 <= h_i < 12) and asia_ready and (ldn_trades < 1)
            in_ny = (15 <= h_i < 17) and ldn_ref_ready and (ny_trades < 1)
            ref_hi = asia_hi if in_ldn else (ldn_ref_hi if in_ny else -1.0)
            ref_lo = asia_lo if in_ldn else (ldn_ref_lo if in_ny else 1e18)
            s_tag = "LDN" if in_ldn else ("NY" if in_ny else "")
            if s_tag != "" and bodies[i] >= 0.35 * atr_i:
                if allow_buy and lows[i] < ref_lo and closes[i] > ref_lo and closes[i] > opens[i] and cp_bull[i] >= 0.60:
                    pending_mkt = (1, lows[i], s_tag)
                elif allow_sell and highs[i] > ref_hi and closes[i] < ref_hi and closes[i] < opens[i] and cp_bear[i] >= 0.60:
                    pending_mkt = (-1, highs[i], s_tag)

        elif strat == "FX2_PDH_PDL_RECLAIM_RR15":
            if (8 <= h_i < 17) and day_trades < 1 and bodies[i] >= 0.35 * atr_i:
                if allow_buy and lows[i] < pdl[i] and closes[i] > pdl[i] and closes[i] > opens[i] and cp_bull[i] >= 0.60:
                    pending_mkt = (1, lows[i], "LDN" if h_i < 14 else "NY")
                elif allow_sell and highs[i] > pdh[i] and closes[i] < pdh[i] and closes[i] < opens[i] and cp_bear[i] >= 0.60:
                    pending_mkt = (-1, highs[i], "LDN" if h_i < 14 else "NY")

        elif strat == "FX3_ASIA_JUDAS_RR15":
            if asia_ready and (8 <= h_i < 12) and day_trades < 1:
                a_rng = asia_hi - asia_lo
                if 0.0015 <= a_rng <= 0.0045 and bodies[i] >= 0.30 * atr_i:
                    if allow_buy and lows[i] < asia_lo and closes[i] > asia_lo and closes[i] > opens[i] and cp_bull[i] >= 0.55:
                        pending_mkt = (1, lows[i], "LDN")
                    elif allow_sell and highs[i] > asia_hi and closes[i] < asia_hi and closes[i] < opens[i] and cp_bear[i] >= 0.55:
                        pending_mkt = (-1, highs[i], "LDN")

    return trades, summarize_m5(trades, max_dd)


# ==============================================================================
# ENGINE 2: GOLD (XAUUSD M15 Variants)
# ==============================================================================
def run_xau_m15_sim(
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

    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    bodies = df["body"].astype(float).tolist()
    cp_bull = df["cp_bull"].astype(float).tolist()
    cp_bear = df["cp_bear"].astype(float).tolist()
    sw_hi12 = df["sw_hi12"].astype(float).tolist()
    sw_lo12 = df["sw_lo12"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h4_c = df["h4_close"].astype(float).tolist()
    h4_e50 = df["h4_ema50"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_slp = df["h4_slope"].astype(float).tolist()
    d1_c = df["d1_close"].astype(float).tolist()
    d1_e50 = df["d1_ema50"].astype(float).tolist()
    d1_atr = df["d1_atr14"].astype(float).tolist()
    pdh = df["pdh"].astype(float).tolist()
    pdl = df["pdl"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0

    in_pos = False
    pos_dir = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_lots_init = 0.0
    pos_lots_rem = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_part_done = False
    pos_max_fav = 0.0
    acc_raw = 0.0
    acc_ecn = 0.0
    init_risk = 0.0

    pending_mkt: Optional[Tuple[int, float]] = None
    cur_date = -1
    asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
    day_trades = 0
    trades: List[M5Trade] = []

    def calc_sl(direction: int, entry_px: float, anch: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        min_sl = max(1.00 * atr_v, 2.00)
        max_sl = max(3.50 * atr_v, min_sl * 1.25)
        buf = 0.15 * atr_v
        dist = (entry_px - (anch - buf)) if direction == 1 else ((anch + buf) - entry_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (entry_px - dist) if direction == 1 else (entry_px + dist)

    def leg(lots_c: float, exit_px: float, lim_ex: bool) -> Tuple[float, float]:
        ex_slp = 0.0 if lim_ex else spec.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * lots_c
        raw_p = gross - (pos_sp_px + spec.slippage_price + ex_slp) * spec.usd_per_unit * lots_c
        return raw_p, raw_p - spec.comm_per_lot * lots_c

    def close_tr(exit_px: float, idx: int, reason: str) -> None:
        nonlocal in_pos, bal, peak, max_dd
        rr, ee = leg(pos_lots_rem, exit_px, False)
        tot_r, tot_e = acc_raw + rr, acc_ecn + ee
        bal += tot_e
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        trades.append(
            M5Trade(
                symbol=spec.symbol,
                model=strat,
                exit_mode="XAU_M15",
                direction=pos_dir,
                session="INTRA",
                entry_time=pos_entry_time,
                exit_time=times[idx],
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots_init,
                raw_pnl=tot_r,
                ecn_pnl=tot_e,
                r_ecn=tot_e / init_risk if init_risk > 0 else 0.0,
                reason=reason,
                year=pos_entry_time.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_lots_init, pos_lots_rem
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_part_done, pos_max_fav, acc_raw, acc_ecn, init_risk, day_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * spec.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(bal, INITIAL_BALANCE) if bal < INITIAL_BALANCE else bal
        risk_usd = risk_base * eff_risk
        lots = round(np.floor((risk_usd / (sl_dist * spec.usd_per_unit)) / 0.01 + 1e-9) * 0.01, 2)
        if lots < 0.01:
            if 0.01 * sl_dist * spec.usd_per_unit > risk_usd * 1.5:
                return False
            lots = 0.01
        in_pos = True
        pos_dir = direction
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_lots_init = lots
        pos_lots_rem = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_part_done = False
        pos_max_fav = entry_px
        acc_raw, acc_ecn = 0.0, 0.0
        init_risk = sl_dist * spec.usd_per_unit * lots
        day_trades += 1
        return True

    for i in range(25, n - 1):
        t_i, d_i, h_i, m_i, dow_i = times[i], dates[i], hours[i], mins[i], dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
            day_trades = 0
            pending_mkt = None

        if pending_mkt is not None and not in_pos and in_range:
            p_dir, p_anch = pending_mkt
            pending_mkt = None
            sl_p = calc_sl(p_dir, opens[i], p_anch, atrs[i - 1])
            if sl_p is not None:
                open_tr(p_dir, opens[i], sl_p, i)

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots_rem - (
                pos_sp_px * spec.usd_per_unit + spec.comm_per_lot
            ) * pos_lots_rem
            dd_i = (peak - (bal + acc_ecn + float_w)) / peak * 100.0 if peak > 0 else 0.0
            if dd_i > max_dd:
                max_dd = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            if hit_sl:
                close_tr(pos_sl, i, "TRAIL" if pos_be_done else "SL")
            else:
                init_d = abs(pos_entry - pos_init_sl)
                if strat == "XAU2_M15_TREND_SWEEP_PARTIAL" and not pos_part_done and pos_lots_rem >= 0.02:
                    ptp = pos_entry + pos_dir * 1.5 * init_d
                    if (highs[i] >= ptp) if pos_dir == 1 else (lows[i] <= ptp):
                        c_l = max(0.01, min(round(pos_lots_rem * 0.50, 2), round(pos_lots_rem - 0.01, 2)))
                        rp, ep = leg(c_l, ptp, True)
                        acc_raw += rp
                        acc_ecn += ep
                        pos_lots_rem = round(pos_lots_rem - c_l, 2)
                        pos_part_done = True
                        be_px = pos_entry + pos_dir * 5.0 * spec.point
                        if (pos_dir == 1 and be_px > pos_sl) or (pos_dir == -1 and be_px < pos_sl):
                            pos_sl = be_px
                        pos_be_done = True

                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD")
                else:
                    atr_v = atrs[i]
                    if pos_dir == 1:
                        pos_max_fav = max(pos_max_fav, highs[i])
                        fav_r = (pos_max_fav - pos_entry) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = max(pos_sl, pos_entry + 5.0 * spec.point)
                            pos_be_done = True
                        if fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = max(pos_sl, pos_max_fav - 2.0 * atr_v)
                    else:
                        pos_max_fav = min(pos_max_fav, lows[i])
                        fav_r = (pos_entry - pos_max_fav) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = min(pos_sl, pos_entry - 5.0 * spec.point)
                            pos_be_done = True
                        if fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = min(pos_sl, pos_max_fav + 2.0 * atr_v)

        if 0 <= h_i < 8:
            asia_hi = highs[i] if (asia_hi < 0 or highs[i] > asia_hi) else asia_hi
            asia_lo = lows[i] if lows[i] < asia_lo else asia_lo
        elif h_i >= 8 and asia_hi > 0:
            asia_ready = True

        if not in_range or in_pos or pending_mkt is not None or day_trades >= 1:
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
            and np.isfinite(d1_c[i])
            and np.isfinite(d1_e50[i])
            and np.isfinite(d1_atr[i])
            and np.isfinite(sw_lo12[i])
            and np.isfinite(pdl[i])
        ):
            continue

        trend_bull = (d1_c[i] > d1_e50[i]) and (h4_c[i] > h4_e50[i] > h4_e200[i]) and (h4_slp[i] > 0.0)
        trend_bear = (d1_c[i] < d1_e50[i]) and (h4_c[i] < h4_e50[i] < h4_e200[i]) and (h4_slp[i] < 0.0)

        if strat == "XAU2_M15_TREND_SWEEP_PARTIAL":
            if (8 <= h_i < 18) and bodies[i] >= 0.35 * atr_i:
                ref_lo = min(sw_lo12[i], pdl[i]) if lows[i] < pdl[i] else sw_lo12[i]
                ref_hi = max(sw_hi12[i], pdh[i]) if highs[i] > pdh[i] else sw_hi12[i]
                if trend_bull and lows[i] < ref_lo and closes[i] > ref_lo and closes[i] > opens[i] and cp_bull[i] >= 0.55:
                    pending_mkt = (1, lows[i])
                elif trend_bear and highs[i] > ref_hi and closes[i] < ref_hi and closes[i] < opens[i] and cp_bear[i] >= 0.55:
                    pending_mkt = (-1, highs[i])

        elif strat == "XAU3_M15_ASIA_BRK_CONT":
            if asia_ready and ((h_i == 8 and m_i >= 30) or (9 <= h_i < 16) or (h_i == 16 and m_i < 30)):
                a_rng = asia_hi - asia_lo
                a_mid = 0.5 * (asia_hi + asia_lo)
                if 0.15 * d1_atr[i] <= a_rng <= 0.85 * d1_atr[i] and bodies[i] >= 0.45 * atr_i:
                    if trend_bull and closes[i] > asia_hi and opens[i] <= asia_hi and cp_bull[i] >= 0.65:
                        pending_mkt = (1, max(a_mid, closes[i] - 1.8 * atr_i))
                    elif trend_bear and closes[i] < asia_lo and opens[i] >= asia_lo and cp_bear[i] >= 0.65:
                        pending_mkt = (-1, min(a_mid, closes[i] + 1.8 * atr_i))

    return trades, summarize_m5(trades, max_dd)


# ==============================================================================
# ENGINE 3: NASDAQ (USTEC NY Cash Open 16:30-20:00 on M5 & M15)
# ==============================================================================
def run_ustec_engine(
    df_m5: pd.DataFrame,
    df_m15: pd.DataFrame,
    spec: AssetSpec,
    strat: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.005,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    is_m5 = strat in ("NQ1a_M5_ORB15_FVG_RR25", "NQ1b_M5_ORB15_FVG_WIDE")
    df = slice_for_window(df_m5 if is_m5 else df_m15, start_ts, end_ts)
    n = len(df)
    if n < 50:
        return [], summarize_m5([])

    nq = replace(spec, slippage_price=0.5)
    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    vols = df["tick_volume"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    bodies = df["body"].astype(float).tolist()
    cp_bull = df["cp_bull"].astype(float).tolist()
    cp_bear = df["cp_bear"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h4_c = df["h4_close"].astype(float).tolist()
    h4_e50 = df["h4_ema50"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_slp = df["h4_slope"].astype(float).tolist()

    if is_m5:
        bull_fvg = df["bull_fvg"].astype(bool).tolist()
        bear_fvg = df["bear_fvg"].astype(bool).tolist()
        bf_top = df["bull_fvg_top"].astype(float).tolist()
        sf_bot = df["bear_fvg_bot"].astype(float).tolist()
        ema20 = [0.0] * n
    else:
        bull_fvg = [False] * n
        bear_fvg = [False] * n
        bf_top = [0.0] * n
        sf_bot = [0.0] * n
        ema20 = df["ema20"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0

    in_pos = False
    pos_dir = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_tp = np.nan
    pos_lots_init = 0.0
    pos_lots_rem = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_part_done = False
    pos_max_fav = 0.0
    acc_raw = 0.0
    acc_ecn = 0.0
    init_risk = 0.0

    pending_mkt: Optional[Tuple[int, float]] = None
    pending_lim: Optional[Tuple[int, float, float, int]] = None

    cur_date = -1
    orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
    vwap_pv, vwap_v = 0.0, 0.0
    ny_trades = 0
    trades: List[M5Trade] = []

    def calc_nq_sl(direction: int, entry_px: float, anch: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        floor_pts = 15.0 if is_m5 else 20.0
        min_sl = max(1.20 * atr_v, floor_pts)
        max_sl = max(4.00 * atr_v, min_sl * 1.35)
        buf = 0.20 * atr_v
        dist = (entry_px - (anch - buf)) if direction == 1 else ((anch + buf) - entry_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (entry_px - dist) if direction == 1 else (entry_px + dist)

    def leg(lots_c: float, exit_px: float, lim_ex: bool) -> Tuple[float, float]:
        ex_slp = 0.0 if lim_ex else nq.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * nq.usd_per_unit * lots_c
        raw_p = gross - (pos_sp_px + nq.slippage_price + ex_slp) * nq.usd_per_unit * lots_c
        return raw_p, raw_p - nq.comm_per_lot * lots_c

    def close_tr(exit_px: float, idx: int, reason: str, lim_ex: bool = False) -> None:
        nonlocal in_pos, bal, peak, max_dd
        rr, ee = leg(pos_lots_rem, exit_px, lim_ex)
        tot_r, tot_e = acc_raw + rr, acc_ecn + ee
        bal += tot_e
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        trades.append(
            M5Trade(
                symbol=nq.symbol,
                model=strat,
                exit_mode="NQ_CASH",
                direction=pos_dir,
                session="NY_CASH",
                entry_time=pos_entry_time,
                exit_time=times[idx],
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots_init,
                raw_pnl=tot_r,
                ecn_pnl=tot_e,
                r_ecn=tot_e / init_risk if init_risk > 0 else 0.0,
                reason=reason,
                year=pos_entry_time.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots_init, pos_lots_rem
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_part_done, pos_max_fav, acc_raw, acc_ecn, init_risk, ny_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * nq.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(bal, INITIAL_BALANCE) if bal < INITIAL_BALANCE else bal
        risk_usd = risk_base * eff_risk
        lots = round(np.floor((risk_usd / (sl_dist * nq.usd_per_unit)) / 0.01 + 1e-9) * 0.01, 2)
        if lots < 0.01:
            if 0.01 * sl_dist * nq.usd_per_unit > risk_usd * 1.5:
                return False
            lots = 0.01

        in_pos = True
        pos_dir = direction
        pos_entry = entry_px
        pos_sl = sl_px
        pos_init_sl = sl_px
        pos_tp = np.nan if strat == "NQ1b_M5_ORB15_FVG_WIDE" else (entry_px + direction * 2.5 * sl_dist)
        pos_lots_init = lots
        pos_lots_rem = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_part_done = False
        pos_max_fav = entry_px
        acc_raw, acc_ecn = 0.0, 0.0
        init_risk = sl_dist * nq.usd_per_unit * lots
        ny_trades += 1
        return True

    for i in range(25, n - 1):
        t_i, d_i, h_i, m_i, dow_i = times[i], dates[i], hours[i], mins[i], dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
            vwap_pv, vwap_v = 0.0, 0.0
            ny_trades = 0
            pending_mkt, pending_lim = None, None

        # Accumulate session VWAP from 16:30 onward
        if (h_i == 16 and m_i >= 30) or h_i >= 17:
            tp_i = (highs[i] + lows[i] + closes[i]) / 3.0
            v_i = max(vols[i], 1.0)
            vwap_pv += tp_i * v_i
            vwap_v += v_i
        cur_vwap = (vwap_pv / vwap_v) if vwap_v > 0 else closes[i]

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
            float_w = pos_dir * (worst_px - pos_entry) * nq.usd_per_unit * pos_lots_rem - (
                pos_sp_px * nq.usd_per_unit + nq.comm_per_lot
            ) * pos_lots_rem
            dd_i = (peak - (bal + acc_ecn + float_w)) / peak * 100.0 if peak > 0 else 0.0
            if dd_i > max_dd:
                max_dd = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = np.isfinite(pos_tp) and ((highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp))
            if hit_sl:
                close_tr(pos_sl, i, "TRAIL" if pos_be_done else "SL")
            elif hit_tp:
                close_tr(pos_tp, i, "TP25", lim_ex=True)
            else:
                init_d = abs(pos_entry - pos_init_sl)
                if strat == "NQ1b_M5_ORB15_FVG_WIDE" and not pos_part_done and pos_lots_rem >= 0.02:
                    ptp = pos_entry + pos_dir * 1.5 * init_d
                    if (highs[i] >= ptp) if pos_dir == 1 else (lows[i] <= ptp):
                        c_l = max(0.01, min(round(pos_lots_rem * 0.50, 2), round(pos_lots_rem - 0.01, 2)))
                        rp, ep = leg(c_l, ptp, True)
                        acc_raw += rp
                        acc_ecn += ep
                        pos_lots_rem = round(pos_lots_rem - c_l, 2)
                        pos_part_done = True
                        be_px = pos_entry + pos_dir * 5.0 * nq.point
                        if (pos_dir == 1 and be_px > pos_sl) or (pos_dir == -1 and be_px < pos_sl):
                            pos_sl = be_px
                        pos_be_done = True

                eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                    h_i > 21 or (h_i == 21 and m_i >= 45)
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD")
                else:
                    atr_v = atrs[i]
                    if pos_dir == 1:
                        pos_max_fav = max(pos_max_fav, highs[i])
                        fav_r = (pos_max_fav - pos_entry) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = max(pos_sl, pos_entry + 5.0 * nq.point)
                            pos_be_done = True
                        if strat == "NQ1b_M5_ORB15_FVG_WIDE" and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = max(pos_sl, pos_max_fav - 3.5 * atr_v)
                    else:
                        pos_max_fav = min(pos_max_fav, lows[i])
                        fav_r = (pos_entry - pos_max_fav) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = min(pos_sl, pos_entry - 5.0 * nq.point)
                            pos_be_done = True
                        if strat == "NQ1b_M5_ORB15_FVG_WIDE" and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = min(pos_sl, pos_max_fav + 3.5 * atr_v)

        # Build ORB box: 16:30-16:45 (15m ORB) or 16:30-17:00 (30m ORB)
        if is_m5:
            if h_i == 16 and 30 <= m_i < 45:
                orb_hi = highs[i] if (orb_hi < 0 or highs[i] > orb_hi) else orb_hi
                orb_lo = lows[i] if lows[i] < orb_lo else orb_lo
            elif (h_i == 16 and m_i >= 45) or h_i >= 17:
                if orb_hi > 0:
                    orb_ready = True
        else:
            if h_i == 16 and m_i >= 30:
                orb_hi = highs[i] if (orb_hi < 0 or highs[i] > orb_hi) else orb_hi
                orb_lo = lows[i] if lows[i] < orb_lo else orb_lo
            elif h_i >= 17:
                if orb_hi > 0:
                    orb_ready = True

        if not in_range or in_pos or pending_mkt is not None or pending_lim is not None or ny_trades >= 1:
            continue

        atr_i = atrs[i]
        if not (np.isfinite(atr_i) and atr_i > 0.0 and np.isfinite(h4_c[i]) and np.isfinite(h4_e50[i]) and np.isfinite(h4_e200[i])):
            continue

        h4_bull = (h4_c[i] > h4_e50[i]) and (h4_e50[i] > h4_e200[i]) and (h4_slp[i] > 0.0)
        h4_bear = (h4_c[i] < h4_e50[i]) and (h4_e50[i] < h4_e200[i]) and (h4_slp[i] < 0.0)

        if is_m5:
            in_win = orb_ready and ((h_i == 16 and m_i >= 45) or (17 <= h_i < 19) or (h_i == 19 and m_i <= 30))
            if in_win:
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

        elif strat == "NQ2_M15_ORB30_MOMENTUM":
            in_win = orb_ready and ((17 <= h_i < 19) or (h_i == 19 and m_i <= 30))
            if in_win and bodies[i] >= 0.40 * atr_i:
                orb_mid = 0.5 * (orb_hi + orb_lo)
                if (h4_c[i] > h4_e50[i]) and closes[i] > orb_hi and opens[i] <= orb_hi and cp_bull[i] >= 0.60:
                    pending_mkt = (1, orb_mid)
                elif (h4_c[i] < h4_e50[i]) and closes[i] < orb_lo and opens[i] >= orb_lo and cp_bear[i] >= 0.60:
                    pending_mkt = (-1, orb_mid)

        elif strat == "NQ3_M15_NY_EMA20_VWAP":
            in_win = (17 <= h_i < 19) or (h_i == 19 and m_i <= 30)
            e20 = ema20[i]
            if in_win and np.isfinite(e20):
                if (h4_c[i] > h4_e50[i]) and lows[i] <= e20 and closes[i] > e20 and closes[i] > cur_vwap and closes[i] > opens[i] and cp_bull[i] >= 0.65:
                    pending_mkt = (1, lows[i])
                elif (h4_c[i] < h4_e50[i]) and highs[i] >= e20 and closes[i] < e20 and closes[i] < cur_vwap and closes[i] < opens[i] and cp_bear[i] >= 0.65:
                    pending_mkt = (-1, highs[i])

    return trades, summarize_m5(trades, max_dd)


def sim_combined_portfolio(trades: List[M5Trade]) -> Dict[str, float]:
    if not trades:
        return summarize_m5([])
    sorted_tr = sorted(trades, key=lambda x: x.exit_time)
    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0
    adj: List[M5Trade] = []
    for tr in sorted_tr:
        cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        scale = 0.5 if cur_dd >= 3.0 else 1.0
        raw_p = tr.raw_pnl * scale
        ecn_p = tr.ecn_pnl * scale
        bal += ecn_p
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        adj.append(replace(tr, raw_pnl=raw_p, ecn_pnl=ecn_p, r_ecn=tr.r_ecn * scale))
    return summarize_m5(adj, max_dd)


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6.5 Asset-Specialized Engines")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    specs = discover_assets(args.data_dir)
    m5_data: Dict[str, pd.DataFrame] = {}
    m15_data: Dict[str, pd.DataFrame] = {}
    valid_specs: Dict[str, AssetSpec] = {}
    for sym, sp in specs.items():
        d5 = load_m5_mtf_dataset(args.data_dir, sp)
        d15 = load_m15_from_m5(args.data_dir, sp)
        if d5 is not None and d15 is not None:
            m5_data[sym] = d5
            m15_data[sym] = d15
            valid_specs[sym] = sp
            print(f"[DATA] {sym:8s}: {len(d5):,} M5 | {len(d15):,} M15 ({d15['time'].iloc[0]} -> {d15['time'].iloc[-1]})")

    train_end = OOS_START - pd.Timedelta(minutes=1)
    train_rows = []
    winners: Dict[str, Tuple[str, float]] = {}

    # 1) Engine 1: Major FX (EURUSD, GBPUSD)
    fx_strats = ["FX1a_REGIME_SWEEP_RR15", "FX1b_REGIME_SWEEP_RR20", "FX2_PDH_PDL_RECLAIM_RR15", "FX3_ASIA_JUDAS_RR15"]
    for sym in ("EURUSD", "GBPUSD"):
        if sym not in m15_data:
            continue
        best_s, best_pf = "", -1.0
        for s in fx_strats:
            _, m = run_fx_regime_sim(m15_data[sym], valid_specs[sym], s, TRAIN_START, train_end, 0.005)
            train_rows.append({"Engine": "FX_REGIME_M15", "Symbol": sym, "Strategy": s, **m})
            if m["trades"] >= 40 and m["ecn_pf"] > best_pf:
                best_pf, best_s = m["ecn_pf"], s
        winners[sym] = (best_s, best_pf)

    # 2) Engine 2: Gold (XAUUSD)
    xau_strats = ["XAU1_M5_L1_FRI_SWING", "XAU2_M15_TREND_SWEEP_PARTIAL", "XAU3_M15_ASIA_BRK_CONT"]
    best_xs, best_xpf = "", -1.0
    for s in xau_strats:
        if s == "XAU1_M5_L1_FRI_SWING":
            cfg = XauConfig(name=s, sessions="LDN_NY", daily_eod=False, risk_pct=0.005)
            _, m = run_xau_sim(m5_data["XAUUSD"], valid_specs["XAUUSD"], cfg, TRAIN_START, train_end)
        else:
            _, m = run_xau_m15_sim(m15_data["XAUUSD"], valid_specs["XAUUSD"], s, TRAIN_START, train_end, 0.005)
        train_rows.append({"Engine": "GOLD_M5_M15", "Symbol": "XAUUSD", "Strategy": s, **m})
        if m["trades"] >= 40 and m["ecn_pf"] > best_xpf:
            best_xpf, best_xs = m["ecn_pf"], s
    winners["XAUUSD"] = (best_xs, best_xpf)

    # 3) Engine 3: Nasdaq (USTEC)
    if "USTEC" in m5_data:
        nq_strats = ["NQ1a_M5_ORB15_FVG_RR25", "NQ1b_M5_ORB15_FVG_WIDE", "NQ2_M15_ORB30_MOMENTUM", "NQ3_M15_NY_EMA20_VWAP"]
        best_ns, best_npf = "", -1.0
        for s in nq_strats:
            _, m = run_ustec_engine(m5_data["USTEC"], m15_data["USTEC"], valid_specs["USTEC"], s, TRAIN_START, train_end, 0.005)
            train_rows.append({"Engine": "USTEC_NY_CASH", "Symbol": "USTEC", "Strategy": s, **m})
            if m["trades"] >= 30 and m["ecn_pf"] > best_npf:
                best_npf, best_ns = m["ecn_pf"], s
        winners["USTEC"] = (best_ns, best_npf)

    train_df = pd.DataFrame(train_rows)
    print("\n=== TABLE 1: TRAIN (2021-2023) SPECIALIZED ENGINES (%0.50 RISK) ===")
    print(train_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\nTrain-Selected #1 Per Asset:", winners)

    # ======================================================================
    # SINGLE-SHOT BLIND OOS VERIFICATION (2024-2026)
    # ======================================================================
    oos_rows = []
    yearly_rows = []
    port_train_tr: List[M5Trade] = []
    port_oos_tr: List[M5Trade] = []
    passing_syms = []

    def run_winner(sym: str, strat: str, start_ts: pd.Timestamp, end_ts: pd.Timestamp, risk: float) -> Tuple[List[M5Trade], Dict[str, float]]:
        if sym in ("EURUSD", "GBPUSD"):
            return run_fx_regime_sim(m15_data[sym], valid_specs[sym], strat, start_ts, end_ts, risk)
        if sym == "XAUUSD":
            if strat == "XAU1_M5_L1_FRI_SWING":
                return run_xau_sim(m5_data[sym], valid_specs[sym], XauConfig(name=strat, sessions="LDN_NY", daily_eod=False, risk_pct=risk), start_ts, end_ts)
            return run_xau_m15_sim(m15_data[sym], valid_specs[sym], strat, start_ts, end_ts, risk)
        return run_ustec_engine(m5_data[sym], m15_data[sym], valid_specs[sym], strat, start_ts, end_ts, risk)

    for sym, (w_strat, w_pf) in winners.items():
        if not w_strat:
            continue
        trs_t, mt = run_winner(sym, w_strat, TRAIN_START, train_end, 0.005)
        trs_o, mo = run_winner(sym, w_strat, OOS_START, OOS_END, 0.005)
        in_port = w_pf > 1.00
        status_tag = "PORTFOLIO_IN" if in_port else "EXCLUDED_TRAIN"
        oos_rows.append({"Symbol": sym, "Selected_Model": w_strat, "Period": "TRAIN", "Status": status_tag, **mt})
        oos_rows.append({"Symbol": sym, "Selected_Model": w_strat, "Period": "BLIND_OOS", "Status": status_tag, **mo})

        ymap: Dict[int, float] = {}
        for tr in trs_t + trs_o:
            ymap[tr.year] = ymap.get(tr.year, 0.0) + tr.ecn_pnl
        yearly_rows.append(
            {
                "Symbol": sym,
                "Model": w_strat,
                **{str(y): round(ymap.get(y, 0.0), 2) for y in range(2021, 2027)},
                "Total_ECN": round(sum(ymap.values()), 2),
            }
        )
        if in_port:
            passing_syms.append(sym)
            # Re-simulate at 0.35% per-asset risk for clean portfolio aggregation
            pt_t, _ = run_winner(sym, w_strat, TRAIN_START, train_end, 0.0035)
            pt_o, _ = run_winner(sym, w_strat, OOS_START, OOS_END, 0.0035)
            port_train_tr.extend(pt_t)
            port_oos_tr.extend(pt_o)

    if passing_syms:
        pm_t = sim_combined_portfolio(port_train_tr)
        pm_o = sim_combined_portfolio(port_oos_tr)
        oos_rows.append({"Symbol": "+".join(passing_syms), "Selected_Model": "COMBINED_0.35%", "Period": "TRAIN", "Status": "PASS" if pm_t["ecn_pf"] > 1.0 else "FAIL", **pm_t})
        prop_ok = (pm_o["ecn_pf"] >= 1.30) and (pm_o["max_dd"] < 6.0) and (pm_o["ecn_net"] > 0)
        oos_rows.append({"Symbol": "+".join(passing_syms), "Selected_Model": "COMBINED_0.35%", "Period": "BLIND_OOS", "Status": "PASS" if prop_ok else "FAIL", **pm_o})

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    print("\n=== TABLE 2: TRAIN vs BLIND OOS (2024-2026) — SELECTED SPECIALIZED ENGINES ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — SELECTED SPECIALIZED MODELS ===")
    print(yearly_df.to_string(index=False))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 18:11 (+03:00) -->",
        "# SMC Bot V6.5 Varliga Ozel (Asset-Specialized) Arastirma Raporu",
        "",
        "- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\\$7/lot` FX/XAU, `\\$2/lot` USTEC)",
        "- **Secim Kurali:** Yalnizca `TRAIN (2021–2023)` uzerinde en yuksek `ECN PF` alan model secilip `BLIND OOS (2024–2026)` uzerinde tek atista dogrulandi.",
        "",
        "## 1. TRAIN (`2021–2023`) Tum Uzmanlasmis Motorlar (`%0.50` Risk)",
        "",
        df_to_md(train_df),
        "",
        "## 2. TRAIN vs BLIND OOS (`2024–2026`) & Birlesik Prop Portfoyu",
        "",
        df_to_md(oos_df),
        "",
        "## 3. Yillik ECN Net Dagilimi (`2021–2026`, `$`)",
        "",
        df_to_md(yearly_df),
        "",
    ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
