# Tarih / Saat: 2026-12-18 15:36 (+03:00)
"""
Zero-Strategy Quant EDA (XAUUSD & USTEC M15)
- Sıfır strateji kuralı, sıfır SL/TP/BE simülasyonu; yalnızca ham veri istatistikleri.
- Europe/Athens -> UTC -> America/New_York (TZ_NY, DST uyumlu), nedensel M15/H1/H4/D1 (htf_close_ts <= m15_ts).
- ALL / TRAIN (<= 2023-12-31) / BLIND OOS (>= 2024-01-01) ayrımı ve gerçek spread + komisyon + kayma eşiği.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, compute_wilder_atr, df_to_md  # noqa: E402
from v62_swing_h1_research import discover_assets  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "quant_eda_xau_nq_report.md"


def _resolve_csv_dir() -> Path:
    if (DEFAULT_DATA_DIR / "XAUUSD_M5.csv").exists():
        return DEFAULT_DATA_DIR
    cfg = SCRIPT_DIR / "quant-terminal" / "backend" / "config.json"
    if cfg.exists():
        d = json.loads(cfg.read_text(encoding="utf-8")).get("csv_dir")
        if d:
            return Path(d)
    return DEFAULT_DATA_DIR


def _kaufman_er(close: np.ndarray, period: int = 10) -> np.ndarray:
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


def load_instrument_ny(symbol: str, slip_pts: float) -> dict:
    """Load M5 CSV -> Europe/Athens -> UTC -> America/New_York, causal M15/H1/H4/D1."""
    csv_dir = _resolve_csv_dir()
    csv_path = csv_dir / f"{symbol}_M5.csv"
    m5 = pd.read_csv(csv_path)
    dt_mt5 = pd.to_datetime(m5["time"], format="%Y.%m.%d %H:%M")
    dt_utc = dt_mt5.dt.tz_localize("Europe/Athens", ambiguous=False, nonexistent="shift_forward").dt.tz_convert("UTC")
    dt_ny = dt_utc.dt.tz_convert("America/New_York")
    m5 = m5.assign(ny_ts=dt_ny).sort_values("ny_ts").drop_duplicates(subset=["ny_ts"]).reset_index(drop=True)
    m5i = m5.set_index("ny_ts")

    # Resample causally (label='left', closed='left')
    m15 = (
        m5i.resample("15min", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "tick_volume": "sum", "spread": "median"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    med_spr_pts = float(m15["spread"].median()) * 0.01  # point=0.01 for both XAUUSD & USTEC

    # Causal H1 (h1_close_ts <= m15_ts)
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

    # Causal H4 (aligned to 17:00 NY rollover via +7h shift)
    m5_fx = m5i.copy()
    m5_fx.index = m5_fx.index + pd.Timedelta(hours=7)
    h4 = (
        m5_fx.resample("4h", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    h4["h4_close_ts"] = (h4["ny_ts"] - pd.Timedelta(hours=7)) + pd.Timedelta(hours=4)
    h4["h4_c"] = h4["close"].astype(np.float64)
    h4["h4_e20"] = h4["h4_c"].ewm(span=20, adjust=False).mean()
    h4["h4_e50"] = h4["h4_c"].ewm(span=50, adjust=False).mean()

    # Causal D1 (17:00 NY rollover -> prior completed trading day shifted by 1)
    d1 = (
        m5_fx.resample("1D", label="left", closed="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )
    d1["fx_day"] = d1["ny_ts"].dt.strftime("%Y%m%d").astype(np.int32)
    d1["d1_rng"] = (d1["high"] - d1["low"]).astype(np.float64)
    d1_e50_raw = d1["close"].astype(np.float64).ewm(span=50, adjust=False).mean()
    d1["pdh"] = d1["high"].shift(1).astype(np.float64)
    d1["pdl"] = d1["low"].shift(1).astype(np.float64)
    d1["pdc"] = d1["close"].shift(1).astype(np.float64)
    d1["pdm"] = 0.5 * (d1["pdh"] + d1["pdl"])
    d1["d1_e50"] = d1_e50_raw.shift(1).astype(np.float64)
    d1["adr14"] = d1["d1_rng"].rolling(14, min_periods=14).mean().shift(1).astype(np.float64)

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
    m15 = m15.merge(d1[["fx_day", "pdh", "pdl", "pdc", "pdm", "d1_e50", "adr14"]], on="fx_day", how="left")

    ny_ts = m15["ny_ts"]
    ny_hm = (ny_ts.dt.hour.values * 60 + ny_ts.dt.minute.values).astype(np.int32)
    ny_hour = ny_ts.dt.hour.values.astype(np.int32)
    fx_hm = ((ny_hm - 1020) % 1440).astype(np.int32)
    ny_cal_date = ny_ts.dt.strftime("%Y%m%d").astype(np.int32)
    ny_wd = ny_ts.dt.day_of_week.values.astype(np.int32)

    o = m15["open"].values.astype(np.float64)
    h = m15["high"].values.astype(np.float64)
    l = m15["low"].values.astype(np.float64)
    c = m15["close"].values.astype(np.float64)
    vol = m15["tick_volume"].values.astype(np.float64)
    spr_pts = (m15["spread"].values.astype(np.float64)) * 0.01
    fx_day = m15["fx_day"].values.astype(np.int32)
    n = len(m15)

    atr14 = compute_wilder_atr(m15["high"], m15["low"], m15["close"], 14)
    atr100 = pd.Series(atr14).rolling(100, min_periods=30).mean().values
    with np.errstate(divide="ignore", invalid="ignore"):
        vol_ratio = np.where(atr100 > 1e-12, atr14 / atr100, np.nan)
    vol_sma20 = pd.Series(vol).shift(1).rolling(20, min_periods=10).mean().values
    with np.errstate(divide="ignore", invalid="ignore"):
        rvol20 = np.where(vol_sma20 > 1e-12, vol / vol_sma20, np.nan)
    ker10 = _kaufman_er(c, 10)

    # NY Midnight Open, session boxes, intraday day range, ORB15, and PDHL reaction polarity
    ny_mid_open = np.full(n, np.nan, dtype=np.float64)
    day_hi = np.full(n, np.nan, dtype=np.float64)
    day_lo = np.full(n, np.nan, dtype=np.float64)
    asia_h = np.full(n, np.nan, dtype=np.float64)
    asia_l = np.full(n, np.nan, dtype=np.float64)
    lon_h = np.full(n, np.nan, dtype=np.float64)
    lon_l = np.full(n, np.nan, dtype=np.float64)
    pm_h = np.full(n, np.nan, dtype=np.float64)
    pm_l = np.full(n, np.nan, dtype=np.float64)
    orb_h = np.full(n, np.nan, dtype=np.float64)
    orb_l = np.full(n, np.nan, dtype=np.float64)
    pdhl_react = np.zeros(n, dtype=np.int32)
    eod_idx_map: Dict[int, int] = {}

    pdh_arr = m15["pdh"].values.astype(np.float64)
    pdl_arr = m15["pdl"].values.astype(np.float64)

    cur_cal = -1
    mid_o = math.nan
    cur_fd = -1
    dhi = dlo = math.nan
    ah = al = fah = fal = math.nan
    lh = ll = flh = fll = math.nan
    pmh = pml = fpmh = fpml = math.nan
    oh = ol = foh = fol = math.nan
    react_cur = 0

    for i in range(n):
        cd = int(ny_cal_date[i])
        if cd != cur_cal:
            cur_cal = cd
            mid_o = o[i] if ny_hm[i] >= 0 else math.nan
        elif math.isnan(mid_o) and ny_hm[i] >= 0:
            mid_o = o[i]
        ny_mid_open[i] = mid_o

        fd = int(fx_day[i])
        fhm = int(fx_hm[i])
        hi, lo, cl = float(h[i]), float(l[i]), float(c[i])
        if fd != cur_fd:
            cur_fd = fd
            dhi, dlo = hi, lo
            ah = al = fah = fal = math.nan
            lh = ll = flh = fll = math.nan
            pmh = pml = fpmh = fpml = math.nan
            oh = ol = foh = fol = math.nan
            react_cur = 0
        else:
            dhi = max(dhi, hi)
            dlo = min(dlo, lo)

        if fhm <= 1365:  # 15:45 NY open bar closes at 16:00 NY
            eod_idx_map[fd] = i

        if 60 <= fhm < 540:  # Asia 18:00-02:00 NY
            ah = hi if math.isnan(ah) else max(ah, hi)
            al = lo if math.isnan(al) else min(al, lo)
        if fhm >= 540 and not math.isnan(ah):
            fah, fal = ah, al

        if 540 <= fhm < 720:  # London 02:00-05:00 NY
            lh = hi if math.isnan(lh) else max(lh, hi)
            ll = lo if math.isnan(ll) else min(ll, lo)
        if fhm >= 720 and not math.isnan(lh):
            flh, fll = lh, ll

        if 900 <= fhm < 990:  # Pre-Market 08:00-09:30 NY
            pmh = hi if math.isnan(pmh) else max(pmh, hi)
            pml = lo if math.isnan(pml) else min(pml, lo)
        if fhm >= 990 and not math.isnan(pmh):
            fpmh, fpml = pmh, pml

        if fhm == 990:  # ORB15 09:30-09:45 NY
            oh, ol = hi, lo
            foh, fol = hi, lo
        elif fhm > 990 and not math.isnan(oh):
            foh, fol = oh, ol

        # Intraday PDH/PDL Reclaim or Body Acceptance polarity
        if not math.isnan(pdl_arr[i]) and lo < pdl_arr[i]:
            react_cur = 1 if cl > pdl_arr[i] else -1
        if not math.isnan(pdh_arr[i]) and hi > pdh_arr[i]:
            react_cur = -1 if cl < pdh_arr[i] else 1

        day_hi[i], day_lo[i] = dhi, dlo
        asia_h[i], asia_l[i] = fah, fal
        lon_h[i], lon_l[i] = flh, fll
        pm_h[i], pm_l[i] = fpmh, fpml
        orb_h[i], orb_l[i] = foh, fol
        pdhl_react[i] = react_cur

    eod_idx = np.array([eod_idx_map.get(int(fx_day[i]), i) for i in range(n)], dtype=np.int32)
    adr14 = m15["adr14"].values.astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        adr_used_pct = np.where(adr14 > 1e-12, (day_hi - day_lo) / adr14 * 100.0, np.nan)

    is_train = (ny_ts <= pd.Timestamp(TRAIN_END, tz="America/New_York")).values
    is_oos = ~is_train

    if symbol == "XAUUSD":
        cost_ecn = med_spr_pts + 0.07 + slip_pts
        cost_fut = cost_ecn
    else:
        cost_ecn = med_spr_pts + 7.00 + slip_pts
        cost_fut = med_spr_pts + 1.50 + slip_pts

    return {
        "symbol": symbol,
        "n": n,
        "ny_ts": ny_ts,
        "ny_hm": ny_hm,
        "ny_hour": ny_hour,
        "fx_hm": fx_hm,
        "ny_wd": ny_wd,
        "fx_day": fx_day,
        "is_train": is_train,
        "is_oos": is_oos,
        "o": o, "h": h, "l": l, "c": c, "vol": vol,
        "spr_pts": spr_pts,
        "med_spr_pts": med_spr_pts,
        "cost_ecn": cost_ecn,
        "cost_fut": cost_fut,
        "atr14": atr14,
        "vol_ratio": vol_ratio,
        "rvol20": rvol20,
        "ker10": ker10,
        "pdh": pdh_arr,
        "pdl": pdl_arr,
        "pdc": m15["pdc"].values.astype(np.float64),
        "pdm": m15["pdm"].values.astype(np.float64),
        "d1_e50": m15["d1_e50"].values.astype(np.float64),
        "adr14": adr14,
        "adr_used_pct": adr_used_pct,
        "day_hi": day_hi, "day_lo": day_lo,
        "ny_mid_open": ny_mid_open,
        "h1_c": m15["h1_c"].values.astype(np.float64),
        "h1_e20": m15["h1_e20"].values.astype(np.float64),
        "h1_e50": m15["h1_e50"].values.astype(np.float64),
        "h4_c": m15["h4_c"].values.astype(np.float64),
        "h4_e20": m15["h4_e20"].values.astype(np.float64),
        "h4_e50": m15["h4_e50"].values.astype(np.float64),
        "asia_h": asia_h, "asia_l": asia_l,
        "lon_h": lon_h, "lon_l": lon_l,
        "pm_h": pm_h, "pm_l": pm_l,
        "orb_h": orb_h, "orb_l": orb_l,
        "pdhl_react": pdhl_react,
        "eod_idx": eod_idx,
        "hh6": pd.Series(h).shift(1).rolling(6).max().values,
        "ll6": pd.Series(l).shift(1).rolling(6).min().values,
    }


def _safe_corr(a: np.ndarray, b: np.ndarray) -> float:
    m = (~np.isnan(a)) & (~np.isnan(b))
    if np.sum(m) < 30:
        return math.nan
    x, y = a[m], b[m]
    sx, sy = np.std(x), np.std(y)
    if sx < 1e-12 or sy < 1e-12:
        return math.nan
    return float(np.corrcoef(x, y)[0, 1])


# ── Module 1: Hourly Microstructure & Session Range Distributions ────────────────────────────────
def run_module1(d: dict) -> Tuple[pd.DataFrame, pd.DataFrame]:
    c = d["c"]
    h = d["h"]
    l = d["l"]
    atr = d["atr14"]
    spr = d["spr_pts"]
    rvol = d["rvol20"]
    hr = d["ny_hour"]
    tr = d["is_train"]
    oos = d["is_oos"]
    n = d["n"]

    ret = np.full(n, np.nan, dtype=np.float64)
    ret_next = np.full(n, np.nan, dtype=np.float64)
    ret[1:] = (c[1:] - c[:-1]) / np.maximum(c[:-1], 1e-9)
    ret_next[:-1] = ret[1:]
    bar_rng = h - l
    bar_pct = bar_rng / np.maximum(c, 1e-9) * 100.0
    with np.errstate(divide="ignore", invalid="ignore"):
        spr_atr = np.where(atr > 1e-12, spr / atr * 100.0, np.nan)

    hr_rows = []
    for k in range(24):
        m = (hr == k) & (~np.isnan(atr))
        if np.sum(m) < 50:
            continue
        ac_all = _safe_corr(ret[m], ret_next[m])
        ac_tr = _safe_corr(ret[m & tr], ret_next[m & tr])
        ac_oos = _safe_corr(ret[m & oos], ret_next[m & oos])
        sm = (not math.isnan(ac_tr)) and (not math.isnan(ac_oos)) and (ac_tr * ac_oos > 0)
        hr_rows.append({
            "NY_Hour": f"{k:02d}:00",
            "N": int(np.sum(m)),
            "Mean_Rng_pt": round(float(np.nanmean(bar_rng[m])), 2),
            "Med_Rng_pt": round(float(np.nanmedian(bar_rng[m])), 2),
            "Med_Rng_%": round(float(np.nanmedian(bar_pct[m])), 3),
            "Med_Spr_pt": round(float(np.nanmedian(spr[m])), 3),
            "Spr/ATR14_%": round(float(np.nanmedian(spr_atr[m])), 2),
            "Mean_RVOL": round(float(np.nanmean(rvol[m])), 2),
            "Lag1_AC": round(ac_all, 4) if not math.isnan(ac_all) else math.nan,
            "TR_AC": round(ac_tr, 4) if not math.isnan(ac_tr) else math.nan,
            "OOS_AC": round(ac_oos, 4) if not math.isnan(ac_oos) else math.nan,
            "SignMatch": sm,
        })

    # Session Range distributions
    sessions = [
        ("Asia (18:00-02:00 NY)", 60, 540),
        ("London (02:00-05:00 NY)", 540, 720),
        ("NY AM (08:15-11:30 NY)", 915, 1110),
        ("NY Cash (09:30-12:00 NY)", 990, 1140),
        ("NY PM (13:30-16:00 NY)", 1230, 1380),
    ]
    df_tmp = pd.DataFrame({
        "fx_day": d["fx_day"], "fx_hm": d["fx_hm"],
        "h": d["h"], "l": d["l"], "o": d["o"], "adr14": d["adr14"],
        "wd": d["ny_wd"],
    })
    df_tmp = df_tmp[df_tmp["wd"] < 5]

    sess_rows = []
    for sname, w0, w1 in sessions:
        sub = df_tmp[(df_tmp["fx_hm"] >= w0) & (df_tmp["fx_hm"] < w1)]
        g = sub.groupby("fx_day", as_index=False).agg(hi=("h", "max"), lo=("l", "min"), op=("o", "first"), adr=("adr14", "first"))
        g["rng"] = g["hi"] - g["lo"]
        g["pct"] = g["rng"] / np.maximum(g["op"], 1e-9) * 100.0
        g["adr_pct"] = np.where(g["adr"] > 1e-9, g["rng"] / g["adr"] * 100.0, np.nan)
        g = g.dropna(subset=["rng", "pct"])
        sess_rows.append({
            "Session": sname,
            "Days": len(g),
            "p25_pt": round(float(np.percentile(g["rng"], 25)), 2),
            "Med_p50_pt": round(float(np.percentile(g["rng"], 50)), 2),
            "p75_pt": round(float(np.percentile(g["rng"], 75)), 2),
            "p90_pt": round(float(np.percentile(g["rng"], 90)), 2),
            "p50_%": round(float(np.percentile(g["pct"], 50)), 3),
            "p75_%": round(float(np.percentile(g["pct"], 75)), 3),
            "p50_%ADR14": round(float(np.nanpercentile(g["adr_pct"], 50)), 1),
            "p75_%ADR14": round(float(np.nanpercentile(g["adr_pct"], 75)), 1),
            "p90_%ADR14": round(float(np.nanpercentile(g["adr_pct"], 90)), 1),
        })
    return pd.DataFrame(hr_rows), pd.DataFrame(sess_rows)


# ── Event Study Helper (Modül 2) ─────────────────────────────────────────────────────────────────
def _t_stat(vals: np.ndarray) -> float:
    if len(vals) < 5:
        return 0.0
    sd = float(np.std(vals, ddof=1))
    if sd < 1e-12:
        return 0.0
    return float(np.mean(vals) / (sd / math.sqrt(len(vals))))


def _eval_event_list(
    d: dict,
    events: List[Tuple[int, int]],
    name: str,
    horizons: Tuple[int, ...],
    include_eod: bool = True,
) -> List[dict]:
    """Compute forward close-to-close directional return stats over multiple horizons with cost hurdle."""
    c, atr, n = d["c"], d["atr14"], d["n"]
    tr, oos, eod_idx = d["is_train"], d["is_oos"], d["eod_idx"]
    cost_ecn, cost_fut = d["cost_ecn"], d["cost_fut"]
    is_nq = d["symbol"] == "USTEC"

    out = []
    h_list = list(horizons) + (["EOD"] if include_eod else [])
    for hz in h_list:
        pts_l, atrs_l, tr_l, oos_l = [], [], [], []
        for idx, d_sign in events:
            t_idx = int(eod_idx[idx]) if hz == "EOD" else (idx + int(hz))
            if t_idx <= idx or t_idx >= n or math.isnan(atr[idx]) or atr[idx] <= 1e-9:
                continue
            dp = d_sign * (float(c[t_idx]) - float(c[idx]))
            da = dp / float(atr[idx])
            pts_l.append(dp)
            atrs_l.append(da)
            if tr[idx]:
                tr_l.append(da)
            elif oos[idx]:
                oos_l.append(da)
        if len(pts_l) < 10:
            continue
        p_arr = np.array(pts_l, dtype=np.float64)
        a_arr = np.array(atrs_l, dtype=np.float64)
        tr_mean = float(np.mean(tr_l)) if len(tr_l) >= 3 else math.nan
        oos_mean = float(np.mean(oos_l)) if len(oos_l) >= 3 else math.nan
        sm = (not math.isnan(tr_mean)) and (not math.isnan(oos_mean)) and (tr_mean * oos_mean > 0)
        net_ecn = p_arr - cost_ecn
        net_fut = p_arr - cost_fut
        row = {
            "Event": name,
            "Horizon": f"+{hz}b" if hz != "EOD" else "16:00_NY",
            "N": len(p_arr),
            "Win%": round(float(np.mean(p_arr > 0) * 100.0), 2),
            "Mean_ATR": round(float(np.mean(a_arr)), 4),
            "Mean_pt": round(float(np.mean(p_arr)), 3),
            "t_stat": round(_t_stat(a_arr), 2),
            "TR_ATR": round(tr_mean, 4) if not math.isnan(tr_mean) else math.nan,
            "OOS_ATR": round(oos_mean, 4) if not math.isnan(oos_mean) else math.nan,
            "SignMatch": sm,
            "Cost_ECN_pt": round(cost_ecn, 2),
            "Net_ECN_pt": round(float(np.mean(net_ecn)), 3),
            "Net_ECN_t": round(_t_stat(net_ecn), 2),
        }
        if is_nq:
            row["Net_Fut_pt"] = round(float(np.mean(net_fut)), 3)
            row["Net_Fut_t"] = round(_t_stat(net_fut), 2)
        out.append(row)
    return out


def collect_xau_events(d: dict) -> Dict[str, List[Tuple[int, int]]]:
    """Extract zero-strategy causal event indices & directions on XAUUSD M15."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    pdh, pdl, pdm, pdc = d["pdh"], d["pdl"], d["pdm"], d["pdc"]
    ah, al, lh, ll = d["asia_h"], d["asia_l"], d["lon_h"], d["lon_l"]

    ev: Dict[str, List[Tuple[int, int]]] = {
        "PDHL_1B_RECLAIM": [],
        "PDHL_2B_RECLAIM": [],
        "PDHL_BODY_ACCEPT": [],
        "ASIA_HL_RECLAIM_LON": [],
        "ASIA_HL_BREAK_LON": [],
        "ASIA_HL_RECLAIM_NYAM": [],
        "ASIA_HL_BREAK_NYAM": [],
        "LON_HL_RECLAIM_NYAM": [],
        "LON_HL_BREAK_NYAM": [],
        "PDM_TOUCH_REV": [],
        "PDM_TOUCH_CONT": [],
        "PDC_TOUCH_REV": [],
        "PDC_TOUCH_CONT": [],
        "DISP_Q60_075_CONT": [],
        "CLIMAX_20_FADE": [],
        "CLIMAX_20_CONT": [],
    }
    # Deduplicate per (day, key) so consecutive bars don't double-count
    seen_day = set()
    last_disp = -999
    last_clx = -999

    for i in range(25, n - 20):
        a = float(atr[i])
        if a <= 0 or math.isnan(a) or wd[i] >= 5:
            continue
        fhm = int(fx_hm[i])
        fd = int(fx_day[i])
        op, hi, lo, cl = float(o[i]), float(h[i]), float(l[i]), float(c[i])
        h1, l1, c1 = float(h[i - 1]), float(l[i - 1]), float(c[i - 1])
        sess = "ASIA" if (60 <= fhm < 540) else ("LON" if (540 <= fhm < 720) else ("NYAM" if (915 <= fhm < 1140) else "OTHER"))
        if sess == "OTHER":
            continue

        # 1-3: PDH / PDL events
        if not math.isnan(pdh[i]) and not math.isnan(pdl[i]):
            if lo < pdl[i] and cl > pdl[i] and (fd, "PDL_1B") not in seen_day:
                seen_day.add((fd, "PDL_1B"))
                ev["PDHL_1B_RECLAIM"].append((i, 1))
                ev.setdefault(f"PDHL_1B_RECLAIM__{sess}", []).append((i, 1))
            if hi > pdh[i] and cl < pdh[i] and (fd, "PDH_1B") not in seen_day:
                seen_day.add((fd, "PDH_1B"))
                ev["PDHL_1B_RECLAIM"].append((i, -1))
                ev.setdefault(f"PDHL_1B_RECLAIM__{sess}", []).append((i, -1))

            if l1 < pdl[i] and c1 <= pdl[i] and cl > pdl[i] and (fd, "PDL_2B") not in seen_day:
                seen_day.add((fd, "PDL_2B"))
                ev["PDHL_2B_RECLAIM"].append((i, 1))
                ev.setdefault(f"PDHL_2B_RECLAIM__{sess}", []).append((i, 1))
            if h1 > pdh[i] and c1 >= pdh[i] and cl < pdh[i] and (fd, "PDH_2B") not in seen_day:
                seen_day.add((fd, "PDH_2B"))
                ev["PDHL_2B_RECLAIM"].append((i, -1))
                ev.setdefault(f"PDHL_2B_RECLAIM__{sess}", []).append((i, -1))

            if cl < pdl[i] and c1 >= pdl[i] and (fd, "PDL_ACC") not in seen_day:
                seen_day.add((fd, "PDL_ACC"))
                ev["PDHL_BODY_ACCEPT"].append((i, -1))
                ev.setdefault(f"PDHL_BODY_ACCEPT__{sess}", []).append((i, -1))
            if cl > pdh[i] and c1 <= pdh[i] and (fd, "PDH_ACC") not in seen_day:
                seen_day.add((fd, "PDH_ACC"))
                ev["PDHL_BODY_ACCEPT"].append((i, 1))
                ev.setdefault(f"PDHL_BODY_ACCEPT__{sess}", []).append((i, 1))

        # 4: Asia H/L in LON and NYAM
        if sess in ("LON", "NYAM") and not math.isnan(ah[i]) and not math.isnan(al[i]):
            if lo < al[i] and cl > al[i] and (fd, f"AL_R_{sess}") not in seen_day:
                seen_day.add((fd, f"AL_R_{sess}"))
                ev[f"ASIA_HL_RECLAIM_{sess}"].append((i, 1))
            if hi > ah[i] and cl < ah[i] and (fd, f"AH_R_{sess}") not in seen_day:
                seen_day.add((fd, f"AH_R_{sess}"))
                ev[f"ASIA_HL_RECLAIM_{sess}"].append((i, -1))
            if cl < al[i] and c1 >= al[i] and (fd, f"AL_B_{sess}") not in seen_day:
                seen_day.add((fd, f"AL_B_{sess}"))
                ev[f"ASIA_HL_BREAK_{sess}"].append((i, -1))
            if cl > ah[i] and c1 <= ah[i] and (fd, f"AH_B_{sess}") not in seen_day:
                seen_day.add((fd, f"AH_B_{sess}"))
                ev[f"ASIA_HL_BREAK_{sess}"].append((i, 1))

        # 5: London H/L in NYAM
        if sess == "NYAM" and not math.isnan(lh[i]) and not math.isnan(ll[i]):
            if lo < ll[i] and cl > ll[i] and (fd, "LL_R") not in seen_day:
                seen_day.add((fd, "LL_R"))
                ev["LON_HL_RECLAIM_NYAM"].append((i, 1))
            if hi > lh[i] and cl < lh[i] and (fd, "LH_R") not in seen_day:
                seen_day.add((fd, "LH_R"))
                ev["LON_HL_RECLAIM_NYAM"].append((i, -1))
            if cl < ll[i] and c1 >= ll[i] and (fd, "LL_B") not in seen_day:
                seen_day.add((fd, "LL_B"))
                ev["LON_HL_BREAK_NYAM"].append((i, -1))
            if cl > lh[i] and c1 <= lh[i] and (fd, "LH_B") not in seen_day:
                seen_day.add((fd, "LH_B"))
                ev["LON_HL_BREAK_NYAM"].append((i, 1))

        # 6: PDM 50% & PDC first intraday touch
        for lvl_name, lvl_arr in (("PDM", pdm), ("PDC", pdc)):
            lv = float(lvl_arr[i])
            if not math.isnan(lv) and lo <= lv <= hi and (fd, f"{lvl_name}_{sess}") not in seen_day:
                seen_day.add((fd, f"{lvl_name}_{sess}"))
                approach_dir = 1 if c1 < lv else -1  # came from below (+1) or above (-1)
                ev[f"{lvl_name}_TOUCH_CONT"].append((i, approach_dir))
                ev[f"{lvl_name}_TOUCH_REV"].append((i, -approach_dir))

        # 7: Displacement vs Climax (min 4 bars apart)
        body = abs(cl - op)
        rng = max(hi - lo, 1e-9)
        d_bar = 1 if cl > op else -1
        q60 = ((cl - lo) / rng >= 0.60) if d_bar == 1 else ((hi - cl) / rng >= 0.60)
        if 0.75 * a <= body < 2.0 * a and q60 and (i - last_disp) >= 4:
            last_disp = i
            ev["DISP_Q60_075_CONT"].append((i, d_bar))
            ev.setdefault(f"DISP_Q60_075_CONT__{sess}", []).append((i, d_bar))
        if body >= 2.0 * a and (i - last_clx) >= 4:
            last_clx = i
            ev["CLIMAX_20_FADE"].append((i, -d_bar))
            ev["CLIMAX_20_CONT"].append((i, d_bar))
    return ev


def collect_nq_events(d: dict) -> Dict[str, List[Tuple[int, int]]]:
    """Extract zero-strategy causal event indices & directions on USTEC M15."""
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    oh, ol = d["orb_h"], d["orb_l"]
    pmh, pml = d["pm_h"], d["pm_l"]
    lh, ll = d["lon_h"], d["lon_l"]
    pdh, pdl = d["pdh"], d["pdl"]

    ev: Dict[str, List[Tuple[int, int]]] = {
        "NQ_ORB15_BO_ALL": [],
        "NQ_ORB15_BO_<0.15%": [],
        "NQ_ORB15_BO_0.15-0.35%": [],
        "NQ_ORB15_BO_0.35-0.60%": [],
        "NQ_ORB15_BO_>0.60%": [],
        "NQ_ORB15_JUDAS_REV": [],
        "NQ_PM_HL_RECLAIM": [],
        "NQ_PM_HL_BREAK": [],
        "NQ_LON_HL_RECLAIM": [],
        "NQ_LON_HL_BREAK": [],
        "NQ_PDHL_RECLAIM": [],
        "NQ_PDHL_BREAK": [],
    }
    seen_day = set()
    cur_fd = -1
    first_bo_dir = 0
    first_bo_bar = -999

    for i in range(25, n - 20):
        a = float(atr[i])
        if a <= 0 or math.isnan(a) or wd[i] >= 5:
            continue
        fd = int(fx_day[i])
        if fd != cur_fd:
            cur_fd = fd
            first_bo_dir = 0
            first_bo_bar = -999

        fhm = int(fx_hm[i])
        hi, lo, cl, c1 = float(h[i]), float(l[i]), float(c[i]), float(c[i - 1])

        # ORB15 Breakouts & Judas (09:45 NY = fx_hm 1005 .. 12:00 NY = fx_hm 1140)
        if 1005 <= fhm < 1140 and not math.isnan(oh[i]) and not math.isnan(ol[i]) and oh[i] > ol[i]:
            orb_pct = (oh[i] - ol[i]) / max(oh[i], 1e-9) * 100.0
            bkt = "<0.15%" if orb_pct < 0.15 else ("0.15-0.35%" if orb_pct < 0.35 else ("0.35-0.60%" if orb_pct <= 0.60 else ">0.60%"))
            if first_bo_dir == 0:
                if cl > oh[i]:
                    first_bo_dir, first_bo_bar = 1, i
                    ev["NQ_ORB15_BO_ALL"].append((i, 1))
                    ev[f"NQ_ORB15_BO_{bkt}"].append((i, 1))
                elif cl < ol[i]:
                    first_bo_dir, first_bo_bar = -1, i
                    ev["NQ_ORB15_BO_ALL"].append((i, -1))
                    ev[f"NQ_ORB15_BO_{bkt}"].append((i, -1))
            elif first_bo_bar < i and fhm <= 1050 and (fd, "JUDAS") not in seen_day:
                # Reversal back past opposite ORB edge by <= 10:30 NY (fx_hm <= 1050)
                if first_bo_dir == 1 and cl < ol[i]:
                    seen_day.add((fd, "JUDAS"))
                    ev["NQ_ORB15_JUDAS_REV"].append((i, -1))
                elif first_bo_dir == -1 and cl > oh[i]:
                    seen_day.add((fd, "JUDAS"))
                    ev["NQ_ORB15_JUDAS_REV"].append((i, 1))

        # 09:30-11:30 NY (fx_hm [990, 1110)) Liquidity Sweeps vs Breakouts
        if 990 <= fhm < 1110:
            for tag, lvl_h, lvl_l in (("PM_HL", pmh, pml), ("LON_HL", lh, ll), ("PDHL", pdh, pdl)):
                vh, vl = float(lvl_h[i]), float(lvl_l[i])
                if math.isnan(vh) or math.isnan(vl):
                    continue
                if lo < vl and cl > vl and (fd, f"{tag}_RL") not in seen_day:
                    seen_day.add((fd, f"{tag}_RL"))
                    ev[f"NQ_{tag}_RECLAIM"].append((i, 1))
                if hi > vh and cl < vh and (fd, f"{tag}_RH") not in seen_day:
                    seen_day.add((fd, f"{tag}_RH"))
                    ev[f"NQ_{tag}_RECLAIM"].append((i, -1))
                if cl < vl and c1 >= vl and (fd, f"{tag}_BL") not in seen_day:
                    seen_day.add((fd, f"{tag}_BL"))
                    ev[f"NQ_{tag}_BREAK"].append((i, -1))
                if cl > vh and c1 <= vh and (fd, f"{tag}_BH") not in seen_day:
                    seen_day.add((fd, f"{tag}_BH"))
                    ev[f"NQ_{tag}_BREAK"].append((i, 1))
    return ev


# ── Module 3: Pure Bias Predictive Power ─────────────────────────────────────────────────────────
def run_module3(d: dict, anchors: List[Tuple[str, int]]) -> pd.DataFrame:
    c, atr, n = d["c"], d["atr14"], d["n"]
    fx_hm, wd = d["fx_hm"], d["ny_wd"]
    tr, oos, eod_idx = d["is_train"], d["is_oos"], d["eod_idx"]

    h4_dir = np.where(d["h4_c"] > d["h4_e20"], np.where(d["h4_e20"] > d["h4_e50"], 1, 0), np.where(d["h4_e20"] < d["h4_e50"], -1, 0))
    h1_dir = np.where(d["h1_c"] > d["h1_e20"], np.where(d["h1_e20"] > d["h1_e50"], 1, 0), np.where(d["h1_e20"] < d["h1_e50"], -1, 0))
    d1_dir = np.where(d["pdc"] > d["d1_e50"], 1, np.where(d["pdc"] < d["d1_e50"], -1, 0))
    mid_dir = np.where(c > d["ny_mid_open"], 1, np.where(c < d["ny_mid_open"], -1, 0))
    pdm_dir = np.where(c > d["pdm"], 1, np.where(c < d["pdm"], -1, 0))
    pdhl_dir = d["pdhl_react"]

    bias_map = [
        ("1. 4H EMA20/50 + C", h4_dir),
        ("2. 1H EMA20/50 + C", h1_dir),
        ("3. D1 Close vs EMA50", d1_dir),
        ("4. Price vs Midnight Open", mid_dir),
        ("5. Price vs PDM (50%)", pdm_dir),
        ("6. Intraday PDH/PDL Reaction", pdhl_dir),
    ]

    rows = []
    for aname, anchor_fhm in anchors:
        idxs = np.where((fx_hm == anchor_fhm) & (wd < 5) & (~np.isnan(atr)))[0]
        for bname, b_arr in bias_map:
            for hz_lbl, step_b in [("+2h (8b)", 8), ("+4h (16b)", 16), ("16:00 NY", -1)]:
                pts_l, atrs_l, tr_l, oos_l = [], [], [], []
                for idx in idxs:
                    bd = int(b_arr[idx])
                    if bd == 0 or atr[idx] <= 1e-9:
                        continue
                    t_idx = int(eod_idx[idx]) if step_b < 0 else (int(idx) + step_b)
                    if t_idx <= idx or t_idx >= n:
                        continue
                    dp = bd * (float(c[t_idx]) - float(c[idx]))
                    da = dp / float(atr[idx])
                    pts_l.append(dp)
                    atrs_l.append(da)
                    if tr[idx]:
                        tr_l.append(da)
                    elif oos[idx]:
                        oos_l.append(da)
                if len(pts_l) < 20:
                    continue
                a_arr = np.array(atrs_l, dtype=np.float64)
                p_arr = np.array(pts_l, dtype=np.float64)
                tr_m = float(np.mean(tr_l)) if len(tr_l) >= 5 else math.nan
                oos_m = float(np.mean(oos_l)) if len(oos_l) >= 5 else math.nan
                sm = (not math.isnan(tr_m)) and (not math.isnan(oos_m)) and (tr_m * oos_m > 0)
                rows.append({
                    "Symbol": d["symbol"],
                    "Anchor": aname,
                    "Bias_Model": bname,
                    "Horizon": hz_lbl,
                    "N": len(p_arr),
                    "Win%": round(float(np.mean(p_arr > 0) * 100.0), 2),
                    "Mean_ATR": round(float(np.mean(a_arr)), 4),
                    "Mean_pt": round(float(np.mean(p_arr)), 2),
                    "t_stat": round(_t_stat(a_arr), 2),
                    "TR_ATR": round(tr_m, 4) if not math.isnan(tr_m) else math.nan,
                    "OOS_ATR": round(oos_m, 4) if not math.isnan(oos_m) else math.nan,
                    "SignMatch": sm,
                    "Net_ECN_pt": round(float(np.mean(p_arr)) - d["cost_ecn"], 2),
                })
    return pd.DataFrame(rows)


# ── Module 4: Consolidation & Regime Leakage Matrix ──────────────────────────────────────────────
def run_module4(d: dict, min_fhm: int, max_fhm: int) -> pd.DataFrame:
    h, l, c, atr = d["h"], d["l"], d["c"], d["atr14"]
    fx_hm, wd, n = d["fx_hm"], d["ny_wd"], d["n"]
    hh6, ll6 = d["hh6"], d["ll6"]
    tr, oos = d["is_train"], d["is_oos"]

    # Forward 4-bar & 8-bar efficiency, breakout follow-through, MFE/MAE
    eff4 = np.full(n, np.nan, dtype=np.float64)
    eff8 = np.full(n, np.nan, dtype=np.float64)
    mfe8_mae8 = np.full(n, np.nan, dtype=np.float64)
    bo_dir = np.zeros(n, dtype=np.int32)
    bo_follow8 = np.full(n, np.nan, dtype=np.float64)
    bo_rev8 = np.full(n, np.nan, dtype=np.float64)

    bar_diffs = np.abs(np.diff(c, prepend=c[0]))
    for i in range(15, n - 10):
        if wd[i] >= 5 or not (min_fhm <= fx_hm[i] < max_fhm) or math.isnan(atr[i]) or atr[i] <= 1e-9:
            continue
        den4 = float(np.sum(bar_diffs[i + 1:i + 5]))
        den8 = float(np.sum(bar_diffs[i + 1:i + 9]))
        if den4 > 1e-9:
            eff4[i] = abs(c[i + 4] - c[i]) / den4
        if den8 > 1e-9:
            eff8[i] = abs(c[i + 8] - c[i]) / den8

        # Track 6-bar range breakout follow-through vs chop reversal
        if not math.isnan(hh6[i]) and not math.isnan(ll6[i]):
            bd = 1 if c[i] > hh6[i] else (-1 if c[i] < ll6[i] else 0)
            if bd != 0:
                bo_dir[i] = bd
                fut_h = h[i + 1:i + 9]
                fut_l = l[i + 1:i + 9]
                mfe = float(np.max(fut_h) - c[i]) if bd == 1 else float(c[i] - np.min(fut_l))
                mae = float(c[i] - np.min(fut_l)) if bd == 1 else float(np.max(fut_h) - c[i])
                mfe8_mae8[i] = mfe / max(mae, atr[i] * 0.1)
                dp8 = bd * (c[i + 8] - c[i])
                bo_follow8[i] = 1.0 if dp8 > 0.25 * atr[i] else 0.0
                bo_rev8[i] = 1.0 if dp8 < 0 else 0.0

    features = [
        ("KER(10)", d["ker10"], [("<0.20", -1e9, 0.20), ("0.20-0.35", 0.20, 0.35), ("0.35-0.55", 0.35, 0.55), (">0.55", 0.55, 1e9)]),
        ("vol_ratio", d["vol_ratio"], [("<0.75", -1e9, 0.75), ("0.75-1.00", 0.75, 1.00), ("1.00-1.35", 1.00, 1.35), (">1.35", 1.35, 1e9)]),
        ("RVOL(20)", d["rvol20"], [("<0.80", -1e9, 0.80), ("0.80-1.20", 0.80, 1.20), (">1.20", 1.20, 1e9)]),
        ("ADR14_Used%", d["adr_used_pct"], [("<40%", -1e9, 40.0), ("40-75%", 40.0, 75.0), ("75-100%", 75.0, 100.0), (">100%", 100.0, 1e9)]),
    ]

    rows = []
    valid_base = (wd < 5) & (fx_hm >= min_fhm) & (fx_hm < max_fhm) & (~np.isnan(eff8))
    for fname, farr, bins in features:
        for blbl, lo_v, hi_v in bins:
            m = valid_base & (~np.isnan(farr)) & (farr >= lo_v) & (farr < hi_v)
            mb = m & (bo_dir != 0)
            if np.sum(mb) < 25:
                continue
            ft_all = float(np.nanmean(bo_follow8[mb]) * 100.0)
            rv_all = float(np.nanmean(bo_rev8[mb]) * 100.0)
            ft_tr = float(np.nanmean(bo_follow8[mb & tr]) * 100.0) if np.sum(mb & tr) > 10 else math.nan
            ft_oos = float(np.nanmean(bo_follow8[mb & oos]) * 100.0) if np.sum(mb & oos) > 10 else math.nan
            rows.append({
                "Symbol": d["symbol"],
                "Metric": fname,
                "Bin": blbl,
                "N_Bars": int(np.sum(m)),
                "Eff4": round(float(np.nanmean(eff4[m])), 3),
                "Eff8": round(float(np.nanmean(eff8[m])), 3),
                "N_Break": int(np.sum(mb)),
                "BO_Follow8%": round(ft_all, 1),
                "BO_ChopRev8%": round(rv_all, 1),
                "TR_Follow%": round(ft_tr, 1) if not math.isnan(ft_tr) else math.nan,
                "OOS_Follow%": round(ft_oos, 1) if not math.isnan(ft_oos) else math.nan,
                "Mean_MFE/MAE": round(float(np.nanmean(mfe8_mae8[mb])), 2),
            })
    return pd.DataFrame(rows)


# ── Module 5: Natural MFE / MAE Geometry Map ─────────────────────────────────────────────────────
def run_module5(
    d: dict,
    named_events: List[Tuple[str, List[Tuple[int, int]]]],
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    h, l, c, atr, n = d["h"], d["l"], d["c"], d["atr14"], d["n"]
    oh, ol = d["orb_h"], d["orb_l"]
    is_nq = d["symbol"] == "USTEC"

    all_rows, win_rows = [], []
    for ename, evs in named_events:
        if len(evs) < 15:
            continue
        for hz in (4, 8, 16):
            mfe_a, mae_a, mfe_p, mae_p, mae_orb = [], [], [], [], []
            # Winners pre-target MAE (strictly max adverse excursion up to & including bar hitting target)
            pre15_a, pre15_p, pre15_o = [], [], []
            pre20_a, pre20_p, pre20_o = [], [], []

            for idx, ds in evs:
                if idx + hz >= n or math.isnan(atr[idx]) or atr[idx] <= 1e-9:
                    continue
                a = float(atr[idx])
                ent = float(c[idx])
                fh = h[idx + 1:idx + hz + 1]
                fl = l[idx + 1:idx + hz + 1]
                fav_seq = (fh - ent) / a if ds == 1 else (ent - fl) / a
                adv_seq = (ent - fl) / a if ds == 1 else (fh - ent) / a
                mfe_val = max(0.0, float(np.max(fav_seq)))
                mae_val = max(0.0, float(np.max(adv_seq)))
                mfe_a.append(mfe_val)
                mae_a.append(mae_val)
                mfe_p.append(mfe_val * a / max(ent, 1e-9) * 100.0)
                mae_p.append(mae_val * a / max(ent, 1e-9) * 100.0)
                orb_r = float(oh[idx] - ol[idx]) if (is_nq and not math.isnan(oh[idx]) and not math.isnan(ol[idx])) else math.nan
                if not math.isnan(orb_r) and orb_r > 1e-9:
                    mae_orb.append(mae_val * a / orb_r * 100.0)

                hit15 = np.where(fav_seq >= 1.5)[0]
                if len(hit15) > 0:
                    k1 = int(hit15[0])
                    pm15 = max(0.0, float(np.max(adv_seq[:k1 + 1])))
                    pre15_a.append(pm15)
                    pre15_p.append(pm15 * a / max(ent, 1e-9) * 100.0)
                    if not math.isnan(orb_r) and orb_r > 1e-9:
                        pre15_o.append(pm15 * a / orb_r * 100.0)

                hit20 = np.where(fav_seq >= 2.0)[0]
                if len(hit20) > 0:
                    k2 = int(hit20[0])
                    pm20 = max(0.0, float(np.max(adv_seq[:k2 + 1])))
                    pre20_a.append(pm20)
                    pre20_p.append(pm20 * a / max(ent, 1e-9) * 100.0)
                    if not math.isnan(orb_r) and orb_r > 1e-9:
                        pre20_o.append(pm20 * a / orb_r * 100.0)

            if len(mfe_a) < 15:
                continue
            r_all = {
                "Symbol": d["symbol"], "Event": ename, "Win_Bars": hz, "N": len(mfe_a),
                "MFE_p50_ATR": round(float(np.percentile(mfe_a, 50)), 2),
                "MFE_p75_ATR": round(float(np.percentile(mfe_a, 75)), 2),
                "MFE_p90_ATR": round(float(np.percentile(mfe_a, 90)), 2),
                "MFE_p50_%": round(float(np.percentile(mfe_p, 50)), 3),
                "MFE_p75_%": round(float(np.percentile(mfe_p, 75)), 3),
                "MAE_p50_ATR": round(float(np.percentile(mae_a, 50)), 2),
                "MAE_p75_ATR": round(float(np.percentile(mae_a, 75)), 2),
                "MAE_p90_ATR": round(float(np.percentile(mae_a, 90)), 2),
                "MAE_p75_%": round(float(np.percentile(mae_p, 75)), 3),
                "MAE_p75_ORB%": round(float(np.percentile(mae_orb, 75)), 1) if len(mae_orb) >= 10 else math.nan,
            }
            all_rows.append(r_all)

            for thr_lbl, pa, pp, po in (("MFE>=1.5ATR", pre15_a, pre15_p, pre15_o), ("MFE>=2.0ATR", pre20_a, pre20_p, pre20_o)):
                if len(pa) < 10:
                    continue
                win_rows.append({
                    "Symbol": d["symbol"], "Event": ename, "Win_Bars": hz, "Target": thr_lbl,
                    "Winners_N": len(pa), "HitRate%": round(len(pa) / len(mfe_a) * 100.0, 1),
                    "PreMAE_p50_ATR": round(float(np.percentile(pa, 50)), 2),
                    "PreMAE_p75_ATR": round(float(np.percentile(pa, 75)), 2),
                    "PreMAE_p90_ATR": round(float(np.percentile(pa, 90)), 2),
                    "PreMAE_p75_%": round(float(np.percentile(pp, 75)), 3),
                    "PreMAE_p90_%": round(float(np.percentile(pp, 90)), 3),
                    "PreMAE_p75_ORB%": round(float(np.percentile(po, 75)), 1) if len(po) >= 10 else math.nan,
                    "PreMAE_p90_ORB%": round(float(np.percentile(po, 90)), 1) if len(po) >= 10 else math.nan,
                })
    return pd.DataFrame(all_rows), pd.DataFrame(win_rows)


def main() -> None:
    print("Loading causal TZ_NY M15/H1/H4/D1 data for XAUUSD and USTEC...")
    xau = load_instrument_ny("XAUUSD", slip_pts=0.05)
    nq = load_instrument_ny("USTEC", slip_pts=0.50)
    print(f"XAU M15: N={xau['n']}, med_spread={xau['med_spr_pts']:.3f}pt, ECN_cost={xau['cost_ecn']:.3f}pt")
    print(f"NQ  M15: N={nq['n']}, med_spread={nq['med_spr_pts']:.2f}pt, ECN_cost={nq['cost_ecn']:.2f}pt, Fut_cost={nq['cost_fut']:.2f}pt")

    # Module 1
    xau_hr, xau_sess = run_module1(xau)
    nq_hr, nq_sess = run_module1(nq)

    # Module 2: Event Studies
    xau_ev = collect_xau_events(xau)
    nq_ev = collect_nq_events(nq)

    xau_m2_rows: List[dict] = []
    for k in sorted(xau_ev.keys()):
        xau_m2_rows.extend(_eval_event_list(xau, xau_ev[k], k, (1, 2, 4, 8, 12), include_eod=True))
    xau_m2_df = pd.DataFrame(xau_m2_rows)

    nq_m2_rows: List[dict] = []
    for k in sorted(nq_ev.keys()):
        nq_m2_rows.extend(_eval_event_list(nq, nq_ev[k], k, (1, 2, 4, 8, 16), include_eod=True))
    nq_m2_df = pd.DataFrame(nq_m2_rows)

    # Module 3: Bias Predictive Power
    xau_bias_df = run_module3(xau, [("London_02:00_NY", 540), ("NY_AM_08:30_NY", 930)])
    nq_bias_df = run_module3(nq, [("London_02:00_NY", 540), ("NY_AM_08:30_NY", 930), ("NQ_Cash_09:30_NY", 990)])

    # Module 4: Chop & Regime Matrix
    xau_reg_df = run_module4(xau, 540, 1260)   # 02:00-14:00 NY
    nq_reg_df = run_module4(nq, 900, 1260)     # 08:00-14:00 NY

    # Module 5: MFE / MAE Geometry
    xau_geo_all, xau_geo_win = run_module5(xau, [
        ("XAU_PDHL_1B_RECLAIM", xau_ev["PDHL_1B_RECLAIM"]),
        ("XAU_PDHL_2B_RECLAIM", xau_ev["PDHL_2B_RECLAIM"]),
        ("XAU_ASIA_SWP_LON", xau_ev["ASIA_HL_RECLAIM_LON"]),
        ("XAU_LON_SWP_NYAM", xau_ev["LON_HL_RECLAIM_NYAM"]),
        ("XAU_DISP_Q60_075", xau_ev["DISP_Q60_075_CONT"]),
    ])
    nq_geo_all, nq_geo_win = run_module5(nq, [
        ("NQ_ORB15_BO_ALL", nq_ev["NQ_ORB15_BO_ALL"]),
        ("NQ_ORB15_BO_0.15-0.35%", nq_ev["NQ_ORB15_BO_0.15-0.35%"]),
        ("NQ_ORB15_JUDAS_REV", nq_ev["NQ_ORB15_JUDAS_REV"]),
        ("NQ_PM_HL_RECLAIM", nq_ev["NQ_PM_HL_RECLAIM"]),
    ])

    # Section 6: Data-driven Classification of Real Edges vs Statistical Illusions
    all_ev_df = pd.concat([xau_m2_df.assign(Symbol="XAUUSD"), nq_m2_df.assign(Symbol="USTEC")], ignore_index=True)
    # Pick best horizon (+4b/+8b/+12b/+16b/EOD) per (Symbol, Event)
    ev_best = all_ev_df.sort_values("t_stat", ascending=False).groupby(["Symbol", "Event"], as_index=False).first()
    real_edges = ev_best[(ev_best["SignMatch"]) & (ev_best["t_stat"] >= 2.0) & (ev_best["Net_ECN_pt"] > 0)].sort_values("t_stat", ascending=False)
    fut_edges = ev_best[(ev_best["Symbol"] == "USTEC") & (ev_best["SignMatch"]) & (ev_best["t_stat"] >= 2.0) & (ev_best.get("Net_Fut_pt", -999) > 0)]
    traps = ev_best[(~ev_best["SignMatch"]) | (ev_best["t_stat"] < 1.5) | (ev_best["Net_ECN_pt"] <= 0)].sort_values("t_stat", ascending=True)

    lines = [
        "<!-- Tarih / Saat: 2026-12-18 15:36 (+03:00) -->",
        "# Sıfır-Strateji Quant EDA Raporu — `XAUUSD` & `USTEC (NQ)` (`M15`)",
        "",
        "> [!IMPORTANT]",
        "> **Metodoloji:** Hiçbir strateji kuralı veya SL/TP simülasyonu çalıştırılmamıştır. Tüm veriler `Europe/Athens -> UTC -> America/New_York (TZ_NY)` DST dönüşümüyle nedensel (`label='left', closed='left'`, `htf_close_ts <= m15_ts`) hazırlanmıştır. `TRAIN <= 2023-12-31` & `OOS >= 2024-01-01` arasında **yön değiştiren (`SignMatch=False`) veya maliyet eşiğini aşamayan** hiçbir bulgu edge kabul edilmemiştir.",
        f"> **Maliyet Eşiği:** `XAUUSD` (medyan spread `{xau['med_spr_pts']:.3f}` + `$0.07` ECN + `$0.05` kayma = **`{xau['cost_ecn']:.3f}` pt/oz**); `USTEC` (medyan spread `{nq['med_spr_pts']:.2f}` + `$7.00` ECN + `0.50` kayma = **`{nq['cost_ecn']:.2f}` pt ECN** | **`{nq['cost_fut']:.2f}` pt Futures**).",
        "",
        "---",
        "",
        "## Bölüm 6 — Yönetici Özeti: \"Veri Ne Diyor? (Gerçek Edge vs. İllüzyon)\"",
        "",
        "### 1. Gerçek İstatistiksel Edge'ler (Kanıtlı Adaylar · `SignMatch=True`, `t >= 2.0`, `Net > 0`)",
        "",
        df_to_md(real_edges[["Symbol", "Event", "Horizon", "N", "Win%", "Mean_ATR", "Mean_pt", "t_stat", "TR_ATR", "OOS_ATR", "Net_ECN_pt", "Net_ECN_t"]].head(15)),
        "",
        "#### USTEC Ek Futures ($1.50/lot) Eşiğini Geçen Adaylar",
        "",
        df_to_md(fut_edges[["Symbol", "Event", "Horizon", "N", "Win%", "Mean_ATR", "Mean_pt", "t_stat", "TR_ATR", "OOS_ATR", "Net_ECN_pt", "Net_Fut_pt", "Net_Fut_t"]]) if len(fut_edges) else "_Futures maliyetini geçen ekstra aday bulunamadı._",
        "",
        "### 2. İstatistiksel İllüzyonlar / Tuzaklar (`SignMatch=False`, `t < 1.5` veya `Net <= 0`)",
        "",
        df_to_md(traps[["Symbol", "Event", "Horizon", "N", "Win%", "Mean_ATR", "Mean_pt", "t_stat", "TR_ATR", "OOS_ATR", "SignMatch", "Net_ECN_pt"]].head(18)),
        "",
        "### 3. Bias & Geometri Reçetesi (Verinin Doğrudan İşaret Ettikleri)",
        "",
        "- **En Yüksek Öngörülü Biaslar (Modül 3 Özeti):** Aşağıdaki tabloda `SignMatch=True` ve en yüksek `t-stat` değerine sahip çapa×bias çiftleri özetlenmiştir:",
        "",
        df_to_md(pd.concat([xau_bias_df, nq_bias_df], ignore_index=True).query("SignMatch == True").sort_values("t_stat", ascending=False).head(12)),
        "",
        "- **Rejim & Stop-Hunt / TP Tavanı Referansları:** Modül 1 (Seans Range `p50 / p75`), Modül 4 (`KER10`, `vol_ratio`, `ADR14_Used%`) ve Modül 5 (`PreMAE p75/p90`) tabloları aşağıda eksiksiz sunulmuştur.",
        "",
        "---",
        "",
        "## Modül 1 — Saatlik Mikroyapı (`00:00–23:00 NY`) & Gerçek Seans Range Dağılımı",
        "",
        "### 1A. `XAUUSD` Saatlik Mikroyapı & Lag-1 Otokorelasyon",
        "",
        df_to_md(xau_hr),
        "",
        "### 1B. `USTEC (NQ)` Saatlik Mikroyapı & Lag-1 Otokorelasyon",
        "",
        df_to_md(nq_hr),
        "",
        "### 1C. Gerçek Seans Range Dağılımı (`XAUUSD` & `USTEC`)",
        "",
        "**XAUUSD:**",
        "",
        df_to_md(xau_sess),
        "",
        "**USTEC (NQ):**",
        "",
        df_to_md(nq_sess),
        "",
        "---",
        "",
        "## Modül 2 — Saf Olay Çalışması (Zero-Strategy Event Study)",
        "",
        "### 2A. `XAUUSD M15` Ham Olayları (Overall + Seans Kırılımları: `+1, +2, +4, +8, +12, 16:00 NY`)",
        "",
        df_to_md(xau_m2_df[xau_m2_df["Horizon"].isin(["+4b", "+8b", "+12b", "16:00_NY"])]),
        "",
        "<details><summary>XAUUSD Kısa Ufuklar (+1b, +2b) Tam Tablosu</summary>\n\n" + df_to_md(xau_m2_df[xau_m2_df["Horizon"].isin(["+1b", "+2b"])]) + "\n\n</details>",
        "",
        "### 2B. `USTEC (NQ) M15` Ham Olayları (`ORB15` Dilimleri, Judas, PM/Lon/PDHL)",
        "",
        df_to_md(nq_m2_df[nq_m2_df["Horizon"].isin(["+4b", "+8b", "+16b", "16:00_NY"])]),
        "",
        "<details><summary>USTEC Kısa Ufuklar (+1b, +2b) Tam Tablosu</summary>\n\n" + df_to_md(nq_m2_df[nq_m2_df["Horizon"].isin(["+1b", "+2b"])]) + "\n\n</details>",
        "",
        "---",
        "",
        "## Modül 3 — 6 Bias Göstergesinin Saf Öngörü Gücü (`02:00 / 08:30 / 09:30 NY`)",
        "",
        "### 3A. `XAUUSD` Bias Güç Yarışması",
        "",
        df_to_md(xau_bias_df),
        "",
        "### 3B. `USTEC (NQ)` Bias Güç Yarışması",
        "",
        df_to_md(nq_bias_df),
        "",
        "---",
        "",
        "## Modül 4 — Konsolidasyon (Chop) & Rejim Sızıntı Matrisi",
        "",
        "### 4A. `XAUUSD M15` Rejim Dilimleri (`02:00–14:00 NY`)",
        "",
        df_to_md(xau_reg_df),
        "",
        "### 4B. `USTEC (NQ) M15` Rejim Dilimleri (`08:00–14:00 NY`)",
        "",
        df_to_md(nq_reg_df),
        "",
        "---",
        "",
        "## Modül 5 — Doğal `MFE / MAE` Geometri Haritası (`4 / 8 / 16` Bar & Kazananların Ön-MAE'si)",
        "",
        "### 5A. Tüm Olaylarda `MFE / MAE` Yüzdelikleri (`ATR14` & `%`)",
        "",
        df_to_md(pd.concat([xau_geo_all, nq_geo_all], ignore_index=True)),
        "",
        "### 5B. Kritik Stop-Hunt Tablosu: Sonunda `MFE >= 1.5x / 2.0x ATR` Üretenlerin Ön-Çekilme (`PreMAE`) Dağılımı",
        "",
        df_to_md(pd.concat([xau_geo_win, nq_geo_win], ignore_index=True)),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {REPORT_PATH} ({len(lines)} lines)")
    print("\n--- TOP REAL EDGES ---")
    print(real_edges[["Symbol", "Event", "Horizon", "N", "Win%", "Mean_ATR", "Mean_pt", "t_stat", "TR_ATR", "OOS_ATR", "Net_ECN_pt"]].head(10).to_string(index=False))
    print("\n--- TOP TRAPS / ILLUSIONS ---")
    print(traps[["Symbol", "Event", "Horizon", "N", "Win%", "Mean_ATR", "t_stat", "TR_ATR", "OOS_ATR", "SignMatch", "Net_ECN_pt"]].head(10).to_string(index=False))


if __name__ == "__main__":
    main()
