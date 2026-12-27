# Tarih / Saat: 2026-12-18 23:45 (+03:00)
"""
V14 XAUUSD Intraday Swing Araştırması
- EDA Modül 3A sabah bias -> gün içi swing kenarına dayalı (London 02:00 NY -> 16:00 NY: 4H EMA t=2.52, 1H EMA t=2.35).
- Bölüm 1: Bias (B_4H_1H, B_4H_MID, B_VOTE_2OF3, B_1H_MID) x Anti-Yatay (F_NONE, F_H1SP, F_H1SP_KER) x Pencere (00-05 vs 02-05 NY).
- Bölüm 2: 3 Sade Sabah Giriş Modeli (SW1_MID_PULL, SW2_ASIA_JUDAS, SW3_1H_FVG_PULL), günde max 1 işlem, tek açık pozisyon.
- Bölüm 3: Swing SL (SL_H1_085, SL_H1_100, SL_ASIA_OPP; min %0.25, max %0.70) x Akşam Çıkış (10:00, 12:00, 16:00 NY) x Kâr Kilidi/Trail.
- Bölüm 4: XAU Core V1 korelasyon/birleşim kıyası, %0.5 Prop DD doğrulaması ve son 3 hafta teşhis tablosu.
- Sert Kabul Çıtası: $7/lot ECN altında BothPos=True, 6/6 yıl pozitif (2021-2026), PF >= 1.40, %0.5 riskte MaxDD <= 7.0%.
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

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, compute_wilder_atr, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from quant_eda_xau_nq import _kaufman_er, load_instrument_ny  # noqa: E402
from v12_xau_core_research import _clamp_sl, compute_fast_bias, detect_c1_asia_bo, detect_c2_lon_pdhl_acc, merge_sigs, run_core_sim  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v14_xau_swing_report.md"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


@dataclass
class SwingSignal:
    bar: int
    direction: int
    setup: str
    entry_req: float
    is_limit: bool
    sl_px: float
    fx_day: int
    lim_bars: int = 8
    note: str = ""


def enrich_swing_features(d: dict) -> dict:
    """Add strictly causal running Asia box, 1H ATR/KER/2-bar swing, and M15 swings."""
    n = d["n"]
    ny_ts = d["ny_ts"]
    o, h, l, c = d["o"], d["h"], d["l"], d["c"]
    fx_hm, fx_day = d["fx_hm"], d["fx_day"]

    # Running causal Asia box (completed bars < i during 18:00-02:00 NY; frozen >= 02:00 NY)
    asia_run_h = np.full(n, np.nan, dtype=np.float64)
    asia_run_l = np.full(n, np.nan, dtype=np.float64)
    asia_run_eq = np.full(n, np.nan, dtype=np.float64)

    cur_fd = -1
    ah = al = math.nan
    for i in range(n):
        fd = int(fx_day[i])
        fhm = int(fx_hm[i])
        if fd != cur_fd:
            cur_fd = fd
            ah = al = math.nan

        # Expose ONLY completed bars prior to bar i
        if not math.isnan(ah) and not math.isnan(al):
            asia_run_h[i] = ah
            asia_run_l[i] = al
            asia_run_eq[i] = 0.5 * (ah + al)

        # Accumulate bar i after exposing prior state (18:00-02:00 NY -> fx_hm 60..540)
        if 60 <= fhm < 540:
            hi, lo = float(h[i]), float(l[i])
            ah = hi if math.isnan(ah) else max(ah, hi)
            al = lo if math.isnan(al) else min(al, lo)

    # Causal 1H indicators merged backward via h1_close_ts <= ny_ts
    m15_df = pd.DataFrame({"ny_ts": ny_ts, "open": o, "high": h, "low": l, "close": c})
    h1 = (
        m15_df.set_index("ny_ts")
        .resample("60min", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    h1["h1_close_ts"] = h1["ny_ts"] + pd.Timedelta(hours=1)
    h1["h1_atr14"] = compute_wilder_atr(h1["high"], h1["low"], h1["close"], 14)
    h1["h1_ker10"] = _kaufman_er(h1["close"].values.astype(np.float64), 10)
    h1["h1_sw_hi2"] = h1["high"].rolling(2, min_periods=2).max().values.astype(np.float64)
    h1["h1_sw_lo2"] = h1["low"].rolling(2, min_periods=2).min().values.astype(np.float64)

    merged = pd.merge_asof(
        pd.DataFrame({"ny_ts": ny_ts}).sort_values("ny_ts"),
        h1[["h1_close_ts", "h1_atr14", "h1_ker10", "h1_sw_hi2", "h1_sw_lo2"]].sort_values("h1_close_ts"),
        left_on="ny_ts",
        right_on="h1_close_ts",
        direction="backward",
    )

    hs, ls = pd.Series(h), pd.Series(l)
    out = dict(d)
    out["asia_run_h"] = asia_run_h
    out["asia_run_l"] = asia_run_l
    out["asia_run_eq"] = asia_run_eq
    out["h1_atr14"] = merged["h1_atr14"].values.astype(np.float64)
    out["h1_ker10"] = merged["h1_ker10"].values.astype(np.float64)
    out["h1_sw_hi2"] = merged["h1_sw_hi2"].values.astype(np.float64)
    out["h1_sw_lo2"] = merged["h1_sw_lo2"].values.astype(np.float64)
    out["sw_hi6"] = hs.shift(1).rolling(6).max().values.astype(np.float64)
    out["sw_lo6"] = ls.shift(1).rolling(6).min().values.astype(np.float64)
    out["sw_hi10"] = hs.shift(1).rolling(10).max().values.astype(np.float64)
    out["sw_lo10"] = ls.shift(1).rolling(10).min().values.astype(np.float64)
    out["weeks_span"] = float((ny_ts.iloc[-1] - ny_ts.iloc[0]).total_seconds() / (7.0 * 86400.0))
    return out


def compute_swing_bias(d: dict, mode: str) -> np.ndarray:
    n = d["n"]
    c = d["c"]
    h4c, h4e20, h4e50 = d["h4_c"], d["h4_e20"], d["h4_e50"]
    h1c, h1e20, h1e50 = d["h1_c"], d["h1_e20"], d["h1_e50"]
    mid = d["ny_mid_open"]

    b4h = np.zeros(n, dtype=np.int32)
    b4h[(~np.isnan(h4c)) & (~np.isnan(h4e20)) & (~np.isnan(h4e50)) & (h4e20 > h4e50) & (h4c > h4e50)] = 1
    b4h[(~np.isnan(h4c)) & (~np.isnan(h4e20)) & (~np.isnan(h4e50)) & (h4e20 < h4e50) & (h4c < h4e50)] = -1

    b1h = np.zeros(n, dtype=np.int32)
    b1h[(~np.isnan(h1c)) & (~np.isnan(h1e20)) & (~np.isnan(h1e50)) & (h1e20 > h1e50) & (h1c > h1e50)] = 1
    b1h[(~np.isnan(h1c)) & (~np.isnan(h1e20)) & (~np.isnan(h1e50)) & (h1e20 < h1e50) & (h1c < h1e50)] = -1

    bmid = np.zeros(n, dtype=np.int32)
    bmid[(~np.isnan(mid)) & (c > mid)] = 1
    bmid[(~np.isnan(mid)) & (c < mid)] = -1

    out = np.zeros(n, dtype=np.int32)
    if mode == "B_4H_1H":
        out[(b4h == 1) & (b1h == 1)] = 1
        out[(b4h == -1) & (b1h == -1)] = -1
    elif mode == "B_4H_MID":
        out[(b4h == 1) & (bmid == 1)] = 1
        out[(b4h == -1) & (bmid == -1)] = -1
    elif mode == "B_VOTE_2OF3":
        s = b4h + b1h + bmid
        out[s >= 2] = 1
        out[s <= -2] = -1
    elif mode == "B_1H_MID":
        out[(b1h == 1) & (bmid == 1)] = 1
        out[(b1h == -1) & (bmid == -1)] = -1
    else:
        raise ValueError(f"Unknown swing bias mode: {mode}")
    return out


def _pass_anti_flat(d: dict, i: int, filt: str) -> bool:
    if filt == "F_NONE":
        return True
    e20, e50, h1a, h1k = d["h1_e20"][i], d["h1_e50"][i], d["h1_atr14"][i], d["h1_ker10"][i]
    if math.isnan(e20) or math.isnan(e50) or math.isnan(h1a) or h1a <= 0:
        return False
    sp_ok = abs(float(e20) - float(e50)) >= 0.15 * float(h1a)
    if filt == "F_H1SP":
        return sp_ok
    if filt == "F_H1SP_KER":
        return sp_ok and (not math.isnan(h1k)) and float(h1k) >= 0.20
    return True


def _resolve_swing_sl(d: dict, i: int, e_req: float, bd: int, sl_mode: str) -> Optional[float]:
    h1a = float(d["h1_atr14"][i]) if (not math.isnan(d["h1_atr14"][i]) and d["h1_atr14"][i] > 0) else float(d["atr14"][i]) * 2.0
    if sl_mode == "SL_H1_085":
        raw_sl = e_req - bd * 0.85 * h1a
    elif sl_mode == "SL_H1_100":
        raw_sl = e_req - bd * 1.00 * h1a
    else:  # SL_ASIA_OPP (opposite Asia edge or 2-bar 1H swing, ±0.15*H1_ATR)
        if bd == 1:
            cands = [x for x in (d["asia_run_l"][i], d["h1_sw_lo2"][i]) if not math.isnan(x) and x < e_req]
            anchor = min(cands) if cands else (e_req - 0.85 * h1a)
            raw_sl = anchor - 0.15 * h1a
        else:
            cands = [x for x in (d["asia_run_h"][i], d["h1_sw_hi2"][i]) if not math.isnan(x) and x > e_req]
            anchor = max(cands) if cands else (e_req + 0.85 * h1a)
            raw_sl = anchor + 0.15 * h1a
    return _clamp_sl(e_req, raw_sl, bd, min_pct=0.0025, max_pct=0.0070)


# ── Section 2: 3 Morning Swing Entry Models ──────────────────────────────────────────────────────
def detect_sw1_mid_pull(
    d: dict,
    bias_arr: np.ndarray,
    filt: str,
    win_mode: str,         # W_00_05 | W_02_05
    entry_mode: str,       # SW1_Q60 | SW1_LIM
    sl_mode: str,
) -> List[SwingSignal]:
    o, h, l, c, atr, h1a, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["h1_atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    mid, aeq = d["ny_mid_open"], d["asia_run_eq"]
    lo_hm = 420 if win_mode == "W_00_05" else 540
    seen_day = set()
    out: List[SwingSignal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (lo_hm <= fx_hm[i] < 720):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(h1a[i]) or h1a[i] <= 0:
            continue
        if not _pass_anti_flat(d, i, filt):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a, ha = float(atr[i]), float(h1a[i])
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        m_v, eq_v = float(mid[i]), float(aeq[i])
        lvls = [x for x in (m_v, eq_v) if not math.isnan(x)]
        if not lvls:
            continue

        if entry_mode == "SW1_Q60":
            if abs(cl - op) < 0.35 * a or _close_qual(o, h, l, c, i, bd) < 0.60:
                continue
            if bd == 1 and cl > op and any((lo <= lv + 0.25 * ha) and (cl > lv) for lv in lvls):
                e_req, is_lim, note = cl, False, "MID_Q60"
            elif bd == -1 and cl < op and any((hi >= lv - 0.25 * ha) and (cl < lv) for lv in lvls):
                e_req, is_lim, note = cl, False, "MID_Q60"
            else:
                continue
        else:  # SW1_LIM
            if bd == 1:
                below = [lv for lv in lvls if lv < cl]
                if not below:
                    continue
                e_req, is_lim, note = max(below), True, "MID_LIM"
            else:
                above = [lv for lv in lvls if lv > cl]
                if not above:
                    continue
                e_req, is_lim, note = min(above), True, "MID_LIM"

        sl_px = _resolve_swing_sl(d, i, e_req, bd, sl_mode)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(SwingSignal(bar=i, direction=bd, setup="SW1_MID_PULL", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=8, note=note))
    return out


def detect_sw2_asia_judas(
    d: dict,
    bias_arr: np.ndarray,
    filt: str,
    win_mode: str,
    entry_mode: str,       # SW2_CLS | SW2_EQ50
    sl_mode: str,
) -> List[SwingSignal]:
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    arh, arl = d["asia_run_h"], d["asia_run_l"]
    sh10, sl10 = d["sw_hi10"], d["sw_lo10"]
    lo_hm = 420 if win_mode == "W_00_05" else 540
    seen_day = set()
    out: List[SwingSignal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (lo_hm <= fx_hm[i] < 720):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(sh10[i]) or math.isnan(sl10[i]):
            continue
        if not _pass_anti_flat(d, i, filt):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a = float(atr[i])
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        lo2, hi2 = min(lo, float(l[i - 1])), max(hi, float(h[i - 1]))
        if abs(cl - op) < 0.35 * a or _close_qual(o, h, l, c, i, bd) < 0.60:
            continue

        trig, note = False, ""
        if bd == 1 and cl > op:
            sw_a = (not math.isnan(arl[i])) and lo2 < float(arl[i]) and cl > float(arl[i])
            sw_s = lo2 < float(sl10[i]) and cl > float(sl10[i])
            if sw_a or sw_s:
                trig, note = True, ("ASIA" if sw_a else "SW10")
        elif bd == -1 and cl < op:
            sw_a = (not math.isnan(arh[i])) and hi2 > float(arh[i]) and cl < float(arh[i])
            sw_s = hi2 > float(sh10[i]) and cl < float(sh10[i])
            if sw_a or sw_s:
                trig, note = True, ("ASIA" if sw_a else "SW10")
        if not trig:
            continue

        if entry_mode == "SW2_EQ50":
            e_req, is_lim, note = 0.5 * (op + cl), True, f"{note}_EQ50"
        else:
            e_req, is_lim, note = cl, False, f"{note}_CLS"

        sl_px = _resolve_swing_sl(d, i, e_req, bd, sl_mode)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(SwingSignal(bar=i, direction=bd, setup="SW2_ASIA_JUDAS", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=6, note=note))
    return out


def detect_sw3_1h_fvg_pull(
    d: dict,
    bias_arr: np.ndarray,
    filt: str,
    win_mode: str,
    entry_mode: str,       # SW3_FVG_OR_E20 | SW3_H1E20_TOUCH
    sl_mode: str,
) -> List[SwingSignal]:
    o, h, l, c, atr, h1a, h1e20, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["h1_atr14"], d["h1_e20"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    sh6, sl6 = d["sw_hi6"], d["sw_lo6"]
    lo_hm = 420 if win_mode == "W_00_05" else 540
    seen_day = set()
    out: List[SwingSignal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (lo_hm <= fx_hm[i] < 720):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(atr[i]) or atr[i] <= 0 or math.isnan(h1e20[i]) or math.isnan(h1a[i]) or h1a[i] <= 0:
            continue
        if not _pass_anti_flat(d, i, filt):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a, ha, e20 = float(atr[i]), float(h1a[i]), float(h1e20[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])

        if entry_mode == "SW3_H1E20_TOUCH":
            if abs(cl - op) < 0.30 * a or _close_qual(o, h, l, c, i, bd) < 0.60:
                continue
            if bd == 1 and cl > op and lo <= e20 + 0.15 * ha and cl > e20:
                e_req, is_lim, note = cl, False, "E20_TCH"
            elif bd == -1 and cl < op and hi >= e20 - 0.15 * ha and cl < e20:
                e_req, is_lim, note = cl, False, "E20_TCH"
            else:
                continue
        else:  # SW3_FVG_OR_E20
            if math.isnan(sh6[i]) or math.isnan(sl6[i]) or abs(cl - op) < 0.40 * a or _close_qual(o, h, l, c, i, bd) < 0.60:
                continue
            brk = (bd == 1 and cl > op and cl > float(sh6[i]) and c1 <= float(sh6[i])) or (
                bd == -1 and cl < op and cl < float(sl6[i]) and c1 >= float(sl6[i])
            )
            if not brk:
                continue
            fvg_sz = (lo - float(h[i - 2])) if bd == 1 else (float(l[i - 2]) - hi)
            if fvg_sz >= 0.20 * a:
                e_req, is_lim, note = (min(lo, cl) if bd == 1 else max(hi, cl)), True, "FVG"
            elif (bd == 1 and e20 < cl) or (bd == -1 and e20 > cl):
                e_req, is_lim, note = e20, True, "H1E20"
            else:
                e_req, is_lim, note = 0.5 * (op + cl), True, "EQ50"

        sl_px = _resolve_swing_sl(d, i, e_req, bd, sl_mode)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(SwingSignal(bar=i, direction=bd, setup="SW3_1H_PULL", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=8, note=note))
    return out


# ── Strict Swing Simulator (Max 1/day, SL before TP, Time Exit & H1 Trailing) ────────────────────
def run_swing_sim(
    d: dict,
    signals: List[SwingSignal],
    spec: AssetSpec,
    in_oos: bool,
    exit_time: str = "T_1600",        # T_1000 | T_1200 | T_1600
    exit_mode: str = "E_LOCK15_3R",   # E_TIME_ONLY | E_TIME_LOCK125 | E_LOCK15_3R | E_STEP_4R | E_H1_TRAIL
    risk_pct: float = 0.01,
    collect_diag: bool = False,
) -> dict:
    o, h, l, c, spr_pts, n_tot = d["o"], d["h"], d["l"], d["c"], d["spr_pts"], d["n"]
    fx_hm, fx_day = d["fx_hm"], d["fx_day"]
    h1_hi2, h1_lo2, h1_atr = d["h1_sw_hi2"], d["h1_sw_lo2"], d["h1_atr14"]
    split_mask = d["is_oos"] if in_oos else d["is_train"]
    ny_ts = d["ny_ts"]
    years = ny_ts.dt.year.values
    slip_px = spec.slippage_price

    eod_fhm = 1005 if exit_time == "T_1000" else (1125 if exit_time == "T_1200" else 1365)
    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    busy_until = -1
    day_cnt: Dict[int, int] = {}
    daily_pnl: Dict[int, float] = {}

    raw_p, net_p, hrs, yrs, sl_pcts = [], [], [], [], []
    hit_2r = hit_3r = hit_4r = 0
    diag_logs: List[dict] = []
    diag_start = 20261109  # Local CSV ends 2026-11-27 09:45 NY

    for sig in signals:
        if sig.bar < 0 or sig.bar + 1 >= n_tot or not split_mask[sig.bar]:
            continue
        if sig.bar <= busy_until or day_cnt.get(sig.fx_day, 0) >= 1:
            continue

        d_sign = sig.direction
        sl_px = sig.sl_px
        fb = -1
        re = sig.entry_req
        ae = sig.entry_req

        if not sig.is_limit:
            fb = sig.bar + 1
            if not split_mask[fb] or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
                continue
            sp = float(spr_pts[fb])
            re = float(o[fb])
            ae = (re + sp + slip_px) if d_sign == 1 else (re - slip_px)
        else:
            tp_inv = sig.entry_req + d_sign * 2.0 * abs(sig.entry_req - sl_px)
            for j in range(sig.bar + 1, min(n_tot - 1, sig.bar + sig.lim_bars) + 1):
                if not split_mask[j] or int(fx_day[j]) != sig.fx_day or int(fx_hm[j]) >= eod_fhm:
                    break
                spj = float(spr_pts[j])
                if (d_sign == 1 and l[j] <= sl_px) or (d_sign == -1 and h[j] + spj >= sl_px):
                    break
                if (d_sign == 1 and h[j] >= tp_inv) or (d_sign == -1 and l[j] + spj <= tp_inv):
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

        if fb < 0 or not split_mask[fb] or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
            continue
        rd = abs(ae - sl_px)
        rrd = abs(re - sl_px)
        if (d_sign == 1 and ae <= sl_px) or (d_sign == -1 and ae >= sl_px) or rd <= 0.10:
            continue

        tp_rr = 3.0 if exit_mode == "E_LOCK15_3R" else (4.0 if exit_mode == "E_STEP_4R" else 99.0)
        tp_px = ae + d_sign * tp_rr * rd
        rtp_px = re + d_sign * tp_rr * rrd

        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        mfav = 0.0
        locked2 = locked3 = trail_on = False
        exb = -1
        ex_rsn = "TIME"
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
                ex_rsn = "TRAIL" if trail_on else ("LOCK" if locked2 else "SL")
                epx = (min(float(o[k]), slc) - slip_px) if d_sign == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                rpnl = d_sign * (rslc - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            # 2. Target hit (if fixed TP mode)
            if tp_rr < 50.0 and ((d_sign == 1 and bhi >= tp_px) or (d_sign == -1 and alo <= tp_px)):
                mfav = max(mfav, tp_rr * rd)
                exb = k
                ex_rsn = f"TP_{tp_rr:.0f}R"
                rpnl = d_sign * (rtp_px - re) * lots * spec.usd_per_unit
                egr = d_sign * (tp_px - ae) * lots * spec.usd_per_unit
                break

            # 3. Evening time exit
            if int(fx_day[k]) != sig.fx_day or int(fx_hm[k]) >= eod_fhm:
                exb = k
                ex_rsn = exit_time
                epx = (float(c[k]) - slip_px) if d_sign == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d_sign * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            fk = (bhi - ae) if d_sign == 1 else (ae - alo)
            if fk > mfav:
                mfav = fk
            beq = bal + d_sign * ((bhi if d_sign == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            if exit_mode == "E_TIME_LOCK125" and not locked2 and mfav >= 2.0 * rd:
                locked2 = True
                slc, rslc = ae + d_sign * 1.25 * rd, re + d_sign * 1.25 * rrd
            elif exit_mode == "E_LOCK15_3R" and not locked2 and mfav >= 2.0 * rd:
                locked2 = True
                slc, rslc = ae + d_sign * 1.50 * rd, re + d_sign * 1.50 * rrd
            elif exit_mode == "E_STEP_4R":
                if not locked2 and mfav >= 2.0 * rd:
                    locked2 = True
                    slc, rslc = ae + d_sign * 1.25 * rd, re + d_sign * 1.25 * rrd
                if not locked3 and mfav >= 3.0 * rd:
                    locked3 = True
                    slc, rslc = ae + d_sign * 2.25 * rd, re + d_sign * 2.25 * rrd
            elif exit_mode == "E_H1_TRAIL" and mfav >= 1.5 * rd:
                trail_on = True
                ha_k = float(h1_atr[k]) if (not math.isnan(h1_atr[k]) and h1_atr[k] > 0) else 5.0
                if d_sign == 1 and not math.isnan(h1_lo2[k]):
                    cand = float(h1_lo2[k]) - 0.10 * ha_k
                    if cand > slc and cand < float(c[k]):
                        slc = rslc = cand
                elif d_sign == -1 and not math.isnan(h1_hi2[k]):
                    cand = float(h1_hi2[k]) + 0.10 * ha_k
                    if cand < slc and cand > float(c[k]) + spk:
                        slc = rslc = cand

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
        day_cnt[sig.fx_day] = 1
        daily_pnl[sig.fx_day] = daily_pnl.get(sig.fx_day, 0.0) + npnl

        if collect_diag and sig.fx_day >= diag_start:
            diag_logs.append({
                "Fill_NY": ny_ts.iloc[fb].strftime("%Y-%m-%d %H:%M"),
                "Setup": sig.setup, "Dir": "LONG" if d_sign == 1 else "SHORT",
                "Entry": round(ae, 2), "SL%": round(rd / max(ae, 1e-9) * 100.0, 3),
                "Exit": ex_rsn, "Hold_h": round((exb - fb) * 15.0 / 60.0, 2),
                "Net_R": round(npnl / max(rusd, 1e-9), 2), "Net$": round(npnl, 2), "Note": sig.note,
            })

    gp = sum(x for x in net_p if x > 0)
    gl = -sum(x for x in net_p if x < 0)
    yn, yr = {}, {}
    for yy, npv, rpv in zip(yrs, net_p, raw_p):
        yn[yy] = yn.get(yy, 0.0) + npv
        yr[yy] = yr.get(yy, 0.0) + rpv
    return {
        "N": len(net_p),
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else (99.0 if gp > 0 else 0.0),
        "MaxDD%": max_dd,
        "AvgSL%": float(sum(sl_pcts) / len(sl_pcts)) if sl_pcts else 0.0,
        "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
        "h2": hit_2r, "h3": hit_3r, "h4": hit_4r,
        "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl,
        "daily_pnl": daily_pnl, "diag_logs": diag_logs,
    }


def eval_swing(
    d: dict,
    spec: AssetSpec,
    signals: List[SwingSignal],
    name: str,
    group: str,
    exit_time: str = "T_1600",
    exit_mode: str = "E_LOCK15_3R",
    risk_pct: float = 0.01,
    collect_diag: bool = False,
) -> dict:
    tr = run_swing_sim(d, signals, spec, False, exit_time, exit_mode, risk_pct, False)
    oos = run_swing_sim(d, signals, spec, True, exit_time, exit_mode, risk_pct, collect_diag)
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
    dp_all = dict(tr["daily_pnl"])
    for k, v in oos["daily_pnl"].items():
        dp_all[k] = dp_all.get(k, 0.0) + v

    return {
        "Group": group, "Variant": name, "N": n_t, "Tr/Wk": round(tr_wk, 2),
        "Win%": round((tot_w / n_t * 100.0) if n_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3),
        "2R%": h2r, "3R%": h3r, "4R%": h4r,
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oos["Raw$"], 2), "ALL_Raw$": round(all_raw, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oos["Net$"], 2), "ALL_Net$": round(all_net, 2),
        "PF": round(pf, 2), "MaxDD%": round(max_dd, 2), "AvgHoldH": round(avg_h, 2),
        "PosYrs": f"{pos_yrs}/6", "BothPos": both_pos,
        "yn": yn, "yr": yr, "daily_pnl": dp_all, "diag_logs": oos["diag_logs"],
    }


def _v1_daily_pnl(d: dict, spec: AssetSpec, risk_pct: float = 0.005) -> Tuple[dict, dict, Dict[int, float]]:
    """Run exact XAU Core V1 (C1_BASE + C2) daily PnL by fx_day for correlation/combination."""
    b_v1 = compute_fast_bias(d, "BIAS_1H_MID")
    s1 = detect_c1_asia_bo(d, b_v1, "F_RVOL_090", "FVG_OR_LVL", "SL_BAR", 10)
    s2 = detect_c2_lon_pdhl_acc(d, b_v1, "F_RVOL_090", "FVG_EDGE", "SL_ATR12", 10)
    sigs = merge_sigs(s1, s2)
    # Build per-day pnl directly with a lightweight replay matching run_core_sim
    o, h, l, c, spr_pts, n_tot = d["o"], d["h"], d["l"], d["c"], d["spr_pts"], d["n"]
    fx_hm, fx_day = d["fx_hm"], d["fx_day"]
    slip_px = spec.slippage_price

    daily: Dict[int, float] = {}
    tot_n = 0
    tot_net = 0.0
    gp = gl = 0.0
    for in_oos in (False, True):
        split_mask = d["is_oos"] if in_oos else d["is_train"]
        bal = INITIAL_BALANCE
        busy_until = -1
        day_cnt: Dict[int, int] = {}
        for sig in sigs:
            if sig.bar < 0 or sig.bar + 1 >= n_tot or not split_mask[sig.bar]:
                continue
            if sig.bar <= busy_until or day_cnt.get(sig.fx_day, 0) >= 2:
                continue
            ds, slp, eod_fhm = sig.direction, sig.sl_px, 1365
            fb = -1
            ae = sig.entry_req
            tp_inv = sig.entry_req + ds * 2.0 * abs(sig.entry_req - slp)
            for j in range(sig.bar + 1, min(n_tot - 1, sig.bar + sig.lim_bars) + 1):
                if not split_mask[j] or int(fx_day[j]) != sig.fx_day or int(fx_hm[j]) >= eod_fhm:
                    break
                spj = float(spr_pts[j])
                if (ds == 1 and l[j] <= slp) or (ds == -1 and h[j] + spj >= slp):
                    break
                if (ds == 1 and h[j] >= tp_inv) or (ds == -1 and l[j] + spj <= tp_inv):
                    break
                if ds == 1 and (l[j] + spj <= sig.entry_req <= h[j] + spj or o[j] + spj <= sig.entry_req):
                    ae = (min(float(o[j]), sig.entry_req) if o[j] < sig.entry_req else sig.entry_req) + slip_px * 0.5
                    fb = j
                    break
                if ds == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                    ae = (max(float(o[j]), sig.entry_req) if o[j] > sig.entry_req else sig.entry_req) - slip_px * 0.5
                    fb = j
                    break
            if fb < 0 or not split_mask[fb] or int(fx_day[fb]) != sig.fx_day or int(fx_hm[fb]) >= eod_fhm:
                continue
            rd = abs(ae - slp)
            if (ds == 1 and ae <= slp) or (ds == -1 and ae >= slp) or rd <= 0.10:
                continue
            tp_px = ae + ds * 3.0 * rd
            rusd = bal * risk_pct
            lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
            slc = slp
            mfav = 0.0
            locked2 = False
            exb = -1
            egr = 0.0
            end_k = min(n_tot - 1, fb + 96)
            for k in range(fb, end_k + 1):
                spk = float(spr_pts[k])
                blo, bhi = float(l[k]), float(h[k])
                alo, ahi = blo + spk, bhi + spk
                if (ds == 1 and blo <= slc) or (ds == -1 and ahi >= slc):
                    exb = k
                    epx = (min(float(o[k]), slc) - slip_px) if ds == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                    egr = ds * (epx - ae) * lots * spec.usd_per_unit
                    break
                if (ds == 1 and bhi >= tp_px) or (ds == -1 and alo <= tp_px):
                    exb = k
                    egr = ds * (tp_px - ae) * lots * spec.usd_per_unit
                    break
                if int(fx_day[k]) != sig.fx_day or int(fx_hm[k]) >= eod_fhm:
                    exb = k
                    epx = (float(c[k]) - slip_px) if ds == 1 else (float(c[k]) + spk + slip_px)
                    egr = ds * (epx - ae) * lots * spec.usd_per_unit
                    break
                fk = (bhi - ae) if ds == 1 else (ae - alo)
                if fk > mfav:
                    mfav = fk
                if not locked2 and mfav >= 2.0 * rd:
                    locked2 = True
                    slc = ae + ds * 1.5 * rd
            if exb < 0:
                exb = end_k
                spk = float(spr_pts[exb])
                epx = (float(c[exb]) - slip_px) if ds == 1 else (float(c[exb]) + spk + slip_px)
                egr = ds * (epx - ae) * lots * spec.usd_per_unit
            npnl = egr - spec.comm_per_lot * lots
            bal += npnl
            tot_n += 1
            tot_net += npnl
            if npnl > 0:
                gp += npnl
            else:
                gl -= npnl
            busy_until = max(busy_until, exb)
            day_cnt[sig.fx_day] = day_cnt.get(sig.fx_day, 0) + 1
            daily[sig.fx_day] = daily.get(sig.fx_day, 0.0) + npnl
    # Also return canonical V1 1.0% reference
    tr_v1 = run_core_sim(d, sigs, spec, False, "X_LOCK15_3R", 2, 0.01)
    oos_v1 = run_core_sim(d, sigs, spec, True, "X_LOCK15_3R", 2, 0.01)
    return (
        {"N": tot_n, "Net$": tot_net, "PF": (gp / gl if gl > 0 else 0.0)},
        {"N": tr_v1["N"] + oos_v1["N"], "Net$": tr_v1["Net$"] + oos_v1["Net$"], "PF": (tr_v1["gp"] + oos_v1["gp"]) / max(tr_v1["gl"] + oos_v1["gl"], 1e-9), "MaxDD%": max(tr_v1["MaxDD%"], oos_v1["MaxDD%"])},
        daily,
    )


def main() -> None:
    print("Loading XAUUSD M5 -> TZ_NY causal M15/H1/H4/D1 bundle for V14 Intraday Swing...")
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    d_raw = load_instrument_ny("XAUUSD", slip_pts=spec.slippage_price)
    d = enrich_swing_features(d_raw)
    print(f"Dataset span: {d['ny_ts'].iloc[0]} -> {d['ny_ts'].iloc[-1]} ({d['weeks_span']:.1f} weeks, {d['n']} M15 bars)")

    bias_modes = ("B_4H_1H", "B_4H_MID", "B_VOTE_2OF3", "B_1H_MID")
    bias_arrays = {bm: compute_swing_bias(d, bm) for bm in bias_modes}
    filts = ("F_NONE", "F_H1SP", "F_H1SP_KER")
    wins = ("W_00_05", "W_02_05")

    model_defs = [
        ("SW1_Q60", lambda ba, ft, wm, slm: detect_sw1_mid_pull(d, ba, ft, wm, "SW1_Q60", slm)),
        ("SW1_LIM", lambda ba, ft, wm, slm: detect_sw1_mid_pull(d, ba, ft, wm, "SW1_LIM", slm)),
        ("SW2_CLS", lambda ba, ft, wm, slm: detect_sw2_asia_judas(d, ba, ft, wm, "SW2_CLS", slm)),
        ("SW2_EQ50", lambda ba, ft, wm, slm: detect_sw2_asia_judas(d, ba, ft, wm, "SW2_EQ50", slm)),
        ("SW3_FVG_E20", lambda ba, ft, wm, slm: detect_sw3_1h_fvg_pull(d, ba, ft, wm, "SW3_FVG_OR_E20", slm)),
        ("SW3_E20_TCH", lambda ba, ft, wm, slm: detect_sw3_1h_fvg_pull(d, ba, ft, wm, "SW3_H1E20_TOUCH", slm)),
    ]

    # ── STAGE A: Bias x Anti-Flat x Window Race (across E_LOCK15_3R, E_TIME_ONLY, E_H1_TRAIL) ──
    stage_a_rows: List[dict] = []
    top_cfg_per_model: Dict[str, Tuple[str, str, str, dict]] = {}
    stage_b_cfgs: Dict[str, List[Tuple[str, str, str]]] = {}
    for mname, mfn in model_defs:
        m_lock_rows = []
        m_time_rows = []
        m_trail_rows = []
        for bm in bias_modes:
            ba = bias_arrays[bm]
            for ft in filts:
                for wm in wins:
                    sg = mfn(ba, ft, wm, "SL_H1_085")
                    rl = eval_swing(d, spec, sg, f"{mname} | {bm} | {ft} | {wm} | LOCK15", f"SA_{mname}", "T_1600", "E_LOCK15_3R")
                    rt = eval_swing(d, spec, sg, f"{mname} | {bm} | {ft} | {wm} | TIME", f"SA_{mname}", "T_1600", "E_TIME_ONLY")
                    rh = eval_swing(d, spec, sg, f"{mname} | {bm} | {ft} | {wm} | H1TR", f"SA_{mname}", "T_1600", "E_H1_TRAIL")
                    rl["_meta"] = rt["_meta"] = rh["_meta"] = (bm, ft, wm)
                    m_lock_rows.append(rl)
                    m_time_rows.append(rt)
                    m_trail_rows.append(rh)
                    stage_a_rows.append(rl)

        def _pick_sa(rlist: List[dict]) -> dict:
            bp = [r for r in rlist if r["BothPos"] and r["N"] >= 40]
            return max(bp if bp else rlist, key=lambda x: (x["PosYrs"] == "6/6", x["PF"], x["ALL_Net$"]))

        bw_lock = _pick_sa(m_lock_rows)
        bw_time = _pick_sa(m_time_rows)
        bw_trail = _pick_sa(m_trail_rows)
        top_cfg_per_model[mname] = (*bw_lock["_meta"], bw_lock)

        # Keep top distinct (bm, ft, wm) from TIME and TRAIL, plus anti-flat F_H1SP/F_H1SP_KER on B_4H_1H|W_02_05 for SW1_Q60 & SW3_E20_TCH
        picked: List[Tuple[str, str, str]] = []
        for cand_m in (bw_time["_meta"], bw_trail["_meta"], bw_lock["_meta"]):
            if cand_m not in picked and len(picked) < 2:
                picked.append(cand_m)
        if mname in ("SW1_Q60", "SW3_E20_TCH"):
            for extra_m in (("B_4H_1H", "F_H1SP", "W_02_05"), ("B_4H_1H", "F_H1SP_KER", "W_02_05")):
                if extra_m not in picked:
                    picked.append(extra_m)
        stage_b_cfgs[mname] = picked

    print("\n--- STAGE A: TOP BIAS/FILTER/WINDOW PER ENTRY MODEL (SL_H1_085, T_1600, E_LOCK15_3R) ---")
    sa_disp = [top_cfg_per_model[m][3] for m, _ in model_defs]
    print(pd.DataFrame(sa_disp)[["Variant", "N", "Tr/Wk", "Win%", "AvgSL%", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]].to_string(index=False))

    # ── STAGE B: SL x Exit Time x Lock/Trail Race on Selected Configs per Model ────────
    sl_modes = ("SL_H1_085", "SL_H1_100", "SL_ASIA_OPP")
    ex_times = ("T_1000", "T_1200", "T_1600")
    ex_modes = ("E_TIME_ONLY", "E_TIME_LOCK125", "E_LOCK15_3R", "E_STEP_4R", "E_H1_TRAIL")

    stage_b_rows: List[dict] = []
    b_sig_map: Dict[str, Tuple[List[SwingSignal], str, str, str, str, str, str]] = {}
    for mname, mfn in model_defs:
        for bm_w, ft_w, wm_w in stage_b_cfgs[mname]:
            ba = bias_arrays[bm_w]
            for slm in sl_modes:
                sg = mfn(ba, ft_w, wm_w, slm)
                for et in ex_times:
                    for em in ex_modes:
                        nm = f"{mname} | {bm_w}+{ft_w}+{wm_w} | {slm} | {et} | {em}"
                        r = eval_swing(d, spec, sg, nm, f"SB_{mname}", et, em)
                        stage_b_rows.append(r)
                        b_sig_map[nm] = (sg, mname, bm_w, ft_w, wm_w, slm, f"{et}|{em}")

    # ── STAGE C: Hard Gate Check (BothPos, 6/6, PF>=1.40) + 0.5% Prop Risk DD <= 7.0% ──
    pre_pass = [r for r in stage_b_rows if r["BothPos"] and r["PosYrs"] == "6/6" and r["PF"] >= 1.40 and r["N"] >= 60]
    print(f"\n[STAGE B PRE-PASS] {len(pre_pass)} / {len(stage_b_rows)} passed BothPos, 6/6, PF>=1.40, N>=60. Checking 0.5% Prop Risk (DD<=7.0%)...")

    prop_rows: List[dict] = []
    qualified: List[Tuple[dict, dict]] = []
    for r1 in sorted(pre_pass, key=lambda x: (x["ALL_Net$"], x["PF"]), reverse=True):
        sg, _, _, _, _, _, et_em = b_sig_map[r1["Variant"]]
        et, em = et_em.split("|")
        r05 = eval_swing(d, spec, sg, f"PROP_0.5%_{r1['Variant']}", "PROP05", et, em, risk_pct=0.005)
        prop_rows.append(r05)
        if r05["MaxDD%"] <= 7.00:
            qualified.append((r1, r05))

    # Pick winner (or best non-passing diagnostic reference if qualified is empty)
    if qualified:
        winner_r1, winner_r05 = max(qualified, key=lambda pr: pr[0]["ALL_Net$"])
        gate_passed = True
    else:
        bp_b = [r for r in stage_b_rows if r["BothPos"] and r["N"] >= 60]
        winner_r1 = max(bp_b if bp_b else stage_b_rows, key=lambda x: (x["PosYrs"] == "6/6", x["PF"], x["ALL_Net$"]))
        sg_w, _, _, _, _, _, et_em_w = b_sig_map[winner_r1["Variant"]]
        et_w, em_w = et_em_w.split("|")
        winner_r05 = eval_swing(d, spec, sg_w, f"PROP_0.5%_{winner_r1['Variant']}", "PROP05", et_w, em_w, risk_pct=0.005)
        gate_passed = False

    w_sg, w_mname, w_bm, w_ft, w_wm, w_slm, w_et_em = b_sig_map[winner_r1["Variant"]]
    w_et, w_em = w_et_em.split("|")
    w_diag_full = eval_swing(d, spec, w_sg, winner_r1["Variant"], "WIN_DIAG", w_et, w_em, risk_pct=0.01, collect_diag=True)

    # ── STAGE D: Correlation & Combination with XAU Core V1 ───────────────────────────
    v1_05_stat, v1_10_stat, v1_dp05 = _v1_daily_pnl(d, spec, risk_pct=0.005)
    sw_dp05 = winner_r05["daily_pnl"]
    all_days = sorted(set(v1_dp05.keys()) | set(sw_dp05.keys()))
    v1_s = np.array([v1_dp05.get(day, 0.0) for day in all_days], dtype=np.float64)
    sw_s = np.array([sw_dp05.get(day, 0.0) for day in all_days], dtype=np.float64)
    corr_all = float(np.corrcoef(v1_s, sw_s)[0, 1]) if (np.std(v1_s) > 0 and np.std(sw_s) > 0) else 0.0
    both_act = (v1_s != 0) & (sw_s != 0)
    corr_act = float(np.corrcoef(v1_s[both_act], sw_s[both_act])[0, 1]) if int(both_act.sum()) >= 5 else 0.0

    comb_eq = INITIAL_BALANCE
    comb_peak = INITIAL_BALANCE
    comb_dd = 0.0
    comb_yr: Dict[int, float] = {}
    comb_gp = comb_gl = 0.0
    for day, p1, p2 in zip(all_days, v1_s, sw_s):
        tot = float(p1 + p2)
        if tot == 0.0:
            continue
        comb_eq += tot
        comb_peak = max(comb_peak, comb_eq)
        comb_dd = max(comb_dd, (comb_peak - comb_eq) / comb_peak * 100.0)
        yy = day // 10000
        comb_yr[yy] = comb_yr.get(yy, 0.0) + tot
        if tot > 0:
            comb_gp += tot
        else:
            comb_gl -= tot
    comb_net = float(sum(v1_s + sw_s))
    comb_pf = comb_gp / comb_gl if comb_gl > 0 else 0.0
    comb_pos_yrs = sum(1 for y in ALL_YEARS if comb_yr.get(y, 0.0) > 0)

    # ── Write Report ──────────────────────────────────────────────────────────────────
    cols = ["Variant", "N", "Tr/Wk", "Win%", "AvgSL%", "2R%", "3R%", "4R%", "AvgHoldH", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]
    yr_w = " | ".join(f"{y}: ${winner_r1['yn'][y]:,.0f}/${winner_r1['yr'][y]:,.0f}" for y in ALL_YEARS)

    lines = [
        "<!-- Tarih / Saat: 2026-12-18 23:45 (+03:00) -->",
        "# `V14` `SMC_XAU_Intraday_Swing_V1` (`XAUUSD`) — Sabah Bias → Gün İçi Swing Araştırma Raporu",
        "",
        "> [!IMPORTANT]",
        "> **Sert Kabul Çıtası:** `$7/lot ECN` altında `BothPos=True`, **`6/6` yıl pozitif (`2021–2026`)**, **`PF >= 1.40`**, **`%0.5` Prop riskte `MaxDD <= 7.0%`**. Günde maks `1` işlem, aynı anda `1` pozisyon.",
        f"> **Veri Kapsamı:** `{d['ny_ts'].iloc[0]}` → `{d['ny_ts'].iloc[-1]}` (`{d['weeks_span']:.1f}` hafta, `{d['n']}` M15 bar). Sıfır lookahead (`Europe/Athens -> UTC -> America/New_York`, SL önce kontrol).",
        "",
        "## 1. Yönetici Özeti & Kabul Kararı",
        "",
        f"- **Kabul Çıtası Durumu:** **`{'GEÇTİ (ADOPT-CANDIDATE)' if gate_passed else 'GEÇEMEDİ (REJECT)'}`** — Uygun aday sayısı: **`{len(qualified)}`** (`pre_pass={len(pre_pass)}` / `{len(stage_b_rows)}`)",
        f"- **Seçilen Model:** `{winner_r1['Variant']}`",
        f"- **`%1.0` Risk (`$10,000`):** `N={winner_r1['N']} ({winner_r1['Tr/Wk']}/hf)` | `Win%={winner_r1['Win%']}%` | `AvgSL={winner_r1['AvgSL%']}%` | `Ort. Süre={winner_r1['AvgHoldH']}h` | `2R/3R/4R={winner_r1['2R%']}%/{winner_r1['3R%']}%/{winner_r1['4R%']}%`",
        f"- **`Raw $0`:** `TR ${winner_r1['TR_Raw$']:,.2f}` | `OOS ${winner_r1['OOS_Raw$']:,.2f}` | **`ALL ${winner_r1['ALL_Raw$']:,.2f}`**",
        f"- **`$7/lot` ECN:** `TR ${winner_r1['TR_Net$']:,.2f}` | `OOS ${winner_r1['OOS_Net$']:,.2f}` | **`ALL ${winner_r1['ALL_Net$']:,.2f}`** (`PF={winner_r1['PF']}`, `MaxDD={winner_r1['MaxDD%']}%`, `PosYrs={winner_r1['PosYrs']}`)",
        f"- **`%0.5` Prop Risk:** `ALL_Raw=${winner_r05['ALL_Raw$']:,.2f}` | `ALL_Net=${winner_r05['ALL_Net$']:,.2f}` | `PF={winner_r05['PF']}` | **`MaxDD={winner_r05['MaxDD%']}%`** | `{winner_r05['PosYrs']}` yıl",
        f"- **2021–2026 Yıllık (Net/Raw · `%1.0`):** `{yr_w}`",
        "",
        "## 2. `XAU Core V1` ile Korelasyon & Paralel Birleşim (`%0.5` + `%0.5` Risk)",
        "",
        "| Strateji | N | Net$ | PF | MaxDD% | Pozitif Yıl | Günlük Korelasyon |",
        "|---|---:|---:|---:|---:|---|---|",
        f"| `XAU Core V1` (`%0.5` Risk) | {v1_05_stat['N']} | ${v1_05_stat['Net$']:,.2f} | {v1_05_stat['PF']:.2f} | — | 6/6 | — |",
        f"| `XAU Intraday Swing` (`%0.5` Risk) | {winner_r05['N']} | ${winner_r05['ALL_Net$']:,.2f} | {winner_r05['PF']:.2f} | {winner_r05['MaxDD%']:.2f}% | {winner_r05['PosYrs']} | Tüm gün: `{corr_all:.3f}` / Ortak aktif (`{int(both_act.sum())}`g): `{corr_act:.3f}` |",
        f"| **Birleşik (`V1 + Swing`, `%0.5 + %0.5`)** | **{v1_05_stat['N'] + winner_r05['N']}** | **${comb_net:,.2f}** | **{comb_pf:.2f}** | **{comb_dd:.2f}%** | **{comb_pos_yrs}/6** | — |",
        "",
        f"_(Referans: `XAU Core V1 %1.0` = `N={v1_10_stat['N']}, ALL_Net=${v1_10_stat['Net$']:,.2f}, PF={v1_10_stat['PF']:.2f}, MaxDD={v1_10_stat['MaxDD%']:.2f}%`)_",
        "",
        "## 3. Bölüm 1 & 2 — Model Başına En İyi Bias × Anti-Yatay × Pencere (`SL_H1_085, T_1600, E_LOCK15_3R`)",
        "",
        df_to_md(pd.DataFrame(sa_disp)[cols]),
        "",
        "## 4. Bölüm 3 — En İyi 25 Swing Varyantı (`SL × Çıkış Saati × Kilit/Trail`)",
        "",
        df_to_md(pd.DataFrame(sorted(stage_b_rows, key=lambda x: (x["PosYrs"] == "6/6", x["BothPos"], x["PF"] >= 1.40, x["ALL_Net$"]), reverse=True)[:25])[cols]),
        "",
        "### `%0.5` Prop Risk Doğrulaması (Tüm `BothPos + 6/6 + PF>=1.40` Adaylar)",
        "",
        df_to_md(pd.DataFrame(sorted(prop_rows, key=lambda x: (x["MaxDD%"] <= 7.0, x["ALL_Net$"]), reverse=True)[:25])[["Variant", "N", "Tr/Wk", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]]) if prop_rows else "_Hiçbir aday 6/6 + BothPos + PF>=1.40 ön elemesini geçemedi._",
        "",
        "## 5. Son 3 Hafta Teşhis Tablosu (`2026-11-09` – `2026-11-27`)",
        "",
        "> [!NOTE]",
        "> Yerel `XAUUSD_M5.csv` veri dosyası **`2026-11-27 09:45 NY`** tarihinde sona erdiği için `2026-12-01` – `2026-12-18` aralığı CSV'de yer almamaktadır; aşağıda son 3 haftalık (`2026-11-09` – `2026-11-27`) teşhis işlemleri verilmiştir.",
        "",
        df_to_md(pd.DataFrame(w_diag_full["diag_logs"])) if w_diag_full["diag_logs"] else "_Bu aralıkta gerçekleşen swing işlemi yok._",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {REPORT_PATH}")
    print(f"\n[GATE PASSED={gate_passed}] qualified={len(qualified)} | pre_pass={len(pre_pass)}")
    print(f"[WINNER] {winner_r1['Variant']}")
    print(f"  1.0%: N={winner_r1['N']} ({winner_r1['Tr/Wk']}/wk), Win={winner_r1['Win%']}%, AvgSL={winner_r1['AvgSL%']}%, Hold={winner_r1['AvgHoldH']}h, Raw=${winner_r1['ALL_Raw$']}, TR=${winner_r1['TR_Net$']}, OOS=${winner_r1['OOS_Net$']}, ALL=${winner_r1['ALL_Net$']}, PF={winner_r1['PF']}, DD={winner_r1['MaxDD%']}%, Yrs={winner_r1['PosYrs']}")
    print(f"  0.5%: Raw=${winner_r05['ALL_Raw$']}, Net=${winner_r05['ALL_Net$']}, PF={winner_r05['PF']}, DD={winner_r05['MaxDD%']}%, Yrs={winner_r05['PosYrs']}")
    print(f"  2021-2026 (Net/Raw): {yr_w}")
    print(f"  Corr vs V1: all={corr_all:.3f}, active={corr_act:.3f} (n={int(both_act.sum())}) | Combined 0.5+0.5: N={v1_05_stat['N'] + winner_r05['N']}, Net=${comb_net:,.2f}, PF={comb_pf:.2f}, DD={comb_dd:.2f}%, Yrs={comb_pos_yrs}/6")
    print(f"  Latest 3w trades: {len(w_diag_full['diag_logs'])}")
    if qualified:
        print("\nTop 10 QUALIFIED by ALL_Net$:")
        for r1, r05 in sorted(qualified, key=lambda pr: pr[0]["ALL_Net$"], reverse=True)[:10]:
            print(f"  {r1['Variant']} | N={r1['N']} ({r1['Tr/Wk']}/wk) | PF={r1['PF']} | AvgSL={r1['AvgSL%']}% | Hold={r1['AvgHoldH']}h | Net=${r1['ALL_Net$']} | DD0.5%={r05['MaxDD%']}% | Net0.5%=${r05['ALL_Net$']}")


if __name__ == "__main__":
    main()
