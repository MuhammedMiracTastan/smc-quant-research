# Tarih / Saat: 2026-12-13 03:38 (+03:00)
"""
V9.4b Black-Scholes Expected Move (One-Touch P_touch), VaR/CVaR Dynamic Sizing & Joint XAU+NQ Prop Lab
Zero lookahead, zero paid APIs, %1.0 base risk, $7/lot ECN + historical spread + slippage
(and $1.50/lot LowCost + Raw $0 on USTEC).

Sections:
  1. Black-Scholes Expected Move (P_touch before EOD) Filter & TP Cap
  2. VaR / CVaR & Dynamic Risk Sizing (Vol-Target, DD-Throttle, Rolling 95% CVaR Budget, V9.4a Tiering)
  3. XAUUSD + USTEC Joint Portfolio VaR / CVaR & 10,000-Path Block-Bootstrap Monte Carlo Prop Lab
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v84_xau_tier_tf_matrix import load_xau_all_tfs  # noqa: E402
from v88_xau_antimanip_research import load_xau_h1_bias  # noqa: E402
from v90_ustec_strategy_research import detect_orb_signals  # noqa: E402
from v93_xau_m5_v4flex_research import build_v93_signals, prepare_tf_bundle  # noqa: E402
from v94a_mean_reversion_regime_research import compute_mr_regime_features  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v94b_var_cvar_expmove_report.md"

EM_VARIANTS = [
    "EM0_BASE",
    "EM1_SKIP_P25",
    "EM2_SKIP_P35",
    "EM3_CAP_10SIG",
    "EM4_CAP_10SIG_SKIP",
    "EM5_CAP_12SIG",
]

RISK_MODES = [
    ("R0_FIXED_100", "FIXED_100", 0.010),
    ("R1_FIXED_050", "FIXED_050", 0.005),
    ("R2_VOL_TARG", "VOL_TARG", 0.010),
    ("R3_DD_THROTTLE", "DD_THROTTLE", 0.010),
    ("R4_CVAR_BUDGET", "CVAR_BUDGET", 0.010),
    ("R5_V94A_TIER", "V94A_TIER", 0.010),
]


def compute_em_features(df: pd.DataFrame, bar_mins: int = 15, eod_hm: int = 22 * 60 + 30) -> dict:
    """Causal Black-Scholes rolling log-return sigma and 1-sigma Expected Move to EOD."""
    close = df["close"].astype(np.float64)
    safe_c = close.where(close > 0.0, np.nan)
    log_ret = np.log(safe_c / safe_c.shift(1))
    sigma_bar = log_ret.rolling(100).std(ddof=1).values.astype(np.float64)

    dt = pd.DatetimeIndex(df["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    t_rem = np.where(hm < eod_hm, np.maximum(1, (eod_hm - hm) // bar_mins), 1).astype(np.float64)
    c_arr = close.values.astype(np.float64)
    em_1s = c_arr * sigma_bar * np.sqrt(t_rem)

    return {
        "sigma_bar": sigma_bar,
        "t_rem": t_rem,
        "em_1s": em_1s,
    }


def apply_em_policy(
    sigs: List[SimSignal],
    em_feats: dict,
    tp_rr: float,
    policy: str,
) -> Tuple[List[SimSignal], List[Optional[float]]]:
    """Filters signals or attaches 1-sigma/1.2-sigma Expected Move TP caps strictly causally."""
    if policy == "EM0_BASE":
        return sigs, [None] * len(sigs)

    em_1s = em_feats["em_1s"]
    kept: List[SimSignal] = []
    caps: List[Optional[float]] = []

    for s in sigs:
        em = float(em_1s[s.bar])
        rd = abs(s.entry_req - s.sl_px)
        if not np.isfinite(em) or em <= 0.0 or rd <= 0.0:
            kept.append(s)
            caps.append(None)
            continue

        tp_dist = tp_rr * rd
        z_tp = tp_dist / em
        p_touch = math.erfc(z_tp / math.sqrt(2.0))

        if policy == "EM1_SKIP_P25":
            if p_touch < 0.25:
                continue
            kept.append(s)
            caps.append(None)
        elif policy == "EM2_SKIP_P35":
            if p_touch < 0.35:
                continue
            kept.append(s)
            caps.append(None)
        elif policy == "EM3_CAP_10SIG":
            kept.append(s)
            caps.append(em if 1.2 * rd <= em < tp_dist else None)
        elif policy == "EM4_CAP_10SIG_SKIP":
            if em < 1.2 * rd:
                continue
            kept.append(s)
            caps.append(em if em < tp_dist else None)
        elif policy == "EM5_CAP_12SIG":
            c_dist = 1.2 * em
            kept.append(s)
            caps.append(c_dist if 1.2 * rd <= c_dist < tp_dist else None)
        else:
            raise ValueError(f"Unknown EM policy: {policy}")

    return kept, caps


def _calc_var_cvar(ret_pcts: List[float], alpha: float = 0.05) -> Tuple[float, float]:
    """Returns positive loss magnitudes (DayVaR95%, DayCVaR95%) over daily closed returns (%)."""
    if not ret_pcts:
        return 0.0, 0.0
    arr = np.sort(np.array(ret_pcts, dtype=np.float64))
    k = max(1, int(math.floor(alpha * len(arr))))
    q = float(np.quantile(arr, alpha))
    tail = arr[:k]
    cvar = float(np.mean(tail))
    return max(0.0, -q), max(0.0, -cvar)


def sim_v94b(
    arrs: dict,
    hm_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    tp_rr: float,
    cap_mode: str,
    spec: AssetSpec,
    base_risk_pct: float,
    start_bar: int,
    end_bar: int,
    cap_dist_list: Optional[List[Optional[float]]] = None,
    risk_mode: str = "FIXED_100",
    feats: Optional[dict] = None,
) -> dict:
    """Exact sim_eod_xau parity simulator with optional TP cap, dynamic risk sizing, and daily return series."""
    o = arrs["o"]
    h = arrs["h"]
    l = arrs["l"]
    c = arrs["c"]
    spr = arrs["spr"]
    dates = arrs["day_ids"]
    n = arrs["n"]

    if cap_dist_list is None:
        cap_dist_list = [None] * len(signals)

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    worst_day_dd = 0.0
    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_worst_dd = 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    use_eod = cap_mode != "UNLIMITED"
    max_bars_cap = 192
    eod_hm = 22 * 60 + 30

    throttled = False
    r_hist: List[float] = []
    risk_used_pcts: List[float] = []
    raw_list: List[float] = []
    net_list: List[float] = []
    day_ret_pct_map: Dict[int, float] = {}
    day_open_bal_map: Dict[int, float] = {}
    day_pnl_map: Dict[int, float] = {}

    for sig, cap_dist in zip(signals, cap_dist_list):
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d = sig.direction
        sl_px = sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        eff_rr_est = tp_rr
        if cap_dist is not None:
            rd_req = abs(sig.entry_req - sl_px)
            if rd_req > 0 and 1.2 * rd_req <= cap_dist < tp_rr * rd_req:
                eff_rr_est = cap_dist / rd_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = o[fill_bar]
            actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        else:
            tp_ref = sig.entry_req + d * eff_rr_est * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + 8) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                if d == 1 and (l[j] + spr_j <= sig.entry_req <= h[j] + spr_j or o[j] + spr_j <= sig.entry_req):
                    raw_entry = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    actual_entry = raw_entry + slip_px * 0.5
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    raw_entry = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    actual_entry = raw_entry - slip_px * 0.5
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue
        if use_eod and hm_arr[fill_bar] >= eod_hm:
            continue

        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        fill_day = int(dates[fill_bar])
        if cur_day != fill_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        # Causal dynamic risk sizing
        cur_dd = max(0.0, (peak_eq - bal) / peak_eq) if peak_eq > 0 else 0.0
        if risk_mode in ("FIXED_100", "FIXED_050"):
            eff_risk = base_risk_pct
        elif risk_mode == "VOL_TARG":
            vr = float(feats["vol_ratio"][sig.bar]) if feats is not None else math.nan
            eff_risk = min(0.010, max(0.005, 0.010 / vr)) if (np.isfinite(vr) and vr > 0.0) else 0.010
        elif risk_mode == "DD_THROTTLE":
            if cur_dd >= 0.04:
                throttled = True
            elif cur_dd < 0.02:
                throttled = False
            eff_risk = 0.005 if throttled else 0.010
        elif risk_mode == "CVAR_BUDGET":
            if len(r_hist) < 15:
                eff_risk = 0.0075
            else:
                win_r = np.sort(np.array(r_hist[-30:], dtype=np.float64))
                k_tail = max(2, int(math.ceil(0.05 * len(win_r))))
                cvar_r = float(np.mean(win_r[:k_tail]))
                cvar_mag = max(1.0, abs(min(0.0, cvar_r)))
                eff_risk = min(0.010, max(0.005, 0.0125 / cvar_mag))
            if cur_dd >= 0.04:
                eff_risk = 0.005
        elif risk_mode == "V94A_TIER":
            z = float(feats["z50"][sig.bar]) if feats is not None else math.nan
            vr = float(feats["vol_ratio"][sig.bar]) if feats is not None else math.nan
            stretched = np.isfinite(z) and (d * z > 1.5)
            bad_vol = np.isfinite(vr) and (vr < 0.80 or vr > 1.60)
            eff_risk = 0.005 if (stretched or bad_vol) else 0.010
        else:
            raise ValueError(f"Unknown risk_mode: {risk_mode}")

        lots = max(spec.vol_min, math.floor((bal * eff_risk / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        eff_rr = tp_rr
        if cap_dist is not None and 1.2 * rd <= cap_dist < tp_rr * rd:
            eff_rr = cap_dist / rd

        tp_px = actual_entry + d * eff_rr * rd
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = int(dates[k])
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (
                    (c[k - 1] - actual_entry) * lots * spec.usd_per_unit
                    if d == 1
                    else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                )
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_px - slip_px) if d == 1 else min(ask_hi + slip_px, sl_px + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_tp = raw_entry + d * eff_rr * abs(raw_entry - sl_px)
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        risk_usd = lots * rd * spec.usd_per_unit
        r_hist.append(net_pnl / max(risk_usd, 1e-9))
        risk_used_pcts.append(eff_risk * 100.0)

        ex_day = int(dates[exit_bar])
        if ex_day not in day_open_bal_map:
            day_open_bal_map[ex_day] = bal
            day_pnl_map[ex_day] = 0.0
        day_pnl_map[ex_day] += net_pnl

        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))
        busy_until = exit_bar
        raw_list.append(raw_pnl)
        net_list.append(net_pnl)

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)

    for dk, pnl_d in day_pnl_map.items():
        day_ret_pct_map[dk] = 100.0 * pnl_d / max(day_open_bal_map[dk], 1e-9)

    if not net_list:
        return {
            "N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0,
            "MaxDD%": 0.0, "WDay%": 0.0, "Calmar": 0.0, "AvgRisk%": 0.0,
            "DayVaR95%": 0.0, "DayCVaR95%": 0.0, "day_ret_pct": {},
        }

    arr_n = np.array(net_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    net_sum = float(arr_n.sum())
    ret_pct_tot = 100.0 * net_sum / INITIAL_BALANCE
    calmar = ret_pct_tot / max(max_tot_dd, 0.01)
    d_var, d_cvar = _calc_var_cvar(list(day_ret_pct_map.values()))

    return {
        "N": len(net_list),
        "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)),
        "Net$": net_sum,
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd),
        "WDay%": float(worst_day_dd),
        "Calmar": float(calmar),
        "AvgRisk%": float(np.mean(risk_used_pcts)),
        "DayVaR95%": float(d_var),
        "DayCVaR95%": float(d_cvar),
        "day_ret_pct": day_ret_pct_map,
    }


def eval_xau_split(
    bundle: dict,
    spec: AssetSpec,
    sigs: List[SimSignal],
    tp_rr: float,
    cap_mode: str,
    base_risk_pct: float,
    cap_dist_list: Optional[List[Optional[float]]],
    risk_mode: str,
    feats: Optional[dict],
    extra: dict,
) -> dict:
    arrs = bundle["arrs"]
    hm = bundle["hm"]
    tr_end = bundle["tr_end"]
    max_idx = bundle["max_idx"]

    tr_m = sim_v94b(arrs, hm, 15, sigs, tp_rr, cap_mode, spec, base_risk_pct, 0, tr_end, cap_dist_list, risk_mode, feats)
    oo_m = sim_v94b(arrs, hm, 15, sigs, tp_rr, cap_mode, spec, base_risk_pct, tr_end + 1, max_idx, cap_dist_list, risk_mode, feats)

    row = dict(extra)
    row.update({
        "SigCnt": len(sigs),
        "TR_N": tr_m["N"],
        "TR_Win%": round(tr_m["Win%"], 2),
        "TR_Raw$": round(tr_m["Raw$"], 2),
        "TR_Net$": round(tr_m["Net$"], 2),
        "TR_PF": round(tr_m["PF"], 2),
        "TR_DD%": round(tr_m["MaxDD%"], 2),
        "TR_Calmar": round(tr_m["Calmar"], 2),
        "OOS_N": oo_m["N"],
        "OOS_Win%": round(oo_m["Win%"], 2),
        "OOS_Raw$": round(oo_m["Raw$"], 2),
        "OOS_Net$": round(oo_m["Net$"], 2),
        "OOS_PF": round(oo_m["PF"], 2),
        "OOS_DD%": round(oo_m["MaxDD%"], 2),
        "OOS_Calmar": round(oo_m["Calmar"], 2),
        "OOS_CVaR95%": round(oo_m["DayCVaR95%"], 2),
        "AvgRisk%": round(0.5 * (tr_m["AvgRisk%"] + oo_m["AvgRisk%"]), 2),
        "ALL_Raw$": round(tr_m["Raw$"] + oo_m["Raw$"], 2),
        "ALL_Net$": round(tr_m["Net$"] + oo_m["Net$"], 2),
        "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
    })
    return row


def eval_nq_split(
    arrs: dict,
    hm: np.ndarray,
    tr_end: int,
    max_idx: int,
    spec_ecn: AssetSpec,
    spec_low: AssetSpec,
    sigs: List[SimSignal],
    tp_rr: float,
    base_risk_pct: float,
    cap_dist_list: Optional[List[Optional[float]]],
    risk_mode: str,
    feats: Optional[dict],
    extra: dict,
) -> dict:
    tr_e = sim_v94b(arrs, hm, 15, sigs, tp_rr, "EOD_ONLY", spec_ecn, base_risk_pct, 0, tr_end, cap_dist_list, risk_mode, feats)
    oo_e = sim_v94b(arrs, hm, 15, sigs, tp_rr, "EOD_ONLY", spec_ecn, base_risk_pct, tr_end + 1, max_idx, cap_dist_list, risk_mode, feats)
    tr_l = sim_v94b(arrs, hm, 15, sigs, tp_rr, "EOD_ONLY", spec_low, base_risk_pct, 0, tr_end, cap_dist_list, risk_mode, feats)
    oo_l = sim_v94b(arrs, hm, 15, sigs, tp_rr, "EOD_ONLY", spec_low, base_risk_pct, tr_end + 1, max_idx, cap_dist_list, risk_mode, feats)

    row = dict(extra)
    row.update({
        "SigCnt": len(sigs),
        "TR_N": tr_e["N"],
        "TR_Win%": round(tr_e["Win%"], 2),
        "TR_Raw$": round(tr_e["Raw$"], 2),
        "TR_ECN$": round(tr_e["Net$"], 2),
        "TR_Low$": round(tr_l["Net$"], 2),
        "TR_DD_ECN%": round(tr_e["MaxDD%"], 2),
        "OOS_N": oo_e["N"],
        "OOS_Win%": round(oo_e["Win%"], 2),
        "OOS_Raw$": round(oo_e["Raw$"], 2),
        "OOS_ECN$": round(oo_e["Net$"], 2),
        "OOS_Low$": round(oo_l["Net$"], 2),
        "OOS_DD_ECN%": round(oo_e["MaxDD%"], 2),
        "OOS_CVaR95%": round(oo_e["DayCVaR95%"], 2),
        "AvgRisk%": round(0.5 * (tr_e["AvgRisk%"] + oo_e["AvgRisk%"]), 2),
        "ALL_Raw$": round(tr_e["Raw$"] + oo_e["Raw$"], 2),
        "ALL_ECN$": round(tr_e["Net$"] + oo_e["Net$"], 2),
        "ALL_Low$": round(tr_l["Net$"] + oo_l["Net$"], 2),
        "MaxDD_ECN%": round(max(tr_e["MaxDD%"], oo_e["MaxDD%"]), 2),
        "MaxDD_Low%": round(max(tr_l["MaxDD%"], oo_l["MaxDD%"]), 2),
        "BothPos_ECN": bool(tr_e["Net$"] > 0 and oo_e["Net$"] > 0),
        "BothPos_Low": bool(tr_l["Net$"] > 0 and oo_l["Net$"] > 0),
    })
    return row


def run_block_bootstrap_mc(
    daily_rets: np.ndarray,
    n_paths: int = 10000,
    horizon: int = 250,
    block_len: int = 10,
    seed: int = 42,
) -> dict:
    """10,000-path circular block-bootstrap Monte Carlo for Prop Challenge (+8% target, -5% daily, -10% total)."""
    rng = np.random.default_rng(seed)
    n_days = len(daily_rets)
    n_blocks = int(math.ceil(horizon / block_len))
    starts = rng.integers(0, n_days, size=(n_paths, n_blocks))
    offsets = np.arange(block_len, dtype=np.int32)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n_days
    paths = daily_rets[idx].reshape(n_paths, n_blocks * block_len)[:, :horizon]

    # Compound equity path-by-path
    eq = np.ones(n_paths, dtype=np.float64)
    peak = np.ones(n_paths, dtype=np.float64)
    max_dd = np.zeros(n_paths, dtype=np.float64)
    pass_8 = np.zeros(n_paths, dtype=bool)
    fail_day = np.zeros(n_paths, dtype=bool)
    fail_tot = np.zeros(n_paths, dtype=bool)
    active = np.ones(n_paths, dtype=bool)

    for t in range(horizon):
        r_t = paths[:, t]
        # Daily breach check (-5% daily loss)
        day_breach = active & (r_t <= -0.05)
        fail_day |= day_breach

        eq = np.where(active, eq * (1.0 + r_t), eq)
        peak = np.maximum(peak, eq)
        dd_t = (peak - eq) / np.maximum(peak, 1e-9)
        max_dd = np.maximum(max_dd, dd_t)

        tot_breach = active & (~day_breach) & (dd_t >= 0.10)
        fail_tot |= tot_breach

        hit_target = active & (~day_breach) & (~tot_breach) & (eq >= 1.08)
        pass_8 |= hit_target
        active &= ~(day_breach | tot_breach | hit_target)
        if not np.any(active):
            break

    # Also compute full-horizon unstopped MaxDD distribution for risk sizing comparison
    eq_full = np.cumprod(1.0 + paths, axis=1)
    eq_full_pre = np.concatenate([np.ones((n_paths, 1), dtype=np.float64), eq_full], axis=1)
    peak_full = np.maximum.accumulate(eq_full_pre, axis=1)
    dd_full = np.max((peak_full - eq_full_pre) / np.maximum(peak_full, 1e-9), axis=1) * 100.0
    ret_full = (eq_full[:, -1] - 1.0) * 100.0

    return {
        "MC_Pass8%": round(100.0 * float(np.mean(pass_8)), 2),
        "MC_FailDay5%": round(100.0 * float(np.mean(fail_day)), 2),
        "MC_FailTot10%": round(100.0 * float(np.mean(fail_tot)), 2),
        "MC_DD_Med%": round(float(np.median(dd_full)), 2),
        "MC_DD_p95%": round(float(np.quantile(dd_full, 0.95)), 2),
        "MC_P(DD>=10%)": round(100.0 * float(np.mean(dd_full >= 10.0)), 2),
        "MC_250d_RetMed%": round(float(np.median(ret_full)), 2),
    }


def eval_portfolio_series(name: str, daily_rets: np.ndarray) -> dict:
    """Computes historical return, DD, VaR95, CVaR95, Calmar, and 10k MC Prop metrics."""
    eq = np.cumprod(1.0 + daily_rets)
    eq_pre = np.concatenate([[1.0], eq])
    peak = np.maximum.accumulate(eq_pre)
    dd = (peak - eq_pre) / np.maximum(peak, 1e-9) * 100.0
    max_dd = float(np.max(dd))
    all_ret = (float(eq[-1]) - 1.0) * 100.0
    worst_day = max(0.0, -float(np.min(daily_rets)) * 100.0)
    nz_rets = (daily_rets[daily_rets != 0.0] * 100.0).tolist()
    d_var, d_cvar = _calc_var_cvar(nz_rets)
    calmar = all_ret / max(max_dd, 0.01)

    mc = run_block_bootstrap_mc(daily_rets)
    row = {
        "Portfolio": name,
        "Days": int(len(daily_rets)),
        "ActiveDays": int(np.sum(daily_rets != 0.0)),
        "HistRet%": round(all_ret, 2),
        "HistMaxDD%": round(max_dd, 2),
        "WorstDay%": round(worst_day, 2),
        "ActiveVaR95%": round(d_var, 2),
        "ActiveCVaR95%": round(d_cvar, 2),
        "Calmar": round(calmar, 2),
    }
    row.update(mc)
    return row


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_ecn = replace(specs["USTEC"], comm_per_lot=7.0)
    ustec_low = replace(specs["USTEC"], comm_per_lot=1.5)

    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_df = load_xau_h1_bias(DEFAULT_DATA_DIR)
    xau_b = prepare_tf_bundle("M15", 15, tf_frames["M15"], h1_df)
    xau_feats = compute_mr_regime_features(xau_b["df"])
    xau_em = compute_em_features(xau_b["df"], bar_mins=15, eod_hm=22 * 60 + 30)

    nq_df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, ustec_ecn, "M15")
    assert nq_df is not None, "Failed loading USTEC M15"
    nq_arrs = prep_sim_arrays(nq_df)
    nq_dt = pd.DatetimeIndex(nq_df["time"])
    nq_hm = (nq_dt.hour.values * 60 + nq_dt.minute.values).astype(np.int32)
    nq_tr_end = int(np.where((nq_df["time"] <= TRAIN_END).values)[0][-1])
    nq_max_idx = len(nq_df) - 1
    nq_feats = compute_mr_regime_features(nq_df)
    nq_em = compute_em_features(nq_df, bar_mins=15, eod_hm=22 * 60 + 30)

    xau_sigs_t12 = build_v93_signals(
        xau_b["evs_6b"], xau_b["arrs"], xau_b["hm"], xau_b["h1_bias"],
        xau_b["recent_bull_clx"], xau_b["recent_bear_clx"],
        "T1_T2", use_m1a=True, use_g1=True, ny_only=False, use_h1_nocnt=False,
    )
    xau_sigs_t123 = build_v93_signals(
        xau_b["evs_6b"], xau_b["arrs"], xau_b["hm"], xau_b["h1_bias"],
        xau_b["recent_bull_clx"], xau_b["recent_bear_clx"],
        "T1_T2_T3", use_m1a=True, use_g1=True, ny_only=False, use_h1_nocnt=False,
    )
    nq_sigs = detect_orb_signals(nq_df, orb_mins=15, entry_mode="RETEST", use_m1a=True)

    # ── Section 1: Black-Scholes Expected Move (P_touch before EOD) ─────────────────────────────────
    sec1_xau_rows: List[dict] = []
    for tier_lbl, sigs in [("T1_T2", xau_sigs_t12), ("T1_T2_T3", xau_sigs_t123)]:
        for pol in EM_VARIANTS:
            f_sigs, caps = apply_em_policy(sigs, xau_em, 2.0, pol)
            sec1_xau_rows.append(
                eval_xau_split(
                    xau_b, xau_spec, f_sigs, 2.0, "EOD_ONLY", 0.010, caps, "FIXED_100", xau_feats,
                    {"Tier": tier_lbl, "Mode": "EOD_RR20", "Policy": pol},
                )
            )
    sec1_xau_df = pd.DataFrame(sec1_xau_rows)

    p1 = sec1_xau_df[(sec1_xau_df["Tier"] == "T1_T2_T3") & (sec1_xau_df["Policy"] == "EM0_BASE")].iloc[0]
    print(f"[PARITY XAU M15 EOD T1_T2_T3] TR_Net=${p1['TR_Net$']:.2f}, OOS_Net=${p1['OOS_Net$']:.2f}, ALL_Net=${p1['ALL_Net$']:.2f}")

    sec1_nq_rows: List[dict] = []
    for rr in (1.5, 2.0):
        for pol in EM_VARIANTS:
            f_sigs, caps = apply_em_policy(nq_sigs, nq_em, rr, pol)
            sec1_nq_rows.append(
                eval_nq_split(
                    nq_arrs, nq_hm, nq_tr_end, nq_max_idx, ustec_ecn, ustec_low,
                    f_sigs, rr, 0.010, caps, "FIXED_100", nq_feats,
                    {"Mode": f"EOD_RR{int(rr * 10)}", "Policy": pol},
                )
            )
    sec1_nq_df = pd.DataFrame(sec1_nq_rows)

    p2 = sec1_nq_df[(sec1_nq_df["Mode"] == "EOD_RR15") & (sec1_nq_df["Policy"] == "EM0_BASE")].iloc[0]
    print(f"[PARITY USTEC M15 ORB15 RR1.5] TR_ECN=${p2['TR_ECN$']:.2f}, OOS_ECN=${p2['OOS_ECN$']:.2f}, ALL_ECN=${p2['ALL_ECN$']:.2f}")

    # ── Section 2: VaR / CVaR & Dynamic Risk Sizing ─────────────────────────────────────────────────
    sec2_xau_rows: List[dict] = []
    for tier_lbl, sigs, cap_mode, rr in [
        ("T1_T2_T3", xau_sigs_t123, "EOD_ONLY", 2.0),
        ("T1_T2", xau_sigs_t12, "EOD_ONLY", 2.0),
        ("T1_T2_T3", xau_sigs_t123, "UNLIMITED", 2.5),
    ]:
        m_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for r_lbl, r_mode, b_risk in RISK_MODES:
            sec2_xau_rows.append(
                eval_xau_split(
                    xau_b, xau_spec, sigs, rr, cap_mode, b_risk, None, r_mode, xau_feats,
                    {"Tier": tier_lbl, "Mode": m_lbl, "RiskMode": r_lbl},
                )
            )
    sec2_xau_df = pd.DataFrame(sec2_xau_rows)

    sec2_nq_rows: List[dict] = []
    for r_lbl, r_mode, b_risk in RISK_MODES:
        sec2_nq_rows.append(
            eval_nq_split(
                nq_arrs, nq_hm, nq_tr_end, nq_max_idx, ustec_ecn, ustec_low,
                nq_sigs, 1.5, b_risk, None, r_mode, nq_feats,
                {"Mode": "EOD_RR15", "RiskMode": r_lbl},
            )
        )
    sec2_nq_df = pd.DataFrame(sec2_nq_rows)

    # ── Section 3: Joint XAU + NQ Portfolio VaR / CVaR & 10,000-Path Block-Bootstrap MC ─────────────
    nq_days = set(int(d) for d in np.unique(nq_arrs["day_ids"]) if d >= 20220101)
    xau_days = set(int(d) for d in np.unique(xau_b["arrs"]["day_ids"]) if d >= 20220101)
    common_days = sorted(nq_days & xau_days)
    assert len(common_days) >= 500, f"Too few common days: {len(common_days)}"

    xau_s_idx = int(np.where(xau_b["arrs"]["day_ids"] >= 20220101)[0][0])
    nq_s_idx = int(np.where(nq_arrs["day_ids"] >= 20220101)[0][0])

    xau_100 = sim_v94b(xau_b["arrs"], xau_b["hm"], 15, xau_sigs_t123, 2.0, "EOD_ONLY", xau_spec, 0.010, xau_s_idx, xau_b["max_idx"], None, "FIXED_100", xau_feats)
    xau_050 = sim_v94b(xau_b["arrs"], xau_b["hm"], 15, xau_sigs_t123, 2.0, "EOD_ONLY", xau_spec, 0.005, xau_s_idx, xau_b["max_idx"], None, "FIXED_050", xau_feats)
    xau_075 = sim_v94b(xau_b["arrs"], xau_b["hm"], 15, xau_sigs_t123, 2.0, "EOD_ONLY", xau_spec, 0.0075, xau_s_idx, xau_b["max_idx"], None, "FIXED_100", xau_feats)
    xau_thr = sim_v94b(xau_b["arrs"], xau_b["hm"], 15, xau_sigs_t123, 2.0, "EOD_ONLY", xau_spec, 0.010, xau_s_idx, xau_b["max_idx"], None, "DD_THROTTLE", xau_feats)

    nq_ecn_100 = sim_v94b(nq_arrs, nq_hm, 15, nq_sigs, 1.5, "EOD_ONLY", ustec_ecn, 0.010, nq_s_idx, nq_max_idx, None, "FIXED_100", nq_feats)
    nq_ecn_050 = sim_v94b(nq_arrs, nq_hm, 15, nq_sigs, 1.5, "EOD_ONLY", ustec_ecn, 0.005, nq_s_idx, nq_max_idx, None, "FIXED_050", nq_feats)
    nq_low_050 = sim_v94b(nq_arrs, nq_hm, 15, nq_sigs, 1.5, "EOD_ONLY", ustec_low, 0.005, nq_s_idx, nq_max_idx, None, "FIXED_050", nq_feats)

    def to_vec(m: dict) -> np.ndarray:
        mp = m["day_ret_pct"]
        return np.array([mp.get(d, 0.0) / 100.0 for d in common_days], dtype=np.float64)

    v_xau_100 = to_vec(xau_100)
    v_xau_050 = to_vec(xau_050)
    v_xau_075 = to_vec(xau_075)
    v_xau_thr = to_vec(xau_thr)
    v_nq_ecn_100 = to_vec(nq_ecn_100)
    v_nq_ecn_050 = to_vec(nq_ecn_050)
    v_nq_low_050 = to_vec(nq_low_050)

    corr_x_nq = float(np.corrcoef(v_xau_050, v_nq_low_050)[0, 1])
    both_active_days = int(np.sum((v_xau_050 != 0.0) & (v_nq_low_050 != 0.0)))
    co_loss_days = int(np.sum((v_xau_050 < 0.0) & (v_nq_low_050 < 0.0)))
    worst_joint_50_50 = round(float(np.min(v_xau_050 + v_nq_low_050)) * 100.0, 2)

    port_rows = [
        eval_portfolio_series("P1_XAU_100", v_xau_100),
        eval_portfolio_series("P2_XAU_050", v_xau_050),
        eval_portfolio_series("P3_NQ_ECN_100", v_nq_ecn_100),
        eval_portfolio_series("P4_PORT_50_50_ECN", v_xau_050 + v_nq_ecn_050),
        eval_portfolio_series("P5_PORT_50_50_LOW", v_xau_050 + v_nq_low_050),
        eval_portfolio_series("P6_PORT_75_50_LOW", v_xau_075 + v_nq_low_050),
        eval_portfolio_series("P7_PORT_THROT_LOW", v_xau_thr + v_nq_low_050),
    ]
    sec3_df = pd.DataFrame(port_rows)

    lines = [
        "<!-- Tarih / Saat: 2026-12-13 03:38 (+03:00) -->",
        "# `V9.4b` Black-Scholes Expected Move, `VaR/CVaR` Dinamik Risk & Ortak `XAU+NQ` Prop Laboratuvarı",
        "",
        "> **Kurallar:** Sıfır lookahead, gerçek tarihsel spread + kayma + `$7/lot` ECN (USTEC için yanında `$1.50/lot` LowCost + `Raw$`). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.",
        "",
        f"- **Parity `XAU M15 EOD_RR20 T1_T2_T3`:** `TR_Net = ${p1['TR_Net$']:.2f}`, `OOS_Net = ${p1['OOS_Net$']:.2f}`, `ALL_Net = ${p1['ALL_Net$']:.2f}`",
        f"- **Parity `USTEC M15 ORB15_RETEST RR1.5`:** `TR_ECN = ${p2['TR_ECN$']:.2f}`, `OOS_ECN = ${p2['OOS_ECN$']:.2f}`, `ALL_ECN = ${p2['ALL_ECN$']:.2f}`",
        "",
        "## 1. Bölüm — Black-Scholes Expected Move (`P_touch` before EOD)",
        "### 1A. `XAUUSD M15` (`V4 Flex A3_CURR_PINE`, `EOD_ONLY RR2.0`)",
        df_to_md(sec1_xau_df),
        "",
        "### 1B. `USTEC (NQ) M15` (`ORB15_RETEST + M1a`, `EOD_ONLY`)",
        df_to_md(sec1_nq_df),
        "",
        "## 2. Bölüm — `VaR / CVaR` & Dinamik Risk Ölçekleme",
        "### 2A. `XAUUSD M15` (`V4 Flex A3_CURR_PINE`)",
        df_to_md(sec2_xau_df),
        "",
        "### 2B. `USTEC (NQ) M15` (`ORB15_RETEST + M1a EOD_RR15`)",
        df_to_md(sec2_nq_df),
        "",
        f"## 3. Bölüm — `XAU + NQ` Ortak Portföy `VaR/CVaR` & `10,000`-Yol Blok-Bootstrap Monte Carlo (`2022–2026`, `{len(common_days)}` Ortak Gün)",
        f"- **Günlük Getiri Korelasyonu (`XAU 0.5%` ↔ `NQ 0.5%`):** `{corr_x_nq:.4f}` · **Aynı Gün İkisi de Aktif:** `{both_active_days}` gün · **Aynı Gün Çift Kayıp (`<0`):** `{co_loss_days}` gün · **En Kötü Ortak Gün (`50/50 Low`):** `{worst_joint_50_50:.2f}%`",
        "",
        df_to_md(sec3_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
