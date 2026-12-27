# Tarih / Saat: 2026-12-17 23:02 (+03:00)
"""
Isolated Paper Trading Broker (live_paper & replay_paper) backed by SQLite (journal.db).
- STRICTLY VIRTUAL SIMULATION: zero live cTrader/MT5 order execution.
- Enforces SL-before-TP when both levels are touched on the same bar.
- Supports automatic risk-based lot calculation, ECN ($7/lot) & Futures ($1.50/lot) costs,
  1-click move_be / lock_15r / close_half / close_all / cancel, and optional auto-management.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

from config import DB_PATH
from models import PaperAccountState, PaperOrderCreate, PaperOrderOut

_PAPER_LOCK = threading.Lock()

COMMISSION_PER_LOT = {
    "ecn": 7.00,
    "futures": 1.50,
}

USD_PER_UNIT_MAP = {
    "XAUUSD": 100.0,
    "USTEC": 1.0,
}


def _usd_per_unit(symbol: str) -> float:
    return USD_PER_UNIT_MAP.get(symbol.upper(), 100.0 if symbol.upper().startswith("XAU") else 1.0)


def _norm_account(account: str) -> str:
    return "replay" if (account or "live").lower().strip() in ("replay", "replay_paper", "csv") else "live"


def _connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_paper_db(db_path: Path = DB_PATH) -> None:
    with _PAPER_LOCK:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_accounts (
                    account_name TEXT PRIMARY KEY,
                    initial_balance REAL NOT NULL DEFAULT 10000.0,
                    balance REAL NOT NULL DEFAULT 10000.0,
                    peak_balance REAL NOT NULL DEFAULT 10000.0,
                    cost_profile TEXT NOT NULL DEFAULT 'ecn',
                    auto_manage INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_name TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    tf TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    direction INTEGER NOT NULL,
                    order_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    lots REAL NOT NULL,
                    remaining_lots REAL NOT NULL,
                    risk_pct REAL NOT NULL,
                    req_entry REAL NOT NULL,
                    fill_price REAL,
                    sl REAL NOT NULL,
                    init_sl REAL NOT NULL,
                    tp1 REAL,
                    tp2 REAL,
                    be_done INTEGER NOT NULL DEFAULT 0,
                    locked_15r INTEGER NOT NULL DEFAULT 0,
                    half_closed INTEGER NOT NULL DEFAULT 0,
                    cost_profile TEXT NOT NULL DEFAULT 'ecn',
                    commission_usd REAL NOT NULL DEFAULT 0.0,
                    realized_pnl_usd REAL NOT NULL DEFAULT 0.0,
                    realized_r REAL NOT NULL DEFAULT 0.0,
                    created_ts INTEGER NOT NULL,
                    filled_ts INTEGER,
                    closed_ts INTEGER,
                    last_eval_ts INTEGER NOT NULL DEFAULT 0,
                    close_reason TEXT NOT NULL DEFAULT '',
                    signal_uid TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_acc_st ON paper_orders(account_name, status)")
            now_s = int(time.time())
            for acc in ("live", "replay"):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO paper_accounts (account_name, initial_balance, balance, peak_balance, cost_profile, auto_manage, updated_at)
                    VALUES (?, 10000.0, 10000.0, 10000.0, 'ecn', 0, ?)
                    """,
                    (acc, now_s),
                )
            conn.commit()
        finally:
            conn.close()


def compute_lots(symbol: str, balance: float, risk_pct: float, entry_price: float, sl_price: float) -> Tuple[float, float]:
    usd_unit = _usd_per_unit(symbol)
    stop_dist = max(abs(entry_price - sl_price), 1e-6)
    risk_usd = max(1.0, float(balance)) * (max(0.05, float(risk_pct)) / 100.0)
    lots = round(max(0.01, risk_usd / (stop_dist * usd_unit)), 2)
    return lots, risk_usd


def _row_to_out(row: sqlite3.Row, live_price: Optional[float] = None) -> PaperOrderOut:
    status = str(row["status"])
    sym = str(row["symbol"])
    direction = int(row["direction"])
    rem_lots = float(row["remaining_lots"])
    fill_px = float(row["fill_price"]) if row["fill_price"] is not None else None
    init_sl = float(row["init_sl"])
    init_dist = max(abs((fill_px if fill_px is not None else float(row["req_entry"])) - init_sl), 1e-6)

    flt_usd = 0.0
    flt_r = 0.0
    if status == "OPEN" and fill_px is not None and live_price is not None and live_price > 0:
        flt_usd = direction * (float(live_price) - fill_px) * rem_lots * _usd_per_unit(sym)
        flt_r = direction * (float(live_price) - fill_px) / init_dist

    c_ts = int(row["created_ts"])
    return PaperOrderOut(
        id=int(row["id"]),
        account_name=str(row["account_name"]),
        symbol=sym,
        tf=str(row["tf"]),
        tier=str(row["tier"]),
        direction=direction,
        order_type=str(row["order_type"]),
        status=status,
        lots=float(row["lots"]),
        remaining_lots=rem_lots,
        risk_pct=float(row["risk_pct"]),
        req_entry=round(float(row["req_entry"]), 2),
        fill_price=round(fill_px, 2) if fill_px is not None else None,
        sl=round(float(row["sl"]), 2),
        init_sl=round(init_sl, 2),
        tp1=round(float(row["tp1"]), 2) if row["tp1"] is not None else None,
        tp2=round(float(row["tp2"]), 2) if row["tp2"] is not None else None,
        be_done=bool(row["be_done"]),
        locked_15r=bool(row["locked_15r"]),
        half_closed=bool(row["half_closed"]),
        cost_profile=str(row["cost_profile"]),
        commission_usd=round(float(row["commission_usd"]), 2),
        realized_pnl_usd=round(float(row["realized_pnl_usd"]), 2),
        realized_r=round(float(row["realized_r"]), 2),
        floating_pnl_usd=round(flt_usd, 2),
        floating_r=round(flt_r, 2),
        created_ts=c_ts,
        created_iso=datetime.fromtimestamp(c_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        filled_ts=int(row["filled_ts"]) if row["filled_ts"] is not None else None,
        closed_ts=int(row["closed_ts"]) if row["closed_ts"] is not None else None,
        close_reason=str(row["close_reason"] or ""),
        signal_uid=str(row["signal_uid"] or ""),
        notes=str(row["notes"] or ""),
    )


def reset_account(
    account: str,
    balance: float = 10000.0,
    cost_profile: Optional[str] = None,
    auto_manage: Optional[bool] = None,
    db_path: Path = DB_PATH,
) -> PaperAccountState:
    init_paper_db(db_path)
    acc = _norm_account(account)
    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT * FROM paper_accounts WHERE account_name = ?", (acc,)).fetchone()
            cp = (cost_profile or (row["cost_profile"] if row else "ecn")).lower()
            if cp not in COMMISSION_PER_LOT:
                cp = "ecn"
            am = int(auto_manage) if auto_manage is not None else (int(row["auto_manage"]) if row else 0)
            now_s = int(time.time())
            conn.execute(
                """
                UPDATE paper_accounts
                SET initial_balance = ?, balance = ?, peak_balance = ?, cost_profile = ?, auto_manage = ?, updated_at = ?
                WHERE account_name = ?
                """,
                (float(balance), float(balance), float(balance), cp, am, now_s, acc),
            )
            # Clear orders only when initial reset is explicitly requested via balance reset
            conn.execute("DELETE FROM paper_orders WHERE account_name = ?", (acc,))
            conn.commit()
        finally:
            conn.close()
    return get_paper_state(acc, db_path=db_path)


def update_account_settings(
    account: str,
    cost_profile: Optional[str] = None,
    auto_manage: Optional[bool] = None,
    db_path: Path = DB_PATH,
) -> PaperAccountState:
    init_paper_db(db_path)
    acc = _norm_account(account)
    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT * FROM paper_accounts WHERE account_name = ?", (acc,)).fetchone()
            cp = (cost_profile or row["cost_profile"]).lower()
            if cp not in COMMISSION_PER_LOT:
                cp = "ecn"
            am = int(auto_manage) if auto_manage is not None else int(row["auto_manage"])
            conn.execute(
                "UPDATE paper_accounts SET cost_profile = ?, auto_manage = ?, updated_at = ? WHERE account_name = ?",
                (cp, am, int(time.time()), acc),
            )
            conn.commit()
        finally:
            conn.close()
    return get_paper_state(acc, db_path=db_path)


def place_order(
    req: PaperOrderCreate,
    current_price: float,
    current_ts: int,
    spread_px: float = 0.0,
    db_path: Path = DB_PATH,
) -> PaperOrderOut:
    init_paper_db(db_path)
    acc = _norm_account(req.account)
    sym = req.symbol.upper()
    direction = 1 if req.direction >= 0 else -1
    otype = "limit" if (req.order_type or "market").lower().strip() == "limit" else "market"

    if abs(current_price) <= 0:
        raise ValueError("Gecerli piyasa fiyati alinamadi.")

    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            acc_row = conn.execute("SELECT * FROM paper_accounts WHERE account_name = ?", (acc,)).fetchone()
            bal = float(acc_row["balance"])
            cp = (req.cost_profile or str(acc_row["cost_profile"])).lower()
            if cp not in COMMISSION_PER_LOT:
                cp = "ecn"

            eff_ts = int(req.current_ts or current_ts)
            if otype == "market":
                # Spread execution friction: BUY fills at +spread/2, SELL fills at -spread/2
                fill_px = float(current_price) + (direction * float(spread_px) * 0.5)
                req_entry = fill_px
                status = "OPEN"
                filled_ts = eff_ts
            else:
                if req.entry is None:
                    raise ValueError("Limit emir icin giris fiyati (entry) gereklidir.")
                req_entry = float(req.entry)
                fill_px = None
                status = "PENDING"
                filled_ts = None

            # Validate SL orientation cleanly
            if direction == 1 and req.sl >= req_entry:
                raise ValueError("LONG emirde SL girisin altinda olmalidir.")
            if direction == -1 and req.sl <= req_entry:
                raise ValueError("SHORT emirde SL girisin ustunde olmalidir.")

            lots, _ = compute_lots(sym, bal, req.risk_pct, req_entry, float(req.sl))

            cur = conn.execute(
                """
                INSERT INTO paper_orders (
                    account_name, symbol, tf, tier, direction, order_type, status,
                    lots, remaining_lots, risk_pct, req_entry, fill_price, sl, init_sl,
                    tp1, tp2, cost_profile, created_ts, filled_ts, last_eval_ts,
                    signal_uid, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    acc, sym, req.tf.upper(), req.tier, direction, otype, status,
                    lots, lots, float(req.risk_pct), round(req_entry, 4),
                    round(fill_px, 4) if fill_px is not None else None,
                    round(float(req.sl), 4), round(float(req.sl), 4),
                    round(float(req.tp1), 4) if req.tp1 is not None else None,
                    round(float(req.tp2), 4) if req.tp2 is not None else None,
                    cp, eff_ts, filled_ts, eff_ts, req.signal_uid, req.notes,
                ),
            )
            order_id = int(cur.lastrowid)
            conn.commit()
            row = conn.execute("SELECT * FROM paper_orders WHERE id = ?", (order_id,)).fetchone()
            return _row_to_out(row, current_price)
        finally:
            conn.close()


def _close_portion(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    close_lots: float,
    exit_price: float,
    close_ts: int,
    reason: str,
    full_close: bool,
) -> float:
    sym = str(row["symbol"])
    direction = int(row["direction"])
    fill_px = float(row["fill_price"] if row["fill_price"] is not None else row["req_entry"])
    init_sl = float(row["init_sl"])
    init_dist = max(abs(fill_px - init_sl), 1e-6)
    cp = str(row["cost_profile"])
    comm_rate = COMMISSION_PER_LOT.get(cp, 7.0)
    comm = round(close_lots * comm_rate, 2)
    gross_usd = direction * (exit_price - fill_px) * close_lots * _usd_per_unit(sym)
    net_usd = gross_usd - comm

    tot_lots = max(float(row["lots"]), 0.01)
    r_contrib = (direction * (exit_price - fill_px) / init_dist) * (close_lots / tot_lots)

    new_realized_usd = float(row["realized_pnl_usd"]) + net_usd
    new_realized_r = float(row["realized_r"]) + r_contrib
    new_comm = float(row["commission_usd"]) + comm
    new_rem = 0.0 if full_close else max(0.01, round(float(row["remaining_lots"]) - close_lots, 2))
    new_status = "CLOSED" if full_close else "OPEN"

    conn.execute(
        """
        UPDATE paper_orders
        SET status = ?, remaining_lots = ?, commission_usd = ?, realized_pnl_usd = ?,
            realized_r = ?, closed_ts = ?, close_reason = ?,
            half_closed = CASE WHEN ? THEN half_closed ELSE 1 END
        WHERE id = ?
        """,
        (
            new_status, new_rem, round(new_comm, 2), round(new_realized_usd, 2),
            round(new_realized_r, 3), int(close_ts) if full_close else row["closed_ts"],
            reason if full_close else str(row["close_reason"] or ""),
            1 if full_close else 0,
            int(row["id"]),
        ),
    )

    acc_name = str(row["account_name"])
    acc_row = conn.execute("SELECT balance, peak_balance FROM paper_accounts WHERE account_name = ?", (acc_name,)).fetchone()
    new_bal = float(acc_row["balance"]) + net_usd
    new_peak = max(float(acc_row["peak_balance"]), new_bal)
    conn.execute(
        "UPDATE paper_accounts SET balance = ?, peak_balance = ?, updated_at = ? WHERE account_name = ?",
        (round(new_bal, 2), round(new_peak, 2), int(time.time()), acc_name),
    )
    return net_usd


def evaluate_account_on_bars(
    account: str,
    symbol: str,
    bars_df: pd.DataFrame,
    current_spread_px: float = 0.0,
    db_path: Path = DB_PATH,
) -> None:
    """
    Chronologically evaluates PENDING limit fills & OPEN positions across incoming bars.
    CRITICAL PARITY RULE: On every bar, SL is ALWAYS checked BEFORE TP.
    """
    if bars_df is None or len(bars_df) == 0:
        return
    init_paper_db(db_path)
    acc = _norm_account(account)
    sym = symbol.upper()

    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            acc_row = conn.execute("SELECT auto_manage FROM paper_accounts WHERE account_name = ?", (acc,)).fetchone()
            auto_mgr = bool(acc_row["auto_manage"]) if acc_row else False

            orders = conn.execute(
                """
                SELECT * FROM paper_orders
                WHERE account_name = ? AND symbol = ? AND status IN ('PENDING', 'OPEN')
                ORDER BY id ASC
                """,
                (acc, sym),
            ).fetchall()
            if not orders:
                return

            ts_arr = bars_df["time_unix"].values
            hi_arr = bars_df["high"].values
            lo_arr = bars_df["low"].values

            for ord_row in orders:
                row = ord_row
                oid = int(row["id"])
                last_eval = int(row["last_eval_ts"])
                direction = int(row["direction"])

                for k in range(len(ts_arr)):
                    bar_ts = int(ts_arr[k])
                    if bar_ts <= last_eval:
                        continue
                    bh = float(hi_arr[k])
                    bl = float(lo_arr[k])

                    # Re-read mutable state for this order
                    row = conn.execute("SELECT * FROM paper_orders WHERE id = ?", (oid,)).fetchone()
                    if row is None or row["status"] in ("CLOSED", "CANCELLED"):
                        break

                    if row["status"] == "PENDING":
                        req_ent = float(row["req_entry"])
                        hit_lim = (bl <= req_ent <= bh) or (direction == 1 and bl <= req_ent) or (direction == -1 and bh >= req_ent)
                        if hit_lim:
                            fill_px = req_ent
                            conn.execute(
                                "UPDATE paper_orders SET status = 'OPEN', fill_price = ?, filled_ts = ? WHERE id = ?",
                                (round(fill_px, 4), bar_ts, oid),
                            )
                            row = conn.execute("SELECT * FROM paper_orders WHERE id = ?", (oid,)).fetchone()
                        else:
                            conn.execute("UPDATE paper_orders SET last_eval_ts = ? WHERE id = ?", (bar_ts, oid))
                            continue

                    if row["status"] == "OPEN":
                        fill_px = float(row["fill_price"])
                        cur_sl = float(row["sl"])
                        init_sl = float(row["init_sl"])
                        init_d = max(abs(fill_px - init_sl), 1e-6)
                        tp_target = float(row["tp2"]) if row["tp2"] is not None else (float(row["tp1"]) if row["tp1"] is not None else None)
                        rem_lots = float(row["remaining_lots"])

                        # 1. STRICT SL FIRST!
                        sl_hit = (direction == 1 and bl <= cur_sl) or (direction == -1 and bh >= cur_sl)
                        if sl_hit:
                            reason = "LOCK +1.5R" if row["locked_15r"] else ("BE HIT" if row["be_done"] else "SL HIT")
                            _close_portion(conn, row, rem_lots, cur_sl, bar_ts, reason, full_close=True)
                            conn.execute("UPDATE paper_orders SET last_eval_ts = ? WHERE id = ?", (bar_ts, oid))
                            break

                        # 2. TP HIT (tp2 or tp1)
                        if tp_target is not None:
                            tp_hit = (direction == 1 and bh >= tp_target) or (direction == -1 and bl <= tp_target)
                            if tp_hit:
                                _close_portion(conn, row, rem_lots, tp_target, bar_ts, "TP HIT", full_close=True)
                                conn.execute("UPDATE paper_orders SET last_eval_ts = ? WHERE id = ?", (bar_ts, oid))
                                break

                        # 3. Optional Auto-Management (+1.5R BE / +2R Lock +1.5R)
                        if auto_mgr:
                            r_reach_20 = (direction == 1 and bh >= fill_px + 2.0 * init_d) or (direction == -1 and bl <= fill_px - 2.0 * init_d)
                            r_reach_15 = (direction == 1 and bh >= fill_px + 1.5 * init_d) or (direction == -1 and bl <= fill_px - 1.5 * init_d)
                            if r_reach_20 and not row["locked_15r"]:
                                new_sl = fill_px + direction * 1.5 * init_d
                                conn.execute("UPDATE paper_orders SET sl = ?, be_done = 1, locked_15r = 1 WHERE id = ?", (round(new_sl, 4), oid))
                            elif r_reach_15 and not row["be_done"]:
                                conn.execute("UPDATE paper_orders SET sl = ?, be_done = 1 WHERE id = ?", (round(fill_px, 4), oid))

                        conn.execute("UPDATE paper_orders SET last_eval_ts = ? WHERE id = ?", (bar_ts, oid))

            conn.commit()
        finally:
            conn.close()


def manage_order(
    order_id: int,
    action: str,
    current_price: Optional[float] = None,
    current_ts: Optional[int] = None,
    spread_px: float = 0.0,
    db_path: Path = DB_PATH,
) -> PaperOrderOut:
    init_paper_db(db_path)
    act = (action or "").lower().strip()
    eff_ts = int(current_ts or time.time())

    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            row = conn.execute("SELECT * FROM paper_orders WHERE id = ?", (int(order_id),)).fetchone()
            if row is None:
                raise ValueError(f"Paper emir bulunamadi: {order_id}")

            status = str(row["status"])
            direction = int(row["direction"])
            fill_px = float(row["fill_price"] if row["fill_price"] is not None else row["req_entry"])
            init_sl = float(row["init_sl"])
            init_d = max(abs(fill_px - init_sl), 1e-6)
            rem_lots = float(row["remaining_lots"])

            if act == "cancel":
                if status != "PENDING":
                    raise ValueError("Yalnizca bekleyen (PENDING) emirler iptal edilebilir.")
                conn.execute(
                    "UPDATE paper_orders SET status = 'CANCELLED', closed_ts = ?, close_reason = 'IPTAL' WHERE id = ?",
                    (eff_ts, int(order_id)),
                )
            elif act == "move_be":
                if status != "OPEN":
                    raise ValueError("BE yalnizca acik (OPEN) pozisyona uygulanir.")
                conn.execute(
                    "UPDATE paper_orders SET sl = ?, be_done = 1 WHERE id = ?",
                    (round(fill_px, 4), int(order_id)),
                )
            elif act == "lock_15r":
                if status != "OPEN":
                    raise ValueError("+1.5R Kilit yalnizca acik pozisyona uygulanir.")
                new_sl = fill_px + direction * 1.5 * init_d
                conn.execute(
                    "UPDATE paper_orders SET sl = ?, be_done = 1, locked_15r = 1 WHERE id = ?",
                    (round(new_sl, 4), int(order_id)),
                )
            elif act in ("close_half", "close_all"):
                if status != "OPEN":
                    raise ValueError("Kapatma yalnizca acik (OPEN) pozisyona uygulanir.")
                px = float(current_price) if (current_price is not None and current_price > 0) else fill_px
                exit_px = px - (direction * float(spread_px) * 0.5)
                if act == "close_half" and rem_lots >= 0.02:
                    close_l = round(rem_lots * 0.5, 2)
                    _close_portion(conn, row, close_l, exit_px, eff_ts, "KISMI %50", full_close=False)
                else:
                    _close_portion(conn, row, rem_lots, exit_px, eff_ts, "MANUEL KAPAT", full_close=True)
            else:
                raise ValueError(f"Gecersiz yonetim aksiyonu: {action}")

            conn.commit()
            updated = conn.execute("SELECT * FROM paper_orders WHERE id = ?", (int(order_id),)).fetchone()
            return _row_to_out(updated, current_price)
        finally:
            conn.close()


def get_paper_state(
    account: str,
    live_prices: Optional[Dict[str, float]] = None,
    db_path: Path = DB_PATH,
) -> PaperAccountState:
    init_paper_db(db_path)
    acc = _norm_account(account)
    prices = {k.upper(): float(v) for k, v in (live_prices or {}).items()}

    with _PAPER_LOCK:
        conn = _connect(db_path)
        try:
            acc_row = conn.execute("SELECT * FROM paper_accounts WHERE account_name = ?", (acc,)).fetchone()
            init_bal = float(acc_row["initial_balance"])
            bal = float(acc_row["balance"])
            peak_bal = max(float(acc_row["peak_balance"]), bal, init_bal)
            cp = str(acc_row["cost_profile"])
            auto_mgr = bool(acc_row["auto_manage"])

            all_rows = conn.execute(
                "SELECT * FROM paper_orders WHERE account_name = ? ORDER BY id DESC LIMIT 200",
                (acc,),
            ).fetchall()

            open_orders: List[PaperOrderOut] = []
            pending_orders: List[PaperOrderOut] = []
            closed_orders: List[PaperOrderOut] = []
            flt_usd = 0.0
            flt_r = 0.0

            today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            daily_pnl = 0.0

            for r in all_rows:
                sym = str(r["symbol"]).upper()
                out = _row_to_out(r, prices.get(sym))
                if out.status == "OPEN":
                    open_orders.append(out)
                    flt_usd += out.floating_pnl_usd
                    flt_r += out.floating_r
                elif out.status == "PENDING":
                    pending_orders.append(out)
                else:
                    closed_orders.append(out)
                    if out.closed_ts:
                        c_day = datetime.fromtimestamp(out.closed_ts, tz=timezone.utc).strftime("%Y-%m-%d")
                        if c_day == today_utc:
                            daily_pnl += out.realized_pnl_usd

            equity = bal + flt_usd
            total_dd = max(0.0, (peak_bal - equity) / peak_bal * 100.0) if peak_bal > 0 else 0.0
            daily_dd = max(0.0, -(daily_pnl + min(0.0, flt_usd)) / bal * 100.0) if bal > 0 else 0.0

            return PaperAccountState(
                account=acc,
                initial_balance=round(init_bal, 2),
                balance=round(bal, 2),
                equity=round(equity, 2),
                floating_pnl_usd=round(flt_usd, 2),
                floating_r=round(flt_r, 2),
                daily_pnl_usd=round(daily_pnl, 2),
                daily_dd_pct=round(daily_dd, 2),
                total_dd_pct=round(total_dd, 2),
                cost_profile=cp,
                auto_manage=auto_mgr,
                open_orders=open_orders,
                pending_orders=pending_orders,
                closed_orders=closed_orders,
            )
        finally:
            conn.close()
