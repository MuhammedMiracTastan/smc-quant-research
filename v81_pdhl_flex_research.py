# Tarih / Saat: 2026-12-10 16:33 (+03:00)
"""
V8.1 PDH / PDL Flex Improvement Ablation Backtest (XAUUSD M15 & USTEC M15)
Zero lookahead, zero paid APIs, $7/lot ECN + historical spread + broker slippage.

Tests 3 specific PDH/PDL improvements for SMC_ICT_NQ_XAU_V4_Flex.pine:
  F1 (Prem/Disc)   : PDH-PDL 50% filter (LONG <= pd_mid, SHORT >= pd_mid)
  F2 (MB PDH/PDL)  : 2-3 bar PDH/PDL reclaim sweep (catches multi-bar fakeouts)
  F3 (Smart T3)    : When T3 fires without FVG, Limit at PDH/PDL (if PDHL sweep) or 50% OTE
                     instead of Market Close at the end of an impulse bar.
"""

from __future__ import annotations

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

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v81_pdhl_flex_report.md"


@dataclass
class FlexEvent:
    bar: int
    direction: int
    swp_bar: int
    rel_4h: str
    in_sess: bool
    has_fvg: bool
    ind_dist_r: float
    bars_since_mss: int
    entry_edge: Optional[float]
    entry_close: float
    sl_px: float
    swp_anchor: float
    raw_sl: float
    atr: float
    pdh: float
    pdl: float
    pd_mid: float
    day_hi: float
    day_lo: float
    is_pdhl_swp: bool


def detect_flex_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    ny_only: bool,
    multibar_pdhl: bool,
    valid_bars: int = 12,
    mss_len: int = 6,
    max_sl_pct: float = 0.015,
) -> List[FlexEvent]:
    """Causal zero-lookahead detector mirroring v73/V4 Flex with optional 2-3 bar PDH/PDL reclaim."""
    n = len(df)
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

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    dates = dt_idx.date

    cur_date = None
    day_hi, day_lo = np.nan, np.nan
    acc_ah, acc_al = np.nan, np.nan
    asia_h, asia_l = np.nan, np.nan
    acc_lh, acc_ll = np.nan, np.nan
    lon_h, lon_l = np.nan, np.nan

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = np.nan, np.nan
    bull_fvg_top, bear_fvg_bot = np.nan, np.nan
    is_bull_pdhl, is_bear_pdhl = False, False

    events: List[FlexEvent] = []

    for i in range(max(20, valid_bars + 2), n - 2):
        d = dates[i]
        hm = int(hm_arr[i])
        if d != cur_date:
            cur_date = d
            day_hi, day_lo = h[i], l[i]
            acc_ah, acc_al = np.nan, np.nan
            asia_h, asia_l = np.nan, np.nan
            acc_lh, acc_ll = np.nan, np.nan
            lon_h, lon_l = np.nan, np.nan
        else:
            day_hi = max(day_hi, h[i])
            day_lo = min(day_lo, l[i])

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

        if wd[i] >= 5:
            continue

        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue

        lo_lvs = [lv for lv in (asia_l, lon_l, pdl[i]) if not np.isnan(lv)]
        hi_lvs = [lv for lv in (asia_h, lon_h, pdh[i]) if not np.isnan(lv)]

        # 1-bar standard LQ Sweep
        swp_b1 = c[i] > o[i] and (c[i] - o[i]) >= a * 0.25 and any(l[i] < lv and c[i] > lv for lv in lo_lvs)
        swp_s1 = c[i] < o[i] and (o[i] - c[i]) >= a * 0.25 and any(h[i] > lv and c[i] < lv for lv in hi_lvs)

        if swp_b1:
            bull_swp_bar = i
            bull_swp_low = l[i]
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = np.nan
            is_bull_pdhl = bool(not np.isnan(pdl[i]) and l[i] < pdl[i] and c[i] > pdl[i])
        elif multibar_pdhl and not np.isnan(pdl[i]) and c[i] > o[i] and (c[i] - o[i]) >= a * 0.25:
            # 2-3 bar PDL reclaim: penetrated PDL in [i-2..i-1], held <= PDL at i-1 close, now reclaims > PDL
            if c[i] > pdl[i] and c[i - 1] <= pdl[i] and min(l[i - 2], l[i - 1]) < pdl[i] and (i - bull_swp_bar) > 3:
                bull_swp_bar = i
                bull_swp_low = float(np.min(l[i - 2 : i + 1]))
                bull_shift_bar = -999
                bull_fvg_bar = -999
                bull_fvg_top = np.nan
                is_bull_pdhl = True

        if swp_s1:
            bear_swp_bar = i
            bear_swp_high = h[i]
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = np.nan
            is_bear_pdhl = bool(not np.isnan(pdh[i]) and h[i] > pdh[i] and c[i] < pdh[i])
        elif multibar_pdhl and not np.isnan(pdh[i]) and c[i] < o[i] and (o[i] - c[i]) >= a * 0.25:
            # 2-3 bar PDH reclaim: penetrated PDH in [i-2..i-1], held >= PDH at i-1 close, now reclaims < PDH
            if c[i] < pdh[i] and c[i - 1] >= pdh[i] and max(h[i - 2], h[i - 1]) > pdh[i] and (i - bear_swp_bar) > 3:
                bear_swp_bar = i
                bear_swp_high = float(np.max(h[i - 2 : i + 1]))
                bear_shift_bar = -999
                bear_fvg_bar = -999
                bear_fvg_bot = np.nan
                is_bear_pdhl = True

        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar < bull_swp_bar:
            if c[i] > o[i] and (c[i] - o[i]) >= a * 0.35 and c[i] > mss_hi[i]:
                bull_shift_bar = i

        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar < bear_swp_bar:
            if c[i] < o[i] and (o[i] - c[i]) >= a * 0.35 and c[i] < mss_lo[i]:
                bear_shift_bar = i

        if (i - bull_swp_bar) <= valid_bars and c[i] > o[i] and (l[i] - h[i - 2]) >= a * 0.30:
            bull_fvg_bar = i
            bull_fvg_top = l[i]
        if (i - bear_swp_bar) <= valid_bars and c[i] < o[i] and (l[i - 2] - h[i]) >= a * 0.30:
            bear_fvg_bar = i
            bear_fvg_bot = h[i]

        if ny_only:
            in_sess = (prof.ny_win[0] <= hm < prof.ny_win[1])
        else:
            in_sess = (prof.ny_win[0] <= hm < prof.ny_win[1]) or (prof.lon_win[0] <= hm < prof.lon_win[1])

        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        pdl_unt = day_lo > pdl[i]
        pdh_unt = day_hi < pdh[i]
        pd_mid = 0.5 * (pdh[i] + pdl[i]) if (not np.isnan(pdh[i]) and not np.isnan(pdl[i])) else np.nan

        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar >= bull_swp_bar:
            has_fvg = bull_fvg_bar >= bull_swp_bar and not np.isnan(bull_fvg_top)
            e_edge = min(bull_fvg_top, c[i]) if has_fvg else None
            e_ref = e_edge if e_edge is not None else c[i]
            swp_anc = min(bull_swp_low, swp_lo_win[i]) if not np.isnan(bull_swp_low) else swp_lo_win[i]
            raw_sl = swp_anc - 0.15 * a
            risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref - risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdl_unt and not np.isnan(pdl[i]) and pdl[i] < sl_px)
                mag_r = float((sl_px - pdl[i]) / risk_d) if unt else float("inf")
                events.append(FlexEvent(
                    bar=i, direction=1, swp_bar=bull_swp_bar, rel_4h=_relation(1, h4_b),
                    in_sess=in_sess, has_fvg=has_fvg, ind_dist_r=mag_r,
                    bars_since_mss=i - bull_shift_bar, entry_edge=e_edge,
                    entry_close=float(c[i]), sl_px=float(sl_px),
                    swp_anchor=float(swp_anc), raw_sl=float(raw_sl), atr=float(a),
                    pdh=float(pdh[i]), pdl=float(pdl[i]), pd_mid=float(pd_mid),
                    day_hi=float(day_hi), day_lo=float(day_lo), is_pdhl_swp=is_bull_pdhl,
                ))

        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar >= bear_swp_bar:
            has_fvg = bear_fvg_bar >= bear_swp_bar and not np.isnan(bear_fvg_bot)
            e_edge = max(bear_fvg_bot, c[i]) if has_fvg else None
            e_ref = e_edge if e_edge is not None else c[i]
            swp_anc = max(bear_swp_high, swp_hi_win[i]) if not np.isnan(bear_swp_high) else swp_hi_win[i]
            raw_sl = swp_anc + 0.15 * a
            risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref + risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdh_unt and not np.isnan(pdh[i]) and pdh[i] > sl_px)
                mag_r = float((pdh[i] - sl_px) / risk_d) if unt else float("inf")
                events.append(FlexEvent(
                    bar=i, direction=-1, swp_bar=bear_swp_bar, rel_4h=_relation(-1, h4_b),
                    in_sess=in_sess, has_fvg=has_fvg, ind_dist_r=mag_r,
                    bars_since_mss=i - bear_shift_bar, entry_edge=e_edge,
                    entry_close=float(c[i]), sl_px=float(sl_px),
                    swp_anchor=float(swp_anc), raw_sl=float(raw_sl), atr=float(a),
                    pdh=float(pdh[i]), pdl=float(pdl[i]), pd_mid=float(pd_mid),
                    day_hi=float(day_hi), day_lo=float(day_lo), is_pdhl_swp=is_bear_pdhl,
                ))

    return events


def build_flex_signals(
    events: List[FlexEvent],
    tier_mode: str,        # T2_STD | T3_FLEX | T3_ONLY
    use_prem_disc: bool,
    smart_t3_mode: str,    # CLOSE | PDHL_OR_OTE50 | OTE50
    fvg_wait_bars: int = 2,
    max_sl_pct: float = 0.015,
) -> Tuple[List[SimSignal], float]:
    out: List[SimSignal] = []
    seen = set()
    sl_pcts: List[float] = []

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen:
            continue
        if ev.rel_4h != "ALIGNED" or not ev.in_sess:
            continue

        req: Optional[float] = None
        is_limit = False
        sl_px = ev.sl_px

        if tier_mode == "T2_STD":
            if ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
                req = ev.entry_edge
                is_limit = True
            else:
                continue
        elif tier_mode in ("T3_FLEX", "T3_ONLY"):
            if ev.has_fvg and ev.entry_edge is not None:
                if tier_mode == "T3_ONLY":
                    seen.add(key)  # handled by FVG tier
                    continue
                if ev.ind_dist_r <= 1.5:
                    continue
                req = ev.entry_edge
                is_limit = True
            elif ev.bars_since_mss >= fvg_wait_bars:
                # T3 without FVG
                if smart_t3_mode == "CLOSE":
                    if ev.ind_dist_r <= 1.5:
                        continue
                    req = ev.entry_close
                    is_limit = False
                else:
                    ote50 = 0.5 * (ev.swp_anchor + ev.entry_close)
                    if smart_t3_mode == "PDHL_OR_OTE50" and ev.is_pdhl_swp:
                        if ev.direction == 1 and not np.isnan(ev.pdl) and ev.pdl < ev.entry_close and ev.pdl > ev.raw_sl:
                            cand_e = ev.pdl
                        elif ev.direction == -1 and not np.isnan(ev.pdh) and ev.pdh > ev.entry_close and ev.pdh < ev.raw_sl:
                            cand_e = ev.pdh
                        else:
                            cand_e = ote50
                    else:
                        cand_e = ote50

                    if cand_e <= 0:
                        continue
                    raw_dist = (cand_e - ev.raw_sl) if ev.direction == 1 else (ev.raw_sl - cand_e)
                    risk_d = max(raw_dist, max(0.60 * ev.atr, cand_e * 0.0025))
                    if (risk_d / cand_e) > max_sl_pct:
                        continue
                    sl_new = cand_e - ev.direction * risk_d
                    if ev.direction == 1 and not np.isnan(ev.pdl) and ev.day_lo > ev.pdl and ev.pdl < sl_new:
                        if ((sl_new - ev.pdl) / risk_d) <= 1.5:
                            continue
                    elif ev.direction == -1 and not np.isnan(ev.pdh) and ev.day_hi < ev.pdh and ev.pdh > sl_new:
                        if ((ev.pdh - sl_new) / risk_d) <= 1.5:
                            continue
                    req = float(cand_e)
                    sl_px = float(sl_new)
                    is_limit = True
            else:
                continue

        if req is None or req <= 0:
            continue

        if use_prem_disc and not np.isnan(ev.pd_mid):
            if ev.direction == 1 and req > ev.pd_mid:
                continue
            if ev.direction == -1 and req < ev.pd_mid:
                continue

        seen.add(key)
        sl_pcts.append(100.0 * abs(req - sl_px) / req)
        out.append(SimSignal(ev.bar, ev.direction, float(req), is_limit, float(sl_px)))

    avg_sl_pct = float(np.mean(sl_pcts)) if sl_pcts else 0.0
    return out, avg_sl_pct


ABLATION_VARIANTS = [
    ("B0_T2_BASE",          "T2_STD",  False, False, "CLOSE"),
    ("B0_T3FLEX_BASE",      "T3_FLEX", False, False, "CLOSE"),
    ("B0_T3ONLY_BASE",      "T3_ONLY", False, False, "CLOSE"),
    ("F1_T2_PREMDISC",      "T2_STD",  True,  False, "CLOSE"),
    ("F1_T3FLEX_PREMDISC",  "T3_FLEX", True,  False, "CLOSE"),
    ("F1_T3ONLY_PREMDISC",  "T3_ONLY", True,  False, "CLOSE"),
    ("F2_T2_MB_PDHL",       "T2_STD",  False, True,  "CLOSE"),
    ("F2_T3FLEX_MB_PDHL",   "T3_FLEX", False, True,  "CLOSE"),
    ("F3a_T3ONLY_PDHL_OTE", "T3_ONLY", False, False, "PDHL_OR_OTE50"),
    ("F3a_T3FLEX_PDHL_OTE", "T3_FLEX", False, False, "PDHL_OR_OTE50"),
    ("F3b_T3ONLY_OTE50",    "T3_ONLY", False, False, "OTE50"),
    ("C1_T3FLEX_F1_F2",     "T3_FLEX", True,  True,  "CLOSE"),
    ("C2_T3FLEX_F1_F3a",    "T3_FLEX", True,  False, "PDHL_OR_OTE50"),
    ("C3_T3FLEX_ALL",       "T3_FLEX", True,  True,  "PDHL_OR_OTE50"),
]


def eval_asset(sym: str, spec: AssetSpec, ny_only: bool) -> pd.DataFrame:
    df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec, "M15")
    assert df is not None, f"Failed loading {sym} M15"
    arrs = prep_sim_arrays(df)
    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(df) - 1

    ev_base = detect_flex_events(df, MT5_PROFILE, ny_only=ny_only, multibar_pdhl=False)
    ev_mb = detect_flex_events(df, MT5_PROFILE, ny_only=ny_only, multibar_pdhl=True)

    rows = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        for vname, tmode, use_pd, use_mb, s3mode in ABLATION_VARIANTS:
            ev_src = ev_mb if use_mb else ev_base
            sigs, avg_sl_pct = build_flex_signals(ev_src, tmode, use_pd, s3mode)
            tr_m = sim_eod_xau(arrs, hm, 15, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
            oo_m = sim_eod_xau(arrs, hm, 15, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
            rows.append({
                "Symbol": sym,
                "Mode": f"{cap_mode}_RR{int(rr*10)}",
                "Variant": vname,
                "Tier": tmode,
                "SigCnt": len(sigs),
                "AvgSL%": avg_sl_pct,
                "Overnight%": ((tr_m["Overnight%"] * tr_m["N"] + oo_m["Overnight%"] * oo_m["N"]) / max(1, tr_m["N"] + oo_m["N"])),
                "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
            })
    return pd.DataFrame(rows)


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    base_map = {"T2_STD": "B0_T2_BASE", "T3_FLEX": "B0_T3FLEX_BASE", "T3_ONLY": "B0_T3ONLY_BASE"}
    v_rows = []
    for (sym, mode), grp in df.groupby(["Symbol", "Mode"]):
        by_v = grp.set_index("Variant")
        for _, r in grp.iterrows():
            v = r["Variant"]
            if v.startswith("B0_"):
                continue
            b = by_v.loc[base_map[r["Tier"]]]
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = max(r["TR_DD%"], r["OOS_DD%"]) - max(b["TR_DD%"], b["OOS_DD%"])
            # Adopt only if BOTH splits improve or remain positive with better combined Net$ & no DD blowout
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            v_rows.append({
                "Symbol": sym, "Mode": mode, "Variant": v, "Baseline": base_map[r["Tier"]],
                "dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all,
                "dMaxDD%": d_dd, "Base_BothPos": bool(b["BothPos"]), "New_BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    # Strictly enforce $7/lot ECN commission for USTEC as well per GEMINI.md
    ustec_spec = replace(specs["USTEC"], comm_per_lot=7.0)

    df_xau = eval_asset("XAUUSD", xau_spec, ny_only=False)
    df_nq = eval_asset("USTEC", ustec_spec, ny_only=True)
    all_df = pd.concat([df_xau, df_nq], ignore_index=True)

    # Reproduction anchor sanity check on XAUUSD B0_T2_BASE EOD_ONLY_RR20
    chk = df_xau[(df_xau["Mode"] == "EOD_ONLY_RR20") & (df_xau["Variant"] == "B0_T2_BASE")].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"XAU B0_T2_BASE anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD B0_T2_BASE EOD RR2.0: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    verdicts_df = compute_verdicts(all_df)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.1` `PDH / PDL` Flex İyileştirme Ablasyon Raporu (`XAUUSD` & `USTEC`, `M15`)",
        "",
        "> **Özellikler:** `F1` = `PDH–PDL %50` Premium/Discount filtresi · `F2` = `2–3` bar `PDH/PDL` Reclaim süpürmesi · `F3a` = `T3` `PDH/PDL` veya `%50 OTE` Limit · `F3b` = `T3` `%50 OTE` Limit. Tüm koşumlar `%1.00` dinamik risk, `$7/lot` ECN + gerçek spread + kayma iledir.",
        "",
        "## 1. `XAUUSD M15` (`LON+NY`) — `EOD_ONLY (RR 2.0)`",
        df_to_md(df_xau[df_xau["Mode"] == "EOD_ONLY_RR20"]),
        "",
        "## 2. `XAUUSD M15` (`LON+NY`) — `UNLIMITED (RR 2.5)`",
        df_to_md(df_xau[df_xau["Mode"] == "UNLIMITED_RR25"]),
        "",
        "## 3. `USTEC M15` (`NY_ONLY`) — `EOD_ONLY (RR 2.0)`",
        df_to_md(df_nq[df_nq["Mode"] == "EOD_ONLY_RR20"]),
        "",
        "## 4. `USTEC M15` (`NY_ONLY`) — `UNLIMITED (RR 2.5)`",
        df_to_md(df_nq[df_nq["Mode"] == "UNLIMITED_RR25"]),
        "",
        "## 5. Karar Tablosu (Her Özellik Kendi Bazeline'ına Karşı · Her İki Dönemde Artış Şartı)",
        df_to_md(verdicts_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== XAUUSD EOD RR2.0 ===")
    print(df_xau[df_xau["Mode"] == "EOD_ONLY_RR20"][["Variant", "TR_N", "TR_Net$", "TR_PF", "OOS_N", "OOS_Net$", "OOS_PF", "ALL_Net$", "AvgSL%", "BothPos"]].to_string(index=False))
    print("\n=== USTEC EOD RR2.0 ===")
    print(df_nq[df_nq["Mode"] == "EOD_ONLY_RR20"][["Variant", "TR_N", "TR_Net$", "TR_PF", "OOS_N", "OOS_Net$", "OOS_PF", "ALL_Net$", "AvgSL%", "BothPos"]].to_string(index=False))
    print("\n=== ADOPTION CANDIDATES ===")
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"]
    print(cands.to_string(index=False) if not cands.empty else "None passed strict both-split improvement rule.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
