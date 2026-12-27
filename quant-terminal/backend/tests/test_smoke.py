# Tarih / Saat: 2026-12-17 23:35 (+03:00)
"""
Comprehensive Backend Smoke & V2 Invariant Tests for Quant & SMC Terminal.
Covers:
  - V10 parity snapshots (XAUUSD M15, XAUUSD M5, USTEC M15) with strict ascending 10-digit Unix timestamps
  - Risk config & SQLite journal + WebSocket stepping
  - M1 -> M3 / M5 / M15 / M30 causal resampling accuracy
  - cursor_ts zero-lookahead guarantee across M15 <-> M3 switching (partial candle OHLC)
  - PaperBroker 1-click limit/market entry, auto lot sizing, same-bar SL-before-TP, ECN $7/lot commission,
    move_be & 50% partial close, and live vs replay account isolation
  - Graceful fallback when cTrader credentials are absent
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from feeds.m1_cache import normalize_m1_df  # noqa: E402
from main import app  # noqa: E402
from models import PaperOrderCreate  # noqa: E402
from paper_broker import (  # noqa: E402
    compute_lots,
    evaluate_account_on_bars,
    get_paper_state,
    init_paper_db,
    manage_order,
    place_order,
    reset_account,
)
from replay_engine import build_causal_tf_dataset  # noqa: E402


client = TestClient(app)


def _assert_no_nan_or_inf(obj, path="root"):
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_nan_or_inf(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_nan_or_inf(item, f"{path}[{idx}]")


def _assert_strict_unix_candles(candles: list[dict]):
    assert len(candles) > 0
    prev_t = -1
    for idx, c in enumerate(candles):
        t = int(c["time"])
        assert t > 1_500_000_000, f"Invalid Unix timestamp at index {idx}: {t}"
        assert t > prev_t, f"Non-ascending/duplicate candle time at index {idx}: {t} <= {prev_t}"
        prev_t = t


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert isinstance(data["mt5_available"], bool)
    assert isinstance(data["ctrader_available"], bool)
    assert "m1_cache" in data


def test_snapshot_xau_m15():
    r = client.get("/api/snapshot", params={"symbol": "XAUUSD", "tf": "M15", "mode": "csv", "bars": 600})
    assert r.status_code == 200, r.text
    data = r.json()
    _assert_no_nan_or_inf(data)
    _assert_strict_unix_candles(data["candles"])
    assert data["symbol"] == "XAUUSD"
    assert data["tf"] == "M15"
    assert data["engine"] == "XAU V4 Flex V10"
    assert len(data["candles"]) == 600
    assert len(data["hud_rows"]) >= 6
    assert data["quant"]["atr14"] > 0
    assert len(data["boxes"]) > 0
    assert len(data["lines"]) > 0
    assert len(data["trade_plans"]) > 0


def test_snapshot_xau_m5():
    r = client.get("/api/snapshot", params={"symbol": "XAUUSD", "tf": "M5", "mode": "csv", "bars": 600})
    assert r.status_code == 200, r.text
    data = r.json()
    _assert_no_nan_or_inf(data)
    _assert_strict_unix_candles(data["candles"])
    assert data["symbol"] == "XAUUSD"
    assert data["tf"] == "M5"
    assert data["engine"] == "XAU M5 Scalp V1"
    assert len(data["candles"]) == 600
    assert len(data["hud_rows"]) >= 6
    assert data["quant"]["atr14"] > 0


def test_snapshot_ustec_m15():
    r = client.get("/api/snapshot", params={"symbol": "USTEC", "tf": "M15", "mode": "csv", "bars": 600})
    assert r.status_code == 200, r.text
    data = r.json()
    _assert_no_nan_or_inf(data)
    _assert_strict_unix_candles(data["candles"])
    assert data["symbol"] == "USTEC"
    assert data["tf"] == "M15"
    assert data["engine"] == "NQ ORB Pro V1"
    assert len(data["candles"]) == 600
    assert len(data["hud_rows"]) == 12
    assert data["quant"]["atr14"] > 0
    assert len(data["boxes"]) > 0


def test_risk_and_journal():
    r_get = client.get("/api/risk")
    assert r_get.status_code == 200
    orig = r_get.json()
    assert orig["balance"] > 0

    r_post = client.post("/api/risk-config", json={"xau_risk_pct": 0.5, "nq_risk_pct": 0.5})
    assert r_post.status_code == 200
    assert r_post.json()["xau_risk_pct"] == 0.5

    client.post(
        "/api/risk-config",
        json={"xau_risk_pct": orig["xau_risk_pct"], "nq_risk_pct": orig["nq_risk_pct"]},
    )

    r_j = client.get("/api/journal", params={"limit": 50})
    assert r_j.status_code == 200
    rows = r_j.json()
    assert isinstance(rows, list)
    assert len(rows) > 0


def test_websocket_replay_step():
    with client.websocket_connect("/ws/stream") as ws:
        ws.send_text(json.dumps({"action": "subscribe", "symbol": "XAUUSD", "tf": "M15", "mode": "csv", "bars": 300}))
        msg1 = json.loads(ws.receive_text())
        assert msg1["type"] == "snapshot"
        c1 = msg1["payload"]["cursor"]
        assert len(msg1["payload"]["candles"]) == 300

        ws.send_text(json.dumps({"action": "step", "delta": -5}))
        msg2 = json.loads(ws.receive_text())
        assert msg2["type"] == "snapshot"
        assert msg2["payload"]["cursor"] == c1 - 5


# === V2 Automated Verification Tests ===

def _make_synthetic_m1(start_iso: str = "2026-12-01 13:00", minutes: int = 120) -> pd.DataFrame:
    base_ts = int(pd.Timestamp(start_iso, tz="UTC").timestamp())
    rows = []
    for i in range(minutes):
        t = base_ts + i * 60
        # Dramatic spike AFTER 14:07 UTC (minute 67) to detect any future lookahead!
        if i <= 67:
            px = 2650.0 + (i % 7) * 0.25
            hi = px + 0.40
            lo = px - 0.30
        else:
            px = 2999.0 + i
            hi = 3100.0
            lo = 2500.0
        rows.append({
            "time_unix": t,
            "open": px,
            "high": hi,
            "low": lo,
            "close": px + 0.10,
            "tick_volume": 100.0,
            "spread": 15.0,
        })
    return normalize_m1_df(pd.DataFrame(rows))


def test_v2_m1_causal_multi_tf_and_zero_lookahead():
    m1 = _make_synthetic_m1("2026-12-01 13:00", minutes=120)
    # cursor_ts at 14:07 UTC -> minute index 67
    cursor_ts = int(pd.Timestamp("2026-12-01 14:07", tz="UTC").timestamp())

    # 1. Verify M3 / M5 / M15 / M30 all build cleanly without lookahead
    for tf in ("M3", "M5", "M15", "M30"):
        df_tf, is_partial = build_causal_tf_dataset(m1, tf, cursor_ts=cursor_ts, base_bar_seconds=60)
        assert len(df_tf) > 0
        # None of the huge 2999/3100 future spikes (> 14:07) may leak into ANY OHLC column!
        assert float(df_tf["high"].max()) < 2660.0, f"Future high leaked into {tf}!"
        assert float(df_tf["low"].min()) > 2645.0, f"Future low leaked into {tf}!"
        # At 14:07, M15 (14:00..14:15) and M3 (14:06..14:09) MUST both be partial in-progress candles
        if tf in ("M3", "M5", "M15", "M30"):
            assert is_partial is True

    # 2. Verify M15 <-> M3 switching at cursor_ts = 14:07 produces exact matching last close (< 14:08)
    m15_df, _ = build_causal_tf_dataset(m1, "M15", cursor_ts=cursor_ts, base_bar_seconds=60)
    m3_df, _ = build_causal_tf_dataset(m1, "M3", cursor_ts=cursor_ts, base_bar_seconds=60)
    assert math.isclose(float(m15_df["close"].iloc[-1]), float(m3_df["close"].iloc[-1]), rel_tol=1e-9)
    assert int(m15_df["time_unix"].iloc[-1]) == int(pd.Timestamp("2026-12-01 14:00", tz="UTC").timestamp())
    assert int(m3_df["time_unix"].iloc[-1]) == int(pd.Timestamp("2026-12-01 14:06", tz="UTC").timestamp())


def test_v2_paper_broker_lifecycle_and_isolation(tmp_path: Path):
    db = tmp_path / "paper_test.db"
    init_paper_db(db)
    reset_account("live", balance=10000.0, cost_profile="ecn", auto_manage=False, db_path=db)
    reset_account("replay", balance=10000.0, cost_profile="ecn", auto_manage=False, db_path=db)

    # 1. Auto lot calculation ($10,000, 1.0% risk = $100; 2.0pt stop on XAUUSD $100/unit -> 0.50 lot)
    lots, risk_usd = compute_lots("XAUUSD", 10000.0, 1.0, 2650.0, 2648.0)
    assert math.isclose(risk_usd, 100.0, abs_tol=1e-6)
    assert math.isclose(lots, 0.50, abs_tol=1e-6)

    t0 = 1796130000
    # 2. Place LIMIT order on REPLAY account & check same-bar SL-BEFORE-TP rule!
    ord_lim = place_order(
        PaperOrderCreate(
            account="replay",
            symbol="XAUUSD",
            tf="M15",
            tier="T1",
            direction=1,
            order_type="limit",
            risk_pct=1.0,
            entry=2650.0,
            sl=2648.0,
            tp2=2654.0,
            cost_profile="ecn",
            current_ts=t0,
        ),
        current_price=2651.0,
        current_ts=t0,
        spread_px=0.20,
        db_path=db,
    )
    assert ord_lim.status == "PENDING"
    assert math.isclose(ord_lim.lots, 0.50, abs_tol=1e-6)

    # Live account must stay completely isolated!
    live_st = get_paper_state("live", db_path=db)
    assert len(live_st.pending_orders) == 0
    assert len(live_st.open_orders) == 0

    # Bar touches BOTH SL (2648) AND TP (2654) after fill -> MUST exit at SL FIRST!
    conflict_bars = pd.DataFrame([
        {"time_unix": t0 + 60, "high": 2655.0, "low": 2647.5},
    ])
    evaluate_account_on_bars("replay", "XAUUSD", conflict_bars, current_spread_px=0.20, db_path=db)
    rep_st = get_paper_state("replay", db_path=db)
    assert len(rep_st.closed_orders) == 1
    closed_o = rep_st.closed_orders[0]
    assert closed_o.close_reason == "SL HIT"
    # Gross loss = -$100.00, ECN commission = 0.50 lots * $7.00 = $3.50 -> Net -$103.50
    assert math.isclose(closed_o.commission_usd, 3.50, abs_tol=1e-2)
    assert math.isclose(closed_o.realized_pnl_usd, -103.50, abs_tol=1e-2)
    assert math.isclose(rep_st.balance, 10000.0 - 103.50, abs_tol=1e-2)

    # 3. Market order on LIVE account: move_be + 50% partial close
    ord_mkt = place_order(
        PaperOrderCreate(
            account="live",
            symbol="XAUUSD",
            tf="M15",
            tier="MANUEL",
            direction=1,
            order_type="market",
            risk_pct=1.0,
            sl=2648.0,
            tp2=2656.0,
            cost_profile="ecn",
            current_ts=t0,
        ),
        current_price=2650.0,
        current_ts=t0,
        spread_px=0.0,
        db_path=db,
    )
    assert ord_mkt.status == "OPEN"
    be_o = manage_order(ord_mkt.id, "move_be", current_price=2652.0, current_ts=t0 + 60, db_path=db)
    assert be_o.be_done is True
    assert math.isclose(be_o.sl, 2650.0, abs_tol=1e-2)

    half_o = manage_order(ord_mkt.id, "close_half", current_price=2652.0, current_ts=t0 + 120, db_path=db)
    assert half_o.half_closed is True
    assert half_o.status == "OPEN"
    assert math.isclose(half_o.remaining_lots, 0.25, abs_tol=1e-2)
    assert half_o.realized_pnl_usd > 0


def test_v2_ctrader_missing_creds_graceful_fallback():
    # Must NOT crash when cTrader credentials are empty; falls back cleanly to MT5 or Replay
    r = client.get("/api/snapshot", params={"symbol": "XAUUSD", "tf": "M15", "mode": "ctrader", "bars": 200})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ctrader_available"] is False
    assert data["mode"] in ("mt5", "replay")
    _assert_strict_unix_candles(data["candles"])
