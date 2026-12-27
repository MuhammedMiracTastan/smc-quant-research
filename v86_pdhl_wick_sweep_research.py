# Tarih / Saat: 2026-12-10 17:59 (+03:00)
"""
V8.6 PDH/PDL Wick Sweep & 2-Bar Reclaim Ablation Backtest
Slices: XAUUSD M15 (LON+NY), XAUUSD M30 (LON+NY), USTEC M15 (NY_ONLY)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Sweep Modes:
  - B0_BASE          : Current V4 Flex (same-direction body >= 0.25*ATR + wick close back inside)
  - W1_PDHL_WICK     : B0_BASE OR any-color PDH/PDL wick sweep (catches green candle piercing PDH & closing < PDH)
  - W2_PDHL_WICK_2B  : W1_PDHL_WICK OR 2-bar PDH/PDL reclaim (pierced bar i-1 & closed beyond, reclaimed on bar i)
  - W3_ALL_WICK      : Any-color wick sweep across ALL pools (PDH/PDL, Asia, London)

Tier Configs:
  - T1_T2            : Current T1+T2 (PD 50% OFF)
  - T1_T2_PD         : T1+T2 with PD 50% Prem/Disc ON (blocks Discount Shorts / Premium Longs)
  - T1_T2_T3         : Default V4 Flex (T1+T2 + Smart Limit T3)
  - T1_T2_T3_T4      : Full T1+T2+T3+T4 (F6 Range)
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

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
from v84_xau_tier_tf_matrix import FlexTierEvent, _pd_ok, _smart_limit_geom, load_xau_all_tfs  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v86_pdhl_wick_sweep_report.md"


def detect_wick_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    ny_only: bool,
    sweep_mode: str,   # B0_BASE | W1_PDHL_WICK | W2_PDHL_WICK_2B | W3_ALL_WICK
    valid_bars: int = 12,
    mss_len: int = 6,
    ds_bos_len: int = 6,
    ds_disp_atr: float = 0.50,
    ds_max_zones: int = 4,
    max_sl_pct: float = 0.015,
) -> List[FlexTierEvent]:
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
    ds_hi = pd.Series(h).shift(1).rolling(ds_bos_len).max().values
    ds_lo = pd.Series(l).shift(1).rolling(ds_bos_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.day_of_week.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    day_nums = (dt_idx.year.values * 10000 + dt_idx.month.values * 100 + dt_idx.day.values).astype(np.int32)

    cur_date = -1
    day_hi, day_lo = math.nan, math.nan
    acc_ah, acc_al = math.nan, math.nan
    asia_h, asia_l = math.nan, math.nan
    acc_lh, acc_ll = math.nan, math.nan
    lon_h, lon_l = math.nan, math.nan

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = math.nan, math.nan
    bull_fvg_top, bear_fvg_bot = math.nan, math.nan
    is_bull_pdhl, is_bear_pdhl = False, False

    ds_zones: List[Tuple[int, float, float]] = []
    ds_bull_tap_bar = -999
    ds_bear_tap_bar = -999

    a_s0, a_s1 = prof.asia_range
    l_s0, l_s1 = prof.lon_range
    ny_w0, ny_w1 = prof.ny_win
    lon_w0, lon_w1 = prof.lon_win

    events: List[FlexTierEvent] = []

    for i in range(max(20, valid_bars + 2), n - 2):
        d = int(day_nums[i])
        hm = int(hm_arr[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

        if d != cur_date:
            cur_date = d
            day_hi, day_lo = hi, lo
            acc_ah, acc_al = math.nan, math.nan
            asia_h, asia_l = math.nan, math.nan
            acc_lh, acc_ll = math.nan, math.nan
            lon_h, lon_l = math.nan, math.nan
        else:
            if hi > day_hi:
                day_hi = hi
            if lo < day_lo:
                day_lo = lo

        if hm >= a_s1 and not math.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm >= l_s1 and not math.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll

        if a_s0 <= hm < a_s1:
            acc_ah = hi if math.isnan(acc_ah) else (hi if hi > acc_ah else acc_ah)
            acc_al = lo if math.isnan(acc_al) else (lo if lo < acc_al else acc_al)
        elif l_s0 <= hm < l_s1:
            acc_lh = hi if math.isnan(acc_lh) else (hi if hi > acc_lh else acc_lh)
            acc_ll = lo if math.isnan(acc_ll) else (lo if lo < acc_ll else acc_ll)

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
            continue

        if i >= ds_bos_len + 3:
            if cl > float(ds_hi[i]) and (cl - op) >= a * ds_disp_atr:
                if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    ds_zones.append((1, float(h[i - 1]), float(l[i - 1])))
                elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    ds_zones.append((1, float(h[i - 2]), float(l[i - 2])))
                if sum(1 for zd, _, _ in ds_zones if zd == 1) > ds_max_zones:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == 1:
                            ds_zones.pop(idx_z)
                            break
            if cl < float(ds_lo[i]) and (op - cl) >= a * ds_disp_atr:
                if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    ds_zones.append((-1, float(h[i - 1]), float(l[i - 1])))
                elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    ds_zones.append((-1, float(h[i - 2]), float(l[i - 2])))
                if sum(1 for zd, _, _ in ds_zones if zd == -1) > ds_max_zones:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == -1:
                            ds_zones.pop(idx_z)
                            break

        kept: List[Tuple[int, float, float]] = []
        for zd, zt, zb in ds_zones:
            if (zd == 1 and cl < zb) or (zd == -1 and cl > zt):
                continue
            kept.append((zd, zt, zb))
            if lo <= zt and hi >= zb:
                if zd == 1:
                    ds_bull_tap_bar = i
                else:
                    ds_bear_tap_bar = i
        ds_zones = kept

        if wd[i] >= 5:
            continue

        pdh_i = float(pdh[i])
        pdl_i = float(pdl[i])

        pdl_hit = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
        asia_hit = (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
        lon_hit = (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
        base_b = cl > op and (cl - op) >= a * 0.25 and (pdl_hit or asia_hit or lon_hit)

        pdh_hit = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)
        asia_hit_s = (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
        lon_hit_s = (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
        base_s = cl < op and (op - cl) >= a * 0.25 and (pdh_hit or asia_hit_s or lon_hit_s)

        reclaim_b = (
            (sweep_mode == "W2_PDHL_WICK_2B")
            and (not math.isnan(pdl_i))
            and (float(l[i - 1]) < pdl_i)
            and (float(c[i - 1]) <= pdl_i)
            and (cl > pdl_i)
            and (cl > op)
        )
        reclaim_s = (
            (sweep_mode == "W2_PDHL_WICK_2B")
            and (not math.isnan(pdh_i))
            and (float(h[i - 1]) > pdh_i)
            and (float(c[i - 1]) >= pdh_i)
            and (cl < pdh_i)
            and (cl < op)
        )

        if sweep_mode == "B0_BASE":
            swp_b = base_b
            swp_s = base_s
        elif sweep_mode == "W1_PDHL_WICK":
            swp_b = base_b or pdl_hit
            swp_s = base_s or pdh_hit
        elif sweep_mode == "W2_PDHL_WICK_2B":
            swp_b = base_b or pdl_hit or reclaim_b
            swp_s = base_s or pdh_hit or reclaim_s
        else:  # W3_ALL_WICK
            swp_b = pdl_hit or asia_hit or lon_hit
            swp_s = pdh_hit or asia_hit_s or lon_hit_s

        if swp_b:
            bull_swp_bar = i
            bull_swp_low = min(lo, float(l[i - 1])) if (reclaim_b and not (base_b or pdl_hit)) else lo
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = math.nan
            is_bull_pdhl = pdl_hit or reclaim_b

        if swp_s:
            bear_swp_bar = i
            bear_swp_high = max(hi, float(h[i - 1])) if (reclaim_s and not (base_s or pdh_hit)) else hi
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = math.nan
            is_bear_pdhl = pdh_hit or reclaim_s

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

        if ny_only:
            in_sess = (ny_w0 <= hm < ny_w1)
        else:
            in_sess = (ny_w0 <= hm < ny_w1) or (lon_w0 <= hm < lon_w1)
        if not in_sess:
            continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
        pdl_unt = day_lo > pdl_i
        pdh_unt = day_hi < pdh_i
        pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan
        bull_ob = (i - ds_bull_tap_bar) <= (valid_bars * 2)
        bear_ob = (i - ds_bear_tap_bar) <= (valid_bars * 2)

        if bull_ready:
            has_fvg = bull_fvg_bar >= bull_swp_bar and not math.isnan(bull_fvg_top)
            e_edge = min(bull_fvg_top, cl) if has_fvg else None
            e_ref = e_edge if e_edge is not None else cl
            swp_w = float(swp_lo_win[i])
            swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
            raw_sl = swp_anc - 0.15 * a
            risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref - risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_px)
                mag_r = float((sl_px - pdl_i) / risk_d) if unt else math.inf
                events.append(FlexTierEvent(
                    bar=i, direction=1, swp_bar=bull_swp_bar, rel_4h=_relation(1, h4_b),
                    in_sess=True, has_fvg=has_fvg, has_ob=bull_ob, ind_dist_r=mag_r,
                    bars_since_mss=i - bull_shift_bar, entry_edge=e_edge,
                    entry_close=cl, sl_px=float(sl_px), swp_anchor=float(swp_anc),
                    raw_sl=float(raw_sl), atr=a, pdh=pdh_i, pdl=pdl_i, pd_mid=pd_mid,
                    day_hi=day_hi, day_lo=day_lo, is_pdhl_swp=is_bull_pdhl,
                ))

        if bear_ready:
            has_fvg = bear_fvg_bar >= bear_swp_bar and not math.isnan(bear_fvg_bot)
            e_edge = max(bear_fvg_bot, cl) if has_fvg else None
            e_ref = e_edge if e_edge is not None else cl
            swp_w = float(swp_hi_win[i])
            swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
            raw_sl = swp_anc + 0.15 * a
            risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
            sl_px = e_ref + risk_d
            if e_ref > 0 and (risk_d / e_ref) <= max_sl_pct:
                unt = bool(pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_px)
                mag_r = float((pdh_i - sl_px) / risk_d) if unt else math.inf
                events.append(FlexTierEvent(
                    bar=i, direction=-1, swp_bar=bear_swp_bar, rel_4h=_relation(-1, h4_b),
                    in_sess=True, has_fvg=has_fvg, has_ob=bear_ob, ind_dist_r=mag_r,
                    bars_since_mss=i - bear_shift_bar, entry_edge=e_edge,
                    entry_close=cl, sl_px=float(sl_px), swp_anchor=float(swp_anc),
                    raw_sl=float(raw_sl), atr=a, pdh=pdh_i, pdl=pdl_i, pd_mid=pd_mid,
                    day_hi=day_hi, day_lo=day_lo, is_pdhl_swp=is_bear_pdhl,
                ))

    return events


def build_wick_combo(events: List[FlexTierEvent], cfg_name: str, fvg_wait_bars: int = 2) -> List[SimSignal]:
    out: List[SimSignal] = []
    seen = set()
    req_t12_pd = (cfg_name == "T1_T2_PD")
    use_t3 = cfg_name in ("T1_T2_T3", "T1_T2_T3_T4")
    use_t4 = (cfg_name == "T1_T2_T3_T4")

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or ev.rel_4h == "COUNTER" or not ev.in_sess:
            continue

        tier = 0
        req: Optional[float] = None
        slp = ev.sl_px

        t12_ok = ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None
        if t12_ok and ((not req_t12_pd) or _pd_ok(ev, ev.entry_edge)):
            tier = 1 if ev.has_ob else 2
            req, slp = ev.entry_edge, ev.sl_px
        elif use_t3 and ev.rel_4h == "ALIGNED" and (not ev.has_fvg) and ev.bars_since_mss >= fvg_wait_bars:
            g = _smart_limit_geom(ev)
            if g is not None and g[2] and _pd_ok(ev, g[0]):
                tier, req, slp = 3, g[0], g[1]
        elif use_t4 and ev.rel_4h == "FLAT" and (ev.has_fvg or ev.bars_since_mss >= fvg_wait_bars):
            if ev.has_fvg and ev.entry_edge is not None:
                if ev.ind_dist_r > 1.5 and _pd_ok(ev, ev.entry_edge):
                    tier, req, slp = 4, ev.entry_edge, ev.sl_px
            else:
                g = _smart_limit_geom(ev)
                if g is not None and g[2] and _pd_ok(ev, g[0]):
                    tier, req, slp = 4, g[0], g[1]

        if tier == 0 or req is None:
            continue
        seen.add(key)
        out.append(SimSignal(ev.bar, ev.direction, float(req), True, float(slp)))

    return out


SWEEP_MODES = ["B0_BASE", "W1_PDHL_WICK", "W2_PDHL_WICK_2B", "W3_ALL_WICK"]
TIER_CFGS = ["T1_T2", "T1_T2_PD", "T1_T2_T3", "T1_T2_T3_T4"]


def eval_slice(slice_name: str, df: pd.DataFrame, spec: AssetSpec, bar_mins: int, ny_only: bool) -> pd.DataFrame:
    arrs = prep_sim_arrays(df)
    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(df) - 1

    rows = []
    for sm in SWEEP_MODES:
        evs = detect_wick_events(df, MT5_PROFILE, ny_only=ny_only, sweep_mode=sm)
        for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
            mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
            for cfg in TIER_CFGS:
                sigs = build_wick_combo(evs, cfg)
                tr_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
                oo_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
                rows.append({
                    "Slice": slice_name,
                    "SweepMode": sm,
                    "Mode": mode_lbl,
                    "Config": cfg,
                    "SigCnt": len(sigs),
                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                    "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                })
    return pd.DataFrame(rows)


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    v_rows = []
    for (slc, mode, cfg), grp in df.groupby(["Slice", "Mode", "Config"]):
        by_s = grp.set_index("SweepMode")
        b = by_s.loc["B0_BASE"]
        for sm in SWEEP_MODES[1:]:
            r = by_s.loc[sm]
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = max(r["TR_DD%"], r["OOS_DD%"]) - max(b["TR_DD%"], b["OOS_DD%"])
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            v_rows.append({
                "Slice": slc, "Mode": mode, "Config": cfg, "SweepMode": sm,
                "Base_ALL$": b["ALL_Net$"], "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all,
                "dMaxDD%": d_dd, "BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_spec = replace(specs["USTEC"], comm_per_lot=7.0)

    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    nq_m15 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, ustec_spec, "M15")
    assert nq_m15 is not None, "Failed loading USTEC M15"

    df_xm15 = eval_slice("XAUUSD_M15", xau_tfs["M15"], xau_spec, 15, ny_only=False)
    df_xm30 = eval_slice("XAUUSD_M30", xau_tfs["M30"], xau_spec, 30, ny_only=False)
    df_nq15 = eval_slice("USTEC_M15", nq_m15, ustec_spec, 15, ny_only=True)

    chk = df_xm15[(df_xm15["SweepMode"] == "B0_BASE") & (df_xm15["Mode"] == "EOD_ONLY_RR20") & (df_xm15["Config"] == "T1_T2")].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"Anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD_M15 B0_BASE EOD T1_T2: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    all_df = pd.concat([df_xm15, df_xm30, df_nq15], ignore_index=True)
    verdicts_df = compute_verdicts(all_df)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.6` `PDH / PDL` Renksiz Fitil Süpürmesi (Wick Sweep) & `2-Bar` Reclaim Raporu",
        "",
        "> **Soru:** Seans açılışındaki yeşil `PDH` (veya kırmızı `PDL`) fitil süpürmelerini de `LQ Sweep` saymak (`W1` / `W2` / `W3`) + `T1/T2`'de `PD %50` zorunlu kılmak (`T1_T2_PD`) `XAUUSD M15/M30` ve `USTEC M15` kârını artırıyor mu? `%1.0` risk, `$7/lot` ECN + gerçek spread + kayma.",
        "",
        "## 1. Karar Tablosu (`W1` / `W2` / `W3` vs `B0_BASE`)",
        df_to_md(verdicts_df),
        "",
        "## 2. `XAUUSD M15` (`LON+NY`)",
        df_to_md(df_xm15),
        "",
        "## 3. `XAUUSD M30` (`LON+NY`)",
        df_to_md(df_xm30),
        "",
        "## 4. `USTEC M15` (`NY_ONLY`)",
        df_to_md(df_nq15),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"]
    print("\n=== ADOPT-CANDIDATES ===")
    print(cands.to_string(index=False) if not cands.empty else "None passed strict both-split improvement rule.")
    print("\n=== SUMMARY: EOD_ONLY_RR20 (T1_T2, T1_T2_PD, T1_T2_T3) ===")
    sub = all_df[(all_df["Mode"] == "EOD_ONLY_RR20") & (all_df["Config"].isin(["T1_T2", "T1_T2_PD", "T1_T2_T3"]))]
    print(sub[["Slice", "Config", "SweepMode", "TR_N", "TR_Net$", "OOS_N", "OOS_Net$", "ALL_Net$", "BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
