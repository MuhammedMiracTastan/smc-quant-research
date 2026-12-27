# Tarih / Saat: 2026-12-04 16:49 (+03:00)
"""
XAUUSD Origin Demand / Supply Multi-Tap & Re-Sweep Quantitative Backtest (V7.4 — Zero SMT):
Evaluates catching high-momentum reversals out of unmitigated Origin Demand/Supply zones
when price returns for a 2nd tap (sweeping Tap 1 liquidity while holding the Origin zone),
plus directly compares NOBE vs BE 1.5R vs BE 2.0R.

Zone Sources:
  1. 1H_ORIGIN_OB  : Closed 1H bar breaking 8-bar 1H swing w/ body >= 0.70*ATR14 -> prior opposite candle
  2. LTF_ORIGIN_OB : Closed LTF bar breaking 12-bar swing w/ body >= 1.00*ATR14 -> prior opposite candle

Triggers:
  1. RESWEEP_RECLAIM : Tap 1 -> Bounce (>= 0.5 ATR, >= 2 bars) -> Tap 2 sweeps Tap 1 extreme & reclaims on bar close
  2. RESWEEP_MSS     : Tap 1 -> Bounce -> Tap 2 sweeps Tap 1 extreme -> within <= 8 bars LTF 5-bar MSS close
  3. TAP1_MSS        : Benchmark first-tap LTF 5-bar body-close MSS inside Origin Zone
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    INITIAL_BALANCE,
    TRAIN_END,
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import V36Signal  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation, load_nq_xau_ltf_htf  # noqa: E402
from v71_xau_htf_poi_choch_research import H1Zone, in_session  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v74_xau_origin_demand_resweep_report.md"


@dataclass
class OriginZoneState:
    direction: int
    top: float
    bot: float
    tap1_done: bool = False
    tap1_bar: int = -999
    tap1_ext: float = np.nan
    bounced: bool = False
    resweep_bar: int = -999
    tap2_ext: float = np.nan
    fired_reclaim: bool = False
    fired_rmss: bool = False
    fired_tap1: bool = False


@dataclass
class OriginCand:
    sig: V36Signal
    src: str      # 1H_ORIGIN | LTF_ORIGIN
    trig: str     # RESWEEP_RECLAIM | RESWEEP_MSS | TAP1_MSS
    hm: int
    rel_4h: str
    rel_1h: str


def build_h1_origin_zones(data_dir: Path, ob_bos_len: int = 8, disp_atr: float = 0.70) -> List[H1Zone]:
    p_h1 = data_dir / "XAUUSD_H1.csv"
    h1 = pd.read_csv(p_h1)
    h1["time"] = pd.to_datetime(h1["time"], format="%Y.%m.%d %H:%M")
    h1.sort_values("time", inplace=True)
    h1.drop_duplicates("time", inplace=True)
    h1.reset_index(drop=True, inplace=True)

    o = h1["open"].values.astype(np.float64)
    h = h1["high"].values.astype(np.float64)
    l = h1["low"].values.astype(np.float64)
    c = h1["close"].values.astype(np.float64)
    atr = compute_wilder_atr(h1["high"], h1["low"], h1["close"], 14).values
    close_ns = (h1["time"] + pd.Timedelta(hours=1)).astype("int64").values

    zones: List[H1Zone] = []
    for k in range(max(ob_bos_len + 3, 16), len(h1)):
        a = atr[k]
        if np.isnan(a) or a <= 0:
            continue
        tns = int(close_ns[k])
        prev_hi = float(np.max(h[k - ob_bos_len : k]))
        prev_lo = float(np.min(l[k - ob_bos_len : k]))
        if c[k] > prev_hi and (c[k] - o[k]) >= disp_atr * a:
            for j in range(k - 1, max(-1, k - 4), -1):
                if c[j] < o[j]:
                    zones.append(H1Zone(tns, 1, "OB", float(h[j]), float(l[j])))
                    break
        if c[k] < prev_lo and (o[k] - c[k]) >= disp_atr * a:
            for j in range(k - 1, max(-1, k - 4), -1):
                if c[j] > o[j]:
                    zones.append(H1Zone(tns, -1, "OB", float(h[j]), float(l[j])))
                    break
    zones.sort(key=lambda z: z.avail_ns)
    return zones


def detect_origin_cands(df: pd.DataFrame, h1_zones: List[H1Zone], max_sl_pct: float = 0.015) -> List[OriginCand]:
    n = len(df)
    t_ns = df["time"].astype("int64").values
    times = df["time"].values
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h1_c = df["h1_close"].values.astype(np.float64)
    h1_e20 = df["h1_e20"].values.astype(np.float64)
    h1_e50 = df["h1_e50"].values.astype(np.float64)

    mss_hi_5 = pd.Series(h).shift(1).rolling(5).max().values
    mss_lo_5 = pd.Series(l).shift(1).rolling(5).min().values
    ltf_hi_12 = pd.Series(h).shift(1).rolling(12).max().values
    ltf_lo_12 = pd.Series(l).shift(1).rolling(12).min().values

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)

    h1_active: List[OriginZoneState] = []
    ltf_active: List[OriginZoneState] = []
    z_idx = 0
    nz = len(h1_zones)
    cands: List[OriginCand] = []

    def _step_zones(
        zlist: List[OriginZoneState],
        src_name: str,
        i: int,
        a: float,
        hm: int,
        r4_b: int,
        r1_b: int,
    ) -> List[OriginZoneState]:
        kept: List[OriginZoneState] = []
        hi_i, lo_i, ci, oi = h[i], l[i], c[i], o[i]
        for z in zlist:
            # Complete break invalidates zone
            if (z.direction == 1 and ci < z.bot) or (z.direction == -1 and ci > z.top):
                continue
            kept.append(z)

            if z.direction == 1:
                touched = lo_i <= z.top and hi_i >= z.bot
                if touched:
                    if not z.tap1_done:
                        z.tap1_done = True
                        z.tap1_bar = i
                        z.tap1_ext = lo_i
                    elif z.bounced and lo_i < z.tap1_ext:
                        z.resweep_bar = i
                        z.tap2_ext = min(lo_i, z.bot)
                        z.tap1_ext = lo_i
                        if not z.fired_reclaim and ci > oi and (ci - oi) >= 0.25 * a:
                            sl_px = z.tap2_ext - 0.30 * a
                            rd = ci - sl_px
                            if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                                z.fired_reclaim = True
                                cands.append(OriginCand(
                                    V36Signal(i, pd.Timestamp(times[i]), 1, ci, ci, sl_px),
                                    src_name, "RESWEEP_RECLAIM", hm, _relation(1, r4_b), _relation(1, r1_b),
                                ))
                if z.tap1_done and not z.bounced and (i - z.tap1_bar) >= 2 and hi_i >= z.tap1_ext + 0.50 * a:
                    z.bounced = True

                # TAP1_MSS benchmark
                if z.tap1_done and not z.fired_tap1 and 1 <= (i - z.tap1_bar) <= 12:
                    if ci > oi and ci > mss_hi_5[i]:
                        sl_px = min(z.tap1_ext, z.bot) - 0.30 * a
                        rd = ci - sl_px
                        if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                            z.fired_tap1 = True
                            cands.append(OriginCand(
                                V36Signal(i, pd.Timestamp(times[i]), 1, ci, ci, sl_px),
                                src_name, "TAP1_MSS", hm, _relation(1, r4_b), _relation(1, r1_b),
                            ))

                # RESWEEP_MSS
                if z.resweep_bar >= 0 and not z.fired_rmss and 0 <= (i - z.resweep_bar) <= 8:
                    if ci > oi and ci > mss_hi_5[i]:
                        sl_px = min(z.tap2_ext, z.bot) - 0.30 * a
                        rd = ci - sl_px
                        if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                            z.fired_rmss = True
                            cands.append(OriginCand(
                                V36Signal(i, pd.Timestamp(times[i]), 1, ci, ci, sl_px),
                                src_name, "RESWEEP_MSS", hm, _relation(1, r4_b), _relation(1, r1_b),
                            ))

            else:
                touched = lo_i <= z.top and hi_i >= z.bot
                if touched:
                    if not z.tap1_done:
                        z.tap1_done = True
                        z.tap1_bar = i
                        z.tap1_ext = hi_i
                    elif z.bounced and hi_i > z.tap1_ext:
                        z.resweep_bar = i
                        z.tap2_ext = max(hi_i, z.top)
                        z.tap1_ext = hi_i
                        if not z.fired_reclaim and ci < oi and (oi - ci) >= 0.25 * a:
                            sl_px = z.tap2_ext + 0.30 * a
                            rd = sl_px - ci
                            if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                                z.fired_reclaim = True
                                cands.append(OriginCand(
                                    V36Signal(i, pd.Timestamp(times[i]), -1, ci, ci, sl_px),
                                    src_name, "RESWEEP_RECLAIM", hm, _relation(-1, r4_b), _relation(-1, r1_b),
                                ))
                if z.tap1_done and not z.bounced and (i - z.tap1_bar) >= 2 and lo_i <= z.tap1_ext - 0.50 * a:
                    z.bounced = True

                if z.tap1_done and not z.fired_tap1 and 1 <= (i - z.tap1_bar) <= 12:
                    if ci < oi and ci < mss_lo_5[i]:
                        sl_px = max(z.tap1_ext, z.top) + 0.30 * a
                        rd = sl_px - ci
                        if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                            z.fired_tap1 = True
                            cands.append(OriginCand(
                                V36Signal(i, pd.Timestamp(times[i]), -1, ci, ci, sl_px),
                                src_name, "TAP1_MSS", hm, _relation(-1, r4_b), _relation(-1, r1_b),
                            ))

                if z.resweep_bar >= 0 and not z.fired_rmss and 0 <= (i - z.resweep_bar) <= 8:
                    if ci < oi and ci < mss_lo_5[i]:
                        sl_px = max(z.tap2_ext, z.top) + 0.30 * a
                        rd = sl_px - ci
                        if rd >= 0.40 * a and ci > 0 and (rd / ci) <= max_sl_pct:
                            z.fired_rmss = True
                            cands.append(OriginCand(
                                V36Signal(i, pd.Timestamp(times[i]), -1, ci, ci, sl_px),
                                src_name, "RESWEEP_MSS", hm, _relation(-1, r4_b), _relation(-1, r1_b),
                            ))
        return kept

    for i in range(20, n - 2):
        ti = int(t_ns[i])
        while z_idx < nz and h1_zones[z_idx].avail_ns <= ti:
            hz = h1_zones[z_idx]
            h1_active.append(OriginZoneState(hz.direction, hz.top, hz.bot))
            if sum(1 for x in h1_active if x.direction == hz.direction) > 8:
                for idx_rm, x in enumerate(h1_active):
                    if x.direction == hz.direction:
                        h1_active.pop(idx_rm)
                        break
            z_idx += 1

        if wd[i] >= 5:
            continue
        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue

        # Strong LTF Origin OB detection
        if c[i] > ltf_hi_12[i] and (c[i] - o[i]) >= 1.00 * a:
            for kb in (1, 2, 3):
                if c[i - kb] < o[i - kb]:
                    ltf_active.append(OriginZoneState(1, float(h[i - kb]), float(l[i - kb])))
                    if sum(1 for x in ltf_active if x.direction == 1) > 8:
                        for idx_rm, x in enumerate(ltf_active):
                            if x.direction == 1:
                                ltf_active.pop(idx_rm)
                                break
                    break
        if c[i] < ltf_lo_12[i] and (o[i] - c[i]) >= 1.00 * a:
            for kb in (1, 2, 3):
                if c[i - kb] > o[i - kb]:
                    ltf_active.append(OriginZoneState(-1, float(h[i - kb]), float(l[i - kb])))
                    if sum(1 for x in ltf_active if x.direction == -1) > 8:
                        for idx_rm, x in enumerate(ltf_active):
                            if x.direction == -1:
                                ltf_active.pop(idx_rm)
                                break
                    break

        r4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        r1_b = _bias_val(h1_c[i], h1_e20[i], h1_e50[i])
        hm = int(hm_arr[i])

        h1_active = _step_zones(h1_active, "1H_ORIGIN", i, a, hm, r4_b, r1_b)
        ltf_active = _step_zones(ltf_active, "LTF_ORIGIN", i, a, hm, r4_b, r1_b)

    return cands


def sim_origin_xau(
    arrs: dict,
    signals: List[V36Signal],
    tp_rr: float,
    be_trig_r: float | None,
    spec: AssetSpec,
    risk_pct: float,
    start_bar: int,
    end_bar: int,
) -> dict:
    o, h, l, c, spr, dates, n = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    bal, peak_eq = INITIAL_BALANCE, INITIAL_BALANCE
    max_tot_dd, worst_day_dd = 0.0, 0.0
    cur_day, day_start_eq, day_worst_dd = None, INITIAL_BALANCE, 0.0
    busy_until = -1
    slip_px = spec.slippage_price

    raw_list, net_list = [], []
    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue
        fill_bar = sig.bar + 1
        d, sl_px = sig.direction, sig.sl_px
        spr_f = spr[fill_bar] * spec.point
        raw_entry = o[fill_bar]
        actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        b_day = dates[fill_bar]
        if cur_day != b_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = b_day
            day_start_eq = bal
            day_worst_dd = 0.0

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        tp_px = actual_entry + d * tp_rr * rd
        cur_sl = sl_px
        mfe_r = 0.0
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        max_b = min(n - 1, fill_bar + 192)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (c[k - 1] - actual_entry) * lots * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, cur_sl - slip_px) if d == 1 else min(ask_hi + slip_px, cur_sl + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= cur_sl) or (d == -1 and ask_hi >= cur_sl):
                exit_bar = k
                ex_px = (min(o[k], cur_sl) - slip_px) if d == 1 else (max(o[k] + spr_k, cur_sl) + slip_px)
                raw_pnl = d * (cur_sl - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_tp = raw_entry + d * tp_rr * abs(raw_entry - sl_px)
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            fav = ((bid_hi - actual_entry) if d == 1 else (actual_entry - ask_lo)) / rd
            if fav > mfe_r:
                mfe_r = fav
            if be_trig_r is not None and mfe_r >= be_trig_r:
                if (d == 1 and actual_entry > cur_sl) or (d == -1 and actual_entry < cur_sl):
                    cur_sl = actual_entry

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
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
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "MaxDD%": 0.0, "WDay%": 0.0}
    arr_n = np.array(net_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    return {
        "N": len(net_list), "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)), "Net$": float(arr_n.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd), "WDay%": float(worst_day_dd),
    }


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    h1_zones = build_h1_origin_zones(DEFAULT_DATA_DIR, ob_bos_len=8, disp_atr=0.70)
    print(f"[INIT] 1H Origin zones={len(h1_zones)}")

    htf_preds = {
        "H4_AND_H1_STRICT": lambda r4, r1: r4 == "ALIGNED" and r1 == "ALIGNED",
        "H4_STRICT": lambda r4, r1: r4 == "ALIGNED",
        "H4_NOCOUNT": lambda r4, r1: r4 in ("ALIGNED", "FLAT"),
        "NO_HTF": lambda r4, r1: True,
    }
    exits = [
        ("RR30_NOBE", 3.0, None),
        ("RR30_BE20", 3.0, 2.0),
        ("RR30_BE15", 3.0, 1.5),
        ("RR25_NOBE", 2.5, None),
    ]

    rows: List[dict] = []
    for ltf in ("M15", "M5"):
        df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, ltf)
        assert df is not None
        arrs = prep_sim_arrays(df)
        tr_end = int(np.where((df["time"] <= TRAIN_END).values)[0][-1])
        cands = detect_origin_cands(df, h1_zones)
        print(f"[LOAD] XAUUSD {ltf}: {len(df):,} bars | cands={len(cands):,}")

        for src in ("1H_ORIGIN", "LTF_ORIGIN"):
            for trig in ("RESWEEP_RECLAIM", "RESWEEP_MSS", "TAP1_MSS"):
                for sess in ("LON+NY", "UTC_07_17"):
                    for hm, pred in htf_preds.items():
                        sigs = []
                        seen = set()
                        for x in cands:
                            if x.src != src or x.trig != trig or not in_session(x.hm, sess) or not pred(x.rel_4h, x.rel_1h):
                                continue
                            k = (x.sig.bar, x.sig.direction)
                            if k not in seen:
                                seen.add(k)
                                sigs.append(x.sig)
                        if len(sigs) < 25:
                            continue
                        for xm, rr, be_r in exits:
                            for rp in (0.005, 0.010):
                                tr_m = sim_origin_xau(arrs, sigs, rr, be_r, xau_spec, rp, 0, tr_end)
                                oo_m = sim_origin_xau(arrs, sigs, rr, be_r, xau_spec, rp, tr_end + 1, len(df) - 1)
                                rows.append({
                                    "TF": ltf, "Src": src, "Trig": trig, "Sess": sess, "HTF": hm,
                                    "Exit": xm, "Risk%": rp * 100.0,
                                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                                    "TR_PF": tr_m["PF"], "TR_MaxDD%": tr_m["MaxDD%"],
                                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                                    "OOS_PF": oo_m["PF"], "OOS_MaxDD%": oo_m["MaxDD%"],
                                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0 and tr_m["N"] >= 10 and oo_m["N"] >= 10),
                                })

    res_df = pd.DataFrame(rows)
    trig_sum = res_df[res_df["Risk%"] == 1.0].groupby(["TF", "Src", "Trig"]).agg(
        Configs=("ALL_Net$", "count"),
        Avg_TR_N=("TR_N", "mean"), Avg_TR_Net=("TR_Net$", "mean"),
        Avg_OOS_N=("OOS_N", "mean"), Avg_OOS_Net=("OOS_Net$", "mean"),
        Avg_ALL_Net=("ALL_Net$", "mean"), DualPos=("BothPos", "sum"),
    ).reset_index().sort_values("Avg_ALL_Net", ascending=False)

    be_comp = res_df[res_df["Risk%"] == 1.0].groupby(["Exit"]).agg(
        Configs=("ALL_Net$", "count"),
        Avg_ALL_Net=("ALL_Net$", "mean"), DualPos=("BothPos", "sum"),
    ).reset_index().sort_values("Avg_ALL_Net", ascending=False)

    top20 = res_df[res_df["BothPos"]].sort_values("ALL_Net$", ascending=False).head(20)
    resweep_top = res_df[res_df["BothPos"] & (res_df["Trig"].str.startswith("RESWEEP"))].sort_values("ALL_Net$", ascending=False).head(15)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` Origin Demand / Supply Çoklu Temas & Re-Sweep Raporu (`V7.4` · Zero SMT)",
        "",
        "## 1. Kaynak x Tetikleyici Kıyaslaması (`%1.00` Risk Ortalaması)",
        df_to_md(trig_sum),
        "",
        "## 2. `NOBE` vs `BE 2.0R` vs `BE 1.5R` Etkisi (`%1.00` Risk)",
        df_to_md(be_comp),
        "",
        "## 3. En Yüksek Kârlı İki-Dönem Pozitif İlk 20 (`TRAIN > $0` & `OOS > $0`)",
        df_to_md(top20) if not top20.empty else "_Yok._",
        "",
        "## 4. Saf Re-Sweep (`2. Temas`) Kazananları (`TRAIN > $0` & `OOS > $0`)",
        df_to_md(resweep_top) if not resweep_top.empty else "_Yok._",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report written to {REPORT_PATH}")
    print("\n=== TRIGGER SUMMARY (1.0% Risk) ===")
    print(trig_sum.to_string(index=False))
    print("\n=== BE COMPARISON (1.0% Risk) ===")
    print(be_comp.to_string(index=False))
    if not resweep_top.empty:
        print("\n=== TOP RESWEEP WINNERS ===")
        print(resweep_top[["TF", "Src", "Trig", "Sess", "HTF", "Exit", "Risk%", "TR_N", "TR_Net$", "TR_PF", "OOS_N", "OOS_Net$", "OOS_PF", "ALL_Net$"]].head(10).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
