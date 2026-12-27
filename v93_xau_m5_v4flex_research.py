# Tarih / Saat: 2026-12-13 03:12 (+03:00)
"""
V9.3 XAUUSD M5 vs M15 Current V4 Flex Backtest (V8.8 M1a Q60 + V9.1 G1 + V9.2 6-Bar Tight SL)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Sections:
  1. XAUUSD M5 Ablation Ladder (A0_V84_BASE .. A7_CURR_H1_NOCNT) across T1_ONLY, T1_T2, T1_T2_T3
  2. Direct M5 vs M15 Current-Pine Comparison (A3_CURR_PINE, A4_CURR_NY_ONLY, A5_CURR_BE15)
  3. Yearly Breakdown (2020-2026) for M5 & M15 key configs
"""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v72_xau_prop_4h_1h_research import prep_sim_arrays  # noqa: E402
from v73_xau_tiered_confirm_research import SimSignal  # noqa: E402
from v84_xau_tier_tf_matrix import (  # noqa: E402
    FlexTierEvent,
    _pd_ok,
    _smart_limit_geom,
    detect_v4flex_events,
    load_xau_all_tfs,
)
from v88_xau_antimanip_research import _close_qual, load_xau_h1_bias  # noqa: E402
from v89_xau_exit_mgmt_research import sim_exit_xau  # noqa: E402
from v91_xau_t5_climax_sweep_research import detect_climax_events  # noqa: E402

REPORT_PATH = SCRIPT_DIR / "v93_xau_m5_v4flex_report.md"

TIER_CFGS = ["T1_ONLY", "T1_T2", "T1_T2_T3"]

ABLATION_MODES = [
    ("A0_V84_BASE",      False, False, False, False, False, None),
    ("A1_M1a_Q60",       False, True,  False, False, False, None),
    ("A2_M1a_SL6B",      True,  True,  False, False, False, None),
    ("A3_CURR_PINE",     True,  True,  True,  False, False, None),
    ("A4_CURR_NY_ONLY",  True,  True,  True,  True,  False, None),
    ("A5_CURR_BE15",     True,  True,  True,  False, False, 1.5),
    ("A6_CURR_NY_BE15",  True,  True,  True,  True,  False, 1.5),
    ("A7_CURR_H1_NOCNT", True,  True,  True,  False, True,  None),
]

COMPARE_VARIANTS = {"A3_CURR_PINE", "A4_CURR_NY_ONLY", "A5_CURR_BE15"}


def apply_tight_sl_6b_exact(
    events: List[FlexTierEvent],
    arrs: dict,
    max_sl_pct: float = 0.015,
) -> List[FlexTierEvent]:
    """Rebuilds FlexTierEvent copies with exact Pine V9.2 6-bar tight SL + recomputed ind_dist_r."""
    h, l = arrs["h"], arrs["l"]
    out: List[FlexTierEvent] = []
    for ev in events:
        i = ev.bar
        d = ev.direction
        a = ev.atr
        w0 = max(0, i - 5)
        if d == 1:
            swp_lim = float(l[ev.swp_bar])
            w6 = float(np.min(l[w0 : i + 1]))
            swp_anc = min(swp_lim, w6)
            raw_sl = swp_anc - 0.15 * a
        else:
            swp_lim = float(h[ev.swp_bar])
            w6 = float(np.max(h[w0 : i + 1]))
            swp_anc = max(swp_lim, w6)
            raw_sl = swp_anc + 0.15 * a

        e_ref = ev.entry_edge if (ev.entry_edge is not None and not math.isnan(ev.entry_edge)) else ev.entry_close
        if e_ref <= 0.0:
            continue
        raw_dist = (e_ref - raw_sl) if d == 1 else (raw_sl - e_ref)
        risk_d = max(raw_dist, max(0.60 * a, e_ref * 0.0025))
        if (risk_d / e_ref) > max_sl_pct:
            continue
        sl_px = e_ref - d * risk_d

        if d == 1:
            unt = bool(ev.day_lo > ev.pdl and not math.isnan(ev.pdl) and ev.pdl < sl_px)
            mag_r = float((sl_px - ev.pdl) / risk_d) if unt else math.inf
        else:
            unt = bool(ev.day_hi < ev.pdh and not math.isnan(ev.pdh) and ev.pdh > sl_px)
            mag_r = float((ev.pdh - sl_px) / risk_d) if unt else math.inf

        out.append(
            replace(
                ev,
                swp_anchor=float(swp_anc),
                raw_sl=float(raw_sl),
                sl_px=float(sl_px),
                ind_dist_r=float(mag_r),
            )
        )
    return out


def build_v93_signals(
    events: List[FlexTierEvent],
    arrs: dict,
    hm_arr: np.ndarray,
    h1_bias: np.ndarray,
    recent_bull_clx: np.ndarray,
    recent_bear_clx: np.ndarray,
    cfg_name: str,
    use_m1a: bool,
    use_g1: bool,
    ny_only: bool,
    use_h1_nocnt: bool,
    fvg_wait_bars: int = 2,
) -> List[SimSignal]:
    """Strictly causal V4 Flex signal builder matching Pine resolve_tier + M1a/G1/NY/1H gates."""
    o, h, l, c = arrs["o"], arrs["h"], arrs["l"], arrs["c"]
    ny_w0, ny_w1 = MT5_PROFILE.ny_win
    show_t1 = True
    show_t2 = cfg_name in ("T1_T2", "T1_T2_T3")
    show_t3 = cfg_name == "T1_T2_T3"

    out: List[SimSignal] = []
    seen = set()

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or ev.rel_4h == "COUNTER" or not ev.in_sess:
            continue

        d = ev.direction
        if ny_only and not (ny_w0 <= int(hm_arr[ev.bar]) < ny_w1):
            continue
        if use_g1:
            if d == 1 and bool(recent_bear_clx[ev.bar]):
                continue
            if d == -1 and bool(recent_bull_clx[ev.bar]):
                continue
        if use_h1_nocnt and int(h1_bias[ev.bar]) == -d:
            continue
        if use_m1a:
            mss_bar = ev.bar - ev.bars_since_mss
            if _close_qual(o, h, l, c, mss_bar, d) < 0.60:
                continue

        tier = 0
        req: Optional[float] = None
        slp = ev.sl_px

        if show_t1 and ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.has_ob and ev.entry_edge is not None:
            tier, req, slp = 1, ev.entry_edge, ev.sl_px
        elif show_t2 and ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
            tier, req, slp = 2, ev.entry_edge, ev.sl_px
        elif show_t3 and ev.rel_4h == "ALIGNED" and (not ev.has_fvg) and ev.bars_since_mss >= fvg_wait_bars:
            g = _smart_limit_geom(ev)
            if g is not None and g[2] and _pd_ok(ev, g[0]):
                tier, req, slp = 3, g[0], g[1]

        if tier == 0 or req is None:
            continue

        seen.add(key)
        out.append(SimSignal(ev.bar, d, float(req), True, float(slp)))

    return out


def make_exit_cfg(cap_mode: str, tp_rr: float, be_rr: Optional[float]) -> dict:
    return {
        "name": f"{cap_mode}_RR{int(tp_rr * 10)}" + (f"_BE{int(be_rr * 10)}" if be_rr else ""),
        "family": "EOD" if cap_mode == "EOD_ONLY" else "UNL",
        "cap": cap_mode,
        "tp_rr": tp_rr,
        "be_rr": be_rr,
        "part_rr": None,
        "part_frac": 0.0,
        "part_be": False,
        "trail_start_rr": None,
        "trail_atr": None,
        "max_hold_h": None,
    }


def prepare_tf_bundle(tf_name: str, bar_mins: int, df: pd.DataFrame, h1_df: pd.DataFrame) -> dict:
    m = pd.merge_asof(df, h1_df, left_on="time", right_on="h1_close_time", direction="backward")
    m["h1_bias"] = m["h1_bias"].fillna(0).astype(np.int8)

    arrs = prep_sim_arrays(m)
    dt = pd.DatetimeIndex(m["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    years = dt.year.values.astype(np.int32)
    tr_end = int(np.where((m["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(m) - 1

    evs_12b = detect_v4flex_events(m, MT5_PROFILE)
    evs_6b = apply_tight_sl_6b_exact(evs_12b, arrs)
    _, recent_bull_clx, recent_bear_clx = detect_climax_events(
        m, MT5_PROFILE, pool_scope="ALL_POOLS", atr_mult=1.8, min_wick=0.40, entry_mode="CLOSE", htf_scope="ANY_4H"
    )

    return {
        "tf": tf_name,
        "bar_mins": bar_mins,
        "df": m,
        "arrs": arrs,
        "hm": hm,
        "atr": m["atr14"].values.astype(np.float64),
        "h1_bias": m["h1_bias"].values.astype(np.int8),
        "years": years,
        "tr_end": tr_end,
        "max_idx": max_idx,
        "evs_12b": evs_12b,
        "evs_6b": evs_6b,
        "recent_bull_clx": recent_bull_clx,
        "recent_bear_clx": recent_bear_clx,
    }


def eval_split_row(
    bundle: dict,
    spec: AssetSpec,
    sigs: List[SimSignal],
    ex_cfg: dict,
    extra: dict,
) -> dict:
    arrs = bundle["arrs"]
    hm = bundle["hm"]
    atr = bundle["atr"]
    bar_mins = bundle["bar_mins"]
    tr_end = bundle["tr_end"]
    max_idx = bundle["max_idx"]

    tr_m = sim_exit_xau(arrs, hm, atr, bar_mins, sigs, spec, 0.010, 0, tr_end, ex_cfg)
    oo_m = sim_exit_xau(arrs, hm, atr, bar_mins, sigs, spec, 0.010, tr_end + 1, max_idx, ex_cfg)

    row = dict(extra)
    row.update({
        "SigCnt": len(sigs),
        "TR_N": tr_m["N"],
        "TR_Win%": round(tr_m["Win%"], 2),
        "TR_Raw$": round(tr_m["Raw$"], 2),
        "TR_Net$": round(tr_m["Net$"], 2),
        "TR_PF": round(tr_m["PF"], 2),
        "TR_DD%": round(tr_m["MaxDD%"], 2),
        "OOS_N": oo_m["N"],
        "OOS_Win%": round(oo_m["Win%"], 2),
        "OOS_Raw$": round(oo_m["Raw$"], 2),
        "OOS_Net$": round(oo_m["Net$"], 2),
        "OOS_PF": round(oo_m["PF"], 2),
        "OOS_DD%": round(oo_m["MaxDD%"], 2),
        "ALL_Raw$": round(tr_m["Raw$"] + oo_m["Raw$"], 2),
        "ALL_Net$": round(tr_m["Net$"] + oo_m["Net$"], 2),
        "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
    })
    return row


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    tf_frames = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h1_df = load_xau_h1_bias(DEFAULT_DATA_DIR)

    bundles: Dict[str, dict] = {
        "M5": prepare_tf_bundle("M5", 5, tf_frames["M5"], h1_df),
        "M15": prepare_tf_bundle("M15", 15, tf_frames["M15"], h1_df),
    }

    for tf_name in ("M5", "M15"):
        b = bundles[tf_name]
        print(f"[{tf_name}] bars={len(b['df']):,}, evs_12b={len(b['evs_12b']):,}, evs_6b={len(b['evs_6b']):,}")

    # Section 1: M5 Ablation Ladder
    sec1_rows: List[dict] = []
    m5_b = bundles["M5"]
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for tier_cfg in TIER_CFGS:
            for var_name, use_6b, use_m1a, use_g1, ny_only, use_h1, be_rr in ABLATION_MODES:
                evs = m5_b["evs_6b"] if use_6b else m5_b["evs_12b"]
                sigs = build_v93_signals(
                    evs,
                    m5_b["arrs"],
                    m5_b["hm"],
                    m5_b["h1_bias"],
                    m5_b["recent_bull_clx"],
                    m5_b["recent_bear_clx"],
                    tier_cfg,
                    use_m1a=use_m1a,
                    use_g1=use_g1,
                    ny_only=ny_only,
                    use_h1_nocnt=use_h1,
                )
                ex_cfg = make_exit_cfg(cap_mode, rr, be_rr)
                sec1_rows.append(eval_split_row(m5_b, xau_spec, sigs, ex_cfg, {
                    "Mode": mode_lbl,
                    "Tier": tier_cfg,
                    "Variant": var_name,
                }))

    sec1_df = pd.DataFrame(sec1_rows)

    # Parity check against V8.4 M5 EOD_ONLY_RR20 T1_ONLY
    p_row = sec1_df[(sec1_df["Mode"] == "EOD_ONLY_RR20") & (sec1_df["Tier"] == "T1_ONLY") & (sec1_df["Variant"] == "A0_V84_BASE")].iloc[0]
    print(f"[PARITY A0_V84_BASE M5 EOD T1_ONLY] TR_Net=${p_row['TR_Net$']:.2f}, OOS_Net=${p_row['OOS_Net$']:.2f}, ALL_Net=${p_row['ALL_Net$']:.2f}")

    # Section 2: Direct M5 vs M15 Current-Pine Comparison
    sec2_rows: List[dict] = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for tier_cfg in TIER_CFGS:
            for var_name, use_6b, use_m1a, use_g1, ny_only, use_h1, be_rr in ABLATION_MODES:
                if var_name not in COMPARE_VARIANTS:
                    continue
                for tf_name in ("M5", "M15"):
                    b = bundles[tf_name]
                    evs = b["evs_6b"] if use_6b else b["evs_12b"]
                    sigs = build_v93_signals(
                        evs,
                        b["arrs"],
                        b["hm"],
                        b["h1_bias"],
                        b["recent_bull_clx"],
                        b["recent_bear_clx"],
                        tier_cfg,
                        use_m1a=use_m1a,
                        use_g1=use_g1,
                        ny_only=ny_only,
                        use_h1_nocnt=use_h1,
                    )
                    ex_cfg = make_exit_cfg(cap_mode, rr, be_rr)
                    sec2_rows.append(eval_split_row(b, xau_spec, sigs, ex_cfg, {
                        "Mode": mode_lbl,
                        "Tier": tier_cfg,
                        "Variant": var_name,
                        "TF": tf_name,
                    }))

    sec2_df = pd.DataFrame(sec2_rows)

    # Section 3: Yearly Breakdown (2020-2026)
    yr_specs = [
        ("M5",  "T1_ONLY", "A3_CURR_PINE",    True,  True,  True,  False, False, None),
        ("M5",  "T1_ONLY", "A4_CURR_NY_ONLY", True,  True,  True,  True,  False, None),
        ("M5",  "T1_T2",   "A3_CURR_PINE",    True,  True,  True,  False, False, None),
        ("M15", "T1_ONLY", "A3_CURR_PINE",    True,  True,  True,  False, False, None),
        ("M15", "T1_T2",   "A3_CURR_PINE",    True,  True,  True,  False, False, None),
    ]
    sec3_rows: List[dict] = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for tf_name, tier_cfg, var_name, use_6b, use_m1a, use_g1, ny_only, use_h1, be_rr in yr_specs:
            b = bundles[tf_name]
            evs = b["evs_6b"] if use_6b else b["evs_12b"]
            sigs = build_v93_signals(
                evs,
                b["arrs"],
                b["hm"],
                b["h1_bias"],
                b["recent_bull_clx"],
                b["recent_bear_clx"],
                tier_cfg,
                use_m1a=use_m1a,
                use_g1=use_g1,
                ny_only=ny_only,
                use_h1_nocnt=use_h1,
            )
            ex_cfg = make_exit_cfg(cap_mode, rr, be_rr)
            uniq_years = sorted(int(y) for y in np.unique(b["years"]) if y >= 2020)
            for yr in uniq_years:
                idxs = np.where(b["years"] == yr)[0]
                if len(idxs) == 0:
                    continue
                s_bar, e_bar = int(idxs[0]), int(idxs[-1])
                ym = sim_exit_xau(b["arrs"], b["hm"], b["atr"], b["bar_mins"], sigs, xau_spec, 0.010, s_bar, e_bar, ex_cfg)
                sec3_rows.append({
                    "Mode": mode_lbl,
                    "TF": tf_name,
                    "Tier": tier_cfg,
                    "Variant": var_name,
                    "Year": yr,
                    "N": ym["N"],
                    "Win%": round(ym["Win%"], 2),
                    "Raw$": round(ym["Raw$"], 2),
                    "Net$": round(ym["Net$"], 2),
                    "PF": round(ym["PF"], 2),
                    "MaxDD%": round(ym["MaxDD%"], 2),
                })

    sec3_df = pd.DataFrame(sec3_rows)

    lines = [
        "<!-- Tarih / Saat: 2026-12-13 03:12 (+03:00) -->",
        "# `V9.3` `XAUUSD M5` vs `M15` Güncel `V4 Flex` (`M1a Q60` + `G1` + `6-Bar SL`) Backtest Raporu",
        "",
        "> **Kurallar:** Sıfır lookahead, yalnızca `XAUUSD`, `%1.00` dinamik risk, gerçek tarihsel spread + broker kayması + `$7/lot` ECN komisyonu (`Raw$` + `Net$` birlikte). `TRAIN <= 2023-12-31`, `BLIND OOS >= 2024-01-01`.",
        "",
        f"**Parity Kontrolü (`A0_V84_BASE` · `M5 EOD_ONLY_RR20 T1_ONLY`):** `TR_Net = ${p_row['TR_Net$']:.2f}`, `OOS_Net = ${p_row['OOS_Net$']:.2f}`, `ALL_Net = ${p_row['ALL_Net$']:.2f}`.",
        "",
        "## 1. Bölüm — `XAUUSD M5` Ablasyon Merdiveni (`A0` → `A7`)",
        df_to_md(sec1_df),
        "",
        "## 2. Bölüm — Doğrudan `M5` vs `M15` Güncel `V4 Flex` Karşılaştırması",
        df_to_md(sec2_df),
        "",
        "## 3. Bölüm — Yıllık Dağılım (`2020–2026`)",
        df_to_md(sec3_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote report to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
