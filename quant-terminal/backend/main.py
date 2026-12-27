# Tarih / Saat: 2026-12-17 23:08 (+03:00)
"""
FastAPI + WebSocket Backend V2 for Quant & SMC Terminal (Read-Only Signal + Paper Sim).
Supports:
  - cTrader Open API live push + MT5 fallback + 30-day M1 Cache / CSV Replay
  - Zero-lookahead Multi-TF (M3 / M5 / M15 / M30 / H1 / H4) & cursor_ts Partial Bar Replay
  - Isolated Live Paper & Replay Paper accounts (1-click Signal + Manual orders, SQLite journal.db)
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from fastapi import Body, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from config import load_config, save_prop_risk_config
from data_feed import fetch_feed, get_base_bars_window, mt5_status, sync_mt5_30d_m1
from engines.quant_risk import PROP_RISK_MANAGER
from engines.tf_projector import run_engine_for_tf
from feeds.ctrader_feed import CTRADER_FEED, ctrader_status
from feeds.m1_cache import get_m1_cache_status
from journal import init_db, list_signals, record_trade_plans
from models import (
    JournalEntry,
    PaperManageRequest,
    PaperOrderCreate,
    PaperResetRequest,
    RiskConfigUpdate,
    RiskState,
    SnapshotResponse,
)
from notifier import is_telegram_configured, send_telegram_signal
from paper_broker import (
    evaluate_account_on_bars,
    get_paper_state,
    init_paper_db,
    manage_order,
    place_order,
    reset_account,
    update_account_settings,
)

TZ_TR = timezone(timedelta(hours=3))
_LATEST_MARKET: Dict[str, Dict[str, float]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    init_paper_db()
    CTRADER_FEED.ensure_started()
    yield


app = FastAPI(
    title="Quant & SMC Terminal API V2",
    version="2.0.0",
    description="Read-only SMC/ORB Multi-TF Terminal + cTrader/MT5 + 30d M1 Replay + Paper Sim API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _normalize_symbol(symbol: str) -> str:
    s = (symbol or "XAUUSD").upper().strip()
    if s in ("NQ", "NAS100", "US100", "USTEC"):
        return "USTEC"
    if s.startswith("XAU"):
        return "XAUUSD"
    return s


def _normalize_tf(tf: str) -> str:
    t = (tf or "M15").upper().strip()
    return t if t in ("M3", "M5", "M15", "M30", "H1", "H4") else "M15"


def _build_snapshot(
    symbol: str,
    tf: str,
    mode: str = "replay",
    cursor: Optional[int] = None,
    cursor_ts: Optional[int] = None,
    bars: int = 600,
) -> SnapshotResponse:
    sym = _normalize_symbol(symbol)
    tf_norm = _normalize_tf(tf)
    mode_norm = (mode or "replay").lower().strip()
    if mode_norm == "csv":
        mode_norm = "replay"

    cfg = load_config()
    prop_cfg = cfg.get("prop_risk", {})
    xau_risk = float(prop_cfg.get("xau_risk_pct", 1.0))
    nq_risk = float(prop_cfg.get("nq_risk_pct", 0.5))
    prop_bal = float(prop_cfg.get("balance", 10000.0))

    feed, res, engine_name = run_engine_for_tf(
        symbol=sym,
        tf=tf_norm,
        mode=mode_norm,
        cursor=cursor,
        cursor_ts=cursor_ts,
        bars=bars,
        xau_risk=xau_risk,
        nq_risk=nq_risk,
    )

    last_candle = res["candles"][-1]
    last_px = float(last_candle.close)
    last_t = int(feed.cursor_ts or last_candle.time)
    _LATEST_MARKET[sym] = {
        "price": last_px,
        "spread": float(feed.live_spread_px),
        "ts": float(last_t),
    }

    # Evaluate paper positions on recent M1/M5 bars up to feed.cursor_ts (SL before TP)
    paper_acc = "live" if feed.mode in ("ctrader", "mt5") else "replay"
    eval_bars = get_base_bars_window(sym, feed.mode, since_ts=last_t - 7 * 86400, until_ts=last_t)
    if len(eval_bars) > 0:
        evaluate_account_on_bars(paper_acc, sym, eval_bars, current_spread_px=float(feed.live_spread_px))

    eng_key = f"{sym}_{tf_norm}"
    PROP_RISK_MANAGER.update_engine_state(
        eng_key,
        res["active_plan"],
        res["ny_date"],
        res["ny_hm"],
    )

    newly_recorded = record_trade_plans(res["trade_plans"], res["quant"])
    if feed.mode in ("ctrader", "mt5") and newly_recorded and is_telegram_configured():
        for rec in newly_recorded:
            if rec.status in ("WAIT FILL", "WAIT RETEST", "IN TRADE", "BE ARMED"):
                match_plan = next((p for p in res["trade_plans"] if p.uid == rec.uid), None)
                if match_plan is not None:
                    send_telegram_signal(match_plan, res["quant"], balance=prop_bal)

    recent_journal = list_signals(limit=250)
    risk_state = PROP_RISK_MANAGER.get_risk_state(recent_plans_for_dd=recent_journal)

    last_time_ny = str(feed.df["ny_str"].iloc[-1])
    last_time_tr = datetime.fromtimestamp(last_t, tz=TZ_TR).strftime("%Y-%m-%d %H:%M TR")

    return SnapshotResponse(
        symbol=sym,
        tf=tf_norm,
        engine=engine_name,
        mode=feed.mode,
        mt5_available=feed.mt5_available,
        mt5_note=feed.mt5_note,
        cursor=feed.cursor,
        total_bars=feed.total_bars,
        bar_seconds=feed.bar_seconds,
        last_price=last_px,
        last_spread=float(feed.live_spread_px),
        last_time=int(last_candle.time),
        last_time_ny=last_time_ny,
        candles=res["candles"],
        boxes=res["boxes"],
        lines=res["lines"],
        markers=res["markers"],
        trade_plans=res["trade_plans"],
        active_plan=res["active_plan"],
        hud_title=res["hud_title"],
        hud_header_right=res["hud_header_right"],
        hud_rows=res["hud_rows"],
        quant=res["quant"],
        risk_state=risk_state,
        ctrader_available=feed.ctrader_available,
        ctrader_note=feed.ctrader_note,
        m1_cache_available=feed.m1_cache_available,
        cursor_ts=last_t,
        replay_min_ts=feed.replay_min_ts,
        replay_max_ts=feed.replay_max_ts,
        is_partial_bar=feed.is_partial_bar,
        last_time_tr=last_time_tr,
    )


@app.get("/api/health")
def health() -> Dict[str, Any]:
    mt5_ok, mt5_note = mt5_status()
    ct_ok, ct_note = ctrader_status()
    return {
        "status": "ok",
        "ctrader_available": ct_ok,
        "ctrader_note": ct_note,
        "mt5_available": mt5_ok,
        "mt5_note": mt5_note,
        "m1_cache": get_m1_cache_status(),
        "telegram_configured": is_telegram_configured(),
    }


@app.post("/api/cache/sync")
def sync_cache(
    source: str = Query("auto"),
    days: int = Query(30, ge=1, le=35),
) -> Dict[str, Any]:
    src = (source or "auto").lower().strip()
    if src == "ctrader":
        res = CTRADER_FEED.sync_30d_m1(days=days)
    elif src == "mt5":
        res = sync_mt5_30d_m1(days=days)
    else:
        ct_ok, _ = ctrader_status()
        if ct_ok:
            res = CTRADER_FEED.sync_30d_m1(days=days)
        else:
            res = sync_mt5_30d_m1(days=days)
    res["m1_cache"] = get_m1_cache_status()
    return res


@app.get("/api/snapshot", response_model=SnapshotResponse)
def get_snapshot(
    symbol: str = Query("XAUUSD"),
    tf: str = Query("M15"),
    mode: str = Query("replay"),
    cursor: Optional[int] = Query(None),
    cursor_ts: Optional[int] = Query(None),
    bars: int = Query(600, ge=100, le=1200),
) -> SnapshotResponse:
    try:
        return _build_snapshot(
            symbol=symbol,
            tf=tf,
            mode=mode,
            cursor=cursor,
            cursor_ts=cursor_ts,
            bars=bars,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Snapshot hatasi ({symbol} {tf}): {exc}") from exc


@app.get("/api/risk", response_model=RiskState)
def get_risk() -> RiskState:
    recent_journal = list_signals(limit=250)
    return PROP_RISK_MANAGER.get_risk_state(recent_plans_for_dd=recent_journal)


@app.post("/api/risk-config", response_model=RiskState)
def update_risk_config(body: RiskConfigUpdate) -> RiskState:
    updates = body.model_dump(exclude_none=True)
    save_prop_risk_config(updates)
    recent_journal = list_signals(limit=250)
    return PROP_RISK_MANAGER.get_risk_state(recent_plans_for_dd=recent_journal)


@app.get("/api/journal", response_model=list[JournalEntry])
def get_journal(
    symbol: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=500),
) -> list[JournalEntry]:
    sym = _normalize_symbol(symbol) if symbol else None
    return list_signals(symbol=sym, limit=limit)


# === Paper Trading Simulator API (Live Paper & Replay Paper) ===

def _live_price_map() -> Dict[str, float]:
    return {k: v["price"] for k, v in _LATEST_MARKET.items() if v.get("price", 0) > 0}


@app.get("/api/paper/state")
def api_paper_state(account: str = Query("live")):
    return get_paper_state(account, live_prices=_live_price_map())


@app.post("/api/paper/order")
def api_paper_order(body: PaperOrderCreate) -> Dict[str, Any]:
    sym = _normalize_symbol(body.symbol)
    mkt = _LATEST_MARKET.get(sym)
    if mkt is None:
        feed = fetch_feed(sym, _normalize_tf(body.tf), mode="replay" if body.account == "replay" else "ctrader", bars=200)
        mkt = {
            "price": float(feed.df["close"].iloc[-1]),
            "spread": float(feed.live_spread_px),
            "ts": float(feed.cursor_ts),
        }
        _LATEST_MARKET[sym] = mkt

    try:
        order = place_order(
            req=PaperOrderCreate(**{**body.model_dump(), "symbol": sym}),
            current_price=float(mkt["price"]),
            current_ts=int(body.current_ts or mkt["ts"] or time.time()),
            spread_px=float(mkt["spread"]),
        )
        state = get_paper_state(body.account, live_prices=_live_price_map())
        return {"order": order.model_dump(), "state": state.model_dump()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paper/manage/{order_id}")
def api_paper_manage(order_id: int, body: PaperManageRequest = Body(...)) -> Dict[str, Any]:
    try:
        cur_state_live = get_paper_state("live")
        cur_state_rep = get_paper_state("replay")
        target_ord = next(
            (o for o in (cur_state_live.open_orders + cur_state_live.pending_orders + cur_state_rep.open_orders + cur_state_rep.pending_orders) if o.id == order_id),
            None,
        )
        sym = target_ord.symbol if target_ord else "XAUUSD"
        acc = target_ord.account_name if target_ord else "live"
        mkt = _LATEST_MARKET.get(sym, {"price": 0.0, "spread": 0.0, "ts": time.time()})

        updated = manage_order(
            order_id=order_id,
            action=body.action,
            current_price=body.current_price if body.current_price is not None else float(mkt["price"]),
            current_ts=int(body.current_ts or mkt["ts"] or time.time()),
            spread_px=float(mkt["spread"]),
        )
        state = get_paper_state(acc, live_prices=_live_price_map())
        return {"order": updated.model_dump(), "state": state.model_dump()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paper/reset")
def api_paper_reset(body: PaperResetRequest):
    return reset_account(
        account=body.account,
        balance=body.balance,
        cost_profile=body.cost_profile,
        auto_manage=body.auto_manage,
    )


@app.post("/api/paper/settings")
def api_paper_settings(
    account: str = Query("live"),
    cost_profile: Optional[str] = Query(None),
    auto_manage: Optional[bool] = Query(None),
):
    return update_account_settings(
        account=account,
        cost_profile=cost_profile,
        auto_manage=auto_manage,
    )


# === Unified WebSocket Stream (Live Push + Replay Stepping) ===

@app.websocket("/ws/stream")
async def websocket_stream(ws: WebSocket) -> None:
    await ws.accept()
    loop = asyncio.get_running_loop()
    push_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)

    state: Dict[str, Any] = {
        "symbol": "XAUUSD",
        "tf": "M15",
        "mode": "replay",
        "cursor": None,
        "cursor_ts": None,
        "bars": 600,
        "playing": False,
        "interval_ms": 700,
        "step_mode": "active_tf",
    }

    def _on_ctrader_event(ev_sym: str, _ev_payload: dict) -> None:
        if state["mode"] == "ctrader" and ev_sym.upper() == _normalize_symbol(state["symbol"]):
            def _enqueue() -> None:
                if not push_queue.full():
                    push_queue.put_nowait(ev_sym)
            loop.call_soon_threadsafe(_enqueue)

    CTRADER_FEED.register_listener(_on_ctrader_event)

    async def _send_snapshot() -> None:
        snap = await asyncio.to_thread(
            _build_snapshot,
            state["symbol"],
            state["tf"],
            state["mode"],
            state["cursor"],
            state["cursor_ts"],
            state["bars"],
        )
        state["cursor"] = snap.cursor
        state["cursor_ts"] = snap.cursor_ts
        await ws.send_text(json.dumps({"type": "snapshot", "payload": snap.model_dump()}))

    ws_task: Optional[asyncio.Task[str]] = None
    q_task: Optional[asyncio.Task[str]] = None
    try:
        while True:
            is_live = state["mode"] in ("ctrader", "mt5")
            timeout_sec = (
                max(0.20, state["interval_ms"] / 1000.0)
                if (state["playing"] and state["mode"] == "replay")
                else (2.0 if is_live else 30.0)
            )

            if ws_task is None or ws_task.done():
                ws_task = asyncio.create_task(ws.receive_text())
            if q_task is None or q_task.done():
                q_task = asyncio.create_task(push_queue.get())

            done, _pending = await asyncio.wait(
                {ws_task, q_task},
                timeout=timeout_sec,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if ws_task in done:
                raw = ws_task.result()
                ws_task = None
                msg = json.loads(raw)
                action = msg.get("action", "subscribe")
                if action == "subscribe":
                    state["symbol"] = msg.get("symbol", state["symbol"])
                    state["tf"] = msg.get("tf", state["tf"])
                    state["mode"] = msg.get("mode", state["mode"])
                    state["cursor"] = msg.get("cursor", None)
                    state["cursor_ts"] = msg.get("cursor_ts", None)
                    state["bars"] = int(msg.get("bars", 600))
                    state["playing"] = bool(msg.get("playing", False))
                    state["step_mode"] = msg.get("step_mode", state["step_mode"])
                    if "interval_ms" in msg:
                        state["interval_ms"] = int(msg["interval_ms"])
                    await _send_snapshot()
                elif action == "step_ts":
                    delta_sec = int(msg.get("delta_sec", 60))
                    if state["cursor_ts"] is not None:
                        state["cursor_ts"] = int(state["cursor_ts"]) + delta_sec
                    await _send_snapshot()
                elif action == "step":
                    delta = int(msg.get("delta", 1))
                    if state["cursor_ts"] is not None and state["mode"] in ("replay", "csv"):
                        step_sec = 60 if state["step_mode"] == "1m" else {"M3": 180, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400}.get(_normalize_tf(state["tf"]), 900)
                        state["cursor_ts"] = int(state["cursor_ts"]) + delta * step_sec
                    elif state["cursor"] is not None:
                        state["cursor"] = max(100, int(state["cursor"]) + delta)
                    await _send_snapshot()
                elif action == "jump_ts":
                    state["cursor_ts"] = int(msg.get("cursor_ts")) if msg.get("cursor_ts") is not None else None
                    await _send_snapshot()
                elif action == "jump":
                    state["cursor"] = int(msg.get("cursor")) if msg.get("cursor") is not None else None
                    await _send_snapshot()
                elif action == "play":
                    state["playing"] = True
                    if "interval_ms" in msg:
                        state["interval_ms"] = int(msg["interval_ms"])
                    if "step_mode" in msg:
                        state["step_mode"] = msg["step_mode"]
                    await _send_snapshot()
                elif action == "pause":
                    state["playing"] = False
                elif action == "ping":
                    await ws.send_text(json.dumps({"type": "pong"}))
            elif q_task in done:
                q_task = None
                while not push_queue.empty():
                    push_queue.get_nowait()
                await _send_snapshot()
            else:
                if state["playing"] and state["mode"] == "replay":
                    step_sec = 60 if state["step_mode"] == "1m" else {"M3": 180, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400}.get(_normalize_tf(state["tf"]), 900)
                    if state["cursor_ts"] is not None:
                        state["cursor_ts"] = int(state["cursor_ts"]) + step_sec
                    elif state["cursor"] is not None:
                        state["cursor"] = int(state["cursor"]) + 1
                    await _send_snapshot()
                elif state["mode"] in ("ctrader", "mt5"):
                    await _send_snapshot()
    except WebSocketDisconnect:
        return
    except Exception:
        return
    finally:
        if ws_task and not ws_task.done():
            ws_task.cancel()
        if q_task and not q_task.done():
            q_task.cancel()
        CTRADER_FEED.unregister_listener(_on_ctrader_event)
