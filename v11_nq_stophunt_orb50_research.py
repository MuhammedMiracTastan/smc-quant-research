# Tarih / Saat: 2026-12-18 14:40 (+03:00)
"""
V11 USTEC (NQ100) M15 Research:
  Part 1 — Stop-Hunting MAE Distribution, Salvageable Stop Rate & SH1/SH2/SH3 Architectures
  Part 2 — ORB 50% SL Extension Matrix (2R -> 2.5R / 3.0R / 4.0R + Profit-Lock & Partial Close)
  Part 3 — Complete Decision Report (v11_nq_stophunt_orb50_report.md) with %1.0 + %0.5 Prop DD
Baseline: V10 NQ (TZ_NY, D3_ORBPCT_015, Hibrit A1b Judas Flip, T2 %65 SL & ORB %50 SL)
Zero Lookahead · Strict Same-Bar SL-Before-TP · Triple Cost (Raw $0 / ECN $7 / LowCost $1.50)
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v10_nq_common import (  # noqa: E402
    NQConfig,
    NQSignal,
    _close_qual,
    _compute_sl_from_tier,
    _front_wall_ok,
    _opp_sweep_ctx,
    load_v10_nq_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v11_nq_stophunt_orb50_report.md"


@dataclass
class V11Config(NQConfig):
    entry_depth: str = "EDGE"         # EDGE | SH1A_35 | SH1B_50
    exit_mode: str = "FIXED"          # FIXED | LOCK15_3R | LOCK15_4R | LOCK20_4R | PARTIAL_35R | PARTIAL_40R
    enable_sh3: bool = False          # One-time re-entry after pre-10:30 NY stop-hunt
    sh3_entry: str = "RETEST"         # RETEST | CLOSE
    sh3_win_end: int = 10 * 60 + 30   # 630 = 10:30 NY
    sh3_max_bars: int = 2             # stop bar + up to 2 bars after


def _compute_v11_sl(
    direction: int,
    req: float,
    orb_h: float,
    orb_l: float,
    atr_val: float,
    sl_tier: str,
    orb50_min_sl_pct: float = 0.0010,
) -> Optional[float]:
    if sl_tier == "ORB_OUT_010":
        raw_sl = (orb_l - 0.10 * atr_val) if direction == 1 else (orb_h + 0.10 * atr_val)
        rd = direction * (req - raw_sl)
        min_d = max(req * orb50_min_sl_pct, 0.25 * atr_val)
        if rd < min_d:
            rd = min_d
            raw_sl = req - direction * rd
        if req <= 0 or (rd / req) > 0.015:
            return None
        return raw_sl
    return _compute_sl_from_tier(direction, req, orb_h, orb_l, atr_val, sl_tier, orb50_min_sl_pct)


def _calc_entry_for_depth(
    depth: str,
    direction: int,
    orb_h: float,
    orb_l: float,
    h: np.ndarray,
    l: np.ndarray,
    i: int,
    is_retest: bool,
    cl: float,
    edge_override: Optional[float] = None,
) -> float:
    orb_rng = orb_h - orb_l
    if not is_retest:
        return cl
    if depth == "SH1A_35":
        return (orb_h - 0.35 * orb_rng) if direction == 1 else (orb_l + 0.35 * orb_rng)
    if depth == "SH1B_50":
        return 0.5 * (orb_h + orb_l)

    # EDGE (exact V10 parity)
    edge = edge_override if edge_override is not None else (orb_h if direction == 1 else orb_l)
    if edge_override is not None and edge_override != (orb_h if direction == 1 else orb_l):
        # Judas A1A custom threshold
        if direction == 1:
            has_fvg = float(l[i]) > float(h[i - 2])
            return min(float(l[i]), edge) if has_fvg else edge
        has_fvg = float(l[i - 2]) > float(h[i])
        return max(float(h[i]), edge) if has_fvg else edge

    if direction == 1:
        has_fvg = float(l[i]) > float(h[i - 2])
        return min(float(l[i]), orb_h) if has_fvg else orb_h
    has_fvg = float(l[i - 2]) > float(h[i])
    return max(float(h[i]), orb_l) if has_fvg else orb_l


def generate_nq_v11_signals(bundle: dict, cfg: V11Config) -> List[NQSignal]:
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    atr = bundle["atr"]
    vol_ratio = bundle["vol_ratio"]
    h4_c, h4_e20, h4_e50 = bundle["h4_c"], bundle["h4_e20"], bundle["h4_e50"]

    hm_arr = bundle["ny_hm"]
    wd_arr = bundle["ny_wd"]
    day_arr = bundle["ny_date"]
    orb_s0 = 9 * 60 + 30
    orb_s1 = orb_s0 + cfg.orb_mins
    trd_s0 = cfg.trd_start_ny
    trd_s1 = cfg.trd_end_ny

    sigs: List[NQSignal] = []
    cur_day = -1
    orb_h, orb_l = math.nan, math.nan
    day_done = False
    acc_cnt = 0
    acc_dir = 0
    first_brk_dir = 0
    first_brk_ext = math.nan
    judas_flipped = False

    for i in range(25, n - 2):
        d_num = int(day_arr[i])
        hm = int(hm_arr[i])
        ny_d = int(bundle["ny_date"][i])

        if d_num != cur_day:
            cur_day = d_num
            orb_h, orb_l = math.nan, math.nan
            day_done = False
            acc_cnt = 0
            acc_dir = 0
            first_brk_dir = 0
            first_brk_ext = math.nan
            judas_flipped = False

        if wd_arr[i] >= 5:
            continue

        hi, lo, cl = float(h[i]), float(l[i]), float(c[i])
        if orb_s0 <= hm < orb_s1:
            orb_h = hi if math.isnan(orb_h) else max(orb_h, hi)
            orb_l = lo if math.isnan(orb_l) else min(orb_l, lo)
            continue

        if math.isnan(orb_h) or math.isnan(orb_l):
            continue

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a):
            continue

        orb_rng = orb_h - orb_l
        orb_pct = (orb_rng / orb_l) if orb_l > 0 else 0.0

        if cfg.min_orb_atr is not None and (orb_rng / a) < cfg.min_orb_atr:
            continue
        if cfg.min_orb_pct is not None and orb_pct < cfg.min_orb_pct:
            continue
        if cfg.min_vol_ratio is not None and float(vol_ratio[i]) < cfg.min_vol_ratio:
            continue

        if hm >= orb_s1 and hm < cfg.judas_win_end and first_brk_dir != 0:
            first_brk_ext = max(first_brk_ext, hi) if first_brk_dir == 1 else min(first_brk_ext, lo)

        if not (orb_s1 <= hm < trd_s1):
            continue

        # A) Judas Flip
        if cfg.arch_mode in ("JUDAS_SOLO", "HYBRID") and first_brk_dir != 0 and (not judas_flipped) and hm < cfg.judas_win_end:
            flip_dir = -first_brk_dir
            thresh = (orb_l if flip_dir == -1 else orb_h)
            cond_cross = (cl < thresh) if flip_dir == -1 else (cl > thresh)
            if cond_cross:
                htf_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
                htf_ok_j = (not cfg.judas_use_htf) or (_relation(flip_dir, htf_b) != "COUNTER")
                q_ok_j = (not cfg.use_m1a) or (_close_qual(o, h, l, c, i, flip_dir) >= 0.60)
                if htf_ok_j and q_ok_j:
                    judas_flipped = True
                    j_is_lim = cfg.judas_entry != "CLOSE"
                    j_req = _calc_entry_for_depth(
                        cfg.entry_depth, flip_dir, orb_h, orb_l, h, l, i, j_is_lim, cl, thresh
                    )
                    j_sl = _compute_v11_sl(flip_dir, j_req, orb_h, orb_l, a, cfg.sl_tier, cfg.orb50_min_sl_pct)
                    if j_sl is not None:
                        opp_swp = _opp_sweep_ctx(bundle, i, flip_dir)
                        if (not cfg.req_opp_sweep) or opp_swp:
                            sigs.append(NQSignal(
                                bar=i, direction=flip_dir, entry_req=float(j_req), is_limit=j_is_lim,
                                sl_px=float(j_sl), ny_date=ny_d, tag="JUDAS",
                                orb_hi=float(orb_h), orb_lo=float(orb_l),
                                allow_after_invalid=True, allow_after_sl=(cfg.hybrid_max_trades >= 2),
                                opp_swept_ctx=opp_swp,
                            ))
                            if cfg.arch_mode == "JUDAS_SOLO":
                                day_done = True
                            continue

        if day_done:
            continue

        raw_dir = 1 if cl > orb_h else (-1 if cl < orb_l else 0)
        if hm < trd_s0:
            if raw_dir != 0 and first_brk_dir == 0:
                first_brk_dir = raw_dir
                first_brk_ext = hi if raw_dir == 1 else lo
            continue

        if raw_dir == 0:
            acc_cnt = 0
            acc_dir = 0
            continue

        if first_brk_dir == 0:
            first_brk_dir = raw_dir
            first_brk_ext = hi if raw_dir == 1 else lo

        if cfg.arch_mode == "JUDAS_SOLO":
            day_done = True
            continue

        if cfg.entry_mode == "D2B_2BAR_ACC":
            if raw_dir == acc_dir:
                acc_cnt += 1
            else:
                acc_dir = raw_dir
                acc_cnt = 1
            if acc_cnt < 2:
                continue

        h4_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
        if cfg.use_htf and _relation(raw_dir, h4_b) == "COUNTER":
            day_done = True
            continue
        if cfg.use_m1a and _close_qual(o, h, l, c, i, raw_dir) < 0.60:
            continue

        is_limit = cfg.entry_mode != "CLOSE"
        req = _calc_entry_for_depth(cfg.entry_depth, raw_dir, orb_h, orb_l, h, l, i, is_limit, cl)
        sl_px = _compute_v11_sl(raw_dir, req, orb_h, orb_l, a, cfg.sl_tier, cfg.orb50_min_sl_pct)
        day_done = True
        if sl_px is None:
            continue

        opp_swp = _opp_sweep_ctx(bundle, i, raw_dir)
        if cfg.req_opp_sweep and not opp_swp:
            continue

        sigs.append(NQSignal(
            bar=i, direction=raw_dir, entry_req=float(req), is_limit=is_limit,
            sl_px=float(sl_px), ny_date=ny_d, tag="ORB",
            orb_hi=float(orb_h), orb_lo=float(orb_l),
            opp_swept_ctx=opp_swp,
        ))

    return sigs


def _run_trade_exit(
    bundle: dict,
    spec: AssetSpec,
    cfg: V11Config,
    d: int,
    fill_bar: int,
    raw_entry: float,
    actual_entry: float,
    sl_px: float,
    lots: float,
    end_bar: int,
) -> dict:
    arrs = bundle["arrs"]
    o, h, l, c, spr = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"]
    hm_arr = bundle["ny_hm"]
    ny_dates = bundle["ny_date"]
    eod_hm = cfg.eod_ny_hm
    slip_px = spec.slippage_price

    rd = abs(actual_entry - sl_px)
    raw_rd = abs(raw_entry - sl_px)
    cur_day = ny_dates[fill_bar]

    # Configure target & management
    ex_m = cfg.exit_mode
    if ex_m == "FIXED":
        target_rr = cfg.rr
    elif ex_m == "LOCK15_3R":
        target_rr = 3.0
    elif ex_m in ("LOCK15_4R", "LOCK20_4R", "PARTIAL_40R"):
        target_rr = 4.0
    elif ex_m == "PARTIAL_35R":
        target_rr = 3.5
    else:
        target_rr = cfg.rr

    tp_px = actual_entry + d * target_rr * rd
    raw_tp = raw_entry + d * target_rr * raw_rd

    eff_sl = sl_px
    locked_r = -1.0
    partial_done = False
    rem_frac = 1.0
    realized_raw = 0.0
    realized_ecn_gross = 0.0
    realized_comm = 0.0

    # Intrabar MFE / MAE tracking across trade lifetime
    max_fav_pts = 0.0
    max_adv_pts = 0.0
    exit_bar = -1
    outcome = "EOD"

    for k in range(fill_bar + 1, min(end_bar, fill_bar + 192) + 1):
        dk = ny_dates[k]
        if dk != cur_day:
            exit_bar = max(fill_bar + 1, k - 1)
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            rem_l = lots * rem_frac
            realized_raw += d * (c[exit_bar] - raw_entry) * rem_l * spec.usd_per_unit
            realized_ecn_gross += d * (ex_px - actual_entry) * rem_l * spec.usd_per_unit
            realized_comm += spec.comm_per_lot * rem_l
            outcome = "EOD"
            break

        spr_k = spr[k] * spec.point
        bid_lo, bid_hi = float(l[k]), float(h[k])
        ask_lo, ask_hi = float(l[k]) + spr_k, float(h[k]) + spr_k

        # Update MAE / MFE on bar k
        adv = max(0.0, (actual_entry - (bid_lo - slip_px)) if d == 1 else ((ask_hi + slip_px) - actual_entry))
        fav = max(0.0, (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo))
        max_adv_pts = max(max_adv_pts, adv)
        max_fav_pts = max(max_fav_pts, fav)

        # 1. STRICT SL FIRST (uses active eff_sl from prior bar!)
        if (d == 1 and bid_lo <= eff_sl) or (d == -1 and ask_hi >= eff_sl):
            exit_bar = k
            if locked_r > 0:
                ex_px = eff_sl
                raw_exit = raw_entry + d * locked_r * raw_rd
            elif locked_r == 0.0:
                ex_px = eff_sl
                raw_exit = raw_entry
            else:
                ex_px = (min(float(o[k]), eff_sl) - slip_px) if d == 1 else (max(float(o[k]) + spr_k, eff_sl) + slip_px)
                raw_exit = eff_sl
            rem_l = lots * rem_frac
            realized_raw += d * (raw_exit - raw_entry) * rem_l * spec.usd_per_unit
            realized_ecn_gross += d * (ex_px - actual_entry) * rem_l * spec.usd_per_unit
            realized_comm += spec.comm_per_lot * rem_l
            outcome = "LOCK" if locked_r > 0 else ("BE" if locked_r == 0.0 else "SL")
            break

        # 2. Full Target Hit
        if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
            exit_bar = k
            rem_l = lots * rem_frac
            realized_raw += d * (raw_tp - raw_entry) * rem_l * spec.usd_per_unit
            realized_ecn_gross += d * (tp_px - actual_entry) * rem_l * spec.usd_per_unit
            realized_comm += spec.comm_per_lot * rem_l
            outcome = "TP"
            break

        # 3. Profit-Lock / Partial Management (takes effect strictly on NEXT bar k+1+)
        r2_px = actual_entry + d * 2.0 * rd
        r2_raw = raw_entry + d * 2.0 * raw_rd
        r2_hit = (d == 1 and bid_hi >= r2_px) or (d == -1 and ask_lo <= r2_px)

        if ex_m in ("LOCK15_3R", "LOCK15_4R") and locked_r < 1.5 and r2_hit:
            locked_r = 1.5
            eff_sl = actual_entry + d * 1.5 * rd
        elif ex_m == "LOCK20_4R":
            r3_px = actual_entry + d * 3.0 * rd
            r3_hit = (d == 1 and bid_hi >= r3_px) or (d == -1 and ask_lo <= r3_px)
            if locked_r < 2.0 and r3_hit:
                locked_r = 2.0
                eff_sl = actual_entry + d * 2.0 * rd
            elif locked_r < 1.0 and r2_hit:
                locked_r = 1.0
                eff_sl = actual_entry + d * 1.0 * rd
        elif ex_m in ("PARTIAL_35R", "PARTIAL_40R") and (not partial_done) and r2_hit:
            partial_done = True
            half_l = lots * 0.5
            rem_frac = 0.5
            realized_raw += d * (r2_raw - raw_entry) * half_l * spec.usd_per_unit
            realized_ecn_gross += d * (r2_px - actual_entry) * half_l * spec.usd_per_unit
            realized_comm += spec.comm_per_lot * half_l
            locked_r = 0.0
            eff_sl = actual_entry

        # 4. Mandatory 16:00 NY EOD
        if cfg.use_eod and hm_arr[k] >= eod_hm:
            exit_bar = k
            ex_px = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spr_k + slip_px)
            rem_l = lots * rem_frac
            realized_raw += d * (float(c[k]) - raw_entry) * rem_l * spec.usd_per_unit
            realized_ecn_gross += d * (ex_px - actual_entry) * rem_l * spec.usd_per_unit
            realized_comm += spec.comm_per_lot * rem_l
            outcome = "EOD"
            break

    if exit_bar < 0:
        exit_bar = min(end_bar, fill_bar + 192)
        spr_end = spr[exit_bar] * spec.point
        ex_px = (float(c[exit_bar]) - slip_px) if d == 1 else (float(c[exit_bar]) + spr_end + slip_px)
        rem_l = lots * rem_frac
        realized_raw += d * (float(c[exit_bar]) - raw_entry) * rem_l * spec.usd_per_unit
        realized_ecn_gross += d * (ex_px - actual_entry) * rem_l * spec.usd_per_unit
        realized_comm += spec.comm_per_lot * rem_l
        outcome = "CAP"

    return {
        "exit_bar": exit_bar,
        "outcome": outcome,
        "raw_pnl": realized_raw,
        "net_pnl": realized_ecn_gross - realized_comm,
        "max_fav_r": max_fav_pts / max(rd, 1e-9),
        "max_adv_pts": max_adv_pts,
    }


def sim_v11_nq(
    bundle: dict,
    signals: List[NQSignal],
    spec: AssetSpec,
    cfg: V11Config,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
    collect_trades: bool = False,
) -> dict:
    arrs = bundle["arrs"]
    o, h, l, c, spr, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["n"]
    atr = bundle["atr"]
    hm_arr = bundle["ny_hm"]
    ny_dates = bundle["ny_date"]
    ny_years = bundle["ny_year"]
    bar_mins = bundle["bar_mins"]
    h4_c, h4_e20, h4_e50 = bundle["h4_c"], bundle["h4_e20"], bundle["h4_e50"]
    slip_px = spec.slippage_price

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    busy_until = -1
    day_state: Dict[int, Dict[str, object]] = {}

    raw_list: List[float] = []
    net_list: List[float] = []
    hold_hrs: List[float] = []
    trade_yrs: List[int] = []
    mfe_r_list: List[float] = []
    trades_log: List[dict] = []

    def _try_fill_signal(sig_bar: int, d: int, entry_req: float, is_limit: bool, sl_px: float, orb_hi: float, orb_lo: float, ny_d: int, tag: str):
        nonlocal bal, peak_eq, max_tot_dd, busy_until
        fill_bar = -1
        raw_entry = entry_req
        actual_entry = entry_req

        if not is_limit:
            if sig_bar + 1 > end_bar:
                return None
            fill_bar = sig_bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = float(o[fill_bar])
            actual_entry = (raw_entry + spr_f + slip_px) if d == 1 else (raw_entry - slip_px)
        else:
            tp_ref = entry_req + d * 2.0 * abs(entry_req - sl_px)
            for j in range(sig_bar + 1, min(end_bar, sig_bar + cfg.lim_bars) + 1):
                if cfg.use_eod and hm_arr[j] >= cfg.eod_ny_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                if d == 1 and (l[j] + spr_j <= entry_req <= h[j] + spr_j or o[j] + spr_j <= entry_req):
                    raw_entry = min(float(o[j]), entry_req) if o[j] < entry_req else entry_req
                    actual_entry = raw_entry + slip_px * 0.5
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= entry_req <= h[j] or o[j] >= entry_req):
                    raw_entry = max(float(o[j]), entry_req) if o[j] > entry_req else entry_req
                    actual_entry = raw_entry - slip_px * 0.5
                    fill_bar = j
                    break

        if fill_bar < 0 or (cfg.use_eod and hm_arr[fill_bar] >= cfg.eod_ny_hm):
            return None

        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            return None

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        lots = round(lots, 6)
        if lots < spec.vol_min:
            return None

        res = _run_trade_exit(bundle, spec, cfg, d, fill_bar, raw_entry, actual_entry, sl_px, lots, end_bar)
        exit_bar = res["exit_bar"]
        net_pnl = res["net_pnl"]
        raw_pnl = res["raw_pnl"]

        # Track intrabar worst equity estimate cleanly
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)

        raw_list.append(raw_pnl)
        net_list.append(net_pnl)
        hold_hrs.append((exit_bar - fill_bar) * bar_mins / 60.0)
        trade_yrs.append(int(ny_years[fill_bar]))
        mfe_r_list.append(float(res["max_fav_r"]))
        busy_until = exit_bar

        if collect_trades:
            orb_rng = max(orb_hi - orb_lo, 1e-9)
            atr_f = max(float(atr[fill_bar]), 1e-9)
            trades_log.append({
                "tag": tag,
                "dir": d,
                "fill_bar": fill_bar,
                "exit_bar": exit_bar,
                "fill_hm": int(hm_arr[fill_bar]),
                "exit_hm": int(hm_arr[exit_bar]),
                "ny_date": ny_d,
                "entry": actual_entry,
                "sl": sl_px,
                "rd": rd,
                "orb_hi": orb_hi,
                "orb_lo": orb_lo,
                "atr": atr_f,
                "outcome": res["outcome"],
                "net_pnl": net_pnl,
                "mae_pts": res["max_adv_pts"],
                "mae_orb_pct": res["max_adv_pts"] / orb_rng * 100.0,
                "mae_atr": res["max_adv_pts"] / atr_f,
                "mfe_r": res["max_fav_r"],
            })
        return res

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        ds = day_state.get(sig.ny_date, {"fills": 0, "sl_hits": 0, "last_out": "", "sh3_used": False})
        fills_today = int(ds["fills"])
        last_out = str(ds["last_out"])

        if fills_today >= 1:
            if sig.tag != "JUDAS" or fills_today >= cfg.hybrid_max_trades:
                continue
            if last_out == "SL" and not sig.allow_after_sl:
                continue
            if last_out != "SL":
                continue

        res = _try_fill_signal(
            sig.bar, sig.direction, sig.entry_req, sig.is_limit, sig.sl_px,
            sig.orb_hi, sig.orb_lo, sig.ny_date, sig.tag,
        )
        if res is None:
            continue

        ds_new = dict(ds)
        ds_new["fills"] = fills_today + 1
        ds_new["sl_hits"] = int(ds["sl_hits"]) + (1 if res["outcome"] == "SL" else 0)
        ds_new["last_out"] = res["outcome"]
        day_state[sig.ny_date] = ds_new

        # SH3: One-time re-entry after pre-10:30 NY stop-hunt
        if (
            cfg.enable_sh3
            and (not bool(ds_new["sh3_used"]))
            and res["outcome"] == "SL"
            and hm_arr[res["exit_bar"]] < cfg.sh3_win_end
        ):
            ex_b = int(res["exit_bar"])
            d = sig.direction
            for m in range(ex_b, min(end_bar - 1, ex_b + cfg.sh3_max_bars) + 1):
                if ny_dates[m] != sig.ny_date or hm_arr[m] >= cfg.sh3_win_end:
                    break
                cl_m = float(c[m])
                re_cross = (cl_m > sig.orb_hi) if d == 1 else (cl_m < sig.orb_lo)
                if not re_cross:
                    continue
                if _close_qual(o, h, l, c, m, d) < 0.60:
                    continue
                h4_b = _bias_val(float(h4_c[m]), float(h4_e20[m]), float(h4_e50[m]))
                if cfg.use_htf and _relation(d, h4_b) == "COUNTER":
                    break
                a_m = float(atr[m])
                is_lim_sh3 = cfg.sh3_entry != "CLOSE"
                req_sh3 = (sig.orb_hi if d == 1 else sig.orb_lo) if is_lim_sh3 else cl_m
                sl_sh3 = _compute_v11_sl(d, req_sh3, sig.orb_hi, sig.orb_lo, a_m, cfg.sl_tier, cfg.orb50_min_sl_pct)
                if sl_sh3 is None:
                    break
                res_sh3 = _try_fill_signal(
                    m, d, req_sh3, is_lim_sh3, sl_sh3, sig.orb_hi, sig.orb_lo, sig.ny_date, "SH3",
                )
                ds_new["sh3_used"] = True
                if res_sh3 is not None:
                    ds_new["fills"] = int(ds_new["fills"]) + 1
                    ds_new["sl_hits"] = int(ds_new["sl_hits"]) + (1 if res_sh3["outcome"] == "SL" else 0)
                    ds_new["last_out"] = res_sh3["outcome"]
                    day_state[sig.ny_date] = ds_new
                break

    double_stop_days = sum(1 for v in day_state.values() if int(v["sl_hits"]) >= 2)
    if not net_list:
        return {
            "N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0,
            "MaxDD%": 0.0, "AvgHoldH": 0.0, "Hit2R%": 0.0, "Hit3R%": 0.0, "Hit4R%": 0.0,
            "DblStopD": 0, "yr_net": {}, "trades_log": [],
        }

    arr_n = np.array(net_list, dtype=np.float64)
    arr_mfe = np.array(mfe_r_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    yr_net: Dict[int, float] = {}
    for y, npnl in zip(trade_yrs, net_list):
        yr_net[y] = yr_net.get(y, 0.0) + npnl

    return {
        "N": len(net_list),
        "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)),
        "Net$": float(arr_n.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd),
        "AvgHoldH": float(np.mean(hold_hrs)),
        "Hit2R%": 100.0 * float((arr_mfe >= 2.0).sum()) / len(arr_mfe),
        "Hit3R%": 100.0 * float((arr_mfe >= 3.0).sum()) / len(arr_mfe),
        "Hit4R%": 100.0 * float((arr_mfe >= 4.0).sum()) / len(arr_mfe),
        "DblStopD": double_stop_days,
        "yr_net": yr_net,
        "trades_log": trades_log,
    }


def eval_v11_nq_row(
    bundle: dict,
    signals: List[NQSignal],
    cfg: V11Config,
    base_row: Optional[dict] = None,
    extra: Optional[dict] = None,
    risk_pct: float = 0.01,
) -> dict:
    tr_end = bundle["tr_end"]
    max_idx = bundle["arrs"]["n"] - 1
    se = bundle["spec_ecn"]
    sl = bundle["spec_low"]

    tr_e = sim_v11_nq(bundle, signals, se, cfg, 0, tr_end, risk_pct=risk_pct)
    oo_e = sim_v11_nq(bundle, signals, se, cfg, tr_end + 1, max_idx, risk_pct=risk_pct)
    tr_l = sim_v11_nq(bundle, signals, sl, cfg, 0, tr_end, risk_pct=risk_pct)
    oo_l = sim_v11_nq(bundle, signals, sl, cfg, tr_end + 1, max_idx, risk_pct=risk_pct)

    all_raw = tr_e["Raw$"] + oo_e["Raw$"]
    all_ecn = tr_e["Net$"] + oo_e["Net$"]
    all_low = tr_l["Net$"] + oo_l["Net$"]
    max_dd_ecn = max(tr_e["MaxDD%"], oo_e["MaxDD%"])
    max_dd_low = max(tr_l["MaxDD%"], oo_l["MaxDD%"])
    tot_n = tr_e["N"] + oo_e["N"]
    avg_hold = ((tr_e["AvgHoldH"] * tr_e["N"]) + (oo_e["AvgHoldH"] * oo_e["N"])) / tot_n if tot_n else 0.0
    hit2r = ((tr_e["Hit2R%"] * tr_e["N"]) + (oo_e["Hit2R%"] * oo_e["N"])) / tot_n if tot_n else 0.0
    hit3r = ((tr_e["Hit3R%"] * tr_e["N"]) + (oo_e["Hit3R%"] * oo_e["N"])) / tot_n if tot_n else 0.0
    hit4r = ((tr_e["Hit4R%"] * tr_e["N"]) + (oo_e["Hit4R%"] * oo_e["N"])) / tot_n if tot_n else 0.0

    yr_cols: Dict[str, object] = {}
    pos_e, pos_l, tot_y = 0, 0, 0
    for y in (2022, 2023, 2024, 2025, 2026):
        e_val = tr_e["yr_net"].get(y, 0.0) + oo_e["yr_net"].get(y, 0.0)
        l_val = tr_l["yr_net"].get(y, 0.0) + oo_l["yr_net"].get(y, 0.0)
        has_y = (y in tr_e["yr_net"]) or (y in oo_e["yr_net"])
        yr_cols[f"Y{str(y)[2:]}_ECN"] = round(e_val, 1)
        yr_cols[f"Y{str(y)[2:]}_Low"] = round(l_val, 1)
        if has_y:
            tot_y += 1
            if e_val > 0:
                pos_e += 1
            if l_val > 0:
                pos_l += 1

    both_ecn = bool(tr_e["Net$"] > 0 and oo_e["Net$"] > 0)
    both_low = bool(tr_l["Net$"] > 0 and oo_l["Net$"] > 0)

    row: Dict[str, object] = {}
    if extra:
        row.update(extra)
    row.update({
        "Variant": cfg.name,
        "N": tot_n,
        "TR_N": tr_e["N"],
        "TR_Win%": round(tr_e["Win%"], 2),
        "TR_ECN$": round(tr_e["Net$"], 1),
        "TR_Low$": round(tr_l["Net$"], 1),
        "OOS_N": oo_e["N"],
        "OOS_Win%": round(oo_e["Win%"], 2),
        "OOS_ECN$": round(oo_e["Net$"], 1),
        "OOS_Low$": round(oo_l["Net$"], 1),
        "ALL_Raw$": round(all_raw, 1),
        "ALL_ECN$": round(all_ecn, 1),
        "ALL_Low$": round(all_low, 1),
        "PF_ECN": round((tr_e["PF"] + oo_e["PF"]) * 0.5, 2),
        "MaxDD_E%": round(max_dd_ecn, 2),
        "MaxDD_L%": round(max_dd_low, 2),
        "Hit2R%": round(hit2r, 1),
        "Hit3R%": round(hit3r, 1),
        "Hit4R%": round(hit4r, 1),
        "AvgHoldH": round(avg_hold, 2),
        "DblStopD": tr_e["DblStopD"] + oo_e["DblStopD"],
        "PosYrs_E": f"{pos_e}/{tot_y}",
        "PosYrs_L": f"{pos_l}/{tot_y}",
        "BothPos_E": both_ecn,
        "BothPos_L": both_low,
        **yr_cols,
    })

    if base_row is not None:
        d_raw = float(row["ALL_Raw$"]) - float(base_row["ALL_Raw$"])
        d_tr_e = float(row["TR_ECN$"]) - float(base_row["TR_ECN$"])
        d_oo_e = float(row["OOS_ECN$"]) - float(base_row["OOS_ECN$"])
        d_all_e = float(row["ALL_ECN$"]) - float(base_row["ALL_ECN$"])
        d_tr_l = float(row["TR_Low$"]) - float(base_row["TR_Low$"])
        d_oo_l = float(row["OOS_Low$"]) - float(base_row["OOS_Low$"])
        d_all_l = float(row["ALL_Low$"]) - float(base_row["ALL_Low$"])
        d_dd_e = float(row["MaxDD_E%"]) - float(base_row["MaxDD_E%"])
        d_dd_l = float(row["MaxDD_L%"]) - float(base_row["MaxDD_L%"])
        row.update({
            "dALL_Raw$": round(d_raw, 1),
            "dALL_ECN$": round(d_all_e, 1),
            "dALL_Low$": round(d_all_l, 1),
            "dDD_E%": round(d_dd_e, 2),
            "dDD_L%": round(d_dd_l, 2),
        })
        adopt_e = both_ecn and d_tr_e > 0 and d_oo_e > 0 and d_dd_e <= 1.5
        adopt_l = both_low and d_tr_l > 0 and d_oo_l > 0 and d_dd_l <= 1.5
        safer_e = both_ecn and d_dd_e <= -1.0 and float(row["ALL_ECN$"]) >= 0.85 * float(base_row["ALL_ECN$"])
        safer_l = both_low and d_dd_l <= -1.0 and float(row["ALL_Low$"]) >= 0.85 * float(base_row["ALL_Low$"])
        if adopt_e or adopt_l:
            verdict = "ADOPT-CANDIDATE"
        elif safer_e or safer_l:
            verdict = "PROP-SAFER"
        else:
            verdict = "REJECT"
        row["Verdict"] = verdict
    else:
        row.update({
            "dALL_Raw$": 0.0,
            "dALL_ECN$": 0.0,
            "dALL_Low$": 0.0,
            "dDD_E%": 0.0,
            "dDD_L%": 0.0,
            "Verdict": "BASE",
        })
    return row


def analyze_mae_and_salvage(bundle: dict, cfg: V11Config) -> dict:
    sigs = generate_nq_v11_signals(bundle, cfg)
    max_idx = bundle["arrs"]["n"] - 1
    arrs = bundle["arrs"]
    h, l, hm_arr, ny_dates = arrs["h"], arrs["l"], bundle["ny_hm"], bundle["ny_date"]

    sim_full = sim_v11_nq(bundle, sigs, bundle["spec_ecn"], cfg, 0, max_idx, risk_pct=0.01, collect_trades=True)
    tlog = sim_full["trades_log"]
    all_df = pd.DataFrame(tlog)
    wins = all_df[all_df["net_pnl"] > 0]
    losses = all_df[all_df["net_pnl"] <= 0]

    # Salvageable Stop-Hunt check: among SL-stopped trades, stayed safe of opposite ORB +/- 0.10*ATR and reached 2R/3R before 16:00 NY
    sl_df = all_df[all_df["outcome"] == "SL"]
    salv_2r = 0
    salv_3r = 0
    early_sl = 0
    early_salv_2r = 0
    for _, r in sl_df.iterrows():
        d = int(r["dir"])
        fb = int(r["fill_bar"])
        ent = float(r["entry"])
        rd = float(r["rd"])
        safe_sl = (float(r["orb_lo"]) - 0.10 * float(r["atr"])) if d == 1 else (float(r["orb_hi"]) + 0.10 * float(r["atr"]))
        t2_px = ent + d * 2.0 * rd
        t3_px = ent + d * 3.0 * rd
        broke_safe = False
        hit_2r = False
        hit_3r = False
        for k in range(fb + 1, min(max_idx, fb + 40)):
            if ny_dates[k] != int(r["ny_date"]) or hm_arr[k] >= 960:
                break
            if (d == 1 and float(l[k]) <= safe_sl) or (d == -1 and float(h[k]) >= safe_sl):
                broke_safe = True
                break
            if (d == 1 and float(h[k]) >= t2_px) or (d == -1 and float(l[k]) <= t2_px):
                hit_2r = True
            if (d == 1 and float(h[k]) >= t3_px) or (d == -1 and float(l[k]) <= t3_px):
                hit_3r = True
        is_early = int(r["exit_hm"]) < 630
        if is_early:
            early_sl += 1
        if (not broke_safe) and hit_2r:
            salv_2r += 1
            if is_early:
                early_salv_2r += 1
        if (not broke_safe) and hit_3r:
            salv_3r += 1

    def _stats(sub: pd.DataFrame) -> dict:
        if len(sub) == 0:
            return {"N": 0, "OrbMean%": 0.0, "OrbP75%": 0.0, "OrbP90%": 0.0, "AtrMean": 0.0, "AtrP75": 0.0, "AtrP90": 0.0}
        return {
            "N": len(sub),
            "OrbMean%": round(float(sub["mae_orb_pct"].mean()), 1),
            "OrbP75%": round(float(np.percentile(sub["mae_orb_pct"], 75)), 1),
            "OrbP90%": round(float(np.percentile(sub["mae_orb_pct"], 90)), 1),
            "AtrMean": round(float(sub["mae_atr"].mean()), 2),
            "AtrP75": round(float(np.percentile(sub["mae_atr"], 75)), 2),
            "AtrP90": round(float(np.percentile(sub["mae_atr"], 90)), 2),
        }

    return {
        "Config": cfg.name,
        "TotalN": len(all_df),
        "WinN": len(wins),
        "SL_N": len(sl_df),
        "Early_SL_Pre1030": early_sl,
        "Salvage_2R_Pct": round(100.0 * salv_2r / len(sl_df), 1) if len(sl_df) else 0.0,
        "Salvage_3R_Pct": round(100.0 * salv_3r / len(sl_df), 1) if len(sl_df) else 0.0,
        "Early_Salv2R_Pct": round(100.0 * early_salv_2r / early_sl, 1) if early_sl else 0.0,
        "All": _stats(all_df),
        "Winners": _stats(wins),
        "Losers": _stats(losses),
    }


def main() -> None:
    print("[V11 NQ] Loading USTEC M15 bundle...")
    bundle = load_v10_nq_bundle("M15")

    # ── Part 1A: MAE & Salvageable Stop-Hunt Diagnosis ──
    mae_rows = []
    for cname, slt in [("V10_HYB1_T2_65", "T2_65"), ("V10_HYB1_ORB50", "ORB_50")]:
        c_diag = V11Config(
            name=cname,
            arch_mode="HYBRID",
            sl_tier=slt,
            judas_sl_mode=slt,
            min_orb_pct=0.0015,
            hybrid_max_trades=1,
            rr=2.0,
        )
        res = analyze_mae_and_salvage(bundle, c_diag)
        for grp in ("All", "Winners", "Losers"):
            st = res[grp]
            mae_rows.append({
                "Model": cname,
                "Group": grp,
                "N": st["N"],
                "MAE_ORB_Mean%": st["OrbMean%"],
                "MAE_ORB_P75%": st["OrbP75%"],
                "MAE_ORB_P90%": st["OrbP90%"],
                "MAE_ATR_Mean": st["AtrMean"],
                "MAE_ATR_P75": st["AtrP75"],
                "MAE_ATR_P90": st["AtrP90"],
                "SL_N": res["SL_N"],
                "EarlySL<10:30": res["Early_SL_Pre1030"],
                "Salvage2R%": res["Salvage_2R_Pct"],
                "Salvage3R%": res["Salvage_3R_Pct"],
                "EarlySalv2R%": res["Early_Salv2R_Pct"],
            })

    # ── Part 1B: Stop-Hunt Protection Variants vs V10 Baselines ──
    base_hyb_t2 = V11Config(
        name="BASE_HYB1_T2_65", arch_mode="HYBRID", sl_tier="T2_65", judas_sl_mode="T2_65", min_orb_pct=0.0015, rr=2.0
    )
    sigs_bt2 = generate_nq_v11_signals(bundle, base_hyb_t2)
    row_base_t2 = eval_v11_nq_row(bundle, sigs_bt2, base_hyb_t2, None, {"Group": "BASE"})

    base_hyb_50 = V11Config(
        name="BASE_HYB1_ORB50", arch_mode="HYBRID", sl_tier="ORB_50", judas_sl_mode="ORB_50", min_orb_pct=0.0015, rr=2.0
    )
    sigs_b50 = generate_nq_v11_signals(bundle, base_hyb_50)
    row_base_50 = eval_v11_nq_row(bundle, sigs_b50, base_hyb_50, row_base_t2, {"Group": "BASE"})

    sh_configs = [
        ("SH1", V11Config(name="SH1a_35_ORBOUT_STD", arch_mode="ORB", entry_depth="SH1A_35", sl_tier="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH1", V11Config(name="SH1a_35_ORBOUT_HYB1", arch_mode="HYBRID", entry_depth="SH1A_35", sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH1", V11Config(name="SH1b_50_ORBOUT_STD", arch_mode="ORB", entry_depth="SH1B_50", sl_tier="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH1", V11Config(name="SH1b_50_ORBOUT_HYB1", arch_mode="HYBRID", entry_depth="SH1B_50", sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH2", V11Config(name="SH2a_1015_35_ORBOUT_HYB1", arch_mode="HYBRID", trd_start_ny=615, entry_depth="SH1A_35", sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH2", V11Config(name="SH2b_1015_50_ORBOUT_HYB1", arch_mode="HYBRID", trd_start_ny=615, entry_depth="SH1B_50", sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0)),
        ("SH3", V11Config(name="SH3_REENTRY_RET_T2_65", arch_mode="HYBRID", sl_tier="T2_65", judas_sl_mode="T2_65", min_orb_pct=0.0015, rr=2.0, enable_sh3=True, sh3_entry="RETEST")),
        ("SH3", V11Config(name="SH3_REENTRY_CLS_T2_65", arch_mode="HYBRID", sl_tier="T2_65", judas_sl_mode="T2_65", min_orb_pct=0.0015, rr=2.0, enable_sh3=True, sh3_entry="CLOSE")),
        ("SH3", V11Config(name="SH3_REENTRY_RET_ORB50", arch_mode="HYBRID", sl_tier="ORB_50", judas_sl_mode="ORB_50", min_orb_pct=0.0015, rr=2.0, enable_sh3=True, sh3_entry="RETEST")),
    ]

    sh_rows = [row_base_t2, row_base_50]
    for grp, scfg in sh_configs:
        cmp_base = row_base_50 if "ORB50" in scfg.name else row_base_t2
        s_list = generate_nq_v11_signals(bundle, scfg)
        sh_rows.append(eval_v11_nq_row(bundle, s_list, scfg, cmp_base, {"Group": grp}))

    # Pick strongest SH1 candidate by ALL_Low$ for Part 2 comparison
    sh1_candidates = [r for r in sh_rows if r["Group"] == "SH1"]
    best_sh1_row = max(sh1_candidates, key=lambda r: float(r["ALL_Low$"]))
    best_sh1_name = str(best_sh1_row["Variant"])
    best_sh1_cfg = next(c for _, c in sh_configs if c.name == best_sh1_name)

    # ── Part 2: ORB %50 SL Extension Matrix (2.0R -> 4.0R + Profit-Lock & Partial) ──
    ext_specs = [
        ("RR20_BASE", "FIXED", 2.0),
        ("RR25_FIX", "FIXED", 2.5),
        ("RR30_FIX", "FIXED", 3.0),
        ("RR40_FIX", "FIXED", 4.0),
        ("EXT_LOCK15_3R", "LOCK15_3R", 3.0),
        ("EXT_LOCK15_4R", "LOCK15_4R", 4.0),
        ("EXT_LOCK20_4R", "LOCK20_4R", 4.0),
        ("EXT_PARTIAL_35R", "PARTIAL_35R", 3.5),
        ("EXT_PARTIAL_40R", "PARTIAL_40R", 4.0),
    ]

    ext_rows = []
    # Series A: V10 ORB %50 SL (Edge Entry)
    row_ext_base_50 = eval_v11_nq_row(bundle, sigs_b50, base_hyb_50, None, {"Track": "ORB50_EDGE"})
    ext_rows.append(row_ext_base_50)
    for tag, ex_m, rr_v in ext_specs[1:]:
        ecfg = V11Config(
            name=f"ORB50_{tag}", arch_mode="HYBRID", sl_tier="ORB_50", judas_sl_mode="ORB_50",
            min_orb_pct=0.0015, rr=rr_v, exit_mode=ex_m,
        )
        ext_rows.append(eval_v11_nq_row(bundle, sigs_b50, ecfg, row_ext_base_50, {"Track": "ORB50_EDGE"}))

    # Series B: Both SH1a and SH1b HYB1 Deep Retest + ORBOUT_010
    for sh_label, sh_depth in [("SH1a_35_HYB1", "SH1A_35"), ("SH1b_50_HYB1", "SH1B_50")]:
        b_cfg = V11Config(
            name=f"{sh_label}_RR20", arch_mode="HYBRID", entry_depth=sh_depth,
            sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=2.0,
        )
        s_sh = generate_nq_v11_signals(bundle, b_cfg)
        b_row = eval_v11_nq_row(bundle, s_sh, b_cfg, row_base_t2, {"Track": sh_label})
        ext_rows.append(b_row)
        for tag, ex_m, rr_v in ext_specs[1:]:
            ecfg = V11Config(
                name=f"{sh_label}_{tag}", arch_mode="HYBRID", entry_depth=sh_depth,
                sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015,
                rr=rr_v, exit_mode=ex_m,
            )
            ext_rows.append(eval_v11_nq_row(bundle, s_sh, ecfg, b_row, {"Track": sh_label}))

    # Series C: T2 %65 SL Reference check for 2R->+1.5R Lock & RR 3.0
    ext_rows.append(eval_v11_nq_row(bundle, sigs_bt2, base_hyb_t2, None, {"Track": "T2_65_REF"}))
    for tag, ex_m, rr_v in [("RR30_FIX", "FIXED", 3.0), ("EXT_LOCK15_3R", "LOCK15_3R", 3.0), ("EXT_LOCK15_4R", "LOCK15_4R", 4.0)]:
        ecfg = V11Config(
            name=f"T2_65_{tag}", arch_mode="HYBRID", sl_tier="T2_65", judas_sl_mode="T2_65",
            min_orb_pct=0.0015, rr=rr_v, exit_mode=ex_m,
        )
        ext_rows.append(eval_v11_nq_row(bundle, sigs_bt2, ecfg, row_base_t2, {"Track": "T2_65_REF"}))

    # ── Prop Firm 0.5% Risk Reference on Top Winners ──
    prop_rows = []
    prop_cfgs = [
        ("BASE_T2_65_RR20", base_hyb_t2, sigs_bt2),
        ("BASE_ORB50_RR20", base_hyb_50, sigs_b50),
    ]
    # Add best SH1 and best EXT from ORB50 / T2_65
    best_orb50_ext = max([r for r in ext_rows if r["Track"] == "ORB50_EDGE" and r["BothPos_E"]], key=lambda r: float(r["ALL_ECN$"]), default=None)
    if best_orb50_ext:
        n_str = str(best_orb50_ext["Variant"])
        spec_match = next(((t, em, rv) for t, em, rv in ext_specs if n_str.endswith(t)), ("RR20_BASE", "FIXED", 2.0))
        c_e = V11Config(name=n_str, arch_mode="HYBRID", sl_tier="ORB_50", judas_sl_mode="ORB_50", min_orb_pct=0.0015, rr=spec_match[2], exit_mode=spec_match[1])
        prop_cfgs.append((n_str, c_e, sigs_b50))

    best_sh_ext = max([r for r in ext_rows if r["Track"].startswith("SH1") and r["BothPos_E"]], key=lambda r: float(r["ALL_ECN$"]), default=None)
    if best_sh_ext:
        n_str = str(best_sh_ext["Variant"])
        dep = "SH1A_35" if "SH1a" in n_str else "SH1B_50"
        spec_match = next(((t, em, rv) for t, em, rv in ext_specs if n_str.endswith(t)), ("RR20", "FIXED", 2.0))
        c_s = V11Config(name=n_str, arch_mode="HYBRID", entry_depth=dep, sl_tier="ORB_OUT_010", judas_sl_mode="ORB_OUT_010", min_orb_pct=0.0015, rr=spec_match[2], exit_mode=spec_match[1])
        prop_cfgs.append((n_str, c_s, generate_nq_v11_signals(bundle, c_s)))

    for p_lbl, p_cfg, p_sigs in prop_cfgs:
        pr = eval_v11_nq_row(bundle, p_sigs, p_cfg, None, {"Prop_05%": p_lbl}, risk_pct=0.005)
        prop_rows.append(pr)

    # ── Render Markdown Report ──
    df_mae = pd.DataFrame(mae_rows)
    df_sh = pd.DataFrame(sh_rows)
    df_ext = pd.DataFrame(ext_rows)
    df_prop = pd.DataFrame(prop_rows)

    md = [
        "<!-- Tarih / Saat: 2026-12-18 14:40 (+03:00) -->",
        "# `V11` NQ (`USTEC / NAS100`) Stop-Hunting Koruması & `ORB %50` `3R–4R` Uzatma Raporu",
        "",
        "> **Kapsam:** Yalnızca `USTEC M15` (`TZ_NY`) · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `$10,000` ayrı bakiye · `%1.0` risk (`%0.5` prop DD referanslı) · Aynı barda kesin **SL-önce** · Üçlü maliyet: `Raw ($0)`, `ECN ($7.00/lot + spread + 0.50 pt)`, `LowCost Futures ($1.50/lot + spread + 0.50 pt)`.",
        "",
        "## 1. Bölüm 1A — Stop-Hunting `MAE` Dağılımı & Kurtarılabilir Stop Oranı",
        df_to_md(df_mae),
        "",
        "## 2. Bölüm 1B — Stop-Hunt Korumalı Giriş / Stop Mimarileri (`SH1 / SH2 / SH3`) vs `V10` Bazı",
        df_to_md(df_sh),
        "",
        "## 3. Bölüm 2 — `ORB %50 SL` & `SH1` Derin Retest `3R–4R` Uzatma Matrisi (`Lock / Partial / Fixed`)",
        df_to_md(df_ext),
        "",
        "## 4. Prop Firm `%0.5` Risk DD Kıyaslaması (`2022–2026`)",
        df_to_md(df_prop),
        "",
    ]
    REPORT_PATH.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[V11 NQ] Saved report -> {REPORT_PATH}")
    print("\n=== MAE SUMMARY ===")
    print(df_mae.to_string(index=False))
    print("\n=== SH1-SH3 SUMMARY ===")
    print(df_sh[["Variant", "N", "ALL_Raw$", "TR_ECN$", "OOS_ECN$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "DblStopD", "BothPos_E", "Verdict"]].to_string(index=False))
    print("\n=== EXTENSIONS SUMMARY ===")
    print(df_ext[["Track", "Variant", "N", "Hit2R%", "Hit3R%", "Hit4R%", "TR_ECN$", "OOS_ECN$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "BothPos_E", "Verdict"]].to_string(index=False))


if __name__ == "__main__":
    main()
