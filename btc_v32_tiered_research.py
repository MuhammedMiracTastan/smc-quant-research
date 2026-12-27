# Tarih / Saat: 2026-12-15 19:15 (+03:00)
"""
BTCUSDT (Binance USD-M Futures) V3.2 Tiered Sequence (T3) & ORB30 Research
Zero lookahead, fixed $50 risk/trade (%0.5 of $10,000), TRAIN <= 2023-12-31, BLIND_OOS >= 2024-01-01.

Tests:
  1. T3 XAU-Style Sequence (Sweep -> 1..12 bar MSS -> FVG Edge):
     - SESS_SEQ12   : Asia/Lon/PDH-PDL sweep -> 1..12 bars later MSS (6b) + FVG
     - SWING20_SEQ12: Session OR 20-bar Swing H/L sweep -> 1..12 bars later MSS (6b) + FVG
     Across 15m (US 15-20, LON+NY 10-20) and 30m (LON+NY 10-20), LB12 %65 SL & LB8 %100 SL.
  2. T2_ORB30:
     - 30m chart 09:30-10:00 NY ORB Retest Limit + 4H No-Counter + Q60 + SL>=0.45%
  3. Signal density in last 500 / 1200 / 2500 bars for every tested variant.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from btc_v1_research import DATA_DIR, build_market_arrays, df_to_md
from btc_v3_research import (
    BNB_10_FEE,
    STD_BINANCE_FEE,
    TFData,
    build_tf_data,
    eval_row,
    resample_15m_to_30m,
    simulate_signals,
    window_mask,
)

SCRIPT_DIR = Path(__file__).resolve().parent
REPORT_V32_PATH = SCRIPT_DIR / "btc_v32_tiered_report.md"


def detect_t3_sequence(
    tf: TFData,
    windows_tr: list[tuple[int, int]],
    include_swing20: bool,
    sl_lb: int,
    sl_mult: float,
    min_sl_pct: float = 0.0045,
    max_sl_pct: float = 0.035,
    seq_valid_bars: int = 12,
    expiry_bars: int = 24,
    use_q60: bool = False,
    use_g1: bool = True,
) -> list[dict]:
    """
    Causal XAU-style sequence:
      Step 1: Sweep below SSL (AsiaL/LonL/PDL, or 20-bar Swing Low if include_swing20) and close back above (or bearish symmetric).
      Step 2: Within 1..seq_valid_bars, 6-bar MSS + Displacement FVG in 4H EMA direction.
    """
    signals: list[dict] = []
    n = tf.n
    h, l, c, atr = tf.h, tf.l, tf.c, tf.atr14

    in_win = window_mask(tf.tr_min, windows_tr)
    sw_hi_20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=np.float64)
    sw_lo_20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=np.float64)
    sl_lo_arr = tf.sl_lo_map[sl_lb] if sl_lb in tf.sl_lo_map else pd.Series(l).rolling(sl_lb).min().to_numpy(dtype=np.float64)
    sl_hi_arr = tf.sl_hi_map[sl_lb] if sl_lb in tf.sl_hi_map else pd.Series(h).rolling(sl_lb).max().to_numpy(dtype=np.float64)

    last_bull_swp_bar = -999
    last_bull_swp_ext = 0.0
    last_bear_swp_bar = -999
    last_bear_swp_ext = 0.0
    last_sig = -100

    for i in range(30, n - 2):
        if tf.tr_wd[i] >= 5 or atr[i] <= 0:
            continue

        # Track causal sweep bar (close back inside level)
        lo_lvs = [lv for lv in (tf.asia_lo[i], tf.lon_lo[i], tf.pdl[i], sw_lo_20[i] if include_swing20 else np.nan) if not np.isnan(lv)]
        hi_lvs = [lv for lv in (tf.asia_hi[i], tf.lon_hi[i], tf.pdh[i], sw_hi_20[i] if include_swing20 else np.nan) if not np.isnan(lv)]

        if lo_lvs and any(l[i] < lv < c[i] for lv in lo_lvs):
            last_bull_swp_bar = i
            last_bull_swp_ext = float(l[i])
        if hi_lvs and any(h[i] > lv > c[i] for lv in hi_lvs):
            last_bear_swp_bar = i
            last_bear_swp_ext = float(h[i])

        if not in_win[i] or (i - last_sig) < 4:
            continue

        b4 = int(tf.bias4h_ema[i])
        cq = float(tf.close_q[i])
        a = float(atr[i])

        # Bullish sequence completion
        if b4 == 1 and (i - last_bull_swp_bar) <= seq_valid_bars and c[i] > tf.swing_hi_6[i] and tf.bull_fvg[i]:
            if (not use_q60 or cq >= 0.60) and (not use_g1 or not tf.g1_bear_rec6[i]):
                epx = float(l[i])
                base_sl = min(last_bull_swp_ext, float(sl_lo_arr[i])) - 0.10 * a
                sl_px = epx - sl_mult * (epx - base_sl)
                pct = (epx - sl_px) / epx
                if min_sl_pct <= pct <= max_sl_pct:
                    signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T3_SEQ"})
                    last_sig = i
                    last_bull_swp_bar = -999
                    continue

        # Bearish sequence completion
        if b4 == -1 and (i - last_bear_swp_bar) <= seq_valid_bars and c[i] < tf.swing_lo_6[i] and tf.bear_fvg[i]:
            if (not use_q60 or cq <= 0.40) and (not use_g1 or not tf.g1_bull_rec6[i]):
                epx = float(h[i])
                base_sl = max(last_bear_swp_ext, float(sl_hi_arr[i])) + 0.10 * a
                sl_px = epx + sl_mult * (base_sl - epx)
                pct = (sl_px - epx) / epx
                if min_sl_pct <= pct <= max_sl_pct:
                    signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "T3_SEQ"})
                    last_sig = i
                    last_bear_swp_bar = -999

    return signals


def detect_orb30_retest(
    tf30: TFData,
    min_sl_pct: float = 0.0045,
    max_sl_pct: float = 0.035,
    expiry_bars: int = 8,
) -> list[dict]:
    """30m chart NY 09:30-10:00 ORB Retest Limit + 4H No-Counter + Q60."""
    # On 30m bars, the bar starting at 09:30 NY (ny_min == 570) IS the 09:30-10:00 NY ORB candle!
    signals: list[dict] = []
    cur_day = -1
    oh = np.nan
    ol = np.nan
    traded_day = -1

    h, l, c, o = tf30.h, tf30.l, tf30.c, tf30.o
    for i in range(20, tf30.n - 2):
        if int(tf30.ny_day[i]) != cur_day:
            cur_day = int(tf30.ny_day[i])
            oh, ol = np.nan, np.nan
        if tf30.ny_wd[i] >= 5:
            continue
        if tf30.ny_min[i] == 9 * 60 + 30:
            oh, ol = float(h[i]), float(l[i])
            continue
        if np.isnan(oh) or cur_day == traded_day:
            continue
        if tf30.ny_min[i] < 10 * 60 or tf30.ny_min[i] >= 13 * 60 + 30:
            continue
        rng = oh - ol
        if rng <= 0:
            continue
        b4 = int(tf30.bias4h_ema[i])
        cq = float(tf30.close_q[i])
        if c[i] > oh and o[i] <= oh * 1.003 and b4 != -1 and cq >= 0.60 and (c[i] - oh) < 1.2 * rng:
            epx = oh
            sl_px = epx - rng
            pct = (epx - sl_px) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB30"})
                traded_day = cur_day
        elif c[i] < ol and o[i] >= ol * 0.997 and b4 != 1 and cq <= 0.40 and (ol - c[i]) < 1.2 * rng:
            epx = ol
            sl_px = epx + rng
            pct = (sl_px - epx) / epx
            if min_sl_pct <= pct <= max_sl_pct:
                signals.append({"sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px, "is_limit": True, "expiry": expiry_bars, "tag": "ORB30"})
                traded_day = cur_day
    return signals


def density_cols(tf: TFData, sigs: list[dict]) -> dict:
    n = tf.n
    return {
        "Last500": sum(1 for s in sigs if n - int(s["sig_bar"]) <= 500),
        "Last1200": sum(1 for s in sigs if n - int(s["sig_bar"]) <= 1200),
        "Last2500": sum(1 for s in sigs if n - int(s["sig_bar"]) <= 2500),
    }


def main() -> int:
    print("[LOAD] Building 15m & 30m arrays for V3.2...", flush=True)
    m5 = build_market_arrays()
    df15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df30 = resample_15m_to_30m(df15)
    tf15 = build_tf_data("15m", df15, 900_000, m5)
    tf30 = build_tf_data("30m", df30, 1_800_000, m5)

    W_US_15_20 = [(15 * 60, 20 * 60)]
    W_LON_NY = [(10 * 60, 20 * 60)]

    t3_configs = [
        ("T3_M15_SESS_US_LB12_SL65",    tf15, W_US_15_20, False, 12, 0.65, 24, False, True),
        ("T3_M15_SWING20_US_LB12_SL65", tf15, W_US_15_20, True,  12, 0.65, 24, False, True),
        ("T3_M15_SESS_LONNY_LB12_SL65", tf15, W_LON_NY,   False, 12, 0.65, 24, False, True),
        ("T3_M15_SWING20_LONNY_SL65",   tf15, W_LON_NY,   True,  12, 0.65, 24, False, True),
        ("T3_M30_SESS_LONNY_LB8_SL100", tf30, W_LON_NY,   False, 8,  1.00, 24, True,  True),
        ("T3_M30_SWING20_LONNY_SL100",  tf30, W_LON_NY,   True,  8,  1.00, 24, True,  True),
    ]
    exits = ["RR25_NOBE", "RR30_NOBE", "V99_LOCK15_ON2R_RR30", "PARTIAL_65_2R_BE_3R"]

    t3_rows = []
    for cname, tf_o, wins, inc20, sl_lb, slm, exp_b, q60, g1 in t3_configs:
        sigs = detect_t3_sequence(tf_o, wins, inc20, sl_lb, slm, 0.0045, 0.035, 12, exp_b, q60, g1)
        dens = density_cols(tf_o, sigs)
        for em in exits:
            df_tr = simulate_signals(tf_o, sigs, em, STD_BINANCE_FEE)
            t3_rows.append(eval_row(f"{cname} | {em}", df_tr, dens))
    df_t3 = pd.DataFrame(t3_rows).sort_values(["BothPos", "ALL_Net$"], ascending=[False, False]).reset_index(drop=True)

    # ORB30 test
    orb30_sigs = detect_orb30_retest(tf30, 0.0045, 0.035, 8)
    orb30_dens = density_cols(tf30, orb30_sigs)
    orb30_rows = []
    for em in ["RR20_NOBE", "RR25_NOBE", "V99_LOCK15_ON2R_RR30"]:
        df_std = simulate_signals(tf30, orb30_sigs, em, STD_BINANCE_FEE)
        df_bnb = simulate_signals(tf30, orb30_sigs, em, BNB_10_FEE)
        orb30_rows.append(eval_row(f"T2_ORB30 | {em} [Std]", df_std, orb30_dens))
        orb30_rows.append(eval_row(f"T2_ORB30 | {em} [BNB -10%]", df_bnb, orb30_dens))
    df_orb30 = pd.DataFrame(orb30_rows).sort_values(["BothPos", "ALL_Net$"], ascending=[False, False]).reset_index(drop=True)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# BTCUSDT V3.2 Kademeli Zincir (`T3`) & `ORB30` (`T2`) Araştırma Raporu (`2021–2026`)",
        "",
        "## 1. `T3` XAU-Tarzı Zincir (`Sweep → 1..12 Bar MSS → FVG Edge`) Matrisi",
        df_to_md(df_t3),
        "",
        "## 2. `T2_ORB30` (`30m` Grafikte `09:30–10:00 NY` ORB Retest Limit) Testi",
        df_to_md(df_orb30),
        "",
    ]
    REPORT_V32_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Saved {REPORT_V32_PATH}", flush=True)
    print("\n--- TOP T3 ---", flush=True)
    print(df_t3.head(8)[["Variant", "TR_N", "TR_Net$", "OOS_N", "OOS_Net$", "ALL_Net$", "BothPos", "Last500", "Last1200", "Last2500"]].to_string(index=False), flush=True)
    print("\n--- ORB30 ---", flush=True)
    print(df_orb30[["Variant", "TR_N", "TR_Net$", "OOS_N", "OOS_Net$", "ALL_Net$", "BothPos", "Last500", "Last1200", "Last2500"]].to_string(index=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
