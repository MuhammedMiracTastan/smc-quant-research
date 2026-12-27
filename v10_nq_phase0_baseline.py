# Tarih / Saat: 2026-12-17 17:26 (+03:00)
"""
V10 NQ Faz 0 — V9.7 Baz Dogrulama & DST / Gun Sifirlama Hatasi Tespiti (USTEC M15)
- Legacy fixed MT5 16:30 vs True America/New_York (TZ_NY 09:30-09:45 NY, 16:00 NY EOD)
- Across T1 %100, T2 %75, T2 %65, ORB %50 x RR 1.5 & RR 2.0 (LB=12, M1a Q60, 4H No-Counter)
- Checks both symbol_specs.csv parity (slip=2.0) and 0.50 pt slippage
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

REPORT_PATH = SCRIPT_DIR / "v10_nq_phase0_report.md"


def main() -> int:
    b20 = load_v10_nq_bundle("M15", slip_override=None)    # symbol_specs.csv parity (slip=2.0)
    b05 = load_v10_nq_bundle("M15", slip_override=0.50)    # 0.50 pt slippage

    dst_days = b20["dst_shift_days"]
    print(f"[USTEC M15] bars={b20['arrs']['n']:,} | DST_SHIFT_DAYS (16:30 MT5 != 09:30 NY) = {dst_days}")

    rows = []
    tiers = [("T1_100", "T1_100"), ("T2_75", "T2_75"), ("T2_65", "T2_65"), ("ORB_50", "ORB_50")]
    for t_lbl, sl_t in tiers:
        for rr in (1.5, 2.0):
            # 1) Legacy MT5 fixed clock (parity check at slip=2.0)
            c_leg = NQConfig(name=f"LEG_{t_lbl}_RR{int(rr*10)}", use_ny_time=False, sl_tier=sl_t, rr=rr, lim_bars=12)
            r_leg = eval_v10_nq_row(b20, generate_nq_signals(b20, c_leg), c_leg, base_row=None, extra={"Clock": "MT5_FIXED", "Slip": 2.0, "Tier": t_lbl, "RR": rr})
            rows.append(r_leg)

            # 2) True TZ_NY clock (at slip=2.0)
            c_ny = NQConfig(name=f"NY_{t_lbl}_RR{int(rr*10)}", use_ny_time=True, sl_tier=sl_t, rr=rr, lim_bars=12)
            r_ny = eval_v10_nq_row(b20, generate_nq_signals(b20, c_ny), c_ny, base_row=r_leg, extra={"Clock": "TZ_NY", "Slip": 2.0, "Tier": t_lbl, "RR": rr})
            rows.append(r_ny)

            # 3) True TZ_NY clock (at 0.50 pt slippage)
            c_ny05 = NQConfig(name=f"NY05_{t_lbl}_RR{int(rr*10)}", use_ny_time=True, sl_tier=sl_t, rr=rr, lim_bars=12)
            r_ny05 = eval_v10_nq_row(b05, generate_nq_signals(b05, c_ny05), c_ny05, base_row=None, extra={"Clock": "TZ_NY", "Slip": 0.5, "Tier": t_lbl, "RR": rr})
            rows.append(r_ny05)

            # 4) Prop 0.5% risk DD check on TZ_NY (slip=0.50)
            r_p05 = eval_v10_nq_row(b05, generate_nq_signals(b05, c_ny05), c_ny05, base_row=None, extra={"Clock": "TZ_NY_R05", "Slip": 0.5, "Tier": t_lbl, "RR": rr}, risk_pct=0.005)
            rows.append(r_p05)

    df = pd.DataFrame(rows)
    cols = ["Clock", "Slip", "Tier", "RR", "N", "TR_Win%", "OOS_Win%", "ALL_Raw$", "ALL_ECN$", "ALL_Low$", "TR_ECN$", "OOS_ECN$", "TR_Low$", "OOS_Low$", "MaxDD_E%", "MaxDD_L%", "AvgHoldH", "PosYrs_E", "PosYrs_L", "BothPos_E", "BothPos_L"]

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# `V10` NQ (`USTEC`) Faz 0 — `V9.7` Baz Doğrulama & `TZ_NY` / DST Hata Tespiti Raporu",
        "",
        f"> **DST Tespiti:** `USTEC_M5/M15` verisi `Europe/Athens` (EET/EEST) sunucu saatindedir. Sabit `16:30 MT5` tanımı nedeniyle ABD–AB yaz saati farkının oluştuğu **`{dst_days}` işlem gününde** NY Cash Open `15:30 MT5` olmasına rağmen sistem `16:30 MT5`'ten (1 saat geç!) ORB ölçümü almıştır.",
        "> **Pine v6 Bugfix (Faz 0):** [SMC_NQ_SPX_ORB_Pro_V1.pine](./SMC_NQ_SPX_ORB_Pro_V1.pine) `82.` satırdaki `bool isNewDay = ta.change(time(\"D\")) != 0` broker saat dilimine bağlı sıfırlanıyordu; Faz 4'te `nyDate != nz(nyDate[1], nyDate)` ile düzeltilecek (`0` ek `request.security`).",
        "",
        "## 1. Bölüm — Legacy `MT5_FIXED` vs Gerçek `TZ_NY` & Slippage Kıyaslaması (`%1.0` & `%0.5` Risk)",
        df_to_md(df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[FAZ 0 DONE] Wrote {REPORT_PATH}")
    print(df[cols].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
