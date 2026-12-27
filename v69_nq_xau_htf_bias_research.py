# Tarih / Saat: 2026-12-03 15:57 (+03:00)
"""
NQ (USTEC) & XAU (XAUUSD) Quantitative HTF Bias Filter Ablation (V6.9 / Pine V3.8-V3.9)

Strictly evaluates ONLY NQ (USTEC) and XAU (XAUUSD) across M5 and M15 with zero-lookahead
closed H4 / H1 / D1 alignment and full MT5 execution costs (historical bar spread +
broker slippage + $7/lot ECN commission).

Compares 3 HTF Bias Filter Modes + Isolated Regime Slices:
  - BASELINE_SOFT        : HTF Bias is +1 score only (allows ALIGNED + FLAT + COUNTER)
  - MODE_A_STRICT_HTF    : Requires exact HTF alignment (ALIGNED only; blocks FLAT & COUNTER)
  - MODE_B_NO_COUNTER_HTF: Blocks opposing HTF bias (allows ALIGNED + FLAT; blocks COUNTER)
  - Regime Forensics     : ONLY_ALIGNED vs ONLY_FLAT vs ONLY_COUNTER isolated

Walk-Forward Split:
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : 2024-01-01 .. 2026-12-31
"""

from __future__ import annotations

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

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    INITIAL_BALANCE,
    TRAIN_END,
    compute_wilder_atr,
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

REPORT_PATH = SCRIPT_DIR / "v69_nq_xau_htf_bias_report.md"
TARGET_SYMBOLS = ("USTEC", "XAUUSD")

HTF_MODES = {
    "BASELINE_SOFT": ("ALIGNED", "FLAT", "COUNTER"),
    "MODE_A_STRICT_HTF": ("ALIGNED",),
    "MODE_B_NO_COUNTER_HTF": ("ALIGNED", "FLAT"),
}

REGIME_SLICES = {
    "ONLY_ALIGNED": ("ALIGNED",),
    "ONLY_FLAT": ("FLAT",),
    "ONLY_COUNTER": ("COUNTER",),
}


@dataclass
class V38Candidate:
    sig: V36Signal
    h4_bias: int
    h1_bias: int
    rel_4h: str
    rel_1h: str


def load_nq_xau_ltf_htf(data_dir: Path, spec: AssetSpec, ltf: str) -> Optional[pd.DataFrame]:
    m5_p = data_dir / f"{spec.symbol}_M5.csv"
    h1_p = data_dir / f"{spec.symbol}_H1.csv"
    h4_p = data_dir / f"{spec.symbol}_H4.csv"
    d1_p = data_dir / f"{spec.symbol}_D1.csv"
    if not (m5_p.exists() and h4_p.exists() and d1_p.exists()):
        return None

    m5 = pd.read_csv(m5_p)
    h4 = pd.read_csv(h4_p)
    d1 = pd.read_csv(d1_p)
    frames = [m5, h4, d1]
    has_h1 = h1_p.exists()
    if has_h1:
        h1 = pd.read_csv(h1_p)
        frames.append(h1)

    for f in frames:
        f["time"] = pd.to_datetime(f["time"], format="%Y.%m.%d %H:%M")
        f.sort_values("time", inplace=True)
        f.drop_duplicates("time", inplace=True)
        f.reset_index(drop=True, inplace=True)

    if ltf == "M5":
        base = m5[["time", "open", "high", "low", "close", "spread"]].copy()
    elif ltf == "M15":
        base = (
            m5.set_index("time")
            .resample("15min", label="left", closed="left")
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
    else:
        raise ValueError(f"Unsupported LTF: {ltf}")

    # Strictly causal closed-bar HTF alignment (available only after bar closes)
    h4["h4_close"] = h4["close"]
    h4["h4_e20"] = h4["close"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["h4_close_time", "h4_close", "h4_e20", "h4_e50"]].dropna()

    d1["pdh"] = d1["high"]
    d1["pdl"] = d1["low"]
    d1["d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["d1_close_time", "pdh", "pdl"]].dropna()

    m = pd.merge_asof(base, h4_feat, left_on="time", right_on="h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat, left_on="time", right_on="d1_close_time", direction="backward")

    if has_h1:
        h1["h1_close"] = h1["close"]
        h1["h1_e20"] = h1["close"].ewm(span=20, adjust=False).mean()
        h1["h1_e50"] = h1["close"].ewm(span=50, adjust=False).mean()
        h1["h1_close_time"] = h1["time"] + pd.Timedelta(hours=1)
        h1_feat = h1[["h1_close_time", "h1_close", "h1_e20", "h1_e50"]].dropna()
        m = pd.merge_asof(m, h1_feat, left_on="time", right_on="h1_close_time", direction="backward")
    else:
        m["h1_close"] = m["h4_close"]
        m["h1_e20"] = m["h4_e20"]
        m["h1_e50"] = m["h4_e50"]

    m["atr14"] = compute_wilder_atr(m["high"], m["low"], m["close"], 14)
    m["funding_rate"] = 0.0
    m["is_fund"] = False
    m.dropna(subset=["atr14", "h4_e50", "h1_e50", "pdh"], inplace=True)
    m.reset_index(drop=True, inplace=True)
    return m


def _bias_val(close_px: float, e20: float, e50: float) -> int:
    if e20 > e50 and close_px > e50:
        return 1
    if e20 < e50 and close_px < e50:
        return -1
    return 0


def _relation(direction: int, htf_bias: int) -> str:
    if htf_bias == direction:
        return "ALIGNED"
    if htf_bias == -direction:
        return "COUNTER"
    return "FLAT"


def detect_v38_candidates(
    df: pd.DataFrame,
    prof: SessionProfile,
    session_mode: str,  # LON+NY | NY_ONLY
    valid_bars: int = 12,
    mss_len: int = 6,
    max_sl_pct: float = 0.015,
) -> List[V38Candidate]:
    """Faithful zero-lookahead Python mirror of SMC_ICT_KZP_Pro_V3.pine V3.8 sequential engine."""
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
    h1_c = df["h1_close"].values.astype(np.float64)
    h1_e20 = df["h1_e20"].values.astype(np.float64)
    h1_e50 = df["h1_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    dates = dt_idx.date

    cur_date = None
    acc_ah, acc_al = np.nan, np.nan
    asia_h, asia_l = np.nan, np.nan
    acc_lh, acc_ll = np.nan, np.nan
    lon_h, lon_l = np.nan, np.nan

    bull_swp_bar, bull_shift_bar, bull_fvg_bar = -999, -999, -999
    bear_swp_bar, bear_shift_bar, bear_fvg_bar = -999, -999, -999
    bull_swp_low, bear_swp_high = np.nan, np.nan
    bull_fvg_top, bear_fvg_bot = np.nan, np.nan
    last_bull_alert, last_bear_alert = -999, -999

    candidates: List[V38Candidate] = []

    for i in range(max(20, valid_bars + 2), n - 2):
        d = dates[i]
        hm = int(hm_arr[i])
        if d != cur_date:
            cur_date = d
            acc_ah, acc_al = np.nan, np.nan
            asia_h, asia_l = np.nan, np.nan
            acc_lh, acc_ll = np.nan, np.nan
            lon_h, lon_l = np.nan, np.nan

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

        bull_cnd_ext = c[i] > o[i] and (c[i] - o[i]) >= a * 0.25
        bear_cnd_ext = c[i] < o[i] and (o[i] - c[i]) >= a * 0.25
        ext_bull_swp = bull_cnd_ext and any(l[i] < lv and c[i] > lv for lv in lo_lvs)
        ext_bear_swp = bear_cnd_ext and any(h[i] > lv and c[i] < lv for lv in hi_lvs)

        if ext_bull_swp:
            bull_swp_bar = i
            bull_swp_low = l[i]
            bull_shift_bar = -999
            bull_fvg_bar = -999
            bull_fvg_top = np.nan

        if ext_bear_swp:
            bear_swp_bar = i
            bear_swp_high = h[i]
            bear_shift_bar = -999
            bear_fvg_bar = -999
            bear_fvg_bot = np.nan

        if (i - bull_swp_bar) <= valid_bars and bull_shift_bar < bull_swp_bar:
            if c[i] > o[i] and abs(c[i] - o[i]) >= a * 0.35 and c[i] > float(np.max(h[i - mss_len : i])):
                bull_shift_bar = i

        if (i - bear_swp_bar) <= valid_bars and bear_shift_bar < bear_swp_bar:
            if c[i] < o[i] and abs(c[i] - o[i]) >= a * 0.35 and c[i] < float(np.min(l[i - mss_len : i])):
                bear_shift_bar = i

        c_bull_gap = l[i] - h[i - 2]
        c_bear_gap = l[i - 2] - h[i]
        if (i - bull_swp_bar) <= valid_bars and c_bull_gap > 0 and c_bull_gap >= a * 0.30:
            bull_fvg_bar = i
            bull_fvg_top = l[i]
        if (i - bear_swp_bar) <= valid_bars and c_bear_gap > 0 and c_bear_gap >= a * 0.30:
            bear_fvg_bar = i
            bear_fvg_bot = h[i]

        in_ny = prof.ny_win[0] <= hm < prof.ny_win[1]
        in_lon = prof.lon_win[0] <= hm < prof.lon_win[1]
        c2_sess = in_ny if session_mode == "NY_ONLY" else (in_ny or in_lon)
        if not c2_sess:
            continue

        bull_c3 = (i - bull_swp_bar) <= valid_bars
        bear_c3 = (i - bear_swp_bar) <= valid_bars
        bull_c5 = bull_c3 and bull_shift_bar >= bull_swp_bar
        bear_c5 = bear_c3 and bear_shift_bar >= bear_swp_bar
        bull_c6 = bull_c3 and bull_fvg_bar >= bull_swp_bar
        bear_c6 = bear_c3 and bear_fvg_bar >= bear_swp_bar

        bull_ready = bull_c3 and bull_c5 and bull_c6
        bear_ready = bear_c3 and bear_c5 and bear_c6
        if not bull_ready and not bear_ready:
            continue

        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        h1_b = _bias_val(h1_c[i], h1_e20[i], h1_e50[i])

        if bull_ready and bull_swp_bar != last_bull_alert:
            last_bull_alert = bull_swp_bar
            e_edge = min(bull_fvg_top, c[i]) if not np.isnan(bull_fvg_top) else c[i]
            swp_anchor = float(np.min(l[i - valid_bars + 1 : i + 1]))
            if not np.isnan(bull_swp_low):
                swp_anchor = min(bull_swp_low, swp_anchor)
            raw_sl = swp_anchor - 0.15 * a
            min_dist = max(0.60 * a, e_edge * 0.0025)
            risk_dist = max(e_edge - raw_sl, min_dist)
            sl_px = e_edge - risk_dist
            sl_pct = (risk_dist / e_edge) if e_edge > 0 else 999.0
            if sl_pct <= max_sl_pct:
                sig = V36Signal(i, pd.Timestamp(times[i]), 1, e_edge, c[i], sl_px)
                candidates.append(V38Candidate(sig, h4_b, h1_b, _relation(1, h4_b), _relation(1, h1_b)))
        elif bear_ready and bear_swp_bar != last_bear_alert:
            last_bear_alert = bear_swp_bar
            e_edge = max(bear_fvg_bot, c[i]) if not np.isnan(bear_fvg_bot) else c[i]
            swp_anchor = float(np.max(h[i - valid_bars + 1 : i + 1]))
            if not np.isnan(bear_swp_high):
                swp_anchor = max(bear_swp_high, swp_anchor)
            raw_sl = swp_anchor + 0.15 * a
            min_dist = max(0.60 * a, e_edge * 0.0025)
            risk_dist = max(raw_sl - e_edge, min_dist)
            sl_px = e_edge + risk_dist
            sl_pct = (risk_dist / e_edge) if e_edge > 0 else 999.0
            if sl_pct <= max_sl_pct:
                sig = V36Signal(i, pd.Timestamp(times[i]), -1, e_edge, c[i], sl_px)
                candidates.append(V38Candidate(sig, h4_b, h1_b, _relation(-1, h4_b), _relation(-1, h1_b)))

    return candidates


def eval_filter(
    df: pd.DataFrame,
    cands: List[V38Candidate],
    allowed_rels: Tuple[str, ...],
    htf_tf: str,
    entry_mode: str,
    exit_mode: str,
    spec: AssetSpec,
) -> Tuple[dict, dict, pd.DataFrame]:
    sigs = [c.sig for c in cands if (c.rel_4h if htf_tf == "4H" else c.rel_1h) in allowed_rels]
    tr_df = simulate_unified(df, sigs, entry_mode, exit_mode, False, spec)
    tr_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "TRAIN"])
    oo_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "BLIND_OOS"])
    return tr_m, oo_m, tr_df


def main() -> int:
    all_specs = discover_assets(DEFAULT_DATA_DIR)
    specs = {sym: all_specs[sym] for sym in TARGET_SYMBOLS if sym in all_specs}
    if len(specs) != len(TARGET_SYMBOLS):
        missing = [s for s in TARGET_SYMBOLS if s not in specs]
        raise RuntimeError(f"Missing target asset specs: {missing}")

    timeframes = ["M5", "M15"]
    sessions = ["LON+NY", "NY_ONLY"]
    entries = ["FVG_EDGE", "CONFIRM_CLOSE"]
    exits = ["PARTIAL_2R_3R", "RR20_BE15", "RR25_NOBE", "RR30_NOBE"]

    ablation_rows: List[dict] = []
    forensics_rows: List[dict] = []
    htf_sens_rows: List[dict] = []
    yearly_sections: List[str] = []

    for sym, spec in specs.items():
        for ltf in timeframes:
            df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, spec, ltf)
            if df is None or df.empty:
                raise RuntimeError(f"Failed to load {sym} {ltf}")
            print(f"[LOAD] {sym} {ltf}: {len(df):,} bars ({df['time'].iloc[0]} -> {df['time'].iloc[-1]})")

            for sess in sessions:
                cands = detect_v38_candidates(df, MT5_PROFILE, sess)
                print(f"  [{sym} {ltf} {sess}] total candidates={len(cands)} "
                      f"(A={sum(1 for c in cands if c.rel_4h=='ALIGNED')}, "
                      f"F={sum(1 for c in cands if c.rel_4h=='FLAT')}, "
                      f"C={sum(1 for c in cands if c.rel_4h=='COUNTER')})")

                for em in entries:
                    for xm in exits:
                        for mode_name, rels in HTF_MODES.items():
                            tr_m, oo_m, _ = eval_filter(df, cands, rels, "4H", em, xm, spec)
                            ablation_rows.append({
                                "Symbol": sym, "TF": ltf, "Session": sess,
                                "Entry": em, "Exit": xm, "HTF_Mode": mode_name,
                                "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"],
                                "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                                "TR_PF": tr_m["PF"], "TR_DD%": tr_m["DD%"],
                                "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"],
                                "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                                "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["DD%"],
                                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                            })

                # Isolated Regime Forensics on canonical Pine default FVG_EDGE + PARTIAL_2R_3R and CONFIRM_CLOSE + RR25_NOBE
                for em, xm in (("FVG_EDGE", "PARTIAL_2R_3R"), ("CONFIRM_CLOSE", "RR25_NOBE")):
                    for slc_name, rels in REGIME_SLICES.items():
                        tr_m, oo_m, _ = eval_filter(df, cands, rels, "4H", em, xm, spec)
                        forensics_rows.append({
                            "Symbol": sym, "TF": ltf, "Session": sess,
                            "Entry_Exit": f"{em}+{xm}", "Slice": slc_name,
                            "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"],
                            "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"],
                            "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        })

                    # 4H vs 1H sensitivity on LON+NY & NY_ONLY for PARTIAL_2R_3R and RR25_NOBE
                    for htf_tf in ("4H", "1H"):
                        for mode_name in ("MODE_A_STRICT_HTF", "MODE_B_NO_COUNTER_HTF"):
                            tr_m, oo_m, _ = eval_filter(df, cands, HTF_MODES[mode_name], htf_tf, em, xm, spec)
                            htf_sens_rows.append({
                                "Symbol": sym, "TF": ltf, "Session": sess,
                                "Entry_Exit": f"{em}+{xm}", "HTF_TF": htf_tf, "HTF_Mode": mode_name,
                                "TR_N": tr_m["N"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"],
                                "OOS_N": oo_m["N"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"],
                                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                            })

            # Yearly breakdown for top TRAIN setup per symbol & TF across Strict vs NoCounter
            sym_tf_df = pd.DataFrame([r for r in ablation_rows if r["Symbol"] == sym and r["TF"] == ltf and r["HTF_Mode"] != "BASELINE_SOFT" and r["TR_N"] >= 15])
            if not sym_tf_df.empty:
                best_row = sym_tf_df.sort_values("TR_Net$", ascending=False).iloc[0]
                cands_best = detect_v38_candidates(df, MT5_PROFILE, best_row["Session"])
                _, _, w_df = eval_filter(df, cands_best, HTF_MODES[best_row["HTF_Mode"]], "4H", best_row["Entry"], best_row["Exit"], spec)
                if not w_df.empty:
                    y_rows = []
                    for yr, grp in w_df.groupby("year"):
                        ym = calc_stats(grp)
                        y_rows.append({
                            "Year": int(yr), "Split": grp["split"].iloc[0],
                            "Trades": ym["N"], "Win%": ym["Win%"],
                            "Raw$": ym["Raw$"], "Net$": ym["Net$"],
                            "PF": ym["PF"], "DD%": ym["DD%"],
                        })
                    yearly_sections.append(
                        f"### `{sym}` `{ltf}` — `{best_row['HTF_Mode']} | {best_row['Session']} | {best_row['Entry']} + {best_row['Exit']}`\n"
                        + df_to_md(pd.DataFrame(y_rows))
                    )

    ab_df = pd.DataFrame(ablation_rows)
    for_df = pd.DataFrame(forensics_rows)
    sens_df = pd.DataFrame(htf_sens_rows)

    # Aggregate summary by Symbol x HTF_Mode
    summary_rows: List[dict] = []
    for (sym, mode_name), grp in ab_df.groupby(["Symbol", "HTF_Mode"]):
        dual_ok = int(((grp["TR_N"] >= 10) & (grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0)).sum())
        summary_rows.append({
            "Symbol": sym,
            "HTF_Mode": mode_name,
            "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()),
            "Avg_TR_Net$": float(grp["TR_Net$"].mean()),
            "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()),
            "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()),
            "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
            "Dual_Pos_Configs": dual_ok,
        })
    sum_df = pd.DataFrame(summary_rows)

    # Overall summary across USTEC + XAUUSD
    overall_rows: List[dict] = []
    for mode_name, grp in ab_df.groupby("HTF_Mode"):
        dual_ok = int(((grp["TR_N"] >= 10) & (grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0)).sum())
        overall_rows.append({
            "HTF_Mode": mode_name,
            "Configs": len(grp),
            "Avg_TR_Net$": float(grp["TR_Net$"].mean()),
            "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
            "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Dual_Pos_Configs": dual_ok,
        })
    ov_df = pd.DataFrame(overall_rows).sort_values("Avg_TR_Net$", ascending=False)

    # Head-to-head table for Pine default Entry=FVG_EDGE & CONFIRM_CLOSE with PARTIAL_2R_3R / RR25_NOBE
    h2h_df = ab_df[
        ((ab_df["Entry"] == "FVG_EDGE") & (ab_df["Exit"].isin(["PARTIAL_2R_3R", "RR25_NOBE"])))
        | ((ab_df["Entry"] == "CONFIRM_CLOSE") & (ab_df["Exit"] == "RR25_NOBE"))
    ].copy()

    # Best config per Symbol x HTF_Mode (selected by TRAIN Net$ with TR_N >= 15)
    best_by_mode_rows: List[dict] = []
    for (sym, mode_name), grp in ab_df.groupby(["Symbol", "HTF_Mode"]):
        sub = grp[grp["TR_N"] >= 15]
        pool = sub if not sub.empty else grp
        best_by_mode_rows.append(pool.sort_values("TR_Net$", ascending=False).iloc[0].to_dict())
    best_mode_df = pd.DataFrame(best_by_mode_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# NQ (`USTEC`) & XAU (`XAUUSD`) HTF Bias Filtresi Backtest Raporu (`V6.9`)",
        "",
        "## 1. Test Protokolü & Kapsam",
        "- **Varlıklar (Yalnızca):** `USTEC` (NQ) ve `XAUUSD` (XAU) — `M5` ve `M15`.",
        "- **Sıfır Lookahead HTF:** Yalnızca kapanmış `4H` (`h4_close_time = time + 4h`), `1H` (`time + 1h`) ve `1D` (`PDH/PDL`) barları.",
        "- **Maliyet Disiplini:** `%0.5` risk (`$50` / `$10,000`), bar bazlı gerçek MT5 `spread`, broker `slippage` ve **`$7/lot` ECN** komisyonu (hem `$0` ham hem ECN net raporlanır).",
        "- **Karşılaştırılan Modlar:** `BASELINE_SOFT` (eski V3.8, karşıt ve flat'e izin verir) vs `MODE_A_STRICT_HTF` (`ALIGNED` zorunlu) vs `MODE_B_NO_COUNTER_HTF` (`ALIGNED + FLAT`, yalnızca karşıt bias engelli).",
        "",
        "## 2. Genel Özet (`USTEC + XAUUSD` Birleşik)",
        df_to_md(ov_df),
        "",
        "## 3. Varlık Bazında HTF Mod Kıyaslaması (Tüm Konfigürasyon Ortalaması)",
        df_to_md(sum_df),
        "",
        "## 4. Her Varlık ve Mod İçin `TRAIN Net$` Lideri → `BLIND OOS`",
        df_to_md(best_mode_df),
        "",
        "## 5. İzole Rejim Adli Analizi (`ONLY_ALIGNED` vs `ONLY_FLAT` vs `ONLY_COUNTER` · `4H`)",
        df_to_md(for_df),
        "",
        "## 6. Birebir Konfigürasyon Tablosu (`FVG_EDGE` / `CONFIRM_CLOSE` · `4H`)",
        df_to_md(h2h_df),
        "",
        "## 7. `4H` vs `1H` HTF Hassasiyeti (`PARTIAL_2R_3R` & `RR25_NOBE`)",
        df_to_md(sens_df),
        "",
        "## 8. Yıllık İstikrar Dökümü (`2021–2026`)",
        *(yearly_sections if yearly_sections else ["_Yıllık döküm yok._"]),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== OVERALL HTF MODE SUMMARY (USTEC + XAUUSD) ===")
    print(ov_df.to_string(index=False))
    print("\n=== PER ASSET x HTF MODE SUMMARY ===")
    print(sum_df.to_string(index=False))
    print("\n=== REGIME FORENSICS (ALIGNED vs FLAT vs COUNTER) ===")
    print(for_df.to_string(index=False))
    print("\n=== BEST CONFIG PER ASSET x MODE (TRAIN SELECTED) ===")
    print(best_mode_df[["Symbol", "TF", "Session", "Entry", "Exit", "HTF_Mode", "TR_N", "TR_Raw$", "TR_Net$", "TR_PF", "OOS_N", "OOS_Raw$", "OOS_Net$", "OOS_PF", "ALL_Net$"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
