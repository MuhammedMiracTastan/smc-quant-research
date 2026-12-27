# Tarih / Saat: 2026-12-17 16:46 (+03:00)
"""
V10 XAUUSD Common Research Engine (M15 / M5)
- Zero lookahead, $10,000 separate TRAIN (<=2023-12-31) & BLIND OOS (>=2024-01-01)
- Historical spread + slippage + $7/lot ECN reported alongside Raw $0
- Exact V9.9 baseline parity (T1..T3 + T5 %65 SL, LB=24, 6B SL, Struct POOL TP, LOCK_15R_2CLS)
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

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, TRAIN_END, compute_wilder_atr, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE, SessionProfile  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v84_xau_tier_tf_matrix import load_xau_all_tfs  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from v91_xau_t5_climax_sweep_research import detect_climax_events  # noqa: E402


# MT5 Server Time = NY + 7h:
#   Asia 18:00-02:00 NY = 01:00-09:00 MT5 = (60, 540)
#   London 02:00-05:00 NY = 09:00-12:00 MT5 = (540, 720)
#   Pre-NY limit cancel 05:30 NY = 12:30 MT5 (750), 08:15 NY = 15:15 MT5 (915)
#   COMEX/NY 08:15-11:30 NY = 15:15-18:30 MT5 = (915, 1110)
#   NY PM 13:30-16:00 NY = 20:30-23:00 MT5 = (1230, 1380)
#   Std MT5_PROFILE: lon_range=(60,420), lon_win=(420,690), ny_win=(930,1200)
XAU_ASIA_SPEC = (60, 540)
XAU_LON_SPEC = (540, 720)
XAU_COMEX_WIN = (915, 1110)
XAU_NYPM_WIN = (1230, 1380)


@dataclass
class V10Signal:
    bar: int
    direction: int
    entry_req: float
    is_limit: bool
    sl_px: float
    tier: int  # 1,2,3,4,5 (T5 PDH/L rev), 6 (Session Scalp)
    custom_tp_px: Optional[float] = None
    custom_tp_rr: Optional[float] = None
    sess_tag: int = 0  # 1=Asia/Lon, 2=NY, 3=NYPM


@dataclass
class V10Config:
    name: str = "V99_BASE"
    # Baseline V9.9 setup
    tiers: Tuple[int, ...] = (1, 2, 3)
    use_t5: bool = True
    t5_sl_mult: float = 0.65
    t5_only: bool = False
    use_m1a: bool = True
    use_g1: bool = True
    sl_bars: int = 6
    tp_mode: str = "POOL"          # POOL | 2R | FIXED
    fixed_rr: float = 2.0
    lock_mode: str = "LOCK_2CLS"   # LOCK_2CLS | NO_BE | LOCK_ON_2R
    lim_bars: int = 24
    eod_hm: int = 22 * 60 + 30     # 1350 MT5 = 15:30 NY
    use_eod: bool = True

    # Phase 1: Chop & T3
    h4_flat_atr_k: Optional[float] = None
    h4_slope_flat: bool = False
    ker_len: int = 10
    ker_min: Optional[float] = None
    ker_apply_to: Tuple[int, ...] = (3,)
    dead_vol_min: Optional[float] = None
    dead_vol_apply_to: Tuple[int, ...] = (3,)
    t3_mode: str = "STD"           # STD | OFF | OFF_IN_CHOP | LON_NY_STRONG_SWP

    # Phase 2: T1 Vol & Fresh OB
    rvol_min: Optional[float] = None
    rvol_check_mode: str = "MSS_OR_FVG"  # MSS_OR_FVG | MSS_ONLY | FVG_ONLY
    rvol_action: str = "BLOCK"           # BLOCK | DOWNGRADE_T1_TO_T2
    rvol_apply_to: Tuple[int, ...] = (1,)
    ds_disp_atr: float = 0.50
    ob_first_touch: bool = False
    ob_tap_win: int = 24

    # Phase 3: Sessions, ADR & 2-Bar Reclaim
    sess_mode: str = "STD"         # STD | XAU_SPEC | COMEX_KEEP_LON | XAU_PLUS_NYPM | STD_PLUS_NYPM
    nypm_pool_only: bool = False   # if True: track NY PM pool/use NY PM trigger for T5/T1-3
    asia_adr_cap: Optional[float] = None
    daily_adr_cap: Optional[float] = None
    cancel_pre_sess: bool = False
    two_bar_reclaim: bool = False

    # Phase 4: Duration, Churn & Shock
    stag_bars: Optional[int] = None
    stag_min_mfe_r: float = 0.50
    max_hold_bars: Optional[int] = None
    max_trades_per_sess: Optional[int] = None
    sl_cooldown_bars: int = 0
    shock_atr_mult: Optional[float] = None
    shock_block_bars: int = 0


def compute_ker(close: np.ndarray, period: int) -> np.ndarray:
    """Causal Kaufman Efficiency Ratio over `period` bars."""
    n = len(close)
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= period:
        return out
    diffs = np.abs(np.diff(close, prepend=close[0]))
    csum = np.cumsum(diffs)
    for i in range(period, n):
        net = abs(close[i] - close[i - period])
        den = csum[i] - csum[i - period]
        out[i] = (net / den) if den > 1e-12 else 0.0
    return out


def load_v10_xau_bundle(tf_name: str = "M15") -> Tuple[AssetSpec, dict]:
    """Loads XAUUSD dataframe for tf_name with causal H4, D1, ADR14, tick_volume, KER, and vol_ratio."""
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, spec)
    df = tf_frames[tf_name].copy()

    # 1. Merge exact causal tick_volume summed from XAUUSD_M5.csv
    m5_vol = pd.read_csv(DEFAULT_DATA_DIR / "XAUUSD_M5.csv", usecols=["time", "tick_volume"])
    freq_map = {"M5": "5min", "M15": "15min", "M30": "30min", "H1": "60min"}
    m5_vol["tf_time"] = pd.to_datetime(m5_vol["time"]).dt.floor(freq_map[tf_name])
    vol_agg = m5_vol.groupby("tf_time", as_index=False)["tick_volume"].sum()
    df = df.merge(vol_agg, left_on="time", right_on="tf_time", how="left").drop(columns=["tf_time"])
    df["tick_volume"] = df["tick_volume"].fillna(0.0).astype(np.float64)

    # 2. Causal H4 ATR14 and H4 EMA20 3-bar slope (ta.ema(close,20)[1] - ta.ema(close,20)[4])
    h4 = pd.read_csv(DEFAULT_DATA_DIR / "XAUUSD_H4.csv")
    h4["h4_close_time"] = pd.to_datetime(h4["time"]) + pd.Timedelta(hours=4)
    h4["h4_atr14"] = compute_wilder_atr(h4["high"], h4["low"], h4["close"], 14)
    h4_ema20 = h4["close"].ewm(span=20, adjust=False).mean()
    h4["h4_e20_slope"] = h4_ema20 - h4_ema20.shift(3)
    df = df.merge(h4[["h4_close_time", "h4_atr14", "h4_e20_slope"]], on="h4_close_time", how="left")

    # 3. Causal D1 ADR(14) = SMA(high - low, 14) of completed prior days (mapped via d1_close_time)
    d1 = pd.read_csv(DEFAULT_DATA_DIR / "XAUUSD_D1.csv")
    d1["d1_close_time"] = pd.to_datetime(d1["time"]) + pd.Timedelta(days=1)
    d1["d1_rng"] = d1["high"] - d1["low"]
    d1["d1_adr14"] = d1["d1_rng"].rolling(14, min_periods=14).mean()
    d1["d1_inside_prev"] = (d1["high"] < d1["high"].shift(1)) & (d1["low"] > d1["low"].shift(1))
    df = df.merge(d1[["d1_close_time", "d1_adr14", "d1_inside_prev"]], on="d1_close_time", how="left")

    df["h4_atr14"] = df["h4_atr14"].ffill().fillna(0.0)
    df["h4_e20_slope"] = df["h4_e20_slope"].ffill().fillna(0.0)
    df["d1_adr14"] = df["d1_adr14"].ffill().fillna(0.0)
    df["d1_inside_prev"] = df["d1_inside_prev"].ffill().fillna(False)

    arrs = prep_sim_arrays(df)
    dt_idx = pd.DatetimeIndex(df["time"])
    hm = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    wd = dt_idx.weekday.values.astype(np.int32)
    years = dt_idx.year.values.astype(np.int32)

    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]
    n = arrs["n"]
    atr = df["atr14"].values.astype(np.float64)
    atr_sma100 = pd.Series(atr).rolling(100, min_periods=20).mean().values
    vol_ratio = np.where(atr_sma100 > 1e-12, atr / atr_sma100, 1.0)

    vol = df["tick_volume"].values.astype(np.float64)
    vol_sma20 = pd.Series(vol).rolling(20, min_periods=5).mean().values
    rvol20 = np.where(vol_sma20 > 1e-12, vol / vol_sma20, 1.0)

    ker10 = compute_ker(c, 10)
    ker12 = compute_ker(c, 12)

    # Precompute 48-bar causal wick & body extrema for Struct POOL TP
    w_hi48 = pd.Series(h).rolling(48, min_periods=1).max().values
    w_lo48 = pd.Series(l).rolling(48, min_periods=1).min().values
    body_top = np.maximum(o, c)
    body_bot = np.minimum(o, c)
    b_hi48 = pd.Series(body_top).rolling(48, min_periods=1).max().values
    b_lo48 = pd.Series(body_bot).rolling(48, min_periods=1).min().values

    # Precompute causal Climax events for G1 Guard
    _, rec_bull_clx, rec_bear_clx = detect_climax_events(
        df, MT5_PROFILE, "ALL", 1.8, 0.40, "CLS", "ALL"
    )

    bar_mins = 5 if tf_name == "M5" else (15 if tf_name == "M15" else (30 if tf_name == "M30" else 60))
    tr_end = int(np.searchsorted(df["time"].values, np.datetime64(TRAIN_END), side="right") - 1)

    bundle = {
        "tf_name": tf_name,
        "bar_mins": bar_mins,
        "df": df,
        "arrs": arrs,
        "hm": hm,
        "wd": wd,
        "years": years,
        "atr": atr,
        "vol_ratio": vol_ratio,
        "rvol20": rvol20,
        "ker10": ker10,
        "ker12": ker12,
        "h4_c": df["h4_close"].values.astype(np.float64),
        "h4_e20": df["h4_e20"].values.astype(np.float64),
        "h4_e50": df["h4_e50"].values.astype(np.float64),
        "h4_atr14": df["h4_atr14"].values.astype(np.float64),
        "h4_e20_slope": df["h4_e20_slope"].values.astype(np.float64),
        "pdh": df["pdh"].values.astype(np.float64),
        "pdl": df["pdl"].values.astype(np.float64),
        "d1_adr14": df["d1_adr14"].values.astype(np.float64),
        "d1_inside_prev": df["d1_inside_prev"].values.astype(bool),
        "w_hi48": w_hi48,
        "w_lo48": w_lo48,
        "b_hi48": b_hi48,
        "b_lo48": b_lo48,
        "rec_bull_clx": rec_bull_clx,
        "rec_bear_clx": rec_bear_clx,
        "tr_end": tr_end,
    }
    return spec, bundle


def _session_bounds(sess_mode: str) -> Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int], Optional[Tuple[int, int]]]:
    """Returns (asia_range, lon_range_for_pool, lon_win_active, ny_win_active, nypm_win_active)."""
    if sess_mode == "STD":
        return MT5_PROFILE.asia_range, MT5_PROFILE.lon_win, MT5_PROFILE.ny_win, None
    elif sess_mode == "STD_PLUS_NYPM":
        return MT5_PROFILE.asia_range, MT5_PROFILE.lon_win, MT5_PROFILE.ny_win, XAU_NYPM_WIN
    elif sess_mode == "COMEX_KEEP_LON":
        return MT5_PROFILE.asia_range, MT5_PROFILE.lon_win, XAU_COMEX_WIN, None
    elif sess_mode == "XAU_SPEC":
        return XAU_ASIA_SPEC, XAU_LON_SPEC, XAU_COMEX_WIN, None
    elif sess_mode == "XAU_PLUS_NYPM":
        return XAU_ASIA_SPEC, XAU_LON_SPEC, XAU_COMEX_WIN, XAU_NYPM_WIN
    raise ValueError(sess_mode)


def _compute_4h_rel(
    direction: int,
    h4_c: float,
    h4_e20: float,
    h4_e50: float,
    h4_atr: float,
    h4_slope: float,
    h4_flat_atr_k: Optional[float],
    h4_slope_flat: bool,
) -> str:
    b_raw = _bias_val(h4_c, h4_e20, h4_e50)
    if b_raw == 0:
        return "FLAT"
    if h4_flat_atr_k is not None and h4_atr > 1e-12:
        if abs(h4_e20 - h4_e50) < h4_flat_atr_k * h4_atr:
            return "FLAT"
    if h4_slope_flat:
        # Must agree with direction of EMA bias
        if (b_raw == 1 and h4_slope <= 0.0) or (b_raw == -1 and h4_slope >= 0.0):
            return "FLAT"
    return _relation(direction, b_raw)


def generate_v10_signals(bundle: dict, cfg: V10Config) -> List[V10Signal]:
    """Unified zero-lookahead signal generator matching V9.9 baseline and supporting Phases 1-4."""
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    vol_ratio = bundle["vol_ratio"]
    rvol20 = bundle["rvol20"]
    ker_arr = bundle["ker10"] if cfg.ker_len == 10 else bundle["ker12"]
    h4_c = bundle["h4_c"]
    h4_e20 = bundle["h4_e20"]
    h4_e50 = bundle["h4_e50"]
    h4_atr14 = bundle["h4_atr14"]
    h4_e20_slope = bundle["h4_e20_slope"]
    pdh = bundle["pdh"]
    pdl = bundle["pdl"]
    d1_adr14 = bundle["d1_adr14"]
    rec_bull_clx = bundle["rec_bull_clx"]
    rec_bear_clx = bundle["rec_bear_clx"]

    valid_bars = 12
    mss_len = 6
    ds_bos_len = 6
    sl_bars = cfg.sl_bars
    max_sl_pct = 0.015
    fvg_wait_bars = 2

    mss_hi = pd.Series(h).shift(1).rolling(mss_len).max().values
    mss_lo = pd.Series(l).shift(1).rolling(mss_len).min().values
    ds_hi = pd.Series(h).shift(1).rolling(ds_bos_len).max().values
    ds_lo = pd.Series(l).shift(1).rolling(ds_bos_len).min().values
    swp_lo_win = pd.Series(l).rolling(mss_len).min().values
    swp_hi_win = pd.Series(h).rolling(mss_len).max().values
    tight_lo_win = pd.Series(l).rolling(sl_bars).min().values
    tight_hi_win = pd.Series(h).rolling(sl_bars).max().values

    asia_r, lon_w, ny_w, nypm_w = _session_bounds(cfg.sess_mode)
    a_s0, a_s1 = asia_r
    # Lon range tracked for pool levels matches MT5_PROFILE.lon_range unless XAU_SPEC
    l_s0, l_s1 = XAU_LON_SPEC if cfg.sess_mode in ("XAU_SPEC", "XAU_PLUS_NYPM") else MT5_PROFILE.lon_range

    # ── Part A: Primary T1..T4 Events ──
    primary_sigs: List[V10Signal] = []
    if not cfg.t5_only:
        cur_date = None
        day_hi, day_lo = math.nan, math.nan
        acc_ah, acc_al = math.nan, math.nan
        asia_h, asia_l = math.nan, math.nan
        acc_lh, acc_ll = math.nan, math.nan
        lon_h, lon_l = math.nan, math.nan

        bull_swp_bar = -999
        bull_swp_low = math.nan
        bull_shift_bar = -999
        bull_fvg_bar = -999
        bull_fvg_top = math.nan
        is_bull_pdhl = False
        bull_strong_swp = False

        bear_swp_bar = -999
        bear_swp_high = math.nan
        bear_shift_bar = -999
        bear_fvg_bar = -999
        bear_fvg_bot = math.nan
        is_bear_pdhl = False
        bear_strong_swp = False

        # [dir, top, bot, visit_count, prev_in_zone]
        ds_zones: List[List[object]] = []
        ds_bull_tap_bar = -999
        ds_bear_tap_bar = -999
        ds_bull_tap_cnt = 0
        ds_bear_tap_cnt = 0

        seen_keys = set()

        for i in range(max(20, valid_bars + 2), n - 2):
            d_id = day_ids[i]
            hm_i = int(hm[i])
            hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

            if d_id != cur_date:
                cur_date = d_id
                day_hi, day_lo = hi, lo
                acc_ah, acc_al = math.nan, math.nan
                asia_h, asia_l = math.nan, math.nan
                acc_lh, acc_ll = math.nan, math.nan
                lon_h, lon_l = math.nan, math.nan
            else:
                if hi > day_hi:
                    day_hi = hi
                if lo < day_lo:
                    day_lo = lo

            if hm_i >= a_s1 and not math.isnan(acc_ah):
                asia_h, asia_l = acc_ah, acc_al
            if hm_i >= l_s1 and not math.isnan(acc_lh):
                lon_h, lon_l = acc_lh, acc_ll

            if a_s0 <= hm_i < a_s1:
                acc_ah = hi if math.isnan(acc_ah) else max(acc_ah, hi)
                acc_al = lo if math.isnan(acc_al) else min(acc_al, lo)
            elif l_s0 <= hm_i < l_s1:
                acc_lh = hi if math.isnan(acc_lh) else max(acc_lh, hi)
                acc_ll = lo if math.isnan(acc_ll) else min(acc_ll, lo)

            a = float(atr[i])
            if a <= 0.0 or math.isnan(a):
                continue

            # Demand / Supply OB tracking
            if i >= ds_bos_len + 3:
                if cl > float(ds_hi[i]) and (cl - op) >= a * cfg.ds_disp_atr:
                    if float(c[i - 1]) < float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                        ds_zones.append([1, float(h[i - 1]), float(l[i - 1]), 0, False])
                    elif float(c[i - 2]) < float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                        ds_zones.append([1, float(h[i - 2]), float(l[i - 2]), 0, False])
                    if sum(1 for z in ds_zones if z[0] == 1) > 4:
                        for idx_z, z in enumerate(ds_zones):
                            if z[0] == 1:
                                ds_zones.pop(idx_z)
                                break
                if cl < float(ds_lo[i]) and (op - cl) >= a * cfg.ds_disp_atr:
                    if float(c[i - 1]) > float(o[i - 1]) and float(h[i - 1]) > float(l[i - 1]):
                        ds_zones.append([-1, float(h[i - 1]), float(l[i - 1]), 0, False])
                    elif float(c[i - 2]) > float(o[i - 2]) and float(h[i - 2]) > float(l[i - 2]):
                        ds_zones.append([-1, float(h[i - 2]), float(l[i - 2]), 0, False])
                    if sum(1 for z in ds_zones if z[0] == -1) > 4:
                        for idx_z, z in enumerate(ds_zones):
                            if z[0] == -1:
                                ds_zones.pop(idx_z)
                                break

            kept = []
            for z in ds_zones:
                zd, zt, zb, ztap, prev_in = int(z[0]), float(z[1]), float(z[2]), int(z[3]), bool(z[4])
                if (zd == 1 and cl < zb) or (zd == -1 and cl > zt):
                    continue
                in_z = (lo <= zt and hi >= zb)
                if in_z:
                    if not prev_in:
                        ztap += 1
                    if zd == 1:
                        ds_bull_tap_bar = i
                        ds_bull_tap_cnt = ztap
                    else:
                        ds_bear_tap_bar = i
                        ds_bear_tap_cnt = ztap
                kept.append([zd, zt, zb, ztap, in_z])
            ds_zones = kept

            if wd[i] >= 5:
                continue

            pdh_i = float(pdh[i])
            pdl_i = float(pdl[i])

            # 1-bar OR 2-bar Reclaim Sweep Detection
            bull_swp_hit_1b = False
            if cl > op and (cl - op) >= a * 0.25:
                pdl_hit = (not math.isnan(pdl_i)) and (lo < pdl_i) and (cl > pdl_i)
                asia_hit = (not math.isnan(asia_l)) and (lo < asia_l) and (cl > asia_l)
                lon_hit = (not math.isnan(lon_l)) and (lo < lon_l) and (cl > lon_l)
                if pdl_hit or asia_hit or lon_hit:
                    bull_swp_hit_1b = True
                    bull_swp_bar = i
                    bull_swp_low = lo
                    bull_shift_bar = -999
                    bull_fvg_bar = -999
                    bull_fvg_top = math.nan
                    is_bull_pdhl = pdl_hit
                    bull_strong_swp = bool((_close_qual(o, h, l, c, i, 1) >= 0.60) and ((cl - op) >= 0.45 * a))
            if cfg.two_bar_reclaim and (not bull_swp_hit_1b) and i >= 1 and cl > op and (cl - op) >= a * 0.30:
                l1, c1 = float(l[i - 1]), float(c[i - 1])
                pdl_2b = (not math.isnan(pdl_i)) and (l1 < pdl_i) and (c1 <= pdl_i) and (cl > pdl_i)
                asia_2b = (not math.isnan(asia_l)) and (l1 < asia_l) and (c1 <= asia_l) and (cl > asia_l)
                lon_2b = (not math.isnan(lon_l)) and (l1 < lon_l) and (c1 <= lon_l) and (cl > lon_l)
                if pdl_2b or asia_2b or lon_2b:
                    bull_swp_bar = i
                    bull_swp_low = min(lo, l1)
                    bull_shift_bar = -999
                    bull_fvg_bar = -999
                    bull_fvg_top = math.nan
                    is_bull_pdhl = pdl_2b
                    bull_strong_swp = bool((_close_qual(o, h, l, c, i, 1) >= 0.60) and ((cl - op) >= 0.45 * a))

            bear_swp_hit_1b = False
            if cl < op and (op - cl) >= a * 0.25:
                pdh_hit = (not math.isnan(pdh_i)) and (hi > pdh_i) and (cl < pdh_i)
                asia_hit_s = (not math.isnan(asia_h)) and (hi > asia_h) and (cl < asia_h)
                lon_hit_s = (not math.isnan(lon_h)) and (hi > lon_h) and (cl < lon_h)
                if pdh_hit or asia_hit_s or lon_hit_s:
                    bear_swp_hit_1b = True
                    bear_swp_bar = i
                    bear_swp_high = hi
                    bear_shift_bar = -999
                    bear_fvg_bar = -999
                    bear_fvg_bot = math.nan
                    is_bear_pdhl = pdh_hit
                    bear_strong_swp = bool((_close_qual(o, h, l, c, i, -1) >= 0.60) and ((op - cl) >= 0.45 * a))
            if cfg.two_bar_reclaim and (not bear_swp_hit_1b) and i >= 1 and cl < op and (op - cl) >= a * 0.30:
                h1, c1 = float(h[i - 1]), float(c[i - 1])
                pdh_2b = (not math.isnan(pdh_i)) and (h1 > pdh_i) and (c1 >= pdh_i) and (cl < pdh_i)
                asia_2b_s = (not math.isnan(asia_h)) and (h1 > asia_h) and (c1 >= asia_h) and (cl < asia_h)
                lon_2b_s = (not math.isnan(lon_h)) and (h1 > lon_h) and (c1 >= lon_h) and (cl < lon_h)
                if pdh_2b or asia_2b_s or lon_2b_s:
                    bear_swp_bar = i
                    bear_swp_high = max(hi, h1)
                    bear_shift_bar = -999
                    bear_fvg_bar = -999
                    bear_fvg_bot = math.nan
                    is_bear_pdhl = pdh_2b
                    bear_strong_swp = bool((_close_qual(o, h, l, c, i, -1) >= 0.60) and ((op - cl) >= 0.45 * a))

            if (i - bull_swp_bar) <= valid_bars:
                if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                    bull_shift_bar = i
                if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                    bull_fvg_bar = i
                    bull_fvg_top = lo

            if (i - bear_swp_bar) <= valid_bars:
                if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                    bear_shift_bar = i
                if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                    bear_fvg_bar = i
                    bear_fvg_bot = hi

            bull_ready = (i - bull_swp_bar) <= valid_bars and bull_shift_bar >= bull_swp_bar
            bear_ready = (i - bear_swp_bar) <= valid_bars and bear_shift_bar >= bear_swp_bar
            if not (bull_ready or bear_ready):
                continue

            in_lon = (lon_w[0] <= hm_i < lon_w[1])
            in_ny = (ny_w[0] <= hm_i < ny_w[1])
            in_nypm = (nypm_w is not None) and (nypm_w[0] <= hm_i < nypm_w[1])
            if not (in_lon or in_ny or in_nypm):
                continue

            # Phase 3 ADR exhaustion checks (on T1..T4 trend continuation)
            adr_i = float(d1_adr14[i])
            if cfg.asia_adr_cap is not None and adr_i > 1e-12 and not math.isnan(asia_h) and not math.isnan(asia_l):
                if hm_i >= a_s1 and (asia_h - asia_l) >= cfg.asia_adr_cap * adr_i:
                    continue
            if cfg.daily_adr_cap is not None and adr_i > 1e-12:
                if (day_hi - day_lo) >= cfg.daily_adr_cap * adr_i:
                    continue

            sess_tag = 2 if in_ny else (3 if in_nypm else 1)
            pd_mid = 0.5 * (pdh_i + pdl_i) if (not math.isnan(pdh_i) and not math.isnan(pdl_i)) else math.nan
            pdl_unt = day_lo > pdl_i
            pdh_unt = day_hi < pdh_i

            bull_ob_ok = (i - ds_bull_tap_bar) <= cfg.ob_tap_win and (not cfg.ob_first_touch or ds_bull_tap_cnt == 1)
            bear_ob_ok = (i - ds_bear_tap_bar) <= cfg.ob_tap_win and (not cfg.ob_first_touch or ds_bear_tap_cnt == 1)

            for d_sign in (1, -1):
                if d_sign == 1 and not bull_ready:
                    continue
                if d_sign == -1 and not bear_ready:
                    continue

                swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
                key = (d_sign, swp_b)
                if key in seen_keys:
                    continue

                shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
                fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
                strong_swp = bull_strong_swp if d_sign == 1 else bear_strong_swp

                # M1a Q60 on MSS candle
                if cfg.use_m1a and _close_qual(o, h, l, c, shift_b, d_sign) < 0.60:
                    continue
                # G1 Guard (block if opposite climax occurred within <= 6 bars)
                if cfg.use_g1:
                    if (d_sign == 1 and bool(rec_bear_clx[i])) or (d_sign == -1 and bool(rec_bull_clx[i])):
                        continue

                rel_4h = _compute_4h_rel(
                    d_sign, float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]),
                    float(h4_atr14[i]), float(h4_e20_slope[i]),
                    cfg.h4_flat_atr_k, cfg.h4_slope_flat,
                )
                if rel_4h == "COUNTER":
                    continue

                if d_sign == 1:
                    has_fvg = fvg_b >= swp_b and not math.isnan(bull_fvg_top)
                    e_edge = min(bull_fvg_top, cl) if has_fvg else None
                    e_ref = e_edge if e_edge is not None else cl
                    swp_w = float(swp_lo_win[i])
                    swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                    t6_ext = float(tight_lo_win[i])
                    sl_anc = min(swp_anc, t6_ext) if sl_bars > 0 else swp_anc
                    raw_sl = sl_anc - 0.15 * a
                    risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                    sl_px = e_ref - risk_d
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or sl_px >= cl:
                        continue
                    unt = bool(pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_px)
                    ind_r = float((sl_px - pdl_i) / risk_d) if unt else math.inf
                    ob_ok = bull_ob_ok
                    is_pdhl = is_bull_pdhl
                else:
                    has_fvg = fvg_b >= swp_b and not math.isnan(bear_fvg_bot)
                    e_edge = max(bear_fvg_bot, cl) if has_fvg else None
                    e_ref = e_edge if e_edge is not None else cl
                    swp_w = float(swp_hi_win[i])
                    swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                    t6_ext = float(tight_hi_win[i])
                    sl_anc = max(swp_anc, t6_ext) if sl_bars > 0 else swp_anc
                    raw_sl = sl_anc + 0.15 * a
                    risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                    sl_px = e_ref + risk_d
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct or sl_px <= cl:
                        continue
                    unt = bool(pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_px)
                    ind_r = float((pdh_i - sl_px) / risk_d) if unt else math.inf
                    ob_ok = bear_ob_ok
                    is_pdhl = is_bear_pdhl

                # Determine Tier
                tier = 0
                req = None
                sl_final = sl_px
                want = set(cfg.tiers)

                if 1 in want and rel_4h == "ALIGNED" and has_fvg and ind_r > 1.5 and ob_ok and e_edge is not None:
                    tier, req, sl_final = 1, e_edge, sl_px
                elif 2 in want and rel_4h == "ALIGNED" and has_fvg and ind_r > 1.5 and e_edge is not None:
                    tier, req, sl_final = 2, e_edge, sl_px
                elif 3 in want and cfg.t3_mode != "OFF" and rel_4h == "ALIGNED" and (not has_fvg) and (i - shift_b) >= fvg_wait_bars:
                    # Smart Limit geometry with tight SL anchor
                    ote50 = 0.5 * (sl_anc + cl)
                    if is_pdhl:
                        if d_sign == 1 and not math.isnan(pdl_i) and pdl_i < cl and pdl_i > raw_sl:
                            cand_e = pdl_i
                        elif d_sign == -1 and not math.isnan(pdh_i) and pdh_i > cl and pdh_i < raw_sl:
                            cand_e = pdh_i
                        else:
                            cand_e = ote50
                    else:
                        cand_e = ote50
                    if cand_e > 0:
                        rd_c = max((cand_e - raw_sl) if d_sign == 1 else (raw_sl - cand_e), max(0.60 * a, cand_e * 0.0025))
                        if (rd_c / cand_e) <= max_sl_pct:
                            sl_c = cand_e - d_sign * rd_c
                            ind_ok_c = True
                            if d_sign == 1 and pdl_unt and not math.isnan(pdl_i) and pdl_i < sl_c:
                                ind_ok_c = ((sl_c - pdl_i) / rd_c) > 1.5
                            elif d_sign == -1 and pdh_unt and not math.isnan(pdh_i) and pdh_i > sl_c:
                                ind_ok_c = ((pdh_i - sl_c) / rd_c) > 1.5
                            pd_ok_c = True if math.isnan(pd_mid) else (cand_e <= pd_mid if d_sign == 1 else cand_e >= pd_mid)
                            if ind_ok_c and pd_ok_c:
                                tier, req, sl_final = 3, cand_e, sl_c
                elif 4 in want and rel_4h == "FLAT" and (has_fvg or (i - shift_b) >= fvg_wait_bars):
                    if has_fvg and e_edge is not None:
                        pd_ok_c = True if math.isnan(pd_mid) else (e_edge <= pd_mid if d_sign == 1 else e_edge >= pd_mid)
                        if ind_r > 1.5 and pd_ok_c:
                            tier, req, sl_final = 4, e_edge, sl_px

                if tier == 0 or req is None:
                    continue

                # Phase 1 T3 structural & chop filters
                ker_val = float(ker_arr[i]) if not math.isnan(ker_arr[i]) else 1.0
                vr_val = float(vol_ratio[i])
                is_chop = (cfg.ker_min is not None and ker_val < cfg.ker_min) or (cfg.dead_vol_min is not None and vr_val < cfg.dead_vol_min)

                if tier == 3 and cfg.t3_mode == "OFF_IN_CHOP" and is_chop:
                    continue
                if tier == 3 and cfg.t3_mode == "LON_NY_STRONG_SWP":
                    if not strong_swp:
                        continue
                if cfg.ker_min is not None and tier in cfg.ker_apply_to and ker_val < cfg.ker_min:
                    continue
                if cfg.dead_vol_min is not None and tier in cfg.dead_vol_apply_to and vr_val < cfg.dead_vol_min:
                    continue

                # Phase 2 RVOL check
                if cfg.rvol_min is not None and tier in cfg.rvol_apply_to:
                    rv_mss = float(rvol20[shift_b]) if shift_b >= 0 else 0.0
                    rv_fvg = float(rvol20[fvg_b]) if fvg_b >= 0 else 0.0
                    if cfg.rvol_check_mode == "MSS_ONLY":
                        rv_ok = rv_mss >= cfg.rvol_min
                    elif cfg.rvol_check_mode == "FVG_ONLY":
                        rv_ok = rv_fvg >= cfg.rvol_min
                    else:
                        rv_ok = max(rv_mss, rv_fvg) >= cfg.rvol_min
                    if not rv_ok:
                        if cfg.rvol_action == "DOWNGRADE_T1_TO_T2" and tier == 1:
                            if 2 in want:
                                tier = 2
                            else:
                                continue
                        else:
                            continue

                seen_keys.add(key)
                primary_sigs.append(V10Signal(
                    bar=i, direction=d_sign, entry_req=float(req),
                    is_limit=True, sl_px=float(sl_final), tier=tier, sess_tag=sess_tag,
                ))

    # ── Part B: T5 Daily PDH/PDL Reversal (FVG Edge, NON4H, 65% SL) ──
    t5_sigs: List[V10Signal] = []
    if cfg.use_t5:
        t5_valid = 12
        cur_date = None
        bull_swp_bar = -999
        bull_swp_low = math.nan
        bull_shift_bar = -999
        bull_fvg_bar = -999
        bull_fvg_top = math.nan

        bear_swp_bar = -999
        bear_swp_high = math.nan
        bear_shift_bar = -999
        bear_fvg_bar = -999
        bear_fvg_bot = math.nan
        seen_t5 = set()

        for i in range(max(20, t5_valid + 2), n - 2):
            d_id = day_ids[i]
            if d_id != cur_date:
                cur_date = d_id
            a = float(atr[i])
            if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
                continue
            hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
            pdh_i = float(pdh[i])
            pdl_i = float(pdl[i])
            if math.isnan(pdh_i) or math.isnan(pdl_i):
                continue

            if cl > op and (cl - op) >= a * 0.25 and lo < pdl_i and cl > pdl_i:
                bull_swp_bar = i
                bull_swp_low = lo
                bull_shift_bar = -999
                bull_fvg_bar = -999
                bull_fvg_top = math.nan
            if cl < op and (op - cl) >= a * 0.25 and hi > pdh_i and cl < pdh_i:
                bear_swp_bar = i
                bear_swp_high = hi
                bear_shift_bar = -999
                bear_fvg_bar = -999
                bear_fvg_bot = math.nan

            if (i - bull_swp_bar) <= t5_valid:
                if bull_shift_bar < bull_swp_bar and cl > op and (cl - op) >= a * 0.35 and cl > float(mss_hi[i]):
                    bull_shift_bar = i
                if cl > op and (lo - float(h[i - 2])) >= a * 0.30:
                    bull_fvg_bar = i
                    bull_fvg_top = lo
            if (i - bear_swp_bar) <= t5_valid:
                if bear_shift_bar < bear_swp_bar and cl < op and (op - cl) >= a * 0.35 and cl < float(mss_lo[i]):
                    bear_shift_bar = i
                if cl < op and (float(l[i - 2]) - hi) >= a * 0.30:
                    bear_fvg_bar = i
                    bear_fvg_bot = hi

            hm_i = int(hm[i])
            in_lon = (lon_w[0] <= hm_i < lon_w[1])
            in_ny = (ny_w[0] <= hm_i < ny_w[1])
            in_nypm = (nypm_w is not None) and (nypm_w[0] <= hm_i < nypm_w[1])
            if not (in_lon or in_ny or in_nypm):
                continue
            sess_tag = 2 if in_ny else (3 if in_nypm else 1)

            for d_sign in (1, -1):
                swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
                shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
                fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
                if not ((i - swp_b) <= t5_valid and shift_b >= swp_b):
                    continue
                key = (d_sign, swp_b)
                if key in seen_t5:
                    continue
                if _close_qual(o, h, l, c, shift_b, d_sign) < 0.60:
                    continue
                rel_4h = _compute_4h_rel(
                    d_sign, float(h4_c[i]), float(h4_e20[i]), float(h4_e50[i]),
                    float(h4_atr14[i]), float(h4_e20_slope[i]),
                    cfg.h4_flat_atr_k, cfg.h4_slope_flat,
                )
                if rel_4h == "ALIGNED":
                    continue
                if fvg_b < swp_b:
                    continue

                ker_val = float(ker_arr[i]) if not math.isnan(ker_arr[i]) else 1.0
                vr_val = float(vol_ratio[i])
                if cfg.ker_min is not None and 5 in cfg.ker_apply_to and ker_val < cfg.ker_min:
                    continue
                if cfg.dead_vol_min is not None and 5 in cfg.dead_vol_apply_to and vr_val < cfg.dead_vol_min:
                    continue

                if d_sign == 1:
                    if math.isnan(bull_fvg_top):
                        continue
                    e_ref = min(bull_fvg_top, cl)
                    swp_w = float(swp_lo_win[i])
                    swp_anc = min(bull_swp_low, swp_w) if not math.isnan(bull_swp_low) else swp_w
                    raw_sl = swp_anc - 0.15 * a
                    risk_d = max(e_ref - raw_sl, max(0.60 * a, e_ref * 0.0025))
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct:
                        continue
                    risk_scaled = risk_d * cfg.t5_sl_mult
                    sl_px = e_ref - risk_scaled
                else:
                    if math.isnan(bear_fvg_bot):
                        continue
                    e_ref = max(bear_fvg_bot, cl)
                    swp_w = float(swp_hi_win[i])
                    swp_anc = max(bear_swp_high, swp_w) if not math.isnan(bear_swp_high) else swp_w
                    raw_sl = swp_anc + 0.15 * a
                    risk_d = max(raw_sl - e_ref, max(0.60 * a, e_ref * 0.0025))
                    if e_ref <= 0 or (risk_d / e_ref) > max_sl_pct:
                        continue
                    risk_scaled = risk_d * cfg.t5_sl_mult
                    sl_px = e_ref + risk_scaled

                seen_t5.add(key)
                t5_sigs.append(V10Signal(
                    bar=i, direction=d_sign, entry_req=float(e_ref),
                    is_limit=True, sl_px=float(sl_px), tier=5, sess_tag=sess_tag,
                ))

    # Merge (primary T1..T4 priority over T5 per bar)
    by_bar: Dict[int, V10Signal] = {}
    for s in primary_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    for s in t5_sigs:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    return [by_bar[k] for k in sorted(by_bar)]


def detect_session_rev_scalp(
    bundle: dict,
    confirm_mode: str = "MSS_Q60",   # MSS_Q60 | ENGULF_Q60
    entry_mode: str = "CLOSE",       # CLOSE | FVG_EDGE
    sl_pad_atr: float = 0.12,        # 0.10 or 0.15 (NO 0.25% floor)
    tp_mode: str = "1.5R",           # 1.25R | 1.5R | 1.8R | SESS_50EQ
    regime_filter: str = "ALL",      # ALL | CHOP_OR_ADR80 | INSIDE_OR_CHOP
    sess_spec: str = "XAU_SPEC",     # XAU_SPEC | STD
) -> List[V10Signal]:
    """Phase 4 Session Reversal Scalp after sweeping Asia H/L or London H/L."""
    arrs = bundle["arrs"]
    o, h, l, c, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["n"]
    day_ids = arrs["day_ids"]
    hm = bundle["hm"]
    wd = bundle["wd"]
    atr = bundle["atr"]
    d1_adr14 = bundle["d1_adr14"]
    d1_inside = bundle["d1_inside_prev"]
    ker10 = bundle["ker10"]

    mss_hi = pd.Series(h).shift(1).rolling(6).max().values
    mss_lo = pd.Series(l).shift(1).rolling(6).min().values

    if sess_spec == "XAU_SPEC":
        a_s0, a_s1 = XAU_ASIA_SPEC
        l_s0, l_s1 = XAU_LON_SPEC
        active_w = ((540, 720), (915, 1140))  # London 02-05 NY, NY 08:15-12:00 NY
    else:
        a_s0, a_s1 = MT5_PROFILE.asia_range
        l_s0, l_s1 = MT5_PROFILE.lon_range
        active_w = (MT5_PROFILE.lon_win, MT5_PROFILE.ny_win)

    cur_date = None
    day_hi, day_lo = math.nan, math.nan
    acc_ah, acc_al = math.nan, math.nan
    asia_h, asia_l = math.nan, math.nan
    acc_lh, acc_ll = math.nan, math.nan
    lon_h, lon_l = math.nan, math.nan

    bull_swp_bar = -999
    bull_swp_low = math.nan
    bull_sess_mid = math.nan
    bull_shift_bar = -999
    bull_fvg_bar = -999
    bull_fvg_top = math.nan

    bear_swp_bar = -999
    bear_swp_high = math.nan
    bear_sess_mid = math.nan
    bear_shift_bar = -999
    bear_fvg_bar = -999
    bear_fvg_bot = math.nan

    valid_bars = 8
    seen = set()
    out: List[V10Signal] = []

    for i in range(25, n - 2):
        d_id = day_ids[i]
        hm_i = int(hm[i])
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])

        if d_id != cur_date:
            cur_date = d_id
            day_hi, day_lo = hi, lo
            acc_ah, acc_al = math.nan, math.nan
            asia_h, asia_l = math.nan, math.nan
            acc_lh, acc_ll = math.nan, math.nan
            lon_h, lon_l = math.nan, math.nan
        else:
            day_hi = max(day_hi, hi)
            day_lo = min(day_lo, lo)

        if hm_i >= a_s1 and not math.isnan(acc_ah):
            asia_h, asia_l = acc_ah, acc_al
        if hm_i >= l_s1 and not math.isnan(acc_lh):
            lon_h, lon_l = acc_lh, acc_ll

        if a_s0 <= hm_i < a_s1:
            acc_ah = hi if math.isnan(acc_ah) else max(acc_ah, hi)
            acc_al = lo if math.isnan(acc_al) else min(acc_al, lo)
        elif l_s0 <= hm_i < l_s1:
            acc_lh = hi if math.isnan(acc_lh) else max(acc_lh, hi)
            acc_ll = lo if math.isnan(acc_ll) else min(acc_ll, lo)

        a = float(atr[i])
        if a <= 0.0 or math.isnan(a) or wd[i] >= 5:
            continue

        # Sweep Asia L or Lon L
        if cl > op and (cl - op) >= 0.20 * a:
            hit_a = (not math.isnan(asia_l)) and lo < asia_l and cl > asia_l
            hit_l = (not math.isnan(lon_l)) and lo < lon_l and cl > lon_l
            if hit_a or hit_l:
                bull_swp_bar = i
                bull_swp_low = lo
                bull_sess_mid = 0.5 * (lon_h + lon_l) if (hit_l and not math.isnan(lon_h)) else (0.5 * (asia_h + asia_l) if not math.isnan(asia_h) else math.nan)
                bull_shift_bar = -999
                bull_fvg_bar = -999
                bull_fvg_top = math.nan

        if cl < op and (op - cl) >= 0.20 * a:
            hit_a_s = (not math.isnan(asia_h)) and hi > asia_h and cl < asia_h
            hit_l_s = (not math.isnan(lon_h)) and hi > lon_h and cl < lon_h
            if hit_a_s or hit_l_s:
                bear_swp_bar = i
                bear_swp_high = hi
                bear_sess_mid = 0.5 * (lon_h + lon_l) if (hit_l_s and not math.isnan(lon_l)) else (0.5 * (asia_h + asia_l) if not math.isnan(asia_l) else math.nan)
                bear_shift_bar = -999
                bear_fvg_bar = -999
                bear_fvg_bot = math.nan

        # Confirm within valid_bars
        if (i - bull_swp_bar) <= valid_bars:
            if bull_shift_bar < bull_swp_bar:
                if confirm_mode == "MSS_Q60":
                    if cl > op and (cl - op) >= 0.30 * a and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
                        bull_shift_bar = i
                else:
                    if cl > op and cl > float(o[i - 1]) and (cl - op) >= 0.35 * a and _close_qual(o, h, l, c, i, 1) >= 0.60:
                        bull_shift_bar = i
            if cl > op and (lo - float(h[i - 2])) >= 0.20 * a:
                bull_fvg_bar = i
                bull_fvg_top = lo

        if (i - bear_swp_bar) <= valid_bars:
            if bear_shift_bar < bear_swp_bar:
                if confirm_mode == "MSS_Q60":
                    if cl < op and (op - cl) >= 0.30 * a and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
                        bear_shift_bar = i
                else:
                    if cl < op and cl < float(o[i - 1]) and (op - cl) >= 0.35 * a and _close_qual(o, h, l, c, i, -1) >= 0.60:
                        bear_shift_bar = i
            if cl < op and (float(l[i - 2]) - hi) >= 0.20 * a:
                bear_fvg_bar = i
                bear_fvg_bot = hi

        in_sess = any(w0 <= hm_i < w1 for w0, w1 in active_w)
        if not in_sess:
            continue

        # Regime filter check
        adr_i = float(d1_adr14[i])
        ker_i = float(ker10[i]) if not math.isnan(ker10[i]) else 0.5
        is_chop = ker_i < 0.30
        is_adr80 = (adr_i > 1e-12) and ((day_hi - day_lo) >= 0.80 * adr_i)
        is_inside = bool(d1_inside[i])
        if regime_filter == "CHOP_OR_ADR80" and not (is_chop or is_adr80):
            continue
        if regime_filter == "INSIDE_OR_CHOP" and not (is_inside or is_chop):
            continue

        sess_tag = 2 if hm_i >= active_w[1][0] else 1

        for d_sign in (1, -1):
            swp_b = bull_swp_bar if d_sign == 1 else bear_swp_bar
            shift_b = bull_shift_bar if d_sign == 1 else bear_shift_bar
            if not ((i - swp_b) <= valid_bars and shift_b >= swp_b):
                continue
            key = (d_sign, swp_b)
            if key in seen:
                continue

            if entry_mode == "FVG_EDGE":
                fvg_b = bull_fvg_bar if d_sign == 1 else bear_fvg_bar
                if fvg_b < swp_b:
                    continue
                e_req = min(bull_fvg_top, cl) if d_sign == 1 else max(bear_fvg_bot, cl)
                is_lim = True
            else:
                if shift_b != i:
                    continue
                e_req = cl
                is_lim = False

            sl_anc = (bull_swp_low - sl_pad_atr * a) if d_sign == 1 else (bear_swp_high + sl_pad_atr * a)
            rd = d_sign * (e_req - sl_anc)
            if rd <= 0.30 * a or (rd / max(e_req, 1e-9)) > 0.012:
                continue

            tp_rr_val = None
            tp_px_val = None
            if tp_mode == "1.25R":
                tp_rr_val = 1.25
            elif tp_mode == "1.5R":
                tp_rr_val = 1.50
            elif tp_mode == "1.8R":
                tp_rr_val = 1.80
            elif tp_mode == "SESS_50EQ":
                smid = bull_sess_mid if d_sign == 1 else bear_sess_mid
                if not math.isnan(smid) and (d_sign * (smid - e_req) / rd) >= 1.15:
                    tp_px_val = smid
                else:
                    tp_rr_val = 1.50

            seen.add(key)
            out.append(V10Signal(
                bar=i, direction=d_sign, entry_req=float(e_req),
                is_limit=is_lim, sl_px=float(sl_anc), tier=6,
                custom_tp_px=tp_px_val, custom_tp_rr=tp_rr_val, sess_tag=sess_tag,
            ))
    return out


def merge_v10_signals(primary: List[V10Signal], secondary: List[V10Signal]) -> List[V10Signal]:
    by_bar: Dict[int, V10Signal] = {}
    for s in primary:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    for s in secondary:
        if s.bar not in by_bar:
            by_bar[s.bar] = s
    return [by_bar[k] for k in sorted(by_bar)]


def _resolve_struct_pool_rr(
    bundle: dict,
    sig: V10Signal,
    entry_px: float,
    rd: float,
    min_rr: float = 1.50,
    max_rr: float = 3.00,
) -> float:
    i = sig.bar
    d = sig.direction
    if d == 1:
        cands_lvl = (float(bundle["b_hi48"][i]), float(bundle["w_hi48"][i]), float(bundle["pdh"][i]))
    else:
        cands_lvl = (float(bundle["b_lo48"][i]), float(bundle["w_lo48"][i]), float(bundle["pdl"][i]))
    cands = []
    for lvl in cands_lvl:
        if not math.isnan(lvl):
            rr_c = d * (lvl - entry_px) / rd
            if min_rr <= rr_c <= max_rr:
                cands.append(rr_c)
    return min(cands) if cands else max_rr


def sim_v10_xau(
    bundle: dict,
    signals: List[V10Signal],
    spec: AssetSpec,
    cfg: V10Config,
    start_bar: int,
    end_bar: int,
    risk_pct: float = 0.01,
) -> dict:
    """Zero-lookahead simulator supporting Struct POOL, LOCK_15R_2CLS, limit cancel, stagnation, duration & churn."""
    arrs = bundle["arrs"]
    o, h, l, c, spr, day_ids, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    hm_arr = bundle["hm"]
    years = bundle["years"]
    atr = bundle["atr"]
    bar_mins = bundle["bar_mins"]
    slip_px = spec.slippage_price

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_tot_dd = 0.0
    worst_day_dd = 0.0
    cur_day = None
    day_start_eq = INITIAL_BALANCE
    day_worst_dd = 0.0
    busy_until = -1
    sl_cd_until = -1

    # Shock bar lookahead-safe array (if bar k body > shock_atr_mult * atr[k], block next shock_block_bars)
    shock_block_until = -1
    shock_active = np.zeros(n, dtype=bool)
    if cfg.shock_atr_mult is not None and cfg.shock_block_bars > 0:
        for idx in range(n):
            a_idx = float(atr[idx])
            if a_idx > 1e-12 and abs(float(c[idx]) - float(o[idx])) >= cfg.shock_atr_mult * a_idx:
                shock_block_until = max(shock_block_until, idx + cfg.shock_block_bars)
            if idx <= shock_block_until:
                shock_active[idx] = True

    # Session trade counters (day_id, sess_tag)
    sess_counts: Dict[Tuple[object, int], int] = {}

    raw_pnls: List[float] = []
    net_pnls: List[float] = []
    hold_hrs: List[float] = []
    trade_years: List[int] = []
    trade_records: List[dict] = []

    eod_hm = cfg.eod_hm
    use_eod = cfg.use_eod

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar <= sl_cd_until or sig.bar + 1 >= n:
            continue
        if shock_active[sig.bar]:
            continue
        if cfg.max_trades_per_sess is not None:
            sk = (day_ids[sig.bar], sig.sess_tag)
            if sess_counts.get(sk, 0) >= cfg.max_trades_per_sess:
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
            tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(end_bar, sig.bar + cfg.lim_bars) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
                    break
                if cfg.cancel_pre_sess:
                    # Cancel stale limits across 05:30 NY (750 MT5) or 08:15 NY (915 MT5) boundaries
                    hm_sig = int(hm_arr[sig.bar])
                    hm_j = int(hm_arr[j])
                    if (hm_sig < 750 <= hm_j) or (hm_sig < 915 <= hm_j):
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
        if shock_active[fill_bar]:
            continue

        rd = abs(actual_entry - sl_px)
        raw_rd = abs(raw_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        if sig.custom_tp_px is not None:
            tp_px = sig.custom_tp_px
            raw_tp_px = sig.custom_tp_px
            tp_rr = d * (tp_px - actual_entry) / rd
        elif sig.custom_tp_rr is not None:
            tp_rr = sig.custom_tp_rr
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd
        elif cfg.tp_mode == "POOL":
            tp_rr = _resolve_struct_pool_rr(bundle, sig, actual_entry, rd, min_rr=1.50, max_rr=3.00)
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd
        else:
            tp_rr = cfg.fixed_rr if cfg.tp_mode == "FIXED" else 2.0
            tp_px = actual_entry + d * tp_rr * rd
            raw_tp_px = raw_entry + d * tp_rr * raw_rd

        fill_day = day_ids[fill_bar]
        if cur_day != fill_day:
            worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        risk_usd = bal * risk_pct
        lots = math.floor((risk_usd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step
        lots = round(max(spec.vol_min, lots), 6)

        sl_cur = sl_px
        raw_sl_cur = sl_px
        exit_bar = -1
        lock_cnt = 0
        locked = False
        max_fav = 0.0
        raw_pnl = 0.0
        ecn_gross = 0.0
        hit_sl_loss = False

        max_k = min(end_bar, fill_bar + (cfg.max_hold_bars if cfg.max_hold_bars is not None else 192))

        for k in range(fill_bar, max_k + 1):
            dk = day_ids[k]
            if dk != cur_day:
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

            worst_px = max(bid_lo - slip_px, sl_cur - slip_px) if d == 1 else min(ask_hi + slip_px, sl_cur + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            # 1) SL first
            if (d == 1 and bid_lo <= sl_cur) or (d == -1 and ask_hi >= sl_cur):
                exit_bar = k
                ex_px = (min(o[k], sl_cur) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_cur) + slip_px)
                raw_pnl = d * (raw_sl_cur - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                if not locked:
                    hit_sl_loss = True
                break

            # 2) TP
            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_pnl = d * (raw_tp_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            # 3) EOD forced exit
            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[k] - slip_px) if d == 1 else (c[k] + spr_k + slip_px)
                raw_pnl = d * (c[k] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            fav_k = (bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)
            if fav_k > max_fav:
                max_fav = fav_k

            # 4) Stagnation exit (check at end of bar k, e.g., if held >= stag_bars without reaching stag_min_mfe_r * rd)
            bars_held = k - fill_bar + 1
            if cfg.stag_bars is not None and bars_held >= cfg.stag_bars and max_fav < cfg.stag_min_mfe_r * rd:
                exit_bar = k
                ex_px = (c[k] - slip_px) if d == 1 else (c[k] + spr_k + slip_px)
                raw_pnl = d * (c[k] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

            # 5) +1.5R Profit Lock updates (effective k+1)
            if not locked:
                if cfg.lock_mode == "LOCK_2CLS":
                    if d * (c[k] - actual_entry) >= 1.5 * rd:
                        lock_cnt += 1
                        if lock_cnt >= 2:
                            sl_cur = actual_entry + d * 1.5 * rd
                            raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                            locked = True
                elif cfg.lock_mode == "LOCK_ON_2R":
                    if max_fav >= 2.0 * rd:
                        sl_cur = actual_entry + d * 1.5 * rd
                        raw_sl_cur = raw_entry + d * 1.5 * raw_rd
                        locked = True

        if exit_bar < 0:
            exit_bar = max_k
            spr_k = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        peak_eq = max(peak_eq, bal)
        hold_h = (exit_bar - fill_bar) * bar_mins / 60.0

        raw_pnls.append(raw_pnl)
        net_pnls.append(net_pnl)
        hold_hrs.append(hold_h)
        trade_years.append(int(years[fill_bar]))
        trade_records.append({
            "sig_bar": sig.bar,
            "fill_bar": fill_bar,
            "exit_bar": exit_bar,
            "tier": sig.tier,
            "year": int(years[fill_bar]),
            "raw_pnl": raw_pnl,
            "net_pnl": net_pnl,
            "hold_h": hold_h,
        })

        busy_until = exit_bar
        if hit_sl_loss and cfg.sl_cooldown_bars > 0:
            sl_cd_until = exit_bar + cfg.sl_cooldown_bars
        if cfg.max_trades_per_sess is not None:
            sk = (day_ids[sig.bar], sig.sess_tag)
            sess_counts[sk] = sess_counts.get(sk, 0) + 1

    worst_day_dd = max(worst_day_dd, day_worst_dd)
    n_tr = len(net_pnls)
    wins = sum(1 for x in net_pnls if x > 0)
    gp = sum(x for x in net_pnls if x > 0)
    gl = -sum(x for x in net_pnls if x < 0)

    yr_net: Dict[int, float] = {}
    for yr, npnl in zip(trade_years, net_pnls):
        yr_net[yr] = yr_net.get(yr, 0.0) + npnl

    return {
        "N": n_tr,
        "Win%": (wins / n_tr * 100.0) if n_tr else 0.0,
        "Raw$": float(sum(raw_pnls)),
        "Net$": float(sum(net_pnls)),
        "PF": (gp / gl) if gl > 0 else (99.0 if gp > 0 else 0.0),
        "MaxDD%": float(max_tot_dd),
        "WorstDayDD%": float(worst_day_dd),
        "AvgHoldH": float(np.mean(hold_hrs)) if hold_hrs else 0.0,
        "yr_net": yr_net,
        "records": trade_records,
    }


def eval_v10_row(
    bundle: dict,
    spec: AssetSpec,
    signals: List[V10Signal],
    cfg: V10Config,
    base_row: Optional[dict] = None,
    extra: Optional[dict] = None,
) -> dict:
    tr_end = bundle["tr_end"]
    n = bundle["arrs"]["n"]
    tr = sim_v10_xau(bundle, signals, spec, cfg, 0, tr_end, risk_pct=0.01)
    oo = sim_v10_xau(bundle, signals, spec, cfg, tr_end + 1, n - 2, risk_pct=0.01)

    tot_n = tr["N"] + oo["N"]
    tot_wins = (tr["Win%"] / 100.0 * tr["N"]) + (oo["Win%"] / 100.0 * oo["N"])
    all_raw = tr["Raw$"] + oo["Raw$"]
    all_net = tr["Net$"] + oo["Net$"]
    max_dd = max(tr["MaxDD%"], oo["MaxDD%"])
    avg_hold = ((tr["AvgHoldH"] * tr["N"]) + (oo["AvgHoldH"] * oo["N"])) / tot_n if tot_n else 0.0

    # Active years 2021..2026
    yr_all: Dict[int, float] = {}
    for y in range(2021, 2027):
        v = tr["yr_net"].get(y, 0.0) + oo["yr_net"].get(y, 0.0)
        if y in tr["yr_net"] or y in oo["yr_net"]:
            yr_all[y] = v
    pos_yrs = sum(1 for v in yr_all.values() if v > 0)
    tot_yrs = len(yr_all)
    both_pos = bool(tr["Net$"] > 0 and oo["Net$"] > 0)

    row: Dict[str, object] = {}
    if extra:
        row.update(extra)
    row.update({
        "Variant": cfg.name,
        "SigCnt": len(signals),
        "N": tot_n,
        "TR_N": tr["N"],
        "OOS_N": oo["N"],
        "TR_Win%": round(tr["Win%"], 2),
        "OOS_Win%": round(oo["Win%"], 2),
        "Win%": round((tot_wins / tot_n * 100.0) if tot_n else 0.0, 2),
        "TR_Raw$": round(tr["Raw$"], 2),
        "OOS_Raw$": round(oo["Raw$"], 2),
        "ALL_Raw$": round(all_raw, 2),
        "TR_Net$": round(tr["Net$"], 2),
        "OOS_Net$": round(oo["Net$"], 2),
        "ALL_Net$": round(all_net, 2),
        "TR_DD%": round(tr["MaxDD%"], 2),
        "OOS_DD%": round(oo["MaxDD%"], 2),
        "MaxDD%": round(max_dd, 2),
        "AvgHoldH": round(avg_hold, 2),
        "PosYrs": f"{pos_yrs}/{tot_yrs}",
        "BothPos": both_pos,
    })

    if base_row is not None:
        d_tr = float(row["TR_Net$"]) - float(base_row["TR_Net$"])
        d_oo = float(row["OOS_Net$"]) - float(base_row["OOS_Net$"])
        d_all = float(row["ALL_Net$"]) - float(base_row["ALL_Net$"])
        d_raw = float(row["ALL_Raw$"]) - float(base_row["ALL_Raw$"])
        d_dd = float(row["MaxDD%"]) - float(base_row["MaxDD%"])
        d_hold = float(row["AvgHoldH"]) - float(base_row["AvgHoldH"])
        row.update({
            "dTR_Net$": round(d_tr, 2),
            "dOOS_Net$": round(d_oo, 2),
            "dALL_Net$": round(d_all, 2),
            "dALL_Raw$": round(d_raw, 2),
            "dDD%": round(d_dd, 2),
            "dHoldH": round(d_hold, 2),
        })
        if both_pos and d_tr > 0 and d_oo > 0 and d_raw > 0 and d_dd <= 1.0:
            verdict = "ADOPT-CANDIDATE"
        elif both_pos and d_dd <= -1.0 and float(row["ALL_Net$"]) >= 0.90 * float(base_row["ALL_Net$"]):
            verdict = "PROP-SAFER"
        else:
            verdict = "REJECT"
        row["Verdict"] = verdict
    else:
        row.update({
            "dTR_Net$": 0.0,
            "dOOS_Net$": 0.0,
            "dALL_Net$": 0.0,
            "dALL_Raw$": 0.0,
            "dDD%": 0.0,
            "dHoldH": 0.0,
            "Verdict": "BASE",
        })
    return row
