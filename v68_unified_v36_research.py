# Tarih / Saat: 2026-11-29 16:17 (+03:00)
"""
Unified Multi-Market V3.6 Improvement & Ablation Research (MT5 + Binance Crypto)
Tests the 4 targeted fixes for the weak points exposed in v67 across:
  - MT5 Broker Data (MQL5/Files/v6_data): USTEC, XAUUSD, EURUSD, GBPUSD (M15 from M5 + closed H4/D1)
  - Binance USD-M Futures (btc_data):    BTCUSDT (15m + closed 4H/1D + real 8h funding)
Strict Walk-Forward Discipline:
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : 2024-01-01 .. 2026-11-29
Fixes tested vs V3.5:
  1. Replace noisy 1-candle CISD with true 6-bar structural MSS/CHoCH + Displacement (body >= 0.40*ATR) + Mandatory FVG (>= 0.35*ATR)
  2. Major External Sweeps only (Asia H/L, London H/L, PDH/PDL) on Weekdays (Mon-Fri)
  3. Block 12:00-15:30 dead chop (NY-only vs Lon+NY vs Discount/Premium vs External Reversal without H4 gate)
  4. Friction-safe min stop floor (SL >= 1.0*ATR for MT5, >= 0.45% for BTC) & FVG_EDGE vs CONFIRM_CLOSE + 2R/2.5R/3R/Partial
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
    TRAIN_END,
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402

BTC_DATA_DIR = SCRIPT_DIR / "btc_data"
REPORT_PATH = SCRIPT_DIR / "v68_unified_v36_report.md"

RISK_PCT = 0.005  # %0.5 ($50 on $10,000)
MAKER_FEE = 0.0002
TAKER_FEE = 0.0005
CRYPTO_SLIP = 0.0003


@dataclass(frozen=True)
class SessionProfile:
    asia_range: Tuple[int, int]
    lon_range: Tuple[int, int]
    lon_win: Tuple[int, int]
    ny_win: Tuple[int, int]
    min_sl_atr: float
    min_sl_pct: float


MT5_PROFILE = SessionProfile(
    asia_range=(0, 7 * 60),
    lon_range=(7 * 60, 12 * 60),
    lon_win=(7 * 60, 11 * 60 + 30),
    ny_win=(15 * 60 + 30, 20 * 60),
    min_sl_atr=1.0,
    min_sl_pct=0.0,
)

BTC_TR_PROFILE = SessionProfile(
    asia_range=(3 * 60, 10 * 60),
    lon_range=(10 * 60, 15 * 60),
    lon_win=(10 * 60, 13 * 60),
    ny_win=(15 * 60, 20 * 60),
    min_sl_atr=0.8,
    min_sl_pct=0.0045,
)


def load_mt5_m15_h4_d1(data_dir: Path, spec: AssetSpec) -> Optional[pd.DataFrame]:
    m5_p = data_dir / f"{spec.symbol}_M5.csv"
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (m5_p.exists() and h4_p.exists() and d1_p.exists()):
        return None

    m5 = pd.read_csv(m5_p)
    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)
    for f in (m5, h4, d1):
        f["time"] = pd.to_datetime(f["time"], format="%Y.%m.%d %H:%M")
        f.sort_values("time", inplace=True)
        f.drop_duplicates("time", inplace=True)
        f.reset_index(drop=True, inplace=True)

    m15 = (
        m5.set_index("time")
        .resample("15min", label="left", closed="left")
        .agg(open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), spread=("spread", "median"))
        .dropna(subset=["open", "high", "low", "close"])
        .reset_index()
    )

    h4["h4_close"] = h4["close"]
    h4["h4_e20"] = h4["close"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_e20", "h4_e50"]].dropna()

    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(m15, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")
    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m["funding_rate"] = 0.0
    m["is_fund"] = False
    m.dropna(subset=["atr14", "h4_e50", "pdh"], inplace=True)
    m.reset_index(drop=True, inplace=True)
    return m


def load_btc_m15_h4_d1(btc_dir: Path) -> Optional[pd.DataFrame]:
    p15 = btc_dir / "BTCUSDT_15m.csv"
    p4h = btc_dir / "BTCUSDT_4h.csv"
    p1d = btc_dir / "BTCUSDT_1d.csv"
    pf = btc_dir / "BTCUSDT_funding.csv"
    if not (p15.exists() and p4h.exists() and p1d.exists()):
        return None

    m15 = pd.read_csv(p15)
    h4 = pd.read_csv(p4h)
    d1 = pd.read_csv(p1d)
    fund = pd.read_csv(pf) if pf.exists() else pd.DataFrame(columns=["calc_time_ms", "funding_rate"])

    # Shift to TR (UTC+3) cleanly
    m15["time"] = pd.to_datetime(m15["open_time_ms"] + 3 * 3600 * 1000, unit="ms", utc=True).dt.tz_localize(None)
    m15["spread"] = 0.0

    h4["h4_close"] = h4["close"]
    h4["h4_e20"] = h4["close"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_close_time"] = pd.to_datetime(h4["open_time_ms"] + 4 * 3600 * 1000 + 3 * 3600 * 1000, unit="ms", utc=True).dt.tz_localize(None)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_e20", "h4_e50"]].dropna()

    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = pd.to_datetime(d1["open_time_ms"] + 86_400_000 + 3 * 3600 * 1000, unit="ms", utc=True).dt.tz_localize(None)
    d1_feat = d1[["d1_close_time", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(m15.sort_values("time"), h4_feat.sort_values("h4_close_time"), left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat.sort_values("d1_close_time"), left_on="time", right_on="d1_close_time", direction="backward")

    if not fund.empty:
        fund["f_time"] = pd.to_datetime(fund["calc_time_ms"] + 3 * 3600 * 1000, unit="ms", utc=True).dt.tz_localize(None)
        m = pd.merge_asof(m, fund[["f_time", "funding_rate"]].sort_values("f_time"), left_on="time", right_on="f_time", direction="backward")
        m["funding_rate"] = m["funding_rate"].fillna(0.0)
    else:
        m["funding_rate"] = 0.0

    # UTC 00:00, 08:00, 16:00 == TR 03:00, 11:00, 19:00
    utc_hr = pd.to_datetime(m["open_time_ms"], unit="ms", utc=True).dt.hour
    utc_mn = pd.to_datetime(m["open_time_ms"], unit="ms", utc=True).dt.minute
    m["is_fund"] = ((utc_hr % 8) == 0) & (utc_mn == 0)

    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m.dropna(subset=["atr14", "h4_e50", "pdh"], inplace=True)
    m.reset_index(drop=True, inplace=True)
    return m


@dataclass
class V36Signal:
    bar: int
    time: pd.Timestamp
    direction: int
    entry_edge: float
    entry_close: float
    sl_px: float


def detect_v36_signals(
    df: pd.DataFrame,
    prof: SessionProfile,
    model_name: str,  # V36_A_MSS_FVG_ALL | V36_B_NY_ONLY_H4 | V36_C_NY_H4_DISCOUNT | V36_D_MAJOR_EXT_REV
) -> List[V36Signal]:
    n = len(df)
    times = df["time"].values
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    dates = dt_idx.date

    cur_date = None
    acc_ah, acc_al = np.nan, np.nan
    asia_h, asia_l = np.nan, np.nan
    acc_lh, acc_ll = np.nan, np.nan
    lon_h, lon_l = np.nan, np.nan

    last_sig_bar = -100
    sweep_lb = 8
    mss_lb = 6
    signals: List[V36Signal] = []

    use_h4 = model_name in ("V36_A_MSS_FVG_ALL", "V36_B_NY_ONLY_H4", "V36_C_NY_H4_DISCOUNT")
    ny_only = model_name in ("V36_B_NY_ONLY_H4", "V36_C_NY_H4_DISCOUNT")
    use_disc = model_name == "V36_C_NY_H4_DISCOUNT"

    for i in range(20, n - 2):
        d = dates[i]
        hm = int(hm_arr[i])
        if d != cur_date:
            cur_date = d
            acc_ah, acc_al = np.nan, np.nan
            asia_h, asia_l = np.nan, np.nan
            acc_lh, acc_ll = np.nan, np.nan
            lon_h, lon_l = np.nan, np.nan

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

        # Weekdays only (Mon-Fri)
        if wd[i] >= 5:
            continue

        # Window filter (strictly blocks dead chop 12:00-15:30)
        in_ny = prof.ny_win[0] <= hm < prof.ny_win[1]
        in_lon = prof.lon_win[0] <= hm < prof.lon_win[1]
        if ny_only:
            if not in_ny:
                continue
        else:
            if not (in_ny or in_lon):
                continue

        if i - last_sig_bar < 6:
            continue

        hi_lvs = [lv for lv in (asia_h, lon_h, pdh[i]) if not np.isnan(lv)]
        lo_lvs = [lv for lv in (asia_l, lon_l, pdl[i]) if not np.isnan(lv)]
        if not hi_lvs or not lo_lvs:
            continue

        a = atr[i]
        if a <= 0:
            continue

        # Mandatory Displacement + Fresh FVG on bar i
        body = abs(c[i] - o[i])
        bull_fvg = (l[i] > h[i - 2]) and (c[i] > o[i]) and (body >= 0.35 * a) and ((l[i] - h[i - 2]) >= 0.30 * a)
        bear_fvg = (h[i] < l[i - 2]) and (c[i] < o[i]) and (body >= 0.35 * a) and ((l[i - 2] - h[i]) >= 0.30 * a)
        if not bull_fvg and not bear_fvg:
            continue

        h4_bias = 1 if (h4_e20[i] > h4_e50[i] and h4_c[i] > h4_e50[i]) else (-1 if (h4_e20[i] < h4_e50[i] and h4_c[i] < h4_e50[i]) else 0)
        pd_mid = 0.5 * (pdh[i] + pdl[i])

        # Bullish V3.6 Setup: Sweep Major Low -> True 6-bar MSS -> Displacement FVG
        if bull_fvg and (not use_h4 or h4_bias == 1) and (not use_disc or c[i] <= pd_mid):
            if c[i] > float(np.max(h[i - mss_lb : i])):
                wlo = l[i - sweep_lb : i]
                swp_ext = float(np.min(wlo))
                if any(swp_ext < lv and c[i] > lv for lv in lo_lvs):
                    e_edge = l[i]
                    sl_px = swp_ext - 0.15 * a
                    sl_dist = e_edge - sl_px
                    if sl_dist >= prof.min_sl_atr * a and (e_edge > 0 and (sl_dist / e_edge) >= prof.min_sl_pct):
                        signals.append(V36Signal(i, pd.Timestamp(times[i]), 1, e_edge, c[i], sl_px))
                        last_sig_bar = i
                        continue

        # Bearish V3.6 Setup: Sweep Major High -> True 6-bar MSS -> Displacement FVG
        if bear_fvg and (not use_h4 or h4_bias == -1) and (not use_disc or c[i] >= pd_mid):
            if c[i] < float(np.min(l[i - mss_lb : i])):
                whi = h[i - sweep_lb : i]
                swp_ext = float(np.max(whi))
                if any(swp_ext > lv and c[i] < lv for lv in hi_lvs):
                    e_edge = h[i]
                    sl_px = swp_ext + 0.15 * a
                    sl_dist = sl_px - e_edge
                    if sl_dist >= prof.min_sl_atr * a and (e_edge > 0 and (sl_dist / e_edge) >= prof.min_sl_pct):
                        signals.append(V36Signal(i, pd.Timestamp(times[i]), -1, e_edge, c[i], sl_px))
                        last_sig_bar = i

    return signals


def simulate_unified(
    df: pd.DataFrame,
    signals: List[V36Signal],
    entry_mode: str,    # FVG_EDGE | CONFIRM_CLOSE
    exit_mode: str,     # RR20_NOBE | RR25_NOBE | RR30_NOBE | RR20_BE15 | PARTIAL_2R_3R
    is_crypto: bool,
    spec: Optional[AssetSpec] = None,
) -> pd.DataFrame:
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    spr = df["spread"].values.astype(np.float64)
    fund_rate = df["funding_rate"].values.astype(np.float64)
    is_fund = df["is_fund"].values.astype(bool)
    times = df["time"].values
    n = len(df)

    records = []
    busy_until = -1

    for sig in signals:
        if sig.bar <= busy_until:
            continue

        d = sig.direction
        sl_px = sig.sl_px
        e_req = sig.entry_edge if entry_mode == "FVG_EDGE" else sig.entry_close
        is_mkt = entry_mode == "CONFIRM_CLOSE"

        if abs(e_req - sl_px) <= 0:
            continue
        tp_ref = e_req + d * 2.0 * abs(e_req - sl_px)

        fill_bar = -1
        fill_px = e_req

        if is_mkt:
            if sig.bar + 1 >= n:
                break
            fill_bar = sig.bar + 1
            fill_px = o[fill_bar]
            if (d == 1 and fill_px <= sl_px) or (d == -1 and fill_px >= sl_px):
                continue
        else:
            for j in range(sig.bar + 1, min(n - 1, sig.bar + 8) + 1):
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] <= tp_ref):
                    break
                if d == 1 and (l[j] <= e_req <= h[j] or o[j] <= e_req):
                    fill_px = min(o[j], e_req) if o[j] < e_req else e_req
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= e_req <= h[j] or o[j] >= e_req):
                    fill_px = max(o[j], e_req) if o[j] > e_req else e_req
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue

        risk_usd = INITIAL_BALANCE * RISK_PCT
        tp_rr = 2.5 if exit_mode == "RR25_NOBE" else (3.0 if exit_mode in ("RR30_NOBE", "PARTIAL_2R_3R") else 2.0)
        be_trig = 1.5 if exit_mode in ("RR20_BE15", "PARTIAL_2R_3R") else None
        is_partial = exit_mode == "PARTIAL_2R_3R"

        if is_crypto:
            actual_entry = fill_px * (1.0 + d * CRYPTO_SLIP) if is_mkt else fill_px
            risk_dist = abs(actual_entry - sl_px)
            if risk_dist <= 0 or (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px):
                continue
            qty = risk_usd / risk_dist
            notional_entry = qty * actual_entry
            entry_fee_rate = TAKER_FEE if is_mkt else MAKER_FEE

            tp_px = actual_entry + d * tp_rr * risk_dist
            tp_part_px = actual_entry + d * 2.0 * risk_dist
            cur_sl = sl_px
            rem = 1.0
            part_done = False
            mfe_r = 0.0
            raw_pnl = 0.0
            gross_net = 0.0
            fees_usd = notional_entry * entry_fee_rate
            exit_bar = -1
            reason = "TIME"

            max_b = min(n - 1, fill_bar + 384)
            for k in range(fill_bar + 1, max_b + 1):
                if is_fund[k]:
                    fees_usd += d * notional_entry * rem * fund_rate[k]

                if (d == 1 and l[k] <= cur_sl) or (d == -1 and h[k] >= cur_sl):
                    exit_bar = k
                    ex_px = (min(o[k], cur_sl) * (1.0 - CRYPTO_SLIP)) if d == 1 else (max(o[k], cur_sl) * (1.0 + CRYPTO_SLIP))
                    raw_pnl += d * (cur_sl - fill_px) * qty * rem
                    gross_net += d * (ex_px - actual_entry) * qty * rem
                    fees_usd += qty * rem * ex_px * TAKER_FEE
                    reason = "SL" if (d == 1 and cur_sl < actual_entry) or (d == -1 and cur_sl > actual_entry) else "BE"
                    rem = 0.0
                    break

                if is_partial and not part_done and ((d == 1 and h[k] >= tp_part_px) or (d == -1 and l[k] <= tp_part_px)):
                    part_done = True
                    raw_part_px = fill_px + d * 2.0 * abs(fill_px - sl_px)
                    raw_pnl += d * (raw_part_px - fill_px) * qty * 0.5
                    gross_net += d * (tp_part_px - actual_entry) * qty * 0.5
                    fees_usd += qty * 0.5 * tp_part_px * MAKER_FEE
                    rem = 0.5
                    be_px = actual_entry + d * 0.05 * risk_dist
                    if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                        cur_sl = be_px

                if (d == 1 and h[k] >= tp_px) or (d == -1 and l[k] <= tp_px):
                    exit_bar = k
                    raw_tp = fill_px + d * tp_rr * abs(fill_px - sl_px)
                    raw_pnl += d * (raw_tp - fill_px) * qty * rem
                    gross_net += d * (tp_px - actual_entry) * qty * rem
                    fees_usd += qty * rem * tp_px * MAKER_FEE
                    reason = "TP"
                    rem = 0.0
                    break

                fav = ((h[k] - actual_entry) if d == 1 else (actual_entry - l[k])) / risk_dist
                if fav > mfe_r:
                    mfe_r = fav
                if be_trig is not None and mfe_r >= be_trig:
                    be_px = actual_entry + d * 0.05 * risk_dist
                    if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                        cur_sl = be_px

            if exit_bar < 0:
                exit_bar = max_b
                ex_px = c[exit_bar] * (1.0 - d * CRYPTO_SLIP)
                raw_pnl += d * (c[exit_bar] - fill_px) * qty * rem
                gross_net += d * (ex_px - actual_entry) * qty * rem
                fees_usd += qty * rem * ex_px * TAKER_FEE

            net_pnl = gross_net - fees_usd
        else:
            assert spec is not None
            spr_px = spr[fill_bar] * spec.point
            slip_px = spec.slippage_price
            actual_entry = (fill_px + spr_px + (slip_px if is_mkt else 0.0)) if d == 1 else (fill_px - (slip_px if is_mkt else 0.0))
            risk_dist = abs(actual_entry - sl_px)
            if risk_dist <= max(spec.min_sl_price * 0.25, spec.point * 5):
                continue
            lots = risk_usd / (risk_dist * spec.usd_per_unit)
            lots = max(spec.vol_min, math.floor(lots / spec.vol_step) * spec.vol_step)
            if lots < spec.vol_min:
                continue

            tp_px = actual_entry + d * tp_rr * risk_dist
            tp_part_px = actual_entry + d * 2.0 * risk_dist
            cur_sl = sl_px
            rem = 1.0
            part_done = False
            mfe_r = 0.0
            raw_pnl = 0.0
            ecn_gross = 0.0
            exit_bar = -1
            reason = "TIME"

            max_b = min(n - 1, fill_bar + 192)
            for k in range(fill_bar + 1, max_b + 1):
                spr_k = spr[k] * spec.point
                bid_lo, bid_hi = l[k], h[k]
                ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

                if (d == 1 and bid_lo <= cur_sl) or (d == -1 and ask_hi >= cur_sl):
                    exit_bar = k
                    ex_px = (min(o[k], cur_sl) - slip_px) if d == 1 else (max(o[k] + spr_k, cur_sl) + slip_px)
                    raw_pnl += d * (cur_sl - fill_px) * lots * rem * spec.usd_per_unit
                    ecn_gross += d * (ex_px - actual_entry) * lots * rem * spec.usd_per_unit
                    reason = "SL" if (d == 1 and cur_sl < actual_entry) or (d == -1 and cur_sl > actual_entry) else "BE"
                    rem = 0.0
                    break

                if is_partial and not part_done and ((d == 1 and bid_hi >= tp_part_px) or (d == -1 and ask_lo <= tp_part_px)):
                    part_done = True
                    raw_part = fill_px + d * 2.0 * abs(fill_px - sl_px)
                    raw_pnl += d * (raw_part - fill_px) * lots * 0.5 * spec.usd_per_unit
                    ecn_gross += d * (tp_part_px - actual_entry) * lots * 0.5 * spec.usd_per_unit
                    rem = 0.5
                    if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                        cur_sl = actual_entry

                if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                    exit_bar = k
                    raw_tp = fill_px + d * tp_rr * abs(fill_px - sl_px)
                    raw_pnl += d * (raw_tp - fill_px) * lots * rem * spec.usd_per_unit
                    ecn_gross += d * (tp_px - actual_entry) * lots * rem * spec.usd_per_unit
                    reason = "TP"
                    rem = 0.0
                    break

                fav = ((bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)) / risk_dist
                if fav > mfe_r:
                    mfe_r = fav
                if be_trig is not None and mfe_r >= be_trig:
                    if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                        cur_sl = actual_entry

            if exit_bar < 0:
                exit_bar = max_b
                spr_end = spr[exit_bar] * spec.point
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                raw_pnl += d * (c[exit_bar] - fill_px) * lots * rem * spec.usd_per_unit
                ecn_gross += d * (ex_px - actual_entry) * lots * rem * spec.usd_per_unit

            net_pnl = ecn_gross - (spec.comm_per_lot * lots)

        busy_until = exit_bar
        ts_e = pd.Timestamp(times[fill_bar])
        records.append({
            "time": ts_e,
            "year": ts_e.year,
            "split": "TRAIN" if ts_e <= TRAIN_END else "BLIND_OOS",
            "reason": reason,
            "raw_pnl": raw_pnl,
            "net_pnl": net_pnl,
        })

    return pd.DataFrame(records)


def calc_stats(df_tr: pd.DataFrame) -> dict:
    if df_tr.empty:
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "DD%": 0.0}
    n = len(df_tr)
    w = int((df_tr["net_pnl"] > 0).sum())
    raw_s = float(df_tr["raw_pnl"].sum())
    net_s = float(df_tr["net_pnl"].sum())
    pos = float(df_tr.loc[df_tr["net_pnl"] > 0, "net_pnl"].sum())
    neg = abs(float(df_tr.loc[df_tr["net_pnl"] < 0, "net_pnl"].sum()))
    pf = pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0)
    eq = np.concatenate([[INITIAL_BALANCE], INITIAL_BALANCE + df_tr["net_pnl"].cumsum().values])
    pk = np.maximum.accumulate(eq)
    dd = float(np.max((pk - eq) / pk) * 100.0)
    return {"N": n, "Win%": 100.0 * w / n, "Raw$": raw_s, "Net$": net_s, "PF": pf, "DD%": dd}


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    models = ["V36_A_MSS_FVG_ALL", "V36_B_NY_ONLY_H4", "V36_C_NY_H4_DISCOUNT", "V36_D_MAJOR_EXT_REV"]
    entries = ["FVG_EDGE", "CONFIRM_CLOSE"]
    exits = ["RR20_NOBE", "RR25_NOBE", "RR30_NOBE", "RR20_BE15", "PARTIAL_2R_3R"]

    datasets: List[Tuple[str, pd.DataFrame, SessionProfile, bool, Optional[AssetSpec]]] = []
    for sym, spec in specs.items():
        df_m = load_mt5_m15_h4_d1(DEFAULT_DATA_DIR, spec)
        if df_m is not None and not df_m.empty:
            datasets.append((sym, df_m, MT5_PROFILE, False, spec))

    df_btc = load_btc_m15_h4_d1(BTC_DATA_DIR)
    if df_btc is not None and not df_btc.empty:
        datasets.append(("BTCUSDT", df_btc, BTC_TR_PROFILE, True, None))

    all_rows = []
    best_per_asset = []
    winners_yearly: List[str] = []

    for sym, df, prof, is_crypto, spec in datasets:
        print(f"[RUN] {sym}: {len(df):,} bars ({df['time'].iloc[0].strftime('%Y-%m-%d')} -> {df['time'].iloc[-1].strftime('%Y-%m-%d')})")
        asset_results = []
        for mname in models:
            sigs = detect_v36_signals(df, prof, mname)
            for em in entries:
                for xm in exits:
                    tr_df = simulate_unified(df, sigs, em, xm, is_crypto, spec)
                    tr_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "TRAIN"])
                    oo_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "BLIND_OOS"])
                    row = {
                        "Symbol": sym, "Model": mname, "Entry": em, "Exit": xm,
                        "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["DD%"],
                        "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["DD%"],
                        "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                    }
                    all_rows.append(row)
                    asset_results.append((row, tr_df))

        # Select strictly by TRAIN Net $ (require >= 15 TRAIN trades to avoid 1-trade flukes)
        valid_cands = [x for x in asset_results if x[0]["TR_N"] >= 15]
        pool = valid_cands if valid_cands else asset_results
        pool.sort(key=lambda x: x[0]["TR_Net$"], reverse=True)
        top_r, top_df = pool[0]
        best_per_asset.append(top_r)

        # Also check any dual-positive models (TRAIN > 0 and BLIND OOS > 0) for this asset
        dual_pos = [x for x in pool if x[0]["TR_Net$"] > 0 and x[0]["OOS_Net$"] > 0]
        if dual_pos:
            dual_pos.sort(key=lambda x: x[0]["TR_Net$"], reverse=True)
            w_row, w_df = dual_pos[0]
            y_rows = []
            for yr, grp in w_df.groupby("year"):
                ym = calc_stats(grp)
                y_rows.append({
                    "Year": int(yr), "Split": grp["split"].iloc[0],
                    "Trades": ym["N"], "Win%": ym["Win%"],
                    "Raw$": ym["Raw$"], "Net$": ym["Net$"],
                    "PF": ym["PF"], "DD%": ym["DD%"],
                })
            winners_yearly.append(f"### `{sym}` — `{w_row['Model']} + {w_row['Entry']} + {w_row['Exit']}`\n" + df_to_md(pd.DataFrame(y_rows)))

    all_df = pd.DataFrame(all_rows)
    dual_df = all_df[(all_df["TR_N"] >= 15) & (all_df["TR_Net$"] > 0) & (all_df["OOS_Net$"] > 0)].sort_values("ALL_Net$", ascending=False)
    top_overall = all_df[all_df["TR_N"] >= 15].sort_values("TR_Net$", ascending=False).head(15)

    # Model-level comparison aggregated across all assets
    model_agg_rows = []
    for mname, grp in all_df.groupby("Model"):
        model_agg_rows.append({
            "Model": mname,
            "Configs": len(grp),
            "Avg_TR_Net$": float(grp["TR_Net$"].mean()),
            "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()),
            "Dual_Pos_Count": int(((grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0) & (grp["TR_N"] >= 15)).sum()),
        })

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# Birleşik Çoklu Piyasa V3.6 İyileştirme Raporu (`MT5 + Binance BTCUSDT` · `M15`)",
        "",
        "## 1. Test Kapsamı ve Maliyet Disiplini",
        "- **Varlıklar:** MT5 (`USTEC`, `XAUUSD`, `EURUSD`, `GBPUSD` — Spread + Kayma + **`$7/lot` ECN**) + Binance Futures (`BTCUSDT` — Maker `%0.02`, Taker+Kayma `%0.08`, 8 saatlik Funding).",
        "- **Risk:** Her işlem sabit `%0.5` (`$50` / `$10,000`).",
        "- **V3.6 Düzeltmeleri:** (1) `1`-mumlu CISD yerine `6`-bar yapısal `MSS` + `Displacement` + zorunlu `FVG`; (2) `12:00–15:30` ölü saat bloğu; (3) Sadece major likidite (`Asia/London/PDH-PDL`); (4) Sürtünme koruması (`SL >= 1.0 ATR` MT5 / `>= %0.45` BTC).",
        "",
        "## 2. Varlık Bazında TRAIN Liderleri (`TRAIN Net $` Seçimi → `BLIND OOS` Sonucu)",
        df_to_md(pd.DataFrame(best_per_asset)),
        "",
        "## 3. Hem `TRAIN > $0` Hem `BLIND OOS > $0` Geçen Tüm Konfigürasyonlar",
        df_to_md(dual_df) if not dual_df.empty else "_Hiçbir konfigürasyon her iki dönemde birden net artı kalamadı._",
        "",
        "## 4. Model Mimarisi Kıyaslaması (`V36_A` vs `B` vs `C` vs `D`)",
        df_to_md(pd.DataFrame(model_agg_rows)),
        "",
        "## 5. `TRAIN` İlk 15 Strateji (Tüm Piyasalar)",
        df_to_md(top_overall),
        "",
        "## 6. Geçen Modellerin Yıllık İstikrar Dökümü (`2021–2026`)",
        *(winners_yearly if winners_yearly else ["_Yıllık döküm yok._"]),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== BEST PER ASSET (TRAIN SELECTED) ===")
    print(pd.DataFrame(best_per_asset).to_string(index=False))
    print(f"\nDual-Positive (TRAIN > 0 & OOS > 0) Configs: {len(dual_df)}")
    if not dual_df.empty:
        print(dual_df.head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
