# Tarih / Saat: 2026-12-17 17:26 (+03:00)
"""
V10 NQ Faz 1 — Savunmaci Cozumler: Stop-Hunt'tan Kacinma (USTEC M15, TZ_NY)
- D1a (start >= 10:00 NY), D1b (start >= 10:15 NY)
- D2a (Confirmed Retest + Rejection Close, No Falling Knife)
- D2b (2-Bar Acceptance before limit)
- D3  (ORB/ATR >= 0.50/0.65/0.80, ORB% >= 0.15%)
- D3_VOL08 (vol_ratio >= 0.80) solo + combined with D1/D2/D3
- Tested across T2 %75 SL, T2 %65 SL (and ORB %50 on top variants) x RR 1.5 & RR 2.0
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v10_nq_common import (  # noqa: E402
    NQConfig,
    df_to_md,
    eval_v10_nq_row,
    generate_nq_signals,
    load_v10_nq_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v10_nq_judas_defensive_report.md"


def main() -> int:
    b = load_v10_nq_bundle("M15", slip_override=0.50)

    def_specs: List[Tuple[str, dict]] = [
        ("BASE_V97_NY",            {}),
        ("D1a_START_1000",         {"trd_start_ny": 10 * 60}),
        ("D1b_START_1015",         {"trd_start_ny": 10 * 60 + 15}),
        ("D2a_CONFIRM_REJECT",     {"entry_mode": "D2A_REJECT"}),
        ("D2b_2BAR_ACCEPT",        {"entry_mode": "D2B_2BAR_ACC"}),
        ("D3_ORBATR_050",          {"min_orb_atr": 0.50}),
        ("D3_ORBATR_065",          {"min_orb_atr": 0.65}),
        ("D3_ORBATR_080",          {"min_orb_atr": 0.80}),
        ("D3_ORBPCT_015",          {"min_orb_pct": 0.0015}),
        ("D3_VOL08",               {"min_vol_ratio": 0.80}),
        ("C_D1a_VOL08",            {"trd_start_ny": 10 * 60, "min_vol_ratio": 0.80}),
        ("C_D1b_VOL08",            {"trd_start_ny": 10 * 60 + 15, "min_vol_ratio": 0.80}),
        ("C_D2a_VOL08",            {"entry_mode": "D2A_REJECT", "min_vol_ratio": 0.80}),
        ("C_D2b_VOL08",            {"entry_mode": "D2B_2BAR_ACC", "min_vol_ratio": 0.80}),
        ("C_D3_065_VOL08",         {"min_orb_atr": 0.65, "min_vol_ratio": 0.80}),
        ("C_D1a_D2a_VOL08",        {"trd_start_ny": 10 * 60, "entry_mode": "D2A_REJECT", "min_vol_ratio": 0.80}),
        ("C_D1a_D2b_VOL08",        {"trd_start_ny": 10 * 60, "entry_mode": "D2B_2BAR_ACC", "min_vol_ratio": 0.80}),
        ("C_D2b_ORBATR065_VOL08",  {"entry_mode": "D2B_2BAR_ACC", "min_orb_atr": 0.65, "min_vol_ratio": 0.80}),
    ]

    rows = []
    prop05_rows = []

    for sl_t in ("T2_75", "T2_65", "ORB_50"):
        for rr in (1.5, 2.0):
            base_row = None
            for v_name, kw in def_specs:
                if sl_t == "ORB_50" and v_name not in ("BASE_V97_NY", "D1a_START_1000", "D2a_CONFIRM_REJECT", "D2b_2BAR_ACCEPT", "D3_ORBATR_065", "D3_VOL08", "C_D2b_VOL08"):
                    continue
                cfg = NQConfig(name=f"{v_name}_{sl_t}_RR{int(rr*10)}", sl_tier=sl_t, rr=rr, lim_bars=12, **kw)
                sigs = generate_nq_signals(b, cfg)
                row = eval_v10_nq_row(b, sigs, cfg, base_row=base_row, extra={"Tier": sl_t, "RR": rr, "Rule": v_name})
                if base_row is None:
                    base_row = row
                rows.append(row)
                if row["Verdict"] in ("BASE", "ADOPT-CANDIDATE", "PROP-SAFER"):
                    r05 = eval_v10_nq_row(b, sigs, cfg, base_row=None, extra={"Tier": sl_t, "RR": rr, "Rule": v_name, "Risk": "0.5%"}, risk_pct=0.005)
                    prop05_rows.append(r05)

    df = pd.DataFrame(rows)
    p05_df = pd.DataFrame(prop05_rows)

    adopts = df[df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Low$", ascending=False)
    safers = df[df["Verdict"] == "PROP-SAFER"].sort_values("dDD_L%")

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` NQ (`USTEC`) Faz 1 — Savunmacı Çözümler (Stop-Hunt Koruması) Raporu",
        "",
        "> **Kapsam:** `USTEC M15` (`TZ_NY`) · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `Raw ($0)` / `ECN ($7/lot)` / `LowCost ($1.50/lot)` · `0.50 pt` slippage.",
        "",
        "## 1. Bölüm — `ADOPT-CANDIDATE` Savunmacı Kurallar",
        df_to_md(adopts) if not adopts.empty else "_Strict `ADOPT-CANDIDATE` geçen savunmacı kural yok._",
        "",
        "## 2. Bölüm — `PROP-SAFER` (`DD <= -1.0%` & `>= %85` kâr)",
        df_to_md(safers) if not safers.empty else "_`PROP-SAFER` geçen savunmacı kural yok._",
        "",
        "## 3. Bölüm — `%0.5` Risk Prop DD Referansı (Baz & Kazananlar)",
        df_to_md(p05_df),
        "",
        "## 4. Bölüm — Tüm Savunmacı Ablasyon Matrisi (`2022–2026` Yıllık Kırılımlı)",
        df_to_md(df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 1 DONE] Wrote {REPORT_PATH}")
    cols = ["Tier", "RR", "Rule", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L", "Verdict"]
    print("\n=== FAZ 1 ADOPT / PROP-SAFER ===")
    top = df[df["Verdict"].isin(["BASE", "ADOPT-CANDIDATE", "PROP-SAFER"])]
    print(top[cols].to_string(index=False))
    print("\n=== FAZ 1 T2_75 RR2.0 FULL ===")
    print(df[(df["Tier"] == "T2_75") & (df["RR"] == 2.0)][cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
