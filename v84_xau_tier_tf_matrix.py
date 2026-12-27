# Tarih / Saat: 2026-12-10 17:24 (+03:00)
"""
V8.4 XAUUSD Multi-Timeframe Tier Matrix (T1, T2, T3, T4 x M5, M15, M30, H1)
Zero lookahead, zero paid APIs, $7/lot ECN + historical spread + broker slippage.

Mirrors the exact current SMC_ICT_NQ_XAU_V4_Flex.pine (794 lines) rules:
  - T1 : 4H ALIGNED + FVG + IND > 1.5R + Demand/Supply OB
  - T2 : 4H ALIGNED + FVG + IND > 1.5R (pure T2 = not T1; T1_T2 = T1+T2)
  - T3 : 4H ALIGNED + no FVG + wait>=2 + PDH/PDL->OTE50% Smart Limit + IND > 1.5R + PD 50%
  - T4 : 4H FLAT + IND > 1.5R + PD 50% + (FVG or wait>=2 + Smart Limit)   [V8.2 F6]
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, compute_wilder_atr, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v84_xau_tier_tf_report.md"


@dataclass
class FlexTierEvent:
    bar: int
    direction: int
    swp_bar: int
    rel_4h: str
    in_sess: bool
    has_fvg: bool
    has_ob: bool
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


def load_xau_all_tfs(data_dir: Path, spec: AssetSpec) -> Dict[str, pd.DataFrame]:
    m5 = pd.read_csv(data_dir / f"{spec.symbol}_M5.csv")
    h4 = pd.read_csv(data_dir / f"{spec.symbol}_H4.csv")
    d1 = pd.read_csv(data_dir / f"{spec.symbol}_D1.csv")

    for f in (m5, h4, d1):
        f["time"] = pd.to_datetime(f["time"], format="%Y.%m.%d %H:%M")
    m5 = m5.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    h4 = h4.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    d1 = d1.sort_values("time").drop_duplicates("time").reset_index(drop=True)

    # Strictly causal closed H4 & D1 features
    h4["h4_close"] = h4["close"]
    h4["h4_e20"] = h4["close"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_e20", "h4_e50"]].dropna()

    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "pdh", "pdl"]].dropna()

    m5_idx = m5.set_index("time")
    frames: Dict[str, pd.DataFrame] = {}

    for tf_name, rule in [("M5", None), ("M15", "15min"), ("M30", "30min"), ("H1", "60min")]:
        if rule is None:
            base = m5[["time", "open", "high", "low", "close", "spread"]].copy()
        else:
            base = (
                m5_idx.resample(rule, label="left", closed="left")
                .agg(
                    open=("open", "first"),
                    high=("high", "max"),
                    low=("low", "min"),
                    close=("close", "last"),
                    spread=("spread", "median"),
                )
                .dropna(subset=["open", "high", "low", "close"])
                .reset_index()
            )
        m = pd.merge_asof(base, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
        m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")
        m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
        m["funding_rate"] = 0.0
        m["is_fund"] = False
        m = m.dropna(subset=["atr14", "h4_e50", "pdh"]).reset_index(drop=True)
        frames[tf_name] = m

    return frames


def detect_v4flex_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    valid_bars: int = 12,
    mss_len: int = 6,
    ds_bos_len: int = 6,
    ds_disp_atr: float = 0.50,
    ds_max_zones: int = 4,
    max_sl_pct: float = 0.015,
) -> List[FlexTierEvent]:
    """Scalar causal detector mirroring SMC_ICT_NQ_XAU_V4_Flex.pine."""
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

        # Demand / Supply OB tracking matching Pine lines 234-271
        if i >= ds_bos_len + 3:
            if cl > float(ds_hi[i]) and (cl - op) >= a * ds_disp_atr:
                if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    ds_zones.append((1, float(h[i - 1]), float(l[i - 1])))
                elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    ds_zones.append((1, float(h[i - 2]), float(l[i - 2])))
                b_cnt = sum(1 for zd, _, _ in ds_zones if zd == 1)
                if b_cnt > ds_max_zones:
                    for idx_z, (zd, _, _) in enumerate(ds_zones):
                        if zd == 1:
                            ds_zones.pop(idx_z)
                            break
            if cl < float(ds_lo[i]) and (op - cl) >= a * ds_disp_atr:
                if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                    ds_zones.append((-1, float(h[i - 1]), float(l[i - 1])))
                elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                    ds_zones.append((-1, float(h[i - 2]), float(l[i - 2])))
                s_cnt = sum(1 for zd, _, _ in ds_zones if zd == -1)
                if s_cnt > ds_max_zones:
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


def _smart_limit_geom(ev: FlexTierEvent, max_sl_pct: float = 0.015) -> Optional[Tuple[float, float, bool]]:
    ote50 = 0.5 * (ev.swp_anchor + ev.entry_close)
    if ev.is_pdhl_swp:
        if ev.direction == 1 and not math.isnan(ev.pdl) and ev.pdl < ev.entry_close and ev.pdl > ev.raw_sl:
            cand_e = ev.pdl
        elif ev.direction == -1 and not math.isnan(ev.pdh) and ev.pdh > ev.entry_close and ev.pdh < ev.raw_sl:
            cand_e = ev.pdh
        else:
            cand_e = ote50
    else:
        cand_e = ote50
    if cand_e <= 0.0:
        return None
    raw_dist = (cand_e - ev.raw_sl) if ev.direction == 1 else (ev.raw_sl - cand_e)
    risk_d = max(raw_dist, max(0.60 * ev.atr, cand_e * 0.0025))
    if (risk_d / cand_e) > max_sl_pct:
        return None
    sl_new = cand_e - ev.direction * risk_d
    ind_ok = True
    if ev.direction == 1 and not math.isnan(ev.pdl) and ev.day_lo > ev.pdl and ev.pdl < sl_new:
        ind_ok = ((sl_new - ev.pdl) / risk_d) > 1.5
    elif ev.direction == -1 and not math.isnan(ev.pdh) and ev.day_hi < ev.pdh and ev.pdh > sl_new:
        ind_ok = ((ev.pdh - sl_new) / risk_d) > 1.5
    return float(cand_e), float(sl_new), ind_ok


def _pd_ok(ev: FlexTierEvent, req: float) -> bool:
    if math.isnan(ev.pd_mid):
        return True
    return req <= ev.pd_mid if ev.direction == 1 else req >= ev.pd_mid


def build_tier_combo(
    events: List[FlexTierEvent],
    emit_tiers: Tuple[int, ...],
    eval_tiers: Tuple[int, ...],
    fvg_wait_bars: int = 2,
) -> Tuple[List[SimSignal], float]:
    """Evaluates exact V4 Flex tier priority over eval_tiers and emits signals in emit_tiers."""
    out: List[SimSignal] = []
    seen = set()
    sl_pcts: List[float] = []
    want_emit = set(emit_tiers)
    want_eval = set(eval_tiers)

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or ev.rel_4h == "COUNTER" or not ev.in_sess:
            continue

        # Determine exact Pine tier priority among enabled eval_tiers
        tier = 0
        req: Optional[float] = None
        slp = ev.sl_px

        if 1 in want_eval and ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.has_ob and ev.entry_edge is not None:
            tier, req, slp = 1, ev.entry_edge, ev.sl_px
        elif 2 in want_eval and ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
            tier, req, slp = 2, ev.entry_edge, ev.sl_px
        elif 3 in want_eval and ev.rel_4h == "ALIGNED" and (not ev.has_fvg) and ev.bars_since_mss >= fvg_wait_bars:
            g = _smart_limit_geom(ev)
            if g is not None and g[2] and _pd_ok(ev, g[0]):
                tier, req, slp = 3, g[0], g[1]
        elif 4 in want_eval and ev.rel_4h == "FLAT" and (ev.has_fvg or ev.bars_since_mss >= fvg_wait_bars):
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
        if tier in want_emit:
            sl_pcts.append(100.0 * abs(req - slp) / req)
            out.append(SimSignal(ev.bar, ev.direction, float(req), True, float(slp)))

    avg_sl_pct = float(np.mean(sl_pcts)) if sl_pcts else 0.0
    return out, avg_sl_pct


TIER_CONFIGS: List[Tuple[str, Tuple[int, ...], Tuple[int, ...]]] = [
    ("T1_ONLY",      (1,),          (1,)),
    ("T2_ONLY",      (2,),          (1, 2)),
    ("T1_T2",        (1, 2),        (1, 2)),
    ("T3_ONLY",      (3,),          (1, 2, 3)),
    ("T4_ONLY",      (4,),          (1, 2, 3, 4)),
    ("T1_T2_T3",     (1, 2, 3),     (1, 2, 3)),
    ("T1_T2_T4",     (1, 2, 4),     (1, 2, 4)),
    ("T1_T2_T3_T4",  (1, 2, 3, 4),  (1, 2, 3, 4)),
]

TF_LIST = [("M5", 5), ("M15", 15), ("M30", 30), ("H1", 60)]


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)

    rows = []
    for tf_name, bar_mins in TF_LIST:
        df = tf_frames[tf_name]
        arrs = prep_sim_arrays(df)
        dt = pd.DatetimeIndex(df["time"])
        hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
        tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
        max_idx = len(df) - 1

        evs = detect_v4flex_events(df, MT5_PROFILE)
        print(f"[TF {tf_name}] bars={len(df):,}, raw_events={len(evs):,}")

        for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
            mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
            for cfg_name, emit_t, eval_t in TIER_CONFIGS:
                sigs, avg_sl = build_tier_combo(evs, emit_t, eval_t)
                tr_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, xau_spec, 0.010, 0, tr_end)
                oo_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, xau_spec, 0.010, tr_end + 1, max_idx)
                rows.append({
                    "TF": tf_name,
                    "Mode": mode_lbl,
                    "Config": cfg_name,
                    "SigCnt": len(sigs),
                    "AvgSL%": avg_sl,
                    "Overnight%": ((tr_m["Overnight%"] * tr_m["N"] + oo_m["Overnight%"] * oo_m["N"]) / max(1, tr_m["N"] + oo_m["N"])),
                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                    "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                })

    res_df = pd.DataFrame(rows)

    chk = res_df[(res_df["TF"] == "M15") & (res_df["Mode"] == "EOD_ONLY_RR20") & (res_df["Config"] == "T1_T2")].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"M15 T1_T2 anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD M15 EOD RR2.0 T1_T2: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    # Best TF summary per Config & Mode
    best_rows = []
    for (mode_lbl, cfg_name), grp in res_df.groupby(["Mode", "Config"]):
        g_sort = grp.sort_values(by=["BothPos", "ALL_Net$"], ascending=[False, False])
        top = g_sort.iloc[0]
        best_rows.append({
            "Mode": mode_lbl,
            "Config": cfg_name,
            "Best_TF": top["TF"],
            "BothPos": top["BothPos"],
            "TR_N": int(top["TR_N"]), "TR_Raw$": top["TR_Raw$"], "TR_Net$": top["TR_Net$"], "TR_PF": top["TR_PF"], "TR_DD%": top["TR_DD%"],
            "OOS_N": int(top["OOS_N"]), "OOS_Raw$": top["OOS_Raw$"], "OOS_Net$": top["OOS_Net$"], "OOS_PF": top["OOS_PF"], "OOS_DD%": top["OOS_DD%"],
            "ALL_Raw$": top["ALL_Raw$"],
            "ALL_Net$": top["ALL_Net$"],
        })
    best_df = pd.DataFrame(best_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.4` `XAUUSD` Çoklu Zaman Dilimi Kademe Matrisi (`T1`, `T2`, `T3`, `T4` × `M5`, `M15`, `M30`, `H1`)",
        "",
        "> **Kurallar:** Sıfır lookahead, yalnızca `XAUUSD`, `%1.00` dinamik risk, gerçek tarihsel spread + broker kayması + `$7/lot` ECN komisyonu. `T1–T4` kuralları güncel [SMC_ICT_NQ_XAU_V4_Flex.pine](./SMC_ICT_NQ_XAU_V4_Flex.pine) ile birebirdir.",
        "",
        "## 1. Kademe & Kombinasyon Bazında En İyi Zaman Dilimleri Özeti",
        df_to_md(best_df),
        "",
        "## 2. `EOD_ONLY (RR 2.0)` — Tüm Zaman Dilimleri (`%0` Overnight)",
        df_to_md(res_df[res_df["Mode"] == "EOD_ONLY_RR20"]),
        "",
        "## 3. `UNLIMITED (RR 2.5)` — Tüm Zaman Dilimleri",
        df_to_md(res_df[res_df["Mode"] == "UNLIMITED_RR25"]),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== BEST TF PER CONFIG ===")
    print(best_df[["Mode", "Config", "Best_TF", "BothPos", "TR_Net$", "TR_PF", "OOS_Net$", "OOS_PF", "ALL_Net$"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
