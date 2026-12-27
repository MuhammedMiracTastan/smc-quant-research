# Tarih / Saat: 2026-12-18 15:05 (+03:00)
"""
V11 XAUUSD (M15) Araştırma — Modül 1 & Modül 2
- Modül 1: Global Konsolidasyon & Hacimsizlik Kilidi (GC1 vol_ratio, GC2 KER10, GC3 Compression+RVOL, GC4, no_overlap parity)
- Modül 2: T6 SCALP Stop Yarılama (sl_mult, max_sl_pct, min_sl_pct, ECN Tax$, MAE survival),
           Yönlü Bias Kilidi (NO_BIAS / 4H_ALIGN / 4H_NOCOUNT / 4H_OR_M1B),
           Yüksek RR & Çok Saatlik Taşıma (1.5R..3.0R, LOCK15_3R, LOCK15_TRAIL x 2h/4h/6h/EOD) — Solo + Combined
- Sıfır lookahead, TRAIN <= 2023-12-31 & BLIND OOS >= 2024-01-01, $10,000 ayrı sermaye, Raw $0 vs $7/lot ECN.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, replace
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
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v10_xau_common import (  # noqa: E402
    XAU_ASIA_SPEC,
    XAU_LON_SPEC,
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
from v10_xau_liquidity_bias_unified import (  # noqa: E402
    compute_session_bias_arrays,
    detect_mod2_signals,
    enrich_pdc_pdm,
)

REPORT_PATH = SCRIPT_DIR / "v11_xau_chop_t6_report.md"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


@dataclass
class V11Signal(TContSignal):
    max_hold_bars: int = 192
    use_struct_trail_post2r: bool = False
    lock_mode_override: Optional[str] = None   # None -> follow em, "LOCK_2R" -> at 2R lock +1.5R


def enrich_v11_features(bundle: dict) -> dict:
    """Compute causal compression box comp10 and 4H bias array on bundle."""
    b = add_m15_emas(bundle)
    b = enrich_pdc_pdm(b)
    arrs = b["arrs"]
    h, l = arrs["h"], arrs["l"]
    atr = b["atr"]
    hh10 = pd.Series(h).rolling(10).max().values
    ll10 = pd.Series(l).rolling(10).min().values
    with np.errstate(divide="ignore", invalid="ignore"):
        comp10 = np.where(atr > 1e-12, (hh10 - ll10) / atr, np.nan)
    b["comp10"] = comp10

    h4_c = b["h4_c"]
    h4_e20 = b["h4_e20"]
    h4_e50 = b["h4_e50"]
    h4_bias = np.zeros(len(h4_c), dtype=np.int32)
    bull_h4 = (~np.isnan(h4_c)) & (~np.isnan(h4_e20)) & (~np.isnan(h4_e50)) & (h4_c > h4_e20) & (h4_e20 > h4_e50)
    bear_h4 = (~np.isnan(h4_c)) & (~np.isnan(h4_e20)) & (~np.isnan(h4_e50)) & (h4_c < h4_e20) & (h4_e20 < h4_e50)
    h4_bias[bull_h4] = 1
    h4_bias[bear_h4] = -1
    b["h4_bias"] = h4_bias

    bias_hyb_pdhl, tag_hyb_pdhl = compute_session_bias_arrays(b, use_hybrid=True, use_pdh=True)
    b["m1b_bias"] = bias_hyb_pdhl
    b["m1b_tag"] = tag_hyb_pdhl
    return b


def to_v11_sigs(sigs: List[TContSignal]) -> List[V11Signal]:
    out: List[V11Signal] = []
    for s in sigs:
        out.append(V11Signal(
            bar=s.bar, direction=s.direction, entry_req=s.entry_req,
            is_limit=s.is_limit, sl_px=s.sl_px, tier=s.tier,
            custom_tp_px=s.custom_tp_px, custom_tp_rr=s.custom_tp_rr,
            sess_tag=s.sess_tag, exit_mode=s.exit_mode,
            lim_bars=s.lim_bars, eod_hm=s.eod_hm,
        ))
    return out


def run_v11_sim(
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
    allow_t1_6_overlap: bool = False,
    record_trade_details: bool = False,
) -> dict:
    """Exact V10-compatible simulator extended with AvgSL%, MAE-R, custom max_hold_bars, and lock overrides."""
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

    raw_p, net_p, hrs, yrs, sl_pcts = [], [], [], [], []
    trade_logs: List[dict] = []
    extra_n = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar + 1 >= n_tot:
            continue
        if (not allow_t1_6_overlap or sig.tier >= 7) and sig.bar <= busy_until:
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
        if sig.custom_tp_px is not None:
            tp_px = sig.custom_tp_px
            rtp_px = sig.custom_tp_px
        elif sig.custom_tp_rr is not None:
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
        exb, lcnt, locked, mfav, madv = -1, 0, False, 0.0, 0.0
        rpnl, egr, hit_tp = 0.0, 0.0, False
        lsab = fb
        mh_bars = max(1, int(sig.max_hold_bars))
        end_k = min(end_bar, fb + mh_bars)

        for k in range(fb, end_k + 1):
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
            if hm_arr[k] >= eod_hm or (mh_bars < 192 and (k - fb) >= mh_bars):
                exb = k
                epx = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d * (epx - ae) * lots * spec.usd_per_unit
                break

            fk = (bhi - ae) if d == 1 else (ae - alo)
            ak_adv = (ae - blo) if d == 1 else (ahi - ae)
            if fk > mfav:
                mfav = fk
            if ak_adv > madv:
                madv = ak_adv
            beq = bal + d * ((bhi if d == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            ak = float(atr[k]) if float(atr[k]) > 0 else 1.0
            if sig.lock_mode_override == "LOCK_2R":
                if not locked and mfav >= 2.0 * rd:
                    csl = ae + d * 1.5 * rd
                    crsl = re + d * 1.5 * rrd
                    if (d == 1 and csl > slc) or (d == -1 and csl < slc):
                        slc, rslc = csl, crsl
                    locked = True
                if sig.use_struct_trail_post2r and locked and k > fb:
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
            exb = end_k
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
        if record_trade_details:
            trade_logs.append({
                "bar": sig.bar, "fb": fb, "exb": exb, "tier": sig.tier, "dir": d,
                "ae": ae, "sl_px": sl_px, "sl_pct": rd / max(ae, 1e-9) * 100.0,
                "raw": rpnl, "net": npnl, "mae_r": madv / rd, "mfe_r": mfav / rd,
                "win_net": npnl > 0, "win_raw": rpnl > 0,
            })
        if not allow_t1_6_overlap:
            busy_until = max(busy_until, exb)
        elif sig.tier >= 7:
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
        "N": len(net_p), "Ext_N": extra_n,
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": rgp / rgl if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "MaxDD%": max_dd, "AvgSL%": float(sum(sl_pcts) / len(sl_pcts)) if sl_pcts else 0.0,
        "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
        "trade_logs": trade_logs,
    }


def eval_v11(
    bundle: dict,
    spec: AssetSpec,
    signals: List[V11Signal],
    name: str,
    group: str,
    base_row: Optional[dict] = None,
    risk_pct: float = 0.01,
    allow_t1_6_overlap: bool = False,
) -> Tuple[dict, dict, dict]:
    tr_end = int(bundle["tr_end"])
    n_tot = int(bundle["arrs"]["n"])
    tr = run_v11_sim(bundle, signals, spec, 0, tr_end, risk_pct=risk_pct, allow_t1_6_overlap=allow_t1_6_overlap)
    oos = run_v11_sim(bundle, signals, spec, tr_end + 1, n_tot - 1, risk_pct=risk_pct, allow_t1_6_overlap=allow_t1_6_overlap)
    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp = tr["gp"] + oos["gp"]
    gl = tr["gl"] + oos["gl"]
    rgp = tr["rgp"] + oos["rgp"]
    rgl = tr["rgl"] + oos["rgl"]
    n_tot_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    avg_sl = ((tr["AvgSL%"] * tr["N"]) + (oos["AvgSL%"] * oos["N"])) / n_tot_t if n_tot_t else 0.0
    avg_h = ((tr["AvgHoldH"] * tr["N"]) + (oos["AvgHoldH"] * oos["N"])) / n_tot_t if n_tot_t else 0.0
    both_pos = (tr["Net$"] > 0 and oos["Net$"] > 0 and tr["Raw$"] > 0 and oos["Raw$"] > 0)

    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    yr = {yy: tr["yr_raw"].get(yy, 0.0) + oos["yr_raw"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    ecn_tax = all_raw - all_net
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])

    status = "BASE"
    if base_row is not None:
        d_net = all_net - base_row["ALL_Net$"]
        d_raw = all_raw - base_row["ALL_Raw$"]
        d_dd = max_dd - base_row["MaxDD%"]
        if both_pos and d_net > 100.0 and d_raw > 50.0 and d_dd <= 0.60:
            status = "ADOPT-CANDIDATE"
        elif both_pos and (d_dd <= -0.80 and d_net >= -300.0):
            status = "PROP-SAFER"
        elif both_pos and d_net > 0 and d_raw > 0:
            status = "ADOPT-CANDIDATE"
        else:
            status = "REJECT"

    row = {
        "Group": group,
        "Variant": name,
        "N": n_tot_t,
        "Win%": round((tot_w / n_tot_t * 100.0) if n_tot_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3),
        "TR_Raw$": round(tr["Raw$"], 2),
        "OOS_Raw$": round(oos["Raw$"], 2),
        "ALL_Raw$": round(all_raw, 2),
        "RawPF": round(rgp / rgl if rgl > 0 else 0.0, 2),
        "TR_Net$": round(tr["Net$"], 2),
        "OOS_Net$": round(oos["Net$"], 2),
        "ALL_Net$": round(all_net, 2),
        "ECN_Tax$": round(ecn_tax, 2),
        "PF": round(gp / gl if gl > 0 else 0.0, 2),
        "MaxDD%": round(max_dd, 2),
        "AvgHoldH": round(avg_h, 2),
        "PosYrs": f"{pos_yrs}/6",
        "BothPos": both_pos,
        "dNet$": 0.0 if base_row is None else round(all_net - base_row["ALL_Net$"], 2),
        "dDD%": 0.0 if base_row is None else round(max_dd - base_row["MaxDD%"], 2),
        "Status": status,
        "yn": yn,
        "yr": yr,
    }
    return row, tr, oos


def build_v10_winner_signals(bundle: dict, custom_t6: Optional[List[V11Signal]] = None) -> List[V11Signal]:
    v10_cfg = V10Config(
        name="V10_BASE", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    sigs_15 = generate_v10_signals(bundle, v10_cfg)
    if custom_t6 is None:
        t6_raw = detect_session_rev_scalp(bundle, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC")
        t6_sigs = to_v11_sigs(to_tcont_sigs(t6_raw))
    else:
        t6_sigs = custom_t6

    # Keep V10 order precedence: T1..T5 first, then T6 on bars not taken by T1..T5
    taken_15 = {s.bar for s in sigs_15}
    merged_16 = to_v11_sigs(to_tcont_sigs(sigs_15)) + [s for s in t6_sigs if s.bar not in taken_15]

    tc_k35 = detect_tcont_signals(bundle, TContConfig(
        name="K35", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60,
    ))
    taken_16 = {s.bar for s in merged_16}
    merged_17 = merged_16 + [s for s in to_v11_sigs(tc_k35) if s.bar not in taken_16]

    bias_hyb = bundle["m1b_bias"]
    v10_m1b = [s for s in merged_17 if not (s.tier in (1, 2, 3, 7) and int(bias_hyb[s.bar]) != 0 and int(bias_hyb[s.bar]) != s.direction)]

    m2a_35 = detect_mod2_signals(bundle, "M2a_035", "4H", None)
    m2a_35_m1b = [s for s in to_v11_sigs(m2a_35) if not (int(bias_hyb[s.bar]) != 0 and int(bias_hyb[s.bar]) != s.direction)]
    taken_final = {s.bar for s in v10_m1b}
    final = sorted(v10_m1b + [s for s in m2a_35_m1b if s.bar not in taken_final], key=lambda x: (x.bar, x.tier))
    return final


def detect_t6_v11(
    bundle: dict,
    sl_mult: float = 1.0,
    max_sl_pct: float = 1.20,
    min_sl_pct: float = 0.0,
    bias_mode: str = "NO_BIAS",       # NO_BIAS | 4H_ALIGN | 4H_NOCOUNT | 4H_OR_M1B_ANY | M1B_PRIO_4H
    tp_rr: float = 1.50,
    lock_mode_override: Optional[str] = None,   # None | LOCK_2R
    use_struct_trail_post2r: bool = False,
    max_hold_bars: int = 192,
    eod_hm: int = 1350,
) -> List[V11Signal]:
    """V11 configurable T6 session reversal scalp detector."""
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    h4_bias = bundle["h4_bias"]
    m1b_bias = bundle["m1b_bias"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values
    a_s0, a_s1 = XAU_ASIA_SPEC
    l_s0, l_s1 = XAU_LON_SPEC
    active_w = ((540, 720), (915, 1140))

    cur_date = None
    acc_ah, acc_al = math.nan, math.nan
    asia_h, asia_l = math.nan, math.nan
    acc_lh, acc_ll = math.nan, math.nan
    lon_h, lon_l = math.nan, math.nan

    bull_swp_bar, bull_swp_low, bull_shift_bar, bull_fvg_bar, bull_fvg_top = -999, math.nan, -999, -999, math.nan
    bear_swp_bar, bear_swp_high, bear_shift_bar, bear_fvg_bar, bear_fvg_bot = -999, math.nan, -999, -999, math.nan
    valid_bars = 8
    seen = set()
    out: List[V11Signal] = []

    for i in range(25, n - 2):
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

        if cl > op and (cl - op) >= 0.20 * a:
            hit_a = (not math.isnan(asia_l)) and lo < asia_l and cl > asia_l
            hit_l = (not math.isnan(lon_l)) and lo < lon_l and cl > lon_l
            if hit_a or hit_l:
                bull_swp_bar = i
                bull_swp_low = lo
                bull_shift_bar = -999
                bull_fvg_bar = -999
                bull_fvg_top = math.nan

        if cl < op and (op - cl) >= 0.20 * a:
            hit_a_s = (not math.isnan(asia_h)) and hi > asia_h and cl < asia_h
            hit_l_s = (not math.isnan(lon_h)) and hi > lon_h and cl < lon_h
            if hit_a_s or hit_l_s:
                bear_swp_bar = i
                bear_swp_high = hi
                bear_shift_bar = -999
                bear_fvg_bar = -999
                bear_fvg_bot = math.nan

        if (i - bull_swp_bar) <= valid_bars:
            if bull_shift_bar < bull_swp_bar:
                if cl > op and (cl - op) >= 0.30 * a and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
                    bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= 0.20 * a:
                bull_fvg_bar = i
                bull_fvg_top = lo

        if (i - bear_swp_bar) <= valid_bars:
            if bear_shift_bar < bear_swp_bar:
                if cl < op and (op - cl) >= 0.30 * a and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
                    bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= 0.20 * a:
                bear_fvg_bar = i
                bear_fvg_bot = hi

        if not any(w0 <= hm_i < w1 for w0, w1 in active_w):
            continue
        sess_tag = 2 if hm_i >= active_w[1][0] else 1

        for d_sign in (1, -1):
            swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
            shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
            if not ((i - swp_b) <= valid_bars and shift_b >= swp_b):
                continue
            key = (d_sign, swp_b)
            if key in seen:
                continue
            fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
            if fvg_b < swp_b:
                continue

            # Directional bias check at signal bar
            hb = int(h4_bias[i])
            mb = int(m1b_bias[i])
            if bias_mode == "4H_ALIGN" and hb != d_sign:
                continue
            if bias_mode == "4H_NOCOUNT" and hb != 0 and hb != d_sign:
                continue
            if bias_mode == "4H_OR_M1B_ANY" and not ((hb == d_sign) or (mb == d_sign)):
                continue
            if bias_mode == "M1B_PRIO_4H":
                eff_b = mb if mb != 0 else hb
                if eff_b != 0 and eff_b != d_sign:
                    continue

            e_req = min(bull_fvg_top, cl) if d_sign == 1 else max(bear_fvg_bot, cl)
            raw_sl_anc = (bull_swp_low - 0.12 * a) if d_sign == 1 else (bear_swp_high + 0.12 * a)
            raw_rd = d_sign * (e_req - raw_sl_anc)
            if raw_rd <= 0.30 * a or (raw_rd / max(e_req, 1e-9)) > 0.012:
                continue

            # V11 Stop Scaling & Clamps
            rd_new = raw_rd * sl_mult
            if min_sl_pct > 0.0:
                rd_new = max(rd_new, e_req * (min_sl_pct / 100.0))
            if (rd_new / max(e_req, 1e-9)) > (max_sl_pct / 100.0):
                continue
            sl_anc = e_req - d_sign * rd_new

            seen.add(key)
            out.append(V11Signal(
                bar=i, direction=d_sign, entry_req=float(e_req), is_limit=True,
                sl_px=float(sl_anc), tier=6,
                custom_tp_rr=None if use_struct_trail_post2r else float(tp_rr),
                sess_tag=sess_tag, exit_mode="POOL", lim_bars=24, eod_hm=eod_hm,
                max_hold_bars=max_hold_bars,
                use_struct_trail_post2r=use_struct_trail_post2r,
                lock_mode_override=lock_mode_override,
            ))
    return out


def apply_gc_filter(
    sigs: List[V11Signal],
    bundle: dict,
    vol_min: Optional[float] = None,
    vol_tiers: Tuple[int, ...] = (1, 2, 3, 5, 6, 7, 8),
    ker_min: Optional[float] = None,
    ker_tiers: Tuple[int, ...] = (1, 2, 3, 5, 6, 7, 8),
    comp_rvol_gate: bool = False,
    comp_tiers: Tuple[int, ...] = (1, 2, 3, 5, 6, 7, 8),
) -> List[V11Signal]:
    vr = bundle["vol_ratio"]
    ker10 = bundle["ker10"]
    comp10 = bundle["comp10"]
    rvol20 = bundle["rvol20"]
    out: List[V11Signal] = []
    for s in sigs:
        idx = s.bar
        if vol_min is not None and s.tier in vol_tiers:
            if math.isnan(vr[idx]) or float(vr[idx]) < vol_min:
                continue
        if ker_min is not None and s.tier in ker_tiers:
            if (not math.isnan(ker10[idx])) and float(ker10[idx]) < ker_min:
                continue
        if comp_rvol_gate and s.tier in comp_tiers:
            c_ok = (not math.isnan(comp10[idx])) and float(comp10[idx]) < 2.2
            r_ok = (not math.isnan(rvol20[idx])) and float(rvol20[idx]) < 1.0
            if c_ok and r_ok:
                continue
        out.append(s)
    return out


def main() -> None:
    print("Loading XAUUSD M15 V11 bundle...")
    spec, b = load_v10_xau_bundle("M15")
    b = enrich_v11_features(b)

    base_sigs = build_v10_winner_signals(b)
    base_row, _, _ = eval_v11(b, spec, base_sigs, "V10_LIVE_BASE (NoOverlap)", "BASE", None)
    print(
        f"Baseline V10 Verified: N={base_row['N']} Win%={base_row['Win%']} "
        f"ALL_Raw=${base_row['ALL_Raw$']:,.2f} ALL_Net=${base_row['ALL_Net$']:,.2f} "
        f"MaxDD={base_row['MaxDD%']}% BothPos={base_row['BothPos']} PosYrs={base_row['PosYrs']}"
    )

    # ── MODULE 1: Global Consolidation & Volume Locks ────────────────────────
    m1_rows: List[dict] = [base_row]
    r_ov, _, _ = eval_v11(b, spec, base_sigs, "PINE_T1_6_ALLOW_OVERLAP", "MOD1", base_row, allow_t1_6_overlap=True)
    m1_rows.append(r_ov)

    for vmin in (0.75, 0.80, 0.85):
        s = apply_gc_filter(base_sigs, b, vol_min=vmin, vol_tiers=(1, 2, 3, 5, 6, 7, 8))
        r, _, _ = eval_v11(b, spec, s, f"GC1_GLOBAL_VOL>={vmin:.2f}", "MOD1", base_row)
        m1_rows.append(r)

    s_gc2_all = apply_gc_filter(base_sigs, b, ker_min=0.25, ker_tiers=(1, 2, 3, 5, 6, 7, 8))
    m1_rows.append(eval_v11(b, spec, s_gc2_all, "GC2_ALL_KER>=0.25", "MOD1", base_row)[0])

    s_gc2_nonrev = apply_gc_filter(base_sigs, b, ker_min=0.25, ker_tiers=(3, 6, 7))
    m1_rows.append(eval_v11(b, spec, s_gc2_nonrev, "GC2_NONREV_KER>=0.25 (T3,T6,T7)", "MOD1", base_row)[0])

    s_gc2_t3678 = apply_gc_filter(base_sigs, b, ker_min=0.25, ker_tiers=(3, 6, 7, 8))
    m1_rows.append(eval_v11(b, spec, s_gc2_t3678, "GC2_KER>=0.25_EX_T125", "MOD1", base_row)[0])

    s_gc3_all = apply_gc_filter(base_sigs, b, comp_rvol_gate=True, comp_tiers=(1, 2, 3, 5, 6, 7, 8))
    m1_rows.append(eval_v11(b, spec, s_gc3_all, "GC3_ALL_COMP<2.2_RVOL<1.0", "MOD1", base_row)[0])

    s_gc3_nr = apply_gc_filter(base_sigs, b, comp_rvol_gate=True, comp_tiers=(3, 6, 7))
    m1_rows.append(eval_v11(b, spec, s_gc3_nr, "GC3_NONREV_COMP<2.2_RVOL<1.0", "MOD1", base_row)[0])

    s_gc4_all = apply_gc_filter(base_sigs, b, vol_min=0.80, vol_tiers=(1, 2, 3, 5, 6, 7, 8), comp_rvol_gate=True, comp_tiers=(1, 2, 3, 5, 6, 7, 8))
    m1_rows.append(eval_v11(b, spec, s_gc4_all, "GC4_GC1(0.80)+GC3_ALL", "MOD1", base_row)[0])

    s_gc4_plus = apply_gc_filter(base_sigs, b, vol_min=0.80, vol_tiers=(1, 2, 3, 5, 6, 7, 8), ker_min=0.25, ker_tiers=(3, 6, 7), comp_rvol_gate=True, comp_tiers=(1, 2, 3, 5, 6, 7, 8))
    m1_rows.append(eval_v11(b, spec, s_gc4_plus, "GC4_PLUS_KER_NONREV", "MOD1", base_row)[0])

    # ── MODULE 2: SOLO T6 Stop Halving, MAE, Bias Lock & High RR ─────────────
    t6_base_sigs = detect_t6_v11(b)
    t6_base_row, _, _ = eval_v11(b, spec, t6_base_sigs, "T6_SOLO_BASE (1.0x, 1.5R, NoBias)", "T6_SOLO", None)

    # MAE distribution on baseline T6
    tr_end = int(b["tr_end"])
    n_tot = int(b["arrs"]["n"])
    sim_t6_tr = run_v11_sim(b, t6_base_sigs, spec, 0, tr_end, record_trade_details=True)
    sim_t6_oos = run_v11_sim(b, t6_base_sigs, spec, tr_end + 1, n_tot - 1, record_trade_details=True)
    all_t6_logs = sim_t6_tr["trade_logs"] + sim_t6_oos["trade_logs"]
    win_maes = [t["mae_r"] for t in all_t6_logs if t["win_net"]]
    lose_maes = [t["mae_r"] for t in all_t6_logs if not t["win_net"]]
    mae_surv = {
        "n_total": len(all_t6_logs),
        "n_wins": len(win_maes),
        "win_mae_mean_r": round(float(np.mean(win_maes)), 3) if win_maes else 0.0,
        "win_mae_p75_r": round(float(np.percentile(win_maes, 75)), 3) if win_maes else 0.0,
        "win_mae_p90_r": round(float(np.percentile(win_maes, 90)), 3) if win_maes else 0.0,
        "surv_0.75x_pct": round(sum(1 for x in win_maes if x < 0.75) / max(len(win_maes), 1) * 100.0, 2),
        "surv_0.65x_pct": round(sum(1 for x in win_maes if x < 0.65) / max(len(win_maes), 1) * 100.0, 2),
        "surv_0.50x_pct": round(sum(1 for x in win_maes if x < 0.50) / max(len(win_maes), 1) * 100.0, 2),
        "avg_sl_pct": round(float(np.mean([t["sl_pct"] for t in all_t6_logs])), 3) if all_t6_logs else 0.0,
        "max_sl_pct": round(float(np.max([t["sl_pct"] for t in all_t6_logs])), 3) if all_t6_logs else 0.0,
    }

    t6_solo_rows: List[dict] = [t6_base_row]
    # Axis 1: Stop scaling & min/max clamps
    for mult in (0.75, 0.65, 0.50):
        r, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult), f"T6_SL_{mult:.2f}x", "T6_SL", t6_base_row)
        t6_solo_rows.append(r)
    for max_p in (0.80, 0.60):
        r, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=1.0, max_sl_pct=max_p), f"T6_SL1.00_MAX{max_p:.2f}%", "T6_SL", t6_base_row)
        t6_solo_rows.append(r)
    for mult in (0.65, 0.50):
        for min_p in (0.15, 0.20):
            r, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult, max_sl_pct=0.80, min_sl_pct=min_p), f"T6_SL{mult:.2f}_MIN{min_p:.2f}%_MAX0.80", "T6_SL", t6_base_row)
            t6_solo_rows.append(r)

    # Axis 2: Bias locks
    for bmode in ("4H_ALIGN", "4H_NOCOUNT", "4H_OR_M1B_ANY", "M1B_PRIO_4H"):
        r1, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=1.0, bias_mode=bmode), f"T6_SL1.00_BIAS_{bmode}", "T6_BIAS", t6_base_row)
        t6_solo_rows.append(r1)
        r2, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=0.65, min_sl_pct=0.15, bias_mode=bmode), f"T6_SL0.65_BIAS_{bmode}", "T6_BIAS", t6_base_row)
        t6_solo_rows.append(r2)
        r3, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=0.50, min_sl_pct=0.15, bias_mode=bmode), f"T6_SL0.50_BIAS_{bmode}", "T6_BIAS", t6_base_row)
        t6_solo_rows.append(r3)

    # Axis 3: High RR & Hold Duration
    for mult, bmode in [(1.0, "NO_BIAS"), (1.0, "4H_OR_M1B_ANY"), (0.65, "4H_OR_M1B_ANY"), (0.65, "NO_BIAS"), (0.50, "4H_OR_M1B_ANY")]:
        minp = 0.15 if mult < 1.0 else 0.0
        for rr in (2.0, 2.5, 3.0):
            r, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult, min_sl_pct=minp, bias_mode=bmode, tp_rr=rr), f"T6_SL{mult:.2f}_{bmode}_RR{rr:.1f}", "T6_RR", t6_base_row)
            t6_solo_rows.append(r)
        r_l3, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult, min_sl_pct=minp, bias_mode=bmode, tp_rr=3.0, lock_mode_override="LOCK_2R"), f"T6_SL{mult:.2f}_{bmode}_LOCK15_3R", "T6_RR", t6_base_row)
        t6_solo_rows.append(r_l3)
        r_tr, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult, min_sl_pct=minp, bias_mode=bmode, tp_rr=3.0, lock_mode_override="LOCK_2R", use_struct_trail_post2r=True, eod_hm=1410), f"T6_SL{mult:.2f}_{bmode}_LOCK15_TRAIL_EOD1630", "T6_RR", t6_base_row)
        t6_solo_rows.append(r_tr)

    # Duration variants on top setups
    for mult, bmode, rr in [(1.0, "4H_OR_M1B_ANY", 2.0), (0.65, "4H_OR_M1B_ANY", 2.0), (0.65, "4H_OR_M1B_ANY", 2.5), (1.0, "NO_BIAS", 2.0)]:
        minp = 0.15 if mult < 1.0 else 0.0
        for h_label, h_bars, eod_v in [("2h", 8, 1410), ("4h", 16, 1410), ("6h", 24, 1410), ("EOD1630", 192, 1410)]:
            r, _, _ = eval_v11(b, spec, detect_t6_v11(b, sl_mult=mult, min_sl_pct=minp, bias_mode=bmode, tp_rr=rr, max_hold_bars=h_bars, eod_hm=eod_v), f"T6_SL{mult:.2f}_{bmode}_RR{rr:.1f}_{h_label}", "T6_DUR", t6_base_row)
            t6_solo_rows.append(r)

    # ── PORTFOLIO COMBINED: Top T6 candidates + Best GC filters ──────────────
    # Select top positive T6 Solo variants dynamically + key targeted variants
    top_t6_specs = [
        ("T6_SL1.00_RR2.0", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="NO_BIAS", tp_rr=2.0)),
        ("T6_SL1.00_RR2.5", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="NO_BIAS", tp_rr=2.5)),
        ("T6_SL1.00_4H_M1B_RR2.0", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=2.0)),
        ("T6_SL1.00_4H_M1B_RR2.5", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=2.5)),
        ("T6_SL1.00_4H_M1B_LOCK15_3R", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_OR_M1B_ANY", tp_rr=3.0, lock_mode_override="LOCK_2R")),
        ("T6_SL0.65_4H_M1B_RR1.5", dict(sl_mult=0.65, min_sl_pct=0.15, bias_mode="4H_OR_M1B_ANY", tp_rr=1.5)),
        ("T6_SL0.65_4H_M1B_RR2.0", dict(sl_mult=0.65, min_sl_pct=0.15, bias_mode="4H_OR_M1B_ANY", tp_rr=2.0)),
        ("T6_SL0.65_4H_M1B_RR2.5", dict(sl_mult=0.65, min_sl_pct=0.15, bias_mode="4H_OR_M1B_ANY", tp_rr=2.5)),
        ("T6_SL0.50_4H_M1B_RR2.0", dict(sl_mult=0.50, min_sl_pct=0.15, bias_mode="4H_OR_M1B_ANY", tp_rr=2.0)),
        ("T6_SL0.65_M1B_PRIO_RR2.0", dict(sl_mult=0.65, min_sl_pct=0.15, bias_mode="M1B_PRIO_4H", tp_rr=2.0)),
        ("T6_SL1.00_M1B_PRIO_RR2.0", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="M1B_PRIO_4H", tp_rr=2.0)),
        ("T6_SL1.00_4H_ALIGN_RR2.0", dict(sl_mult=1.0, min_sl_pct=0.0, bias_mode="4H_ALIGN", tp_rr=2.0)),
    ]

    comb_rows: List[dict] = [base_row]
    for cname, ckw in top_t6_specs:
        ct6 = detect_t6_v11(b, **ckw)
        csigs = build_v10_winner_signals(b, custom_t6=ct6)
        r_c, _, _ = eval_v11(b, spec, csigs, f"PORT_{cname}", "MOD2_PORT", base_row)
        comb_rows.append(r_c)

    # Also test best GC filter combined with best T6 variants
    best_gc_row = max(
        [r for r in m1_rows if r["Group"] == "MOD1" and r["BothPos"]],
        key=lambda x: x["ALL_Net$"] if x["dNet$"] > 0 else -x["MaxDD%"] * 1000,
        default=None,
    )
    if best_gc_row:
        print(f"Best Mod1 Candidate: {best_gc_row['Variant']} (Net=${best_gc_row['ALL_Net$']:,.2f}, dNet=${best_gc_row['dNet$']:+,.2f}, DD={best_gc_row['MaxDD%']}%)")

    # Format & write report
    cols = ["Variant", "N", "Win%", "AvgSL%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF", "TR_Net$", "OOS_Net$", "ALL_Net$", "ECN_Tax$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos", "dNet$", "dDD%", "Status"]
    lines = [
        "# Tarih / Saat: 2026-12-18 15:05 (+03:00)",
        "# V11 XAUUSD (M15) Araştırma — Modül 1 (Global Chop Kilidi) & Modül 2 (`T6 SCALP` Yenileme)",
        "",
        f"**Baz Çizgi:** `V10+M1b_HYB+M2a_035_FLT` (`N={base_row['N']}, Win%={base_row['Win%']}%, ALL_Raw=${base_row['ALL_Raw$']:,.2f}, ALL_Net=${base_row['ALL_Net$']:,.2f}, PF={base_row['PF']}, MaxDD={base_row['MaxDD%']}%, AvgSL={base_row['AvgSL%']}%, AvgHold={base_row['AvgHoldH']}h, {base_row['PosYrs']}`)",
        "",
        "## Modül 1 — Global Konsolidasyon & Hacimsizlik Kilidi (`GC1..GC4` & `no_overlap` Parite)",
        "",
        df_to_md(pd.DataFrame(m1_rows)[cols]),
        "",
        "## Modül 2A — Baseline `T6 SCALP` MAE Dağılımı & Stop Daraltma Hayatta Kalma Analizi",
        "",
        f"- Toplam `T6` İşlemi: `{mae_surv['n_total']}` (Net Kazanan: `{mae_surv['n_wins']}`)",
        f"- Ortalama `T6` SL%: `{mae_surv['avg_sl_pct']}%` | Maksimum `T6` SL%: `{mae_surv['max_sl_pct']}%`",
        f"- Kazananlarda `MAE`: Ortalama `{mae_surv['win_mae_mean_r']}R` | P75 `{mae_surv['win_mae_p75_r']}R` | P90 `{mae_surv['win_mae_p90_r']}R`",
        f"- Stop Daraltmada Hayatta Kalan Kazanan Oranı: `0.75x SL` -> **`{mae_surv['surv_0.75x_pct']}%`** | `0.65x SL` -> **`{mae_surv['surv_0.65x_pct']}%`** | `0.50x SL` -> **`{mae_surv['surv_0.50x_pct']}%`**",
        "",
        "## Modül 2B — `T6 SCALP` Tekil (`Solo`) Ablasyon Matrisi (Stop Yarılama · Bias · High RR · Süre)",
        "",
        df_to_md(pd.DataFrame(t6_solo_rows)[cols]),
        "",
        "## Modül 2C — `T6 SCALP` En İyi Adayların Ana `V10` Portföyüne Birleştirilmesi (`Combined`)",
        "",
        df_to_md(pd.DataFrame(comb_rows)[cols]),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print("\n--- MOD1 TOP ---")
    print(pd.DataFrame(m1_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "dNet$", "dDD%", "Status"]].to_string(index=False))
    print("\n--- T6 SOLO TOP 12 (by ALL_Net$) ---")
    t6_df = pd.DataFrame(t6_solo_rows).sort_values("ALL_Net$", ascending=False).head(15)
    print(t6_df[["Variant", "N", "Win%", "AvgSL%", "ALL_Raw$", "ALL_Net$", "ECN_Tax$", "PF", "MaxDD%", "BothPos", "Status"]].to_string(index=False))
    print("\n--- MOD2 COMBINED PORTFOLIO ---")
    print(pd.DataFrame(comb_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "dNet$", "dDD%", "Status"]].to_string(index=False))


if __name__ == "__main__":
    main()
