# Tarih / Saat: 2026-12-03 17:01 (+03:00)
"""
XAUUSD MTF 1H FVG/OB POI -> LTF Body-Close CHoCH/BOS Strategy Backtest (V7.1)

Tests the newly requested strategy strictly on XAUUSD (M5 & M15, 2021-2026,
TRAIN <= 2023-12-31 vs BLIND OOS 2024-2026, $0 Raw + $7/lot ECN, 0.5% risk = $50):
  1. Causal 1H FVG (3-bar imbalance) & 1H OB (5-bar BOS displacement prior opposing candle)
  2. Invalidation when price closes/passes through zone (bull close < bot, bear close > top)
  3. LTF tap of active 1H zone -> within <= 12 bars body-close (never wick!) CHoCH/BOS breakout
  4. Market entry on breakout close (`CONFIRM_CLOSE`), SL anchored below/above recent swing+POI + k*ATR
  5. Compares PURE_SPEC vs WITH_4H_STRICT / WITH_4H_NOCOUNT / WITH_IND_1.5R / HYBRID overlays
  6. Direct benchmark against v70 XAU champion (IND_GUARD_1.5R + FVG_EDGE + RR30_NOBE = +$2,106.52 Net)
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    compute_wilder_atr,
    df_to_md,
)
from v62_swing_h1_research import AssetSpec, discover_assets  # noqa: E402
from v68_unified_v36_research import (  # noqa: E402
    MT5_PROFILE,
    V36Signal,
    calc_stats,
    simulate_unified,
)
from v69_nq_xau_htf_bias_research import (  # noqa: E402
    _bias_val,
    _relation,
    load_nq_xau_ltf_htf,
)

REPORT_PATH = SCRIPT_DIR / "v71_xau_htf_poi_choch_report.md"

V70_BENCHMARK = {
    "Best_NoCounter (M15 LON+NY FVG_EDGE RR30 IND_1.5R)": ("TRAIN +$735.64 Net (PF 1.20)", "OOS +$1,370.88 Net (PF 1.33)", "+$2,106.52"),
    "Best_StrictHTF (M15 LON+NY FVG_EDGE RR25 IND_1.5R)": ("TRAIN +$602.91 Net (PF 1.25)", "OOS +$993.29 Net (PF 1.37)", "+$1,596.20"),
}


@dataclass
class H1Zone:
    avail_ns: int
    direction: int  # +1 bull, -1 bear
    kind: str       # FVG | OB
    top: float
    bot: float


@dataclass
class V71Candidate:
    sig: V36Signal
    kind: str         # FVG | OB
    hm: int
    rel_4h: str
    magnet_dist_r: float


def build_h1_zones(data_dir: Path, ob_bos_len: int = 5) -> List[H1Zone]:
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
    n = len(h1)
    for k in range(max(ob_bos_len + 2, 16), n):
        a = atr[k]
        if np.isnan(a) or a <= 0:
            continue
        tns = int(close_ns[k])

        # 1H FVG (3-candle imbalance confirmed when bar k closes)
        bull_gap = l[k] - h[k - 2]
        if bull_gap >= 0.20 * a and c[k - 1] > o[k - 1]:
            zones.append(H1Zone(tns, 1, "FVG", float(l[k]), float(h[k - 2])))
        bear_gap = l[k - 2] - h[k]
        if bear_gap >= 0.20 * a and c[k - 1] < o[k - 1]:
            zones.append(H1Zone(tns, -1, "FVG", float(l[k - 2]), float(h[k])))

        # 1H OB (displacement close breaking prior 5-bar H1 swing -> last opposing candle)
        prev_hi = float(np.max(h[k - ob_bos_len : k]))
        prev_lo = float(np.min(l[k - ob_bos_len : k]))
        if c[k] > prev_hi and (c[k] - o[k]) >= 0.50 * a:
            for j in range(k - 1, max(-1, k - 4), -1):
                if c[j] < o[j]:
                    zones.append(H1Zone(tns, 1, "OB", float(h[j]), float(l[j])))
                    break
        if c[k] < prev_lo and (o[k] - c[k]) >= 0.50 * a:
            for j in range(k - 1, max(-1, k - 4), -1):
                if c[j] > o[j]:
                    zones.append(H1Zone(tns, -1, "OB", float(h[j]), float(l[j])))
                    break

    zones.sort(key=lambda z: z.avail_ns)
    return zones


def detect_v71_candidates(
    df: pd.DataFrame,
    h1_zones: List[H1Zone],
    swing_len: int,
    sl_atr_mult: float,
    max_wait_bars: int = 12,
    max_sl_pct: float = 0.015,
) -> List[V71Candidate]:
    n = len(df)
    t_ns = df["time"].astype("int64").values
    times = df["time"].values
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    atr = df["atr14"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e20 = df["h4_e20"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)

    dt_idx = pd.DatetimeIndex(df["time"])
    wd = dt_idx.weekday.values
    hm_arr = (dt_idx.hour.values * 60 + dt_idx.minute.values).astype(np.int32)
    dates = dt_idx.date

    # Vectorized causal LTF pivot confirmation at bar i (pivot at i - swing_len)
    win = 2 * swing_len + 1
    hw = sliding_window_view(h, win)
    lw = sliding_window_view(l, win)
    ph_mask = np.all(hw[:, :swing_len] < hw[:, swing_len : swing_len + 1], axis=1) & np.all(
        hw[:, swing_len + 1 :] <= hw[:, swing_len : swing_len + 1], axis=1
    )
    pl_mask = np.all(lw[:, :swing_len] > lw[:, swing_len : swing_len + 1], axis=1) & np.all(
        lw[:, swing_len + 1 :] >= lw[:, swing_len : swing_len + 1], axis=1
    )
    swg_win_lo = pd.Series(l).rolling(win + 2).min().values
    swg_win_hi = pd.Series(h).rolling(win + 2).max().values

    active_bull_fvg: List[H1Zone] = []
    active_bull_ob: List[H1Zone] = []
    active_bear_fvg: List[H1Zone] = []
    active_bear_ob: List[H1Zone] = []
    z_idx = 0
    nz = len(h1_zones)

    last_swg_hi, last_swg_lo = np.nan, np.nan
    hi_broken, lo_broken = True, True
    ltf_trend = 0

    tap_bar = {("FVG", 1): -999, ("OB", 1): -999, ("FVG", -1): -999, ("OB", -1): -999}
    tap_ext = {("FVG", 1): np.nan, ("OB", 1): np.nan, ("FVG", -1): np.nan, ("OB", -1): np.nan}

    cur_date = None
    day_hi, day_lo = np.nan, np.nan
    cands: List[V71Candidate] = []

    for i in range(max(20, win + 2), n - 2):
        ti = int(t_ns[i])
        while z_idx < nz and h1_zones[z_idx].avail_ns <= ti:
            z = h1_zones[z_idx]
            if z.direction == 1:
                lst = active_bull_fvg if z.kind == "FVG" else active_bull_ob
                lst.append(z)
                if len(lst) > 10:
                    lst.pop(0)
            else:
                lst = active_bear_fvg if z.kind == "FVG" else active_bear_ob
                lst.append(z)
                if len(lst) > 10:
                    lst.pop(0)
            z_idx += 1

        d = dates[i]
        if d != cur_date:
            cur_date = d
            day_hi, day_lo = h[i], l[i]
        else:
            day_hi = max(day_hi, h[i])
            day_lo = min(day_lo, l[i])

        # Invalidate passed 1H zones (close completely beyond zone) and detect taps
        ci, hi_i, lo_i = c[i], h[i], l[i]

        for kind, lst in (("FVG", active_bull_fvg), ("OB", active_bull_ob)):
            kept = []
            tapped_bot = np.nan
            for z in lst:
                if ci < z.bot:
                    continue
                kept.append(z)
                if lo_i <= z.top and hi_i >= z.bot:
                    tapped_bot = z.bot if np.isnan(tapped_bot) else min(tapped_bot, z.bot)
            lst[:] = kept
            if not np.isnan(tapped_bot):
                tap_bar[(kind, 1)] = i
                tap_ext[(kind, 1)] = tapped_bot

        for kind, lst in (("FVG", active_bear_fvg), ("OB", active_bear_ob)):
            kept = []
            tapped_top = np.nan
            for z in lst:
                if ci > z.top:
                    continue
                kept.append(z)
                if lo_i <= z.top and hi_i >= z.bot:
                    tapped_top = z.top if np.isnan(tapped_top) else max(tapped_top, z.top)
            lst[:] = kept
            if not np.isnan(tapped_top):
                tap_bar[(kind, -1)] = i
                tap_ext[(kind, -1)] = tapped_top

        # Update causal LTF confirmed pivots
        w_pos = i - 2 * swing_len
        if ph_mask[w_pos]:
            last_swg_hi = h[i - swing_len]
            hi_broken = False
        if pl_mask[w_pos]:
            last_swg_lo = l[i - swing_len]
            lo_broken = False

        # Body-close only CHoCH / BOS check (`close`, never wick!)
        bull_brk = (not hi_broken) and (not np.isnan(last_swg_hi)) and (ci > last_swg_hi)
        bear_brk = (not lo_broken) and (not np.isnan(last_swg_lo)) and (ci < last_swg_lo)
        if bull_brk:
            hi_broken = True
            ltf_trend = 1
        if bear_brk:
            lo_broken = True
            ltf_trend = -1

        if wd[i] >= 5:
            continue
        a = atr[i]
        if a <= 0 or np.isnan(a):
            continue
        if not bull_brk and not bear_brk:
            continue

        hm = int(hm_arr[i])
        h4_b = _bias_val(h4_c[i], h4_e20[i], h4_e50[i])
        pdl_untouched = day_lo > pdl[i]
        pdh_untouched = day_hi < pdh[i]

        if bull_brk:
            for kind in ("FVG", "OB"):
                tb = tap_bar[(kind, 1)]
                if 0 <= (i - tb) <= max_wait_bars:
                    te = tap_ext[(kind, 1)]
                    sw_lo = float(swg_win_lo[i])
                    anchor = min(sw_lo, te) if not np.isnan(te) else sw_lo
                    sl_px = anchor - sl_atr_mult * a
                    risk_dist = ci - sl_px
                    if risk_dist >= 0.50 * a and ci > 0 and (risk_dist / ci) <= max_sl_pct:
                        untouched = bool(pdl_untouched and pdl[i] < sl_px)
                        mag_r = float((sl_px - pdl[i]) / risk_dist) if untouched else float("inf")
                        cands.append(V71Candidate(
                            sig=V36Signal(i, pd.Timestamp(times[i]), 1, ci, ci, sl_px),
                            kind=kind,
                            hm=hm,
                            rel_4h=_relation(1, h4_b),
                            magnet_dist_r=mag_r,
                        ))
        if bear_brk:
            for kind in ("FVG", "OB"):
                tb = tap_bar[(kind, -1)]
                if 0 <= (i - tb) <= max_wait_bars:
                    te = tap_ext[(kind, -1)]
                    sw_hi = float(swg_win_hi[i])
                    anchor = max(sw_hi, te) if not np.isnan(te) else sw_hi
                    sl_px = anchor + sl_atr_mult * a
                    risk_dist = sl_px - ci
                    if risk_dist >= 0.50 * a and ci > 0 and (risk_dist / ci) <= max_sl_pct:
                        untouched = bool(pdh_untouched and pdh[i] > sl_px)
                        mag_r = float((pdh[i] - sl_px) / risk_dist) if untouched else float("inf")
                        cands.append(V71Candidate(
                            sig=V36Signal(i, pd.Timestamp(times[i]), -1, ci, ci, sl_px),
                            kind=kind,
                            hm=hm,
                            rel_4h=_relation(-1, h4_b),
                            magnet_dist_r=mag_r,
                        ))

    return cands


def in_session(hm: int, sess_name: str) -> bool:
    if sess_name == "UTC_07_17":
        return 9 * 60 <= hm < 19 * 60
    if sess_name == "MT5_07_17":
        return 7 * 60 <= hm < 17 * 60
    # LON+NY (matching v68-v70)
    return (MT5_PROFILE.lon_win[0] <= hm < MT5_PROFILE.lon_win[1]) or (
        MT5_PROFILE.ny_win[0] <= hm < MT5_PROFILE.ny_win[1]
    )


def filter_cands(
    cands: List[V71Candidate],
    sess_name: str,
    zone_mode: str,
    overlay: str,
) -> List[V36Signal]:
    kinds = ("FVG",) if zone_mode == "FVG_ONLY" else (("OB",) if zone_mode == "OB_ONLY" else ("FVG", "OB"))
    rels = (
        ("ALIGNED",)
        if overlay == "WITH_4H_STRICT"
        else (("ALIGNED", "FLAT") if overlay in ("WITH_4H_NOCOUNT", "HYBRID_4H_NOCOUNT_IND15") else ("ALIGNED", "FLAT", "COUNTER"))
    )
    use_ind = overlay in ("WITH_IND_1.5R", "HYBRID_4H_NOCOUNT_IND15")

    out: List[V36Signal] = []
    seen_bar_dir = set()
    for c in cands:
        if c.kind not in kinds:
            continue
        if not in_session(c.hm, sess_name):
            continue
        if c.rel_4h not in rels:
            continue
        if use_ind and c.magnet_dist_r <= 1.5:
            continue
        key = (c.sig.bar, c.sig.direction)
        if key in seen_bar_dir:
            continue
        seen_bar_dir.add(key)
        out.append(c.sig)
    return out


def main() -> int:
    all_specs = discover_assets(DEFAULT_DATA_DIR)
    xau_spec = all_specs["XAUUSD"]
    h1_zones = build_h1_zones(DEFAULT_DATA_DIR, ob_bos_len=5)
    print(f"[H1 ZONES] built {len(h1_zones):,} zones (FVG={sum(1 for z in h1_zones if z.kind=='FVG'):,}, OB={sum(1 for z in h1_zones if z.kind=='OB'):,})")

    tfs = ["M5", "M15"]
    swing_lens = [3, 5]
    sl_mults = [0.3, 0.5]
    sessions = ["UTC_07_17", "LON+NY"]
    zone_modes = ["FVG_ONLY", "OB_ONLY", "FVG_OR_OB"]
    overlays = ["PURE_SPEC", "WITH_4H_STRICT", "WITH_4H_NOCOUNT", "WITH_IND_1.5R", "HYBRID_4H_NOCOUNT_IND15"]
    exits = ["RR20_NOBE", "RR25_NOBE", "RR30_NOBE", "PARTIAL_2R_3R"]

    rows: List[dict] = []
    for ltf in tfs:
        df = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, ltf)
        assert df is not None and not df.empty
        print(f"[LOAD] XAUUSD {ltf}: {len(df):,} bars ({df['time'].iloc[0]} -> {df['time'].iloc[-1]})")

        for sw in swing_lens:
            for slm in sl_mults:
                cands = detect_v71_candidates(df, h1_zones, swing_len=sw, sl_atr_mult=slm)
                print(f"  [XAU {ltf} sw={sw} sl={slm}] raw candidates={len(cands)}")
                for sess in sessions:
                    for zm in zone_modes:
                        for ov in overlays:
                            sigs = filter_cands(cands, sess, zm, ov)
                            if len(sigs) < 20:
                                continue
                            for xm in exits:
                                tr_df = simulate_unified(df, sigs, "CONFIRM_CLOSE", xm, False, xau_spec)
                                tr_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "TRAIN"])
                                oo_m = calc_stats(tr_df if tr_df.empty else tr_df[tr_df["split"] == "BLIND_OOS"])
                                rows.append({
                                    "TF": ltf, "Swing": sw, "SL_ATR": slm,
                                    "Session": sess, "Zone": zm, "Overlay": ov, "Exit": xm,
                                    "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"],
                                    "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                                    "TR_PF": tr_m["PF"], "TR_DD%": tr_m["DD%"],
                                    "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"],
                                    "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                                    "OOS_PF": oo_m["PF"], "OOS_DD%": oo_m["DD%"],
                                    "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                                })

    res_df = pd.DataFrame(rows)

    # Summary by Overlay
    ov_rows: List[dict] = []
    for ov, grp in res_df.groupby("Overlay"):
        dual_ok = int(((grp["TR_N"] >= 15) & (grp["OOS_N"] >= 15) & (grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0)).sum())
        ov_rows.append({
            "Overlay": ov, "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()), "Avg_TR_Raw$": float(grp["TR_Raw$"].mean()), "Avg_TR_Net$": float(grp["TR_Net$"].mean()), "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()), "Avg_OOS_Raw$": float(grp["OOS_Raw$"].mean()), "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()), "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()), "Dual_Pos": dual_ok,
        })
    ov_df = pd.DataFrame(ov_rows).sort_values("Avg_ALL_Net$", ascending=False)

    # Summary by Zone Mode
    zm_rows: List[dict] = []
    for zm, grp in res_df.groupby("Zone"):
        dual_ok = int(((grp["TR_N"] >= 15) & (grp["OOS_N"] >= 15) & (grp["TR_Net$"] > 0) & (grp["OOS_Net$"] > 0)).sum())
        zm_rows.append({
            "Zone": zm, "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()), "Avg_TR_Net$": float(grp["TR_Net$"].mean()), "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()), "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()), "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()), "Dual_Pos": dual_ok,
        })
    zm_df = pd.DataFrame(zm_rows).sort_values("Avg_ALL_Net$", ascending=False)

    pure_df = res_df[res_df["Overlay"] == "PURE_SPEC"].sort_values("ALL_Net$", ascending=False).head(15)
    top_df = res_df[(res_df["TR_N"] >= 15) & (res_df["OOS_N"] >= 15)].sort_values("ALL_Net$", ascending=False).head(20)
    dual_df = res_df[(res_df["TR_N"] >= 15) & (res_df["OOS_N"] >= 15) & (res_df["TR_Net$"] > 0) & (res_df["OOS_Net$"] > 0)].sort_values("ALL_Net$", ascending=False)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` MTF `1H` FVG/OB + LTF Gövde Kapanışlı `CHoCH/BOS` Strateji Raporu (`V7.1`)",
        "",
        "## 1. Benchmark vs `V7.0` (`XAUUSD` Mevcut Şampiyon)",
        "- **`V7.0` Şampiyon (`M15 LON+NY FVG_EDGE RR30 IND_GUARD_1.5R`):** `TRAIN +$735.64 Net (PF 1.20)` → `BLIND OOS +$1,370.88 Net (PF 1.33)` = **`+$2,106.52 Net`**.",
        "- **`V7.0` Strict HTF (`M15 LON+NY FVG_EDGE RR25 IND_GUARD_1.5R`):** `TRAIN +$602.91 Net (PF 1.25)` → `BLIND OOS +$993.29 Net (PF 1.37)` = **`+$1,596.20 Net`**.",
        "- **`V7.1` Yeni Strateji:** `1H` FVG/OB POI teması → `12` bar içinde LTF gövde kapanışlı (`close`) CHoCH/BOS kırılımında market girişi + `%0.5` risk (`$50`) + spread + kayma + `$7/lot` ECN.",
        "",
        "## 2. Overlay Kıyaslaması (`PURE_SPEC` vs `4H Bias` & `Inducement Guard`)",
        df_to_md(ov_df),
        "",
        "## 3. Bölge Modu Kıyaslaması (`FVG_ONLY` vs `OB_ONLY` vs `FVG_OR_OB`)",
        df_to_md(zm_df),
        "",
        "## 4. Saf Prompt Stratejisi (`PURE_SPEC`) En İyi 15 Sonuç",
        df_to_md(pure_df),
        "",
        "## 5. Hem `TRAIN > $0` Hem `BLIND OOS > $0` Geçen Tüm `V7.1` Konfigürasyonları",
        df_to_md(dual_df.head(25)) if not dual_df.empty else "_Hiçbir V7.1 konfigürasyonu hem TRAIN hem BLIND OOS'te net artı kalamadı._",
        "",
        "## 6. Tüm `V7.1` Testleri İlk 20 (`ALL_Net$`)",
        df_to_md(top_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== OVERLAY SUMMARY (V7.1) ===")
    print(ov_df.to_string(index=False))
    print("\n=== ZONE MODE SUMMARY (V7.1) ===")
    print(zm_df.to_string(index=False))
    print(f"\nDual-Positive V7.1 configs: {len(dual_df)}")
    if not dual_df.empty:
        print(dual_df[["TF", "Swing", "SL_ATR", "Session", "Zone", "Overlay", "Exit", "TR_N", "TR_Raw$", "TR_Net$", "TR_PF", "OOS_N", "OOS_Raw$", "OOS_Net$", "OOS_PF", "ALL_Net$"]].head(12).to_string(index=False))
    print("\n=== TOP 10 PURE_SPEC (Exact Prompt Strategy) ===")
    print(pure_df[["TF", "Swing", "SL_ATR", "Session", "Zone", "Exit", "TR_N", "TR_Raw$", "TR_Net$", "TR_PF", "OOS_N", "OOS_Raw$", "OOS_Net$", "OOS_PF", "ALL_Net$"]].head(10).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
