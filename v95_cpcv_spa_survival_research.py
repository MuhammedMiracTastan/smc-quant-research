# Tarih / Saat: 2026-12-13 03:46 (+03:00)
"""
V9.5 Quantitative Overfitting Defense (CPCV + PBO + Hansen SPA) & Manual Exit Management (Survival + MFE/MAE)
Zero lookahead, zero paid APIs, %1.0 base risk, $7/lot ECN + historical spread + slippage
(and $1.50/lot LowCost + Raw $0).

Part A — Overfitting & Multiple-Testing Defense:
  1. S=10 Combinatorial Purged Cross-Validation (252 splits) with boundary purging & 16-bar embargo -> PBO
  2. Hansen's Superior Predictive Ability (SPA) via B=5,000 Politis-Romano Stationary Bootstrap (mean block 10d)

Part B — Path-Dependent Exit & Manual Trade Management (TRAIN vs BLIND OOS):
  1. Time-Decay Survival Analysis S(t) & Conditional Remaining Expectancy (0h, 1h, 2h, 3h, 4h, 6h)
  2. Conditional First-Passage MFE/MAE (+1.0R, +1.5R BE counterfactuals, Normal vs High-Vol, Winner MAE quantiles)
"""

from __future__ import annotations

import itertools
import math
import sys
from dataclasses import dataclass, replace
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
from v94a_mean_reversion_regime_research import compute_mr_regime_features, filter_signals  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v95_quant_validation_exit_report.md"
CHECKPOINT_HOURS = (1, 2, 3, 4, 6)


@dataclass
class TradeRec:
    sig_bar: int
    fill_bar: int
    exit_bar: int
    fill_day: int
    exit_day: int
    direction: int
    hold_bars: int
    hold_mins: int
    exit_reason: str
    raw_pnl: float
    net_pnl: float
    risk_usd: float
    raw_r: float
    net_r: float
    day_ret_pct: float
    raw_day_ret_pct: float
    mfe_r: float
    mae_r: float
    hit_10r: bool
    hit_15r: bool
    hit_20r: bool
    be10_net_r: float
    be15_net_r: float
    mtm_r_at_hr: Dict[int, float]
    vol_ratio: float


def _counterfactual_be_r(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    spr: np.ndarray,
    dates: np.ndarray,
    hm_arr: np.ndarray,
    spec: AssetSpec,
    d: int,
    fill_bar: int,
    max_b: int,
    actual_entry: float,
    raw_entry: float,
    sl_px: float,
    tp_px: float,
    tp_rr: float,
    lots: float,
    rd: float,
    risk_usd: float,
    use_eod: bool,
    eod_hm: int,
    be_trigger_r: float,
) -> float:
    """Replays a filled trade activating BE (actual_entry + d*(spr+slip)) from bar k+1 after hitting be_trigger_r."""
    slip_px = spec.slippage_price
    sl_cur = sl_px
    be_done = False
    cur_day = int(dates[fill_bar])
    ecn_gross = 0.0
    exit_bar = -1

    for k in range(fill_bar + 1, max_b + 1):
        dk = int(dates[k])
        if dk != cur_day:
            if use_eod:
                exit_bar = max(fill_bar + 1, k - 1)
                spr_end = spr[exit_bar] * spec.point
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break
            cur_day = dk

        spr_k = spr[k] * spec.point
        bid_lo, bid_hi = l[k], h[k]
        ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

        if (d == 1 and bid_lo <= sl_cur) or (d == -1 and ask_hi >= sl_cur):
            exit_bar = k
            ex_px = (min(o[k], sl_cur) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_cur) + slip_px)
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
            break

        if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
            exit_bar = k
            ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
            break

        if use_eod and hm_arr[k] >= eod_hm:
            exit_bar = k
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
            break

        fav_k = (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)
        if not be_done and fav_k >= be_trigger_r * rd:
            new_sl = actual_entry + d * (spr_k + slip_px)
            sl_cur = max(sl_cur, new_sl) if d == 1 else min(sl_cur, new_sl)
            be_done = True

    if exit_bar < 0:
        exit_bar = max_b
        spr_end = spr[exit_bar] * spec.point
        ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
        ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

    net_pnl = ecn_gross - (spec.comm_per_lot * lots)
    return net_pnl / max(risk_usd, 1e-9)


def sim_trade_records(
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
    risk_mode: str = "FIXED_100",
    feats: Optional[dict] = None,
) -> Tuple[List[TradeRec], dict]:
    """Exact sim_v94b parity simulator that also records path-level TradeRec objects."""
    o = arrs["o"]
    h = arrs["h"]
    l = arrs["l"]
    c = arrs["c"]
    spr = arrs["spr"]
    dates = arrs["day_ids"]
    n = arrs["n"]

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
    bars_per_hr = max(1, 60 // bar_mins)
    ckpt_bars = {hr: hr * bars_per_hr for hr in CHECKPOINT_HOURS}

    records: List[TradeRec] = []
    raw_list: List[float] = []
    net_list: List[float] = []

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d = sig.direction
        sl_px = sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = o[fill_bar]
            actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        else:
            tp_ref = sig.entry_req + d * tp_rr * abs(sig.entry_req - sl_px)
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

        if risk_mode == "V94A_TIER" and feats is not None:
            z = float(feats["z50"][sig.bar])
            vr = float(feats["vol_ratio"][sig.bar])
            stretched = np.isfinite(z) and (d * z > 1.5)
            bad_vol = np.isfinite(vr) and (vr < 0.80 or vr > 1.60)
            eff_risk = 0.005 if (stretched or bad_vol) else 0.010
        else:
            eff_risk = base_risk_pct

        lots = max(spec.vol_min, math.floor((bal * eff_risk / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        tp_px = actual_entry + d * tp_rr * rd
        risk_usd = lots * rd * spec.usd_per_unit
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        exit_reason = "MAXBAR"
        max_b = min(end_bar, fill_bar + max_bars_cap)

        mfe_r = 0.0
        mae_r = 0.0
        hit_10r = False
        hit_15r = False
        hit_20r = False
        mtm_r_at_hr: Dict[int, float] = {}
        bal_at_entry = bal

        for k in range(fill_bar + 1, max_b + 1):
            dk = int(dates[k])
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    exit_reason = "EOD"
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

            adv_k = ((actual_entry - bid_lo) / rd) if d == 1 else ((ask_hi - actual_entry) / rd)
            fav_k = ((bid_hi - actual_entry) / rd) if d == 1 else ((actual_entry - ask_lo) / rd)
            mae_r = max(mae_r, min(1.0, max(0.0, adv_k)))

            # Conservative SL first
            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                exit_reason = "SL"
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            mfe_r = max(mfe_r, max(0.0, fav_k))
            if mfe_r >= 1.0:
                hit_10r = True
            if mfe_r >= 1.5:
                hit_15r = True
            if mfe_r >= 2.0:
                hit_20r = True

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                exit_reason = "TP"
                raw_tp = raw_entry + d * tp_rr * abs(raw_entry - sl_px)
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                exit_reason = "EOD"
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            # Record close-based MTM R at checkpoint hours strictly while still open
            held = k - fill_bar
            for hr, b_req in ckpt_bars.items():
                if held == b_req:
                    mtm_ex = (c[k] - slip_px) if d == 1 else (c[k] + spr_k + slip_px)
                    mtm_net = d * (mtm_ex - actual_entry) * lots * spec.usd_per_unit - (spec.comm_per_lot * lots)
                    mtm_r_at_hr[hr] = mtm_net / max(risk_usd, 1e-9)

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            exit_reason = "MAXBAR"
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        # Remove checkpoint entries that happened on exit_bar itself (only keep strictly open at t)
        for hr, b_req in ckpt_bars.items():
            if exit_bar <= fill_bar + b_req and hr in mtm_r_at_hr:
                del mtm_r_at_hr[hr]

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        raw_r = raw_pnl / max(risk_usd, 1e-9)
        net_r = net_pnl / max(risk_usd, 1e-9)

        be10_net_r = net_r
        if hit_10r:
            be10_net_r = _counterfactual_be_r(
                o, h, l, c, spr, dates, hm_arr, spec, d, fill_bar, max_b,
                actual_entry, raw_entry, sl_px, tp_px, tp_rr, lots, rd, risk_usd,
                use_eod, eod_hm, 1.0,
            )

        be15_net_r = net_r
        if hit_15r:
            be15_net_r = _counterfactual_be_r(
                o, h, l, c, spr, dates, hm_arr, spec, d, fill_bar, max_b,
                actual_entry, raw_entry, sl_px, tp_px, tp_rr, lots, rd, risk_usd,
                use_eod, eod_hm, 1.5,
            )

        vr_entry = float(feats["vol_ratio"][sig.bar]) if feats is not None else math.nan

        records.append(
            TradeRec(
                sig_bar=sig.bar,
                fill_bar=fill_bar,
                exit_bar=exit_bar,
                fill_day=fill_day,
                exit_day=int(dates[exit_bar]),
                direction=d,
                hold_bars=exit_bar - fill_bar,
                hold_mins=(exit_bar - fill_bar) * bar_mins,
                exit_reason=exit_reason,
                raw_pnl=float(raw_pnl),
                net_pnl=float(net_pnl),
                risk_usd=float(risk_usd),
                raw_r=float(raw_r),
                net_r=float(net_r),
                day_ret_pct=100.0 * net_pnl / max(bal_at_entry, 1e-9),
                raw_day_ret_pct=100.0 * raw_pnl / max(bal_at_entry, 1e-9),
                mfe_r=float(mfe_r),
                mae_r=float(mae_r),
                hit_10r=hit_10r,
                hit_15r=hit_15r,
                hit_20r=hit_20r,
                be10_net_r=float(be10_net_r),
                be15_net_r=float(be15_net_r),
                mtm_r_at_hr=mtm_r_at_hr,
                vol_ratio=vr_entry,
            )
        )

        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))
        busy_until = exit_bar
        raw_list.append(raw_pnl)
        net_list.append(net_pnl)

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)

    if not net_list:
        summary = {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "MaxDD%": 0.0}
    else:
        arr_n = np.array(net_list, dtype=np.float64)
        pos = float(arr_n[arr_n > 0].sum())
        neg = abs(float(arr_n[arr_n < 0].sum()))
        summary = {
            "N": len(net_list),
            "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
            "Raw$": float(sum(raw_list)),
            "Net$": float(arr_n.sum()),
            "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
            "MaxDD%": float(max_tot_dd),
        }
    return records, summary


def build_daily_return_matrix(
    day_ids_series: np.ndarray,
    strat_recs: Dict[str, List[TradeRec]],
    use_raw: bool = False,
) -> Tuple[np.ndarray, np.ndarray, List[str]]:
    """Builds aligned (T_days, M_strats) daily percentage return matrix over all trading days."""
    uniq_days = np.unique(day_ids_series)
    day_to_idx = {int(d): idx for idx, d in enumerate(uniq_days)}
    names = list(strat_recs.keys())
    mat = np.zeros((len(uniq_days), len(names)), dtype=np.float64)

    for j, name in enumerate(names):
        for tr in strat_recs[name]:
            idx = day_to_idx.get(tr.exit_day)
            if idx is not None:
                mat[idx, j] += tr.raw_day_ret_pct if use_raw else tr.day_ret_pct

    return uniq_days, mat, names


def run_cpcv_pbo(
    day_ids_series: np.ndarray,
    strat_recs: Dict[str, List[TradeRec]],
    n_blocks: int = 10,
    embargo_bars: int = 16,
    use_raw: bool = False,
) -> Tuple[dict, pd.DataFrame]:
    """Combinatorial Purged Cross-Validation (S=10, 252 splits) + Purging + Embargo -> PBO & Sharpe dist."""
    uniq_days = np.unique(day_ids_series)
    n_days = len(uniq_days)
    blk_day_slices = np.array_split(np.arange(n_days), n_blocks)
    day_to_blk = np.empty(n_days, dtype=np.int32)
    blk_start_bar = np.empty(n_blocks, dtype=np.int32)
    blk_end_bar = np.empty(n_blocks, dtype=np.int32)

    day_to_idx = {int(d): idx for idx, d in enumerate(uniq_days)}
    for b, sl in enumerate(blk_day_slices):
        day_to_blk[sl] = b
        d_set = set(int(uniq_days[i]) for i in sl)
        mask = np.isin(day_ids_series, list(d_set))
        bars = np.where(mask)[0]
        blk_start_bar[b] = int(bars[0])
        blk_end_bar[b] = int(bars[-1])

    names = list(strat_recs.keys())
    m_cnt = len(names)
    splits = list(itertools.combinations(range(n_blocks), n_blocks // 2))

    # Precompute per-trade metadata arrays for fast split evaluation
    trade_data = []
    for name in names:
        recs = strat_recs[name]
        if not recs:
            trade_data.append((np.zeros(0, dtype=np.int32),) * 5 + (np.zeros(0, dtype=np.float64),))
            continue
        f_bar = np.array([r.fill_bar for r in recs], dtype=np.int32)
        e_bar = np.array([r.exit_bar for r in recs], dtype=np.int32)
        f_blk = np.array([day_to_blk[day_to_idx[r.fill_day]] for r in recs], dtype=np.int32)
        e_blk = np.array([day_to_blk[day_to_idx[r.exit_day]] for r in recs], dtype=np.int32)
        e_didx = np.array([day_to_idx[r.exit_day] for r in recs], dtype=np.int32)
        ret_v = np.array([r.raw_day_ret_pct if use_raw else r.day_ret_pct for r in recs], dtype=np.float64)
        trade_data.append((f_bar, e_bar, f_blk, e_blk, e_didx, ret_v))

    # Precompute embargo bar mask per OOS block: [blk_end_bar[b] + 1 .. blk_end_bar[b] + embargo_bars]
    logits: List[float] = []
    is_win_sr_is: List[float] = []
    is_win_sr_oos: List[float] = []
    oos_sharpes = np.zeros((len(splits), m_cnt), dtype=np.float64)
    win_counts = np.zeros(m_cnt, dtype=np.int32)

    all_blocks_set = set(range(n_blocks))
    sqrt252 = math.sqrt(252.0)

    for s_idx, oos_tup in enumerate(splits):
        oos_set = set(oos_tup)
        is_set = all_blocks_set - oos_set
        oos_day_idx = np.concatenate([blk_day_slices[b] for b in oos_tup])
        is_day_idx = np.concatenate([blk_day_slices[b] for b in sorted(is_set)])

        # Local index mapping for daily arrays
        oos_mask_day = np.zeros(n_days, dtype=bool)
        oos_mask_day[oos_day_idx] = True
        is_mask_day = ~oos_mask_day

        # Purging + Embargo bar ranges touched by OOS blocks
        oos_ranges = [(blk_start_bar[b], blk_end_bar[b]) for b in oos_tup]
        embargo_ranges = [(blk_end_bar[b] + 1, blk_end_bar[b] + embargo_bars) for b in oos_tup]

        sr_is_vec = np.zeros(m_cnt, dtype=np.float64)
        sr_oos_vec = np.zeros(m_cnt, dtype=np.float64)

        for k in range(m_cnt):
            f_bar, e_bar, f_blk, e_blk, e_didx, ret_v = trade_data[k]
            if len(f_bar) == 0:
                continue

            # OOS trades: fill_bar in OOS block and exit_day in OOS block
            in_oos_f = np.isin(f_blk, list(oos_set))
            in_oos_e = oos_mask_day[e_didx]
            oos_tr_mask = in_oos_f & in_oos_e

            oos_daily = np.zeros(n_days, dtype=np.float64)
            if np.any(oos_tr_mask):
                np.add.at(oos_daily, e_didx[oos_tr_mask], ret_v[oos_tr_mask])
            r_oos = oos_daily[oos_day_idx]
            sd_oos = float(np.std(r_oos, ddof=1))
            sr_oos = (float(np.mean(r_oos)) / sd_oos * sqrt252) if sd_oos > 1e-12 else 0.0
            sr_oos_vec[k] = sr_oos

            # IS trades: fill in IS, exit in IS, does NOT overlap any OOS bar range, NOT in embargo
            in_is_mask = np.isin(f_blk, list(is_set)) & is_mask_day[e_didx]
            if np.any(in_is_mask):
                valid_is = in_is_mask.copy()
                for b0, b1 in oos_ranges:
                    valid_is &= (e_bar < b0) | (f_bar > b1)
                for e0, e1 in embargo_ranges:
                    valid_is &= (f_bar < e0) | (f_bar > e1)
            else:
                valid_is = in_is_mask

            is_daily = np.zeros(n_days, dtype=np.float64)
            if np.any(valid_is):
                np.add.at(is_daily, e_didx[valid_is], ret_v[valid_is])
            r_is = is_daily[is_day_idx]
            sd_is = float(np.std(r_is, ddof=1))
            sr_is = (float(np.mean(r_is)) / sd_is * sqrt252) if sd_is > 1e-12 else 0.0
            sr_is_vec[k] = sr_is

        oos_sharpes[s_idx] = sr_oos_vec
        k_star = int(np.argmax(sr_is_vec))
        win_counts[k_star] += 1
        is_win_sr_is.append(float(sr_is_vec[k_star]))
        is_win_sr_oos.append(float(sr_oos_vec[k_star]))

        val = sr_oos_vec[k_star]
        rank = (float(np.sum(sr_oos_vec < val)) + 0.5 * float(np.sum(sr_oos_vec == val))) / float(m_cnt)
        rank = min(max(rank, 1.0 / (2.0 * m_cnt)), 1.0 - 1.0 / (2.0 * m_cnt))
        logits.append(math.log(rank / (1.0 - rank)))

    pbo = 100.0 * float(np.mean(np.array(logits) <= 0.0))
    mean_is = float(np.mean(is_win_sr_is))
    mean_oos = float(np.mean(is_win_sr_oos))
    deg_pct = 100.0 * (mean_is - mean_oos) / abs(mean_is) if abs(mean_is) > 1e-9 else 0.0

    summary = {
        "Splits": len(splits),
        "PBO%": round(pbo, 2),
        "IS_Win_Mean_IS_Sharpe": round(mean_is, 3),
        "IS_Win_Mean_OOS_Sharpe": round(mean_oos, 3),
        "Degradation%": round(deg_pct, 2),
        "Med_Logit": round(float(np.median(logits)), 3),
    }

    rows = []
    for k, name in enumerate(names):
        sr_k = oos_sharpes[:, k]
        recs = strat_recs[name]
        raw_tot = sum(r.raw_pnl for r in recs)
        net_tot = sum(r.net_pnl for r in recs)
        rows.append({
            "Strategy": name,
            "Full_N": len(recs),
            "Full_Raw$": round(raw_tot, 2),
            "Full_Net$": round(net_tot, 2),
            "CPCV_Med_OOS_Sharpe": round(float(np.median(sr_k)), 3),
            "CPCV_p10_Sharpe": round(float(np.quantile(sr_k, 0.10)), 3),
            "CPCV_p90_Sharpe": round(float(np.quantile(sr_k, 0.90)), 3),
            "CPCV_Pos_Splits%": round(100.0 * float(np.mean(sr_k > 0.0)), 2),
            "IS_Winner_Cnt": int(win_counts[k]),
        })

    return summary, pd.DataFrame(rows)


def _newey_west_var(x: np.ndarray, max_lag: int = 10) -> float:
    """Bartlett-kernel HAC variance estimator for stationary time series."""
    t_len = len(x)
    xc = x - np.mean(x)
    gamma0 = float(np.dot(xc, xc) / t_len)
    var = gamma0
    for lag in range(1, min(max_lag, t_len - 1) + 1):
        w = 1.0 - lag / (max_lag + 1.0)
        cov = float(np.dot(xc[lag:], xc[:-lag]) / t_len)
        var += 2.0 * w * cov
    return max(var, 1e-12)


def run_hansen_spa(
    daily_mat: np.ndarray,
    names: List[str],
    bench_vec: Optional[np.ndarray] = None,
    n_boot: int = 5000,
    mean_block: float = 10.0,
    seed: int = 42,
) -> Tuple[dict, pd.DataFrame]:
    """Hansen (2005) Superior Predictive Ability test via Politis-Romano Stationary Bootstrap."""
    t_len, m_cnt = daily_mat.shape
    if bench_vec is None:
        d_mat = daily_mat.copy()
    else:
        d_mat = daily_mat - bench_vec[:, None]

    d_bar = np.mean(d_mat, axis=0)
    omega = np.array([math.sqrt(_newey_west_var(d_mat[:, k], max_lag=10)) for k in range(m_cnt)], dtype=np.float64)
    sqrt_t = math.sqrt(float(t_len))
    t_stats = sqrt_t * d_bar / np.maximum(omega, 1e-9)
    t_spa_obs = float(max(0.0, np.max(t_stats)))

    # Hansen (2005) re-centering thresholds
    an_thresh = -omega * math.sqrt(2.0 * math.log(max(math.log(max(t_len, 3)), 1.1))) / sqrt_t
    mu_lower = np.minimum(0.0, d_bar)
    mu_cons = np.where(d_bar >= an_thresh, 0.0, d_bar)
    mu_upper = np.zeros(m_cnt, dtype=np.float64)

    # Politis-Romano Stationary Bootstrap indices (T x B)
    rng = np.random.default_rng(seed)
    p_geom = 1.0 / mean_block
    idx_mat = np.empty((t_len, n_boot), dtype=np.int32)
    idx_mat[0] = rng.integers(0, t_len, size=n_boot, dtype=np.int32)
    jumps = rng.random((t_len, n_boot)) < p_geom
    rand_idx = rng.integers(0, t_len, size=(t_len, n_boot), dtype=np.int32)
    for t in range(1, t_len):
        idx_mat[t] = np.where(jumps[t], rand_idx[t], (idx_mat[t - 1] + 1) % t_len)

    # Compute bootstrap means across all models in chunks to stay memory-light
    d_mean_boot = np.empty((n_boot, m_cnt), dtype=np.float64)
    chunk = 500
    for b0 in range(0, n_boot, chunk):
        b1 = min(n_boot, b0 + chunk)
        sub_idx = idx_mat[:, b0:b1]  # (T, c)
        # Gather (T, c, M) and average over T -> (c, M)
        d_mean_boot[b0:b1] = np.mean(d_mat[sub_idx, :], axis=0)

    # Re-centered bootstrap statistics
    def _spa_p(mu_null: np.ndarray) -> float:
        z = sqrt_t * (d_mean_boot - d_bar[None, :] + mu_null[None, :]) / np.maximum(omega[None, :], 1e-9)
        t_b = np.maximum(0.0, np.max(z, axis=1))
        return float(np.mean(t_b >= t_spa_obs))

    p_lower = _spa_p(mu_lower)
    p_cons = _spa_p(mu_cons)
    p_upper = _spa_p(mu_upper)

    # Per-strategy stationary bootstrap one-sided p-value (null mu_k = 0)
    z_ind = sqrt_t * (d_mean_boot - d_bar[None, :]) / np.maximum(omega[None, :], 1e-9)
    p_ind = np.mean(z_ind >= t_stats[None, :], axis=0)

    best_k = int(np.argmax(t_stats))
    summary = {
        "T_days": int(t_len),
        "Best_Model": names[best_k],
        "T_SPA": round(t_spa_obs, 3),
        "p_SPA_lower": round(p_lower, 4),
        "p_SPA_consistent": round(p_cons, 4),
        "p_SPA_upper": round(p_upper, 4),
    }

    rows = []
    for k, name in enumerate(names):
        rows.append({
            "Strategy": name,
            "MeanDailyRet%": round(float(d_bar[k]), 4),
            "HAC_Omega": round(float(omega[k]), 4),
            "t_stat": round(float(t_stats[k]), 3),
            "p_boot_onesided": round(float(p_ind[k]), 4),
        })
    return summary, pd.DataFrame(rows)


def compute_survival_table(
    setup_name: str,
    split_lbl: str,
    recs: List[TradeRec],
) -> pd.DataFrame:
    """Kaplan-Meier S(t) & Time-Decay conditional remaining expectancy at t in {0,1,2,3,4,6}h."""
    n_tot = len(recs)
    if n_tot == 0:
        return pd.DataFrame()

    rows = []
    # t = 0h (entry)
    tp_0 = 100.0 * sum(1 for r in recs if r.exit_reason == "TP") / n_tot
    sl_0 = 100.0 * sum(1 for r in recs if r.exit_reason == "SL") / n_tot
    eod_0 = 100.0 * sum(1 for r in recs if r.exit_reason in ("EOD", "MAXBAR")) / n_tot
    fin_0 = float(np.mean([r.net_r for r in recs]))
    rows.append({
        "Setup": setup_name,
        "Split": split_lbl,
        "Hour_t": 0,
        "Open_N": n_tot,
        "Survival_S(t)%": 100.0,
        "P(TP|Open)%": round(tp_0, 2),
        "P(SL|Open)%": round(sl_0, 2),
        "P(EOD|Open)%": round(eod_0, 2),
        "Avg_MTM_R(t)": 0.0,
        "Avg_Final_NetR": round(fin_0, 3),
        "Hold_Edge_DeltaR": round(fin_0, 3),
    })

    for hr in CHECKPOINT_HOURS:
        open_recs = [r for r in recs if hr in r.mtm_r_at_hr]
        n_open = len(open_recs)
        if n_open == 0:
            rows.append({
                "Setup": setup_name, "Split": split_lbl, "Hour_t": hr, "Open_N": 0,
                "Survival_S(t)%": 0.0, "P(TP|Open)%": 0.0, "P(SL|Open)%": 0.0, "P(EOD|Open)%": 0.0,
                "Avg_MTM_R(t)": 0.0, "Avg_Final_NetR": 0.0, "Hold_Edge_DeltaR": 0.0,
            })
            continue

        s_t = 100.0 * n_open / n_tot
        p_tp = 100.0 * sum(1 for r in open_recs if r.exit_reason == "TP") / n_open
        p_sl = 100.0 * sum(1 for r in open_recs if r.exit_reason == "SL") / n_open
        p_eod = 100.0 * sum(1 for r in open_recs if r.exit_reason in ("EOD", "MAXBAR")) / n_open
        avg_mtm = float(np.mean([r.mtm_r_at_hr[hr] for r in open_recs]))
        avg_fin = float(np.mean([r.net_r for r in open_recs]))
        rows.append({
            "Setup": setup_name,
            "Split": split_lbl,
            "Hour_t": hr,
            "Open_N": n_open,
            "Survival_S(t)%": round(s_t, 2),
            "P(TP|Open)%": round(p_tp, 2),
            "P(SL|Open)%": round(p_sl, 2),
            "P(EOD|Open)%": round(p_eod, 2),
            "Avg_MTM_R(t)": round(avg_mtm, 3),
            "Avg_Final_NetR": round(avg_fin, 3),
            "Hold_Edge_DeltaR": round(avg_fin - avg_mtm, 3),
        })

    return pd.DataFrame(rows)


def compute_mfe_mae_tables(
    setup_name: str,
    split_lbl: str,
    recs: List[TradeRec],
) -> Tuple[List[dict], dict]:
    """Conditional MFE milestone (+1.0R, +1.5R, Normal vs High-Vol) & Winner MAE quantiles."""
    n_tot = len(recs)
    if n_tot == 0:
        return [], {}

    m_rows: List[dict] = []
    subsets = [
        ("MFE >= +1.0R (ALL)", [r for r in recs if r.hit_10r], "be10"),
        ("MFE >= +1.5R (ALL)", [r for r in recs if r.hit_15r], "be15"),
        ("MFE >= +1.5R (NormalVol <=1.3)", [r for r in recs if r.hit_15r and (math.isnan(r.vol_ratio) or r.vol_ratio <= 1.30)], "be15"),
        ("MFE >= +1.5R (HighVol >1.3)", [r for r in recs if r.hit_15r and (not math.isnan(r.vol_ratio) and r.vol_ratio > 1.30)], "be15"),
    ]

    for lbl, sub, be_kind in subsets:
        cnt = len(sub)
        if cnt == 0:
            continue
        p_tp = 100.0 * sum(1 for r in sub if r.exit_reason == "TP") / cnt
        p_sl = 100.0 * sum(1 for r in sub if r.exit_reason == "SL") / cnt
        hold_r = float(np.mean([r.net_r for r in sub]))
        be_r = float(np.mean([r.be10_net_r if be_kind == "be10" else r.be15_net_r for r in sub]))
        m_rows.append({
            "Setup": setup_name,
            "Split": split_lbl,
            "Milestone": lbl,
            "Count": cnt,
            "PctOfTrades%": round(100.0 * cnt / n_tot, 2),
            "P(TP)%": round(p_tp, 2),
            "P(Full_SL)%": round(p_sl, 2),
            "Avg_Hold_NetR": round(hold_r, 3),
            "Avg_BE_NetR": round(be_r, 3),
            "BE_Delta_R": round(be_r - hold_r, 3),
        })

    winners = [r for r in recs if r.net_r > 0.0]
    w_maes = np.array([r.mae_r for r in winners], dtype=np.float64) if winners else np.array([0.0])
    dip50 = [r for r in recs if r.mae_r >= 0.50]
    dip75 = [r for r in recs if r.mae_r >= 0.75]

    mae_row = {
        "Setup": setup_name,
        "Split": split_lbl,
        "N": n_tot,
        "Winners": len(winners),
        "Win_MAE_p50_R": round(float(np.quantile(w_maes, 0.50)), 3),
        "Win_MAE_p75_R": round(float(np.quantile(w_maes, 0.75)), 3),
        "Win_MAE_p90_R": round(float(np.quantile(w_maes, 0.90)), 3),
        "Win_MAE_p95_R": round(float(np.quantile(w_maes, 0.95)), 3),
        "Dip>=0.50R_N": len(dip50),
        "P(Win|Dip>=0.50R)%": round(100.0 * sum(1 for r in dip50 if r.net_r > 0) / len(dip50), 2) if dip50 else 0.0,
        "Dip>=0.75R_N": len(dip75),
        "P(Win|Dip>=0.75R)%": round(100.0 * sum(1 for r in dip75 if r.net_r > 0) / len(dip75), 2) if dip75 else 0.0,
    }
    return m_rows, mae_row


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    ustec_ecn = replace(specs["USTEC"], comm_per_lot=7.0)
    ustec_low = replace(specs["USTEC"], comm_per_lot=1.5)

    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_df = load_xau_h1_bias(DEFAULT_DATA_DIR)
    xau_b = prepare_tf_bundle("M15", 15, tf_frames["M15"], h1_df)
    xau_feats = compute_mr_regime_features(xau_b["df"])

    nq_df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, ustec_ecn, "M15")
    assert nq_df is not None, "Failed loading USTEC M15"
    nq_arrs = prep_sim_arrays(nq_df)
    nq_dt = pd.DatetimeIndex(nq_df["time"])
    nq_hm = (nq_dt.hour.values * 60 + nq_dt.minute.values).astype(np.int32)
    nq_tr_end = int(np.where((nq_df["time"] <= TRAIN_END).values)[0][-1])
    nq_max_idx = len(nq_df) - 1
    nq_feats = compute_mr_regime_features(nq_df)

    # ── Parity Check on Split-Evaluated Baselines ───────────────────────────────────────────────────
    def _xau_sigs(use_6b: bool, tier: str, use_m1a: bool, use_g1: bool, ny_only: bool) -> List[SimSignal]:
        evs = xau_b["evs_6b"] if use_6b else xau_b["evs_12b"]
        return build_v93_signals(
            evs, xau_b["arrs"], xau_b["hm"], xau_b["h1_bias"],
            xau_b["recent_bull_clx"], xau_b["recent_bear_clx"],
            tier, use_m1a=use_m1a, use_g1=use_g1, ny_only=ny_only, use_h1_nocnt=False,
        )

    xau_curr_t123_sigs = _xau_sigs(True, "T1_T2_T3", True, True, False)
    tr_recs_xau_eod, tr_sum_xau = sim_trade_records(
        xau_b["arrs"], xau_b["hm"], 15, xau_curr_t123_sigs, 2.0, "EOD_ONLY",
        xau_spec, 0.010, 0, xau_b["tr_end"], "FIXED_100", xau_feats,
    )
    oo_recs_xau_eod, oo_sum_xau = sim_trade_records(
        xau_b["arrs"], xau_b["hm"], 15, xau_curr_t123_sigs, 2.0, "EOD_ONLY",
        xau_spec, 0.010, xau_b["tr_end"] + 1, xau_b["max_idx"], "FIXED_100", xau_feats,
    )
    print(f"[PARITY XAU M15 EOD T1_T2_T3] TR_Net=${tr_sum_xau['Net$']:.2f}, OOS_Net=${oo_sum_xau['Net$']:.2f}, ALL_Net=${tr_sum_xau['Net$'] + oo_sum_xau['Net$']:.2f}")

    tr_recs_xau_unl, _ = sim_trade_records(
        xau_b["arrs"], xau_b["hm"], 15, xau_curr_t123_sigs, 2.5, "UNLIMITED",
        xau_spec, 0.010, 0, xau_b["tr_end"], "FIXED_100", xau_feats,
    )
    oo_recs_xau_unl, _ = sim_trade_records(
        xau_b["arrs"], xau_b["hm"], 15, xau_curr_t123_sigs, 2.5, "UNLIMITED",
        xau_spec, 0.010, xau_b["tr_end"] + 1, xau_b["max_idx"], "FIXED_100", xau_feats,
    )

    nq_orb15_ret_m1a = detect_orb_signals(nq_df, orb_mins=15, entry_mode="RETEST", use_m1a=True)
    tr_recs_nq_ecn, tr_sum_nq = sim_trade_records(
        nq_arrs, nq_hm, 15, nq_orb15_ret_m1a, 1.5, "EOD_ONLY",
        ustec_ecn, 0.010, 0, nq_tr_end, "FIXED_100", nq_feats,
    )
    oo_recs_nq_ecn, oo_sum_nq = sim_trade_records(
        nq_arrs, nq_hm, 15, nq_orb15_ret_m1a, 1.5, "EOD_ONLY",
        ustec_ecn, 0.010, nq_tr_end + 1, nq_max_idx, "FIXED_100", nq_feats,
    )
    print(f"[PARITY USTEC M15 ORB15 RR1.5] TR_ECN=${tr_sum_nq['Net$']:.2f}, OOS_ECN=${oo_sum_nq['Net$']:.2f}, ALL_ECN=${tr_sum_nq['Net$'] + oo_sum_nq['Net$']:.2f}")

    tr_recs_nq_low, _ = sim_trade_records(
        nq_arrs, nq_hm, 15, nq_orb15_ret_m1a, 1.5, "EOD_ONLY",
        ustec_low, 0.010, 0, nq_tr_end, "FIXED_100", nq_feats,
    )
    oo_recs_nq_low, _ = sim_trade_records(
        nq_arrs, nq_hm, 15, nq_orb15_ret_m1a, 1.5, "EOD_ONLY",
        ustec_low, 0.010, nq_tr_end + 1, nq_max_idx, "FIXED_100", nq_feats,
    )

    # ── Part A: Continuous Simulations for CPCV + PBO + Hansen SPA ──────────────────────────────────
    xau_specs_list = [
        ("T1_BASE_12B",  _xau_sigs(False, "T1_ONLY",  False, False, False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T12_BASE_12B", _xau_sigs(False, "T1_T2",    False, False, False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T123_BASE_12B",_xau_sigs(False, "T1_T2_T3", False, False, False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T12_M1a_12B",  _xau_sigs(False, "T1_T2",    True,  False, False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T123_M1a_12B", _xau_sigs(False, "T1_T2_T3", True,  False, False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T1_CURR_V92",  _xau_sigs(True,  "T1_ONLY",  True,  True,  False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T12_CURR_V92", _xau_sigs(True,  "T1_T2",    True,  True,  False), "EOD_ONLY",  2.0, "FIXED_100"),
        ("T123_CURR_V92",xau_curr_t123_sigs,                                "EOD_ONLY",  2.0, "FIXED_100"),
        ("T12_CURR_UNL", _xau_sigs(True,  "T1_T2",    True,  True,  False), "UNLIMITED", 2.5, "FIXED_100"),
        ("T123_CURR_UNL",xau_curr_t123_sigs,                                "UNLIMITED", 2.5, "FIXED_100"),
        ("T12_V92_NY",   _xau_sigs(True,  "T1_T2",    True,  True,  True),  "EOD_ONLY",  2.0, "FIXED_100"),
        ("T123_V94A_R5", xau_curr_t123_sigs,                                "EOD_ONLY",  2.0, "V94A_TIER"),
    ]
    xau_full_recs: Dict[str, List[TradeRec]] = {}
    for name, sigs, cap_m, rr, r_m in xau_specs_list:
        recs, _ = sim_trade_records(
            xau_b["arrs"], xau_b["hm"], 15, sigs, rr, cap_m, xau_spec, 0.010,
            0, xau_b["max_idx"], r_m, xau_feats,
        )
        xau_full_recs[name] = recs

    xau_cpcv_ecn_sum, xau_cpcv_ecn_df = run_cpcv_pbo(xau_b["arrs"]["day_ids"], xau_full_recs, n_blocks=10, embargo_bars=16, use_raw=False)
    xau_cpcv_raw_sum, _ = run_cpcv_pbo(xau_b["arrs"]["day_ids"], xau_full_recs, n_blocks=10, embargo_bars=16, use_raw=True)

    _, xau_mat_ecn, xau_names = build_daily_return_matrix(xau_b["arrs"]["day_ids"], xau_full_recs, use_raw=False)
    _, xau_mat_raw, _ = build_daily_return_matrix(xau_b["arrs"]["day_ids"], xau_full_recs, use_raw=True)

    xau_spa0_ecn_sum, xau_spa0_ecn_df = run_hansen_spa(xau_mat_ecn, xau_names, bench_vec=None)
    xau_spa0_raw_sum, _ = run_hansen_spa(xau_mat_raw, xau_names, bench_vec=None)

    base_idx_xau = xau_names.index("T123_BASE_12B")
    upg_xau_names = ["T123_M1a_12B", "T123_CURR_V92", "T123_CURR_UNL", "T123_V94A_R5", "T12_CURR_V92", "T1_CURR_V92"]
    upg_xau_idx = [xau_names.index(n) for n in upg_xau_names]
    xau_spab_ecn_sum, xau_spab_ecn_df = run_hansen_spa(xau_mat_ecn[:, upg_xau_idx], upg_xau_names, bench_vec=xau_mat_ecn[:, base_idx_xau])
    xau_spab_raw_sum, _ = run_hansen_spa(xau_mat_raw[:, upg_xau_idx], upg_xau_names, bench_vec=xau_mat_raw[:, base_idx_xau])

    # USTEC M15 ORB strategies
    nq_orb15_cls_base = detect_orb_signals(nq_df, orb_mins=15, entry_mode="CLOSE", use_m1a=False)
    nq_orb15_cls_m1a = detect_orb_signals(nq_df, orb_mins=15, entry_mode="CLOSE", use_m1a=True)
    nq_orb15_ret_base = detect_orb_signals(nq_df, orb_mins=15, entry_mode="RETEST", use_m1a=False)
    nq_orb30_ret_m1a = detect_orb_signals(nq_df, orb_mins=30, entry_mode="RETEST", use_m1a=True)
    nq_orb15_ret_m1a_vol = filter_signals(nq_orb15_ret_m1a, nq_feats, "MR8_VOL_NO_DEAD08", is_t5=False)

    nq_specs_list = [
        ("ORB15_CLS_BASE_RR15",       nq_orb15_cls_base,    1.5),
        ("ORB15_CLS_M1a_RR15",        nq_orb15_cls_m1a,     1.5),
        ("ORB15_RET_BASE_RR15",       nq_orb15_ret_base,    1.5),
        ("ORB15_RET_M1a_RR15",        nq_orb15_ret_m1a,     1.5),
        ("ORB15_RET_M1a_RR20",        nq_orb15_ret_m1a,     2.0),
        ("ORB30_RET_M1a_RR15",        nq_orb30_ret_m1a,     1.5),
        ("ORB15_RET_M1a_VOL08_RR15",  nq_orb15_ret_m1a_vol, 1.5),
        ("ORB15_RET_M1a_VOL08_RR20",  nq_orb15_ret_m1a_vol, 2.0),
    ]
    nq_full_ecn: Dict[str, List[TradeRec]] = {}
    nq_full_low: Dict[str, List[TradeRec]] = {}
    for name, sigs, rr in nq_specs_list:
        r_e, _ = sim_trade_records(nq_arrs, nq_hm, 15, sigs, rr, "EOD_ONLY", ustec_ecn, 0.010, 0, nq_max_idx, "FIXED_100", nq_feats)
        r_l, _ = sim_trade_records(nq_arrs, nq_hm, 15, sigs, rr, "EOD_ONLY", ustec_low, 0.010, 0, nq_max_idx, "FIXED_100", nq_feats)
        nq_full_ecn[name] = r_e
        nq_full_low[name] = r_l

    nq_cpcv_ecn_sum, nq_cpcv_ecn_df = run_cpcv_pbo(nq_arrs["day_ids"], nq_full_ecn, n_blocks=10, embargo_bars=16, use_raw=False)
    nq_cpcv_low_sum, nq_cpcv_low_df = run_cpcv_pbo(nq_arrs["day_ids"], nq_full_low, n_blocks=10, embargo_bars=16, use_raw=False)
    nq_cpcv_raw_sum, _ = run_cpcv_pbo(nq_arrs["day_ids"], nq_full_ecn, n_blocks=10, embargo_bars=16, use_raw=True)

    _, nq_mat_ecn, nq_names = build_daily_return_matrix(nq_arrs["day_ids"], nq_full_ecn, use_raw=False)
    _, nq_mat_low, _ = build_daily_return_matrix(nq_arrs["day_ids"], nq_full_low, use_raw=False)
    _, nq_mat_raw, _ = build_daily_return_matrix(nq_arrs["day_ids"], nq_full_ecn, use_raw=True)

    nq_spa0_ecn_sum, nq_spa0_ecn_df = run_hansen_spa(nq_mat_ecn, nq_names, bench_vec=None)
    nq_spa0_low_sum, nq_spa0_low_df = run_hansen_spa(nq_mat_low, nq_names, bench_vec=None)
    nq_spa0_raw_sum, _ = run_hansen_spa(nq_mat_raw, nq_names, bench_vec=None)

    base_idx_nq = nq_names.index("ORB15_RET_BASE_RR15")
    upg_nq_names = ["ORB15_RET_M1a_RR15", "ORB15_RET_M1a_RR20", "ORB15_RET_M1a_VOL08_RR15", "ORB15_RET_M1a_VOL08_RR20"]
    upg_nq_idx = [nq_names.index(n) for n in upg_nq_names]
    nq_spab_ecn_sum, nq_spab_ecn_df = run_hansen_spa(nq_mat_ecn[:, upg_nq_idx], upg_nq_names, bench_vec=nq_mat_ecn[:, base_idx_nq])
    nq_spab_low_sum, _ = run_hansen_spa(nq_mat_low[:, upg_nq_idx], upg_nq_names, bench_vec=nq_mat_low[:, base_idx_nq])

    print(f"[CPCV XAU ECN] PBO={xau_cpcv_ecn_sum['PBO%']}% | [CPCV NQ ECN] PBO={nq_cpcv_ecn_sum['PBO%']}% | [CPCV NQ LOW] PBO={nq_cpcv_low_sum['PBO%']}%")
    print(f"[SPA vs 0] XAU ECN p_cons={xau_spa0_ecn_sum['p_SPA_consistent']}, NQ ECN p_cons={nq_spa0_ecn_sum['p_SPA_consistent']}, NQ LOW p_cons={nq_spa0_low_sum['p_SPA_consistent']}")

    # ── Part B: Survival & Conditional MFE/MAE (TRAIN vs BLIND OOS) ────────────────────────────────
    surv_frames: List[pd.DataFrame] = []
    mfe_rows_all: List[dict] = []
    mae_rows_all: List[dict] = []

    b_configs = [
        ("XAU_M15_EOD_RR20", tr_recs_xau_eod, oo_recs_xau_eod),
        ("XAU_M15_UNL_RR25", tr_recs_xau_unl, oo_recs_xau_unl),
        ("USTEC_M15_ORB15_ECN", tr_recs_nq_ecn, oo_recs_nq_ecn),
        ("USTEC_M15_ORB15_LOW", tr_recs_nq_low, oo_recs_nq_low),
    ]
    for s_name, tr_r, oo_r in b_configs:
        for spl_lbl, recs in [("TRAIN", tr_r), ("BLIND_OOS", oo_r)]:
            surv_frames.append(compute_survival_table(s_name, spl_lbl, recs))
            mr, maer = compute_mfe_mae_tables(s_name, spl_lbl, recs)
            mfe_rows_all.extend(mr)
            if maer:
                mae_rows_all.append(maer)

    surv_df = pd.concat(surv_frames, ignore_index=True)
    mfe_df = pd.DataFrame(mfe_rows_all)
    mae_df = pd.DataFrame(mae_rows_all)

    # Merge LowCost CPCV Sharpe column into NQ CPCV table for clean single-glance comparison
    nq_cpcv_merged = nq_cpcv_ecn_df.merge(
        nq_cpcv_low_df[["Strategy", "Full_Net$", "CPCV_Med_OOS_Sharpe", "CPCV_Pos_Splits%"]].rename(
            columns={
                "Full_Net$": "Full_Low$",
                "CPCV_Med_OOS_Sharpe": "Low_Med_OOS_Sharpe",
                "CPCV_Pos_Splits%": "Low_Pos_Splits%",
            }
        ),
        on="Strategy",
    )

    # Merge Raw p-values into XAU SPA vs 0 & vs Base tables
    _, xau_spa0_raw_df = run_hansen_spa(xau_mat_raw, xau_names, bench_vec=None)
    xau_spa0_merged = xau_spa0_ecn_df.merge(
        xau_spa0_raw_df[["Strategy", "t_stat", "p_boot_onesided"]].rename(
            columns={"t_stat": "t_stat_Raw", "p_boot_onesided": "p_boot_Raw"}
        ),
        on="Strategy",
    )

    _, xau_spab_raw_df = run_hansen_spa(xau_mat_raw[:, upg_xau_idx], upg_xau_names, bench_vec=xau_mat_raw[:, base_idx_xau])
    xau_spab_merged = xau_spab_ecn_df.merge(
        xau_spab_raw_df[["Strategy", "t_stat", "p_boot_onesided"]].rename(
            columns={"t_stat": "t_stat_Raw", "p_boot_onesided": "p_boot_Raw"}
        ),
        on="Strategy",
    )

    lines = [
        "<!-- Tarih / Saat: 2026-12-13 03:46 (+03:00) -->",
        "# `V9.5` Kantitatif Doğrulama (`CPCV · PBO · Hansen SPA`) & Manuel Pozisyon Yönetimi (`Survival · MFE/MAE`) Raporu",
        "",
        "> **Kurallar:** Sıfır lookahead, `%1.00` baz risk (`V9.4a R5` hariç), gerçek tarihsel spread + kayma + `$7/lot` ECN (yanında `Raw $0` ve USTEC için `$1.50/lot` LowCost). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.",
        "",
        f"- **Parity `XAU M15 EOD_RR20 T1_T2_T3`:** `TR_Net = ${tr_sum_xau['Net$']:.2f}`, `OOS_Net = ${oo_sum_xau['Net$']:.2f}`, `ALL_Net = ${tr_sum_xau['Net$'] + oo_sum_xau['Net$']:.2f}`",
        f"- **Parity `USTEC M15 ORB15_RETEST RR1.5`:** `TR_ECN = ${tr_sum_nq['Net$']:.2f}`, `OOS_ECN = ${oo_sum_nq['Net$']:.2f}`, `ALL_ECN = ${tr_sum_nq['Net$'] + oo_sum_nq['Net$']:.2f}`",
        "",
        "## Faz A1 — Combinatorial Purged Cross-Validation (`CPCV`, `S=10` → `252` Bölünme, Purged + `16`-Bar Embargo)",
        f"- **`XAUUSD M15` (`12` Aday · ECN `$7`):** `PBO = {xau_cpcv_ecn_sum['PBO%']}%` · `IS_Win Mean IS Sharpe = {xau_cpcv_ecn_sum['IS_Win_Mean_IS_Sharpe']}` → `OOS Sharpe = {xau_cpcv_ecn_sum['IS_Win_Mean_OOS_Sharpe']}` (`Degradation = {xau_cpcv_ecn_sum['Degradation%']}%`, `Med Logit = {xau_cpcv_ecn_sum['Med_Logit']}`) | `Raw $0`: `PBO = {xau_cpcv_raw_sum['PBO%']}%`, `OOS Sharpe = {xau_cpcv_raw_sum['IS_Win_Mean_OOS_Sharpe']}`",
        f"- **`USTEC M15 ORB` (`8` Aday · ECN `$7`):** `PBO = {nq_cpcv_ecn_sum['PBO%']}%` · `IS_Win Mean IS Sharpe = {nq_cpcv_ecn_sum['IS_Win_Mean_IS_Sharpe']}` → `OOS Sharpe = {nq_cpcv_ecn_sum['IS_Win_Mean_OOS_Sharpe']}` (`Degradation = {nq_cpcv_ecn_sum['Degradation%']}%`) | `LowCost $1.50`: `PBO = {nq_cpcv_low_sum['PBO%']}%`, `OOS Sharpe = {nq_cpcv_low_sum['IS_Win_Mean_OOS_Sharpe']}` | `Raw $0`: `PBO = {nq_cpcv_raw_sum['PBO%']}%`",
        "",
        "### `XAUUSD M15` CPCV Dağılımı (`12` Varyant)",
        df_to_md(xau_cpcv_ecn_df),
        "",
        "### `USTEC (NQ) M15 ORB` CPCV Dağılımı (`8` Varyant)",
        df_to_md(nq_cpcv_merged),
        "",
        "## Faz A2 — Hansen's Superior Predictive Ability (`SPA`, `B = 5,000` Stationary Bootstrap, Ort. Blok = `10` Gün)",
        f"- **`XAUUSD M15` vs Sıfır (`0.0` Nakit):** `ECN $7`: `T_SPA = {xau_spa0_ecn_sum['T_SPA']}`, `p_SPA_consistent = {xau_spa0_ecn_sum['p_SPA_consistent']}` (`[{xau_spa0_ecn_sum['p_SPA_lower']}, {xau_spa0_ecn_sum['p_SPA_upper']}]`), Lider: `{xau_spa0_ecn_sum['Best_Model']}` | `Raw $0`: `T_SPA = {xau_spa0_raw_sum['T_SPA']}`, `p_SPA_consistent = {xau_spa0_raw_sum['p_SPA_consistent']}`",
        df_to_md(xau_spa0_merged),
        "",
        f"- **`XAUUSD M15` Güncellemeler vs Baz (`T123_BASE_12B`):** `ECN $7`: `T_SPA = {xau_spab_ecn_sum['T_SPA']}`, `p_SPA_consistent = {xau_spab_ecn_sum['p_SPA_consistent']}`, Lider: `{xau_spab_ecn_sum['Best_Model']}` | `Raw $0`: `p_SPA_consistent = {xau_spab_raw_sum['p_SPA_consistent']}`",
        df_to_md(xau_spab_merged),
        "",
        f"- **`USTEC M15` vs Sıfır (`0.0` Nakit):** `ECN $7`: `T_SPA = {nq_spa0_ecn_sum['T_SPA']}`, `p_SPA_consistent = {nq_spa0_ecn_sum['p_SPA_consistent']}` | `LowCost $1.50`: `T_SPA = {nq_spa0_low_sum['T_SPA']}`, `p_SPA_consistent = {nq_spa0_low_sum['p_SPA_consistent']}` (`Best: {nq_spa0_low_sum['Best_Model']}`) | `Raw $0`: `p_SPA_consistent = {nq_spa0_raw_sum['p_SPA_consistent']}`",
        df_to_md(nq_spa0_ecn_df),
        "",
        f"- **`USTEC M15` Güncellemeler vs Baz (`ORB15_RET_BASE_RR15`):** `ECN $7`: `p_SPA_consistent = {nq_spab_ecn_sum['p_SPA_consistent']}` | `LowCost $1.50`: `p_SPA_consistent = {nq_spab_low_sum['p_SPA_consistent']}`",
        df_to_md(nq_spab_ecn_df),
        "",
        "## Faz B1 — Survival Analysis (`S(t)`) & Zamana Göre Kalan Beklenti (`TRAIN` vs `BLIND_OOS`)",
        df_to_md(surv_df),
        "",
        "## Faz B2 — Koşullu First-Passage `MFE / MAE` & Break-Even Analizi (`TRAIN` vs `BLIND_OOS`)",
        "### `+1.0R` ve `+1.5R` Kilometre Taşları (`Normal Vol` vs `High Vol`)",
        df_to_md(mfe_df),
        "",
        "### Kazanan İşlemler `MAE` Kuantilleri & Geri Çekilme Hayatta Kalma Olasılığı",
        df_to_md(mae_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
