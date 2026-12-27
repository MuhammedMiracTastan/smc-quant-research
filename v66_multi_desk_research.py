# Tarih / Saat: 2026-11-27 18:20 (+03:00)
"""
SMC Bot V6.6 Multi-Desk Institutional Research
  - Desk 1 (Gold):   Already proven XAUUSD (M5 L1_FRI_SWING & H1 S2_X3)
  - Desk 2 (FX):     EURUSD & GBPUSD on 7-year H4 / D1 macro (2020-2026) — friction drops from ~20% to ~2-3%
  - Desk 3 (Nasdaq): USTEC dedicated index models on H1 / H4 / M15 (2022-2026)
Strict TRAIN (< 2024-01-01) selection -> Single-shot BLIND OOS (2024-2026) verification + 3-Desk Portfolio.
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
from v62_swing_h1_research import (  # noqa: E402
    AssetSpec,
    discover_assets,
    load_h1_dataset,
    simulate_h1_swing,
)
from v63_m5_mtf_research import M5Trade, load_m5_mtf_dataset, summarize_m5  # noqa: E402
from v64_xau_ustec_forensics import XauConfig, run_xau_sim, slice_for_window  # noqa: E402
from v65_specialized_portfolio import load_m15_from_m5, sim_combined_portfolio  # noqa: E402

DEFAULT_REPORT_PATH = SCRIPT_DIR / "v66_multi_desk_report.md"


def load_h4_d1_datasets(data_dir: Path, spec: AssetSpec) -> Tuple[Optional[pd.DataFrame], Optional[pd.DataFrame]]:
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (h4_p.exists() and d1_p.exists()):
        return None, None

    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)
    for frame in (h4, d1):
        frame["time"] = pd.to_datetime(frame["time"], format="%Y.%m.%d %H:%M")
        frame.sort_values("time", inplace=True)
        frame.drop_duplicates("time", inplace=True)
        frame.reset_index(drop=True, inplace=True)

    # Strictly closed D1 features
    d1["atr14"] = compute_wilder_atr(d1["high"], d1["low"], d1["close"], 14)
    d1["ema50"] = d1["close"].ewm(span=50, adjust=False).mean()
    d1["ema200"] = d1["close"].ewm(span=200, adjust=False).mean()
    d1["hi20"] = d1["high"].rolling(20).max().shift(1)
    d1["lo20"] = d1["low"].rolling(20).min().shift(1)
    d1["hi10"] = d1["high"].rolling(10).max().shift(1)
    d1["lo10"] = d1["low"].rolling(10).min().shift(1)
    sp_d = pd.to_numeric(d1["spread"], errors="coerce").fillna(0.0)
    med_d = float(sp_d[sp_d > 0].median()) if (sp_d > 0).any() else 12.0
    d1["spread_pts"] = np.where(sp_d > 0, sp_d, med_d)

    # Strictly completed weekly high/low from D1 (known at week_end + 1 day)
    d1_tmp = d1.copy()
    d1_tmp["wk"] = d1_tmp["time"].dt.to_period("W-SUN")
    wk = (
        d1_tmp.groupby("wk")
        .agg(pwh=("high", "max"), pwl=("low", "min"), wk_last=("time", "max"))
        .reset_index(drop=True)
    )
    wk["wk_close_time"] = wk["wk_last"] + pd.Timedelta(days=1)

    d1_feat = d1[["time", "close", "ema50", "ema200", "atr14"]].copy()
    d1_feat.rename(
        columns={"close": "d1_close", "ema50": "d1_ema50", "ema200": "d1_ema200", "atr14": "d1_atr14"},
        inplace=True,
    )
    d1_feat["d1_close_time"] = d1_feat["time"] + pd.Timedelta(days=1)
    d1_feat = d1_feat.drop(columns=["time"]).dropna()

    # H4 features + causal D1 & W1 alignment
    h4["atr14"] = compute_wilder_atr(h4["high"], h4["low"], h4["close"], 14)
    h4["ema50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["ema200"] = h4["close"].ewm(span=200, adjust=False).mean()
    h4["body"] = (h4["close"] - h4["open"]).abs()
    rng4 = (h4["high"] - h4["low"]).replace(0.0, np.nan)
    h4["cp_bull"] = ((h4["close"] - h4["low"]) / rng4).fillna(0.5)
    h4["cp_bear"] = ((h4["high"] - h4["close"]) / rng4).fillna(0.5)
    h4["sw_lo6"] = h4["low"].rolling(6).min().shift(1)
    h4["sw_hi6"] = h4["high"].rolling(6).max().shift(1)
    h4["hi20"] = h4["high"].rolling(20).max().shift(1)
    h4["lo20"] = h4["low"].rolling(20).min().shift(1)

    h2 = h4["high"].shift(2)
    l2 = h4["low"].shift(2)
    c1 = h4["close"].shift(1)
    o1 = h4["open"].shift(1)
    fvg_min = 0.25 * h4["atr14"]
    h4["bull_fvg"] = (h4["low"] > h2) & ((h4["low"] - h2) >= fvg_min) & (c1 > o1)
    h4["bull_fvg_top"] = h4["low"]
    h4["bear_fvg"] = (h4["high"] < l2) & ((l2 - h4["high"]) >= fvg_min) & (c1 < o1)
    h4["bear_fvg_bot"] = h4["high"]

    sp_h = pd.to_numeric(h4["spread"], errors="coerce").fillna(0.0)
    med_h = float(sp_h[sp_h > 0].median()) if (sp_h > 0).any() else 12.0
    h4["spread_pts"] = np.where(sp_h > 0, sp_h, med_h)

    h4 = pd.merge_asof(h4, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")
    h4 = pd.merge_asof(h4, wk[["wk_close_time", "pwh", "pwl"]], left_on="time", right_on="wk_close_time", direction="backward")

    return h4.reset_index(drop=True), d1.reset_index(drop=True)


def compute_macro_friction(h4_map: Dict[str, pd.DataFrame], d1_map: Dict[str, pd.DataFrame], specs: Dict[str, AssetSpec]) -> pd.DataFrame:
    rows = []
    for sym in ("EURUSD", "GBPUSD"):
        if sym not in h4_map:
            continue
        sp = specs[sym]
        for tf_name, df in [("H4", h4_map[sym]), ("D1", d1_map[sym])]:
            med_atr = float(df["atr14"].dropna().median())
            med_sp = float(df["spread_pts"].median())
            med_sp_px = med_sp * sp.point
            typ_sl = 1.5 * med_atr
            risk_usd = 50.0
            lots = max(0.01, round(risk_usd / (typ_sl * sp.usd_per_unit), 2))
            sp_c = med_sp_px * sp.usd_per_unit * lots
            slp_c = 2.0 * sp.slippage_price * sp.usd_per_unit * lots
            comm_c = sp.comm_per_lot * lots
            tot = sp_c + slp_c + comm_c
            rows.append(
                {
                    "Symbol": sym,
                    "TF": tf_name,
                    "Med_ATR_Pips": med_atr / 0.0001,
                    "Typical_SL_Pips": typ_sl / 0.0001,
                    "Lots(@$50)": lots,
                    "Total_Cost_$": tot,
                    "Friction_%_of_1R": tot / risk_usd * 100.0,
                }
            )
    return pd.DataFrame(rows)


# ==============================================================================
# DESK 2: FX MACRO (H4 / D1)
# ==============================================================================
def run_fx_macro_sim(
    h4_df: pd.DataFrame,
    d1_df: pd.DataFrame,
    spec: AssetSpec,
    strat: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.005,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    is_d1 = strat == "FX_M1_D1_DONCHIAN_TREND"
    df = slice_for_window(d1_df if is_d1 else h4_df, start_ts, end_ts)
    n = len(df)
    if n < 60:
        return [], summarize_m5([])

    times = df["time"].tolist()
    opens = df["open"].astype(float).tolist()
    highs = df["high"].astype(float).tolist()
    lows = df["low"].astype(float).tolist()
    closes = df["close"].astype(float).tolist()
    atrs = df["atr14"].astype(float).tolist()
    ema50 = df["ema50"].astype(float).tolist()
    ema200 = df["ema200"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    if is_d1:
        hi20 = df["hi20"].astype(float).tolist()
        lo20 = df["lo20"].astype(float).tolist()
        hi10 = df["hi10"].astype(float).tolist()
        lo10 = df["lo10"].astype(float).tolist()
    else:
        bodies = df["body"].astype(float).tolist()
        cp_b = df["cp_bull"].astype(float).tolist()
        cp_s = df["cp_bear"].astype(float).tolist()
        sw_lo6 = df["sw_lo6"].astype(float).tolist()
        sw_hi6 = df["sw_hi6"].astype(float).tolist()
        bull_fvg = df["bull_fvg"].astype(bool).tolist()
        bear_fvg = df["bear_fvg"].astype(bool).tolist()
        bf_top = df["bull_fvg_top"].astype(float).tolist()
        sf_bot = df["bear_fvg_bot"].astype(float).tolist()
        d1_c = df["d1_close"].astype(float).tolist()
        d1_e50 = df["d1_ema50"].astype(float).tolist()
        pwh = df["pwh"].astype(float).tolist()
        pwl = df["pwl"].astype(float).tolist()

    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0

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
    init_risk = 0.0

    pending_mkt: Optional[Tuple[int, float]] = None  # (dir, sl_dist)
    pending_lim: Optional[Tuple[int, float, float, int]] = None  # (dir, lim, sl_px, exp)
    last_pb_bull = -999
    last_pb_bear = -999
    trades: List[M5Trade] = []

    def close_tr(exit_px: float, idx: int, reason: str, lim_ex: bool = False) -> None:
        nonlocal in_pos, bal, peak, max_dd
        ts_in, ts_out = pos_entry_time, times[idx]
        nights = max(0, (ts_out.normalize() - ts_in.normalize()).days)
        swap = nights * 0.015 * init_risk
        ex_slp = 0.0 if lim_ex else spec.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * pos_lots
        raw_p = gross - (pos_sp_px + spec.slippage_price + ex_slp) * spec.usd_per_unit * pos_lots - swap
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
                exit_mode="FX_MACRO",
                direction=pos_dir,
                session="MACRO",
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots,
                raw_pnl=raw_p,
                ecn_pnl=ecn_p,
                r_ecn=ecn_p / init_risk if init_risk > 0 else 0.0,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * spec.point
        if sp_px > 0.20 * atr_v:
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
        has_fixed_tp = strat in ("FX_M2_H4_WEEKLY_SWEEP_RR20", "FX_M3a_H4_TREND_PB_RR20", "FX_M4_H4_FVG_RETEST_RR20")
        pos_tp = (entry_px + direction * 2.0 * sl_dist) if has_fixed_tp else np.nan
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk = sl_dist * spec.usd_per_unit * lots
        return True

    for i in range(40, n - 1):
        t_i = times[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if pending_mkt is not None and not in_pos and in_range:
            p_dir, p_sl_dist = pending_mkt
            pending_mkt = None
            sl_p = (opens[i] - p_sl_dist) if p_dir == 1 else (opens[i] + p_sl_dist)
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
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots - (
                pos_sp_px * spec.usd_per_unit + spec.comm_per_lot
            ) * pos_lots
            dd_i = (peak - (bal + float_w)) / peak * 100.0 if peak > 0 else 0.0
            if dd_i > max_dd:
                max_dd = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = np.isfinite(pos_tp) and ((highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp))
            if hit_sl:
                close_tr(pos_sl, i, "TRAIL" if pos_be_done else "SL")
            elif hit_tp:
                close_tr(pos_tp, i, "TP20", lim_ex=True)
            else:
                if is_d1:
                    if (pos_dir == 1 and np.isfinite(lo10[i]) and closes[i] < lo10[i]) or (
                        pos_dir == -1 and np.isfinite(hi10[i]) and closes[i] > hi10[i]
                    ):
                        close_tr(closes[i], i, "DONCH10_EXIT")
                if in_pos:
                    init_d = abs(pos_entry - pos_init_sl)
                    atr_v = atrs[i]
                    use_trail = strat in ("FX_M1_D1_DONCHIAN_TREND", "FX_M3b_H4_TREND_PB_TRAIL")
                    if pos_dir == 1:
                        pos_max_fav = max(pos_max_fav, highs[i])
                        fav_r = (pos_max_fav - pos_entry) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = max(pos_sl, pos_entry + 5.0 * spec.point)
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = max(pos_sl, pos_max_fav - 2.5 * atr_v)
                    else:
                        pos_max_fav = min(pos_max_fav, lows[i])
                        fav_r = (pos_entry - pos_max_fav) / init_d if init_d > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            pos_sl = min(pos_sl, pos_entry - 5.0 * spec.point)
                            pos_be_done = True
                        if use_trail and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = min(pos_sl, pos_max_fav + 2.5 * atr_v)

        if not is_d1:
            if np.isfinite(sw_lo6[i]) and lows[i] < sw_lo6[i]:
                last_pb_bull = i
            if np.isfinite(sw_hi6[i]) and highs[i] > sw_hi6[i]:
                last_pb_bear = i

        if not in_range or in_pos or pending_mkt is not None or pending_lim is not None:
            continue

        atr_i = atrs[i]
        if not np.isfinite(atr_i) or atr_i <= 0.0:
            continue

        if is_d1:
            if np.isfinite(hi20[i]) and np.isfinite(ema50[i]):
                if closes[i] > hi20[i] and closes[i] > ema50[i]:
                    pending_mkt = (1, 2.0 * atr_i)
                elif closes[i] < lo20[i] and closes[i] < ema50[i]:
                    pending_mkt = (-1, 2.0 * atr_i)
        else:
            if not (np.isfinite(d1_c[i]) and np.isfinite(d1_e50[i]) and np.isfinite(ema200[i]) and np.isfinite(pwl[i])):
                continue

            if strat == "FX_M2_H4_WEEKLY_SWEEP_RR20":
                if bodies[i] >= 0.35 * atr_i:
                    if lows[i] < pwl[i] and closes[i] > pwl[i] and closes[i] > opens[i] and cp_b[i] >= 0.55:
                        dist = max(0.8 * atr_i, min(3.5 * atr_i, closes[i] - (lows[i] - 0.2 * atr_i)))
                        pending_mkt = (1, dist)
                    elif highs[i] > pwh[i] and closes[i] < pwh[i] and closes[i] < opens[i] and cp_s[i] >= 0.55:
                        dist = max(0.8 * atr_i, min(3.5 * atr_i, (highs[i] + 0.2 * atr_i) - closes[i]))
                        pending_mkt = (-1, dist)

            elif strat in ("FX_M3a_H4_TREND_PB_RR20", "FX_M3b_H4_TREND_PB_TRAIL"):
                e50 = ema50[i]
                if d1_c[i] > d1_e50[i] and e50 > ema200[i] and lows[i] <= e50 and closes[i] > e50 and closes[i] > opens[i] and cp_b[i] >= 0.55:
                    anch = min(lows[i], lows[i - 1]) - 0.2 * atr_i
                    dist = closes[i] - anch
                    if 0.8 * atr_i <= dist <= 3.5 * atr_i:
                        pending_mkt = (1, dist)
                elif d1_c[i] < d1_e50[i] and e50 < ema200[i] and highs[i] >= e50 and closes[i] < e50 and closes[i] < opens[i] and cp_s[i] >= 0.55:
                    anch = max(highs[i], highs[i - 1]) + 0.2 * atr_i
                    dist = anch - closes[i]
                    if 0.8 * atr_i <= dist <= 3.5 * atr_i:
                        pending_mkt = (-1, dist)

            elif strat == "FX_M4_H4_FVG_RETEST_RR20":
                if d1_c[i] > d1_e50[i] and bull_fvg[i] and (i - last_pb_bull <= 4) and bodies[i] >= 0.40 * atr_i:
                    lim = bf_top[i]
                    anch = min(lows[max(0, i - 4) : i + 1]) - 0.2 * atr_i
                    dist = lim - anch
                    if 0.8 * atr_i <= dist <= 3.5 * atr_i:
                        pending_lim = (1, lim, anch, i + 6)
                elif d1_c[i] < d1_e50[i] and bear_fvg[i] and (i - last_pb_bear <= 4) and bodies[i] >= 0.40 * atr_i:
                    lim = sf_bot[i]
                    anch = max(highs[max(0, i - 4) : i + 1]) + 0.2 * atr_i
                    dist = anch - lim
                    if 0.8 * atr_i <= dist <= 3.5 * atr_i:
                        pending_lim = (-1, lim, anch, i + 6)

    return trades, summarize_m5(trades, max_dd)


# ==============================================================================
# DESK 3: NASDAQ (USTEC Dedicated Index Models on H1 / H4 / M15)
# ==============================================================================
def run_nq_desk_sim(
    h1_df: pd.DataFrame,
    h4_df: pd.DataFrame,
    m15_df: pd.DataFrame,
    spec: AssetSpec,
    strat: str,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.005,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    nq = replace(spec, slippage_price=0.5)
    is_h1 = strat == "NQ_S1_H1_NY_DIP_D1_ADAPT"
    is_h4 = strat == "NQ_S3_H4_DONCHIAN_MACRO"
    is_m15 = not (is_h1 or is_h4)

    if is_h1:
        df = slice_for_window(h1_df, start_ts, end_ts)
    elif is_h4:
        df = slice_for_window(h4_df, start_ts, end_ts)
    else:
        df = slice_for_window(m15_df, start_ts, end_ts)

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
    cp_b = df["cp_bull"].astype(float).tolist()
    cp_s = df["cp_bear"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()
    d1_c = df["d1_close"].astype(float).tolist()
    d1_e50 = df["d1_ema50"].astype(float).tolist()
    d1_e200 = df["d1_ema200"].astype(float).tolist() if "d1_ema200" in df.columns else d1_e50

    if is_h1:
        sw_lo8 = df["sw_lo8"].astype(float).tolist()
        sw_hi8 = df["sw_hi8"].astype(float).tolist()
    elif is_h4:
        hi20 = df["hi20"].astype(float).tolist()
        lo20 = df["lo20"].astype(float).tolist()
    else:
        hours = df["hour"].astype(int).tolist()
        mins = df["minute"].astype(int).tolist()
        dows = df["dow"].astype(int).tolist()
        dates = df["date_ord"].astype(int).tolist()

    if is_h1:
        hours = df["hour"].astype(int).tolist()

    bal = INITIAL_BALANCE
    peak = INITIAL_BALANCE
    max_dd = 0.0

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
    init_risk = 0.0

    pending_mkt: Optional[Tuple[int, float]] = None  # (dir, sl_dist)
    cur_date = -1
    orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
    day_trades = 0
    trades: List[M5Trade] = []

    def close_tr(exit_px: float, idx: int, reason: str, lim_ex: bool = False) -> None:
        nonlocal in_pos, bal, peak, max_dd
        ts_in, ts_out = pos_entry_time, times[idx]
        swap = 0.0 if is_m15 else max(0, (ts_out.normalize() - ts_in.normalize()).days) * 0.015 * init_risk
        ex_slp = 0.0 if lim_ex else nq.slippage_price
        gross = pos_dir * (exit_px - pos_entry) * nq.usd_per_unit * pos_lots
        raw_p = gross - (pos_sp_px + nq.slippage_price + ex_slp) * nq.usd_per_unit * pos_lots - swap
        ecn_p = raw_p - nq.comm_per_lot * pos_lots
        bal += ecn_p
        if bal > peak:
            peak = bal
        dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        trades.append(
            M5Trade(
                symbol=nq.symbol,
                model=strat,
                exit_mode="NQ_DESK",
                direction=pos_dir,
                session="NY_DESK",
                entry_time=ts_in,
                exit_time=ts_out,
                entry_price=pos_entry,
                exit_price=exit_px,
                lots_init=pos_lots,
                raw_pnl=raw_p,
                ecn_pnl=ecn_p,
                r_ecn=ecn_p / init_risk if init_risk > 0 else 0.0,
                reason=reason,
                year=ts_in.year,
            )
        )
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int) -> bool:
        nonlocal in_pos, pos_dir, pos_entry, pos_sl, pos_init_sl, pos_tp, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk, day_trades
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
        if is_h4:
            pos_tp = np.nan
        elif is_h1:
            pos_tp = entry_px + direction * 2.5 * sl_dist
        else:
            pos_tp = entry_px + direction * 2.0 * sl_dist
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk = sl_dist * nq.usd_per_unit * lots
        day_trades += 1
        return True

    for i in range(30, n - 1):
        t_i = times[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if is_m15:
            d_i, h_i, m_i, dow_i = dates[i], hours[i], mins[i], dows[i]
            if d_i != cur_date:
                cur_date = d_i
                orb_hi, orb_lo, orb_ready = -1.0, 1e18, False
                day_trades = 0
                pending_mkt = None

        if pending_mkt is not None and not in_pos and in_range:
            p_dir, p_sl_dist = pending_mkt
            pending_mkt = None
            sl_p = (opens[i] - p_sl_dist) if p_dir == 1 else (opens[i] + p_sl_dist)
            open_tr(p_dir, opens[i], sl_p, i)

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * nq.usd_per_unit * pos_lots - (
                pos_sp_px * nq.usd_per_unit + nq.comm_per_lot
            ) * pos_lots
            dd_i = (peak - (bal + float_w)) / peak * 100.0 if peak > 0 else 0.0
            if dd_i > max_dd:
                max_dd = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            hit_tp = np.isfinite(pos_tp) and ((highs[i] >= pos_tp) if pos_dir == 1 else (lows[i] <= pos_tp))
            if hit_sl:
                close_tr(pos_sl, i, "TRAIL" if pos_be_done else "SL")
            elif hit_tp:
                close_tr(pos_tp, i, "TP", lim_ex=True)
            else:
                if is_m15:
                    eod_hit = (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30))) or (
                        h_i > 21 or (h_i == 21 and m_i >= 45)
                    )
                    if eod_hit:
                        close_tr(closes[i], i, "EOD")
                if in_pos:
                    init_d = abs(pos_entry - pos_init_sl)
                    atr_v = atrs[i]
                    if pos_dir == 1:
                        pos_max_fav = max(pos_max_fav, highs[i])
                        fav_r = (pos_max_fav - pos_entry) / init_d if init_d > 0 else 0.0
                        if (is_h1 or is_h4) and not pos_be_done and fav_r >= 1.0:
                            pos_sl = max(pos_sl, pos_entry + 5.0 * nq.point)
                            pos_be_done = True
                        if is_h4 and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = max(pos_sl, pos_max_fav - 2.5 * atr_v)
                    else:
                        pos_max_fav = min(pos_max_fav, lows[i])
                        fav_r = (pos_entry - pos_max_fav) / init_d if init_d > 0 else 0.0
                        if (is_h1 or is_h4) and not pos_be_done and fav_r >= 1.0:
                            pos_sl = min(pos_sl, pos_entry - 5.0 * nq.point)
                            pos_be_done = True
                        if is_h4 and fav_r >= 1.5 and np.isfinite(atr_v):
                            pos_sl = min(pos_sl, pos_max_fav + 2.5 * atr_v)

        if is_m15:
            if strat == "NQ_S2_M15_ORB15_BRK_RR20":
                if h_i == 16 and m_i == 30:
                    orb_hi, orb_lo, orb_ready = highs[i], lows[i], True
            else:
                if h_i == 16 and m_i >= 30:
                    orb_hi = highs[i] if (orb_hi < 0 or highs[i] > orb_hi) else orb_hi
                    orb_lo = lows[i] if lows[i] < orb_lo else orb_lo
                elif h_i >= 17 and orb_hi > 0:
                    orb_ready = True

        if not in_range or in_pos or pending_mkt is not None:
            continue

        atr_i = atrs[i]
        if not (np.isfinite(atr_i) and atr_i > 0.0 and np.isfinite(d1_c[i]) and np.isfinite(d1_e50[i])):
            continue

        if is_h1:
            if not (15 <= hours[i] <= 20) or not (np.isfinite(sw_lo8[i]) and np.isfinite(d1_e200[i])):
                continue
            if bodies[i] >= 0.30 * atr_i:
                if d1_c[i] > d1_e50[i] and lows[i] < sw_lo8[i] and closes[i] > sw_lo8[i] and closes[i] > opens[i] and cp_b[i] >= 0.55:
                    dist = max(atr_i, 25.0, min(3.5 * atr_i, closes[i] - (lows[i] - 0.2 * atr_i)))
                    pending_mkt = (1, dist)
                elif d1_c[i] < d1_e200[i] and highs[i] > sw_hi8[i] and closes[i] < sw_hi8[i] and closes[i] < opens[i] and cp_s[i] >= 0.55:
                    dist = max(atr_i, 25.0, min(3.5 * atr_i, (highs[i] + 0.2 * atr_i) - closes[i]))
                    pending_mkt = (-1, dist)

        elif is_h4:
            if np.isfinite(hi20[i]):
                if d1_c[i] > d1_e50[i] and closes[i] > hi20[i]:
                    pending_mkt = (1, max(2.0 * atr_i, 40.0))
                elif d1_c[i] < d1_e50[i] and closes[i] < lo20[i]:
                    pending_mkt = (-1, max(2.0 * atr_i, 40.0))

        elif is_m15 and orb_ready and day_trades < 1:
            if strat == "NQ_S2_M15_ORB15_BRK_RR20":
                in_win = (h_i == 16 and m_i >= 45) or (17 <= h_i < 18) or (h_i == 18 and m_i <= 30)
                if in_win and bodies[i] >= 0.35 * atr_i:
                    if d1_c[i] > d1_e50[i] and closes[i] > orb_hi and opens[i] <= orb_hi and cp_b[i] >= 0.55:
                        dist = max(atr_i, 20.0, min(3.0 * atr_i, closes[i] - orb_lo))
                        pending_mkt = (1, dist)
                    elif d1_c[i] < d1_e50[i] and closes[i] < orb_lo and opens[i] >= orb_lo and cp_s[i] >= 0.55:
                        dist = max(atr_i, 20.0, min(3.0 * atr_i, orb_hi - closes[i]))
                        pending_mkt = (-1, dist)
            else:  # NQ_S4_M15_ORB30_STOPHUNT_RR20
                in_win = 17 <= h_i < 19
                if in_win and bodies[i] >= 0.35 * atr_i:
                    if d1_c[i] > d1_e50[i] and lows[i] < orb_lo and closes[i] > orb_lo and closes[i] > opens[i] and cp_b[i] >= 0.60:
                        dist = max(atr_i, 20.0, min(3.0 * atr_i, closes[i] - (lows[i] - 0.2 * atr_i)))
                        pending_mkt = (1, dist)
                    elif d1_c[i] < d1_e50[i] and highs[i] > orb_hi and closes[i] < orb_hi and closes[i] < opens[i] and cp_s[i] >= 0.60:
                        dist = max(atr_i, 20.0, min(3.0 * atr_i, (highs[i] + 0.2 * atr_i) - closes[i]))
                        pending_mkt = (-1, dist)

    return trades, summarize_m5(trades, max_dd)


def main() -> None:
    parser = argparse.ArgumentParser(description="SMC Bot V6.6 Multi-Desk Research")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()

    specs = discover_assets(args.data_dir)
    h4_map: Dict[str, pd.DataFrame] = {}
    d1_map: Dict[str, pd.DataFrame] = {}
    for sym, sp in specs.items():
        h4, d1 = load_h4_d1_datasets(args.data_dir, sp)
        if h4 is not None and d1 is not None:
            h4_map[sym] = h4
            d1_map[sym] = d1
            print(f"[MACRO DATA] {sym:8s}: {len(h4):,} H4 | {len(d1):,} D1 ({d1['time'].iloc[0]} -> {d1['time'].iloc[-1]})")

    fric_df = compute_macro_friction(h4_map, d1_map, specs)
    print("\n=== FX H4 / D1 FRICTION CHECK ($50 RISK = 0.50%) ===")
    print(fric_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))

    train_end = OOS_START - pd.Timedelta(minutes=1)
    train_rows = []
    desk_winners: Dict[str, Tuple[str, float]] = {}

    # 1) Desk 2: Major FX (EURUSD, GBPUSD) on 7-year H4 / D1
    fx_models = [
        "FX_M1_D1_DONCHIAN_TREND",
        "FX_M2_H4_WEEKLY_SWEEP_RR20",
        "FX_M3a_H4_TREND_PB_RR20",
        "FX_M3b_H4_TREND_PB_TRAIL",
        "FX_M4_H4_FVG_RETEST_RR20",
    ]
    for sym in ("EURUSD", "GBPUSD"):
        if sym not in h4_map:
            continue
        best_s, best_pf = "", -1.0
        for s in fx_models:
            _, m = run_fx_macro_sim(h4_map[sym], d1_map[sym], specs[sym], s, TRAIN_START, train_end, 0.005)
            train_rows.append({"Desk": "DESK2_FX", "Symbol": sym, "Strategy": s, **m})
            if m["trades"] >= 20 and m["ecn_pf"] > best_pf:
                best_pf, best_s = m["ecn_pf"], s
        desk_winners[sym] = (best_s, best_pf)

    # 2) Desk 3: Nasdaq (USTEC) on H1 / H4 / M15
    ustec_h1 = load_h1_dataset(args.data_dir, specs["USTEC"]) if "USTEC" in specs else None
    ustec_m15 = load_m15_from_m5(args.data_dir, specs["USTEC"]) if "USTEC" in specs else None
    if ustec_h1 is not None and ustec_m15 is not None and "USTEC" in h4_map:
        # Merge D1 ema200 into h4_map & ustec_h1/m15 cleanly
        d1_u = d1_map["USTEC"][["time", "close", "ema50", "ema200"]].copy()
        d1_u["d1_close_time"] = d1_u["time"] + pd.Timedelta(days=1)
        d1_u.rename(columns={"close": "d1_close", "ema50": "d1_ema50", "ema200": "d1_ema200"}, inplace=True)
        d1_u = d1_u.drop(columns=["time"]).dropna()
        ustec_h1 = pd.merge_asof(ustec_h1.drop(columns=["d1_close", "d1_ema50"]), d1_u, left_on="time", right_on="d1_close_time", direction="backward")
        ustec_h1["sw_lo8"] = ustec_h1["low"].rolling(8).min().shift(1)
        ustec_h1["sw_hi8"] = ustec_h1["high"].rolling(8).max().shift(1)
        ustec_h1["body"] = (ustec_h1["close"] - ustec_h1["open"]).abs()
        r1 = (ustec_h1["high"] - ustec_h1["low"]).replace(0.0, np.nan)
        ustec_h1["cp_bull"] = ((ustec_h1["close"] - ustec_h1["low"]) / r1).fillna(0.5)
        ustec_h1["cp_bear"] = ((ustec_h1["high"] - ustec_h1["close"]) / r1).fillna(0.5)

        nq_models = [
            "NQ_S1_H1_NY_DIP_D1_ADAPT",
            "NQ_S2_M15_ORB15_BRK_RR20",
            "NQ_S3_H4_DONCHIAN_MACRO",
            "NQ_S4_M15_ORB30_STOPHUNT_RR20",
        ]
        best_ns, best_npf = "", -1.0
        for s in nq_models:
            _, m = run_nq_desk_sim(ustec_h1, h4_map["USTEC"], ustec_m15, specs["USTEC"], s, TRAIN_START, train_end, 0.005)
            train_rows.append({"Desk": "DESK3_NQ", "Symbol": "USTEC", "Strategy": s, **m})
            if m["trades"] >= 30 and m["ecn_pf"] > best_npf:
                best_npf, best_ns = m["ecn_pf"], s
        desk_winners["USTEC"] = (best_ns, best_npf)

    train_df = pd.DataFrame(train_rows)
    print("\n=== TABLE 1: TRAIN (2020-2023) DESK 2 (FX MACRO) & DESK 3 (USTEC) ===")
    print(train_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\nTrain-Selected #1 Per Asset:", desk_winners)

    # ======================================================================
    # SINGLE-SHOT BLIND OOS (2024-2026) + 3-DESK PORTFOLIO
    # ======================================================================
    oos_rows = []
    yearly_rows = []
    passing_desks: Dict[str, str] = {}

    def eval_asset(sym: str, strat: str, ts0: pd.Timestamp, ts1: pd.Timestamp, risk: float) -> Tuple[List[M5Trade], Dict[str, float]]:
        if sym in ("EURUSD", "GBPUSD"):
            return run_fx_macro_sim(h4_map[sym], d1_map[sym], specs[sym], strat, ts0, ts1, risk)
        return run_nq_desk_sim(ustec_h1, h4_map["USTEC"], ustec_m15, specs["USTEC"], strat, ts0, ts1, risk)

    for sym, (w_s, w_pf) in desk_winners.items():
        if not w_s:
            continue
        tr_t, mt = eval_asset(sym, w_s, TRAIN_START, train_end, 0.005)
        tr_o, mo = eval_asset(sym, w_s, OOS_START, OOS_END, 0.005)
        ok_tr = w_pf > 1.05
        tag = "PASS_TRAIN" if ok_tr else "FAIL_TRAIN"
        oos_rows.append({"Desk": sym, "Model": w_s, "Period": "TRAIN", "Status": tag, **mt})
        oos_rows.append({"Desk": sym, "Model": w_s, "Period": "BLIND_OOS", "Status": tag, **mo})
        ym = {}
        for tr in tr_t + tr_o:
            ym[tr.year] = ym.get(tr.year, 0.0) + tr.ecn_pnl
        yearly_rows.append({"Desk": sym, "Model": w_s, **{str(y): round(ym.get(y, 0.0), 2) for y in range(2020, 2027)}, "Total_ECN": round(sum(ym.values()), 2)})
        if ok_tr:
            passing_desks[sym] = w_s

    # Add Desk 1 (XAUUSD) proven variants for 3-Desk Portfolio test
    xau_m5 = load_m5_mtf_dataset(args.data_dir, specs["XAUUSD"])
    xau_h1 = load_h1_dataset(args.data_dir, specs["XAUUSD"])

    # Convert SwingTrade -> M5Trade helper
    def xau_h1_eval(ts0: pd.Timestamp, ts1: pd.Timestamp, risk: float) -> Tuple[List[M5Trade], Dict[str, float]]:
        trs, m = simulate_h1_swing(xau_h1, specs["XAUUSD"], "S2_H1_Trend_Sweep_Reclaim", "X3_PARTIAL50_TRAIL25", ts0, ts1, risk)
        conv = [
            M5Trade(
                symbol=t.symbol, model=t.strategy, exit_mode=t.exit_mode, direction=t.direction, session="H1",
                entry_time=t.entry_time, exit_time=t.exit_time, entry_price=t.entry_price, exit_price=t.exit_price,
                lots_init=t.lots_init, raw_pnl=t.raw_pnl, ecn_pnl=t.ecn_pnl, r_ecn=t.r_ecn, reason=t.reason, year=t.year,
            )
            for t in trs
        ]
        return conv, m

    xau_tr_h1, xau_mh1_t = xau_h1_eval(TRAIN_START, train_end, 0.005)
    xau_oo_h1, xau_mh1_o = xau_h1_eval(OOS_START, OOS_END, 0.005)
    oos_rows.append({"Desk": "XAUUSD_H1", "Model": "S2_H1_Trend_Sweep_X3", "Period": "TRAIN", "Status": "DESK1_GOLD", **xau_mh1_t})
    oos_rows.append({"Desk": "XAUUSD_H1", "Model": "S2_H1_Trend_Sweep_X3", "Period": "BLIND_OOS", "Status": "DESK1_GOLD", **xau_mh1_o})

    xau_tr_m5, xau_mm5_t = run_xau_sim(xau_m5, specs["XAUUSD"], XauConfig(name="XAU_M5_L1_FRI", sessions="LDN_NY", daily_eod=False, risk_pct=0.005), TRAIN_START, train_end)
    xau_oo_m5, xau_mm5_o = run_xau_sim(xau_m5, specs["XAUUSD"], XauConfig(name="XAU_M5_L1_FRI", sessions="LDN_NY", daily_eod=False, risk_pct=0.005), OOS_START, OOS_END)
    oos_rows.append({"Desk": "XAUUSD_M5", "Model": "L1_M5_CHoCH_FVG_FRI", "Period": "TRAIN", "Status": "DESK1_GOLD", **xau_mm5_t})
    oos_rows.append({"Desk": "XAUUSD_M5", "Model": "L1_M5_CHoCH_FVG_FRI", "Period": "BLIND_OOS", "Status": "DESK1_GOLD", **xau_mm5_o})

    # Combined Portfolio (XAU_M5 + any Train-passing Desk 2 / Desk 3 at 0.35% risk/desk)
    for xau_label, xau_fn in [("GOLD_M5", lambda a, b: run_xau_sim(xau_m5, specs["XAUUSD"], XauConfig(name="XAU_M5", sessions="LDN_NY", daily_eod=False, risk_pct=0.0035), a, b)[0]),
                              ("GOLD_H1", lambda a, b: xau_h1_eval(a, b, 0.0035)[0])]:
        pt_t = list(xau_fn(TRAIN_START, train_end))
        pt_o = list(xau_fn(OOS_START, OOS_END))
        names = [xau_label]
        for sym, w_s in passing_desks.items():
            names.append(sym)
            pt_t.extend(eval_asset(sym, w_s, TRAIN_START, train_end, 0.0035)[0])
            pt_o.extend(eval_asset(sym, w_s, OOS_START, OOS_END, 0.0035)[0])
        pm_t = sim_combined_portfolio(pt_t)
        pm_o = sim_combined_portfolio(pt_o)
        prop_ok = (pm_o["ecn_pf"] >= 1.30) and (pm_o["max_dd"] < 6.0) and (pm_o["ecn_net"] > 0)
        oos_rows.append({"Desk": "+".join(names), "Model": "PORTFOLIO_0.35%", "Period": "TRAIN", "Status": "PASS" if pm_t["ecn_pf"] > 1.0 else "FAIL", **pm_t})
        oos_rows.append({"Desk": "+".join(names), "Model": "PORTFOLIO_0.35%", "Period": "BLIND_OOS", "Status": "PASS" if prop_ok else "FAIL", **pm_o})

    oos_df = pd.DataFrame(oos_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    print("\n=== TABLE 2: TRAIN vs BLIND OOS (2024-2026) — MULTI-DESK VERIFICATION ===")
    print(oos_df.to_string(index=False, float_format=lambda x: f"{x:,.2f}"))
    print("\n=== YEARLY ECN NET PnL ($) — DESK 2 & DESK 3 WINNERS ===")
    print(yearly_df.to_string(index=False))

    report_lines = [
        "<!-- Tarih / Saat: 2026-11-27 18:20 (+03:00) -->",
        "# SMC Bot V6.6 Coklu Strateji Masasi (Multi-Desk) Arastirma Raporu",
        "",
        "## 1. Major FX `H4 / D1` Surtunme Dususu (`$50` = `%0.50` Risk)",
        "",
        df_to_md(fric_df),
        "",
        "## 2. TRAIN (`2020–2023`) Desk 2 (FX Makro) & Desk 3 (USTEC)",
        "",
        df_to_md(train_df),
        "",
        "## 3. TRAIN vs BLIND OOS (`2024–2026`) & Birlesik Prop Portfoyu",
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
