# Tarih / Saat: 2026-12-11 16:52 (+03:00)
"""
V8.8 XAUUSD Anti-Manipulation & Bias-Shift Backtest (XAUUSD M15 & M30)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Tests candle-quality, climax-spike rejection, causal 1H EMA20/50 bias filters,
causal 1-bar anti-engulf confirmation, and synergy with V8.7 D4 DXY filter
across T1_T2, T1_T2_T3, and T1_T2_T3_T4 on EOD_ONLY (RR2.0) and UNLIMITED (RR2.5).
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, INITIAL_BALANCE, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val, _relation  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v75_xau_intraday_eod_research import sim_eod_xau  # noqa: E402
from v84_xau_tier_tf_matrix import (  # noqa: E402
    FlexTierEvent,
    _pd_ok,
    _smart_limit_geom,
    detect_v4flex_events,
    load_xau_all_tfs,
)
from v87_dxy_xau_correlation_research import _read_ohlc, load_dxy_proxy_features  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v88_xau_antimanip_report.md"

TEST_MODES = [
    "B0_BASE",
    "M1a_MSS_CLOSE60",
    "M1b_SWP_MSS_CLOSE60",
    "M1c_OPPWICK_MAX35",
    "M2_NO_CLIMAX_25",
    "M3a_H1_NOCNT",
    "M3b_H1_ALIGN_STRICT",
    "M3c_H1_OVERRIDE_4H",
    "M4_CONFIRM_1B",
    "C1_M1a_M2",
    "C2_M1a_M3a",
    "C3_M1a_M2_M3a",
    "C4_M1a_D4DXY",
    "C5_M1a_M3a_D4DXY",
]
TIER_CFGS = ["T1_T2", "T1_T2_T3", "T1_T2_T3_T4"]


def load_xau_h1_bias(data_dir: Path) -> pd.DataFrame:
    """Loads strictly causal closed XAUUSD H1 EMA20/50 bias."""
    h1 = _read_ohlc(data_dir / "XAUUSD_H1.csv")
    h1["h1_e20"] = h1["close"].ewm(span=20, adjust=False).mean()
    h1["h1_e50"] = h1["close"].ewm(span=50, adjust=False).mean()
    h1["h1_bias"] = [
        _bias_val(float(c), float(e20), float(e50))
        for c, e20, e50 in zip(h1["close"], h1["h1_e20"], h1["h1_e50"])
    ]
    h1["h1_close_time"] = h1["time"] + pd.Timedelta(hours=1)
    return h1[["h1_close_time", "h1_bias"]].dropna().reset_index(drop=True)


def _close_qual(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, idx: int, d: int) -> float:
    rng = max(float(h[idx] - l[idx]), 1e-9)
    return float(c[idx] - l[idx]) / rng if d == 1 else float(h[idx] - c[idx]) / rng


def _opp_wick_ratio(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, idx: int, d: int) -> float:
    rng = max(float(h[idx] - l[idx]), 1e-9)
    if d == 1:
        return float(h[idx] - max(float(o[idx]), float(c[idx]))) / rng
    return float(min(float(o[idx]), float(c[idx])) - l[idx]) / rng


def _is_climax(h: np.ndarray, l: np.ndarray, atr: np.ndarray, idx: int) -> bool:
    return float(h[idx] - l[idx]) > 2.5 * float(atr[idx])


def build_antimanip_signals(
    events: List[FlexTierEvent],
    arrs: dict,
    atr: np.ndarray,
    h1_bias: np.ndarray,
    dxy_h4: np.ndarray,
    cfg_name: str,
    mode: str,
    fvg_wait_bars: int = 2,
) -> List[SimSignal]:
    out: List[SimSignal] = []
    seen = set()
    use_t3 = cfg_name in ("T1_T2_T3", "T1_T2_T3_T4")
    use_t4 = cfg_name == "T1_T2_T3_T4"

    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]
    n_bars = len(o)

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        rel_htf = _relation(ev.direction, int(h1_bias[ev.bar])) if mode == "M3c_H1_OVERRIDE_4H" else ev.rel_4h
        if key in seen or rel_htf == "COUNTER" or not ev.in_sess:
            continue

        tier = 0
        req: Optional[float] = None
        slp = ev.sl_px

        if rel_htf == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
            tier = 1 if ev.has_ob else 2
            req, slp = ev.entry_edge, ev.sl_px
        elif use_t3 and rel_htf == "ALIGNED" and (not ev.has_fvg) and ev.bars_since_mss >= fvg_wait_bars:
            g = _smart_limit_geom(ev)
            if g is not None and g[2] and _pd_ok(ev, g[0]):
                tier, req, slp = 3, g[0], g[1]
        elif use_t4 and rel_htf == "FLAT" and (ev.has_fvg or ev.bars_since_mss >= fvg_wait_bars):
            if ev.has_fvg and ev.entry_edge is not None:
                if ev.ind_dist_r > 1.5 and _pd_ok(ev, ev.entry_edge):
                    tier, req, slp = 4, ev.entry_edge, ev.sl_px
            else:
                g = _smart_limit_geom(ev)
                if g is not None and g[2] and _pd_ok(ev, g[0]):
                    tier, req, slp = 4, g[0], g[1]

        if tier == 0 or req is None:
            continue

        seen.add(key)

        d = ev.direction
        mss_bar = ev.bar - ev.bars_since_mss
        swp_bar = ev.swp_bar
        h1_b = int(h1_bias[ev.bar])
        dxy_b = int(dxy_h4[ev.bar])
        sig_bar = ev.bar

        if mode in ("B0_BASE", "M3c_H1_OVERRIDE_4H"):
            pass
        elif mode == "M1a_MSS_CLOSE60":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue
        elif mode == "M1b_SWP_MSS_CLOSE60":
            if _close_qual(o, h, l, c, swp_bar, d) < 0.60 or _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue
        elif mode == "M1c_OPPWICK_MAX35":
            if _opp_wick_ratio(o, h, l, c, mss_bar, d) > 0.35:
                continue
        elif mode == "M2_NO_CLIMAX_25":
            if _is_climax(h, l, atr, swp_bar) or _is_climax(h, l, atr, mss_bar):
                continue
        elif mode == "M3a_H1_NOCNT":
            if h1_b == -d:
                continue
        elif mode == "M3b_H1_ALIGN_STRICT":
            if h1_b != d:
                continue
        elif mode == "M4_CONFIRM_1B":
            b1 = ev.bar + 1
            if b1 >= n_bars - 1:
                continue
            if (d == 1 and float(c[b1]) < float(o[ev.bar])) or (d == -1 and float(c[b1]) > float(o[ev.bar])):
                continue
            if (d == 1 and float(l[b1]) <= slp) or (d == -1 and float(h[b1]) >= slp):
                continue
            sig_bar = b1
        elif mode == "C1_M1a_M2":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue
            if _is_climax(h, l, atr, swp_bar) or _is_climax(h, l, atr, mss_bar):
                continue
        elif mode == "C2_M1a_M3a":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60 or h1_b == -d:
                continue
        elif mode == "C3_M1a_M2_M3a":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue
            if _is_climax(h, l, atr, swp_bar) or _is_climax(h, l, atr, mss_bar):
                continue
            if h1_b == -d:
                continue
        elif mode == "C4_M1a_D4DXY":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue
            if tier not in (1, 2) and dxy_b == d:
                continue
        elif mode == "C5_M1a_M3a_D4DXY":
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60 or h1_b == -d:
                continue
            if tier not in (1, 2) and dxy_b == d:
                continue
        else:
            raise ValueError(f"Unknown mode: {mode}")

        out.append(SimSignal(sig_bar, d, float(req), True, float(slp)))

    return out


def compute_trap_diagnostics(
    events: List[FlexTierEvent],
    arrs: dict,
    hm_arr: np.ndarray,
    atr: np.ndarray,
    h1_bias: np.ndarray,
    spec: AssetSpec,
) -> pd.DataFrame:
    """Runs B0_BASE EOD_ONLY RR2.0 T1_T2 across full span and tags manipulation traits on Winners vs Losers."""
    o, h, l, c, spr, dates, n = (
        arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["day_ids"], arrs["n"]
    )
    ev_by_key: Dict[tuple, FlexTierEvent] = {}
    seen = set()
    sigs: List[SimSignal] = []

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or ev.rel_4h == "COUNTER" or not ev.in_sess:
            continue
        if ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
            seen.add(key)
            sig = SimSignal(ev.bar, ev.direction, float(ev.entry_edge), True, float(ev.sl_px))
            sigs.append(sig)
            ev_by_key[(ev.bar, ev.direction)] = ev

    bal = INITIAL_BALANCE
    busy_until = -1
    slip_px = spec.slippage_price
    eod_hm = 22 * 60 + 30
    end_bar = n - 1
    max_bars_cap = 192
    tp_rr = 2.0
    risk_pct = 0.010

    records = []
    for sig in sigs:
        if sig.bar <= busy_until or sig.bar + 1 >= n:
            continue
        d, sl_px = sig.direction, sig.sl_px
        fill_bar = -1
        raw_entry = sig.entry_req
        actual_entry = sig.entry_req

        tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
        for j in range(sig.bar + 1, min(end_bar, sig.bar + 8) + 1):
            if hm_arr[j] >= eod_hm:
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

        if fill_bar < 0 or hm_arr[fill_bar] >= eod_hm:
            continue
        rd = abs(actual_entry - sl_px)
        if (d == 1 and actual_entry <= sl_px) or (d == -1 and actual_entry >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
            continue
        lots = max(spec.vol_min, math.floor((bal * risk_pct / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step)
        if lots < spec.vol_min:
            continue

        fill_day = dates[fill_bar]
        tp_px = actual_entry + d * tp_rr * rd
        ecn_gross = 0.0
        exit_bar = -1
        max_b = min(end_bar, fill_bar + max_bars_cap)

        for k in range(fill_bar + 1, max_b + 1):
            dk = dates[k]
            if dk != fill_day:
                exit_bar = max(fill_bar + 1, k - 1)
                spr_end = spr[exit_bar] * spec.point
                ex_px = (c[exit_bar] - slip_px) if d == 1 else (c[exit_bar] + spr_end + slip_px)
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break
            spr_k = spr[k] * spec.point
            bid_lo, bid_hi = l[k], h[k]
            ask_lo, ask_hi = l[k] + spr_k, h[k] + spr_k
            if (d == 1 and bid_lo <= sl_px) or (d == -1 and ask_hi >= sl_px):
                exit_bar = k
                ex_px = (min(o[k], sl_px) - slip_px) if d == 1 else (max(o[k] + spr_k, sl_px) + slip_px)
                ecn_gross = d * (ex_px - actual_entry) * lots * spec.usd_per_unit
                break
            if (d == 1 and bid_hi >= tp_px) or (d == -1 and ask_lo <= tp_px):
                exit_bar = k
                ecn_gross = d * (tp_px - actual_entry) * lots * spec.usd_per_unit
                break
            if hm_arr[k] >= eod_hm:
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

        ev = ev_by_key[(sig.bar, d)]
        mss_bar = ev.bar - ev.bars_since_mss
        b1 = sig.bar + 1
        bar1_engulf = bool(
            b1 < n and (
                (d == 1 and float(c[b1]) < float(o[sig.bar])) or
                (d == -1 and float(c[b1]) > float(o[sig.bar]))
            )
        )
        records.append({
            "win": net_pnl > 0.0,
            "net": net_pnl,
            "mss_weak": _close_qual(o, h, l, c, mss_bar, d) < 0.60,
            "mss_oppw": _opp_wick_ratio(o, h, l, c, mss_bar, d) > 0.35,
            "climax_25": _is_climax(h, l, atr, ev.swp_bar) or _is_climax(h, l, atr, mss_bar),
            "h1_cnt": int(h1_bias[ev.bar]) == -d,
            "bar1_engulf": bar1_engulf,
        })

    tdf = pd.DataFrame(records)
    rows = []
    for label, sub in [("Winners (Net>0)", tdf[tdf["win"]]), ("Losers (Net<=0)", tdf[~tdf["win"]]), ("All Trades", tdf)]:
        rows.append({
            "Group": label,
            "Trades": len(sub),
            "Avg_Net$": round(float(sub["net"].mean()), 2) if len(sub) else 0.0,
            "MSS_Close<60%": round(float(sub["mss_weak"].mean() * 100.0), 1) if len(sub) else 0.0,
            "MSS_OppWick>35%": round(float(sub["mss_oppw"].mean() * 100.0), 1) if len(sub) else 0.0,
            "Climax>2.5ATR%": round(float(sub["climax_25"].mean() * 100.0), 1) if len(sub) else 0.0,
            "H1_Counter%": round(float(sub["h1_cnt"].mean() * 100.0), 1) if len(sub) else 0.0,
            "Bar1_Engulf%": round(float(sub["bar1_engulf"].mean() * 100.0), 1) if len(sub) else 0.0,
        })
    return pd.DataFrame(rows)


def eval_tf(
    tf_name: str,
    bar_mins: int,
    df: pd.DataFrame,
    h1_feat: pd.DataFrame,
    dxy_h4_feat: pd.DataFrame,
    spec: AssetSpec,
) -> tuple[pd.DataFrame, Optional[pd.DataFrame]]:
    m = pd.merge_asof(df, h1_feat, left_on="time", right_on="h1_close_time", direction="backward")
    m = pd.merge_asof(
        m,
        dxy_h4_feat[["dxy_h4_close_time", "dxy_h4_bias"]],
        left_on="time",
        right_on="dxy_h4_close_time",
        direction="backward",
    )
    m["h1_bias"] = m["h1_bias"].fillna(0).astype(np.int32)
    m["dxy_h4_bias"] = m["dxy_h4_bias"].fillna(0).astype(np.int32)

    h1_arr = m["h1_bias"].values
    dxy_arr = m["dxy_h4_bias"].values
    atr_arr = m["atr14"].values.astype(np.float64)
    arrs = prep_sim_arrays(m)
    dt = pd.DatetimeIndex(m["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((m["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(m) - 1

    evs = detect_v4flex_events(m, MT5_PROFILE)

    diag_df = None
    if tf_name == "M15":
        diag_df = compute_trap_diagnostics(evs, arrs, hm, atr_arr, h1_arr, spec)

    rows = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for cfg in TIER_CFGS:
            for tm in TEST_MODES:
                sigs = build_antimanip_signals(evs, arrs, atr_arr, h1_arr, dxy_arr, cfg, tm)
                tr_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
                oo_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
                rows.append({
                    "TF": tf_name,
                    "Mode": mode_lbl,
                    "Config": cfg,
                    "Filter": tm,
                    "SigCnt": len(sigs),
                    "TR_N": tr_m["N"],
                    "TR_Win%": tr_m["Win%"],
                    "TR_Raw$": tr_m["Raw$"],
                    "TR_Net$": tr_m["Net$"],
                    "TR_PF": tr_m["PF"],
                    "TR_DD%": tr_m["MaxDD%"],
                    "OOS_N": oo_m["N"],
                    "OOS_Win%": oo_m["Win%"],
                    "OOS_Raw$": oo_m["Raw$"],
                    "OOS_Net$": oo_m["Net$"],
                    "OOS_PF": oo_m["PF"],
                    "OOS_DD%": oo_m["MaxDD%"],
                    "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                })
    return pd.DataFrame(rows), diag_df


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    v_rows = []
    for (tf, mode, cfg), grp in df.groupby(["TF", "Mode", "Config"]):
        by_f = grp.set_index("Filter")
        b = by_f.loc["B0_BASE"]
        for tm in TEST_MODES[1:]:
            r = by_f.loc[tm]
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = max(r["TR_DD%"], r["OOS_DD%"]) - max(b["TR_DD%"], b["OOS_DD%"])
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            v_rows.append({
                "TF": tf,
                "Mode": mode,
                "Config": cfg,
                "Filter": tm,
                "Base_ALL$": b["ALL_Net$"],
                "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr,
                "dOOS_Net$": d_oo,
                "dALL_Net$": d_all,
                "dMaxDD%": d_dd,
                "BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_feat = load_xau_h1_bias(DEFAULT_DATA_DIR)
    dxy_h4_feat, _, dxy_src = load_dxy_proxy_features(DEFAULT_DATA_DIR)

    df_m15, diag_df = eval_tf("M15", 15, xau_tfs["M15"], h1_feat, dxy_h4_feat, xau_spec)
    df_m30, _ = eval_tf("M30", 30, xau_tfs["M30"], h1_feat, dxy_h4_feat, xau_spec)

    chk = df_m15[
        (df_m15["Mode"] == "EOD_ONLY_RR20")
        & (df_m15["Config"] == "T1_T2")
        & (df_m15["Filter"] == "B0_BASE")
    ].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"Anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD M15 B0_BASE EOD T1_T2: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    all_df = pd.concat([df_m15, df_m30], ignore_index=True)
    verdicts_df = compute_verdicts(all_df)
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.8` `XAUUSD` Anti-Manipülasyon & Hızlı Bias Kayması Backtest Raporu (`M15` & `M30`)",
        "",
        f"> **Model ve Maliyet:** `%1.0` dinamik risk, gerçek tarihsel spread + broker kayması + `$7/lot` ECN komisyonu (`Raw$` ve `Net$` birlikte). `1H` Bias: kapalı `XAUUSD_H1` EMA20/50 (`+1 saat` nedensel); `DXY`: `{dxy_src}`.",
        "",
        "## 1. Manipülasyon Teşhis Tablosu (`XAUUSD M15` `B0_BASE` `EOD_ONLY RR2.0` `T1_T2`, 2021–2026)",
        df_to_md(diag_df) if diag_df is not None else "",
        "",
        "## 2. `ADOPT-CANDIDATE` Filtreler (`BothPos == True`, `dTR >= 0`, `dOOS >= 0`, `dMaxDD <= +1.0pp`)",
        df_to_md(cands) if not cands.empty else "_Strict kuralı geçen aday yok._",
        "",
        "## 3. Tüm Karar Tablosu (`M1a–C5` vs `B0_BASE`)",
        df_to_md(verdicts_df),
        "",
        "## 4. `XAUUSD M15` (`LON+NY`) Detay Sonuçları",
        df_to_md(df_m15),
        "",
        "## 5. `XAUUSD M30` (`LON+NY`) Detay Sonuçları",
        df_to_md(df_m30),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== TRAP DIAGNOSTICS (M15 EOD T1_T2) ===")
    if diag_df is not None:
        print(diag_df.to_string(index=False))
    print("\n=== ADOPT-CANDIDATES ===")
    print(cands.to_string(index=False) if not cands.empty else "None passed strict both-split improvement rule.")
    print("\n=== XAUUSD M15 EOD RR2.0 T1_T2 SUMMARY ===")
    print(
        df_m15[(df_m15["Mode"] == "EOD_ONLY_RR20") & (df_m15["Config"] == "T1_T2")][
            ["Filter", "TR_N", "TR_Net$", "TR_PF", "TR_DD%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_DD%", "ALL_Net$", "BothPos"]
        ].to_string(index=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
