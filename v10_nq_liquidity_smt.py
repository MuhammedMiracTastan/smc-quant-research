# Tarih / Saat: 2026-12-17 17:26 (+03:00)
"""
V10 NQ Faz 3 — Likidite Baglami (NY Midnight, London, Pre-Market, PDH/PDL) & ORB-SMT (USTEC M15, TZ_NY)
- L1a: Front-Wall Guard (< 0.75R / < 1.0R untouched opposing PM/Lon/PDHL ahead)
- L1b: Sweep-First Context (breakouts WITH vs WITHOUT prior opposite PM/Lon/Midnight/PDHL sweep)
- SPX500 local CSV presence check + 0-extra-req.sec Pine v6 ORB-SMT design note
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import DEFAULT_DATA_DIR  # noqa: E402
from v10_nq_common import (  # noqa: E402
    NQConfig,
    df_to_md,
    eval_v10_nq_row,
    generate_nq_signals,
    load_v10_nq_bundle,
)

REPORT_PATH = SCRIPT_DIR / "v10_nq_liquidity_smt_report.md"


def main() -> int:
    b = load_v10_nq_bundle("M15", slip_override=0.50)
    spx_exists = any((DEFAULT_DATA_DIR / f"{sym}_M5.csv").exists() for sym in ("SPX500", "US500", "SP500"))

    rows = []
    ctx_split_rows = []

    for sl_t in ("T2_75", "T2_65", "ORB_50"):
        rr = 2.0
        base_cfg = NQConfig(name=f"BASE_{sl_t}_RR20", sl_tier=sl_t, rr=rr)
        base_sigs = generate_nq_signals(b, base_cfg)
        base_row = eval_v10_nq_row(b, base_sigs, base_cfg, base_row=None, extra={"Tier": sl_t, "Rule": "BASE"})
        rows.append(base_row)

        # Partition baseline signals by L1b context (OPP_SWEPT vs NO_OPP_SWEEP)
        sigs_swept = [s for s in base_sigs if s.opp_swept_ctx]
        sigs_noswp = [s for s in base_sigs if not s.opp_swept_ctx]
        ctx_split_rows.append(eval_v10_nq_row(b, sigs_swept, base_cfg, base_row=None, extra={"Tier": sl_t, "Context": "L1b_OPP_SWEPT"}))
        ctx_split_rows.append(eval_v10_nq_row(b, sigs_noswp, base_cfg, base_row=None, extra={"Tier": sl_t, "Context": "L1b_NO_OPP_SWEEP"}))

        # L1a Front-Wall Guard (< 0.75R / < 1.00R) & L1b Filter & Combos
        for lbl, kw in [
            ("L1a_WALL_075R",          {"front_wall_r": 0.75}),
            ("L1a_WALL_100R",          {"front_wall_r": 1.00}),
            ("L1b_REQ_OPP_SWP",        {"req_opp_sweep": True}),
            ("C_WALL075_OPPSWP",       {"front_wall_r": 0.75, "req_opp_sweep": True}),
            ("C_WALL100_OPPSWP",       {"front_wall_r": 1.00, "req_opp_sweep": True}),
            ("L1a_WALL075_HYB2",       {"front_wall_r": 0.75, "arch_mode": "HYBRID", "hybrid_max_trades": 2, "judas_win_end": 660, "judas_sl_mode": sl_t}),
        ]:
            cfg = NQConfig(name=f"{lbl}_{sl_t}_RR20", sl_tier=sl_t, rr=rr, **kw)
            sigs = generate_nq_signals(b, cfg)
            rows.append(eval_v10_nq_row(b, sigs, cfg, base_row=base_row, extra={"Tier": sl_t, "Rule": lbl}))

    df = pd.DataFrame(rows)
    ctx_df = pd.DataFrame(ctx_split_rows)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` NQ (`USTEC`) Faz 3 — Gün İçi Likidite Haritası (`Midnight Open` / `London` / `Pre-Market` / `PDH-PDL`) & `ORB-SMT` Raporu",
        "",
        f"> **SPX500/US500 Yerel Veri Durumu:** `v6_data/` klasöründe yerel `SPX500 / US500 / SP500` CSV verisi **`{'Mevcut' if spx_exists else 'YOK (dış indirme yapılmadı)'}`**. Bu nedenle `SPX ORB-SMT` tarihsel backtesti yerine mevcut 3. `request.security` çağrısını kullanan sıfır ekstra maliyetli Pine v6 kuralı tasarlandı.",
        "",
        "## 1. Bölüm — `L1b` Bağlam Ayrımı (`Kırılım Öncesi Ters Havuz Süpürüldü` vs `Süpürülmedi`)",
        df_to_md(ctx_df),
        "",
        "## 2. Bölüm — `L1a` Ön Duvar Engeli (`<0.75R / <1.0R`), `L1b` Filtre & Kombinasyonlar",
        df_to_md(df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 3 DONE] Wrote {REPORT_PATH} | spx_exists={spx_exists}")
    cols = ["Tier", "Rule", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L", "Verdict"]
    print("\n=== FAZ 3 L1b CONTEXT SPLIT ===")
    print(ctx_df[["Tier", "Context", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "MaxDD_E%", "MaxDD_L%", "BothPos_E", "BothPos_L"]].to_string(index=False))
    print("\n=== FAZ 3 RULES VS BASE ===")
    print(df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
