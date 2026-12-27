# Tarih / Saat: 2026-12-10 18:06 (+03:00)
"""
V8.7 DXY <-> XAUUSD Inverse Correlation & Filter Ablation (XAUUSD M15 & M30)
Zero lookahead, zero paid APIs, %1.0 dynamic risk, $7/lot ECN + historical spread + slippage.

Builds a strictly causal DXY Basket Proxy from local EURUSD (57.6% DXY weight)
and GBPUSD (11.9% DXY weight) H4/D1 bars: dxy_px = EURUSD^(-0.8288) * GBPUSD^(-0.1712)
(or native DXY/USDX CSV if present), checks empirical Pearson r across TRAIN vs BLIND OOS,
and tests 5 DXY filter modes across T1_T2, T1_T2_T3, and T1_T2_T3_T4.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR, OOS_START, TRAIN_END, df_to_md  # noqa: E402
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import MT5_PROFILE  # noqa: E402
from v69_nq_xau_htf_bias_research import _bias_val  # noqa: E402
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

REPORT_PATH = SCRIPT_DIR / "v87_dxy_xau_report.md"


def _read_ohlc(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"], format="%Y.%m.%d %H:%M")
    return df.sort_values("time").drop_duplicates("time").reset_index(drop=True)


def load_dxy_proxy_features(data_dir: Path) -> Tuple[pd.DataFrame, pd.DataFrame, str]:
    """Returns strictly closed (h4_feat, d1_feat, source_label)."""
    for cand in ("DXY", "USDX", "DX"):
        h4_c = data_dir / f"{cand}_H4.csv"
        d1_c = data_dir / f"{cand}_D1.csv"
        if h4_c.exists() and d1_c.exists():
            h4 = _read_ohlc(h4_c)
            d1 = _read_ohlc(d1_c)
            src_lbl = f"Native {cand}"
            break
    else:
        eur_h4 = _read_ohlc(data_dir / "EURUSD_H4.csv")[["time", "close"]].rename(columns={"close": "eur"})
        gbp_h4 = _read_ohlc(data_dir / "GBPUSD_H4.csv")[["time", "close"]].rename(columns={"close": "gbp"})
        h4 = pd.merge(eur_h4, gbp_h4, on="time", how="inner")
        h4["close"] = (h4["eur"] ** -0.8288) * (h4["gbp"] ** -0.1712)

        eur_d1 = _read_ohlc(data_dir / "EURUSD_D1.csv")[["time", "close"]].rename(columns={"close": "eur"})
        gbp_d1 = _read_ohlc(data_dir / "GBPUSD_D1.csv")[["time", "close"]].rename(columns={"close": "gbp"})
        d1 = pd.merge(eur_d1, gbp_d1, on="time", how="inner")
        d1["close"] = (d1["eur"] ** -0.8288) * (d1["gbp"] ** -0.1712)
        src_lbl = "DXY Proxy (EURUSD 57.6% + GBPUSD 11.9% re-normalized basket)"

    h4["dxy_h4_e20"] = h4["close"].ewm(span=20, adjust=False).mean()
    h4["dxy_h4_e50"] = h4["close"].ewm(span=50, adjust=False).mean()
    h4["dxy_h4_bias"] = [
        _bias_val(float(c), float(e20), float(e50))
        for c, e20, e50 in zip(h4["close"], h4["dxy_h4_e20"], h4["dxy_h4_e50"])
    ]
    h4["dxy_h4_ret"] = h4["close"].pct_change()
    h4["dxy_h4_close_time"] = h4["time"] + pd.Timedelta(hours=4)
    h4_feat = h4[["dxy_h4_close_time", "time", "close", "dxy_h4_bias", "dxy_h4_ret"]].dropna().reset_index(drop=True)

    d1["dxy_d1_e20"] = d1["close"].ewm(span=20, adjust=False).mean()
    d1["dxy_d1_e50"] = d1["close"].ewm(span=50, adjust=False).mean()
    d1["dxy_d1_bias"] = [
        _bias_val(float(c), float(e20), float(e50))
        for c, e20, e50 in zip(d1["close"], d1["dxy_d1_e20"], d1["dxy_d1_e50"])
    ]
    d1["dxy_d1_ret"] = d1["close"].pct_change()
    d1["dxy_d1_close_time"] = d1["time"] + pd.Timedelta(days=1)
    d1_feat = d1[["dxy_d1_close_time", "time", "close", "dxy_d1_bias", "dxy_d1_ret"]].dropna().reset_index(drop=True)

    return h4_feat, d1_feat, src_lbl


def compute_empirical_corr(data_dir: Path, h4_feat: pd.DataFrame, d1_feat: pd.DataFrame) -> pd.DataFrame:
    xau_h4 = _read_ohlc(data_dir / "XAUUSD_H4.csv")[["time", "close"]].rename(columns={"close": "xau"})
    xau_d1 = _read_ohlc(data_dir / "XAUUSD_D1.csv")[["time", "close"]].rename(columns={"close": "xau"})
    xau_h4["xau_ret"] = xau_h4["xau"].pct_change()
    xau_d1["xau_ret"] = xau_d1["xau"].pct_change()

    m_h4 = pd.merge(xau_h4, h4_feat[["time", "dxy_h4_ret", "dxy_h4_bias"]], on="time", how="inner").dropna()
    m_d1 = pd.merge(xau_d1, d1_feat[["time", "dxy_d1_ret", "dxy_d1_bias"]], on="time", how="inner").dropna()

    rows = []
    for tf, dfm, rcol, bcol in [("H4", m_h4, "dxy_h4_ret", "dxy_h4_bias"), ("D1", m_d1, "dxy_d1_ret", "dxy_d1_bias")]:
        tr = dfm[(dfm["time"] >= pd.Timestamp("2021-01-01")) & (dfm["time"] <= TRAIN_END)]
        oo = dfm[dfm["time"] >= OOS_START]
        for period, sub in [("TRAIN (2021-2023)", tr), ("BLIND OOS (2024-2026)", oo), ("FULL (2021-2026)", dfm[dfm["time"] >= pd.Timestamp("2021-01-01")])]:
            corr = float(sub["xau_ret"].corr(sub[rcol]))
            bull_pct = float((sub[bcol] == 1).mean() * 100.0)
            bear_pct = float((sub[bcol] == -1).mean() * 100.0)
            flat_pct = float((sub[bcol] == 0).mean() * 100.0)
            rows.append({
                "Timeframe": tf, "Period": period, "Bars": len(sub),
                "Pearson_r(XAU,DXY)": round(corr, 4),
                "DXY_Bull%": round(bull_pct, 1),
                "DXY_Bear%": round(bear_pct, 1),
                "DXY_Flat%": round(flat_pct, 1),
            })
    return pd.DataFrame(rows)


def _dxy_allows(dxy_mode: str, tier: int, direction: int, h4_b: int, d1_b: int) -> bool:
    if dxy_mode == "B0_NO_DXY":
        return True
    if dxy_mode == "D1_H4_STRICT_INV":
        return (h4_b == -1) if direction == 1 else (h4_b == 1)
    if dxy_mode == "D2_H4_NOCNT_INV":
        return (h4_b != 1) if direction == 1 else (h4_b != -1)
    if dxy_mode == "D3_D1_NOCNT_INV":
        return (d1_b != 1) if direction == 1 else (d1_b != -1)
    if dxy_mode == "D4_T3T4_ONLY_NOCNT":
        if tier in (1, 2):
            return True
        return (h4_b != 1) if direction == 1 else (h4_b != -1)
    if dxy_mode == "D5_H4_ALIGN_DIAG":
        return (h4_b != -1) if direction == 1 else (h4_b != 1)
    raise ValueError(f"Unknown dxy_mode: {dxy_mode}")


def build_dxy_combo(
    events: List[FlexTierEvent],
    dxy_h4: np.ndarray,
    dxy_d1: np.ndarray,
    cfg_name: str,
    dxy_mode: str,
    fvg_wait_bars: int = 2,
) -> List[SimSignal]:
    out: List[SimSignal] = []
    seen = set()
    use_t3 = cfg_name in ("T1_T2_T3", "T1_T2_T3_T4")
    use_t4 = (cfg_name == "T1_T2_T3_T4")

    for ev in events:
        key = (ev.direction, ev.swp_bar)
        if key in seen or ev.rel_4h == "COUNTER" or not ev.in_sess:
            continue

        tier = 0
        req: Optional[float] = None
        slp = ev.sl_px

        if ev.rel_4h == "ALIGNED" and ev.has_fvg and ev.ind_dist_r > 1.5 and ev.entry_edge is not None:
            tier = 1 if ev.has_ob else 2
            req, slp = ev.entry_edge, ev.sl_px
        elif use_t3 and ev.rel_4h == "ALIGNED" and (not ev.has_fvg) and ev.bars_since_mss >= fvg_wait_bars:
            g = _smart_limit_geom(ev)
            if g is not None and g[2] and _pd_ok(ev, g[0]):
                tier, req, slp = 3, g[0], g[1]
        elif use_t4 and ev.rel_4h == "FLAT" and (ev.has_fvg or ev.bars_since_mss >= fvg_wait_bars):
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
        if _dxy_allows(dxy_mode, tier, ev.direction, int(dxy_h4[ev.bar]), int(dxy_d1[ev.bar])):
            out.append(SimSignal(ev.bar, ev.direction, float(req), True, float(slp)))

    return out


DXY_MODES = [
    "B0_NO_DXY",
    "D1_H4_STRICT_INV",
    "D2_H4_NOCNT_INV",
    "D3_D1_NOCNT_INV",
    "D4_T3T4_ONLY_NOCNT",
    "D5_H4_ALIGN_DIAG",
]
TIER_CFGS = ["T1_T2", "T1_T2_T3", "T1_T2_T3_T4"]


def eval_tf(tf_name: str, bar_mins: int, df: pd.DataFrame, h4_feat: pd.DataFrame, d1_feat: pd.DataFrame, spec: AssetSpec) -> pd.DataFrame:
    m = pd.merge_asof(df, h4_feat[["dxy_h4_close_time", "dxy_h4_bias"]], left_on="time", right_on="dxy_h4_close_time", direction="backward")
    m = pd.merge_asof(m, d1_feat[["dxy_d1_close_time", "dxy_d1_bias"]], left_on="time", right_on="dxy_d1_close_time", direction="backward")
    m["dxy_h4_bias"] = m["dxy_h4_bias"].fillna(0).astype(np.int32)
    m["dxy_d1_bias"] = m["dxy_d1_bias"].fillna(0).astype(np.int32)

    dxy_h4_arr = m["dxy_h4_bias"].values
    dxy_d1_arr = m["dxy_d1_bias"].values
    arrs = prep_sim_arrays(m)
    dt = pd.DatetimeIndex(m["time"])
    hm = (dt.hour.values * 60 + dt.minute.values).astype(np.int32)
    tr_end = int(np.where((m["time"] <= TRAIN_END).values)[0][-1])
    max_idx = len(m) - 1

    evs = detect_v4flex_events(m, MT5_PROFILE)

    rows = []
    for cap_mode, rr in [("EOD_ONLY", 2.0), ("UNLIMITED", 2.5)]:
        mode_lbl = f"{cap_mode}_RR{int(rr * 10)}"
        for cfg in TIER_CFGS:
            for dm in DXY_MODES:
                sigs = build_dxy_combo(evs, dxy_h4_arr, dxy_d1_arr, cfg, dm)
                tr_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, 0, tr_end)
                oo_m = sim_eod_xau(arrs, hm, bar_mins, sigs, rr, cap_mode, spec, 0.010, tr_end + 1, max_idx)
                rows.append({
                    "TF": tf_name, "Mode": mode_lbl, "Config": cfg, "DxyMode": dm,
                    "SigCnt": len(sigs),
                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"], "TR_PF": tr_m["PF"], "TR_DD%": tr_m["MaxDD%"],
                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"], "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["MaxDD%"],
                    "ALL_Raw$": tr_m["Raw$"] + oo_m["Raw$"],
                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                    "BothPos": bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0),
                })
    return pd.DataFrame(rows)


def compute_verdicts(df: pd.DataFrame) -> pd.DataFrame:
    v_rows = []
    for (tf, mode, cfg), grp in df.groupby(["TF", "Mode", "Config"]):
        by_d = grp.set_index("DxyMode")
        b = by_d.loc["B0_NO_DXY"]
        for dm in DXY_MODES[1:]:
            if dm == "D5_H4_ALIGN_DIAG":
                continue
            r = by_d.loc[dm]
            d_tr = r["TR_Net$"] - b["TR_Net$"]
            d_oo = r["OOS_Net$"] - b["OOS_Net$"]
            d_all = r["ALL_Net$"] - b["ALL_Net$"]
            d_dd = max(r["TR_DD%"], r["OOS_DD%"]) - max(b["TR_DD%"], b["OOS_DD%"])
            adopt = bool(r["BothPos"] and d_tr >= 0.0 and d_oo >= 0.0 and d_dd <= 1.0)
            v_rows.append({
                "TF": tf, "Mode": mode, "Config": cfg, "DxyMode": dm,
                "Base_ALL$": b["ALL_Net$"], "New_ALL$": r["ALL_Net$"],
                "dTR_Net$": d_tr, "dOOS_Net$": d_oo, "dALL_Net$": d_all,
                "dMaxDD%": d_dd, "BothPos": bool(r["BothPos"]),
                "Verdict": "ADOPT-CANDIDATE" if adopt else "REJECT",
            })
    return pd.DataFrame(v_rows)


def main() -> int:
    specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = specs["XAUUSD"]
    xau_tfs = load_xau_all_tfs(DEFAULT_DATA_DIR, xau_spec)
    h4_feat, d1_feat, src_lbl = load_dxy_proxy_features(DEFAULT_DATA_DIR)
    corr_df = compute_empirical_corr(DEFAULT_DATA_DIR, h4_feat, d1_feat)

    df_m15 = eval_tf("M15", 15, xau_tfs["M15"], h4_feat, d1_feat, xau_spec)
    df_m30 = eval_tf("M30", 30, xau_tfs["M30"], h4_feat, d1_feat, xau_spec)

    chk = df_m15[(df_m15["Mode"] == "EOD_ONLY_RR20") & (df_m15["Config"] == "T1_T2") & (df_m15["DxyMode"] == "B0_NO_DXY")].iloc[0]
    assert abs(chk["TR_Net$"] - 1715.83) <= 0.10 and abs(chk["OOS_Net$"] - 1055.45) <= 0.10, (
        f"Anchor mismatch: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}"
    )
    print(f"[ANCHOR OK] XAUUSD M15 B0_NO_DXY EOD T1_T2: TR={chk['TR_Net$']:.2f}, OOS={chk['OOS_Net$']:.2f}")

    all_df = pd.concat([df_m15, df_m30], ignore_index=True)
    verdicts_df = compute_verdicts(all_df)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V8.7` `DXY ↔ XAUUSD` Ters Korelasyon & Filtre Ablasyon Raporu (`M15` & `M30`)",
        "",
        f"> **Veri Kaynağı:** `{src_lbl}` (MT5 Demo `v6_data\\` içinde yerel `DXY` CSV olmadığı için nedensel `EURUSD + GBPUSD` DXY sepeti kullanılmıştır). `%1.0` dinamik risk, `$7/lot` ECN + gerçek spread + kayma.",
        "",
        "## 1. Ampirik Getiri Korelasyonu (`XAUUSD` vs `DXY Proxy`)",
        df_to_md(corr_df),
        "",
        "## 2. Karar Tablosu (`D1–D4` vs `B0_NO_DXY`)",
        df_to_md(verdicts_df),
        "",
        "## 3. `XAUUSD M15` (`LON+NY`)",
        df_to_md(df_m15),
        "",
        "## 4. `XAUUSD M30` (`LON+NY`)",
        df_to_md(df_m30),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== EMPIRICAL CORRELATION ===")
    print(corr_df.to_string(index=False))
    cands = verdicts_df[verdicts_df["Verdict"] == "ADOPT-CANDIDATE"]
    print("\n=== ADOPT-CANDIDATES ===")
    print(cands.to_string(index=False) if not cands.empty else "None passed strict both-split improvement rule.")
    print("\n=== XAUUSD M15 EOD RR2.0 SUMMARY ===")
    print(df_m15[df_m15["Mode"] == "EOD_ONLY_RR20"][["Config", "DxyMode", "TR_N", "TR_Net$", "TR_PF", "OOS_N", "OOS_Net$", "OOS_PF", "ALL_Net$", "BothPos"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
