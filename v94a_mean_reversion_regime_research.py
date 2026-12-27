# Tarih / Saat: 2026-12-13 03:32 (+03:00)
"""
V9.4a Mean Reversion & Regime Filter Backtest (Z-Score, Variance Ratio, OU Half-Life, ATR Vol Ratio)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage
(and $1.50/lot LowCost + Raw $0 on USTEC).

Evaluates:
  1. XAUUSD M15 Current V4 Flex (M1a Q60 + 6-Bar SL + G1: T1_T2 & T1_T2_T3, EOD_ONLY RR2.0 & UNLIMITED RR2.5)
  2. XAUUSD M30 & M15 T5 Climax Sweep (V9.1: ALL_POOLS, 1.8x ATR, >=40% wick, MSS Close, EOD_ONLY RR2.0)
  3. USTEC (NQ) M15 V9.0 ORB15_RETEST + M1a (RR1.5 & RR2.0, EOD_ONLY)
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402
from v84_xau_tier_tf_matrix import load_xau_all_tfs  # noqa: E402
from v88_xau_antimanip_research import load_xau_h1_bias  # noqa: E402
from v90_ustec_strategy_research import detect_orb_signals, eval_dual_cost  # noqa: E402
from v91_xau_t5_climax_sweep_research import detect_climax_events  # noqa: E402
from v93_xau_m5_v4flex_research import (  # noqa: E402
    build_v93_signals,
    eval_split_row,
    make_exit_cfg,
    prepare_tf_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v94a_mean_reversion_regime_report.md"

MAIN_FILTERS = [
    "B0_BASE",
    "MR1_NO_CHASE_Z20",
    "MR2_NO_CHASE_Z15",
    "MR3_PULLBACK_Z05",
    "MR4_VR_TREND_090",
    "MR5_VR_REVERT_115",
    "MR6_OU_FAST_MR24",
    "MR7_OU_NO_SNAP8",
    "MR8_VOL_NO_DEAD08",
    "MR9_VOL_NO_PANIC16",
    "MR10_VOL_BAND",
    "C1_Z20_VOL08",
]

T5_FILTERS = [
    "B0_T5_BASE",
    "T5_MR1_STRETCH_Z10",
    "T5_MR2_STRETCH_Z15",
    "T5_MR2b_WIN_Z15",
    "T5_MR3_STRETCH_Z20",
    "T5_MR4_VR_REVERT_110",
    "T5_MR5_OU_MR30",
    "T5_MR6_VOL_EXP11",
    "T5_C1_Z10_VOL11",
]


def compute_mr_regime_features(df: pd.DataFrame) -> dict:
    """Strictly causal rolling Z-Score, Lo-MacKinlay VR(4), OU Half-Life, and ATR Vol Ratio."""
    close = df["close"].astype(np.float64)
    atr = df["atr14"].astype(np.float64)

    ema50 = close.ewm(span=50, adjust=False).mean()
    std50 = close.rolling(50).std(ddof=0)
    z50 = ((close - ema50) / std50.replace(0.0, np.nan)).values.astype(np.float64)

    safe_c = close.where(close > 0.0, np.nan)
    r1 = np.log(safe_c / safe_c.shift(1))
    r4 = np.log(safe_c / safe_c.shift(4))
    v1 = r1.rolling(60).var(ddof=1)
    v4 = r4.rolling(60).var(ddof=1)
    vr4 = (v4 / (4.0 * v1.replace(0.0, np.nan))).values.astype(np.float64)

    x_prev = close.shift(1)
    dx = close - x_prev
    cov = dx.rolling(60).cov(x_prev)
    var = x_prev.rolling(60).var(ddof=1)
    beta = (cov / var.replace(0.0, np.nan)).values.astype(np.float64)

    ou_hl = np.full(len(df), np.inf, dtype=np.float64)
    valid_beta = np.isfinite(beta) & (beta > -1.0) & (beta < -1e-6)
    ou_hl[valid_beta] = -np.log(2.0) / np.log(1.0 + beta[valid_beta])
    ou_hl[np.isnan(beta)] = np.nan

    atr100 = atr.rolling(100).mean()
    vol_ratio = (atr / atr100.replace(0.0, np.nan)).values.astype(np.float64)

    return {
        "z50": z50,
        "vr4": vr4,
        "ou_hl": ou_hl,
        "vol_ratio": vol_ratio,
    }


def _passes_main_filter(flt: str, b: int, d: int, feats: dict) -> bool:
    if flt == "B0_BASE":
        return True
    z = float(feats["z50"][b])
    vr = float(feats["vr4"][b])
    hl = float(feats["ou_hl"][b])
    vol = float(feats["vol_ratio"][b])

    if flt == "MR1_NO_CHASE_Z20":
        return math.isnan(z) or (d * z <= 2.0)
    if flt == "MR2_NO_CHASE_Z15":
        return math.isnan(z) or (d * z <= 1.5)
    if flt == "MR3_PULLBACK_Z05":
        return math.isnan(z) or (d * z <= 0.5)
    if flt == "MR4_VR_TREND_090":
        return math.isnan(vr) or (vr >= 0.90)
    if flt == "MR5_VR_REVERT_115":
        return math.isnan(vr) or (vr <= 1.15)
    if flt == "MR6_OU_FAST_MR24":
        return math.isnan(hl) or (hl <= 24.0)
    if flt == "MR7_OU_NO_SNAP8":
        return math.isnan(hl) or (hl > 8.0)
    if flt == "MR8_VOL_NO_DEAD08":
        return math.isnan(vol) or (vol >= 0.80)
    if flt == "MR9_VOL_NO_PANIC16":
        return math.isnan(vol) or (vol <= 1.60)
    if flt == "MR10_VOL_BAND":
        return math.isnan(vol) or (0.80 <= vol <= 1.60)
    if flt == "C1_Z20_VOL08":
        z_ok = math.isnan(z) or (d * z <= 2.0)
        v_ok = math.isnan(vol) or (vol >= 0.80)
        return z_ok and v_ok
    raise ValueError(f"Unknown main filter: {flt}")


def _passes_t5_filter(flt: str, b: int, d: int, feats: dict) -> bool:
    if flt == "B0_T5_BASE":
        return True
    z_arr = feats["z50"]
    z = float(z_arr[b])
    vr = float(feats["vr4"][b])
    hl = float(feats["ou_hl"][b])
    vol = float(feats["vol_ratio"][b])

    if flt == "T5_MR1_STRETCH_Z10":
        return math.isnan(z) or (-d * z >= 1.0)
    if flt == "T5_MR2_STRETCH_Z15":
        return math.isnan(z) or (-d * z >= 1.5)
    if flt == "T5_MR2b_WIN_Z15":
        w0 = max(0, b - 6)
        win_z = z_arr[w0 : b + 1]
        finite_z = win_z[np.isfinite(win_z)]
        if len(finite_z) == 0:
            return True
        return float(np.min(finite_z)) <= -1.5 if d == 1 else float(np.max(finite_z)) >= 1.5
    if flt == "T5_MR3_STRETCH_Z20":
        return math.isnan(z) or (-d * z >= 2.0)
    if flt == "T5_MR4_VR_REVERT_110":
        return math.isnan(vr) or (vr <= 1.10)
    if flt == "T5_MR5_OU_MR30":
        return math.isnan(hl) or (hl <= 30.0)
    if flt == "T5_MR6_VOL_EXP11":
        return math.isnan(vol) or (vol >= 1.10)
    if flt == "T5_C1_Z10_VOL11":
        z_ok = math.isnan(z) or (-d * z >= 1.0)
        v_ok = math.isnan(vol) or (vol >= 1.10)
        return z_ok and v_ok
    raise ValueError(f"Unknown T5 filter: {flt}")


def filter_signals(sigs: List[SimSignal], feats: dict, flt: str, is_t5: bool = False) -> List[SimSignal]:
    fn = _passes_t5_filter if is_t5 else _passes_main_filter
    return [s for s in sigs if fn(flt, s.bar, s.direction, feats)]


def _verdict(
    both_pos: bool,
    d_tr: float,
    d_oos: float,
    all_net: float,
    base_all_net: float,
    d_dd: float,
    n_trades: int,
    base_n_trades: int,
) -> str:
    if not both_pos:
        return "REJECT"
    retained = (n_trades / base_n_trades) if base_n_trades > 0 else 0.0
    if d_tr > 0.0 and d_oos > 0.0 and retained >= 0.50:
        return "ADOPT-CANDIDATE"
    if d_dd <= -1.0 and base_all_net > 0.0 and all_net >= base_all_net * 0.90:
        return "PROP-SAFER"
    if d_tr > 0.0 or d_oos > 0.0:
        return "MIXED"
    return "REJECT"


def annotate_xau_deltas(rows: List[dict], group_cols: List[str], base_name: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    base_map: Dict[tuple, dict] = {}
    for _, r in df[df["Filter"] == base_name].iterrows():
        key = tuple(r[c] for c in group_cols)
        base_map[key] = r.to_dict()

    d_tr_list, d_oos_list, d_all_list, d_dd_list, verd_list = [], [], [], [], []
    for _, r in df.iterrows():
        key = tuple(r[c] for c in group_cols)
        b = base_map[key]
        d_tr = round(float(r["TR_Net$"]) - float(b["TR_Net$"]), 2)
        d_oos = round(float(r["OOS_Net$"]) - float(b["OOS_Net$"]), 2)
        d_all = round(float(r["ALL_Net$"]) - float(b["ALL_Net$"]), 2)
        max_dd = max(float(r["TR_DD%"]), float(r["OOS_DD%"]))
        base_max_dd = max(float(b["TR_DD%"]), float(b["OOS_DD%"]))
        d_dd = round(max_dd - base_max_dd, 2)
        n_tot = int(r["TR_N"]) + int(r["OOS_N"])
        b_tot = int(b["TR_N"]) + int(b["OOS_N"])

        d_tr_list.append(d_tr)
        d_oos_list.append(d_oos)
        d_all_list.append(d_all)
        d_dd_list.append(d_dd)
        if r["Filter"] == base_name:
            verd_list.append("BASE")
        else:
            verd_list.append(
                _verdict(
                    bool(r["BothPos"]),
                    d_tr,
                    d_oos,
                    float(r["ALL_Net$"]),
                    float(b["ALL_Net$"]),
                    d_dd,
                    n_tot,
                    b_tot,
                )
            )

    df["dTR_Net$"] = d_tr_list
    df["dOOS_Net$"] = d_oos_list
    df["dALL_Net$"] = d_all_list
    df["dMaxDD%"] = d_dd_list
    df["Verdict"] = verd_list
    return df


def annotate_ustec_deltas(rows: List[dict], group_cols: List[str], base_name: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    base_map: Dict[tuple, dict] = {}
    for _, r in df[df["Filter"] == base_name].iterrows():
        key = tuple(r[c] for c in group_cols)
        base_map[key] = r.to_dict()

    d_tr_ecn, d_oos_ecn, d_all_ecn = [], [], []
    d_tr_low, d_oos_low, d_all_low = [], [], []
    d_dd_list, verd_ecn, verd_low = [], [], []

    for _, r in df.iterrows():
        key = tuple(r[c] for c in group_cols)
        b = base_map[key]
        dt_e = round(float(r["TR_ECN$"]) - float(b["TR_ECN$"]), 2)
        do_e = round(float(r["OOS_ECN$"]) - float(b["OOS_ECN$"]), 2)
        da_e = round(float(r["ALL_ECN$"]) - float(b["ALL_ECN$"]), 2)
        dt_l = round(float(r["TR_Low$"]) - float(b["TR_Low$"]), 2)
        do_l = round(float(r["OOS_Low$"]) - float(b["OOS_Low$"]), 2)
        da_l = round(float(r["ALL_Low$"]) - float(b["ALL_Low$"]), 2)
        d_dd = round(float(r["MaxDD_ECN%"]) - float(b["MaxDD_ECN%"]), 2)
        d_dd_l = round(float(r["MaxDD_Low%"]) - float(b["MaxDD_Low%"]), 2)
        n_tot = int(r["TR_N"]) + int(r["OOS_N"])
        b_tot = int(b["TR_N"]) + int(b["OOS_N"])

        d_tr_ecn.append(dt_e)
        d_oos_ecn.append(do_e)
        d_all_ecn.append(da_e)
        d_tr_low.append(dt_l)
        d_oos_low.append(do_l)
        d_all_low.append(da_l)
        d_dd_list.append(d_dd)

        if r["Filter"] == base_name:
            verd_ecn.append("BASE")
            verd_low.append("BASE")
        else:
            verd_ecn.append(_verdict(bool(r["BothPos_ECN"]), dt_e, do_e, float(r["ALL_ECN$"]), float(b["ALL_ECN$"]), d_dd, n_tot, b_tot))
            verd_low.append(_verdict(bool(r["BothPos_Low"]), dt_l, do_l, float(r["ALL_Low$"]), float(b["ALL_Low$"]), d_dd_l, n_tot, b_tot))

    df["dTR_ECN$"] = d_tr_ecn
    df["dOOS_ECN$"] = d_oos_ecn
    df["dALL_ECN$"] = d_all_ecn
    df["dALL_Low$"] = d_all_low
    df["dMaxDD%"] = d_dd_list
    df["Verdict_ECN"] = verd_ecn
    df["Verdict_Low"] = verd_low
    return df


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_ecn = replace(specs["USTEC"], comm_per_lot=7.0)
    ustec_low = replace(specs["USTEC"], comm_per_lot=1.5)

    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_df = load_xau_h1_bias(DEFAULT_DATA_DIR)

    xau_m15_b = prepare_tf_bundle("M15", 15, tf_frames["M15"], h1_df)
    xau_m30_b = prepare_tf_bundle("M30", 30, tf_frames["M30"], h1_df)
    xau_m15_feats = compute_mr_regime_features(xau_m15_b["df"])
    xau_m30_feats = compute_mr_regime_features(xau_m30_b["df"])

    nq_m15_df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, ustec_ecn, "M15")
    assert nq_m15_df is not None, "Failed loading USTEC M15"
    nq_arrs = prep_sim_arrays(nq_m15_df)
    nq_dt = pd.DatetimeIndex(nq_m15_df["time"])
    nq_hm = (nq_dt.hour.values * 60 + nq_dt.minute.values).astype(np.int32)
    nq_tr_end = int(np.where((nq_m15_df["time"] <= TRAIN_END).values)[0][-1])
    nq_max_idx = len(nq_m15_df) - 1
    nq_feats = compute_mr_regime_features(nq_m15_df)

    # ── Section 1: XAUUSD M15 Current V4 Flex (M1a Q60 + 6-Bar SL + G1) ─────────────────────────────
    sec1_rows: List[dict] = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        ex_cfg = make_exit_cfg(cap_mode, rr, None)
        for tier_cfg in ("T1_T2", "T1_T2_T3"):
            base_sigs = build_v93_signals(
                xau_m15_b["evs_6b"],
                xau_m15_b["arrs"],
                xau_m15_b["hm"],
                xau_m15_b["h1_bias"],
                xau_m15_b["recent_bull_clx"],
                xau_m15_b["recent_bear_clx"],
                tier_cfg,
                use_m1a=True,
                use_g1=True,
                ny_only=False,
                use_h1_nocnt=False,
            )
            for flt in MAIN_FILTERS:
                f_sigs = filter_signals(base_sigs, xau_m15_feats, flt, is_t5=False)
                sec1_rows.append(
                    eval_split_row(
                        xau_m15_b,
                        xau_spec,
                        f_sigs,
                        ex_cfg,
                        {"Mode": mode_lbl, "Tier": tier_cfg, "Filter": flt},
                    )
                )

    sec1_df = annotate_xau_deltas(sec1_rows, ["Mode", "Tier"], "B0_BASE")

    p1 = sec1_df[(sec1_df["Mode"] == "EOD_ONLY_RR20") & (sec1_df["Tier"] == "T1_T2_T3") & (sec1_df["Filter"] == "B0_BASE")].iloc[0]
    print(f"[PARITY XAU M15 EOD T1_T2_T3] TR_Net=${p1['TR_Net$']:.2f}, OOS_Net=${p1['OOS_Net$']:.2f}, ALL_Net=${p1['ALL_Net$']:.2f}")

    # ── Section 2: XAUUSD T5 Climax Sweep (M30 & M15, EOD_ONLY RR2.0) ───────────────────────────────
    sec2_rows: List[dict] = []
    ex_t5 = make_exit_cfg("EOD_ONLY", 2.0, None)
    for tf_name, bundle, feats in [("M30", xau_m30_b, xau_m30_feats), ("M15", xau_m15_b, xau_m15_feats)]:
        t5_base_sigs, _, _ = detect_climax_events(
            bundle["df"],
            MT5_PROFILE,
            pool_scope="ALL_POOLS",
            atr_mult=1.8,
            min_wick=0.40,
            entry_mode="CLOSE",
            htf_scope="ANY_4H",
        )
        for flt in T5_FILTERS:
            f_sigs = filter_signals(t5_base_sigs, feats, flt, is_t5=True)
            sec2_rows.append(
                eval_split_row(
                    bundle,
                    xau_spec,
                    f_sigs,
                    ex_t5,
                    {"TF": tf_name, "Mode": "EOD_ONLY_RR20", "Filter": flt},
                )
            )

    sec2_df = annotate_xau_deltas(sec2_rows, ["TF", "Mode"], "B0_T5_BASE")

    # ── Section 3: USTEC (NQ) M15 V9.0 ORB15_RETEST + M1a (EOD_ONLY RR1.5 & RR2.0) ─────────────────
    nq_base_sigs = detect_orb_signals(nq_m15_df, orb_mins=15, entry_mode="RETEST", use_m1a=True)
    sec3_rows: List[dict] = []
    for rr in (1.5, 2.0):
        mode_lbl = f"EOD_RR{int(rr * 10)}"
        for flt in MAIN_FILTERS:
            f_sigs = filter_signals(nq_base_sigs, nq_feats, flt, is_t5=False)
            m = eval_dual_cost(
                nq_arrs,
                nq_hm,
                15,
                f_sigs,
                rr,
                "EOD_ONLY",
                ustec_ecn,
                ustec_low,
                0.010,
                nq_tr_end,
                nq_max_idx,
            )
            row = {"Mode": mode_lbl, "Filter": flt}
            for k, v in m.items():
                row[k] = round(v, 2) if isinstance(v, float) else v
            sec3_rows.append(row)

    sec3_df = annotate_ustec_deltas(sec3_rows, ["Mode"], "B0_BASE")

    p2 = sec3_df[(sec3_df["Mode"] == "EOD_RR15") & (sec3_df["Filter"] == "B0_BASE")].iloc[0]
    print(f"[PARITY USTEC M15 ORB15 RR1.5] TR_ECN=${p2['TR_ECN$']:.2f}, OOS_ECN=${p2['OOS_ECN$']:.2f}, ALL_ECN=${p2['ALL_ECN$']:.2f}")

    # Collect summary winners across all sections
    xau_wins = sec1_df[sec1_df["Verdict"].isin(["ADOPT-CANDIDATE", "PROP-SAFER"])][
        ["Mode", "Tier", "Filter", "SigCnt", "TR_Net$", "OOS_Net$", "ALL_Net$", "dTR_Net$", "dOOS_Net$", "dMaxDD%", "Verdict"]
    ]
    t5_wins = sec2_df[sec2_df["Verdict"].isin(["ADOPT-CANDIDATE", "PROP-SAFER"])][
        ["TF", "Mode", "Filter", "SigCnt", "TR_Net$", "OOS_Net$", "ALL_Net$", "dTR_Net$", "dOOS_Net$", "dMaxDD%", "Verdict"]
    ]
    nq_wins = sec3_df[
        sec3_df["Verdict_ECN"].isin(["ADOPT-CANDIDATE", "PROP-SAFER"])
        | sec3_df["Verdict_Low"].isin(["ADOPT-CANDIDATE", "PROP-SAFER"])
    ][
        ["Mode", "Filter", "SigCnt", "TR_ECN$", "OOS_ECN$", "ALL_ECN$", "ALL_Low$", "dTR_ECN$", "dOOS_ECN$", "dMaxDD%", "Verdict_ECN", "Verdict_Low"]
    ]

    lines = [
        "<!-- Tarih / Saat: 2026-12-13 03:32 (+03:00) -->",
        "# `V9.4a` Mean Reversion & Rejim Filtresi Backtest Raporu (`Z-Score · Variance Ratio · OU Half-Life · ATR Vol Ratio`)",
        "",
        "> **Kurallar:** Sıfır lookahead, `%1.00` dinamik risk, gerçek tarihsel spread + kayma + `$7/lot` ECN (USTEC için yanında `$1.50/lot` LowCost + `Raw$`). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.",
        "",
        f"- **Parity `XAU M15 EOD_RR20 T1_T2_T3`:** `TR_Net = ${p1['TR_Net$']:.2f}`, `OOS_Net = ${p1['OOS_Net$']:.2f}`, `ALL_Net = ${p1['ALL_Net$']:.2f}`",
        f"- **Parity `USTEC M15 ORB15_RETEST RR1.5`:** `TR_ECN = ${p2['TR_ECN$']:.2f}`, `OOS_ECN = ${p2['OOS_ECN$']:.2f}`, `ALL_ECN = ${p2['ALL_ECN$']:.2f}`",
        "",
        "## Özet — `ADOPT-CANDIDATE` & `PROP-SAFER` Adayları",
        "### XAU M15 V4 Flex Adayları",
        df_to_md(xau_wins) if not xau_wins.empty else "_Aday çıkmadı._",
        "",
        "### XAU T5 Climax Sweep Adayları",
        df_to_md(t5_wins) if not t5_wins.empty else "_Aday çıkmadı._",
        "",
        "### USTEC M15 ORB15 Adayları",
        df_to_md(nq_wins) if not nq_wins.empty else "_Aday çıkmadı._",
        "",
        "## 1. Bölüm — `XAUUSD M15` Güncel `V4 Flex` (`T1_T2` & `T1_T2_T3`)",
        df_to_md(sec1_df),
        "",
        "## 2. Bölüm — `XAUUSD` `T5 Climax Sweep` (`M30` & `M15`, `EOD_ONLY RR2.0`)",
        df_to_md(sec2_df),
        "",
        "## 3. Bölüm — `USTEC (NQ)` `M15 ORB15_RETEST + M1a` (`EOD_ONLY`)",
        df_to_md(sec3_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
