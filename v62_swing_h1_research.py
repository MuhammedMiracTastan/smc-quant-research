# Tarih / Saat: 2026-11-27 17:26 (+03:00)
"""
SMC Bot V6.2 Higher-Timeframe (H1) Multi-Day Swing Quantitative Research Engine
Full 7-year split:
  - TRAIN:     2020-01-01 -> 2023-12-31
  - BLIND OOS: 2024-01-01 -> 2026-12-31
Supports EURUSD, XAUUSD, GBPUSD, plus auto-detected Nasdaq (US100/NAS100/USTEC) and BTCUSD.
Zero-lookahead H4/D1 alignment, historical MT5 spread, slippage, $7/lot ECN (or 0.06% crypto),
and conservative -0.015R/night overnight carry stress test.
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
    TRAIN_END,
    TRAIN_START,
    compute_wilder_atr,
    df_to_md,
)

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v62_swing_h1_report.md"

ARCHETYPES = [
    "S1_H1_Trend_FVG_Retest",
    "S2_H1_Trend_Sweep_Reclaim",
    "S3_H1_Trend_BOS_EMA20",
    "S4_H1_NY_FVG_Swing",
]

EXITS = [
    "X1_TRAIL25_FRI",
    "X2_RR25_BE12_FRI",
    "X3_PARTIAL50_TRAIL25",
]


@dataclass(frozen=True)
class AssetSpec:
    symbol: str
    asset_class: str  # FX | XAU | INDEX | CRYPTO
    point: float
    usd_per_unit: float
    min_sl_price: float
    slippage_price: float
    comm_per_lot: float
    crypto_bps_rt: float = 0.0  # round-trip notional fee (only for CRYPTO)
    is_crypto: bool = False
    vol_min: float = 0.01
    vol_step: float = 0.01


@dataclass
class SwingTrade:
    symbol: str
    strategy: str
    exit_mode: str
    direction: int
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    lots_init: float
    nights: int
    raw_pnl: float
    ecn_pnl: float
    r_ecn: float
    reason: str
    year: int


def classify_symbol(sym: str, point: float, usd_per_unit: float, vol_min: float, vol_step: float) -> AssetSpec:
    u = sym.upper()
    if "XAU" in u or "GOLD" in u:
        return AssetSpec(
            symbol=sym,
            asset_class="XAU",
            point=point if point > 0 else 0.01,
            usd_per_unit=usd_per_unit if usd_per_unit > 0 else 100.0,
            min_sl_price=3.00,
            slippage_price=0.05,
            comm_per_lot=7.0,
            vol_min=vol_min or 0.01,
            vol_step=vol_step or 0.01,
        )
    if any(k in u for k in ("US100", "NAS100", "USTEC", "NDX", "NQ", "US30", "SPX", "DE40")):
        return AssetSpec(
            symbol=sym,
            asset_class="INDEX",
            point=point if point > 0 else 0.01,
            usd_per_unit=usd_per_unit if usd_per_unit > 0 else 1.0,
            min_sl_price=25.0,
            slippage_price=2.0,
            comm_per_lot=2.0,
            vol_min=vol_min or 0.01,
            vol_step=vol_step or 0.01,
        )
    if "BTC" in u or "ETH" in u:
        return AssetSpec(
            symbol=sym,
            asset_class="CRYPTO",
            point=point if point > 0 else 0.01,
            usd_per_unit=usd_per_unit if usd_per_unit > 0 else 1.0,
            min_sl_price=250.0,
            slippage_price=5.0,
            comm_per_lot=0.0,
            crypto_bps_rt=0.0006,  # 0.06% round-trip
            is_crypto=True,
            vol_min=vol_min or 0.01,
            vol_step=vol_step or 0.01,
        )
    # Standard FX
    return AssetSpec(
        symbol=sym,
        asset_class="FX",
        point=point if point > 0 else 1e-5,
        usd_per_unit=usd_per_unit if usd_per_unit > 0 else 100000.0,
        min_sl_price=0.0015,
        slippage_price=0.000025,
        comm_per_lot=7.0,
        vol_min=vol_min or 0.01,
        vol_step=vol_step or 0.01,
    )


def discover_assets(data_dir: Path) -> Dict[str, AssetSpec]:
    specs: Dict[str, AssetSpec] = {}
    spec_csv = data_dir / "symbol_specs.csv"
    if spec_csv.exists():
        sdf = pd.read_csv(spec_csv)
        for _, r in sdf.iterrows():
            sym = str(r["symbol"]).strip()
            specs[sym] = classify_symbol(
                sym=sym,
                point=float(r.get("point", 0.0) or 0.0),
                usd_per_unit=float(r.get("usd_per_unit", 0.0) or 0.0),
                vol_min=float(r.get("vol_min", 0.01) or 0.01),
                vol_step=float(r.get("vol_step", 0.01) or 0.01),
            )
    else:
        for f in sorted(data_dir.glob("*_H1.csv")):
            sym = f.name[:-7]
            specs[sym] = classify_symbol(sym, 0.0, 0.0, 0.01, 0.01)
    return specs


def load_h1_dataset(data_dir: Path, spec: AssetSpec) -> Optional[pd.DataFrame]:
    h1_p = data_dir / f"{spec.symbol}_H1.csv"
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (h1_p.exists() and h4_p.exists() and d1_p.exists()):
        return None

    h1 = pd.read_csv(h1_p)
    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)

    for frame in (h1, h4, d1):
        frame["time"] = pd.to_datetime(frame["time"], format="%Y.%m.%d %H:%M")
        frame.sort_values("time", inplace=True)
        frame.drop_duplicates("time", inplace=True)
        frame.reset_index(drop=True, inplace=True)

    # Strictly closed H4 features -> known at h4_open + 4h
    h4["h4_close"] = h4["close"]
    h4["h4_ema50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_ema200"] = h4["close"].ewm(span=200, adjust=False).mean()
    h4["h4_atr14"] = compute_wilder_atr(h4["high"], h4["low"], h4["close"], 14)
    h4["h4_slope"] = h4["h4_ema50"] - h4["h4_ema50"].shift(3)
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_ema50", "h4_ema200", "h4_atr14", "h4_slope"]].dropna()

    # Strictly closed D1 features -> known at d1_open + 24h
    d1["d1_close"] = d1["close"]
    d1["d1_ema50"] = d1["close"].ewm(span=50, adjust=False).mean()
    d1["d1_atr14"] = compute_wilder_atr(d1["high"], d1["low"], d1["close"], 14)
    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "d1_close", "d1_ema50", "d1_atr14", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(h1, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")

    # H1 causal indicators
    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m["ema20"] = m["close"].ewm(span=20, adjust=False).mean()
    m["body"] = (m["close"] - m["open"]).abs()
    rng = (m["high"] - m["low"]).replace(0.0, np.nan)
    m["cp_bull"] = ((m["close"] - m["low"]) / rng).fillna(0.5)
    m["cp_bear"] = ((m["high"] - m["close"]) / rng).fillna(0.5)

    m["sw_hi8"] = m["high"].rolling(8).max().shift(1)
    m["sw_lo8"] = m["low"].rolling(8).min().shift(1)
    m["sw_hi12"] = m["high"].rolling(12).max().shift(1)
    m["sw_lo12"] = m["low"].rolling(12).min().shift(1)
    m["sw_hi20"] = m["high"].rolling(20).max().shift(1)
    m["sw_lo20"] = m["low"].rolling(20).min().shift(1)

    # 3-bar H1 FVG (strictly completed on bar i)
    h2 = m["high"].shift(2)
    l2 = m["low"].shift(2)
    c1 = m["close"].shift(1)
    o1 = m["open"].shift(1)
    fvg_min = 0.20 * m["atr14"]

    m["bull_fvg"] = (m["low"] > h2) & ((m["low"] - h2) >= fvg_min) & (c1 > o1)
    m["bull_fvg_top"] = m["low"]
    m["bear_fvg"] = (m["high"] < l2) & ((l2 - m["high"]) >= fvg_min) & (c1 < o1)
    m["bear_fvg_bot"] = m["high"]

    sp = pd.to_numeric(m["spread"], errors="coerce").fillna(0.0)
    med_sp = float(sp[sp > 0].median()) if (sp > 0).any() else 12.0
    m["spread_pts"] = np.where(sp > 0, sp, med_sp)

    m["hour"] = m["time"].dt.hour
    m["dow"] = m["time"].dt.dayofweek
    return m.reset_index(drop=True)


def compute_h1_sl(
    direction: int,
    entry_px: float,
    anchor_extreme: float,
    atr_val: float,
    spec: AssetSpec,
) -> Optional[float]:
    if not np.isfinite(atr_val) or atr_val <= 0.0:
        return None
    buf = 0.15 * atr_val
    min_sl = max(0.80 * atr_val, spec.min_sl_price)
    max_sl = max(3.50 * atr_val, min_sl * 1.25)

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


def simulate_h1_swing(
    df: pd.DataFrame,
    spec: AssetSpec,
    strategy: str,
    exit_mode: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.0035,
) -> Tuple[List[SwingTrade], Dict[str, float]]:
    n = len(df)
    times = df["time"].to_numpy()
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    atrs = df["atr14"].to_numpy(dtype=np.float64)
    ema20 = df["ema20"].to_numpy(dtype=np.float64)
    bodies = df["body"].to_numpy(dtype=np.float64)
    cp_bull = df["cp_bull"].to_numpy(dtype=np.float64)
    cp_bear = df["cp_bear"].to_numpy(dtype=np.float64)

    sw_hi8 = df["sw_hi8"].to_numpy(dtype=np.float64)
    sw_lo8 = df["sw_lo8"].to_numpy(dtype=np.float64)
    sw_hi12 = df["sw_hi12"].to_numpy(dtype=np.float64)
    sw_lo12 = df["sw_lo12"].to_numpy(dtype=np.float64)
    sw_hi20 = df["sw_hi20"].to_numpy(dtype=np.float64)
    sw_lo20 = df["sw_lo20"].to_numpy(dtype=np.float64)

    bull_fvg = df["bull_fvg"].to_numpy(dtype=bool)
    bear_fvg = df["bear_fvg"].to_numpy(dtype=bool)
    bull_fvg_top = df["bull_fvg_top"].to_numpy(dtype=np.float64)
    bear_fvg_bot = df["bear_fvg_bot"].to_numpy(dtype=np.float64)
    spread_pts = df["spread_pts"].to_numpy(dtype=np.float64)

    h4_close = df["h4_close"].to_numpy(dtype=np.float64)
    h4_ema50 = df["h4_ema50"].to_numpy(dtype=np.float64)
    h4_ema200 = df["h4_ema200"].to_numpy(dtype=np.float64)
    h4_slope = df["h4_slope"].to_numpy(dtype=np.float64)
    d1_close = df["d1_close"].to_numpy(dtype=np.float64)
    d1_ema50 = df["d1_ema50"].to_numpy(dtype=np.float64)
    pdh = df["pdh"].to_numpy(dtype=np.float64)
    pdl = df["pdl"].to_numpy(dtype=np.float64)

    hours = df["hour"].to_numpy(dtype=np.int32)
    dows = df["dow"].to_numpy(dtype=np.int32)

    start_np = np.datetime64(start_ts)
    end_np = np.datetime64(end_ts)

    balance_ecn = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

    in_pos = False
    pos_dir = 0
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

    pending_market: Optional[Tuple[int, float]] = None  # (dir, anchor_extreme)
    pending_limit: Optional[Tuple[int, float, float, int]] = None  # (dir, limit_px, sl_px, expiry_idx)

    last_pb_bull = -999
    last_pb_bear = -999
    last_bos_bull = -999
    last_bos_bear = -999

    trades: List[SwingTrade] = []

    def calc_comm(lots_closed: float, price_ref: float) -> float:
        if spec.is_crypto:
            return spec.crypto_bps_rt * price_ref * spec.usd_per_unit * lots_closed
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
        ts_in = pd.Timestamp(pos_entry_time)
        ts_out = pd.Timestamp(times[exit_idx])
        nights = max(0, (ts_out.normalize() - ts_in.normalize()).days)
        swap_drag = nights * 0.015 * init_risk_usd

        tot_raw = accum_raw + r_rem - swap_drag
        tot_ecn = accum_ecn + e_rem - swap_drag
        balance_ecn += tot_ecn
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd > max_dd_ecn:
            max_dd_ecn = dd

        r_ecn = tot_ecn / init_risk_usd if init_risk_usd > 0 else 0.0
        trades.append(
            SwingTrade(
                symbol=spec.symbol,
                strategy=strategy,
                exit_mode=exit_mode,
                direction=pos_dir,
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots_init,
                nights=nights,
                raw_pnl=tot_raw,
                ecn_pnl=tot_ecn,
                r_ecn=r_ecn,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_pos(direction: int, entry_px: float, sl_px: float, bar_idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp
        nonlocal pos_lots_init, pos_lots_rem, pos_spread_px, pos_entry_time
        nonlocal pos_be_done, pos_partial_done, pos_max_fav, accum_raw, accum_ecn, init_risk_usd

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

        pos_tp = (entry_px + direction * 2.5 * sl_dist) if exit_mode == "X2_RR25_BE12_FRI" else np.nan
        return True

    for i in range(25, n - 1):
        t_i = times[i]
        h_i = int(hours[i])
        dow_i = int(dows[i])
        in_range = (t_i >= start_np) and (t_i <= end_np)

        # 1) Execute pending market / limit entry at bar i
        if pending_market is not None and not in_pos and in_range:
            p_dir, p_anchor = pending_market
            pending_market = None
            sl_p = compute_h1_sl(p_dir, opens[i], p_anchor, atrs[i - 1], spec)
            if sl_p is not None:
                open_pos(p_dir, opens[i], sl_p, i)

        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_pos(1, p_lim, p_sl, i)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_pos(-1, p_lim, p_sl, i)
                        pending_limit = None

        # 2) Manage open position (worst-case SL first)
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
                    exit_mode == "X3_PARTIAL50_TRAIL25"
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

                # Weekend close on Friday >= 20:00 (non-crypto only)
                fri_close = (not spec.is_crypto) and (dow_i == 4 and h_i >= 20)
                if fri_close:
                    close_trade(closes[i], i, "FRI_CLOSE")
                else:
                    atr_v = atrs[i]
                    if exit_mode == "X2_RR25_BE12_FRI":
                        be_trig, tr_trig, tr_mult = 1.2, 99.0, 2.5
                    else:
                        be_trig, tr_trig, tr_mult = 1.0, 1.5, 2.5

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
                            tr_px = pos_max_fav - tr_mult * atr_v
                            if tr_px > pos_sl:
                                pos_sl = tr_px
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
                            tr_px = pos_max_fav + tr_mult * atr_v
                            if tr_px < pos_sl:
                                pos_sl = tr_px

        # 3) Update structure trackers before checking new signals
        if np.isfinite(sw_lo8[i]) and lows[i] < sw_lo8[i]:
            last_pb_bull = i
        if np.isfinite(sw_hi8[i]) and highs[i] > sw_hi8[i]:
            last_pb_bear = i
        if np.isfinite(sw_hi20[i]) and closes[i] > sw_hi20[i]:
            last_bos_bull = i
        if np.isfinite(sw_lo20[i]) and closes[i] < sw_lo20[i]:
            last_bos_bear = i

        if not in_range or in_pos or pending_market is not None or pending_limit is not None:
            continue

        # Skip Friday >= 18:00 new entries for non-crypto
        if (not spec.is_crypto) and (dow_i == 4 and h_i >= 18):
            continue

        atr_i = atrs[i]
        h4_c = h4_close[i]
        h4_e50 = h4_ema50[i]
        h4_e200 = h4_ema200[i]
        h4_slp = h4_slope[i]
        d1_c = d1_close[i]
        d1_e50 = d1_ema50[i]
        if not (
            np.isfinite(atr_i)
            and atr_i > 0.0
            and np.isfinite(h4_c)
            and np.isfinite(h4_e50)
            and np.isfinite(h4_e200)
            and np.isfinite(d1_c)
            and np.isfinite(d1_e50)
        ):
            continue

        h4_bull = (h4_c > h4_e50) and (h4_e50 > h4_e200) and (h4_slp > 0.0)
        h4_bear = (h4_c < h4_e50) and (h4_e50 < h4_e200) and (h4_slp < 0.0)

        # S1 & S4: H1 Trend FVG Retest (S4 adds 12:00-18:00 entry window)
        if strategy in ("S1_H1_Trend_FVG_Retest", "S4_H1_NY_FVG_Swing"):
            if strategy == "S4_H1_NY_FVG_Swing" and not (12 <= h_i <= 18):
                continue
            if h4_bull and bull_fvg[i] and (i - last_pb_bull <= 4) and (bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i):
                lim_px = bull_fvg_top[i]
                anchor_lo = min(lows[max(0, i - 4) : i + 1])
                sl_p = compute_h1_sl(1, lim_px, anchor_lo, atr_i, spec)
                if sl_p is not None and sl_p < lim_px:
                    pending_limit = (1, lim_px, sl_p, i + 6)
            elif h4_bear and bear_fvg[i] and (i - last_pb_bear <= 4) and (bodies[i] >= 0.40 * atr_i or bodies[i - 1] >= 0.45 * atr_i):
                lim_px = bear_fvg_bot[i]
                anchor_hi = max(highs[max(0, i - 4) : i + 1])
                sl_p = compute_h1_sl(-1, lim_px, anchor_hi, atr_i, spec)
                if sl_p is not None and sl_p > lim_px:
                    pending_limit = (-1, lim_px, sl_p, i + 6)

        # S2: D1 + H4 Trend + H1 Liquidity Sweep Reclaim
        elif strategy == "S2_H1_Trend_Sweep_Reclaim":
            d1_bull = d1_c > d1_e50
            d1_bear = d1_c < d1_e50
            if np.isfinite(sw_lo12[i]) and np.isfinite(pdl[i]):
                ref_lo = min(sw_lo12[i], pdl[i]) if lows[i] < pdl[i] else sw_lo12[i]
                if h4_bull and d1_bull and lows[i] < ref_lo and closes[i] > ref_lo and closes[i] > opens[i] and bodies[i] >= 0.35 * atr_i and cp_bull[i] >= 0.55:
                    pending_market = (1, lows[i])
            if np.isfinite(sw_hi12[i]) and np.isfinite(pdh[i]) and pending_market is None:
                ref_hi = max(sw_hi12[i], pdh[i]) if highs[i] > pdh[i] else sw_hi12[i]
                if h4_bear and d1_bear and highs[i] > ref_hi and closes[i] < ref_hi and closes[i] < opens[i] and bodies[i] >= 0.35 * atr_i and cp_bear[i] >= 0.55:
                    pending_market = (-1, highs[i])

        # S3: H4 Trend + Recent H1 BOS + EMA20 Pullback Rejection
        elif strategy == "S3_H1_Trend_BOS_EMA20":
            e20 = ema20[i]
            if np.isfinite(e20):
                if h4_bull and (0 < i - last_bos_bull <= 12) and lows[i] <= e20 and closes[i] > e20 and closes[i] > opens[i] and cp_bull[i] >= 0.55:
                    pending_market = (1, lows[i])
                elif h4_bear and (0 < i - last_bos_bear <= 12) and highs[i] >= e20 and closes[i] < e20 and closes[i] < opens[i] and cp_bear[i] >= 0.55:
                    pending_market = (-1, highs[i])

    return trades, summarize_swing(trades, max_dd_ecn)


def summarize_swing(trades: List[SwingTrade], max_dd_override: Optional[float] = None) -> Dict[str, float]:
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
    parser = argparse.ArgumentParser(description="SMC Bot V6.2 H1 Swing Multi-Asset Research")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    specs = discover_assets(args.data_dir)
    datasets: Dict[str, pd.DataFrame] = {}
    valid_specs: Dict[str, AssetSpec] = {}
    for sym, sp in specs.items():
        df = load_h1_dataset(args.data_dir, sp)
        if df is not None and len(df) > 200:
            datasets[sym] = df
            valid_specs[sym] = sp
            print(
                f"[DATA] {sym:10s} ({sp.asset_class:6s} | usd/unit={sp.usd_per_unit:,.2f}): "
                f"{len(df):,} H1 bars | {df['time'].iloc[0]} -> {df['time'].iloc[-1]}"
            )

    if not datasets:
        print("HATA: H1/H4/D1 CSV dosyalari bulunamadi. MT5'te Kodlar -> Export_V6_Dataset calistirin.")
        return

    # Core portfolio = all non-GBPUSD assets that exist (EURUSD + XAUUSD + detected Nasdaq/BTC), fallback to all
    core_syms = [s for s in datasets if "GBPUSD" not in s.upper()]
    if not core_syms:
        core_syms = list(datasets.keys())

    # ======================================================================
    # TABLE 1: TRAIN (2020-2023) RANKING
    # ======================================================================
    train_rows = []
    train_sym_rows = []
    for strat in ARCHETYPES:
        for ex in EXITS:
            port_tr: List[SwingTrade] = []
            for sym, df in datasets.items():
                trs, m = simulate_h1_swing(df, valid_specs[sym], strat, ex, TRAIN_START, TRAIN_END)
                train_sym_rows.append({"Strategy": strat, "Exit": ex, "Symbol": sym, **m})
                if sym in core_syms:
                    port_tr.extend(trs)
            pm = summarize_swing(port_tr)
            train_rows.append({"Strategy": strat, "Exit": ex, "CoreSyms": "+".join(core_syms), **pm})

    train_port_df = pd.DataFrame(train_rows).sort_values(["ecn_pf", "ecn_net"], ascending=[False, False]).reset_index(drop=True)
    train_sym_df = pd.DataFrame(train_sym_rows)

    print("\n=== TABLE 1: TRAIN (2020-2023) CORE PORTFOLIO RANKING (7-Yil Baslangic) ===")
    print(train_port_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    # Pick top 3 strictly from TRAIN (trades >= 60 on Core Portfolio)
    eligible = train_port_df[train_port_df["trades"] >= 60]
    if eligible.empty:
        eligible = train_port_df
    top3 = [(r["Strategy"], r["Exit"]) for _, r in eligible.head(3).iterrows()]

    # ======================================================================
    # TABLE 2: BLIND OOS (2024-2026) VERIFICATION
    # ======================================================================
    oos_rows = []
    yearly_rows = []
    for strat, ex in top3:
        port_oos: List[SwingTrade] = []
        port_all: List[SwingTrade] = []
        for sym, df in datasets.items():
            trs_o, mo = simulate_h1_swing(df, valid_specs[sym], strat, ex, OOS_START, OOS_END)
            trs_t, _ = simulate_h1_swing(df, valid_specs[sym], strat, ex, TRAIN_START, TRAIN_END)
            oos_rows.append({"Strategy": strat, "Exit": ex, "Scope": sym, **mo, "GoalPass": "-"})
            if sym in core_syms:
                port_oos.extend(trs_o)
                port_all.extend(trs_t + trs_o)

        pm_o = summarize_swing(port_oos)
        prop_ok = (pm_o["ecn_net"] > 0.0) and (pm_o["ecn_pf"] >= 1.30) and (pm_o["max_dd"] < 6.0)
        oos_rows.append(
            {
                "Strategy": strat,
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
                "Strategy": strat,
                "Exit": ex,
                **{str(y): round(ymap.get(y, 0.0), 2) for y in range(2020, 2027)},
                "Total_ECN": round(sum(ymap.values()), 2),
            }
        )

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    print("\n=== TABLE 2: BLIND OOS (2024-2026) VERIFICATION (TOP 3 TRAIN) ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — CORE PORTFOLIO (2020-2026) ===")
    print(yearly_df.to_string(index=False))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 17:26 (+03:00) -->",
        "# SMC Bot V6.2 Higher-Timeframe (`H1` Swing) 7-Yillik Arastirma Raporu",
        "",
        f"- **Core Portfoy Sembolleri:** `{', '.join(core_syms)}` (ek olarak tespit edilen tum semboller ayri raporlandi)",
        "- **Maliyet Modeli:** Gercek MT5 `spread * point` + slippage + ECN komisyonu (`\\$7/lot` FX/XAU, `\\$2/lot` Index, `%0.06` Crypto) + gece tasima maliyeti (`-0.015R/gece`)",
        "- **Hedef Kriterler:** Blind OOS `Max DD < %6.0` ve `ECN PF >= 1.30`",
        "",
        "## 1. TRAIN (`2020–2023`) Core Portfoy Siralamasi",
        "",
        df_to_md(train_port_df),
        "",
        "## 2. TRAIN (`2020–2023`) Sembol Bazli Detay",
        "",
        df_to_md(train_sym_df),
        "",
        "## 3. BLIND OOS (`2024–2026`) Dogrulama (En Iyi 3 Train Adayi)",
        "",
        df_to_md(oos_df),
        "",
        "## 4. Yillik ECN Net Dagilimi (`2020–2026`, `$`)",
        "",
        df_to_md(yearly_df),
        "",
    ]
    args.report.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"\nRapor kaydedildi: {args.report}")


if __name__ == "__main__":
    main()
