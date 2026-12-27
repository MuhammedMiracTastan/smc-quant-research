# Tarih / Saat: 2026-12-10 17:00 (+03:00)
"""
V8.3 LTF M5 Scalp Backtest — T2 vs T3 vs T4 (F6) on XAUUSD M5 & USTEC M5
Zero lookahead, zero paid APIs, $7/lot ECN + historical spread + broker slippage.

Compares:
  - HTF Bias        : 4H (240) vs 1H (60) closed-bar EMA20/50
  - Friction Guard  : Min SL 0.25% vs 0.35%
  - Tier Engines    : T2_STD, T3_ONLY (Smart Limit + PD 50%), T3_FLEX (T2+T3),
                      T4_RAW, T4_F6 (Flat+Ind+PD50%+FVG/Smart), T4_F5 (Flat+Ind+PD50%+FVG),
                      SCALP_T3_T4F6 (T2+T3+T4_F6)
  - Scalp Exits     : MAX_4H_EOD RR 1.5, MAX_4H_EOD RR 2.0, EOD_ONLY RR 2.0
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, replace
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

REPORT_PATH = SCRIPT_DIR / "v83_ltf_m5_scalp_report.md"


@dataclass
class M5Event:
    bar: int
    direction: int
    swp_bar: int
    rel_4h: str
    rel_1h: str
    in_sess: bool
    has_fvg: bool
    bars_since_mss: int
    entry_edge: Optional[float]
    entry_close: float
    swp_anchor: float
    raw_sl: float
    atr: float
    pdh: float
    pdl: float
    pd_mid: float
    day_hi: float
    day_lo: float
    is_pdhl_swp: bool


def detect_m5_events(
    df: pd.DataFrame,
    prof: SessionProfile,
    ny_only: bool,
    valid_bars: int = 12,
    mss_len: int = 6,
) -> List[M5Event]:
    """Fast scalar causal detector for M5 mirroring V4 Flex rules."""
    n = len(df)
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h1_c = df["h1_close"].values.astype(np.float64)
    h1_e20 = df["h1_e20"].values.astype(np.float64)
    h1_e50 = df["h1_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.day_of_week.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    day_nums = (dt_idx.year.values * 10000 + dt_idx.month.values * 100 + dt_idx.day.values).astype(np.int32)

    cur_date = -1
    day_hi = math.nan
    day_lo = math.nan
    acc_ah = math.nan
    acc_al = math.nan
    asia_h = math.nan
    asia_l = math.nan
    acc_lh = math.nan
    acc_ll = math.nan
    lon_h = math.nan
    lon_l = math.nan

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = math.nan, math.nan
    bull_fvg_top, bear_fvg_bot = math.nan, math.nan
    is_bull_pdhl, is_bear_pdhl = False, False

    a_s0, a_s1 = prof.asia_range
    l_s0, l_s1 = prof.lon_range
    ny_w0, ny_w1 = prof.ny_win
    lon_w0, lon_w1 = prof.lon_win

    events: List[M5Event] = []

    for i in range(max(20, valid_bars + 2), n - 2):
        d = int(day_nums[i])
        hm = int(hm_arr[i])
        hi = float(h[i])
        lo = float(l[i])
        op = float(o[i])
        cl = float(c[i])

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

        if wd[i] >= 5:
            continue

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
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

        if ny_only:
            in_sess = (ny_w0 <= hm < ny_w1)
        else:
            in_sess = (ny_w0 <= hm < ny_w1) or (lon_w0 <= hm < lon_w1)
        if not in_sess:
            continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
        h1_b = _bias_val(float(h1_c[i]), float(h1_e20[i]), float(h1_e50[i]))
        pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan

        if bull_ready:
            has_fvg = bull_fvg_bar >= bull_swp_bar and not math.isnan(bull_fvg_top)
            e_edge = min(bull_fvg_top, cl) if has_fvg else None
            swp_w = float(swp_lo_win[i])
            swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
            events.append(M5Event(
                bar=i, direction=1, swp_bar=bull_swp_bar,
                rel_4h=_relation(1, h4_b), rel_1h=_relation(1, h1_b),
                in_sess=True, has_fvg=has_fvg,
                bars_since_mss=i - bull_shift_bar, entry_edge=e_edge,
                entry_close=cl, swp_anchor=swp_anc, raw_sl=swp_anc - 0.15 * a,
                atr=a, pdh=pdh_i, pdl=pdl_i, pd_mid=pd_mid,
                day_hi=day_hi, day_lo=day_lo, is_pdhl_swp=is_bull_pdhl,
            ))

        if bear_ready:
            has_fvg = bear_fvg_bar >= bear_swp_bar and not math.isnan(bear_fvg_bot)
            e_edge = max(bear_fvg_bot, cl) if has_fvg else None
            swp_w = float(swp_hi_win[i])
            swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
            events.append(M5Event(
                bar=i, direction=-1, swp_bar=bear_swp_bar,
                rel_4h=_relation(-1, h4_b), rel_1h=_relation(-1, h1_b),
                in_sess=True, has_fvg=has_fvg,
                bars_since_mss=i - bear_shift_bar, entry_edge=e_edge,
                entry_close=cl, swp_anchor=swp_anc, raw_sl=swp_anc + 0.15 * a,
                atr=a, pdh=pdh_i, pdl=pdl_i, pd_mid=pd_mid,
                day_hi=day_hi, day_lo=day_lo, is_pdhl_swp=is_bear_pdhl,
            ))

    return events


def _calc_sl_and_ind(
    ev: M5Event, req: float, min_sl_pct: float, max_sl_pct: float = 0.015
) -> Optional[Tuple[float, float]]:
    if req <= 0.0:
        return None
    raw_dist = (req - ev.raw_sl) if ev.direction == 1 else (ev.raw_sl - req)
    risk_d = max(raw_dist, max(0.60 * ev.atr, req * min_sl_pct))
    if (risk_d / req) > max_sl_pct:
        return None
    sl_px = req - ev.direction * risk_d
    if ev.direction == 1:
        unt = (not math.isnan(ev.pdl)) and (ev.day_lo > ev.pdl) and (ev.pdl < sl_px)
        mag_r = (sl_px - ev.pdl) / risk_d if unt else math.inf
    else:
        unt = (not math.isnan(ev.pdh)) and (ev.day_hi < ev.pdh) and (ev.pdh > sl_px)
        mag_r = (ev.pdh - sl_px) / risk_d if unt else math.inf
    return float(sl_px), float(mag_r)


def _smart_limit_entry(ev: M5Event) -> float:
    ote50 = 0.5 * (ev.swp_anchor + ev.entry_close)
    if ev.is_pdhl_swp:
        if ev.direction == 1 and not math.isnan(ev.pdl) and ev.pdl < ev.entry_close and ev.pdl > ev.raw_sl:
            return ev.pdl
        if ev.direction == -1 and not math.isnan(ev.pdh) and ev.pdh > ev.entry_close and ev.pdh < ev.raw_sl:
            return ev.pdh
    return ote50


def _pd_ok(ev: M5Event, req: float) -> bool:
    if math.isnan(ev.pd_mid):
        return True
    return req <= ev.pd_mid if ev.direction == 1 else req >= ev.pd_mid


def build_m5_signals(
    events: List[M5Event],
    htf_kind: str,        # H4 | H1
    min_sl_pct: float,    # 0.0025 | 0.0035
    mode: str,            # T2 | T3_ONLY | T3_FLEX | T4_RAW | T4_F6 | T4_F5 | SCALP_T3_T4F6
    fvg_wait_bars: int = 2,
) -> Tuple[List[SimSignal], float]:
    out: List[SimSignal] = []
    seen = set()
    sl_pcts: List[float] = []

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen:
            continue
        rel = ev.rel_4h if htf_kind == "H4" else ev.rel_1h
        if rel == "COUNTER":
            continue

        # Standard T2 check (ALIGNED + FVG + IND > 1.5)
        t2_sig: Optional[Tuple[float, bool, float]] = None
        if rel == "ALIGNED" and ev.has_fvg and ev.entry_edge is not None:
            geom = _calc_sl_and_ind(ev, ev.entry_edge, min_sl_pct)
            if geom is not None and geom[1] > 1.5:
                t2_sig = (ev.entry_edge, True, geom[0])

        # Wait rule when no FVG
        if not ev.has_fvg and ev.bars_since_mss < fvg_wait_bars and t2_sig is None:
            continue

        chosen: Optional[Tuple[float, bool, float]] = None

        if mode == "T2":
            chosen = t2_sig

        elif mode == "T3_ONLY":
            if t2_sig is not None:
                seen.add(key)
                continue
            if rel == "ALIGNED" and not ev.has_fvg:
                req = _smart_limit_entry(ev)
                geom = _calc_sl_and_ind(ev, req, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, req):
                    chosen = (req, True, geom[0])

        elif mode == "T3_FLEX":
            if t2_sig is not None:
                chosen = t2_sig
            elif rel == "ALIGNED" and not ev.has_fvg:
                req = _smart_limit_entry(ev)
                geom = _calc_sl_and_ind(ev, req, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, req):
                    chosen = (req, True, geom[0])

        elif mode == "T4_RAW":
            if t2_sig is not None:
                seen.add(key)
                continue
            req = ev.entry_edge if (ev.has_fvg and ev.entry_edge is not None) else ev.entry_close
            isl = bool(ev.has_fvg and ev.entry_edge is not None)
            geom = _calc_sl_and_ind(ev, req, min_sl_pct)
            if geom is not None and (rel == "FLAT" or geom[1] <= 1.5):
                chosen = (req, isl, geom[0])

        elif mode == "T4_F6":
            if t2_sig is not None:
                seen.add(key)
                continue
            if rel == "FLAT":
                req = ev.entry_edge if (ev.has_fvg and ev.entry_edge is not None) else _smart_limit_entry(ev)
                geom = _calc_sl_and_ind(ev, req, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, req):
                    chosen = (req, True, geom[0])

        elif mode == "T4_F5":
            if t2_sig is not None:
                seen.add(key)
                continue
            if rel == "FLAT" and ev.has_fvg and ev.entry_edge is not None:
                geom = _calc_sl_and_ind(ev, ev.entry_edge, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, ev.entry_edge):
                    chosen = (ev.entry_edge, True, geom[0])

        elif mode == "SCALP_T3_T4F6":
            if t2_sig is not None:
                chosen = t2_sig
            elif rel == "ALIGNED" and not ev.has_fvg:
                req = _smart_limit_entry(ev)
                geom = _calc_sl_and_ind(ev, req, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, req):
                    chosen = (req, True, geom[0])
            elif rel == "FLAT":
                req = ev.entry_edge if (ev.has_fvg and ev.entry_edge is not None) else _smart_limit_entry(ev)
                geom = _calc_sl_and_ind(ev, req, min_sl_pct)
                if geom is not None and geom[1] > 1.5 and _pd_ok(ev, req):
                    chosen = (req, True, geom[0])

        if chosen is not None:
            seen.add(key)
            req_px, is_lim, sl_px = chosen
            sl_pcts.append(100.0 * abs(req_px - sl_px) / req_px)
            out.append(SimSignal(ev.bar, ev.direction, float(req_px), is_lim, float(sl_px)))

    avg_sl_pct = float(np.mean(sl_pcts)) if sl_pcts else 0.0
    return out, avg_sl_pct


SCALP_VARIANTS = [
    ("T2_H4_SL25",            "H4", 0.0025, "T2"),
    ("T2_H1_SL25",            "H1", 0.0025, "T2"),
    ("T3_ONLY_H4_SL25",       "H4", 0.0025, "T3_ONLY"),
    ("T3_ONLY_H1_SL25",       "H1", 0.0025, "T3_ONLY"),
    ("T3_FLEX_H4_SL25",       "H4", 0.0025, "T3_FLEX"),
    ("T3_FLEX_H1_SL25",       "H1", 0.0025, "T3_FLEX"),
    ("T3_FLEX_H4_SL35",       "H4", 0.0035, "T3_FLEX"),
    ("T3_FLEX_H1_SL35",       "H1", 0.0035, "T3_FLEX"),
    ("T4_RAW_H4_SL25",        "H4", 0.0025, "T4_RAW"),
    ("T4_F6_H4_SL25",         "H4", 0.0025, "T4_F6"),
    ("T4_F6_H1_SL25",         "H1", 0.0025, "T4_F6"),
    ("T4_F5_H4_SL25",         "H4", 0.0025, "T4_F5"),
    ("SCALP_T3_T4F6_H4_SL25", "H4", 0.0025, "SCALP_T3_T4F6"),
    ("SCALP_T3_T4F6_H1_SL25", "H1", 0.0025, "SCALP_T3_T4F6"),
]

EXIT_MODES = [
    ("MAX_4H_RR15", "MAX_4H_EOD", 1.5),
    ("MAX_4H_RR20", "MAX_4H_EOD", 2.0),
    ("EOD_RR20",    "EOD_ONLY",   2.0),
]


def eval_asset_m5(sym: str, spec: AssetSpec, ny_only: bool) -> pd.DataFrame:
    df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec, "M5")
    assert df is not None, f"Failed loading {sym} M5"
    arrs = prep_sim_arrays(df)
    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(df) - 1

    evs = detect_m5_events(df, MT5_PROFILE, ny_only=ny_only)
    print(f"[M5 EVENTS] {sym}: bars={len(df):,}, raw_events={len(evs):,}")

    rows = []
    for em_lbl, cap_mode, rr in EXIT_MODES:
        for vname, htf_k, min_sl, tmode in SCALP_VARIANTS:
            sigs, avg_sl_pct = build_m5_signals(evs, htf_k, min_sl, tmode)
            tr_m = sim_eod_xau(arrs, hm, 5, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
            oo_m = sim_eod_xau(arrs, hm, 5, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
            rows.append({
                "Symbol": sym,
                "ExitMode": em_lbl,
                "Variant": vname,
                "SigCnt": len(sigs),
                "AvgSL%": avg_sl_pct,
                "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
            })
    return pd.DataFrame(rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_spec = replace(specs["USTEC"], comm_per_lot=7.0)

    df_xau = eval_asset_m5("XAUUSD", xau_spec, ny_only=False)
    df_nq = eval_asset_m5("USTEC", ustec_spec, ny_only=True)
    all_df = pd.concat([df_xau, df_nq], ignore_index=True)

    winners = all_df[all_df["BothPos"]].sort_values(by=["Symbol", "ALL_Net$"], ascending=[True, False])

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.3` LTF `M5` Scalp Ablasyon Raporu (`XAUUSD M5` & `USTEC M5`)",
        "",
        "> **Kurallar:** Sıfır lookahead, `%1.00` dinamik risk, gerçek tarihsel spread + broker kayması + `$7/lot` ECN komisyonu. Tüm varyantlarda FVG yoksa `F1+F3a` (`PDH–PDL %50` + `PDH/PDL → %50 OTE` Akıllı Limit) uygulanmıştır (`T4_RAW` hariç).",
        "",
    ]

    sec_idx = 1
    for sym, sub_df in [("XAUUSD", df_xau), ("USTEC", df_nq)]:
        sess_tag = "LON+NY" if sym == "XAUUSD" else "NY_ONLY"
        for em_lbl, _, _ in EXIT_MODES:
            lines.append(f"## {sec_idx}. `{sym} M5` (`{sess_tag}`) — `{em_lbl}`")
            lines.append(df_to_md(sub_df[sub_df["ExitMode"] == em_lbl]))
            lines.append("")
            sec_idx += 1

    lines.append(f"## {sec_idx}. Her İki Dönemde Pozitif (`BothPos == True`) Lider Tablosu")
    if winners.empty:
        lines.append("_Hiçbir M5 scalp varyantı hem TRAIN hem BLIND OOS döneminde pozitif kalamadı._")
    else:
        lines.append(df_to_md(winners))
    lines.append("")

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== BOTH-POSITIVE LEADERS ===")
    cols = ["Symbol", "ExitMode", "Variant", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$"]
    print(winners[cols].to_string(index=False) if not winners.empty else "None passed both TRAIN and BLIND OOS positive.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
