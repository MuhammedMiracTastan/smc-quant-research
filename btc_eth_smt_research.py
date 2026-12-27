# Tarih / Saat: 2026-12-04 18:23 (+03:00)
"""
BTCUSDT <-> ETHUSDT SMT Backtest & ETH Manipulation Forensics (2021-2026 Binance Futures)
Zero paid APIs, zero lookahead, realistic Maker/Taker + slippage + real 8h Funding.

Part 1: Auto-fetches cached ETHUSDT 15m klines (+ 8h funding) matching BTCUSDT_15m.csv coverage.
Part 2: Evaluates whether BTC <-> ETH SMT improves BTC's proven V2_15m_SWEEP_USWIDE engine:
  - BTC_BASELINE (No SMT)
  - BTC_ONLY_SMT_ANY
  - BTC_NO_SMT_SYNCED
  - BTC_ONLY_BTC_SWP_ETH_HOLD
Part 3: Runs identical M15_SWEEP_MSS engine on ETHUSDT standalone (SL>=0.45% and SL>=0.65%)
        and measures Volatility (ATR%), Wick/Body stop-hunt noise, and Post-SL 2R Reversal Rate.
"""

from __future__ import annotations

import csv
import io
import json
import math
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from btc_fetch_data import http_get_bytes, iter_months, parse_funding_zip
from btc_v1_research import (
    DATA_DIR,
    MAKER_FEE,
    RISK_PCT,
    SLIPPAGE_TAKER,
    START_EQUITY,
    TAKER_FEE,
    TRAIN_END_MS,
    atr_np,
    compute_htf_bias_closed,
    compute_metrics,
    df_to_md,
)

SCRIPT_DIR = Path(__file__).resolve().parent
CACHE_ETH_DIR = DATA_DIR / "cache_monthly_eth"
REPORT_PATH = SCRIPT_DIR / "btc_eth_smt_report.md"


def _parse_kline_zip(raw_zip: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        names = [nm for nm in zf.namelist() if nm.endswith(".csv")]
        if not names:
            return pd.DataFrame()
        with zf.open(names[0]) as f:
            reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8", errors="replace"))
            rows = []
            for row in reader:
                if not row or not row[0].strip()[:1].isdigit():
                    continue
                ts = int(float(row[0]))
                if ts > 10**14:
                    ts //= 1000
                rows.append((ts, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])))
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=["open_time_ms", "open", "high", "low", "close", "volume"])


def _fetch_one_eth_month(ym: str) -> pd.DataFrame:
    CACHE_ETH_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_ETH_DIR / f"ETHUSDT-15m-{ym}.csv"
    if cached.exists() and cached.stat().st_size > 32:
        return pd.read_csv(cached)
    url_fut = f"https://data.binance.vision/data/futures/um/monthly/klines/ETHUSDT/15m/ETHUSDT-15m-{ym}.zip"
    st, raw, _ = http_get_bytes(url_fut, retries=2)
    if st == 404 or st != 200 or not raw:
        url_spot = f"https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/15m/ETHUSDT-15m-{ym}.zip"
        st, raw, _ = http_get_bytes(url_spot, retries=2)
    if st == 200 and raw:
        df = _parse_kline_zip(raw)
        if not df.empty:
            df.to_csv(cached, index=False)
            return df
    return pd.DataFrame()


def _fetch_eth_tail_rest(start_ms: int, end_ms: int) -> pd.DataFrame:
    rows = []
    cur = start_ms
    bar_ms = 15 * 60 * 1000
    while cur <= end_ms:
        url = f"https://fapi.binance.com/fapi/v1/klines?symbol=ETHUSDT&interval=15m&startTime={cur}&endTime={end_ms}&limit=1500"
        st, raw, _ = http_get_bytes(url, retries=2)
        if st != 200 or not raw:
            break
        data = json.loads(raw.decode("utf-8"))
        if not data:
            break
        max_ts = cur
        for k in data:
            ts = int(k[0])
            if ts <= end_ms:
                rows.append((ts, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
            if ts > max_ts:
                max_ts = ts
        if len(data) < 1500 or max_ts <= cur:
            break
        cur = max_ts + bar_ms
        time.sleep(0.05)
    return pd.DataFrame(rows, columns=["open_time_ms", "open", "high", "low", "close", "volume"])


def _fetch_one_eth_fund(ym: str) -> pd.DataFrame:
    CACHE_ETH_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_ETH_DIR / f"ETHUSDT-funding-{ym}.csv"
    if cached.exists() and cached.stat().st_size > 16:
        return pd.read_csv(cached)
    url = f"https://data.binance.vision/data/futures/um/monthly/fundingRate/ETHUSDT/ETHUSDT-fundingRate-{ym}.zip"
    st, raw, _ = http_get_bytes(url, retries=2)
    if st == 200 and raw:
        df = parse_funding_zip(raw)
        if not df.empty:
            df.to_csv(cached, index=False)
            return df
    return pd.DataFrame()


def ensure_eth_data(btc15_min_ms: int, btc15_max_ms: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    eth_p = DATA_DIR / "ETHUSDT_15m.csv"
    eth_f_p = DATA_DIR / "ETHUSDT_funding.csv"

    start_ym = datetime.fromtimestamp(btc15_min_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m")
    end_ym = datetime.fromtimestamp(btc15_max_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m")
    months = iter_months(start_ym, end_ym)

    if eth_p.exists() and eth_p.stat().st_size > 1_000_000:
        df_eth = pd.read_csv(eth_p)
    else:
        print(f"[FETCH] Downloading ETHUSDT 15m ({start_ym} .. {end_ym})...")
        frames = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_fetch_one_eth_month, ym) for ym in months]
            for fut in as_completed(futs):
                part = fut.result()
                if not part.empty:
                    frames.append(part)
        df_eth = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        if not df_eth.empty:
            df_eth.drop_duplicates(subset=["open_time_ms"], inplace=True)
            df_eth.sort_values("open_time_ms", inplace=True)
            max_cached = int(df_eth["open_time_ms"].max())
            if max_cached < btc15_max_ms:
                tail = _fetch_eth_tail_rest(max_cached + 15 * 60 * 1000, btc15_max_ms)
                if not tail.empty:
                    df_eth = pd.concat([df_eth, tail], ignore_index=True)
        df_eth = df_eth[(df_eth["open_time_ms"] >= btc15_min_ms) & (df_eth["open_time_ms"] <= btc15_max_ms)]
        df_eth.drop_duplicates(subset=["open_time_ms"], inplace=True)
        df_eth.sort_values("open_time_ms", inplace=True)
        df_eth.reset_index(drop=True, inplace=True)
        df_eth.to_csv(eth_p, index=False)
        print(f"[SAVED] {eth_p} ({len(df_eth):,} bars)")

    if eth_f_p.exists() and eth_f_p.stat().st_size > 10_000:
        df_ef = pd.read_csv(eth_f_p)
    else:
        f_frames = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_fetch_one_eth_fund, ym) for ym in months]
            for fut in as_completed(futs):
                part = fut.result()
                if not part.empty:
                    f_frames.append(part)
        df_ef = pd.concat(f_frames, ignore_index=True) if f_frames else pd.DataFrame(columns=["calc_time_ms", "funding_rate"])
        if not df_ef.empty:
            df_ef.drop_duplicates(subset=["calc_time_ms"], inplace=True)
            df_ef.sort_values("calc_time_ms", inplace=True)
            df_ef.reset_index(drop=True, inplace=True)
        df_ef.to_csv(eth_f_p, index=False)

    return df_eth, df_ef


def build_causal_15m_context(df15: pd.DataFrame, df_fund: pd.DataFrame) -> dict:
    """Strictly causal 4H EMA20/50 bias, D1 PDH/PDL, Asia (03-10 TR), London (10-15 TR), and funding on 15m bars."""
    ms = df15["open_time_ms"].values.astype(np.int64)
    o = df15["open"].values.astype(np.float64)
    h = df15["high"].values.astype(np.float64)
    l = df15["low"].values.astype(np.float64)
    c = df15["close"].values.astype(np.float64)
    n = len(df15)
    atr = atr_np(h, l, c, 14)

    df_idx = df15.copy()
    df_idx["dt"] = pd.to_datetime(ms, unit="ms", utc=True)
    df_idx.set_index("dt", inplace=True)

    df4h = df_idx.resample("4h", label="left", closed="left").agg(
        open_time_ms=("open_time_ms", "first"),
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
    ).dropna().reset_index(drop=True)
    h4_close, h4_ema, _ = compute_htf_bias_closed(df4h, 4 * 3600 * 1000)
    idx4 = np.searchsorted(h4_close, ms, side="right") - 1
    bias4h = np.where(idx4 >= 0, h4_ema[np.maximum(idx4, 0)], 0).astype(np.int8)

    df1d = df_idx.resample("1D", label="left", closed="left").agg(
        open_time_ms=("open_time_ms", "first"),
        high=("high", "max"),
        low=("low", "min"),
    ).dropna().reset_index(drop=True)
    d1_close = df1d["open_time_ms"].values.astype(np.int64) + 86_400_000
    d1_h = df1d["high"].values.astype(np.float64)
    d1_l = df1d["low"].values.astype(np.float64)
    idxd = np.searchsorted(d1_close, ms, side="right") - 1
    pdh = np.where(idxd >= 0, d1_h[np.maximum(idxd, 0)], np.nan)
    pdl = np.where(idxd >= 0, d1_l[np.maximum(idxd, 0)], np.nan)

    tr_ms = ms + 3 * 3600 * 1000
    dt_tr = pd.to_datetime(tr_ms, unit="ms", utc=True)
    tr_wd = dt_tr.weekday.values.astype(np.int8)
    tr_min = (dt_tr.hour.values * 60 + dt_tr.minute.values).astype(np.int16)
    tr_day = (tr_ms // 86_400_000).astype(np.int64)

    asia_hi = np.full(n, np.nan)
    asia_lo = np.full(n, np.nan)
    lon_hi = np.full(n, np.nan)
    lon_lo = np.full(n, np.nan)
    cur_d, a_h, a_l, l_h, l_l = -1, np.nan, np.nan, np.nan, np.nan
    for i in range(n):
        d, m = int(tr_day[i]), int(tr_min[i])
        if d != cur_d:
            cur_d, a_h, a_l, l_h, l_l = d, np.nan, np.nan, np.nan, np.nan
        if m >= 600 and not np.isnan(a_h):
            asia_hi[i], asia_lo[i] = a_h, a_l
        if m >= 900 and not np.isnan(l_h):
            lon_hi[i], lon_lo[i] = l_h, l_l
        if 180 <= m < 600:
            a_h = h[i] if np.isnan(a_h) else max(a_h, h[i])
            a_l = l[i] if np.isnan(a_l) else min(a_l, l[i])
        elif 600 <= m < 900:
            l_h = h[i] if np.isnan(l_h) else max(l_h, h[i])
            l_l = l[i] if np.isnan(l_l) else min(l_l, l[i])

    utc_dt = pd.to_datetime(ms, unit="ms", utc=True)
    is_fund = ((utc_dt.hour.values % 8) == 0) & (utc_dt.minute.values == 0)
    fund_rate = np.zeros(n, dtype=np.float64)
    if not df_fund.empty:
        f_ts = df_fund["calc_time_ms"].values.astype(np.int64)
        f_rt = df_fund["funding_rate"].values.astype(np.float64)
        idx_f = np.searchsorted(f_ts, ms)
        ok = (idx_f < len(f_ts)) & (np.abs(f_ts[np.minimum(idx_f, len(f_ts) - 1)] - ms) <= 60_000)
        fund_rate[ok] = f_rt[idx_f[ok]]

    return {
        "n": n, "ms": ms, "o": o, "h": h, "l": l, "c": c, "atr": atr,
        "bias4h": bias4h, "pdh": pdh, "pdl": pdl,
        "asia_hi": asia_hi, "asia_lo": asia_lo, "lon_hi": lon_hi, "lon_lo": lon_lo,
        "tr_wd": tr_wd, "tr_min": tr_min, "is_fund": is_fund, "fund_rate": fund_rate,
    }


def detect_15m_sweep_signals(
    ctx: dict,
    min_sl_pct: float,
    smt_pair_ctx: Optional[dict] = None,
    smt_mode: str = "NONE",  # NONE | ONLY_SMT_ANY | NO_SMT | ONLY_PRI_SWP_SEC_HOLD
) -> list[dict]:
    """Detect causal M15_SWEEP_MSS signals in US wide window (15:00-20:00 TR, Mon-Fri) with optional causal SMT."""
    n = ctx["n"]
    o, h, l, c, atr = ctx["o"], ctx["h"], ctx["l"], ctx["c"], ctx["atr"]
    b4 = ctx["bias4h"]
    wd, tm = ctx["tr_wd"], ctx["tr_min"]

    has_pair = smt_pair_ctx is not None
    if has_pair:
        ph, pl = smt_pair_ctx["h"], smt_pair_ctx["l"]

    signals = []
    for i in range(40, n - 2):
        if wd[i] >= 5 or not (15 * 60 <= tm[i] < 20 * 60):
            continue
        a = atr[i]
        if a <= 0:
            continue
        hi_lvs = [lv for lv in (ctx["asia_hi"][i], ctx["lon_hi"][i], ctx["pdh"][i]) if not np.isnan(lv)]
        lo_lvs = [lv for lv in (ctx["asia_lo"][i], ctx["lon_lo"][i], ctx["pdl"][i]) if not np.isnan(lv)]
        if not hi_lvs or not lo_lvs:
            continue

        body = abs(c[i] - o[i])
        sig_dir, epx, sl_px = 0, 0.0, 0.0
        if (l[i] > h[i - 2]) and (c[i] > o[i]) and (body >= 0.35 * a) and (b4[i] == 1):
            if c[i] > float(np.max(h[i - 6 : i])):
                wlo = l[i - 8 : i]
                if any(np.min(wlo) < lv and c[i] > lv for lv in lo_lvs):
                    sig_dir, epx, sl_px = 1, l[i], float(np.min(wlo)) - 0.1 * a
        elif (h[i] < l[i - 2]) and (c[i] < o[i]) and (body >= 0.35 * a) and (b4[i] == -1):
            if c[i] < float(np.min(l[i - 6 : i])):
                whi = h[i - 8 : i]
                if any(np.max(whi) > lv and c[i] < lv for lv in hi_lvs):
                    sig_dir, epx, sl_px = -1, h[i], float(np.max(whi)) + 0.1 * a

        if sig_dir == 0:
            continue
        sl_pct = abs(epx - sl_px) / epx
        if sl_pct < min_sl_pct or sl_pct > 0.04:
            continue

        if has_pair and smt_mode != "NONE":
            if sig_dir == 1:
                p_rec, p_prv = float(np.min(l[i - 11 : i + 1])), float(np.min(l[i - 35 : i - 11]))
                s_rec, s_prv = float(np.min(pl[i - 11 : i + 1])), float(np.min(pl[i - 35 : i - 11]))
                pri_swp_sec_hold = (p_rec < p_prv) and (s_rec > s_prv)
                any_smt = pri_swp_sec_hold or ((s_rec < s_prv) and (p_rec > p_prv))
            else:
                p_rec, p_prv = float(np.max(h[i - 11 : i + 1])), float(np.max(h[i - 35 : i - 11]))
                s_rec, s_prv = float(np.max(ph[i - 11 : i + 1])), float(np.max(ph[i - 35 : i - 11]))
                pri_swp_sec_hold = (p_rec > p_prv) and (s_rec < s_prv)
                any_smt = pri_swp_sec_hold or ((s_rec > s_prv) and (p_rec < p_prv))

            if smt_mode == "ONLY_SMT_ANY" and not any_smt:
                continue
            if smt_mode == "NO_SMT" and any_smt:
                continue
            if smt_mode == "ONLY_PRI_SWP_SEC_HOLD" and not pri_swp_sec_hold:
                continue

        signals.append({"sig_bar": i, "dir": sig_dir, "entry_px": epx, "sl_px": sl_px})
    return signals


def simulate_split(ctx: dict, signals: list[dict], tp_rr: float, be_rr: Optional[float], split_name: str) -> tuple[pd.DataFrame, dict]:
    """Isolated TRAIN or BLIND_OOS simulation starting at $10,000, tracking post-SL 2R stop-hunt rate."""
    ms, o, h, l, c = ctx["ms"], ctx["o"], ctx["h"], ctx["l"], ctx["c"]
    is_fund, fund_rate, n = ctx["is_fund"], ctx["fund_rate"], ctx["n"]

    equity_net = START_EQUITY
    busy_until = -1
    records = []
    sl_total, sl_then_tp2_16b = 0, 0

    for sig in signals:
        i = sig["sig_bar"]
        if i <= busy_until or i + 2 >= n:
            continue
        sig_ms = int(ms[i])
        in_train = sig_ms < TRAIN_END_MS
        if (split_name == "TRAIN" and not in_train) or (split_name == "BLIND_OOS" and in_train):
            continue

        d, epx, sl_px = sig["dir"], sig["entry_px"], sig["sl_px"]
        fill_bar, actual_entry = -1, epx
        for j in range(i + 1, min(n - 1, i + 8) + 1):
            if d == 1:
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
        fill_ms = int(ms[fill_bar])
        if (split_name == "TRAIN" and fill_ms >= TRAIN_END_MS) or (split_name == "BLIND_OOS" and fill_ms < TRAIN_END_MS):
            continue

        rd = abs(actual_entry - sl_px)
        tp_px = actual_entry + d * tp_rr * rd
        tp2_px = actual_entry + d * 2.0 * rd
        risk_usd = equity_net * RISK_PCT
        qty = risk_usd / rd
        notional_entry = qty * actual_entry

        cur_sl = sl_px
        exit_bar, exit_px, exit_type = -1, actual_entry, "MAX_HOLD"
        fund_cost, mfe_r = 0.0, 0.0

        for k in range(fill_bar + 1, min(n - 1, fill_bar + 672) + 1):
            if is_fund[k]:
                fund_cost += d * notional_entry * fund_rate[k]
            if d == 1 and l[k] <= cur_sl:
                exit_bar = k
                exit_px = min(o[k], cur_sl) * (1.0 - SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl < actual_entry else "BE"
                break
            if d == -1 and h[k] >= cur_sl:
                exit_bar = k
                exit_px = max(o[k], cur_sl) * (1.0 + SLIPPAGE_TAKER)
                exit_type = "SL" if cur_sl > actual_entry else "BE"
                break
            if (d == 1 and h[k] >= tp_px) or (d == -1 and l[k] <= tp_px):
                exit_bar = k
                exit_px = tp_px
                exit_type = "TP"
                break
            fav = ((h[k] - actual_entry) if d == 1 else (actual_entry - l[k])) / rd
            mfe_r = max(mfe_r, fav)
            if be_rr is not None and mfe_r >= be_rr:
                be_px = actual_entry + d * 0.05 * rd
                if (d == 1 and be_px > cur_sl) or (d == -1 and be_px < cur_sl):
                    cur_sl = be_px

        if exit_bar < 0:
            exit_bar = min(n - 1, fill_bar + 672)
            exit_px = c[exit_bar] * (1.0 - d * SLIPPAGE_TAKER)

        if exit_type == "SL":
            sl_total += 1
            hi_end = min(n, exit_bar + 17)
            if hi_end > exit_bar + 1:
                if (d == 1 and np.max(h[exit_bar + 1 : hi_end]) >= tp2_px) or (d == -1 and np.min(l[exit_bar + 1 : hi_end]) <= tp2_px):
                    sl_then_tp2_16b += 1

        clean_exit = tp_px if exit_type == "TP" else (cur_sl if exit_type in ("SL", "BE") else c[exit_bar])
        raw_usd = (START_EQUITY * RISK_PCT / abs(epx - sl_px)) * d * (clean_exit - epx)
        exit_fee_rate = MAKER_FEE if exit_type == "TP" else TAKER_FEE
        fees_usd = notional_entry * MAKER_FEE + qty * exit_px * exit_fee_rate + fund_cost
        net_usd = qty * d * (exit_px - actual_entry) - fees_usd

        equity_net += net_usd
        busy_until = exit_bar
        records.append({
            "entry_ms": fill_ms,
            "year": datetime.fromtimestamp(fill_ms / 1000.0, tz=timezone.utc).year,
            "split": split_name,
            "dir": d,
            "exit_type": exit_type,
            "raw_usd": raw_usd,
            "net_usd": net_usd,
            "fees_usd": fees_usd,
            "net_r": net_usd / risk_usd if risk_usd > 0 else 0.0,
        })

    df_rec = pd.DataFrame(records)
    met = compute_metrics(df_rec)
    met["StopHunt%"] = (100.0 * sl_then_tp2_16b / sl_total) if sl_total > 0 else 0.0
    met["SL_Cnt"] = sl_total
    return df_rec, met


def candle_forensics(ctx: dict, name: str) -> dict:
    """Measure US session (15-20 TR, Mon-Fri) 15m ATR% and wickiness metrics."""
    mask = (ctx["tr_wd"] < 5) & (ctx["tr_min"] >= 15 * 60) & (ctx["tr_min"] < 20 * 60)
    o, h, l, c, atr = ctx["o"][mask], ctx["h"][mask], ctx["l"][mask], ctx["c"][mask], ctx["atr"][mask]
    body = np.maximum(np.abs(c - o), c * 1e-5)
    wick = (h - np.maximum(o, c)) + (np.minimum(o, c) - l)
    wb_ratio = wick / body
    atr_pct = 100.0 * atr / np.maximum(c, 1e-6)
    return {
        "Symbol": name,
        "US_15m_Bars": int(len(o)),
        "Median_ATR%": float(np.median(atr_pct)),
        "P90_ATR%": float(np.percentile(atr_pct, 90)),
        "Median_Wick/Body": float(np.median(wb_ratio)),
        "ExtremeWick(>=3x)%": float(100.0 * np.mean(wb_ratio >= 3.0)),
    }


def main() -> int:
    df_btc15 = pd.read_csv(DATA_DIR / "BTCUSDT_15m.csv")
    df_btc_f = pd.read_csv(DATA_DIR / "BTCUSDT_funding.csv")
    b_min, b_max = int(df_btc15["open_time_ms"].min()), int(df_btc15["open_time_ms"].max())
    df_eth15, df_eth_f = ensure_eth_data(b_min, b_max)

    # Exact timestamp alignment on common 15m bars
    common_ms = np.intersect1d(df_btc15["open_time_ms"].values.astype(np.int64), df_eth15["open_time_ms"].values.astype(np.int64))
    df_btc15 = df_btc15[df_btc15["open_time_ms"].isin(common_ms)].sort_values("open_time_ms").reset_index(drop=True)
    df_eth15 = df_eth15[df_eth15["open_time_ms"].isin(common_ms)].sort_values("open_time_ms").reset_index(drop=True)
    print(f"[ALIGN] BTC & ETH exact aligned 15m bars: {len(df_btc15):,}")

    ctx_btc = build_causal_15m_context(df_btc15, df_btc_f)
    ctx_eth = build_causal_15m_context(df_eth15, df_eth_f)

    exits = [("RR25_NOBE", 2.5, None), ("RR20_BE15", 2.0, 1.5)]
    tests = [
        ("1_BTC_BASELINE_NOSMT", ctx_btc, None, "NONE", 0.0045),
        ("2_BTC_ONLY_SMT_ANY", ctx_btc, ctx_eth, "ONLY_SMT_ANY", 0.0045),
        ("3_BTC_NO_SMT_SYNCED", ctx_btc, ctx_eth, "NO_SMT", 0.0045),
        ("4_BTC_SWP_ETH_HOLD", ctx_btc, ctx_eth, "ONLY_PRI_SWP_SEC_HOLD", 0.0045),
        ("5_ETH_STANDALONE_SL045", ctx_eth, None, "NONE", 0.0045),
        ("6_ETH_STANDALONE_SL065", ctx_eth, None, "NONE", 0.0065),
    ]

    rows = []
    for tname, p_ctx, s_ctx, smode, min_sl in tests:
        sigs = detect_15m_sweep_signals(p_ctx, min_sl_pct=min_sl, smt_pair_ctx=s_ctx, smt_mode=smode)
        print(f"  [SIG] {tname:<24}: {len(sigs)} signals")
        for ename, rr, berr in exits:
            _, tr_m = simulate_split(p_ctx, sigs, rr, berr, "TRAIN")
            _, oo_m = simulate_split(p_ctx, sigs, rr, berr, "BLIND_OOS")
            rows.append({
                "Variant": tname,
                "Exit": ename,
                "TR_N": tr_m["Trades"], "TR_Win%": tr_m["Win%"], "TR_Raw$": tr_m["Raw_$"], "TR_Net$": tr_m["Net_$"],
                "TR_PF": tr_m["PF_Net"], "TR_DD%": tr_m["MaxDD%"], "TR_Hunt%": tr_m["StopHunt%"],
                "OOS_N": oo_m["Trades"], "OOS_Win%": oo_m["Win%"], "OOS_Raw$": oo_m["Raw_$"], "OOS_Net$": oo_m["Net_$"],
                "OOS_PF": oo_m["PF_Net"], "OOS_DD%": oo_m["MaxDD%"], "OOS_Hunt%": oo_m["StopHunt%"],
                "ALL_Net$": tr_m["Net_$"] + oo_m["Net_$"],
                "BothPos": bool(tr_m["Net_$"] > 0 and oo_m["Net_$"] > 0),
            })

    res_df = pd.DataFrame(rows)
    for_df = pd.DataFrame([candle_forensics(ctx_btc, "BTCUSDT"), candle_forensics(ctx_eth, "ETHUSDT")])

    now_str = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + 3 * 3600, tz=timezone.utc).strftime("%Y-%m-%d %H:%M (+03:00)")
    lines = [
        f"<!-- Tarih / Saat: {now_str} -->",
        "# `BTCUSDT ↔ ETHUSDT` SMT ve ETH Manipülasyon Adli Analiz Raporu (`15m`, `2021–2026`)",
        "",
        "## 1. Strateji & SMT Backtest Karşılaştırması (`US Wide 15:00–20:00 TR`, `%0.5` Risk, Gerçek Ücret + Kayma + Funding)",
        df_to_md(res_df),
        "",
        "## 2. `BTCUSDT` vs `ETHUSDT` Mum Yapısı & Manipülasyon Adli Metrikleri (`US 15m`)",
        df_to_md(for_df),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DONE] Report saved to {REPORT_PATH}")
    print("\n=== BACKTEST RESULTS ===")
    print(res_df[["Variant", "Exit", "TR_N", "TR_Net$", "TR_PF", "TR_Hunt%", "OOS_N", "OOS_Net$", "OOS_PF", "OOS_Hunt%", "ALL_Net$", "BothPos"]].to_string(index=False))
    print("\n=== CANDLE FORENSICS ===")
    print(for_df.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
