# Tarih / Saat: 2026-12-17 18:20 (+03:00)
"""
V10 Birleşik Likidite Reaksiyonu, Seans Biası ve Sweep'siz Emir Toplama Araştırması (XAUUSD M15)
- Zero lookahead, $10,000 separate TRAIN (<=2023-12-31) & BLIND OOS (>=2024-01-01)
- Reference Baseline: Current V10 XAU M15 Live Stack (V10 + T_CONT C2 K35 ST + E1 T6-excl 12b)
- Modules:
  1) Post-PDHL Reaction Session Bias (V_DISP vs V_HYBRID, PDL_ONLY vs PDHL, M1a_OVERRIDE / M1b_CONFLICT / M1c_SOLO)
     + Solo breakdown of PDL_RECLAIM, PDL_ACCEPT, PDH_RECLAIM, PDH_ACCEPT
  2) Sweep-Free Orderflow (MSS Q60 >=0.55 ATR + FVG >=0.35 ATR):
     M2a_FRONTRUN (0.25/0.35 ATR), M2b_PDM_PDC (4H vs M1a), M2c_FAIL_SWING (4H vs M1a)
  3) Non-overlapping Portfolio Merge onto V10_LIVE + 0.5% Prop DD + 2021-2026 Annual Breakdown
Writes: v10_xau_liquidity_bias_report.md
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v10_xau_common import (  # noqa: E402
    V10Config,
    V10Signal,
    _resolve_struct_pool_rr,
    detect_session_rev_scalp,
    generate_v10_signals,
    load_v10_xau_bundle,
    merge_v10_signals,
)
from v10_xau_exhaustion_vreclaim import add_m15_emas  # noqa: E402
from v10_xau_tcont_swing_research import (  # noqa: E402
    TContConfig,
    TContSignal,
    detect_tcont_signals,
    merge_t1_to_t7,
    to_tcont_sigs,
)

REPORT_PATH = SCRIPT_DIR / "v10_xau_liquidity_bias_report.md"


def enrich_pdc_pdm(bundle: dict) -> dict:
    """Adds causal Prev Day Close (pdc = close[1] on D1) and PDM = 0.5*(pdh+pdl)."""
    d1 = pd.read_csv(DEFAULT_DATA_DIR / "XAUUSD_D1.csv")
    assert "close" in d1.columns, "XAUUSD_D1.csv missing 'close' column!"
    d1["d1_close_time"] = pd.to_datetime(d1["time"]) + pd.Timedelta(days=1)
    d1 = d1.rename(columns={"close": "pdc"})[["d1_close_time", "pdc"]].sort_values("d1_close_time")
    df = bundle["df"].merge(d1, on="d1_close_time", how="left")
    pdc_arr = df["pdc"].ffill().values.astype(np.float64)
    pdh_arr = bundle["pdh"]
    pdl_arr = bundle["pdl"]
    pdm_arr = np.where((~np.isnan(pdh_arr)) & (~np.isnan(pdl_arr)), 0.5 * (pdh_arr + pdl_arr), np.nan)
    bundle["pdc"] = pdc_arr
    bundle["pdm"] = pdm_arr
    return bundle


def compute_session_bias_arrays(bundle: dict, use_hybrid: bool, use_pdh: bool) -> Tuple[np.ndarray, List[str]]:
    """
    Causal Post-PDHL Reaction Session Bias per bar:
      bias[i] in {-1, 0, +1}, tag[i] in {"", "PDL_RECLAIM", "PDL_ACCEPT", "PDH_RECLAIM", "PDH_ACCEPT", "FLIP_BULL", "FLIP_BEAR"}
    """
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    atr = bundle["atr"]
    rvol20 = bundle["rvol20"]
    pdh = bundle["pdh"]
    pdl = bundle["pdl"]

    bias_arr = np.zeros(n, dtype=np.int32)
    tag_arr: List[str] = [""] * n

    cur_day = None
    sess_bias = 0
    sess_kind = ""
    anchor = ""
    pdl_tch = -999
    pdh_tch = -999
    pdl_acc_bar = -999
    pdh_acc_bar = -999

    for i in range(5, n):
        d_id = day_ids[i]
        if d_id != cur_day:
            cur_day = d_id
            sess_bias = 0
            sess_kind = ""
            anchor = ""
            pdl_tch = -999
            pdh_tch = -999
            pdl_acc_bar = -999
            pdh_acc_bar = -999

        a = float(atr[i])
        pdh_i = float(pdh[i])
        pdl_i = float(pdl[i])
        if a <= 1e-12 or math.isnan(a) or math.isnan(pdh_i) or math.isnan(pdl_i):
            bias_arr[i] = sess_bias
            tag_arr[i] = sess_kind
            continue

        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        vol_ok = True if not use_hybrid else (float(rvol20[i]) >= 1.20)

        bull_fvg = cl > op and (lo - float(h[i - 2])) >= 0.30 * a
        bear_fvg = cl < op and (float(l[i - 2]) - hi) >= 0.30 * a
        bull_disp = vol_ok and (((cl > op) and ((cl - op) >= 0.55 * a) and (_close_qual(o, h, l, c, i, 1) >= 0.60)) or bull_fvg)
        bear_disp = vol_ok and (((cl < op) and ((op - cl) >= 0.55 * a) and (_close_qual(o, h, l, c, i, -1) >= 0.60)) or bear_fvg)

        if lo < pdl_i:
            pdl_tch = i
        if hi > pdh_i:
            pdh_tch = i

        # 2-bar Acceptance checks (must confirm on bar right after break bar)
        if pdl_acc_bar == i - 1:
            if cl < pdl_i:
                sess_bias = -1
                sess_kind = "PDL_ACCEPT"
                anchor = "PDL"
            pdl_acc_bar = -999
        if use_pdh and pdh_acc_bar == i - 1:
            if cl > pdh_i:
                sess_bias = 1
                sess_kind = "PDH_ACCEPT"
                anchor = "PDH"
            pdh_acc_bar = -999

        # New reactions within 0..2 bars of PDHL touch
        if 0 <= (i - pdl_tch) <= 2:
            if cl > op and cl > pdl_i and bull_disp:
                sess_bias = 1
                sess_kind = "PDL_RECLAIM"
                anchor = "PDL"
            elif lo < pdl_i and cl < pdl_i and cl < op and bear_disp:
                pdl_acc_bar = i

        if use_pdh and 0 <= (i - pdh_tch) <= 2:
            if cl < op and cl < pdh_i and bear_disp:
                sess_bias = -1
                sess_kind = "PDH_RECLAIM"
                anchor = "PDH"
            elif hi > pdh_i and cl > pdh_i and cl > op and bull_disp:
                pdh_acc_bar = i

        # Flip Guard if anchored level breaks strongly in opposite direction
        if sess_bias != 0:
            strong_bull = cl > op and (cl - op) >= 0.55 * a and _close_qual(o, h, l, c, i, 1) >= 0.60
            strong_bear = cl < op and (op - cl) >= 0.55 * a and _close_qual(o, h, l, c, i, -1) >= 0.60
            if anchor == "PDL":
                if sess_bias == 1 and strong_bear and cl < pdl_i:
                    sess_bias = -1
                    sess_kind = "FLIP_BEAR"
                elif sess_bias == -1 and strong_bull and cl > pdl_i:
                    sess_bias = 1
                    sess_kind = "FLIP_BULL"
            elif anchor == "PDH":
                if sess_bias == -1 and strong_bull and cl > pdh_i:
                    sess_bias = 1
                    sess_kind = "FLIP_BULL"
                elif sess_bias == 1 and strong_bear and cl < pdh_i:
                    sess_bias = -1
                    sess_kind = "FLIP_BEAR"

        bias_arr[i] = sess_bias
        tag_arr[i] = sess_kind

    return bias_arr, tag_arr


def generate_v10_primary_with_bias_override(bundle: dict, bias_arr: np.ndarray) -> List[TContSignal]:
    """
    Runs V10 T1..T5 + T6 + T7(T_CONT) where sess_bias != 0 overrides lagging 4H bias for T1..T3 and T_CONT.
    """
    cfg = V10Config(
        name="V10_M1a_OVERRIDE", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    vol_ratio = bundle["vol_ratio"]
    ker10 = bundle["ker10"]
    h4_c, h4_e20, h4_e50 = bundle["h4_c"], bundle["h4_e20"], bundle["h4_e50"]
    pdh, pdl = bundle["pdh"], bundle["pdl"]
    d1_adr14 = bundle["d1_adr14"]
    m15_e20, m15_e50 = bundle["m15_e20"], bundle["m15_e50"]
    rec_bull_clx, rec_bear_clx = bundle["rec_bull_clx"], bundle["rec_bear_clx"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    ds_hi = pd.Series(h).shift(1).rolling(6).max().values
    ds_lo = pd.Series(l).shift(1).rolling(6).min().values
    swp_lo_win = pd.Series(l).rolling(6).min().values
    swp_hi_win = pd.Series(h).rolling(6).max().values
    tight_lo_win = pd.Series(l).rolling(6).min().values
    tight_hi_win = pd.Series(h).rolling(6).max().values
    idm_lo = pd.Series(l).shift(1).rolling(4).min().values
    idm_hi = pd.Series(h).shift(1).rolling(4).max().values
    bear_pb = pd.Series((c < o).astype(np.int32)).shift(1).rolling(4).sum().values
    bull_pb = pd.Series((c > o).astype(np.int32)).shift(1).rolling(4).sum().values

    a_s0, a_s1 = MT5_PROFILE.asia_range
    l_s0, l_s1 = MT5_PROFILE.lon_range
    lon_w, ny_w = MT5_PROFILE.lon_win, MT5_PROFILE.ny_win

    cur_date = None
    day_hi, day_lo = math.nan, math.nan
    acc_ah, acc_al, asia_h, asia_l = math.nan, math.nan, math.nan, math.nan
    acc_lh, acc_ll, lon_h, lon_l = math.nan, math.nan, math.nan, math.nan
    bull_swp_bar, bull_swp_low, bull_shift_bar, bull_fvg_bar, bull_fvg_top = -999, math.nan, -999, -999, math.nan
    bear_swp_bar, bear_swp_high, bear_shift_bar, bear_fvg_bar, bear_fvg_bot = -999, math.nan, -999, -999, math.nan
    is_bull_pdhl = False
    is_bear_pdhl = False
    ds_zones: List[List[object]] = []
    ds_bull_tap_bar, ds_bear_tap_bar = -999, -999
    seen_keys = set()
    prim: List[TContSignal] = []

    for i in range(20, n - 2):
        d_id = day_ids[i]
        hm_i = int(hm[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        if d_id != cur_date:
            cur_date = d_id
            day_hi, day_lo = hi, lo
            acc_ah, acc_al, asia_h, asia_l = math.nan, math.nan, math.nan, math.nan
            acc_lh, acc_ll, lon_h, lon_l = math.nan, math.nan, math.nan, math.nan
        else:
            day_hi = max(day_hi, hi)
            day_lo = min(day_lo, lo)
        if hm_i >= a_s1 and not math.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm_i >= l_s1 and not math.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll
        if a_s0 <= hm_i < a_s1:
            acc_ah = hi if math.isnan(acc_ah) else max(acc_ah, hi)
            acc_al = lo if math.isnan(acc_al) else min(acc_al, lo)
        elif l_s0 <= hm_i < l_s1:
            acc_lh = hi if math.isnan(acc_lh) else max(acc_lh, hi)
            acc_ll = lo if math.isnan(acc_ll) else min(acc_ll, lo)

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
            continue

        if cl > float(ds_hi[i]) and (cl - op) >= a * 0.75:
            if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                ds_zones.append([1, float(h[i - 1]), float(l[i - 1])])
            elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                ds_zones.append([1, float(h[i - 2]), float(l[i - 2])])
            if sum(1 for z in ds_zones if z[0] == 1) > 4:
                for idx_z, z in enumerate(ds_zones):
                    if z[0] == 1:
                        ds_zones.pop(idx_z)
                        break
        if cl < float(ds_lo[i]) and (op - cl) >= a * 0.75:
            if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                ds_zones.append([-1, float(h[i - 1]), float(l[i - 1])])
            elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                ds_zones.append([-1, float(h[i - 2]), float(l[i - 2])])
            if sum(1 for z in ds_zones if z[0] == -1) > 4:
                for idx_z, z in enumerate(ds_zones):
                    if z[0] == -1:
                        ds_zones.pop(idx_z)
                        break
        kept = []
        for z in ds_zones:
            zd, zt, zb = int(z[0]), float(z[1]), float(z[2])
            if (zd == 1 and cl < zb) or (zd == -1 and cl > zt):
                continue
            if lo <= zt and hi >= zb:
                if zd == 1:
                    ds_bull_tap_bar = i
                else:
                    ds_bear_tap_bar = i
            kept.append(z)
        ds_zones = kept

        if wd[i] >= 5:
            continue
        pdh_i, pdl_i = float(pdh[i]), float(pdl[i])
        if cl > op and (cl - op) >= a * 0.25:
            ph = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
            ah = (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
            lh = (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
            if ph or ah or lh:
                bull_swp_bar, bull_swp_low, bull_shift_bar, bull_fvg_bar, bull_fvg_top, is_bull_pdhl = i, lo, -999, -999, math.nan, ph
        if cl < op and (op - cl) >= a * 0.25:
            ph = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)
            ah = (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
            lh = (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
            if ph or ah or lh:
                bear_swp_bar, bear_swp_high, bear_shift_bar, bear_fvg_bar, bear_fvg_bot, is_bear_pdhl = i, hi, -999, -999, math.nan, ph

        if (i - bull_swp_bar) <= 12:
            if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                bull_fvg_bar, bull_fvg_top = i, lo
        if (i - bear_swp_bar) <= 12:
            if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                bear_fvg_bar, bear_fvg_bot = i, hi

        bull_ready = (i - bull_swp_bar) <= 12 and bull_shift_bar >= bull_swp_bar
        bear_ready = (i - bear_swp_bar) <= 12 and bear_shift_bar >= bear_swp_bar
        if not (bull_ready or bear_ready):
            continue
        in_lon = lon_w[0] <= hm_i < lon_w[1]
        in_ny = ny_w[0] <= hm_i < ny_w[1]
        if not (in_lon or in_ny):
            continue
        sess_tag = 2 if in_ny else 1
        pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan
        pdl_unt = day_lo > pdl_i
        pdh_unt = day_hi < pdh_i

        # Active bias = sess_bias if non-zero, else 4H bias
        sb_i = int(bias_arr[i])
        eff_htf_bias = sb_i if sb_i != 0 else _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))

        for d_sign in (1, -1):
            if (d_sign == 1 and not bull_ready) or (d_sign == -1 and not bear_ready):
                continue
            swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
            if (d_sign, swp_b) in seen_keys:
                continue
            shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
            fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
            if _close_qual(o, h, l, c, shift_b, d_sign) < 0.60:
                continue
            if (d_sign == 1 and bool(rec_bear_clx[i])) or (d_sign == -1 and bool(rec_bull_clx[i])):
                continue
            rel = _relation(d_sign, eff_htf_bias)
            if rel != "ALIGNED":
                continue

            if d_sign == 1:
                has_fvg = fvg_b >= swp_b and not math.isnan(bull_fvg_top)
                e_edge = min(bull_fvg_top, cl) if has_fvg else None
                e_ref = e_edge if e_edge is not None else cl
                sl_anc = min(min(bull_swp_low, float(swp_lo_win[i])), float(tight_lo_win[i]))
                raw_sl = sl_anc - 0.15 * a
                rd = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                sl_px = e_ref - rd
                if e_ref <= 0 or (rd / e_ref) > 0.015 or sl_px >= cl:
                    continue
                ind_r = float((sl_px - pdl_i) / rd) if (pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_px) else math.inf
                ob_ok = (i - ds_bull_tap_bar) <= 24
                is_pdhl = is_bull_pdhl
            else:
                has_fvg = fvg_b >= swp_b and not math.isnan(bear_fvg_bot)
                e_edge = max(bear_fvg_bot, cl) if has_fvg else None
                e_ref = e_edge if e_edge is not None else cl
                sl_anc = max(max(bear_swp_high, float(swp_hi_win[i])), float(tight_hi_win[i]))
                raw_sl = sl_anc + 0.15 * a
                rd = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                sl_px = e_ref + rd
                if e_ref <= 0 or (rd / e_ref) > 0.015 or sl_px <= cl:
                    continue
                ind_r = float((pdh_i - sl_px) / rd) if (pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_px) else math.inf
                ob_ok = (i - ds_bear_tap_bar) <= 24
                is_pdhl = is_bear_pdhl

            tier, req, sl_f = 0, None, sl_px
            if has_fvg and ind_r > 1.5 and ob_ok and e_edge is not None:
                tier, req = 1, e_edge
            elif has_fvg and ind_r > 1.5 and e_edge is not None:
                tier, req = 2, e_edge
            elif (not has_fvg) and (i - shift_b) >= 2:
                ote50 = 0.5 * (sl_anc + cl)
                if is_pdhl and d_sign == 1 and not math.isnan(pdl_i) and pdl_i < cl and pdl_i > raw_sl:
                    cand_e = pdl_i
                elif is_pdhl and d_sign == -1 and not math.isnan(pdh_i) and pdh_i > cl and pdh_i < raw_sl:
                    cand_e = pdh_i
                else:
                    cand_e = ote50
                rd_c = max(d_sign * (cand_e - raw_sl), max(0.60 * a, cand_e * 0.0025))
                if cand_e > 0 and (rd_c / cand_e) <= 0.015:
                    sl_c = cand_e - d_sign * rd_c
                    ind_ok_c = True
                    if d_sign == 1 and pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_c:
                        ind_ok_c = ((sl_c - pdl_i) / rd_c) > 1.5
                    elif d_sign == -1 and pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_c:
                        ind_ok_c = ((pdh_i - sl_c) / rd_c) > 1.5
                    pd_ok_c = True if math.isnan(pd_mid) else (cand_e <= pd_mid if d_sign == 1 else cand_e >= pd_mid)
                    if ind_ok_c and pd_ok_c:
                        tier, req, sl_f = 3, cand_e, sl_c
            if tier == 0 or req is None:
                continue
            ker_v = float(ker10[i]) if not math.isnan(ker10[i]) else 1.0
            if tier == 3 and (ker_v < 0.25 or float(vol_ratio[i]) < 0.80):
                continue
            seen_keys.add((d_sign, swp_b))
            prim.append(TContSignal(
                bar=i, direction=d_sign, entry_req=float(req), is_limit=True,
                sl_px=float(sl_f), tier=tier, sess_tag=sess_tag, exit_mode="POOL", lim_bars=24, eod_hm=22 * 60 + 30,
            ))

    # T5 & T6 stay unmodified
    t56 = [s for s in merge_v10_signals(
        generate_v10_signals(bundle, V10Config(name="T5ONLY", t5_only=True)),
        detect_session_rev_scalp(bundle, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC"),
    )]
    t56_tc = to_tcont_sigs(t56)

    # T_CONT with sess_bias override on direction (still requires M15 EMA align + KER>=0.35 + ADR<0.75)
    t7_list: List[TContSignal] = []
    cur_d2, dhi2, dlo2, last_t7 = None, math.nan, math.nan, -999
    for i in range(55, n - 2):
        did = day_ids[i]
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        if did != cur_d2:
            cur_d2, dhi2, dlo2 = did, hi, lo
        else:
            dhi2, dlo2 = max(dhi2, hi), min(dlo2, lo)
        if wd[i] >= 5:
            continue
        hm_i = int(hm[i])
        if not (lon_w[0] <= hm_i < lon_w[1] or ny_w[0] <= hm_i < ny_w[1]):
            continue
        a = float(atr[i])
        if a <= 0 or math.isnan(a):
            continue
        if (float(ker10[i]) if not math.isnan(ker10[i]) else 0.0) < 0.35:
            continue
        adr_i = float(d1_adr14[i])
        if adr_i <= 1e-12 or (dhi2 - dlo2) >= 0.75 * adr_i or (i - last_t7) < 4:
            continue
        sb_i = int(bias_arr[i])
        td = 0
        if sb_i != 0:
            if sb_i == 1 and cl > float(m15_e20[i]) and cl > float(m15_e50[i]):
                td = 1
            elif sb_i == -1 and cl < float(m15_e20[i]) and cl < float(m15_e50[i]):
                td = -1
        else:
            h4_a = float(bundle["h4_atr14"][i])
            if h4_a > 1e-12 and abs(float(h4_e20[i]) - float(h4_e50[i])) >= 0.25 * h4_a:
                if float(h4_c[i]) > float(h4_e20[i]) > float(h4_e50[i]) and float(bundle["h4_e20_slope"][i]) > 0 and cl > float(m15_e20[i]) and cl > float(m15_e50[i]):
                    td = 1
                elif float(h4_c[i]) < float(h4_e20[i]) < float(h4_e50[i]) and float(bundle["h4_e20_slope"][i]) < 0 and cl < float(m15_e20[i]) and cl < float(m15_e50[i]):
                    td = -1
        if td == 0:
            continue
        if td == 1 and float(bear_pb[i]) >= 1 and cl > op and (cl - op) >= 0.40 * a and lo < float(idm_lo[i]) and cl > float(idm_lo[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            anc = min(lo, float(tight_lo_win[i])) - 0.15 * a
            rd = max(cl - anc, max(0.60 * a, cl * 0.0025))
            if rd / cl <= 0.015:
                last_t7 = i
                t7_list.append(TContSignal(bar=i, direction=1, entry_req=cl, is_limit=False, sl_px=cl - rd, tier=7, sess_tag=2 if hm_i >= ny_w[0] else 1, exit_mode="STRUCT_TRAIL", lim_bars=8, eod_hm=23 * 60))
        elif td == -1 and float(bull_pb[i]) >= 1 and cl < op and (op - cl) >= 0.40 * a and hi > float(idm_hi[i]) and cl < float(idm_hi[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            anc = max(hi, float(tight_hi_win[i])) + 0.15 * a
            rd = max(anc - cl, max(0.60 * a, cl * 0.0025))
            if rd / cl <= 0.015:
                last_t7 = i
                t7_list.append(TContSignal(bar=i, direction=-1, entry_req=cl, is_limit=False, sl_px=cl + rd, tier=7, sess_tag=2 if hm_i >= ny_w[0] else 1, exit_mode="STRUCT_TRAIL", lim_bars=8, eod_hm=23 * 60))

    return merge_t1_to_t7(merge_t1_to_t7(prim, t56_tc), t7_list)


def detect_m1c_solo_signals(
    bundle: dict,
    bias_arr: np.ndarray,
    tag_arr: List[str],
    entry_mode: str = "RET_EDGE",   # RET_EDGE | BOS_FVG
    exit_mode: str = "POOL",        # POOL | STRUCT_TRAIL
    filter_tag: Optional[str] = None,
) -> List[TContSignal]:
    """Modül 1c Solo signals triggered once per session reaction (or BOS+FVG in sess_bias direction)."""
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm, wd, atr = bundle["hm"], bundle["wd"], bundle["atr"]
    pdh, pdl = bundle["pdh"], bundle["pdl"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    sl6_lo = pd.Series(l).rolling(6).min().values
    sl6_hi = pd.Series(h).rolling(6).max().values

    lon_w, ny_w = MT5_PROFILE.lon_win, MT5_PROFILE.ny_win
    out: List[TContSignal] = []
    seen_day_dir = set()

    for i in range(20, n - 2):
        if wd[i] >= 5:
            continue
        hm_i = int(hm[i])
        if not (lon_w[0] <= hm_i < lon_w[1] or ny_w[0] <= hm_i < ny_w[1]):
            continue
        sb = int(bias_arr[i])
        tg = tag_arr[i]
        if sb == 0 or tg == "":
            continue
        if filter_tag is not None and tg != filter_tag:
            continue

        a = float(atr[i])
        if a <= 1e-12 or math.isnan(a):
            continue
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        d_id = day_ids[i]
        key = (d_id, sb, tg if filter_tag else "ANY")
        if key in seen_day_dir:
            continue

        pdh_i, pdl_i = float(pdh[i]), float(pdl[i])
        if entry_mode == "RET_EDGE":
            # Wait for newly confirmed or first active session bar with valid retest / FVG edge
            prev_sb = int(bias_arr[i - 1])
            prev_tg = tag_arr[i - 1]
            # Trigger on reaction bar or first session bar carrying that bias
            if sb == 1:
                if (lo - float(h[i - 2])) >= 0.30 * a and cl > op:
                    e_req = min(lo, cl)
                elif not math.isnan(pdl_i) and cl > pdl_i and (cl - pdl_i) <= 1.2 * a:
                    e_req = pdl_i
                elif prev_sb == 1 and prev_tg == tg and i > 0:
                    e_req = 0.5 * (min(lo, float(l[i - 1])) + cl)
                else:
                    e_req = 0.5 * (lo + cl)
                anc = float(sl6_lo[i]) - 0.15 * a
                rd = max(e_req - anc, max(0.60 * a, e_req * 0.0025))
            else:
                if (float(l[i - 2]) - hi) >= 0.30 * a and cl < op:
                    e_req = max(hi, cl)
                elif not math.isnan(pdh_i) and cl < pdh_i and (pdh_i - cl) <= 1.2 * a:
                    e_req = pdh_i
                elif prev_sb == -1 and prev_tg == tg and i > 0:
                    e_req = 0.5 * (max(hi, float(h[i - 1])) + cl)
                else:
                    e_req = 0.5 * (hi + cl)
                anc = float(sl6_hi[i]) + 0.15 * a
                rd = max(anc - e_req, max(0.60 * a, e_req * 0.0025))
        else:
            # BOS + FVG in sess_bias direction
            if sb == 1:
                if not (cl > op and (cl - op) >= 0.45 * a and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60 and (lo - float(h[i - 2])) >= 0.30 * a):
                    continue
                e_req = min(lo, cl)
                anc = float(sl6_lo[i]) - 0.15 * a
                rd = max(e_req - anc, max(0.60 * a, e_req * 0.0025))
            else:
                if not (cl < op and (op - cl) >= 0.45 * a and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60 and (float(l[i - 2]) - hi) >= 0.30 * a):
                    continue
                e_req = max(hi, cl)
                anc = float(sl6_hi[i]) + 0.15 * a
                rd = max(anc - e_req, max(0.60 * a, e_req * 0.0025))

        if e_req <= 0 or (rd / e_req) > 0.015:
            continue
        sl_px = e_req - sb * rd
        seen_day_dir.add(key)
        out.append(TContSignal(
            bar=i, direction=sb, entry_req=float(e_req), is_limit=True, sl_px=float(sl_px),
            tier=8, sess_tag=2 if hm_i >= ny_w[0] else 1, exit_mode=exit_mode, lim_bars=12, eod_hm=23 * 60 + 30,
        ))
    return out


def detect_mod2_signals(
    bundle: dict,
    kind: str,                 # M2a_025 | M2a_035 | M2b_PDM_PDC | M2c_FAIL_SWING
    bias_mode: str = "4H",     # 4H | M1a_OVERRIDE
    bias_arr: Optional[np.ndarray] = None,
) -> List[TContSignal]:
    """
    Modül 2: Sweep-Free Orderflow setups with strict impulse threshold:
      MSS(Q60 >= 0.60, body >= 0.55 * ATR14) + mandatory fresh FVG >= 0.35 * ATR14
      Limit at FVG Edge, 6-bar SL +/- 0.15x ATR, Struct POOL TP, EOD 22:30 MT5.
    """
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm, wd, atr = bundle["hm"], bundle["wd"], bundle["atr"]
    h4_c, h4_e20, h4_e50 = bundle["h4_c"], bundle["h4_e20"], bundle["h4_e50"]
    pdh, pdl, pdm, pdc = bundle["pdh"], bundle["pdl"], bundle["pdm"], bundle["pdc"]
    rec_bull_clx, rec_bear_clx = bundle["rec_bull_clx"], bundle["rec_bear_clx"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    sl6_lo = pd.Series(l).rolling(6).min().values
    sl6_hi = pd.Series(h).rolling(6).max().values

    a_s0, a_s1 = MT5_PROFILE.asia_range
    l_s0, l_s1 = MT5_PROFILE.lon_range
    lon_w, ny_w = MT5_PROFILE.lon_win, MT5_PROFILE.ny_win

    cur_date = None
    day_hi, day_lo = math.nan, math.nan
    acc_ah, acc_al, asia_h, asia_l = math.nan, math.nan, math.nan, math.nan
    acc_lh, acc_ll, lon_h, lon_l = math.nan, math.nan, math.nan, math.nan

    # Context trackers
    bull_ctx_bar, bear_ctx_bar = -999, -999
    # Failure swing intraday 3-bar pivot tracking
    last_piv_lo, last_piv_lo_bar, inter_hi_since_lo = math.nan, -999, math.nan
    last_piv_hi, last_piv_hi_bar, inter_lo_since_hi = math.nan, -999, math.nan
    fs_bull_bar, fs_bull_brk_lvl = -999, math.nan
    fs_bear_bar, fs_bear_brk_lvl = -999, math.nan

    seen_ctx = set()
    out: List[TContSignal] = []

    tol = 0.25 if kind == "M2a_025" else (0.35 if kind == "M2a_035" else 0.25)

    for i in range(20, n - 2):
        d_id = day_ids[i]
        hm_i = int(hm[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        if d_id != cur_date:
            cur_date = d_id
            day_hi, day_lo = hi, lo
            acc_ah, acc_al, asia_h, asia_l = math.nan, math.nan, math.nan, math.nan
            acc_lh, acc_ll, lon_h, lon_l = math.nan, math.nan, math.nan, math.nan
            bull_ctx_bar, bear_ctx_bar = -999, -999
            last_piv_lo, last_piv_lo_bar, inter_hi_since_lo = math.nan, -999, math.nan
            last_piv_hi, last_piv_hi_bar, inter_lo_since_hi = math.nan, -999, math.nan
            fs_bull_bar, fs_bear_bar = -999, -999
        else:
            day_hi = max(day_hi, hi)
            day_lo = min(day_lo, lo)

        if hm_i >= a_s1 and not math.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm_i >= l_s1 and not math.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll
        if a_s0 <= hm_i < a_s1:
            acc_ah = hi if math.isnan(acc_ah) else max(acc_ah, hi)
            acc_al = lo if math.isnan(acc_al) else min(acc_al, lo)
        elif l_s0 <= hm_i < l_s1:
            acc_lh = hi if math.isnan(acc_lh) else max(acc_lh, hi)
            acc_ll = lo if math.isnan(acc_ll) else min(acc_ll, lo)

        a = float(atr[i])
        if a <= 1e-12 or math.isnan(a):
            continue

        pdh_i, pdl_i = float(pdh[i]), float(pdl[i])
        pdm_i, pdc_i = float(pdm[i]), float(pdc[i])

        if kind in ("M2a_025", "M2a_035"):
            # Near-sweep support without piercing (lvl <= lo <= lvl + tol*a)
            for lvl in (pdl_i, asia_l, lon_l):
                if not math.isnan(lvl) and lvl <= lo <= lvl + tol * a:
                    bull_ctx_bar = i
            for lvl in (pdh_i, asia_h, lon_h):
                if not math.isnan(lvl) and lvl - tol * a <= hi <= lvl:
                    bear_ctx_bar = i
        elif kind == "M2b_PDM_PDC":
            for lvl in (pdm_i, pdc_i):
                if not math.isnan(lvl) and lo <= lvl + 0.25 * a and hi >= lvl - 0.25 * a:
                    bull_ctx_bar = i
                    bear_ctx_bar = i
        elif kind == "M2c_FAIL_SWING":
            # Track causal 3-bar confirmed intraday pivot at bar i-1 (known once bar i closes)
            if not math.isnan(last_piv_lo):
                inter_hi_since_lo = hi if math.isnan(inter_hi_since_lo) else max(inter_hi_since_lo, hi)
                if lo > last_piv_lo and lo <= last_piv_lo + 0.50 * a and not math.isnan(inter_hi_since_lo):
                    fs_bull_bar = i
                    fs_bull_brk_lvl = inter_hi_since_lo
            if not math.isnan(last_piv_hi):
                inter_lo_since_hi = lo if math.isnan(inter_lo_since_hi) else min(inter_lo_since_hi, lo)
                if hi < last_piv_hi and hi >= last_piv_hi - 0.50 * a and not math.isnan(inter_lo_since_hi):
                    fs_bear_bar = i
                    fs_bear_brk_lvl = inter_lo_since_hi

            if float(l[i - 1]) < float(l[i - 2]) and float(l[i - 1]) < lo and (i - 1) > last_piv_lo_bar:
                last_piv_lo = float(l[i - 1])
                last_piv_lo_bar = i - 1
                inter_hi_since_lo = max(float(h[i - 1]), hi)
            if float(h[i - 1]) > float(h[i - 2]) and float(h[i - 1]) > hi and (i - 1) > last_piv_hi_bar:
                last_piv_hi = float(h[i - 1])
                last_piv_hi_bar = i - 1
                inter_lo_since_hi = min(float(l[i - 1]), lo)

        if wd[i] >= 5:
            continue
        in_lon = lon_w[0] <= hm_i < lon_w[1]
        in_ny = ny_w[0] <= hm_i < ny_w[1]
        if not (in_lon or in_ny):
            continue
        sess_tag = 2 if in_ny else 1

        if bias_mode == "M1a_OVERRIDE" and bias_arr is not None and int(bias_arr[i]) != 0:
            eff_bias = int(bias_arr[i])
        else:
            eff_bias = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))

        # Strict impulse: MSS(Q60 >= 0.60, body >= 0.55 ATR) + mandatory FVG >= 0.35 ATR
        bull_fvg_gap = lo - float(h[i - 2])
        bear_fvg_gap = float(l[i - 2]) - hi
        bull_imp = cl > op and (cl - op) >= 0.55 * a and _close_qual(o, h, l, c, i, 1) >= 0.60 and bull_fvg_gap >= 0.35 * a
        bear_imp = cl < op and (op - cl) >= 0.55 * a and _close_qual(o, h, l, c, i, -1) >= 0.60 and bear_fvg_gap >= 0.35 * a

        pdl_unt = day_lo > pdl_i
        pdh_unt = day_hi < pdh_i

        # Bull check
        ctx_b = fs_bull_bar if kind == "M2c_FAIL_SWING" else bull_ctx_bar
        brk_b_ok = (cl > fs_bull_brk_lvl and cl > float(mss_hi[i])) if kind == "M2c_FAIL_SWING" else (cl > float(mss_hi[i]))
        if 0 <= (i - ctx_b) <= 8 and bull_imp and brk_b_ok and eff_bias == 1 and not bool(rec_bear_clx[i]):
            if (1, ctx_b) not in seen_ctx:
                e_req = min(lo, cl)
                raw_sl = float(sl6_lo[i]) - 0.15 * a
                rd = max(e_req - raw_sl, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req - rd
                if e_req > 0 and (rd / e_req) <= 0.015 and sl_px < cl:
                    ind_r = float((sl_px - pdl_i) / rd) if (pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_px) else math.inf
                    if ind_r > 1.5:
                        seen_ctx.add((1, ctx_b))
                        out.append(TContSignal(
                            bar=i, direction=1, entry_req=float(e_req), is_limit=True,
                            sl_px=float(sl_px), tier=9, sess_tag=sess_tag, exit_mode="POOL", lim_bars=24, eod_hm=22 * 60 + 30,
                        ))

        # Bear check
        ctx_s = fs_bear_bar if kind == "M2c_FAIL_SWING" else bear_ctx_bar
        brk_s_ok = (cl < fs_bear_brk_lvl and cl < float(mss_lo[i])) if kind == "M2c_FAIL_SWING" else (cl < float(mss_lo[i]))
        if 0 <= (i - ctx_s) <= 8 and bear_imp and brk_s_ok and eff_bias == -1 and not bool(rec_bull_clx[i]):
            if (-1, ctx_s) not in seen_ctx:
                e_req = max(hi, cl)
                raw_sl = float(sl6_hi[i]) + 0.15 * a
                rd = max(raw_sl - e_req, max(0.60 * a, e_req * 0.0025))
                sl_px = e_req + rd
                if e_req > 0 and (rd / e_req) <= 0.015 and sl_px > cl:
                    ind_r = float((pdh_i - sl_px) / rd) if (pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_px) else math.inf
                    if ind_r > 1.5:
                        seen_ctx.add((-1, ctx_s))
                        out.append(TContSignal(
                            bar=i, direction=-1, entry_req=float(e_req), is_limit=True,
                            sl_px=float(sl_px), tier=9, sess_tag=sess_tag, exit_mode="POOL", lim_bars=24, eod_hm=22 * 60 + 30,
                        ))
    return out


def run_unified_sim(
    bundle: dict,
    signals: List[TContSignal],
    spec: AssetSpec,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
    cd_bars: int = 12,
    cd_skip_t6: bool = True,
    shock_atr: float = 2.5,
    shock_bars: int = 2,
) -> dict:
    """Exact unified V10 simulator matching V10_LIVE (T1..T7 + optional Mod1/Mod2 signals)."""
    arrs = bundle["arrs"]
    o, h, l, c, spr, n_tot = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["n"]
    hm_arr, years, atr, bar_mins = bundle["hm"], bundle["years"], bundle["atr"], bundle["bar_mins"]
    slip_px = spec.slippage_price

    bos6_hi = pd.Series(h).shift(1).rolling(6).max().values
    bos6_lo = pd.Series(l).shift(1).rolling(6).min().values

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    busy_until = -1
    tp_cd = {1: -1, -1: -1}

    shock_act = np.zeros(n_tot, dtype=bool)
    if shock_atr > 0 and shock_bars > 0:
        sbu = -1
        for idx in range(n_tot):
            ai = float(atr[idx])
            if ai > 1e-12 and abs(float(c[idx]) - float(o[idx])) >= shock_atr * ai:
                sbu = max(sbu, idx + shock_bars)
            if idx <= sbu:
                shock_act[idx] = True

    raw_p, net_p, hrs, yrs = [], [], [], []
    extra_n = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n_tot:
            continue
        if sig.tier != 7 and shock_act[sig.bar]:
            continue
        d = sig.direction
        if cd_bars > 0 and sig.bar <= tp_cd[d]:
            continue
        eod_hm = sig.eod_hm
        sl_px = sig.sl_px
        fb = -1
        re, ae = sig.entry_req, sig.entry_req

        if not sig.is_limit:
            fb = sig.bar + 1
            sp = spr[fb] * spec.point
            re = o[fb]
            ae = (o[fb] + sp + slip_px) if d == 1 else (o[fb] - slip_px)
        else:
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + sig.lim_bars) + 1):
                if hm_arr[j] >= eod_hm:
                    break
                spj = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spj >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spj <= tp_ref):
                    break
                if d == 1 and (l[j] + spj <= sig.entry_req <= h[j] + spj or o[j] + spj <= sig.entry_req):
                    re = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    ae = re + slip_px * 0.5
                    fb = j
                    break
                if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    re = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    ae = re - slip_px * 0.5
                    fb = j
                    break

        if fb < 0 or hm_arr[fb] >= eod_hm or (sig.tier != 7 and shock_act[fb]):
            continue
        rd = abs(ae - sl_px)
        rrd = abs(re - sl_px)
        if (d == 1 and ae <= sl_px) or (d == -1 and ae >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        em = sig.exit_mode
        has_ftp = True
        if sig.custom_tp_rr is not None:
            tp_px = ae + d * sig.custom_tp_rr * rd
            rtp_px = re + d * sig.custom_tp_rr * rrd
        elif em == "POOL":
            tmp = V10Signal(bar=sig.bar, direction=d, entry_req=sig.entry_req, is_limit=sig.is_limit, sl_px=sl_px, tier=sig.tier)
            trr = _resolve_struct_pool_rr(bundle, tmp, ae, rd, 1.50, 3.00)
            tp_px = ae + d * trr * rd
            rtp_px = re + d * trr * rrd
        else:
            has_ftp = False
            tp_px, rtp_px = math.nan, math.nan

        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        exb, lcnt, locked, mfav = -1, 0, False, 0.0
        rpnl, egr, hit_tp = 0.0, 0.0, False
        lsab = fb

        for k in range(fb, min(end_bar, fb + 192) + 1):
            spk = spr[k] * spec.point
            blo, bhi = float(l[k]), float(h[k])
            alo, ahi = blo + spk, bhi + spk
            wpx = max(blo - slip_px, slc - slip_px) if d == 1 else min(ahi + slip_px, slc + slip_px)
            weq = bal + d * (wpx - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, bal)
            max_dd = max(max_dd, (peak_eq - weq) / peak_eq * 100.0)

            if (d == 1 and blo <= slc) or (d == -1 and ahi >= slc):
                exb = k
                epx = (min(float(o[k]), slc) - slip_px) if d == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                rpnl = d * (rslc - re) * lots * spec.usd_per_unit
                egr = d * (epx - ae) * lots * spec.usd_per_unit
                if locked:
                    hit_tp = True
                break
            if has_ftp and ((d == 1 and bhi >= tp_px) or (d == -1 and alo <= tp_px)):
                exb = k
                rpnl = d * (rtp_px - re) * lots * spec.usd_per_unit
                egr = d * (tp_px - ae) * lots * spec.usd_per_unit
                hit_tp = True
                break
            if hm_arr[k] >= eod_hm:
                exb = k
                epx = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d * (epx - ae) * lots * spec.usd_per_unit
                break

            fk = (bhi - ae) if d == 1 else (ae - alo)
            if fk > mfav:
                mfav = fk
            beq = bal + d * ((bhi if d == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            ak = float(atr[k]) if float(atr[k]) > 0 else 1.0
            if em == "POOL":
                if not locked and d * (float(c[k]) - ae) >= 1.5 * rd:
                    lcnt += 1
                    if lcnt >= 2:
                        slc = ae + d * 1.5 * rd
                        rslc = re + d * 1.5 * rrd
                        locked = True
            else:
                if not locked and mfav >= 2.0 * rd:
                    csl = ae + d * 1.5 * rd
                    crsl = re + d * 1.5 * rrd
                    if (d == 1 and csl > slc) or (d == -1 and csl < slc):
                        slc, rslc = csl, crsl
                    locked = True
                if locked and k > fb:
                    if d == 1 and float(c[k]) > float(bos6_hi[k]):
                        cand = float(min(l[lsab:k + 1])) - 0.15 * ak
                        if cand > slc and cand < float(c[k]):
                            slc = rslc = cand
                        lsab = k
                    elif d == -1 and float(c[k]) < float(bos6_lo[k]):
                        cand = float(max(h[lsab:k + 1])) + 0.15 * ak
                        if cand < slc and cand > float(c[k]) + spk:
                            slc = rslc = cand
                        lsab = k

        if exb < 0:
            exb = min(end_bar, fb + 192)
            spk = spr[exb] * spec.point
            epx = (float(c[exb]) - slip_px) if d == 1 else (float(c[exb]) + spk + slip_px)
            rpnl = d * (float(c[exb]) - re) * lots * spec.usd_per_unit
            egr = d * (epx - ae) * lots * spec.usd_per_unit

        npnl = egr - spec.comm_per_lot * lots
        bal += npnl
        peak_eq = max(peak_eq, bal)
        raw_p.append(rpnl)
        net_p.append(npnl)
        hrs.append((exb - fb) * bar_mins / 60.0)
        yrs.append(int(years[fb]))
        if sig.tier >= 8:
            extra_n += 1
        busy_until = exb
        if cd_bars > 0 and ((not cd_skip_t6) or sig.tier != 6) and (hit_tp or mfav >= 2.0 * rd):
            tp_cd[d] = max(tp_cd[d], exb + cd_bars)

    gp = sum(x for x in net_p if x > 0)
    gl = -sum(x for x in net_p if x < 0)
    rgp = sum(x for x in raw_p if x > 0)
    rgl = -sum(x for x in raw_p if x < 0)
    yn, yr = {}, {}
    for yy, npv, rpv in zip(yrs, net_p, raw_p):
        yn[yy] = yn.get(yy, 0.0) + npv
        yr[yy] = yr.get(yy, 0.0) + rpv
    return {
        "N": len(net_p), "Ext_N": extra_n,
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": rgp / rgl if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "MaxDD%": max_dd, "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
    }


def eval_uni(
    bundle: dict,
    spec: AssetSpec,
    signals: List[TContSignal],
    name: str,
    group: str,
    base_row: Optional[dict] = None,
    cd_bars: int = 12,
    shock_atr: float = 2.5,
    shock_bars: int = 2,
    risk_pct: float = 0.01,
) -> Tuple[dict, dict, dict]:
    tr_end = bundle["tr_end"]
    n = bundle["arrs"]["n"]
    tr = run_unified_sim(bundle, signals, spec, 0, tr_end, risk_pct, cd_bars, True, shock_atr, shock_bars)
    oo = run_unified_sim(bundle, signals, spec, tr_end + 1, n - 2, risk_pct, cd_bars, True, shock_atr, shock_bars)

    tn = tr["N"] + oo["N"]
    tw = (tr["Win%"] / 100.0 * tr["N"]) + (oo["Win%"] / 100.0 * oo["N"])
    all_raw = tr["Raw$"] + oo["Raw$"]
    all_net = tr["Net$"] + oo["Net$"]
    mdd = max(tr["MaxDD%"], oo["MaxDD%"])
    ah = ((tr["AvgHoldH"] * tr["N"]) + (oo["AvgHoldH"] * oo["N"])) / tn if tn else 0.0
    pf = (tr["gp"] + oo["gp"]) / (tr["gl"] + oo["gl"]) if (tr["gl"] + oo["gl"]) > 0 else (99.0 if (tr["gp"] + oo["gp"]) > 0 else 0.0)
    rpf = (tr["rgp"] + oo["rgp"]) / (tr["rgl"] + oo["rgl"]) if (tr["rgl"] + oo["rgl"]) > 0 else (99.0 if (tr["rgp"] + oo["rgp"]) > 0 else 0.0)
    yr_all = {y: tr["yr_net"].get(y, 0.0) + oo["yr_net"].get(y, 0.0) for y in range(2021, 2027) if y in tr["yr_net"] or y in oo["yr_net"]}
    py = sum(1 for v in yr_all.values() if v > 0)
    bp = bool(tr["Net$"] > 0 and oo["Net$"] > 0)

    row: Dict[str, object] = {
        "Group": group, "Variant": name, "N": tn, "Ext_N": tr["Ext_N"] + oo["Ext_N"],
        "Win%": round(tw / tn * 100.0 if tn else 0.0, 2),
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oo["Raw$"], 2), "ALL_Raw$": round(all_raw, 2), "RawPF": round(rpf, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oo["Net$"], 2), "ALL_Net$": round(all_net, 2), "PF": round(pf, 2),
        "TR_DD%": round(tr["MaxDD%"], 2), "OOS_DD%": round(oo["MaxDD%"], 2), "MaxDD%": round(mdd, 2),
        "AvgHoldH": round(ah, 2), "PosYrs": f"{py}/{len(yr_all)}", "BothPos": bp,
    }
    if base_row is None:
        v = "BASE" if group == "PORT" else ("SOLO-VALID" if (bp and all_raw > 0 and all_net > 0 and mdd <= 15.0) else "REJECT")
        row.update({"dTR_Net$": 0.0, "dOOS_Net$": 0.0, "dALL_Net$": 0.0, "dALL_Raw$": 0.0, "dDD%": 0.0, "Verdict": v})
    else:
        dtr = round(float(row["TR_Net$"]) - float(base_row["TR_Net$"]), 2)
        doo = round(float(row["OOS_Net$"]) - float(base_row["OOS_Net$"]), 2)
        dall = round(float(row["ALL_Net$"]) - float(base_row["ALL_Net$"]), 2)
        draw = round(float(row["ALL_Raw$"]) - float(base_row["ALL_Raw$"]), 2)
        ddd = round(float(row["MaxDD%"]) - float(base_row["MaxDD%"]), 2)
        if bp and dtr > 0 and doo > 0 and draw > 0 and ddd <= 1.0:
            v = "ADOPT-CANDIDATE"
        elif bp and ddd <= -1.0 and float(row["ALL_Net$"]) >= 0.90 * float(base_row["ALL_Net$"]):
            v = "PROP-SAFER"
        else:
            v = "REJECT"
        row.update({"dTR_Net$": dtr, "dOOS_Net$": doo, "dALL_Net$": dall, "dALL_Raw$": draw, "dDD%": ddd, "Verdict": v})
    return row, tr, oo


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")
    b = add_m15_emas(b)
    b = enrich_pdc_pdm(b)

    # ── 0. V10_LIVE Baseline ──
    v10_cfg = V10Config(
        name="V10_BASE", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    v10_16 = merge_v10_signals(
        generate_v10_signals(b, v10_cfg),
        detect_session_rev_scalp(b, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC"),
    )
    tc_k35 = detect_tcont_signals(b, TContConfig(name="K35", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60))
    v10_live_sigs = merge_t1_to_t7(to_tcont_sigs(v10_16), tc_k35)

    b_row, b_tr, b_oo = eval_uni(b, spec, v10_live_sigs, "V10_LIVE_BASE", "PORT", base_row=None, cd_bars=12)

    # Precompute 4 reaction bias configurations (PDL_ONLY vs PDHL) x (V_DISP vs V_HYBRID)
    bias_disp_pdl, tag_disp_pdl = compute_session_bias_arrays(b, use_hybrid=False, use_pdh=False)
    bias_disp_pdhl, tag_disp_pdhl = compute_session_bias_arrays(b, use_hybrid=False, use_pdh=True)
    bias_hyb_pdl, tag_hyb_pdl = compute_session_bias_arrays(b, use_hybrid=True, use_pdh=False)
    bias_hyb_pdhl, tag_hyb_pdhl = compute_session_bias_arrays(b, use_hybrid=True, use_pdh=True)

    # ── 1. Solo Sub-Component Breakdown ──
    solo_rows: List[dict] = []

    # Mod 1c Solo sub-components (PDL Reclaim, PDL Accept, PDH Reclaim, PDH Accept) + Combined M1c
    for tag_nm, ftag in [
        ("SOLO_M1c_PDL_RECLAIM_DISP_POOL", "PDL_RECLAIM"),
        ("SOLO_M1c_PDL_ACCEPT_DISP_POOL", "PDL_ACCEPT"),
        ("SOLO_M1c_PDH_RECLAIM_DISP_POOL", "PDH_RECLAIM"),
        ("SOLO_M1c_PDH_ACCEPT_DISP_POOL", "PDH_ACCEPT"),
    ]:
        s = detect_m1c_solo_signals(b, bias_disp_pdhl, tag_disp_pdhl, entry_mode="RET_EDGE", exit_mode="POOL", filter_tag=ftag)
        r, _, _ = eval_uni(b, spec, s, tag_nm, "SOLO_M1", cd_bars=0, shock_atr=0.0, shock_bars=0)
        solo_rows.append(r)

    for nm, ba, ta, emode, xmode in [
        ("SOLO_M1c_ALL_DISP_RET_POOL", bias_disp_pdhl, tag_disp_pdhl, "RET_EDGE", "POOL"),
        ("SOLO_M1c_ALL_DISP_RET_X2", bias_disp_pdhl, tag_disp_pdhl, "RET_EDGE", "STRUCT_TRAIL"),
        ("SOLO_M1c_ALL_DISP_BOS_POOL", bias_disp_pdhl, tag_disp_pdhl, "BOS_FVG", "POOL"),
        ("SOLO_M1c_ALL_DISP_BOS_X2", bias_disp_pdhl, tag_disp_pdhl, "BOS_FVG", "STRUCT_TRAIL"),
        ("SOLO_M1c_ALL_HYB_RET_POOL", bias_hyb_pdhl, tag_hyb_pdhl, "RET_EDGE", "POOL"),
        ("SOLO_M1c_ALL_HYB_BOS_POOL", bias_hyb_pdhl, tag_hyb_pdhl, "BOS_FVG", "POOL"),
        ("SOLO_M1c_PDL_ONLY_DISP_BOS_X2", bias_disp_pdl, tag_disp_pdl, "BOS_FVG", "STRUCT_TRAIL"),
    ]:
        s = detect_m1c_solo_signals(b, ba, ta, entry_mode=emode, exit_mode=xmode, filter_tag=None)
        r, _, _ = eval_uni(b, spec, s, nm, "SOLO_M1", cd_bars=0, shock_atr=0.0, shock_bars=0)
        solo_rows.append(r)

    # Mod 2 Solo sub-components (M2a, M2b, M2c)
    m2_sigs_map: Dict[str, List[TContSignal]] = {}
    for nm, knd, bmod, ba in [
        ("SOLO_M2a_FRONTRUN_025_4H", "M2a_025", "4H", None),
        ("SOLO_M2a_FRONTRUN_035_4H", "M2a_035", "4H", None),
        ("SOLO_M2b_PDM_PDC_4H", "M2b_PDM_PDC", "4H", None),
        ("SOLO_M2b_PDM_PDC_M1aDISP", "M2b_PDM_PDC", "M1a_OVERRIDE", bias_disp_pdhl),
        ("SOLO_M2b_PDM_PDC_M1aHYB", "M2b_PDM_PDC", "M1a_OVERRIDE", bias_hyb_pdhl),
        ("SOLO_M2c_FAIL_SWING_4H", "M2c_FAIL_SWING", "4H", None),
        ("SOLO_M2c_FAIL_SWING_M1aDISP", "M2c_FAIL_SWING", "M1a_OVERRIDE", bias_disp_pdhl),
    ]:
        s = detect_mod2_signals(b, knd, bmod, ba)
        m2_sigs_map[nm] = s
        r, _, _ = eval_uni(b, spec, s, nm, "SOLO_M2", cd_bars=0, shock_atr=2.5, shock_bars=2)
        solo_rows.append(r)

    # ── 2. Module 3: Non-Overlapping Portfolio Merges onto V10_LIVE ──
    port_rows: List[dict] = [b_row]
    yr_sources: Dict[str, Tuple[dict, dict]] = {"V10_LIVE_BASE": (b_tr, b_oo)}

    # Mod 1a_OVERRIDE variants
    for nm, ba in [
        ("V10+M1a_OVR_PDL_DISP", bias_disp_pdl),
        ("V10+M1a_OVR_PDHL_DISP", bias_disp_pdhl),
        ("V10+M1a_OVR_PDL_HYB", bias_hyb_pdl),
        ("V10+M1a_OVR_PDHL_HYB", bias_hyb_pdhl),
    ]:
        s = generate_v10_primary_with_bias_override(b, ba)
        r, td, od = eval_uni(b, spec, s, nm, "PORT_M1", base_row=b_row, cd_bars=12)
        port_rows.append(r)
        yr_sources[nm] = (td, od)

    # Mod 1b_CONFLICT variants (block T1..T3 and T7 when opposite to sess_bias)
    for nm, ba in [
        ("V10+M1b_CONF_PDL_DISP", bias_disp_pdl),
        ("V10+M1b_CONF_PDHL_DISP", bias_disp_pdhl),
        ("V10+M1b_CONF_PDHL_HYB", bias_hyb_pdhl),
    ]:
        s_flt = [sig for sig in v10_live_sigs if not (sig.tier in (1, 2, 3, 7) and int(ba[sig.bar]) != 0 and int(ba[sig.bar]) != sig.direction)]
        r, td, od = eval_uni(b, spec, s_flt, nm, "PORT_M1", base_row=b_row, cd_bars=12)
        port_rows.append(r)
        yr_sources[nm] = (td, od)

    # Mod 1c_SOLO merge (top Solo M1c candidates)
    m1c_bos_x2 = detect_m1c_solo_signals(b, bias_disp_pdhl, tag_disp_pdhl, "BOS_FVG", "STRUCT_TRAIL", None)
    m1c_ret_pool = detect_m1c_solo_signals(b, bias_disp_pdhl, tag_disp_pdhl, "RET_EDGE", "POOL", None)
    for nm, ms in [("V10+M1c_BOS_X2", m1c_bos_x2), ("V10+M1c_RET_POOL", m1c_ret_pool)]:
        merged = merge_t1_to_t7(v10_live_sigs, ms)
        r, td, od = eval_uni(b, spec, merged, nm, "PORT_M1", base_row=b_row, cd_bars=12)
        port_rows.append(r)
        yr_sources[nm] = (td, od)

    # Mod 2 merges onto V10_LIVE (individual + combined)
    m2a_25 = m2_sigs_map["SOLO_M2a_FRONTRUN_025_4H"]
    m2a_35 = m2_sigs_map["SOLO_M2a_FRONTRUN_035_4H"]
    m2b_4h = m2_sigs_map["SOLO_M2b_PDM_PDC_4H"]
    m2b_m1 = m2_sigs_map["SOLO_M2b_PDM_PDC_M1aDISP"]
    m2c_4h = m2_sigs_map["SOLO_M2c_FAIL_SWING_4H"]
    m2c_m1 = m2_sigs_map["SOLO_M2c_FAIL_SWING_M1aDISP"]

    for nm, ms in [
        ("V10+M2a_025", m2a_25),
        ("V10+M2a_035", m2a_35),
        ("V10+M2b_4H", m2b_4h),
        ("V10+M2b_M1a", m2b_m1),
        ("V10+M2c_4H", m2c_4h),
        ("V10+M2c_M1a", m2c_m1),
        ("V10+M2_ALL_4H", merge_t1_to_t7(merge_t1_to_t7(m2a_25, m2b_4h), m2c_4h)),
    ]:
        merged = merge_t1_to_t7(v10_live_sigs, ms)
        r, td, od = eval_uni(b, spec, merged, nm, "PORT_M2", base_row=b_row, cd_bars=12)
        port_rows.append(r)
        yr_sources[nm] = (td, od)

    # Pick strongest Solo/Port winners for Combined M1 + M2
    best_m1_cands = [x for x in port_rows if x["Group"] == "PORT_M1" and x["BothPos"]]
    best_m2_cands = [x for x in port_rows if x["Group"] == "PORT_M2" and x["BothPos"]]

    # Combine winning M1b_CONF_PDHL_HYB + M2a_035 (ADOPT-CANDIDATE x ADOPT-CANDIDATE)
    v10_m1b_hyb = [s for s in v10_live_sigs if not (s.tier in (1, 2, 3, 7) and int(bias_hyb_pdhl[s.bar]) != 0 and int(bias_hyb_pdhl[s.bar]) != s.direction)]
    v10_m1b_t13_hyb = [s for s in v10_live_sigs if not (s.tier in (1, 2, 3) and int(bias_hyb_pdhl[s.bar]) != 0 and int(bias_hyb_pdhl[s.bar]) != s.direction)]
    m2a_35_m1b = [s for s in m2a_35 if not (int(bias_hyb_pdhl[s.bar]) != 0 and int(bias_hyb_pdhl[s.bar]) != s.direction)]
    combo_defs = [
        ("V10+M1b_CONF_PDHL_HYB_T13ONLY", v10_m1b_t13_hyb),
        ("V10+M1b_HYB+M2a_035", merge_t1_to_t7(v10_m1b_hyb, m2a_35)),
        ("V10+M1b_HYB+M2a_035_FLT", merge_t1_to_t7(v10_m1b_hyb, m2a_35_m1b)),
        ("V10+CMB_M1aPDL_M2a025_M2b4H",
         merge_t1_to_t7(generate_v10_primary_with_bias_override(b, bias_disp_pdl), merge_t1_to_t7(m2a_25, m2b_4h))),
        ("V10+CMB_M1bPDHL_M2_ALL",
         merge_t1_to_t7([s for s in v10_live_sigs if not (s.tier in (1, 2, 3, 7) and int(bias_disp_pdhl[s.bar]) != 0 and int(bias_disp_pdhl[s.bar]) != s.direction)], merge_t1_to_t7(merge_t1_to_t7(m2a_25, m2b_4h), m2c_4h))),
        ("V10+CMB_M1cBOSX2_M2a025_M2b4H",
         merge_t1_to_t7(merge_t1_to_t7(v10_live_sigs, m1c_bos_x2), merge_t1_to_t7(m2a_25, m2b_4h))),
    ]

    sigs_map: Dict[str, List[TContSignal]] = {
        "V10+M1b_CONF_PDHL_HYB": v10_m1b_hyb,
        "V10+M2a_035": merge_t1_to_t7(v10_live_sigs, m2a_35),
    }
    for nm, ms in combo_defs:
        r, td, od = eval_uni(b, spec, ms, nm, "PORT_CMB", base_row=b_row, cd_bars=12)
        port_rows.append(r)
        yr_sources[nm] = (td, od)
        sigs_map[nm] = ms

    # Check 0.5% Prop Risk on BASE and ADOPT-CANDIDATE winners
    prop_rows = []
    rb05, _, _ = eval_uni(b, spec, v10_live_sigs, "V10_LIVE_BASE_RISK05", "PROP05", risk_pct=0.005)
    prop_rows.append(rb05)
    for pnm in ["V10+M1b_CONF_PDHL_HYB", "V10+M2a_035", "V10+M1b_HYB+M2a_035", "V10+M1b_HYB+M2a_035_FLT"]:
        rp05, _, _ = eval_uni(b, spec, sigs_map[pnm], f"{pnm}_RISK05", "PROP05", risk_pct=0.005)
        prop_rows.append(rp05)

    df_solo = pd.DataFrame(solo_rows)
    df_port = pd.DataFrame(port_rows)

    cols_s = ["Group", "Variant", "N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos", "Verdict"]
    cols_p = ["Group", "Variant", "N", "Ext_N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos", "dTR_Net$", "dOOS_Net$", "dALL_Net$", "dALL_Raw$", "dDD%", "Verdict"]

    print("\n=== MODUL 1 & MODUL 2 SOLO SUB-COMPONENT BREAKDOWN ===")
    print(df_solo[cols_s].to_string(index=False))
    print("\n=== MODUL 3 PORTFOLIO MERGE VS V10_LIVE_BASE ===")
    print(df_port[cols_p].to_string(index=False))

    # Annual breakdown for BASE + top 3 portfolio variants
    top_names = ["V10_LIVE_BASE"] + [str(r["Variant"]) for r in sorted(port_rows[1:], key=lambda x: float(x["ALL_Net$"]), reverse=True)[:4]]
    yr_rows = []
    for nm in top_names:
        td, od = yr_sources[nm]
        rec = {"Variant": nm}
        for y in range(2021, 2027):
            rec[f"{y}_Net"] = f"${td['yr_net'].get(y, 0.0) + od['yr_net'].get(y, 0.0):,.0f}"
            rec[f"{y}_Raw"] = f"${td['yr_raw'].get(y, 0.0) + od['yr_raw'].get(y, 0.0):,.0f}"
        yr_rows.append(rec)
    df_yr = pd.DataFrame(yr_rows)

    now_str = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M")
    md_parts = [
        f"<!-- Tarih / Saat: {now_str} (+03:00) -->",
        "# V10 Birleşik Likidite Reaksiyonu, Seans Biası ve Sweep'siz Emir Toplama Raporu (`XAUUSD M15`)",
        "",
        "- **Baz Çizgi (`V10_LIVE_BASE`):** `T1..T3 + T5 %65 SL + KER10<0.25/Vol<0.80 T3 Kilidi + ds_disp_atr=0.75 + 2.5x ATR 2b Şok + T6 Seans Scalp + T7 T_CONT (IDM Sweep KER>=0.35 + X2 LH/HL Trail) + E1 (T6 hariç 12b Post-TP Soğuma)`.",
        "- **Maliyet & Standart:** `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, `$10,000` ayrı bakiye, `%1.0` risk, `Raw $0` & `$7/lot` ECN yan yana, sıfır lookahead (`PDC = close[1]`, aynı bar SL önce).",
        "",
        "## 1. Alt Bileşen Tekil (`SOLO`) Kırılımı (`PDL/PDH Reclaim & Accept` + `M2a / M2b / M2c`)",
        "",
        df_to_md(df_solo[cols_s]),
        "",
        "## 2. Birleşik Portföy Çakışma Testi (`V10_LIVE_BASE` vs Modül 1 vs Modül 2 vs Birleşik)",
        "",
        df_to_md(df_port[cols_p]),
        "",
        "## 3. Yıllık Kırılım (`2021–2026`, `$7/lot` ECN vs `Raw $0`)",
        "",
        df_to_md(df_yr),
        "",
        "## 4. `%0.5` Prop Risk Referansı",
        "",
        df_to_md(pd.DataFrame(prop_rows)[cols_s]),
        "",
    ]
    REPORT_PATH.write_text("\n".join(md_parts), encoding="utf-8")
    print(f"\nReport written to: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
