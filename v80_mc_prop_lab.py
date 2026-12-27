# Tarih / Saat: 2026-12-06 02:55 (+03:00)
"""
V8.0 Statistical Validation, Trade-Order & Prop-Challenge Monte Carlo, and Regime Lab
Zero paid APIs, strictly uses local zero-lookahead MT5 (XAUUSD) and Binance (BTCUSDT) datasets.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from btc_eth_smt_research import build_causal_15m_context, detect_15m_sweep_signals  # noqa: E402
from btc_v1_research import (  # noqa: E402
    DATA_DIR,
    MAKER_FEE,
    RISK_PCT,
    SLIPPAGE_TAKER,
    START_EQUITY,
    TAKER_FEE,
    TRAIN_END_MS,
    compute_metrics,
)
from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    INITIAL_BALANCE,
    TRAIN_END,
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v71_xau_htf_poi_choch_research import build_h1_zones  # noqa: E402
from v72_xau_prop_4h_1h_research import detect_v72_candidates, prep_sim_arrays  # noqa: E402
from v72b_xau_nolock_4h_1h_research import filter_sigs_7  # noqa: E402
from v73_xau_tiered_confirm_research import (  # noqa: E402
    SimSignal,
    build_tier_signals,
    detect_xau_all_events,
)

V80_DIR = SCRIPT_DIR / "v80_data"
REPORT_PATH = SCRIPT_DIR / "v80_mc_prop_lab_report.md"

ANCHORS = {
    "S1": (1715.83, 1055.45, None, None),
    "S5": (1263.93, 1136.41, None, None),
    "S2": (826.05, 1318.41, 134, 140),
    "S6": (1421.09, 949.04, 123, 131),
    "S3": (3033.86, 3504.15, 246, 247),
    "S4": (33.10, 609.18, 72, 77),
}

LABELS = {
    "S1": "XAU_SWEEP_T2_EOD_RR20",
    "S5": "XAU_SWEEP_T2_6H_RR30",
    "S2": "XAU_H1OB_M1_4H_RR30",
    "S6": "XAU_H1OB_M1_EOD_RR30",
    "S3": "XAU_H1OB_M2_SWING_RR30",
    "S4": "BTC_15M_USWIDE_RR25",
}


# ---------------------------------------------------------------------------
# 1.1 Verbatim Simulator Copies (emitting exact per-trade records)
# ---------------------------------------------------------------------------
def sim_eod_xau_trades(
    arrs: dict,
    hm_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    tp_rr: float,
    cap_mode: str,  # UNLIMITED | EOD_ONLY | MAX_6H_EOD | MAX_4H_EOD
    spec: AssetSpec,
    risk_pct: float,
    start_bar: int,
    end_bar: int,
    split_label: str,
) -> Tuple[dict, pd.DataFrame]:
    """Verbatim copy of v75.sim_eod_xau plus trade-level record emission."""
    o, h, l, c, spr, dates, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    times = arrs["times"]
    bal, peak_eq = INITIAL_BALANCE, INITIAL_BALANCE
    max_tot_dd, worst_day_dd = 0.0, 0.0
    cur_day, day_start_eq, day_worst_dd = None, INITIAL_BALANCE, 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    use_eod = cap_mode != "UNLIMITED"
    max_bars_cap = (
        192
        if cap_mode in ("UNLIMITED", "EOD_ONLY")
        else (int(6 * 60 // bar_mins) if cap_mode == "MAX_6H_EOD" else int(4 * 60 // bar_mins))
    )
    eod_hm = 22 * 60 + 30

    raw_list, net_list, hold_hrs = [], [], []
    overnight_cnt = 0
    trade_records: List[dict] = []

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d, sl_px = sig.direction, sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = o[fill_bar]
            actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        else:
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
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

        fill_day = dates[fill_bar]
        if cur_day != fill_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        bal_before = bal
        tp_px = actual_entry + d * tp_rr * rd
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (c[k - 1] - actual_entry) * lots * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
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
                raw_tp = raw_entry + d * tp_rr * abs(raw_entry - sl_px)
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

        if dates[exit_bar] != fill_day:
            overnight_cnt += 1
        hold_hrs.append((exit_bar - fill_bar) * bar_mins / 60.0)

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))
        busy_until = exit_bar
        raw_list.append(raw_pnl)
        net_list.append(net_pnl)

        trade_records.append({
            "fill_time": pd.Timestamp(times[fill_bar]),
            "exit_time": pd.Timestamp(times[exit_bar]),
            "net": float(net_pnl),
            "raw": float(raw_pnl),
            "r": float(net_pnl / (bal_before * risk_pct)),
            "split": split_label,
        })

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)
    if not net_list:
        m = {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "MaxDD%": 0.0, "WDay%": 0.0, "AvgHoldHr": 0.0, "MaxHoldHr": 0.0, "Overnight%": 0.0}
        return m, pd.DataFrame(trade_records)
    arr_n = np.array(net_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    m = {
        "N": len(net_list),
        "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)),
        "Net$": float(arr_n.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd),
        "WDay%": float(worst_day_dd),
        "AvgHoldHr": float(np.mean(hold_hrs)),
        "MaxHoldHr": float(np.max(hold_hrs)),
        "Overnight%": 100.0 * overnight_cnt / len(net_list),
    }
    return m, pd.DataFrame(trade_records)


def simulate_split_trades(
    ctx: dict, signals: list[dict], tp_rr: float, be_rr: Optional[float], split_name: str
) -> Tuple[pd.DataFrame, dict]:
    """Verbatim copy of btc_eth_smt_research.simulate_split with exit_ms included."""
    ms, o, h, l, c = ctx["ms"], ctx["o"], ctx["h"], ctx["l"], ctx["c"]
    is_fund, fund_rate, n = ctx["is_fund"], ctx["fund_rate"], ctx["n"]

    equity_net = START_EQUITY
    busy_until = -1
    records = []

    for sig in signals:
        i = sig["sig_bar"]
        if i <= busy_until or i + 2 >= n:
            continue
        sig_ms = int(ms[i])
        in_train = sig_ms < TRAIN_END_MS
        if (split_name == "TRAIN" and not in_train) or (split_name == "BLIND_OOS" and in_train):
            continue

        d, epx, sl_px = sig["dir"], sig["entry_px"], sig["sl_px"]
        fill_bar, actual_entry = -1, epx
        for j in range(i + 1, min(n - 1, i + 8) + 1):
            if d == 1:
                if l[j] <= sl_px:
                    break
                if l[j] <= epx <= h[j] or o[j] <= epx:
                    actual_entry = min(o[j], epx) if o[j] < epx else epx
                    fill_bar = j
                    break
            else:
                if h[j] >= sl_px:
                    break
                if l[j] <= epx <= h[j] or o[j] >= epx:
                    actual_entry = max(o[j], epx) if o[j] > epx else epx
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue
        fill_ms = int(ms[fill_bar])
        if (split_name == "TRAIN" and fill_ms >= TRAIN_END_MS) or (split_name == "BLIND_OOS" and fill_ms < TRAIN_END_MS):
            continue

        rd = abs(actual_entry - sl_px)
        tp_px = actual_entry + d * tp_rr * rd
        risk_usd = equity_net * RISK_PCT
        qty = risk_usd / rd
        notional_entry = qty * actual_entry

        cur_sl = sl_px
        exit_bar, exit_px, exit_type = -1, actual_entry, "MAX_HOLD"
        fund_cost, mfe_r = 0.0, 0.0

        for k in range(fill_bar + 1, min(n - 1, fill_bar + 672) + 1):
            if is_fund[k]:
                fund_cost += d * notional_entry * fund_rate[k]
            if d == 1 and l[k] <= cur_sl:
                exit_bar = k
                exit_px = min(o[k], cur_sl) * (1.0 - SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl < actual_entry else "BE"
                break
            if d == -1 and h[k] >= cur_sl:
                exit_bar = k
                exit_px = max(o[k], cur_sl) * (1.0 + SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl > actual_entry else "BE"
                break
            if (d == 1 and h[k] >= tp_px) or (d == -1 and l[k] <= tp_px):
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break
            fav = ((h[k] - actual_entry) if d == 1 else (actual_entry - l[k])) / rd
            mfe_r = max(mfe_r, fav)
            if be_rr is not None and mfe_r >= be_rr:
                be_px = actual_entry + d * 0.05 * rd
                if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                    cur_sl = be_px

        if exit_bar < 0:
            exit_bar = min(n - 1, fill_bar + 672)
            exit_px = c[exit_bar] * (1.0 - d * SLIPPAGE_TAKER)

        clean_exit = tp_px if exit_type == "TP" else (cur_sl if exit_type in ("SL", "BE") else c[exit_bar])
        raw_usd = (START_EQUITY * RISK_PCT / abs(epx - sl_px)) * d * (clean_exit - epx)
        exit_fee_rate = MAKER_FEE if exit_type == "TP" else TAKER_FEE
        fees_usd = notional_entry * MAKER_FEE + qty * exit_px * exit_fee_rate + fund_cost
        net_usd = qty * d * (exit_px - actual_entry) - fees_usd

        equity_net += net_usd
        busy_until = exit_bar
        exit_ms = int(ms[exit_bar])
        records.append({
            "entry_ms": fill_ms,
            "exit_ms": exit_ms,
            "fill_time": pd.Timestamp(datetime.fromtimestamp((fill_ms + 3 * 3600 * 1000) / 1000.0, tz=timezone.utc).replace(tzinfo=None)),
            "exit_time": pd.Timestamp(datetime.fromtimestamp((exit_ms + 3 * 3600 * 1000) / 1000.0, tz=timezone.utc).replace(tzinfo=None)),
            "year": datetime.fromtimestamp(fill_ms / 1000.0, tz=timezone.utc).year,
            "split": split_name,
            "dir": d,
            "exit_type": exit_type,
            "raw_usd": raw_usd,
            "net_usd": net_usd,
            "raw": raw_usd,
            "net": net_usd,
            "fees_usd": fees_usd,
            "net_r": net_usd / risk_usd if risk_usd > 0 else 0.0,
            "r": net_usd / risk_usd if risk_usd > 0 else 0.0,
        })

    df_rec = pd.DataFrame(records)
    met = compute_metrics(df_rec)
    return df_rec, met


# ---------------------------------------------------------------------------
# 1.2 Statistical Validation + Trade-Order Shuffle Monte Carlo
# ---------------------------------------------------------------------------
def longest_loss_streaks_vec(loss_mat: np.ndarray) -> np.ndarray:
    """Exact longest consecutive True run per row in boolean matrix (paths x trades)."""
    n_paths, n_tr = loss_mat.shape
    cur = np.zeros(n_paths, dtype=np.int32)
    mx = np.zeros(n_paths, dtype=np.int32)
    for j in range(n_tr):
        col = loss_mat[:, j]
        cur = np.where(col, cur + 1, 0)
        mx = np.maximum(mx, cur)
    return mx


def analyze_strategy_stats(
    key: str,
    df_all: pd.DataFrame,
    rng: np.random.Generator,
) -> Tuple[List[dict], dict]:
    nd = NormalDist()
    gamma = 0.5772156649

    def _core_stats(r_arr: np.ndarray) -> dict:
        n = len(r_arr)
        win = 100.0 * float(np.mean(r_arr > 0)) if n > 0 else 0.0
        mean_r = float(np.mean(r_arr)) if n > 0 else 0.0
        std_r = float(np.std(r_arr, ddof=1)) if n > 1 else 0.0
        t_val = mean_r / (std_r / math.sqrt(n)) if (n > 1 and std_r > 0) else 0.0
        pos_r = float(r_arr[r_arr > 0].sum())
        neg_r = abs(float(r_arr[r_arr < 0].sum()))
        pf_r = pos_r / neg_r if neg_r > 0 else (99.0 if pos_r > 0 else 0.0)
        return {"N": n, "Win%": win, "MeanR": mean_r, "StdR": std_r, "t_stat": t_val, "PF_R": pf_r, "SumR": float(r_arr.sum())}

    split_rows = []
    saved_streak_p95 = np.nan
    saved_mc_risk: dict = {}
    saved_yr_sums = pd.Series(dtype=float)

    for sp_name, sub in [
        ("ALL", df_all),
        ("TRAIN", df_all[df_all["split"] == "TRAIN"]),
        ("BLIND_OOS", df_all[df_all["split"] == "BLIND_OOS"]),
    ]:
        r_vec = sub["r"].values.astype(np.float64)
        st = _core_stats(r_vec)
        n = st["N"]
        p_boot, psr, dsr_map = np.nan, np.nan, {}
        pos_yrs, tot_yrs = 0, 0
        if n > 2:
            boot_idx = rng.integers(0, n, size=(10_000, n))
            boot_means = r_vec[boot_idx].mean(axis=1)
            p_boot = float(np.mean(boot_means <= 0.0))

            sr = st["MeanR"] / st["StdR"] if st["StdR"] > 0 else 0.0
            std_pop = float(np.std(r_vec, ddof=0))
            z = (r_vec - st["MeanR"]) / std_pop if std_pop > 0 else np.zeros_like(r_vec)
            g3 = float(np.mean(z ** 3))
            g4 = float(np.mean(z ** 4))
            var_fac = max(1e-12, 1.0 - g3 * sr + ((g4 - 1.0) / 4.0) * (sr ** 2))
            sig_sr = math.sqrt(var_fac / (n - 1))
            psr = nd.cdf(sr / sig_sr) if sig_sr > 0 else 0.5
            for m_trials in (20, 50, 100, 250):
                sr0 = sig_sr * (
                    (1.0 - gamma) * nd.inv_cdf(1.0 - 1.0 / m_trials)
                    + gamma * nd.inv_cdf(1.0 - 1.0 / (m_trials * math.e))
                )
                dsr_map[m_trials] = nd.cdf((sr - sr0) / sig_sr) if sig_sr > 0 else 0.5

        if sp_name == "ALL" and n > 2:
            perm_idx = np.argsort(rng.random((10_000, n)), axis=1)
            r_shuf = r_vec[perm_idx]
            saved_streak_p95 = float(np.percentile(longest_loss_streaks_vec(r_shuf <= 0.0), 95))

            for risk_f in (0.005, 0.010):
                eq = np.empty((10_000, n + 1), dtype=np.float64)
                eq[:, 0] = 1.0
                np.cumprod(1.0 + risk_f * r_shuf, axis=1, out=eq[:, 1:])
                peaks = np.maximum.accumulate(eq, axis=1)
                mdd = np.max((peaks - eq) / peaks * 100.0, axis=1)
                saved_mc_risk[risk_f] = {
                    "DD_med": float(np.median(mdd)),
                    "DD_p95": float(np.percentile(mdd, 95)),
                    "DD_p99": float(np.percentile(mdd, 99)),
                    "P_DD10": float(100.0 * np.mean(mdd >= 10.0)),
                }

            yrs = pd.to_datetime(sub["exit_time"]).dt.year
            saved_yr_sums = sub.assign(_y=yrs).groupby("_y")["r"].sum()
            pos_yrs = int((saved_yr_sums > 0).sum())
            tot_yrs = int(len(saved_yr_sums))

        split_rows.append({
            "Key": key,
            "Strategy": LABELS[key],
            "Split": sp_name,
            **st,
            "p_boot": p_boot,
            "PSR": psr,
            "DSR_20": dsr_map.get(20, np.nan),
            "DSR_50": dsr_map.get(50, np.nan),
            "DSR_100": dsr_map.get(100, np.nan),
            "DSR_250": dsr_map.get(250, np.nan),
            "PosYears": f"{pos_yrs}/{tot_yrs}" if sp_name == "ALL" else "-",
        })

    all_info = split_rows[0].copy()
    all_info["Streak_p95"] = saved_streak_p95
    all_info["mc_05"] = saved_mc_risk[0.005]
    all_info["mc_10"] = saved_mc_risk[0.010]
    all_info["yr_sums"] = saved_yr_sums
    return split_rows, all_info


# ---------------------------------------------------------------------------
# 1.3 Prop-Challenge Vectorized Monte Carlo (10,000 Paths)
# ---------------------------------------------------------------------------
def run_prop_mc(
    idx_mat: np.ndarray,
    daily_r_map: Dict[str, np.ndarray],
    daily_exit_map: Dict[str, np.ndarray],
    cfg_defs: List[Tuple[str, Tuple[str, ...]]],
    risks: Tuple[float, ...],
    rules: List[Tuple[str, float, float]],
) -> pd.DataFrame:
    n_paths, n_days = idx_mat.shape
    rows = []
    for cfg_name, keys in cfg_defs:
        sum_r = np.zeros(len(next(iter(daily_r_map.values()))), dtype=np.float64)
        has_exit = np.zeros(len(sum_r), dtype=bool)
        for k in keys:
            sum_r += daily_r_map[k]
            has_exit |= (daily_exit_map[k] > 0)

        boot_r = sum_r[idx_mat]
        boot_ex = has_exit[idx_mat]

        for r_per_strat in risks:
            port_ret = boot_r * r_per_strat
            for rule_name, p1_tgt, p2_tgt in rules:
                phase = np.ones(n_paths, dtype=np.int8)  # 1=P1, 2=P2, 3=Funded, 4=Survived, 5=Fail, 6=Timeout
                eq = np.ones(n_paths, dtype=np.float64)
                tdays = np.zeros(n_paths, dtype=np.int32)
                pdays = np.zeros(n_paths, dtype=np.int32)
                p1_pass_days = np.full(n_paths, -1, dtype=np.int32)

                for t in range(n_days):
                    act = phase <= 3
                    if not np.any(act):
                        break
                    dr = port_ret[:, t]
                    ex = boot_ex[:, t]

                    eq[act] *= (1.0 + dr[act])
                    pdays[act] += 1
                    tdays[act] += ex[act].astype(np.int32)

                    failed = act & ((dr <= -0.05) | (eq <= 0.90))
                    phase[failed] = 5

                    # Active after fail check
                    rem1 = (phase == 1)
                    pass1 = rem1 & (eq >= 1.0 + p1_tgt) & (tdays >= 4)
                    if np.any(pass1):
                        p1_pass_days[pass1] = pdays[pass1]
                        phase[pass1] = 2
                        eq[pass1] = 1.0
                        tdays[pass1] = 0
                        pdays[pass1] = 0
                    to1 = (phase == 1) & (pdays >= 250)
                    phase[to1] = 6

                    rem2 = (phase == 2)
                    pass2 = rem2 & (eq >= 1.0 + p2_tgt) & (tdays >= 4)
                    if np.any(pass2):
                        phase[pass2] = 3
                        eq[pass2] = 1.0
                        tdays[pass2] = 0
                        pdays[pass2] = 0
                    to2 = (phase == 2) & (pdays >= 250)
                    phase[to2] = 6

                    rem3 = (phase == 3) & (pdays >= 250)
                    phase[rem3] = 4

                passed_both_mask = (phase == 3) | (phase == 4)
                n_pass = int(np.sum(passed_both_mask))
                p_pass = 100.0 * n_pass / n_paths
                p_fail = 100.0 * float(np.sum(phase == 5)) / n_paths  # includes failed in P1/P2 or funded
                # Also split Fail before P2 vs Fail in Funded
                # Note: phase==5 can be P1, P2, or Funded fail; report P(Fail_P1_P2) + P(Fail_Funded) cleanly, wait:
                p_timeout = 100.0 * float(np.sum(phase == 6)) / n_paths
                p1_days_valid = p1_pass_days[p1_pass_days > 0]
                med_p1 = float(np.median(p1_days_valid)) if len(p1_days_valid) > 0 else np.nan
                p75_p1 = float(np.percentile(p1_days_valid, 75)) if len(p1_days_valid) > 0 else np.nan
                # Conditional survival of 250d funded stage among those who reached Funded (passed P2)
                # Note: any path that passed P2 reaches phase 3, then either stays 4 (survived), becomes 5 (failed in funded), or never times out (250<750)!
                # Wait: to strictly separate P1/P2 fail vs Funded fail, check p1_pass_days! Even simpler: track entered_funded separately.
                rows.append({
                    "Config": cfg_name,
                    "Strategies": "+".join(keys),
                    "Rule": rule_name,
                    "Risk%_Each": r_per_strat * 100.0,
                    "P_PassBoth%": p_pass,
                    "P_Fail_Any%": p_fail,
                    "P_Timeout%": p_timeout,
                    "Med_P1_Days": med_p1,
                    "P75_P1_Days": p75_p1,
                    "P_FundedSurv_Cond%": (100.0 * float(np.sum(phase == 4)) / n_pass) if n_pass > 0 else 0.0,
                })
    return pd.DataFrame(rows)


def run_prop_mc_exact(
    idx_mat: np.ndarray,
    daily_r_map: Dict[str, np.ndarray],
    daily_exit_map: Dict[str, np.ndarray],
    cfg_defs: List[Tuple[str, Tuple[str, ...]]],
    risks: Tuple[float, ...],
    rules: List[Tuple[str, float, float]],
) -> pd.DataFrame:
    """Cleanly separates Fail during P1/P2 from Fail during Funded stage."""
    n_paths, n_days = idx_mat.shape
    rows = []
    for cfg_name, keys in cfg_defs:
        sum_r = np.zeros(len(next(iter(daily_r_map.values()))), dtype=np.float64)
        has_exit = np.zeros(len(sum_r), dtype=bool)
        for k in keys:
            sum_r += daily_r_map[k]
            has_exit |= (daily_exit_map[k] > 0)

        boot_r = sum_r[idx_mat]
        boot_ex = has_exit[idx_mat]

        for r_per_strat in risks:
            port_ret = boot_r * r_per_strat
            for rule_name, p1_tgt, p2_tgt in rules:
                phase = np.ones(n_paths, dtype=np.int8)  # 1=P1, 2=P2, 3=Funded, 4=Survived, 5=FailP1P2, 6=Timeout, 7=FailFunded
                eq = np.ones(n_paths, dtype=np.float64)
                tdays = np.zeros(n_paths, dtype=np.int32)
                pdays = np.zeros(n_paths, dtype=np.int32)
                p1_pass_days = np.full(n_paths, -1, dtype=np.int32)

                for t in range(n_days):
                    act = phase <= 3
                    if not np.any(act):
                        break
                    dr = port_ret[:, t]
                    ex = boot_ex[:, t]

                    eq[act] *= (1.0 + dr[act])
                    pdays[act] += 1
                    tdays[act] += ex[act].astype(np.int32)

                    failed = act & ((dr <= -0.05) | (eq <= 0.90))
                    phase[failed & (phase <= 2)] = 5
                    phase[failed & (phase == 3)] = 7

                    rem1 = (phase == 1)
                    pass1 = rem1 & (eq >= 1.0 + p1_tgt) & (tdays >= 4)
                    if np.any(pass1):
                        p1_pass_days[pass1] = pdays[pass1]
                        phase[pass1] = 2
                        eq[pass1] = 1.0
                        tdays[pass1] = 0
                        pdays[pass1] = 0
                    to1 = (phase == 1) & (pdays >= 250)
                    phase[to1] = 6

                    rem2 = (phase == 2)
                    pass2 = rem2 & (eq >= 1.0 + p2_tgt) & (tdays >= 4)
                    if np.any(pass2):
                        phase[pass2] = 3
                        eq[pass2] = 1.0
                        tdays[pass2] = 0
                        pdays[pass2] = 0
                    to2 = (phase == 2) & (pdays >= 250)
                    phase[to2] = 6

                    rem3 = (phase == 3) & (pdays >= 250)
                    phase[rem3] = 4

                n_reached_funded = int(np.sum((phase == 3) | (phase == 4) | (phase == 7)))
                n_surv = int(np.sum(phase == 4))
                p1_valid = p1_pass_days[p1_pass_days > 0]
                rows.append({
                    "Config": cfg_name,
                    "Strategies": "+".join(keys),
                    "Rule": rule_name,
                    "Risk%_Each": r_per_strat * 100.0,
                    "P_PassBoth%": 100.0 * n_reached_funded / n_paths,
                    "P_Fail_Challenge%": 100.0 * float(np.sum(phase == 5)) / n_paths,
                    "P_Timeout%": 100.0 * float(np.sum(phase == 6)) / n_paths,
                    "Med_P1_Days": float(np.median(p1_valid)) if len(p1_valid) > 0 else np.nan,
                    "P75_P1_Days": float(np.percentile(p1_valid, 75)) if len(p1_valid) > 0 else np.nan,
                    "P_FundedSurv250d%": (100.0 * n_surv / n_reached_funded) if n_reached_funded > 0 else 0.0,
                })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 1.4 Regime (Closed D1 ATR% 252d Tercile), Weekday & Hour Forensics
# ---------------------------------------------------------------------------
def build_d1_regime_table(data_dir: Path) -> Tuple[np.ndarray, np.ndarray]:
    d1 = pd.read_csv(data_dir / "XAUUSD_D1.csv")
    d1["time"] = pd.to_datetime(d1["time"], format="%Y.%m.%d %H:%M")
    d1.sort_values("time", inplace=True)
    d1.drop_duplicates("time", inplace=True)
    d1.reset_index(drop=True, inplace=True)
    atr14 = compute_wilder_atr(d1["high"], d1["low"], d1["close"], 14).values
    atr_pct = atr14 / np.maximum(d1["close"].values.astype(np.float64), 1e-9)
    close_ns = (d1["time"] + pd.Timedelta(days=1)).astype("datetime64[ns]").astype("int64").values

    pct_ranks = np.full(len(d1), np.nan, dtype=np.float64)
    for k in range(252, len(d1)):
        win = atr_pct[k - 252 : k]  # strictly prior 252 closed D1 bars
        pct_ranks[k] = float(np.mean(win <= atr_pct[k]))
    return close_ns, pct_ranks


def bucket_verdict(df: pd.DataFrame, col: str, val) -> Tuple[str, dict]:
    tr = df[df["split"] == "TRAIN"]
    oo = df[df["split"] == "BLIND_OOS"]
    tr_b = tr[tr[col] == val]
    oo_b = oo[oo[col] == val]
    tr_ex = tr[tr[col] != val]
    oo_ex = oo[oo[col] != val]

    base_tr = float(tr["r"].mean()) if len(tr) else 0.0
    base_oo = float(oo["r"].mean()) if len(oo) else 0.0
    m_tr = float(tr_b["r"].mean()) if len(tr_b) else np.nan
    m_oo = float(oo_b["r"].mean()) if len(oo_b) else np.nan
    ex_tr = float(tr_ex["r"].mean()) if len(tr_ex) else base_tr
    ex_oo = float(oo_ex["r"].mean()) if len(oo_ex) else base_oo
    kept_frac = (len(tr_ex) + len(oo_ex)) / max(1, len(df))

    adopt = (
        not math.isnan(m_tr)
        and not math.isnan(m_oo)
        and m_tr < 0.0
        and m_oo < 0.0
        and (ex_tr - base_tr) >= 0.05
        and (ex_oo - base_oo) >= 0.05
        and kept_frac >= 0.70
    )
    verdict = "ADOPT-CANDIDATE" if adopt else "REJECT"
    info = {
        "TR_N": int(len(tr_b)), "TR_MeanR": m_tr, "TR_SumR": float(tr_b["r"].sum()) if len(tr_b) else 0.0,
        "OOS_N": int(len(oo_b)), "OOS_MeanR": m_oo, "OOS_SumR": float(oo_b["r"].sum()) if len(oo_b) else 0.0,
        "Kept%": 100.0 * kept_frac,
        "dExcl_TR": ex_tr - base_tr,
        "dExcl_OOS": ex_oo - base_oo,
        "Verdict": verdict,
    }
    return verdict, info


# ---------------------------------------------------------------------------
# Main Driver
# ---------------------------------------------------------------------------
def main() -> int:
    V80_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)

    # Load XAUUSD M15
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    df15 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, "M15")
    assert df15 is not None
    arrs_15 = prep_sim_arrays(df15)
    dt15 = pd.DatetimeIndex(df15["time"])
    hm15 = (dt15.hour.values * 60 + dt15.minute.values).astype(np.int32)
    tr15 = int(np.where((df15["time"] <= TRAIN_END).values)[0][-1])
    max15 = len(df15) - 1

    # Signals for S1, S5, S2, S6, S3
    ev15 = detect_xau_all_events(df15, MT5_PROFILE)
    sigs_s1 = build_tier_signals(ev15, "T2_STD_NO_OB")
    h1_zones = build_h1_zones(DEFAULT_DATA_DIR, ob_bos_len=5)
    cands_m1 = detect_v72_candidates(df15, h1_zones, swing_len=5, sl_atr_mult=0.3)
    sigs_s2 = [
        SimSignal(s.bar, s.direction, s.entry_close, False, s.sl_px)
        for s in filter_sigs_7(cands_m1, "LON+NY", "OB_ONLY", "H4_AND_H1_STRICT")
    ]
    cands_m2 = detect_v72_candidates(df15, h1_zones, swing_len=3, sl_atr_mult=0.5)
    sigs_s3 = [
        SimSignal(s.bar, s.direction, s.entry_close, False, s.sl_px)
        for s in filter_sigs_7(cands_m2, "LON+NY", "OB_ONLY", "H4_NOCOUNT")
    ]

    # Load BTCUSDT M15
    df_btc15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df_btc_f = pd.read_csv(DATA_DIR / "BTCUSDT_funding.csv")
    df_eth15 = pd.read_csv(DATA_DIR / "ETHUSDT_15m.csv")
    common_ms = np.intersect1d(
        df_btc15["open_time_ms"].values.astype(np.int64),
        df_eth15["open_time_ms"].values.astype(np.int64),
    )
    df_btc15 = df_btc15[df_btc15["open_time_ms"].isin(common_ms)].sort_values("open_time_ms").reset_index(drop=True)
    ctx_btc = build_causal_15m_context(df_btc15, df_btc_f)
    sigs_btc = detect_15m_sweep_signals(ctx_btc, 0.0045, smt_pair_ctx=None, smt_mode="NONE")

    # 1.1 Reproduction Runs
    xau_configs = [
        ("S1", sigs_s1, "EOD_ONLY", 2.0),
        ("S5", sigs_s1, "MAX_6H_EOD", 3.0),
        ("S2", sigs_s2, "MAX_4H_EOD", 3.0),
        ("S6", sigs_s2, "EOD_ONLY", 3.0),
        ("S3", sigs_s3, "UNLIMITED", 3.0),
    ]

    trades_by_key: Dict[str, pd.DataFrame] = {}
    repro_rows = []
    for key, sigs, cm, rr in xau_configs:
        tr_m, tr_df = sim_eod_xau_trades(arrs_15, hm15, 15, sigs, rr, cm, xau_spec, 0.010, 0, tr15, "TRAIN")
        oo_m, oo_df = sim_eod_xau_trades(arrs_15, hm15, 15, sigs, rr, cm, xau_spec, 0.010, tr15 + 1, max15, "BLIND_OOS")
        all_df = pd.concat([tr_df, oo_df], ignore_index=True)
        trades_by_key[key] = all_df
        all_df.to_csv(V80_DIR / f"trades_{key}.csv", index=False)

        anc_tr, anc_oo, anc_trn, anc_oon = ANCHORS[key]
        d_tr = tr_m["Net$"] - anc_tr
        d_oo = oo_m["Net$"] - anc_oo
        repro_rows.append({
            "Key": key, "Strategy": LABELS[key],
            "Anchor_TR$": anc_tr, "Repro_TR$": tr_m["Net$"], "Delta_TR": d_tr, "TR_N": tr_m["N"],
            "Anchor_OOS$": anc_oo, "Repro_OOS$": oo_m["Net$"], "Delta_OOS": d_oo, "OOS_N": oo_m["N"],
            "Pass": abs(d_tr) <= 0.05 and abs(d_oo) <= 0.05 and (anc_trn is None or tr_m["N"] == anc_trn) and (anc_oon is None or oo_m["N"] == anc_oon),
        })

    # S4 BTC
    b_tr_df, b_tr_m = simulate_split_trades(ctx_btc, sigs_btc, 2.5, None, "TRAIN")
    b_oo_df, b_oo_m = simulate_split_trades(ctx_btc, sigs_btc, 2.5, None, "BLIND_OOS")
    b_all_df = pd.concat([b_tr_df, b_oo_df], ignore_index=True)
    trades_by_key["S4"] = b_all_df
    b_all_df[["fill_time", "exit_time", "net", "raw", "r", "split", "entry_ms", "exit_ms"]].to_csv(V80_DIR / "trades_S4.csv", index=False)
    anc_tr, anc_oo, anc_trn, anc_oon = ANCHORS["S4"]
    repro_rows.append({
        "Key": "S4", "Strategy": LABELS["S4"],
        "Anchor_TR$": anc_tr, "Repro_TR$": b_tr_m["Net_$"], "Delta_TR": b_tr_m["Net_$"] - anc_tr, "TR_N": b_tr_m["Trades"],
        "Anchor_OOS$": anc_oo, "Repro_OOS$": b_oo_m["Net_$"], "Delta_OOS": b_oo_m["Net_$"] - anc_oo, "OOS_N": b_oo_m["Trades"],
        "Pass": abs(b_tr_m["Net_$"] - anc_tr) <= 0.05 and abs(b_oo_m["Net_$"] - anc_oo) <= 0.05 and b_tr_m["Trades"] == anc_trn and b_oo_m["Trades"] == anc_oon,
    })

    repro_df = pd.DataFrame(repro_rows)
    print("\n=== 1.1 REPRODUCTION CHECK ===")
    print(repro_df.to_string(index=False))
    if not bool(repro_df["Pass"].all()):
        raise RuntimeError("Reproduction anchor check FAILED! See table above.")

    # 1.2 Statistical Validation & Shuffle MC
    stat_rows = []
    mc_rows = []
    yr_rows = []
    ordered_keys = ["S1", "S5", "S2", "S6", "S3", "S4"]
    for k in ordered_keys:
        s_rows, info = analyze_strategy_stats(k, trades_by_key[k], rng)
        stat_rows.extend(s_rows)
        mc_rows.append({
            "Key": k, "Strategy": LABELS[k], "N": info["N"], "LossStreak_p95": info["Streak_p95"],
            "r05_DD_Med%": info["mc_05"]["DD_med"], "r05_DD_p95%": info["mc_05"]["DD_p95"],
            "r05_DD_p99%": info["mc_05"]["DD_p99"], "r05_P(DD>=10%)": info["mc_05"]["P_DD10"],
            "r10_DD_Med%": info["mc_10"]["DD_med"], "r10_DD_p95%": info["mc_10"]["DD_p95"],
            "r10_DD_p99%": info["mc_10"]["DD_p99"], "r10_P(DD>=10%)": info["mc_10"]["P_DD10"],
        })
        yr_d = {"Key": k, "Strategy": LABELS[k]}
        for yr, v in info["yr_sums"].items():
            yr_d[str(int(yr))] = float(v)
        yr_d["PosYears"] = info["PosYears"]
        yr_rows.append(yr_d)

    stat_df = pd.DataFrame(stat_rows)
    mc_df = pd.DataFrame(mc_rows)
    yr_df = pd.DataFrame(yr_rows)

    # 1.3 Prop-Challenge Block-Bootstrap Monte Carlo (10,000 Paths)
    xau_min_d = pd.Timestamp(df15["time"].iloc[0]).normalize()
    xau_max_d = pd.Timestamp(df15["time"].iloc[-1]).normalize()
    btc_min_d = pd.Timestamp(datetime.fromtimestamp((int(df_btc15["open_time_ms"].iloc[0]) + 3 * 3600 * 1000) / 1000.0, tz=timezone.utc).replace(tzinfo=None)).normalize()
    btc_max_d = pd.Timestamp(datetime.fromtimestamp((int(df_btc15["open_time_ms"].iloc[-1]) + 3 * 3600 * 1000) / 1000.0, tz=timezone.utc).replace(tzinfo=None)).normalize()
    cal_start = max(xau_min_d, btc_min_d)
    cal_end = min(xau_max_d, btc_max_d)
    b_dates = pd.bdate_range(cal_start, cal_end)  # Mon-Fri
    n_b = len(b_dates)
    date_to_idx = {d.date(): idx for idx, d in enumerate(b_dates)}

    daily_r_map: Dict[str, np.ndarray] = {}
    daily_exit_map: Dict[str, np.ndarray] = {}
    weekend_exits_note = {}
    for k in ordered_keys:
        arr_r = np.zeros(n_b, dtype=np.float64)
        arr_c = np.zeros(n_b, dtype=np.int32)
        dfk = trades_by_key[k]
        wknd_cnt = 0
        for et, rv in zip(pd.to_datetime(dfk["exit_time"]), dfk["r"].values):
            ed = et.date()
            if ed not in date_to_idx:
                if cal_start.date() <= ed <= cal_end.date() and et.weekday() >= 5:
                    # Map rare Sat/Sun exit to next Monday trading day
                    ed = (et + pd.Timedelta(days=(7 - et.weekday()))).date()
                    wknd_cnt += 1
            if ed in date_to_idx:
                j = date_to_idx[ed]
                arr_r[j] += float(rv)
                arr_c[j] += 1
        daily_r_map[k] = arr_r
        daily_exit_map[k] = arr_c
        if wknd_cnt > 0:
            weekend_exits_note[k] = wknd_cnt

    # Daily correlation matrix among S1..S6
    corr_mat = pd.DataFrame({k: daily_r_map[k] for k in ordered_keys}).corr()

    # Stationary block bootstrap index matrix (10,000 x 750), mean block = 10 days (p=0.10)
    n_paths, n_sim_days = 10_000, 750
    idx_mat = np.empty((n_paths, n_sim_days), dtype=np.int32)
    idx_mat[:, 0] = rng.integers(0, n_b, size=n_paths, dtype=np.int32)
    p_new = 0.10
    u_mat = rng.random((n_paths, n_sim_days))
    fresh_mat = rng.integers(0, n_b, size=(n_paths, n_sim_days), dtype=np.int32)
    for t in range(1, n_sim_days):
        jump = u_mat[:, t] < p_new
        idx_mat[:, t] = np.where(jump, fresh_mat[:, t], (idx_mat[:, t - 1] + 1) % n_b)

    cfg_defs = [
        ("P_A", ("S1",)),
        ("P_B", ("S2",)),
        ("P_C", ("S1", "S2")),
        ("P_D", ("S1", "S2", "S4")),
        ("P_E", ("S3",)),
        ("P_F", ("S5",)),
        ("P_G", ("S6",)),
    ]
    prop_df = run_prop_mc_exact(
        idx_mat, daily_r_map, daily_exit_map, cfg_defs,
        risks=(0.005, 0.0075, 0.010),
        rules=[("Rules_A(+10/+5)", 0.10, 0.05), ("Rules_B(+8/+5)", 0.08, 0.05)],
    )

    # 1.5 Pre-registered EA Default Selection (Rules A, r=0.50%)
    ra_05 = prop_df[(prop_df["Rule"] == "Rules_A(+10/+5)") & (prop_df["Risk%_Each"] == 0.5)].set_index("Config")
    pa_pass = float(ra_05.loc["P_A", "P_PassBoth%"])
    pf_pass = float(ra_05.loc["P_F", "P_PassBoth%"])
    pb_pass = float(ra_05.loc["P_B", "P_PassBoth%"])
    pg_pass = float(ra_05.loc["P_G", "P_PassBoth%"])

    sweep_winner = "S5 (RR 3.0, MaxHold 360 min)" if pf_pass >= pa_pass + 3.0 else "S1 (EOD_ONLY, RR 2.0, MaxHold 0)"
    h1ob_winner = "S6 (EOD_ONLY, RR 3.0, MaxHold 0)" if pg_pass >= pb_pass + 3.0 else "S2 (MAX_4H_EOD, RR 3.0, MaxHold 240 min)"

    print("\n=== 1.5 EA DEFAULT SELECTION (Rules A, 0.50% Risk) ===")
    print(f"Sweep: P_A(S1)={pa_pass:.2f}% vs P_F(S5)={pf_pass:.2f}% -> DEFAULT = {sweep_winner}")
    print(f"H1OB : P_B(S2)={pb_pass:.2f}% vs P_G(S6)={pg_pass:.2f}% -> DEFAULT = {h1ob_winner}")

    # 1.4 Regime & Timing Analysis (Report Only)
    d1_close_ns, d1_pct_ranks = build_d1_regime_table(DEFAULT_DATA_DIR)
    regime_rows = []
    timing_rows = []
    for k in ("S1", "S2", "S3"):
        dfk = trades_by_key[k].copy()
        fill_ns = pd.to_datetime(dfk["fill_time"]).astype("datetime64[ns]").astype("int64").values
        idx_d = np.searchsorted(d1_close_ns, fill_ns, side="right") - 1
        ranks = np.where(idx_d >= 0, d1_pct_ranks[np.maximum(idx_d, 0)], np.nan)
        dfk["tercile"] = np.where(
            np.isnan(ranks), "NA",
            np.where(ranks < (1.0 / 3.0), "Low(<33%)", np.where(ranks < (2.0 / 3.0), "Mid(33-66%)", "High(>=66%)"))
        )
        for terc in ("Low(<33%)", "Mid(33-66%)", "High(>=66%)"):
            _, inf = bucket_verdict(dfk[dfk["tercile"] != "NA"], "tercile", terc)
            regime_rows.append({"Key": k, "Tercile": terc, **inf})

        if k in ("S1", "S2"):
            ft = pd.to_datetime(dfk["fill_time"])
            dfk["wd"] = ft.dt.day_name().str[:3]
            dfk["hr"] = ft.dt.hour
            for wd_n in ("Mon", "Tue", "Wed", "Thu", "Fri"):
                _, inf = bucket_verdict(dfk, "wd", wd_n)
                timing_rows.append({"Key": k, "Dim": "Weekday", "Bucket": wd_n, **inf})
            for hr_v in sorted(dfk["hr"].unique()):
                _, inf = bucket_verdict(dfk, "hr", int(hr_v))
                timing_rows.append({"Key": k, "Dim": "ServerHr", "Bucket": f"{int(hr_v):02d}:00", **inf})

    regime_df = pd.DataFrame(regime_rows)
    timing_df = pd.DataFrame(timing_rows)

    # 1.6 Export OOS Expected Signals for EA Parity Tool
    t_vals = df15["time"].values
    def _export_expected(sigs: List[SimSignal], fname: str) -> int:
        out_rows = []
        for s in sigs:
            ts = pd.Timestamp(t_vals[s.bar])
            if ts >= pd.Timestamp("2024-01-01"):
                out_rows.append({
                    "signal_bar_time": ts.strftime("%Y.%m.%d %H:%M"),
                    "dir": s.direction,
                    "entry_req": round(s.entry_req, 5),
                    "sl_px": round(s.sl_px, 5),
                    "is_limit": int(s.is_limit),
                })
        pd.DataFrame(out_rows).to_csv(V80_DIR / fname, index=False)
        return len(out_rows)

    exp_swp_n = _export_expected(sigs_s1, "expected_signals_m15sweep.csv")
    exp_ob_n = _export_expected(sigs_s2, "expected_signals_h1ob.csv")
    print(f"[EXPORT] expected_signals_m15sweep.csv ({exp_swp_n} OOS rows), expected_signals_h1ob.csv ({exp_ob_n} OOS rows)")

    # Write Report
    now_tr = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + 3 * 3600, tz=timezone.utc).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.0` İstatistiksel Doğrulama, Monte Carlo Prop Laboratuvarı & Rejim Raporu",
        "",
        "## 1. Anchor Doğrulaması (`TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01`)",
        df_to_md(repro_df),
        "",
        "## 2. İstatistiksel Anlamlılık, Bootstrap `p`-Değeri & `PSR / DSR`",
        "> **Çoklu Test Notu (`Deflated Sharpe Ratio`):** `V6 → V7.6` araştırma turları boyunca yaklaşık **`M = 100–250`** varyant/parametre kombinasyonu taranmıştır. Bu nedenle tekil stratejiler için dürüst istatistiksel bar **`M = 100–250`** sütunlarıdır (`DSR >= 0.95` güçlü kanıt, `0.50–0.80` zayıf/sınırda, `< 0.50` çoklu test gürültüsü riski taşır).",
        df_to_md(stat_df),
        "",
        "### Yıllık `R` Toplamları",
        df_to_md(yr_df),
        "",
        "## 3. İşlem Sırası Karıştırma Monte Carlo (`10,000` Permütasyon, Bileşik Kapalı İşlem Sermayesi)",
        df_to_md(mc_df),
        "",
        "## 4. Prop Challenge Monte Carlo (`10,000` Ortak Blok-Bootstrap Yolu, Ortalama Blok = `10` İş Günü)",
        f"> **Takvim:** `{cal_start.date()}` → `{cal_end.date()}` (`{n_b}` iş günü, ortak rastgele sayı matrisi `10,000 x 750`). " + (f"Hafta sonuna denk gelen nadir çıkışlar sonraki Pazartesiye yazıldı: `{weekend_exits_note}`." if weekend_exits_note else "Tüm çıkışlar iş günlerindedir."),
        "> [!WARNING]",
        "> **Kısıt (Caveat):** Günlük `%5` ve toplam `%10` zarar limiti hesabı yalnızca **gün sonu kapanmış işlem R getirisi (`closed P&L`)** üzerinden yapılmıştır; `S3` (`UNLIMITED`, `%71` overnight) ve `S4` (`BTC`) stratejilerinin gün içi / gece yarısı gerçekleşen **açık (floating) drawdown riski** bu günlük seri içinde modellenmemiştir. Ayrıca gün başı max `250` iş günü sınırı her aşama için ayrı uygulanmıştır.",
        "",
        "### 4A. Rules A (`+10%` Phase 1 / `+5%` Phase 2, `%5` Günlük / `%10` Statik DD)",
        df_to_md(prop_df[prop_df["Rule"] == "Rules_A(+10/+5)"]),
        "",
        "### 4B. Rules B (`+8%` Phase 1 / `+5%` Phase 2, `%5` Günlük / `%10` Statik DD)",
        df_to_md(prop_df[prop_df["Rule"] == "Rules_B(+8/+5)"]),
        "",
        "### 4C. Günlük Kapalı `R` Pearson Korelasyon Matrisi (`S1..S6`)",
        df_to_md(corr_mat.reset_index().rename(columns={"index": "Key"})),
        "",
        "### 4D. Ön-Kayıtlı EA Varsayılan Seçimi (`Rules A`, `%0.50` Risk/Strateji)",
        f"- **Sweep Profili:** `P_A (S1: EOD RR2.0)` = **`%{pa_pass:.2f}`** vs `P_F (S5: 6H RR3.0)` = **`%{pf_pass:.2f}`** → **Seçilen EA Varsayılanı: `{sweep_winner}`**",
        f"- **1H-OB Profili:** `P_B (S2: 4H RR3.0)` = **`%{pb_pass:.2f}`** vs `P_G (S6: EOD RR3.0)` = **`%{pg_pass:.2f}`** → **Seçilen EA Varsayılanı: `{h1ob_winner}`**",
        "",
        "## 5. Rejim (Kapanmış `D1 ATR%` 252-Gün Yüzdelik Dilimleri) & Zaman Analizi (Yalnızca Rapor — EA'ya Eklenmedi)",
        "> Kural: Bir dilimin `ADOPT-CANDIDATE` sayılması için **her iki dönemde de (`TRAIN` ve `OOS`) `mean R < 0`**, o dilimi çıkarmanın **her iki dönemde `mean R`'yi `>= +0.05R` artırması** ve işlemlerin **`>= %70`'inin korunması** şarttır. Hiçbir filtre canlıda forward test edilmeden EA'ya eklenmemiştir.",
        "",
        "### 5A. `D1 ATR%` Rejim Tersilleri (`S1, S2, S3`)",
        df_to_md(regime_df),
        "",
        "### 5B. Haftanın Günü & Sunucu Saati Kırılımı (`S1, S2`)",
        df_to_md(timing_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] V8.0 report saved to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
