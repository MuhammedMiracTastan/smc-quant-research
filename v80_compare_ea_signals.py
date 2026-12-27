# Tarih / Saat: 2026-12-06 03:08 (+03:00)
r"""
MT5 V7 EA Signal Parity Tool:
Compares signals exported by SMC_Structure_Bot_V7.mq5 (MQL5\Files\SMC_V7_signals_*.csv)
against Python V8.0 OOS expected signals (v80_data/expected_signals_*.csv).

Usage:
  python v80_compare_ea_signals.py --ea <ea_csv> --expected <expected_csv>
  python v80_compare_ea_signals.py --expected v80_data/expected_signals_m15sweep.csv --selftest
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def _normalize_cols(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [c.strip() for c in out.columns]
    if "entry" not in out.columns and "entry_req" in out.columns:
        out["entry"] = out["entry_req"]
    if "sl" not in out.columns and "sl_px" in out.columns:
        out["sl"] = out["sl_px"]
    out["signal_bar_time"] = out["signal_bar_time"].astype(str).str.strip()
    out["dir"] = out["dir"].astype(int)
    out["entry"] = out["entry"].astype(float)
    out["sl"] = out["sl"].astype(float)
    return out


def compare_signals(ea_path: Path, exp_path: Path) -> int:
    df_ea = _normalize_cols(pd.read_csv(ea_path))
    df_exp = _normalize_cols(pd.read_csv(exp_path))

    # Deduplicate on (signal_bar_time, dir) just in case
    df_ea = df_ea.drop_duplicates(subset=["signal_bar_time", "dir"]).reset_index(drop=True)
    df_exp = df_exp.drop_duplicates(subset=["signal_bar_time", "dir"]).reset_index(drop=True)

    merged = pd.merge(
        df_exp, df_ea,
        on=["signal_bar_time", "dir"],
        how="outer",
        suffixes=("_exp", "_ea"),
        indicator=True,
    )

    both = merged[merged["_merge"] == "both"]
    missed = merged[merged["_merge"] == "left_only"]
    extra = merged[merged["_merge"] == "right_only"]

    n_exp = len(df_exp)
    n_ea = len(df_ea)
    n_match = len(both)
    match_pct = (100.0 * n_match / n_exp) if n_exp > 0 else 0.0

    if n_match > 0:
        d_entry = np.abs(both["entry_ea"].values - both["entry_exp"].values)
        d_sl = np.abs(both["sl_ea"].values - both["sl_exp"].values)
        med_d_entry = float(np.median(d_entry))
        med_d_sl = float(np.median(d_sl))
    else:
        med_d_entry = float("nan")
        med_d_sl = float("nan")

    print(f"=== PARITY CHECK: EA={ea_path.name} vs EXPECTED={exp_path.name} ===")
    print(f"Expected count : {n_exp}")
    print(f"EA count       : {n_ea}")
    print(f"Matched        : {n_match} / {n_exp} ({match_pct:.2f}%)")
    print(f"Missed (in Exp): {len(missed)}")
    print(f"Extra  (in EA) : {len(extra)}")
    print(f"Median |dEntry|: {med_d_entry:.5f}")
    print(f"Median |dSL|   : {med_d_sl:.5f}")

    if not missed.empty:
        print("\nSample Missed (up to 10):")
        print(missed[["signal_bar_time", "dir", "entry_exp", "sl_exp"]].head(10).to_string(index=False))
    if not extra.empty:
        print("\nSample Extra (up to 10):")
        print(extra[["signal_bar_time", "dir", "entry_ea", "sl_ea"]].head(10).to_string(index=False))

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare MT5 V7 EA signal CSV against V8.0 expected signals.")
    ap.add_argument("--ea", type=str, default=None, help="Path to EA exported signals CSV")
    ap.add_argument("--expected", type=str, required=True, help="Path to expected signals CSV")
    ap.add_argument("--selftest", action="store_true", help="Compare expected CSV against itself (expects 100%% match)")
    args = ap.parse_args()

    exp_p = Path(args.expected)
    if args.selftest:
        ea_p = exp_p
    elif args.ea:
        ea_p = Path(args.ea)
    else:
        print("Error: provide --ea <csv> or --selftest", file=sys.stderr)
        return 2

    return compare_signals(ea_p, exp_p)


if __name__ == "__main__":
    raise SystemExit(main())
