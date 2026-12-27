# Tarih / Saat: 2026-12-18 23:32 (+03:00)
"""
V13 XAU Core Pro V2 — Day-Trade Sıklık Artırma & Konsolidasyon Korumalı Araştırma
- Taban: SMC_XAU_Core_Pro_V1 (C1 + C2, BIAS_1H_MID, G_RVOL, SL_BAR+ATR12, LOCK15_3R)
- Bölüm 1: C1 limit buffer varyantları (C1_BASE, C1_BUF_015, C1_BUF_025, C1_FVG_PRIO)
- Bölüm 2: 3 yeni izole modül:
  * M2A_LON_PULL_FVG (02:30-07:30 NY Trend Pullback)
  * M2B_LON_SWEEP_GO (02:30-07:30 NY İç Likidite Süpürmesi + Devam)
  * M3_NYAM_LON_CONT -> M3A_LONHL_BO & M3B_NYAM_PULL (08:15-11:30 NY)
- Bölüm 3: Çıkış yarışı, günlük/seans limitleri, 2-stop günlük kilit & Aralık 2026 teşhisi
- Sert Kabul Kapısı:
  * Solo: BothPos (TR & OOS Raw/Net > 0) VE PF >= 1.25
  * Portföy: 6/6 pozitif yıl (2021-2026), PF >= 1.40, %0.5 riskte MaxDD <= 7.5%, AvgSL <= 0.30%
"""

from __future__ import annotations

import itertools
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

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, compute_wilder_atr, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from quant_eda_xau_nq import load_instrument_ny  # noqa: E402
from v12_xau_core_research import _clamp_sl, compute_fast_bias  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v13_xau_core_v2_report.md"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


@dataclass
class V2Signal:
    bar: int
    direction: int
    setup: str
    sess: str            # "LON" | "NYAM"
    entry_req: float
    is_limit: bool
    sl_px: float
    fx_day: int
    lim_bars: int = 10
    note: str = ""


def enrich_v2_features(d: dict) -> dict:
    """Add strictly causal V2 features (London 02:00-08:00, Asia broken in London, 1H ATR/slope, M15 swings)."""
    n = d["n"]
    ny_ts = d["ny_ts"]
    o, h, l, c = d["o"], d["h"], d["l"], d["c"]
    fx_hm, fx_day = d["fx_hm"], d["fx_day"]
    ah, al = d["asia_h"], d["asia_l"]

    # 1. London 02:00-08:00 NY (fx_hm 540..900) finalized strictly for fx_hm >= 900
    lon8_h = np.full(n, np.nan, dtype=np.float64)
    lon8_l = np.full(n, np.nan, dtype=np.float64)
    asia_brk_lon_bull = np.zeros(n, dtype=bool)
    asia_brk_lon_bear = np.zeros(n, dtype=bool)

    cur_fd = -1
    lh8 = ll8 = flh8 = fll8 = math.nan
    brk_bull = brk_bear = False

    for i in range(n):
        fd = int(fx_day[i])
        fhm = int(fx_hm[i])
        hi, lo, cl = float(h[i]), float(l[i]), float(c[i])
        if fd != cur_fd:
            cur_fd = fd
            lh8 = ll8 = flh8 = fll8 = math.nan
            brk_bull = brk_bear = False

        if 540 <= fhm < 900:
            lh8 = hi if math.isnan(lh8) else max(lh8, hi)
            ll8 = lo if math.isnan(ll8) else min(ll8, lo)
            if not math.isnan(ah[i]) and cl > float(ah[i]):
                brk_bull = True
            if not math.isnan(al[i]) and cl < float(al[i]):
                brk_bear = True
        if fhm >= 900 and not math.isnan(lh8):
            flh8, fll8 = lh8, ll8

        lon8_h[i] = flh8
        lon8_l[i] = fll8
        asia_brk_lon_bull[i] = brk_bull
        asia_brk_lon_bear[i] = brk_bear

    # 2. Causal 1H ATR(14) & EMA20 slope (lag 3 closed 1H bars) from m15
    m15_df = pd.DataFrame({"ny_ts": ny_ts, "open": o, "high": h, "low": l, "close": c})
    h1 = (
        m15_df.set_index("ny_ts")
        .resample("60min", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    h1["h1_close_ts"] = h1["ny_ts"] + pd.Timedelta(hours=1)
    h1_c_s = h1["close"].astype(np.float64)
    h1["h1_atr14"] = compute_wilder_atr(h1["high"], h1["low"], h1["close"], 14)
    h1["h1_e20_s"] = h1_c_s.ewm(span=20, adjust=False).mean()
    h1["h1_e50_s"] = h1_c_s.ewm(span=50, adjust=False).mean()
    h1["h1_e20_prev"] = h1["h1_e20_s"].shift(3)

    merged = pd.merge_asof(
        pd.DataFrame({"ny_ts": ny_ts}).sort_values("ny_ts"),
        h1[["h1_close_ts", "h1_atr14", "h1_e20_prev"]].sort_values("h1_close_ts"),
        left_on="ny_ts",
        right_on="h1_close_ts",
        direction="backward",
    )

    # 3. Causal M15 swing highs/lows (shifted 1)
    hs, ls = pd.Series(h), pd.Series(l)
    d = dict(d)
    d["lon8_h"] = lon8_h
    d["lon8_l"] = lon8_l
    d["asia_brk_lon_bull"] = asia_brk_lon_bull
    d["asia_brk_lon_bear"] = asia_brk_lon_bear
    d["h1_atr14"] = merged["h1_atr14"].values.astype(np.float64)
    d["h1_e20_prev"] = merged["h1_e20_prev"].values.astype(np.float64)
    d["sw_hi4"] = hs.shift(1).rolling(4).max().values.astype(np.float64)
    d["sw_lo4"] = ls.shift(1).rolling(4).min().values.astype(np.float64)
    d["sw_hi6"] = hs.shift(1).rolling(6).max().values.astype(np.float64)
    d["sw_lo6"] = ls.shift(1).rolling(6).min().values.astype(np.float64)
    d["sw_hi8"] = hs.shift(1).rolling(8).max().values.astype(np.float64)
    d["sw_lo8"] = ls.shift(1).rolling(8).min().values.astype(np.float64)
    d["weeks_span"] = float((ny_ts.iloc[-1] - ny_ts.iloc[0]).total_seconds() / (7.0 * 86400.0))
    return d


def _pass_gate_v2(d: dict, i: int, bd: int, gate: str) -> bool:
    rv = float(d["rvol20"][i]) if not math.isnan(d["rvol20"][i]) else 1.0
    kr = float(d["ker10"][i]) if not math.isnan(d["ker10"][i]) else 0.5
    if gate == "G_NONE":
        return True
    if rv < 0.90:
        return False
    if gate == "G_RVOL":
        return True
    if gate == "G_RVOL_KER":
        return kr >= 0.20
    e20, e50 = d["h1_e20"][i], d["h1_e50"][i]
    h1a, e20p = d["h1_atr14"][i], d["h1_e20_prev"][i]
    h1_ok = (
        not math.isnan(e20)
        and not math.isnan(e50)
        and not math.isnan(h1a)
        and h1a > 0
        and not math.isnan(e20p)
        and abs(float(e20) - float(e50)) >= 0.15 * float(h1a)
        and (float(e20) - float(e20p)) * bd > 0
    )
    if gate == "G_RVOL_H1SP":
        return h1_ok
    if gate == "G_RVOL_KER_H1SP":
        return (kr >= 0.20) and h1_ok
    return True


def _last_opp_ob_edge(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, i: int, bd: int) -> Optional[float]:
    for j in range(i - 1, max(0, i - 6), -1):
        if bd == 1 and float(c[j]) < float(o[j]):
            return float(h[j])
        if bd == -1 and float(c[j]) > float(o[j]):
            return float(l[j])
    return None


def _sl_from_mode(e_req: float, h: np.ndarray, l: np.ndarray, i: int, a: float, bd: int, sl_mode: str, min_pct: float, max_pct: float) -> Optional[float]:
    if sl_mode == "SL_BAR":
        raw_sl = (float(l[i]) - 0.15 * a) if bd == 1 else (float(h[i]) + 0.15 * a)
    elif sl_mode == "SL_SWING3":
        raw_sl = (float(np.min(l[i - 2:i + 1])) - 0.15 * a) if bd == 1 else (float(np.max(h[i - 2:i + 1])) + 0.15 * a)
    elif sl_mode == "SL_SWEEP2":
        raw_sl = (float(min(l[i], l[i - 1])) - 0.15 * a) if bd == 1 else (float(max(h[i], h[i - 1])) + 0.15 * a)
    else:  # SL_ATR12
        raw_sl = e_req - bd * 1.20 * a
    return _clamp_sl(e_req, raw_sl, bd, min_pct=min_pct, max_pct=max_pct)


# ── Section 1: C1 (NY AM Asia BO) + C2 (London PDHL Acc) ─────────────────────────────────────────
def detect_c1_v2(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    entry_mode: str = "C1_BASE",   # C1_BASE | C1_BUF_015 | C1_BUF_025 | C1_FVG_PRIO
    sl_mode: str = "SL_BAR",
    lim_bars: int = 10,
) -> List[V2Signal]:
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    ah, al = d["asia_h"], d["asia_l"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (915 <= fx_hm[i] < 1110):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(ah[i]) or math.isnan(al[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig, lvl = False, math.nan
        if bd == 1 and cl > op and cl > float(ah[i]) and c1 <= float(ah[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig, lvl = True, float(ah[i])
        elif bd == -1 and cl < op and cl < float(al[i]) and c1 >= float(al[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig, lvl = True, float(al[i])
        if not trig:
            continue

        fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
        has_fvg25 = fvg_sz >= 0.25 * a
        has_fvg20 = fvg_sz >= 0.20 * a
        fvg_edge = min(lo, cl) if bd == 1 else max(hi, cl)

        if entry_mode == "C1_BASE":
            e_req = fvg_edge if has_fvg25 else lvl
            note = "FVG" if has_fvg25 else "LVL"
        elif entry_mode == "C1_BUF_015":
            buf = lvl + bd * 0.15 * a
            e_req = min(buf, cl - 0.05 * a) if bd == 1 else max(buf, cl + 0.05 * a)
            note = "BUF015"
        elif entry_mode == "C1_BUF_025":
            buf = lvl + bd * 0.25 * a
            e_req = min(buf, cl - 0.05 * a) if bd == 1 else max(buf, cl + 0.05 * a)
            note = "BUF025"
        else:  # C1_FVG_PRIO
            if has_fvg20:
                e_req = fvg_edge
                note = "FVG20"
            else:
                buf = lvl + bd * 0.15 * a
                e_req = min(buf, cl - 0.05 * a) if bd == 1 else max(buf, cl + 0.05 * a)
                note = "BUF015"

        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, sl_mode, 0.0018, 0.0060)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="C1_ASIA_BO", sess="NYAM", entry_req=e_req, is_limit=True, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note=note))
    return out


def detect_c2_v2(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    sl_mode: str = "SL_ATR12",
    lim_bars: int = 10,
) -> List[V2Signal]:
    """Exact V1 C2: London 02:00-06:00 NY PDH/PDL Breakout + FVG Edge (SL_ATR12)."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    pdh, pdl = d["pdh"], d["pdl"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (540 <= fx_hm[i] < 780):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(pdh[i]) or math.isnan(pdl[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig = False
        if bd == 1 and cl > op and cl > float(pdh[i]) and c1 <= float(pdh[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig = True
        elif bd == -1 and cl < op and cl < float(pdl[i]) and c1 >= float(pdl[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig = True
        if not trig:
            continue

        has_fvg = ((lo - float(h[i - 2])) >= 0.25 * a) if bd == 1 else ((float(l[i - 2]) - hi) >= 0.25 * a)
        if not has_fvg:
            continue
        e_req = min(lo, cl) if bd == 1 else max(hi, cl)
        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, sl_mode, 0.0018, 0.0060)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="C2_LON_PDHL", sess="LON", entry_req=e_req, is_limit=True, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note="FVG"))
    return out


# ── Section 2: 3 New Isolated Day-Trade Modules ──────────────────────────────────────────────────
def detect_m2a_lon_pull(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    entry_mode: str = "FVG_OR_EQ50",   # FVG_OR_EQ50 | FVG_EDGE | OB_EDGE
    sl_mode: str = "SL_BAR",           # SL_BAR | SL_SWING3
    lim_bars: int = 10,
) -> List[V2Signal]:
    """M2A: London (02:30-07:30 NY) Trend Pullback after M15 BOS / Asia H-L break."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    ah, al, sh6, sl6 = d["asia_h"], d["asia_l"], d["sw_hi6"], d["sw_lo6"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (570 <= fx_hm[i] < 870):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(sh6[i]) or math.isnan(sl6[i]):
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.50 * a:
            continue

        trig = False
        if bd == 1 and cl > op and _close_qual(o, h, l, c, i, 1) >= 0.60:
            brk_sw = cl > float(sh6[i]) and c1 <= float(sh6[i])
            brk_as = (not math.isnan(ah[i])) and cl > float(ah[i]) and c1 <= float(ah[i])
            trig = brk_sw or brk_as
        elif bd == -1 and cl < op and _close_qual(o, h, l, c, i, -1) >= 0.60:
            brk_sw = cl < float(sl6[i]) and c1 >= float(sl6[i])
            brk_as = (not math.isnan(al[i])) and cl < float(al[i]) and c1 >= float(al[i])
            trig = brk_sw or brk_as
        if not trig:
            continue

        fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
        has_fvg = fvg_sz >= 0.20 * a
        fvg_edge = min(lo, cl) if bd == 1 else max(hi, cl)
        eq50 = 0.5 * (op + cl)

        if entry_mode == "FVG_EDGE":
            if not has_fvg:
                continue
            e_req, note = fvg_edge, "FVG"
        elif entry_mode == "OB_EDGE":
            ob_e = _last_opp_ob_edge(o, h, l, c, i, bd)
            if ob_e is not None and ((bd == 1 and ob_e < cl) or (bd == -1 and ob_e > cl)):
                e_req, note = ob_e, "OB"
            else:
                e_req, note = eq50, "EQ50"
        else:  # FVG_OR_EQ50
            e_req, note = (fvg_edge, "FVG") if has_fvg else (eq50, "EQ50")

        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, sl_mode, 0.0018, 0.0055)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="M2A_LON_PULL", sess="LON", entry_req=e_req, is_limit=True, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note=note))
    return out


def detect_m2b_lon_sweep_go(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    entry_mode: str = "FVG_OR_EQ50",   # FVG_OR_EQ50 | EQ50 | CLOSE
    lim_bars: int = 8,
) -> List[V2Signal]:
    """M2B: London (02:30-07:30 NY) Internal/Mid/Asia Sweep + Reclaim in Trend Direction."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    ah, al, mid = d["asia_h"], d["asia_l"], d["ny_mid_open"]
    sh8, sl8 = d["sw_hi8"], d["sw_lo8"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (570 <= fx_hm[i] < 870):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(sh8[i]) or math.isnan(sl8[i]):
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        lo1, hi1 = float(l[i - 1]), float(h[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig = False
        note_lvl = ""
        if bd == 1 and cl > op and _close_qual(o, h, l, c, i, 1) >= 0.60:
            sw_l = (min(lo, lo1) < float(sl8[i])) and cl > float(sl8[i])
            sw_m = (not math.isnan(mid[i])) and (min(lo, lo1) < float(mid[i])) and (c1 >= float(mid[i]) or float(o[i - 1]) >= float(mid[i])) and cl > float(mid[i])
            sw_a = (not math.isnan(al[i])) and (min(lo, lo1) < float(al[i])) and cl > float(al[i])
            if sw_a:
                trig, note_lvl = True, "SW_ASIA"
            elif sw_m:
                trig, note_lvl = True, "SW_MID"
            elif sw_l:
                trig, note_lvl = True, "SW_L8"
        elif bd == -1 and cl < op and _close_qual(o, h, l, c, i, -1) >= 0.60:
            sw_h = (max(hi, hi1) > float(sh8[i])) and cl < float(sh8[i])
            sw_m = (not math.isnan(mid[i])) and (max(hi, hi1) > float(mid[i])) and (c1 <= float(mid[i]) or float(o[i - 1]) <= float(mid[i])) and cl < float(mid[i])
            sw_a = (not math.isnan(ah[i])) and (max(hi, hi1) > float(ah[i])) and cl < float(ah[i])
            if sw_a:
                trig, note_lvl = True, "SW_ASIA"
            elif sw_m:
                trig, note_lvl = True, "SW_MID"
            elif sw_h:
                trig, note_lvl = True, "SW_H8"
        if not trig:
            continue

        fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
        has_fvg = fvg_sz >= 0.20 * a
        fvg_edge = min(lo, cl) if bd == 1 else max(hi, cl)
        eq50 = 0.5 * (op + cl)

        if entry_mode == "CLOSE":
            e_req, is_lim, note = cl, False, f"{note_lvl}_CLS"
        elif entry_mode == "EQ50":
            e_req, is_lim, note = eq50, True, f"{note_lvl}_EQ50"
        else:
            e_req, is_lim = (fvg_edge if has_fvg else eq50), True
            note = f"{note_lvl}_{'FVG' if has_fvg else 'EQ50'}"

        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, "SL_SWEEP2", 0.0018, 0.0055)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="M2B_LON_SWP", sess="LON", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note=note))
    return out


def detect_m3a_lonhl_bo(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    entry_mode: str = "FVG_OR_LVL",    # FVG_OR_LVL | FVG_PRIO_BUF015
    sl_mode: str = "SL_BAR",           # SL_BAR | SL_ATR12
    lim_bars: int = 10,
) -> List[V2Signal]:
    """M3A: NY AM (08:15-11:30 NY) London (02:00-08:00 NY) H/L Breakout + Retest."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    lh8, ll8 = d["lon8_h"], d["lon8_l"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (915 <= fx_hm[i] < 1110):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(lh8[i]) or math.isnan(ll8[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig, lvl = False, math.nan
        if bd == 1 and cl > op and cl > float(lh8[i]) and c1 <= float(lh8[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig, lvl = True, float(lh8[i])
        elif bd == -1 and cl < op and cl < float(ll8[i]) and c1 >= float(ll8[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig, lvl = True, float(ll8[i])
        if not trig:
            continue

        fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
        fvg_edge = min(lo, cl) if bd == 1 else max(hi, cl)
        if entry_mode == "FVG_OR_LVL":
            has_fvg = fvg_sz >= 0.25 * a
            e_req = fvg_edge if has_fvg else lvl
            note = "FVG" if has_fvg else "LVL"
        else:
            has_fvg = fvg_sz >= 0.20 * a
            if has_fvg:
                e_req, note = fvg_edge, "FVG20"
            else:
                buf = lvl + bd * 0.15 * a
                e_req = min(buf, cl - 0.05 * a) if bd == 1 else max(buf, cl + 0.05 * a)
                note = "BUF015"

        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, sl_mode, 0.0018, 0.0060)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="M3A_LON_BO", sess="NYAM", entry_req=e_req, is_limit=True, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note=note))
    return out


def detect_m3b_nyam_pull(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    sl_mode: str = "SL_BAR",           # SL_BAR | SL_SWING3
    lim_bars: int = 8,
) -> List[V2Signal]:
    """M3B: NY AM (08:15-11:30 NY) BOS/Sweep Pullback when London already broke Asia H/L in bias direction."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    sh6, sl6, lh8, ll8 = d["sw_hi6"], d["sw_lo6"], d["lon8_h"], d["lon8_l"]
    ab_bull, ab_bear = d["asia_brk_lon_bull"], d["asia_brk_lon_bear"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (915 <= fx_hm[i] < 1110):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(sh6[i]) or math.isnan(sl6[i]):
            continue
        bd = int(bias_arr[i])
        if bd == 0 or not _pass_gate_v2(d, i, bd, gate):
            continue
        if (bd == 1 and not ab_bull[i]) or (bd == -1 and not ab_bear[i]):
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig = False
        note_t = ""
        if bd == 1 and cl > op and _close_qual(o, h, l, c, i, 1) >= 0.60:
            is_bos = cl > float(sh6[i]) and c1 <= float(sh6[i])
            is_swp = (min(lo, float(l[i - 1])) < float(sl6[i]) and cl > float(sl6[i])) or (
                not math.isnan(ll8[i]) and min(lo, float(l[i - 1])) < float(ll8[i]) and cl > float(ll8[i])
            )
            if is_bos or is_swp:
                trig, note_t = True, ("BOS" if is_bos else "SWP")
        elif bd == -1 and cl < op and _close_qual(o, h, l, c, i, -1) >= 0.60:
            is_bos = cl < float(sl6[i]) and c1 >= float(sl6[i])
            is_swp = (max(hi, float(h[i - 1])) > float(sh6[i]) and cl < float(sh6[i])) or (
                not math.isnan(lh8[i]) and max(hi, float(h[i - 1])) > float(lh8[i]) and cl < float(lh8[i])
            )
            if is_bos or is_swp:
                trig, note_t = True, ("BOS" if is_bos else "SWP")
        if not trig:
            continue

        fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
        has_fvg = fvg_sz >= 0.20 * a
        e_req = (min(lo, cl) if bd == 1 else max(hi, cl)) if has_fvg else (0.5 * (op + cl))
        sl_px = _sl_from_mode(e_req, h, l, i, a, bd, sl_mode, 0.0018, 0.0055)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(V2Signal(bar=i, direction=bd, setup="M3B_NY_PULL", sess="NYAM", entry_req=e_req, is_limit=True, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars, note=f"{note_t}_{'FVG' if has_fvg else 'EQ50'}"))
    return out


# ── Strict Simulator with Session Limits, 2-Loss Daily Lock & Dec 2026 Diagnostics ───────────────
def run_v2_sim(
    d: dict,
    signals: List[V2Signal],
    spec: AssetSpec,
    in_oos: bool,
    exit_mode: str = "X_LOCK15_3R",
    max_per_day: int = 2,
    max_per_session: Optional[int] = None,
    max_daily_losses: Optional[int] = None,
    risk_pct: float = 0.01,
    collect_dec2026: bool = False,
) -> dict:
    o, h, l, c, spr_pts, n_tot = d["o"], d["h"], d["l"], d["c"], d["spr_pts"], d["n"]
    fx_hm, fx_day, atr = d["fx_hm"], d["fx_day"], d["atr14"]
    split_mask = d["is_oos"] if in_oos else d["is_train"]
    ny_ts = d["ny_ts"]
    years = ny_ts.dt.year.values
    slip_px = spec.slippage_price

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    busy_until = -1
    day_cnt: Dict[int, int] = {}
    sess_cnt: Dict[Tuple[int, str], int] = {}
    day_loss_cnt: Dict[int, int] = {}

    raw_p, net_p, hrs, yrs, sl_pcts = [], [], [], [], []
    hit_2r = hit_3r = hit_4r = 0
    dec_logs: List[dict] = []
    dec_missed: List[dict] = []
    dec_start = 20261109  # Local CSV ends 2026-11-27 09:45 NY (latest 3 weeks diagnostics)

    for sig in signals:
        if sig.bar < 0 or sig.bar + 1 >= n_tot or not split_mask[sig.bar]:
            continue
        if sig.bar <= busy_until:
            continue
        if day_cnt.get(sig.fx_day, 0) >= max_per_day:
            continue
        if max_per_session is not None and sess_cnt.get((sig.fx_day, sig.sess), 0) >= max_per_session:
            continue
        if max_daily_losses is not None and day_loss_cnt.get(sig.fx_day, 0) >= max_daily_losses:
            continue

        d_sign = sig.direction
        sl_px = sig.sl_px
        eod_fhm = 1365  # 15:45 NY bar closes at 16:00 NY
        fb = -1
        re = sig.entry_req
        ae = sig.entry_req
        miss_rsn = ""

        if not sig.is_limit:
            fb = sig.bar + 1
            if not split_mask[fb] or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
                continue
            sp = float(spr_pts[fb])
            re = float(o[fb])
            ae = (re + sp + slip_px) if d_sign == 1 else (re - slip_px)
        else:
            tp_inv = sig.entry_req + d_sign * 2.0 * abs(sig.entry_req - sl_px)
            miss_rsn = "EXPIRED"
            for j in range(sig.bar + 1, min(n_tot - 1, sig.bar + sig.lim_bars) + 1):
                if not split_mask[j] or int(fx_day[j]) != sig.fx_day or int(fx_hm[j]) >= eod_fhm:
                    miss_rsn = "EOD_EXP"
                    break
                spj = float(spr_pts[j])
                if (d_sign == 1 and l[j] <= sl_px) or (d_sign == -1 and h[j] + spj >= sl_px):
                    miss_rsn = "SL_BEFORE_FILL"
                    break
                if (d_sign == 1 and h[j] >= tp_inv) or (d_sign == -1 and l[j] + spj <= tp_inv):
                    miss_rsn = "2R_BEFORE_FILL"
                    break
                if d_sign == 1 and (l[j] + spj <= sig.entry_req <= h[j] + spj or o[j] + spj <= sig.entry_req):
                    re = min(float(o[j]), sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                    ae = re + slip_px * 0.5
                    fb = j
                    break
                if d_sign == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    re = max(float(o[j]), sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                    ae = re - slip_px * 0.5
                    fb = j
                    break

        if fb < 0:
            if collect_dec2026 and sig.fx_day >= dec_start:
                ts_s = ny_ts.iloc[sig.bar].strftime("%Y-%m-%d %H:%M")
                dec_missed.append({
                    "Signal_NY": ts_s, "Setup": sig.setup, "Dir": "LONG" if d_sign == 1 else "SHORT",
                    "ReqEntry": round(sig.entry_req, 2), "SL": round(sl_px, 2), "Note": sig.note, "Status": miss_rsn,
                })
            continue
        if not split_mask[fb] or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
            continue
        rd = abs(ae - sl_px)
        rrd = abs(re - sl_px)
        if (d_sign == 1 and ae <= sl_px) or (d_sign == -1 and ae >= sl_px) or rd <= 0.10:
            continue

        if exit_mode == "X_FIX_2R":
            tp_rr, lock_mode = 2.0, "NONE"
        elif exit_mode == "X_LOCK15_4R":
            tp_rr, lock_mode = 4.0, "LOCK15"
        elif exit_mode == "X_STEP_4R":
            tp_rr, lock_mode = 4.0, "STEP"
        else:  # X_LOCK15_3R
            tp_rr, lock_mode = 3.0, "LOCK15"

        tp_px = ae + d_sign * tp_rr * rd
        rtp_px = re + d_sign * tp_rr * rrd

        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        mfav = 0.0
        locked2 = locked3 = False
        exb = -1
        ex_rsn = "EOD"
        rpnl = egr = 0.0
        end_k = min(n_tot - 1, fb + 96)

        for k in range(fb, end_k + 1):
            spk = float(spr_pts[k])
            blo, bhi = float(l[k]), float(h[k])
            alo, ahi = blo + spk, bhi + spk

            wpx = max(blo - slip_px, slc - slip_px) if d_sign == 1 else min(ahi + slip_px, slc + slip_px)
            weq = bal + d_sign * (wpx - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, bal)
            max_dd = max(max_dd, (peak_eq - weq) / peak_eq * 100.0)

            # 1. Strict SL BEFORE TP
            if (d_sign == 1 and blo <= slc) or (d_sign == -1 and ahi >= slc):
                exb = k
                ex_rsn = "LOCK_HIT" if locked2 else "SL"
                epx = (min(float(o[k]), slc) - slip_px) if d_sign == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                rpnl = d_sign * (rslc - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            # 2. TP hit
            if (d_sign == 1 and bhi >= tp_px) or (d_sign == -1 and alo <= tp_px):
                mfav = max(mfav, tp_rr * rd)
                exb = k
                ex_rsn = f"TP_{tp_rr:.0f}R"
                rpnl = d_sign * (rtp_px - re) * lots * spec.usd_per_unit
                egr = d_sign * (tp_px - ae) * lots * spec.usd_per_unit
                break

            # 3. EOD close
            if int(fx_day[k]) != sig.fx_day or int(fx_hm[k]) >= eod_fhm:
                exb = k
                ex_rsn = "EOD"
                epx = (float(c[k]) - slip_px) if d_sign == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d_sign * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            fk = (bhi - ae) if d_sign == 1 else (ae - alo)
            if fk > mfav:
                mfav = fk
            beq = bal + d_sign * ((bhi if d_sign == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            if not locked2 and mfav >= 2.0 * rd:
                locked2 = True
                if lock_mode == "LOCK15":
                    slc, rslc = ae + d_sign * 1.5 * rd, re + d_sign * 1.5 * rrd
                elif lock_mode == "STEP":
                    slc, rslc = ae + d_sign * 1.25 * rd, re + d_sign * 1.25 * rrd

            if lock_mode == "STEP" and not locked3 and mfav >= 3.0 * rd:
                locked3 = True
                slc, rslc = ae + d_sign * 2.25 * rd, re + d_sign * 2.25 * rrd

        if exb < 0:
            exb = end_k
            spk = float(spr_pts[exb])
            epx = (float(c[exb]) - slip_px) if d_sign == 1 else (float(c[exb]) + spk + slip_px)
            rpnl = d_sign * (float(c[exb]) - re) * lots * spec.usd_per_unit
            egr = d_sign * (epx - ae) * lots * spec.usd_per_unit

        if mfav >= 2.0 * rd:
            hit_2r += 1
        if mfav >= 3.0 * rd:
            hit_3r += 1
        if mfav >= 4.0 * rd:
            hit_4r += 1

        npnl = egr - spec.comm_per_lot * lots
        bal += npnl
        peak_eq = max(peak_eq, bal)
        raw_p.append(rpnl)
        net_p.append(npnl)
        hrs.append((exb - fb) * 15.0 / 60.0)
        yrs.append(int(years[fb]))
        sl_pcts.append(rd / max(ae, 1e-9) * 100.0)
        busy_until = max(busy_until, exb)
        day_cnt[sig.fx_day] = day_cnt.get(sig.fx_day, 0) + 1
        sess_cnt[(sig.fx_day, sig.sess)] = sess_cnt.get((sig.fx_day, sig.sess), 0) + 1
        if npnl < 0:
            day_loss_cnt[sig.fx_day] = day_loss_cnt.get(sig.fx_day, 0) + 1

        if collect_dec2026 and sig.fx_day >= dec_start:
            dec_logs.append({
                "Fill_NY": ny_ts.iloc[fb].strftime("%Y-%m-%d %H:%M"),
                "Setup": sig.setup, "Dir": "LONG" if d_sign == 1 else "SHORT",
                "Entry": round(ae, 2), "SL%": round(rd / max(ae, 1e-9) * 100.0, 3),
                "Exit": ex_rsn, "Net_R": round(npnl / max(rusd, 1e-9), 2),
                "Net$": round(npnl, 2), "Note": sig.note,
            })

    gp = sum(x for x in net_p if x > 0)
    gl = -sum(x for x in net_p if x < 0)
    rgp = sum(x for x in raw_p if x > 0)
    rgl = -sum(x for x in raw_p if x < 0)
    yn, yr = {}, {}
    for yy, npv, rpv in zip(yrs, net_p, raw_p):
        yn[yy] = yn.get(yy, 0.0) + npv
        yr[yy] = yr.get(yy, 0.0) + rpv
    return {
        "N": len(net_p),
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "RawPF": rgp / rgl if rgl > 0 else (99.0 if rgp > 0 else 0.0),
        "MaxDD%": max_dd,
        "AvgSL%": float(sum(sl_pcts) / len(sl_pcts)) if sl_pcts else 0.0,
        "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "h2": hit_2r, "h3": hit_3r, "h4": hit_4r,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
        "dec_logs": dec_logs, "dec_missed": dec_missed,
    }


def eval_v2(
    d: dict,
    spec: AssetSpec,
    signals: List[V2Signal],
    name: str,
    group: str,
    exit_mode: str = "X_LOCK15_3R",
    max_per_day: int = 2,
    max_per_session: Optional[int] = None,
    max_daily_losses: Optional[int] = None,
    risk_pct: float = 0.01,
    collect_dec2026: bool = False,
) -> dict:
    tr = run_v2_sim(d, signals, spec, False, exit_mode, max_per_day, max_per_session, max_daily_losses, risk_pct, False)
    oos = run_v2_sim(d, signals, spec, True, exit_mode, max_per_day, max_per_session, max_daily_losses, risk_pct, collect_dec2026)
    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    n_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    avg_sl = ((tr["AvgSL%"] * tr["N"]) + (oos["AvgSL%"] * oos["N"])) / n_t if n_t else 0.0
    avg_h = ((tr["AvgHoldH"] * tr["N"]) + (oos["AvgHoldH"] * oos["N"])) / n_t if n_t else 0.0
    pf = gp / gl if gl > 0 else 0.0
    both_pos = (tr["Net$"] > 0 and oos["Net$"] > 0 and tr["Raw$"] > 0 and oos["Raw$"] > 0)
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    yr = {yy: tr["yr_raw"].get(yy, 0.0) + oos["yr_raw"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])
    h2r = round((tr["h2"] + oos["h2"]) / n_t * 100.0, 1) if n_t else 0.0
    h3r = round((tr["h3"] + oos["h3"]) / n_t * 100.0, 1) if n_t else 0.0
    h4r = round((tr["h4"] + oos["h4"]) / n_t * 100.0, 1) if n_t else 0.0
    tr_wk = n_t / d["weeks_span"] if d["weeks_span"] > 0 else 0.0

    return {
        "Group": group, "Variant": name, "N": n_t, "Tr/Wk": round(tr_wk, 2),
        "Win%": round((tot_w / n_t * 100.0) if n_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3),
        "2R%": h2r, "3R%": h3r, "4R%": h4r,
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oos["Raw$"], 2), "ALL_Raw$": round(all_raw, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oos["Net$"], 2), "ALL_Net$": round(all_net, 2),
        "PF": round(pf, 2), "MaxDD%": round(max_dd, 2), "AvgHoldH": round(avg_h, 2),
        "PosYrs": f"{pos_yrs}/6", "BothPos": both_pos,
        "yn": yn, "yr": yr, "dec_logs": oos["dec_logs"], "dec_missed": oos["dec_missed"],
    }


def merge_v2(*lists: List[V2Signal]) -> List[V2Signal]:
    """Keep priority order for same-bar collisions (earlier argument wins)."""
    by_b: Dict[int, V2Signal] = {}
    for lst in lists:
        for s in lst:
            if s.bar not in by_b:
                by_b[s.bar] = s
    return [by_b[k] for k in sorted(by_b)]


def _tag_solo(rows: List[dict]) -> pd.DataFrame:
    out = []
    for r in rows:
        rr = dict(r)
        if r["BothPos"] and r["PF"] >= 1.25:
            rr["Karar"] = "ADOPT-CANDIDATE"
        elif r["BothPos"] and r["PF"] >= 1.15 and r["MaxDD%"] <= 10.0:
            rr["Karar"] = "PROP-SAFER (NO)"
        else:
            rr["Karar"] = "REJECT"
        out.append(rr)
    return pd.DataFrame(out)


def main() -> None:
    print("Loading XAUUSD M5 -> TZ_NY causal M15/H1/D1 bundle for V13 Core Pro V2...")
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    d_raw = load_instrument_ny("XAUUSD", slip_pts=spec.slippage_price)
    d = enrich_v2_features(d_raw)
    b_1h_mid = compute_fast_bias(d, "BIAS_1H_MID")
    print(f"Dataset span: {d['ny_ts'].iloc[0]} -> {d['ny_ts'].iloc[-1]} ({d['weeks_span']:.1f} weeks, {d['n']} M15 bars)")

    # ── SECTION 1: Exact V1 Baseline & C1 Buffer Variants ────────────────────────
    c2_v1 = detect_c2_v2(d, b_1h_mid, "G_RVOL", "SL_ATR12", 10)
    sec1_rows: List[dict] = []
    c1_map: Dict[str, List[V2Signal]] = {}
    for em in ("C1_BASE", "C1_BUF_015", "C1_BUF_025", "C1_FVG_PRIO"):
        s_c1 = detect_c1_v2(d, b_1h_mid, "G_RVOL", em, "SL_BAR", 10)
        c1_map[em] = s_c1
        sec1_rows.append(eval_v2(d, spec, s_c1, f"SOLO_{em}", "C1_SOLO", "X_LOCK15_3R", 2))
        sec1_rows.append(eval_v2(d, spec, merge_v2(s_c1, c2_v1), f"V1_{em}+C2", "C1_COMB", "X_LOCK15_3R", 2))

    v1_base_row = next(r for r in sec1_rows if r["Variant"] == "V1_C1_BASE+C2")
    print(f"\n[BASELINE CHECK] V1 (C1_BASE+C2): N={v1_base_row['N']}, Tr/Wk={v1_base_row['Tr/Wk']}, ALL_Net=${v1_base_row['ALL_Net$']}, PF={v1_base_row['PF']}, MaxDD={v1_base_row['MaxDD%']}%, PosYrs={v1_base_row['PosYrs']}")

    # Pick best C1 variant (must remain BothPos, PF>=1.40, 6/6 yrs)
    c1_comb_pass = [r for r in sec1_rows if r["Group"] == "C1_COMB" and r["BothPos"] and r["PosYrs"] == "6/6" and r["PF"] >= 1.40]
    best_c1_comb = max(c1_comb_pass if c1_comb_pass else [v1_base_row], key=lambda x: x["ALL_Net$"])
    best_c1_em = best_c1_comb["Variant"].replace("V1_", "").replace("+C2", "")
    s_c1_best = c1_map[best_c1_em]
    print(f"Best C1 Variant: {best_c1_em} (N={best_c1_comb['N']}, ALL_Net=${best_c1_comb['ALL_Net$']}, PF={best_c1_comb['PF']}, DD={best_c1_comb['MaxDD%']}%)")

    # ── SECTION 2: 3 New Isolated Modules (Geometry + Anti-Chop Gates) ───────────
    gates = ("G_RVOL", "G_RVOL_KER", "G_RVOL_H1SP", "G_RVOL_KER_H1SP")
    m2a_geom_rows, m2b_geom_rows, m3a_geom_rows, m3b_geom_rows = [], [], [], []
    m2a_cfgs, m2b_cfgs, m3a_cfgs, m3b_cfgs = {}, {}, {}, {}

    for em in ("FVG_OR_EQ50", "FVG_EDGE", "OB_EDGE"):
        for slm in ("SL_BAR", "SL_SWING3"):
            nm = f"M2A_{em}_{slm}"
            sg = detect_m2a_lon_pull(d, b_1h_mid, "G_RVOL", em, slm, 10)
            m2a_cfgs[nm] = (em, slm)
            m2a_geom_rows.append(eval_v2(d, spec, sg, nm, "M2A_GEOM", "X_LOCK15_3R", 2))

    for em in ("FVG_OR_EQ50", "EQ50", "CLOSE"):
        nm = f"M2B_{em}"
        sg = detect_m2b_lon_sweep_go(d, b_1h_mid, "G_RVOL", em, 8)
        m2b_cfgs[nm] = em
        m2b_geom_rows.append(eval_v2(d, spec, sg, nm, "M2B_GEOM", "X_LOCK15_3R", 2))

    for em in ("FVG_OR_LVL", "FVG_PRIO_BUF015"):
        for slm in ("SL_BAR", "SL_ATR12"):
            nm = f"M3A_{em}_{slm}"
            sg = detect_m3a_lonhl_bo(d, b_1h_mid, "G_RVOL", em, slm, 10)
            m3a_cfgs[nm] = (em, slm)
            m3a_geom_rows.append(eval_v2(d, spec, sg, nm, "M3A_GEOM", "X_LOCK15_3R", 2))

    for slm in ("SL_BAR", "SL_SWING3"):
        nm = f"M3B_{slm}"
        sg = detect_m3b_nyam_pull(d, b_1h_mid, "G_RVOL", slm, 8)
        m3b_cfgs[nm] = slm
        m3b_geom_rows.append(eval_v2(d, spec, sg, nm, "M3B_GEOM", "X_LOCK15_3R", 2))

    def _pick_best(rows: List[dict]) -> dict:
        bp = [r for r in rows if r["BothPos"]]
        return max(bp if bp else rows, key=lambda x: (x["PF"], x["ALL_Net$"]))

    b_m2a = _pick_best(m2a_geom_rows)
    b_m2b = _pick_best(m2b_geom_rows)
    b_m3a = _pick_best(m3a_geom_rows)
    b_m3b = _pick_best(m3b_geom_rows)

    # Test anti-chop gates + exit modes on each module's best geometry
    gate_rows: List[dict] = []
    exit_solo_rows: List[dict] = []
    best_mod_info: Dict[str, Tuple[dict, List[V2Signal], str]] = {}

    mod_specs = [
        ("M2A_LON_PULL", lambda gt: detect_m2a_lon_pull(d, b_1h_mid, gt, m2a_cfgs[b_m2a["Variant"]][0], m2a_cfgs[b_m2a["Variant"]][1], 10), b_m2a["Variant"]),
        ("M2B_LON_SWP", lambda gt: detect_m2b_lon_sweep_go(d, b_1h_mid, gt, m2b_cfgs[b_m2b["Variant"]], 8), b_m2b["Variant"]),
        ("M3A_LON_BO", lambda gt: detect_m3a_lonhl_bo(d, b_1h_mid, gt, m3a_cfgs[b_m3a["Variant"]][0], m3a_cfgs[b_m3a["Variant"]][1], 10), b_m3a["Variant"]),
        ("M3B_NY_PULL", lambda gt: detect_m3b_nyam_pull(d, b_1h_mid, gt, m3b_cfgs[b_m3b["Variant"]], 8), b_m3b["Variant"]),
    ]

    for mtag, fn, gdesc in mod_specs:
        g_local = []
        sig_by_g = {}
        for gt in gates:
            sg = fn(gt)
            sig_by_g[gt] = sg
            r = eval_v2(d, spec, sg, f"{mtag} [{gdesc} | {gt}]", f"{mtag}_GATE", "X_LOCK15_3R", 2)
            gate_rows.append(r)
            g_local.append(r)
        bw_g = _pick_best(g_local)
        win_gt = bw_g["Variant"].split("| ")[1].rstrip("]")
        win_sg = sig_by_g[win_gt]
        e_local = []
        for exm in ("X_FIX_2R", "X_LOCK15_3R", "X_LOCK15_4R", "X_STEP_4R"):
            re = eval_v2(d, spec, win_sg, f"{mtag} [{win_gt} | {exm}]", f"{mtag}_EXIT", exm, 2)
            exit_solo_rows.append(re)
            e_local.append(re)
        bw_e = _pick_best(e_local)
        best_mod_info[mtag] = (bw_e, win_sg, win_gt)

    # Strict Solo Acceptance Check (BothPos AND PF >= 1.25 at X_LOCK15_3R OR best exit)
    solo_summary: List[dict] = []
    passing_mods: List[Tuple[str, List[V2Signal], str]] = []
    for mtag, (r_best, sg, gt) in best_mod_info.items():
        solo_summary.append(r_best)
        if r_best["BothPos"] and r_best["PF"] >= 1.25 and r_best["N"] >= 20:
            passing_mods.append((mtag, sg, gt))

    # Also record C1/C2 baselines in solo_summary for reference
    solo_c1_ref = eval_v2(d, spec, s_c1_best, f"BASE_{best_c1_em}", "BASE_SOLO", "X_LOCK15_3R", 2)
    solo_c2_ref = eval_v2(d, spec, c2_v1, "BASE_C2_LON_PDHL", "BASE_SOLO", "X_LOCK15_3R", 2)
    print("\n--- SOLO SUMMARY (BEST GATE & EXIT PER NEW MODULE) ---")
    print(_tag_solo([solo_c1_ref, solo_c2_ref] + solo_summary)[["Variant", "N", "Tr/Wk", "Win%", "AvgSL%", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos", "Karar"]].to_string(index=False))

    # ── SECTION 3: Combined V2 Portfolios (Passing Modules Only) ────────────────
    # Always keep V1 (C1_BASE + C2) and (C1_BEST + C2) as references
    port_rows: List[dict] = []
    port_defs: Dict[str, Tuple[List[V2Signal], str, int, Optional[int], Optional[int]]] = {}

    # V1 reference
    v1_sigs = merge_v2(c1_map["C1_BASE"], c2_v1)
    port_defs["V1_BASE (C1+C2 · Max2)"] = (v1_sigs, "X_LOCK15_3R", 2, None, None)
    port_rows.append(eval_v2(d, spec, v1_sigs, "V1_BASE (C1+C2 · Max2)", "V1_REF", "X_LOCK15_3R", 2))

    # Build combinations of passing modules (keep total modules <= 4, test C1_BASE, C1_BASE_KER, C1_FVG_PRIO + M3A_KH/M3A_K/M3B)
    m3a_kh_sg = detect_m3a_lonhl_bo(d, b_1h_mid, "G_RVOL_KER_H1SP", m3a_cfgs[b_m3a["Variant"]][0], m3a_cfgs[b_m3a["Variant"]][1], 10)
    m3a_k_sg  = detect_m3a_lonhl_bo(d, b_1h_mid, "G_RVOL_KER", m3a_cfgs[b_m3a["Variant"]][0], m3a_cfgs[b_m3a["Variant"]][1], 10)
    m3b_h_sg  = detect_m3b_nyam_pull(d, b_1h_mid, "G_RVOL_H1SP", m3b_cfgs[b_m3b["Variant"]], 8)
    c1_base_k = detect_c1_v2(d, b_1h_mid, "G_RVOL_KER", "C1_BASE", "SL_BAR", 10)

    base_c1_variants = [
        ("C1B", c1_map["C1_BASE"]),
        ("C1BK", c1_base_k),
        ("C1FP", c1_map["C1_FVG_PRIO"]),
    ]
    mod_bundles = [
        ("M3A_KH", [m3a_kh_sg]),
        ("M3A_K", [m3a_k_sg]),
        ("M3B_H", [m3b_h_sg]),
        ("M3A_KH+M3B", [m3a_kh_sg, m3b_h_sg]),
        ("M3A_K+M3B", [m3a_k_sg, m3b_h_sg]),
    ]

    lim_configs = [
        ("Max2_1S", 2, 1, None),
        ("Max2_Free", 2, None, None),
        ("Max3_Free", 3, None, None),
        ("Max2_1L", 2, None, 1),
        ("Max3_1L", 3, None, 1),
        ("Max3_2L", 3, None, 2),
    ]

    for c1tag, c1sg in base_c1_variants:
        for btag, b_list in mod_bundles:
            csigs = merge_v2(c1sg, c2_v1, *b_list)
            for exm in ("X_LOCK15_3R", "X_STEP_4R", "X_LOCK15_4R", "X_FIX_2R"):
                for ltag, mpd, mps, mdl in lim_configs:
                    nm = f"V2_{c1tag}+C2+{btag} | {ltag} | {exm}"
                    port_defs[nm] = (csigs, exm, mpd, mps, mdl)
                    port_rows.append(eval_v2(d, spec, csigs, nm, "V2_PORT", exm, mpd, mps, mdl))

    # Diagnostic block unused since M3A & M3B both passed hard Solo gate
    diag_rows: List[dict] = []

    # Run 0.5% Prop Risk check on V1 baseline and ALL V2_PORT candidates meeting PF>=1.40, 6/6, AvgSL<=0.30
    prop_check: List[dict] = []
    v1_p05 = eval_v2(d, spec, v1_sigs, "PROP_0.5%_V1_BASE (C1+C2)", "PROP05", "X_LOCK15_3R", 2, None, None, risk_pct=0.005)
    prop_check.append(v1_p05)

    v2_pre_pass = [r for r in port_rows if r["Group"] == "V2_PORT" and r["BothPos"] and r["PosYrs"] == "6/6" and r["PF"] >= 1.40 and r["AvgSL%"] <= 0.30]
    print(f"\n[PRE-PASS COUNT] {len(v2_pre_pass)} / {len(port_rows) - 1} V2_PORT passed 6/6, BothPos, PF>=1.40, AvgSL<=0.30%. Evaluating 0.5% Prop risk on ALL...")
    v2_qualified: List[Tuple[dict, dict]] = []
    all_p05_rows: List[dict] = []
    for r1 in sorted(v2_pre_pass, key=lambda x: (x["ALL_Net$"], x["N"]), reverse=True):
        csigs, exm, mpd, mps, mdl = port_defs[r1["Variant"]]
        r05 = eval_v2(d, spec, csigs, f"PROP_0.5%_{r1['Variant']}", "PROP05", exm, mpd, mps, mdl, risk_pct=0.005)
        all_p05_rows.append(r05)
        if r05["MaxDD%"] <= 7.50:
            v2_qualified.append((r1, r05))
    prop_check.extend(sorted(all_p05_rows, key=lambda x: (x["MaxDD%"] <= 7.50, x["ALL_Net$"]), reverse=True)[:30])

    winner_r1 = None
    winner_r05 = None
    if v2_qualified:
        # Prefer best ALL_Net$ among qualified V2 (all satisfy 6/6, PF>=1.40, AvgSL<=0.30, 0.5% DD<=7.5%)
        winner_r1, winner_r05 = max(v2_qualified, key=lambda pr: pr[0]["ALL_Net$"])
        wsigs, wexm, wmpd, wmps, wmdl = port_defs[winner_r1["Variant"]]
        winner_full = eval_v2(d, spec, wsigs, winner_r1["Variant"], "WINNER", wexm, wmpd, wmps, wmdl, collect_dec2026=True)
        v1_dec = eval_v2(d, spec, v1_sigs, "V1_BASE", "V1_DEC", "X_LOCK15_3R", 2, None, None, collect_dec2026=True)
        dec_logs = winner_full["dec_logs"]
        dec_missed = winner_full["dec_missed"]
        v1_dec_logs = v1_dec["dec_logs"]
    else:
        v1_dec = eval_v2(d, spec, v1_sigs, "V1_BASE", "V1_DEC", "X_LOCK15_3R", 2, None, None, collect_dec2026=True)
        dec_logs = v1_dec["dec_logs"]
        dec_missed = v1_dec["dec_missed"]
        v1_dec_logs = v1_dec["dec_logs"]

    # ── Write Report ─────────────────────────────────────────────────────────────
    cols = ["Variant", "N", "Tr/Wk", "Win%", "AvgSL%", "2R%", "3R%", "4R%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos"]

    lines = [
        "<!-- Tarih / Saat: 2026-12-18 23:32 (+03:00) -->",
        "# `V13` `SMC_XAU_Core_Pro_V2` (`XAUUSD M15`) — Day-Trade Sıklık Artırma & Doğrulama Raporu",
        "",
        "> [!IMPORTANT]",
        "> **Sert Kabul Kapısı:** (1) Her yeni modül tekil (`Solo`) testte `$7/lot ECN` altında **`BothPos` + `PF >= 1.25`**. (2) Birleşik `V2` portföyü **`6/6` pozitif yıl (`2021–2026`)**, **`PF >= 1.40`**, **`%0.5` Prop riskte `MaxDD <= 7.5%`**, **`AvgSL <= 0.30%`** ve **en fazla `4` modül**.",
        f"> **Veri Kapsamı:** `{d['ny_ts'].iloc[0]}` → `{d['ny_ts'].iloc[-1]}` (`{d['weeks_span']:.1f}` hafta, `{d['n']}` M15 bar). Sıfır lookahead (`Europe/Athens -> UTC -> America/New_York`, SL önce kontrol).",
        "",
        "## 1. Yönetici Özeti: `V2` vs `V1`",
        "",
    ]

    if winner_r1 and winner_r05:
        yr_w = " | ".join(f"{y}: ${winner_r1['yn'][y]:,.0f}/${winner_r1['yr'][y]:,.0f}" for y in ALL_YEARS)
        yr_1 = " | ".join(f"{y}: ${v1_base_row['yn'][y]:,.0f}/${v1_base_row['yr'][y]:,.0f}" for y in ALL_YEARS)
        lines += [
            f"- **Kazanan `V2`:** `{winner_r1['Variant']}`",
            f"- **`%1.0` Risk (`$10,000`):** `N={winner_r1['N']} ({winner_r1['Tr/Wk']}/hf)` | `Win%={winner_r1['Win%']}%` | `AvgSL={winner_r1['AvgSL%']}%` | `ALL_Raw=${winner_r1['ALL_Raw$']:,.2f}` | `TR_Net=${winner_r1['TR_Net$']:,.2f} / OOS_Net=${winner_r1['OOS_Net$']:,.2f} = ${winner_r1['ALL_Net$']:,.2f}` | `PF={winner_r1['PF']}` | `MaxDD={winner_r1['MaxDD%']}%` | `{winner_r1['PosYrs']}` yıl",
            f"- **`%0.5` Prop Risk:** `ALL_Raw=${winner_r05['ALL_Raw$']:,.2f}` | `ALL_Net=${winner_r05['ALL_Net$']:,.2f}` | `PF={winner_r05['PF']}` | **`MaxDD={winner_r05['MaxDD%']}%`** (`<= 7.5%` ✓)",
            f"- **`V1` Taban (`C1_BASE+C2`):** `N={v1_base_row['N']} ({v1_base_row['Tr/Wk']}/hf)` | `ALL_Net=${v1_base_row['ALL_Net$']:,.2f}` | `PF={v1_base_row['PF']}` | `%1.0 MaxDD={v1_base_row['MaxDD%']}%` | `%0.5 MaxDD={v1_p05['MaxDD%']}%`",
            f"- **`V2` 2021–2026 (Net/Raw):** `{yr_w}`",
            f"- **`V1` 2021–2026 (Net/Raw):** `{yr_1}`",
            "",
        ]
    else:
        lines += [
            f"- **Sonuç:** Sert kabul kapılarını geçen yeni modül sayısı: `{len(passing_mods)}`. Uygun birleşik `V2` adayı sayısı: `{len(v2_qualified)}`.",
            f"- **`V1` Taban (`C1_BASE+C2`):** `N={v1_base_row['N']} ({v1_base_row['Tr/Wk']}/hf)` | `ALL_Net=${v1_base_row['ALL_Net$']:,.2f}` | `PF={v1_base_row['PF']}` | `%1.0 MaxDD={v1_base_row['MaxDD%']}%` | `%0.5 MaxDD={v1_p05['MaxDD%']}%`",
            "",
        ]

    lines += [
        "### `%0.5` Prop Risk Doğrulaması",
        "",
        df_to_md(pd.DataFrame(prop_check)[["Variant", "N", "Tr/Wk", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]]),
        "",
        "## 2. Bölüm 1 — `V1` Taban & `C1` Limit Buffer Yarışması",
        "",
        df_to_md(pd.DataFrame(sec1_rows)[cols]),
        "",
        "## 3. Bölüm 2 — 3 Yeni İzole Modül (`Solo` Geometri, Anti-Chop Kapıları & Çıkış)",
        "",
        "### 3A. Her Modülün En İyi `Solo` Özeti (Sert Kapı: `BothPos` + `PF >= 1.25`)",
        "",
        df_to_md(_tag_solo([solo_c1_ref, solo_c2_ref] + solo_summary)[cols + ["Karar"]]),
        "",
        "### 3B. Geometri Ablasyonları (`G_RVOL` · `X_LOCK15_3R`)",
        "",
        df_to_md(_tag_solo(m2a_geom_rows + m2b_geom_rows + m3a_geom_rows + m3b_geom_rows)[cols + ["Karar"]]),
        "",
        "### 3C. Anti-Konsolidasyon Kapıları (`G_RVOL / KER / H1SP`)",
        "",
        df_to_md(_tag_solo(gate_rows)[cols + ["Karar"]]),
        "",
        "### 3D. Tekil Çıkış Modu Yarışması (`X_FIX_2R / X_LOCK15_3R / X_LOCK15_4R / X_STEP_4R`)",
        "",
        df_to_md(_tag_solo(exit_solo_rows)[cols + ["Karar"]]),
        "",
        "## 4. Bölüm 3 — Birleşik `V2` Portföy Matrisi & Limit Testi",
        "",
    ]

    if port_rows:
        top_p = sorted(port_rows, key=lambda x: (x["PosYrs"] == "6/6", x["PF"] >= 1.40, x["ALL_Net$"]), reverse=True)[:35]
        lines.append(df_to_md(pd.DataFrame(top_p)[cols]))
    if diag_rows:
        lines += ["", "### Tanı Amaçlı (`REJECT` — Solo `PF < 1.25`) Kombinasyonlar", "", df_to_md(pd.DataFrame(diag_rows)[cols])]

    lines += [
        "",
        "## 5. Son 3 Hafta Görsel Teşhis Tablosu (`2026-11-09` – `2026-11-27`)",
        "",
        "> [!NOTE]",
        "> Yerel `XAUUSD_M5.csv` veri dosyası **`2026-11-27 09:45 NY`** tarihinde sona erdiği için `2026-12-01` – `2026-12-18` aralığı CSV'de yer almamaktadır; aşağıda veri setinin son 3 haftalık (`2026-11-09` – `2026-11-27`) teşhis işlem ve kaçan limit dökümü sunulmuştur.",
        "",
        f"### Gerçekleşen İşlemler ({'Kazanan V2' if winner_r1 else 'V1 Taban'})",
        "",
        df_to_md(pd.DataFrame(dec_logs)) if dec_logs else "_Bu aralıkta gerçekleşen işlem yok._",
        "",
        "### Kaçan / Dolmayan Limit Emirleri (`2026-11-09` – `2026-11-27`)",
        "",
        df_to_md(pd.DataFrame(dec_missed)) if dec_missed else "_Bu aralıkta kaçan limit yok._",
        "",
        "### Referans: `V1` Taban (`C1_BASE + C2`) Son 3 Hafta İşlemleri",
        "",
        df_to_md(pd.DataFrame(v1_dec_logs)) if v1_dec_logs else "_Bu aralıkta V1 işlemi yok._",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {REPORT_PATH}")
    if winner_r1 and winner_r05:
        print(f"\n[QUALIFIED V2 COUNT] {len(v2_qualified)} candidates passed ALL gates (6/6, PF>=1.40, AvgSL<=0.30%, 0.5% DD<=7.50%)!")
        print(f"\n[WINNER V2] {winner_r1['Variant']}")
        print(f"  1.0%: N={winner_r1['N']} ({winner_r1['Tr/Wk']}/wk), Win={winner_r1['Win%']}%, AvgSL={winner_r1['AvgSL%']}%, Raw=${winner_r1['ALL_Raw$']}, TR=${winner_r1['TR_Net$']}, OOS=${winner_r1['OOS_Net$']}, ALL=${winner_r1['ALL_Net$']}, PF={winner_r1['PF']}, DD={winner_r1['MaxDD%']}%, Yrs={winner_r1['PosYrs']}")
        print(f"  0.5%: Raw=${winner_r05['ALL_Raw$']}, Net=${winner_r05['ALL_Net$']}, PF={winner_r05['PF']}, DD={winner_r05['MaxDD%']}%, Yrs={winner_r05['PosYrs']}")
        print(f"  V2 2021-2026 (Net/Raw): " + " | ".join(f"{y}: ${winner_r1['yn'][y]:,.0f}/${winner_r1['yr'][y]:,.0f}" for y in ALL_YEARS))
        print(f"  Latest 3w fills={len(dec_logs)}, missed={len(dec_missed)}")
        print("\nTop 10 QUALIFIED by ALL_Net$:")
        q_net = sorted(v2_qualified, key=lambda pr: pr[0]["ALL_Net$"], reverse=True)[:10]
        for r1, r05 in q_net:
            print(f"  {r1['Variant']} | N={r1['N']} ({r1['Tr/Wk']}/wk) | PF={r1['PF']} | AvgSL={r1['AvgSL%']}% | Net=${r1['ALL_Net$']} | DD1%={r1['MaxDD%']}% | DD0.5%={r05['MaxDD%']}% | Net0.5%=${r05['ALL_Net$']}")
        print("\nTop 10 QUALIFIED by N:")
        q_n = sorted(v2_qualified, key=lambda pr: (pr[0]["N"], pr[0]["ALL_Net$"]), reverse=True)[:10]
        for r1, r05 in q_n:
            print(f"  {r1['Variant']} | N={r1['N']} ({r1['Tr/Wk']}/wk) | PF={r1['PF']} | AvgSL={r1['AvgSL%']}% | Net=${r1['ALL_Net$']} | DD1%={r1['MaxDD%']}% | DD0.5%={r05['MaxDD%']}% | Net0.5%=${r05['ALL_Net$']}")
    else:
        print(f"\n[NO QUALIFIED V2] passing_mods={[x[0] for x in passing_mods]}, v2_pre_pass={len(v2_pre_pass)}, v2_qualified=0")
        if all_p05_rows:
            print("\nLowest 10 MaxDD% at 0.5% risk:")
            l10 = sorted(all_p05_rows, key=lambda x: x["MaxDD%"])[:10]
            print(pd.DataFrame(l10)[["Variant", "N", "Tr/Wk", "Win%", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]].to_string(index=False))


if __name__ == "__main__":
    main()
