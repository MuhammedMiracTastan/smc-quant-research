# Tarih / Saat: 2026-12-17 17:26 (+03:00)
"""
V10 USTEC (NQ100) Common Research Engine (M15 / M5)
- Zero lookahead (htf_close_time <= current_ltf_time; same-bar SL before TP)
- Exact Europe/Athens -> America/New_York DST conversion + legacy MT5 clock parity
- Triple cost reporting: Raw ($0), MT5 ECN ($7/lot), Low-Cost Prop/Futures ($1.50/lot)
- Supports Baseline V9.7, Defensive (D1-D3), Aggressive Judas Flip (A1-A4), Liquidity Context (L1)
"""

from __future__ import annotations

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
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402


@dataclass
class NQSignal:
    bar: int
    direction: int
    entry_req: float
    is_limit: bool
    sl_px: float
    ny_date: int
    tag: str = "ORB"              # ORB | JUDAS | SWP_ORB
    confirm_retest: bool = False  # D2a: wait for touch + close outside ORB with body in dir
    orb_hi: float = math.nan
    orb_lo: float = math.nan
    allow_after_invalid: bool = False
    allow_after_sl: bool = False
    opp_swept_ctx: bool = False   # L1b context tag
    front_wall_clear: bool = True


@dataclass
class NQConfig:
    name: str = "NQ_BASE"
    use_ny_time: bool = True
    orb_mins: int = 15
    trd_start_ny: int = 9 * 60 + 45   # 585 = 09:45 NY (600=10:00, 615=10:15)
    trd_end_ny: int = 12 * 60         # 720 = 12:00 NY
    entry_mode: str = "RETEST"        # RETEST | CLOSE | D2A_REJECT | D2B_2BAR_ACC
    sl_tier: str = "T2_75"            # T1_100 | T2_75 | T2_65 | ORB_50
    orb50_min_sl_pct: float = 0.0010  # 0.10% floor for ORB 50%
    use_m1a: bool = True
    use_htf: bool = True
    rr: float = 2.0
    lim_bars: int = 12
    eod_ny_hm: int = 16 * 60          # 960 = 16:00 NY (or 22:30 MT5 when use_ny_time=False)
    use_eod: bool = True

    # Phase 1: Defensive
    min_orb_atr: Optional[float] = None
    min_orb_pct: Optional[float] = None
    min_vol_ratio: Optional[float] = None

    # Phase 2: Aggressive & Hybrid
    arch_mode: str = "ORB"            # ORB | JUDAS_SOLO | SWEEP_FIRST_ORB | HYBRID
    judas_trigger: str = "A1B_ORB_EDGE"  # A1A_ORB50 | A1B_ORB_EDGE
    judas_win_end: int = 10 * 60 + 30    # 630 = 10:30 NY (or 660 = 11:00 NY)
    judas_entry: str = "RETEST"          # CLOSE | RETEST
    judas_use_htf: bool = True
    judas_sl_mode: str = "T2_75"         # T2_75 | T2_65 | SWEEP_WICK_015
    hybrid_max_trades: int = 1           # 1 = flip only if 1st INVALID/EXPIRED; 2 = allow flip after 1st SL too

    # Phase 3: Liquidity Context
    front_wall_r: Optional[float] = None
    req_opp_sweep: bool = False


def _close_qual(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, idx: int, d: int) -> float:
    rng = max(float(h[idx] - l[idx]), 1e-9)
    return float(c[idx] - l[idx]) / rng if d == 1 else float(h[idx] - c[idx]) / rng


def load_v10_nq_bundle(tf_name: str = "M15", slip_override: Optional[float] = None) -> dict:
    """Loads USTEC M15/M5 dataframe with causal HTF/D1 features, TZ_NY clock, and intraday liquidity pools."""
    specs = discover_assets(DEFAULT_DATA_DIR)
    base_spec = specs["USTEC"]
    if slip_override is not None:
        base_spec = replace(base_spec, slippage_price=slip_override)
    spec_ecn = replace(base_spec, comm_per_lot=7.0)
    spec_low = replace(base_spec, comm_per_lot=1.5)

    df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, base_spec, tf_name)
    assert df is not None, f"Failed loading USTEC {tf_name}"

    arrs = prep_sim_arrays(df)
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]

    dt_mt5 = pd.DatetimeIndex(df["time"])
    mt5_hm = (dt_mt5.hour.values * 60 + dt_mt5.minute.values).astype(np.int32)
    mt5_wd = dt_mt5.dayofweek.values.astype(np.int32)
    mt5_date = (dt_mt5.year.values * 10000 + dt_mt5.month.values * 100 + dt_mt5.day.values).astype(np.int32)

    dt_ny = dt_mt5.tz_localize("Europe/Athens", ambiguous=False, nonexistent="shift_forward").tz_convert("America/New_York")
    ny_hm = (dt_ny.hour.values * 60 + dt_ny.minute.values).astype(np.int32)
    ny_wd = dt_ny.dayofweek.values.astype(np.int32)
    ny_date = (dt_ny.year.values * 10000 + dt_ny.month.values * 100 + dt_ny.day.values).astype(np.int32)
    ny_year = dt_ny.year.values.astype(np.int32)

    atr = df["atr14"].values.astype(np.float64)
    atr_sma100 = pd.Series(atr).rolling(100, min_periods=20).mean().values
    vol_ratio = np.where(atr_sma100 > 1e-12, atr / atr_sma100, 1.0)

    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    # Precompute causal NY-session liquidity levels & prior-to-bar swept states
    ny_mid_open = np.full(n, np.nan, dtype=np.float64)
    lon_hi = np.full(n, np.nan, dtype=np.float64)
    lon_lo = np.full(n, np.nan, dtype=np.float64)
    pm_hi = np.full(n, np.nan, dtype=np.float64)
    pm_lo = np.full(n, np.nan, dtype=np.float64)

    pre_swp_lon_hi = np.zeros(n, dtype=bool)
    pre_swp_lon_lo = np.zeros(n, dtype=bool)
    pre_swp_pm_hi = np.zeros(n, dtype=bool)
    pre_swp_pm_lo = np.zeros(n, dtype=bool)
    pre_swp_mid_up = np.zeros(n, dtype=bool)
    pre_swp_mid_dn = np.zeros(n, dtype=bool)
    pre_swp_pdh = np.zeros(n, dtype=bool)
    pre_swp_pdl = np.zeros(n, dtype=bool)

    cur_d = -1
    cur_mid = math.nan
    acc_lh, acc_ll = math.nan, math.nan
    cur_lh, cur_ll = math.nan, math.nan
    acc_ph, acc_pl = math.nan, math.nan
    cur_ph, cur_pl = math.nan, math.nan
    swp_lh = swp_ll = swp_ph = swp_pl = swp_mu = swp_md = swp_pdh = swp_pdl = False

    for i in range(n):
        d_i = int(ny_date[i])
        hm_i = int(ny_hm[i])
        hi_i, lo_i, op_i = float(h[i]), float(l[i]), float(o[i])
        if d_i != cur_d:
            cur_d = d_i
            cur_mid = op_i
            acc_lh, acc_ll = math.nan, math.nan
            cur_lh, cur_ll = math.nan, math.nan
            acc_ph, acc_pl = math.nan, math.nan
            cur_ph, cur_pl = math.nan, math.nan
            swp_lh = swp_ll = swp_ph = swp_pl = swp_mu = swp_md = swp_pdh = swp_pdl = False

        if 120 <= hm_i < 300:  # London 02:00-05:00 NY
            acc_lh = hi_i if math.isnan(acc_lh) else max(acc_lh, hi_i)
            acc_ll = lo_i if math.isnan(acc_ll) else min(acc_ll, lo_i)
        elif hm_i >= 300 and not math.isnan(acc_lh):
            cur_lh, cur_ll = acc_lh, acc_ll

        if 480 <= hm_i < 570:  # Pre-Market 08:00-09:30 NY
            acc_ph = hi_i if math.isnan(acc_ph) else max(acc_ph, hi_i)
            acc_pl = lo_i if math.isnan(acc_pl) else min(acc_pl, lo_i)
        elif hm_i >= 570 and not math.isnan(acc_ph):
            cur_ph, cur_pl = acc_ph, acc_pl

        # Snapshot causal values strictly BEFORE bar i sweeps them
        ny_mid_open[i] = cur_mid
        lon_hi[i], lon_lo[i] = cur_lh, cur_ll
        pm_hi[i], pm_lo[i] = cur_ph, cur_pl
        pre_swp_lon_hi[i], pre_swp_lon_lo[i] = swp_lh, swp_ll
        pre_swp_pm_hi[i], pre_swp_pm_lo[i] = swp_ph, swp_pl
        pre_swp_mid_up[i], pre_swp_mid_dn[i] = swp_mu, swp_md
        pre_swp_pdh[i], pre_swp_pdl[i] = swp_pdh, swp_pdl

        # Update swept flags after bar i closes (available to bar i+1+)
        if not math.isnan(cur_lh) and hi_i > cur_lh:
            swp_lh = True
        if not math.isnan(cur_ll) and lo_i < cur_ll:
            swp_ll = True
        if not math.isnan(cur_ph) and hi_i > cur_ph:
            swp_ph = True
        if not math.isnan(cur_pl) and lo_i < cur_pl:
            swp_pl = True
        if hm_i >= 300 and not math.isnan(cur_mid):
            if hi_i > cur_mid:
                swp_mu = True
            if lo_i < cur_mid:
                swp_md = True
        if not math.isnan(pdh[i]) and hi_i > pdh[i]:
            swp_pdh = True
        if not math.isnan(pdl[i]) and lo_i < pdl[i]:
            swp_pdl = True

    tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
    bar_mins = 5 if tf_name == "M5" else (15 if tf_name == "M15" else 30)

    # Count DST mismatch days between 16:30 MT5 and 09:30 NY
    dst_shift_days = len(set(ny_date[(mt5_hm == 16 * 60 + 30) & (ny_hm != 9 * 60 + 30) & (ny_wd < 5)]))

    return {
        "tf_name": tf_name,
        "bar_mins": bar_mins,
        "df": df,
        "arrs": arrs,
        "spec_ecn": spec_ecn,
        "spec_low": spec_low,
        "mt5_hm": mt5_hm,
        "mt5_wd": mt5_wd,
        "mt5_date": mt5_date,
        "ny_hm": ny_hm,
        "ny_wd": ny_wd,
        "ny_date": ny_date,
        "ny_year": ny_year,
        "atr": atr,
        "vol_ratio": vol_ratio,
        "h4_c": df["h4_close"].values.astype(np.float64),
        "h4_e20": df["h4_e20"].values.astype(np.float64),
        "h4_e50": df["h4_e50"].values.astype(np.float64),
        "pdh": pdh,
        "pdl": pdl,
        "ny_mid_open": ny_mid_open,
        "lon_hi": lon_hi,
        "lon_lo": lon_lo,
        "pm_hi": pm_hi,
        "pm_lo": pm_lo,
        "pre_swp_lon_hi": pre_swp_lon_hi,
        "pre_swp_lon_lo": pre_swp_lon_lo,
        "pre_swp_pm_hi": pre_swp_pm_hi,
        "pre_swp_pm_lo": pre_swp_pm_lo,
        "pre_swp_mid_up": pre_swp_mid_up,
        "pre_swp_mid_dn": pre_swp_mid_dn,
        "pre_swp_pdh": pre_swp_pdh,
        "pre_swp_pdl": pre_swp_pdl,
        "tr_end": tr_end,
        "dst_shift_days": dst_shift_days,
    }


def _compute_sl_from_tier(
    direction: int,
    req: float,
    orb_hi: float,
    orb_lo: float,
    atr_val: float,
    sl_tier: str,
    orb50_min_sl_pct: float = 0.0010,
    sweep_wick_ext: float = math.nan,
) -> Optional[float]:
    """Computes SL price strictly matching V9.7 T1/T2/ORB50 or Judas Sweep Wick."""
    if req <= 0.0:
        return None
    if sl_tier == "SWEEP_WICK_015" and not math.isnan(sweep_wick_ext):
        raw_sl = (sweep_wick_ext - 0.15 * atr_val) if direction == 1 else (sweep_wick_ext + 0.15 * atr_val)
        rd = max(direction * (req - raw_sl), max(0.50 * atr_val, req * 0.0015))
        if (rd / req) > 0.015:
            return None
        return req - direction * rd

    raw_sl = orb_lo if direction == 1 else orb_hi
    t1_rd = max(abs(req - raw_sl), max(1.0 * atr_val, req * 0.0035))
    if (t1_rd / req) > 0.015:
        return None

    if sl_tier == "T1_100":
        rd = t1_rd
    elif sl_tier == "T2_75":
        rd = t1_rd * 0.75
    elif sl_tier == "T2_65":
        rd = t1_rd * 0.65
    elif sl_tier == "ORB_50":
        orb_mid = 0.5 * (orb_hi + orb_lo)
        raw50_d = (req - orb_mid) if direction == 1 else (orb_mid - req)
        min50_d = max(req * orb50_min_sl_pct, 0.05)
        rd = raw50_d if raw50_d > min50_d else max(t1_rd * 0.50, min50_d)
    else:
        raise ValueError(sl_tier)

    return req - direction * rd


def _front_wall_ok(bundle: dict, i: int, direction: int, req: float, sl_px: float, wall_r: float) -> bool:
    rd = abs(req - sl_px)
    if rd <= 1e-9:
        return False
    min_room = wall_r * rd
    if direction == 1:
        levels = [
            (bundle["pm_hi"][i], bool(bundle["pre_swp_pm_hi"][i])),
            (bundle["lon_hi"][i], bool(bundle["pre_swp_lon_hi"][i])),
            (bundle["pdh"][i], bool(bundle["pre_swp_pdh"][i])),
        ]
        for lvl, was_swp in levels:
            if not math.isnan(lvl) and not was_swp and lvl > req:
                if (lvl - req) < min_room:
                    return False
    else:
        levels = [
            (bundle["pm_lo"][i], bool(bundle["pre_swp_pm_lo"][i])),
            (bundle["lon_lo"][i], bool(bundle["pre_swp_lon_lo"][i])),
            (bundle["pdl"][i], bool(bundle["pre_swp_pdl"][i])),
        ]
        for lvl, was_swp in levels:
            if not math.isnan(lvl) and not was_swp and lvl < req:
                if (req - lvl) < min_room:
                    return False
    return True


def _opp_sweep_ctx(bundle: dict, i: int, direction: int) -> bool:
    if direction == 1:
        return bool(bundle["pre_swp_pm_lo"][i] or bundle["pre_swp_lon_lo"][i] or bundle["pre_swp_mid_dn"][i] or bundle["pre_swp_pdl"][i])
    return bool(bundle["pre_swp_pm_hi"][i] or bundle["pre_swp_lon_hi"][i] or bundle["pre_swp_mid_up"][i] or bundle["pre_swp_pdh"][i])


def generate_nq_signals(bundle: dict, cfg: NQConfig) -> List[NQSignal]:
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    atr = bundle["atr"]
    vol_ratio = bundle["vol_ratio"]
    h4_c, h4_e20, h4_e50 = bundle["h4_c"], bundle["h4_e20"], bundle["h4_e50"]

    if cfg.use_ny_time:
        hm_arr = bundle["ny_hm"]
        wd_arr = bundle["ny_wd"]
        day_arr = bundle["ny_date"]
        orb_s0 = 9 * 60 + 30
        orb_s1 = orb_s0 + cfg.orb_mins
        trd_s0 = cfg.trd_start_ny
        trd_s1 = cfg.trd_end_ny
    else:
        hm_arr = bundle["mt5_hm"]
        wd_arr = bundle["mt5_wd"]
        day_arr = bundle["mt5_date"]
        orb_s0 = 16 * 60 + 30
        orb_s1 = orb_s0 + cfg.orb_mins
        trd_s0 = orb_s1
        trd_s1 = 19 * 60  # legacy 12:00 NY = 19:00 MT5

    sigs: List[NQSignal] = []

    cur_day = -1
    orb_h, orb_l = math.nan, math.nan
    day_done = False

    # State for D2b (2-bar acceptance), A1 Judas Flip, and A2 Sweep-First
    acc_cnt = 0
    acc_dir = 0
    first_brk_dir = 0
    first_brk_ext = math.nan  # Judas wick extreme since orb_s1
    judas_flipped = False

    # A2: early failed poke/sweep during 09:30..10:30 NY
    poked_hi = False
    poked_lo = False
    poke_hi_ext = math.nan
    poke_lo_ext = math.nan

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
            poked_hi = False
            poked_lo = False
            poke_hi_ext = math.nan
            poke_lo_ext = math.nan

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
        orb_mid = 0.5 * (orb_h + orb_l)
        orb_pct = (orb_rng / orb_l) if orb_l > 0 else 0.0

        # Defensive Phase 1 range/vol filters
        if cfg.min_orb_atr is not None and (orb_rng / a) < cfg.min_orb_atr:
            continue
        if cfg.min_orb_pct is not None and orb_pct < cfg.min_orb_pct:
            continue
        if cfg.min_vol_ratio is not None and float(vol_ratio[i]) < cfg.min_vol_ratio:
            continue

        # Track early failed poke for A2 during trd_s0..10:30 NY
        if hm >= orb_s1 and hm < cfg.judas_win_end:
            if hi > orb_h and cl <= orb_h:
                poked_hi = True
                poke_hi_ext = hi if math.isnan(poke_hi_ext) else max(poke_hi_ext, hi)
            if lo < orb_l and cl >= orb_l:
                poked_lo = True
                poke_lo_ext = lo if math.isnan(poke_lo_ext) else min(poke_lo_ext, lo)
            if first_brk_dir != 0:
                if first_brk_dir == 1:
                    first_brk_ext = hi if math.isnan(first_brk_ext) else max(first_brk_ext, hi)
                else:
                    first_brk_ext = lo if math.isnan(first_brk_ext) else min(first_brk_ext, lo)

        if not (orb_s1 <= hm < trd_s1):
            continue

        # ── A) Judas Flip Detection (when arch_mode in ("JUDAS_SOLO", "HYBRID")) ──
        if cfg.arch_mode in ("JUDAS_SOLO", "HYBRID") and first_brk_dir != 0 and (not judas_flipped) and hm < cfg.judas_win_end:
            flip_dir = -first_brk_dir
            thresh = orb_mid if cfg.judas_trigger == "A1A_ORB50" else (orb_l if flip_dir == -1 else orb_h)
            cond_cross = (cl < thresh) if flip_dir == -1 else (cl > thresh)
            if cond_cross:
                htf_b = _bias_val(float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]))
                htf_ok_j = (not cfg.judas_use_htf) or (_relation(flip_dir, htf_b) != "COUNTER")
                q_ok_j = (not cfg.use_m1a) or (_close_qual(o, h, l, c, i, flip_dir) >= 0.60)
                if htf_ok_j and q_ok_j:
                    judas_flipped = True
                    if cfg.judas_entry == "CLOSE":
                        j_is_lim = False
                        j_req = cl
                    else:
                        j_is_lim = True
                        if flip_dir == 1:
                            has_fvg = float(l[i]) > float(h[i - 2])
                            j_req = min(float(l[i]), thresh) if has_fvg else thresh
                        else:
                            has_fvg = float(l[i - 2]) > float(h[i])
                            j_req = max(float(h[i]), thresh) if has_fvg else thresh

                    j_sl = _compute_sl_from_tier(
                        flip_dir, j_req, orb_h, orb_l, a, cfg.judas_sl_mode,
                        cfg.orb50_min_sl_pct, first_brk_ext,
                    )
                    if j_sl is not None:
                        wall_ok = (cfg.front_wall_r is None) or _front_wall_ok(bundle, i, flip_dir, j_req, j_sl, cfg.front_wall_r)
                        opp_swp = _opp_sweep_ctx(bundle, i, flip_dir)
                        if wall_ok and ((not cfg.req_opp_sweep) or opp_swp):
                            sigs.append(NQSignal(
                                bar=i, direction=flip_dir, entry_req=float(j_req), is_limit=j_is_lim,
                                sl_px=float(j_sl), ny_date=ny_d, tag="JUDAS",
                                allow_after_invalid=True, allow_after_sl=(cfg.hybrid_max_trades >= 2),
                                opp_swept_ctx=opp_swp, front_wall_clear=wall_ok,
                            ))
                            if cfg.arch_mode == "JUDAS_SOLO":
                                day_done = True
                            continue

        if day_done:
            continue

        # Must be inside active breakout start window (supports D1a=10:00, D1b=10:15)
        # Note: if hm < trd_s0, record first_brk_dir for Judas tracking if arch needs it, without firing ORB
        raw_dir = 1 if cl > orb_h else (-1 if cl < orb_l else 0)
        if hm < trd_s0:
            if raw_dir != 0 and first_brk_dir == 0:
                first_brk_dir = raw_dir
                first_brk_ext = hi if raw_dir == 1 else lo
            continue

        # ── B) Breakout Entry Evaluation ──
        if raw_dir == 0:
            acc_cnt = 0
            acc_dir = 0
            continue

        # Track first breakout direction for Judas
        if first_brk_dir == 0:
            first_brk_dir = raw_dir
            first_brk_ext = hi if raw_dir == 1 else lo

        if cfg.arch_mode == "JUDAS_SOLO":
            day_done = True
            continue

        if cfg.arch_mode == "SWEEP_FIRST_ORB":
            # A2: require prior opposite failed poke/sweep (or opposite early break)
            has_opp_poke = (poked_lo or first_brk_dir == -1) if raw_dir == 1 else (poked_hi or first_brk_dir == 1)
            if not has_opp_poke:
                continue

        # D2b: 2-Bar Acceptance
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

        if cfg.entry_mode == "CLOSE":
            is_limit = False
            confirm_ret = False
            req = cl
        elif cfg.entry_mode == "D2A_REJECT":
            is_limit = True
            confirm_ret = True
            if raw_dir == 1:
                has_fvg = float(l[i]) > float(h[i - 2])
                req = min(float(l[i]), orb_h) if has_fvg else orb_h
            else:
                has_fvg = float(l[i - 2]) > float(h[i])
                req = max(float(h[i]), orb_l) if has_fvg else orb_l
        else:  # RETEST or D2B_2BAR_ACC
            is_limit = True
            confirm_ret = False
            if raw_dir == 1:
                has_fvg = float(l[i]) > float(h[i - 2])
                req = min(float(l[i]), orb_h) if has_fvg else orb_h
            else:
                has_fvg = float(l[i - 2]) > float(h[i])
                req = max(float(h[i]), orb_l) if has_fvg else orb_l

        sl_px = _compute_sl_from_tier(raw_dir, req, orb_h, orb_l, a, cfg.sl_tier, cfg.orb50_min_sl_pct)
        day_done = True
        if sl_px is None:
            continue

        wall_ok = (cfg.front_wall_r is None) or _front_wall_ok(bundle, i, raw_dir, req, sl_px, cfg.front_wall_r)
        if not wall_ok:
            continue
        opp_swp = _opp_sweep_ctx(bundle, i, raw_dir)
        if cfg.req_opp_sweep and not opp_swp:
            continue

        sigs.append(NQSignal(
            bar=i, direction=raw_dir, entry_req=float(req), is_limit=is_limit,
            sl_px=float(sl_px), ny_date=ny_d,
            tag=("SWP_ORB" if cfg.arch_mode == "SWEEP_FIRST_ORB" else "ORB"),
            confirm_retest=confirm_ret, orb_hi=float(orb_h), orb_lo=float(orb_l),
            opp_swept_ctx=opp_swp, front_wall_clear=wall_ok,
        ))

    return sigs


def sim_v10_nq(
    bundle: dict,
    signals: List[NQSignal],
    spec: AssetSpec,
    cfg: NQConfig,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
) -> dict:
    """Zero-lookahead USTEC simulator supporting Limit Retest, Break Close, D2a Rejection Close, and Hybrid 1/2-trade days."""
    arrs = bundle["arrs"]
    o, h, l, c, spr, day_ids, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    hm_arr = bundle["ny_hm"] if cfg.use_ny_time else bundle["mt5_hm"]
    ny_dates = bundle["ny_date"]
    ny_years = bundle["ny_year"]
    bar_mins = bundle["bar_mins"]
    slip_px = spec.slippage_price

    use_eod = cfg.use_eod
    eod_hm = cfg.eod_ny_hm if cfg.use_ny_time else (22 * 60 + 30)

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    worst_day_dd = 0.0
    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_worst_dd = 0.0
    busy_until = -1

    # Hybrid per-ny_date state: {ny_date: {"fills": int, "sl_hits": int, "last_out": str}}
    day_state: Dict[int, Dict[str, object]] = {}

    raw_list: List[float] = []
    net_list: List[float] = []
    hold_hrs: List[float] = []
    trade_yrs: List[int] = []
    tag_counts: Dict[str, int] = {}

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        ds = day_state.get(sig.ny_date, {"fills": 0, "sl_hits": 0, "last_out": ""})
        fills_today = int(ds["fills"])
        last_out = str(ds["last_out"])

        if fills_today >= 1:
            if sig.tag != "JUDAS":
                continue
            if fills_today >= cfg.hybrid_max_trades:
                continue
            if last_out == "SL" and not sig.allow_after_sl:
                continue
            if last_out not in ("SL",) and fills_today > 0:
                # Already filled a non-SL trade today (TP or EOD) -> don't re-enter
                continue

        d = sig.direction
        sl_px = sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        if not sig.is_limit:
            fill_bar = sig.bar + 1
            spr_f = spr[fill_bar] * spec.point
            raw_entry = float(o[fill_bar])
            actual_entry = (raw_entry + spr_f + slip_px) if d == 1 else (raw_entry - slip_px)
        elif sig.confirm_retest:
            # D2a: touch entry_req AND close outside ORB with body in direction -> fill at open[j+1]
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar - 1, sig.bar + cfg.lim_bars) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                touched = (d == 1 and l[j] + spr_j <= sig.entry_req) or (d == -1 and h[j] >= sig.entry_req)
                rejected = (
                    (d == 1 and c[j] > sig.orb_hi and c[j] > o[j])
                    or (d == -1 and c[j] < sig.orb_lo and c[j] < o[j])
                )
                if touched and rejected and j + 1 <= end_bar:
                    fill_bar = j + 1
                    spr_f = spr[fill_bar] * spec.point
                    raw_entry = float(o[fill_bar])
                    actual_entry = (raw_entry + spr_f + slip_px) if d == 1 else (raw_entry - slip_px)
                    break
        else:
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + cfg.lim_bars) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                spr_j = spr[j] * spec.point
                if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spr_j >= sl_px):
                    break
                if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spr_j <= tp_ref):
                    break
                if d == 1 and (l[j] + spr_j <= sig.entry_req <= h[j] + spr_j or o[j] + spr_j <= sig.entry_req):
                    raw_entry = min(float(o[j]), sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    actual_entry = raw_entry + slip_px * 0.5
                    fill_bar = j
                    break
                if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    raw_entry = max(float(o[j]), sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    actual_entry = raw_entry - slip_px * 0.5
                    fill_bar = j
                    break

        if fill_bar < 0:
            continue
        if use_eod and hm_arr[fill_bar] >= eod_hm:
            continue

        rd = abs(actual_entry - sl_px)
        raw_rd = abs(raw_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        fill_day = day_ids[fill_bar] if not cfg.use_ny_time else ny_dates[fill_bar]
        if cur_day != fill_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        lots = round(lots, 6)
        if lots < spec.vol_min:
            continue

        tp_px = actual_entry + d * cfg.rr * rd
        raw_tp = raw_entry + d * cfg.rr * raw_rd
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        outcome = "EOD"

        for k in range(fill_bar + 1, min(end_bar, fill_bar + 192) + 1):
            dk = day_ids[k] if not cfg.use_ny_time else ny_dates[k]
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    outcome = "EOD"
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (c[k - 1] - actual_entry) * lots * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = float(l[k]), float(h[k])
            ask_lo, ask_hi = float(l[k]) + spr_k, float(h[k]) + spr_k

            worst_px = max(bid_lo - slip_px, sl_px - slip_px) if d == 1 else min(ask_hi + slip_px, sl_px + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            # Conservative intrabar ordering: SL strictly first
            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(float(o[k]), sl_px) - slip_px) if d == 1 else (max(float(o[k]) + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                outcome = "SL"
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                outcome = "TP"
                break

            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spr_k + slip_px)
                raw_pnl = d * (float(c[k]) - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                outcome = "EOD"
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = min(end_bar, fill_bar + 192)
            spr_end = spr[exit_bar] * spec.point
            ex_px = (float(c[exit_bar]) - slip_px) if d == 1 else (float(c[exit_bar]) + spr_end + slip_px)
            raw_pnl = d * (float(c[exit_bar]) - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
            outcome = "CAP"

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        max_tot_dd = max(max_tot_dd, (peak_eq - bal) / peak_eq * 100.0)
        day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - bal) / day_start_eq * 100.0))

        raw_list.append(raw_pnl)
        net_list.append(net_pnl)
        hold_hrs.append((exit_bar - fill_bar) * bar_mins / 60.0)
        trade_yrs.append(int(ny_years[fill_bar]))
        tag_counts[sig.tag] = tag_counts.get(sig.tag, 0) + 1

        busy_until = exit_bar
        ds_new = dict(ds)
        ds_new["fills"] = fills_today + 1
        ds_new["sl_hits"] = int(ds["sl_hits"]) + (1 if outcome == "SL" else 0)
        ds_new["last_out"] = outcome
        day_state[sig.ny_date] = ds_new

    if cur_day is not None:
        worst_day_dd = max(worst_day_dd, day_worst_dd)

    double_stop_days = sum(1 for v in day_state.values() if int(v["sl_hits"]) >= 2)

    if not net_list:
        return {
            "N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0,
            "MaxDD%": 0.0, "WDay%": 0.0, "AvgHoldH": 0.0,
            "DoubleStopDays": 0, "yr_net": {}, "tag_counts": {},
        }

    arr_n = np.array(net_list, dtype=np.float64)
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
        "WDay%": float(worst_day_dd),
        "AvgHoldH": float(np.mean(hold_hrs)),
        "DoubleStopDays": double_stop_days,
        "yr_net": yr_net,
        "tag_counts": tag_counts,
    }


def eval_v10_nq_row(
    bundle: dict,
    signals: List[NQSignal],
    cfg: NQConfig,
    base_row: Optional[dict] = None,
    extra: Optional[dict] = None,
    risk_pct: float = 0.01,
) -> dict:
    tr_end = bundle["tr_end"]
    max_idx = bundle["arrs"]["n"] - 1
    se = bundle["spec_ecn"]
    sl = bundle["spec_low"]

    tr_e = sim_v10_nq(bundle, signals, se, cfg, 0, tr_end, risk_pct=risk_pct)
    oo_e = sim_v10_nq(bundle, signals, se, cfg, tr_end + 1, max_idx, risk_pct=risk_pct)
    tr_l = sim_v10_nq(bundle, signals, sl, cfg, 0, tr_end, risk_pct=risk_pct)
    oo_l = sim_v10_nq(bundle, signals, sl, cfg, tr_end + 1, max_idx, risk_pct=risk_pct)

    all_raw = tr_e["Raw$"] + oo_e["Raw$"]
    all_ecn = tr_e["Net$"] + oo_e["Net$"]
    all_low = tr_l["Net$"] + oo_l["Net$"]
    max_dd_ecn = max(tr_e["MaxDD%"], oo_e["MaxDD%"])
    max_dd_low = max(tr_l["MaxDD%"], oo_l["MaxDD%"])
    tot_n = tr_e["N"] + oo_e["N"]
    avg_hold = ((tr_e["AvgHoldH"] * tr_e["N"]) + (oo_e["AvgHoldH"] * oo_e["N"])) / tot_n if tot_n else 0.0

    # 2022..2026 yearly breakdown (per year within TRAIN/OOS split simulation)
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
        "SigCnt": len(signals),
        "N": tot_n,
        "TR_N": tr_e["N"],
        "TR_Win%": round(tr_e["Win%"], 2),
        "TR_Raw$": round(tr_e["Raw$"], 1),
        "TR_ECN$": round(tr_e["Net$"], 1),
        "TR_Low$": round(tr_l["Net$"], 1),
        "TR_PF_E": round(tr_e["PF"], 2),
        "TR_PF_L": round(tr_l["PF"], 2),
        "TR_DD_E%": round(tr_e["MaxDD%"], 2),
        "TR_DD_L%": round(tr_l["MaxDD%"], 2),
        "OOS_N": oo_e["N"],
        "OOS_Win%": round(oo_e["Win%"], 2),
        "OOS_Raw$": round(oo_e["Raw$"], 1),
        "OOS_ECN$": round(oo_e["Net$"], 1),
        "OOS_Low$": round(oo_l["Net$"], 1),
        "OOS_PF_E": round(oo_e["PF"], 2),
        "OOS_PF_L": round(oo_l["PF"], 2),
        "OOS_DD_E%": round(oo_e["MaxDD%"], 2),
        "OOS_DD_L%": round(oo_l["MaxDD%"], 2),
        "ALL_Raw$": round(all_raw, 1),
        "ALL_ECN$": round(all_ecn, 1),
        "ALL_Low$": round(all_low, 1),
        "MaxDD_E%": round(max_dd_ecn, 2),
        "MaxDD_L%": round(max_dd_low, 2),
        "AvgHoldH": round(avg_hold, 2),
        "DblStopD": tr_e["DoubleStopDays"] + oo_e["DoubleStopDays"],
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
            "dTR_ECN$": round(d_tr_e, 1),
            "dOOS_ECN$": round(d_oo_e, 1),
            "dALL_ECN$": round(d_all_e, 1),
            "dALL_Low$": round(d_all_l, 1),
            "dDD_E%": round(d_dd_e, 2),
            "dDD_L%": round(d_dd_l, 2),
        })
        adopt_e = both_ecn and d_tr_e > 0 and d_oo_e > 0 and d_dd_e <= 1.0
        adopt_l = both_low and d_tr_l > 0 and d_oo_l > 0 and d_dd_l <= 1.0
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
            "dTR_ECN$": 0.0,
            "dOOS_ECN$": 0.0,
            "dALL_ECN$": 0.0,
            "dALL_Low$": 0.0,
            "dDD_E%": 0.0,
            "dDD_L%": 0.0,
            "Verdict": "BASE",
        })
    return row
