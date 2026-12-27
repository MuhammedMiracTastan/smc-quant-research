# Tarih / Saat: 2026-12-17 22:40 (+03:00)
"""
30-Day M1 Local Cache Manager for Quant & SMC Terminal V2.
Persists normalized UTC M1 OHLCV+spread DataFrames under backend/cache/{SYMBOL}_M1.pkl
(and reads .parquet if present), enforcing resolution-independent Unix seconds.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

from config import BACKEND_DIR

CACHE_DIR = BACKEND_DIR / "cache"
_M1_LOCK = threading.Lock()
_MEM_CACHE: Dict[str, pd.DataFrame] = {}

M1_COLUMNS = ["time_utc", "time_unix", "open", "high", "low", "close", "tick_volume", "spread"]


def _cache_pkl_path(symbol: str) -> Path:
    return CACHE_DIR / f"{symbol.upper()}_M1.pkl"


def _cache_parquet_path(symbol: str) -> Path:
    return CACHE_DIR / f"{symbol.upper()}_M1.parquet"


def normalize_m1_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Normalizes an M1 DataFrame to strictly sorted, deduplicated UTC bars with exact Unix seconds.
    """
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=M1_COLUMNS)

    out = df.copy()
    if "time_utc" in out.columns:
        dt = pd.to_datetime(out["time_utc"], utc=True)
    elif "time_unix" in out.columns:
        dt = pd.to_datetime(out["time_unix"], unit="s", utc=True)
    elif "time" in out.columns:
        dt = pd.to_datetime(out["time"], utc=True)
    else:
        raise ValueError("M1 DataFrame must include time_utc, time_unix, or time column")

    out["time_utc"] = dt
    # Resolution-independent Unix seconds (works cleanly on pandas datetime64[us] and [ns])
    out["time_unix"] = (
        (out["time_utc"] - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)
    ).astype(np.int64)

    for col in ("open", "high", "low", "close"):
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(np.float64)
    if "tick_volume" not in out.columns:
        out["tick_volume"] = 0.0
    if "spread" not in out.columns:
        out["spread"] = 0.0
    out["tick_volume"] = pd.to_numeric(out["tick_volume"], errors="coerce").fillna(0.0).astype(np.float64)
    out["spread"] = pd.to_numeric(out["spread"], errors="coerce").fillna(0.0).astype(np.float64)

    out = out.dropna(subset=["time_utc", "open", "high", "low", "close"])
    out = out.sort_values("time_unix").drop_duplicates(subset=["time_unix"], keep="last")
    return out[M1_COLUMNS].reset_index(drop=True)


def save_m1_cache(symbol: str, df: pd.DataFrame, max_days: int = 35) -> Path:
    sym = symbol.upper()
    norm = normalize_m1_df(df)
    if len(norm) > 0 and max_days > 0:
        cutoff = int(norm["time_unix"].iloc[-1]) - int(max_days * 86400)
        norm = norm[norm["time_unix"] >= cutoff].reset_index(drop=True)

    with _M1_LOCK:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        pkl_path = _cache_pkl_path(sym)
        norm.to_pickle(pkl_path)
        _MEM_CACHE[sym] = norm
        return pkl_path


def load_m1_cache(symbol: str) -> Optional[pd.DataFrame]:
    sym = symbol.upper()
    with _M1_LOCK:
        if sym in _MEM_CACHE:
            return _MEM_CACHE[sym]

        pq_path = _cache_parquet_path(sym)
        pkl_path = _cache_pkl_path(sym)
        raw: Optional[pd.DataFrame] = None
        if pkl_path.exists():
            try:
                raw = pd.read_pickle(pkl_path)
            except Exception:
                raw = None
        elif pq_path.exists():
            try:
                raw = pd.read_parquet(pq_path)
            except Exception:
                raw = None

        if raw is None or len(raw) == 0:
            return None
        norm = normalize_m1_df(raw)
        _MEM_CACHE[sym] = norm
        return norm


def clear_m1_memory_cache(symbol: Optional[str] = None) -> None:
    with _M1_LOCK:
        if symbol is None:
            _MEM_CACHE.clear()
        else:
            _MEM_CACHE.pop(symbol.upper(), None)


def get_m1_cache_status() -> Dict[str, dict]:
    result: Dict[str, dict] = {}
    for sym in ("XAUUSD", "USTEC", "SPX500"):
        df = load_m1_cache(sym)
        if df is None or len(df) == 0:
            result[sym] = {
                "exists": False,
                "count": 0,
                "min_ts": 0,
                "max_ts": 0,
                "min_iso": "",
                "max_iso": "",
            }
        else:
            min_ts = int(df["time_unix"].iloc[0])
            max_ts = int(df["time_unix"].iloc[-1])
            result[sym] = {
                "exists": True,
                "count": int(len(df)),
                "min_ts": min_ts,
                "max_ts": max_ts,
                "min_iso": datetime.fromtimestamp(min_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "max_iso": datetime.fromtimestamp(max_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            }
    return result
