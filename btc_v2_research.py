# Tarih / Saat: 2026-11-29 05:05 (+03:00)
"""
BTCUSDT (Binance) V2 Quantitative Refinement — Solving the 5m Fee/Stop Friction Tax
Zero lookahead, strictly uses existing btc_data/*.csv (2021-01-01 .. 2026-11-29).
Selection on TRAIN (2021-2023), single-shot verification on BLIND OOS (2024-2026).

Key Hypothesis from V1 Forensics:
  In V1, tiny 5m stops (< 0.25% price distance) caused Binance Futures round-trip friction
  (Maker 0.02% + Taker SL 0.05% + Slippage 0.03% = ~0.10% notional) to consume 20%-90% of 1R!
V2 Tests:
  1. 5m ICT Sweep+MSS with Minimum Stop % Floor (SL >= 0.45% and >= 0.65% of BTC price)
  2. 15m ICT Sweep + 15m MSS/FVG (natural wider swing stops, lower fee/R tax)
  3. 1H Swing Liquidity Sweep + Trend Continuation (like XAU S2_H1, Mon-Fri NY/Lon or 24h)
  4. NY 15:00-18:00 vs US ETF Open 16:30-19:30 vs London+NY 10:00-20:00
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from btc_v1_research import (
    DATA_DIR,
    MAKER_FEE,
    RISK_PCT,
    SLIPPAGE_TAKER,
    START_EQUITY,
    TAKER_FEE,
    TRAIN_END_MS,
    MarketArrays,
    atr_np,
    build_market_arrays,
    compute_htf_bias_closed,
    compute_metrics,
    df_to_md,
    ema_np,
    simulate_trades,
)

SCRIPT_DIR = Path(__file__).resolve().parent
REPORT_V2_PATH = SCRIPT_DIR / "btc_v2_research_report.md"


def detect_5m_min_sl(
    m: MarketArrays,
    windows_tr: list[tuple[int, int]],
    weekdays_only: bool,
    bias_mode: str,
    entry_mode: str,
    min_sl_pct: float,
    max_sl_pct: float = 0.025,
    sweep_lookback: int = 12,
    mss_swing_lb: int = 10,
) -> list[dict]:
    """5m ICT Sweep -> MSS + FVG with strict minimum stop % floor to cap Binance fee/R tax."""
    signals = []
    n = m.n
    h, l, c, o, atr = m.h, m.l, m.c, m.o, m.atr5
    last_sig_bar = -100

    for i in range(max(25, sweep_lookback + mss_swing_lb + 3), n - 2):
        if weekdays_only and m.tr_wd[i] >= 5:
            continue
        min_d = m.tr_min_day[i]
        win_end = 0
        for ws, we in windows_tr:
            if ws <= min_d < we:
                win_end = we
                break
        if win_end == 0 or (i - last_sig_bar < 8):
            continue

        hi_levels = [lv for lv in (m.asia_hi[i], m.lon_hi[i], m.pdh[i]) if not np.isnan(lv)]
        lo_levels = [lv for lv in (m.asia_lo[i], m.lon_lo[i], m.pdl[i]) if not np.isnan(lv)]
        if not hi_levels or not lo_levels:
            continue

        a5 = atr[i]
        if a5 <= 0:
            continue

        body = abs(c[i] - o[i])
        bull_fvg = (l[i] > h[i - 2]) and (c[i] > o[i]) and (body >= 0.35 * a5)
        bear_fvg = (h[i] < l[i - 2]) and (c[i] < o[i]) and (body >= 0.35 * a5)
        if not bull_fvg and not bear_fvg:
            continue

        b4, b1, bs = m.bias4h_ema[i], m.bias1h_ema[i], m.bias4h_struct[i]

        def ok_bias(d: int) -> bool:
            if bias_mode == "4H_1H":
                return b4 == d and b1 == d
            if bias_mode == "4H_EMA":
                return b4 == d or bs == d
            if bias_mode == "4H_DISCOUNT":
                # Also require sweep in discount (for long) or premium (for short) vs PDH/PDL
                if np.isnan(m.pdh[i]) or np.isnan(m.pdl[i]):
                    return b4 == d
                mid = 0.5 * (m.pdh[i] + m.pdl[i])
                return (b4 == d) and ((d == 1 and c[i] <= mid) or (d == -1 and c[i] >= mid))
            return True

        if bull_fvg and ok_bias(1):
            swing_hi = float(np.max(h[i - mss_swing_lb:i]))
            if c[i] > swing_hi:
                win_lo = l[i - sweep_lookback:i]
                sweep_ext = float(np.min(win_lo))
                if any((np.min(win_lo) < lv) and (c[i] > lv) for lv in lo_levels):
                    epx = l[i] if entry_mode == "FVG_EDGE" else 0.5 * (l[i] + h[i - 2])
                    sl_px = sweep_ext - 0.1 * a5
                    sl_pct = (epx - sl_px) / epx
                    if min_sl_pct <= sl_pct <= max_sl_pct:
                        signals.append({
                            "sig_bar": i, "dir": 1, "entry_px": epx, "sl_px": sl_px,
                            "entry_mode": entry_mode, "win_end": win_end, "expiry_bars": 12,
                        })
                        last_sig_bar = i
                        continue

        if bear_fvg and ok_bias(-1):
            swing_lo = float(np.min(l[i - mss_swing_lb:i]))
            if c[i] < swing_lo:
                win_hi = h[i - sweep_lookback:i]
                sweep_ext = float(np.max(win_hi))
                if any((np.max(win_hi) > lv) and (c[i] < lv) for lv in hi_levels):
                    epx = h[i] if entry_mode == "FVG_EDGE" else 0.5 * (h[i] + l[i - 2])
                    sl_px = sweep_ext + 0.1 * a5
                    sl_pct = (sl_px - epx) / epx
                    if min_sl_pct <= sl_pct <= max_sl_pct:
                        signals.append({
                            "sig_bar": i, "dir": -1, "entry_px": epx, "sl_px": sl_px,
                            "entry_mode": entry_mode, "win_end": win_end, "expiry_bars": 12,
                        })
                        last_sig_bar = i

    return signals


def simulate_tf_bars(
    df_tf: pd.DataFrame,
    tf_ms: int,
    m5: MarketArrays,
    mode: str,
    windows_tr: list[tuple[int, int]],
    weekdays_only: bool,
    tp_rr: float,
    be_rr: Optional[float],
    min_sl_pct: float = 0.004,
) -> pd.DataFrame:
    """
    Fast causal simulation directly on 15m or 1H bars (verified against 5m levels).
    Tests:
      - 'M15_SWEEP_MSS' : 15m liquidity sweep of Asia/London/PDH-PDL + 15m MSS/FVG
      - 'H1_TREND_SWEEP': 4H EMA bias + 1H sweep of recent 12-bar/PDH-PDL swing + reversal close
      - 'M15_NY_ORB'    : 15m Opening Range Breakout on US ETF Open (16:30-16:45 TR break during 16:45-20:00 TR)
    """
    open_ms = df_tf["open_time_ms"].values.astype(np.int64)
    o = df_tf["open"].values.astype(np.float64)
    h = df_tf["high"].values.astype(np.float64)
    l = df_tf["low"].values.astype(np.float64)
    c = df_tf["close"].values.astype(np.float64)
    n = len(df_tf)
    atr = atr_np(h, l, c, 14)

    # Align causal 4H bias, PDH/PDL, Asia/Lon levels from m5 array by exact timestamp lookup
    idx5 = np.searchsorted(m5.open_ms, open_ms, side="left")
    idx5 = np.clip(idx5, 0, m5.n - 1)

    tr_ms = open_ms + 3 * 3600 * 1000
    dt_tr = pd.to_datetime(tr_ms, unit="ms", utc=True)
    tr_wd = dt_tr.weekday.values.astype(np.int8)
    tr_min = (dt_tr.hour.values * 60 + dt_tr.minute.values).astype(np.int16)
    tr_day = (tr_ms // 86_400_000).astype(np.int64)

    # Funding aligned
    utc_dt = pd.to_datetime(open_ms, unit="ms", utc=True)
    is_fund = ((utc_dt.hour.values % 8) == 0) & (utc_dt.minute.values == 0)

    # Precompute ORB 16:30-16:45 TR for M15_NY_ORB
    orb_hi = np.full(n, np.nan)
    orb_lo = np.full(n, np.nan)
    cur_d = -1
    cur_oh, cur_ol = np.nan, np.nan
    for i in range(n):
        if tr_day[i] != cur_d:
            cur_d = tr_day[i]
            cur_oh, cur_ol = np.nan, np.nan
        if tr_min[i] > 16 * 60 + 30 and not np.isnan(cur_oh):
            orb_hi[i] = cur_oh
            orb_lo[i] = cur_ol
        if tr_min[i] == 16 * 60 + 30:  # 16:30-16:45 TR candle
            cur_oh, cur_ol = h[i], l[i]

    equity_net = START_EQUITY
    records = []
    busy_until = -1
    orb_traded_day = -1

    for i in range(24, n - 2):
        if i <= busy_until:
            continue
        if weekdays_only and tr_wd[i] >= 5:
            continue

        md = tr_min[i]
        if windows_tr and not any(ws <= md < we for ws, we in windows_tr):
            continue

        j5 = int(idx5[i])
        b4 = int(m5.bias4h_ema[j5])
        b1 = int(m5.bias1h_ema[j5])
        a = atr[i]
        if a <= 0:
            continue

        sig_dir = 0
        epx = 0.0
        sl_px = 0.0
        is_limit = False

        if mode == "M15_SWEEP_MSS":
            hi_lvs = [lv for lv in (m5.asia_hi[j5], m5.lon_hi[j5], m5.pdh[j5]) if not np.isnan(lv)]
            lo_lvs = [lv for lv in (m5.asia_lo[j5], m5.lon_lo[j5], m5.pdl[j5]) if not np.isnan(lv)]
            if not hi_lvs or not lo_lvs:
                continue
            body = abs(c[i] - o[i])
            if (l[i] > h[i - 2]) and (c[i] > o[i]) and (body >= 0.35 * a) and (b4 == 1):
                if c[i] > float(np.max(h[i - 6:i])):
                    wlo = l[i - 8:i]
                    if any(np.min(wlo) < lv and c[i] > lv for lv in lo_lvs):
                        sig_dir = 1
                        epx = l[i]
                        sl_px = float(np.min(wlo)) - 0.1 * a
                        is_limit = True
            elif (h[i] < l[i - 2]) and (c[i] < o[i]) and (body >= 0.35 * a) and (b4 == -1):
                if c[i] < float(np.min(l[i - 6:i])):
                    whi = h[i - 8:i]
                    if any(np.max(whi) > lv and c[i] < lv for lv in hi_lvs):
                        sig_dir = -1
                        epx = h[i]
                        sl_px = float(np.max(whi)) + 0.1 * a
                        is_limit = True

        elif mode == "H1_TREND_SWEEP":
            # Similar to XAU S2_H1_Trend_Sweep: 4H trend bias + 1H pullback sweep of recent 12-bar/PDL/PDH + reversal bar
            swing_lo_prev = float(np.min(l[i - 12:i]))
            swing_hi_prev = float(np.max(h[i - 12:i]))
            if b4 == 1 and l[i] < swing_lo_prev and c[i] > swing_lo_prev and c[i] > o[i]:
                sig_dir = 1
                epx = c[i]
                sl_px = l[i] - 0.15 * a
                is_limit = False
            elif b4 == -1 and h[i] > swing_hi_prev and c[i] < swing_hi_prev and c[i] < o[i]:
                sig_dir = -1
                epx = c[i]
                sl_px = h[i] + 0.15 * a
                is_limit = False

        elif mode == "M15_NY_ORB":
            if tr_day[i] == orb_traded_day or np.isnan(orb_hi[i]):
                continue
            oh, ol = orb_hi[i], orb_lo[i]
            rng = oh - ol
            if rng <= 0 or (rng / c[i]) < min_sl_pct:
                continue
            if c[i] > oh and b4 == 1 and (c[i] - oh) < 0.8 * rng:
                sig_dir = 1
                epx = c[i]
                sl_px = max(ol, oh - 0.75 * rng)
                is_limit = False
                orb_traded_day = int(tr_day[i])
            elif c[i] < ol and b4 == -1 and (ol - c[i]) < 0.8 * rng:
                sig_dir = -1
                epx = c[i]
                sl_px = min(oh, ol + 0.75 * rng)
                is_limit = False
                orb_traded_day = int(tr_day[i])

        if sig_dir == 0:
            continue

        sl_pct = abs(epx - sl_px) / epx
        if sl_pct < min_sl_pct or sl_pct > 0.04:
            continue

        # Entry fill
        fill_bar = -1
        actual_entry = epx
        if not is_limit:
            fill_bar = i + 1
            actual_entry = o[fill_bar] * (1.0 + sig_dir * SLIPPAGE_TAKER)
            if (sig_dir == 1 and actual_entry <= sl_px) or (sig_dir == -1 and actual_entry >= sl_px):
                continue
        else:
            for j in range(i + 1, min(n - 1, i + 8) + 1):
                if sig_dir == 1:
                    if l[j] <= sl_px:
                        break
                    if l[j] <= epx <= h[j] or o[j] <= epx:
                        actual_entry = min(o[j], epx) if o[j] < epx else epx
                        fill_bar = j
                        break
                else:
                    if h[j] >= sl_px:
                        break
                    if l[j] <= epx <= h[j] or o[j] >= epx:
                        actual_entry = max(o[j], epx) if o[j] > epx else epx
                        fill_bar = j
                        break

        if fill_bar < 0:
            continue

        risk_dist = abs(actual_entry - sl_px)
        tp_px = actual_entry + sig_dir * tp_rr * risk_dist
        risk_usd = equity_net * RISK_PCT
        qty = risk_usd / risk_dist
        notional_entry = qty * actual_entry
        entry_fee_rate = TAKER_FEE if not is_limit else MAKER_FEE

        cur_sl = sl_px
        exit_bar = -1
        exit_px = actual_entry
        exit_type = "MAX_HOLD"
        fund_cost = 0.0
        mfe_r = 0.0

        max_hold_bars = 168 if tf_ms == 3600 * 1000 else 672
        for k in range(fill_bar + 1, min(n - 1, fill_bar + max_hold_bars) + 1):
            if is_fund[k]:
                fund_cost += sig_dir * notional_entry * m5.funding_rate[int(idx5[k])]

            if sig_dir == 1 and l[k] <= cur_sl:
                exit_bar = k
                exit_px = min(o[k], cur_sl) * (1.0 - SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl < actual_entry else "BE"
                break
            if sig_dir == -1 and h[k] >= cur_sl:
                exit_bar = k
                exit_px = max(o[k], cur_sl) * (1.0 + SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl > actual_entry else "BE"
                break

            if sig_dir == 1 and h[k] >= tp_px:
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break
            if sig_dir == -1 and l[k] <= tp_px:
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break

            fav = ((h[k] - actual_entry) if sig_dir == 1 else (actual_entry - l[k])) / risk_dist
            if fav > mfe_r:
                mfe_r = fav
            if be_rr is not None and mfe_r >= be_rr:
                be_px = actual_entry + sig_dir * 0.05 * risk_dist
                if (sig_dir == 1 and be_px > cur_sl) or (sig_dir == -1 and be_px < cur_sl):
                    cur_sl = be_px

        if exit_bar < 0:
            exit_bar = min(n - 1, fill_bar + max_hold_bars)
            exit_px = c[exit_bar] * (1.0 - sig_dir * SLIPPAGE_TAKER)

        clean_exit = tp_px if exit_type == "TP" else (cur_sl if exit_type in ("SL", "BE") else c[exit_bar])
        clean_entry = epx if is_limit else o[fill_bar]
        raw_usd = (START_EQUITY * RISK_PCT / abs(clean_entry - sl_px)) * sig_dir * (clean_exit - clean_entry)

        exit_fee_rate = MAKER_FEE if exit_type == "TP" else TAKER_FEE
        fees_usd = notional_entry * entry_fee_rate + qty * exit_px * exit_fee_rate + fund_cost
        net_usd = qty * sig_dir * (exit_px - actual_entry) - fees_usd

        equity_net += net_usd
        busy_until = exit_bar
        entry_ms = int(open_ms[fill_bar])
        yr = datetime.fromtimestamp(entry_ms / 1000.0, tz=timezone.utc).year
        records.append({
            "entry_ms": entry_ms,
            "year": yr,
            "split": "TRAIN" if entry_ms < TRAIN_END_MS else "BLIND_OOS",
            "dir": sig_dir,
            "exit_type": exit_type,
            "raw_usd": raw_usd,
            "net_usd": net_usd,
            "fees_usd": fees_usd,
            "net_r": net_usd / risk_usd if risk_usd > 0 else 0.0,
        })

    return pd.DataFrame(records)


def main() -> int:
    m5 = build_market_arrays()
    df15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df1h = pd.read_csv(DATA_DIR / "BTCUSDT_1h.csv")

    W_NY15_18 = [(15 * 60, 18 * 60)]
    W_ETF1630_1930 = [(16 * 60 + 30, 19 * 60 + 30)]
    W_US_WIDE = [(15 * 60, 20 * 60)]
    W_ORB_WAIT = [(16 * 60 + 45, 20 * 60)]

    results = []
    logs = {}

    # Part A: 5m with Min SL Floor
    configs_5m = [
        ("V2_5m_ETF_SL045", W_ETF1630_1930, True, "4H_1H", "FVG_EDGE", 0.0045),
        ("V2_5m_ETF_SL065", W_ETF1630_1930, True, "4H_1H", "FVG_EDGE", 0.0065),
        ("V2_5m_NY15_SL045", W_NY15_18, True, "4H_EMA", "FVG_EDGE", 0.0045),
        ("V2_5m_NY15_DISC_SL045", W_NY15_18, True, "4H_DISCOUNT", "FVG_EDGE", 0.0045),
        ("V2_5m_USWIDE_SL050", W_US_WIDE, True, "4H_1H", "FVG_EDGE", 0.0050),
    ]
    for cname, wins, wk, bm, em, msl in configs_5m:
        sigs = detect_5m_min_sl(m5, wins, wk, bm, em, msl)
        for ename, rr, be in [("RR20_BE15", 2.0, 1.5), ("RR20_NOBE", 2.0, None)]:
            df_tr = simulate_trades(m5, sigs, rr, be)
            logs[(cname, ename)] = df_tr
            t_tr = compute_metrics(df_tr if df_tr.empty else df_tr[df_tr["split"] == "TRAIN"])
            t_oo = compute_metrics(df_tr if df_tr.empty else df_tr[df_tr["split"] == "BLIND_OOS"])
            results.append({
                "Model": cname, "Exit": ename,
                "TR_N": t_tr["Trades"], "TR_Win%": t_tr["Win%"], "TR_Raw$": t_tr["Raw_$"], "TR_Net$": t_tr["Net_$"], "TR_PF": t_tr["PF_Net"], "TR_DD%": t_tr["MaxDD%"],
                "OOS_N": t_oo["Trades"], "OOS_Win%": t_oo["Win%"], "OOS_Raw$": t_oo["Raw_$"], "OOS_Net$": t_oo["Net_$"], "OOS_PF": t_oo["PF_Net"], "OOS_DD%": t_oo["MaxDD%"],
                "ALL_Net$": t_tr["Net_$"] + t_oo["Net_$"],
            })

    # Part B: 15m and 1H executions
    configs_htf = [
        ("V2_15m_SWEEP_USWIDE", df15, 900_000, "M15_SWEEP_MSS", W_US_WIDE, True, 0.0045),
        ("V2_15m_SWEEP_24H_WK", df15, 900_000, "M15_SWEEP_MSS", [], True, 0.0045),
        ("V2_15m_NY_ORB_1630",  df15, 900_000, "M15_NY_ORB", W_ORB_WAIT, True, 0.0040),
        ("V2_1H_SWEEP_WKDAY",   df1h, 3_600_000, "H1_TREND_SWEEP", [], True, 0.0050),
        ("V2_1H_SWEEP_7DAY",    df1h, 3_600_000, "H1_TREND_SWEEP", [], False, 0.0050),
        ("V2_1H_SWEEP_US_EU",   df1h, 3_600_000, "H1_TREND_SWEEP", [(10*60, 21*60)], True, 0.0050),
    ]
    for cname, dftf, tfms, mode, wins, wk, msl in configs_htf:
        for ename, rr, be in [("RR20_BE15", 2.0, 1.5), ("RR20_NOBE", 2.0, None), ("RR25_NOBE", 2.5, None)]:
            df_tr = simulate_tf_bars(dftf, tfms, m5, mode, wins, wk, rr, be, min_sl_pct=msl)
            logs[(cname, ename)] = df_tr
            t_tr = compute_metrics(df_tr if df_tr.empty else df_tr[df_tr["split"] == "TRAIN"])
            t_oo = compute_metrics(df_tr if df_tr.empty else df_tr[df_tr["split"] == "BLIND_OOS"])
            results.append({
                "Model": cname, "Exit": ename,
                "TR_N": t_tr["Trades"], "TR_Win%": t_tr["Win%"], "TR_Raw$": t_tr["Raw_$"], "TR_Net$": t_tr["Net_$"], "TR_PF": t_tr["PF_Net"], "TR_DD%": t_tr["MaxDD%"],
                "OOS_N": t_oo["Trades"], "OOS_Win%": t_oo["Win%"], "OOS_Raw$": t_oo["Raw_$"], "OOS_Net$": t_oo["Net_$"], "OOS_PF": t_oo["PF_Net"], "OOS_DD%": t_oo["MaxDD%"],
                "ALL_Net$": t_tr["Net_$"] + t_oo["Net_$"],
            })

    res_df = pd.DataFrame(results).sort_values("TR_Net$", ascending=False).reset_index(drop=True)
    top1 = (str(res_df.iloc[0]["Model"]), str(res_df.iloc[0]["Exit"]))
    top2 = (str(res_df.iloc[1]["Model"]), str(res_df.iloc[1]["Exit"]))
    m15_be = ("V2_15m_SWEEP_USWIDE", "RR20_BE15")
    m15_rr25 = ("V2_15m_SWEEP_USWIDE", "RR25_NOBE")

    def yearly_df(key):
        d = logs[key]
        if d.empty:
            return pd.DataFrame()
        out = []
        for yr, grp in d.groupby("year"):
            met = compute_metrics(grp)
            out.append({
                "Year": int(yr), "Split": grp["split"].iloc[0],
                "Trades": met["Trades"], "Win%": met["Win%"],
                "Raw_$": met["Raw_$"], "Net_$": met["Net_$"],
                "PF_Net": met["PF_Net"], "MaxDD%": met["MaxDD%"],
            })
        return pd.DataFrame(out)

    now_tr = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_tr} -->",
        "# BTCUSDT (Binance) V2 Maliyet-Tabanlı İyileştirme Raporu (`5m Min-SL` + `15m` + `1H`)",
        "",
        "## 1. Tüm V2 Strateji Matrisi (`TRAIN Net $` Sıralı)",
        df_to_md(res_df),
        "",
        f"## 2. TRAIN #1 Yıllık Döküm: `{top1[0]} + {top1[1]}`",
        df_to_md(yearly_df(top1)),
        "",
        f"## 3. TRAIN #2 Yıllık Döküm: `{top2[0]} + {top2[1]}`",
        df_to_md(yearly_df(top2)),
        "",
        f"## 4. `15m` Ana Motor Yıllık Döküm (BE15): `{m15_be[0]} + {m15_be[1]}`",
        df_to_md(yearly_df(m15_be)),
        "",
        f"## 5. `15m` Ana Motor Yıllık Döküm (RR2.5): `{m15_rr25[0]} + {m15_rr25[1]}`",
        df_to_md(yearly_df(m15_rr25)),
        "",
    ]
    REPORT_V2_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_V2_PATH}")
    print(res_df.head(10).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
