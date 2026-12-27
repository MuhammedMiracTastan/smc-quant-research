# Tarih / Saat: 2026-12-17 22:02 (+03:00)
"""
XAUUSD 15m Engine — Exact Parity with SMC_ICT_NQ_XAU_V4_Flex.pine (V10 Faz 0–9).
Includes: T1..T5, T6 Session Scalp, T7 T_CONT (IDM Sweep + LH/HL Trail), FR M2a Front-Run (0.35x ATR),
M1b PDHL Reaction Orderflow Conflict Guard (RVOL>=1.20), E1 Post-TP Cooldown (12b, T6-excl),
G1 Climax Guard, >2.5x ATR 2b Shock Cooldown, Struct Pool TP, +1.5R 2-Close Lock, and OB Magnet warnings.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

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
    QuantMetrics,
    TradePlanSummary,
    safe_float,
)


def _cq(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, i: int, d: int) -> float:
    rng = max(float(h[i] - l[i]), 1e-9)
    return float(c[i] - l[i]) / rng if d == 1 else float(h[i] - c[i]) / rng


def _tier_colors(tier: int, d: int) -> Tuple[str, str, str]:
    """Returns (entry_hex, tp1_hex, tp2_hex)."""
    if tier == 1:
        return ("#00bcd4", "#00bcd4", "#00e5ff") if d == 1 else ("#ab47bc", "#ab47bc", "#e040fb")
    if tier == 2:
        return ("#2962ff", "#089981", "#00e676")
    if tier == 3:
        return ("#ff9800", "#fb8c00", "#ffb74d")
    if tier == 4:
        return ("#fdd835", "#fbc02d", "#fff176")
    if tier == 5:
        return ("#e91e63", "#e91e63", "#ff4081")
    if tier == 6:
        return ("#26a69a", "#26a69a", "#00bfa5")
    if tier == 7:
        return ("#4dd0e1", "#00acc1", "#80deea")
    return ("#64ffda", "#1de9b6", "#a7ffeb")


def run_xau_v4_flex(feed: FeedResult, risk_pct: float = 1.0) -> dict:
    df = feed.df
    n = len(df)
    disp_start = feed.display_start_idx
    pack = compute_series_pack(df)
    o, h, l, c = pack["o"], pack["h"], pack["l"], pack["c"]
    atr, vol_ratio, rvol20, ker10 = pack["atr14"], pack["vol_ratio"], pack["rvol20"], pack["ker10"]
    m15_e20, m15_e50 = pack["ema20"], pack["ema50"]

    t_unix = df["time_unix"].values.astype(np.int64)
    ny_date = df["ny_date"].values.astype(np.int32)
    ny_hm = df["ny_hm"].values.astype(np.int32)
    ny_dow = df["ny_dow"].values.astype(np.int32)

    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)
    d1_adr14 = df["d1_adr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h4_atr14 = df["h4_atr14"].values.astype(np.float64)
    h4_slope = df["h4_e20_slope"].values.astype(np.float64)

    body_hi = np.maximum(o, c)
    body_lo = np.minimum(o, c)
    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    swp_lo12 = pd.Series(l).rolling(12).min().values
    swp_hi12 = pd.Series(h).rolling(12).max().values
    tight6_lo = pd.Series(l).rolling(6).min().values
    tight6_hi = pd.Series(h).rolling(6).max().values
    wick_h24 = pd.Series(h).shift(1).rolling(24).max().values
    wick_h48 = pd.Series(h).shift(1).rolling(48).max().values
    body_h24 = pd.Series(body_hi).shift(1).rolling(24).max().values
    body_h48 = pd.Series(body_hi).shift(1).rolling(48).max().values
    wick_l24 = pd.Series(l).shift(1).rolling(24).min().values
    wick_l48 = pd.Series(l).shift(1).rolling(48).min().values
    body_l24 = pd.Series(body_lo).shift(1).rolling(24).min().values
    body_l48 = pd.Series(body_lo).shift(1).rolling(48).min().values
    idm_lo4 = pd.Series(l).shift(1).rolling(4).min().values
    idm_hi4 = pd.Series(h).shift(1).rolling(4).max().values
    bear_pb4 = pd.Series((c < o).astype(np.int32)).shift(1).rolling(4).sum().values
    bull_pb4 = pd.Series((c > o).astype(np.int32)).shift(1).rolling(4).sum().values

    # Shock cooldown tracker (> 2.5x ATR for 2 bars)
    shock_until = -999

    # Day / Session / KZ tracking
    cur_date = -1
    day_start_bar = 0
    day_hi, day_lo = math.nan, math.nan

    kz_boxes: List[dict] = []  # {kind, start_bar, end_bar, top, bot, col_fill, col_bdr, lbl}
    cur_kz: Dict[int, Optional[dict]] = {0: None, 1: None, 2: None, 3: None}
    kz_hi: Dict[int, float] = {0: math.nan, 1: math.nan, 2: math.nan, 3: math.nan}
    kz_lo: Dict[int, float] = {0: math.nan, 1: math.nan, 2: math.nan, 3: math.nan}
    prev_kz_act = {0: False, 1: False, 2: False, 3: False}

    # FVG & OB state
    fvg_list: List[dict] = []
    ds_zones: List[dict] = []  # active zones
    ds_hist: List[dict] = []   # all zones for recent display
    ds_bull_tap, ds_bear_tap = -999, -999

    # Sweep / Shift / FVG states
    bull_swp_bar, bull_swp_lo, bull_shift_bar, bull_fvg_bar, bull_fvg_top = -999, math.nan, -999, -999, math.nan
    bear_swp_bar, bear_swp_hi, bear_shift_bar, bear_fvg_bar, bear_fvg_bot = -999, math.nan, -999, -999, math.nan
    bull_pdhl, bear_pdhl = False, False
    last_bull_swp_trig, last_bear_swp_trig = -999, -999
    clx_bull_bar, clx_bear_bar = -999, -999

    t5_pdh_swp, t5_pdl_swp, t5_fired_l, t5_fired_s = False, False, False, False
    t5_pdh_hi, t5_pdl_lo = math.nan, math.nan

    t6_prev_asia = False
    t6_acc_ah, t6_acc_al, t6_ah, t6_al = math.nan, math.nan, math.nan, math.nan
    t6_acc_lh, t6_acc_ll, t6_lh, t6_ll = math.nan, math.nan, math.nan, math.nan
    t6_b_swp, t6_b_lo, t6_b_shf, t6_b_fvg, t6_b_ft = -999, math.nan, -999, -999, math.nan
    t6_s_swp, t6_s_hi, t6_s_shf, t6_s_fvg, t6_s_fb = -999, math.nan, -999, -999, math.nan
    t6_last_b, t6_last_s = -999, -999

    of_bias, of_kind, of_anchor = 0, "NÖTR", ""
    of_pdl_tch, of_pdh_tch, of_pdl_acc, of_pdh_acc = -999, -999, -999, -999
    fr_b_ctx, fr_s_ctx, fr_last_b, fr_last_s = -999, -999, -999, -999
    tcont_last = -999
    tp_cd_until = {1: -999, -1: -999}

    markers: List[MarkerOverlay] = []

    # Active & historical Trade Plans
    plans_hist: List[dict] = []
    act: Optional[dict] = None

    last_diag = {
        "htf_bias": 0, "c2_sess": False, "bull_c3": False, "bear_c3": False,
        "bull_c5": False, "bear_c5": False, "bull_c6": False, "bear_c6": False,
        "bull_ob": False, "bear_ob": False, "of_bias": 0, "of_kind": "NÖTR",
        "day_hi": math.nan, "day_lo": math.nan, "sess_lbl": "OFF",
    }

    for i in range(n):
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        a = max(float(atr[i]), 1e-6)
        hm_i = int(ny_hm[i])
        d_i = int(ny_date[i])
        wkday = int(ny_dow[i]) < 5
        ti = int(t_unix[i])

        if abs(cl - op) >= 2.5 * a:
            shock_until = max(shock_until, i + 2)
        shock_blocked = i <= shock_until

        is_new_day = d_i != cur_date
        if is_new_day:
            cur_date = d_i
            day_start_bar = i
            day_hi, day_lo = hi, lo
            t5_pdh_swp = t5_pdl_swp = t5_fired_l = t5_fired_s = False
            t5_pdh_hi = t5_pdl_lo = math.nan
            t6_acc_lh = t6_acc_ll = t6_lh = t6_ll = math.nan
            of_bias, of_kind, of_anchor = 0, "NÖTR", ""
            of_pdl_tch = of_pdh_tch = of_pdl_acc = of_pdh_acc = -999
            fr_b_ctx = fr_s_ctx = -999
        else:
            day_hi = max(day_hi, hi)
            day_lo = min(day_lo, lo)

        # Killzones (Asia >= 20:00 NY, Lon 02-05, NY AM 08:30-11:30, NY PM 13:30-16:00)
        kz_flags = {
            0: hm_i >= 1200,
            1: 120 <= hm_i < 300,
            2: 510 <= hm_i < 690,
            3: 810 <= hm_i < 960,
        }
        kz_styles = {
            0: ("Asia", "rgba(156, 39, 176, 0.08)", "rgba(156, 39, 176, 0.35)", "#ce93d8"),
            1: ("London", "rgba(41, 98, 255, 0.08)", "rgba(41, 98, 255, 0.35)", "#64b5f6"),
            2: ("NY AM", "rgba(0, 150, 136, 0.08)", "rgba(0, 150, 136, 0.35)", "#4db6ac"),
            3: ("NY PM", "rgba(255, 152, 0, 0.08)", "rgba(255, 152, 0, 0.35)", "#ffb74d"),
        }
        for kid in range(4):
            act_k = kz_flags[kid]
            if act_k:
                if not prev_kz_act[kid]:
                    kz_hi[kid], kz_lo[kid] = hi, lo
                    lbl, fill, bdr, tc = kz_styles[kid]
                    kb = {"kind": "kz", "start_bar": i, "end_bar": i, "top": hi, "bot": lo, "fill": fill, "border": bdr, "label": lbl, "tc": tc}
                    cur_kz[kid] = kb
                    kz_boxes.append(kb)
                else:
                    kz_hi[kid] = max(kz_hi[kid], hi)
                    kz_lo[kid] = min(kz_lo[kid], lo)
                    if cur_kz[kid] is not None:
                        cur_kz[kid]["top"] = kz_hi[kid]
                        cur_kz[kid]["bot"] = kz_lo[kid]
                        cur_kz[kid]["end_bar"] = i
            prev_kz_act[kid] = act_k

        # Update Open / Pending Trade Plan BEFORE new trigger on bar i
        if act is not None and i > act["start_bar"]:
            freeze = False
            if not act["filled"]:
                touched_e = lo <= act["entry"] <= hi
                hit_sl_pre = (act["dir"] == 1 and lo <= act["sl"]) or (act["dir"] == -1 and hi >= act["sl"])
                hit_tp_pre = (act["tp1"] is not None) and ((act["dir"] == 1 and hi >= act["tp1"]) or (act["dir"] == -1 and lo <= act["tp1"]))
                if touched_e:
                    act["filled"] = True
                    act["fill_time"] = ti
                    act["status"] = "IN TRADE"
                    if hit_sl_pre:
                        act["status"] = "SL HIT"
                        act["result_r"] = -1.0
                        freeze = True
                elif hit_sl_pre:
                    act["status"] = "INVALID"
                    freeze = True
                elif hit_tp_pre:
                    act["status"] = "MISSED"
                    freeze = True
                elif act["is_lim"] and (i - act["start_bar"]) >= 24:
                    act["status"] = "EXPIRED"
                    freeze = True
            else:
                eff_sl = act["trail_sl"] if act["trail_sl"] is not None else (act["be_lock"] if act["lock_hit"] else act["sl"])
                if (act["dir"] == 1 and lo <= eff_sl) or (act["dir"] == -1 and hi >= eff_sl):
                    in_profit = act["lock_hit"] or (act["dir"] * (eff_sl - act["entry"]) > 0)
                    act["status"] = "TRAIL/LOCK ✓" if in_profit else "SL HIT"
                    act["result_r"] = round(act["dir"] * (eff_sl - act["entry"]) / max(act["risk_d"], 1e-6), 2) if in_profit else -1.0
                    if in_profit and act["tier_num"] != 6:
                        tp_cd_until[act["dir"]] = max(tp_cd_until[act["dir"]], i + 12)
                    freeze = True
                elif (not act["is_t7_trail"]) and (act["tp2"] is not None) and ((act["dir"] == 1 and hi >= act["tp2"]) or (act["dir"] == -1 and lo <= act["tp2"])):
                    act["status"] = f"{act['rr_tp2']:.1f}R HIT ★"
                    act["result_r"] = round(act["rr_tp2"], 2)
                    if act["tier_num"] != 6:
                        tp_cd_until[act["dir"]] = max(tp_cd_until[act["dir"]], i + 12)
                    freeze = True
                else:
                    if act["be_lock"] is not None and ((act["dir"] == 1 and cl >= act["be_lock"]) or (act["dir"] == -1 and cl <= act["be_lock"])):
                        act["be_cls_cnt"] += 1
                    hit_2r = (act["tp_2r"] is not None) and ((act["dir"] == 1 and hi >= act["tp_2r"]) or (act["dir"] == -1 and lo <= act["tp_2r"]))
                    hit_tp1 = (act["tp1"] is not None) and ((act["dir"] == 1 and hi >= act["tp1"]) or (act["dir"] == -1 and lo <= act["tp1"]))
                    if act["is_t7_trail"]:
                        act["seg_lo"] = min(act["seg_lo"], lo)
                        act["seg_hi"] = max(act["seg_hi"], hi)
                        if not act["lock_hit"] and (hit_2r or hit_tp1):
                            act["lock_hit"] = True
                            act["trail_sl"] = max(act["sl"], act["be_lock"]) if act["dir"] == 1 else min(act["sl"], act["be_lock"])
                            act["status"] = "2R ✓ · TRAIL +1.5R"
                            tp_cd_until[act["dir"]] = max(tp_cd_until[act["dir"]], i + 12)
                        if act["lock_hit"] and i >= 6:
                            if act["dir"] == 1 and not math.isnan(mss_hi[i]) and cl > float(mss_hi[i]):
                                cand_tr = act["seg_lo"] - 0.15 * a
                                if cand_tr > act["trail_sl"] and cand_tr < cl:
                                    act["trail_sl"] = cand_tr
                                    act["status"] = "T_CONT BOS TRAIL ✓"
                                act["seg_lo"] = lo
                            elif act["dir"] == -1 and not math.isnan(mss_lo[i]) and cl < float(mss_lo[i]):
                                cand_tr = act["seg_hi"] + 0.15 * a
                                if cand_tr < act["trail_sl"] and cand_tr > cl:
                                    act["trail_sl"] = cand_tr
                                    act["status"] = "T_CONT BOS TRAIL ✓"
                                act["seg_hi"] = hi
                    else:
                        if not act["lock_hit"] and act["be_cls_cnt"] >= 2:
                            act["lock_hit"] = True
                            act["status"] = "SL→+1.5R KİLİTLİ"
                        if not act["lock_hit"] and hit_tp1:
                            if act["tier_num"] != 6:
                                tp_cd_until[act["dir"]] = max(tp_cd_until[act["dir"]], i + 12)
                            act["status"] = "TP1 HIT · SWING"
                            act["result_r"] = round(act["rr_tp1"], 2)
                            if act["tier_num"] == 6:
                                freeze = True
            act["end_bar"] = i
            if freeze:
                act["active"] = False
                act = None

        # FVG tracking
        for fk in reversed(range(len(fvg_list))):
            fz = fvg_list[fk]
            mit = (fz["dir"] == 1 and lo <= fz["bot"]) or (fz["dir"] == -1 and hi >= fz["top"])
            if mit:
                fvg_list.pop(fk)
            else:
                fz["end_bar"] = i
        if i >= 3:
            if cl > op and (lo - float(h[i - 2])) >= 0.30 * a:
                fvg_list.append({"dir": 1, "start_bar": max(0, i - 2), "end_bar": i, "top": lo, "bot": float(h[i - 2])})
            elif cl < op and (float(l[i - 2]) - hi) >= 0.30 * a:
                fvg_list.append({"dir": -1, "start_bar": max(0, i - 2), "end_bar": i, "top": float(l[i - 2]), "bot": hi})
            while len(fvg_list) > 4:
                fvg_list.pop(0)

        # Demand / Supply OB tracking (ds_disp_atr = 0.75)
        if i >= 9 and not math.isnan(mss_hi[i]) and not math.isnan(mss_lo[i]):
            if cl > float(mss_hi[i]) and (cl - op) >= 0.75 * a:
                if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    z = {"dir": 1, "start_bar": i, "end_bar": i, "top": float(h[i - 1]), "bot": float(l[i - 1]), "active": True}
                    ds_zones.append(z)
                    ds_hist.append(z)
                elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    z = {"dir": 1, "start_bar": i, "end_bar": i, "top": float(h[i - 2]), "bot": float(l[i - 2]), "active": True}
                    ds_zones.append(z)
                    ds_hist.append(z)
                if sum(1 for z in ds_zones if z["dir"] == 1) > 4:
                    for idx_z, z in enumerate(ds_zones):
                        if z["dir"] == 1:
                            z["active"] = False
                            ds_zones.pop(idx_z)
                            break
            if cl < float(mss_lo[i]) and (op - cl) >= 0.75 * a:
                if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    z = {"dir": -1, "start_bar": i, "end_bar": i, "top": float(h[i - 1]), "bot": float(l[i - 1]), "active": True}
                    ds_zones.append(z)
                    ds_hist.append(z)
                elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    z = {"dir": -1, "start_bar": i, "end_bar": i, "top": float(h[i - 2]), "bot": float(l[i - 2]), "active": True}
                    ds_zones.append(z)
                    ds_hist.append(z)
                if sum(1 for z in ds_zones if z["dir"] == -1) > 4:
                    for idx_z, z in enumerate(ds_zones):
                        if z["dir"] == -1:
                            z["active"] = False
                            ds_zones.pop(idx_z)
                            break

        kept_ds = []
        for z in ds_zones:
            if (z["dir"] == 1 and cl < z["bot"]) or (z["dir"] == -1 and cl > z["top"]):
                z["active"] = False
                z["end_bar"] = i
                continue
            z["end_bar"] = i
            if lo <= z["top"] and hi >= z["bot"]:
                if z["dir"] == 1:
                    ds_bull_tap = i
                else:
                    ds_bear_tap = i
            kept_ds.append(z)
        ds_zones = kept_ds

        if i < 20:
            continue

        pdh_i, pdl_i = float(pdh[i]), float(pdl[i])
        bull_pdhl_hit = (not math.isnan(pdl_i)) and lo < pdl_i and cl > pdl_i
        bear_pdhl_hit = (not math.isnan(pdh_i)) and hi > pdh_i and cl < pdh_i
        if i >= disp_start:
            if bull_pdhl_hit:
                markers.append(MarkerOverlay(time=ti, position="belowBar", shape="arrowUp", color="#00e676", text="⚡ PDL SWEEP"))
            if bear_pdhl_hit:
                markers.append(MarkerOverlay(time=ti, position="aboveBar", shape="arrowDown", color="#ff5252", text="⚡ PDH SWEEP"))

        rng_i = max(hi - lo, 1e-9)
        bull_q60 = ((cl - lo) / rng_i) >= 0.60
        bear_q60 = ((hi - cl) / rng_i) >= 0.60

        # T6 Asia / Lon accumulation
        in_t6_asia = hm_i >= 1080 or hm_i < 120
        if in_t6_asia and not t6_prev_asia:
            t6_acc_ah, t6_acc_al = hi, lo
        elif in_t6_asia:
            t6_acc_ah = hi if math.isnan(t6_acc_ah) else max(t6_acc_ah, hi)
            t6_acc_al = lo if math.isnan(t6_acc_al) else min(t6_acc_al, lo)
        t6_prev_asia = in_t6_asia
        if 120 <= hm_i < 1080 and not math.isnan(t6_acc_ah):
            t6_ah, t6_al = t6_acc_ah, t6_acc_al
        if 120 <= hm_i < 300:
            t6_acc_lh = hi if math.isnan(t6_acc_lh) else max(t6_acc_lh, hi)
            t6_acc_ll = lo if math.isnan(t6_acc_ll) else min(t6_acc_ll, lo)
        if 300 <= hm_i < 1080 and not math.isnan(t6_acc_lh):
            t6_lh, t6_ll = t6_acc_lh, t6_acc_ll

        # Sweeps
        kz_alo, kz_llo, kz_nlo = kz_lo[0], kz_lo[1], kz_lo[2]
        kz_ahi, kz_lhi, kz_nhi = kz_hi[0], kz_hi[1], kz_hi[2]
        base_bull_swp = cl > op and (cl - op) >= 0.25 * a and (
            ((not kz_flags[0]) and not math.isnan(kz_alo) and lo < kz_alo and cl > kz_alo)
            or ((not kz_flags[1]) and not math.isnan(kz_llo) and lo < kz_llo and cl > kz_llo)
            or ((not kz_flags[2]) and not math.isnan(kz_nlo) and lo < kz_nlo and cl > kz_nlo)
            or bull_pdhl_hit
        )
        base_bear_swp = cl < op and (op - cl) >= 0.25 * a and (
            ((not kz_flags[0]) and not math.isnan(kz_ahi) and hi > kz_ahi and cl < kz_ahi)
            or ((not kz_flags[1]) and not math.isnan(kz_lhi) and hi > kz_lhi and cl < kz_lhi)
            or ((not kz_flags[2]) and not math.isnan(kz_nhi) and hi > kz_nhi and cl < kz_nhi)
            or bear_pdhl_hit
        )
        if base_bull_swp:
            bull_swp_bar, bull_swp_lo, bull_shift_bar, bull_fvg_bar, bull_fvg_top, bull_pdhl = i, lo, -999, -999, math.nan, bull_pdhl_hit
        if base_bear_swp:
            bear_swp_bar, bear_swp_hi, bear_shift_bar, bear_fvg_bar, bear_fvg_bot, bear_pdhl = i, hi, -999, -999, math.nan, bear_pdhl_hit

        if (i - bull_swp_bar) <= 12:
            if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= 0.35 * a and cl > float(mss_hi[i]):
                bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= 0.30 * a:
                bull_fvg_bar, bull_fvg_top = i, lo
        if (i - bear_swp_bar) <= 12:
            if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= 0.35 * a and cl < float(mss_lo[i]):
                bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= 0.30 * a:
                bear_fvg_bar, bear_fvg_bot = i, hi

        # T6 sweeps
        if cl > op and (cl - op) >= 0.20 * a and (((not math.isnan(t6_al)) and lo < t6_al and cl > t6_al) or ((not math.isnan(t6_ll)) and lo < t6_ll and cl > t6_ll)):
            t6_b_swp, t6_b_lo, t6_b_shf, t6_b_fvg, t6_b_ft = i, lo, -999, -999, math.nan
        if cl < op and (op - cl) >= 0.20 * a and (((not math.isnan(t6_ah)) and hi > t6_ah and cl < t6_ah) or ((not math.isnan(t6_lh)) and hi > t6_lh and cl < t6_lh)):
            t6_s_swp, t6_s_hi, t6_s_shf, t6_s_fvg, t6_s_fb = i, hi, -999, -999, math.nan
        if (i - t6_b_swp) <= 8:
            if t6_b_shf < t6_b_swp and cl > op and (cl - op) >= 0.30 * a and cl > float(mss_hi[i]) and bull_q60:
                t6_b_shf = i
            if cl > op and (lo - float(h[i - 2])) >= 0.20 * a:
                t6_b_fvg, t6_b_ft = i, lo
        if (i - t6_s_swp) <= 8:
            if t6_s_shf < t6_s_swp and cl < op and (op - cl) >= 0.30 * a and cl < float(mss_lo[i]) and bear_q60:
                t6_s_shf = i
            if cl < op and (float(l[i - 2]) - hi) >= 0.20 * a:
                t6_s_fvg, t6_s_fb = i, hi

        # T5 PDHL Reversal
        if bear_pdhl_hit:
            t5_pdh_swp = True
            t5_pdh_hi = hi if math.isnan(t5_pdh_hi) else max(t5_pdh_hi, hi)
        if t5_pdh_swp and not math.isnan(t5_pdh_hi) and cl > t5_pdh_hi:
            t5_pdh_swp, t5_pdh_hi = False, math.nan
        if bull_pdhl_hit:
            t5_pdl_swp = True
            t5_pdl_lo = lo if math.isnan(t5_pdl_lo) else min(t5_pdl_lo, lo)
        if t5_pdl_swp and not math.isnan(t5_pdl_lo) and cl < t5_pdl_lo:
            t5_pdl_swp, t5_pdl_lo = False, math.nan

        # G1 Climax guard
        b_wick_r = (min(op, cl) - lo) / rng_i
        s_wick_r = (hi - max(op, cl)) / rng_i
        if (hi - lo) >= 1.8 * a:
            if b_wick_r >= 0.40 and (bull_pdhl_hit or (not kz_flags[0] and not math.isnan(kz_alo) and lo < kz_alo and cl > kz_alo) or (not kz_flags[1] and not math.isnan(kz_llo) and lo < kz_llo and cl > kz_llo)):
                clx_bull_bar = i
            if s_wick_r >= 0.40 and (bear_pdhl_hit or (not kz_flags[0] and not math.isnan(kz_ahi) and hi > kz_ahi and cl < kz_ahi) or (not kz_flags[1] and not math.isnan(kz_lhi) and hi > kz_lhi and cl < kz_lhi)):
                clx_bear_bar = i

        # M1b PDHL Reaction Orderflow Bias (RVOL >= 1.20)
        of_vol_ok = float(rvol20[i]) >= 1.20
        of_b_disp = of_vol_ok and ((cl > op and (cl - op) >= 0.55 * a and bull_q60) or (cl > op and (lo - float(h[i - 2])) >= 0.30 * a))
        of_s_disp = of_vol_ok and ((cl < op and (op - cl) >= 0.55 * a and bear_q60) or (cl < op and (float(l[i - 2]) - hi) >= 0.30 * a))
        if not math.isnan(pdl_i) and lo < pdl_i:
            of_pdl_tch = i
        if not math.isnan(pdh_i) and hi > pdh_i:
            of_pdh_tch = i
        if of_pdl_acc == i - 1:
            if not math.isnan(pdl_i) and cl < pdl_i:
                of_bias, of_kind, of_anchor = -1, "PDL ACCEPT ▼", "PDL"
            of_pdl_acc = -999
        if of_pdh_acc == i - 1:
            if not math.isnan(pdh_i) and cl > pdh_i:
                of_bias, of_kind, of_anchor = 1, "PDH ACCEPT ▲", "PDH"
            of_pdh_acc = -999
        if not math.isnan(pdl_i) and 0 <= (i - of_pdl_tch) <= 2:
            if cl > op and cl > pdl_i and of_b_disp:
                of_bias, of_kind, of_anchor = 1, "PDL RECLAIM ▲", "PDL"
            elif lo < pdl_i and cl < pdl_i and cl < op and of_s_disp:
                of_pdl_acc = i
        if not math.isnan(pdh_i) and 0 <= (i - of_pdh_tch) <= 2:
            if cl < op and cl < pdh_i and of_s_disp:
                of_bias, of_kind, of_anchor = -1, "PDH RECLAIM ▼", "PDH"
            elif hi > pdh_i and cl > pdh_i and cl > op and of_b_disp:
                of_pdh_acc = i
        if of_bias != 0:
            flp_b = cl > op and (cl - op) >= 0.55 * a and bull_q60
            flp_s = cl < op and (op - cl) >= 0.55 * a and bear_q60
            if of_anchor == "PDL" and not math.isnan(pdl_i):
                if of_bias == 1 and flp_s and cl < pdl_i:
                    of_bias, of_kind = -1, "FLIP BEAR ▼"
                elif of_bias == -1 and flp_b and cl > pdl_i:
                    of_bias, of_kind = 1, "FLIP BULL ▲"
            elif of_anchor == "PDH" and not math.isnan(pdh_i):
                if of_bias == -1 and flp_b and cl > pdh_i:
                    of_bias, of_kind = 1, "FLIP BULL ▲"
                elif of_bias == 1 and flp_s and cl < pdh_i:
                    of_bias, of_kind = -1, "FLIP BEAR ▼"

        # M2a Near-Sweep Context (0.35x ATR)
        fr_tol = 0.35 * a
        if ((not math.isnan(pdl_i) and pdl_i <= lo <= pdl_i + fr_tol)
            or (not kz_flags[0] and not math.isnan(kz_alo) and kz_alo <= lo <= kz_alo + fr_tol)
            or (not kz_flags[1] and not math.isnan(kz_llo) and kz_llo <= lo <= kz_llo + fr_tol)):
            fr_b_ctx = i
        if ((not math.isnan(pdh_i) and pdh_i - fr_tol <= hi <= pdh_i)
            or (not kz_flags[0] and not math.isnan(kz_ahi) and kz_ahi - fr_tol <= hi <= kz_ahi)
            or (not kz_flags[1] and not math.isnan(kz_lhi) and kz_lhi - fr_tol <= hi <= kz_lhi)):
            fr_s_ctx = i

        # 4H HTF Bias
        hc, he20, he50 = float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i])
        htf_bias = 0
        if not (math.isnan(hc) or math.isnan(he20) or math.isnan(he50)):
            htf_bias = 1 if (he20 > he50 and hc > he50) else (-1 if (he20 < he50 and hc < he50) else 0)

        in_ldn = wkday and (120 <= hm_i < 300)
        in_ny_win = wkday and (510 <= hm_i < 780)
        c2_sess = in_ldn or in_ny_win
        t5_sess = wkday and (in_ldn or (510 <= hm_i < 840))
        t6_sess = wkday and (in_ldn or (495 <= hm_i < 720))
        sess_lbl = "LONDON" if in_ldn else ("NY AM" if 510 <= hm_i < 690 else ("NY PM" if 690 <= hm_i < 840 else "OFF"))

        bull_c3 = (i - bull_swp_bar) <= 12
        bear_c3 = (i - bear_swp_bar) <= 12
        bull_c5 = bull_c3 and bull_shift_bar >= bull_swp_bar
        bear_c5 = bear_c3 and bear_shift_bar >= bear_swp_bar
        bull_c6 = bull_c3 and bull_fvg_bar >= bull_swp_bar
        bear_c6 = bear_c3 and bear_fvg_bar >= bear_swp_bar
        bull_ob = (i - ds_bull_tap) <= 24
        bear_ob = (i - ds_bear_tap) <= 24

        last_diag = {
            "htf_bias": htf_bias, "c2_sess": c2_sess, "bull_c3": bull_c3, "bear_c3": bear_c3,
            "bull_c5": bull_c5, "bear_c5": bear_c5, "bull_c6": bull_c6, "bear_c6": bear_c6,
            "bull_ob": bull_ob, "bear_ob": bear_ob, "of_bias": of_bias, "of_kind": of_kind,
            "day_hi": day_hi, "day_lo": day_lo, "sess_lbl": sess_lbl,
        }

        # Evaluate Candidate Signals only if no active plan is currently open (non-overlapping matches portfolio parity)
        cand = None
        opp_b_clx = (i - clx_bear_bar) <= 6
        opp_s_clx = (i - clx_bull_bar) <= 6
        t3_chop_blk = (float(ker10[i]) < 0.25) or (float(vol_ratio[i]) < 0.80)
        pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan

        # 1) T1..T3 Primary (Long then Short)
        for d_s in (1, -1):
            if cand is not None:
                break
            c1 = (htf_bias == d_s)
            c3 = bull_c3 if d_s == 1 else bear_c3
            c5 = bull_c5 if d_s == 1 else bear_c5
            c6 = bull_c6 if d_s == 1 else bear_c6
            swp_b = bull_swp_bar if d_s == 1 else bear_swp_bar
            last_al = last_bull_swp_trig if d_s == 1 else last_bear_swp_trig
            opp_clx = opp_b_clx if d_s == 1 else opp_s_clx
            shf_b = bull_shift_bar if d_s == 1 else bear_shift_bar
            if not c1 or opp_clx or not c3 or not c5 or swp_b == last_al or not c2_sess:
                continue
            q_ok = _cq(o, h, l, c, shf_b, d_s) >= 0.60
            if not q_ok:
                continue
            if d_s == 1:
                has_fg = c6 and not math.isnan(bull_fvg_top)
                e_req = min(bull_fvg_top, cl) if has_fg else cl
                sl_anc = min(bull_swp_lo, float(swp_lo12[i]), float(tight6_lo[i]))
                raw_sl = sl_anc - 0.15 * a
                rd = max(e_req - raw_sl, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req - rd
                ind_r = ((sl_px - pdl_i) / rd) if (not math.isnan(pdl_i) and day_lo > pdl_i and pdl_i < sl_px) else math.inf
                ob_ok = bull_ob
                is_pdhl = bull_pdhl
            else:
                has_fg = c6 and not math.isnan(bear_fvg_bot)
                e_req = max(bear_fvg_bot, cl) if has_fg else cl
                sl_anc = max(bear_swp_hi, float(swp_hi12[i]), float(tight6_hi[i]))
                raw_sl = sl_anc + 0.15 * a
                rd = max(raw_sl - e_req, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req + rd
                ind_r = ((pdh_i - sl_px) / rd) if (not math.isnan(pdh_i) and day_hi < pdh_i and pdh_i > sl_px) else math.inf
                ob_ok = bear_ob
                is_pdhl = bear_pdhl

            if e_req <= 0 or (rd / e_req) > 0.015:
                continue

            tier_n, ent_kind, is_lim = 0, "FVG Edge", True
            if has_fg and ind_r > 1.5 and ob_ok:
                tier_n = 1
            elif has_fg and ind_r > 1.5:
                tier_n = 2
            elif (not has_fg) and (i - shf_b) >= 2 and not t3_chop_blk:
                ote50 = 0.5 * (sl_anc + cl)
                if is_pdhl and d_s == 1 and not math.isnan(pdl_i) and raw_sl < pdl_i < cl:
                    e_req, ent_kind = pdl_i, "PDL Limit"
                elif is_pdhl and d_s == -1 and not math.isnan(pdh_i) and cl < pdh_i < raw_sl:
                    e_req, ent_kind = pdh_i, "PDH Limit"
                else:
                    e_req, ent_kind = ote50, "OTE 50% Limit"
                rd = max(d_s * (e_req - raw_sl), max(0.60 * a, e_req * 0.0025))
                sl_px = e_req - d_s * rd
                ind_ok_c = True
                if d_s == 1 and not math.isnan(pdl_i) and day_lo > pdl_i and pdl_i < sl_px:
                    ind_ok_c = ((sl_px - pdl_i) / rd) > 1.5
                elif d_s == -1 and not math.isnan(pdh_i) and day_hi < pdh_i and pdh_i > sl_px:
                    ind_ok_c = ((pdh_i - sl_px) / rd) > 1.5
                pd_ok = True if math.isnan(pd_mid) else (e_req <= pd_mid if d_s == 1 else e_req >= pd_mid)
                if (rd / e_req) <= 0.015 and ind_ok_c and pd_ok:
                    tier_n = 3
            if tier_n > 0:
                cand = {"dir": d_s, "tier_num": tier_n, "tier_lbl": f"T{tier_n}", "entry": e_req, "sl": sl_px, "risk_d": rd, "is_lim": is_lim, "ent_kind": ent_kind, "swp_b": swp_b}

        # 2) T5 Daily PDH/PDL Reversal
        if cand is None and t5_sess and not shock_blocked:
            if t5_pdh_swp and not t5_fired_s and htf_bias != -1 and cl < op and (op - cl) >= 0.35 * a and cl < float(mss_lo[i]) and bear_q60 and (float(l[i - 2]) - hi) >= 0.30 * a:
                e_req = max(hi, cl)
                raw_sl = float(tight6_hi[i]) + 0.15 * a
                base_d = max(raw_sl - e_req, max(0.60 * a, e_req * 0.0025))
                if (base_d / e_req) <= 0.015:
                    rd = base_d * 0.65
                    cand = {"dir": -1, "tier_num": 5, "tier_lbl": "T5", "entry": e_req, "sl": e_req + rd, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge · %65 SL", "swp_b": i}
            elif t5_pdl_swp and not t5_fired_l and htf_bias != 1 and cl > op and (cl - op) >= 0.35 * a and cl > float(mss_hi[i]) and bull_q60 and (lo - float(h[i - 2])) >= 0.30 * a:
                e_req = min(lo, cl)
                raw_sl = float(tight6_lo[i]) - 0.15 * a
                base_d = max(e_req - raw_sl, max(0.60 * a, e_req * 0.0025))
                if (base_d / e_req) <= 0.015:
                    rd = base_d * 0.65
                    cand = {"dir": 1, "tier_num": 5, "tier_lbl": "T5", "entry": e_req, "sl": e_req - rd, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge · %65 SL", "swp_b": i}

        # 3) T6 Session H/L Scalp (0.12x ATR / 1.5R)
        if cand is None and t6_sess and not shock_blocked:
            if (i - t6_b_swp) <= 8 and t6_b_shf >= t6_b_swp and t6_b_fvg >= t6_b_swp and not math.isnan(t6_b_ft) and t6_b_swp != t6_last_b:
                e_req = min(t6_b_ft, cl)
                sl_px = t6_b_lo - 0.12 * a
                rd = e_req - sl_px
                if rd >= 0.30 * a and (rd / e_req) <= 0.012:
                    cand = {"dir": 1, "tier_num": 6, "tier_lbl": "T6", "entry": e_req, "sl": sl_px, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge · 1.5R", "swp_b": t6_b_swp}
            elif (i - t6_s_swp) <= 8 and t6_s_shf >= t6_s_swp and t6_s_fvg >= t6_s_swp and not math.isnan(t6_s_fb) and t6_s_swp != t6_last_s:
                e_req = max(t6_s_fb, cl)
                sl_px = t6_s_hi + 0.12 * a
                rd = sl_px - e_req
                if rd >= 0.30 * a and (rd / e_req) <= 0.012:
                    cand = {"dir": -1, "tier_num": 6, "tier_lbl": "T6", "entry": e_req, "sl": sl_px, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge · 1.5R", "swp_b": t6_s_swp}

        # 4) T7 T_CONT (C2 IDM Sweep + KER>=0.35 + ADR<75% + LH/HL Trail)
        if cand is None and act is None and c2_sess and float(ker10[i]) >= 0.35 and (i - tcont_last) >= 4:
            adr_i = float(d1_adr14[i])
            ha_i = float(h4_atr14[i])
            slp_i = float(h4_slope[i])
            if not math.isnan(adr_i) and adr_i > 1e-12 and (day_hi - day_lo) < 0.75 * adr_i and not math.isnan(ha_i) and ha_i > 1e-12 and abs(he20 - he50) >= 0.25 * ha_i:
                if hc > he20 > he50 and slp_i > 0 and cl > float(m15_e20[i]) and cl > float(m15_e50[i]) and float(bear_pb4[i]) >= 1 and cl > op and (cl - op) >= 0.40 * a and lo < float(idm_lo4[i]) and cl > float(idm_lo4[i]) and bull_q60:
                    raw_sl = min(lo, float(tight6_lo[i])) - 0.15 * a
                    rd = max(cl - raw_sl, max(0.60 * a, cl * 0.0025))
                    if (rd / cl) <= 0.015:
                        cand = {"dir": 1, "tier_num": 7, "tier_lbl": "T_CONT", "entry": cl, "sl": cl - rd, "risk_d": rd, "is_lim": False, "ent_kind": "IDM Sweep Close", "swp_b": i}
                elif hc < he20 < he50 and slp_i < 0 and cl < float(m15_e20[i]) and cl < float(m15_e50[i]) and float(bull_pb4[i]) >= 1 and cl < op and (op - cl) >= 0.40 * a and hi > float(idm_hi4[i]) and cl < float(idm_hi4[i]) and bear_q60:
                    raw_sl = max(hi, float(tight6_hi[i])) + 0.15 * a
                    rd = max(raw_sl - cl, max(0.60 * a, cl * 0.0025))
                    if (rd / cl) <= 0.015:
                        cand = {"dir": -1, "tier_num": 7, "tier_lbl": "T_CONT", "entry": cl, "sl": cl + rd, "risk_d": rd, "is_lim": False, "ent_kind": "IDM Sweep Close", "swp_b": i}

        # 5) FR (M2a Near-Sweep 0.35x ATR Front-Run)
        if cand is None and act is None and not shock_blocked and c2_sess:
            if htf_bias == 1 and not opp_b_clx and 0 <= (i - fr_b_ctx) <= 8 and fr_b_ctx != fr_last_b and cl > op and (cl - op) >= 0.55 * a and cl > float(mss_hi[i]) and bull_q60 and (lo - float(h[i - 2])) >= 0.35 * a:
                e_req = min(lo, cl)
                raw_sl = float(tight6_lo[i]) - 0.15 * a
                rd = max(e_req - raw_sl, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req - rd
                ind_ok = True if (math.isnan(pdl_i) or day_lo <= pdl_i or sl_px <= pdl_i) else ((sl_px - pdl_i) / rd) > 1.5
                if (rd / e_req) <= 0.015 and sl_px < cl and ind_ok:
                    cand = {"dir": 1, "tier_num": 8, "tier_lbl": "FR", "entry": e_req, "sl": sl_px, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge (FR 0.35)", "swp_b": fr_b_ctx}
            elif htf_bias == -1 and not opp_s_clx and 0 <= (i - fr_s_ctx) <= 8 and fr_s_ctx != fr_last_s and cl < op and (op - cl) >= 0.55 * a and cl < float(mss_lo[i]) and bear_q60 and (float(l[i - 2]) - hi) >= 0.35 * a:
                e_req = max(hi, cl)
                raw_sl = float(tight6_hi[i]) + 0.15 * a
                rd = max(raw_sl - e_req, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req + rd
                ind_ok = True if (math.isnan(pdh_i) or day_hi >= pdh_i or sl_px >= pdh_i) else ((pdh_i - sl_px) / rd) > 1.5
                if (rd / e_req) <= 0.015 and sl_px > cl and ind_ok:
                    cand = {"dir": -1, "tier_num": 8, "tier_lbl": "FR", "entry": e_req, "sl": sl_px, "risk_d": rd, "is_lim": True, "ent_kind": "FVG Edge (FR 0.35)", "swp_b": fr_s_ctx}

        # Apply V10 Shock guard (except T7), M1b PDHL Conflict Guard, and E1 Post-TP Cooldown
        if cand is not None:
            tn = cand["tier_num"]
            dr = cand["dir"]
            if tn != 7 and shock_blocked:
                cand = None
            elif tn not in (5, 6) and of_bias != 0 and of_bias != dr:
                cand = None
            elif i <= tp_cd_until[dr]:
                cand = None

        if cand is not None:
            tn = cand["tier_num"]
            dr = cand["dir"]
            if tn == 5:
                if dr == 1:
                    t5_fired_l = True
                else:
                    t5_fired_s = True
            elif tn == 6:
                if dr == 1:
                    t6_last_b = cand["swp_b"]
                else:
                    t6_last_s = cand["swp_b"]
            elif tn == 7:
                tcont_last = i
            elif tn == 8:
                if dr == 1:
                    fr_last_b = cand["swp_b"]
                else:
                    fr_last_s = cand["swp_b"]
            else:
                if dr == 1:
                    last_bull_swp_trig = cand["swp_b"]
                else:
                    last_bear_swp_trig = cand["swp_b"]

            e_px, sl_px, rd = float(cand["entry"]), float(cand["sl"]), float(cand["risk_d"])
            # Struct POOL TP resolution (1.50 - 3.00R)
            if tn == 6:
                rr_tp1, rr_tp2, tp1_tag = 1.50, 1.50, "T6 SCALP"
            elif tn == 7:
                rr_tp1, rr_tp2, tp1_tag = 2.00, 3.00, "2R LOCK (+1.5R)"
            else:
                lvls = (body_h24[i], body_h48[i], wick_h24[i], wick_h48[i], pdh_i) if dr == 1 else (body_l24[i], body_l48[i], wick_l24[i], wick_l48[i], pdl_i)
                best_rr = math.nan
                for lv in lvls:
                    if not math.isnan(lv):
                        rr_c = dr * (float(lv) - e_px) / rd
                        if 1.50 <= rr_c <= 3.00 and (math.isnan(best_rr) or rr_c < best_rr):
                            best_rr = rr_c
                rr_tp1 = min(best_rr, 3.00) if not math.isnan(best_rr) else 2.00
                rr_tp2 = max(3.00, rr_tp1)
                tp1_tag = "YAPISAL" if not math.isnan(best_rr) else "PROP TP"

            tp1_px = e_px + dr * rd * rr_tp1
            tp2_px = e_px + dr * rd * rr_tp2
            tp_2r_px = e_px + dr * rd * 2.00
            be_px = None if tn == 6 else (e_px + dr * rd * 1.50)

            # OB behind SL Magnet Check
            mag_warn = False
            for z in ds_zones:
                if z["dir"] == dr:
                    dist_r = ((sl_px - z["bot"]) / rd) if dr == 1 else ((z["top"] - sl_px) / rd)
                    if 0.0 < dist_r <= 1.50:
                        mag_warn = True
                        break

            imm_fill = (not cand["is_lim"]) or (lo <= e_px <= hi)
            eff_risk = risk_pct * 0.5 if (mag_warn or float(vol_ratio[i]) < 0.80 or float(vol_ratio[i]) > 1.60) else risk_pct
            sl_pct = (rd / e_px) * 100.0 if e_px > 0 else 0.0

            if act is not None:
                act["active"] = False

            uid = f"XAU_M15_{ti}_{cand['tier_lbl']}_{'L' if dr == 1 else 'S'}"
            plan_d = {
                "uid": uid, "start_bar": i, "end_bar": i, "timestamp": ti, "fill_time": ti if imm_fill else None,
                "dir": dr, "tier_num": tn, "tier_lbl": cand["tier_lbl"],
                "entry": e_px, "sl": sl_px, "be_lock": be_px, "tp1": tp1_px, "tp2": tp2_px, "tp_2r": tp_2r_px,
                "risk_d": rd, "sl_pct": sl_pct, "rr_tp1": rr_tp1, "rr_tp2": rr_tp2, "tp1_tag": tp1_tag,
                "is_lim": cand["is_lim"], "is_t7_trail": (tn == 7), "filled": imm_fill, "active": True,
                "lock_hit": False, "be_cls_cnt": 0, "trail_sl": None, "seg_lo": lo, "seg_hi": hi,
                "status": "IN TRADE" if imm_fill else "WAIT FILL", "result_r": 0.0,
                "sess_tag": sess_lbl, "ent_kind": cand["ent_kind"], "risk_pct": eff_risk,
                "notes": "⚠ SL Arkasi OB Miknatis (Yari Risk)" if mag_warn else "",
            }
            act = plan_d
            plans_hist.append(plan_d)

            if i >= disp_start:
                markers.append(
                    MarkerOverlay(
                        time=ti,
                        position="belowBar" if dr == 1 else "aboveBar",
                        shape="arrowUp" if dr == 1 else "arrowDown",
                        color=_tier_colors(tn, dr)[0],
                        text=f"{cand['tier_lbl']} {'▲' if dr == 1 else '▼'}",
                    )
                )

    # ── Build Display Payloads (Last `bars` Candles & Overlays) ──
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

    bar_sec = feed.bar_seconds
    last_t = int(t_unix[n - 1])
    boxes: List[BoxOverlay] = []
    lines: List[LineOverlay] = []

    def _bar_t(idx: int) -> int:
        clamped = max(disp_start, min(n - 1, idx))
        return int(t_unix[clamped])

    # 1) Killzones (recent overlapping display)
    for kidx, kb in enumerate(kz_boxes[-8:]):
        if kb["end_bar"] < disp_start:
            continue
        boxes.append(
            BoxOverlay(
                id=f"kz_{kidx}_{kb['start_bar']}",
                kind="kz",
                time1=_bar_t(kb["start_bar"]),
                time2=_bar_t(kb["end_bar"]),
                price1=round(kb["top"], 2),
                price2=round(kb["bot"], 2),
                fill=kb["fill"],
                border=kb["border"],
                label=kb["label"],
                text_color=kb["tc"],
            )
        )

    # 2) Demand / Supply OB & Recent FVG
    for zidx, z in enumerate(ds_hist[-10:]):
        if z["end_bar"] < disp_start:
            continue
        is_bull = z["dir"] == 1
        col_fill = "rgba(0, 188, 212, 0.14)" if is_bull else "rgba(171, 71, 188, 0.14)"
        col_bdr = "rgba(0, 188, 212, 0.65)" if is_bull else "rgba(171, 71, 188, 0.65)"
        if not z["active"]:
            col_fill = "rgba(120, 123, 134, 0.05)"
            col_bdr = "rgba(120, 123, 134, 0.25)"
        boxes.append(
            BoxOverlay(
                id=f"ob_{zidx}_{z['start_bar']}",
                kind="ob",
                time1=_bar_t(z["start_bar"]),
                time2=_bar_t(z["end_bar"]),
                price1=round(z["top"], 2),
                price2=round(z["bot"], 2),
                fill=col_fill,
                border=col_bdr,
                label="DEMAND" if is_bull else "SUPPLY",
                text_color="#00bcd4" if is_bull else "#ab47bc",
                extend_right_bars=4 if z["active"] else 0,
            )
        )

    for fidx, fz in enumerate(fvg_list):
        if fz["end_bar"] < disp_start:
            continue
        is_b = fz["dir"] == 1
        boxes.append(
            BoxOverlay(
                id=f"fvg_{fidx}_{fz['start_bar']}",
                kind="fvg",
                time1=_bar_t(fz["start_bar"]),
                time2=_bar_t(fz["end_bar"]),
                price1=round(fz["top"], 2),
                price2=round(fz["bot"], 2),
                fill="rgba(8, 153, 129, 0.12)" if is_b else "rgba(242, 54, 69, 0.12)",
                border="rgba(8, 153, 129, 0.50)" if is_b else "rgba(242, 54, 69, 0.50)",
                label="FVG",
                text_color="#089981" if is_b else "#f23645",
                extend_right_bars=4,
            )
        )

    # 3) PDH / PDL / PD 50% (EQ) Horizontal Levels
    cur_pdh, cur_pdl = safe_float(pdh[-1], math.nan), safe_float(pdl[-1], math.nan)
    t_day_l = _bar_t(day_start_bar)
    if not math.isnan(cur_pdh) and not math.isnan(cur_pdl):
        pd_mid_v = 0.5 * (cur_pdh + cur_pdl)
        lines.extend([
            LineOverlay(id="xau_pdh", kind="pdh", time1=t_day_l, time2=last_t, price=round(cur_pdh, 2), color="#9598a1", width=1, style="dotted", label="PDH", text_color="#9598a1", extend_right_bars=6),
            LineOverlay(id="xau_pdl", kind="pdl", time1=t_day_l, time2=last_t, price=round(cur_pdl, 2), color="#9598a1", width=1, style="dotted", label="PDL", text_color="#9598a1", extend_right_bars=6),
            LineOverlay(id="xau_pdmid", kind="pd_mid", time1=t_day_l, time2=last_t, price=round(pd_mid_v, 2), color="#ffb74d", width=1, style="dotted", label="PD 50% (EQ)", text_color="#ffb74d", extend_right_bars=6),
        ])

    # 4) Trade Plans (Last 10 inside display window + active)
    visible_plans = [p for p in plans_hist if p["end_bar"] >= disp_start or p["active"]][-10:]
    trade_summaries: List[TradePlanSummary] = []

    for p in visible_plans:
        pad = 6 if p["active"] else 0
        t1_b = _bar_t(p["start_bar"])
        t2_b = _bar_t(p["end_bar"])
        e_col, tp1_col, tp2_col = _tier_colors(p["tier_num"], p["dir"])
        e_px, sl_px, tp1_px, tp2_px = p["entry"], p["sl"], p["tp1"], p["tp2"]
        eff_be = p["trail_sl"] if p["trail_sl"] is not None else p["be_lock"]

        # Risk & Reward boxes
        boxes.append(
            BoxOverlay(
                id=f"{p['uid']}_rsk", kind="plan_risk", time1=t1_b, time2=t2_b,
                price1=round(max(e_px, sl_px), 2), price2=round(min(e_px, sl_px), 2),
                fill="rgba(242, 54, 69, 0.14)", border="rgba(242, 54, 69, 0.45)", extend_right_bars=pad,
            )
        )
        if tp1_px is not None:
            boxes.append(
                BoxOverlay(
                    id=f"{p['uid']}_rw1", kind="plan_reward", time1=t1_b, time2=t2_b,
                    price1=round(max(e_px, tp1_px), 2), price2=round(min(e_px, tp1_px), 2),
                    fill="rgba(8, 153, 129, 0.12)" if p["dir"] == 1 else "rgba(171, 71, 188, 0.12)",
                    border=tp1_col, extend_right_bars=pad,
                )
            )
        if tp1_px is not None and tp2_px is not None and abs(p["rr_tp2"] - p["rr_tp1"]) >= 0.25:
            boxes.append(
                BoxOverlay(
                    id=f"{p['uid']}_swg", kind="plan_swing", time1=t1_b, time2=t2_b,
                    price1=round(max(tp1_px, tp2_px), 2), price2=round(min(tp1_px, tp2_px), 2),
                    fill="rgba(0, 229, 255, 0.14)" if p["dir"] == 1 else "rgba(224, 64, 251, 0.14)",
                    border=tp2_col, label=f"{p['tier_lbl']} 2R–3R", text_color=tp2_col, extend_right_bars=pad,
                )
            )

        # Lines
        lines.append(LineOverlay(id=f"{p['uid']}_ent", kind="entry", time1=t1_b, time2=t2_b, price=round(e_px, 2), color=e_col, width=2, style="solid", label=f"ENTRY {e_px:.2f} [{p['tier_lbl']}]", text_color="#ffffff", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_sl", kind="sl", time1=t1_b, time2=t2_b, price=round(sl_px, 2), color="#f23645", width=2, style="solid", label=f"SL -{p['sl_pct']:.2f}% (%{p['risk_pct']:.1f} R)", text_color="#ffffff", extend_right_bars=pad))
        if eff_be is not None:
            be_lbl = f"TRAIL {eff_be:.2f}" if p["trail_sl"] is not None else "LOCK +1.5R"
            lines.append(LineOverlay(id=f"{p['uid']}_be", kind="be_lock", time1=t1_b, time2=t2_b, price=round(eff_be, 2), color="#ff9800", width=1, style="dashed", label=be_lbl, text_color="#000000", extend_right_bars=pad))
        if tp1_px is not None:
            lines.append(LineOverlay(id=f"{p['uid']}_tp1", kind="tp1", time1=t1_b, time2=t2_b, price=round(tp1_px, 2), color=tp1_col, width=1, style="dashed", label=f"{p['rr_tp1']:.2f}R ({p['tp1_tag']})", text_color="#ffffff", extend_right_bars=pad))
        if tp2_px is not None and abs(p["rr_tp2"] - p["rr_tp1"]) >= 0.25:
            lines.append(LineOverlay(id=f"{p['uid']}_tp2", kind="tp2", time1=t1_b, time2=t2_b, price=round(tp2_px, 2), color=tp2_col, width=2, style="solid", label=f"{p['rr_tp2']:.1f}R ★ (SWING)", text_color="#000000", extend_right_bars=pad))

        trade_summaries.append(
            TradePlanSummary(
                uid=p["uid"], timestamp=p["timestamp"], symbol="XAUUSD", tf="M15", engine="XAU V4 Flex (V10)",
                tier=p["tier_lbl"], direction=p["dir"], entry=round(e_px, 2), sl=round(sl_px, 2),
                be_lock=round(eff_be, 2) if eff_be is not None else None,
                tp1=round(tp1_px, 2) if tp1_px is not None else None,
                tp2=round(tp2_px, 2) if tp2_px is not None else None,
                sl_pct=round(p["sl_pct"], 2), rr_tp1=round(p["rr_tp1"], 2), rr_tp2=round(p["rr_tp2"], 2),
                risk_pct=round(p["risk_pct"], 2), status=p["status"], result_r=round(p["result_r"], 2),
                session_tag=p["sess_tag"], entry_kind=p["ent_kind"], notes=p["notes"],
            )
        )

    active_sum = next((s for s in reversed(trade_summaries) if act is not None and s.uid == act["uid"]), None)
    last_plan_sum = trade_summaries[-1] if trade_summaries else None

    bias_str = "BULL" if last_diag["htf_bias"] == 1 else ("BEAR" if last_diag["htf_bias"] == -1 else "FLAT")
    bias_tone = "bull" if last_diag["htf_bias"] == 1 else ("bear" if last_diag["htf_bias"] == -1 else "muted")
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
        pdhl_orderflow=str(last_diag["of_kind"]),
    )

    hud_rows = [
        HudRow(key="1. 4H HTF Bias", value=bias_str, tone=bias_tone),
        HudRow(key="2. Session (NY)", value=str(last_diag["sess_lbl"]), tone="bull" if last_diag["c2_sess"] else "muted"),
        HudRow(key="3. Aktif Kademe", value=f"{last_plan_sum.tier} ({'LONG' if last_plan_sum.direction==1 else 'SHORT'})" if last_plan_sum else "BEKLIYOR", tone="accent" if last_plan_sum else "muted"),
        HudRow(key="4. Vol / KER / ADR%", value=f"{q.vol_ratio:.2f}x · KER {q.ker10:.2f} · ADR %{q.adr_pct:.0f}", tone="warn" if q.vol_ratio < 0.8 or q.vol_ratio > 1.6 else "info"),
        HudRow(key="5. PDHL Orderflow", value=q.pdhl_orderflow, tone="bull" if last_diag["of_bias"] == 1 else ("bear" if last_diag["of_bias"] == -1 else "muted")),
        HudRow(key="6. Onerilen Risk", value=f"%{last_plan_sum.risk_pct:.2f} · SL -{last_plan_sum.sl_pct:.2f}%" if last_plan_sum else f"%{risk_pct:.2f} TAM", tone="info"),
        HudRow(key="7. Durum / Sure", value=(f"{last_plan_sum.status}" + (f" · {q.hold_hours:.1f}h BAYAT" if q.stale_3h_warning else "")) if last_plan_sum else "IDLE", tone="warn" if q.stale_3h_warning else ("bull" if last_plan_sum and ("HIT ★" in last_plan_sum.status or "LOCK" in last_plan_sum.status) else "info")),
    ]

    return {
        "candles": candles,
        "boxes": boxes,
        "lines": lines,
        "markers": markers,
        "trade_plans": trade_summaries,
        "active_plan": active_sum,
        "hud_title": "XAU V4 FLEX · V10",
        "hud_header_right": bias_str,
        "hud_rows": hud_rows,
        "quant": q,
        "ny_date": int(ny_date[-1]),
        "ny_hm": int(ny_hm[-1]),
    }
