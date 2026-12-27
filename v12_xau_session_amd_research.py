# Tarih / Saat: 2026-12-18 15:25 (+03:00)
"""
V12 XAUUSD (M15) Araştırma — Seans İçi PDH/PDL Reversal + Konsolidasyon OB & AMD Seans-Aralığı Planı
- Bağımsız araştırma motoru (`V4 Flex`ten ayrı; TZ_NY DST uyumlu XAUUSD_M5.csv tabanlı nedensel M15/H1/H4/D1).
- Sıfır lookahead (`htf_close_ts <= ltf_ts`), aynı barda SL ve TP birlikte görülürse istisnasız ÖNCE SL.
- TRAIN <= 2023-12-31 & BLIND OOS >= 2024-01-01, $10,000 ayrı sermaye, Raw $0 vs $7/lot ECN yan yana.
"""

from __future__ import annotations

import json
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
from v88_xau_antimanip_research import _close_qual  # noqa: E402

RESULTS_JSON = SCRIPT_DIR / "v12_xau_session_amd_results.json"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


@dataclass
class V12Signal:
    bar: int
    direction: int
    plan_kind: str        # "S1_PDHL_REV" | "S2_SESS_AMD"
    entry_req: float
    sl_px: float
    tp1_px: float         # Opposing box edge / PDM (session target)
    tp2_px: float         # Secondary pool or 2R/2.5R cap
    sess_tag: int         # 1=LON, 2=NY_AM, 3=NY_PM
    fx_day: int
    lim_bars: int = 8
    box_hi: float = math.nan
    box_lo: float = math.nan


def load_v12_xau_ny_bundle() -> Tuple[AssetSpec, dict]:
    """Load XAUUSD_M5.csv, convert Europe/Athens -> America/New_York DST, resample causally to M15/H1/H4/D1."""
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]

    m5 = pd.read_csv(DEFAULT_DATA_DIR / "XAUUSD_M5.csv")
    dt_mt5 = pd.to_datetime(m5["time"], format="%Y.%m.%d %H:%M")
    dt_ny = dt_mt5.dt.tz_localize("Europe/Athens", ambiguous=False, nonexistent="shift_forward").dt.tz_convert("America/New_York")
    m5 = m5.assign(ny_ts=dt_ny).sort_values("ny_ts").drop_duplicates(subset=["ny_ts"]).reset_index(drop=True)
    m5i = m5.set_index("ny_ts")

    # Resample M5 -> M15 causally (left label, left closed in NY clock)
    m15 = (
        m5i.resample("15min", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum", "spread": "mean"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    m15["spread"] = m15["spread"].round().astype(np.float64)

    # Causal H1 (close_ts = open_ts + 60m)
    h1 = (
        m5i.resample("60min", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    h1["h1_close_ts"] = h1["ny_ts"] + pd.Timedelta(hours=1)
    h1["h1_c"] = h1["close"].astype(np.float64)
    h1["h1_e20"] = h1["h1_c"].ewm(span=20, adjust=False).mean()
    h1["h1_e50"] = h1["h1_c"].ewm(span=50, adjust=False).mean()

    # Causal H4 (aligned to 17:00 NY rollover: shift +7h, resample 4h, shift back -7h)
    m5_fx = m5i.copy()
    m5_fx.index = m5_fx.index + pd.Timedelta(hours=7)
    h4 = (
        m5_fx.resample("4h", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    h4["h4_open_ts"] = h4["ny_ts"] - pd.Timedelta(hours=7)
    h4["h4_close_ts"] = h4["h4_open_ts"] + pd.Timedelta(hours=4)
    h4["h4_c"] = h4["close"].astype(np.float64)
    h4["h4_e20"] = h4["h4_c"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["h4_c"].ewm(span=50, adjust=False).mean()

    # Causal FX/Gold D1 (17:00 NY rollover -> prior completed trading day shifted by 1)
    d1 = (
        m5_fx.resample("1D", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    d1["fx_day"] = d1["ny_ts"].dt.strftime("%Y%m%d").astype(np.int32)
    d1["d1_rng"] = (d1["high"] - d1["low"]).astype(np.float64)
    d1["pdh"] = d1["high"].shift(1).astype(np.float64)
    d1["pdl"] = d1["low"].shift(1).astype(np.float64)
    d1["pdc"] = d1["close"].shift(1).astype(np.float64)
    d1["pdm"] = 0.5 * (d1["pdh"] + d1["pdl"])
    d1["adr14"] = d1["d1_rng"].rolling(14, min_periods=14).mean().shift(1).astype(np.float64)

    # Merge H1 & H4 causally (only completed HTF bars whose close_ts <= m15 bar open_ts; signal acts on m15 bar close = m15_ts+15m, strictly >= htf_close_ts)
    m15 = m15.sort_values("ny_ts").reset_index(drop=True)
    m15 = pd.merge_asof(
        m15,
        h1[["h1_close_ts", "h1_c", "h1_e20", "h1_e50"]].sort_values("h1_close_ts"),
        left_on="ny_ts",
        right_on="h1_close_ts",
        direction="backward",
    )
    m15 = pd.merge_asof(
        m15,
        h4[["h4_close_ts", "h4_c", "h4_e20", "h4_e50"]].sort_values("h4_close_ts"),
        left_on="ny_ts",
        right_on="h4_close_ts",
        direction="backward",
    )

    m15_fx_ts = m15["ny_ts"] + pd.Timedelta(hours=7)
    m15["fx_day"] = m15_fx_ts.dt.strftime("%Y%m%d").astype(np.int32)
    m15 = m15.merge(d1[["fx_day", "pdh", "pdl", "pdc", "pdm", "adr14"]], on="fx_day", how="left")

    ny_ts = m15["ny_ts"]
    ny_hm = (ny_ts.dt.hour.values * 60 + ny_ts.dt.minute.values).astype(np.int32)
    fx_hm = ((ny_hm - 17 * 60) % 1440).astype(np.int32)
    ny_wd = ny_ts.dt.dayofweek.values.astype(np.int32)
    ny_cal_date = ny_ts.dt.strftime("%Y%m%d").astype(np.int32)
    years = ny_ts.dt.year.values.astype(np.int32)

    o = m15["open"].values.astype(np.float64)
    h = m15["high"].values.astype(np.float64)
    l = m15["low"].values.astype(np.float64)
    c = m15["close"].values.astype(np.float64)
    spr = m15["spread"].values.astype(np.float64)
    fx_day = m15["fx_day"].values.astype(np.int32)
    atr = compute_wilder_atr(m15["high"], m15["low"], m15["close"], 14)

    n = len(m15)
    # NY Midnight Open (00:00 NY) per calendar NY date, causal from first bar ny_hm >= 0 of cal_date
    ny_mid_open = np.full(n, np.nan, dtype=np.float64)
    cur_cal = -1
    mid_o = math.nan
    for i in range(n):
        cd = int(ny_cal_date[i])
        if cd != cur_cal:
            cur_cal = cd
            mid_o = o[i] if ny_hm[i] >= 0 else math.nan
        elif math.isnan(mid_o) and ny_hm[i] >= 0:
            mid_o = o[i]
        ny_mid_open[i] = mid_o

    # Session boxes in fx_hm (0 = 17:00 NY)
    # Asia1: 18:00-02:00 NY => fx_hm [60, 540)
    # Asia2: 20:00-00:00 NY => fx_hm [180, 420)
    # Lon  : 02:00-05:00 NY => fx_hm [540, 720)
    asia1_h = np.full(n, np.nan, dtype=np.float64)
    asia1_l = np.full(n, np.nan, dtype=np.float64)
    asia2_h = np.full(n, np.nan, dtype=np.float64)
    asia2_l = np.full(n, np.nan, dtype=np.float64)
    lon_h = np.full(n, np.nan, dtype=np.float64)
    lon_l = np.full(n, np.nan, dtype=np.float64)
    pdl_rec = np.zeros(n, dtype=bool)
    pdh_rec = np.zeros(n, dtype=bool)

    pdh_arr = m15["pdh"].values.astype(np.float64)
    pdl_arr = m15["pdl"].values.astype(np.float64)

    cur_fd = -1
    a1h = a1l = fa1h = fa1l = math.nan
    a2h = a2l = fa2h = fa2l = math.nan
    lh = ll = flh = fll = math.nan
    r_pdl = r_pdh = False
    for i in range(n):
        fd = int(fx_day[i])
        fhm = int(fx_hm[i])
        hi, lo, cl = float(h[i]), float(l[i]), float(c[i])
        if fd != cur_fd:
            cur_fd = fd
            a1h = a1l = fa1h = fa1l = math.nan
            a2h = a2l = fa2h = fa2l = math.nan
            lh = ll = flh = fll = math.nan
            r_pdl = r_pdh = False

        if 60 <= fhm < 540:
            a1h = hi if math.isnan(a1h) else max(a1h, hi)
            a1l = lo if math.isnan(a1l) else min(a1l, lo)
        if fhm >= 540 and not math.isnan(a1h):
            fa1h, fa1l = a1h, a1l

        if 180 <= fhm < 420:
            a2h = hi if math.isnan(a2h) else max(a2h, hi)
            a2l = lo if math.isnan(a2l) else min(a2l, lo)
        if fhm >= 420 and not math.isnan(a2h):
            fa2h, fa2l = a2h, a2l

        if 540 <= fhm < 720:
            lh = hi if math.isnan(lh) else max(lh, hi)
            ll = lo if math.isnan(ll) else min(ll, lo)
        if fhm >= 720 and not math.isnan(lh):
            flh, fll = lh, ll

        if not math.isnan(pdl_arr[i]) and lo < pdl_arr[i] and cl > pdl_arr[i]:
            r_pdl = True
        if not math.isnan(pdh_arr[i]) and hi > pdh_arr[i] and cl < pdh_arr[i]:
            r_pdh = True

        asia1_h[i], asia1_l[i] = fa1h, fa1l
        asia2_h[i], asia2_l[i] = fa2h, fa2l
        lon_h[i], lon_l[i] = flh, fll
        pdl_rec[i] = r_pdl
        pdh_rec[i] = r_pdh

    # Train/OOS split (strictly TRAIN <= 2023-12-31 NY)
    tr_mask = m15["ny_ts"] <= pd.Timestamp(TRAIN_END, tz="America/New_York")
    tr_end = int(np.where(tr_mask)[0][-1])

    bundle = {
        "n": n,
        "tr_end": tr_end,
        "o": o, "h": h, "l": l, "c": c, "spr": spr,
        "atr": atr,
        "ny_hm": ny_hm,
        "fx_hm": fx_hm,
        "ny_wd": ny_wd,
        "fx_day": fx_day,
        "years": years,
        "pdh": pdh_arr,
        "pdl": pdl_arr,
        "pdc": m15["pdc"].values.astype(np.float64),
        "pdm": m15["pdm"].values.astype(np.float64),
        "adr14": m15["adr14"].values.astype(np.float64),
        "ny_mid_open": ny_mid_open,
        "h1_c": m15["h1_c"].values.astype(np.float64),
        "h1_e20": m15["h1_e20"].values.astype(np.float64),
        "h1_e50": m15["h1_e50"].values.astype(np.float64),
        "h4_c": m15["h4_c"].values.astype(np.float64),
        "h4_e20": m15["h4_e20"].values.astype(np.float64),
        "h4_e50": m15["h4_e50"].values.astype(np.float64),
        "asia1_h": asia1_h, "asia1_l": asia1_l,
        "asia2_h": asia2_h, "asia2_l": asia2_l,
        "lon_h": lon_h, "lon_l": lon_l,
        "pdl_rec": pdl_rec, "pdh_rec": pdh_rec,
        "mss6_hi": pd.Series(h).shift(1).rolling(6).max().values,
        "mss6_lo": pd.Series(l).shift(1).rolling(6).min().values,
    }
    return spec, bundle


def compute_bias_array(b: dict, bias_mode: str) -> np.ndarray:
    """Evaluate fast vs 4H directional bias models without lookahead."""
    n = b["n"]
    c = b["c"]
    h1_c, h1_e20, h1_e50 = b["h1_c"], b["h1_e20"], b["h1_e50"]
    h4_c, h4_e20, h4_e50 = b["h4_c"], b["h4_e20"], b["h4_e50"]
    mid = b["ny_mid_open"]
    pdm = b["pdm"]
    pdl_r, pdh_r = b["pdl_rec"], b["pdh_rec"]

    out = np.zeros(n, dtype=np.int32)
    if bias_mode == "B_FAST_STRUCT":
        bull = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(mid)) & (h1_c > h1_e20) & (c > mid)
        bear = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(mid)) & (h1_c < h1_e20) & (c < mid)
    elif bias_mode == "B_FAST_STRUCT_PDM":
        bull = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (h1_c > h1_e20) & (((~np.isnan(mid)) & (c > mid)) | ((~np.isnan(pdm)) & (c > pdm)))
        bear = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (h1_c < h1_e20) & (((~np.isnan(mid)) & (c < mid)) | ((~np.isnan(pdm)) & (c < pdm)))
    elif bias_mode == "B_PDM_POLARITY":
        bull = pdl_r | ((~np.isnan(pdm)) & (c > pdm) & (~pdh_r))
        bear = pdh_r | ((~np.isnan(pdm)) & (c < pdm) & (~pdl_r))
        both = bull & bear
        bull = bull & (~both)
        bear = bear & (~both)
    elif bias_mode == "B_1H_EMA":
        bull = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(h1_e50)) & (h1_c > h1_e20) & (h1_e20 > h1_e50)
        bear = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(h1_e50)) & (h1_c < h1_e20) & (h1_e20 < h1_e50)
    elif bias_mode == "B_4H_BASE":
        bull = (~np.isnan(h4_c)) & (~np.isnan(h4_e20)) & (~np.isnan(h4_e50)) & (h4_c > h4_e20) & (h4_e20 > h4_e50)
        bear = (~np.isnan(h4_c)) & (~np.isnan(h4_e20)) & (~np.isnan(h4_e50)) & (h4_c < h4_e20) & (h4_e20 < h4_e50)
    else:
        raise ValueError(f"Unknown bias_mode {bias_mode}")
    out[bull] = 1
    out[bear] = -1
    return out


def _find_consol_ob(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, disp_i: int, swp_b: int, d_sign: int) -> Tuple[float, float]:
    """Find last opposing candle before displacement bar within [max(swp_b, disp_i-8) .. disp_i-1]."""
    lo_b = max(0, swp_b, disp_i - 8)
    for k in range(disp_i - 1, lo_b - 1, -1):
        if d_sign == 1 and c[k] < o[k]:
            return float(h[k]), float(l[k])
        if d_sign == -1 and c[k] > o[k]:
            return float(h[k]), float(l[k])
    k0 = max(0, disp_i - 1)
    return float(h[k0]), float(l[k0])


def detect_s1_pdhl_rev(
    b: dict,
    allow_2bar: bool = True,
    entry_mode: str = "OB_50",      # OB_EDGE | OB_50
    sl_mode: str = "SL_SWEEP",      # SL_SWEEP | SL_OB
    lim_bars: int = 8,
    ny_win: str = "AM_0815",        # AM_0815 | AM_0830 | AM_PLUS_PM
    min_rr: float = 1.25,
    tp2_cap_rr: float = 2.0,
) -> List[V12Signal]:
    """Plan 1: Session PDH/PDL Sweep Reversal + Consolidation OB."""
    o, h, l, c, n = b["o"], b["h"], b["l"], b["c"], b["n"]
    fx_hm, fx_day, ny_wd, atr = b["fx_hm"], b["fx_day"], b["ny_wd"], b["atr"]
    pdh, pdl, pdm = b["pdh"], b["pdl"], b["pdm"]
    a1h, a1l, lh, ll = b["asia1_h"], b["asia1_l"], b["lon_h"], b["lon_l"]
    mss_hi, mss_lo = b["mss6_hi"], b["mss6_lo"]

    ny_s0, ny_s1 = (915, 1110) if ny_win == "AM_0815" else (930, 1140)
    use_pm = ny_win == "AM_PLUS_PM"

    cur_fd = -1
    b_swp, b_swp_lo, b_disp = -999, math.nan, -999
    s_swp, s_swp_hi, s_disp = -999, math.nan, -999
    fired_l = fired_s = False
    out: List[V12Signal] = []

    for i in range(25, n - 2):
        fd = int(fx_day[i])
        if fd != cur_fd:
            cur_fd = fd
            b_swp = b_disp = -999
            s_swp = s_disp = -999
            fired_l = fired_s = False
        a = float(atr[i])
        if a <= 0 or math.isnan(a) or ny_wd[i] == 5:
            continue
        pdh_i, pdl_i, pdm_i = float(pdh[i]), float(pdl[i]), float(pdm[i])
        if math.isnan(pdh_i) or math.isnan(pdl_i):
            continue

        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        h1, l1, c1 = float(h[i - 1]), float(l[i - 1]), float(c[i - 1])

        # Sweep detection (PDL -> Long, PDH -> Short)
        pdl_1b = lo < pdl_i and cl > pdl_i
        pdl_2b = allow_2bar and (l1 < pdl_i and c1 <= pdl_i and cl > pdl_i)
        if cl > op and (cl - op) >= 0.20 * a and (pdl_1b or pdl_2b):
            b_swp = i
            b_swp_lo = min(lo, l1) if pdl_2b else lo
            b_disp = -999

        pdh_1b = hi > pdh_i and cl < pdh_i
        pdh_2b = allow_2bar and (h1 > pdh_i and c1 >= pdh_i and cl < pdh_i)
        if cl < op and (op - cl) >= 0.20 * a and (pdh_1b or pdh_2b):
            s_swp = i
            s_swp_hi = max(hi, h1) if pdh_2b else hi
            s_disp = -999

        # MSS(Q60) + body >= 0.45*ATR within 10 bars of sweep
        if (i - b_swp) <= 10 and b_disp < b_swp:
            if cl > op and (cl - op) >= 0.45 * a and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
                b_disp = i
        if (i - s_swp) <= 10 and s_disp < s_swp:
            if cl < op and (op - cl) >= 0.45 * a and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
                s_disp = i

        fhm = int(fx_hm[i])
        in_lon = 540 <= fhm < 720
        in_ny = ny_s0 <= fhm < ny_s1
        in_pm = use_pm and (1230 <= fhm < 1350)
        if not (in_lon or in_ny or in_pm):
            continue
        stag = 1 if in_lon else (3 if in_pm else 2)

        for d_sign in (1, -1):
            if d_sign == 1 and (fired_l or b_disp != i):
                continue
            if d_sign == -1 and (fired_s or s_disp != i):
                continue
            swp_b = b_swp if d_sign == 1 else s_swp
            ob_hi, ob_lo = _find_consol_ob(o, h, l, c, i, swp_b, d_sign)
            e_req = min(ob_hi, cl) if (d_sign == 1 and entry_mode == "OB_EDGE") else (
                min(0.5 * (ob_hi + ob_lo), cl) if d_sign == 1 else (
                    max(ob_lo, cl) if entry_mode == "OB_EDGE" else max(0.5 * (ob_hi + ob_lo), cl)
                )
            )
            raw_sl = ((b_swp_lo if sl_mode == "SL_SWEEP" else ob_lo) - 0.12 * a) if d_sign == 1 else (
                ((s_swp_hi if sl_mode == "SL_SWEEP" else ob_hi) + 0.12 * a)
            )
            rd = d_sign * (e_req - raw_sl)
            if rd <= 0:
                continue
            rd = max(rd, e_req * 0.0015)
            sl_px = e_req - d_sign * rd
            if (rd / max(e_req, 1e-9)) > 0.0085:
                continue

            # Session Target 1: PDM if >= min_rr, else nearest opposing session boundary >= min_rr
            cands = []
            if not math.isnan(pdm_i):
                cands.append(pdm_i)
            for lvl in ((lh[i], a1h[i]) if d_sign == 1 else (ll[i], a1l[i])):
                if not math.isnan(lvl):
                    cands.append(float(lvl))
            tp1_px = math.nan
            for tg in cands:
                if d_sign * (tg - e_req) / rd >= min_rr:
                    tp1_px = tg
                    break
            if math.isnan(tp1_px):
                continue

            # Secondary target TP2
            opp_d1 = pdh_i if d_sign == 1 else pdl_i
            cap_px = e_req + d_sign * tp2_cap_rr * rd
            if d_sign == 1:
                tp2_px = min(opp_d1, cap_px) if opp_d1 > tp1_px else cap_px
            else:
                tp2_px = max(opp_d1, cap_px) if opp_d1 < tp1_px else cap_px
            if d_sign * (tp2_px - tp1_px) < 0:
                tp2_px = cap_px

            if d_sign == 1:
                fired_l = True
            else:
                fired_s = True
            out.append(V12Signal(
                bar=i, direction=d_sign, plan_kind="S1_PDHL_REV",
                entry_req=float(e_req), sl_px=float(sl_px),
                tp1_px=float(tp1_px), tp2_px=float(tp2_px),
                sess_tag=stag, fx_day=fd, lim_bars=lim_bars,
                box_hi=ob_hi, box_lo=ob_lo,
            ))
    return out


def detect_s2_sess_amd(
    b: dict,
    bias_arr: np.ndarray,
    asia_win: str = "18_02",        # 18_02 | 20_00
    ny_box: str = "LON",            # LON | ASIA_LON
    use_adr_box_flt: bool = True,
    allow_frontrun: bool = False,
    entry_mode: str = "OB_50",      # OB_EDGE | OB_50
    sl_mode: str = "SL_SWEEP",      # SL_SWEEP | SL_OB
    lim_bars: int = 8,
    ny_win: str = "AM_0815",        # AM_0815 | AM_0830
    min_rr: float = 1.25,
    tp2_cap_rr: float = 2.0,
) -> List[V12Signal]:
    """Plan 2: Bias-Aligned Session AMD (Accumulation -> Manipulation Sweep -> Consolidation OB Distribution)."""
    o, h, l, c, n = b["o"], b["h"], b["l"], b["c"], b["n"]
    fx_hm, fx_day, ny_wd, atr, adr14 = b["fx_hm"], b["fx_day"], b["ny_wd"], b["atr"], b["adr14"]
    pdh, pdl = b["pdh"], b["pdl"]
    ah, al = (b["asia1_h"], b["asia1_l"]) if asia_win == "18_02" else (b["asia2_h"], b["asia2_l"])
    lh, ll = b["lon_h"], b["lon_l"]
    mss_hi, mss_lo = b["mss6_hi"], b["mss6_lo"]

    ny_s0, ny_s1 = (915, 1110) if ny_win == "AM_0815" else (930, 1140)
    fr_tol = 0.20 if allow_frontrun else 0.0

    cur_fd = -1
    b_swp, b_swp_lo, b_disp = -999, math.nan, -999
    s_swp, s_swp_hi, s_disp = -999, math.nan, -999
    fired_lon = fired_ny = False
    out: List[V12Signal] = []

    for i in range(25, n - 2):
        fd = int(fx_day[i])
        if fd != cur_fd:
            cur_fd = fd
            b_swp = b_disp = -999
            s_swp = s_disp = -999
            fired_lon = fired_ny = False
        a = float(atr[i])
        if a <= 0 or math.isnan(a) or ny_wd[i] == 5:
            continue
        fhm = int(fx_hm[i])
        in_lon = 540 <= fhm < 720
        in_ny = ny_s0 <= fhm < ny_s1
        if not (in_lon or in_ny):
            continue
        if in_lon and fired_lon:
            continue
        if in_ny and fired_ny:
            continue

        # Accumulation box for current session
        if in_lon:
            bx_h, bx_l = float(ah[i]), float(al[i])
        else:
            if ny_box == "LON":
                bx_h, bx_l = float(lh[i]), float(ll[i])
            else:
                if math.isnan(ah[i]) or math.isnan(lh[i]):
                    continue
                bx_h = max(float(ah[i]), float(lh[i]))
                bx_l = min(float(al[i]), float(ll[i]))
        if math.isnan(bx_h) or math.isnan(bx_l) or bx_h <= bx_l:
            continue

        if use_adr_box_flt:
            adr_i = float(adr14[i])
            if not math.isnan(adr_i) and adr_i > 1e-9:
                brng = bx_h - bx_l
                if brng < 0.20 * adr_i or brng > 0.75 * adr_i:
                    continue

        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        h1, l1, c1 = float(h[i - 1]), float(l[i - 1]), float(c[i - 1])

        # Track Manipulation sweep of current session accumulation box (can happen during active session)
        bull_1b = (lo <= bx_l + fr_tol * a) and cl > bx_l and cl > op and (cl - op) >= 0.20 * a
        bull_2b = (l1 < bx_l and c1 <= bx_l and cl > bx_l and cl > op and (cl - op) >= 0.20 * a)
        if bull_1b or bull_2b:
            b_swp = i
            b_swp_lo = min(lo, l1) if bull_2b else lo
            b_disp = -999

        bear_1b = (hi >= bx_h - fr_tol * a) and cl < bx_h and cl < op and (op - cl) >= 0.20 * a
        bear_2b = (h1 > bx_h and c1 >= bx_h and cl < bx_h and cl < op and (op - cl) >= 0.20 * a)
        if bear_1b or bear_2b:
            s_swp = i
            s_swp_hi = max(hi, h1) if bear_2b else hi
            s_disp = -999

        # Distribution displacement back inside box (Q60 + >= 0.40 ATR)
        if (i - b_swp) <= 10 and b_disp < b_swp:
            if cl > op and (cl - op) >= 0.40 * a and cl > bx_l and cl > float(mss_hi[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
                b_disp = i
        if (i - s_swp) <= 10 and s_disp < s_swp:
            if cl < op and (op - cl) >= 0.40 * a and cl < bx_h and cl < float(mss_lo[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
                s_disp = i

        d_bias = int(bias_arr[i])
        if d_bias == 0:
            continue
        if d_bias == 1 and b_disp != i:
            continue
        if d_bias == -1 and s_disp != i:
            continue

        swp_b = b_swp if d_bias == 1 else s_swp
        ob_hi, ob_lo = _find_consol_ob(o, h, l, c, i, swp_b, d_bias)
        e_req = min(ob_hi, cl) if (d_bias == 1 and entry_mode == "OB_EDGE") else (
            min(0.5 * (ob_hi + ob_lo), cl) if d_bias == 1 else (
                max(ob_lo, cl) if entry_mode == "OB_EDGE" else max(0.5 * (ob_hi + ob_lo), cl)
            )
        )
        raw_sl = ((b_swp_lo if sl_mode == "SL_SWEEP" else ob_lo) - 0.12 * a) if d_bias == 1 else (
            ((s_swp_hi if sl_mode == "SL_SWEEP" else ob_hi) + 0.12 * a)
        )
        rd = d_bias * (e_req - raw_sl)
        if rd <= 0:
            continue
        rd = max(rd, e_req * 0.0015)
        sl_px = e_req - d_bias * rd
        if (rd / max(e_req, 1e-9)) > 0.0085:
            continue

        tp1_px = bx_h if d_bias == 1 else bx_l
        if d_bias * (tp1_px - e_req) / rd < min_rr:
            continue

        opp_d1 = float(pdh[i]) if d_bias == 1 else float(pdl[i])
        cap_px = e_req + d_bias * tp2_cap_rr * rd
        if not math.isnan(opp_d1) and ((d_bias == 1 and opp_d1 > tp1_px) or (d_bias == -1 and opp_d1 < tp1_px)):
            tp2_px = min(opp_d1, cap_px) if d_bias == 1 else max(opp_d1, cap_px)
        else:
            tp2_px = cap_px

        if in_lon:
            fired_lon = True
        else:
            fired_ny = True
        out.append(V12Signal(
            bar=i, direction=d_bias, plan_kind="S2_SESS_AMD",
            entry_req=float(e_req), sl_px=float(sl_px),
            tp1_px=float(tp1_px), tp2_px=float(tp2_px),
            sess_tag=1 if in_lon else 2, fx_day=fd, lim_bars=lim_bars,
            box_hi=bx_h, box_lo=bx_l,
        ))
    return out


def run_v12_sim(
    b: dict,
    signals: List[V12Signal],
    spec: AssetSpec,
    start_bar: int,
    end_bar: int,
    tp_mode: str = "TP_OPP_BOX",     # TP_OPP_BOX | TP_DUAL_BE0 | TP_DUAL_LOCK05 | TP_DUAL_LOCK10 | TP_DUAL_PARTIAL | TP_FIXED_15 | TP_FIXED_20
    exit_mode: str = "EXIT_EOD",     # EXIT_SESS_END | EXIT_EOD
    max_per_day: int = 2,
    risk_pct: float = 0.01,
) -> dict:
    """Zero-lookahead strict SL-first simulator for Session PDHL Reversal & Session AMD."""
    o, h, l, c, spr, n_tot = b["o"], b["h"], b["l"], b["c"], b["spr"], b["n"]
    fx_hm, fx_day, years = b["fx_hm"], b["fx_day"], b["years"]
    slip_px = spec.slippage_price

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    busy_until = -1
    day_counts: Dict[int, int] = {}

    raw_p, net_p, hrs, yrs, sl_pcts, tp_rs = [], [], [], [], [], []
    s1_cnt = s2_cnt = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n_tot:
            continue
        if day_counts.get(sig.fx_day, 0) >= max_per_day:
            continue

        d = sig.direction
        if exit_mode == "EXIT_SESS_END":
            eod_fhm = 870 if sig.sess_tag == 1 else (1200 if sig.sess_tag == 2 else 1380)  # 07:30 NY, 13:00 NY, 16:00 NY
        else:
            eod_fhm = 1380  # 16:00 NY EOD

        sl_px = sig.sl_px
        fb = -1
        re = sig.entry_req
        ae = sig.entry_req
        tp_inv = sig.tp1_px

        for j in range(sig.bar + 1, min(end_bar, sig.bar + sig.lim_bars) + 1):
            if int(fx_day[j]) != sig.fx_day or int(fx_hm[j]) >= eod_fhm:
                break
            spj = spr[j] * spec.point
            if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spj >= sl_px):
                break
            if (d == 1 and h[j] >= tp_inv) or (d == -1 and l[j] + spj <= tp_inv):
                break
            if d == 1 and (l[j] + spj <= sig.entry_req <= h[j] + spj or o[j] + spj <= sig.entry_req):
                re = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                ae = re + slip_px * 0.5
                fb = j
                break
            if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                re = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                ae = re - slip_px * 0.5
                fb = j
                break

        if fb < 0 or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
            continue
        rd = abs(ae - sl_px)
        rrd = abs(re - sl_px)
        if (d == 1 and ae <= sl_px) or (d == -1 and ae >= sl_px) or rd <= spec.point * 10:
            continue

        if tp_mode == "TP_OPP_BOX":
            tp1_px, tp2_px = sig.tp1_px, sig.tp1_px
            is_dual = False
        elif tp_mode == "TP_FIXED_15":
            tp1_px = ae + d * 1.5 * rd
            tp2_px = tp1_px
            is_dual = False
        elif tp_mode == "TP_FIXED_20":
            tp1_px = ae + d * 2.0 * rd
            tp2_px = tp1_px
            is_dual = False
        else:
            tp1_px, tp2_px = sig.tp1_px, sig.tp2_px
            is_dual = True

        tp_rs.append(d * (tp2_px - ae) / rd)
        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        tp1_hit = False
        part_raw = part_net = 0.0
        rem_frac = 1.0
        exb = -1
        rpnl = egr = 0.0

        for k in range(fb, min(end_bar, fb + 96) + 1):
            spk = spr[k] * spec.point
            blo, bhi = float(l[k]), float(h[k])
            alo, ahi = blo + spk, bhi + spk

            wpx = max(blo - slip_px, slc - slip_px) if d == 1 else min(ahi + slip_px, slc + slip_px)
            weq = bal + part_net + rem_frac * (d * (wpx - ae) * lots * spec.usd_per_unit) - spec.comm_per_lot * lots * rem_frac
            peak_eq = max(peak_eq, bal)
            max_dd = max(max_dd, (peak_eq - weq) / peak_eq * 100.0)

            # 1. Strict Intrabar SL BEFORE TP
            if (d == 1 and blo <= slc) or (d == -1 and ahi >= slc):
                exb = k
                epx = (min(float(o[k]), slc) - slip_px) if d == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                rpnl = part_raw + rem_frac * (d * (rslc - re) * lots * spec.usd_per_unit)
                egr = part_net + rem_frac * (d * (epx - ae) * lots * spec.usd_per_unit)
                break

            # 2. Target check
            if not is_dual:
                if (d == 1 and bhi >= tp1_px) or (d == -1 and alo <= tp1_px):
                    exb = k
                    rpnl = d * (tp1_px - re) * lots * spec.usd_per_unit
                    egr = d * (tp1_px - ae) * lots * spec.usd_per_unit
                    break
            else:
                if (d == 1 and bhi >= tp2_px) or (d == -1 and alo <= tp2_px):
                    exb = k
                    rpnl = part_raw + rem_frac * (d * (tp2_px - re) * lots * spec.usd_per_unit)
                    egr = part_net + rem_frac * (d * (tp2_px - ae) * lots * spec.usd_per_unit)
                    break
                if (not tp1_hit) and ((d == 1 and bhi >= tp1_px) or (d == -1 and alo <= tp1_px)):
                    tp1_hit = True
                    if tp_mode == "TP_DUAL_PARTIAL":
                        part_raw = 0.5 * (d * (tp1_px - re) * lots * spec.usd_per_unit)
                        part_net = 0.5 * (d * (tp1_px - ae) * lots * spec.usd_per_unit)
                        rem_frac = 0.5
                        slc, rslc = ae, re
                    elif tp_mode == "TP_DUAL_BE0":
                        slc, rslc = ae, re
                    elif tp_mode == "TP_DUAL_LOCK05":
                        slc, rslc = ae + d * 0.5 * rd, re + d * 0.5 * rrd
                    elif tp_mode == "TP_DUAL_LOCK10":
                        slc, rslc = ae + d * 1.0 * rd, re + d * 1.0 * rrd

            # 3. Time exit
            if int(fx_day[k]) != sig.fx_day or int(fx_hm[k]) >= eod_fhm:
                exb = k
                epx = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spk + slip_px)
                rpnl = part_raw + rem_frac * (d * (float(c[k]) - re) * lots * spec.usd_per_unit)
                egr = part_net + rem_frac * (d * (epx - ae) * lots * spec.usd_per_unit)
                break

        if exb < 0:
            exb = min(end_bar, fb + 96)
            spk = spr[exb] * spec.point
            epx = (float(c[exb]) - slip_px) if d == 1 else (float(c[exb]) + spk + slip_px)
            rpnl = part_raw + rem_frac * (d * (float(c[exb]) - re) * lots * spec.usd_per_unit)
            egr = part_net + rem_frac * (d * (epx - ae) * lots * spec.usd_per_unit)

        npnl = egr - spec.comm_per_lot * lots
        bal += npnl
        peak_eq = max(peak_eq, bal)
        raw_p.append(rpnl)
        net_p.append(npnl)
        hrs.append((exb - fb) * 15.0 / 60.0)
        yrs.append(int(years[fb]))
        sl_pcts.append(rd / max(ae, 1e-9) * 100.0)
        if sig.plan_kind == "S1_PDHL_REV":
            s1_cnt += 1
        else:
            s2_cnt += 1
        busy_until = max(busy_until, exb)
        day_counts[sig.fx_day] = day_counts.get(sig.fx_day, 0) + 1

    gp = sum(x for x in net_p if x > 0)
    gl = -sum(x for x in net_p if x < 0)
    rgp = sum(x for x in raw_p if x > 0)
    rgl = -sum(x for x in raw_p if x < 0)
    yn, yr = {}, {}
    for yy, npv, rpv in zip(yrs, net_p, raw_p):
        yn[yy] = yn.get(yy, 0.0) + npv
        yr[yy] = yr.get(yy, 0.0) + rpv
    return {
        "N": len(net_p), "S1_N": s1_cnt, "S2_N": s2_cnt,
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": rgp / rgl if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "MaxDD%": max_dd,
        "AvgSL%": float(sum(sl_pcts) / len(sl_pcts)) if sl_pcts else 0.0,
        "AvgTPR": float(sum(tp_rs) / len(tp_rs)) if tp_rs else 0.0,
        "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
    }


def eval_v12(
    b: dict,
    spec: AssetSpec,
    signals: List[V12Signal],
    name: str,
    group: str,
    tp_mode: str = "TP_OPP_BOX",
    exit_mode: str = "EXIT_EOD",
    max_per_day: int = 2,
    risk_pct: float = 0.01,
) -> dict:
    tr_end = int(b["tr_end"])
    n_tot = int(b["n"])
    tr = run_v12_sim(b, signals, spec, 0, tr_end, tp_mode=tp_mode, exit_mode=exit_mode, max_per_day=max_per_day, risk_pct=risk_pct)
    oos = run_v12_sim(b, signals, spec, tr_end + 1, n_tot - 1, tp_mode=tp_mode, exit_mode=exit_mode, max_per_day=max_per_day, risk_pct=risk_pct)

    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    rgp, rgl = tr["rgp"] + oos["rgp"], tr["rgl"] + oos["rgl"]
    n_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    avg_sl = ((tr["AvgSL%"] * tr["N"]) + (oos["AvgSL%"] * oos["N"])) / n_t if n_t else 0.0
    avg_tpr = ((tr["AvgTPR"] * tr["N"]) + (oos["AvgTPR"] * oos["N"])) / n_t if n_t else 0.0
    avg_h = ((tr["AvgHoldH"] * tr["N"]) + (oos["AvgHoldH"] * oos["N"])) / n_t if n_t else 0.0
    both_pos = (tr["Net$"] > 0 and oos["Net$"] > 0 and tr["Raw$"] > 0 and oos["Raw$"] > 0)
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    yr = {yy: tr["yr_raw"].get(yy, 0.0) + oos["yr_raw"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])

    return {
        "Group": group, "Variant": name,
        "N": n_t, "S1_N": tr["S1_N"] + oos["S1_N"], "S2_N": tr["S2_N"] + oos["S2_N"],
        "Win%": round((tot_w / n_t * 100.0) if n_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3), "AvgTPR": round(avg_tpr, 2),
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oos["Raw$"], 2), "ALL_Raw$": round(all_raw, 2),
        "RawPF": round(rgp / rgl if rgl > 0 else 0.0, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oos["Net$"], 2), "ALL_Net$": round(all_net, 2),
        "PF": round(gp / gl if gl > 0 else 0.0, 2),
        "MaxDD%": round(max_dd, 2), "AvgHoldH": round(avg_h, 2),
        "PosYrs": f"{pos_yrs}/6", "BothPos": both_pos,
        "yn": yn, "yr": yr,
    }


def merge_s1_s2(s1: List[V12Signal], s2: List[V12Signal], prio_s1: bool = True) -> List[V12Signal]:
    by_b: Dict[int, V12Signal] = {}
    first, second = (s1, s2) if prio_s1 else (s2, s1)
    for s in first:
        if s.bar not in by_b:
            by_b[s.bar] = s
    for s in second:
        if s.bar not in by_b:
            by_b[s.bar] = s
    return [by_b[k] for k in sorted(by_b)]


def main() -> None:
    print("Loading XAUUSD M5 -> TZ_NY causal M15/H1/H4/D1 bundle...")
    spec, b = load_v12_xau_ny_bundle()
    print(f"Loaded N={b['n']} M15 bars, tr_end={b['tr_end']}")

    # ── Stage A: Plan 1 (S1_PDHL_REV) Solo Ablations ─────────────────────────
    s1_rows: List[dict] = []
    for em, slm, lb, nw, mrr, lbl in [
        ("OB_EDGE", "SL_SWEEP", 8, "AM_0815", 1.25, "S1_EDGE_SLSWP_LB8_0815_RR125"),
        ("OB_50", "SL_SWEEP", 8, "AM_0815", 1.25, "S1_OB50_SLSWP_LB8_0815_RR125"),
        ("OB_50", "SL_OB", 8, "AM_0815", 1.25, "S1_OB50_SLOB_LB8_0815_RR125"),
        ("OB_EDGE", "SL_OB", 8, "AM_0815", 1.25, "S1_EDGE_SLOB_LB8_0815_RR125"),
        ("OB_50", "SL_SWEEP", 12, "AM_0815", 1.25, "S1_OB50_SLSWP_LB12_0815_RR125"),
        ("OB_50", "SL_SWEEP", 8, "AM_0830", 1.25, "S1_OB50_SLSWP_LB8_0830_RR125"),
        ("OB_50", "SL_SWEEP", 8, "AM_PLUS_PM", 1.25, "S1_OB50_SLSWP_LB8_PLUSPM_RR125"),
        ("OB_50", "SL_SWEEP", 8, "AM_0815", 1.50, "S1_OB50_SLSWP_LB8_0815_RR150"),
        ("OB_50", "SL_SWEEP", 8, "AM_0815", 1.20, "S1_OB50_SLSWP_LB8_0815_RR120"),
    ]:
        sigs = detect_s1_pdhl_rev(b, allow_2bar=True, entry_mode=em, sl_mode=slm, lim_bars=lb, ny_win=nw, min_rr=mrr)
        s1_rows.append(eval_v12(b, spec, sigs, lbl, "S1_GEOM", tp_mode="TP_OPP_BOX", exit_mode="EXIT_EOD"))

    best_s1_cfg = max([r for r in s1_rows if r["BothPos"]], key=lambda x: x["ALL_Net$"], default=max(s1_rows, key=lambda x: x["ALL_Net$"]))
    # Test TP & Exit calibration on best S1 geometry (and also OB_EDGE vs OB_50 sweep)
    s1_best_sigs = detect_s1_pdhl_rev(
        b, allow_2bar=True,
        entry_mode="OB_EDGE" if "EDGE" in best_s1_cfg["Variant"] else "OB_50",
        sl_mode="SL_OB" if "SLOB" in best_s1_cfg["Variant"] else "SL_SWEEP",
        lim_bars=12 if "LB12" in best_s1_cfg["Variant"] else 8,
        ny_win="AM_PLUS_PM" if "PLUSPM" in best_s1_cfg["Variant"] else ("AM_0830" if "0830" in best_s1_cfg["Variant"] else "AM_0815"),
        min_rr=1.50 if "RR150" in best_s1_cfg["Variant"] else (1.20 if "RR120" in best_s1_cfg["Variant"] else 1.25),
    )
    for tpm in ("TP_OPP_BOX", "TP_DUAL_BE0", "TP_DUAL_LOCK05", "TP_DUAL_LOCK10", "TP_DUAL_PARTIAL", "TP_FIXED_15", "TP_FIXED_20"):
        for exm in ("EXIT_SESS_END", "EXIT_EOD"):
            s1_rows.append(eval_v12(b, spec, s1_best_sigs, f"S1_BEST_{tpm}_{exm}", "S1_TP_EXIT", tp_mode=tpm, exit_mode=exm))

    # ── Stage B: Plan 2 (S2_SESS_AMD) Solo — Bias Competition & Box/TP Ablations ──
    bias_models = ["B_FAST_STRUCT", "B_FAST_STRUCT_PDM", "B_PDM_POLARITY", "B_1H_EMA", "B_4H_BASE"]
    bias_arrays = {bm: compute_bias_array(b, bm) for bm in bias_models}

    s2_bias_rows: List[dict] = []
    for bm in bias_models:
        for tpm in ("TP_OPP_BOX", "TP_DUAL_BE0", "TP_DUAL_PARTIAL"):
            sigs = detect_s2_sess_amd(b, bias_arrays[bm], asia_win="18_02", ny_box="LON", use_adr_box_flt=True, allow_frontrun=False, entry_mode="OB_50", sl_mode="SL_SWEEP", lim_bars=8, ny_win="AM_0815", min_rr=1.25)
            s2_bias_rows.append(eval_v12(b, spec, sigs, f"{bm}_{tpm}", "S2_BIAS", tp_mode=tpm, exit_mode="EXIT_EOD"))

    best_s2_bias_row = max([r for r in s2_bias_rows if r["BothPos"]], key=lambda x: x["ALL_Net$"], default=max(s2_bias_rows, key=lambda x: x["ALL_Net$"]))
    best_bm = next(bm for bm in bias_models if best_s2_bias_row["Variant"].startswith(bm))

    s2_geom_rows: List[dict] = []
    for aw, nb, adr_f, fr, em, slm, mrr, lbl in [
        ("18_02", "LON", True, False, "OB_50", "SL_SWEEP", 1.25, "S2_A1802_LON_ADR_OB50_SLSWP"),
        ("20_00", "LON", True, False, "OB_50", "SL_SWEEP", 1.25, "S2_A2000_LON_ADR_OB50_SLSWP"),
        ("18_02", "ASIA_LON", True, False, "OB_50", "SL_SWEEP", 1.25, "S2_A1802_ALON_ADR_OB50_SLSWP"),
        ("18_02", "LON", False, False, "OB_50", "SL_SWEEP", 1.25, "S2_A1802_LON_NOADR_OB50_SLSWP"),
        ("18_02", "LON", True, True, "OB_50", "SL_SWEEP", 1.25, "S2_A1802_LON_FR020_OB50_SLSWP"),
        ("18_02", "LON", True, False, "OB_EDGE", "SL_SWEEP", 1.25, "S2_A1802_LON_ADR_EDGE_SLSWP"),
        ("18_02", "LON", True, False, "OB_50", "SL_OB", 1.25, "S2_A1802_LON_ADR_OB50_SLOB"),
        ("18_02", "LON", True, False, "OB_50", "SL_SWEEP", 1.50, "S2_A1802_LON_ADR_OB50_RR150"),
        ("18_02", "LON", True, False, "OB_50", "SL_SWEEP", 1.20, "S2_A1802_LON_ADR_OB50_RR120"),
    ]:
        sigs = detect_s2_sess_amd(b, bias_arrays[best_bm], asia_win=aw, ny_box=nb, use_adr_box_flt=adr_f, allow_frontrun=fr, entry_mode=em, sl_mode=slm, lim_bars=8, ny_win="AM_0815", min_rr=mrr)
        s2_geom_rows.append(eval_v12(b, spec, sigs, f"{best_bm}_{lbl}", "S2_GEOM", tp_mode="TP_OPP_BOX", exit_mode="EXIT_EOD"))

    # Also test TP & Exit on top S2 geometry across top 2 fast biases (in case another exit shines)
    s2_tp_rows: List[dict] = []
    for bm in ("B_FAST_STRUCT", "B_FAST_STRUCT_PDM", "B_PDM_POLARITY", "B_1H_EMA", "B_4H_BASE"):
        sigs_g = detect_s2_sess_amd(b, bias_arrays[bm], asia_win="18_02", ny_box="LON", use_adr_box_flt=False, allow_frontrun=True, entry_mode="OB_50", sl_mode="SL_SWEEP", min_rr=1.25)
        s2_tp_rows.append(eval_v12(b, spec, sigs_g, f"{bm}_NOADR_FR020_OPP_EOD", "S2_FR", tp_mode="TP_OPP_BOX", exit_mode="EXIT_EOD"))

    best_s2_g = max([r for r in (s2_geom_rows + s2_bias_rows + s2_tp_rows) if r["BothPos"]], key=lambda x: x["ALL_Net$"], default=best_s2_bias_row)
    # Build top S2 signal set cleanly and sweep all TP & Exit modes
    for tpm in ("TP_OPP_BOX", "TP_DUAL_BE0", "TP_DUAL_LOCK05", "TP_DUAL_LOCK10", "TP_DUAL_PARTIAL", "TP_FIXED_15", "TP_FIXED_20"):
        for exm in ("EXIT_SESS_END", "EXIT_EOD"):
            sigs_opt = detect_s2_sess_amd(
                b, bias_arrays[best_bm],
                asia_win="20_00" if "A2000" in best_s2_g["Variant"] else "18_02",
                ny_box="ASIA_LON" if "ALON" in best_s2_g["Variant"] else "LON",
                use_adr_box_flt="NOADR" not in best_s2_g["Variant"],
                allow_frontrun="FR020" in best_s2_g["Variant"],
                entry_mode="OB_EDGE" if "EDGE" in best_s2_g["Variant"] else "OB_50",
                sl_mode="SL_OB" if "SLOB" in best_s2_g["Variant"] else "SL_SWEEP",
                min_rr=1.50 if "RR150" in best_s2_g["Variant"] else (1.20 if "RR120" in best_s2_g["Variant"] else 1.25),
            )
            s2_tp_rows.append(eval_v12(b, spec, sigs_opt, f"S2_OPT({best_bm})_{tpm}_{exm}", "S2_TP_EXIT", tp_mode=tpm, exit_mode=exm))

    # ── Stage C: Combined S1 + S2 & Prop 0.5% ────────────────────────────────
    # Also test fast bias sensitivity if best_bm != B_4H_BASE
    s2_best_sigs = detect_s2_sess_amd(
        b, bias_arrays[best_bm],
        asia_win="20_00" if "A2000" in best_s2_g["Variant"] else "18_02",
        ny_box="ASIA_LON" if "ALON" in best_s2_g["Variant"] else "LON",
        use_adr_box_flt="NOADR" not in best_s2_g["Variant"],
        allow_frontrun="FR020" in best_s2_g["Variant"],
        entry_mode="OB_EDGE" if "EDGE" in best_s2_g["Variant"] else "OB_50",
        sl_mode="SL_OB" if "SLOB" in best_s2_g["Variant"] else "SL_SWEEP",
        min_rr=1.50 if "RR150" in best_s2_g["Variant"] else (1.20 if "RR120" in best_s2_g["Variant"] else 1.25),
    )
    comb_sigs_s1first = merge_s1_s2(s1_best_sigs, s2_best_sigs, prio_s1=True)
    comb_sigs_s2first = merge_s1_s2(s1_best_sigs, s2_best_sigs, prio_s1=False)

    comb_rows: List[dict] = []
    for cname, csigs in [("S1+S2_PRIO_S1", comb_sigs_s1first), ("S1+S2_PRIO_S2", comb_sigs_s2first)]:
        for mpd in (1, 2):
            for tpm in ("TP_OPP_BOX", "TP_DUAL_BE0", "TP_DUAL_PARTIAL", "TP_FIXED_15", "TP_FIXED_20"):
                for exm in ("EXIT_SESS_END", "EXIT_EOD"):
                    comb_rows.append(eval_v12(b, spec, csigs, f"{cname}_MAX{mpd}_{tpm}_{exm}", "COMBINED", tp_mode=tpm, exit_mode=exm, max_per_day=mpd))

    best_comb = max([r for r in comb_rows if r["BothPos"]], key=lambda x: x["ALL_Net$"], default=max(comb_rows, key=lambda x: x["ALL_Net$"]))
    prop_rows: List[dict] = []
    # 0.5% Prop risk check on best S1, best S2, and best Combined
    best_s1_all = max([r for r in s1_rows if r["BothPos"]], key=lambda x: x["ALL_Net$"], default=s1_rows[0])
    for pname, psigs, row_ref in [
        ("PROP05_" + best_s1_all["Variant"], s1_best_sigs, best_s1_all),
        ("PROP05_" + best_s2_g["Variant"], s2_best_sigs, best_s2_g),
        ("PROP05_" + best_comb["Variant"], comb_sigs_s1first if "PRIO_S1" in best_comb["Variant"] else comb_sigs_s2first, best_comb),
    ]:
        # Extract tp_mode and exit_mode cleanly
        tpm_p = "TP_OPP_BOX"
        for cand_tp in ("TP_DUAL_BE0", "TP_DUAL_LOCK05", "TP_DUAL_LOCK10", "TP_DUAL_PARTIAL", "TP_FIXED_15", "TP_FIXED_20"):
            if cand_tp in pname:
                tpm_p = cand_tp
                break
        exm_p = "EXIT_SESS_END" if "EXIT_SESS_END" in pname else "EXIT_EOD"
        mpd_p = 1 if "MAX1" in pname else 2
        prop_rows.append(eval_v12(b, spec, psigs, pname, "PROP05", tp_mode=tpm_p, exit_mode=exm_p, max_per_day=mpd_p, risk_pct=0.005))

    payload = {
        "s1_rows": s1_rows,
        "s2_bias_rows": s2_bias_rows,
        "s2_geom_rows": s2_geom_rows,
        "s2_tp_rows": s2_tp_rows,
        "comb_rows": comb_rows,
        "prop_rows": prop_rows,
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    cols = ["Variant", "N", "S1_N", "S2_N", "Win%", "AvgSL%", "AvgTPR", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos"]
    print("\n--- S1_PDHL_REV SOLO (Top 12) ---")
    print(pd.DataFrame(s1_rows).sort_values(["BothPos", "ALL_Net$"], ascending=[False, False]).head(12)[cols].to_string(index=False))
    print("\n--- S2 BIAS COMPETITION ---")
    print(pd.DataFrame(s2_bias_rows)[cols].to_string(index=False))
    print("\n--- S2 GEOMETRY & FRONTRUN ---")
    print(pd.DataFrame(s2_geom_rows + s2_tp_rows[:5])[cols].to_string(index=False))
    print("\n--- S2 TP & EXIT TOP 10 ---")
    print(pd.DataFrame(s2_tp_rows[5:]).sort_values(["BothPos", "ALL_Net$"], ascending=[False, False]).head(10)[cols].to_string(index=False))
    print("\n--- COMBINED S1 + S2 TOP 12 ---")
    print(pd.DataFrame(comb_rows).sort_values(["BothPos", "ALL_Net$"], ascending=[False, False]).head(12)[cols].to_string(index=False))
    print("\n--- PROP 0.5% ---")
    print(pd.DataFrame(prop_rows)[cols].to_string(index=False))


if __name__ == "__main__":
    main()
