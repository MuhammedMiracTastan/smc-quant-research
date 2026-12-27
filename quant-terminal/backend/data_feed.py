# Tarih / Saat: 2026-12-17 22:52 (+03:00)
"""
Multi-Source Zero-Lookahead Data Feed (cTrader Open API / MT5 / 30d M1 Cache / CSV Replay).
- Supports M3, M5, M15, M30, H1, H4 causally via replay_engine.build_causal_tf_dataset.
- Supports unified UTC Unix timestamp cursor (`cursor_ts`) with partial candle construction.
- Provides `sync_mt5_30d_m1` to populate backend/cache/{SYMBOL}_M1.pkl from MT5.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from config import get_symbol_aliases, load_config, resolve_csv_dir
from feeds.ctrader_feed import CTRADER_FEED, ctrader_status
from feeds.m1_cache import load_m1_cache, normalize_m1_df, save_m1_cache
from replay_engine import (
    TF_SECONDS,
    attach_ny_clock,
    build_causal_tf_dataset,
    compute_htf_and_merge,
    resample_ohlcv_causal,
)

try:
    import MetaTrader5 as mt5  # type: ignore
except Exception:
    mt5 = None


@dataclass(frozen=True)
class SymbolMeta:
    canonical: str
    point: float
    usd_per_unit: float
    slippage_px: float
    default_risk_pct: float


SYMBOL_META: Dict[str, SymbolMeta] = {
    "XAUUSD": SymbolMeta("XAUUSD", point=0.01, usd_per_unit=100.0, slippage_px=0.05, default_risk_pct=1.0),
    "USTEC": SymbolMeta("USTEC", point=0.01, usd_per_unit=1.0, slippage_px=0.50, default_risk_pct=0.5),
}


@dataclass
class FeedResult:
    symbol: str
    tf: str
    mode: str
    mt5_available: bool
    mt5_note: str
    total_bars: int
    cursor: int
    bar_seconds: int
    meta: SymbolMeta
    df: pd.DataFrame          # Windowed (warmup + display) ending at cursor / cursor_ts
    display_start_idx: int
    live_spread_px: float
    spx_df: Optional[pd.DataFrame] = None
    # V2 metadata
    ctrader_available: bool = False
    ctrader_note: str = ""
    m1_cache_available: bool = False
    cursor_ts: int = 0
    replay_min_ts: int = 0
    replay_max_ts: int = 0
    is_partial_bar: bool = False


_CSV_M5_CACHE: Dict[str, pd.DataFrame] = {}
_CSV_LOCK = threading.Lock()


def _load_csv_m5_raw(symbol: str) -> Optional[pd.DataFrame]:
    sym = symbol.upper()
    with _CSV_LOCK:
        if sym in _CSV_M5_CACHE:
            return _CSV_M5_CACHE[sym]

    cfg = load_config()
    broker_tz = str(cfg.get("mt5_timezone", "Europe/Athens"))
    csv_dir = resolve_csv_dir()
    m5_path = csv_dir / f"{sym}_M5.csv"
    if not m5_path.exists():
        return None

    raw_m5 = pd.read_csv(m5_path)
    raw_m5["time"] = pd.to_datetime(raw_m5["time"], format="%Y.%m.%d %H:%M")
    raw_m5 = raw_m5.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    for col in ("open", "high", "low", "close"):
        raw_m5[col] = raw_m5[col].astype(np.float64)
    raw_m5["tick_volume"] = raw_m5["tick_volume"].fillna(0.0).astype(np.float64)
    raw_m5["spread"] = raw_m5["spread"].fillna(0.0).astype(np.float64)
    raw_m5 = attach_ny_clock(raw_m5, broker_tz)
    with _CSV_LOCK:
        _CSV_M5_CACHE[sym] = raw_m5
    return raw_m5


def mt5_status() -> Tuple[bool, str]:
    if mt5 is None:
        return False, "MetaTrader5 Python paketi kurulu degil; Replay/cTrader modu aktif."
    try:
        ok = bool(mt5.initialize())
        if not ok:
            err = mt5.last_error()
            return False, f"MT5 terminali acik degil veya baglanilamadi: {err}"
        return True, "MT5 canli baglantisi hazir."
    except Exception as exc:
        return False, f"MT5 kontrol hatasi: {exc}"


def _resolve_mt5_symbol(canonical: str) -> Optional[str]:
    if mt5 is None:
        return None
    for alias in get_symbol_aliases(canonical):
        info = mt5.symbol_info(alias)
        if info is not None:
            if not info.visible:
                mt5.symbol_select(alias, True)
            return alias
    return None


def sync_mt5_30d_m1(symbols: Optional[List[str]] = None, days: int = 30) -> Dict[str, dict]:
    ok, note = mt5_status()
    if not ok or mt5 is None:
        return {"ok": False, "error": note, "symbols": {}}

    cfg = load_config()
    broker_tz = str(cfg.get("mt5_timezone", "Europe/Athens"))
    target_syms = [s.upper() for s in (symbols or ["XAUUSD", "USTEC", "SPX500"])]
    count_m1 = max(2000, min(60000, int(days) * 1440))
    results: Dict[str, dict] = {}

    for sym in target_syms:
        broker_sym = _resolve_mt5_symbol(sym)
        if not broker_sym:
            results[sym] = {"synced": False, "bars": 0, "reason": "MT5 sembolu bulunamadi"}
            continue
        rates = mt5.copy_rates_from_pos(broker_sym, mt5.TIMEFRAME_M1, 0, count_m1)
        if rates is None or len(rates) < 10:
            results[sym] = {"synced": False, "bars": 0, "reason": "MT5 M1 verisi donmedi"}
            continue
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df = attach_ny_clock(df, broker_tz)
        norm = normalize_m1_df(df)
        save_m1_cache(sym, norm, max_days=max(days + 2, 32))
        results[sym] = {"synced": True, "bars": int(len(norm)), "broker_symbol": broker_sym}

    return {"ok": True, "source": "mt5", "symbols": results}


def _load_mt5_live_frame(
    symbol: str,
    tf: str,
    bars_needed: int,
) -> Tuple[Optional[pd.DataFrame], float, str, Optional[pd.DataFrame], bool]:
    ok, note = mt5_status()
    if not ok or mt5 is None:
        return None, 0.0, note, None, False

    broker_sym = _resolve_mt5_symbol(symbol)
    if not broker_sym:
        return None, 0.0, f"MT5 uzerinde {symbol} sembolu bulunamadi.", None, False

    cfg = load_config()
    broker_tz = str(cfg.get("mt5_timezone", "Europe/Athens"))
    tf_u = tf.upper()

    def _rates_to_df(rates) -> pd.DataFrame:
        d = pd.DataFrame(rates)
        d["time"] = pd.to_datetime(d["time"], unit="s")
        for col in ("open", "high", "low", "close"):
            d[col] = d[col].astype(np.float64)
        d["tick_volume"] = d["tick_volume"].astype(np.float64)
        d["spread"] = d["spread"].astype(np.float64)
        return attach_ny_clock(d, broker_tz)

    # For M3, pull MT5 M1 and resample causally; for others, pull native TF directly for speed
    if tf_u == "M3":
        m1_rates = mt5.copy_rates_from_pos(broker_sym, mt5.TIMEFRAME_M1, 0, min(45000, bars_needed * 3 + 300))
        if m1_rates is None or len(m1_rates) < 30:
            return None, 0.0, f"MT5 {broker_sym} M1 verisi alinamadi.", None, False
        ltf_m1 = _rates_to_df(m1_rates)
        ltf = attach_ny_clock(resample_ohlcv_causal(ltf_m1, "3min"), "UTC")
    else:
        tf_map = {
            "M5": mt5.TIMEFRAME_M5,
            "M15": mt5.TIMEFRAME_M15,
            "M30": mt5.TIMEFRAME_M30,
            "H1": mt5.TIMEFRAME_H1,
            "H4": mt5.TIMEFRAME_H4,
        }
        mt5_tf = tf_map.get(tf_u, mt5.TIMEFRAME_M15)
        rates_ltf = mt5.copy_rates_from_pos(broker_sym, mt5_tf, 0, bars_needed + 100)
        if rates_ltf is None or len(rates_ltf) < 50:
            return None, 0.0, f"MT5 {broker_sym} {tf_u} bar verisi alinamadi.", None, False
        ltf = _rates_to_df(rates_ltf)

    rates_h1 = mt5.copy_rates_from_pos(broker_sym, mt5.TIMEFRAME_H1, 0, 500)
    rates_h4 = mt5.copy_rates_from_pos(broker_sym, mt5.TIMEFRAME_H4, 0, 500)
    rates_d1 = mt5.copy_rates_from_pos(broker_sym, mt5.TIMEFRAME_D1, 0, 120)

    h1 = _rates_to_df(rates_h1) if rates_h1 is not None and len(rates_h1) > 5 else resample_ohlcv_causal(ltf, "1h")
    h4 = _rates_to_df(rates_h4) if rates_h4 is not None and len(rates_h4) > 5 else resample_ohlcv_causal(ltf, "4h")
    d1 = _rates_to_df(rates_d1) if rates_d1 is not None and len(rates_d1) > 5 else resample_ohlcv_causal(ltf, "1D")

    merged = compute_htf_and_merge(ltf, h1, h4, d1)

    tick = mt5.symbol_info_tick(broker_sym)
    sym_info = mt5.symbol_info(broker_sym)
    live_spr = 0.0
    if tick is not None and tick.ask > 0 and tick.bid > 0:
        live_spr = float(tick.ask - tick.bid)
    elif sym_info is not None:
        live_spr = float(merged["spread"].iloc[-1] * sym_info.point)

    spx_df = None
    if symbol.upper() == "USTEC":
        spx_sym = _resolve_mt5_symbol("SPX500")
        if spx_sym:
            s_rates = mt5.copy_rates_from_pos(spx_sym, mt5.TIMEFRAME_M15, 0, bars_needed + 100)
            if s_rates is not None and len(s_rates) > 20:
                spx_df = _rates_to_df(s_rates)

    tf_sec = TF_SECONDS.get(tf_u, 900)
    now_s = int(time.time())
    is_partial = (now_s - int(merged["time_unix"].iloc[-1])) < max(0, tf_sec - 60)
    return merged, live_spr, f"MT5 Canli ({broker_sym})", spx_df, is_partial


def _load_spx_replay(cursor_ts: Optional[int]) -> Optional[pd.DataFrame]:
    spx_m1 = load_m1_cache("SPX500")
    spx_csv = _load_csv_m5_raw("SPX500")
    base = spx_m1 if spx_m1 is not None and len(spx_m1) > 0 else spx_csv
    if base is None or len(base) == 0:
        return None
    df_spx, _ = build_causal_tf_dataset(
        base_df=base,
        target_tf="M15",
        cursor_ts=cursor_ts,
        base_bar_seconds=60 if (spx_m1 is not None and len(spx_m1) > 0) else 300,
    )
    return df_spx


def fetch_feed(
    symbol: str,
    tf: str,
    mode: str = "replay",
    cursor: Optional[int] = None,
    cursor_ts: Optional[int] = None,
    bars: int = 600,
    warmup: int = 600,
) -> FeedResult:
    """
    Unified Zero-Lookahead Feed Loader supporting ctrader | mt5 | replay (csv alias)
    and timeframes M3 | M5 | M15 | M30 | H1 | H4.
    """
    sym = symbol.upper()
    tf_u = tf.upper()
    if tf_u not in TF_SECONDS or tf_u == "M1" or tf_u == "D1":
        tf_u = "M15"
    meta = SYMBOL_META.get(sym, SYMBOL_META["XAUUSD"])
    bar_seconds = TF_SECONDS[tf_u]

    req_mode = (mode or "replay").lower().strip()
    if req_mode == "csv":
        req_mode = "replay"

    ct_ok, ct_msg = ctrader_status()
    mt5_ok, mt5_msg = mt5_status()

    m1_cached = load_m1_cache(sym)
    has_m1_cache = m1_cached is not None and len(m1_cached) > 0
    csv_m5 = _load_csv_m5_raw(sym)

    eff_mode = req_mode
    live_spr_px = 0.0
    spx_df: Optional[pd.DataFrame] = None
    is_partial = False
    full_df: Optional[pd.DataFrame] = None
    replay_min_ts = 0
    replay_max_ts = 0

    # 1. Primary Live Mode: cTrader Open API
    if eff_mode == "ctrader":
        ct_m1 = CTRADER_FEED.get_m1_dataframe(sym)
        if ct_ok and ct_m1 is not None and len(ct_m1) >= 60:
            ct_spr = CTRADER_FEED.get_live_spread(sym)
            if ct_spr is not None and ct_spr > 0:
                live_spr_px = ct_spr
            full_df, is_partial = build_causal_tf_dataset(
                base_df=ct_m1,
                target_tf=tf_u,
                cursor_ts=None,
                base_bar_seconds=60,
                warmup_prefix_m5=csv_m5,
            )
            if sym == "USTEC":
                spx_ct = CTRADER_FEED.get_m1_dataframe("SPX500")
                if spx_ct is not None and len(spx_ct) > 20:
                    spx_df, _ = build_causal_tf_dataset(spx_ct, "M15", base_bar_seconds=60)
        else:
            # Fallback seamlessly to MT5, else Replay
            if mt5_ok:
                eff_mode = "mt5"
                mt5_msg = f"{ct_msg} -> MT5 yedegine gecildi."
            else:
                eff_mode = "replay"
                mt5_msg = f"{ct_msg} -> CSV/Cache Replay yedegine gecildi."

    # 2. Secondary Live Mode: MT5
    if eff_mode == "mt5" and full_df is None:
        mt5_df, spr_mt5, note, spx_mt5, part_mt5 = _load_mt5_live_frame(sym, tf_u, bars_needed=bars + warmup)
        if mt5_df is not None:
            full_df = mt5_df
            live_spr_px = spr_mt5
            mt5_msg = note
            spx_df = spx_mt5
            is_partial = part_mt5
        else:
            eff_mode = "replay"
            mt5_msg = f"{note} -> CSV/Cache Replay yedegine gecildi."

    # 3. Replay / Historical Mode (M1 cache preferred, v6_data M5 fallback for >= M5)
    if full_df is None:
        eff_mode = "replay"
        if has_m1_cache and m1_cached is not None:
            replay_min_ts = int(m1_cached["time_unix"].iloc[0])
            replay_max_ts = int(m1_cached["time_unix"].iloc[-1])
            eff_cts = None
            if cursor_ts is not None:
                # Clamp cursor_ts within valid bounds allowing at least 120 M1 bars
                min_allow = replay_min_ts + min(120 * 60, max(0, replay_max_ts - replay_min_ts))
                eff_cts = max(min_allow, min(replay_max_ts, int(cursor_ts)))
            full_df, is_partial = build_causal_tf_dataset(
                base_df=m1_cached,
                target_tf=tf_u,
                cursor_ts=eff_cts,
                base_bar_seconds=60,
                warmup_prefix_m5=csv_m5,
            )
            if sym == "USTEC":
                spx_df = _load_spx_replay(eff_cts)
        else:
            if tf_u == "M3":
                raise ValueError("3m için cTrader veya MT5 üzerinden 30 günlük M1 önbelleğini senkronize edin")
            if csv_m5 is None or len(csv_m5) == 0:
                raise FileNotFoundError(f"CSV dataset veya M1 onbellek bulunamadi: {sym}")

            # 30-day window min/max on M5 CSV for Replay UI slider
            replay_max_ts = int(csv_m5["time_unix"].iloc[-1])
            replay_min_ts = max(int(csv_m5["time_unix"].iloc[0]), replay_max_ts - 35 * 86400)
            eff_cts = None
            if cursor_ts is not None:
                min_allow = int(csv_m5["time_unix"].iloc[0]) + 300 * 60
                eff_cts = max(min_allow, min(replay_max_ts, int(cursor_ts)))
            full_df, is_partial = build_causal_tf_dataset(
                base_df=csv_m5,
                target_tf=tf_u,
                cursor_ts=eff_cts,
                base_bar_seconds=300,
                warmup_prefix_m5=None,
            )
            if sym == "USTEC":
                spx_df = _load_spx_replay(eff_cts)

    total = len(full_df)
    if total == 0:
        raise RuntimeError(f"Empty dataset for {sym} {tf_u}")

    if cursor_ts is not None or eff_mode in ("ctrader", "mt5") or cursor is None:
        eff_cursor = total - 1
    else:
        eff_cursor = max(min(int(cursor), total - 1), min(total - 1, 200))

    win_start = max(0, eff_cursor - (bars + warmup) + 1)
    win_df = full_df.iloc[win_start : eff_cursor + 1].reset_index(drop=True)
    disp_cnt = min(bars, len(win_df))
    display_start_idx = len(win_df) - disp_cnt

    if live_spr_px <= 0.0:
        live_spr_px = float(win_df["spread"].iloc[-1] * meta.point)

    resolved_cts = (
        int(cursor_ts)
        if (cursor_ts is not None and eff_mode == "replay")
        else int(win_df["time_unix"].iloc[-1])
    )
    if replay_min_ts == 0:
        replay_min_ts = int(win_df["time_unix"].iloc[0])
    if replay_max_ts == 0:
        replay_max_ts = int(win_df["time_unix"].iloc[-1])

    return FeedResult(
        symbol=sym,
        tf=tf_u,
        mode=eff_mode,
        mt5_available=mt5_ok,
        mt5_note=mt5_msg,
        total_bars=total,
        cursor=eff_cursor,
        bar_seconds=bar_seconds,
        meta=meta,
        df=win_df,
        display_start_idx=display_start_idx,
        live_spread_px=live_spr_px,
        spx_df=spx_df,
        ctrader_available=ct_ok,
        ctrader_note=ct_msg,
        m1_cache_available=has_m1_cache,
        cursor_ts=resolved_cts,
        replay_min_ts=replay_min_ts,
        replay_max_ts=replay_max_ts,
        is_partial_bar=is_partial,
    )


def get_base_bars_window(
    symbol: str,
    mode: str,
    since_ts: int,
    until_ts: Optional[int] = None,
) -> pd.DataFrame:
    """
    Returns raw chronological M1 (or M5 fallback) bars between [since_ts, until_ts]
    for realistic SL-first Paper Trading order evaluation.
    """
    sym = symbol.upper()
    m = (mode or "replay").lower().strip()
    df = None
    if m == "ctrader":
        df = CTRADER_FEED.get_m1_dataframe(sym)
    if df is None:
        df = load_m1_cache(sym)
    if df is None:
        df = _load_csv_m5_raw(sym)
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=["time_unix", "open", "high", "low", "close", "spread"])

    out = df[df["time_unix"] >= int(since_ts)]
    if until_ts is not None:
        out = out[out["time_unix"] <= int(until_ts)]
    return out.sort_values("time_unix").reset_index(drop=True)
