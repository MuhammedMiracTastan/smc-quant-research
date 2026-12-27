# Tarih / Saat: 2026-12-17 22:55 (+03:00)
"""
Multi-TF Projection Adapter (M3 / M5 / M15 / M30 / H1 / H4) for V10 Engines.
Zero modifications to proven V10 strategy modules (xau_v4_flex_engine, xau_m5_scalp_engine, nq_orb_engine).
When the user selects a chart TF different from the engine's canonical TF (e.g. XAU 3m, NQ 3m/5m/30m),
the display candles come from the requested TF while canonical V10 Trade Plans, ORB/Killzones,
and Levels are snapped cleanly onto valid display bar timestamps with zero future leakage.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Dict, List, Optional, Tuple

from data_feed import FeedResult, fetch_feed
from engines.nq_orb_engine import run_nq_orb
from engines.xau_m5_scalp_engine import run_xau_m5_scalp
from engines.xau_v4_flex_engine import run_xau_v4_flex
from models import BoxOverlay, Candle, LineOverlay, MarkerOverlay, safe_float


def _build_candles_from_feed(feed: FeedResult) -> List[Candle]:
    df = feed.df
    disp_start = feed.display_start_idx
    n = len(df)
    t_unix = df["time_unix"].values
    o = df["open"].values
    h = df["high"].values
    l = df["low"].values
    c = df["close"].values
    v = df["tick_volume"].values
    sp = df["spread"].values
    return [
        Candle(
            time=int(t_unix[k]),
            open=round(safe_float(o[k]), 2),
            high=round(safe_float(h[k]), 2),
            low=round(safe_float(l[k]), 2),
            close=round(safe_float(c[k]), 2),
            volume=round(safe_float(v[k]), 1),
            spread=round(safe_float(sp[k]), 1),
        )
        for k in range(disp_start, n)
    ]


def _snap_ts(candle_times: List[int], ts: int) -> int:
    if not candle_times:
        return ts
    idx = bisect_right(candle_times, int(ts)) - 1
    if idx < 0:
        return candle_times[0]
    if idx >= len(candle_times):
        return candle_times[-1]
    return candle_times[idx]


def _project_overlays(
    res: dict,
    display_candles: List[Candle],
    src_bar_seconds: int,
    dst_bar_seconds: int,
) -> dict:
    if not display_candles:
        return res
    c_times = [c.time for c in display_candles]
    min_t = c_times[0]
    scale = max(0.5, float(src_bar_seconds) / float(max(60, dst_bar_seconds)))

    proj_boxes: List[BoxOverlay] = []
    for b in res["boxes"]:
        if b.time2 < min_t and b.extend_right_bars <= 0:
            continue
        t1 = _snap_ts(c_times, max(min_t, b.time1))
        t2 = _snap_ts(c_times, max(t1, b.time2))
        ext = int(round(b.extend_right_bars * scale)) if b.extend_right_bars > 0 else 0
        proj_boxes.append(
            b.model_copy(update={"time1": t1, "time2": t2, "extend_right_bars": ext})
        )

    proj_lines: List[LineOverlay] = []
    for ln in res["lines"]:
        if ln.time2 < min_t and ln.extend_right_bars <= 0:
            continue
        t1 = _snap_ts(c_times, max(min_t, ln.time1))
        t2 = _snap_ts(c_times, max(t1, ln.time2))
        ext = int(round(ln.extend_right_bars * scale)) if ln.extend_right_bars > 0 else 0
        proj_lines.append(
            ln.model_copy(update={"time1": t1, "time2": t2, "extend_right_bars": ext})
        )

    proj_markers: List[MarkerOverlay] = []
    for m in res["markers"]:
        if m.time < min_t:
            continue
        proj_markers.append(m.model_copy(update={"time": _snap_ts(c_times, m.time)}))

    res["candles"] = display_candles
    res["boxes"] = proj_boxes
    res["lines"] = proj_lines
    res["markers"] = proj_markers
    return res


def run_engine_for_tf(
    symbol: str,
    tf: str,
    mode: str = "replay",
    cursor: Optional[int] = None,
    cursor_ts: Optional[int] = None,
    bars: int = 600,
    xau_risk: float = 1.0,
    nq_risk: float = 0.5,
) -> Tuple[FeedResult, dict, str]:
    """
    Loads the requested display TF feed, executes the matching V10 engine on its canonical TF
    at the exact same `cursor_ts` (zero lookahead), and projects overlays if needed.
    Returns `(display_feed, engine_result, engine_name)`.
    """
    sym = symbol.upper()
    tf_u = tf.upper()
    if tf_u not in ("M3", "M5", "M15", "M30", "H1", "H4"):
        tf_u = "M15"

    if sym == "XAUUSD":
        if tf_u in ("M15", "M30"):
            feed = fetch_feed(sym, tf_u, mode=mode, cursor=cursor, cursor_ts=cursor_ts, bars=bars)
            res = run_xau_v4_flex(feed, risk_pct=xau_risk)
            return feed, res, "XAU V4 Flex V10"
        if tf_u == "M5":
            feed = fetch_feed(sym, "M5", mode=mode, cursor=cursor, cursor_ts=cursor_ts, bars=bars)
            res = run_xau_m5_scalp(feed, risk_pct=round(min(xau_risk, 0.5), 2), daily_eod=True)
            return feed, res, "XAU M5 Scalp V1"

        # M3 -> M5 Scalp projected onto 3m; H1/H4 -> V4 Flex M15 projected onto H1/H4
        disp_feed = fetch_feed(sym, tf_u, mode=mode, cursor=None, cursor_ts=cursor_ts, bars=bars)
        aligned_cts = disp_feed.cursor_ts if (cursor_ts is not None or disp_feed.mode == "replay") else None
        if tf_u == "M3":
            src_feed = fetch_feed(sym, "M5", mode=disp_feed.mode, cursor=None, cursor_ts=aligned_cts, bars=max(bars, 600))
            res = run_xau_m5_scalp(src_feed, risk_pct=round(min(xau_risk, 0.5), 2), daily_eod=True)
            eng_name = "XAU M5 Scalp V1 (3m Projeksiyon)"
        else:
            src_feed = fetch_feed(sym, "M15", mode=disp_feed.mode, cursor=None, cursor_ts=aligned_cts, bars=max(bars, 800))
            res = run_xau_v4_flex(src_feed, risk_pct=xau_risk)
            eng_name = f"XAU V4 Flex V10 ({tf_u} Projeksiyon)"

        disp_candles = _build_candles_from_feed(disp_feed)
        res = _project_overlays(res, disp_candles, src_feed.bar_seconds, disp_feed.bar_seconds)
        return disp_feed, res, eng_name

    if sym == "USTEC":
        if tf_u == "M15":
            feed = fetch_feed(sym, "M15", mode=mode, cursor=cursor, cursor_ts=cursor_ts, bars=bars)
            res = run_nq_orb(feed, risk_pct=nq_risk)
            return feed, res, "NQ ORB Pro V1"

        disp_feed = fetch_feed(sym, tf_u, mode=mode, cursor=None, cursor_ts=cursor_ts, bars=bars)
        aligned_cts = disp_feed.cursor_ts if (cursor_ts is not None or disp_feed.mode == "replay") else None
        src_feed = fetch_feed(sym, "M15", mode=disp_feed.mode, cursor=None, cursor_ts=aligned_cts, bars=max(bars, 600))
        res = run_nq_orb(src_feed, risk_pct=nq_risk)
        disp_candles = _build_candles_from_feed(disp_feed)
        res = _project_overlays(res, disp_candles, src_feed.bar_seconds, disp_feed.bar_seconds)
        return disp_feed, res, f"NQ ORB Pro V1 ({tf_u} Projeksiyon)"

    raise ValueError(f"Desteklenmeyen sembol: {symbol}")
