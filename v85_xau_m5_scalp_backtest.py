# Tarih / Saat: 2026-12-10 17:31 (+03:00)
"""
V8.5 XAUUSD M5 Scalp Full Backtest (SMC_XAU_M5_Scalp_V1 Modes + M5 Tiered T1-T4 Test)
Zero lookahead, zero paid APIs, $7/lot ECN + historical spread + broker slippage.

Part A: Exact SMC_XAU_M5_Scalp_V1.pine (L1_M5_CHoCH_FVG_FRI) parameter matrix
        (Daily EOD vs Friday EOD, FVG Edge vs CE50, LDN+NY vs NY/LDN, D1 Align, 0.5% vs 1.0% risk).
Part B: M5 Tiered Extension (T1 OB, T2 Base, T3 Smart Limit + PD50, T4 Flat + PD50, Combos)
        running on the M5 BE +1R + 2.0x ATR Trail engine.
"""

from __future__ import annotations

import sys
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
    OOS_END,
    OOS_START,
    TRAIN_END,
    TRAIN_START,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v63_m5_mtf_research import M5Trade, load_m5_mtf_dataset, summarize_m5  # noqa: E402
from v64_xau_ustec_forensics import XauConfig, run_xau_sim, slice_for_window  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v85_xau_m5_scalp_report.md"


def run_xau_m5_tiered(
    df_full: pd.DataFrame,
    spec: AssetSpec,
    tier_mode: str,   # T1_OB | T2_BASE | T3_SMART | T4_FLAT | T2_T3 | T2_T4 | ALL_T1_T4
    daily_eod: bool,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
    risk_pct: float = 0.005,
) -> Tuple[List[M5Trade], Dict[str, float]]:
    """Exact run_xau_sim engine extended with causal OB (T1), No-FVG Smart Limit (T3), and 4H Flat Range (T4)."""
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
    sw_hi6 = df["sw_hi6"].astype(float).tolist()
    sw_lo6 = df["sw_lo6"].astype(float).tolist()
    bull_fvg = df["bull_fvg"].astype(bool).tolist()
    bear_fvg = df["bear_fvg"].astype(bool).tolist()
    bf_top = df["bull_fvg_top"].astype(float).tolist()
    sf_bot = df["bear_fvg_bot"].astype(float).tolist()
    spread_pts = df["spread_pts"].astype(float).tolist()

    h1_hi12 = df["h1_sw_hi12"].astype(float).tolist()
    h1_lo12 = df["h1_sw_lo12"].astype(float).tolist()
    h4_c = df["h4_close"].astype(float).tolist()
    h4_e50 = df["h4_ema50"].astype(float).tolist()
    h4_e200 = df["h4_ema200"].astype(float).tolist()
    h4_slp = df["h4_slope"].astype(float).tolist()
    pdh = df["pdh"].astype(float).tolist()
    pdl = df["pdl"].astype(float).tolist()

    hours = df["hour"].astype(int).tolist()
    mins = df["minute"].astype(int).tolist()
    dows = df["dow"].astype(int).tolist()
    dates = df["date_ord"].astype(int).tolist()

    balance_ecn = INITIAL_BALANCE
    peak_eq_ecn = INITIAL_BALANCE
    max_dd_ecn = 0.0

    in_pos = False
    pos_dir = 0
    pos_sess = ""
    pos_entry = 0.0
    pos_sl = 0.0
    pos_init_sl = 0.0
    pos_lots = 0.0
    pos_sp_px = 0.0
    pos_entry_time = start_ts
    pos_be_done = False
    pos_max_fav = 0.0
    init_risk_usd = 0.0

    pending_limit: Optional[Tuple[int, float, float, int, str]] = None
    cur_date = -1
    asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
    ldn_hi, ldn_lo, ldn_ready = -1.0, 1e18, False
    ldn_trades = 0
    ny_trades = 0

    armed_bull_until, armed_bull_anchor, bull_swp_bar = -1, 1e18, -999
    armed_bear_until, armed_bear_anchor, bear_swp_bar = -1, -1.0, -999
    bull_shift_bar, bear_shift_bar = -999, -999
    bull_is_pdhl, bear_is_pdhl = False, False

    # Demand/Supply OB tracker (ds_bos_len=6, disp=0.50*atr, max=4, tap<=24 bars)
    ds_zones: List[Tuple[int, float, float]] = []
    ds_bull_tap, ds_bear_tap = -999, -999

    trades: List[M5Trade] = []

    def calc_sl(direction: int, lim_px: float, anchor_ext: float, atr_v: float) -> Optional[float]:
        if not np.isfinite(atr_v) or atr_v <= 0.0:
            return None
        min_sl = max(1.20 * atr_v, 1.50)
        max_sl = max(4.00 * atr_v, min_sl * 1.30)
        buf = 0.20 * atr_v
        dist = (lim_px - (anchor_ext - buf)) if direction == 1 else ((anchor_ext + buf) - lim_px)
        dist = max(dist, min_sl)
        if dist > max_sl:
            return None
        return (lim_px - dist) if direction == 1 else (lim_px + dist)

    def close_tr(exit_px: float, idx: int, reason: str) -> None:
        nonlocal in_pos, balance_ecn, peak_eq_ecn, max_dd_ecn
        ts_in = pos_entry_time
        ts_out = times[idx]
        gross = pos_dir * (exit_px - pos_entry) * spec.usd_per_unit * pos_lots
        sp_c = pos_sp_px * spec.usd_per_unit * pos_lots
        slp_c = 2.0 * spec.slippage_price * spec.usd_per_unit * pos_lots
        raw_p = gross - sp_c - slp_c
        comm = spec.comm_per_lot * pos_lots
        swap = 0.0
        if not daily_eod:
            nights = max(0, (ts_out.normalize() - ts_in.normalize()).days)
            swap = nights * 0.015 * init_risk_usd
        raw_p -= swap
        ecn_p = raw_p - comm
        balance_ecn += ecn_p
        if balance_ecn > peak_eq_ecn:
            peak_eq_ecn = balance_ecn
        dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        if dd > max_dd_ecn:
            max_dd_ecn = dd
        trades.append(M5Trade(
            symbol=spec.symbol, model=tier_mode, exit_mode="XAU_E2", direction=pos_dir,
            session=pos_sess, entry_time=ts_in, exit_time=ts_out,
            entry_price=pos_entry, exit_price=exit_px, lots_init=pos_lots,
            raw_pnl=raw_p, ecn_pnl=ecn_p, r_ecn=ecn_p / init_risk_usd if init_risk_usd > 0 else 0.0,
            reason=reason, year=ts_in.year,
        ))
        in_pos = False

    def open_tr(direction: int, entry_px: float, sl_px: float, idx: int, sess_tag: str) -> bool:
        nonlocal in_pos, pos_dir, pos_sess, pos_entry, pos_sl, pos_init_sl, pos_lots
        nonlocal pos_sp_px, pos_entry_time, pos_be_done, pos_max_fav, init_risk_usd
        nonlocal ldn_trades, ny_trades
        sl_dist = abs(entry_px - sl_px)
        atr_v = atrs[idx]
        if not np.isfinite(atr_v) or atr_v <= 0.0 or sl_dist <= 0.0:
            return False
        sp_px = spread_pts[idx] * spec.point
        if sp_px > 0.25 * atr_v:
            return False
        cur_dd = (peak_eq_ecn - balance_ecn) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
        eff_risk = risk_pct * (0.5 if cur_dd >= 3.0 else 1.0)
        risk_base = min(balance_ecn, INITIAL_BALANCE) if balance_ecn < INITIAL_BALANCE else balance_ecn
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
        pos_lots = lots
        pos_sp_px = sp_px
        pos_entry_time = times[idx]
        pos_be_done = False
        pos_max_fav = entry_px
        init_risk_usd = sl_dist * spec.usd_per_unit * lots
        if sess_tag == "LDN":
            ldn_trades += 1
        else:
            ny_trades += 1
        return True

    for i in range(30, n - 1):
        t_i = times[i]
        d_i = dates[i]
        h_i = hours[i]
        m_i = mins[i]
        dow_i = dows[i]
        in_range = (t_i >= start_ts) and (t_i <= end_ts)

        if d_i != cur_date:
            cur_date = d_i
            asia_hi, asia_lo, asia_ready = -1.0, 1e18, False
            ldn_hi, ldn_lo, ldn_ready = -1.0, 1e18, False
            ldn_trades = 0
            ny_trades = 0
            armed_bull_until, armed_bear_until = -1, -1
            bull_shift_bar, bear_shift_bar = -999, -999
            pending_limit = None

        # Causal OB update on every bar
        atr_i = atrs[i]
        if np.isfinite(atr_i) and atr_i > 0.0 and np.isfinite(sw_hi6[i]) and np.isfinite(sw_lo6[i]):
            if closes[i] > sw_hi6[i] and (closes[i] - opens[i]) >= 0.50 * atr_i:
                if closes[i - 1] < opens[i - 1] and highs[i - 1] > lows[i - 1]:
                    ds_zones.append((1, highs[i - 1], lows[i - 1]))
                elif closes[i - 2] < opens[i - 2] and highs[i - 2] > lows[i - 2]:
                    ds_zones.append((1, highs[i - 2], lows[i - 2]))
                if sum(1 for zd, _, _ in ds_zones if zd == 1) > 4:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == 1:
                            ds_zones.pop(idx_z)
                            break
            if closes[i] < sw_lo6[i] and (opens[i] - closes[i]) >= 0.50 * atr_i:
                if closes[i - 1] > opens[i - 1] and highs[i - 1] > lows[i - 1]:
                    ds_zones.append((-1, highs[i - 1], lows[i - 1]))
                elif closes[i - 2] > opens[i - 2] and highs[i - 2] > lows[i - 2]:
                    ds_zones.append((-1, highs[i - 2], lows[i - 2]))
                if sum(1 for zd, _, _ in ds_zones if zd == -1) > 4:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == -1:
                            ds_zones.pop(idx_z)
                            break
        kept: List[Tuple[int, float, float]] = []
        for zd, zt, zb in ds_zones:
            if (zd == 1 and closes[i] < zb) or (zd == -1 and closes[i] > zt):
                continue
            kept.append((zd, zt, zb))
            if lows[i] <= zt and highs[i] >= zb:
                if zd == 1:
                    ds_bull_tap = i
                else:
                    ds_bear_tap = i
        ds_zones = kept

        if pending_limit is not None and not in_pos and in_range:
            p_dir, p_lim, p_sl, p_exp, p_sess = pending_limit
            if i > p_exp:
                pending_limit = None
            else:
                if p_dir == 1:
                    if lows[i] <= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_tr(1, p_lim, p_sl, i, p_sess)
                        pending_limit = None
                else:
                    if highs[i] >= p_sl:
                        pending_limit = None
                    elif lows[i] <= p_lim <= highs[i]:
                        open_tr(-1, p_lim, p_sl, i, p_sess)
                        pending_limit = None

        if in_pos:
            worst_px = lows[i] if pos_dir == 1 else highs[i]
            float_w = pos_dir * (worst_px - pos_entry) * spec.usd_per_unit * pos_lots - (
                pos_sp_px * spec.usd_per_unit + spec.comm_per_lot
            ) * pos_lots
            eq_w = balance_ecn + float_w
            dd_i = (peak_eq_ecn - eq_w) / peak_eq_ecn * 100.0 if peak_eq_ecn > 0 else 0.0
            if dd_i > max_dd_ecn:
                max_dd_ecn = dd_i

            hit_sl = (lows[i] <= pos_sl) if pos_dir == 1 else (highs[i] >= pos_sl)
            if hit_sl:
                rsn = "BE" if (pos_be_done and abs(pos_sl - pos_entry) <= 15.0 * spec.point) else ("TRAIL" if pos_be_done else "SL")
                close_tr(pos_sl, i, rsn)
            else:
                eod_hit = (
                    (dow_i == 4 and (h_i > 20 or (h_i == 20 and m_i >= 30)))
                    or (daily_eod and (h_i > 21 or (h_i == 21 and m_i >= 45)))
                )
                if eod_hit:
                    close_tr(closes[i], i, "EOD" if daily_eod else "FRI_EOD")
                else:
                    init_dist = abs(pos_entry - pos_init_sl)
                    if pos_dir == 1:
                        if highs[i] > pos_max_fav:
                            pos_max_fav = highs[i]
                        fav_r = (pos_max_fav - pos_entry) / init_dist if init_dist > 0 else 0.0
                        if not pos_be_done and fav_r >= 1.0:
                            be_px = pos_entry + 5.0 * spec.point
                            if be_px > pos_sl:
                                pos_sl = be_px
                            pos_be_done = True
                        if fav_r >= 1.5 and np.isfinite(atr_i):
                            tr_px = pos_max_fav - 2.0 * atr_i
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
                        if fav_r >= 1.5 and np.isfinite(atr_i):
                            tr_px = pos_max_fav + 2.0 * atr_i
                            if tr_px < pos_sl:
                                pos_sl = tr_px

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

        if not in_range or in_pos or pending_limit is not None:
            continue

        eod_cut = (dow_i == 4 and (h_i > 19 or (h_i == 19 and m_i >= 30))) or (h_i > 20 or (h_i == 20 and m_i >= 45))
        if eod_cut:
            continue

        if not (
            np.isfinite(atr_i) and atr_i > 0.0
            and np.isfinite(h4_c[i]) and np.isfinite(h4_e50[i]) and np.isfinite(h4_e200[i])
            and np.isfinite(h1_lo12[i]) and np.isfinite(pdl[i])
        ):
            continue

        h4_bull = (h4_c[i] > h4_e50[i]) and (h4_e50[i] > h4_e200[i]) and (h4_slp[i] > 0.0)
        h4_bear = (h4_c[i] < h4_e50[i]) and (h4_e50[i] < h4_e200[i]) and (h4_slp[i] < 0.0)
        h4_flat = (not h4_bull) and (not h4_bear)

        in_ldn = (h_i == 8 and m_i >= 30) or (9 <= h_i < 12)
        in_ny = (h_i == 14 and m_i >= 30) or (15 <= h_i < 18)
        if not (in_ldn or in_ny):
            continue
        sess_tag = "LDN" if in_ldn else "NY"
        if (sess_tag == "LDN" and ldn_trades >= 1) or (sess_tag == "NY" and ny_trades >= 1):
            continue

        allow_bull_arm = h4_bull or (h4_flat and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"))
        allow_bear_arm = h4_bear or (h4_flat and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"))

        sweep_lo = (lows[i] < h1_lo12[i]) or (lows[i] < pdl[i]) or (asia_ready and lows[i] < asia_lo) or (ldn_ready and lows[i] < ldn_lo)
        sweep_hi = (highs[i] > h1_hi12[i]) or (highs[i] > pdh[i]) or (asia_ready and highs[i] > asia_hi) or (ldn_ready and highs[i] > ldn_hi)

        if allow_bull_arm and sweep_lo:
            if i > armed_bull_until:
                armed_bull_anchor = lows[i]
                bull_swp_bar = i
                bull_shift_bar = -999
                bull_is_pdhl = lows[i] < pdl[i]
            else:
                armed_bull_anchor = min(armed_bull_anchor, lows[i])
                bull_is_pdhl = bull_is_pdhl or (lows[i] < pdl[i])
            armed_bull_until = i + 12

        if allow_bear_arm and sweep_hi:
            if i > armed_bear_until:
                armed_bear_anchor = highs[i]
                bear_swp_bar = i
                bear_shift_bar = -999
                bear_is_pdhl = highs[i] > pdh[i]
            else:
                armed_bear_anchor = max(armed_bear_anchor, highs[i])
                bear_is_pdhl = bear_is_pdhl or (highs[i] > pdh[i])
            armed_bear_until = i + 12

        if i <= armed_bull_until and bull_shift_bar < bull_swp_bar and np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i]:
            bull_shift_bar = i
        if i <= armed_bear_until and bear_shift_bar < bear_swp_bar and np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i]:
            bear_shift_bar = i

        a_lo = min(lows[max(0, i - 5) : i + 1])
        a_hi = max(highs[max(0, i - 5) : i + 1])
        pd_mid = 0.5 * (pdh[i] + pdl[i]) if (np.isfinite(pdh[i]) and np.isfinite(pdl[i])) else np.nan
        bull_ob = (i - ds_bull_tap) <= 24
        bear_ob = (i - ds_bear_tap) <= 24

        # Check Bull Triggers
        fired = False
        if i <= armed_bull_until:
            fvg_trig = np.isfinite(sw_hi6[i]) and closes[i] > sw_hi6[i] and bull_fvg[i]
            if h4_bull and fvg_trig:
                allow_fvg = (tier_mode in ("T2_BASE", "T2_T3", "T2_T4", "ALL_T1_T4")) or (tier_mode == "T1_OB" and bull_ob)
                lim = bf_top[i]
                sl_p = calc_sl(1, lim, min(armed_bull_anchor, a_lo), atr_i)
                if allow_fvg and sl_p is not None and sl_p < lim:
                    pending_limit = (1, lim, sl_p, i + 6, sess_tag)
                    armed_bull_until = -1
                    fired = True
                elif tier_mode == "T3_SMART" and sl_p is not None and sl_p < lim:
                    # FVG sweeps are owned by T2, skip in pure T3_SMART
                    armed_bull_until = -1
                    fired = True
            elif (not fvg_trig) and bull_shift_bar >= bull_swp_bar and (i - bull_shift_bar) >= 2:
                want_smart = (h4_bull and tier_mode in ("T3_SMART", "T2_T3", "ALL_T1_T4")) or (h4_flat and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"))
                if want_smart:
                    anc_b = min(armed_bull_anchor, a_lo)
                    ote50 = 0.5 * (anc_b + closes[i])
                    lim = pdl[i] if (bull_is_pdhl and pdl[i] < closes[i] and pdl[i] > anc_b) else ote50
                    if np.isnan(pd_mid) or lim <= pd_mid:
                        sl_p = calc_sl(1, lim, anc_b, atr_i)
                        if sl_p is not None and sl_p < lim:
                            pending_limit = (1, lim, sl_p, i + 6, sess_tag)
                            armed_bull_until = -1
                            fired = True
            elif h4_flat and fvg_trig and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"):
                lim = bf_top[i]
                if np.isnan(pd_mid) or lim <= pd_mid:
                    sl_p = calc_sl(1, lim, min(armed_bull_anchor, a_lo), atr_i)
                    if sl_p is not None and sl_p < lim:
                        pending_limit = (1, lim, sl_p, i + 6, sess_tag)
                        armed_bull_until = -1
                        fired = True

        if (not fired) and i <= armed_bear_until:
            fvg_trig_s = np.isfinite(sw_lo6[i]) and closes[i] < sw_lo6[i] and bear_fvg[i]
            if h4_bear and fvg_trig_s:
                allow_fvg = (tier_mode in ("T2_BASE", "T2_T3", "T2_T4", "ALL_T1_T4")) or (tier_mode == "T1_OB" and bear_ob)
                lim = sf_bot[i]
                sl_p = calc_sl(-1, lim, max(armed_bear_anchor, a_hi), atr_i)
                if allow_fvg and sl_p is not None and sl_p > lim:
                    pending_limit = (-1, lim, sl_p, i + 6, sess_tag)
                    armed_bear_until = -1
                elif tier_mode == "T3_SMART" and sl_p is not None and sl_p > lim:
                    armed_bear_until = -1
            elif (not fvg_trig_s) and bear_shift_bar >= bear_swp_bar and (i - bear_shift_bar) >= 2:
                want_smart = (h4_bear and tier_mode in ("T3_SMART", "T2_T3", "ALL_T1_T4")) or (h4_flat and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"))
                if want_smart:
                    anc_s = max(armed_bear_anchor, a_hi)
                    ote50 = 0.5 * (anc_s + closes[i])
                    lim = pdh[i] if (bear_is_pdhl and pdh[i] > closes[i] and pdh[i] < anc_s) else ote50
                    if np.isnan(pd_mid) or lim >= pd_mid:
                        sl_p = calc_sl(-1, lim, anc_s, atr_i)
                        if sl_p is not None and sl_p > lim:
                            pending_limit = (-1, lim, sl_p, i + 6, sess_tag)
                            armed_bear_until = -1
            elif h4_flat and fvg_trig_s and tier_mode in ("T4_FLAT", "T2_T4", "ALL_T1_T4"):
                lim = sf_bot[i]
                if np.isnan(pd_mid) or lim >= pd_mid:
                    sl_p = calc_sl(-1, lim, max(armed_bear_anchor, a_hi), atr_i)
                    if sl_p is not None and sl_p > lim:
                        pending_limit = (-1, lim, sl_p, i + 6, sess_tag)
                        armed_bear_until = -1

    return trades, summarize_m5(trades, max_dd_ecn)


def _row(grp: str, name: str, mt: Dict[str, float], mo: Dict[str, float]) -> dict:
    return {
        "Group": grp,
        "Variant": name,
        "TR_N": int(mt["trades"]), "TR_Win%": mt["win_pct"], "TR_Raw$": mt["raw_net"], "TR_Net$": mt["ecn_net"], "TR_PF": mt["ecn_pf"], "TR_DD%": mt["max_dd"],
        "OOS_N": int(mo["trades"]), "OOS_Win%": mo["win_pct"], "OOS_Raw$": mo["raw_net"], "OOS_Net$": mo["ecn_net"], "OOS_PF": mo["ecn_pf"], "OOS_DD%": mo["max_dd"],
        "ALL_Raw$": mt["raw_net"] + mo["raw_net"],
        "ALL_Net$": mt["ecn_net"] + mo["ecn_net"],
        "BothPos": bool(mt["ecn_net"] > 0 and mo["ecn_net"] > 0),
    }


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_m5 = load_m5_mtf_dataset(DEFAULT_DATA_DIR, xau_spec)
    assert xau_m5 is not None, "Failed loading XAUUSD M5 dataset"

    # Part A: SMC_XAU_M5_Scalp_V1 parameter matrix
    part_a_cfgs = [
        ("M5_L1_FRI_EDGE_05",    XauConfig("M5_L1_FRI_EDGE_05",    sessions="LDN_NY",   entry_mode="EDGE", daily_eod=False, risk_pct=0.005)),
        ("M5_DAILY_EOD_EDGE_05", XauConfig("M5_DAILY_EOD_EDGE_05", sessions="LDN_NY",   entry_mode="EDGE", daily_eod=True,  risk_pct=0.005)),
        ("M5_DAILY_EOD_EDGE_10", XauConfig("M5_DAILY_EOD_EDGE_10", sessions="LDN_NY",   entry_mode="EDGE", daily_eod=True,  risk_pct=0.010)),
        ("M5_L1_FRI_EDGE_10",    XauConfig("M5_L1_FRI_EDGE_10",    sessions="LDN_NY",   entry_mode="EDGE", daily_eod=False, risk_pct=0.010)),
        ("M5_DAILY_EOD_CE50_05", XauConfig("M5_DAILY_EOD_CE50_05", sessions="LDN_NY",   entry_mode="CE50", daily_eod=True,  risk_pct=0.005)),
        ("M5_L1_FRI_CE50_05",    XauConfig("M5_L1_FRI_CE50_05",    sessions="LDN_NY",   entry_mode="CE50", daily_eod=False, risk_pct=0.005)),
        ("M5_DAILY_EOD_NY_05",   XauConfig("M5_DAILY_EOD_NY_05",   sessions="NY_ONLY",  entry_mode="EDGE", daily_eod=True,  risk_pct=0.005)),
        ("M5_DAILY_EOD_LDN_05",  XauConfig("M5_DAILY_EOD_LDN_05",  sessions="LDN_ONLY", entry_mode="EDGE", daily_eod=True,  risk_pct=0.005)),
        ("M5_DAILY_EOD_D1_05",   XauConfig("M5_DAILY_EOD_D1_05",   sessions="LDN_NY",   entry_mode="EDGE", daily_eod=True,  use_d1_align=True, risk_pct=0.005)),
        ("M5_L1_FRI_D1_05",      XauConfig("M5_L1_FRI_D1_05",      sessions="LDN_NY",   entry_mode="EDGE", daily_eod=False, use_d1_align=True, risk_pct=0.005)),
    ]

    rows_a = []
    for name, cfg in part_a_cfgs:
        _, mt = run_xau_sim(xau_m5, xau_spec, cfg, TRAIN_START, TRAIN_END)
        _, mo = run_xau_sim(xau_m5, xau_spec, cfg, OOS_START, OOS_END)
        rows_a.append(_row("M5_SCALP_V1", name, mt, mo))
    df_a = pd.DataFrame(rows_a)

    # Anchor check on L1 Friday EOD 0.5%
    a_l1 = df_a[df_a["Variant"] == "M5_L1_FRI_EDGE_05"].iloc[0]
    assert abs(a_l1["TR_Net$"] - 632.74) <= 1.0 and abs(a_l1["OOS_Net$"] - 335.80) <= 1.0, (
        f"L1 Anchor mismatch: TR={a_l1['TR_Net$']:.2f}, OOS={a_l1['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] M5_L1_FRI_EDGE_05: TR={a_l1['TR_Net$']:.2f}, OOS={a_l1['OOS_Net$']:.2f}")

    # Part B: Tiered T1-T4 extension on M5 BE + ATR Trail engine (0.5% risk)
    tier_modes = ["T1_OB", "T2_BASE", "T3_SMART", "T4_FLAT", "T2_T3", "T2_T4", "ALL_T1_T4"]
    rows_b = []
    for deod_lbl, deod_flag in [("DAILY_EOD", True), ("FRI_EOD", False)]:
        for tm in tier_modes:
            _, mt = run_xau_m5_tiered(xau_m5, xau_spec, tm, deod_flag, TRAIN_START, TRAIN_END, 0.005)
            _, mo = run_xau_m5_tiered(xau_m5, xau_spec, tm, deod_flag, OOS_START, OOS_END, 0.005)
            rows_b.append(_row(f"M5_TIERED_{deod_lbl}", f"{deod_lbl}_{tm}", mt, mo))
    df_b = pd.DataFrame(rows_b)

    # Sanity parity: T2_BASE in run_xau_m5_tiered must equal Part A exact baseline
    b_fri = df_b[df_b["Variant"] == "FRI_EOD_T2_BASE"].iloc[0]
    assert abs(b_fri["TR_Net$"] - a_l1["TR_Net$"]) <= 0.05 and abs(b_fri["OOS_Net$"] - a_l1["OOS_Net$"]) <= 0.05, (
        f"Tiered parity mismatch: {b_fri['TR_Net$']:.2f}/{b_fri['OOS_Net$']:.2f} vs {a_l1['TR_Net$']:.2f}/{a_l1['OOS_Net$']:.2f}"
    )
    print(f"[PARITY OK] FRI_EOD_T2_BASE == M5_L1_FRI_EDGE_05 ({b_fri['TR_Net$']:.2f} / {b_fri['OOS_Net$']:.2f})")

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.5` `XAUUSD M5` (5 Dakikalık) Tam Backtest Raporu",
        "",
        "> **Kapsam:** [SMC_XAU_M5_Scalp_V1.pine](./SMC_XAU_M5_Scalp_V1.pine) tüm modları + aynı `M5` motoru (`4H EMA50/200+Slope + BE +1R + 2.0x ATR Trail`) üzerinde `T1–T4` kademe genişletme testi. Gerçek tarihsel spread + kayma + `$7/lot` ECN.",
        "",
        "## 1. Bölüm A — `SMC_XAU_M5_Scalp_V1.pine` Parametre Matrisi (`XAUUSD M5`)",
        df_to_md(df_a),
        "",
        "## 2. Bölüm B — `M5` Motoru Üzerinde `T1–T4` Kademe Testi (`%0.5` Risk)",
        df_to_md(df_b),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== PART A: SMC_XAU_M5_Scalp_V1 ===")
    print(df_a[["Variant", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n=== PART B: M5 TIERED ===")
    print(df_b[["Variant", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
