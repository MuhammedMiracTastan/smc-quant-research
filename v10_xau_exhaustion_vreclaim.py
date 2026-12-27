# Tarih / Saat: 2026-12-17 17:50 (+03:00)
"""
V10 Faz 6 — Post-TP Cooldown, V-Reclaim OB İptali, Climax Kovalama Engeli & 4H EMA Gecikme Kilidi (XAUUSD M15)
- Zero lookahead, $10,000 separate TRAIN (<=2023-12-31) & BLIND OOS (>=2024-01-01)
- Tests E1..E4 solo and combined against BOTH V9.9 Baseline and V10 Stack (FULL_F_PLUS_SCALP_XAU)
- Reports Raw $0 and $7/lot ECN side by side (N, Win%, Raw$, Net$, PF, MaxDD%, AvgHoldH, AvgR, BothPos, PosYrs 2021-2026)
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v10_xau_common import (  # noqa: E402
    XAU_ASIA_SPEC,
    XAU_LON_SPEC,
    V10Config,
    V10Signal,
    _compute_4h_rel,
    _resolve_struct_pool_rr,
    _session_bounds,
    detect_session_rev_scalp,
    load_v10_xau_bundle,
    merge_v10_signals,
)

REPORT_PATH = SCRIPT_DIR / "v10_xau_exhaustion_vreclaim_report.md"


@dataclass
class ExtSignal:
    bar: int
    direction: int
    entry_req: float
    is_limit: bool
    sl_px: float
    tier: int
    custom_tp_px: Optional[float] = None
    custom_tp_rr: Optional[float] = None
    sess_tag: int = 0
    risk_mult: float = 1.0


@dataclass
class Faz6Config:
    name: str
    base_name: str  # "V99" or "V10"
    # Base V10 parameters
    base_cfg: V10Config
    add_scalp: bool = False
    scalp_sess: str = "XAU_SPEC"

    # E1: Post-TP Cooldown (same direction)
    e1_cd_bars: int = 0              # 8, 12, or 0
    e1_until_sess_end: bool = False  # True for E1c
    e1_trigger: str = "TP_OR_LOCK"   # TP_ONLY | TP_OR_LOCK

    # E2: V-Reclaim OB invalidation
    e2_reclaim_frac: Optional[float] = None  # 0.60 or 0.70
    e2_reclaim_win: int = 3
    e2_trap_block_bars: int = 0              # 0 (OB_DEL_ONLY) or 6 (OB_TRAP_BLOCK)

    # E3: Climax directional burst chase block
    e3_burst_atr: Optional[float] = None     # 2.0 or 2.2
    e3_burst_bars: int = 0                   # 2, 3, 4
    e3_apply_tiers: Tuple[int, ...] = (1, 2, 6)

    # E4: 4H EMA lag conflict guard
    e4_mode: str = "OFF"                     # OFF | BLOCK | HALF_RISK
    e4_apply_tiers: Tuple[int, ...] = (1, 3)


def add_m15_emas(bundle: dict) -> dict:
    c_ser = pd.Series(bundle["arrs"]["c"])
    bundle["m15_e20"] = c_ser.ewm(span=20, adjust=False).mean().values.astype(np.float64)
    bundle["m15_e50"] = c_ser.ewm(span=50, adjust=False).mean().values.astype(np.float64)
    return bundle


def generate_faz6_signals(bundle: dict, fcfg: Faz6Config) -> List[ExtSignal]:
    """Zero-lookahead signal generator implementing V99/V10 primary + T5 + T6 + E2/E3/E4."""
    cfg = fcfg.base_cfg
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    vol_ratio = bundle["vol_ratio"]
    rvol20 = bundle["rvol20"]
    ker_arr = bundle["ker10"] if cfg.ker_len == 10 else bundle["ker12"]
    h4_c = bundle["h4_c"]
    h4_e20 = bundle["h4_e20"]
    h4_e50 = bundle["h4_e50"]
    h4_atr14 = bundle["h4_atr14"]
    h4_e20_slope = bundle["h4_e20_slope"]
    pdh = bundle["pdh"]
    pdl = bundle["pdl"]
    d1_adr14 = bundle["d1_adr14"]
    rec_bull_clx = bundle["rec_bull_clx"]
    rec_bear_clx = bundle["rec_bear_clx"]
    m15_e20 = bundle["m15_e20"]
    m15_e50 = bundle["m15_e50"]

    valid_bars = 12
    mss_len = 6
    ds_bos_len = 6
    sl_bars = cfg.sl_bars
    max_sl_pct = 0.015
    fvg_wait_bars = 2

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    ds_hi = pd.Series(h).shift(1).rolling(ds_bos_len).max().values
    ds_lo = pd.Series(l).shift(1).rolling(ds_bos_len).min().values
    swp_lo_win = pd.Series(l).rolling(mss_len).min().values
    swp_hi_win = pd.Series(h).rolling(mss_len).max().values
    tight_lo_win = pd.Series(l).rolling(sl_bars).min().values
    tight_hi_win = pd.Series(h).rolling(sl_bars).max().values

    asia_r, lon_w, ny_w, nypm_w = _session_bounds(cfg.sess_mode)
    a_s0, a_s1 = asia_r
    l_s0, l_s1 = XAU_LON_SPEC if cfg.sess_mode in ("XAU_SPEC", "XAU_PLUS_NYPM") else MT5_PROFILE.lon_range

    # Precompute E3 directional burst arrays (causal: burst at bar k blocks k+1..k+e3_burst_bars in same direction)
    burst_bull_blocked = np.zeros(n, dtype=bool)
    burst_bear_blocked = np.zeros(n, dtype=bool)
    if fcfg.e3_burst_atr is not None and fcfg.e3_burst_bars > 0:
        b_until_bull = -1
        b_until_bear = -1
        for k in range(n):
            ak = float(atr[k])
            if ak > 1e-12:
                body = float(c[k]) - float(o[k])
                if body > fcfg.e3_burst_atr * ak:
                    b_until_bull = max(b_until_bull, k + fcfg.e3_burst_bars)
                elif -body > fcfg.e3_burst_atr * ak:
                    b_until_bear = max(b_until_bear, k + fcfg.e3_burst_bars)
            if k <= b_until_bull:
                burst_bull_blocked[k] = True
            if k <= b_until_bear:
                burst_bear_blocked[k] = True

    # ── Part A: Primary T1..T4 Events ──
    primary_sigs: List[ExtSignal] = []
    # Also track V-reclaim trap block bars per direction (for E2_TRAP applied to T6 too)
    vrec_bull_until = np.zeros(n, dtype=bool)
    vrec_bear_until = np.zeros(n, dtype=bool)

    if not cfg.t5_only:
        cur_date = None
        day_hi, day_lo = math.nan, math.nan
        acc_ah, acc_al = math.nan, math.nan
        asia_h, asia_l = math.nan, math.nan
        acc_lh, acc_ll = math.nan, math.nan
        lon_h, lon_l = math.nan, math.nan
        pdl_swp_today = False
        pdh_swp_today = False

        bull_swp_bar = -999
        bull_swp_low = math.nan
        bull_shift_bar = -999
        bull_fvg_bar = -999
        bull_fvg_top = math.nan
        is_bull_pdhl = False
        bull_strong_swp = False

        bear_swp_bar = -999
        bear_swp_high = math.nan
        bear_shift_bar = -999
        bear_fvg_bar = -999
        bear_fvg_bot = math.nan
        is_bear_pdhl = False
        bear_strong_swp = False

        # [dir, top, bot, visit_count, prev_in_zone, born_bar, disp_open, disp_close, disp_body]
        ds_zones: List[List[object]] = []
        ds_bull_tap_bar = -999
        ds_bear_tap_bar = -999
        ds_bull_tap_cnt = 0
        ds_bear_tap_cnt = 0

        trap_bull_until = -1
        trap_bear_until = -1

        seen_keys = set()

        for i in range(max(20, valid_bars + 2), n - 2):
            d_id = day_ids[i]
            hm_i = int(hm[i])
            hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

            if d_id != cur_date:
                cur_date = d_id
                day_hi, day_lo = hi, lo
                acc_ah, acc_al = math.nan, math.nan
                asia_h, asia_l = math.nan, math.nan
                acc_lh, acc_ll = math.nan, math.nan
                lon_h, lon_l = math.nan, math.nan
                pdl_swp_today = False
                pdh_swp_today = False
            else:
                if hi > day_hi:
                    day_hi = hi
                if lo < day_lo:
                    day_lo = lo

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

            pdh_i = float(pdh[i])
            pdl_i = float(pdl[i])
            if not math.isnan(pdl_i) and lo < pdl_i and cl > pdl_i:
                pdl_swp_today = True
            if not math.isnan(pdh_i) and hi > pdh_i and cl < pdh_i:
                pdh_swp_today = True

            # E2 V-Reclaim check on existing OB zones BEFORE tap check (using current close)
            if fcfg.e2_reclaim_frac is not None:
                rem_zones = []
                for z in ds_zones:
                    zd = int(z[0])
                    born_bar = int(z[5])
                    d_cl = float(z[7])
                    d_body = float(z[8])
                    age = i - born_bar
                    reclaimed = False
                    if 1 <= age <= fcfg.e2_reclaim_win and d_body > 1e-12:
                        if zd == 1 and cl < op and (d_cl - cl) >= fcfg.e2_reclaim_frac * d_body:
                            reclaimed = True
                        elif zd == -1 and cl > op and (cl - d_cl) >= fcfg.e2_reclaim_frac * d_body:
                            reclaimed = True
                    if reclaimed:
                        if fcfg.e2_trap_block_bars > 0:
                            if zd == 1:
                                trap_bull_until = max(trap_bull_until, i + fcfg.e2_trap_block_bars)
                            else:
                                trap_bear_until = max(trap_bear_until, i + fcfg.e2_trap_block_bars)
                        continue
                    rem_zones.append(z)
                ds_zones = rem_zones

            if i <= trap_bull_until:
                vrec_bull_until[i] = True
            if i <= trap_bear_until:
                vrec_bear_until[i] = True

            # Demand / Supply OB creation
            if i >= ds_bos_len + 3:
                if cl > float(ds_hi[i]) and (cl - op) >= a * cfg.ds_disp_atr:
                    disp_body = cl - op
                    if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                        ds_zones.append([1, float(h[i - 1]), float(l[i - 1]), 0, False, i, op, cl, disp_body])
                    elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                        ds_zones.append([1, float(h[i - 2]), float(l[i - 2]), 0, False, i, op, cl, disp_body])
                    if sum(1 for z in ds_zones if z[0] == 1) > 4:
                        for idx_z, z in enumerate(ds_zones):
                            if z[0] == 1:
                                ds_zones.pop(idx_z)
                                break
                if cl < float(ds_lo[i]) and (op - cl) >= a * cfg.ds_disp_atr:
                    disp_body = op - cl
                    if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                        ds_zones.append([-1, float(h[i - 1]), float(l[i - 1]), 0, False, i, op, cl, disp_body])
                    elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                        ds_zones.append([-1, float(h[i - 2]), float(l[i - 2]), 0, False, i, op, cl, disp_body])
                    if sum(1 for z in ds_zones if z[0] == -1) > 4:
                        for idx_z, z in enumerate(ds_zones):
                            if z[0] == -1:
                                ds_zones.pop(idx_z)
                                break

            kept = []
            for z in ds_zones:
                zd, zt, zb, ztap, prev_in = int(z[0]), float(z[1]), float(z[2]), int(z[3]), bool(z[4])
                if (zd == 1 and cl < zb) or (zd == -1 and cl > zt):
                    continue
                in_z = (lo <= zt and hi >= zb)
                if in_z:
                    if not prev_in:
                        ztap += 1
                    if zd == 1:
                        ds_bull_tap_bar = i
                        ds_bull_tap_cnt = ztap
                    else:
                        ds_bear_tap_bar = i
                        ds_bear_tap_cnt = ztap
                z[3] = ztap
                z[4] = in_z
                kept.append(z)
            ds_zones = kept

            if wd[i] >= 5:
                continue

            # Sweep Detection
            if cl > op and (cl - op) >= a * 0.25:
                pdl_hit = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
                asia_hit = (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
                lon_hit = (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
                if pdl_hit or asia_hit or lon_hit:
                    bull_swp_bar = i
                    bull_swp_low = lo
                    bull_shift_bar = -999
                    bull_fvg_bar = -999
                    bull_fvg_top = math.nan
                    is_bull_pdhl = pdl_hit
                    bull_strong_swp = bool((_close_qual(o, h, l, c, i, 1) >= 0.60) and ((cl - op) >= 0.45 * a))

            if cl < op and (op - cl) >= a * 0.25:
                pdh_hit = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)
                asia_hit_s = (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
                lon_hit_s = (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
                if pdh_hit or asia_hit_s or lon_hit_s:
                    bear_swp_bar = i
                    bear_swp_high = hi
                    bear_shift_bar = -999
                    bear_fvg_bar = -999
                    bear_fvg_bot = math.nan
                    is_bear_pdhl = pdh_hit
                    bear_strong_swp = bool((_close_qual(o, h, l, c, i, -1) >= 0.60) and ((op - cl) >= 0.45 * a))

            if (i - bull_swp_bar) <= valid_bars:
                if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                    bull_shift_bar = i
                if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                    bull_fvg_bar = i
                    bull_fvg_top = lo

            if (i - bear_swp_bar) <= valid_bars:
                if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                    bear_shift_bar = i
                if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                    bear_fvg_bar = i
                    bear_fvg_bot = hi

            bull_ready = (i - bull_swp_bar) <= valid_bars and bull_shift_bar >= bull_swp_bar
            bear_ready = (i - bear_swp_bar) <= valid_bars and bear_shift_bar >= bear_swp_bar
            if not (bull_ready or bear_ready):
                continue

            in_lon = (lon_w[0] <= hm_i < lon_w[1])
            in_ny = (ny_w[0] <= hm_i < ny_w[1])
            in_nypm = (nypm_w is not None) and (nypm_w[0] <= hm_i < nypm_w[1])
            if not (in_lon or in_ny or in_nypm):
                continue

            sess_tag = 2 if in_ny else (3 if in_nypm else 1)
            pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan
            pdl_unt = day_lo > pdl_i
            pdh_unt = day_hi < pdh_i

            bull_ob_ok = (i - ds_bull_tap_bar) <= cfg.ob_tap_win and (not cfg.ob_first_touch or ds_bull_tap_cnt == 1)
            bear_ob_ok = (i - ds_bear_tap_bar) <= cfg.ob_tap_win and (not cfg.ob_first_touch or ds_bear_tap_cnt == 1)

            for d_sign in (1, -1):
                if d_sign == 1 and not bull_ready:
                    continue
                if d_sign == -1 and not bear_ready:
                    continue

                swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
                key = (d_sign, swp_b)
                if key in seen_keys:
                    continue

                shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
                fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar

                if cfg.use_m1a and _close_qual(o, h, l, c, shift_b, d_sign) < 0.60:
                    continue
                if cfg.use_g1:
                    if (d_sign == 1 and bool(rec_bear_clx[i])) or (d_sign == -1 and bool(rec_bull_clx[i])):
                        continue

                rel_4h = _compute_4h_rel(
                    d_sign, float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]),
                    float(h4_atr14[i]), float(h4_e20_slope[i]),
                    cfg.h4_flat_atr_k, cfg.h4_slope_flat,
                )
                if rel_4h == "COUNTER":
                    continue

                if d_sign == 1:
                    has_fvg = fvg_b >= swp_b and not math.isnan(bull_fvg_top)
                    e_edge = min(bull_fvg_top, cl) if has_fvg else None
                    e_ref = e_edge if e_edge is not None else cl
                    swp_w = float(swp_lo_win[i])
                    swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                    t6_ext = float(tight_lo_win[i])
                    sl_anc = min(swp_anc, t6_ext) if sl_bars > 0 else swp_anc
                    raw_sl = sl_anc - 0.15 * a
                    risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                    sl_px = e_ref - risk_d
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or sl_px >= cl:
                        continue
                    unt = bool(pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_px)
                    ind_r = float((sl_px - pdl_i) / risk_d) if unt else math.inf
                    ob_ok = bull_ob_ok
                    is_pdhl = is_bull_pdhl
                else:
                    has_fvg = fvg_b >= swp_b and not math.isnan(bear_fvg_bot)
                    e_edge = max(bear_fvg_bot, cl) if has_fvg else None
                    e_ref = e_edge if e_edge is not None else cl
                    swp_w = float(swp_hi_win[i])
                    swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                    t6_ext = float(tight_hi_win[i])
                    sl_anc = max(swp_anc, t6_ext) if sl_bars > 0 else swp_anc
                    raw_sl = sl_anc + 0.15 * a
                    risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                    sl_px = e_ref + risk_d
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or sl_px <= cl:
                        continue
                    unt = bool(pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_px)
                    ind_r = float((pdh_i - sl_px) / risk_d) if unt else math.inf
                    ob_ok = bear_ob_ok
                    is_pdhl = is_bear_pdhl

                tier = 0
                req = None
                sl_final = sl_px
                want = set(cfg.tiers)

                if 1 in want and rel_4h == "ALIGNED" and has_fvg and ind_r > 1.5 and ob_ok and e_edge is not None:
                    tier, req, sl_final = 1, e_edge, sl_px
                elif 2 in want and rel_4h == "ALIGNED" and has_fvg and ind_r > 1.5 and e_edge is not None:
                    tier, req, sl_final = 2, e_edge, sl_px
                elif 3 in want and cfg.t3_mode != "OFF" and rel_4h == "ALIGNED" and (not has_fvg) and (i - shift_b) >= fvg_wait_bars:
                    ote50 = 0.5 * (sl_anc + cl)
                    if is_pdhl:
                        if d_sign == 1 and not math.isnan(pdl_i) and pdl_i < cl and pdl_i > raw_sl:
                            cand_e = pdl_i
                        elif d_sign == -1 and not math.isnan(pdh_i) and pdh_i > cl and pdh_i < raw_sl:
                            cand_e = pdh_i
                        else:
                            cand_e = ote50
                    else:
                        cand_e = ote50
                    if cand_e > 0:
                        rd_c = max((cand_e - raw_sl) if d_sign == 1 else (raw_sl - cand_e), max(0.60 * a, cand_e * 0.0025))
                        if (rd_c / cand_e) <= max_sl_pct:
                            sl_c = cand_e - d_sign * rd_c
                            ind_ok_c = True
                            if d_sign == 1 and pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_c:
                                ind_ok_c = ((sl_c - pdl_i) / rd_c) > 1.5
                            elif d_sign == -1 and pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_c:
                                ind_ok_c = ((pdh_i - sl_c) / rd_c) > 1.5
                            pd_ok_c = True if math.isnan(pd_mid) else (cand_e <= pd_mid if d_sign == 1 else cand_e >= pd_mid)
                            if ind_ok_c and pd_ok_c:
                                tier, req, sl_final = 3, cand_e, sl_c
                elif 4 in want and rel_4h == "FLAT" and (has_fvg or (i - shift_b) >= fvg_wait_bars):
                    if has_fvg and e_edge is not None:
                        pd_ok_c = True if math.isnan(pd_mid) else (e_edge <= pd_mid if d_sign == 1 else e_edge >= pd_mid)
                        if ind_r > 1.5 and pd_ok_c:
                            tier, req, sl_final = 4, e_edge, sl_px

                if tier == 0 or req is None:
                    continue

                ker_val = float(ker_arr[i]) if not math.isnan(ker_arr[i]) else 1.0
                vr_val = float(vol_ratio[i])
                if cfg.ker_min is not None and tier in cfg.ker_apply_to and ker_val < cfg.ker_min:
                    continue
                if cfg.dead_vol_min is not None and tier in cfg.dead_vol_apply_to and vr_val < cfg.dead_vol_min:
                    continue

                # E2 Trap Block on T1/T2
                if fcfg.e2_trap_block_bars > 0 and tier in (1, 2):
                    if (d_sign == 1 and bool(vrec_bull_until[i])) or (d_sign == -1 and bool(vrec_bear_until[i])):
                        continue

                # E3 Climax Burst same-direction block
                if fcfg.e3_burst_atr is not None and tier in fcfg.e3_apply_tiers:
                    if (d_sign == 1 and bool(burst_bull_blocked[i])) or (d_sign == -1 and bool(burst_bear_blocked[i])):
                        continue

                # E4 4H EMA Lag / Intraday Conflict Guard
                rmult = 1.0
                if fcfg.e4_mode != "OFF" and tier in fcfg.e4_apply_tiers and not math.isnan(pd_mid):
                    h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
                    conflict = False
                    if d_sign == -1 and pdl_swp_today and cl > pd_mid and float(m15_e20[i]) > float(m15_e50[i]) and h4_b == -1:
                        conflict = True
                    elif d_sign == 1 and pdh_swp_today and cl < pd_mid and float(m15_e20[i]) < float(m15_e50[i]) and h4_b == 1:
                        conflict = True
                    if conflict:
                        if fcfg.e4_mode == "BLOCK":
                            continue
                        elif fcfg.e4_mode == "HALF_RISK":
                            rmult = 0.5

                seen_keys.add(key)
                primary_sigs.append(ExtSignal(
                    bar=i, direction=d_sign, entry_req=float(req),
                    is_limit=True, sl_px=float(sl_final), tier=tier, sess_tag=sess_tag, risk_mult=rmult,
                ))

    # ── Part B: T5 Daily PDH/PDL Reversal ──
    t5_sigs: List[ExtSignal] = []
    if cfg.use_t5:
        t5_valid = 12
        bull_swp_bar = -999
        bull_swp_low = math.nan
        bull_shift_bar = -999
        bull_fvg_bar = -999
        bull_fvg_top = math.nan
        bear_swp_bar = -999
        bear_swp_high = math.nan
        bear_shift_bar = -999
        bear_fvg_bar = -999
        bear_fvg_bot = math.nan
        seen_t5 = set()

        for i in range(max(20, t5_valid + 2), n - 2):
            a = float(atr[i])
            if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
                continue
            hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
            pdh_i = float(pdh[i])
            pdl_i = float(pdl[i])
            if math.isnan(pdh_i) or math.isnan(pdl_i):
                continue

            if cl > op and (cl - op) >= a * 0.25 and lo < pdl_i and cl > pdl_i:
                bull_swp_bar = i
                bull_swp_low = lo
                bull_shift_bar = -999
                bull_fvg_bar = -999
                bull_fvg_top = math.nan
            if cl < op and (op - cl) >= a * 0.25 and hi > pdh_i and cl < pdh_i:
                bear_swp_bar = i
                bear_swp_high = hi
                bear_shift_bar = -999
                bear_fvg_bar = -999
                bear_fvg_bot = math.nan

            if (i - bull_swp_bar) <= t5_valid:
                if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                    bull_shift_bar = i
                if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                    bull_fvg_bar = i
                    bull_fvg_top = lo
            if (i - bear_swp_bar) <= t5_valid:
                if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                    bear_shift_bar = i
                if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                    bear_fvg_bar = i
                    bear_fvg_bot = hi

            hm_i = int(hm[i])
            in_lon = (lon_w[0] <= hm_i < lon_w[1])
            in_ny = (ny_w[0] <= hm_i < ny_w[1])
            in_nypm = (nypm_w is not None) and (nypm_w[0] <= hm_i < nypm_w[1])
            if not (in_lon or in_ny or in_nypm):
                continue
            sess_tag = 2 if in_ny else (3 if in_nypm else 1)

            for d_sign in (1, -1):
                swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
                shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
                fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
                if not ((i - swp_b) <= t5_valid and shift_b >= swp_b):
                    continue
                key = (d_sign, swp_b)
                if key in seen_t5:
                    continue
                if _close_qual(o, h, l, c, shift_b, d_sign) < 0.60:
                    continue
                rel_4h = _compute_4h_rel(
                    d_sign, float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]),
                    float(h4_atr14[i]), float(h4_e20_slope[i]),
                    cfg.h4_flat_atr_k, cfg.h4_slope_flat,
                )
                if rel_4h == "ALIGNED":
                    continue
                if fvg_b < swp_b:
                    continue

                if d_sign == 1:
                    if math.isnan(bull_fvg_top):
                        continue
                    e_ref = min(bull_fvg_top, cl)
                    swp_w = float(swp_lo_win[i])
                    swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                    raw_sl = swp_anc - 0.15 * a
                    risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct:
                        continue
                    sl_px = e_ref - risk_d * cfg.t5_sl_mult
                else:
                    if math.isnan(bear_fvg_bot):
                        continue
                    e_ref = max(bear_fvg_bot, cl)
                    swp_w = float(swp_hi_win[i])
                    swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                    raw_sl = swp_anc + 0.15 * a
                    risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct:
                        continue
                    sl_px = e_ref + risk_d * cfg.t5_sl_mult

                if fcfg.e3_burst_atr is not None and 5 in fcfg.e3_apply_tiers:
                    if (d_sign == 1 and bool(burst_bull_blocked[i])) or (d_sign == -1 and bool(burst_bear_blocked[i])):
                        continue

                seen_t5.add(key)
                t5_sigs.append(ExtSignal(
                    bar=i, direction=d_sign, entry_req=float(e_ref),
                    is_limit=True, sl_px=float(sl_px), tier=5, sess_tag=sess_tag,
                ))

    # ── Part C: Optional T6 Session Scalp ──
    t6_sigs: List[ExtSignal] = []
    if fcfg.add_scalp:
        sc_raw = detect_session_rev_scalp(
            bundle,
            confirm_mode="MSS_Q60",
            entry_mode="FVG_EDGE",
            sl_pad_atr=0.12,
            tp_mode="1.5R",
            regime_filter="ALL",
            sess_spec=fcfg.scalp_sess,
        )
        for s in sc_raw:
            if fcfg.e2_trap_block_bars > 0:
                if (s.direction == 1 and bool(vrec_bull_until[s.bar])) or (s.direction == -1 and bool(vrec_bear_until[s.bar])):
                    continue
            if fcfg.e3_burst_atr is not None and 6 in fcfg.e3_apply_tiers:
                if (s.direction == 1 and bool(burst_bull_blocked[s.bar])) or (s.direction == -1 and bool(burst_bear_blocked[s.bar])):
                    continue
            t6_sigs.append(ExtSignal(
                bar=s.bar, direction=s.direction, entry_req=s.entry_req,
                is_limit=s.is_limit, sl_px=s.sl_px, tier=6,
                custom_tp_px=s.custom_tp_px, custom_tp_rr=s.custom_tp_rr, sess_tag=s.sess_tag,
            ))

    by_bar: Dict[int, ExtSignal] = {}
    for s in primary_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    for s in t5_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    for s in t6_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    return [by_bar[k] for k in sorted(by_bar)]


def sim_v10_ext(
    bundle: dict,
    signals: List[ExtSignal],
    spec: AssetSpec,
    fcfg: Faz6Config,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
) -> dict:
    """Zero-lookahead simulator with E1 Post-TP cooldown, risk_mult support, PF and AvgR tracking."""
    cfg = fcfg.base_cfg
    arrs = bundle["arrs"]
    o, h, l, c, spr, day_ids, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    hm_arr = bundle["hm"]
    years = bundle["years"]
    atr = bundle["atr"]
    bar_mins = bundle["bar_mins"]
    slip_px = spec.slippage_price

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    busy_until = -1
    sl_cd_until = -1
    tp_cd_until = {1: -1, -1: -1}
    tp_cd_sess: Dict[int, Optional[Tuple[object, int]]] = {1: None, -1: None}

    shock_block_until = -1
    shock_active = np.zeros(n, dtype=bool)
    if cfg.shock_atr_mult is not None and cfg.shock_block_bars > 0:
        for idx in range(n):
            a_idx = float(atr[idx])
            if a_idx > 1e-12 and abs(float(c[idx]) - float(o[idx])) >= cfg.shock_atr_mult * a_idx:
                shock_block_until = max(shock_block_until, idx + cfg.shock_block_bars)
            if idx <= shock_block_until:
                shock_active[idx] = True

    raw_pnls: List[float] = []
    net_pnls: List[float] = []
    r_mults: List[float] = []
    raw_r_mults: List[float] = []
    hold_hrs: List[float] = []
    trade_years: List[int] = []
    records: List[dict] = []

    eod_hm = cfg.eod_hm
    use_eod = cfg.use_eod

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar <= sl_cd_until or sig.bar + 1 >= n:
            continue
        if shock_active[sig.bar]:
            continue
        d = sig.direction
        if sig.bar <= tp_cd_until[d]:
            continue
        if fcfg.e1_until_sess_end and tp_cd_sess[d] is not None:
            if (day_ids[sig.bar], sig.sess_tag) == tp_cd_sess[d]:
                continue

        sl_px = sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = o[fill_bar]
            actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        else:
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + cfg.lim_bars) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                if d == 1 and (l[j] + spr_j <= sig.entry_req <= h[j] + spr_j or o[j] + spr_j <= sig.entry_req):
                    raw_entry = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    actual_entry = raw_entry + slip_px * 0.5
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    raw_entry = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    actual_entry = raw_entry - slip_px * 0.5
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue
        if use_eod and hm_arr[fill_bar] >= eod_hm:
            continue
        if shock_active[fill_bar]:
            continue

        rd = abs(actual_entry - sl_px)
        raw_rd = abs(raw_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        if sig.custom_tp_px is not None:
            tp_px = sig.custom_tp_px
            raw_tp_px = sig.custom_tp_px
            tp_rr = d * (tp_px - actual_entry) / rd
        elif sig.custom_tp_rr is not None:
            tp_rr = sig.custom_tp_rr
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd
        elif cfg.tp_mode == "POOL":
            tmp = V10Signal(bar=sig.bar, direction=d, entry_req=sig.entry_req, is_limit=sig.is_limit, sl_px=sl_px, tier=sig.tier)
            tp_rr = _resolve_struct_pool_rr(bundle, tmp, actual_entry, rd, min_rr=1.50, max_rr=3.00)
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd
        else:
            tp_rr = cfg.fixed_rr if cfg.tp_mode == "FIXED" else 2.0
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd

        risk_usd = bal * risk_pct * sig.risk_mult
        lots = math.floor((risk_usd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step
        lots = round(max(spec.vol_min, lots), 6)

        sl_cur = sl_px
        raw_sl_cur = sl_px
        exit_bar = -1
        lock_cnt = 0
        locked = False
        max_fav = 0.0
        raw_pnl = 0.0
        ecn_gross = 0.0
        hit_sl_loss = False
        hit_tp_event = False
        hit_2r_bar = -1

        max_k = min(end_bar, fill_bar + 192)
        for k in range(fill_bar, max_k + 1):
            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_cur - slip_px) if d == 1 else min(ask_hi + slip_px, sl_cur + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)

            # 1) SL first
            if (d == 1 and bid_lo <= sl_cur) or (d == -1 and ask_hi >= sl_cur):
                exit_bar = k
                ex_px = (min(o[k], sl_cur) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_cur) + slip_px)
                raw_pnl = d * (raw_sl_cur - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                if not locked:
                    hit_sl_loss = True
                elif fcfg.e1_trigger == "TP_OR_LOCK":
                    hit_tp_event = True
                break

            # 2) TP
            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_pnl = d * (raw_tp_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                hit_tp_event = True
                hit_2r_bar = k if hit_2r_bar < 0 else hit_2r_bar
                break

            # 3) EOD
            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[k] - slip_px) if d == 1 else (c[k] + spr_k + slip_px)
                raw_pnl = d * (c[k] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            fav_k = (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)
            if fav_k > max_fav:
                max_fav = fav_k
            if hit_2r_bar < 0 and max_fav >= 2.0 * rd:
                hit_2r_bar = k

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

            # +1.5R Profit Lock updates
            if not locked:
                if cfg.lock_mode == "LOCK_2CLS":
                    if d * (c[k] - actual_entry) >= 1.5 * rd:
                        lock_cnt += 1
                        if lock_cnt >= 2:
                            sl_cur = actual_entry + d * 1.5 * rd
                            raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                            locked = True
                elif cfg.lock_mode == "LOCK_ON_2R":
                    if max_fav >= 2.0 * rd:
                        sl_cur = actual_entry + d * 1.5 * rd
                        raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                        locked = True

        if exit_bar < 0:
            exit_bar = max_k
            spr_k = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        hold_h = (exit_bar - fill_bar) * bar_mins / 60.0

        r_m = (net_pnl / risk_usd) if risk_usd > 1e-9 else 0.0
        raw_r_m = (raw_pnl / risk_usd) if risk_usd > 1e-9 else 0.0

        raw_pnls.append(raw_pnl)
        net_pnls.append(net_pnl)
        r_mults.append(r_m)
        raw_r_mults.append(raw_r_m)
        hold_hrs.append(hold_h)
        trade_years.append(int(years[fill_bar]))
        records.append({
            "sig_bar": sig.bar, "fill_bar": fill_bar, "exit_bar": exit_bar,
            "tier": sig.tier, "dir": d, "year": int(years[fill_bar]),
            "raw_pnl": raw_pnl, "net_pnl": net_pnl, "r_mult": r_m, "hold_h": hold_h,
        })

        busy_until = exit_bar
        if hit_sl_loss and cfg.sl_cooldown_bars > 0:
            sl_cd_until = exit_bar + cfg.sl_cooldown_bars

        if hit_tp_event or (fcfg.e1_trigger == "TP_OR_LOCK" and hit_2r_bar >= 0):
            if fcfg.e1_cd_bars > 0:
                tp_cd_until[d] = max(tp_cd_until[d], exit_bar + fcfg.e1_cd_bars)
            if fcfg.e1_until_sess_end:
                tp_cd_sess[d] = (day_ids[exit_bar], sig.sess_tag)

    n_tr = len(net_pnls)
    wins = sum(1 for x in net_pnls if x > 0)
    gp = sum(x for x in net_pnls if x > 0)
    gl = -sum(x for x in net_pnls if x < 0)
    raw_gp = sum(x for x in raw_pnls if x > 0)
    raw_gl = -sum(x for x in raw_pnls if x < 0)

    yr_net: Dict[int, float] = {}
    yr_raw: Dict[int, float] = {}
    for yr, npnl, rpnl in zip(trade_years, net_pnls, raw_pnls):
        yr_net[yr] = yr_net.get(yr, 0.0) + npnl
        yr_raw[yr] = yr_raw.get(yr, 0.0) + rpnl

    return {
        "N": n_tr,
        "Win%": (wins / n_tr * 100.0) if n_tr else 0.0,
        "Raw$": float(sum(raw_pnls)),
        "Net$": float(sum(net_pnls)),
        "PF": (gp / gl) if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": (raw_gp / raw_gl) if raw_gl > 0 else (99.0 if raw_gp > 0 else 0.0),
        "AvgR": float(np.mean(r_mults)) if r_mults else 0.0,
        "RawAvgR": float(np.mean(raw_r_mults)) if raw_r_mults else 0.0,
        "MaxDD%": float(max_tot_dd),
        "AvgHoldH": float(np.mean(hold_hrs)) if hold_hrs else 0.0,
        "yr_net": yr_net,
        "yr_raw": yr_raw,
        "gp": gp,
        "gl": gl,
        "raw_gp": raw_gp,
        "raw_gl": raw_gl,
        "records": records,
    }


def eval_ext_row(
    bundle: dict,
    spec: AssetSpec,
    fcfg: Faz6Config,
    base_row: Optional[dict] = None,
    signals: Optional[List[ExtSignal]] = None,
) -> Tuple[dict, dict, dict]:
    if signals is None:
        signals = generate_faz6_signals(bundle, fcfg)
    tr_end = bundle["tr_end"]
    n = bundle["arrs"]["n"]
    tr = sim_v10_ext(bundle, signals, spec, fcfg, 0, tr_end, risk_pct=0.01)
    oo = sim_v10_ext(bundle, signals, spec, fcfg, tr_end + 1, n - 2, risk_pct=0.01)

    tot_n = tr["N"] + oo["N"]
    tot_wins = (tr["Win%"] / 100.0 * tr["N"]) + (oo["Win%"] / 100.0 * oo["N"])
    all_raw = tr["Raw$"] + oo["Raw$"]
    all_net = tr["Net$"] + oo["Net$"]
    max_dd = max(tr["MaxDD%"], oo["MaxDD%"])
    avg_hold = ((tr["AvgHoldH"] * tr["N"]) + (oo["AvgHoldH"] * oo["N"])) / tot_n if tot_n else 0.0
    avg_r = ((tr["AvgR"] * tr["N"]) + (oo["AvgR"] * oo["N"])) / tot_n if tot_n else 0.0
    raw_avg_r = ((tr["RawAvgR"] * tr["N"]) + (oo["RawAvgR"] * oo["N"])) / tot_n if tot_n else 0.0

    all_gp = tr["gp"] + oo["gp"]
    all_gl = tr["gl"] + oo["gl"]
    all_pf = (all_gp / all_gl) if all_gl > 0 else (99.0 if all_gp > 0 else 0.0)
    all_rgp = tr["raw_gp"] + oo["raw_gp"]
    all_rgl = tr["raw_gl"] + oo["raw_gl"]
    all_rpf = (all_rgp / all_rgl) if all_rgl > 0 else (99.0 if all_rgp > 0 else 0.0)

    yr_all: Dict[int, float] = {}
    for y in range(2021, 2027):
        v = tr["yr_net"].get(y, 0.0) + oo["yr_net"].get(y, 0.0)
        if y in tr["yr_net"] or y in oo["yr_net"]:
            yr_all[y] = v
    pos_yrs = sum(1 for v in yr_all.values() if v > 0)
    tot_yrs = len(yr_all)
    both_pos = bool(tr["Net$"] > 0 and oo["Net$"] > 0)

    row: Dict[str, object] = {
        "Base": fcfg.base_name,
        "Variant": fcfg.name,
        "N": tot_n,
        "TR_N": tr["N"],
        "OOS_N": oo["N"],
        "Win%": round((tot_wins / tot_n * 100.0) if tot_n else 0.0, 2),
        "TR_Raw$": round(tr["Raw$"], 2),
        "OOS_Raw$": round(oo["Raw$"], 2),
        "ALL_Raw$": round(all_raw, 2),
        "RawPF": round(all_rpf, 2),
        "TR_Net$": round(tr["Net$"], 2),
        "OOS_Net$": round(oo["Net$"], 2),
        "ALL_Net$": round(all_net, 2),
        "TR_PF": round(tr["PF"], 2),
        "OOS_PF": round(oo["PF"], 2),
        "PF": round(all_pf, 2),
        "TR_DD%": round(tr["MaxDD%"], 2),
        "OOS_DD%": round(oo["MaxDD%"], 2),
        "MaxDD%": round(max_dd, 2),
        "AvgHoldH": round(avg_hold, 2),
        "AvgR": round(avg_r, 3),
        "RawAvgR": round(raw_avg_r, 3),
        "PosYrs": f"{pos_yrs}/{tot_yrs}",
        "BothPos": both_pos,
    }

    if base_row is not None:
        d_tr = float(row["TR_Net$"]) - float(base_row["TR_Net$"])
        d_oo = float(row["OOS_Net$"]) - float(base_row["OOS_Net$"])
        d_all = float(row["ALL_Net$"]) - float(base_row["ALL_Net$"])
        d_raw = float(row["ALL_Raw$"]) - float(base_row["ALL_Raw$"])
        d_dd = float(row["MaxDD%"]) - float(base_row["MaxDD%"])
        row.update({
            "dTR_Net$": round(d_tr, 2),
            "dOOS_Net$": round(d_oo, 2),
            "dALL_Net$": round(d_all, 2),
            "dALL_Raw$": round(d_raw, 2),
            "dDD%": round(d_dd, 2),
        })
        if both_pos and d_tr > 0 and d_oo > 0 and d_raw > 0 and d_dd <= 1.0:
            verdict = "ADOPT-CANDIDATE"
        elif both_pos and d_dd <= -1.0 and float(row["ALL_Net$"]) >= 0.90 * float(base_row["ALL_Net$"]):
            verdict = "PROP-SAFER"
        else:
            verdict = "REJECT"
        row["Verdict"] = verdict
    else:
        row.update({"dTR_Net$": 0.0, "dOOS_Net$": 0.0, "dALL_Net$": 0.0, "dALL_Raw$": 0.0, "dDD%": 0.0, "Verdict": "BASE"})

    return row, tr, oo


def build_variant_suite(base_name: str, base_cfg: V10Config, add_scalp: bool) -> List[Faz6Config]:
    def mk(nm: str, **kw) -> Faz6Config:
        return Faz6Config(name=nm, base_name=base_name, base_cfg=base_cfg, add_scalp=add_scalp, **kw)

    return [
        # E1: Post-TP Cooldown
        mk("E1a_TP_CD8", e1_cd_bars=8, e1_trigger="TP_OR_LOCK"),
        mk("E1b_TP_CD12", e1_cd_bars=12, e1_trigger="TP_OR_LOCK"),
        mk("E1c_TP_SESS_END", e1_until_sess_end=True, e1_trigger="TP_OR_LOCK"),
        mk("E1a_TPONLY_CD8", e1_cd_bars=8, e1_trigger="TP_ONLY"),
        mk("E1b_TPONLY_CD12", e1_cd_bars=12, e1_trigger="TP_ONLY"),
        # E2: V-Reclaim OB Cancellation
        mk("E2a_VREC60_DEL", e2_reclaim_frac=0.60, e2_trap_block_bars=0),
        mk("E2b_VREC70_DEL", e2_reclaim_frac=0.70, e2_trap_block_bars=0),
        mk("E2a_VREC60_TRAP6", e2_reclaim_frac=0.60, e2_trap_block_bars=6),
        mk("E2b_VREC70_TRAP6", e2_reclaim_frac=0.70, e2_trap_block_bars=6),
        # E3: Climax Burst Same-Dir Block
        mk("E3a_BURST20_2B_T126", e3_burst_atr=2.0, e3_burst_bars=2, e3_apply_tiers=(1, 2, 6)),
        mk("E3a_BURST20_3B_T126", e3_burst_atr=2.0, e3_burst_bars=3, e3_apply_tiers=(1, 2, 6)),
        mk("E3a_BURST20_4B_T126", e3_burst_atr=2.0, e3_burst_bars=4, e3_apply_tiers=(1, 2, 6)),
        mk("E3b_BURST22_2B_T126", e3_burst_atr=2.2, e3_burst_bars=2, e3_apply_tiers=(1, 2, 6)),
        mk("E3b_BURST22_3B_T126", e3_burst_atr=2.2, e3_burst_bars=3, e3_apply_tiers=(1, 2, 6)),
        mk("E3b_BURST22_4B_T126", e3_burst_atr=2.2, e3_burst_bars=4, e3_apply_tiers=(1, 2, 6)),
        # E4: 4H EMA Lag Conflict Guard
        mk("E4a_H4LAG_BLK_T13", e4_mode="BLOCK", e4_apply_tiers=(1, 3)),
        mk("E4b_H4LAG_HALF_T13", e4_mode="HALF_RISK", e4_apply_tiers=(1, 3)),
        mk("E4a_H4LAG_BLK_T123", e4_mode="BLOCK", e4_apply_tiers=(1, 2, 3)),
        mk("E4b_H4LAG_HALF_T123", e4_mode="HALF_RISK", e4_apply_tiers=(1, 2, 3)),
    ]


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")
    b = add_m15_emas(b)

    v99_cfg = V10Config(name="V99_BASE")
    v10_cfg = V10Config(
        name="V10_BASE",
        ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,),
        ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )

    # ── 1. BASE_V99 Ablations ──
    b99_fcfg = Faz6Config(name="BASE_V99", base_name="V99", base_cfg=v99_cfg, add_scalp=False)
    b99_row, b99_tr, b99_oo = eval_ext_row(b, spec, b99_fcfg)
    rows_v99 = [b99_row]
    for vc in build_variant_suite("V99", v99_cfg, False):
        r, _, _ = eval_ext_row(b, spec, vc, base_row=b99_row)
        rows_v99.append(r)

    # ── 2. BASE_V10 Ablations ──
    b10_fcfg = Faz6Config(name="BASE_V10", base_name="V10", base_cfg=v10_cfg, add_scalp=True)
    b10_row, b10_tr, b10_oo = eval_ext_row(b, spec, b10_fcfg)
    rows_v10 = [b10_row]
    v10_res_map: Dict[str, Tuple[dict, dict, dict]] = {"BASE_V10": (b10_row, b10_tr, b10_oo)}
    for vc in build_variant_suite("V10", v10_cfg, True):
        r, tr_d, oo_d = eval_ext_row(b, spec, vc, base_row=b10_row)
        rows_v10.append(r)
        v10_res_map[vc.name] = (r, tr_d, oo_d)

    # ── 3. SOLO T1 Check for E2 V-Reclaim ──
    t1_cfg = V10Config(name="SOLO_T1_V10", tiers=(1,), use_t5=False, ds_disp_atr=0.75)
    t1_base = Faz6Config(name="SOLO_T1_BASE", base_name="T1", base_cfg=t1_cfg, add_scalp=False)
    t1_brow, _, _ = eval_ext_row(b, spec, t1_base)
    rows_t1 = [t1_brow]
    for nm, fr, tb in [
        ("SOLO_T1_VREC60_DEL", 0.60, 0),
        ("SOLO_T1_VREC70_DEL", 0.70, 0),
        ("SOLO_T1_VREC60_TRAP6", 0.60, 6),
        ("SOLO_T1_VREC70_TRAP6", 0.70, 6),
    ]:
        r, _, _ = eval_ext_row(b, spec, Faz6Config(name=nm, base_name="T1", base_cfg=t1_cfg, e2_reclaim_frac=fr, e2_trap_block_bars=tb), base_row=t1_brow)
        rows_t1.append(r)

    # ── 4. Combined Faz 6 Stacks on BOTH V99 and V10 ──
    combo_specs = [
        ("CMB_E1a8_E2a60DEL", dict(e1_cd_bars=8, e2_reclaim_frac=0.60)),
        ("CMB_E1b12_E2a60DEL", dict(e1_cd_bars=12, e2_reclaim_frac=0.60)),
        ("CMB_E1a8_E2a60TRAP6", dict(e1_cd_bars=8, e2_reclaim_frac=0.60, e2_trap_block_bars=6)),
        ("CMB_E1a8_E2a60DEL_E3a20_2B", dict(e1_cd_bars=8, e2_reclaim_frac=0.60, e3_burst_atr=2.0, e3_burst_bars=2)),
        ("CMB_E1a8_E2a60DEL_E4bHALF", dict(e1_cd_bars=8, e2_reclaim_frac=0.60, e4_mode="HALF_RISK", e4_apply_tiers=(1, 3))),
        ("CMB_ALL_E1a8_E2b70_E3b22_E4b", dict(e1_cd_bars=8, e2_reclaim_frac=0.70, e3_burst_atr=2.2, e3_burst_bars=2, e4_mode="HALF_RISK", e4_apply_tiers=(1, 3))),
        ("CMB_E1b12_E4aBLK", dict(e1_cd_bars=12, e4_mode="BLOCK", e4_apply_tiers=(1, 3))),
    ]
    rows_cmb = []
    cmb_v10_map: Dict[str, Tuple[dict, dict, dict]] = {}
    for nm, kw in combo_specs:
        r99, _, _ = eval_ext_row(b, spec, Faz6Config(name=f"V99_{nm}", base_name="V99", base_cfg=v99_cfg, add_scalp=False, **kw), base_row=b99_row)
        r10, tr10, oo10 = eval_ext_row(b, spec, Faz6Config(name=f"V10_{nm}", base_name="V10", base_cfg=v10_cfg, add_scalp=True, **kw), base_row=b10_row)
        rows_cmb.extend([r99, r10])
        cmb_v10_map[f"V10_{nm}"] = (r10, tr10, oo10)

    df99 = pd.DataFrame(rows_v99)
    df10 = pd.DataFrame(rows_v10)
    dft1 = pd.DataFrame(rows_t1)
    dfcm = pd.DataFrame(rows_cmb)

    cols = [
        "Base", "Variant", "N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF",
        "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "AvgR", "PosYrs", "BothPos",
        "dTR_Net$", "dOOS_Net$", "dALL_Net$", "dALL_Raw$", "dDD%", "Verdict"
    ]

    print("\n=== FAZ 6 ON V9.9 BASELINE ===")
    print(df99[cols].to_string(index=False))
    print("\n=== FAZ 6 ON V10 STACK (FULL_F_PLUS_SCALP_XAU) ===")
    print(df10[cols].to_string(index=False))
    print("\n=== FAZ 6 SOLO T1 (E2 V-RECLAIM) ===")
    print(dft1[cols].to_string(index=False))
    print("\n=== FAZ 6 COMBINATIONS ===")
    print(dfcm[cols].to_string(index=False))

    # Build annual breakdown for BASE_V99, BASE_V10 and top Faz 6 V10 variants
    best_v10_cands = sorted(
        [r for r in rows_v10[1:] + [x for x in rows_cmb if x["Base"] == "V10"] if r["BothPos"]],
        key=lambda x: (x["Verdict"] == "ADOPT-CANDIDATE", x["ALL_Net$"] - x["MaxDD%"] * 100),
        reverse=True,
    )[:4]
    yr_rows = []
    yr_sources = [("BASE_V99", b99_tr, b99_oo), ("BASE_V10", b10_tr, b10_oo)]
    for cand in best_v10_cands:
        nm = str(cand["Variant"])
        if nm in v10_res_map:
            _, td, od = v10_res_map[nm]
            yr_sources.append((nm, td, od))
        elif nm in cmb_v10_map:
            _, td, od = cmb_v10_map[nm]
            yr_sources.append((nm, td, od))

    for nm, td, od in yr_sources:
        rec = {"Variant": nm}
        for y in range(2021, 2027):
            net_y = td["yr_net"].get(y, 0.0) + od["yr_net"].get(y, 0.0)
            raw_y = td["yr_raw"].get(y, 0.0) + od["yr_raw"].get(y, 0.0)
            rec[f"{y}_Net"] = f"${net_y:,.0f}"
            rec[f"{y}_Raw"] = f"${raw_y:,.0f}"
        yr_rows.append(rec)
    df_yr = pd.DataFrame(yr_rows)

    now_str = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M")
    md_parts = [
        f"<!-- Tarih / Saat: {now_str} (+03:00) -->",
        "# V10 Faz 6 — Post-TP Cooldown, V-Reclaim OB İptali, Climax Kovalama & 4H EMA Gecikmesi (XAUUSD M15)",
        "",
        "- **Kapsam:** `XAUUSD M15`, `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, `$10,000` ayrı başlangıç sermayesi, `%1.0` risk, sıfır lookahead (aynı bar SL önce).",
        "- **Maliyet:** `Raw $0` ve gerçek tarihsel spread + kayma + `$7/lot` ECN yan yana raporlanmıştır.",
        "",
        "## 1. V9.9 Baz Çizgisi Üzerinde Tekil Ablasyonlar",
        "",
        df_to_md(df99[cols]),
        "",
        "## 2. Güncel V10 Stack (`FULL_F_PLUS_SCALP_XAU`) Üzerinde Tekil Ablasyonlar",
        "",
        df_to_md(df10[cols]),
        "",
        "## 3. `SOLO T1` Üzerinde `E2` V-Reclaim OB İptali Etkisi",
        "",
        df_to_md(dft1[cols]),
        "",
        "## 4. Birleşik Faz 6 Kombinasyonları (`V9.9` & `V10`)",
        "",
        df_to_md(dfcm[cols]),
        "",
        "## 5. Yıllık Kırılım (`2021–2026`, `$7/lot` ECN vs `Raw $0`)",
        "",
        df_to_md(df_yr),
        "",
    ]
    REPORT_PATH.write_text("\n".join(md_parts), encoding="utf-8")
    print(f"\nReport written to: {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
