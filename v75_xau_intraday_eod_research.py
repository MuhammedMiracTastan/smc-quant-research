# Tarih / Saat: 2026-12-04 17:02 (+03:00)
"""
XAUUSD Intraday Prop-Compliance Holding-Time & EOD Exit Backtest (V7.5 — Zero SMT):
Measures exact holding duration (Avg Hold Hr, Max Hold Hr, Overnight%) and compares:
  - UNLIMITED  : up to 192 bars (baseline overnight allowed)
  - EOD_ONLY   : forced same-day close at 22:30 server time (0% overnight / Prop compliant)
  - MAX_6H_EOD : forced close at 6.0 hours OR EOD (whichever comes first)
  - MAX_4H_EOD : forced close at 4.0 hours OR EOD (whichever comes first)

Across the proven XAU engines:
  1. M15 SWEEP_T2          (V7.3 leader)
  2. M15 SWEEP_T1_OB       (V7.3 lowest-DD)
  3. M15 ORIGIN_1H_RECLAIM (V7.4 M15 Re-Sweep winner)
  4. M5  ORIGIN_LTF_MSS    (V7.4 M5 Re-Sweep winner)
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    INITIAL_BALANCE,
    TRAIN_END,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v71_xau_htf_poi_choch_research import in_session  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import (  # noqa: E402
    SimSignal,
    build_tier_signals,
    detect_xau_all_events,
)
from v74_xau_origin_demand_resweep_research import (  # noqa: E402
    build_h1_origin_zones,
    detect_origin_cands,
)

REPORT_PATH = SCRIPT_DIR / "v75_xau_intraday_eod_report.md"


def sim_eod_xau(
    arrs: dict,
    hm_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    tp_rr: float,
    cap_mode: str,  # UNLIMITED | EOD_ONLY | MAX_6H_EOD | MAX_4H_EOD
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

    use_eod = cap_mode != "UNLIMITED"
    max_bars_cap = 192 if cap_mode in ("UNLIMITED", "EOD_ONLY") else (int(6 * 60 // bar_mins) if cap_mode == "MAX_6H_EOD" else int(4 * 60 // bar_mins))
    eod_hm = 22 * 60 + 30

    raw_list, net_list, hold_hrs = [], [], []
    overnight_cnt = 0

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue

        d, sl_px = sig.direction, sig.sl_px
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
            for j in range(sig.bar + 1, min(end_bar, sig.bar + 8) + 1):
                if use_eod and hm_arr[j] >= eod_hm:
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

        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        fill_day = dates[fill_bar]
        if cur_day != fill_day:
            if cur_day is not None:
                worst_day_dd = max(worst_day_dd, day_worst_dd)
            cur_day = fill_day
            day_start_eq = bal
            day_worst_dd = 0.0

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        tp_px = actual_entry + d * tp_rr * rd
        raw_pnl, ecn_gross = 0.0, 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                if use_eod:
                    # Force exit on last bar before day rollover
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    break
                worst_day_dd = max(worst_day_dd, day_worst_dd)
                prev_mtm = (c[k - 1] - actual_entry) * lots * spec.usd_per_unit if d == 1 else (actual_entry - (c[k - 1] + spr[k - 1] * spec.point)) * lots * spec.usd_per_unit
                mid_eq = bal + prev_mtm - (spec.comm_per_lot * lots)
                cur_day = dk
                day_start_eq = max(bal, mid_eq)
                day_worst_dd = 0.0

            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k

            worst_px = max(bid_lo - slip_px, sl_px - slip_px) if d == 1 else min(ask_hi + slip_px, sl_px + slip_px)
            w_eq = bal + (d * (worst_px - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, bal)
            max_tot_dd = max(max_tot_dd, (peak_eq - w_eq) / peak_eq * 100.0)
            day_worst_dd = max(day_worst_dd, max(0.0, (day_start_eq - w_eq) / day_start_eq * 100.0))

            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                raw_pnl = d * (sl_px - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                raw_tp = raw_entry + d * tp_rr * abs(raw_entry - sl_px)
                raw_pnl = d * (raw_tp - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break

            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

            best_eq = bal + (d * ((bid_hi if d == 1 else ask_lo) - actual_entry) * lots * spec.usd_per_unit) - (spec.comm_per_lot * lots)
            peak_eq = max(peak_eq, best_eq)

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            raw_pnl = d * (c[exit_bar] - raw_entry) * lots * spec.usd_per_unit
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        if dates[exit_bar] != fill_day:
            overnight_cnt += 1
        hold_hrs.append((exit_bar - fill_bar) * bar_mins / 60.0)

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
        return {"N": 0, "Win%": 0.0, "Raw$": 0.0, "Net$": 0.0, "PF": 0.0, "MaxDD%": 0.0, "WDay%": 0.0, "AvgHoldHr": 0.0, "MaxHoldHr": 0.0, "Overnight%": 0.0}
    arr_n = np.array(net_list, dtype=np.float64)
    pos = float(arr_n[arr_n > 0].sum())
    neg = abs(float(arr_n[arr_n < 0].sum()))
    return {
        "N": len(net_list), "Win%": 100.0 * float((arr_n > 0).sum()) / len(net_list),
        "Raw$": float(sum(raw_list)), "Net$": float(arr_n.sum()),
        "PF": pos / neg if neg > 0 else (99.0 if pos > 0 else 0.0),
        "MaxDD%": float(max_tot_dd), "WDay%": float(worst_day_dd),
        "AvgHoldHr": float(np.mean(hold_hrs)), "MaxHoldHr": float(np.max(hold_hrs)),
        "Overnight%": 100.0 * overnight_cnt / len(net_list),
    }


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    h1_zones = build_h1_origin_zones(DEFAULT_DATA_DIR, ob_bos_len=8, disp_atr=0.70)

    df_m15 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, "M15")
    df_m5 = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, "M5")
    assert df_m15 is not None and df_m5 is not None

    arrs_15 = prep_sim_arrays(df_m15)
    arrs_5 = prep_sim_arrays(df_m5)
    dt15 = pd.DatetimeIndex(df_m15["time"])
    dt5 = pd.DatetimeIndex(df_m5["time"])
    hm15 = (dt15.hour.values * 60 + dt15.minute.values).astype(np.int32)
    hm5 = (dt5.hour.values * 60 + dt5.minute.values).astype(np.int32)
    tr15 = int(np.where((df_m15["time"] <= TRAIN_END).values)[0][-1])
    tr5 = int(np.where((df_m5["time"] <= TRAIN_END).values)[0][-1])

    ev15 = detect_xau_all_events(df_m15, MT5_PROFILE)
    orig15 = detect_origin_cands(df_m15, h1_zones)
    orig5 = detect_origin_cands(df_m5, h1_zones)

    def _dedup_origin(cands, src, trig, hm_pred):
        out = []
        seen = set()
        for x in cands:
            if x.src != src or x.trig != trig or not in_session(x.hm, "LON+NY") or not hm_pred(x.rel_4h, x.rel_1h):
                continue
            k = (x.sig.bar, x.sig.direction)
            if k not in seen:
                seen.add(k)
                out.append(SimSignal(x.sig.bar, x.sig.direction, x.sig.entry_close, False, x.sig.sl_px))
        return out

    engines = [
        ("M15_SWEEP_T2", arrs_15, hm15, 15, tr15, len(df_m15) - 1, build_tier_signals(ev15, "T2_STD_NO_OB")),
        ("M15_SWEEP_T1_OB", arrs_15, hm15, 15, tr15, len(df_m15) - 1, build_tier_signals(ev15, "T1_FULL_OB")),
        ("M15_ORIGIN_1H_RECLAIM", arrs_15, hm15, 15, tr15, len(df_m15) - 1, _dedup_origin(orig15, "1H_ORIGIN", "RESWEEP_RECLAIM", lambda r4, r1: r4 in ("ALIGNED", "FLAT"))),
        ("M5_ORIGIN_LTF_MSS", arrs_5, hm5, 5, tr5, len(df_m5) - 1, _dedup_origin(orig5, "LTF_ORIGIN", "RESWEEP_MSS", lambda r4, r1: r4 == "ALIGNED")),
    ]

    rows: List[dict] = []
    for eng_name, arrs, hm_arr, bmins, tr_end, max_len, sigs in engines:
        for cap_mode in ("UNLIMITED", "EOD_ONLY", "MAX_6H_EOD", "MAX_4H_EOD"):
            for rr in (2.0, 2.5, 3.0):
                for rp in (0.005, 0.010):
                    tr_m = sim_eod_xau(arrs, hm_arr, bmins, sigs, rr, cap_mode, xau_spec, rp, 0, tr_end)
                    oo_m = sim_eod_xau(arrs, hm_arr, bmins, sigs, rr, cap_mode, xau_spec, rp, tr_end + 1, max_len)
                    tot_n = tr_m["N"] + oo_m["N"]
                    avg_h = ((tr_m["AvgHoldHr"] * tr_m["N"]) + (oo_m["AvgHoldHr"] * oo_m["N"])) / tot_n if tot_n > 0 else 0.0
                    max_h = max(tr_m["MaxHoldHr"], oo_m["MaxHoldHr"])
                    ovn = ((tr_m["Overnight%"] * tr_m["N"]) + (oo_m["Overnight%"] * oo_m["N"])) / tot_n if tot_n > 0 else 0.0
                    rows.append({
                        "Engine": eng_name, "CapMode": cap_mode, "RR": rr, "Risk%": rp * 100.0,
                        "AvgHoldHr": avg_h, "MaxHoldHr": max_h, "Overnight%": ovn,
                        "TR_N": tr_m["N"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                        "OOS_N": oo_m["N"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                        "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                    })

    res_df = pd.DataFrame(rows)
    rr25_10 = res_df[(res_df["RR"] == 2.5) & (res_df["Risk%"] == 1.0)]
    eod_top = res_df[(res_df["CapMode"] != "UNLIMITED") & res_df["BothPos"]].sort_values("ALL_Net$", ascending=False).head(20)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` İşlem Süresi (Hold Time) & Gün İçi Prop (`EOD`) Raporu (`V7.5`)",
        "",
        "## 1. Süre & Overnight Analizi (`RR 2.5` · `%1.00` Risk · `UNLIMITED` vs `EOD` / `6H` / `4H`)",
        df_to_md(rr25_10),
        "",
        "## 2. Sıfır-Overnight (`EOD` / `6H` / `4H`) En Kârlı İlk 20 (`TRAIN > $0` & `OOS > $0`)",
        df_to_md(eod_top) if not eod_top.empty else "_Yok._",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report written to {REPORT_PATH}")
    cols = ["Engine", "CapMode", "AvgHoldHr", "MaxHoldHr", "Overnight%", "TR_Net$", "TR_PF", "TR_DD%", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]
    print("\n=== HOLD TIME & EOD COMPARISON (RR 2.5, 1.0% Risk) ===")
    print(rr25_10[cols].to_string(index=False))
    print("\n=== TOP ZERO-OVERNIGHT WINNERS ===")
    print(eod_top[["Engine", "CapMode", "RR", "Risk%", "AvgHoldHr", "MaxHoldHr", "TR_Net$", "OOS_Net$", "ALL_Net$"]].head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
