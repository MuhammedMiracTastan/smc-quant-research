# Tarih / Saat: 2026-12-17 16:46 (+03:00)
"""
V10 Faz 0 & Faz 1 — Baseline Dogrulama + T3 Konsolidasyon & Yanlis Bias Duzeltmesi (XAUUSD M15)
- Faz 0: V9.9 Baseline parity (LOCK_2CLS & NO_BE) + isNewDay TZ_NY bug log
- Faz 1: 4H EMA-ATR separation + Slope, M15 KER(10/12), DeadVol(0.80), T3 Structural Alternatives
"""

from __future__ import annotations

import sys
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

REPORT_PATH = SCRIPT_DIR / "v10_xau_chop_t3_report.md"


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")

    # ── Faz 0: Baseline Parity & Component Breakdown ──
    base_cfg = V10Config(name="V99_BASE_LOCK2CLS")
    base_sigs = generate_v10_signals(b, base_cfg)
    base_row = eval_v10_row(b, spec, base_sigs, base_cfg, base_row=None, extra={"Group": "FAZ0_BASE"})

    nobe_cfg = V10Config(name="V99_REF_NOBE", lock_mode="NO_BE")
    nobe_row = eval_v10_row(b, spec, base_sigs, nobe_cfg, base_row=base_row, extra={"Group": "FAZ0_REF"})

    t12_cfg = V10Config(name="COMP_T1_T2_ONLY", tiers=(1, 2), use_t5=False)
    t12_row = eval_v10_row(b, spec, generate_v10_signals(b, t12_cfg), t12_cfg, base_row=base_row, extra={"Group": "FAZ0_COMP"})

    t3_solo_cfg = V10Config(name="COMP_T3_SOLO", tiers=(1, 2, 3), use_t5=False)
    # Filter only tier==3 from T1_T2_T3 priority
    t3_solo_sigs = [s for s in generate_v10_signals(b, t3_solo_cfg) if s.tier == 3]
    t3_solo_row = eval_v10_row(b, spec, t3_solo_sigs, t3_solo_cfg, base_row=None, extra={"Group": "FAZ0_COMP"})

    t5_solo_cfg = V10Config(name="COMP_T5_SOLO", t5_only=True, use_t5=True)
    t5_solo_row = eval_v10_row(b, spec, generate_v10_signals(b, t5_solo_cfg), t5_solo_cfg, base_row=None, extra={"Group": "FAZ0_COMP"})

    faz0_rows = [base_row, nobe_row, t12_row, t3_solo_row, t5_solo_row]

    # ── Faz 1: Stack Ablations vs V9.9 Baseline ──
    ablations: List[V10Config] = [
        # 1. 4H Trend Separation
        V10Config(name="H4_ATR_k020", h4_flat_atr_k=0.20),
        V10Config(name="H4_ATR_k025", h4_flat_atr_k=0.25),
        V10Config(name="H4_ATR_k035", h4_flat_atr_k=0.35),
        V10Config(name="H4_SLOPE_FLAT", h4_slope_flat=True),
        V10Config(name="H4_k020_SLOPE", h4_flat_atr_k=0.20, h4_slope_flat=True),
        V10Config(name="H4_k025_SLOPE", h4_flat_atr_k=0.25, h4_slope_flat=True),
        V10Config(name="H4_k035_SLOPE", h4_flat_atr_k=0.35, h4_slope_flat=True),

        # 2. LTF KER & DeadVol on T3
        V10Config(name="KER10_025_T3", ker_len=10, ker_min=0.25, ker_apply_to=(3,)),
        V10Config(name="KER10_030_T3", ker_len=10, ker_min=0.30, ker_apply_to=(3,)),
        V10Config(name="KER12_025_T3", ker_len=12, ker_min=0.25, ker_apply_to=(3,)),
        V10Config(name="KER12_030_T3", ker_len=12, ker_min=0.30, ker_apply_to=(3,)),
        V10Config(name="DEADVOL_080_T3", dead_vol_min=0.80, dead_vol_apply_to=(3,)),
        V10Config(name="KER10_025_AND_DV_T3", ker_len=10, ker_min=0.25, ker_apply_to=(3,), dead_vol_min=0.80, dead_vol_apply_to=(3,)),

        # 3. LTF KER & DeadVol on T1/T2/T3
        V10Config(name="KER10_025_T123", ker_len=10, ker_min=0.25, ker_apply_to=(1, 2, 3)),
        V10Config(name="KER10_030_T123", ker_len=10, ker_min=0.30, ker_apply_to=(1, 2, 3)),
        V10Config(name="KER12_025_T123", ker_len=12, ker_min=0.25, ker_apply_to=(1, 2, 3)),
        V10Config(name="DEADVOL_080_T123", dead_vol_min=0.80, dead_vol_apply_to=(1, 2, 3)),
        V10Config(name="KER10_025_AND_DV_T123", ker_len=10, ker_min=0.25, ker_apply_to=(1, 2, 3), dead_vol_min=0.80, dead_vol_apply_to=(1, 2, 3)),

        # 4. T3 Structural Alternatives
        V10Config(name="T3_OFF", tiers=(1, 2), t3_mode="OFF"),
        V10Config(name="T3_OFF_IN_CHOP_K25", ker_len=10, ker_min=0.25, ker_apply_to=(), dead_vol_min=0.80, dead_vol_apply_to=(), t3_mode="OFF_IN_CHOP"),
        V10Config(name="T3_STRONG_SWP_PD50", t3_mode="LON_NY_STRONG_SWP"),

        # 5. Selected Cross-Combos
        V10Config(name="C_H4k025_T3OFF", h4_flat_atr_k=0.25, tiers=(1, 2), t3_mode="OFF"),
        V10Config(name="C_H4k025_KER10_025_T3", h4_flat_atr_k=0.25, ker_len=10, ker_min=0.25, ker_apply_to=(3,)),
        V10Config(name="C_H4k025_DV080_T123", h4_flat_atr_k=0.25, dead_vol_min=0.80, dead_vol_apply_to=(1, 2, 3)),
        V10Config(name="C_H4SLOPE_T3STRONG", h4_slope_flat=True, t3_mode="LON_NY_STRONG_SWP"),
        V10Config(name="C_H4k025_T3STRONG", h4_flat_atr_k=0.25, t3_mode="LON_NY_STRONG_SWP"),
        V10Config(name="C_H4k020_T3STRONG", h4_flat_atr_k=0.20, t3_mode="LON_NY_STRONG_SWP"),
    ]

    faz1_rows = [base_row]
    for cfg in ablations:
        sigs = generate_v10_signals(b, cfg)
        faz1_rows.append(eval_v10_row(b, spec, sigs, cfg, base_row=base_row, extra={"Group": "FAZ1_STACK"}))

    # ── Solo T3 Effect Inspection ──
    t3_rows = []
    t3_solo_base = eval_v10_row(b, spec, t3_solo_sigs, t3_solo_cfg, base_row=None, extra={"Group": "T3_SOLO"})
    t3_rows.append(t3_solo_base)
    for t3_cfg in [
        V10Config(name="T3_H4_k025", tiers=(1, 2, 3), use_t5=False, h4_flat_atr_k=0.25),
        V10Config(name="T3_H4_SLOPE", tiers=(1, 2, 3), use_t5=False, h4_slope_flat=True),
        V10Config(name="T3_KER10_025", tiers=(1, 2, 3), use_t5=False, ker_len=10, ker_min=0.25, ker_apply_to=(3,)),
        V10Config(name="T3_KER10_030", tiers=(1, 2, 3), use_t5=False, ker_len=10, ker_min=0.30, ker_apply_to=(3,)),
        V10Config(name="T3_DEADVOL_080", tiers=(1, 2, 3), use_t5=False, dead_vol_min=0.80, dead_vol_apply_to=(3,)),
        V10Config(name="T3_STRONG_SWP", tiers=(1, 2, 3), use_t5=False, t3_mode="LON_NY_STRONG_SWP"),
    ]:
        sigs_t3 = [s for s in generate_v10_signals(b, t3_cfg) if s.tier == 3]
        t3_rows.append(eval_v10_row(b, spec, sigs_t3, t3_cfg, base_row=t3_solo_base, extra={"Group": "T3_SOLO"}))

    faz0_df = pd.DataFrame(faz0_rows)
    faz1_df = pd.DataFrame(faz1_rows)
    t3_df = pd.DataFrame(t3_rows)

    adopts = faz1_df[faz1_df["Verdict"] == "ADOPT-CANDIDATE"].sort_values("dALL_Net$", ascending=False)
    safers = faz1_df[faz1_df["Verdict"] == "PROP-SAFER"].sort_values("dDD%")

    lines = [
        "<!-- Tarih / Saat: 2026-12-17 16:46 (+03:00) -->",
        "# `V10` Faz 0 & Faz 1 — `XAUUSD M15` Baz Doğrulama, `T3` Konsolidasyon & `4H` Bias Ayrımı Raporu",
        "",
        "> **Kapsam:** Yalnızca `XAUUSD M15` · `TRAIN <= 2023-12-31` & `BLIND OOS >= 2024-01-01` · `%1.0` dinamik risk (`$10,000` ayrı başlangıç sermayesi) · `Raw $0` + `$7/lot` ECN birlikte raporlanır.",
        "> **Teknik Bugfix (Faz 0):** [SMC_ICT_NQ_XAU_V4_Flex.pine](./SMC_ICT_NQ_XAU_V4_Flex.pine) içinde `isNewDay = ta.change(time(\"D\")) != 0` broker saat dilimine bağlı sıfırlanıyor (`TZ_NY` eksikliği). Faz 5'te `year/month/dayofmonth(time, TZ_NY)` değişimi ile `0` ek `request.security` harcayarak düzeltilecek.",
        "",
        "## 0. Bölüm — Faz 0 `V9.9` Baz Doğrulama & Bileşen Dağılımı",
        df_to_md(faz0_df),
        "",
        "## 1. Bölüm — Faz 1 `ADOPT-CANDIDATE` (`BothPos` + `dTR > 0` + `dOOS > 0` + `dRaw > 0` + `dDD <= +1.0%`)",
        df_to_md(adopts) if not adopts.empty else "_Strict `ADOPT-CANDIDATE` geçen varyant yok._",
        "",
        "## 2. Bölüm — Faz 1 `PROP-SAFER` (`BothPos` + `dDD <= -1.0%` + `>= %90 ALL_Net$`)",
        df_to_md(safers) if not safers.empty else "_`PROP-SAFER` geçen varyant yok._",
        "",
        "## 3. Bölüm — Faz 1 Tüm `T1..T3 + T5` Birleşik Ablasyon Matrisi (`vs V99_BASE_LOCK2CLS`)",
        df_to_md(faz1_df),
        "",
        "## 4. Bölüm — Tekil (`Solo`) `T3` Davranış Analizi",
        df_to_md(t3_df),
        "",
    ]

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 0+1 DONE] Wrote {REPORT_PATH}")
    cols = ["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs", "dTR_Net$", "dOOS_Net$", "dDD%", "Verdict"]
    print("\n=== FAZ 0 BASELINE ===")
    print(faz0_df[["Variant", "N", "Win%", "ALL_Raw$", "TR_Net$", "OOS_Net$", "ALL_Net$", "MaxDD%", "AvgHoldH", "PosYrs"]].to_string(index=False))
    print("\n=== FAZ 1 ADOPT / PROP-SAFER ===")
    top = faz1_df[faz1_df["Verdict"].isin(["BASE", "ADOPT-CANDIDATE", "PROP-SAFER"])]
    print(top[cols].to_string(index=False))
    print("\n=== FAZ 1 ALL SUMMARY ===")
    print(faz1_df[cols].to_string(index=False))
    print("\n=== SOLO T3 ===")
    print(t3_df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
