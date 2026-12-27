# Tarih / Saat: 2026-12-18 15:18 (+03:00)
"""
V11 XAUUSD (M15) Araştırma — Modül 3 & Modül 4 + Birleşik Final Stack
- Modül 3: LQ Sweep + PDH/PDL Reversal Yenileme (2-Bar Stop-Hunt Reclaim, FVG Edge vs FVG %50 vs OTE %50 + %75/%65 SL, Replace vs Add onto T5, MAE teşhisi)
- Modül 4: Altın Seans İçi Giriş + Dinamik Range Genişletmeli Plan (ADAPT_A Hız Bazlı & ADAPT_B KER+Vol Bazlı -> 3.5R / 4.0R / LH-HL Trail EOD)
- Modül 5 Hazırlık: Tüm modüllerden kanıtlanan BothPos kazananların birleşik testi + %0.5 Prop Risk & 2021-2026 yıllık dağılım.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v10_xau_common import (  # noqa: E402
    V10Config,
    V10Signal,
    _compute_4h_rel,
    _resolve_struct_pool_rr,
    detect_session_rev_scalp,
    generate_v10_signals,
    load_v10_xau_bundle,
)
from v10_xau_tcont_swing_research import (  # noqa: E402
    TContConfig,
    TContSignal,
    detect_tcont_signals,
    to_tcont_sigs,
)
from v10_xau_liquidity_bias_unified import detect_mod2_signals  # noqa: E402
from v11_xau_chop_t6_research import (  # noqa: E402
    ALL_YEARS,
    V11Signal,
    detect_t6_v11,
    enrich_v11_features,
    eval_v11,
    run_v11_sim,
    to_v11_sigs,
)

MASTER_DATA_JSON = SCRIPT_DIR / "v11_xau_all_results.json"


def detect_t5_v11(
    bundle: dict,
    two_bar_reclaim: bool = False,
    entry_geom: str = "FVG_EDGE",     # FVG_EDGE | FVG_50 | OTE_50
    sl_mult: float = 0.65,
    max_sl_pct: float = 0.015,
    gold_sess_only: bool = False,
    include_asia_lon_lq: bool = False,
) -> List[V11Signal]:
    """Configurable V11 T5 Daily PDH/PDL (+ optional Asia/Lon LQ) Reversal detector."""
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    pdh = bundle["pdh"]
    pdl = bundle["pdl"]
    h4_c = bundle["h4_c"]
    h4_e20 = bundle["h4_e20"]
    h4_e50 = bundle["h4_e50"]
    h4_atr14 = bundle["h4_atr14"]
    h4_e20_slope = bundle["h4_e20_slope"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    swp_lo_win = pd.Series(l).rolling(12).min().values
    swp_hi_win = pd.Series(h).rolling(12).max().values

    lon_w = (540, 720) if gold_sess_only else (420, 690)
    ny_w = (915, 1140) if gold_sess_only else (930, 1200)
    a_s0, a_s1 = (60, 540) if gold_sess_only else (0, 360)
    l_s0, l_s1 = (540, 720)

    t5_valid = 12
    cur_date = None
    acc_ah, acc_al = math.nan, math.nan
    asia_h, asia_l = math.nan, math.nan
    acc_lh, acc_ll = math.nan, math.nan
    lon_h, lon_l = math.nan, math.nan

    bull_swp_bar, bull_swp_low, bull_shift_bar, bull_fvg_bar = -999, math.nan, -999, -999
    bull_fvg_top, bull_fvg_bot = math.nan, math.nan
    bear_swp_bar, bear_swp_high, bear_shift_bar, bear_fvg_bar = -999, math.nan, -999, -999
    bear_fvg_bot, bear_fvg_top = math.nan, math.nan
    seen_t5 = set()
    out: List[V11Signal] = []

    for i in range(max(20, t5_valid + 2), n - 2):
        d_id = day_ids[i]
        hm_i = int(hm[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        if d_id != cur_date:
            cur_date = d_id
            acc_ah, acc_al = math.nan, math.nan
            asia_h, asia_l = math.nan, math.nan
            acc_lh, acc_ll = math.nan, math.nan
            lon_h, lon_l = math.nan, math.nan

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
        if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
            continue
        pdh_i = float(pdh[i])
        pdl_i = float(pdl[i])
        if math.isnan(pdh_i) or math.isnan(pdl_i):
            continue

        # 1-bar Sweep
        pdl_1b = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
        asia_1b = include_asia_lon_lq and (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
        lon_1b = include_asia_lon_lq and (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
        # 2-bar Sweep Reclaim
        h1, l1, c1 = float(h[i - 1]), float(l[i - 1]), float(c[i - 1])
        pdl_2b = two_bar_reclaim and (not math.isnan(pdl_i)) and (l1 < pdl_i) and (c1 <= pdl_i) and (cl > pdl_i)
        asia_2b = two_bar_reclaim and include_asia_lon_lq and (not math.isnan(asia_l)) and (l1 < asia_l) and (c1 <= asia_l) and (cl > asia_l)
        lon_2b = two_bar_reclaim and include_asia_lon_lq and (not math.isnan(lon_l)) and (l1 < lon_l) and (c1 <= lon_l) and (cl > lon_l)

        if cl > op and (cl - op) >= a * 0.25 and (pdl_1b or asia_1b or lon_1b or pdl_2b or asia_2b or lon_2b):
            bull_swp_bar = i
            bull_swp_low = min(lo, l1) if (pdl_2b or asia_2b or lon_2b) else lo
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top, bull_fvg_bot = math.nan, math.nan

        pdh_1b = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)
        asia_1bs = include_asia_lon_lq and (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
        lon_1bs = include_asia_lon_lq and (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
        pdh_2b = two_bar_reclaim and (not math.isnan(pdh_i)) and (h1 > pdh_i) and (c1 >= pdh_i) and (cl < pdh_i)
        asia_2bs = two_bar_reclaim and include_asia_lon_lq and (not math.isnan(asia_h)) and (h1 > asia_h) and (c1 >= asia_h) and (cl < asia_h)
        lon_2bs = two_bar_reclaim and include_asia_lon_lq and (not math.isnan(lon_h)) and (h1 > lon_h) and (c1 >= lon_h) and (cl < lon_h)

        if cl < op and (op - cl) >= a * 0.25 and (pdh_1b or asia_1bs or lon_1bs or pdh_2b or asia_2bs or lon_2bs):
            bear_swp_bar = i
            bear_swp_high = max(hi, h1) if (pdh_2b or asia_2bs or lon_2bs) else hi
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot, bear_fvg_top = math.nan, math.nan

        if (i - bull_swp_bar) <= t5_valid:
            if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                bull_fvg_bar = i
                bull_fvg_top = lo
                bull_fvg_bot = float(h[i - 2])
        if (i - bear_swp_bar) <= t5_valid:
            if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                bear_fvg_bar = i
                bear_fvg_bot = hi
                bear_fvg_top = float(l[i - 2])

        in_lon = lon_w[0] <= hm_i < lon_w[1]
        in_ny = ny_w[0] <= hm_i < ny_w[1]
        if not (in_lon or in_ny):
            continue
        sess_tag = 2 if in_ny else 1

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
                float(h4_atr14[i]), float(h4_e20_slope[i]), None, False,
            )
            if rel_4h == "ALIGNED":
                continue
            if entry_geom in ("FVG_EDGE", "FVG_50") and fvg_b < swp_b:
                continue

            if d_sign == 1:
                swp_w = float(swp_lo_win[i])
                swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                raw_sl = swp_anc - 0.15 * a
                if entry_geom == "FVG_EDGE":
                    if math.isnan(bull_fvg_top):
                        continue
                    e_ref = min(bull_fvg_top, cl)
                elif entry_geom == "FVG_50":
                    if math.isnan(bull_fvg_top) or math.isnan(bull_fvg_bot):
                        continue
                    e_ref = min(0.5 * (bull_fvg_top + bull_fvg_bot), cl)
                else:  # OTE_50
                    leg_hi = max(float(h[shift_b]), cl)
                    e_ref = min(0.5 * (swp_anc + leg_hi), cl)
                risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or e_ref <= raw_sl:
                    continue
                sl_px = e_ref - risk_d * sl_mult
            else:
                swp_w = float(swp_hi_win[i])
                swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                raw_sl = swp_anc + 0.15 * a
                if entry_geom == "FVG_EDGE":
                    if math.isnan(bear_fvg_bot):
                        continue
                    e_ref = max(bear_fvg_bot, cl)
                elif entry_geom == "FVG_50":
                    if math.isnan(bear_fvg_bot) or math.isnan(bear_fvg_top):
                        continue
                    e_ref = max(0.5 * (bear_fvg_bot + bear_fvg_top), cl)
                else:  # OTE_50
                    leg_lo = min(float(l[shift_b]), cl)
                    e_ref = max(0.5 * (swp_anc + leg_lo), cl)
                risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or e_ref >= raw_sl:
                    continue
                sl_px = e_ref + risk_d * sl_mult

            seen_t5.add(key)
            out.append(V11Signal(
                bar=i, direction=d_sign, entry_req=float(e_ref), is_limit=True,
                sl_px=float(sl_px), tier=5, sess_tag=sess_tag, exit_mode="POOL",
                lim_bars=24, eod_hm=1350,
            ))
    return out


def build_v11_portfolio(
    bundle: dict,
    two_bar_t123: bool = False,
    custom_t5: Optional[List[V11Signal]] = None,
    replace_t5: bool = True,
    custom_t6: Optional[List[V11Signal]] = None,
    sess_mode: str = "STD",       # STD | XAU_SPEC
    gold_sess_filter: bool = False,
) -> List[V11Signal]:
    """Builds V10_BASE or modified V11 XAU portfolio cleanly."""
    v10_cfg = V10Config(
        name="V11_BUILD", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
        two_bar_reclaim=two_bar_t123,
        use_t5=(not replace_t5) or (custom_t5 is None),
        sess_mode=sess_mode,
    )
    sigs_base = to_v11_sigs(to_tcont_sigs(generate_v10_signals(bundle, v10_cfg)))
    if custom_t5 is not None:
        if replace_t5:
            sigs_15 = sorted(sigs_base + custom_t5, key=lambda x: (x.bar, x.tier))
        else:
            taken = {s.bar for s in sigs_base}
            sigs_15 = sorted(sigs_base + [s for s in custom_t5 if s.bar not in taken], key=lambda x: (x.bar, x.tier))
    else:
        sigs_15 = sigs_base

    # T1..T5 dedup per bar (priority lowest tier)
    by_b: Dict[int, V11Signal] = {}
    for s in sigs_15:
        if s.bar not in by_b:
            by_b[s.bar] = s
    sigs_15 = [by_b[k] for k in sorted(by_b)]

    if custom_t6 is None:
        t6_raw = detect_session_rev_scalp(bundle, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC")
        t6_sigs = to_v11_sigs(to_tcont_sigs(t6_raw))
    else:
        t6_sigs = custom_t6

    taken_15 = {s.bar for s in sigs_15}
    merged_16 = sigs_15 + [s for s in t6_sigs if s.bar not in taken_15]

    tcont_sess = "XAU_SPEC" if sess_mode == "XAU_SPEC" else "STD"
    tc_k35 = detect_tcont_signals(bundle, TContConfig(
        name="K35", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL",
        sess_spec=tcont_sess, eod_hm=23 * 60,
    ))
    taken_16 = {s.bar for s in merged_16}
    merged_17 = merged_16 + [s for s in to_v11_sigs(tc_k35) if s.bar not in taken_16]

    bias_hyb = bundle["m1b_bias"]
    v10_m1b = [s for s in merged_17 if not (s.tier in (1, 2, 3, 7) and int(bias_hyb[s.bar]) != 0 and int(bias_hyb[s.bar]) != s.direction)]

    m2a_35 = detect_mod2_signals(bundle, "M2a_035", "4H", None)
    m2a_35_m1b = [s for s in to_v11_sigs(m2a_35) if not (int(bias_hyb[s.bar]) != 0 and int(bias_hyb[s.bar]) != s.direction)]
    taken_final = {s.bar for s in v10_m1b}
    final = sorted(v10_m1b + [s for s in m2a_35_m1b if s.bar not in taken_final], key=lambda x: (x.bar, x.tier))

    if gold_sess_filter:
        hm = bundle["hm"]
        # Only allow entries triggered during London (02-05 NY: 540-720) or COMEX/NY (08:15-12:00 NY: 915-1140)
        final = [s for s in final if (540 <= int(hm[s.bar]) < 720) or (915 <= int(hm[s.bar]) < 1140)]
    return final


def run_v11_adaptive_sim(
    bundle: dict,
    signals: List[V11Signal],
    spec: AssetSpec,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
    cd_bars: int = 12,
    cd_skip_t6: bool = True,
    shock_atr: float = 2.5,
    shock_bars: int = 2,
    adapt_mode: str = "NONE",      # NONE | ADAPT_A_L10_35 | ADAPT_A_L15_35 | ADAPT_A_L15_40 | ADAPT_A_L15_TRAIL | ADAPT_B_TRAIL | ADAPT_B_35
    adapt_fast_bars: int = 4,      # 3 or 4 M15 bars after fill to reach +1.5R
    adapt_adr_cap: float = 0.75,
    adapt_apply_to: Tuple[int, ...] = (1, 2, 3, 5, 8),
) -> dict:
    """Simulator supporting Gold-only Adaptive Range Expansion (ADAPT_A & ADAPT_B)."""
    if adapt_mode == "NONE":
        return run_v11_sim(bundle, signals, spec, start_bar, end_bar, risk_pct=risk_pct, cd_bars=cd_bars, cd_skip_t6=cd_skip_t6, shock_atr=shock_atr, shock_bars=shock_bars)

    arrs = bundle["arrs"]
    o, h, l, c, spr, n_tot = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm_arr, years, atr, bar_mins = bundle["hm"], bundle["years"], bundle["atr"], bundle["bar_mins"]
    d1_adr14 = bundle["d1_adr14"]
    ker10 = bundle["ker10"]
    vol_ratio = bundle["vol_ratio"]
    slip_px = spec.slippage_price

    # Causal intraday high/low tracking for day range < 0.75 ADR check
    day_hi_arr = np.zeros(n_tot, dtype=np.float64)
    day_lo_arr = np.zeros(n_tot, dtype=np.float64)
    cur_d, dhi, dlo = None, -1e9, 1e9
    for idx in range(n_tot):
        if day_ids[idx] != cur_d:
            cur_d = day_ids[idx]
            dhi, dlo = float(h[idx]), float(l[idx])
        else:
            dhi = max(dhi, float(h[idx]))
            dlo = min(dlo, float(l[idx]))
        day_hi_arr[idx] = dhi
        day_lo_arr[idx] = dlo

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

    raw_p, net_p, hrs, yrs, sl_pcts = [], [], [], [], []
    extra_n = 0
    adapt_triggers = 0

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
        expanded = False
        active_eod_hm = eod_hm
        can_adapt = sig.tier in adapt_apply_to and em == "POOL"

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

            fk = (bhi - ae) if d == 1 else (ae - alo)
            if fk > mfav:
                mfav = fk

            # Check adaptive expansion trigger BEFORE fixed TP takes us out at 1.5-2R if +1.5R reached fast!
            if can_adapt and not expanded:
                adr_k = float(d1_adr14[k])
                drng_k = day_hi_arr[k] - day_lo_arr[k]
                adr_ok = (adr_k <= 1e-12) or (drng_k < adapt_adr_cap * adr_k)
                if adapt_mode.startswith("ADAPT_A") and (k - fb) <= adapt_fast_bars and fk >= 1.5 * rd and adr_ok:
                    expanded = True
                    adapt_triggers += 1
                    lock_r = 1.0 if "L10" in adapt_mode else 1.5
                    csl = ae + d * lock_r * rd
                    crsl = re + d * lock_r * rrd
                    if (d == 1 and csl > slc) or (d == -1 and csl < slc):
                        slc, rslc = csl, crsl
                    locked = True
                    if "TRAIL" in adapt_mode:
                        has_ftp = False
                        active_eod_hm = 1410
                    elif "40" in adapt_mode:
                        tp_px = ae + d * 4.0 * rd
                        rtp_px = re + d * 4.0 * rrd
                    else:
                        tp_px = ae + d * 3.5 * rd
                        rtp_px = re + d * 3.5 * rrd
                elif adapt_mode.startswith("ADAPT_B") and fk >= 1.5 * rd and adr_ok:
                    ker_k = float(ker10[k]) if not math.isnan(ker10[k]) else 0.0
                    vr_k = float(vol_ratio[k]) if not math.isnan(vol_ratio[k]) else 0.0
                    if ker_k >= 0.35 and vr_k >= 1.0:
                        expanded = True
                        adapt_triggers += 1
                        csl = ae + d * 1.5 * rd
                        crsl = re + d * 1.5 * rrd
                        if (d == 1 and csl > slc) or (d == -1 and csl < slc):
                            slc, rslc = csl, crsl
                        locked = True
                        if "TRAIL" in adapt_mode:
                            has_ftp = False
                            active_eod_hm = 1410
                        else:
                            tp_px = ae + d * 3.5 * rd
                            rtp_px = re + d * 3.5 * rrd

            if has_ftp and ((d == 1 and bhi >= tp_px) or (d == -1 and alo <= tp_px)):
                exb = k
                rpnl = d * (rtp_px - re) * lots * spec.usd_per_unit
                egr = d * (tp_px - ae) * lots * spec.usd_per_unit
                hit_tp = True
                break
            if hm_arr[k] >= active_eod_hm or (sig.max_hold_bars < 192 and (k - fb) >= sig.max_hold_bars):
                exb = k
                epx = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d * (epx - ae) * lots * spec.usd_per_unit
                break

            beq = bal + d * ((bhi if d == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            ak = float(atr[k]) if float(atr[k]) > 0 else 1.0
            if expanded and not has_ftp:
                if k > fb:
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
            elif em == "POOL":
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
        sl_pcts.append(rd / max(ae, 1e-9) * 100.0)
        if sig.tier >= 8:
            extra_n += 1
        busy_until = max(busy_until, exb)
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
        "N": len(net_p), "Ext_N": extra_n, "Adapt_N": adapt_triggers,
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": rgp / rgl if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "MaxDD%": max_dd, "AvgSL%": float(sum(sl_pcts) / len(sl_pcts)) if sl_pcts else 0.0,
        "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
    }


def eval_adapt(bundle: dict, spec: AssetSpec, sigs: List[V11Signal], name: str, group: str, base_row: dict, adapt_mode: str, adapt_fast_bars: int = 4, risk_pct: float = 0.01) -> dict:
    tr_end = int(bundle["tr_end"])
    n_tot = int(bundle["arrs"]["n"])
    tr = run_v11_adaptive_sim(bundle, sigs, spec, 0, tr_end, risk_pct=risk_pct, adapt_mode=adapt_mode, adapt_fast_bars=adapt_fast_bars)
    oos = run_v11_adaptive_sim(bundle, sigs, spec, tr_end + 1, n_tot - 1, risk_pct=risk_pct, adapt_mode=adapt_mode, adapt_fast_bars=adapt_fast_bars)
    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    rgp, rgl = tr["rgp"] + oos["rgp"], tr["rgl"] + oos["rgl"]
    n_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    avg_sl = ((tr["AvgSL%"] * tr["N"]) + (oos["AvgSL%"] * oos["N"])) / n_t if n_t else 0.0
    avg_h = ((tr["AvgHoldH"] * tr["N"]) + (oos["AvgHoldH"] * oos["N"])) / n_t if n_t else 0.0
    both_pos = (tr["Net$"] > 0 and oos["Net$"] > 0 and tr["Raw$"] > 0 and oos["Raw$"] > 0)
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    yr = {yy: tr["yr_raw"].get(yy, 0.0) + oos["yr_raw"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])
    d_net = all_net - base_row["ALL_Net$"]
    d_raw = all_raw - base_row["ALL_Raw$"]
    d_dd = max_dd - base_row["MaxDD%"]
    status = "ADOPT-CANDIDATE" if (both_pos and d_net > 100.0 and d_raw > 50.0 and d_dd <= 0.60) else ("PROP-SAFER" if (both_pos and d_dd <= -0.80 and d_net >= -300.0) else ("ADOPT-CANDIDATE" if (both_pos and d_net > 0 and d_raw > 0) else "REJECT"))
    return {
        "Group": group, "Variant": name, "N": n_t, "Win%": round(tot_w / n_t * 100.0 if n_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3), "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oos["Raw$"], 2),
        "ALL_Raw$": round(all_raw, 2), "RawPF": round(rgp / rgl if rgl > 0 else 0.0, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oos["Net$"], 2), "ALL_Net$": round(all_net, 2),
        "ECN_Tax$": round(all_raw - all_net, 2), "PF": round(gp / gl if gl > 0 else 0.0, 2),
        "MaxDD%": round(max_dd, 2), "AvgHoldH": round(avg_h, 2), "PosYrs": f"{pos_yrs}/6",
        "BothPos": both_pos, "dNet$": round(d_net, 2), "dDD%": round(d_dd, 2),
        "AdaptN": tr.get("Adapt_N", 0) + oos.get("Adapt_N", 0), "Status": status, "yn": yn, "yr": yr,
    }


def main() -> None:
    print("Loading XAUUSD M15 V11 bundle for Modules 3 & 4...")
    spec, b = load_v10_xau_bundle("M15")
    b = enrich_v11_features(b)

    base_sigs = build_v11_portfolio(b)
    base_row, _, _ = eval_v11(b, spec, base_sigs, "V10_LIVE_BASE", "BASE", None)
    print(f"Baseline verified: N={base_row['N']} Net=${base_row['ALL_Net$']:,.2f} DD={base_row['MaxDD%']}%")

    # ── MODULE 3A: Solo T5 / PDH-PDL Reversal Geometry & 2-Bar Stop-Hunt ─────
    t5_base = detect_t5_v11(b, two_bar_reclaim=False, entry_geom="FVG_EDGE", sl_mult=0.65)
    t5_base_row, _, _ = eval_v11(b, spec, t5_base, "T5_SOLO_BASE (1-Bar, FVG_EDGE, 0.65)", "M3_SOLO", None)

    tr_end = int(b["tr_end"])
    n_tot = int(b["arrs"]["n"])
    st_tr = run_v11_sim(b, t5_base, spec, 0, tr_end, record_trade_details=True)
    st_oos = run_v11_sim(b, t5_base, spec, tr_end + 1, n_tot - 1, record_trade_details=True)
    t5_logs = st_tr["trade_logs"] + st_oos["trade_logs"]
    t5_wmae = [x["mae_r"] for x in t5_logs if x["win_net"]]
    print(f"T5 Solo Base MAE Wins (N={len(t5_wmae)}/{len(t5_logs)}): mean={np.mean(t5_wmae):.3f}R p75={np.percentile(t5_wmae,75):.3f}R p90={np.percentile(t5_wmae,90):.3f}R")

    m3_solo_rows: List[dict] = [t5_base_row]
    m3_solo_cfgs = [
        ("T5_2BAR_FVG_EDGE_0.65", dict(two_bar_reclaim=True, entry_geom="FVG_EDGE", sl_mult=0.65)),
        ("T5_1BAR_FVG_50_1.00", dict(two_bar_reclaim=False, entry_geom="FVG_50", sl_mult=1.00)),
        ("T5_1BAR_FVG_50_0.65", dict(two_bar_reclaim=False, entry_geom="FVG_50", sl_mult=0.65)),
        ("T5_2BAR_FVG_50_0.65", dict(two_bar_reclaim=True, entry_geom="FVG_50", sl_mult=0.65)),
        ("T5_1BAR_OTE50_0.75", dict(two_bar_reclaim=False, entry_geom="OTE_50", sl_mult=0.75)),
        ("T5_1BAR_OTE50_0.65", dict(two_bar_reclaim=False, entry_geom="OTE_50", sl_mult=0.65)),
        ("T5_2BAR_OTE50_0.75", dict(two_bar_reclaim=True, entry_geom="OTE_50", sl_mult=0.75)),
        ("T5_2BAR_OTE50_0.65", dict(two_bar_reclaim=True, entry_geom="OTE_50", sl_mult=0.65)),
        ("T5_2BAR_LQ_PDHL_FVG_0.65", dict(two_bar_reclaim=True, entry_geom="FVG_EDGE", sl_mult=0.65, include_asia_lon_lq=True)),
        ("T5_2BAR_LQ_PDHL_OTE50_0.65", dict(two_bar_reclaim=True, entry_geom="OTE_50", sl_mult=0.65, include_asia_lon_lq=True)),
    ]
    for cname, ckw in m3_solo_cfgs:
        r, _, _ = eval_v11(b, spec, detect_t5_v11(b, **ckw), cname, "M3_SOLO", t5_base_row)
        m3_solo_rows.append(r)

    # ── MODULE 3B: Portfolio Impact (2-Bar Reclaim & T5 Replace vs Add) ──────
    m3_port_rows: List[dict] = [base_row]
    # 1. two_bar_t123 only
    p_2b_123 = build_v11_portfolio(b, two_bar_t123=True)
    m3_port_rows.append(eval_v11(b, spec, p_2b_123, "M3_PORT_2BAR_T123_ONLY", "M3_PORT", base_row)[0])

    # 2. Replace T5 vs Add onto T5 for key M3 variants
    for cname, ckw in m3_solo_cfgs:
        t5_v = detect_t5_v11(b, **ckw)
        p_rep = build_v11_portfolio(b, two_bar_t123=False, custom_t5=t5_v, replace_t5=True)
        m3_port_rows.append(eval_v11(b, spec, p_rep, f"M3_PORT_REP_{cname}", "M3_PORT", base_row)[0])
        if ckw.get("include_asia_lon_lq") or ckw.get("two_bar_reclaim"):
            p_add = build_v11_portfolio(b, two_bar_t123=False, custom_t5=t5_v, replace_t5=False)
            m3_port_rows.append(eval_v11(b, spec, p_add, f"M3_PORT_ADD_{cname}", "M3_PORT", base_row)[0])

    # 3. Combined 2BAR ALL (T123 + T5)
    t5_2b = detect_t5_v11(b, two_bar_reclaim=True, entry_geom="FVG_EDGE", sl_mult=0.65)
    p_2b_all = build_v11_portfolio(b, two_bar_t123=True, custom_t5=t5_2b, replace_t5=True)
    m3_port_rows.append(eval_v11(b, spec, p_2b_all, "M3_PORT_2BAR_T123_AND_T5", "M3_PORT", base_row)[0])

    # ── MODULE 4: Gold-Only Session + Adaptive Range Expansion ───────────────
    m4_rows: List[dict] = [base_row]
    p_gsess = build_v11_portfolio(b, sess_mode="XAU_SPEC", gold_sess_filter=True)
    m4_rows.append(eval_v11(b, spec, p_gsess, "M4_GOLD_SESS_ONLY (NoAdapt)", "M4_SESS", base_row)[0])

    for amode, afb, label in [
        ("ADAPT_A_L10_35", 3, "ADAPT_A_3b_L1.0_TP3.5R"),
        ("ADAPT_A_L10_35", 4, "ADAPT_A_4b_L1.0_TP3.5R"),
        ("ADAPT_A_L15_35", 4, "ADAPT_A_4b_L1.5_TP3.5R"),
        ("ADAPT_A_L15_40", 4, "ADAPT_A_4b_L1.5_TP4.0R"),
        ("ADAPT_A_L15_TRAIL", 4, "ADAPT_A_4b_L1.5_TRAIL_EOD1630"),
        ("ADAPT_A_L15_TRAIL", 3, "ADAPT_A_3b_L1.5_TRAIL_EOD1630"),
        ("ADAPT_B_35", 4, "ADAPT_B_KER35_VOL10_TP3.5R"),
        ("ADAPT_B_TRAIL", 4, "ADAPT_B_KER35_VOL10_TRAIL_EOD1630"),
    ]:
        m4_rows.append(eval_adapt(b, spec, base_sigs, f"STD_{label}", "M4_STD", base_row, amode, afb))
        m4_rows.append(eval_adapt(b, spec, p_gsess, f"GOLD_SESS_{label}", "M4_GSESS", base_row, amode, afb))

    # ── MODULE 5 COMBINED STACK CHECK ────────────────────────────────────────
    # Combine V11 best T6 candidates + best Mod 3 (if positive) + best Mod 4 (if positive)
    t6_rr15_m1b = detect_t6_v11(b, sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=1.5)
    t6_rr25_m1b = detect_t6_v11(b, sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=2.5)
    t6_l15_3r_m1b = detect_t6_v11(b, sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=3.0, lock_mode_override="LOCK_2R")

    best_m3_rep = max([r for r in m3_port_rows if r["Group"] == "M3_PORT" and r["BothPos"]], key=lambda x: x["ALL_Net$"], default=None)
    best_m4 = max([r for r in m4_rows if r["Group"] in ("M4_STD", "M4_GSESS") and r["BothPos"]], key=lambda x: x["ALL_Net$"], default=None)

    stack_rows: List[dict] = [base_row]
    p_t6_15 = build_v11_portfolio(b, custom_t6=t6_rr15_m1b)
    stack_rows.append(eval_v11(b, spec, p_t6_15, "V11_STACK_T6(4H_M1B_1.5R)", "STACK", base_row)[0])

    p_t6_25 = build_v11_portfolio(b, custom_t6=t6_rr25_m1b)
    stack_rows.append(eval_v11(b, spec, p_t6_25, "V11_STACK_T6(4H_M1B_2.5R)", "STACK", base_row)[0])

    p_t6_l3 = build_v11_portfolio(b, custom_t6=t6_l15_3r_m1b)
    stack_rows.append(eval_v11(b, spec, p_t6_l3, "V11_STACK_T6(4H_M1B_LOCK15_3R)", "STACK", base_row)[0])

    # Check best M3 + T6(4H_M1B_2.5R) & best M4 + T6(4H_M1B_2.5R)
    p_t6_25_2b123 = build_v11_portfolio(b, two_bar_t123=True, custom_t6=t6_rr25_m1b)
    stack_rows.append(eval_v11(b, spec, p_t6_25_2b123, "V11_STACK_T6(2.5R)+2BAR_T123", "STACK", base_row)[0])

    p_t6_25_t5_2b = build_v11_portfolio(b, custom_t5=t5_2b, replace_t5=True, custom_t6=t6_rr25_m1b)
    stack_rows.append(eval_v11(b, spec, p_t6_25_t5_2b, "V11_STACK_T6(2.5R)+T5_2BAR", "STACK", base_row)[0])

    p_t6_25_adapt_a = eval_adapt(b, spec, p_t6_25, "V11_STACK_T6(2.5R)+ADAPT_A_4b_L1.5_35", "STACK", base_row, "ADAPT_A_L15_35", 4)
    stack_rows.append(p_t6_25_adapt_a)

    p_t6_25_adapt_at = eval_adapt(b, spec, p_t6_25, "V11_STACK_T6(2.5R)+ADAPT_A_4b_L1.5_TRAIL", "STACK", base_row, "ADAPT_A_L15_TRAIL", 4)
    stack_rows.append(p_t6_25_adapt_at)

    p_t6_25_adapt_b = eval_adapt(b, spec, p_t6_25, "V11_STACK_T6(2.5R)+ADAPT_B_TRAIL", "STACK", base_row, "ADAPT_B_TRAIL", 4)
    stack_rows.append(p_t6_25_adapt_b)

    # Prop 0.5% risk check on Base vs Top Stack Winners
    prop_rows: List[dict] = []
    for pname, psigs, amode in [
        ("V10_LIVE_BASE (0.5% Prop)", base_sigs, "NONE"),
        ("V11_T6_4H_M1B_2.5R (0.5% Prop)", p_t6_25, "NONE"),
        ("V11_T6_4H_M1B_2.5R+ADAPT_A (0.5% Prop)", p_t6_25, "ADAPT_A_L15_35"),
        ("V11_T6_4H_M1B_2.5R+ADAPT_B (0.5% Prop)", p_t6_25, "ADAPT_B_TRAIL"),
    ]:
        pr = eval_adapt(b, spec, psigs, pname, "PROP05", base_row, amode, 4, risk_pct=0.005)
        prop_rows.append(pr)

    # Save full structured JSON for final master report writer
    payload = {
        "base": base_row,
        "t5_mae": {
            "n_total": len(t5_logs),
            "n_wins": len(t5_wmae),
            "mean_r": round(float(np.mean(t5_wmae)), 3) if t5_wmae else 0.0,
            "p75_r": round(float(np.percentile(t5_wmae, 75)), 3) if t5_wmae else 0.0,
            "p90_r": round(float(np.percentile(t5_wmae, 90)), 3) if t5_wmae else 0.0,
        },
        "m3_solo": m3_solo_rows,
        "m3_port": m3_port_rows,
        "m4_rows": m4_rows,
        "stack_rows": stack_rows,
        "prop_rows": prop_rows,
    }
    MASTER_DATA_JSON.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    print("\n--- M3 SOLO T5/REV ---")
    print(pd.DataFrame(m3_solo_rows)[["Variant", "N", "Win%", "AvgSL%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "dNet$", "Status"]].to_string(index=False))
    print("\n--- M3 PORTFOLIO ---")
    print(pd.DataFrame(m3_port_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "dNet$", "dDD%", "Status"]].to_string(index=False))
    print("\n--- M4 ADAPTIVE ---")
    print(pd.DataFrame(m4_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "BothPos", "dNet$", "dDD%", "AdaptN", "Status"]].to_string(index=False))
    print("\n--- V11 STACK CANDIDATES ---")
    print(pd.DataFrame(stack_rows)[["Variant", "N", "Win%", "TR_Net$", "OOS_Net$", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos", "dNet$", "dDD%", "Status"]].to_string(index=False))
    print("\n--- PROP 0.5% ---")
    print(pd.DataFrame(prop_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]].to_string(index=False))


if __name__ == "__main__":
    main()
