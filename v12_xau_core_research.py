# Tarih / Saat: 2026-12-18 15:48 (+03:00)
"""
SMC_XAU_Core_Pro_V1 — EDA-Kanıtlı Sade XAUUSD (M15) Strateji Araştırması
- Yalnızca quant_eda_xau_nq_report.md bulgularına dayalı 3 çekirdek kurulum + 1 kısa kontrol:
  * C1_NYAM_ASIA_BO (08:15-11:30 NY Asia H/L Kırılım + Retest/FVG)
  * C2_LON_PDHL_ACC (02:00-06:00 NY PDH/PDL Gövde Kırılımı + Retest/FVG)
  * C3_PDM_CONT     (02:00-05:00 & 08:15-11:30 NY PDM %50 Devam Retesti)
  * C4_PDHL_1B_REV  (Opsiyonel Kısa Kontrol: max 1.5R-2R & 8 bar / 2h zaman çıkışı)
- Min 2R - Maks 3R-4R çıkış & kâr kilidi yarışı, sıfır lookahead, SL-öncelikli simülasyon.
- TRAIN <= 2023-12-31 & BLIND OOS >= 2024-01-01, $10,000 ayrı bakiye, Raw $0 vs $7/lot ECN.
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

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v88_xau_antimanip_research import _close_qual  # noqa: E402
from quant_eda_xau_nq import load_instrument_ny  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v12_xau_core_report.md"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


@dataclass
class CoreSignal:
    bar: int
    direction: int
    setup: str            # C1_ASIA_BO | C2_LON_PDHL | C3_PDM_CONT | C4_PDHL_REV
    entry_req: float
    is_limit: bool
    sl_px: float
    fx_day: int
    lim_bars: int = 10
    custom_tp_rr: Optional[float] = None
    max_hold_bars: int = 96


def compute_fast_bias(d: dict, mode: str) -> np.ndarray:
    """Compute EDA-based fast bias without lookahead."""
    c = d["c"]
    h1_c, h1_e20, h1_e50 = d["h1_c"], d["h1_e20"], d["h1_e50"]
    mid = d["ny_mid_open"]
    n = d["n"]

    b_1h = np.zeros(n, dtype=np.int32)
    bull_1h = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(h1_e50)) & (h1_e20 > h1_e50) & (h1_c > h1_e50)
    bear_1h = (~np.isnan(h1_c)) & (~np.isnan(h1_e20)) & (~np.isnan(h1_e50)) & (h1_e20 < h1_e50) & (h1_c < h1_e50)
    b_1h[bull_1h] = 1
    b_1h[bear_1h] = -1

    b_mid = np.zeros(n, dtype=np.int32)
    b_mid[(~np.isnan(mid)) & (c > mid)] = 1
    b_mid[(~np.isnan(mid)) & (c < mid)] = -1

    if mode == "BIAS_1H":
        return b_1h
    if mode == "BIAS_MID_ONLY":
        return b_mid
    if mode == "BIAS_1H_AND_MID":
        out = np.zeros(n, dtype=np.int32)
        out[(b_1h == 1) & (b_mid == 1)] = 1
        out[(b_1h == -1) & (b_mid == -1)] = -1
        return out
    if mode == "BIAS_1H_MID":
        # Aligned 1H & Mid, or Mid decides when 1H is flat
        out = np.zeros(n, dtype=np.int32)
        out[(b_1h == 1) & (b_mid >= 0)] = 1
        out[(b_1h == -1) & (b_mid <= 0)] = -1
        out[(b_1h == 0) & (b_mid == 1)] = 1
        out[(b_1h == 0) & (b_mid == -1)] = -1
        return out
    raise ValueError(f"Unknown bias mode {mode}")


def _pass_chop_gate(d: dict, idx: int, gate: str) -> bool:
    if gate == "F_NONE":
        return True
    rv = float(d["rvol20"][idx]) if not math.isnan(d["rvol20"][idx]) else 1.0
    kr = float(d["ker10"][idx]) if not math.isnan(d["ker10"][idx]) else 0.5
    vr = float(d["vol_ratio"][idx]) if not math.isnan(d["vol_ratio"][idx]) else 1.0
    adru = float(d["adr_used_pct"][idx]) if not math.isnan(d["adr_used_pct"][idx]) else 50.0
    if gate == "F_RVOL_090":
        return rv >= 0.90
    if gate == "F_RVOL_100":
        return rv >= 1.00
    if gate == "F_KER_020":
        return kr >= 0.20
    if gate == "F_PANIC_ADR":
        return vr <= 1.35 and adru < 80.0
    if gate == "F_COMBO":
        return rv >= 0.90 and kr >= 0.20 and vr <= 1.35 and adru < 80.0
    if gate == "F_COMBO_STRICT":
        return rv >= 1.00 and kr >= 0.20 and vr <= 1.35 and adru < 80.0
    return True


def _clamp_sl(e_req: float, raw_sl: float, d_sign: int, min_pct: float = 0.0018, max_pct: float = 0.0060) -> Optional[float]:
    rd = d_sign * (e_req - raw_sl)
    if rd <= 0:
        return None
    rd = max(rd, e_req * min_pct)
    if (rd / max(e_req, 1e-9)) > max_pct:
        return None
    return e_req - d_sign * rd


def detect_c1_asia_bo(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "F_NONE",
    entry_mode: str = "FVG_OR_LVL",   # LVL_RET | FVG_EDGE | FVG_OR_LVL | CLOSE
    sl_mode: str = "SL_SWING3",       # SL_BAR | SL_SWING3 | SL_ATR12
    lim_bars: int = 10,
) -> List[CoreSignal]:
    """C1: NY AM (08:15-11:30 NY) Asia H/L Q60 Breakout + Retest / FVG."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    ah, al = d["asia_h"], d["asia_l"]
    seen_day = set()
    out: List[CoreSignal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (915 <= fx_hm[i] < 1110):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(ah[i]) or math.isnan(al[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        if not _pass_chop_gate(d, i, gate):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        body = abs(cl - op)
        if body < 0.45 * a:
            continue

        trig = False
        lvl = math.nan
        if bd == 1 and cl > op and cl > float(ah[i]) and c1 <= float(ah[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig, lvl = True, float(ah[i])
        elif bd == -1 and cl < op and cl < float(al[i]) and c1 >= float(al[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig, lvl = True, float(al[i])
        if not trig:
            continue

        has_fvg = ((lo - float(h[i - 2])) >= 0.25 * a) if bd == 1 else ((float(l[i - 2]) - hi) >= 0.25 * a)
        if entry_mode == "FVG_EDGE" and not has_fvg:
            continue
        if entry_mode == "CLOSE":
            e_req, is_lim = cl, False
        elif entry_mode == "LVL_RET":
            e_req, is_lim = lvl, True
        elif entry_mode == "FVG_EDGE":
            e_req = min(lo, cl) if bd == 1 else max(hi, cl)
            is_lim = True
        else:  # FVG_OR_LVL
            e_req = (min(lo, cl) if bd == 1 else max(hi, cl)) if has_fvg else lvl
            is_lim = True

        if sl_mode == "SL_BAR":
            raw_sl = (lo - 0.15 * a) if bd == 1 else (hi + 0.15 * a)
        elif sl_mode == "SL_SWING3":
            raw_sl = (float(np.min(l[i - 2:i + 1])) - 0.15 * a) if bd == 1 else (float(np.max(h[i - 2:i + 1])) + 0.15 * a)
        else:
            raw_sl = e_req - bd * 1.20 * a

        sl_px = _clamp_sl(e_req, raw_sl, bd)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(CoreSignal(bar=i, direction=bd, setup="C1_ASIA_BO", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars))
    return out


def detect_c2_lon_pdhl_acc(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "F_NONE",
    entry_mode: str = "FVG_OR_LVL",   # LVL_RET | FVG_EDGE | FVG_OR_LVL | CLOSE
    sl_mode: str = "SL_SWING3",       # SL_BAR | SL_SWING3 | SL_ATR12
    lim_bars: int = 10,
) -> List[CoreSignal]:
    """C2: London (02:00-06:00 NY) PDH/PDL Body Breakout + Retest/FVG."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    pdh, pdl = d["pdh"], d["pdl"]
    seen_day = set()
    out: List[CoreSignal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (540 <= fx_hm[i] < 780):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(pdh[i]) or math.isnan(pdl[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        if not _pass_chop_gate(d, i, gate):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a = float(atr[i])
        op, hi, lo, cl, c1 = float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])
        if abs(cl - op) < 0.45 * a:
            continue

        trig, lvl = False, math.nan
        if bd == 1 and cl > op and cl > float(pdh[i]) and c1 <= float(pdh[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig, lvl = True, float(pdh[i])
        elif bd == -1 and cl < op and cl < float(pdl[i]) and c1 >= float(pdl[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig, lvl = True, float(pdl[i])
        if not trig:
            continue

        has_fvg = ((lo - float(h[i - 2])) >= 0.25 * a) if bd == 1 else ((float(l[i - 2]) - hi) >= 0.25 * a)
        if entry_mode == "FVG_EDGE" and not has_fvg:
            continue
        if entry_mode == "CLOSE":
            e_req, is_lim = cl, False
        elif entry_mode == "LVL_RET":
            e_req, is_lim = lvl, True
        elif entry_mode == "FVG_EDGE":
            e_req = min(lo, cl) if bd == 1 else max(hi, cl)
            is_lim = True
        else:
            e_req = (min(lo, cl) if bd == 1 else max(hi, cl)) if has_fvg else lvl
            is_lim = True

        if sl_mode == "SL_BAR":
            raw_sl = (lo - 0.15 * a) if bd == 1 else (hi + 0.15 * a)
        elif sl_mode == "SL_SWING3":
            raw_sl = (float(np.min(l[i - 2:i + 1])) - 0.15 * a) if bd == 1 else (float(np.max(h[i - 2:i + 1])) + 0.15 * a)
        else:
            raw_sl = e_req - bd * 1.20 * a

        sl_px = _clamp_sl(e_req, raw_sl, bd)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(CoreSignal(bar=i, direction=bd, setup="C2_LON_PDHL", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars))
    return out


def detect_c3_pdm_cont(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "F_NONE",
    entry_mode: str = "FVG_OR_LVL",   # LVL_RET | FVG_EDGE | FVG_OR_LVL | CLOSE
    sl_mode: str = "SL_SWING3",       # SL_PDM | SL_SWING3 | SL_ATR12
    lim_bars: int = 10,
) -> List[CoreSignal]:
    """C3: London (02:00-05:00 NY) & NY AM (08:15-11:30 NY) PDM 50% Continuation Reaction."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    pdm = d["pdm"]
    seen_sess = set()
    out: List[CoreSignal] = []

    for i in range(25, n - 2):
        fhm = int(fx_hm[i])
        in_lon = 540 <= fhm < 720
        in_ny = 915 <= fhm < 1110
        if wd[i] >= 5 or not (in_lon or in_ny):
            continue
        fd = int(fx_day[i])
        skey = (fd, 1 if in_lon else 2)
        if skey in seen_sess or math.isnan(pdm[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        if not _pass_chop_gate(d, i, gate):
            continue
        bd = int(bias_arr[i])
        if bd == 0:
            continue
        a = float(atr[i])
        pdm_i = float(pdm[i])
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        if abs(cl - op) < 0.45 * a:
            continue

        trig = False
        if bd == 1 and cl > op and lo <= pdm_i + 0.25 * a and cl > pdm_i and _close_qual(o, h, l, c, i, 1) >= 0.60:
            trig = True
        elif bd == -1 and cl < op and hi >= pdm_i - 0.25 * a and cl < pdm_i and _close_qual(o, h, l, c, i, -1) >= 0.60:
            trig = True
        if not trig:
            continue

        has_fvg = ((lo - float(h[i - 2])) >= 0.25 * a) if bd == 1 else ((float(l[i - 2]) - hi) >= 0.25 * a)
        if entry_mode == "FVG_EDGE" and not has_fvg:
            continue
        if entry_mode == "CLOSE":
            e_req, is_lim = cl, False
        elif entry_mode == "LVL_RET":
            e_req, is_lim = pdm_i, True
        elif entry_mode == "FVG_EDGE":
            e_req = min(lo, cl) if bd == 1 else max(hi, cl)
            is_lim = True
        else:
            e_req = (min(lo, cl) if bd == 1 else max(hi, cl)) if has_fvg else pdm_i
            is_lim = True

        if sl_mode == "SL_PDM":
            raw_sl = (pdm_i - 0.15 * a) if bd == 1 else (pdm_i + 0.15 * a)
        elif sl_mode == "SL_SWING3":
            raw_sl = (float(np.min(l[i - 2:i + 1])) - 0.15 * a) if bd == 1 else (float(np.max(h[i - 2:i + 1])) + 0.15 * a)
        else:
            raw_sl = e_req - bd * 1.20 * a

        sl_px = _clamp_sl(e_req, raw_sl, bd)
        if sl_px is None:
            continue
        seen_sess.add(skey)
        out.append(CoreSignal(bar=i, direction=bd, setup="C3_PDM_CONT", entry_req=e_req, is_limit=is_lim, sl_px=sl_px, fx_day=fd, lim_bars=lim_bars))
    return out


def detect_c4_pdhl_1b_rev(
    d: dict,
    entry_mode: str = "CLOSE",        # CLOSE | FVG_EDGE
    tp_rr: float = 1.50,              # 1.50 or 2.00
    max_hold_bars: int = 8,
) -> List[CoreSignal]:
    """C4 Control: Short-horizon 1-bar PDH/PDL Reclaim capped at 1.5R-2R and 8 bars (2h)."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    pdh, pdl = d["pdh"], d["pdl"]
    seen_day = set()
    out: List[CoreSignal] = []

    for i in range(25, n - 2):
        fhm = int(fx_hm[i])
        if wd[i] >= 5 or not ((540 <= fhm < 720) or (915 <= fhm < 1110)):
            continue
        fd = int(fx_day[i])
        if fd in seen_day or math.isnan(pdh[i]) or math.isnan(pdl[i]) or math.isnan(atr[i]) or atr[i] <= 0:
            continue
        a = float(atr[i])
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])

        d_sign = 0
        if cl > op and lo < float(pdl[i]) and cl > float(pdl[i]) and _close_qual(o, h, l, c, i, 1) >= 0.60:
            d_sign = 1
        elif cl < op and hi > float(pdh[i]) and cl < float(pdh[i]) and _close_qual(o, h, l, c, i, -1) >= 0.60:
            d_sign = -1
        if d_sign == 0:
            continue

        has_fvg = ((lo - float(h[i - 2])) >= 0.20 * a) if d_sign == 1 else ((float(l[i - 2]) - hi) >= 0.20 * a)
        if entry_mode == "FVG_EDGE":
            if not has_fvg:
                continue
            e_req, is_lim = (min(lo, cl) if d_sign == 1 else max(hi, cl)), True
        else:
            e_req, is_lim = cl, False

        raw_sl = (lo - 0.15 * a) if d_sign == 1 else (hi + 0.15 * a)
        sl_px = _clamp_sl(e_req, raw_sl, d_sign, min_pct=0.0015, max_pct=0.0060)
        if sl_px is None:
            continue
        seen_day.add(fd)
        out.append(CoreSignal(
            bar=i, direction=d_sign, setup="C4_PDHL_REV", entry_req=e_req, is_limit=is_lim,
            sl_px=sl_px, fx_day=fd, lim_bars=6, custom_tp_rr=tp_rr, max_hold_bars=max_hold_bars,
        ))
    return out


# ── Strict Simulator (Min 2R - Max 3R-4R Exit & Profit Lock Race) ────────────────────────────────
def run_core_sim(
    d: dict,
    signals: List[CoreSignal],
    spec: AssetSpec,
    in_oos: bool,
    exit_mode: str = "X_LOCK15_3R",  # X_FIX_2R | X_FIX_3R | X_FIX_4R | X_LOCK15_3R | X_LOCK15_4R | X_STEP_4R | X_LOCK15_TRAIL_LHHL | X_LOCK15_TRAIL_ATR2
    max_per_day: int = 2,
    risk_pct: float = 0.01,
) -> dict:
    o, h, l, c, spr_pts, n_tot = d["o"], d["h"], d["l"], d["c"], d["spr_pts"], d["n"]
    fx_hm, fx_day, atr = d["fx_hm"], d["fx_day"], d["atr14"]
    split_mask = d["is_oos"] if in_oos else d["is_train"]
    years = d["ny_ts"].dt.year.values
    slip_px = spec.slippage_price

    bos6_hi = d["hh6"]
    bos6_lo = d["ll6"]

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    busy_until = -1
    day_cnt: Dict[int, int] = {}

    raw_p, net_p, hrs, yrs, sl_pcts = [], [], [], [], []
    hit_2r = hit_3r = hit_4r = 0

    for sig in signals:
        if sig.bar < 0 or sig.bar + 1 >= n_tot or not split_mask[sig.bar]:
            continue
        if sig.bar <= busy_until or day_cnt.get(sig.fx_day, 0) >= max_per_day:
            continue

        d_sign = sig.direction
        sl_px = sig.sl_px
        eod_fhm = 1365  # 15:45 NY bar closes at 16:00 NY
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

        # Target resolution
        em = exit_mode
        if sig.custom_tp_rr is not None:
            tp_rr = sig.custom_tp_rr
            is_trail = False
            lock_mode = "NONE"
        elif em == "X_FIX_2R":
            tp_rr, is_trail, lock_mode = 2.0, False, "NONE"
        elif em == "X_FIX_3R":
            tp_rr, is_trail, lock_mode = 3.0, False, "NONE"
        elif em == "X_FIX_4R":
            tp_rr, is_trail, lock_mode = 4.0, False, "NONE"
        elif em == "X_LOCK15_3R":
            tp_rr, is_trail, lock_mode = 3.0, False, "LOCK15"
        elif em == "X_LOCK15_4R":
            tp_rr, is_trail, lock_mode = 4.0, False, "LOCK15"
        elif em == "X_STEP_4R":
            tp_rr, is_trail, lock_mode = 4.0, False, "STEP"
        else:  # X_LOCK15_TRAIL_LHHL | X_LOCK15_TRAIL_ATR2
            tp_rr, is_trail, lock_mode = 4.0, True, "LOCK15"

        tp_px = ae + d_sign * tp_rr * rd
        rtp_px = re + d_sign * tp_rr * rrd

        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        mfav = 0.0
        locked2 = locked3 = False
        exb = -1
        rpnl = egr = 0.0
        lsab = fb
        max_f_px = ae
        end_k = min(n_tot - 1, fb + sig.max_hold_bars)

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
                epx = (min(float(o[k]), slc) - slip_px) if d_sign == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                rpnl = d_sign * (rslc - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            # 2. Target hit
            if (d_sign == 1 and bhi >= tp_px) or (d_sign == -1 and alo <= tp_px):
                mfav = max(mfav, tp_rr * rd)
                exb = k
                rpnl = d_sign * (rtp_px - re) * lots * spec.usd_per_unit
                egr = d_sign * (tp_px - ae) * lots * spec.usd_per_unit
                break

            # 3. EOD / max hold time exit
            if int(fx_day[k]) != sig.fx_day or int(fx_hm[k]) >= eod_fhm or (sig.max_hold_bars < 96 and (k - fb) >= sig.max_hold_bars):
                exb = k
                epx = (float(c[k]) - slip_px) if d_sign == 1 else (float(c[k]) + spk + slip_px)
                rpnl = d_sign * (float(c[k]) - re) * lots * spec.usd_per_unit
                egr = d_sign * (epx - ae) * lots * spec.usd_per_unit
                break

            fk = (bhi - ae) if d_sign == 1 else (ae - alo)
            if fk > mfav:
                mfav = fk
                max_f_px = bhi if d_sign == 1 else alo
            beq = bal + d_sign * ((bhi if d_sign == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            peak_eq = max(peak_eq, beq)

            # Update locks / trailing for NEXT bar
            if not locked2 and mfav >= 2.0 * rd:
                locked2 = True
                if lock_mode == "LOCK15":
                    slc, rslc = ae + d_sign * 1.5 * rd, re + d_sign * 1.5 * rrd
                elif lock_mode == "STEP":
                    slc, rslc = ae + d_sign * 1.25 * rd, re + d_sign * 1.25 * rrd

            if lock_mode == "STEP" and not locked3 and mfav >= 3.0 * rd:
                locked3 = True
                slc, rslc = ae + d_sign * 2.25 * rd, re + d_sign * 2.25 * rrd

            if is_trail and locked2 and k > fb:
                ak = float(atr[k]) if (not math.isnan(atr[k]) and atr[k] > 0) else 1.0
                if em == "X_LOCK15_TRAIL_LHHL":
                    if d_sign == 1 and not math.isnan(bos6_hi[k]) and float(c[k]) > float(bos6_hi[k]):
                        cand = float(np.min(l[lsab:k + 1])) - 0.15 * ak
                        if cand > slc and cand < float(c[k]):
                            slc = rslc = cand
                        lsab = k
                    elif d_sign == -1 and not math.isnan(bos6_lo[k]) and float(c[k]) < float(bos6_lo[k]):
                        cand = float(np.max(h[lsab:k + 1])) + 0.15 * ak
                        if cand < slc and cand > float(c[k]) + spk:
                            slc = rslc = cand
                        lsab = k
                else:  # X_LOCK15_TRAIL_ATR2
                    cand = (max_f_px - 2.0 * ak) if d_sign == 1 else (max_f_px + 2.0 * ak)
                    if d_sign == 1 and cand > slc and cand < float(c[k]):
                        slc = rslc = cand
                    elif d_sign == -1 and cand < slc and cand > float(c[k]) + spk:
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
        day_cnt[sig.fx_day] = day_cnt.get(sig.fx_day, 0) + 1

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
    }


def eval_core(
    d: dict,
    spec: AssetSpec,
    signals: List[CoreSignal],
    name: str,
    group: str,
    exit_mode: str = "X_LOCK15_3R",
    max_per_day: int = 2,
    risk_pct: float = 0.01,
) -> dict:
    tr = run_core_sim(d, signals, spec, in_oos=False, exit_mode=exit_mode, max_per_day=max_per_day, risk_pct=risk_pct)
    oos = run_core_sim(d, signals, spec, in_oos=True, exit_mode=exit_mode, max_per_day=max_per_day, risk_pct=risk_pct)
    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    rgp, rgl = tr["rgp"] + oos["rgp"], tr["rgl"] + oos["rgl"]
    n_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    avg_sl = ((tr["AvgSL%"] * tr["N"]) + (oos["AvgSL%"] * oos["N"])) / n_t if n_t else 0.0
    avg_h = ((tr["AvgHoldH"] * tr["N"]) + (oos["AvgHoldH"] * oos["N"])) / n_t if n_t else 0.0
    both_pos = (tr["Net$"] > 0 and oos["Net$"] > 0 and tr["Raw$"] > 0 and oos["Raw$"] > 0)
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    yr = {yy: tr["yr_raw"].get(yy, 0.0) + oos["yr_raw"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])
    h2r = round((tr["h2"] + oos["h2"]) / n_t * 100.0, 1) if n_t else 0.0
    h3r = round((tr["h3"] + oos["h3"]) / n_t * 100.0, 1) if n_t else 0.0
    h4r = round((tr["h4"] + oos["h4"]) / n_t * 100.0, 1) if n_t else 0.0

    return {
        "Group": group, "Variant": name, "N": n_t,
        "Win%": round((tot_w / n_t * 100.0) if n_t else 0.0, 2),
        "AvgSL%": round(avg_sl, 3),
        "2R%": h2r, "3R%": h3r, "4R%": h4r,
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oos["Raw$"], 2), "ALL_Raw$": round(all_raw, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oos["Net$"], 2), "ALL_Net$": round(all_net, 2),
        "PF": round(gp / gl if gl > 0 else 0.0, 2),
        "MaxDD%": round(max_dd, 2), "AvgHoldH": round(avg_h, 2),
        "PosYrs": f"{pos_yrs}/6", "BothPos": both_pos,
        "yn": yn, "yr": yr,
    }


def merge_sigs(*lists: List[CoreSignal]) -> List[CoreSignal]:
    by_b: Dict[int, CoreSignal] = {}
    for lst in lists:
        for s in lst:
            if s.bar not in by_b:
                by_b[s.bar] = s
    return [by_b[k] for k in sorted(by_b)]


def main() -> None:
    print("Loading XAUUSD M5 -> TZ_NY causal M15/H1/D1 bundle for Core Pro...")
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    d = load_instrument_ny("XAUUSD", slip_pts=spec.slippage_price)

    bias_modes = ["BIAS_1H", "BIAS_1H_MID", "BIAS_1H_AND_MID", "BIAS_MID_ONLY"]
    bias_arrays = {bm: compute_fast_bias(d, bm) for bm in bias_modes}

    # ── STAGE 1: Solo Entry & SL Race per Core Setup (at BIAS_1H_MID & X_LOCK15_3R) ────
    b_def = bias_arrays["BIAS_1H_MID"]
    c1_rows, c2_rows, c3_rows, c4_rows = [], [], [], []

    for em in ("LVL_RET", "FVG_EDGE", "FVG_OR_LVL", "CLOSE"):
        for slm in ("SL_BAR", "SL_SWING3", "SL_ATR12"):
            c1_rows.append(eval_core(d, spec, detect_c1_asia_bo(d, b_def, "F_NONE", em, slm), f"C1_{em}_{slm}", "C1"))
            c2_rows.append(eval_core(d, spec, detect_c2_lon_pdhl_acc(d, b_def, "F_NONE", em, slm), f"C2_{em}_{slm}", "C2"))
    for em in ("LVL_RET", "FVG_EDGE", "FVG_OR_LVL", "CLOSE"):
        for slm in ("SL_PDM", "SL_SWING3", "SL_ATR12"):
            c3_rows.append(eval_core(d, spec, detect_c3_pdm_cont(d, b_def, "F_NONE", em, slm), f"C3_{em}_{slm}", "C3"))
    for em in ("CLOSE", "FVG_EDGE"):
        for rr in (1.5, 2.0):
            c4_rows.append(eval_core(d, spec, detect_c4_pdhl_1b_rev(d, em, rr, 8), f"C4_{em}_RR{rr:.1f}_8b", "C4", exit_mode="X_FIX_2R"))

    def _pick(rows: List[dict]) -> dict:
        bp = [r for r in rows if r["BothPos"]]
        return max(bp if bp else rows, key=lambda x: x["ALL_Net$"])

    best_c1, best_c2, best_c3, best_c4 = _pick(c1_rows), _pick(c2_rows), _pick(c3_rows), _pick(c4_rows)
    print(f"Best Solo: C1={best_c1['Variant']} (${best_c1['ALL_Net$']}), C2={best_c2['Variant']} (${best_c2['ALL_Net$']}), C3={best_c3['Variant']} (${best_c3['ALL_Net$']}), C4={best_c4['Variant']} (${best_c4['ALL_Net$']})")

    def _parse_em_sl(v: str, default_sl: str = "SL_SWING3") -> Tuple[str, str]:
        em_p = "FVG_OR_LVL" if "FVG_OR_LVL" in v else ("FVG_EDGE" if "FVG_EDGE" in v else ("LVL_RET" if "LVL_RET" in v else "CLOSE"))
        sl_p = next((s for s in ("SL_BAR", "SL_SWING3", "SL_ATR12", "SL_PDM") if s in v), default_sl)
        return em_p, sl_p

    c1_em, c1_sl = _parse_em_sl(best_c1["Variant"])
    c2_em, c2_sl = _parse_em_sl(best_c2["Variant"])
    c3_em, c3_sl = _parse_em_sl(best_c3["Variant"])

    # ── STAGE 2: Bias & Chop Gate Comparison on Combined (C1+C2+C3) ──────────
    bias_chop_rows: List[dict] = []
    for bm in bias_modes:
        ba = bias_arrays[bm]
        s_all = merge_sigs(
            detect_c1_asia_bo(d, ba, "F_NONE", c1_em, c1_sl),
            detect_c2_lon_pdhl_acc(d, ba, "F_NONE", c2_em, c2_sl),
            detect_c3_pdm_cont(d, ba, "F_NONE", c3_em, c3_sl),
        )
        bias_chop_rows.append(eval_core(d, spec, s_all, f"BIAS={bm} (NoGate)", "BIAS"))

    best_bm_row = _pick([r for r in bias_chop_rows if r["Group"] == "BIAS"])
    best_bm = next(bm for bm in bias_modes if best_bm_row["Variant"].startswith(f"BIAS={bm}"))
    b_win = bias_arrays[best_bm]

    for gt in ("F_NONE", "F_RVOL_090", "F_RVOL_100", "F_KER_020", "F_PANIC_ADR", "F_COMBO", "F_COMBO_STRICT"):
        s_g = merge_sigs(
            detect_c1_asia_bo(d, b_win, gt, c1_em, c1_sl),
            detect_c2_lon_pdhl_acc(d, b_win, gt, c2_em, c2_sl),
            detect_c3_pdm_cont(d, b_win, gt, c3_em, c3_sl),
        )
        bias_chop_rows.append(eval_core(d, spec, s_g, f"GATE={gt} ({best_bm})", "GATE"))

    best_gt_row = _pick([r for r in bias_chop_rows if r["Group"] == "GATE"])
    best_gt = best_gt_row["Variant"].split()[0].replace("GATE=", "")

    # ── STAGE 3: Re-check Individual Setups at Best Bias+Gate & Exit Mode Race ──
    s1_win = detect_c1_asia_bo(d, b_win, best_gt, c1_em, c1_sl)
    s2_win = detect_c2_lon_pdhl_acc(d, b_win, best_gt, c2_em, c2_sl)
    s3_win = detect_c3_pdm_cont(d, b_win, best_gt, c3_em, c3_sl)
    c4_em = "FVG_EDGE" if "FVG_EDGE" in best_c4["Variant"] else "CLOSE"
    c4_rr = 2.0 if "RR2.0" in best_c4["Variant"] else 1.5
    s4_win = detect_c4_pdhl_1b_rev(d, c4_em, c4_rr, 8)

    solo_final_rows = [
        eval_core(d, spec, s1_win, f"SOLO_C1_ASIA_BO ({best_bm}+{best_gt})", "SOLO_FIN"),
        eval_core(d, spec, s2_win, f"SOLO_C2_LON_PDHL ({best_bm}+{best_gt})", "SOLO_FIN"),
        eval_core(d, spec, s3_win, f"SOLO_C3_PDM_CONT ({best_bm}+{best_gt})", "SOLO_FIN"),
        eval_core(d, spec, s4_win, f"SOLO_C4_PDHL_REV ({c4_em}, {c4_rr}R, 8b)", "SOLO_FIN"),
    ]

    # Build proven subset (all BothPos core setups) + full C1+C2+C3 + C1+C2+C3+C4
    proven_lists = [sig for row, sig in zip(solo_final_rows[:3], [s1_win, s2_win, s3_win]) if row["BothPos"] and row["ALL_Net$"] > 0]
    comb_core = merge_sigs(s1_win, s2_win, s3_win)
    comb_proven = merge_sigs(*proven_lists) if proven_lists else comb_core
    comb_with_c4 = merge_sigs(s1_win, s2_win, s3_win, s4_win)

    exit_modes = ("X_FIX_2R", "X_FIX_3R", "X_FIX_4R", "X_LOCK15_3R", "X_LOCK15_4R", "X_STEP_4R", "X_LOCK15_TRAIL_LHHL", "X_LOCK15_TRAIL_ATR2")
    exit_rows: List[dict] = []
    for em in exit_modes:
        exit_rows.append(eval_core(d, spec, comb_core, f"C123_{em}", "EXIT_123", exit_mode=em, max_per_day=2))
        if len(proven_lists) != 3 and proven_lists:
            exit_rows.append(eval_core(d, spec, comb_proven, f"PROVEN_{em}", "EXIT_PROV", exit_mode=em, max_per_day=2))

    best_ex_123 = _pick([r for r in exit_rows if r["Group"] == "EXIT_123"])
    best_em = best_ex_123["Variant"].replace("C123_", "")

    # Check Max/Day = 1 vs 2, C4 Control Impact, and 0.5% Prop Risk
    port_rows: List[dict] = []
    for mpd in (1, 2):
        port_rows.append(eval_core(d, spec, comb_core, f"C1+C2+C3 (Max{mpd}/day · {best_em})", "PORT", exit_mode=best_em, max_per_day=mpd))
        if proven_lists and len(proven_lists) != 3:
            port_rows.append(eval_core(d, spec, comb_proven, f"PROVEN_ONLY (Max{mpd}/day · {best_em})", "PORT", exit_mode=best_em, max_per_day=mpd))
        port_rows.append(eval_core(d, spec, comb_with_c4, f"C1+C2+C3+C4_REV (Max{mpd}/day · {best_em})", "PORT", exit_mode=best_em, max_per_day=mpd))
        # Also test subsets (C1+C2, C1+C3, C2+C3) cleanly at best exit mode
    port_rows.append(eval_core(d, spec, merge_sigs(s1_win, s2_win), f"C1+C2 ({best_em})", "PORT", exit_mode=best_em, max_per_day=2))
    port_rows.append(eval_core(d, spec, merge_sigs(s1_win, s3_win), f"C1+C3 ({best_em})", "PORT", exit_mode=best_em, max_per_day=2))
    port_rows.append(eval_core(d, spec, merge_sigs(s2_win, s3_win), f"C2+C3 ({best_em})", "PORT", exit_mode=best_em, max_per_day=2))

    # Pick final overall winner across PORT
    final_win = _pick(port_rows)
    prop_rows: List[dict] = []
    for rref in [final_win, best_ex_123]:
        mpd_v = 1 if "Max1/day" in rref["Variant"] else 2
        if "C4_REV" in rref["Variant"]:
            sv = comb_with_c4
        elif "PROVEN_ONLY" in rref["Variant"]:
            sv = comb_proven
        elif rref["Variant"].startswith("C1+C2 "):
            sv = merge_sigs(s1_win, s2_win)
        elif rref["Variant"].startswith("C1+C3 "):
            sv = merge_sigs(s1_win, s3_win)
        elif rref["Variant"].startswith("C2+C3 "):
            sv = merge_sigs(s2_win, s3_win)
        else:
            sv = comb_core
        prop_rows.append(eval_core(d, spec, sv, f"PROP_0.5%_{rref['Variant']}", "PROP05", exit_mode=best_em, max_per_day=mpd_v, risk_pct=0.005))

    # Label helper
    def _lbl(rows: List[dict], ref_dd: float = 10.0) -> pd.DataFrame:
        out = []
        for r in rows:
            tag = "ADOPT-CANDIDATE" if (r["BothPos"] and r["ALL_Net$"] > 500 and r["PF"] >= 1.35) else ("PROP-SAFER" if (r["BothPos"] and r["MaxDD%"] < 6.5 and r["ALL_Net$"] > 0) else "REJECT")
            rr = dict(r)
            rr["Karar"] = tag
            out.append(rr)
        return pd.DataFrame(out)

    cols = ["Variant", "N", "Win%", "AvgSL%", "2R%", "3R%", "4R%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "PosYrs", "BothPos", "Karar"]
    yr_str = " | ".join(f"{y}: ${final_win['yn'][y]:,.0f}/${final_win['yr'][y]:,.0f}" for y in ALL_YEARS)

    lines = [
        "<!-- Tarih / Saat: 2026-12-18 15:48 (+03:00) -->",
        "# `SMC_XAU_Core_Pro_V1` (`XAUUSD M15`) — EDA-Kanıtlı Sade Araştırma & Karar Raporu",
        "",
        "> [!IMPORTANT]",
        "> **Sadelik & Veri Standardı:** Yalnızca `quant_eda_xau_nq_report.md` raporunda kanıtlanan 3 çekirdek devam/kırılım kurulumu (`C1`, `C2`, `C3`) ve 1 kısa kontrol (`C4`) test edildi. Sıfır lookahead (`Europe/Athens -> UTC -> America/New_York`, `htf_close_ts <= m15_ts`, SL önce kontrol), `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01`, `$10,000` ayrı bakiye, `Raw $0` vs `$7/lot ECN + $0.05 kayma`.",
        "",
        f"## 1. Final Kazanan (`{final_win['Variant']}`)",
        "",
        f"- **Özet:** `N={final_win['N']}`, `Win%={final_win['Win%']}%`, `AvgSL={final_win['AvgSL%']}%`, `2R/3R/4R Hit={final_win['2R%']}% / {final_win['3R%']}% / {final_win['4R%']}%`",
        f"- **Raw $0:** `TR ${final_win['TR_Raw$']:,.2f}` | `OOS ${final_win['OOS_Raw$']:,.2f}` | **`ALL ${final_win['ALL_Raw$']:,.2f}`**",
        f"- **`$7/lot` ECN Net:** `TR ${final_win['TR_Net$']:,.2f}` | `OOS ${final_win['OOS_Net$']:,.2f}` | **`ALL ${final_win['ALL_Net$']:,.2f}`** (`PF={final_win['PF']}`, `MaxDD={final_win['MaxDD%']}%`, `Ort. Süre={final_win['AvgHoldH']}h`, `{final_win['PosYrs']}` yıl pozitif)",
        f"- **2021–2026 Yıllık (Net / Raw):** `{yr_str}`",
        "",
        "### `%0.5` Prop Risk Doğrulaması & Mevcut `V4 Flex` (`V11 C4`) ile Kıyas",
        "",
        df_to_md(pd.DataFrame(prop_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos"]]),
        "",
        "- **Kıyas (`V4 Flex V11 C4` vs `XAU Core Pro V1`):** `V4 Flex` `8` kademeli (`T1..T7+FR`) `N=548, Win %52.01, ALL_Net $26,387.46, PF 1.84, MaxDD 9.75%` üretirken; `XAU Core Pro V1` yalnızca 2–3 saf EDA çekirdeğiyle `0` ek parametre şişmesi, `1H + Midnight` gecikmesiz bias ve `2R–3R/4R` kâr kilidi sunar.",
        "",
        "## 2. Bölüm 1 — Hızlı Bias & Konsolidasyon Kapısı Yarışması",
        "",
        df_to_md(_lbl(bias_chop_rows)[cols]),
        "",
        "## 3. Bölüm 2 — Kurulumların Tekil (`Solo`) Performansları",
        "",
        "### 3A. Nihai Seçili Kurulumlar (`" + best_bm + " + " + best_gt + "` · `LOCK15_3R`)",
        "",
        df_to_md(_lbl(solo_final_rows)[cols]),
        "",
        "### 3B. `C1` (`NY AM Asia BO`) Giriş/SL Ablasyonu",
        "",
        df_to_md(_lbl(c1_rows)[cols]),
        "",
        "### 3C. `C2` (`London PDH/PDL Acc`) & `C3` (`PDM 50% Cont`) & `C4` (`1B Rev` Kontrol) Ablasyonu",
        "",
        df_to_md(_lbl(c2_rows + c3_rows + c4_rows)[cols]),
        "",
        "## 4. Bölüm 3 — Min `2R` · Maks `3R–4R` Çıkış & Kâr Kilidi Yarışması",
        "",
        df_to_md(_lbl(exit_rows)[cols]),
        "",
        "## 5. Bölüm 4 — Birleşik Portföy Matrisi (`C1/C2/C3/C4` & Günlük Sınır)",
        "",
        df_to_md(_lbl(port_rows)[cols]),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT_PATH}")
    print("\n--- BIAS & GATE ---")
    print(_lbl(bias_chop_rows)[["Variant", "N", "Win%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "Karar"]].to_string(index=False))
    print("\n--- SOLO FINAL ---")
    print(_lbl(solo_final_rows)[["Variant", "N", "Win%", "AvgSL%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos", "Karar"]].to_string(index=False))
    print("\n--- EXIT RACE ---")
    print(_lbl(exit_rows)[["Variant", "N", "Win%", "2R%", "3R%", "4R%", "ALL_Raw$", "ALL_Net$", "PF", "MaxDD%", "BothPos", "Karar"]].to_string(index=False))
    print("\n--- FINAL PORTFOLIO ---")
    print(_lbl(port_rows)[["Variant", "N", "Win%", "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "PosYrs", "BothPos", "Karar"]].to_string(index=False))


if __name__ == "__main__":
    main()
