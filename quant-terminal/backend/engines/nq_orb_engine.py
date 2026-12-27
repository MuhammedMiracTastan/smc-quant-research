# Tarih / Saat: 2026-12-18 14:52 (+03:00)
"""
USTEC / NAS100 (NQ) 15m ORB Pro Engine — Parity with SMC_NQ_SPX_ORB_Pro_V1.pine (V11).
Features:
  - True America/New_York (DST-aware) ORB15 (09:30-09:45 NY)
  - D3 ORB Min Range (>= 0.15% of price)
  - Hibrit ORB Mode (ORB15 Breakout + A1b Judas Flip <= 10:30 NY)
  - M1a Q60 Candle Close Filter + 4H EMA20/50 No-Counter
  - V11 Dual Trade Plan: T2 65% SL & ORB 50% SL with 2.0R -> +1.5R Lock & 3.0R Target + Exact Price Labels
  - Retest Limit (FVG / ORB Edge), 12-bar Expiry, 16:00 NY EOD
  - L1b Liquidity Context + Optional Zero-Extra-Security SPX500 ORB-SMT Trap Detection
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from data_feed import FeedResult
from engines.quant_risk import build_quant_metrics, compute_series_pack
from models import (
    BoxOverlay,
    Candle,
    HudRow,
    LineOverlay,
    MarkerOverlay,
    TradePlanSummary,
    safe_float,
)


def _align_spx_to_nq(df_nq: pd.DataFrame, spx_df: Optional[pd.DataFrame]) -> Optional[Dict[str, np.ndarray]]:
    if spx_df is None or len(spx_df) == 0:
        return None
    spx = spx_df[["time_unix", "high", "low", "close"]].drop_duplicates(subset=["time_unix"]).sort_values("time_unix")
    merged = pd.merge_asof(
        df_nq[["time_unix"]].sort_values("time_unix"),
        spx,
        on="time_unix",
        direction="backward",
        tolerance=900,
    )
    if merged["close"].isna().all():
        return None
    return {
        "h": merged["high"].values.astype(np.float64),
        "l": merged["low"].values.astype(np.float64),
        "c": merged["close"].values.astype(np.float64),
    }


def run_nq_orb(feed: FeedResult, risk_pct: float = 0.5) -> dict:
    df = feed.df
    n = len(df)
    disp_start = feed.display_start_idx
    pack = compute_series_pack(df)
    o, h, l, c = pack["o"], pack["h"], pack["l"], pack["c"]
    atr, vol_ratio, rvol20, ker10 = pack["atr14"], pack["vol_ratio"], pack["rvol20"], pack["ker10"]

    t_unix = df["time_unix"].values.astype(np.int64)
    ny_date = df["ny_date"].values.astype(np.int32)
    ny_hm = df["ny_hm"].values.astype(np.int32)
    ny_dow = df["ny_dow"].values.astype(np.int32)

    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)
    d1_adr14 = df["d1_adr14"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)

    spx_aligned = _align_spx_to_nq(df, feed.spx_df)

    # Configurable V11 constants (parity with SMC_NQ_SPX_ORB_Pro_V1.pine V11)
    orb_min_pct = 0.15
    t2_sl_mult = 0.65
    orb_lim_bars = 12
    tp1_rr = 1.5
    tp2_rr = 3.0
    judas_end_hm = 630  # 10:30 NY
    trade_end_hm = 720  # 12:00 NY
    eod_hm = 960        # 16:00 NY

    cur_date = -1
    day_hi, day_lo = math.nan, math.nan
    mid_open = math.nan

    # Session boxes & pools
    ldn_hi, ldn_lo, ldn_ready, prev_ldn = math.nan, math.nan, False, False
    pre_hi, pre_lo, pre_ready, prev_pre = math.nan, math.nan, False, False
    orb_hi, orb_lo, orb_mid = math.nan, math.nan, math.nan
    orb_ready, orb_valid, orb_pct = False, False, 0.0
    prev_orb = False
    spx_orb_hi, spx_orb_lo, spx_orb_ready = math.nan, math.nan, False

    kz_boxes: List[dict] = []
    orb_boxes: List[dict] = []
    cur_orb_box: Optional[dict] = None
    cur_ny_box: Optional[dict] = None
    prev_ny = False

    # L1b sweep trackers
    swp_pre_hi = swp_pre_lo = False
    swp_ldn_hi = swp_ldn_lo = False
    swp_mid_up = swp_mid_dn = False
    swp_pdh = swp_pdl = False

    # Daily ORB & Judas state
    first_brk_dir = 0
    first_brk_bar = -999
    judas_flipped_today = False
    day_plans_count = 0
    max_plans_day = 2
    smt_trap_today = False
    smt_trap_msg = "TEMIZ"

    # Bullish/Bearish FVG recent tracker
    last_bull_fvg_top, last_bull_fvg_bot, last_bull_fvg_bar = math.nan, math.nan, -999
    last_bear_fvg_top, last_bear_fvg_bot, last_bear_fvg_bar = math.nan, math.nan, -999

    plans_hist: List[dict] = []
    act: Optional[dict] = None
    markers: List[MarkerOverlay] = []

    last_diag = {
        "htf_bias": 0,
        "sess_lbl": "OFF",
        "day_hi": math.nan,
        "day_lo": math.nan,
        "orb_hi": math.nan,
        "orb_lo": math.nan,
        "orb_mid": math.nan,
        "orb_pct": 0.0,
        "orb_valid": False,
        "l1b_tag": "BEKLE",
        "smt_msg": "YOK" if spx_aligned is None else "TEMIZ",
    }

    for i in range(n):
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        a = max(float(atr[i]), 1e-6)
        hm_i = int(ny_hm[i])
        d_i = int(ny_date[i])
        dow_i = int(ny_dow[i])
        wkday = dow_i < 5
        ti = int(t_unix[i])
        rng = max(hi - lo, 1e-6)

        if d_i != cur_date:
            cur_date = d_i
            day_hi, day_lo = hi, lo
            mid_open = op
            ldn_hi = ldn_lo = math.nan
            ldn_ready = False
            pre_hi = pre_lo = math.nan
            pre_ready = False
            orb_hi = orb_lo = orb_mid = math.nan
            orb_ready = orb_valid = False
            orb_pct = 0.0
            spx_orb_hi = spx_orb_lo = math.nan
            spx_orb_ready = False
            swp_pre_hi = swp_pre_lo = False
            swp_ldn_hi = swp_ldn_lo = False
            swp_mid_up = swp_mid_dn = False
            swp_pdh = swp_pdl = False
            first_brk_dir = 0
            first_brk_bar = -999
            judas_flipped_today = False
            day_plans_count = 0
            smt_trap_today = False
            smt_trap_msg = "YOK" if spx_aligned is None else "TEMIZ"
        else:
            day_hi = max(day_hi, hi)
            day_lo = min(day_lo, lo)

        # Recent FVG detection (causal at bar i using bar i-2 and i)
        if i >= 2:
            if float(l[i]) > float(h[i - 2]) and (float(l[i]) - float(h[i - 2])) >= 0.10 * a:
                last_bull_fvg_top = float(l[i])
                last_bull_fvg_bot = float(h[i - 2])
                last_bull_fvg_bar = i
            if float(h[i]) < float(l[i - 2]) and (float(l[i - 2]) - float(h[i])) >= 0.10 * a:
                last_bear_fvg_top = float(l[i - 2])
                last_bear_fvg_bot = float(h[i])
                last_bear_fvg_bar = i

        # Liquidity session tracking
        t_ldn = 120 <= hm_i < 300
        t_pre = 480 <= hm_i < 570
        t_orb = 570 <= hm_i < 585
        t_ny_cash = 570 <= hm_i < 960
        t_orb_trade = 585 <= hm_i < trade_end_hm

        if t_ldn:
            ldn_hi = hi if (not prev_ldn or math.isnan(ldn_hi)) else max(ldn_hi, hi)
            ldn_lo = lo if (not prev_ldn or math.isnan(ldn_lo)) else min(ldn_lo, lo)
            ldn_ready = True
        prev_ldn = t_ldn

        if t_pre:
            pre_hi = hi if (not prev_pre or math.isnan(pre_hi)) else max(pre_hi, hi)
            pre_lo = lo if (not prev_pre or math.isnan(pre_lo)) else min(pre_lo, lo)
            pre_ready = True
        prev_pre = t_pre

        if t_ny_cash:
            if not prev_ny:
                cur_ny_box = {
                    "start_bar": i, "end_bar": i, "top": hi, "bot": lo,
                    "fill": "rgba(41, 98, 255, 0.05)", "border": "rgba(41, 98, 255, 0.28)",
                    "lbl": "NY Cash", "tc": "#82b1ff",
                }
                kz_boxes.append(cur_ny_box)
            elif cur_ny_box is not None:
                cur_ny_box["end_bar"] = i
                cur_ny_box["top"] = max(cur_ny_box["top"], hi)
                cur_ny_box["bot"] = min(cur_ny_box["bot"], lo)
        else:
            cur_ny_box = None
        prev_ny = t_ny_cash

        if t_orb:
            if not prev_orb:
                orb_hi, orb_lo = hi, lo
                cur_orb_box = {
                    "start_bar": i, "end_bar": i, "top": hi, "bot": lo,
                    "fill": "rgba(255, 193, 7, 0.14)", "border": "rgba(255, 193, 7, 0.70)",
                    "lbl": "ORB15", "tc": "#ffd54f",
                }
                orb_boxes.append(cur_orb_box)
            else:
                orb_hi = max(orb_hi, hi)
                orb_lo = min(orb_lo, lo)
                if cur_orb_box is not None:
                    cur_orb_box["end_bar"] = i
                    cur_orb_box["top"] = orb_hi
                    cur_orb_box["bot"] = orb_lo
            orb_mid = (orb_hi + orb_lo) * 0.5
            orb_pct = ((orb_hi - orb_lo) / orb_mid * 100.0) if orb_mid > 0 else 0.0
            orb_ready = True
            orb_valid = orb_pct >= orb_min_pct

            if spx_aligned is not None and not math.isnan(spx_aligned["h"][i]):
                sh, sl_x = float(spx_aligned["h"][i]), float(spx_aligned["l"][i])
                spx_orb_hi = sh if math.isnan(spx_orb_hi) else max(spx_orb_hi, sh)
                spx_orb_lo = sl_x if math.isnan(spx_orb_lo) else min(spx_orb_lo, sl_x)
                spx_orb_ready = True
        prev_orb = t_orb

        # L1b sweeps (before / during ORB window)
        if pre_ready and hm_i >= 570:
            if hi > pre_hi:
                swp_pre_hi = True
            if lo < pre_lo:
                swp_pre_lo = True
        if ldn_ready and hm_i >= 300:
            if hi > ldn_hi:
                swp_ldn_hi = True
            if lo < ldn_lo:
                swp_ldn_lo = True
        if not math.isnan(mid_open) and hm_i >= 480:
            if hi > mid_open:
                swp_mid_up = True
            if lo < mid_open:
                swp_mid_dn = True
        cur_pdh_i = float(pdh[i]) if not math.isnan(pdh[i]) else math.nan
        cur_pdl_i = float(pdl[i]) if not math.isnan(pdl[i]) else math.nan
        if not math.isnan(cur_pdh_i) and hi > cur_pdh_i:
            swp_pdh = True
        if not math.isnan(cur_pdl_i) and lo < cur_pdl_i:
            swp_pdl = True

        # 4H Bias & Q60
        e20_4h, e50_4h = float(h4_e20[i]), float(h4_e50[i])
        htf_bias = 0
        if not math.isnan(e20_4h) and not math.isnan(e50_4h):
            if e20_4h > e50_4h:
                htf_bias = 1
            elif e20_4h < e50_4h:
                htf_bias = -1

        q60_bull = cl > op and (cl - lo) / rng >= 0.60
        q60_bear = cl < op and (hi - cl) / rng >= 0.60

        # Active Plan lifecycle (SL FIRST ALWAYS)
        if act is not None and act["active"]:
            act["end_bar"] = i
            if not act["filled"]:
                if i - act["start_bar"] > orb_lim_bars:
                    act["active"] = False
                    act["status"] = "EXPIRED"
                elif hm_i >= eod_hm or not wkday:
                    act["active"] = False
                    act["status"] = "EOD CANCEL"
                else:
                    hit_fill = (lo <= act["entry"] <= hi) or (act["dir"] == 1 and lo <= act["entry"]) or (act["dir"] == -1 and hi >= act["entry"])
                    if hit_fill:
                        act["filled"] = True
                        act["fill_time"] = ti
                        act["status"] = "IN TRADE"
                        # Check same-bar SL/TP immediately after fill defensively: SL first
                        if act["dir"] == 1 and lo <= act["sl"]:
                            act["active"] = False
                            act["status"] = "SL HIT"
                            act["result_r"] = -1.0
                        elif act["dir"] == -1 and hi >= act["sl"]:
                            act["active"] = False
                            act["status"] = "SL HIT"
                            act["result_r"] = -1.0
            else:
                d_act = act["init_d"]
                if act["dir"] == 1:
                    if lo <= act["sl"]:
                        act["active"] = False
                        act["status"] = "BE HIT" if act["be_done"] else "SL HIT"
                        act["result_r"] = round((act["sl"] - act["entry"]) / d_act, 2) if act["be_done"] else -1.0
                    elif hi >= act["tp2"]:
                        act["active"] = False
                        act["status"] = f"{tp2_rr:.1f}R HIT ★"
                        act["result_r"] = tp2_rr
                    else:
                        if hi >= act["entry"] + d_act * 2.0 and not act["be_done"]:
                            act["be_done"] = True
                            act["sl"] = max(act["sl"], act["entry"] + d_act * 1.5)
                            act["status"] = "LOCK +1.5R ✓"
                        if hm_i >= eod_hm:
                            act["active"] = False
                            act["result_r"] = round((cl - act["entry"]) / d_act, 2)
                            act["status"] = f"EOD {act['result_r']:+.2f}R"
                else:
                    if hi >= act["sl"]:
                        act["active"] = False
                        act["status"] = "BE HIT" if act["be_done"] else "SL HIT"
                        act["result_r"] = round((act["entry"] - act["sl"]) / d_act, 2) if act["be_done"] else -1.0
                    elif lo <= act["tp2"]:
                        act["active"] = False
                        act["status"] = f"{tp2_rr:.1f}R HIT ★"
                        act["result_r"] = tp2_rr
                    else:
                        if lo <= act["entry"] - d_act * 2.0 and not act["be_done"]:
                            act["be_done"] = True
                            act["sl"] = min(act["sl"], act["entry"] - d_act * 1.5)
                            act["status"] = "LOCK +1.5R ✓"
                        if hm_i >= eod_hm:
                            act["active"] = False
                            act["result_r"] = round((act["entry"] - cl) / d_act, 2)
                            act["status"] = f"EOD {act['result_r']:+.2f}R"

        # ORB + Judas Flip Signal Detection
        if wkday and orb_valid and t_orb_trade and i >= 2:
            # Record first directional break if not yet seen today
            brk_bull = cl > orb_hi and q60_bull
            brk_bear = cl < orb_lo and q60_bear
            if first_brk_dir == 0:
                if brk_bull:
                    first_brk_dir = 1
                    first_brk_bar = i
                elif brk_bear:
                    first_brk_dir = -1
                    first_brk_bar = i

            # Check SPX ORB-SMT Trap (09:45 - 10:45 NY)
            if spx_aligned is not None and spx_orb_ready and hm_i <= 645 and not math.isnan(spx_aligned["c"][i]):
                sc = float(spx_aligned["c"][i])
                if brk_bull and sc <= spx_orb_hi:
                    smt_trap_today = True
                    smt_trap_msg = "SMT TRAP BULL (SPX Zayif)"
                elif brk_bear and sc >= spx_orb_lo:
                    smt_trap_today = True
                    smt_trap_msg = "SMT TRAP BEAR (SPX Guclu)"

            can_spawn = (act is None or not act["active"]) and day_plans_count < max_plans_day
            if can_spawn:
                cand_dir = 0
                is_judas = False
                # Primary ORB Breakout (09:45 - 12:00 NY)
                if day_plans_count == 0:
                    if brk_bull and (htf_bias == 0 or htf_bias == 1):
                        cand_dir = 1
                    elif brk_bear and (htf_bias == 0 or htf_bias == -1):
                        cand_dir = -1
                # A1b Hibrit Judas Flip (<= 10:30 NY) when first break reversed across opposite ORB border
                elif not judas_flipped_today and hm_i <= judas_end_hm and first_brk_dir != 0:
                    if first_brk_dir == -1 and brk_bull and (htf_bias == 0 or htf_bias == 1):
                        cand_dir = 1
                        is_judas = True
                    elif first_brk_dir == 1 and brk_bear and (htf_bias == 0 or htf_bias == -1):
                        cand_dir = -1
                        is_judas = True

                if cand_dir != 0:
                    # Entry price: FVG Edge if recent within 3 bars, else ORB boundary
                    if cand_dir == 1:
                        has_fvg = (i - last_bull_fvg_bar <= 3) and not math.isnan(last_bull_fvg_top) and last_bull_fvg_top > orb_lo
                        ent_px = min(cl - 0.05 * a, max(orb_hi, last_bull_fvg_top if has_fvg else orb_hi))
                        ent_kind = "FVG Edge" if has_fvg else "ORB Edge"
                        raw_d = max(ent_px - orb_lo, a * 1.0)
                        d_t2 = min(max(raw_d * t2_sl_mult, ent_px * 0.0035 * t2_sl_mult), ent_px * 0.015)
                        sl_t2 = ent_px - d_t2
                        tp1_t2 = ent_px + d_t2 * tp1_rr
                        tp2_t2 = ent_px + d_t2 * tp2_rr

                        d_p50 = max(ent_px - orb_mid, ent_px * 0.0010)
                        p50_sl = ent_px - d_p50
                        p50_tp1 = ent_px + d_p50 * tp1_rr
                        p50_tp2 = ent_px + d_p50 * tp2_rr
                    else:
                        has_fvg = (i - last_bear_fvg_bar <= 3) and not math.isnan(last_bear_fvg_bot) and last_bear_fvg_bot < orb_hi
                        ent_px = max(cl + 0.05 * a, min(orb_lo, last_bear_fvg_bot if has_fvg else orb_lo))
                        ent_kind = "FVG Edge" if has_fvg else "ORB Edge"
                        raw_d = max(orb_hi - ent_px, a * 1.0)
                        d_t2 = min(max(raw_d * t2_sl_mult, ent_px * 0.0035 * t2_sl_mult), ent_px * 0.015)
                        sl_t2 = ent_px + d_t2
                        tp1_t2 = ent_px - d_t2 * tp1_rr
                        tp2_t2 = ent_px - d_t2 * tp2_rr

                        d_p50 = max(orb_mid - ent_px, ent_px * 0.0010)
                        p50_sl = ent_px + d_p50
                        p50_tp1 = ent_px - d_p50 * tp1_rr
                        p50_tp2 = ent_px - d_p50 * tp2_rr

                    tier_lbl = "JUDAS FLIP" if is_judas else "T2 ORB65"
                    l1b_ok = (swp_pre_lo or swp_ldn_lo or swp_mid_dn or swp_pdl) if cand_dir == 1 else (swp_pre_hi or swp_ldn_hi or swp_mid_up or swp_pdh)
                    l1b_note = "L1b Sweep ✓" if l1b_ok else "L1b Yok"
                    uid = f"nq_orb_{d_i}_{i}"
                    act = {
                        "uid": uid,
                        "start_bar": i,
                        "end_bar": i,
                        "timestamp": ti,
                        "fill_time": None,
                        "dir": cand_dir,
                        "tier": tier_lbl,
                        "entry": ent_px,
                        "sl": sl_t2,
                        "init_sl": sl_t2,
                        "be_lvl": ent_px + cand_dir * d_t2 * 1.5,
                        "tp1": tp1_t2,
                        "tp2": tp2_t2,
                        "init_d": d_t2,
                        "p50_sl": p50_sl,
                        "p50_tp1": p50_tp1,
                        "p50_tp2": p50_tp2,
                        "filled": False,
                        "be_done": False,
                        "active": True,
                        "is_judas": is_judas,
                        "entry_kind": ent_kind,
                        "l1b_note": l1b_note,
                        "status": "WAIT FILL",
                        "result_r": 0.0,
                    }
                    plans_hist.append(act)
                    day_plans_count += 1
                    if is_judas:
                        judas_flipped_today = True
                    if i >= disp_start:
                        m_col = "#ff9800" if is_judas else ("#089981" if cand_dir == 1 else "#f23645")
                        m_txt = f"{'JUDAS' if is_judas else 'ORB'} {'▲' if cand_dir == 1 else '▼'}"
                        markers.append(
                            MarkerOverlay(
                                time=ti,
                                position="belowBar" if cand_dir == 1 else "aboveBar",
                                shape="arrowUp" if cand_dir == 1 else "arrowDown",
                                color=m_col,
                                text=m_txt,
                            )
                        )

        sess_lbl = "ORB15 BUILD" if t_orb else ("NY ORB WIN" if t_orb_trade else ("NY PM" if 720 <= hm_i < 960 else ("PRE-MKT" if t_pre else ("LONDON" if t_ldn else "OFF"))))
        l1b_parts = []
        if swp_pre_lo or swp_pre_hi:
            l1b_parts.append("PRE ✓")
        if swp_ldn_lo or swp_ldn_hi:
            l1b_parts.append("LDN ✓")
        if swp_pdh or swp_pdl:
            l1b_parts.append("PDHL ✓")
        l1b_tag = " · ".join(l1b_parts) if l1b_parts else "BEKLE"

        last_diag = {
            "htf_bias": htf_bias,
            "sess_lbl": sess_lbl,
            "day_hi": day_hi,
            "day_lo": day_lo,
            "orb_hi": orb_hi,
            "orb_lo": orb_lo,
            "orb_mid": orb_mid,
            "orb_pct": orb_pct,
            "orb_valid": orb_valid,
            "l1b_tag": l1b_tag,
            "smt_msg": smt_trap_msg,
        }

    candles = [
        Candle(
            time=int(t_unix[k]),
            open=round(safe_float(o[k]), 2),
            high=round(safe_float(h[k]), 2),
            low=round(safe_float(l[k]), 2),
            close=round(safe_float(c[k]), 2),
            volume=round(safe_float(df["tick_volume"].iloc[k]), 1),
            spread=round(safe_float(df["spread"].iloc[k]), 1),
        )
        for k in range(disp_start, n)
    ]

    def _bt(idx: int) -> int:
        return int(t_unix[max(disp_start, min(n - 1, idx))])

    last_t = int(t_unix[n - 1])
    boxes: List[BoxOverlay] = []
    lines: List[LineOverlay] = []

    for kidx, kb in enumerate(kz_boxes[-4:]):
        if kb["end_bar"] < disp_start:
            continue
        boxes.append(
            BoxOverlay(
                id=f"nq_kz_{kidx}_{kb['start_bar']}",
                kind="kz",
                time1=_bt(kb["start_bar"]),
                time2=_bt(kb["end_bar"]),
                price1=round(kb["top"], 2),
                price2=round(kb["bot"], 2),
                fill=kb["fill"],
                border=kb["border"],
                label=kb["lbl"],
                text_color=kb["tc"],
            )
        )

    for oidx, obx in enumerate(orb_boxes[-4:]):
        if obx["end_bar"] < disp_start:
            continue
        boxes.append(
            BoxOverlay(
                id=f"nq_orb_{oidx}_{obx['start_bar']}",
                kind="orb",
                time1=_bt(obx["start_bar"]),
                time2=_bt(obx["end_bar"]),
                price1=round(obx["top"], 2),
                price2=round(obx["bot"], 2),
                fill=obx["fill"],
                border=obx["border"],
                label="ORB15",
                text_color=obx["tc"],
                extend_right_bars=12 if oidx == len(orb_boxes[-4:]) - 1 else 0,
            )
        )

    cur_pdh, cur_pdl = safe_float(pdh[-1], math.nan), safe_float(pdl[-1], math.nan)
    t_pool_l = _bt(max(disp_start, n - 48))
    if not math.isnan(cur_pdh) and not math.isnan(cur_pdl):
        pd_mid = (cur_pdh + cur_pdl) * 0.5
        lines.extend([
            LineOverlay(id="nq_pdh", kind="pdh", time1=t_pool_l, time2=last_t, price=round(cur_pdh, 2), color="#9598a1", width=1, style="dotted", label=f"PDH {cur_pdh:.2f}", text_color="#9598a1", extend_right_bars=6),
            LineOverlay(id="nq_pdl", kind="pdl", time1=t_pool_l, time2=last_t, price=round(cur_pdl, 2), color="#9598a1", width=1, style="dotted", label=f"PDL {cur_pdl:.2f}", text_color="#9598a1", extend_right_bars=6),
            LineOverlay(id="nq_pd_mid", kind="pd_mid", time1=t_pool_l, time2=last_t, price=round(pd_mid, 2), color="#787b86", width=1, style="dotted", label=f"PD 50% {pd_mid:.2f}", text_color="#787b86", extend_right_bars=6),
        ])

    visible_plans = [p for p in plans_hist if p["end_bar"] >= disp_start or p["active"]][-8:]
    trade_summaries: List[TradePlanSummary] = []
    for p in visible_plans:
        pad = 8 if p["active"] else 0
        t1_b, t2_b = _bt(p["start_bar"]), _bt(p["end_bar"])
        sl_pct = (p["init_d"] / p["entry"] * 100.0) if p["entry"] > 0 else 0.0
        e_col = "#ff9800" if p["is_judas"] else ("#089981" if p["dir"] == 1 else "#f23645")
        boxes.append(
            BoxOverlay(
                id=f"{p['uid']}_rsk", kind="plan_risk", time1=t1_b, time2=t2_b,
                price1=round(max(p["entry"], p["init_sl"]), 2), price2=round(min(p["entry"], p["init_sl"]), 2),
                fill="rgba(242, 54, 69, 0.14)", border="rgba(242, 54, 69, 0.45)", extend_right_bars=pad,
            )
        )
        boxes.append(
            BoxOverlay(
                id=f"{p['uid']}_rwd", kind="plan_reward", time1=t1_b, time2=t2_b,
                price1=round(max(p["entry"], p["tp2"]), 2), price2=round(min(p["entry"], p["tp2"]), 2),
                fill="rgba(255, 152, 0, 0.11)" if p["is_judas"] else ("rgba(8, 153, 129, 0.12)" if p["dir"] == 1 else "rgba(242, 54, 69, 0.10)"),
                border=e_col, label=f"{p['tier']} {tp2_rr:.0f}R", text_color=e_col, extend_right_bars=pad,
            )
        )
        lines.append(LineOverlay(id=f"{p['uid']}_ent", kind="entry", time1=t1_b, time2=t2_b, price=round(p["entry"], 2), color=e_col, width=2, style="solid", label=f"ENTRY {p['entry']:.2f} [{p['tier']}]", text_color="#ffffff", extend_right_bars=pad))
        sl_col = "#ff9800" if p["be_done"] else "#f23645"
        sl_lbl = f"LOCK +1.5R {p['sl']:.2f}" if p["be_done"] else f"SL T2 {p['sl']:.2f} (-%{sl_pct:.2f})"
        lines.append(LineOverlay(id=f"{p['uid']}_sl", kind="sl", time1=t1_b, time2=t2_b, price=round(p["sl"], 2), color=sl_col, width=2, style="solid", label=sl_lbl, text_color="#ffffff", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_tp1", kind="tp1", time1=t1_b, time2=t2_b, price=round(p["tp1"], 2), color="#2962ff", width=1, style="dashed", label=f"1.5R {p['tp1']:.2f}", text_color="#ffffff", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_tp2", kind="tp2", time1=t1_b, time2=t2_b, price=round(p["tp2"], 2), color="#00e676", width=1, style="solid", label=f"{tp2_rr:.1f}R ★ {p['tp2']:.2f}", text_color="#000000", extend_right_bars=pad))

        # Plan B (ORB 50%) — Left-side pill labels matching Pine V11 dual plan with exact prices
        lines.append(LineOverlay(id=f"{p['uid']}_p50sl", kind="p50_sl", time1=t1_b, time2=t2_b, price=round(p["p50_sl"], 2), color="#ff7043", width=1, style="dashed", label=f"%50 SL {p['p50_sl']:.2f}", label_side="left", text_color="#ffffff", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_p50tp1", kind="p50_tp1", time1=t1_b, time2=t2_b, price=round(p["p50_tp1"], 2), color="#ffb300", width=1, style="dotted", label=f"%50 1.5R {p['p50_tp1']:.2f}", label_side="left", text_color="#000000", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_p50tp2", kind="p50_tp2", time1=t1_b, time2=t2_b, price=round(p["p50_tp2"], 2), color="#fdd835", width=1, style="dotted", label=f"%50 {tp2_rr:.0f}R ★ {p['p50_tp2']:.2f}", label_side="left", text_color="#000000", extend_right_bars=pad))

        trade_summaries.append(
            TradePlanSummary(
                uid=p["uid"],
                timestamp=p["timestamp"],
                symbol="USTEC",
                tf="M15",
                engine="NQ ORB Pro V1",
                tier=p["tier"],
                direction=p["dir"],
                entry=round(p["entry"], 2),
                sl=round(p["sl"], 2),
                be_lock=round(p["be_lvl"], 2),
                tp1=round(p["tp1"], 2),
                tp2=round(p["tp2"], 2),
                sl_pct=round(sl_pct, 2),
                rr_tp1=tp1_rr,
                rr_tp2=tp2_rr,
                risk_pct=risk_pct,
                status=p["status"],
                result_r=round(p["result_r"], 2),
                session_tag="NY ORB",
                entry_kind=p["entry_kind"],
                notes=f"Hibrit ORB · {p['l1b_note']} · {smt_trap_msg}",
            )
        )

    active_sum = next((s for s in reversed(trade_summaries) if act is not None and s.uid == act["uid"]), None)
    last_plan_sum = trade_summaries[-1] if trade_summaries else None
    bias_str = "4H BULL" if last_diag["htf_bias"] == 1 else ("4H BEAR" if last_diag["htf_bias"] == -1 else "4H FLAT")
    q = build_quant_metrics(
        atr_val=float(atr[-1]),
        vol_ratio_val=float(vol_ratio[-1]),
        ker10_val=float(ker10[-1]),
        rvol20_val=float(rvol20[-1]),
        adr14_val=float(d1_adr14[-1]),
        day_hi=float(last_diag["day_hi"]),
        day_lo=float(last_diag["day_lo"]),
        spread_px=feed.live_spread_px,
        active_plan=active_sum or last_plan_sum,
        last_time_unix=last_t,
        active_bias=bias_str,
        session_name=str(last_diag["sess_lbl"]),
        pdhl_orderflow=str(last_diag["l1b_tag"]),
    )

    orb_rng_txt = (
        f"{last_diag['orb_lo']:.2f}-{last_diag['orb_hi']:.2f} (%{last_diag['orb_pct']:.2f})"
        if not math.isnan(last_diag["orb_hi"])
        else "BEKLE (09:30 NY)"
    )
    hud_rows = [
        HudRow(key="1. ORB Modu", value="Hibrit (ORB + A1b Judas)", tone="accent"),
        HudRow(key="2. 4H EMA20/50", value=bias_str, tone="bull" if last_diag["htf_bias"] == 1 else ("bear" if last_diag["htf_bias"] == -1 else "muted")),
        HudRow(key="3. NY Session", value=str(last_diag["sess_lbl"]), tone="bull" if "ORB" in str(last_diag["sess_lbl"]) else "muted"),
        HudRow(key="4. ORB15 (D3>=0.15%)", value=f"{orb_rng_txt} {'✓' if last_diag['orb_valid'] else ''}", tone="bull" if last_diag["orb_valid"] else "warn"),
        HudRow(key="5. L1b Likidite", value=str(last_diag["l1b_tag"]), tone="bull" if "✓" in str(last_diag["l1b_tag"]) else "muted"),
        HudRow(key="6. SPX ORB-SMT", value=str(last_diag["smt_msg"]), tone="warn" if "TRAP" in str(last_diag["smt_msg"]) else "info"),
        HudRow(key="7. İlk Kırılım", value="BULL ▲" if first_brk_dir == 1 else ("BEAR ▼" if first_brk_dir == -1 else "YOK"), tone="bull" if first_brk_dir == 1 else ("bear" if first_brk_dir == -1 else "muted")),
        HudRow(key="8. Plan A / B", value=f"T2 %65 SL · ORB50 Sol", tone="info"),
        HudRow(key="9. Vol / KER / ADR%", value=f"{q.vol_ratio:.2f}x · KER {q.ker10:.2f} · ADR %{q.adr_pct:.0f}", tone="info"),
        HudRow(key="10. Önerilen Risk", value=f"%{risk_pct:.1f} Prop (12b Lim · 16:00 EOD)", tone="accent"),
        HudRow(key="11. Spread / SL%", value=f"%{q.spread_to_sl_pct:.2f}", tone="warn" if q.spread_to_sl_pct > 15 else "muted"),
        HudRow(key="12. TRADE STATUS", value=last_plan_sum.status if last_plan_sum else "IDLE", tone="bull" if last_plan_sum and ("HIT" in last_plan_sum.status or "BE" in last_plan_sum.status) else "info"),
    ]

    return {
        "candles": candles,
        "boxes": boxes,
        "lines": lines,
        "markers": markers,
        "trade_plans": trade_summaries,
        "active_plan": active_sum,
        "hud_title": "NQ / USTEC ORB PRO V1",
        "hud_header_right": bias_str,
        "hud_rows": hud_rows,
        "quant": q,
        "ny_date": int(ny_date[-1]),
        "ny_hm": int(ny_hm[-1]),
    }
