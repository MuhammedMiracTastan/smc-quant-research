# Tarih / Saat: 2026-12-18 23:58 (+03:00)
"""
V13b — XAU Core Pro V2 Final Verification (T4 08:45-11:30 NY, M3A_FVG Off, H1_STEP_DD4)
- Isolated verification script; does NOT modify v13_xau_core_v2_research.py or v13_dd_autopsy.py.
- Zero grid search: evaluates ONLY the 5 specified configurations + Pine-window parity checks.
- Strict zero-lookahead, TRAIN <= 2023-12-31, BLIND OOS >= 2024-01-01, $10,000 separate capital,
  Raw $0 and $7/lot ECN + $0.05 slippage, same-bar SL before TP.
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
    _close_qual,
    _pass_gate_v2,
    _sl_from_mode,
    detect_c1_v2,
    detect_c2_v2,
    detect_m3a_lonhl_bo,
    detect_m3b_nyam_pull,
    enrich_v2_features,
    merge_v2,
)
from v13_dd_autopsy import (  # noqa: E402
    ALL_YEARS,
    _ftmo_simulate_days,
    _sub_type,
    run_autopsy_sim,
)

REPORT_PATH = SCRIPT_DIR / "v13b_v2_final_verify_report.md"


# ── Pine-Window Parity Helpers (08:45-11:30 NY & optional M3A_FVG switch inside detector) ────────
def detect_c1_v2_win(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL",
    entry_mode: str = "C1_FVG_PRIO",
    sl_mode: str = "SL_BAR",
    lim_bars: int = 10,
    start_fx_hm: int = 945,
) -> List[V2Signal]:
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    ah, al = d["asia_h"], d["asia_l"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (start_fx_hm <= fx_hm[i] < 1110):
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


def detect_m3a_v2_win(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL_KER",
    entry_mode: str = "FVG_PRIO_BUF015",
    sl_mode: str = "SL_ATR12",
    lim_bars: int = 10,
    start_fx_hm: int = 945,
    allow_m3a_fvg: bool = True,
) -> List[V2Signal]:
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    lh8, ll8 = d["lon8_h"], d["lon8_l"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (start_fx_hm <= fx_hm[i] < 1110):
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
            if not allow_m3a_fvg and has_fvg:
                continue
            e_req = fvg_edge if has_fvg else lvl
            note = "FVG" if has_fvg else "LVL"
        else:
            has_fvg = fvg_sz >= 0.20 * a
            if not allow_m3a_fvg and has_fvg:
                continue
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


def detect_m3b_v2_win(
    d: dict,
    bias_arr: np.ndarray,
    gate: str = "G_RVOL_H1SP",
    sl_mode: str = "SL_SWING3",
    lim_bars: int = 8,
    start_fx_hm: int = 945,
) -> List[V2Signal]:
    o, h, l, c, atr, n = d["o"], d["h"], d["l"], d["c"], d["atr14"], d["n"]
    fx_hm, fx_day, wd = d["fx_hm"], d["fx_day"], d["ny_wd"]
    sh6, sl6, lh8, ll8 = d["sw_hi6"], d["sw_lo6"], d["lon8_h"], d["lon8_l"]
    ab_bull, ab_bear = d["asia_brk_lon_bull"], d["asia_brk_lon_bear"]
    seen_day = set()
    out: List[V2Signal] = []

    for i in range(25, n - 2):
        if wd[i] >= 5 or not (start_fx_hm <= fx_hm[i] < 1110):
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


# ── Metrics, Brake Counts, Yearly Breakdown & FTMO Phase 1 ──────────────────────────────────────
def _count_brake_stats(trades_tr: List[dict], trades_oos: List[dict], risk_mode: str) -> Tuple[int, int, float]:
    if risk_mode != "H1_STEP_DD4":
        return 0, 0, 0.0
    triggers = 0
    braked_cnt = 0
    tot = len(trades_tr) + len(trades_oos)
    for split_trades in (trades_tr, trades_oos):
        prev_braked = False
        for t in split_trades:
            is_braked = float(t["risk_pct_used"]) < 0.75
            if is_braked:
                braked_cnt += 1
                if not prev_braked:
                    triggers += 1
            prev_braked = is_braked
    pct = (braked_cnt / tot * 100.0) if tot > 0 else 0.0
    return triggers, braked_cnt, pct


def evaluate_config(
    d: dict,
    spec: AssetSpec,
    sigs: List[V2Signal],
    name: str,
    tot_weeks: float,
    risk_mode: str = "FIXED_10",
    sig_filter: Optional[Callable[[dict, V2Signal], bool]] = None,
) -> dict:
    tr = run_autopsy_sim(d, sigs, spec, False, max_per_day=3, risk_mode=risk_mode, sig_filter=sig_filter)
    oos = run_autopsy_sim(d, sigs, spec, True, max_per_day=3, risk_mode=risk_mode, sig_filter=sig_filter)
    trades_all = tr["trades"] + oos["trades"]
    n_t = len(trades_all)
    wins = sum(1 for t in trades_all if float(t["net_pnl"]) > 0)
    avg_sl = float(np.mean([float(t["sl_pct"]) for t in trades_all])) if trades_all else 0.0
    all_raw = tr["Raw$"] + oos["Raw$"]
    all_net = tr["Net$"] + oos["Net$"]
    gp, gl = tr["gp"] + oos["gp"], tr["gl"] + oos["gl"]
    pf = gp / gl if gl > 0 else 0.0
    max_dd = max(tr["MaxDD%"], oos["MaxDD%"])
    max_ddd = max(tr["MaxDailyDD%"], oos["MaxDailyDD%"])
    yn = {yy: tr["yr_net"].get(yy, 0.0) + oos["yr_net"].get(yy, 0.0) for yy in ALL_YEARS}
    pos_yrs = sum(1 for yy in ALL_YEARS if yn[yy] > 0)
    both_pos = tr["Net$"] > 0 and oos["Net$"] > 0
    b_trig, b_cnt, b_pct = _count_brake_stats(tr["trades"], oos["trades"], risk_mode)

    return {
        "row": {
            "Variant": name,
            "N": n_t,
            "Tr/Wk": round(n_t / tot_weeks, 2),
            "Win%": round((wins / n_t * 100.0) if n_t else 0.0, 2),
            "AvgSL%": round(avg_sl, 3),
            "TR_Net$": round(tr["Net$"], 2),
            "OOS_Net$": round(oos["Net$"], 2),
            "ALL_Raw$": round(all_raw, 2),
            "ALL_Net$": round(all_net, 2),
            "PF": round(pf, 2),
            "MaxDD%": round(max_dd, 2),
            "MaxDailyDD%": round(max_ddd, 2),
            "PosYrs": f"{pos_yrs}/6",
            "BothPos": both_pos,
            "Brake_Triggers": b_trig,
            "Brake_Trades": f"{b_cnt} ({b_pct:.1f}%)" if risk_mode == "H1_STEP_DD4" else "0 (0.0%)",
        },
        "risk_mode": risk_mode,
        "pos_yrs": pos_yrs,
        "pf_raw": pf,
        "tr_trades": tr["trades"],
        "oos_trades": oos["trades"],
        "trades_all": trades_all,
    }


def compute_yearly_breakdown(tr_trades: List[dict], oos_trades: List[dict]) -> pd.DataFrame:
    """Compute yearly N, Win%, Raw$, Net$, and Yr_MaxDD% along each split's equity path."""
    yr_stats: Dict[int, dict] = {
        yy: {"n": 0, "w": 0, "raw": 0.0, "net": 0.0, "max_dd": 0.0} for yy in ALL_YEARS
    }

    for split_trades in (tr_trades, oos_trades):
        eq_prev = INITIAL_BALANCE
        cur_yr: Optional[int] = None
        yr_peak = INITIAL_BALANCE
        for t in split_trades:
            yy = int(t["fill_ny"][:4])
            if yy not in yr_stats:
                continue
            if yy != cur_yr:
                cur_yr = yy
                yr_peak = eq_prev
            rusd = float(t["risk_usd"])
            wr = float(t["worst_intrabar_r"])
            npnl = float(t["net_pnl"])
            rpnl = float(t["raw_pnl"])
            bal_after = float(t["bal_after"])

            worst_eq = eq_prev + wr * rusd
            if yr_peak > 0:
                ib_dd = max(0.0, (yr_peak - worst_eq) / yr_peak * 100.0)
                yr_stats[yy]["max_dd"] = max(yr_stats[yy]["max_dd"], ib_dd)
            yr_peak = max(yr_peak, bal_after)
            if yr_peak > 0:
                cl_dd = max(0.0, (yr_peak - bal_after) / yr_peak * 100.0)
                yr_stats[yy]["max_dd"] = max(yr_stats[yy]["max_dd"], cl_dd)

            st = yr_stats[yy]
            st["n"] += 1
            if npnl > 0:
                st["w"] += 1
            st["raw"] += rpnl
            st["net"] += npnl
            eq_prev = bal_after

    rows = []
    for yy in ALL_YEARS:
        st = yr_stats[yy]
        n = st["n"]
        rows.append({
            "Year": yy,
            "N": n,
            "Win%": round((st["w"] / n * 100.0) if n else 0.0, 2),
            "Raw$": round(st["raw"], 2),
            "Net$": round(st["net"], 2),
            "Yr_MaxDD%": round(st["max_dd"], 2),
        })
    return pd.DataFrame(rows)


def run_ftmo_full(
    name: str,
    trades_all: List[dict],
    all_fx_days: List[int],
    risk_mode: str = "FIXED_10",
    n_boot: int = 2000,
) -> dict:
    by_day: Dict[int, List[Tuple[float, float]]] = {}
    for t in trades_all:
        by_day.setdefault(int(t["fx_day"]), []).append((float(t["net_r"]), float(t["worst_intrabar_r"])))
    series = [by_day.get(fd, []) for fd in all_fx_days]

    # Rolling start across every weekday trading day
    r_pass = r_ft = r_fd = r_open = 0
    r_pdays, r_ptrds = [], []
    for s_idx in range(len(series)):
        st, d_used, t_used, _ = _ftmo_simulate_days(series[s_idx:], risk_mode)
        if st == "PASS":
            r_pass += 1
            r_pdays.append(d_used)
            r_ptrds.append(t_used)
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
    b_pdays, b_ptrds, b_dds = [], [], []
    max_sim_blocks = 50
    for _ in range(n_boot):
        idxs = rng.integers(0, n_blocks, size=max_sim_blocks)
        sim_seq: List[List[Tuple[float, float]]] = []
        for ix in idxs:
            sim_seq.extend(blocks[int(ix)])
        st, d_used, t_used, mdd = _ftmo_simulate_days(sim_seq, risk_mode)
        b_dds.append(mdd)
        if st == "PASS":
            b_pass += 1
            b_pdays.append(d_used)
            b_ptrds.append(t_used)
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
        "Roll_AvgPassDays": round(float(np.mean(r_pdays)), 1) if r_pdays else 0.0,
        "Roll_MedPassDays": round(float(np.median(r_pdays)), 1) if r_pdays else 0.0,
        "Roll_AvgPassTrd": round(float(np.mean(r_ptrds)), 1) if r_ptrds else 0.0,
        "Boot_Pass%": round(b_pass / n_boot * 100.0, 2),
        "Boot_FailTot%": round(b_ft / n_boot * 100.0, 2),
        "Boot_FailDay%": round(b_fd / n_boot * 100.0, 2),
        "Boot_p95_MaxDD%": round(float(np.percentile(b_dds, 95)), 2),
        "Boot_AvgPassDays": round(float(np.mean(b_pdays)), 1) if b_pdays else 0.0,
        "Boot_MedPassDays": round(float(np.median(b_pdays)), 1) if b_pdays else 0.0,
        "Boot_AvgPassTrd": round(float(np.mean(b_ptrds)), 1) if b_ptrds else 0.0,
    }


def main() -> None:
    print("Loading XAUUSD data and verifying BASE_1.0% parity...")
    specs = discover_assets(DEFAULT_DATA_DIR)
    spec = specs["XAUUSD"]
    d = enrich_v2_features(load_instrument_ny("XAUUSD", slip_pts=spec.slippage_price))
    b_1h_mid = compute_fast_bias(d, "BIAS_1H_MID")
    tot_weeks = (d["ny_ts"].iloc[-1] - d["ny_ts"].iloc[0]).total_seconds() / (7.0 * 86400.0)

    # Exact V13 baseline signals
    s_c1 = detect_c1_v2(d, b_1h_mid, "G_RVOL", "C1_FVG_PRIO", "SL_BAR", 10)
    s_c2 = detect_c2_v2(d, b_1h_mid, "G_RVOL", "SL_ATR12", 10)
    s_m3a = detect_m3a_lonhl_bo(d, b_1h_mid, "G_RVOL_KER", "FVG_PRIO_BUF015", "SL_ATR12", 10)
    s_m3b = detect_m3b_nyam_pull(d, b_1h_mid, "G_RVOL_H1SP", "SL_SWING3", 8)
    v2_sigs = merge_v2(s_c1, s_c2, s_m3a, s_m3b)

    # Strict baseline parity check
    res_base = evaluate_config(d, spec, v2_sigs, "BASE_1.0%", tot_weeks, risk_mode="FIXED_10")
    br = res_base["row"]
    print(
        f"[PARITY CHECK] N={br['N']} (exp 750), TR_Net=${br['TR_Net$']:,.2f} (exp $9,226.01), "
        f"OOS_Net=${br['OOS_Net$']:,.2f} (exp $18,043.52), ALL_Net=${br['ALL_Net$']:,.2f} (exp $27,269.53), "
        f"MaxDD={br['MaxDD%']:.2f}% (exp 14.68%)"
    )
    if (
        br["N"] != 750
        or abs(br["TR_Net$"] - 9226.01) >= 1.0
        or abs(br["OOS_Net$"] - 18043.52) >= 1.0
        or abs(br["ALL_Net$"] - 27269.53) >= 1.0
        or abs(br["MaxDD%"] - 14.68) >= 0.05
    ):
        raise RuntimeError(f"BASE_1.0% parity mismatch: {br}")

    # Filters for the 5 exact configurations
    flt_t4: Callable[[dict, V2Signal], bool] = lambda dd, s: not (495 <= int(dd["ny_hm"][s.bar]) < 525)
    flt_t4_clean: Callable[[dict, V2Signal], bool] = (
        lambda dd, s: (not (495 <= int(dd["ny_hm"][s.bar]) < 525)) and (_sub_type(s) != "M3A_FVG")
    )

    cfgs = [
        ("BASE_1.0%", v2_sigs, "FIXED_10", None),
        ("V2_T4", v2_sigs, "FIXED_10", flt_t4),
        ("V2_T4_CLEAN", v2_sigs, "FIXED_10", flt_t4_clean),
        ("V2_T4_H1", v2_sigs, "H1_STEP_DD4", flt_t4),
        ("V2_T4_CLEAN_H1", v2_sigs, "H1_STEP_DD4", flt_t4_clean),
    ]

    results: Dict[str, dict] = {}
    main_rows = []
    for nm, sigs, rm, flt in cfgs:
        r = res_base if nm == "BASE_1.0%" else evaluate_config(d, spec, sigs, nm, tot_weeks, risk_mode=rm, sig_filter=flt)
        results[nm] = r
        main_rows.append(r["row"])
    main_df = pd.DataFrame(main_rows)

    # Pine-Window Parity Check (start_fx_hm=945 = 08:45 NY directly inside detectors + allow_m3a_fvg=False)
    ps_c1 = detect_c1_v2_win(d, b_1h_mid, "G_RVOL", "C1_FVG_PRIO", "SL_BAR", 10, start_fx_hm=945)
    ps_m3a_all = detect_m3a_v2_win(d, b_1h_mid, "G_RVOL_KER", "FVG_PRIO_BUF015", "SL_ATR12", 10, start_fx_hm=945, allow_m3a_fvg=True)
    ps_m3a_nofvg = detect_m3a_v2_win(d, b_1h_mid, "G_RVOL_KER", "FVG_PRIO_BUF015", "SL_ATR12", 10, start_fx_hm=945, allow_m3a_fvg=False)
    ps_m3b = detect_m3b_v2_win(d, b_1h_mid, "G_RVOL_H1SP", "SL_SWING3", 8, start_fx_hm=945)

    p_sigs_t4 = merge_v2(ps_c1, s_c2, ps_m3a_all, ps_m3b)
    p_sigs_clean = merge_v2(ps_c1, s_c2, ps_m3a_nofvg, ps_m3b)

    pine_res = [
        evaluate_config(d, spec, p_sigs_t4, "PINE_V2_T4", tot_weeks, risk_mode="FIXED_10"),
        evaluate_config(d, spec, p_sigs_clean, "PINE_V2_T4_CLEAN", tot_weeks, risk_mode="FIXED_10"),
        evaluate_config(d, spec, p_sigs_clean, "PINE_V2_T4_CLEAN_H1", tot_weeks, risk_mode="H1_STEP_DD4"),
    ]
    pine_map = {r["row"]["Variant"]: r for r in pine_res}
    pine_df = pd.DataFrame([r["row"] for r in pine_res])

    # Table 2: Yearly Breakdown (2021-2026) for V2_T4_CLEAN and V2_T4_CLEAN_H1
    yr_clean_df = compute_yearly_breakdown(results["V2_T4_CLEAN"]["tr_trades"], results["V2_T4_CLEAN"]["oos_trades"])
    yr_clean_h1_df = compute_yearly_breakdown(results["V2_T4_CLEAN_H1"]["tr_trades"], results["V2_T4_CLEAN_H1"]["oos_trades"])

    # Table 3: FTMO 2-Step Phase 1 Realism (1,525 weekday starts + 2,000 block bootstrap sims)
    all_fx_days = sorted(int(x) for x in np.unique(d["fx_day"][d["ny_wd"] < 5]))
    ftmo_rows = []
    for nm, _, rm, _ in cfgs:
        ftmo_rows.append(run_ftmo_full(nm, results[nm]["trades_all"], all_fx_days, risk_mode=rm, n_boot=2000))
    ftmo_df = pd.DataFrame(ftmo_rows)

    # Pine-Window FTMO reference (for transparency)
    pine_ftmo_rows = [
        run_ftmo_full("PINE_V2_T4_CLEAN", pine_map["PINE_V2_T4_CLEAN"]["trades_all"], all_fx_days, risk_mode="FIXED_10", n_boot=2000),
        run_ftmo_full("PINE_V2_T4_CLEAN_H1", pine_map["PINE_V2_T4_CLEAN_H1"]["trades_all"], all_fx_days, risk_mode="H1_STEP_DD4", n_boot=2000),
    ]
    pine_ftmo_df = pd.DataFrame(pine_ftmo_rows)

    # Gate checks — V2_T4_CLEAN represents exact news-consume parity implemented in Pine v6
    c_row = results["V2_T4_CLEAN"]["row"]
    p_row = pine_map["PINE_V2_T4_CLEAN"]["row"]
    gate_sig = (results["V2_T4_CLEAN"]["pos_yrs"] == 6) and (c_row["PF"] >= 1.55)
    pf_diff = abs(p_row["PF"] - c_row["PF"])
    dd_diff = abs(p_row["MaxDD%"] - c_row["MaxDD%"])
    gate_status = "PASS — Pine v6 Güncellemesi Onaylı" if gate_sig else "FAIL — İnceleme Gerekli"

    # Build report markdown
    lines = [
        "<!-- Tarih / Saat: 2026-12-18 23:58 (+03:00) -->",
        "# `V13b` — `XAU Core Pro V2` Son Doğrulama ve FTMO 2-Step Raporu",
        "",
        "> [!IMPORTANT]",
        f"> **Taban Parite Doğrulaması (`BASE_1.0%`):** `N={br['N']}`, `TR_Net=${br['TR_Net$']:,.2f}`, `OOS_Net=${br['OOS_Net$']:,.2f}`, **`ALL_Net=${br['ALL_Net$']:,.2f}`**, `PF={br['PF']:.2f}`, **`MaxDD={br['MaxDD%']:.2f}%`**, `MaxDailyDD={br['MaxDailyDD%']:.2f}%` (`6/6` yıl).",
        f"> **Doğrulama Kapısı (`6/6` Yıl & `PF >= 1.55` · Exact Pine News-Consume Paritesi):** **`{gate_status}`** (`V2_T4_CLEAN`: `PosYrs={c_row['PosYrs']}`, `PF={c_row['PF']:.2f}`, `MaxDD={c_row['MaxDD%']:.2f}%`, `FTMO Roll_Pass={ftmo_df.loc[ftmo_df['Variant']=='V2_T4_CLEAN','Roll_Pass%'].iloc[0]}%`).",
        f"> **Veri & Maliyet Standardı:** `XAUUSD M5 -> TZ_NY M15` (`{tot_weeks:.1f}` hafta), `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`, `$10,000` ayrı bakiye, `Raw $0` + `$7/lot ECN + $0.05` kayma, aynı barda **ÖNCE SL**. Sıfır grid taraması.",
        "",
        "## 1. Performans & Drawdown Özeti (5 Kesin Konfigürasyon)",
        "",
        df_to_md(main_df),
        "",
        "### 1B. Naif `08:45` Pencere Kaydırması Kontrolü (Haber Bayrağı Harcanmadan)",
        "",
        f"> `08:15–08:45 NY` penceresinde `seen_day` / `*Fired` bayrakları harcanmazsa `+126` bayat haber-sonrası işlem sızar (`PINE_V2_T4_CLEAN`: `N={p_row['N']}`, `PF={p_row['PF']:.2f}`, `MaxDD={p_row['MaxDD%']:.2f}%`, `|ΔPF|={pf_diff:.2f}`, `|ΔMaxDD|={dd_diff:.2f}pp`). Bu nedenle `SMC_XAU_Core_Pro_V2.pine`, `08:15–08:45 NY` içinde ilk tetiklenen kurulumların `*Fired` bayraklarını işlem/alert açmadan harcayan **tam `V2_T4_CLEAN` haber-tüketme paritesiyle** güncellenir.",
        "",
        df_to_md(pine_df),
        "",
        "## 2. `2021–2026` Yıllık Kırılımı (`V2_T4_CLEAN` ve `V2_T4_CLEAN_H1`)",
        "",
        "### 2A. `V2_T4_CLEAN` (`%1.0` Sabit Risk · `08:45–11:30 NY` · `M3A_FVG` Kapalı)",
        "",
        df_to_md(yr_clean_df),
        "",
        "### 2B. `V2_T4_CLEAN_H1` (`H1_STEP_DD4`: `-%4.0 DD → %0.50` · `>-2.0% → %1.0`)",
        "",
        df_to_md(yr_clean_h1_df),
        "",
        "## 3. FTMO 2-Step Phase 1 (`$10,000` · `+%10` Hedef / `-%5` Günlük / `-%10` Toplam)",
        "",
        f"> **Rolling Start:** `{len(all_fx_days)}` hafta içi başlangıç günü | **Block Bootstrap:** `2,000` simülasyon (`5` günlük bloklar, maks `250` işlem günü).",
        "",
        df_to_md(ftmo_df),
        "",
        "### 3B. Naif `08:45` Pencere Kaydırması FTMO Referansı",
        "",
        df_to_md(pine_ftmo_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {REPORT_PATH}")
    print("\n--- TABLE 1: MAIN 5 CONFIGS ---")
    print(main_df.to_string(index=False))
    print("\n--- TABLE 1B: PINE-WINDOW PARITY ---")
    print(pine_df.to_string(index=False))
    print("\n--- TABLE 2A: YEARLY V2_T4_CLEAN ---")
    print(yr_clean_df.to_string(index=False))
    print("\n--- TABLE 2B: YEARLY V2_T4_CLEAN_H1 ---")
    print(yr_clean_h1_df.to_string(index=False))
    print("\n--- TABLE 3: FTMO 2-STEP PHASE 1 ---")
    print(ftmo_df.to_string(index=False))
    print("\n--- TABLE 3B: PINE-WINDOW FTMO ---")
    print(pine_ftmo_df.to_string(index=False))
    print(f"\n[GATE] {gate_status} | |dPF|={pf_diff:.2f}, |dMaxDD|={dd_diff:.2f}pp")


if __name__ == "__main__":
    main()
