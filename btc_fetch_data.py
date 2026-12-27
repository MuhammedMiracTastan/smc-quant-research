# Tarih / Saat: 2026-11-29 04:58 (+03:00)
"""
Binance Public Data Fetcher for BTCUSDT (Stage 1 Quantitative Research).
Zero API keys, zero paid services.
Fetches:
  1. Actual UTC server time from Binance public endpoints (independent of OS clock).
  2. Monthly BTCUSDT 5m Futures klines (2021-01 -> latest closed month) from data.binance.vision
     with automatic Spot fallback if a Futures monthly zip returns 404.
  3. Current incomplete month / gap 5m klines via Binance public REST API (fapi -> data-api fallback).
  4. Monthly & recent Futures Funding Rates (2021-01 -> latest).
  5. Resamples clean, deduplicated 5m candles into 15m, 1h, 4h, and 1d CSVs under btc_data/.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR / "btc_data"
CACHE_DIR = DATA_DIR / "cache_monthly"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SMC-BTC-Research/1.0"}
TIMEOUT_SEC = 25


def http_get_bytes(url: str, retries: int = 3) -> tuple[int, Optional[bytes], str]:
    last_err = ""
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
                return resp.status, resp.read(), ""
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, None, f"HTTP 404: {url}"
            last_err = f"HTTP {e.code}: {e.reason}"
        except Exception as e:
            last_err = str(e)
        if attempt < retries - 1:
            time.sleep(1.0 * (attempt + 1))
    return -1, None, last_err


def get_binance_server_time_ms() -> tuple[int, str]:
    endpoints = [
        ("fapi", "https://fapi.binance.com/fapi/v1/time"),
        ("data-api", "https://data-api.binance.vision/api/v3/time"),
        ("api", "https://api.binance.com/api/v3/time"),
    ]
    for name, url in endpoints:
        status, raw, err = http_get_bytes(url, retries=2)
        if status == 200 and raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
                ts = int(payload["serverTime"])
                return ts, name
            except Exception as e:
                print(f"[WARN] Failed parsing time from {name}: {e}")
        else:
            print(f"[WARN] Server time check failed for {name}: {err}")
    raise RuntimeError("Could not reach any Binance public time endpoint.")


def iter_months(start_ym: str, end_ym: str) -> list[str]:
    sy, sm = map(int, start_ym.split("-"))
    ey, em = map(int, end_ym.split("-"))
    out = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def normalize_ts_ms(val: int) -> int:
    # Binance Spot vision zips from 2025+ switched to microseconds (16 digits)
    if val > 10**14:
        return val // 1000
    return val


def parse_kline_zip(raw_zip: bytes, source_tag: str) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if not names:
            return pd.DataFrame()
        with zf.open(names[0]) as f:
            text_stream = io.TextIOWrapper(f, encoding="utf-8", errors="replace")
            reader = csv.reader(text_stream)
            rows = []
            for row in reader:
                if not row:
                    continue
                first = row[0].strip()
                if not first or not first[0].isdigit():
                    # Header row (e.g. open_time,open,high,...)
                    continue
                rows.append((
                    normalize_ts_ms(int(float(row[0]))),
                    float(row[1]),
                    float(row[2]),
                    float(row[3]),
                    float(row[4]),
                    float(row[5]),
                    source_tag,
                ))
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=["open_time_ms", "open", "high", "low", "close", "volume", "source"])


def fetch_monthly_5m(ym: str) -> tuple[pd.DataFrame, str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_csv = CACHE_DIR / f"BTCUSDT-5m-{ym}.csv"
    if cached_csv.exists() and cached_csv.stat().st_size > 1024:
        df = pd.read_csv(cached_csv)
        src = str(df["source"].iloc[0]) if not df.empty and "source" in df.columns else "cache"
        return df, f"cache({src})"

    fut_url = f"https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/5m/BTCUSDT-5m-{ym}.zip"
    status, raw, err = http_get_bytes(fut_url, retries=2)
    if status == 200 and raw:
        df = parse_kline_zip(raw, "futures_zip")
        if not df.empty:
            df.to_csv(cached_csv, index=False)
            return df, "futures_zip"

    spot_url = f"https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/5m/BTCUSDT-5m-{ym}.zip"
    status2, raw2, err2 = http_get_bytes(spot_url, retries=2)
    if status2 == 200 and raw2:
        df = parse_kline_zip(raw2, "spot_zip")
        if not df.empty:
            df.to_csv(cached_csv, index=False)
            return df, "spot_zip"

    return pd.DataFrame(), f"missing({status}/{status2}: {err or err2})"


def fetch_rest_5m(start_ms: int, end_ms: int) -> pd.DataFrame:
    """Paginate public REST klines from start_ms to end_ms (only closed 5m bars)."""
    bar_ms = 5 * 60 * 1000
    # Exclude currently forming 5m bar
    closed_end_ms = (end_ms // bar_ms) * bar_ms - 1
    if start_ms > closed_end_ms:
        return pd.DataFrame()

    all_rows = []
    cur = start_ms
    use_spot = False

    while cur <= closed_end_ms:
        if not use_spot:
            url = f"https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=5m&startTime={cur}&endTime={closed_end_ms}&limit=1500"
            src_tag = "futures_rest"
        else:
            url = f"https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=5m&startTime={cur}&endTime={closed_end_ms}&limit=1000"
            src_tag = "spot_rest"

        status, raw, err = http_get_bytes(url, retries=3)
        if status != 200 or not raw:
            if not use_spot:
                print(f"[INFO] Futures REST returned ({err}), switching tail fetch to data-api Spot REST.")
                use_spot = True
                continue
            print(f"[WARN] Tail REST failed at {cur}: {err}")
            break

        data = json.loads(raw.decode("utf-8"))
        if not data:
            break

        batch_max_ts = cur
        for k in data:
            ts = int(k[0])
            if ts > closed_end_ms:
                continue
            all_rows.append((
                ts,
                float(k[1]),
                float(k[2]),
                float(k[3]),
                float(k[4]),
                float(k[5]),
                src_tag,
            ))
            if ts > batch_max_ts:
                batch_max_ts = ts

        if batch_max_ts <= cur and len(data) == 0:
            break
        cur = batch_max_ts + bar_ms
        if len(data) < (1000 if use_spot else 1500):
            break
        time.sleep(0.08)

    if not all_rows:
        return pd.DataFrame()
    return pd.DataFrame(all_rows, columns=["open_time_ms", "open", "high", "low", "close", "volume", "source"])


def parse_funding_zip(raw_zip: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if not names:
            return pd.DataFrame()
        with zf.open(names[0]) as f:
            text_stream = io.TextIOWrapper(f, encoding="utf-8", errors="replace")
            reader = csv.reader(text_stream)
            rows = []
            for row in reader:
                if not row:
                    continue
                first = row[0].strip()
                if not first or not first[0].isdigit():
                    continue
                # Format: calc_time, funding_interval_hours, last_funding_rate (or calc_time, last_funding_rate)
                ts = normalize_ts_ms(int(float(row[0])))
                rate = float(row[-1])
                rows.append((ts, rate))
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=["calc_time_ms", "funding_rate"])


def fetch_funding_all(months: list[str], tail_start_ms: int, end_ms: int) -> pd.DataFrame:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for ym in months:
        cached = CACHE_DIR / f"BTCUSDT-funding-{ym}.csv"
        if cached.exists() and cached.stat().st_size > 16:
            frames.append(pd.read_csv(cached))
            continue
        url = f"https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{ym}.zip"
        status, raw, _ = http_get_bytes(url, retries=2)
        if status == 200 and raw:
            df = parse_funding_zip(raw)
            if not df.empty:
                df.to_csv(cached, index=False)
                frames.append(df)

    # Tail funding via REST
    cur = tail_start_ms
    tail_rows = []
    while cur < end_ms:
        url = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&startTime={cur}&endTime={end_ms}&limit=1000"
        status, raw, _ = http_get_bytes(url, retries=2)
        if status != 200 or not raw:
            break
        data = json.loads(raw.decode("utf-8"))
        if not data:
            break
        max_ts = cur
        for item in data:
            ts = int(item["fundingTime"])
            tail_rows.append((ts, float(item["fundingRate"])))
            if ts > max_ts:
                max_ts = ts
        if len(data) < 1000 or max_ts <= cur:
            break
        cur = max_ts + 1
        time.sleep(0.05)

    if tail_rows:
        frames.append(pd.DataFrame(tail_rows, columns=["calc_time_ms", "funding_rate"]))

    if not frames:
        return pd.DataFrame(columns=["calc_time_ms", "funding_rate"])

    out = pd.concat(frames, ignore_index=True)
    out["calc_time_ms"] = out["calc_time_ms"].astype("int64")
    out["funding_rate"] = out["funding_rate"].astype("float64")
    out = out.drop_duplicates(subset=["calc_time_ms"]).sort_values("calc_time_ms").reset_index(drop=True)
    return out


def resample_ohlcv(df_5m: pd.DataFrame, freq: str, min_bars_required: int) -> pd.DataFrame:
    """Resample 5m bars using UTC open_time boundaries; keep only complete closed HTF bars."""
    tmp = df_5m.copy()
    tmp["dt_utc"] = pd.to_datetime(tmp["open_time_ms"], unit="ms", utc=True)
    tmp = tmp.set_index("dt_utc")

    agg = tmp.resample(freq, label="left", closed="left").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        bar_count=("close", "count"),
    ).dropna()

    # Keep only bars with full or near-full coverage (prevent trailing incomplete HTF bar)
    last_5m_ts = pd.to_datetime(int(df_5m["open_time_ms"].iloc[-1]), unit="ms", utc=True)
    freq_td = pd.Timedelta(freq)
    expected_close = agg.index + freq_td
    # Only keep HTF bars whose close <= last_5m_open + 5m
    agg = agg[(expected_close <= last_5m_ts + pd.Timedelta(minutes=5)) & (agg["bar_count"] >= min_bars_required)]

    # Pandas 2.x/3.x unit-safe millisecond epoch extraction
    epoch_ms = ((agg.index - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).astype("int64")
    out = pd.DataFrame({
        "open_time_ms": epoch_ms,
        "open": agg["open"].values,
        "high": agg["high"].values,
        "low": agg["low"].values,
        "close": agg["close"].values,
        "volume": agg["volume"].values,
    })
    return out


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if "--resample-only" in sys.argv:
        df_5m = pd.read_csv(DATA_DIR / "BTCUSDT_5m.csv")
        for label, freq, min_cnt in [
            ("15m", "15min", 3),
            ("1h", "1h", 10),
            ("4h", "4h", 40),
            ("1d", "1D", 250),
        ]:
            df_tf = resample_ohlcv(df_5m, freq, min_cnt)
            df_tf.to_csv(DATA_DIR / f"BTCUSDT_{label}.csv", index=False)
            print(f"  [RESAMPLE] BTCUSDT_{label}.csv -> {len(df_tf):,} bars (first={df_tf['open_time_ms'].iloc[0]}, last={df_tf['open_time_ms'].iloc[-1]})")
        return 0

    server_ms, time_src = get_binance_server_time_ms()
    server_dt = datetime.fromtimestamp(server_ms / 1000.0, tz=timezone.utc)
    print(f"[TIME] Binance {time_src} UTC: {server_dt.strftime('%Y-%m-%d %H:%M:%S UTC')}")

    # Monthly zips exist through previous UTC month (or 2 months back if very early in month)
    cur_ym = server_dt.strftime("%Y-%m")
    months = iter_months("2021-01", cur_ym)
    monthly_candidates = months[:-1]  # previous months as zips; current month via REST

    frames = []
    spot_months = []
    missing_months = []

    print(f"[FETCH] Checking monthly 5m archives 2021-01 .. {monthly_candidates[-1]} ({len(monthly_candidates)} months)...")
    for ym in monthly_candidates:
        df_m, status_tag = fetch_monthly_5m(ym)
        if not df_m.empty:
            frames.append(df_m)
            if "spot" in status_tag:
                spot_months.append(ym)
        else:
            missing_months.append((ym, status_tag))
            print(f"  [MISS] {ym}: {status_tag}")

    # Determine tail start for REST
    bar_ms = 5 * 60 * 1000
    if frames:
        last_zip_ts = max(int(f["open_time_ms"].max()) for f in frames)
        tail_start_ms = last_zip_ts + bar_ms
    else:
        tail_start_ms = int(datetime(2021, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)

    print(f"[FETCH] Fetching tail 5m bars from {datetime.fromtimestamp(tail_start_ms/1000, tz=timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} to now via REST...")
    df_tail = fetch_rest_5m(tail_start_ms, server_ms)
    if not df_tail.empty:
        frames.append(df_tail)
        print(f"  [REST] Added {len(df_tail)} tail 5m bars.")

    if not frames:
        print("[ERROR] No BTCUSDT 5m data fetched!", file=sys.stderr)
        return 1

    df_5m = pd.concat(frames, ignore_index=True)
    df_5m["open_time_ms"] = df_5m["open_time_ms"].astype("int64")
    for col in ["open", "high", "low", "close", "volume"]:
        df_5m[col] = df_5m[col].astype("float64")
    df_5m = df_5m.drop_duplicates(subset=["open_time_ms"]).sort_values("open_time_ms").reset_index(drop=True)

    # Check gap statistics
    diffs = np.diff(df_5m["open_time_ms"].values)
    gaps = int(np.sum(diffs != bar_ms))

    out_5m = DATA_DIR / "BTCUSDT_5m.csv"
    df_5m.to_csv(out_5m, index=False)

    # Resample 15m, 1h, 4h, 1d
    for label, freq, min_cnt in [
        ("15m", "15min", 3),
        ("1h", "1h", 10),
        ("4h", "4h", 40),
        ("1d", "1D", 250),
    ]:
        df_tf = resample_ohlcv(df_5m, freq, min_cnt)
        df_tf.to_csv(DATA_DIR / f"BTCUSDT_{label}.csv", index=False)
        print(f"  [SAVE] BTCUSDT_{label}.csv -> {len(df_tf):,} bars")

    # Funding rates
    print("[FETCH] Fetching BTCUSDT Futures funding rates...")
    df_fund = fetch_funding_all(months, tail_start_ms, server_ms)
    df_fund.to_csv(DATA_DIR / "BTCUSDT_funding.csv", index=False)

    start_utc = datetime.fromtimestamp(int(df_5m["open_time_ms"].iloc[0]) / 1000.0, tz=timezone.utc)
    end_utc = datetime.fromtimestamp(int(df_5m["open_time_ms"].iloc[-1]) / 1000.0, tz=timezone.utc)

    print("\n=== BTCUSDT FETCH SUMMARY ===")
    print(f"5m Bars       : {len(df_5m):,}")
    print(f"UTC Span      : {start_utc.strftime('%Y-%m-%d %H:%M')} -> {end_utc.strftime('%Y-%m-%d %H:%M')}")
    print(f"TR (UTC+3)    : {(start_utc + pd.Timedelta(hours=3)).strftime('%Y-%m-%d %H:%M')} -> {(end_utc + pd.Timedelta(hours=3)).strftime('%Y-%m-%d %H:%M')}")
    print(f"5m Time Gaps  : {gaps}")
    print(f"Spot Fallback : {spot_months if spot_months else 'None (100% Futures)'}")
    print(f"Missing Months: {missing_months if missing_months else 'None'}")
    print(f"Funding Rows  : {len(df_fund):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
