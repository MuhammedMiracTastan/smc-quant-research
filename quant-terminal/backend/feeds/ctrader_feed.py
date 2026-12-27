# Tarih / Saat: 2026-12-17 22:42 (+03:00)
"""
Spotware cTrader Open API (Protobuf / WebSocket-style TCP) Read-Only Live Feed & 30-Day M1 Sync.
- Reads credentials strictly from .env / environment (CTRADER_CLIENT_ID, CTRADER_CLIENT_SECRET,
  CTRADER_ACCESS_TOKEN, CTRADER_ACCOUNT_ID, CTRADER_ENV=demo|live).
- Gracefully reports ctrader_available=False if unconfigured; NEVER crashes the terminal.
- STRICTLY READ-ONLY MARKET DATA: zero order-sending or live trading requests.
"""

from __future__ import annotations

import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from dotenv import load_dotenv

from config import BACKEND_DIR, get_symbol_aliases
from feeds.m1_cache import load_m1_cache, normalize_m1_df, save_m1_cache

_ENV_PATH = BACKEND_DIR / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH)

try:
    import ctrader_open_api  # type: ignore  # noqa: F401
    _CTRADER_SDK_INSTALLED = True
except Exception:
    _CTRADER_SDK_INSTALLED = False


def _read_creds() -> Dict[str, str]:
    if _ENV_PATH.exists():
        load_dotenv(_ENV_PATH, override=False)
    return {
        "client_id": os.getenv("CTRADER_CLIENT_ID", "").strip(),
        "client_secret": os.getenv("CTRADER_CLIENT_SECRET", "").strip(),
        "access_token": os.getenv("CTRADER_ACCESS_TOKEN", "").strip(),
        "account_id": os.getenv("CTRADER_ACCOUNT_ID", "").strip(),
        "env": (os.getenv("CTRADER_ENV", "demo").strip().lower() or "demo"),
    }


def has_ctrader_credentials() -> bool:
    c = _read_creds()
    return bool(c["client_id"] and c["client_secret"] and c["access_token"] and c["account_id"].isdigit())


class CTraderFeedManager:
    """Thread-safe Spotware cTrader Open API live tick/M1 subscriber + 30d M1 downloader."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connected = False
        self._authenticated = False
        self._last_note = "Baslatilmadi"
        self._client = None
        self._thread: Optional[threading.Thread] = None
        self._started = False
        self._stop_requested = False

        self._symbol_ids: Dict[str, int] = {}
        self._id_to_canonical: Dict[int, str] = {}
        self._symbol_digits: Dict[str, int] = {"XAUUSD": 2, "USTEC": 2, "SPX500": 2}
        self._live_spreads: Dict[str, float] = {}
        self._live_m1: Dict[str, List[dict]] = {"XAUUSD": [], "USTEC": [], "SPX500": []}
        self._listeners: List[Callable[[str, dict], None]] = []

    def register_listener(self, cb: Callable[[str, dict], None]) -> None:
        with self._lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def unregister_listener(self, cb: Callable[[str, dict], None]) -> None:
        with self._lock:
            self._listeners = [fn for fn in self._listeners if fn != cb]

    def _emit_event(self, symbol: str, payload: dict) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(symbol, payload)
            except Exception:
                pass

    def status(self) -> Tuple[bool, str]:
        if not _CTRADER_SDK_INSTALLED:
            return False, "ctrader-open-api paketi kurulu degil (MT5/Replay aktif)."
        if not has_ctrader_credentials():
            return False, "cTrader .env bilgileri tanimli degil (MT5/Replay aktif)."
        with self._lock:
            if self._connected and self._authenticated:
                return True, f"cTrader Open API Canli ({_read_creds()['env'].upper()})"
            return False, self._last_note or "cTrader baglantisi bekleniyor..."

    def ensure_started(self) -> None:
        if not _CTRADER_SDK_INSTALLED or not has_ctrader_credentials():
            return
        with self._lock:
            if self._started:
                return
            self._started = True
            self._last_note = "cTrader Open API baglaniyor..."
        t = threading.Thread(target=self._run_reactor_loop, name="ctrader-feed-thread", daemon=True)
        self._thread = t
        t.start()

    def _run_reactor_loop(self) -> None:
        try:
            from ctrader_open_api import Client, EndPoints, Protobuf, TcpProtocol  # type: ignore
            from ctrader_open_api.messages import OpenApiMessages_pb2 as OAMsg  # type: ignore
            from ctrader_open_api.messages import OpenApiModelMessages_pb2 as OAModel  # type: ignore
            from twisted.internet import reactor  # type: ignore
        except Exception as exc:
            with self._lock:
                self._last_note = f"cTrader SDK yukleme hatasi: {exc}"
            return

        creds = _read_creds()
        host = EndPoints.PROTOBUF_LIVE_HOST if creds["env"] == "live" else EndPoints.PROTOBUF_DEMO_HOST
        port = EndPoints.PROTOBUF_PORT

        client = Client(host, port, TcpProtocol)
        self._client = client

        def _on_error(failure) -> None:
            with self._lock:
                self._last_note = f"cTrader API hatasi: {failure}"

        def _subscribe_symbols(client_obj, account_id: int) -> None:
            req_syms = OAMsg.ProtoOASymbolsListReq()
            req_syms.ctidTraderAccountId = account_id
            req_syms.includeArchivedSymbols = False
            d = client_obj.send(req_syms)

            def _after_syms(res_msg) -> None:
                parsed = Protobuf.extract(res_msg)
                sym_list = getattr(parsed, "symbol", [])
                name_map = {str(s.symbolName).upper(): s for s in sym_list}
                matched_ids: List[int] = []

                with self._lock:
                    for canonical in ("XAUUSD", "USTEC", "SPX500"):
                        for alias in get_symbol_aliases(canonical):
                            found = name_map.get(alias.upper())
                            if found is not None:
                                sid = int(found.symbolId)
                                self._symbol_ids[canonical] = sid
                                self._id_to_canonical[sid] = canonical
                                self._symbol_digits[canonical] = int(getattr(found, "digits", 2) or 2)
                                matched_ids.append(sid)
                                break

                if not matched_ids:
                    with self._lock:
                        self._last_note = "cTrader hesabinda XAUUSD/USTEC sembolu bulunamadi."
                    return

                spot_req = OAMsg.ProtoOASubscribeSpotsReq()
                spot_req.ctidTraderAccountId = account_id
                spot_req.symbolId.extend(matched_ids)
                spot_req.subscribeToSpotTimestamp = True
                client_obj.send(spot_req).addErrback(_on_error)

                for sid in matched_ids:
                    tb_req = OAMsg.ProtoOASubscribeLiveTrendbarReq()
                    tb_req.ctidTraderAccountId = account_id
                    tb_req.symbolId = sid
                    tb_req.period = OAModel.ProtoOATrendbarPeriod.M1
                    client_obj.send(tb_req).addErrback(_on_error)

                with self._lock:
                    self._authenticated = True
                    self._last_note = f"cTrader Open API Canli ({len(matched_ids)} sembol)"

            d.addCallback(_after_syms)
            d.addErrback(_on_error)

        def _on_connected(client_obj) -> None:
            with self._lock:
                self._connected = True
                self._last_note = "cTrader TCP baglandi, kimlik dogrulaniyor..."
            c_now = _read_creds()
            app_req = OAMsg.ProtoOAApplicationAuthReq()
            app_req.clientId = c_now["client_id"]
            app_req.clientSecret = c_now["client_secret"]

            def _after_app(_res) -> None:
                acc_req = OAMsg.ProtoOAAccountAuthReq()
                acc_req.ctidTraderAccountId = int(c_now["account_id"])
                acc_req.accessToken = c_now["access_token"]
                client_obj.send(acc_req).addCallback(lambda _r: _subscribe_symbols(client_obj, int(c_now["account_id"]))).addErrback(_on_error)

            client_obj.send(app_req).addCallback(_after_app).addErrback(_on_error)

        def _on_disconnected(_client_obj, reason) -> None:
            with self._lock:
                self._connected = False
                self._authenticated = False
                self._last_note = f"cTrader baglantisi kesildi ({reason}); yeniden baglaniyor..."

        def _on_message(_client_obj, message) -> None:
            try:
                payload = Protobuf.extract(message)
                p_name = payload.DESCRIPTOR.name
                if p_name == "ProtoOASpotEvent":
                    sid = int(getattr(payload, "symbolId", 0))
                    with self._lock:
                        canonical = self._id_to_canonical.get(sid)
                    if not canonical:
                        return
                    bid_raw = getattr(payload, "bid", 0)
                    ask_raw = getattr(payload, "ask", 0)
                    if bid_raw and ask_raw and ask_raw >= bid_raw:
                        spr = (float(ask_raw) - float(bid_raw)) / 100000.0
                        with self._lock:
                            self._live_spreads[canonical] = max(0.0, spr)
                        self._emit_event(canonical, {"event": "tick", "spread": spr})

                    trendbars = getattr(payload, "trendbar", [])
                    if trendbars:
                        self._ingest_trendbars(canonical, trendbars)
            except Exception:
                pass

        client.setConnectedCallback(_on_connected)
        client.setDisconnectedCallback(_on_disconnected)
        client.setMessageReceivedCallback(_on_message)
        client.startService()
        try:
            if not reactor.running:
                reactor.run(installSignalHandlers=False)
        except Exception as exc:
            with self._lock:
                self._last_note = f"cTrader reactor hatasi: {exc}"

    def _ingest_trendbars(self, canonical: str, trendbars) -> None:
        digits = self._symbol_digits.get(canonical, 2)
        rows = []
        for tb in trendbars:
            low_raw = int(getattr(tb, "low", 0))
            if low_raw <= 0:
                continue
            lo = low_raw / 100000.0
            op = lo + (int(getattr(tb, "deltaOpen", 0)) / 100000.0)
            hi = lo + (int(getattr(tb, "deltaHigh", 0)) / 100000.0)
            cl = lo + (int(getattr(tb, "deltaClose", 0)) / 100000.0)
            ts_min = int(getattr(tb, "utcTimestampInMinutes", 0))
            if ts_min <= 0:
                continue
            t_unix = ts_min * 60
            vol = float(getattr(tb, "volume", 0) or 0.0)
            spr = float(self._live_spreads.get(canonical, 0.0))
            rows.append({
                "time_unix": t_unix,
                "open": round(op, digits),
                "high": round(hi, digits),
                "low": round(lo, digits),
                "close": round(cl, digits),
                "tick_volume": vol,
                "spread": spr,
            })

        if not rows:
            return
        with self._lock:
            buf = self._live_m1.setdefault(canonical, [])
            by_ts = {r["time_unix"]: r for r in buf}
            for r in rows:
                by_ts[r["time_unix"]] = r
            merged = sorted(by_ts.values(), key=lambda x: x["time_unix"])[-4500:]
            self._live_m1[canonical] = merged
        self._emit_event(canonical, {"event": "m1_bar", "latest_ts": rows[-1]["time_unix"]})

    def get_live_spread(self, symbol: str) -> Optional[float]:
        with self._lock:
            return self._live_spreads.get(symbol.upper())

    def get_m1_dataframe(self, symbol: str) -> Optional[pd.DataFrame]:
        sym = symbol.upper()
        cached = load_m1_cache(sym)
        with self._lock:
            live_rows = list(self._live_m1.get(sym, []))

        if not live_rows:
            return cached
        live_df = normalize_m1_df(pd.DataFrame(live_rows))
        if cached is None or len(cached) == 0:
            return live_df
        combined = pd.concat([cached, live_df], ignore_index=True)
        return normalize_m1_df(combined)

    def sync_30d_m1(self, symbols: Optional[List[str]] = None, days: int = 30) -> Dict[str, dict]:
        ok, note = self.status()
        if not ok or self._client is None:
            return {"ok": False, "error": note, "symbols": {}}

        from ctrader_open_api import Protobuf  # type: ignore
        from ctrader_open_api.messages import OpenApiMessages_pb2 as OAMsg  # type: ignore
        from ctrader_open_api.messages import OpenApiModelMessages_pb2 as OAModel  # type: ignore
        from twisted.internet import reactor  # type: ignore

        target_syms = [s.upper() for s in (symbols or ["XAUUSD", "USTEC", "SPX500"])]
        acc_id = int(_read_creds()["account_id"])
        results: Dict[str, dict] = {}
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - int(days) * 86400 * 1000
        chunk_ms = 5 * 86400 * 1000  # Spotware M1 trendbar cap (~1 week per query)

        for sym in target_syms:
            with self._lock:
                sid = self._symbol_ids.get(sym)
            if not sid:
                results[sym] = {"synced": False, "bars": 0, "reason": "Sembol ID eslesmedi"}
                continue

            all_rows: List[dict] = []
            cur_from = start_ms
            while cur_from < now_ms:
                cur_to = min(now_ms, cur_from + chunk_ms)
                done_ev = threading.Event()
                holder: Dict[str, object] = {}

                def _send_chunk(f_ms=cur_from, t_ms=cur_to, ev=done_ev, out=holder) -> None:
                    req = OAMsg.ProtoOAGetTrendbarsReq()
                    req.ctidTraderAccountId = acc_id
                    req.symbolId = sid
                    req.period = OAModel.ProtoOATrendbarPeriod.M1
                    req.fromTimestamp = f_ms
                    req.toTimestamp = t_ms
                    req.count = 50000
                    d = self._client.send(req)  # type: ignore[union-attr]

                    def _ok(msg) -> None:
                        out["res"] = Protobuf.extract(msg)
                        ev.set()

                    def _err(err) -> None:
                        out["err"] = str(err)
                        ev.set()

                    d.addCallback(_ok).addErrback(_err)

                reactor.callFromThread(_send_chunk)
                done_ev.wait(timeout=15.0)
                if "res" in holder:
                    res_obj = holder["res"]
                    digits = self._symbol_digits.get(sym, 2)
                    for tb in getattr(res_obj, "trendbar", []):
                        low_raw = int(getattr(tb, "low", 0))
                        ts_min = int(getattr(tb, "utcTimestampInMinutes", 0))
                        if low_raw <= 0 or ts_min <= 0:
                            continue
                        lo = low_raw / 100000.0
                        all_rows.append({
                            "time_unix": ts_min * 60,
                            "open": round(lo + int(getattr(tb, "deltaOpen", 0)) / 100000.0, digits),
                            "high": round(lo + int(getattr(tb, "deltaHigh", 0)) / 100000.0, digits),
                            "low": round(lo, digits),
                            "close": round(lo + int(getattr(tb, "deltaClose", 0)) / 100000.0, digits),
                            "tick_volume": float(getattr(tb, "volume", 0) or 0.0),
                            "spread": float(self._live_spreads.get(sym, 0.0)),
                        })
                cur_from = cur_to + 60_000

            if all_rows:
                df_m1 = normalize_m1_df(pd.DataFrame(all_rows))
                save_m1_cache(sym, df_m1, max_days=max(days + 2, 32))
                results[sym] = {"synced": True, "bars": int(len(df_m1))}
            else:
                results[sym] = {"synced": False, "bars": 0, "reason": "Trendbar donmedi"}

        return {"ok": True, "source": "ctrader", "symbols": results}


CTRADER_FEED = CTraderFeedManager()


def ctrader_status() -> Tuple[bool, str]:
    return CTRADER_FEED.status()
