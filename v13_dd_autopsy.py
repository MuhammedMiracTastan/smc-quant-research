# Tarih / Saat: 2026-12-18 23:45 (+03:00)
"""
V13 XAU Core Pro V2 — %1.0 Risk Drawdown Autopsy & FTMO 2-Step Gerçekçilik Analizi
- Hedef: V2_C1FP+C2+M3A_K+M3B | Max3_Free | X_LOCK15_3R (%1.0 sabit risk, $10,000, $7/lot ECN + $0.05 kayma)
- Taban Parite Doğrulaması: N=750, TR_Net=$9,226.01, OOS_Net=$18,043.52, MaxDD=14.68%
- Bölüm 1: TRAIN & OOS ayrı ayrı en kötü 5 DD çukuru + en kötü 2+2 çukurun işlem-işlem dökümü
- Bölüm 2: 6 boyutlu kök neden ayrıştırması (Modül/Alt-Giriş, Aynı Gün Kümeleme, Saat/Gün, SL%, Rejim, Yön/D1)
- Bölüm 3: %1.0 baz riski koruyan kontrollü DD iyileştirme testleri (T1..T7 + H1..H3 Hibrit frenler)
- Bölüm 4: FTMO 2-Step Phase 1 Rolling Start & Block Bootstrap (2,000 sim, 5 günlük bloklar)
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from quant_eda_xau_nq import load_instrument_ny  # noqa: E402
from v12_xau_core_research import compute_fast_bias  # noqa: E402
from v13_xau_core_v2_research import (  # noqa: E402
    V2Signal,
    detect_c1_v2,
    detect_c2_v2,
    detect_m3a_lonhl_bo,
    detect_m3b_nyam_pull,
    enrich_v2_features,
    merge_v2,
)

REPORT_PATH = SCRIPT_DIR / "v13_dd_autopsy_report.md"
ALL_YEARS = (2021, 2022, 2023, 2024, 2025, 2026)
DOW_NAMES = {0: "Mon", 1: "Tue", 2: "Wed", 3: "Thu", 4: "Fri", 5: "Sat", 6: "Sun"}


def _sub_type(sig: V2Signal) -> str:
    if sig.setup == "C1_ASIA_BO":
        return "C1_FVG" if "FVG" in sig.note else "C1_BUF015"
    if sig.setup == "C2_LON_PDHL":
        return "C2"
    if sig.setup == "M3A_LON_BO":
        return "M3A_FVG" if "FVG" in sig.note else "M3A_BUF015"
    if sig.setup == "M3B_NY_PULL":
        return "M3B_SWP" if sig.note.startswith("SWP") else "M3B_BOS"
    return sig.setup


def _time_bucket(ny_hm: int, setup: str) -> str:
    if setup == "C2_LON_PDHL":
        return "London_C2 (02:00-06:00)"
    if 495 <= ny_hm < 525:
        return "08:15-08:45 (US News)"
    if 525 <= ny_hm < 570:
        return "08:45-09:30 (Pre-Cash)"
    if 570 <= ny_hm < 630:
        return "09:30-10:30 (Cash Open)"
    return "10:30-11:30 (Late AM)"


def _sl_bucket(sl_pct: float) -> str:
    if sl_pct < 0.20:
        return "<0.20%"
    if sl_pct < 0.28:
        return "0.20-0.28%"
    if sl_pct < 0.38:
        return "0.28-0.38%"
    return ">0.38%"


def _adr_bucket(v: float) -> str:
    if math.isnan(v):
        return "NA"
    if v < 50.0:
        return "<50%"
    if v <= 80.0:
        return "50-80%"
    return ">80%"


def _vr_bucket(v: float) -> str:
    if math.isnan(v):
        return "NA"
    if v < 0.80:
        return "<0.80"
    if v <= 1.25:
        return "0.80-1.25"
    return ">1.25"


def _ker_bucket(v: float) -> str:
    if math.isnan(v):
        return "NA"
    if v < 0.20:
        return "<0.20"
    if v <= 0.35:
        return "0.20-0.35"
    return ">0.35"


def _h1sp_bucket(v: float) -> str:
    if math.isnan(v):
        return "NA"
    if v < 0.15:
        return "<0.15x"
    if v < 0.40:
        return "0.15-0.40x"
    return ">=0.40x"


def _rng_bucket(v: float) -> str:
    if math.isnan(v):
        return "NA"
    if v < 0.35:
        return "<0.35%"
    if v <= 0.70:
        return "0.35-0.70%"
    return ">0.70%"


def _risk_pct_for_state(risk_mode: str, bal: float, peak_eq: float, consec_losses: int) -> float:
    dd_pct = ((peak_eq - bal) / peak_eq * 100.0) if peak_eq > 0 else 0.0
    if risk_mode == "FIXED_10":
        return 0.01
    if risk_mode == "FIXED_05":
        return 0.005
    if risk_mode == "H1_STEP_DD4":
        # Normal 1.0%; drop to 0.50% when DD >= 4.0%; recover back to 1.0% when DD < 2.0%
        return 0.005 if dd_pct >= 4.0 else 0.01
    if risk_mode == "H2_STEP_DD3_5":
        if dd_pct >= 6.0:
            return 0.0025
        if dd_pct >= 3.0:
            return 0.005
        return 0.01
    if risk_mode == "H3_STREAK_HALF":
        return 0.005 if consec_losses >= 2 else 0.01
    return 0.01


def run_autopsy_sim(
    d: dict,
    signals: List[V2Signal],
    spec: AssetSpec,
    in_oos: bool,
    max_per_day: int = 3,
    max_daily_losses: Optional[int] = None,
    cooldown_streak_len: int = 0,
    cooldown_days: int = 0,
    risk_mode: str = "FIXED_10",
    sig_filter: Optional[Callable[[dict, V2Signal], bool]] = None,
) -> dict:
    o, h, l, c, spr_pts, n_tot = d["o"], d["h"], d["l"], d["c"], d["spr_pts"], d["n"]
    fx_hm, fx_day, ny_ts = d["fx_hm"], d["fx_day"], d["ny_ts"]
    split_mask = d["is_oos"] if in_oos else d["is_train"]
    years = ny_ts.dt.year.values
    slip_px = spec.slippage_price

    # Build ordered trading day index for cooldown skipping
    uniq_days = np.unique(fx_day[split_mask])
    day_to_pos = {int(fd): idx for idx, fd in enumerate(uniq_days)}

    bal = INITIAL_BALANCE
    peak_eq = INITIAL_BALANCE
    max_dd = 0.0
    max_daily_dd = 0.0
    busy_until = -1
    day_cnt: Dict[int, int] = {}
    day_loss_cnt: Dict[int, int] = {}
    day_start_eq: Dict[int, float] = {}
    consec_losses = 0
    cooldown_until_pos = -1

    # Hysteresis state for H1/H2
    h1_throttled = False
    h2_tier = 0  # 0=1.0%, 1=0.5%, 2=0.25%

    trades: List[dict] = []
    raw_p, net_p, yrs = [], [], []

    for sig in signals:
        if sig.bar < 0 or sig.bar + 1 >= n_tot or not split_mask[sig.bar]:
            continue
        if sig_filter is not None and not sig_filter(d, sig):
            continue
        if sig.bar <= busy_until:
            continue
        dpos = day_to_pos.get(sig.fx_day, -1)
        if cooldown_days > 0 and dpos <= cooldown_until_pos:
            continue
        if day_cnt.get(sig.fx_day, 0) >= max_per_day:
            continue
        if max_daily_losses is not None and day_loss_cnt.get(sig.fx_day, 0) >= max_daily_losses:
            continue

        d_sign = sig.direction
        sl_px = sig.sl_px
        eod_fhm = 1365  # 15:45 NY bar closes at 16:00 NY
        fb = -1
        re = sig.entry_req
        ae = sig.entry_req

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

        # Initialize day start equity before first trade of the day
        if sig.fx_day not in day_start_eq:
            day_start_eq[sig.fx_day] = bal

        # Resolve risk % (including hysteresis for H1/H2)
        cur_dd = ((peak_eq - bal) / peak_eq * 100.0) if peak_eq > 0 else 0.0
        if risk_mode == "H1_STEP_DD4":
            if cur_dd >= 4.0:
                h1_throttled = True
            elif cur_dd < 2.0:
                h1_throttled = False
            risk_pct = 0.005 if h1_throttled else 0.01
        elif risk_mode == "H2_STEP_DD3_5":
            if cur_dd >= 6.0:
                h2_tier = 2
            elif cur_dd >= 3.0 and h2_tier < 1:
                h2_tier = 1
            elif cur_dd < 1.5:
                h2_tier = 0
            elif cur_dd < 4.0 and h2_tier == 2:
                h2_tier = 1
            risk_pct = 0.0025 if h2_tier == 2 else (0.005 if h2_tier == 1 else 0.01)
        else:
            risk_pct = _risk_pct_for_state(risk_mode, bal, peak_eq, consec_losses)

        tp_rr = 3.0
        tp_px = ae + d_sign * tp_rr * rd
        rtp_px = re + d_sign * tp_rr * rrd

        rusd = bal * risk_pct
        lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
        slc, rslc = sl_px, sl_px
        mfav = 0.0
        locked2 = False
        exb = -1
        ex_rsn = "EOD"
        rpnl = egr = 0.0
        worst_trade_dd = 0.0
        worst_trade_day_dd = 0.0
        worst_intrabar_pnl = 0.0
        end_k = min(n_tot - 1, fb + 96)

        for k in range(fb, end_k + 1):
            spk = float(spr_pts[k])
            blo, bhi = float(l[k]), float(h[k])
            alo, ahi = blo + spk, bhi + spk

            wpx = max(blo - slip_px, slc - slip_px) if d_sign == 1 else min(ahi + slip_px, slc + slip_px)
            w_pnl = d_sign * (wpx - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
            weq = bal + w_pnl
            peak_eq = max(peak_eq, bal)
            t_dd = (peak_eq - weq) / peak_eq * 100.0
            d_dd = (day_start_eq[sig.fx_day] - weq) / max(day_start_eq[sig.fx_day], 1e-9) * 100.0
            max_dd = max(max_dd, t_dd)
            max_daily_dd = max(max_daily_dd, d_dd)
            worst_trade_dd = max(worst_trade_dd, t_dd)
            worst_trade_day_dd = max(worst_trade_day_dd, d_dd)
            worst_intrabar_pnl = min(worst_intrabar_pnl, w_pnl)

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
                ex_rsn = "TP_3R"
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
                slc, rslc = ae + d_sign * 1.5 * rd, re + d_sign * 1.5 * rrd

        if exb < 0:
            exb = end_k
            spk = float(spr_pts[exb])
            epx = (float(c[exb]) - slip_px) if d_sign == 1 else (float(c[exb]) + spk + slip_px)
            rpnl = d_sign * (float(c[exb]) - re) * lots * spec.usd_per_unit
            egr = d_sign * (epx - ae) * lots * spec.usd_per_unit

        npnl = egr - spec.comm_per_lot * lots
        bal += npnl
        peak_eq = max(peak_eq, bal)
        closed_dd = (peak_eq - bal) / peak_eq * 100.0
        max_dd = max(max_dd, closed_dd)
        closed_day_dd = (day_start_eq[sig.fx_day] - bal) / max(day_start_eq[sig.fx_day], 1e-9) * 100.0
        max_daily_dd = max(max_daily_dd, closed_day_dd)

        raw_p.append(rpnl)
        net_p.append(npnl)
        yrs.append(int(years[fb]))
        busy_until = max(busy_until, exb)
        day_cnt[sig.fx_day] = day_cnt.get(sig.fx_day, 0) + 1
        same_day_idx = day_cnt[sig.fx_day]
        if npnl < 0:
            day_loss_cnt[sig.fx_day] = day_loss_cnt.get(sig.fx_day, 0) + 1
            consec_losses += 1
            if cooldown_streak_len > 0 and cooldown_days > 0 and consec_losses >= cooldown_streak_len:
                cooldown_until_pos = dpos + cooldown_days
                consec_losses = 0
        else:
            consec_losses = 0

        si = sig.bar
        h1a = float(d["h1_atr14"][si]) if not math.isnan(d["h1_atr14"][si]) else math.nan
        e20, e50 = float(d["h1_e20"][si]), float(d["h1_e50"][si])
        h1_sp_atr = abs(e20 - e50) / h1a if (not math.isnan(h1a) and h1a > 0 and not math.isnan(e20) and not math.isnan(e50)) else math.nan
        a_rng_pct = ((float(d["asia_h"][si]) - float(d["asia_l"][si])) / float(d["asia_l"][si]) * 100.0) if (not math.isnan(d["asia_h"][si]) and not math.isnan(d["asia_l"][si]) and d["asia_l"][si] > 0) else math.nan
        l_rng_pct = ((float(d["lon8_h"][si]) - float(d["lon8_l"][si])) / float(d["lon8_l"][si]) * 100.0) if (not math.isnan(d["lon8_h"][si]) and not math.isnan(d["lon8_l"][si]) and d["lon8_l"][si] > 0) else math.nan
        d1_e50 = float(d["d1_e50"][si])
        pdc = float(d["pdc"][si])
        d1_dir = (1 if pdc > d1_e50 else -1) if (not math.isnan(d1_e50) and not math.isnan(pdc)) else 0
        d1_aligned = "D1_ALIGNED" if d1_dir == d_sign else ("D1_COUNTER" if d1_dir == -d_sign else "D1_NA")
        ny_hm_sig = int(d["ny_hm"][si])
        net_r = npnl / max(rusd, 1e-9)
        w_r = min(net_r, worst_intrabar_pnl / max(rusd, 1e-9))

        trades.append({
            "split": "OOS" if in_oos else "TR",
            "fx_day": int(sig.fx_day),
            "fill_ny": ny_ts.iloc[fb].strftime("%Y-%m-%d %H:%M"),
            "exit_ny": ny_ts.iloc[exb].strftime("%Y-%m-%d %H:%M"),
            "fill_ts": ny_ts.iloc[fb],
            "sig_ny_hm": ny_hm_sig,
            "dow": DOW_NAMES.get(int(d["ny_wd"][si]), "?"),
            "setup": sig.setup,
            "note": sig.note,
            "sub_type": _sub_type(sig),
            "dir": "LONG" if d_sign == 1 else "SHORT",
            "same_day_idx": same_day_idx,
            "entry": round(ae, 2),
            "sl_px": round(sl_px, 2),
            "sl_pct": rd / max(ae, 1e-9) * 100.0,
            "rvol": float(d["rvol20"][si]) if not math.isnan(d["rvol20"][si]) else math.nan,
            "ker10": float(d["ker10"][si]) if not math.isnan(d["ker10"][si]) else math.nan,
            "h1_sp_atr": h1_sp_atr,
            "adr_used": float(d["adr_used_pct"][si]) if not math.isnan(d["adr_used_pct"][si]) else math.nan,
            "vol_ratio": float(d["vol_ratio"][si]) if not math.isnan(d["vol_ratio"][si]) else math.nan,
            "asia_rng_pct": a_rng_pct,
            "lon8_rng_pct": l_rng_pct,
            "d1_aligned": d1_aligned,
            "time_bucket": _time_bucket(ny_hm_sig, sig.setup),
            "exit_rsn": ex_rsn,
            "risk_pct_used": risk_pct * 100.0,
            "risk_usd": rusd,
            "raw_pnl": rpnl,
            "net_pnl": npnl,
            "net_r": net_r,
            "worst_intrabar_r": w_r,
            "bal_after": bal,
            "peak_after": peak_eq,
            "cum_dd_pct": closed_dd,
            "intrabar_dd_pct": worst_trade_dd,
            "day_dd_pct": max(closed_day_dd, worst_trade_day_dd),
        })

    gp = sum(x for x in net_p if x > 0)
    gl = -sum(x for x in net_p if x < 0)
    yn = {}
    for yy, npv in zip(yrs, net_p):
        yn[yy] = yn.get(yy, 0.0) + npv
    return {
        "N": len(net_p),
        "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
        "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
        "PF": gp / gl if gl > 0 else 0.0,
        "MaxDD%": max_dd, "MaxDailyDD%": max_daily_dd,
        "gp": gp, "gl": gl, "yr_net": yn, "trades": trades,
    }


def extract_dd_episodes(df: pd.DataFrame) -> Tuple[List[dict], set]:
    """Extract distinct peak-to-trough-to-recovery DD episodes from a split DataFrame."""
    if df.empty:
        return [], set()
    df = df.reset_index(drop=True)
    peak_bal = INITIAL_BALANCE
    peak_date = df.loc[0, "fill_ny"][:10]
    ep_start = None
    episodes: List[dict] = []
    dd_indices = set()

    for i in range(len(df)):
        row = df.iloc[i]
        bal = float(row["bal_after"])
        dd_cl = float(row["cum_dd_pct"])
        dd_ib = float(row["intrabar_dd_pct"])
        if bal >= peak_bal and ep_start is not None:
            sub = df.iloc[ep_start:i + 1]
            trough_i = sub["intrabar_dd_pct"].idxmax()
            max_ib_dd = float(sub.loc[trough_i, "intrabar_dd_pct"])
            max_cl_dd = float(sub["cum_dd_pct"].max())
            # Compute DD in R from start to trough
            t_sub = df.iloc[ep_start:trough_i + 1]
            dd_r = float(t_sub["net_r"].sum())
            # Max consecutive SL
            mx_sl = cur_sl = 0
            for nr in sub["net_r"].values:
                if nr < 0:
                    cur_sl += 1
                    mx_sl = max(mx_sl, cur_sl)
                else:
                    cur_sl = 0
            t0 = pd.Timestamp(peak_date)
            t1 = pd.Timestamp(df.loc[trough_i, "fill_ny"][:10])
            t2 = pd.Timestamp(row["exit_ny"][:10])
            day_losses = sub.groupby("fx_day")["net_r"].sum()
            worst_day_dd = float(sub["day_dd_pct"].max())
            episodes.append({
                "ep_start": ep_start,
                "trough_i": trough_i,
                "rec_i": i,
                "Peak_Date": peak_date,
                "Trough_Date": df.loc[trough_i, "fill_ny"][:10],
                "Recovery_Date": row["exit_ny"][:10],
                "Max_IB_DD%": round(max_ib_dd, 2),
                "Max_CL_DD%": round(max_cl_dd, 2),
                "DD_R": round(dd_r, 2),
                "Trades": int(trough_i - ep_start + 1),
                "Tot_Trades_Rec": int(i - ep_start + 1),
                "Cal_Days_Trough": int((t1 - t0).days),
                "Cal_Days_Rec": int((t2 - t0).days),
                "Max_Consec_SL": mx_sl,
                "Worst_Day_DD%": round(worst_day_dd, 2),
                "Worst_Day_R": round(float(day_losses.min()), 2),
            })
            if max_ib_dd >= 4.0:
                for idx in range(ep_start, trough_i + 1):
                    dd_indices.add(idx)
            peak_bal = bal
            peak_date = row["exit_ny"][:10]
            ep_start = None
        elif bal >= peak_bal:
            peak_bal = bal
            peak_date = row["exit_ny"][:10]
        else:
            if ep_start is None:
                ep_start = i

    if ep_start is not None:
        sub = df.iloc[ep_start:]
        trough_i = sub["intrabar_dd_pct"].idxmax()
        max_ib_dd = float(sub.loc[trough_i, "intrabar_dd_pct"])
        max_cl_dd = float(sub["cum_dd_pct"].max())
        t_sub = df.iloc[ep_start:trough_i + 1]
        mx_sl = cur_sl = 0
        for nr in sub["net_r"].values:
            if nr < 0:
                cur_sl += 1
                mx_sl = max(mx_sl, cur_sl)
            else:
                cur_sl = 0
        t0 = pd.Timestamp(peak_date)
        t1 = pd.Timestamp(df.loc[trough_i, "fill_ny"][:10])
        day_losses = sub.groupby("fx_day")["net_r"].sum()
        episodes.append({
            "ep_start": ep_start,
            "trough_i": trough_i,
            "rec_i": len(df) - 1,
            "Peak_Date": peak_date,
            "Trough_Date": df.loc[trough_i, "fill_ny"][:10],
            "Recovery_Date": "UNRECOVERED",
            "Max_IB_DD%": round(max_ib_dd, 2),
            "Max_CL_DD%": round(max_cl_dd, 2),
            "DD_R": round(float(t_sub["net_r"].sum()), 2),
            "Trades": int(trough_i - ep_start + 1),
            "Tot_Trades_Rec": int(len(df) - ep_start),
            "Cal_Days_Trough": int((t1 - t0).days),
            "Cal_Days_Rec": -1,
            "Max_Consec_SL": mx_sl,
            "Worst_Day_DD%": round(float(sub["day_dd_pct"].max()), 2),
            "Worst_Day_R": round(float(day_losses.min()), 2),
        })
        if max_ib_dd >= 4.0:
            for idx in range(ep_start, trough_i + 1):
                dd_indices.add(idx)

    episodes.sort(key=lambda x: x["Max_IB_DD%"], reverse=True)
    return episodes, dd_indices


def decompose_dim(df_tr: pd.DataFrame, df_oos: pd.DataFrame, col: str, order: Optional[List[str]] = None) -> pd.DataFrame:
    vals = order if order else sorted(set(df_tr[col].dropna().astype(str)) | set(df_oos[col].dropna().astype(str)))
    rows = []
    for v in vals:
        def _st(sub_df: pd.DataFrame) -> Tuple[int, float, float, float, float]:
            s = sub_df[sub_df[col].astype(str) == str(v)]
            n = len(s)
            if n == 0:
                return 0, 0.0, 0.0, 0.0, 0.0
            wr = (s["net_r"] > 0).mean() * 100.0
            gp = s.loc[s["net_r"] > 0, "net_r"].sum()
            gl = -s.loc[s["net_r"] < 0, "net_r"].sum()
            pf = (gp / gl) if gl > 0 else (99.0 if gp > 0 else 0.0)
            sum_r = float(s["net_r"].sum())
            dd_loss_r = float(s.loc[(s["in_dd"]) & (s["net_r"] < 0), "net_r"].sum())
            return n, round(wr, 1), round(pf, 2), round(sum_r, 2), round(dd_loss_r, 2)

        ntr, wtr, pftr, srtr, dlrtr = _st(df_tr)
        noo, woo, pfoo, sroo, dlroo = _st(df_oos)
        both_toxic = (pftr < 1.0 and pfoo < 1.0 and ntr >= 5 and noo >= 5)
        rows.append({
            col: str(v),
            "N_TR": ntr, "Win%_TR": wtr, "PF_TR": pftr, "SumR_TR": srtr, "DD_LossR_TR": dlrtr,
            "N_OOS": noo, "Win%_OOS": woo, "PF_OOS": pfoo, "SumR_OOS": sroo, "DD_LossR_OOS": dlroo,
            "Both_Toxic": "YES!" if both_toxic else "no",
        })
    return pd.DataFrame(rows)


def _eval_mitigation(
    d: dict,
    spec: AssetSpec,
    sigs: List[V2Signal],
    name: str,
    base_dd: float,
    base_net: float,
    **kwargs,
) -> dict:
    tr = run_autopsy_sim(d, sigs, spec, False, **kwargs)
    oos = run_autopsy_sim(d, sigs, spec, True, **kwargs)
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    n_t = tr["N"] + oos["N"]
    tot_w = round(tr["Win%"] * tr["N"] / 100.0) + round(oos["Win%"] * oos["N"] / 100.0)
    pf = gp / gl if gl > 0 else 0.0
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])
    max_ddd = max(tr["MaxDailyDD%"], oos["MaxDailyDD%"])
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    both_pos = tr["Net$"] > 0 and oos["Net$"] > 0
    return {
        "Variant": name,
        "N": n_t,
        "Win%": round((tot_w / n_t * 100.0) if n_t else 0.0, 2),
        "TR_Net$": round(tr["Net$"], 2),
        "OOS_Net$": round(oos["Net$"], 2),
        "ALL_Net$": round(all_net, 2),
        "PF": round(pf, 2),
        "MaxDD%": round(max_dd, 2),
        "MaxDailyDD%": round(max_ddd, 2),
        "PosYrs": f"{pos_yrs}/6",
        "BothPos": both_pos,
        "ΔDD%": round(max_dd - base_dd, 2),
        "ΔNet$": round(all_net - base_net, 2),
        "trades_all": tr["trades"] + oos["trades"],
    }


def _ftmo_simulate_days(day_list: List[List[Tuple[float, float]]], risk_mode: str = "FIXED_10") -> Tuple[str, int, int, float]:
    """Simulate a fresh $10,000 FTMO 2-Step Phase 1 (+$1,000 target / -$500 daily / -$1,000 total static)."""
    init_bal = 10000.0
    bal = init_bal
    peak = init_bal
    max_dd_pct = 0.0
    consec_l = 0
    h1_th = False
    h2_t = 0
    trades_cnt = 0

    for d_idx, day_trds in enumerate(day_list, start=1):
        day_start = bal
        for net_r, worst_r in day_trds:
            cur_dd = (peak - bal) / peak * 100.0 if peak > 0 else 0.0
            if risk_mode == "H1_STEP_DD4":
                if cur_dd >= 4.0:
                    h1_th = True
                elif cur_dd < 2.0:
                    h1_th = False
                rp = 0.005 if h1_th else 0.01
            elif risk_mode == "H2_STEP_DD3_5":
                if cur_dd >= 6.0:
                    h2_t = 2
                elif cur_dd >= 3.0 and h2_t < 1:
                    h2_t = 1
                elif cur_dd < 1.5:
                    h2_t = 0
                elif cur_dd < 4.0 and h2_t == 2:
                    h2_t = 1
                rp = 0.0025 if h2_t == 2 else (0.005 if h2_t == 1 else 0.01)
            elif risk_mode == "H3_STREAK_HALF":
                rp = 0.005 if consec_l >= 2 else 0.01
            else:
                rp = 0.01

            rusd = bal * rp
            trades_cnt += 1
            # Check worst intrabar excursion first (conservative FTMO rule)
            eq_w = bal + worst_r * rusd
            max_dd_pct = max(max_dd_pct, (peak - eq_w) / peak * 100.0)
            if eq_w <= init_bal - 1000.0:
                return "FAIL_TOTAL", d_idx, trades_cnt, max_dd_pct
            if (day_start - eq_w) >= 500.0:
                return "FAIL_DAILY", d_idx, trades_cnt, max_dd_pct

            bal += net_r * rusd
            peak = max(peak, bal)
            max_dd_pct = max(max_dd_pct, (peak - bal) / peak * 100.0)
            if bal <= init_bal - 1000.0:
                return "FAIL_TOTAL", d_idx, trades_cnt, max_dd_pct
            if (day_start - bal) >= 500.0:
                return "FAIL_DAILY", d_idx, trades_cnt, max_dd_pct
            if bal >= init_bal + 1000.0:
                return "PASS", d_idx, trades_cnt, max_dd_pct

            consec_l = consec_l + 1 if net_r < 0 else 0

    return "OPEN", len(day_list), trades_cnt, max_dd_pct


def run_ftmo_tests(name: str, trades_all: List[dict], all_fx_days: List[int], risk_mode: str = "FIXED_10", n_boot: int = 2000) -> dict:
    by_day: Dict[int, List[Tuple[float, float]]] = {}
    for t in trades_all:
        by_day.setdefault(int(t["fx_day"]), []).append((float(t["net_r"]), float(t["worst_intrabar_r"])))
    series = [by_day.get(fd, []) for fd in all_fx_days]

    # Rolling start across every trading day
    r_pass = r_ft = r_fd = r_open = 0
    pass_days, pass_trds = [], []
    for s_idx in range(len(series)):
        # Skip trailing starts with < 20 days remaining? Keep all that finish or track OPEN clearly
        st, d_used, t_used, _ = _ftmo_simulate_days(series[s_idx:], risk_mode)
        if st == "PASS":
            r_pass += 1
            pass_days.append(d_used)
            pass_trds.append(t_used)
        elif st == "FAIL_TOTAL":
            r_ft += 1
        elif st == "FAIL_DAILY":
            r_fd += 1
        else:
            r_open += 1
    tot_r = max(1, len(series))

    # Block Bootstrap (5-trading-day blocks, 2,000 sims, max 250 trading days)
    rng = np.random.default_rng(42)
    blk = 5
    n_blocks = max(1, len(series) // blk)
    blocks = [series[i * blk:(i + 1) * blk] for i in range(n_blocks)]

    b_pass = b_ft = b_fd = b_open = 0
    b_pdays = []
    b_dds = []
    max_sim_blocks = 50  # 50 * 5 = 250 trading days (~1 year)
    for _ in range(n_boot):
        idxs = rng.integers(0, n_blocks, size=max_sim_blocks)
        sim_seq: List[List[Tuple[float, float]]] = []
        for ix in idxs:
            sim_seq.extend(blocks[int(ix)])
        st, d_used, _, mdd = _ftmo_simulate_days(sim_seq, risk_mode)
        b_dds.append(mdd)
        if st == "PASS":
            b_pass += 1
            b_pdays.append(d_used)
        elif st == "FAIL_TOTAL":
            b_ft += 1
        elif st == "FAIL_DAILY":
            b_fd += 1
        else:
            b_open += 1

    return {
        "Variant": name,
        "Roll_Starts": len(series),
        "Roll_Pass%": round(r_pass / tot_r * 100.0, 2),
        "Roll_FailTot%": round(r_ft / tot_r * 100.0, 2),
        "Roll_FailDay%": round(r_fd / tot_r * 100.0, 2),
        "Roll_Open%": round(r_open / tot_r * 100.0, 2),
        "Roll_AvgPassDays": round(float(np.mean(pass_days)), 1) if pass_days else 0.0,
        "Roll_AvgPassTrd": round(float(np.mean(pass_trds)), 1) if pass_trds else 0.0,
        "Boot_Pass%": round(b_pass / n_boot * 100.0, 2),
        "Boot_FailTot%": round(b_ft / n_boot * 100.0, 2),
        "Boot_FailDay%": round(b_fd / n_boot * 100.0, 2),
        "Boot_p95_MaxDD%": round(float(np.percentile(b_dds, 95)), 2),
        "Boot_MedPassDays": round(float(np.median(b_pdays)), 1) if b_pdays else 0.0,
    }


def _fmt_ep_trades(df: pd.DataFrame, ep: dict) -> pd.DataFrame:
    sub = df.iloc[ep["ep_start"]:ep["trough_i"] + 1].copy()
    sub["SL%"] = sub["SL%"].round(3) if "SL%" in sub else sub["sl_pct"].round(3)
    out = pd.DataFrame({
        "Fill_NY": sub["fill_ny"],
        "Setup": sub["setup"],
        "Note": sub["note"],
        "Dir": sub["dir"],
        "SameDay#": sub["same_day_idx"],
        "SL%": sub["sl_pct"].round(3),
        "RVOL": sub["rvol"].round(2),
        "KER": sub["ker10"].round(2),
        "H1_Sp_ATR": sub["h1_sp_atr"].round(2),
        "ADR%": sub["adr_used"].round(1),
        "VolRatio": sub["vol_ratio"].round(2),
        "Exit": sub["exit_rsn"],
        "Net_R": sub["net_r"].round(2),
        "Cum_DD%": sub["intrabar_dd_pct"].round(2),
    })
    return out


def main() -> None:
    print("Loading XAUUSD data and verifying exact V13 V2 baseline parity...")
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    d = enrich_v2_features(load_instrument_ny("XAUUSD", slip_pts=spec.slippage_price))
    b_1h_mid = compute_fast_bias(d, "BIAS_1H_MID")

    s_c1 = detect_c1_v2(d, b_1h_mid, "G_RVOL", "C1_FVG_PRIO", "SL_BAR", 10)
    s_c2 = detect_c2_v2(d, b_1h_mid, "G_RVOL", "SL_ATR12", 10)
    s_m3a = detect_m3a_lonhl_bo(d, b_1h_mid, "G_RVOL_KER", "FVG_PRIO_BUF015", "SL_ATR12", 10)
    s_m3b = detect_m3b_nyam_pull(d, b_1h_mid, "G_RVOL_H1SP", "SL_SWING3", 8)
    v2_sigs = merge_v2(s_c1, s_c2, s_m3a, s_m3b)

    tr_b = run_autopsy_sim(d, v2_sigs, spec, False, max_per_day=3, risk_mode="FIXED_10")
    oos_b = run_autopsy_sim(d, v2_sigs, spec, True, max_per_day=3, risk_mode="FIXED_10")
    b_n = tr_b["N"] + oos_b["N"]
    b_net = tr_b["Net$"] + oos_b["Net$"]
    b_dd = max(tr_b["MaxDD%"], oos_b["MaxDD%"])
    b_ddd = max(tr_b["MaxDailyDD%"], oos_b["MaxDailyDD%"])
    b_pf = (tr_b["gp"] + oos_b["gp"]) / max(tr_b["gl"] + oos_b["gl"], 1e-9)
    print(f"[PARITY CHECK] N={b_n} (exp 750), TR_Net=${tr_b['Net$']:.2f} (exp $9,226.01), OOS_Net=${oos_b['Net$']:.2f} (exp $18,043.52), ALL_Net=${b_net:.2f}, PF={b_pf:.2f}, MaxDD={b_dd:.2f}% (exp 14.68%), MaxDailyDD={b_ddd:.2f}%")
    if b_n != 750 or abs(b_dd - 14.68) > 0.05 or abs(b_net - 27269.53) > 5.0:
        raise RuntimeError(f"Baseline parity mismatch: N={b_n}, Net={b_net:.2f}, MaxDD={b_dd:.2f}%")

    # ── Section 1: Drawdown Episodes ─────────────────────────────────────────────
    df_tr = pd.DataFrame(tr_b["trades"])
    df_oos = pd.DataFrame(oos_b["trades"])
    eps_tr, dd_idx_tr = extract_dd_episodes(df_tr)
    eps_oos, dd_idx_oos = extract_dd_episodes(df_oos)
    df_tr["in_dd"] = [i in dd_idx_tr for i in range(len(df_tr))]
    df_oos["in_dd"] = [i in dd_idx_oos for i in range(len(df_oos))]

    ep_cols = ["Peak_Date", "Trough_Date", "Recovery_Date", "Max_IB_DD%", "Max_CL_DD%", "DD_R", "Trades", "Tot_Trades_Rec", "Cal_Days_Trough", "Cal_Days_Rec", "Max_Consec_SL", "Worst_Day_DD%", "Worst_Day_R"]

    # ── Section 2: 6-Dimension Root Cause Decomposition ──────────────────────────
    for dfx in (df_tr, df_oos):
        dfx["sl_bucket"] = dfx["sl_pct"].map(_sl_bucket)
        dfx["adr_bucket"] = dfx["adr_used"].map(_adr_bucket)
        dfx["vr_bucket"] = dfx["vol_ratio"].map(_vr_bucket)
        dfx["ker_bucket"] = dfx["ker10"].map(_ker_bucket)
        dfx["h1sp_bucket"] = dfx["h1_sp_atr"].map(_h1sp_bucket)
        dfx["asia_bucket"] = dfx["asia_rng_pct"].map(_rng_bucket)
        dfx["lon_bucket"] = dfx["lon8_rng_pct"].map(_rng_bucket)
        dfx["same_day_lbl"] = dfx["same_day_idx"].map(lambda x: f"Trade_{x}")

    dec_sub = decompose_dim(df_tr, df_oos, "sub_type", ["C1_FVG", "C1_BUF015", "C2", "M3A_FVG", "M3A_BUF015", "M3B_SWP", "M3B_BOS"])
    dec_sd = decompose_dim(df_tr, df_oos, "same_day_lbl", ["Trade_1", "Trade_2", "Trade_3"])
    dec_time = decompose_dim(df_tr, df_oos, "time_bucket", ["London_C2 (02:00-06:00)", "08:15-08:45 (US News)", "08:45-09:30 (Pre-Cash)", "09:30-10:30 (Cash Open)", "10:30-11:30 (Late AM)"])
    dec_dow = decompose_dim(df_tr, df_oos, "dow", ["Mon", "Tue", "Wed", "Thu", "Fri"])
    dec_sl = decompose_dim(df_tr, df_oos, "sl_bucket", ["<0.20%", "0.20-0.28%", "0.28-0.38%", ">0.38%"])
    dec_adr = decompose_dim(df_tr, df_oos, "adr_bucket", ["<50%", "50-80%", ">80%", "NA"])
    dec_vr = decompose_dim(df_tr, df_oos, "vr_bucket", ["<0.80", "0.80-1.25", ">1.25", "NA"])
    dec_ker = decompose_dim(df_tr, df_oos, "ker_bucket", ["<0.20", "0.20-0.35", ">0.35", "NA"])
    dec_h1sp = decompose_dim(df_tr, df_oos, "h1sp_bucket", ["<0.15x", "0.15-0.40x", ">=0.40x", "NA"])
    dec_asia = decompose_dim(df_tr, df_oos, "asia_bucket", ["<0.35%", "0.35-0.70%", ">0.70%", "NA"])
    dec_lon = decompose_dim(df_tr, df_oos, "lon_bucket", ["<0.35%", "0.35-0.70%", ">0.70%", "NA"])
    dec_dir = decompose_dim(df_tr, df_oos, "dir", ["LONG", "SHORT"])
    dec_d1 = decompose_dim(df_tr, df_oos, "d1_aligned", ["D1_ALIGNED", "D1_COUNTER"])

    # Count >=2-stop days
    tr_2sl_days = int((df_tr.groupby("fx_day")["net_r"].apply(lambda s: (s < 0).sum()) >= 2).sum())
    oos_2sl_days = int((df_oos.groupby("fx_day")["net_r"].apply(lambda s: (s < 0).sum()) >= 2).sum())

    # Identify any sub-type toxic in BOTH TR and OOS
    toxic_subs = dec_sub.loc[dec_sub["Both_Toxic"] == "YES!", "sub_type"].tolist()
    worst_sub_fallback = str(dec_sub.sort_values(by=["PF_TR", "PF_OOS"]).iloc[0]["sub_type"])
    drop_sub = toxic_subs[0] if toxic_subs else worst_sub_fallback

    # ── Section 3: Controlled 1.0%-Risk Mitigation Tests ─────────────────────────
    mit_cfgs = [
        ("BASE_1.0%", dict(max_per_day=3, risk_mode="FIXED_10")),
        ("T1_MAX1_DAY", dict(max_per_day=1, risk_mode="FIXED_10")),
        ("T2_STOP1_DAY", dict(max_per_day=3, max_daily_losses=1, risk_mode="FIXED_10")),
        ("T3_COOLDOWN_3L_1D", dict(max_per_day=3, cooldown_streak_len=3, cooldown_days=1, risk_mode="FIXED_10")),
        ("T3_COOLDOWN_3L_2D", dict(max_per_day=3, cooldown_streak_len=3, cooldown_days=2, risk_mode="FIXED_10")),
        ("T4_NO_0830_WIN", dict(max_per_day=3, sig_filter=lambda dd, s: not (495 <= int(dd["ny_hm"][s.bar]) < 525))),
        ("T4_NO_0830_BAR", dict(max_per_day=3, sig_filter=lambda dd, s: int(dd["ny_hm"][s.bar]) != 510)),
        ("T5_ADR_CAP80", dict(max_per_day=3, sig_filter=lambda dd, s: math.isnan(dd["adr_used_pct"][s.bar]) or float(dd["adr_used_pct"][s.bar]) <= 80.0)),
        ("T6_NO_SL_LT20", dict(max_per_day=3, sig_filter=lambda dd, s: abs(s.entry_req - s.sl_px) / max(s.entry_req, 1e-9) >= 0.0020)),
        ("T6_NO_SL_GT40", dict(max_per_day=3, sig_filter=lambda dd, s: abs(s.entry_req - s.sl_px) / max(s.entry_req, 1e-9) <= 0.0040)),
        ("T6_SL_20_40", dict(max_per_day=3, sig_filter=lambda dd, s: 0.0020 <= abs(s.entry_req - s.sl_px) / max(s.entry_req, 1e-9) <= 0.0040)),
        (f"T7_DROP_{drop_sub}", dict(max_per_day=3, sig_filter=lambda dd, s, ds=drop_sub: _sub_type(s) != ds)),
        ("H1_STEP_DD4", dict(max_per_day=3, risk_mode="H1_STEP_DD4")),
        ("H2_STEP_DD3_5", dict(max_per_day=3, risk_mode="H2_STEP_DD3_5")),
        ("H3_STREAK_HALF", dict(max_per_day=3, risk_mode="H3_STREAK_HALF")),
        ("COMBO_T2+H1", dict(max_per_day=3, max_daily_losses=1, risk_mode="H1_STEP_DD4")),
        ("COMBO_T2+H3", dict(max_per_day=3, max_daily_losses=1, risk_mode="H3_STREAK_HALF")),
    ]

    mit_rows = []
    mit_map = {}
    for nm, kw in mit_cfgs:
        r = _eval_mitigation(d, spec, v2_sigs, nm, b_dd, b_net, **kw)
        mit_rows.append(r)
        mit_map[nm] = (r, kw.get("risk_mode", "FIXED_10"))

    mit_df = pd.DataFrame([{k: v for k, v in r.items() if k != "trades_all"} for r in mit_rows])

    # ── Section 4: FTMO 2-Step Phase 1 Realism Test ──────────────────────────────
    # Choose BASE_1.0% + top 3 distinct mitigation candidates (best hybrid, best behavioral brake, best filter/combo with 6/6 yrs)
    cand_pool = [r for r in mit_rows if r["Variant"] != "BASE_1.0%" and r["BothPos"] and r["PosYrs"] == "6/6"]
    best_h = min([r for r in cand_pool if r["Variant"].startswith("H")], key=lambda x: (x["MaxDD%"], -x["ALL_Net$"]))
    best_t = min([r for r in cand_pool if r["Variant"].startswith(("T1", "T2", "T3"))], key=lambda x: (x["MaxDD%"], -x["ALL_Net$"]))
    best_c_or_f = min([r for r in cand_pool if r["Variant"] not in (best_h["Variant"], best_t["Variant"])], key=lambda x: (x["MaxDD%"], -x["ALL_Net$"]))
    ftmo_names = ["BASE_1.0%", best_h["Variant"], best_t["Variant"], best_c_or_f["Variant"]]

    # Unique weekday trading days across dataset for realistic rolling & block bootstrap
    all_fx_days = sorted(int(x) for x in np.unique(d["fx_day"][d["ny_wd"] < 5]))
    ftmo_rows = []
    for nm in ftmo_names:
        r_obj, rm = mit_map[nm]
        # Note: H1/H2/H3 risk sizing is dynamically applied inside _ftmo_simulate_days on fixed $10K FTMO equity,
        # so pass trades scaled with nominal 1.0% R (from net_r & worst_intrabar_r directly!).
        ftmo_rows.append(run_ftmo_tests(nm, r_obj["trades_all"], all_fx_days, risk_mode=rm, n_boot=2000))
    ftmo_df = pd.DataFrame(ftmo_rows)

    # ── Write Markdown Report ────────────────────────────────────────────────────
    lines = [
        "<!-- Tarih / Saat: 2026-12-18 23:45 (+03:00) -->",
        "# `V13` `XAU Core Pro V2` — `%1.0` Risk Drawdown Autopsy & FTMO 2-Step Raporu",
        "",
        "> [!IMPORTANT]",
        f"> **Taban Parite Doğrulaması (`V2_C1FP+C2+M3A_K+M3B | Max3_Free | X_LOCK15_3R` · `%1.0` Risk):** `N={b_n}`, `TR_Net=${tr_b['Net$']:,.2f}`, `OOS_Net=${oos_b['Net$']:,.2f}`, **`ALL_Net=${b_net:,.2f}`**, `PF={b_pf:.2f}`, **`MaxDD={b_dd:.2f}%`**, **`MaxDailyDD={b_ddd:.2f}%`** (`6/6` yıl).",
        "> **Sıfır Overfitting Standardı:** Tüm teşhisler **`TRAIN (<=2023-12-31)`** ve **`BLIND OOS (>=2024-01-01)`** ayrı ayrı raporlanmıştır. Yalnızca her iki dönemde de bozulan kök nedenler gerçek yapısal sorun sayılır.",
        "",
        "## 1. En Kötü Drawdown Çukurları (`%1.0` Risk)",
        "",
        "### 1A. `TRAIN (<=2023-12-31)` En Kötü `5` DD Dönemi",
        "",
        df_to_md(pd.DataFrame(eps_tr[:5])[ep_cols]),
        "",
        "### 1B. `BLIND OOS (>=2024-01-01)` En Kötü `5` DD Dönemi",
        "",
        df_to_md(pd.DataFrame(eps_oos[:5])[ep_cols]),
        "",
    ]

    for idx_e in range(min(2, len(eps_tr))):
        ep = eps_tr[idx_e]
        lines += [f"### 1C.{idx_e+1} `TRAIN` En Kötü #{idx_e+1} DD Çukuru İşlem Dökümü (`{ep['Peak_Date']}` → `{ep['Trough_Date']}`, `-{ep['Max_IB_DD%']}%`)", "", df_to_md(_fmt_ep_trades(df_tr, ep)), ""]
    for idx_e in range(min(2, len(eps_oos))):
        ep = eps_oos[idx_e]
        lines += [f"### 1D.{idx_e+1} `OOS` En Kötü #{idx_e+1} DD Çukuru İşlem Dökümü (`{ep['Peak_Date']}` → `{ep['Trough_Date']}`, `-{ep['Max_IB_DD%']}%`)", "", df_to_md(_fmt_ep_trades(df_oos, ep)), ""]

    lines += [
        "## 2. Kök Neden Ayrıştırması (`DD Çukurları >= %4.0 İçi` vs `Tüm İşlemler`)",
        "",
        f"> **Aynı Gün Çift Stop Özeti:** `TRAIN` içinde `>=2` stop yenilen gün sayısı: **`{tr_2sl_days}`** | `OOS` içinde **`{oos_2sl_days}`**.",
        f"> **Her İki Dönemde `PF < 1.0` Çıkan Alt-Girişler (`Both_Toxic`):** `{toxic_subs if toxic_subs else 'YOK'}` (`T7` kontrolü için düşürülen en zayıf: `{drop_sub}`).",
        "",
        "### 2A. Modül & Alt-Giriş Katkısı", "", df_to_md(dec_sub), "",
        "### 2B. Aynı Gün İçi Kümeleme (`Same-Day Clustering`)", "", df_to_md(dec_sd), "",
        "### 2C. NY Saati & Haftanın Günü", "", df_to_md(dec_time), "", df_to_md(dec_dow), "",
        "### 2D. Stop Genişliği (`SL%`)", "", df_to_md(dec_sl), "",
        "### 2E. Rejim Metrikleri (`ADR14%`, `vol_ratio`, `KER10`, `H1 EMA Spread`, `Asia/London` Aralığı)", "",
        df_to_md(dec_adr), "", df_to_md(dec_vr), "", df_to_md(dec_ker), "", df_to_md(dec_h1sp), "", df_to_md(dec_asia), "", df_to_md(dec_lon), "",
        "### 2F. Yön (`LONG` vs `SHORT`) & `D1` Trend Hizası", "", df_to_md(dec_dir), "", df_to_md(dec_d1), "",
        "## 3. `%1.0` Riski Koruyan Kontrollü DD İyileştirme Testleri", "",
        df_to_md(mit_df), "",
        "## 4. FTMO 2-Step Phase 1 Gerçekçilik Testi (`$10,000` · `+%10` Hedef / `-%5` Günlük / `-%10` Toplam)", "",
        df_to_md(ftmo_df), "",
        "## 5. Özet Karar: `%1.0` Riskte Kalmak İçin En Temiz, Sıfır Overfitting Çözüm", "",
        f"- **Referans (`BASE_1.0%`):** `MaxDD={b_dd:.2f}%`, `MaxDailyDD={b_ddd:.2f}%`, `ALL_Net=${b_net:,.2f}`, `FTMO Roll_Pass={ftmo_rows[0]['Roll_Pass%']}% / Boot_Pass={ftmo_rows[0]['Boot_Pass%']}%`.",
        f"- **En İyi Hibrit Kriz Freni (`{best_h['Variant']}`):** `MaxDD={best_h['MaxDD%']:.2f}% (Δ{best_h['ΔDD%']:+.2f}pp)`, `ALL_Net=${best_h['ALL_Net$']:,.2f}`, `PF={best_h['PF']}`.",
        f"- **En İyi Davranışsal Fren (`{best_t['Variant']}`):** `MaxDD={best_t['MaxDD%']:.2f}% (Δ{best_t['ΔDD%']:+.2f}pp)`, `ALL_Net=${best_t['ALL_Net$']:,.2f}`, `PF={best_t['PF']}`.",
        f"- **En İyi Birleşim / Filtre (`{best_c_or_f['Variant']}`):** `MaxDD={best_c_or_f['MaxDD%']:.2f}% (Δ{best_c_or_f['ΔDD%']:+.2f}pp)`, `ALL_Net=${best_c_or_f['ALL_Net$']:,.2f}`, `PF={best_c_or_f['PF']}`.",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {REPORT_PATH}")
    print("\n--- SECTION 3: DD MITIGATION SUMMARY ---")
    print(mit_df.to_string(index=False))
    print("\n--- SECTION 4: FTMO 2-STEP REALISM ---")
    print(ftmo_df.to_string(index=False))
    print(f"\n>=2-SL days: TR={tr_2sl_days}, OOS={oos_2sl_days} | Both_Toxic sub-types: {toxic_subs}")


if __name__ == "__main__":
    main()
