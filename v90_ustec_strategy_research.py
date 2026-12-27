# Tarih / Saat: 2026-12-11 17:34 (+03:00)
"""
V9.0 USTEC (NQ100) Independent Strategy & Session Backtest
Slices: USTEC M5, M15, M30 (2022-2026, TRAIN <= 2023-12-31, BLIND OOS >= 2024-01-01)
Zero lookahead, zero paid APIs, dual cost reporting:
  - Raw ($0 comm, $0 slip)
  - MT5 CFD ECN ($7.00/lot round-trip + spread + 0.50 pt slippage)
  - Low-Cost Prop / Futures ($1.50/lot round-trip + spread + 0.50 pt slippage)

Evaluates:
  - H1: V4 Flex NQ (W1_PDHL_WICK + Cash Open 09:30-12:30 NY + V8.8 M1a + Min SL 0.40%)
  - H2: NY Cash Open ORB15 / ORB30 (Close vs Retest, M5 & M15)
  - H3: Model #4 Cross-Check (Close vs FVG Edge, EOD vs UNL, RR 2.0/3.0, 0.5% vs 1.0%)
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402
from v84_xau_tier_tf_matrix import FlexTierEvent, _pd_ok, _smart_limit_geom, load_xau_all_tfs  # noqa: E402
from v86_pdhl_wick_sweep_research import detect_wick_events  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v90_ustec_strategy_report.md"

CASH_OPEN_PROFILE = replace(MT5_PROFILE, ny_win=(16 * 60 + 30, 19 * 60 + 30))


def _close_qual(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, idx: int, d: int) -> float:
    rng = max(float(h[idx] - l[idx]), 1e-9)
    return float(c[idx] - l[idx]) / rng if d == 1 else float(h[idx] - c[idx]) / rng


def build_nq_h1_signals(
    events: List[FlexTierEvent],
    arrs: dict,
    cfg_name: str,
    use_m1a: bool,
    min_sl_pct: float,
    fvg_wait_bars: int = 2,
) -> List[SimSignal]:
    out: List[SimSignal] = []
    seen = set()
    req_t12_pd = cfg_name == "T1_T2_PD"
    use_t3 = cfg_name in ("T1_T2_T3", "T1_T2_T3_T4")
    use_t4 = cfg_name == "T1_T2_T3_T4"

    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]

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

        if use_m1a:
            mss_bar = ev.bar - ev.bars_since_mss
            if _close_qual(o, h, l, c, mss_bar, ev.direction) < 0.60:
                continue

        if min_sl_pct > 0.0025:
            rd = max(abs(float(req) - float(slp)), float(req) * min_sl_pct)
            if float(req) <= 0.0 or (rd / float(req)) > 0.015:
                continue
            slp = float(req) - ev.direction * rd

        out.append(SimSignal(ev.bar, ev.direction, float(req), True, float(slp)))

    return out


def detect_orb_signals(
    df: pd.DataFrame,
    orb_mins: int,
    entry_mode: str,  # CLOSE | RETEST
    use_m1a: bool,
) -> List[SimSignal]:
    n = len(df)
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)

    dt = pd.DatetimeIndex(df["time"])
    wd = dt.day_of_week.values
    hm_arr = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    day_nums = (dt.year.values * 10000 + dt.month.values * 100 + dt.day.values).astype(np.int32)

    orb_s0 = 16 * 60 + 30
    orb_s1 = orb_s0 + orb_mins
    trd_s0 = orb_s1
    trd_s1 = 19 * 60  # 12:00 NY

    cur_day = -1
    orb_h, orb_l = math.nan, math.nan
    fired_today = False
    sigs: List[SimSignal] = []

    for i in range(20, n - 2):
        d_num = int(day_nums[i])
        hm = int(hm_arr[i])

        if d_num != cur_day:
            cur_day = d_num
            orb_h, orb_l = math.nan, math.nan
            fired_today = False

        if wd[i] >= 5:
            continue

        if orb_s0 <= hm < orb_s1:
            hi, lo = float(h[i]), float(l[i])
            orb_h = hi if math.isnan(orb_h) else max(orb_h, hi)
            orb_l = lo if math.isnan(orb_l) else min(orb_l, lo)
            continue

        if fired_today or math.isnan(orb_h) or math.isnan(orb_l):
            continue
        if not (trd_s0 <= hm < trd_s1):
            continue

        cl = float(c[i])
        d_dir = 1 if cl > orb_h else (-1 if cl < orb_l else 0)
        if d_dir == 0:
            continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
        if _relation(d_dir, h4_b) == "COUNTER":
            fired_today = True
            continue

        if use_m1a and _close_qual(o, h, l, c, i, d_dir) < 0.60:
            continue

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
            continue

        if entry_mode == "CLOSE":
            is_limit = False
            req = cl
        else:
            is_limit = True
            if d_dir == 1:
                has_fvg = float(l[i]) > float(h[i - 2])
                req = min(float(l[i]), orb_h) if has_fvg else orb_h
            else:
                has_fvg = float(l[i - 2]) > float(h[i])
                req = max(float(h[i]), orb_l) if has_fvg else orb_l

        raw_sl = orb_l if d_dir == 1 else orb_h
        rd = max(abs(req - raw_sl), max(1.0 * a, req * 0.0035))
        if req <= 0.0 or (rd / req) > 0.015:
            fired_today = True
            continue

        sl_px = req - d_dir * rd
        fired_today = True
        sigs.append(SimSignal(i, d_dir, float(req), is_limit, float(sl_px)))

    return sigs


def build_model4_signals(events: List[FlexTierEvent], arrs: dict, is_limit: bool, use_m1a: bool) -> List[SimSignal]:
    out: List[SimSignal] = []
    seen = set()
    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]
    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or not ev.in_sess:
            continue
        if ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.entry_edge is not None:
            seen.add(key)
            if use_m1a:
                mss_bar = ev.bar - ev.bars_since_mss
                if _close_qual(o, h, l, c, mss_bar, ev.direction) < 0.60:
                    continue
            req = float(ev.entry_edge) if is_limit else float(ev.entry_close)
            slp = float(ev.sl_px)
            if not is_limit:
                rd = max(abs(req - float(ev.raw_sl)), max(0.60 * ev.atr, req * 0.0025))
                if req <= 0 or (rd / req) > 0.015:
                    continue
                slp = req - ev.direction * rd
            out.append(SimSignal(ev.bar, ev.direction, req, is_limit, slp))
    return out


def eval_dual_cost(
    arrs: dict,
    hm: np.ndarray,
    bar_mins: int,
    sigs: List[SimSignal],
    rr: float,
    cap_mode: str,
    spec_ecn: AssetSpec,
    spec_low: AssetSpec,
    risk_pct: float,
    tr_end: int,
    max_idx: int,
) -> dict:
    tr_ecn = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_ecn, risk_pct, 0, tr_end)
    oo_ecn = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_ecn, risk_pct, tr_end + 1, max_idx)
    tr_low = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_low, risk_pct, 0, tr_end)
    oo_low = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_low, risk_pct, tr_end + 1, max_idx)
    return {
        "SigCnt": len(sigs),
        "TR_N": tr_ecn["N"],
        "TR_Win%": tr_ecn["Win%"],
        "TR_Raw$": tr_ecn["Raw$"],
        "TR_ECN$": tr_ecn["Net$"],
        "TR_Low$": tr_low["Net$"],
        "TR_PF_ECN": tr_ecn["PF"],
        "TR_PF_Low": tr_low["PF"],
        "TR_DD_ECN%": tr_ecn["MaxDD%"],
        "OOS_N": oo_ecn["N"],
        "OOS_Win%": oo_ecn["Win%"],
        "OOS_Raw$": oo_ecn["Raw$"],
        "OOS_ECN$": oo_ecn["Net$"],
        "OOS_Low$": oo_low["Net$"],
        "OOS_PF_ECN": oo_ecn["PF"],
        "OOS_PF_Low": oo_low["PF"],
        "OOS_DD_ECN%": oo_ecn["MaxDD%"],
        "ALL_Raw$": tr_ecn["Raw$"] + oo_ecn["Raw$"],
        "ALL_ECN$": tr_ecn["Net$"] + oo_ecn["Net$"],
        "ALL_Low$": tr_low["Net$"] + oo_low["Net$"],
        "MaxDD_ECN%": max(tr_ecn["MaxDD%"], oo_ecn["MaxDD%"]),
        "MaxDD_Low%": max(tr_low["MaxDD%"], oo_low["MaxDD%"]),
        "BothPos_ECN": bool(tr_ecn["Net$"] > 0 and oo_ecn["Net$"] > 0),
        "BothPos_Low": bool(tr_low["Net$"] > 0 and oo_low["Net$"] > 0),
    }


def yearly_breakdown(
    df: pd.DataFrame,
    arrs: dict,
    hm: np.ndarray,
    bar_mins: int,
    sigs: List[SimSignal],
    rr: float,
    cap_mode: str,
    spec_ecn: AssetSpec,
    spec_low: AssetSpec,
    risk_pct: float,
) -> dict:
    years = pd.DatetimeIndex(df["time"]).year.values
    out: Dict[str, object] = {}
    pos_ecn, pos_low, total_yrs = 0, 0, 0
    for yr in (2022, 2023, 2024, 2025, 2026):
        idxs = np.where(years == yr)[0]
        if len(idxs) == 0:
            continue
        s_i, e_i = int(idxs[0]), int(idxs[-1])
        m_ecn = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_ecn, risk_pct, s_i, e_i)
        m_low = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec_low, risk_pct, s_i, e_i)
        out[f"{yr}_ECN"] = round(float(m_ecn["Net$"]), 1)
        out[f"{yr}_Low"] = round(float(m_low["Net$"]), 1)
        total_yrs += 1
        if m_ecn["Net$"] > 0:
            pos_ecn += 1
        if m_low["Net$"] > 0:
            pos_low += 1
    out["PosYrs_ECN"] = f"{pos_ecn}/{total_yrs}"
    out["PosYrs_Low"] = f"{pos_low}/{total_yrs}"
    return out


def prep_frame(df: pd.DataFrame) -> tuple[dict, np.ndarray, int, int]:
    arrs = prep_sim_arrays(df)
    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    return arrs, hm, tr_end, len(df) - 1


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec_ecn = replace(specs["USTEC"], comm_per_lot=7.0)
    spec_low = replace(specs["USTEC"], comm_per_lot=1.5)

    spx_exists = any((DEFAULT_DATA_DIR / f"{sym}_M5.csv").exists() for sym in ("SPX500", "US500", "SP500"))

    nq_m5 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec_ecn, "M5")
    nq_m15 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec_ecn, "M15")
    assert nq_m5 is not None and nq_m15 is not None, "Failed loading USTEC M5/M15"
    nq_m30 = load_xau_all_tfs(DEFAULT_DATA_DIR, spec_ecn)["M30"]

    frames = {"M5": nq_m5, "M15": nq_m15, "M30": nq_m30}
    prepped = {k: prep_frame(v) for k, v in frames.items()}

    sig_registry: Dict[tuple, tuple[List[SimSignal], float, str, float]] = {}

    # ── H1: V4 Flex NQ (W1_PDHL_WICK + Cash Open + M1a + SL Shield) ─────────────────────────────────
    h1_variants = [
        ("H1_BASE", MT5_PROFILE, False, 0.0025),
        ("H1a_CASH_OPEN", CASH_OPEN_PROFILE, False, 0.0025),
        ("H1b_CASH_M1a", CASH_OPEN_PROFILE, True, 0.0025),
        ("H1c_CASH_M1a_SL40", CASH_OPEN_PROFILE, True, 0.0040),
        ("H1d_NY_M1a", MT5_PROFILE, True, 0.0025),
        ("H1e_NY_M1a_SL40", MT5_PROFILE, True, 0.0040),
    ]
    h1_rows = []
    for tf_name, bar_mins in [("M15", 15), ("M30", 30)]:
        df = frames[tf_name]
        arrs, hm, tr_end, max_idx = prepped[tf_name]
        ev_cache = {
            "MT5": detect_wick_events(df, MT5_PROFILE, ny_only=True, sweep_mode="W1_PDHL_WICK"),
            "CASH": detect_wick_events(df, CASH_OPEN_PROFILE, ny_only=True, sweep_mode="W1_PDHL_WICK"),
        }
        for v_name, prof, use_m1a, min_sl in h1_variants:
            evs = ev_cache["MT5"] if prof is MT5_PROFILE else ev_cache["CASH"]
            for cfg in ("T1_T2_PD", "T1_T2_T3"):
                sigs = build_nq_h1_signals(evs, arrs, cfg, use_m1a, min_sl)
                for cap_mode in ("EOD_ONLY", "MAX_4H_EOD"):
                    m = eval_dual_cost(arrs, hm, bar_mins, sigs, 2.0, cap_mode, spec_ecn, spec_low, 0.010, tr_end, max_idx)
                    label = f"{v_name}_{cfg}_{cap_mode}"
                    h1_rows.append({"Hyp": "H1_FLEX", "TF": tf_name, "Config": cfg, "Cap": cap_mode, "Variant": v_name, **m})
                    sig_registry[("H1_FLEX", tf_name, label)] = (sigs, 2.0, cap_mode, 0.010)

    df_h1 = pd.DataFrame(h1_rows)

    # Mandatory V8.6 anchors on USTEC M15
    a_t3 = df_h1[(df_h1["TF"] == "M15") & (df_h1["Variant"] == "H1_BASE") & (df_h1["Config"] == "T1_T2_T3") & (df_h1["Cap"] == "EOD_ONLY")].iloc[0]
    a_pd = df_h1[(df_h1["TF"] == "M15") & (df_h1["Variant"] == "H1_BASE") & (df_h1["Config"] == "T1_T2_PD") & (df_h1["Cap"] == "EOD_ONLY")].iloc[0]
    assert abs(a_t3["TR_ECN$"] - (-835.57)) <= 0.15 and abs(a_t3["OOS_ECN$"] - 666.23) <= 0.15, f"Anchor T3 mismatch: {a_t3}"
    assert abs(a_pd["TR_ECN$"] - (-210.11)) <= 0.15 and abs(a_pd["OOS_ECN$"] - 485.03) <= 0.15, f"Anchor PD mismatch: {a_pd}"
    print(f"[ANCHOR OK] USTEC M15 W1 T1_T2_T3 EOD: TR={a_t3['TR_ECN$']:.2f}, OOS={a_t3['OOS_ECN$']:.2f}")
    print(f"[ANCHOR OK] USTEC M15 W1 T1_T2_PD EOD: TR={a_pd['TR_ECN$']:.2f}, OOS={a_pd['OOS_ECN$']:.2f}")

    # ── H2: NY Cash Open ORB15 / ORB30 (M5 & M15) ──────────────────────────────────────────────────
    h2_rows = []
    for tf_name, bar_mins in [("M5", 5), ("M15", 15)]:
        df = frames[tf_name]
        arrs, hm, tr_end, max_idx = prepped[tf_name]
        for orb_m in (15, 30):
            for ent_m in ("CLOSE", "RETEST"):
                for use_m1a in (True, False):
                    if not use_m1a and ent_m == "RETEST":
                        continue
                    sigs = detect_orb_signals(df, orb_m, ent_m, use_m1a)
                    for rr in (1.5, 2.0):
                        if not use_m1a and rr != 2.0:
                            continue
                        v_lbl = f"ORB{orb_m}_{ent_m}_RR{int(rr*10)}_{'M1a' if use_m1a else 'NOM1a'}"
                        m = eval_dual_cost(arrs, hm, bar_mins, sigs, rr, "EOD_ONLY", spec_ecn, spec_low, 0.010, tr_end, max_idx)
                        h2_rows.append({"Hyp": "H2_ORB", "TF": tf_name, "Variant": v_lbl, "Config": f"ORB{orb_m}", "Cap": "EOD_ONLY", **m})
                        sig_registry[("H2_ORB", tf_name, v_lbl)] = (sigs, rr, "EOD_ONLY", 0.010)
    df_h2 = pd.DataFrame(h2_rows)

    # ── H3: Model #4 Cross-Check (USTEC M15, B0_BASE, 4H Strict, FVG) ───────────────────────────────
    h3_rows = []
    arrs15, hm15, tr15, mx15 = prepped["M15"]
    evs_m4 = detect_wick_events(frames["M15"], MT5_PROFILE, ny_only=True, sweep_mode="B0_BASE")
    for is_lim in (False, True):
        for use_m1a in (False, True):
            sigs = build_model4_signals(evs_m4, arrs15, is_lim, use_m1a)
            for cap_mode in ("EOD_ONLY", "UNLIMITED"):
                for rr in (2.0, 3.0):
                    for risk_pct in (0.005, 0.010):
                        v_lbl = f"{'EDGE' if is_lim else 'CLOSE'}_{cap_mode}_RR{int(rr*10)}_{'M1a' if use_m1a else 'BASE'}_R{int(risk_pct*1000)}"
                        m = eval_dual_cost(arrs15, hm15, 15, sigs, rr, cap_mode, spec_ecn, spec_low, risk_pct, tr15, mx15)
                        h3_rows.append({"Hyp": "H3_M4", "TF": "M15", "Variant": v_lbl, "Config": f"R={risk_pct*100:.1f}%", "Cap": cap_mode, **m})
                        sig_registry[("H3_M4", "M15", v_lbl)] = (sigs, rr, cap_mode, risk_pct)
    df_h3 = pd.DataFrame(h3_rows)

    # ── Summary & BothPos Filtering ─────────────────────────────────────────────────────────────────
    common_cols = ["Hyp", "TF", "Variant", "Config", "Cap", "SigCnt", "TR_N", "TR_Win%", "TR_Raw$", "TR_ECN$", "TR_Low$", "TR_PF_ECN", "TR_PF_Low", "TR_DD_ECN%", "OOS_N", "OOS_Win%", "OOS_Raw$", "OOS_ECN$", "OOS_Low$", "OOS_PF_ECN", "OOS_PF_Low", "OOS_DD_ECN%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_ECN%", "BothPos_ECN", "BothPos_Low"]
    all_df = pd.concat([df_h1[common_cols], df_h2[common_cols], df_h3[common_cols]], ignore_index=True)

    pass_ecn = all_df[all_df["BothPos_ECN"]].sort_values("ALL_ECN$", ascending=False)
    pass_low = all_df[all_df["BothPos_Low"]].sort_values("ALL_Low$", ascending=False)

    # Yearly breakdown for top candidates (prefer ECN winners, then top Low-Cost winners per Hyp)
    picked_keys = []
    for _, r in pass_ecn.head(4).iterrows():
        k = (r["Hyp"], r["TF"], r["Variant"] if r["Hyp"] != "H1_FLEX" else f"{r['Variant']}_{r['Config']}_{r['Cap']}")
        if k not in picked_keys:
            picked_keys.append(k)
    for hyp in ("H1_FLEX", "H2_ORB", "H3_M4"):
        sub_h = pass_low[pass_low["Hyp"] == hyp].head(2)
        if sub_h.empty:
            sub_h = all_df[all_df["Hyp"] == hyp].sort_values("ALL_Low$", ascending=False).head(2)
        for _, r in sub_h.iterrows():
            k = (r["Hyp"], r["TF"], r["Variant"] if r["Hyp"] != "H1_FLEX" else f"{r['Variant']}_{r['Config']}_{r['Cap']}")
            if k not in picked_keys:
                picked_keys.append(k)

    yr_rows = []
    for k in picked_keys:
        hyp, tf_name, lbl = k
        sigs, rr, cap_m, r_pct = sig_registry[k]
        arrs, hm, _, _ = prepped[tf_name]
        yb = yearly_breakdown(frames[tf_name], arrs, hm, {"M5": 5, "M15": 15, "M30": 30}[tf_name], sigs, rr, cap_m, spec_ecn, spec_low, r_pct)
        yr_rows.append({"Hyp": hyp, "TF": tf_name, "Model": lbl, **yb})
    df_yr = pd.DataFrame(yr_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V9.0` `USTEC (NQ100)` Bağımsız Strateji & Seans Backtest Raporu",
        "",
        f"> **Veri & Maliyet:** `USTEC` (`2022–2026`, `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`). `SPX500/US500` yerel veri: `{'Mevcut' if spx_exists else 'Yok (H4 atlandı)'}`. Üçlü maliyet: `Raw ($0)`, `MT5 CFD ECN ($7/lot + spread + 0.50 pt kayma)`, `Low-Cost Prop/Futures ($1.50/lot + spread + 0.50 pt kayma)`.",
        "",
        "## 1. `V8.6` Çapa Doğrulama",
        f"- `USTEC M15 W1_PDHL_WICK T1_T2_T3 EOD RR2.0` (`$7/lot`): `TR = {a_t3['TR_ECN$']:.2f}`, `OOS = {a_t3['OOS_ECN$']:.2f}`",
        f"- `USTEC M15 W1_PDHL_WICK T1_T2_PD EOD RR2.0` (`$7/lot`): `TR = {a_pd['TR_ECN$']:.2f}`, `OOS = {a_pd['OOS_ECN$']:.2f}`",
        "",
        "## 2A. `BothPos_ECN` Geçenler (`MT5 $7/lot` Hem `TRAIN` Hem `OOS` Pozitif)",
        df_to_md(pass_ecn) if not pass_ecn.empty else "_MT5 `$7/lot` ECN altında hem TRAIN hem OOS pozitif geçen varyant çıkmadı._",
        "",
        "## 2B. `BothPos_Low` Geçenler (`Low-Cost $1.50/lot` Hem `TRAIN` Hem `OOS` Pozitif — İlk 20)",
        df_to_md(pass_low.head(20)) if not pass_low.empty else "_Low-Cost altında da TRAIN+OOS pozitif geçen varyant çıkmadı._",
        "",
        "## 3. Hipotez 1 — `V4 Flex NQ` (`W1 + Cash Open + M1a + MinSL %0.40`, `M15` & `M30`)",
        df_to_md(df_h1),
        "",
        "## 4. Hipotez 2 — `NY Cash Open ORB15 / ORB30` (`M5` & `M15`)",
        df_to_md(df_h2),
        "",
        "## 5. Hipotez 3 — `Model #4` Çapraz Doğrulama (`M15`, `Close` vs `FVG Edge`)",
        df_to_md(df_h3),
        "",
        "## 6. Öne Çıkan Modellerin Yıllık (`2022–2026`) Kâr Kırılımı",
        df_to_md(df_yr),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== BothPos_ECN ($7/lot) ===")
    s_cols = ["Hyp", "TF", "Variant", "Config", "Cap", "TR_N", "TR_Raw$", "TR_ECN$", "TR_Low$", "OOS_N", "OOS_Raw$", "OOS_ECN$", "OOS_Low$", "ALL_ECN$", "ALL_Low$", "MaxDD_ECN%"]
    print(pass_ecn[s_cols].head(12).to_string(index=False) if not pass_ecn.empty else "NONE")
    print("\n=== TOP 12 BothPos_Low ($1.50/lot) ===")
    print(pass_low[s_cols].head(12).to_string(index=False) if not pass_low.empty else "NONE")
    print("\n=== YEARLY BREAKDOWN ===")
    print(df_yr.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
