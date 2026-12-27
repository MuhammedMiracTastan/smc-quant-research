# Tarih / Saat: 2026-12-03 17:41 (+03:00)
"""
XAUUSD $10,000 Pure (No-PropLock) 4H vs 4H + 1H Trend Alignment Backtest (V7.2b):
Evaluates pure unfiltered strategy performance on XAUUSD (1H FVG/OB -> LTF Body-Close CHoCH/BOS)
across 7 HTF alignment modes (including NO_HTF baseline, 1H-only, 4H-only, and 4H + 1H combined)
and 0.50% vs 1.00% dynamic equity risk with ZERO artificial daily/total Prop locks.

Strict Splits (each starting at fresh $10,000 equity):
  - TRAIN     : <= 2023-12-31
  - BLIND OOS : 2024-01-01 .. 2026-11-27
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import (  # noqa: E402
    DEFAULT_DATA_DIR,
    TRAIN_END,
    df_to_md,
)
from v62_swing_h1_research import discover_assets  # noqa: E402
from v68_unified_v36_research import V36Signal  # noqa: E402
from v69_nq_xau_htf_bias_research import load_nq_xau_ltf_htf  # noqa: E402
from v71_xau_htf_poi_choch_research import build_h1_zones, in_session  # noqa: E402
from v72_xau_prop_4h_1h_research import (  # noqa: E402
    V72Candidate,
    detect_v72_candidates,
    prep_sim_arrays,
    simulate_xau_prop,
)

REPORT_PATH = SCRIPT_DIR / "v72b_xau_nolock_4h_1h_report.md"

HTF_MODES_7: Dict[str, Callable[[str, str], bool]] = {
    "NO_HTF": lambda r4, r1: True,
    "H1_STRICT": lambda r4, r1: r1 == "ALIGNED",
    "H4_NOCOUNT": lambda r4, r1: r4 in ("ALIGNED", "FLAT"),
    "H4_STRICT": lambda r4, r1: r4 == "ALIGNED",
    "H4_AND_H1_STRICT": lambda r4, r1: r4 == "ALIGNED" and r1 == "ALIGNED",
    "H4_STRICT_H1_NOCOUNT": lambda r4, r1: r4 == "ALIGNED" and r1 in ("ALIGNED", "FLAT"),
    "H4_AND_H1_NOCOUNT": lambda r4, r1: r4 in ("ALIGNED", "FLAT") and r1 in ("ALIGNED", "FLAT"),
}


def filter_sigs_7(
    cands: List[V72Candidate], sess_name: str, zone_mode: str, htf_mode: str
) -> List[V36Signal]:
    kinds = ("FVG",) if zone_mode == "FVG_ONLY" else (("OB",) if zone_mode == "OB_ONLY" else ("FVG", "OB"))
    pred = HTF_MODES_7[htf_mode]
    out: List[V36Signal] = []
    seen = set()
    for x in cands:
        if x.kind not in kinds or not in_session(x.hm, sess_name) or not pred(x.rel_4h, x.rel_1h):
            continue
        key = (x.sig.bar, x.sig.direction)
        if key not in seen:
            seen.add(key)
            out.append(x.sig)
    return out


def main() -> int:
    xau_spec = discover_assets(DEFAULT_DATA_DIR)["XAUUSD"]
    h1_zones = build_h1_zones(DEFAULT_DATA_DIR, ob_bos_len=5)

    configs = [
        ("M15", 3, 0.5),
        ("M15", 5, 0.3),
        ("M15", 3, 0.3),
        ("M5",  5, 0.3),
    ]
    sessions = ["LON+NY", "UTC_07_17"]
    zones = ["OB_ONLY", "FVG_ONLY", "FVG_OR_OB"]
    exits = ["RR25_NOBE", "RR30_NOBE", "PARTIAL_2R_3R"]
    risks = [0.005, 0.010]

    dfs = {}
    arrs_map = {}
    splits = {}
    for ltf in ("M15", "M5"):
        d = load_nq_xau_ltf_htf(DEFAULT_DATA_DIR, xau_spec, ltf)
        assert d is not None
        dfs[ltf] = d
        arrs_map[ltf] = prep_sim_arrays(d)
        tr_mask = (d["time"] <= TRAIN_END).values
        tr_end_idx = int(np.where(tr_mask)[0][-1])
        splits[ltf] = (0, tr_end_idx, tr_end_idx + 1, len(d) - 1)
        print(f"[LOAD] XAUUSD {ltf}: {len(d):,} bars | train_end_idx={tr_end_idx:,}")

    rows: List[dict] = []
    for ltf, sw, slm in configs:
        df = dfs[ltf]
        arrs = arrs_map[ltf]
        tr_s, tr_e, oo_s, oo_e = splits[ltf]
        cands = detect_v72_candidates(df, h1_zones, swing_len=sw, sl_atr_mult=slm)
        print(f"  [XAU {ltf} sw={sw} sl={slm}] cands={len(cands)}")
        for sess in sessions:
            for zm in zones:
                for hm in HTF_MODES_7:
                    sigs = filter_sigs_7(cands, sess, zm, hm)
                    if len(sigs) < 30:
                        continue
                    for xm in exits:
                        for rp in risks:
                            tr_m, _ = simulate_xau_prop(arrs, sigs, xm, xau_spec, rp, False, tr_s, tr_e)
                            oo_m, _ = simulate_xau_prop(arrs, sigs, xm, xau_spec, rp, False, oo_s, oo_e)
                            max_dd_both = max(tr_m["Max_DD%"], oo_m["Max_DD%"])
                            wday_both = max(tr_m["Worst_Day%"], oo_m["Worst_Day%"])
                            both_pos = bool(tr_m["Net$"] > 0 and oo_m["Net$"] > 0)
                            rows.append({
                                "TF": ltf, "Swing": sw, "SL_ATR": slm, "Session": sess, "Zone": zm,
                                "HTF_Mode": hm, "Exit": xm, "Risk%": rp * 100.0,
                                "TR_N": tr_m["N"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw$"], "TR_Net$": tr_m["Net$"],
                                "TR_PF": tr_m["PF"], "TR_MaxDD%": tr_m["Max_DD%"], "TR_WDay%": tr_m["Worst_Day%"],
                                "OOS_N": oo_m["N"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw$"], "OOS_Net$": oo_m["Net$"],
                                "OOS_PF": oo_m["PF"], "OOS_MaxDD%": oo_m["Max_DD%"], "OOS_WDay%": oo_m["Worst_Day%"],
                                "ALL_Net$": tr_m["Net$"] + oo_m["Net$"],
                                "MaxDD_Both%": max_dd_both,
                                "WDay_Both%": wday_both,
                                "BothPos": both_pos,
                                "Nat_4_8": bool(both_pos and max_dd_both < 8.0 and wday_both < 4.0),
                                "Nat_5_10": bool(both_pos and max_dd_both < 10.0 and wday_both < 5.0),
                            })

    res_df = pd.DataFrame(rows)

    sum_rows = []
    for (rp, hm), grp in res_df.groupby(["Risk%", "HTF_Mode"]):
        sum_rows.append({
            "Risk%": rp, "HTF_Mode": hm, "Configs": len(grp),
            "Avg_TR_N": float(grp["TR_N"].mean()), "Avg_TR_Net$": float(grp["TR_Net$"].mean()), "Avg_TR_PF": float(grp["TR_PF"].mean()),
            "Avg_OOS_N": float(grp["OOS_N"].mean()), "Avg_OOS_Net$": float(grp["OOS_Net$"].mean()), "Avg_OOS_PF": float(grp["OOS_PF"].mean()),
            "Avg_ALL_Net$": float(grp["ALL_Net$"].mean()),
            "Avg_MaxDD%": float(grp["MaxDD_Both%"].mean()), "Avg_WDay%": float(grp["WDay_Both%"].mean()),
            "BothPos": int(grp["BothPos"].sum()),
            "Nat_4_8": int(grp["Nat_4_8"].sum()),
            "Nat_5_10": int(grp["Nat_5_10"].sum()),
        })
    sum_df = pd.DataFrame(sum_rows).sort_values(["Risk%", "Avg_ALL_Net$"], ascending=[True, False])

    pos_df = res_df[res_df["BothPos"] & (res_df["TR_N"] >= 15) & (res_df["OOS_N"] >= 15)]
    top25_df = pos_df.sort_values("ALL_Net$", ascending=False).head(25)
    lowdd_df = pos_df[pos_df["ALL_Net$"] >= 1500].sort_values("MaxDD_Both%", ascending=True).head(15)

    def _ablation(row_ref: pd.Series) -> pd.DataFrame:
        sub = res_df[
            (res_df["TF"] == row_ref["TF"])
            & (res_df["Swing"] == row_ref["Swing"])
            & (res_df["SL_ATR"] == row_ref["SL_ATR"])
            & (res_df["Session"] == row_ref["Session"])
            & (res_df["Zone"] == row_ref["Zone"])
            & (res_df["Exit"] == row_ref["Exit"])
        ].sort_values(["Risk%", "ALL_Net$"], ascending=[True, False])
        return sub

    ab_top1 = _ablation(top25_df.iloc[0]) if not top25_df.empty else pd.DataFrame()
    ab_lowdd = _ablation(lowdd_df.iloc[0]) if not lowdd_df.empty else pd.DataFrame()

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `XAUUSD` `$10,000` Saf (Prop Kilitsiz) `4H` vs `4H + 1H` Backtest Raporu (`V7.2b`)",
        "",
        "## 1. Test Disiplini (`PropLock = False` — Yapay Günlük/Toplam Kilit Yok)",
        "- **Başlangıç Bakiyesi:** `TRAIN (<= 2023-12-31)` ve `BLIND OOS (2024-01-01 .. 2026-11-27)` ayrı ayrı **`$10,000`** ile başlatıldı; her geçerli kurulum kilitlenmeden çalıştı.",
        "- **Ölçülen Doğal Risk:** Bar içi floating SL dahil gerçek **MaxDD_Both%** ve **WDay_Both%** (`Nat_4_8` / `Nat_5_10` sütunları kilitsiz doğal kalanları sayar).",
        "- **Maliyet:** Bar bazlı spread + kayma + **`$7/lot` ECN** (hem ham `$0` hem net ECN raporlanır).",
        "",
        "## 2. `Risk% x HTF_Mode` Özeti (`72` Konfigürasyon Ortalaması, `PropLock = False`)",
        df_to_md(sum_df),
        "",
        "## 3. En Yüksek Kârlı İlk 25 (`TRAIN > 0` & `OOS > 0` · `TR_N >= 15, OOS_N >= 15`)",
        df_to_md(top25_df) if not top25_df.empty else "_Her iki dönemde pozitif kalan kurulum yok._",
        "",
        "## 4. En Düşük Doğal Drawdown'lu İlk 15 (`TRAIN > 0` & `OOS > 0` & `ALL_Net$ >= $1,500`)",
        df_to_md(lowdd_df) if not lowdd_df.empty else "_Yeterli aday yok._",
        "",
        "## 5. `#1` En Yüksek Kârlı Kurulumda `HTF_Mode x Risk%` Ablasyonu",
        df_to_md(ab_top1) if not ab_top1.empty else "_Yok._",
        "",
        "## 6. `#1` En Düşük DD Kurulumda `HTF_Mode x Risk%` Ablasyonu",
        df_to_md(ab_lowdd) if not ab_lowdd.empty else "_Yok._",
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n[DONE] Report written to {REPORT_PATH}")
    print("\n=== HTF MODE x RISK% SUMMARY (PropLock=False) ===")
    print(sum_df.to_string(index=False))
    print(f"\nBoth-Period Positive: {int(res_df['BothPos'].sum())} / {len(res_df)} | Natural 4/8 Pass: {int(res_df['Nat_4_8'].sum())} | Natural 5/10 Pass: {int(res_df['Nat_5_10'].sum())}")
    if not top25_df.empty:
        print("\n=== TOP 12 NO-LOCK WINNERS ===")
        cols = ["TF", "Swing", "SL_ATR", "Session", "Zone", "HTF_Mode", "Exit", "Risk%", "TR_N", "TR_Net$", "TR_PF", "TR_MaxDD%", "TR_WDay%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_MaxDD%", "OOS_WDay%", "ALL_Net$"]
        print(top25_df[cols].head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
