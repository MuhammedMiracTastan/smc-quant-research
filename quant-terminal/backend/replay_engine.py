# Tarih / Saat: 2026-12-17 22:48 (+03:00)
"""
Zero-Lookahead Bar Replay & Causal Multi-TF Resampler (M1 -> M3/M5/M15/M30/H1/H4/D1).
Enforces strict `time_unix <= cursor_ts` truncation PRIOR to any aggregation so
switching between 3m <-> 5m <-> 15m <-> 30m during Replay constructs exact partial
in-progress candles without leaking a single future tick.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ_NY = ZoneInfo("America/New_York")
TZ_UTC = ZoneInfo("UTC")

TF_SECONDS: Dict[str, int] = {
    "M1": 60,
    "M3": 180,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}

TF_FREQ: Dict[str, str] = {
    "M1": "1min",
    "M3": "3min",
    "M5": "5min",
    "M15": "15min",
    "M30": "30min",
    "H1": "1h",
    "H4": "4h",
    "D1": "1D",
}


def wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    prev_c = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_c).abs(), (low - prev_c).abs()],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


def attach_ny_clock(df: pd.DataFrame, broker_tz_name: str = "UTC") -> pd.DataFrame:
    """Adds time_utc, resolution-independent time_unix, ny_date, ny_hm, ny_dow, ny_str."""
    out = df.copy()
    if "time_utc" in out.columns:
        dt_utc = pd.to_datetime(out["time_utc"], utc=True)
    elif "time" in out.columns:
        dt = pd.to_datetime(out["time"])
        if dt.dt.tz is None:
            tz_broker = ZoneInfo(broker_tz_name)
            dt_loc = dt.dt.tz_localize(tz_broker, nonexistent="shift_forward", ambiguous="NaT")
            mask = dt_loc.notna()
            out = out.loc[mask].copy()
            dt_utc = dt_loc.loc[mask].dt.tz_convert(TZ_UTC)
        else:
            dt_utc = dt.dt.tz_convert(TZ_UTC)
    elif "time_unix" in out.columns:
        dt_utc = pd.to_datetime(out["time_unix"], unit="s", utc=True)
    else:
        raise ValueError("DataFrame requires time_utc, time, or time_unix column")

    dt_ny = dt_utc.dt.tz_convert(TZ_NY)
    out["time_utc"] = dt_utc
    out["time_unix"] = (
        (dt_utc - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)
    ).astype(np.int64)
    out["ny_date"] = (dt_ny.dt.year * 10000 + dt_ny.dt.month * 100 + dt_ny.dt.day).astype(np.int32)
    out["ny_hm"] = (dt_ny.dt.hour * 60 + dt_ny.dt.minute).astype(np.int32)
    out["ny_dow"] = dt_ny.dt.day_of_week.astype(np.int32)
    out["ny_str"] = dt_ny.dt.strftime("%Y-%m-%d %H:%M NY")
    return out.reset_index(drop=True)


def resample_ohlcv_causal(df_utc: pd.DataFrame, freq: str) -> pd.DataFrame:
    """Causally resamples UTC OHLCV DataFrame using left-labeled, left-closed buckets."""
    if df_utc is None or len(df_utc) == 0:
        return pd.DataFrame(columns=["time_utc", "open", "high", "low", "close", "tick_volume", "spread"])
    indexed = df_utc.set_index("time_utc")
    agg = indexed.resample(freq, label="left", closed="left").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "tick_volume": "sum",
        "spread": "mean",
    })
    agg = agg.dropna(subset=["open", "close"]).reset_index()
    return agg


def compute_htf_and_merge(
    ltf: pd.DataFrame,
    h1: pd.DataFrame,
    h4: pd.DataFrame,
    d1: pd.DataFrame,
) -> pd.DataFrame:
    """
    Causally attaches strictly closed HTF indicators to LTF bars using htf_close <= ltf_time_utc.
    Zero lookahead: partial/in-progress HTF candles are never visible until closed.
    """
    out = ltf.sort_values("time_utc").reset_index(drop=True)

    # H1 features
    h1_s = h1.sort_values("time_utc").copy()
    h1_s["htf_close"] = h1_s["time_utc"] + pd.Timedelta(hours=1)
    h1_s["h1_hi12"] = h1_s["high"].rolling(12, min_periods=1).max()
    h1_s["h1_lo12"] = h1_s["low"].rolling(12, min_periods=1).min()
    out = pd.merge_asof(
        out,
        h1_s[["htf_close", "h1_hi12", "h1_lo12"]],
        left_on="time_utc",
        right_on="htf_close",
        direction="backward",
    ).drop(columns=["htf_close"])

    # H4 features
    h4_s = h4.sort_values("time_utc").copy()
    h4_s["htf_close"] = h4_s["time_utc"] + pd.Timedelta(hours=4)
    h4_s["h4_close"] = h4_s["close"]
    h4_s["h4_e20"] = h4_s["close"].ewm(span=20, adjust=False).mean()
    h4_s["h4_e50"] = h4_s["close"].ewm(span=50, adjust=False).mean()
    h4_s["h4_e200"] = h4_s["close"].ewm(span=200, adjust=False).mean()
    h4_s["h4_atr14"] = wilder_atr(h4_s["high"], h4_s["low"], h4_s["close"], 14)
    h4_s["h4_e20_slope"] = h4_s["h4_e20"] - h4_s["h4_e20"].shift(3)
    h4_s["h4_e50_slope"] = h4_s["h4_e50"] - h4_s["h4_e50"].shift(3)
    out = pd.merge_asof(
        out,
        h4_s[["htf_close", "h4_close", "h4_e20", "h4_e50", "h4_e200", "h4_atr14", "h4_e20_slope", "h4_e50_slope"]],
        left_on="time_utc",
        right_on="htf_close",
        direction="backward",
    ).drop(columns=["htf_close"])

    # D1 features
    d1_s = d1.sort_values("time_utc").copy()
    d1_s["htf_close"] = d1_s["time_utc"] + pd.Timedelta(days=1)
    d1_s["pdh"] = d1_s["high"]
    d1_s["pdl"] = d1_s["low"]
    d1_s["pdc"] = d1_s["close"]
    d1_s["d1_e50"] = d1_s["close"].ewm(span=50, adjust=False).mean()
    d1_s["d1_adr14"] = (d1_s["high"] - d1_s["low"]).rolling(14, min_periods=5).mean()
    out = pd.merge_asof(
        out,
        d1_s[["htf_close", "pdh", "pdl", "pdc", "d1_e50", "d1_adr14"]],
        left_on="time_utc",
        right_on="htf_close",
        direction="backward",
    ).drop(columns=["htf_close"])

    return out


def build_causal_tf_dataset(
    base_df: pd.DataFrame,
    target_tf: str,
    cursor_ts: Optional[int] = None,
    base_bar_seconds: int = 60,
    warmup_prefix_m5: Optional[pd.DataFrame] = None,
) -> Tuple[pd.DataFrame, bool]:
    """
    Truncates `base_df` strictly to `time_unix <= cursor_ts` first, optionally prepends
    strictly historical `warmup_prefix_m5` (< min(base_start, cursor_ts)) for HTF EMAs,
    then builds `target_tf` (including partial last candle) + closed H1/H4/D1 indicators.
    """
    tf_u = target_tf.upper()
    if tf_u not in TF_FREQ:
        raise ValueError(f"Desteklenmeyen zaman dilimi: {target_tf}")

    src = base_df.sort_values("time_unix").reset_index(drop=True)
    if cursor_ts is not None:
        src = src[src["time_unix"] <= int(cursor_ts)].reset_index(drop=True)
    if len(src) == 0:
        raise ValueError("Secilen zaman damgasindan once veri bulunamadi.")

    effective_ts = int(cursor_ts) if cursor_ts is not None else int(src["time_unix"].iloc[-1])
    base_start_ts = int(src["time_unix"].iloc[0])

    # Concatenate historical warmup M5 only for timestamps strictly prior to base_df start & cursor
    full_for_htf = src
    full_for_ltf = src
    if warmup_prefix_m5 is not None and len(warmup_prefix_m5) > 0:
        hist = warmup_prefix_m5[warmup_prefix_m5["time_unix"] < min(base_start_ts, effective_ts)]
        if len(hist) > 0:
            # Keep tail of history (~60 days max) so H4 EMA200 & D1 ADR14 warm up quickly
            hist_tail = hist.tail(18000)[["time_utc", "time_unix", "open", "high", "low", "close", "tick_volume", "spread"]]
            base_cols = src[["time_utc", "time_unix", "open", "high", "low", "close", "tick_volume", "spread"]]
            full_for_htf = pd.concat([hist_tail, base_cols], ignore_index=True)
            # Also prepend history to LTF if target_tf >= M5 (never fake M3 from M5!)
            if base_bar_seconds >= 300 or tf_u in ("M5", "M15", "M30", "H1", "H4"):
                if tf_u != "M3":
                    full_for_ltf = full_for_htf

    if tf_u == "M1":
        ltf_raw = full_for_ltf.copy()
    else:
        ltf_raw = resample_ohlcv_causal(full_for_ltf, TF_FREQ[tf_u])

    ltf = attach_ny_clock(ltf_raw, "UTC")

    # Determine if the last bar of target_tf is partial (still forming at effective_ts)
    tf_sec = TF_SECONDS[tf_u]
    last_bar_start = int(ltf["time_unix"].iloc[-1])
    is_partial = (effective_ts - last_bar_start) < max(0, tf_sec - base_bar_seconds)

    h1 = resample_ohlcv_causal(full_for_htf, "1h")
    h4 = resample_ohlcv_causal(full_for_htf, "4h")
    d1 = resample_ohlcv_causal(full_for_htf, "1D")

    merged = compute_htf_and_merge(ltf, h1, h4, d1)
    return merged, is_partial
