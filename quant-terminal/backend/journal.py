# Tarih / Saat: 2026-12-17 21:58 (+03:00)
"""
SQLite Trade Signal Journal (journal.db) for Quant & SMC Terminal.
Automatically records idempotent signals by unique UID and queries history.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from config import DB_PATH
from models import JournalEntry, QuantMetrics, TradePlanSummary

_DB_LOCK = threading.Lock()


def _connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with _DB_LOCK:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid TEXT NOT NULL UNIQUE,
                    timestamp INTEGER NOT NULL,
                    time_iso TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    tf TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    entry REAL NOT NULL,
                    sl REAL NOT NULL,
                    be_lock REAL,
                    tp1 REAL,
                    tp2 REAL,
                    sl_pct REAL NOT NULL,
                    vol_ratio REAL NOT NULL DEFAULT 1.0,
                    adr_pct REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    result_r REAL NOT NULL DEFAULT 0.0,
                    notes TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_signals_sym_ts ON signals(symbol, timestamp DESC)")
            conn.commit()
        finally:
            conn.close()


def record_trade_plans(
    plans: List[TradePlanSummary],
    quant: Optional[QuantMetrics] = None,
    db_path: Path = DB_PATH,
) -> List[JournalEntry]:
    """Upserts signal plans into SQLite and returns newly inserted JournalEntry rows."""
    if not plans:
        return []
    init_db(db_path)
    vr = float(quant.vol_ratio) if quant else 1.0
    adrp = float(quant.adr_pct) if quant else 0.0
    newly_inserted: List[JournalEntry] = []

    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            for p in plans:
                dir_str = "LONG" if p.direction == 1 else "SHORT"
                t_iso = datetime.fromtimestamp(int(p.timestamp), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                cur = conn.execute("SELECT id, status, result_r FROM signals WHERE uid = ?", (p.uid,))
                existing = cur.fetchone()
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO signals (
                            uid, timestamp, time_iso, symbol, tf, engine, tier, direction,
                            entry, sl, be_lock, tp1, tp2, sl_pct, vol_ratio, adr_pct, status, result_r, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            p.uid, int(p.timestamp), t_iso, p.symbol, p.tf, p.engine, p.tier, dir_str,
                            float(p.entry), float(p.sl), p.be_lock, p.tp1, p.tp2, float(p.sl_pct),
                            vr, adrp, p.status, float(p.result_r), p.notes,
                        ),
                    )
                    newly_inserted.append(
                        JournalEntry(
                            uid=p.uid,
                            timestamp=int(p.timestamp),
                            time_iso=t_iso,
                            symbol=p.symbol,
                            tf=p.tf,
                            engine=p.engine,
                            tier=p.tier,
                            direction=dir_str,
                            entry=float(p.entry),
                            sl=float(p.sl),
                            be_lock=p.be_lock,
                            tp1=p.tp1,
                            tp2=p.tp2,
                            sl_pct=float(p.sl_pct),
                            vol_ratio=vr,
                            adr_pct=adrp,
                            status=p.status,
                            result_r=float(p.result_r),
                            notes=p.notes,
                        )
                    )
                else:
                    if existing["status"] != p.status or abs(float(existing["result_r"]) - float(p.result_r)) > 1e-6:
                        conn.execute(
                            "UPDATE signals SET status = ?, result_r = ?, sl = ?, be_lock = ?, notes = ? WHERE uid = ?",
                            (p.status, float(p.result_r), float(p.sl), p.be_lock, p.notes, p.uid),
                        )
            conn.commit()
        finally:
            conn.close()
    return newly_inserted


def list_signals(symbol: Optional[str] = None, limit: int = 200, db_path: Path = DB_PATH) -> List[JournalEntry]:
    init_db(db_path)
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            if symbol and symbol.upper() != "ALL":
                rows = conn.execute(
                    "SELECT * FROM signals WHERE symbol = ? ORDER BY timestamp DESC LIMIT ?",
                    (symbol.upper(), int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signals ORDER BY timestamp DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [
                JournalEntry(
                    id=int(r["id"]),
                    uid=str(r["uid"]),
                    timestamp=int(r["timestamp"]),
                    time_iso=str(r["time_iso"]),
                    symbol=str(r["symbol"]),
                    tf=str(r["tf"]),
                    engine=str(r["engine"]),
                    tier=str(r["tier"]),
                    direction=str(r["direction"]),
                    entry=float(r["entry"]),
                    sl=float(r["sl"]),
                    be_lock=r["be_lock"],
                    tp1=r["tp1"],
                    tp2=r["tp2"],
                    sl_pct=float(r["sl_pct"]),
                    vol_ratio=float(r["vol_ratio"]),
                    adr_pct=float(r["adr_pct"]),
                    status=str(r["status"]),
                    result_r=float(r["result_r"]),
                    notes=str(r["notes"]),
                )
                for r in rows
            ]
        finally:
            conn.close()
