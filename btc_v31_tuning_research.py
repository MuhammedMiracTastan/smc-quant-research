# Tarih / Saat: 2026-12-15 18:53 (+03:00)
"""
BTCUSDT (Binance USD-M Futures) V3.1 Deep Tuning & Confirmation Suite
Zero lookahead, strictly uses existing local btc_data/*.csv (BTCUSDT + ETHUSDT 2021-01-01 .. 2026-11-29).
Fixed $50 risk per trade (%0.5 of $10,000), TRAIN <= 2023-12-31, BLIND_OOS >= 2024-01-01.

Sections:
  1. 30m Leader (A8b_M30_Q60_LON_NY) Deep Ablation (Filters/Sessions/SMT, SL Grid, Exit/Lock Matrix)
  2. 15m Leader (LB12_SLM65 & LB6_SLM75) Filter + BTC<->ETH SMT Ablation
  3. NY ORB Retest (A6) Fee-Survival Test (Min SL%, Bias, SL Mult, Vol, Exits + BNB -10%)
  4. Final Pine v6 Candidate Comparison (Std vs BNB -10%, PosYrs/6, Trades/Mo, AvgSL%, Yearly, 30m+15m Corr)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from btc_v1_research import (
    DATA_DIR,
    build_market_arrays,
    compute_metrics,
    df_to_md,
)
from btc_v3_research import (
    BNB_10_FEE,
    STD_BINANCE_FEE,
    FeeConfig,
    TFData,
    build_tf_data,
    detect_sweep_family,
    eval_row,
    resample_15m_to_30m,
    simulate_signals,
    yearly_table,
)

SCRIPT_DIR = Path(__file__).resolve().parent
REPORT_V31_PATH = SCRIPT_DIR / "btc_v31_tuning_report.md"


def build_smt_arrays(tf: TFData, df_eth_tf: pd.DataFrame, rec_len: int, prv_len: int) -> tuple[np.ndarray, np.ndarray]:
    """
    Causal BTC <-> ETH SMT divergence arrays aligned by exact open_time_ms.
    Matches btc_eth_smt_research.py:
      - any_smt_bull: (btc_rec_lo < btc_prv_lo and eth_rec_lo > eth_prv_lo) or (eth_rec_lo < eth_prv_lo and btc_rec_lo > btc_prv_lo)
      - any_smt_bear: (btc_rec_hi > btc_prv_hi and eth_rec_hi < eth_prv_hi) or (eth_rec_hi > eth_prv_hi and btc_rec_hi < btc_prv_hi)
    """
    eth_ms = df_eth_tf["open_time_ms"].values.astype(np.int64)
    eth_h_raw = df_eth_tf["high"].values.astype(np.float64)
    eth_l_raw = df_eth_tf["low"].values.astype(np.float64)

    idx = np.searchsorted(eth_ms, tf.open_ms, side="left")
    idx_clip = np.clip(idx, 0, len(eth_ms) - 1)
    matched = eth_ms[idx_clip] == tf.open_ms

    eth_h = np.where(matched, eth_h_raw[idx_clip], np.nan)
    eth_l = np.where(matched, eth_l_raw[idx_clip], np.nan)

    bh = pd.Series(tf.h)
    bl = pd.Series(tf.l)
    eh = pd.Series(eth_h)
    el = pd.Series(eth_l)

    b_rec_lo = bl.rolling(rec_len).min().to_numpy(dtype=np.float64)
    b_prv_lo = bl.rolling(prv_len).min().shift(rec_len).to_numpy(dtype=np.float64)
    e_rec_lo = el.rolling(rec_len).min().to_numpy(dtype=np.float64)
    e_prv_lo = el.rolling(prv_len).min().shift(rec_len).to_numpy(dtype=np.float64)

    b_rec_hi = bh.rolling(rec_len).max().to_numpy(dtype=np.float64)
    b_prv_hi = bh.rolling(prv_len).max().shift(rec_len).to_numpy(dtype=np.float64)
    e_rec_hi = eh.rolling(rec_len).max().to_numpy(dtype=np.float64)
    e_prv_hi = eh.rolling(prv_len).max().shift(rec_len).to_numpy(dtype=np.float64)

    valid_lo = matched & ~np.isnan(b_prv_lo) & ~np.isnan(e_prv_lo) & ~np.isnan(e_rec_lo)
    valid_hi = matched & ~np.isnan(b_prv_hi) & ~np.isnan(e_prv_hi) & ~np.isnan(e_rec_hi)

    smt_bull = valid_lo & (((b_rec_lo < b_prv_lo) & (e_rec_lo > e_prv_lo)) | ((e_rec_lo < e_prv_lo) & (b_rec_lo > b_prv_lo)))
    smt_bear = valid_hi & (((b_rec_hi > b_prv_hi) & (e_rec_hi < e_prv_hi)) | ((e_rec_hi > e_prv_hi) & (b_rec_hi < b_prv_hi)))
    return smt_bull, smt_bear


def filter_signals_smt(signals: list[dict], smt_bull: np.ndarray, smt_bear: np.ndarray, mode: str) -> list[dict]:
    """Filter candidate signals by SMT_ONLY_ANY or SMT_SYNCED_ONLY (no divergence)."""
    if mode == "NONE":
        return signals
    out = []
    for s in signals:
        i = int(s["sig_bar"])
        has_smt = bool(smt_bull[i]) if int(s["dir"]) == 1 else bool(smt_bear[i])
        if mode == "SMT_ONLY_ANY" and has_smt:
            out.append(s)
        elif mode == "SMT_SYNCED_ONLY" and not has_smt:
            out.append(s)
    return out


def detect_ny_orb_retest_v31(
    tf: TFData,
    bias_mode: str = "4H_NOCOUNT",
    sl_mult: float = 0.75,
    min_sl_pct: float = 0.0045,
    max_sl_pct: float = 0.035,
    vol_min: Optional[float] = None,
    expiry_bars: int = 12,
) -> list[dict]:
    """NY 09:30-09:45 ORB breakout + Retest Maker Limit + Q60 with configurable bias/SL/vol."""
    signals: list[dict] = []
    traded_day = -1
    h, l, c, o = tf.h, tf.l, tf.c, tf.o
    for i in range(20, tf.n - 2):
        if tf.ny_wd[i] >= 5 or np.isnan(tf.orb_hi[i]):
            continue
        if tf.ny_min[i] < 9 * 60 + 45 or tf.ny_min[i] >= 13 * 60 + 30:
            continue
        if int(tf.ny_day[i]) == traded_day:
            continue
        if vol_min is not None and tf.vol_ratio[i] < vol_min:
            continue
        oh, ol = tf.orb_hi[i], tf.orb_lo[i]
        rng = oh - ol
        if rng <= 0:
            continue
        b4 = int(tf.bias4h_ema[i])
        cq = tf.close_q[i]

        long_bias = (b4 == 1) if bias_mode == "4H_EMA" else (b4 != -1)
        short_bias = (b4 == -1) if bias_mode == "4H_EMA" else (b4 != 1)

        if c[i] > oh and o[i] <= oh * 1.003 and long_bias and cq >= 0.60 and (c[i] - oh) < 1.2 * rng:
            epx = oh
            sl_px = epx - sl_mult * rng
            pct = (epx - sl_px) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB_RET"})
                traded_day = int(tf.ny_day[i])
        elif c[i] < ol and o[i] >= ol * 0.997 and short_bias and cq <= 0.40 and (ol - c[i]) < 1.2 * rng:
            epx = ol
            sl_px = epx + sl_mult * rng
            pct = (sl_px - epx) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB_RET"})
                traded_day = int(tf.ny_day[i])
    return signals


def avg_signal_sl_pct(signals: list[dict]) -> float:
    if not signals:
        return 0.0
    pcts = [abs(float(s["entry_px"]) - float(s["sl_px"])) / float(s["entry_px"]) * 100.0 for s in signals if float(s["entry_px"]) > 0]
    return float(np.mean(pcts)) if pcts else 0.0


def pos_years_count(df_tr: pd.DataFrame) -> int:
    if df_tr.empty:
        return 0
    yr_df = yearly_table(df_tr)
    return int((yr_df["Net_$"] > 0.0).sum())


def daily_pnl_correlation(df_a: pd.DataFrame, df_b: pd.DataFrame) -> tuple[float, float]:
    """Return (full_calendar_daily_corr, active_days_corr) between two trade logs."""
    if df_a.empty or df_b.empty:
        return 0.0, 0.0
    da = df_a.copy()
    db = df_b.copy()
    da["day"] = pd.to_datetime(da["entry_ms"], unit="ms", utc=True).dt.floor("D")
    db["day"] = pd.to_datetime(db["entry_ms"], unit="ms", utc=True).dt.floor("D")
    sa = da.groupby("day")["net_usd"].sum()
    sb = db.groupby("day")["net_usd"].sum()

    all_days = pd.date_range("2021-01-01", "2026-11-29", freq="D", tz="UTC")
    fa = sa.reindex(all_days, fill_value=0.0)
    fb = sb.reindex(all_days, fill_value=0.0)
    cal_corr = float(fa.corr(fb)) if fa.std() > 0 and fb.std() > 0 else 0.0

    union_idx = sa.index.union(sb.index)
    ua = sa.reindex(union_idx, fill_value=0.0)
    ub = sb.reindex(union_idx, fill_value=0.0)
    act_corr = float(ua.corr(ub)) if ua.std() > 0 and ub.std() > 0 else 0.0
    return cal_corr, act_corr


def main() -> int:
    print("[LOAD] Loading BTCUSDT + ETHUSDT local datasets...", flush=True)
    m5 = build_market_arrays()
    df15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df30 = resample_15m_to_30m(df15)
    tf15 = build_tf_data("15m", df15, 900_000, m5)
    tf30 = build_tf_data("30m", df30, 1_800_000, m5)

    eth15 = pd.read_csv(DATA_DIR / "ETHUSDT_15m.csv")
    eth30 = resample_15m_to_30m(eth15)
    smt15_bull, smt15_bear = build_smt_arrays(tf15, eth15, rec_len=12, prv_len=24)
    smt30_bull, smt30_bear = build_smt_arrays(tf30, eth30, rec_len=8, prv_len=16)

    W_US_15_20 = [(15 * 60, 20 * 60)]
    W_US_EXT = [(14 * 60, 22 * 60)]
    W_LON_NY = [(10 * 60, 20 * 60)]

    # ═════════════════════════════════════════════════════════════════════════════════════════════
    # SECTION 1: 30m Leader (A8b_M30_Q60_LON_NY) Deep Ablation
    # ═════════════════════════════════════════════════════════════════════════════════════════════
    print("[SEC 1] 30m Leader Deep Ablation (Filters/SMT, SL Grid, Exits)...", flush=True)
    sec1a_rows = []
    sec1a_specs = [
        ("M30_BASE_LON_NY",   W_LON_NY,   True,  True,  True,  None, None, False, "NONE"),
        ("M30_NO_Q60",        W_LON_NY,   True,  False, True,  None, None, False, "NONE"),
        ("M30_NO_G1",         W_LON_NY,   True,  True,  False, None, None, False, "NONE"),
        ("M30_NO_Q60_NO_G1",  W_LON_NY,   True,  False, False, None, None, False, "NONE"),
        ("M30_US_15_20",      W_US_15_20, True,  True,  True,  None, None, False, "NONE"),
        ("M30_US_EXT_14_22",  W_US_EXT,   True,  True,  True,  None, None, False, "NONE"),
        ("M30_24H_WK",        [],         True,  True,  True,  None, None, False, "NONE"),
        ("M30_VOL_GE080",     W_LON_NY,   True,  True,  True,  0.80, None, False, "NONE"),
        ("M30_VOL_080_180",   W_LON_NY,   True,  True,  True,  0.80, 1.80, False, "NONE"),
        ("M30_FUND_NOCROWD",  W_LON_NY,   True,  True,  True,  None, None, True,  "NONE"),
        ("M30_SMT_ONLY_ANY",  W_LON_NY,   True,  True,  True,  None, None, False, "SMT_ONLY_ANY"),
        ("M30_SMT_SYNCED",    W_LON_NY,   True,  True,  True,  None, None, False, "SMT_SYNCED_ONLY"),
    ]
    for lbl, wins, wk, q60, g1, vmin, vmax, ncf, smt_m in sec1a_specs:
        sigs = detect_sweep_family(tf30, wins, wk, "4H_EMA", q60, g1, False, "NONE", None, False, 8, 1.0, 0.0045, 0.035, 16, 6, 8, vmin, vmax, ncf)
        sigs = filter_signals_smt(sigs, smt30_bull, smt30_bear, smt_m)
        df_tr = simulate_signals(tf30, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        sec1a_rows.append(eval_row(lbl, df_tr, {"AvgSL%": avg_signal_sl_pct(sigs)}))
    df_1a = pd.DataFrame(sec1a_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # 1b: 30m SL Lookback x SLM x MinSL% x Expiry on LON_NY
    sec1b_rows = []
    sl_grid_30 = []
    for sl_lb in (6, 8, 12):
        for slm in (1.00, 0.85, 0.75, 0.65):
            sl_grid_30.append((f"M30_LB{sl_lb}_SLM{int(slm*100)}_MIN045_EXP16", sl_lb, slm, 0.0045, 16))
    for msl in (0.0055, 0.0065):
        sl_grid_30.append((f"M30_LB8_SLM100_MIN{int(msl*10000):03d}_EXP16", 8, 1.00, msl, 16))
    for exp_b in (8, 24):
        sl_grid_30.append((f"M30_LB8_SLM100_MIN045_EXP{exp_b}", 8, 1.00, 0.0045, exp_b))

    best_30b_sigs: list[dict] = []
    best_30b_label = ""
    best_30b_score = (-1, -1e9)
    for lbl, sl_lb, slm, msl, exp_b in sl_grid_30:
        sigs = detect_sweep_family(tf30, W_LON_NY, True, "4H_EMA", True, True, False, "NONE", None, False, sl_lb, slm, msl, 0.035, exp_b)
        df_tr = simulate_signals(tf30, sigs, "RR25_NOBE", STD_BINANCE_FEE)
        row = eval_row(lbl, df_tr, {"AvgSL%": avg_signal_sl_pct(sigs)})
        sec1b_rows.append(row)
        sc = (1 if row["BothPos"] else 0, float(row["TR_Net$"]))
        if sc > best_30b_score:
            best_30b_score = sc
            best_30b_sigs = sigs
            best_30b_label = lbl
    df_1b = pd.DataFrame(sec1b_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # 1c: 30m Exit Matrix on both M30_BASE_LON_NY and best_30b_label
    m30_base_sigs = detect_sweep_family(tf30, W_LON_NY, True, "4H_EMA", True, True, False, "NONE", None, False, 8, 1.00, 0.0045, 0.035, 16)
    exit_modes_10 = [
        "RR20_NOBE", "RR25_NOBE", "RR30_NOBE",
        "RR20_BE15_0R", "RR20_BE15_NET",
        "V99_LOCK15_2CLS_RR30", "V99_LOCK15_ON2R_RR30",
        "V98_STRUCT_POOL_NOBE", "V98_STRUCT_POOL_LOCK15",
        "PARTIAL_65_2R_BE_3R",
    ]
    sec1c_rows = []
    for base_tag, sigs_30 in [("BASE", m30_base_sigs), (best_30b_label, best_30b_sigs)]:
        for em in exit_modes_10:
            df_tr = simulate_signals(tf30, sigs_30, em, STD_BINANCE_FEE)
            sec1c_rows.append(eval_row(f"{base_tag} | {em}", df_tr))
    df_1c = pd.DataFrame(sec1c_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # ═════════════════════════════════════════════════════════════════════════════════════════════
    # SECTION 2: 15m Leaders (LB12_SLM65 & LB6_SLM75) Filter + BTC<->ETH SMT Ablation
    # ═════════════════════════════════════════════════════════════════════════════════════════════
    print("[SEC 2] 15m Leaders Filter + SMT Ablation...", flush=True)
    m15_bases = [
        ("M15_LB12_SLM65", 12, 0.65),
        ("M15_LB6_SLM75",   6, 0.75),
    ]
    m15_exits = ["V99_LOCK15_ON2R_RR30", "RR20_NOBE", "PARTIAL_65_2R_BE_3R"]
    m15_filters = [
        ("NONE",            False, False, None, None, False, "NONE"),
        ("Q60_ONLY",        True,  False, None, None, False, "NONE"),
        ("G1_ONLY",         False, True,  None, None, False, "NONE"),
        ("Q60_G1",          True,  True,  None, None, False, "NONE"),
        ("VOL_GE080",       False, False, 0.80, None, False, "NONE"),
        ("VOL_080_180",     False, False, 0.80, 1.80, False, "NONE"),
        ("FUND_NOCROWD",    False, False, None, None, True,  "NONE"),
        ("SMT_ONLY_ANY",    False, False, None, None, False, "SMT_ONLY_ANY"),
        ("SMT_SYNCED_ONLY", False, False, None, None, False, "SMT_SYNCED_ONLY"),
    ]
    sec2_rows = []
    m15_sig_cache: dict[tuple[str, str], list[dict]] = {}
    for b_lbl, sl_lb, slm in m15_bases:
        for f_lbl, q60, g1, vmin, vmax, ncf, smt_m in m15_filters:
            sigs = detect_sweep_family(tf15, W_US_15_20, True, "4H_EMA", q60, g1, False, "NONE", None, False, sl_lb, slm, 0.0045, 0.035, 24, 6, 8, vmin, vmax, ncf)
            sigs = filter_signals_smt(sigs, smt15_bull, smt15_bear, smt_m)
            m15_sig_cache[(b_lbl, f_lbl)] = sigs
            for em in m15_exits:
                df_tr = simulate_signals(tf15, sigs, em, STD_BINANCE_FEE)
                sec2_rows.append(eval_row(f"{b_lbl} | {f_lbl} | {em}", df_tr, {"AvgSL%": avg_signal_sl_pct(sigs)}))
    df_2 = pd.DataFrame(sec2_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # ═════════════════════════════════════════════════════════════════════════════════════════════
    # SECTION 3: NY ORB Retest (A6) Fee-Survival Test
    # ═════════════════════════════════════════════════════════════════════════════════════════════
    print("[SEC 3] NY ORB Retest Fee-Survival Grid...", flush=True)
    sec3a_rows = []
    best_orb_sigs: list[dict] = []
    best_orb_lbl = ""
    best_orb_score = (-1, -1e9)
    for msl in (0.0045, 0.0055, 0.0065, 0.0080):
        for bm in ("4H_NOCOUNT", "4H_EMA"):
            for slm in (1.00, 0.75, 0.65):
                for vmin in (None, 0.80):
                    lbl = f"ORB_{bm}_SLM{int(slm*100)}_MIN{int(msl*10000):03d}_V{'80' if vmin else 'ALL'}"
                    sigs = detect_ny_orb_retest_v31(tf15, bm, slm, msl, 0.035, vmin, 12)
                    df_tr = simulate_signals(tf15, sigs, "RR25_NOBE", STD_BINANCE_FEE)
                    row = eval_row(lbl, df_tr, {"AvgSL%": avg_signal_sl_pct(sigs)})
                    sec3a_rows.append(row)
                    sc = (1 if row["BothPos"] else 0, float(row["TR_Net$"]))
                    if sc > best_orb_score:
                        best_orb_score = sc
                        best_orb_sigs = sigs
                        best_orb_lbl = lbl
    df_3a = pd.DataFrame(sec3a_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    orb_exits = ["RR20_NOBE", "RR25_NOBE", "RR20_BE15_0R", "V99_LOCK15_ON2R_RR30", "V99_LOCK15_2CLS_RR30", "PARTIAL_65_2R_BE_3R"]
    sec3b_rows = []
    for em in orb_exits:
        df_std = simulate_signals(tf15, best_orb_sigs, em, STD_BINANCE_FEE)
        df_bnb = simulate_signals(tf15, best_orb_sigs, em, BNB_10_FEE)
        sec3b_rows.append(eval_row(f"{best_orb_lbl} | {em} [Std]", df_std))
        sec3b_rows.append(eval_row(f"{best_orb_lbl} | {em} [BNB -10%]", df_bnb))
    df_3b = pd.DataFrame(sec3b_rows).sort_values(["BothPos", "TR_Net$"], ascending=[False, False]).reset_index(drop=True)

    # ═════════════════════════════════════════════════════════════════════════════════════════════
    # SECTION 4: Final Pine v6 Candidate Comparison + Correlation + Yearly Breakdown
    # ═════════════════════════════════════════════════════════════════════════════════════════════
    print("[SEC 4] Final Pine v6 Candidates, Correlation & Yearly Breakdown...", flush=True)
    # Pick top BothPos from 30m (1c), top BothPos from 15m (2), and top ORB (3b Std)
    # Specifically pick 1c winner + runner-up if distinct, 2 winner + runner-up if distinct, and 3b top Std
    final_cands: list[tuple[str, TFData, list[dict], str]] = []

    # Top 30m from 1c
    top_1c = str(df_1c.iloc[0]["Variant"])
    b30_tag, em30 = [p.strip() for p in top_1c.split("|")]
    sigs_30_win = m30_base_sigs if b30_tag == "BASE" else best_30b_sigs
    final_cands.append((f"30m_WIN: {top_1c}", tf30, sigs_30_win, em30))

    # Also include M30_BASE | RR25_NOBE if not already top_1c
    if not (b30_tag == "BASE" and em30 == "RR25_NOBE"):
        final_cands.append(("30m_REF: BASE | RR25_NOBE", tf30, m30_base_sigs, "RR25_NOBE"))

    # Top 15m from Sec 2 (highest ALL_Net$ among BothPos and highest TR_Net$ among BothPos)
    df2_both = df_2[df_2["BothPos"] == True]
    if not df2_both.empty:
        top_2_tr = str(df2_both.iloc[0]["Variant"])
        b15, f15, em15 = [p.strip() for p in top_2_tr.split("|")]
        final_cands.append((f"15m_TR_WIN: {top_2_tr}", tf15, m15_sig_cache[(b15, f15)], em15))

        df2_all_sorted = df2_both.sort_values("ALL_Net$", ascending=False)
        top_2_all = str(df2_all_sorted.iloc[0]["Variant"])
        if top_2_all != top_2_tr:
            b15a, f15a, em15a = [p.strip() for p in top_2_all.split("|")]
            final_cands.append((f"15m_ALL_WIN: {top_2_all}", tf15, m15_sig_cache[(b15a, f15a)], em15a))

    # Top ORB Std from 3b
    df3_std = df_3b[df_3b["Variant"].str.endswith("[Std]")]
    if not df3_std.empty:
        top_3_raw = str(df3_std.iloc[0]["Variant"]).replace(" [Std]", "")
        orb_em = top_3_raw.split("|")[-1].strip()
        final_cands.append((f"ORB_BEST: {top_3_raw}", tf15, best_orb_sigs, orb_em))

    sec4_rows = []
    sec4_logs: dict[str, pd.DataFrame] = {}
    yearly_blocks: list[str] = []
    months_span = 70.9  # 2021-01-01 .. 2026-11-29 (~71 months)

    for cname, tf_obj, sigs, em in final_cands:
        df_std = simulate_signals(tf_obj, sigs, em, STD_BINANCE_FEE)
        df_bnb = simulate_signals(tf_obj, sigs, em, BNB_10_FEE)
        sec4_logs[cname] = df_std

        py_std = pos_years_count(df_std)
        py_bnb = pos_years_count(df_bnb)
        tpm = len(df_std) / months_span
        asl = avg_signal_sl_pct(sigs)

        sec4_rows.append(eval_row(f"{cname} [Std]", df_std, {"PosYrs/6": py_std, "Tr/Mo": tpm, "AvgSL%": asl}))
        sec4_rows.append(eval_row(f"{cname} [BNB -10%]", df_bnb, {"PosYrs/6": py_bnb, "Tr/Mo": tpm, "AvgSL%": asl}))

        yearly_blocks.append(f"### Yıllık Döküm (`Std Binance`): `{cname}`")
        yearly_blocks.append(df_to_md(yearly_table(df_std)))
        yearly_blocks.append("")

    df_4 = pd.DataFrame(sec4_rows)

    # Daily PnL correlation between 30m leader and 15m leader
    corr_lines = []
    keys_30 = [k for k in sec4_logs if k.startswith("30m_WIN")]
    keys_15 = [k for k in sec4_logs if k.startswith("15m_")]
    for k30 in keys_30:
        for k15 in keys_15:
            cal_r, act_r = daily_pnl_correlation(sec4_logs[k30], sec4_logs[k15])
            comb = pd.concat([sec4_logs[k30], sec4_logs[k15]], ignore_index=True).sort_values("entry_ms")
            comb_tr = compute_metrics(comb[comb["split"] == "TRAIN"])
            comb_oo = compute_metrics(comb[comb["split"] == "BLIND_OOS"])
            corr_lines.append(
                f"- **`{k30}` + `{k15}`:** Takvim Günlük Corr = **`{cal_r:.4f}`**, Aktif Günlük Corr = **`{act_r:.4f}`** | "
                f"Birleşik Portföy (`$50`/işlem): `TRAIN +${comb_tr['Net_$']:.2f}` (`DD %{comb_tr['MaxDD%']:.2f}`), "
                f"`OOS +${comb_oo['Net_$']:.2f}` (`DD %{comb_oo['MaxDD%']:.2f}`), "
                f"**Toplam `+${comb_tr['Net_$'] + comb_oo['Net_$']:.2f} Net`**"
            )

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# BTCUSDT (Binance Futures) V3.1 İnce Ayar & Doğrulama Raporu (`2021–2026`)",
        "",
        "- **Parametreler:** Sabit **`$50` risk/işlem** (`%0.5` of `$10,000`), `TRAIN <= 2023-12-31`, `BLIND_OOS >= 2024-01-01`.",
        "- **Maliyet:** `Std Binance` (Maker `%0.02`, Taker+kayma `%0.05+%0.03`, Funding) vs `BNB -10%` (Maker `%0.018`, Taker+kayma `%0.045+%0.03`, Funding).",
        "",
        "## Bölüm 1a — `30m` Lideri (`LON_NY`) Filtre, Seans & `BTC↔ETH SMT` Matrisi (`RR25_NOBE`)",
        df_to_md(df_1a),
        "",
        "## Bölüm 1b — `30m` SL Lookback × `SLM` × `Min SL%` × `Expiry` Grid (`LON_NY`)",
        df_to_md(df_1b),
        "",
        f"## Bölüm 1c — `30m` Çıkış & Kâr Kilidi Matrisi (`BASE` & `{best_30b_label}`)",
        df_to_md(df_1c),
        "",
        "## Bölüm 2 — `15m` Liderleri (`LB12_SLM65` & `LB6_SLM75`) Filtre + `BTC↔ETH SMT` Ablasyonu (İlk 25)",
        df_to_md(df_2.head(25)),
        "",
        "## Bölüm 3a — `NY ORB Retest (A6)` Komisyon Kurtarma Grid (`RR25_NOBE`, İlk 15)",
        df_to_md(df_3a.head(15)),
        "",
        f"## Bölüm 3b — En İyi `NY ORB` (`{best_orb_lbl}`) Çıkış & `BNB -10%` Testi",
        df_to_md(df_3b),
        "",
        "## Bölüm 4 — Final Pine v6 Adayları Kıyaslaması (`Std` vs `BNB -10%`)",
        df_to_md(df_4),
        "",
        "### `30m` + `15m` Günlük PnL Korelasyonu & Birleşik Portföy Etkisi",
        *corr_lines,
        "",
        *yearly_blocks,
    ]
    REPORT_V31_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] V3.1 report saved to {REPORT_V31_PATH}", flush=True)
    print("\n--- SECTION 4 SUMMARY ---", flush=True)
    print(df_4[["Variant", "TR_N", "TR_Net$", "OOS_N", "OOS_Net$", "ALL_Net$", "TR_DD%", "OOS_DD%", "PosYrs/6", "AvgSL%", "BothPos"]].to_string(index=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
