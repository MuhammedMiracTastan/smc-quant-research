# Tarih / Saat: 2026-12-17 16:58 (+03:00)
"""
V10 Faz 3 — Altin'a Ozel Seans Mimarisi, ADR Tuketimi, Limit Iptali & 2-Bar Reclaim (XAUUSD M15)
- Asia (18:00-02:00 NY), London (02:00-05:00 NY), COMEX/NY (08:15-11:30 NY), NY PM (13:30-16:00 NY)
- Asia ADR cap (0.55 / 0.60), Daily ADR exhaustion (0.80 / 0.85 blocking T1..T3, keeping T5)
- Pre-session limit cancel (05:30 NY & 08:15 NY vs LB=24)
- 2-Bar Reclaim Sweep
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v10_xau_common import (  # noqa: E402
    V10Config,
    df_to_md,
    eval_v10_row,
    generate_v10_signals,
    load_v10_xau_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v10_xau_sessions_adr_report.md"


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")

    base_cfg = V10Config(name="V99_BASE_LOCK2CLS")
    base_row = eval_v10_row(b, spec, generate_v10_signals(b, base_cfg), base_cfg, base_row=None)

    cfgs: List[V10Config] = [
        # 1. XAU Session Alignments
        V10Config(name="SESS_XAU_SPEC", sess_mode="XAU_SPEC"),
        V10Config(name="SESS_COMEX_KEEP_LON", sess_mode="COMEX_KEEP_LON"),
        V10Config(name="SESS_STD_PLUS_NYPM_EOD1530", sess_mode="STD_PLUS_NYPM", eod_hm=22 * 60 + 30),
        V10Config(name="SESS_STD_PLUS_NYPM_EOD1630", sess_mode="STD_PLUS_NYPM", eod_hm=23 * 60 + 30),
        V10Config(name="SESS_XAU_PLUS_NYPM_EOD1530", sess_mode="XAU_PLUS_NYPM", eod_hm=22 * 60 + 30),
        V10Config(name="SESS_XAU_PLUS_NYPM_EOD1630", sess_mode="XAU_PLUS_NYPM", eod_hm=23 * 60 + 30),

        # 2. Asia ADR Consumption Cap
        V10Config(name="ASIA_ADR_055_STD", sess_mode="STD", asia_adr_cap=0.55),
        V10Config(name="ASIA_ADR_060_STD", sess_mode="STD", asia_adr_cap=0.60),
        V10Config(name="ASIA_ADR_055_XAU", sess_mode="XAU_SPEC", asia_adr_cap=0.55),
        V10Config(name="ASIA_ADR_060_XAU", sess_mode="XAU_SPEC", asia_adr_cap=0.60),

        # 3. Daily ADR(14) Exhaustion Cap (blocks T1..T3, keeps T5)
        V10Config(name="DAILY_ADR_080", daily_adr_cap=0.80),
        V10Config(name="DAILY_ADR_085", daily_adr_cap=0.85),

        # 4. Pre-Session Limit Order Cancellation
        V10Config(name="CANCEL_PRE_SESS_LB24", cancel_pre_sess=True),
        V10Config(name="LIM_BARS_12", lim_bars=12),
        V10Config(name="LIM_BARS_12_PRE_SESS", lim_bars=12, cancel_pre_sess=True),

        # 5. 2-Bar Reclaim Sweep
        V10Config(name="TWO_BAR_RECLAIM", two_bar_reclaim=True),

        # 6. Cross-Combos
        V10Config(name="C_COMEX_DAILYADR85", sess_mode="COMEX_KEEP_LON", daily_adr_cap=0.85),
        V10Config(name="C_CANCEL_DAILYADR80", cancel_pre_sess=True, daily_adr_cap=0.80),
        V10Config(name="C_CANCEL_DAILYADR85", cancel_pre_sess=True, daily_adr_cap=0.85),
        V10Config(name="C_CANCEL_2BAR", cancel_pre_sess=True, two_bar_reclaim=True),
        V10Config(name="C_XAU_ADR60_DAILY85_CANCEL", sess_mode="XAU_SPEC", asia_adr_cap=0.60, daily_adr_cap=0.85, cancel_pre_sess=True),
        V10Config(name="C_STD_ASIA55_DAILY85_CANCEL", asia_adr_cap=0.55, daily_adr_cap=0.85, cancel_pre_sess=True),
    ]

    rows = [base_row]
    for cfg in cfgs:
        sigs = generate_v10_signals(b, cfg)
        rows.append(eval_v10_row(b, spec, sigs, cfg, base_row=base_row))

    df = pd.DataFrame(rows)
    adopts = df[df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)
    safers = df[df["Verdict"] == "PROP-SAFER"].sort_values("dDD%")

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` Faz 3 — `XAUUSD M15` Altın Seans Mimarisi, `ADR(14)` Tüketimi & `2-Bar Reclaim` Raporu",
        "",
        "> **Kapsam:** Yalnızca `XAUUSD M15` · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `%1.0` dinamik risk · `Raw $0` + `$7/lot` ECN.",
        "",
        "## 1. Bölüm — `ADOPT-CANDIDATE` (`vs V99_BASE_LOCK2CLS`)",
        df_to_md(adopts) if not adopts.empty else "_Strict `ADOPT-CANDIDATE` geçen varyant yok._",
        "",
        "## 2. Bölüm — `PROP-SAFER` (`dDD <= -1.0%` + `>= %90 ALL_Net$`)",
        df_to_md(safers) if not safers.empty else "_`PROP-SAFER` geçen varyant yok._",
        "",
        "## 3. Bölüm — Tüm Faz 3 Sonuçları",
        df_to_md(df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 3 DONE] Wrote {REPORT_PATH}")
    cols = ["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "dTR_Net$", "dOOS_Net$", "dDD%", "Verdict"]
    print("\n=== FAZ 3 SUMMARY ===")
    print(df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
