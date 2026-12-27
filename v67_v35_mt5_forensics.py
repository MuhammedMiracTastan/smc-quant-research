# Tarih / Saat: 2026-11-29 16:12 (+03:00)
"""
MT5 V3.5 Checklist & Smart Trade Plan Forensics Backtest
Evaluates the exact V3.5 sequential rules (H1 closed bias + Asia/London/PDH-PDL/Swing Sweep -> CISD/Shift -> FVG)
on real MT5 M15 broker data (USTEC, XAUUSD, EURUSD, GBPUSD) across:
  - 3 Entry Modes : FVG_EDGE (Limit), FVG_CE50 (Limit), CONFIRM_CLOSE (Market)
  - 5 Exit Modes  : RR20_BE15, RR20_NOBE, RR25_NOBE, RR30_BE15, PARTIAL_2R_3R
  - 2 Dir Filters : DUAL_ALL (V3.5 score >= 4), HTF_ALIGNED_ONLY (c1_htf == True)
Strict TRAIN (<= 2023-12-31) selection -> Single-shot BLIND OOS (2024-2026) verification.
Includes full Entry Fill Forensics (FILLED / MISSED / INVALID) + Weak-Point Breakdowns.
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
    OOS_START,
    TRAIN_END,
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v67_v35_mt5_forensics_report.md"
RISK_PCT = 0.005  # 0.5% ($50 on $10,000)


def load_v35_m15_dataset(data_dir: Path, spec: AssetSpec) -> Optional[pd.DataFrame]:
    m5_p = data_dir / f"{spec.symbol}_M5.csv"
    h1_p = data_dir / f"{spec.symbol}_H1.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (m5_p.exists() and h1_p.exists() and d1_p.exists()):
        return None

    m5 = pd.read_csv(m5_p)
    h1 = pd.read_csv(h1_p)
    d1 = pd.read_csv(d1_p)

    for frame in (m5, h1, d1):
        frame["time"] = pd.to_datetime(frame["time"], format="%Y.%m.%d %H:%M")
        frame.sort_values("time", inplace=True)
        frame.drop_duplicates("time", inplace=True)
        frame.reset_index(drop=True, inplace=True)

    m15 = (
        m5.set_index("time")
        .resample("15min", label="left", closed="left")
        .agg(
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            spread=("spread", "median"),
        )
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()
    )

    # Strictly closed H1 bias (matching V3.5 chk_htf="60" closed bar [1])
    h1["h1_close"] = h1["close"]
    h1["h1_e20"] = h1["close"].ewm(span=20, adjust=False).mean()
    h1["h1_e50"] = h1["close"].ewm(span=50, adjust=False).mean()
    h1["h1_hi20"] = h1["high"].rolling(20).max()
    h1["h1_lo20"] = h1["low"].rolling(20).min()
    h1["h1_close_time"] = h1["time"] + pd.Timedelta(hours=1)
    h1_feat = h1[["h1_close_time", "h1_close", "h1_e20", "h1_e50", "h1_hi20", "h1_lo20"]].dropna()

    # Strictly closed D1 PDH / PDL
    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(m15, h1_feat, left_on="time", right_on="h1_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")
    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)

    m.dropna(subset=["atr14", "h1_e50", "pdh"], inplace=True)
    m.reset_index(drop=True, inplace=True)
    return m


def session_bucket(hour: int, minute: int) -> str:
    hm = hour * 60 + minute
    if 7 * 60 <= hm < 12 * 60:
        return "07:00-12:00_LDN"
    if 12 * 60 <= hm < 15 * 60 + 30:
        return "12:00-15:30_MID"
    if 15 * 60 + 30 <= hm < 20 * 60:
        return "15:30-20:00_NY"
    return "20:00-07:00_ASIA"


@dataclass
class V35Signal:
    bar: int
    time: pd.Timestamp
    direction: int
    score: int
    c1_htf: bool
    c2_sess: bool
    has_fvg: bool
    sess_bucket: str
    entry_edge: float
    entry_ce50: float
    entry_close: float
    sl_px: float
    sl_atr_mult: float
    spread_pts: float


def detect_v35_signals(df: pd.DataFrame) -> List[V35Signal]:
    """
    Exact causal implementation of V3.5 Dual-Side Sequential Checklist on MT5 M15 bars.
    """
    n = len(df)
    times = df["time"].values
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    spr = df["spread"].values.astype(np.float64)

    h1_c = df["h1_close"].values.astype(np.float64)
    h1_e20 = df["h1_e20"].values.astype(np.float64)
    h1_e50 = df["h1_e50"].values.astype(np.float64)
    pdh_arr = df["pdh"].values.astype(np.float64)
    pdl_arr = df["pdl"].values.astype(np.float64)

    dt_idx = pd.DatetimeIndex(df["time"])
    hours = dt_idx.hour.values
    mins = dt_idx.minute.values
    dates = dt_idx.date

    # State variables mirroring SMC_ICT_KZP_Pro_V3.pine
    swg_len = 10
    int_len = 3
    valid_bars = 12
    cool_bar = 10
    min_fvg_atr = 0.55

    last_swg_hi = np.nan
    last_swg_hi_bar = -999
    swg_h_broken = True
    swg_h_swept = True

    last_swg_lo = np.nan
    last_swg_lo_bar = -999
    swg_l_broken = True
    swg_l_swept = True
    swg_trend = 0

    last_int_hi = np.nan
    int_h_broken = True
    last_int_lo = np.nan
    int_l_broken = True
    int_trend = 0

    cur_date = None
    acc_asia_hi = np.nan
    acc_asia_lo = np.nan
    asia_hi = np.nan
    asia_lo = np.nan
    acc_ldn_hi = np.nan
    acc_ldn_lo = np.nan
    ldn_hi = np.nan
    ldn_lo = np.nan

    last_bull_swp_bar = -999
    last_bear_swp_bar = -999

    chk_last_bear_open = np.nan
    chk_last_bull_open = np.nan
    chk_bull_swp_bar = -999
    chk_bull_swp_low = np.nan
    chk_bull_shift_bar = -999
    chk_bull_fvg_bar = -999
    chk_bull_fvg_top = np.nan
    chk_bull_fvg_bot = np.nan

    chk_bear_swp_bar = -999
    chk_bear_swp_high = np.nan
    chk_bear_shift_bar = -999
    chk_bear_fvg_bar = -999
    chk_bear_fvg_top = np.nan
    chk_bear_fvg_bot = np.nan

    last_bull_plan_swp = -999
    last_bear_plan_swp = -999

    signals: List[V35Signal] = []

    for i in range(25, n - 1):
        # 1. Causal session ranges (MT5 server time: Asia 00:00-07:00, London 07:00-12:00)
        d = dates[i]
        hm = int(hours[i]) * 60 + int(mins[i])
        if d != cur_date:
            cur_date = d
            acc_asia_hi, acc_asia_lo = np.nan, np.nan
            asia_hi, asia_lo = np.nan, np.nan
            acc_ldn_hi, acc_ldn_lo = np.nan, np.nan
            ldn_hi, ldn_lo = np.nan, np.nan

        if hm >= 7 * 60 and not np.isnan(acc_asia_hi):
            asia_hi, asia_lo = acc_asia_hi, acc_asia_lo
        if hm >= 12 * 60 and not np.isnan(acc_ldn_hi):
            ldn_hi, ldn_lo = acc_ldn_hi, acc_ldn_lo

        if 0 <= hm < 7 * 60:
            acc_asia_hi = h[i] if np.isnan(acc_asia_hi) else max(acc_asia_hi, h[i])
            acc_asia_lo = l[i] if np.isnan(acc_asia_lo) else min(acc_asia_lo, l[i])
        elif 7 * 60 <= hm < 12 * 60:
            acc_ldn_hi = h[i] if np.isnan(acc_ldn_hi) else max(acc_ldn_hi, h[i])
            acc_ldn_lo = l[i] if np.isnan(acc_ldn_lo) else min(acc_ldn_lo, l[i])

        # 2. Causal Swing & Internal Pivot confirmation (exact right-bar delay)
        p_swg = i - swg_len
        if h[p_swg] == float(np.max(h[p_swg - swg_len : i + 1])):
            last_swg_hi = h[p_swg]
            last_swg_hi_bar = p_swg
            swg_h_broken = False
            swg_h_swept = False
        if l[p_swg] == float(np.min(l[p_swg - swg_len : i + 1])):
            last_swg_lo = l[p_swg]
            last_swg_lo_bar = p_swg
            swg_l_broken = False
            swg_l_swept = False

        p_int = i - int_len
        if h[p_int] == float(np.max(h[p_int - int_len : i + 1])):
            last_int_hi = h[p_int]
            int_h_broken = False
        if l[p_int] == float(np.min(l[p_int - int_len : i + 1])):
            last_int_lo = l[p_int]
            int_l_broken = False

        prev_swg_trend = swg_trend
        prev_int_trend = int_trend

        if not np.isnan(last_swg_hi) and not swg_h_broken and c[i] > last_swg_hi:
            swg_h_broken = True
            swg_trend = 1
        if not np.isnan(last_swg_lo) and not swg_l_broken and c[i] < last_swg_lo:
            swg_l_broken = True
            swg_trend = -1

        if not np.isnan(last_int_hi) and not int_h_broken and c[i] > last_int_hi:
            int_h_broken = True
            int_trend = 1
        if not np.isnan(last_int_lo) and not int_l_broken and c[i] < last_int_lo:
            int_l_broken = True
            int_trend = -1

        a = atr[i]
        if a <= 0:
            continue

        # 3. Liquidity Sweeps (Asia, London, PDH/PDL, Swing)
        bear_cand = c[i] < o[i] and (o[i] - c[i]) >= 0.25 * a
        bull_cand = c[i] > o[i] and (c[i] - o[i]) >= 0.25 * a

        cond_bear_swp = False
        bsl_hit = bear_cand and (
            (not np.isnan(asia_hi) and hm >= 7 * 60 and h[i] > asia_hi and c[i] < asia_hi)
            or (not np.isnan(ldn_hi) and hm >= 12 * 60 and h[i] > ldn_hi and c[i] < ldn_hi)
            or (h[i] > pdh_arr[i] and c[i] < pdh_arr[i])
            or (
                not np.isnan(last_swg_hi)
                and not swg_h_broken
                and not swg_h_swept
                and i > last_swg_hi_bar
                and h[i] > last_swg_hi
                and c[i] < last_swg_hi
            )
        )
        if bsl_hit:
            swg_h_swept = True
            if (i - last_bear_swp_bar) >= cool_bar:
                last_bear_swp_bar = i
                cond_bear_swp = True

        cond_bull_swp = False
        ssl_hit = bull_cand and (
            (not np.isnan(asia_lo) and hm >= 7 * 60 and l[i] < asia_lo and c[i] > asia_lo)
            or (not np.isnan(ldn_lo) and hm >= 12 * 60 and l[i] < ldn_lo and c[i] > ldn_lo)
            or (l[i] < pdl_arr[i] and c[i] > pdl_arr[i])
            or (
                not np.isnan(last_swg_lo)
                and not swg_l_broken
                and not swg_l_swept
                and i > last_swg_lo_bar
                and l[i] < last_swg_lo
                and c[i] > last_swg_lo
            )
        )
        if ssl_hit:
            swg_l_swept = True
            if (i - last_bull_swp_bar) >= cool_bar:
                last_bull_swp_bar = i
                cond_bull_swp = True

        # 4. V3.5 Sequential Dual-Side Checklist State Machine
        if cond_bull_swp:
            chk_bull_swp_bar = i
            chk_bull_swp_low = min(l[i], l[i - 1])
            chk_bull_shift_bar = -999
            chk_bull_fvg_bar = -999
            chk_bull_fvg_top, chk_bull_fvg_bot = np.nan, np.nan
        elif (i - chk_bull_swp_bar) <= valid_bars and chk_bull_shift_bar < chk_bull_swp_bar:
            chk_bull_swp_low = min(chk_bull_swp_low, l[i])

        if cond_bear_swp:
            chk_bear_swp_bar = i
            chk_bear_swp_high = max(h[i], h[i - 1])
            chk_bear_shift_bar = -999
            chk_bear_fvg_bar = -999
            chk_bear_fvg_top, chk_bear_fvg_bot = np.nan, np.nan
        elif (i - chk_bear_swp_bar) <= valid_bars and chk_bear_shift_bar < chk_bear_swp_bar:
            chk_bear_swp_high = max(chk_bear_swp_high, h[i])

        if (i - chk_bull_swp_bar) <= valid_bars and chk_bull_shift_bar < chk_bull_swp_bar:
            bull_cisd = c[i] > o[i] and not np.isnan(chk_last_bear_open) and c[i] > chk_last_bear_open
            bull_flip = (swg_trend == 1 and prev_swg_trend != 1) or (int_trend == 1 and prev_int_trend != 1)
            if bull_cisd or bull_flip:
                chk_bull_shift_bar = i

        if (i - chk_bear_swp_bar) <= valid_bars and chk_bear_shift_bar < chk_bear_swp_bar:
            bear_cisd = c[i] < o[i] and not np.isnan(chk_last_bull_open) and c[i] < chk_last_bull_open
            bear_flip = (swg_trend == -1 and prev_swg_trend != -1) or (int_trend == -1 and prev_int_trend != -1)
            if bear_cisd or bear_flip:
                chk_bear_shift_bar = i

        bull_gap = l[i] - h[i - 2]
        bear_gap = l[i - 2] - h[i]
        if (i - chk_bull_swp_bar) <= valid_bars and bull_gap > 0 and bull_gap >= a * min_fvg_atr:
            chk_bull_fvg_bar = i
            chk_bull_fvg_top = l[i]
            chk_bull_fvg_bot = h[i - 2]
        if (i - chk_bear_swp_bar) <= valid_bars and bear_gap > 0 and bear_gap >= a * min_fvg_atr:
            chk_bear_fvg_bar = i
            chk_bear_fvg_top = l[i - 2]
            chk_bear_fvg_bot = h[i]

        if c[i] < o[i]:
            chk_last_bear_open = o[i]
        elif c[i] > o[i]:
            chk_last_bull_open = o[i]

        # Score both sides (without SMT since US500 CSV isn't in v6_data; max = 5 checks)
        htf_bias = 1 if (h1_e20[i] > h1_e50[i] and h1_c[i] > h1_e50[i]) else (-1 if (h1_e20[i] < h1_e50[i] and h1_c[i] < h1_e50[i]) else 0)
        c2_sess = 7 * 60 <= hm < 20 * 60

        bull_c1 = htf_bias == 1
        bull_c3 = (i - chk_bull_swp_bar) <= valid_bars
        bull_c5 = bull_c3 and chk_bull_shift_bar >= chk_bull_swp_bar
        bull_c6 = bull_c3 and chk_bull_fvg_bar >= chk_bull_swp_bar
        bull_score = (1 if bull_c1 else 0) + (1 if c2_sess else 0) + (1 if bull_c3 else 0) + (1 if bull_c5 else 0) + (1 if bull_c6 else 0)

        bear_c1 = htf_bias == -1
        bear_c3 = (i - chk_bear_swp_bar) <= valid_bars
        bear_c5 = bear_c3 and chk_bear_shift_bar >= chk_bear_swp_bar
        bear_c6 = bear_c3 and chk_bear_fvg_bar >= chk_bear_swp_bar
        bear_score = (1 if bear_c1 else 0) + (1 if c2_sess else 0) + (1 if bear_c3 else 0) + (1 if bear_c5 else 0) + (1 if bear_c6 else 0)

        bull_ready = bull_c3 and bull_c5 and bull_score >= 3
        bear_ready = bear_c3 and bear_c5 and bear_score >= 3

        if bull_ready and chk_bull_swp_bar != last_bull_plan_swp:
            last_bull_plan_swp = chk_bull_swp_bar
            e_edge = min(c[i], chk_bull_fvg_top) if not np.isnan(chk_bull_fvg_top) else c[i]
            e_ce50 = min(c[i], 0.5 * (chk_bull_fvg_top + chk_bull_fvg_bot)) if not np.isnan(chk_bull_fvg_top) else c[i]
            sl_px = chk_bull_swp_low - 0.20 * a
            sl_dist = max(0.4 * a, e_edge - sl_px)
            sl_px = e_edge - sl_dist
            signals.append(V35Signal(
                bar=i, time=pd.Timestamp(times[i]), direction=1, score=bull_score,
                c1_htf=bull_c1, c2_sess=c2_sess, has_fvg=bull_c6,
                sess_bucket=session_bucket(int(hours[i]), int(mins[i])),
                entry_edge=e_edge, entry_ce50=e_ce50, entry_close=c[i],
                sl_px=sl_px, sl_atr_mult=sl_dist / a, spread_pts=spr[i],
            ))

        if bear_ready and chk_bear_swp_bar != last_bear_plan_swp:
            last_bear_plan_swp = chk_bear_swp_bar
            e_edge = max(c[i], chk_bear_fvg_bot) if not np.isnan(chk_bear_fvg_bot) else c[i]
            e_ce50 = max(c[i], 0.5 * (chk_bear_fvg_top + chk_bear_fvg_bot)) if not np.isnan(chk_bear_fvg_top) else c[i]
            sl_px = chk_bear_swp_high + 0.20 * a
            sl_dist = max(0.4 * a, sl_px - e_edge)
            sl_px = e_edge + sl_dist
            signals.append(V35Signal(
                bar=i, time=pd.Timestamp(times[i]), direction=-1, score=bear_score,
                c1_htf=bear_c1, c2_sess=c2_sess, has_fvg=bear_c6,
                sess_bucket=session_bucket(int(hours[i]), int(mins[i])),
                entry_edge=e_edge, entry_ce50=e_ce50, entry_close=c[i],
                sl_px=sl_px, sl_atr_mult=sl_dist / a, spread_pts=spr[i],
            ))

    return signals


def simulate_v35(
    df: pd.DataFrame,
    spec: AssetSpec,
    signals: List[V35Signal],
    entry_mode: str,   # FVG_EDGE | FVG_CE50 | CONFIRM_CLOSE
    exit_mode: str,    # RR20_BE15 | RR20_NOBE | RR25_NOBE | RR30_BE15 | PARTIAL_2R_3R
    dir_filter: str,   # DUAL_ALL (score >= 4) | HTF_ALIGNED_ONLY (c1_htf == True)
) -> Tuple[pd.DataFrame, dict]:
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    spr = df["spread"].values.astype(np.float64)
    times = df["time"].values
    n = len(df)

    stats = {"total": 0, "filled": 0, "missed": 0, "invalid": 0, "expired": 0}
    records = []
    busy_until = -1
    eq_ecn = INITIAL_BALANCE

    for sig in signals:
        if dir_filter == "DUAL_ALL" and sig.score < 4:
            continue
        if dir_filter == "HTF_ALIGNED_ONLY" and (not sig.c1_htf or sig.score < 4):
            continue
        if sig.bar <= busy_until:
            continue

        stats["total"] += 1
        d = sig.direction
        sl_px = sig.sl_px

        if entry_mode == "FVG_EDGE":
            e_req = sig.entry_edge
            is_mkt = abs(e_req - sig.entry_close) <= spec.point * 2
        elif entry_mode == "FVG_CE50":
            e_req = sig.entry_ce50
            is_mkt = abs(e_req - sig.entry_close) <= spec.point * 2
        else:
            e_req = sig.entry_close
            is_mkt = True

        risk_dist = abs(e_req - sl_px)
        if risk_dist <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        tp1_px = e_req + d * 2.0 * risk_dist
        fill_bar = -1
        fill_bid = e_req

        if is_mkt:
            if sig.bar + 1 >= n:
                break
            fill_bar = sig.bar + 1
            fill_bid = o[fill_bar]
            if (d == 1 and fill_bid <= sl_px) or (d == -1 and fill_bid >= sl_px):
                stats["invalid"] += 1
                continue
        else:
            for j in range(sig.bar + 1, min(n - 1, sig.bar + 12) + 1):
                # Invalidation check before fill
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] >= sl_px):
                    stats["invalid"] += 1
                    fill_bar = -2
                    break
                if (d == 1 and h[j] >= tp1_px) or (d == -1 and l[j] <= tp1_px):
                    stats["missed"] += 1
                    fill_bar = -2
                    break
                if d == 1 and (l[j] <= e_req <= h[j] or o[j] <= e_req):
                    fill_bid = min(o[j], e_req) if o[j] < e_req else e_req
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= e_req <= h[j] or o[j] >= e_req):
                    fill_bid = max(o[j], e_req) if o[j] > e_req else e_req
                    fill_bar = j
                    break
            if fill_bar == -1:
                stats["expired"] += 1
                continue
            if fill_bar == -2:
                continue

        stats["filled"] += 1
        spr_px = spr[fill_bar] * spec.point
        slip_px = spec.slippage_price

        # MT5 realistic Bid/Ask entry price & lot sizing
        if d == 1:
            real_entry = fill_bid + spr_px + (slip_px if is_mkt else 0.0)
        else:
            real_entry = fill_bid - (slip_px if is_mkt else 0.0)

        risk_dist_real = abs(real_entry - sl_px)
        if risk_dist_real <= spec.point * 5:
            continue

        risk_usd = INITIAL_BALANCE * RISK_PCT  # Fixed $50 for clean ablation fairness
        lots = risk_usd / (risk_dist_real * spec.usd_per_unit)
        lots = max(spec.vol_min, math.floor(lots / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        tp_rr = 2.5 if exit_mode == "RR25_NOBE" else (3.0 if exit_mode in ("RR30_BE15", "PARTIAL_2R_3R") else 2.0)
        be_trig = 1.5 if exit_mode in ("RR20_BE15", "RR30_BE15", "PARTIAL_2R_3R") else None
        is_partial = exit_mode == "PARTIAL_2R_3R"

        tp_px = real_entry + d * tp_rr * risk_dist_real
        tp_partial_px = real_entry + d * 2.0 * risk_dist_real
        cur_sl = sl_px
        rem_frac = 1.0
        partial_done = False

        raw_pnl_total = 0.0
        ecn_pnl_total = 0.0
        exit_bar = -1
        mfe_r = 0.0
        final_reason = "TIME"

        max_bar = min(n - 1, fill_bar + 192)  # Max 48 hours hold on M15
        for k in range(fill_bar + 1, max_bar + 1):
            spr_k = spr[k] * spec.point
            # Bid/Ask equivalents on bar k
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            # 1. Worst-case SL check FIRST
            sl_hit = (d == 1 and bid_lo <= cur_sl) or (d == -1 and ask_hi >= cur_sl)
            if sl_hit:
                exit_bar = k
                if d == 1:
                    real_exit = min(o[k], cur_sl) - slip_px
                    raw_exit = cur_sl
                else:
                    real_exit = max(o[k] + spr_k, cur_sl) + slip_px
                    raw_exit = cur_sl
                raw_pnl_total += d * (raw_exit - fill_bid) * lots * rem_frac * spec.usd_per_unit
                ecn_pnl_total += d * (real_exit - real_entry) * lots * rem_frac * spec.usd_per_unit
                final_reason = "SL" if (d == 1 and cur_sl < real_entry) or (d == -1 and cur_sl > real_entry) else "BE"
                rem_frac = 0.0
                break

            # 2. Partial 2R check
            if is_partial and not partial_done:
                p_hit = (d == 1 and bid_hi >= tp_partial_px) or (d == -1 and ask_lo <= tp_partial_px)
                if p_hit:
                    partial_done = True
                    half_lots = lots * 0.5
                    raw_pnl_total += d * ((fill_bid + d * 2.0 * abs(fill_bid - sl_px)) - fill_bid) * half_lots * spec.usd_per_unit
                    ecn_pnl_total += d * (tp_partial_px - real_entry) * half_lots * spec.usd_per_unit
                    rem_frac = 0.5
                    # Move SL to BE at 2R if not already
                    if (d == 1 and real_entry > cur_sl) or (d == -1 and real_entry < cur_sl):
                        cur_sl = real_entry

            # 3. Final TP check
            tp_hit = (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px)
            if tp_hit:
                exit_bar = k
                raw_tp_px = fill_bid + d * tp_rr * abs(fill_bid - sl_px)
                raw_pnl_total += d * (raw_tp_px - fill_bid) * lots * rem_frac * spec.usd_per_unit
                ecn_pnl_total += d * (tp_px - real_entry) * lots * rem_frac * spec.usd_per_unit
                final_reason = "TP"
                rem_frac = 0.0
                break

            # 4. Update MFE -> BE trigger for NEXT bar
            fav = ((bid_hi - real_entry) if d == 1 else (real_entry - ask_lo)) / risk_dist_real
            if fav > mfe_r:
                mfe_r = fav
            if be_trig is not None and mfe_r >= be_trig:
                if (d == 1 and real_entry > cur_sl) or (d == -1 and real_entry < cur_sl):
                    cur_sl = real_entry

        if exit_bar < 0:
            exit_bar = max_bar
            spr_end = spr[exit_bar] * spec.point
            real_exit = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl_total += d * (c[exit_bar] - fill_bid) * lots * rem_frac * spec.usd_per_unit
            ecn_pnl_total += d * (real_exit - real_entry) * lots * rem_frac * spec.usd_per_unit

        ecn_comm = spec.comm_per_lot * lots
        ecn_net = ecn_pnl_total - ecn_comm
        eq_ecn += ecn_net
        busy_until = exit_bar

        ts_entry = pd.Timestamp(times[fill_bar])
        sl_bkt = "<1.0_ATR" if sig.sl_atr_mult < 1.0 else ("1.0-2.0_ATR" if sig.sl_atr_mult < 2.0 else ("2.0-3.5_ATR" if sig.sl_atr_mult < 3.5 else ">3.5_ATR"))
        records.append({
            "time": ts_entry,
            "year": ts_entry.year,
            "split": "TRAIN" if ts_entry <= TRAIN_END else "BLIND_OOS",
            "dir": d,
            "c1_htf": sig.c1_htf,
            "score": sig.score,
            "sess": sig.sess_bucket,
            "sl_bkt": sl_bkt,
            "reason": final_reason,
            "raw_pnl": raw_pnl_total,
            "ecn_pnl": ecn_net,
            "comm": ecn_comm,
        })

    return pd.DataFrame(records), stats


def metrics_summary(df_tr: pd.DataFrame) -> dict:
    if df_tr.empty:
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "ECN$": 0.0, "PF": 0.0, "DD%": 0.0}
    n = len(df_tr)
    wins = int((df_tr["ecn_pnl"] > 0).sum())
    raw_s = float(df_tr["raw_pnl"].sum())
    ecn_s = float(df_tr["ecn_pnl"].sum())
    pos = float(df_tr.loc[df_tr["ecn_pnl"] > 0, "ecn_pnl"].sum())
    neg = abs(float(df_tr.loc[df_tr["ecn_pnl"] < 0, "ecn_pnl"].sum()))
    pf = pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0)
    eq = np.concatenate([[INITIAL_BALANCE], INITIAL_BALANCE + df_tr["ecn_pnl"].cumsum().values])
    pk = np.maximum.accumulate(eq)
    dd = float(np.max((pk - eq) / pk) * 100.0)
    return {"N": n, "Win%": 100.0 * wins / n, "Raw$": raw_s, "ECN$": ecn_s, "PF": pf, "DD%": dd}


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    print(f"[LOAD] Discovered MT5 assets: {list(specs.keys())}")

    entry_modes = ["FVG_EDGE", "FVG_CE50", "CONFIRM_CLOSE"]
    exit_modes = ["RR20_BE15", "RR20_NOBE", "RR25_NOBE", "RR30_BE15", "PARTIAL_2R_3R"]
    dir_filters = ["DUAL_ALL", "HTF_ALIGNED_ONLY"]

    best_per_asset = []
    fill_forensics = []
    ustec_ablation = []
    xau_ablation = []
    weak_point_sections: List[str] = []

    for sym, spec in specs.items():
        df = load_v35_m15_dataset(DEFAULT_DATA_DIR, spec)
        if df is None or df.empty:
            continue
        sigs = detect_v35_signals(df)
        print(f"  [{sym}] M15 bars={len(df):,}, Span={df['time'].iloc[0].strftime('%Y-%m-%d')}->{df['time'].iloc[-1].strftime('%Y-%m-%d')}, Signals={len(sigs)}")

        asset_runs = []
        # Run full grid
        for em in entry_modes:
            for xm in exit_modes:
                for df_mode in dir_filters:
                    tr_df, st = simulate_v35(df, spec, sigs, em, xm, df_mode)
                    tr_m = metrics_summary(tr_df if tr_df.empty else tr_df[tr_df["split"] == "TRAIN"])
                    oo_m = metrics_summary(tr_df if tr_df.empty else tr_df[tr_df["split"] == "BLIND_OOS"])
                    row = {
                        "Symbol": sym, "Entry": em, "Exit": xm, "Filter": df_mode,
                        "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_ECN$": tr_m["ECN$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["DD%"],
                        "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_ECN$": oo_m["ECN$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["DD%"],
                        "ALL_ECN$": tr_m["ECN$"] + oo_m["ECN$"],
                    }
                    asset_runs.append((row, tr_df, st))

                    if xm == "RR20_BE15" and df_mode == "DUAL_ALL":
                        tot = max(1, st["total"])
                        fill_forensics.append({
                            "Symbol": sym, "Entry": em, "Setups": st["total"],
                            "Fill%": 100.0 * st["filled"] / tot,
                            "Missed%": 100.0 * st["missed"] / tot,
                            "Invalid%": 100.0 * st["invalid"] / tot,
                            "Exp%": 100.0 * st["expired"] / tot,
                            "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                            "ALL_ECN$": tr_m["ECN$"] + oo_m["ECN$"],
                        })
                    if sym == "USTEC" and em == "FVG_EDGE" and df_mode == "DUAL_ALL":
                        ustec_ablation.append(row)
                    if sym == "XAUUSD" and em == "FVG_EDGE" and df_mode == "DUAL_ALL":
                        xau_ablation.append(row)

        # Pick TRAIN leader strictly
        asset_runs.sort(key=lambda x: x[0]["TR_ECN$"], reverse=True)
        top_row, top_tr, _ = asset_runs[0]
        best_per_asset.append(top_row)

        # Weak-point breakdown on baseline FVG_EDGE + RR20_BE15 + DUAL_ALL
        base_matches = [x for x in asset_runs if x[0]["Entry"] == "FVG_EDGE" and x[0]["Exit"] == "RR20_BE15" and x[0]["Filter"] == "DUAL_ALL"]
        if base_matches and not base_matches[0][1].empty:
            bdf = base_matches[0][1]
            # 1. Counter-HTF vs Aligned
            htf_rows = []
            for flag, lbl in [(True, "HTF_ALIGNED"), (False, "COUNTER_HTF")]:
                sub = bdf[bdf["c1_htf"] == flag]
                m_tr = metrics_summary(sub[sub["split"] == "TRAIN"])
                m_oo = metrics_summary(sub[sub["split"] == "BLIND_OOS"])
                htf_rows.append({"Slice": lbl, "TR_N": m_tr["N"], "TR_ECN$": m_tr["ECN$"], "TR_PF": m_tr["PF"], "OOS_N": m_oo["N"], "OOS_ECN$": m_oo["ECN$"], "OOS_PF": m_oo["PF"]})
            # 2. Sessions
            sess_rows = []
            for sb, grp in bdf.groupby("sess"):
                m_tr = metrics_summary(grp[grp["split"] == "TRAIN"])
                m_oo = metrics_summary(grp[grp["split"] == "BLIND_OOS"])
                sess_rows.append({"Session": sb, "TR_N": m_tr["N"], "TR_ECN$": m_tr["ECN$"], "TR_PF": m_tr["PF"], "OOS_N": m_oo["N"], "OOS_ECN$": m_oo["ECN$"], "OOS_PF": m_oo["PF"]})
            # 3. Stop-width ATR buckets
            sl_rows = []
            for bk in ["<1.0_ATR", "1.0-2.0_ATR", "2.0-3.5_ATR", ">3.5_ATR"]:
                grp = bdf[bdf["sl_bkt"] == bk]
                if grp.empty:
                    continue
                m_all = metrics_summary(grp)
                sl_rows.append({"SL_ATR": bk, "Trades": m_all["N"], "Win%": m_all["Win%"], "Raw$": m_all["Raw$"], "ECN$": m_all["ECN$"], "PF": m_all["PF"]})

            weak_point_sections.append(f"### {sym} Zayıf Nokta Analizi (`FVG_EDGE + RR20_BE15 + DUAL_ALL`)")
            weak_point_sections.append("**HTF Yön Uyumu vs Ters Yön:**\n" + df_to_md(pd.DataFrame(htf_rows)))
            weak_point_sections.append("**Seans Dağılımı (MT5 Sunucu Saati):**\n" + df_to_md(pd.DataFrame(sess_rows)))
            weak_point_sections.append("**Stop Genişliği (ATR Katı) Etkisi:**\n" + df_to_md(pd.DataFrame(sl_rows)))

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# MT5 V3.5 Checklist & Akıllı Trade Plan Forensics Raporu (`M15`)",
        "",
        "## 1. Varsayımlar ve Gerçekçi MT5 Maliyetleri",
        "- **Veri:** Gerçek MT5 `MQL5\\Files\\v6_data\\` (`M5`'ten üretilmiş `M15` + kapalı `H1` & `D1`).",
        "- **Maliyet:** Geçmiş bar-bazlı gerçek MT5 `Spread` + kayma + **`$7/lot` ECN komisyonu**, sabit **`%0.5` (`$50`)** risk.",
        "- **Sıralama:** Strateji seçimi yalnızca **`TRAIN (≤ 2023)`** ile yapılır ve **`BLIND OOS (2024–2026)`** üzerinde kör test edilir. *(Not: Yerel MT5 veri setinde US500 olmadığından `SMT` hariç 5 checklist kriteriyle ölçülmüştür.)*",
        "",
        "## 2. Varlık Bazında TRAIN Liderleri vs BLIND OOS",
        df_to_md(pd.DataFrame(best_per_asset)),
        "",
        "## 3. Giriş Emri Türü Forensics (`FVG_EDGE` vs `FVG_CE50` vs `CONFIRM_CLOSE` · `RR20_BE15`)",
        df_to_md(pd.DataFrame(fill_forensics)),
        "",
        "## 4. `USTEC` Çıkış & `2R–3R Hold Zone` Ablasyonu (`FVG_EDGE + DUAL_ALL`)",
        df_to_md(pd.DataFrame(ustec_ablation)),
        "",
        "## 5. `XAUUSD` Çıkış & `2R–3R Hold Zone` Ablasyonu (`FVG_EDGE + DUAL_ALL`)",
        df_to_md(pd.DataFrame(xau_ablation)),
        "",
        "## 6. Detaylı Zayıf Nokta Dökümü",
        *weak_point_sections,
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== BEST PER ASSET (TRAIN SELECTED) ===")
    print(pd.DataFrame(best_per_asset).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
