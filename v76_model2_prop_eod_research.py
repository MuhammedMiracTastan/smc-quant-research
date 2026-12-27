# Tarih / Saat: 2026-12-04 17:20 (+03:00)
"""
XAUUSD Model #2 (1H OB Only + 4H No-Counter, Sw=3, SL=0.50 ATR) Prop Intraday EOD Backtest (V7.6):
Evaluates Model #2 (plus M5 and Model #1 baseline) under:
  - UNLIMITED  : baseline up to 192 bars (overnight allowed)
  - EOD_ONLY   : forced same-day close at 22:30 server time (0% overnight / Prop compliant)
  - MAX_6H_EOD : forced close at 6.0 hours OR EOD
  - MAX_4H_EOD : forced close at 4.0 hours OR EOD

Splits (each starting at $10,000.00):
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : >= 2024-01-01
"""

from __future__ import annotations

import math
import sys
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
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v71_xau_htf_poi_choch_research import build_h1_zones  # noqa: E402
from v72_xau_prop_4h_1h_research import detect_v72_candidates, prep_sim_arrays  # noqa: E402
from v72b_xau_nolock_4h_1h_research import filter_sigs_7  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v76_model2_prop_eod_report.md"


def to_sim_signals(v36_sigs) -> List[SimSignal]:
    return [SimSignal(s.bar, s.direction, s.entry_close, False, s.sl_px) for s in v36_sigs]


def collect_eod_trade_records(
    arrs: dict,
    hm_arr: np.ndarray,
    years_arr: np.ndarray,
    bar_mins: int,
    signals: List[SimSignal],
    tp_rr: float,
    cap_mode: str,
    spec: AssetSpec,
    risk_pct: float,
    start_bar: int,
    end_bar: int,
) -> List[Tuple[int, float, float]]:
    """Mirror sim_eod_xau market-entry execution and return per-trade (year, net_pnl, r_mult)."""
    o, h, l, c, spr, dates, n = (
        arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    )
    bal = INITIAL_BALANCE
    busy_until = -1
    slip_px = spec.slippage_price
    use_eod = cap_mode != "UNLIMITED"
    max_bars_cap = (
        192
        if cap_mode in ("UNLIMITED", "EOD_ONLY")
        else (int(6 * 60 // bar_mins) if cap_mode == "MAX_6H_EOD" else int(4 * 60 // bar_mins))
    )
    eod_hm = 22 * 60 + 30
    trades: List[Tuple[int, float, float]] = []

    for sig in signals:
        if sig.bar < start_bar or sig.bar > end_bar or sig.bar <= busy_until or sig.bar + 1 >= n:
            continue
        fill_bar = sig.bar + 1
        if use_eod and hm_arr[fill_bar] >= eod_hm:
            continue
        d, sl_px = sig.direction, sig.sl_px
        spr_f = spr[fill_bar] * spec.point
        actual_entry = (o[fill_bar] + spr_f + slip_px) if d == 1 else (o[fill_bar] - slip_px)
        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue

        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        risk_usd = max(1e-9, lots * rd * spec.usd_per_unit)
        tp_px = actual_entry + d * tp_rr * rd
        fill_day = dates[fill_bar]
        cur_day = fill_day
        ecn_gross = 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != cur_day:
                if use_eod:
                    exit_bar = max(fill_bar + 1, k - 1)
                    spr_end = spr[exit_bar] * spec.point
                    ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                    ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                    break
                cur_day = dk

            spr_k = spr[k] * spec.point
            if (d == 1 and l[k] <= sl_px) or (d == -1 and h[k] + spr_k >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break
            if (d == 1 and h[k] >= tp_px) or (d == -1 and l[k] + spr_k <= tp_px):
                exit_bar = k
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break
            if use_eod and hm_arr[k] >= eod_hm:
                exit_bar = k
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_k + slip_px)
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break

        if exit_bar < 0:
            exit_bar = max_b
            spr_end = spr[exit_bar] * spec.point
            ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
            ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit

        net_pnl = ecn_gross - (spec.comm_per_lot * lots)
        bal += net_pnl
        busy_until = exit_bar
        yr = int(years_arr[exit_bar])
        trades.append((yr, float(net_pnl), float(net_pnl / risk_usd)))

    return trades


def summarize_yearly_and_tstat(
    label: str,
    rr: float,
    cap_mode: str,
    tr_trades: List[Tuple[int, float, float]],
    oo_trades: List[Tuple[int, float, float]],
    years: List[int],
) -> dict:
    def _tstat(trds: List[Tuple[int, float, float]]) -> Tuple[float, float]:
        if len(trds) < 2:
            return (0.0, 0.0)
        rs = np.array([t[2] for t in trds], dtype=np.float64)
        mean_r = float(np.mean(rs))
        std_r = float(np.std(rs, ddof=1))
        t_val = mean_r / (std_r / math.sqrt(len(rs))) if std_r > 0 else 0.0
        return (mean_r, t_val)

    tr_r, tr_t = _tstat(tr_trades)
    oo_r, oo_t = _tstat(oo_trades)
    yr_net: Dict[int, float] = {y: 0.0 for y in years}
    for y, pnl, _ in tr_trades + oo_trades:
        if y in yr_net:
            yr_net[y] += pnl

    row = {
        "Variant": label,
        "RR": rr,
        "CapMode": cap_mode,
        "TR_N": len(tr_trades),
        "TR_AvgR": tr_r,
        "TR_t": tr_t,
        "OOS_N": len(oo_trades),
        "OOS_AvgR": oo_r,
        "OOS_t": oo_t,
    }
    for y in years:
        row[str(y)] = yr_net[y]
    row["ALL_Net$"] = sum(t[1] for t in tr_trades + oo_trades)
    return row


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    h1_zones = build_h1_zones(DEFAULT_DATA_DIR, ob_bos_len=5)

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

    cands_m2_15 = detect_v72_candidates(df_m15, h1_zones, swing_len=3, sl_atr_mult=0.5)
    cands_m2_5 = detect_v72_candidates(df_m5, h1_zones, swing_len=3, sl_atr_mult=0.5)
    cands_m1_15 = detect_v72_candidates(df_m15, h1_zones, swing_len=5, sl_atr_mult=0.3)

    engines = [
        ("M2_M15_LON_NY", arrs_15, hm15, 15, tr15, len(df_m15) - 1, to_sim_signals(filter_sigs_7(cands_m2_15, "LON+NY", "OB_ONLY", "H4_NOCOUNT"))),
        ("M2_M15_UTC0717", arrs_15, hm15, 15, tr15, len(df_m15) - 1, to_sim_signals(filter_sigs_7(cands_m2_15, "UTC_07_17", "OB_ONLY", "H4_NOCOUNT"))),
        ("M2_M5_LON_NY", arrs_5, hm5, 5, tr5, len(df_m5) - 1, to_sim_signals(filter_sigs_7(cands_m2_5, "LON+NY", "OB_ONLY", "H4_NOCOUNT"))),
        ("M1_M15_LON_NY", arrs_15, hm15, 15, tr15, len(df_m15) - 1, to_sim_signals(filter_sigs_7(cands_m1_15, "LON+NY", "OB_ONLY", "H4_AND_H1_STRICT"))),
    ]

    for name, _, _, _, _, _, sigs in engines:
        print(f"[ENGINE] {name}: signals={len(sigs)}")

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
                        "Engine": eng_name,
                        "CapMode": cap_mode,
                        "RR": rr,
                        "Risk%": rp * 100.0,
                        "AvgHoldHr": avg_h,
                        "MaxHoldHr": max_h,
                        "Overnight%": ovn,
                        "TR_N": tr_m["N"],
                        "TR_Win%": tr_m["Win%"],
                        "TR_Raw$": tr_m["Raw$"],
                        "TR_Net$": tr_m["Net$"],
                        "TR_PF": tr_m["PF"],
                        "TR_DD%": tr_m["MaxDD%"],
                        "TR_WDay%": tr_m["WDay%"],
                        "OOS_N": oo_m["N"],
                        "OOS_Win%": oo_m["Win%"],
                        "OOS_Raw$": oo_m["Raw$"],
                        "OOS_Net$": oo_m["Net$"],
                        "OOS_PF": oo_m["PF"],
                        "OOS_DD%": oo_m["MaxDD%"],
                        "OOS_WDay%": oo_m["WDay%"],
                        "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                        "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                    })

    res_df = pd.DataFrame(rows)
    m2_m15_df = res_df[res_df["Engine"] == "M2_M15_LON_NY"].sort_values(["Risk%", "RR", "CapMode"], ascending=[False, False, True])
    zero_ovn_top = res_df[(res_df["CapMode"] != "UNLIMITED") & res_df["BothPos"]].sort_values("ALL_Net$", ascending=False)

    best_m2_eod_row = res_df[
        (res_df["Engine"] == "M2_M15_LON_NY") & (res_df["CapMode"] == "EOD_ONLY") & (res_df["Risk%"] == 1.0)
    ].sort_values("ALL_Net$", ascending=False).iloc[0]
    best_eod_rr = float(best_m2_eod_row["RR"])

    m2_sigs = engines[0][6]
    years15 = dt15.year.values.astype(np.int32)
    all_years = sorted(set(int(y) for y in years15))
    yr_configs = [
        ("M2_M15_RR30", 3.0, "UNLIMITED"),
        ("M2_M15_RR30", 3.0, "EOD_ONLY"),
        ("M2_M15_RR30", 3.0, "MAX_6H_EOD"),
    ]
    if best_eod_rr != 3.0:
        yr_configs.append((f"M2_M15_BEST_EOD_RR{int(best_eod_rr*10)}", best_eod_rr, "EOD_ONLY"))
        yr_configs.append((f"M2_M15_BEST_6H_RR{int(best_eod_rr*10)}", best_eod_rr, "MAX_6H_EOD"))

    yr_rows: List[dict] = []
    for lbl, rr_v, cm in yr_configs:
        tr_trds = collect_eod_trade_records(arrs_15, hm15, years15, 15, m2_sigs, rr_v, cm, xau_spec, 0.010, 0, tr15)
        oo_trds = collect_eod_trade_records(arrs_15, hm15, years15, 15, m2_sigs, rr_v, cm, xau_spec, 0.010, tr15 + 1, len(df_m15) - 1)
        yr_rows.append(summarize_yearly_and_tstat(lbl, rr_v, cm, tr_trds, oo_trds, all_years))
    yr_df = pd.DataFrame(yr_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` Model `#2` (`1H OB Only + 4H No-Counter`) Prop Gün İçi (`EOD`) Raporu (`V7.6`)",
        "",
        "## 1. `M2_M15_LON_NY` Tam Karşılaştırma (`RR 2.0 / 2.5 / 3.0` · `UNLIMITED` vs `EOD` / `6H` / `4H` · `%1.00` & `%0.50`)",
        df_to_md(m2_m15_df),
        "",
        "## 2. Sıfır-Overnight (`EOD` / `6H` / `4H`) Geçen Tüm Varyantlar (`M2 M15/M5` & `M1` · `TRAIN > $0` & `OOS > $0`)",
        df_to_md(zero_ovn_top) if not zero_ovn_top.empty else "_Hiçbir sıfır-overnight varyant her iki dönemde artı kalamadı._",
        "",
        "## 3. `M2_M15_LON_NY` Yıllık Net Kâr (`%1.00` Risk) & `t`-İstatistiği (`UNLIMITED` vs `EOD_ONLY` vs `MAX_6H_EOD`)",
        df_to_md(yr_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report written to {REPORT_PATH}")
    print("\n=== M2_M15_LON_NY (1.0% Risk) ===")
    print(m2_m15_df[m2_m15_df["Risk%"] == 1.0][["CapMode", "RR", "AvgHoldHr", "MaxHoldHr", "Overnight%", "TR_Net$", "TR_PF", "TR_DD%", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n=== TOP ZERO-OVERNIGHT ===")
    if not zero_ovn_top.empty:
        print(zero_ovn_top[["Engine", "CapMode", "RR", "Risk%", "AvgHoldHr", "MaxHoldHr", "TR_Net$", "OOS_Net$", "ALL_Net$"]].head(15).to_string(index=False))
    print("\n=== YEARLY & T-STAT ===")
    print(yr_df.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
