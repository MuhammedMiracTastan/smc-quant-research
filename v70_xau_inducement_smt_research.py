# Tarih / Saat: 2026-12-03 16:50 (+03:00)
"""
XAUUSD Focused Ablation (V7.0):
  1. Untouched PDH/PDL Magnet Guard (Inducement Guard)
     Blocks early SHORT setups when untouched PDH sits above SL (0.5R, 1.0R, 1.5R, ANY_ABOVE_SL),
     and LONG setups when untouched PDL sits below SL.
  2. SMT (A+ 5/6) Filter on XAUUSD
     Uses zero-lookahead pivot SMT against EURUSD (57.6% DXY proxy in v6_data/; XAGUSD not in v6_data/).
  3. Bonus Gold-Native Filters
     4H Discount/Premium midpoint alignment & PDH/PDL-Sweep-only vs Session-Sweep-only.

Strict Zero-Lookahead & Realistic MT5 Costs ($0 Raw + $7/lot ECN + bar spread + slippage, 0.5% risk = $50):
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : 2024-01-01 .. 2026-12-31
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import (  # noqa: E402
    MT5_PROFILE,
    SessionProfile,
    V36Signal,
    calc_stats,
    simulate_unified,
)
from v69_nq_xau_htf_bias_research import (  # noqa: E402
    _bias_val,
    _relation,
    load_nq_xau_ltf_htf,
)

REPORT_PATH = SCRIPT_DIR / "v70_xau_inducement_smt_report.md"


@dataclass
class XauCandidate:
    sig: V36Signal
    rel_4h: str
    magnet_dist_r: float
    untouched_magnet: bool
    has_smt: bool
    swept_pdhl: bool
    in_dp: bool


def load_xau_with_eu_and_mid(
    data_dir: Path, xau_spec: AssetSpec, ltf: str
) -> pd.DataFrame:
    df = load_nq_xau_ltf_htf(data_dir, xau_spec, ltf)
    if df is None or df.empty:
        raise RuntimeError(f"Failed to load XAUUSD {ltf}")

    # Causal 4H 20-bar midpoint (matching Pine chk_htfMid = 0.5 * (highest(high,20)[1] + lowest(low,20)[1]))
    h4 = pd.read_csv(data_dir / "XAUUSD_H4.csv")
    h4["time"] = pd.to_datetime(h4["time"], format="%Y.%m.%d %H:%M")
    h4.sort_values("time", inplace=True)
    h4.drop_duplicates("time", inplace=True)
    h4["h4_hi20"] = h4["high"].rolling(20).max()
    h4["h4_lo20"] = h4["low"].rolling(20).min()
    h4["h4_mid"] = 0.5 * (h4["h4_hi20"] + h4["h4_lo20"])
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_mid_feat = h4[["h4_close_time", "h4_mid"]].dropna()
    df = pd.merge_asof(df, h4_mid_feat, left_on="time", right_on="h4_close_time", direction="backward")

    # Align EURUSD M5/M15 causally on matching MT5 timestamps for zero-repaint SMT
    eu = pd.read_csv(data_dir / "EURUSD_M5.csv")
    eu["time"] = pd.to_datetime(eu["time"], format="%Y.%m.%d %H:%M")
    eu.sort_values("time", inplace=True)
    eu.drop_duplicates("time", inplace=True)
    if ltf == "M15":
        eu = (
            eu.set_index("time")
            .resample("15min", label="left", closed="left")
            .agg(eu_high=("high", "max"), eu_low=("low", "min"))
            .dropna()
            .reset_index()
        )
    else:
        eu = eu[["time", "high", "low"]].rename(columns={"high": "eu_high", "low": "eu_low"})

    df = pd.merge_asof(df, eu.sort_values("time"), on="time", direction="backward")
    df.dropna(subset=["h4_mid", "eu_high", "eu_low"], inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df


def compute_smt_arrays(
    h: np.ndarray,
    l: np.ndarray,
    eu_h: np.ndarray,
    eu_l: np.ndarray,
    piv_len: int = 3,
    tol_bars: int = 2,
) -> Tuple[np.ndarray, np.ndarray]:
    """Exact causal mirror of Pine V4 Lite zero-repaint pivot SMT (EURUSD proxy)."""
    n = len(h)
    last_dir = np.zeros(n, dtype=np.int8)
    last_bar = np.full(n, -999, dtype=np.int32)

    prev_hi, prev_corr_hi, prev_h_bar = np.nan, np.nan, -999
    prev_lo, prev_corr_lo, prev_l_bar = np.nan, np.nan, -999
    cur_dir, cur_bar = 0, -999

    k_start = max(0, piv_len - tol_bars)
    k_end = piv_len + tol_bars

    for i in range(piv_len + tol_bars + 1, n):
        piv_b = i - piv_len
        ph_cand = h[piv_b]
        # TradingView ta.pivothigh(high, 3, 3): strict left, <= right
        if np.all(h[piv_b - piv_len : piv_b] < ph_cand) and np.all(h[piv_b + 1 : piv_b + piv_len + 1] <= ph_cand):
            corr_hi = float(np.max(eu_h[i - k_end : i - k_start + 1]))
            if not np.isnan(prev_hi) and not np.isnan(prev_corr_hi) and (piv_b - prev_h_bar) <= 80:
                if (ph_cand > prev_hi and corr_hi < prev_corr_hi) or (ph_cand < prev_hi and corr_hi > prev_corr_hi):
                    cur_dir = -1
                    cur_bar = piv_b
            prev_hi, prev_corr_hi, prev_h_bar = ph_cand, corr_hi, piv_b

        pl_cand = l[piv_b]
        if np.all(l[piv_b - piv_len : piv_b] > pl_cand) and np.all(l[piv_b + 1 : piv_b + piv_len + 1] >= pl_cand):
            corr_lo = float(np.min(eu_l[i - k_end : i - k_start + 1]))
            if not np.isnan(prev_lo) and not np.isnan(prev_corr_lo) and (piv_b - prev_l_bar) <= 80:
                if (pl_cand < prev_lo and corr_lo > prev_corr_lo) or (pl_cand > prev_lo and corr_lo < prev_corr_lo):
                    cur_dir = 1
                    cur_bar = piv_b
            prev_lo, prev_corr_lo, prev_l_bar = pl_cand, corr_lo, piv_b

        last_dir[i] = cur_dir
        last_bar[i] = cur_bar

    return last_dir, last_bar


def detect_xau_candidates(
    df: pd.DataFrame,
    prof: SessionProfile,
    session_mode: str,
    valid_bars: int = 12,
    mss_len: int = 6,
    max_sl_pct: float = 0.015,
) -> List[XauCandidate]:
    n = len(df)
    times = df["time"].values
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h4_mid = df["h4_mid"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)
    eu_h = df["eu_high"].values.astype(np.float64)
    eu_l = df["eu_low"].values.astype(np.float64)

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    swp_lo_win = pd.Series(l).rolling(valid_bars).min().values
    swp_hi_win = pd.Series(h).rolling(valid_bars).max().values
    smt_dir, smt_bar = compute_smt_arrays(h, l, eu_h, eu_l, piv_len=3, tol_bars=2)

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
    bull_swp_pdhl, bear_swp_pdhl = False, False
    last_bull_alert, last_bear_alert = -999, -999

    cands: List[XauCandidate] = []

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

        if c[i] > o[i] and (c[i] - o[i]) >= a * 0.25 and any(l[i] < lv and c[i] > lv for lv in lo_lvs):
            bull_swp_bar = i
            bull_swp_low = l[i]
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = np.nan
            bull_swp_pdhl = bool(l[i] < pdl[i] and c[i] > pdl[i])

        if c[i] < o[i] and (o[i] - c[i]) >= a * 0.25 and any(h[i] > lv and c[i] < lv for lv in hi_lvs):
            bear_swp_bar = i
            bear_swp_high = h[i]
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = np.nan
            bear_swp_pdhl = bool(h[i] > pdh[i] and c[i] < pdh[i])

        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar < bull_swp_bar:
            if c[i] > o[i] and abs(c[i] - o[i]) >= a * 0.35 and c[i] > mss_hi[i]:
                bull_shift_bar = i

        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar < bear_swp_bar:
            if c[i] < o[i] and abs(c[i] - o[i]) >= a * 0.35 and c[i] < mss_lo[i]:
                bear_shift_bar = i

        c_bull_gap = l[i] - h[i - 2]
        c_bear_gap = l[i - 2] - h[i]
        if (i - bull_swp_bar) <= valid_bars and c[i] > o[i] and c_bull_gap >= a * 0.30:
            bull_fvg_bar = i
            bull_fvg_top = l[i]
        if (i - bear_swp_bar) <= valid_bars and c[i] < o[i] and c_bear_gap >= a * 0.30:
            bear_fvg_bar = i
            bear_fvg_bot = h[i]

        in_ny = prof.ny_win[0] <= hm < prof.ny_win[1]
        in_lon = prof.lon_win[0] <= hm < prof.lon_win[1]
        c2_sess = in_ny if session_mode == "NY_ONLY" else (in_ny or in_lon)
        if not c2_sess:
            continue

        bull_c3 = (i - bull_swp_bar) <= valid_bars
        bear_c3 = (i - bear_swp_bar) <= valid_bars
        bull_ready = bull_c3 and bull_shift_bar >= bull_swp_bar and bull_fvg_bar >= bull_swp_bar
        bear_ready = bear_c3 and bear_shift_bar >= bear_swp_bar and bear_fvg_bar >= bear_swp_bar
        if not bull_ready and not bear_ready:
            continue

        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        pdl_untouched = day_lo > pdl[i]
        pdh_untouched = day_hi < pdh[i]

        if bull_ready and bull_swp_bar != last_bull_alert:
            last_bull_alert = bull_swp_bar
            e_edge = min(bull_fvg_top, c[i]) if not np.isnan(bull_fvg_top) else c[i]
            swp_anchor = min(bull_swp_low, swp_lo_win[i]) if not np.isnan(bull_swp_low) else swp_lo_win[i]
            raw_sl = swp_anchor - 0.15 * a
            risk_dist = max(e_edge - raw_sl, max(0.60 * a, e_edge * 0.0025))
            sl_px = e_edge - risk_dist
            if (e_edge > 0) and (risk_dist / e_edge <= max_sl_pct):
                untouched = bool(pdl_untouched and pdl[i] < sl_px)
                mag_r = float((sl_px - pdl[i]) / risk_dist) if untouched else float("inf")
                has_smt = bool(smt_dir[i] == 1 and (i - int(smt_bar[i])) <= (valid_bars * 2))
                cands.append(XauCandidate(
                    sig=V36Signal(i, pd.Timestamp(times[i]), 1, e_edge, c[i], sl_px),
                    rel_4h=_relation(1, h4_b),
                    magnet_dist_r=mag_r,
                    untouched_magnet=untouched,
                    has_smt=has_smt,
                    swept_pdhl=bull_swp_pdhl,
                    in_dp=bool(c[i] <= h4_mid[i]),
                ))
        elif bear_ready and bear_swp_bar != last_bear_alert:
            last_bear_alert = bear_swp_bar
            e_edge = max(bear_fvg_bot, c[i]) if not np.isnan(bear_fvg_bot) else c[i]
            swp_anchor = max(bear_swp_high, swp_hi_win[i]) if not np.isnan(bear_swp_high) else swp_hi_win[i]
            raw_sl = swp_anchor + 0.15 * a
            risk_dist = max(raw_sl - e_edge, max(0.60 * a, e_edge * 0.0025))
            sl_px = e_edge + risk_dist
            if (e_edge > 0) and (risk_dist / e_edge <= max_sl_pct):
                untouched = bool(pdh_untouched and pdh[i] > sl_px)
                mag_r = float((pdh[i] - sl_px) / risk_dist) if untouched else float("inf")
                has_smt = bool(smt_dir[i] == -1 and (i - int(smt_bar[i])) <= (valid_bars * 2))
                cands.append(XauCandidate(
                    sig=V36Signal(i, pd.Timestamp(times[i]), -1, e_edge, c[i], sl_px),
                    rel_4h=_relation(-1, h4_b),
                    magnet_dist_r=mag_r,
                    untouched_magnet=untouched,
                    has_smt=has_smt,
                    swept_pdhl=bear_swp_pdhl,
                    in_dp=bool(c[i] >= h4_mid[i]),
                ))

    return cands


FILTERS: Dict[str, Callable[[XauCandidate], bool]] = {
    "BASE_NO_FILTER": lambda x: True,
    "IND_GUARD_0.5R": lambda x: x.magnet_dist_r > 0.5,
    "IND_GUARD_1.0R": lambda x: x.magnet_dist_r > 1.0,
    "IND_GUARD_1.5R": lambda x: x.magnet_dist_r > 1.5,
    "IND_GUARD_ANY_SL": lambda x: not x.untouched_magnet,
    "SMT_EUR_ONLY": lambda x: x.has_smt,
    "GUARD_1.0R_AND_SMT": lambda x: (x.magnet_dist_r > 1.0) and x.has_smt,
    "GOLD_DISCOUNT_PREM": lambda x: x.in_dp,
    "PDHL_SWEEP_ONLY": lambda x: x.swept_pdhl,
}

FORENSIC_SLICES: Dict[str, Callable[[XauCandidate], bool]] = {
    "ONLY_BLOCKED_IND_1.0R": lambda x: x.magnet_dist_r <= 1.0,
    "ONLY_KEPT_IND_1.0R": lambda x: x.magnet_dist_r > 1.0,
    "ONLY_BLOCKED_IND_ANY": lambda x: x.untouched_magnet,
    "ONLY_KEPT_IND_ANY": lambda x: not x.untouched_magnet,
    "ONLY_WITH_SMT": lambda x: x.has_smt,
    "ONLY_WITHOUT_SMT": lambda x: not x.has_smt,
    "ONLY_PDHL_SWEEP": lambda x: x.swept_pdhl,
    "ONLY_SESSION_SWEEP": lambda x: not x.swept_pdhl,
}


def run_slice(
    df: pd.DataFrame,
    cands: List[XauCandidate],
    pred: Callable[[XauCandidate], bool],
    entry_mode: str,
    exit_mode: str,
    spec: AssetSpec,
) -> Tuple[dict, dict]:
    sigs = [x.sig for x in cands if pred(x)]
    tr_df = simulate_unified(df, sigs, entry_mode, exit_mode, False, spec)
    tr_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "TRAIN"])
    oo_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "BLIND_OOS"])
    return tr_m, oo_m


def main() -> int:
    all_specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = all_specs["XAUUSD"]

    tfs = ["M5", "M15"]
    sessions = ["LON+NY", "NY_ONLY"]
    htf_gates = {
        "STRICT_HTF": ("ALIGNED",),
        "NO_COUNTER_HTF": ("ALIGNED", "FLAT"),
    }
    entry_exits = [
        ("FVG_EDGE", "PARTIAL_2R_3R"),
        ("FVG_EDGE", "RR25_NOBE"),
        ("FVG_EDGE", "RR30_NOBE"),
        ("CONFIRM_CLOSE", "RR25_NOBE"),
    ]

    ablation_rows: List[dict] = []
    forensic_rows: List[dict] = []

    for ltf in tfs:
        df = load_xau_with_eu_and_mid(DEFAULT_DATA_DIR, xau_spec, ltf)
        print(f"[LOAD] XAUUSD {ltf} + EURUSD SMT: {len(df):,} bars ({df['time'].iloc[0]} -> {df['time'].iloc[-1]})")

        for sess in sessions:
            all_cands = detect_xau_candidates(df, MT5_PROFILE, sess)
            for gate_name, allowed_rels in htf_gates.items():
                gated = [x for x in all_cands if x.rel_4h in allowed_rels]
                n_tot = len(gated)
                n_ind1 = sum(1 for x in gated if x.magnet_dist_r <= 1.0)
                n_ind_any = sum(1 for x in gated if x.untouched_magnet)
                n_smt = sum(1 for x in gated if x.has_smt)
                print(f"  [XAUUSD {ltf} {sess} {gate_name}] n={n_tot}, IND<=1R={n_ind1}, IND_ANY={n_ind_any}, SMT={n_smt}")

                for em, xm in entry_exits:
                    for fname, fpred in FILTERS.items():
                        tr_m, oo_m = run_slice(df, gated, fpred, em, xm, xau_spec)
                        ablation_rows.append({
                            "TF": ltf, "Session": sess, "HTF_Gate": gate_name,
                            "Entry": em, "Exit": xm, "Filter": fname,
                            "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"],
                            "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                            "TR_PF": tr_m["PF"], "TR_DD%": tr_m["DD%"],
                            "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"],
                            "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                            "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["DD%"],
                            "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        })

                for em, xm in (("FVG_EDGE", "PARTIAL_2R_3R"), ("FVG_EDGE", "RR25_NOBE")):
                    for sname, spred in FORENSIC_SLICES.items():
                        tr_m, oo_m = run_slice(df, gated, spred, em, xm, xau_spec)
                        forensic_rows.append({
                            "TF": ltf, "Session": sess, "HTF_Gate": gate_name,
                            "Entry_Exit": f"{em}+{xm}", "Slice": sname,
                            "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"],
                            "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"],
                            "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"],
                            "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"],
                            "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        })

    ab_df = pd.DataFrame(ablation_rows)
    for_df = pd.DataFrame(forensic_rows)

    # Aggregated summaries per HTF_Gate x Filter
    sum_rows: List[dict] = []
    for (gate_name, fname), grp in ab_df.groupby(["HTF_Gate", "Filter"]):
        dual_pos = int(((grp["TR_N"] >= 10) & (grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0)).sum())
        sum_rows.append({
            "HTF_Gate": gate_name,
            "Filter": fname,
            "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()),
            "Avg_TR_Raw$": float(grp["TR_Raw$"].mean()),
            "Avg_TR_Net$": float(grp["TR_Net$"].mean()),
            "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()),
            "Avg_OOS_Raw$": float(grp["OOS_Raw$"].mean()),
            "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()),
            "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
            "Dual_Pos": dual_pos,
        })
    sum_df = pd.DataFrame(sum_rows).sort_values(["HTF_Gate", "Avg_ALL_Net$"], ascending=[True, False])

    # Aggregated Isolated Forensics per HTF_Gate x Slice (across TF, Session, Entry_Exit)
    for_agg_rows: List[dict] = []
    for (gate_name, sname), grp in for_df.groupby(["HTF_Gate", "Slice"]):
        for_agg_rows.append({
            "HTF_Gate": gate_name,
            "Slice": sname,
            "Avg_TR_N": float(grp["TR_N"].mean()),
            "Avg_TR_Win%": float(grp["TR_Win%"].mean()),
            "Avg_TR_Net$": float(grp["TR_Net$"].mean()),
            "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()),
            "Avg_OOS_Win%": float(grp["OOS_Win%"].mean()),
            "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()),
            "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
        })
    for_agg_df = pd.DataFrame(for_agg_rows)

    # Best individual dual-positive configs overall
    best_df = ab_df[(ab_df["TR_N"] >= 15) & (ab_df["OOS_N"] >= 15)].sort_values("ALL_Net$", ascending=False).head(20)

    # Head-to-head on Pine V4 Lite defaults (FVG_EDGE + PARTIAL_2R_3R and FVG_EDGE + RR25_NOBE, STRICT_HTF)
    h2h_df = ab_df[(ab_df["HTF_Gate"] == "STRICT_HTF") & (ab_df["Entry"] == "FVG_EDGE") & (ab_df["Exit"].isin(["PARTIAL_2R_3R", "RR25_NOBE"]))].copy()

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` Odaklı Inducement (`PDH/PDL` Mıknatıs) & `SMT` Filtre Ablasyonu (`V7.0`)",
        "",
        "## 1. Test Protokolü & Notlar",
        "- **Varlık (Yalnızca):** `XAUUSD` (`M5` ve `M15`, `2021-01-04 .. 2026-11-27`).",
        "- **SMT Veri Notu:** `v6_data\\` klasöründe `XAGUSD` dışa aktarılmadığı için sıfır-repaint pivot `SMT` testi aynı MT5 zaman damgalı **`EURUSD`** (DXY sepetinin `%57.6`'sı) paritesi üzerinden yapılmıştır.",
        "- **Maliyet Disiplini:** `%0.5` risk (`$50` / `$10,000`), bar bazlı gerçek spread + kayma + **`$7/lot` ECN** komisyonu.",
        "",
        "## 2. Filtre Özeti (`HTF_Gate x Filter` Ortalamaları)",
        df_to_md(sum_df),
        "",
        "## 3. İzole Adli Analiz — Bloklanan vs Tutulan İşlemler (`Avg Across M5/M15, LON+NY/NY_ONLY`)",
        df_to_md(for_agg_df),
        "",
        "## 4. Tüm Testler Arasında En Yüksek `ALL_Net$` İlk 20 Konfigürasyon",
        df_to_md(best_df),
        "",
        "## 5. `STRICT_HTF` Pine Varsayılanı Üzerinde Birebir Kıyaslama (`FVG_EDGE` · `PARTIAL_2R_3R` & `RR25_NOBE`)",
        df_to_md(h2h_df),
        "",
        "## 6. Detaylı İzole Adli Tablo",
        df_to_md(for_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== AGGREGATED FILTER SUMMARY (XAUUSD) ===")
    print(sum_df.to_string(index=False))
    print("\n=== ISOLATED FORENSICS AGGREGATED (BLOCKED vs KEPT) ===")
    print(for_agg_df.to_string(index=False))
    print("\n=== TOP 12 CONFIGS BY ALL_NET$ ===")
    print(best_df[["TF", "Session", "HTF_Gate", "Entry", "Exit", "Filter", "TR_N", "TR_Raw$", "TR_Net$", "TR_PF", "OOS_N", "OOS_Raw$", "OOS_Net$", "OOS_PF", "ALL_Net$"]].head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
