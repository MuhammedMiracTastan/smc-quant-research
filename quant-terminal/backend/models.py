# Tarih / Saat: 2026-12-17 21:58 (+03:00)
"""
Pydantic response schemas & NaN/Inf-safe helpers for Quant & SMC Terminal.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


def safe_float(val: object, default: float = 0.0) -> float:
    try:
        f = float(val)  # type: ignore[arg-type]
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except Exception:
        return default


def safe_opt_float(val: object) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)  # type: ignore[arg-type]
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except Exception:
        return None


class Candle(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    spread: float = 0.0


class BoxOverlay(BaseModel):
    id: str
    kind: str  # plan_risk | plan_reward | plan_swing | kz | orb | fvg | ob
    time1: int
    time2: int
    price1: float
    price2: float
    fill: str
    border: str
    label: str = ""
    text_color: str = "#d1d4dc"
    extend_right_bars: int = 0


class LineOverlay(BaseModel):
    id: str
    kind: str  # entry | sl | be_lock | tp1 | tp2 | p50_sl | p50_tp1 | p50_tp2 | pdh | pdl | pd_mid | h1_hi | h1_lo
    time1: int
    time2: int
    price: float
    color: str
    width: int = 1
    style: str = "solid"  # solid | dashed | dotted
    label: str = ""
    label_side: str = "right"  # right | left
    text_color: str = "#ffffff"
    extend_right_bars: int = 0


class MarkerOverlay(BaseModel):
    time: int
    position: str  # aboveBar | belowBar
    shape: str     # arrowUp | arrowDown | circle | square
    color: str
    text: str


class TradePlanSummary(BaseModel):
    uid: str
    timestamp: int
    symbol: str
    tf: str
    engine: str
    tier: str
    direction: int
    entry: float
    sl: float
    be_lock: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    sl_pct: float
    rr_tp1: Optional[float] = None
    rr_tp2: Optional[float] = None
    risk_pct: float = 1.0
    status: str
    result_r: float = 0.0
    session_tag: str = ""
    entry_kind: str = ""
    notes: str = ""


class HudRow(BaseModel):
    key: str
    value: str
    tone: str = "muted"  # bull | bear | warn | info | accent | muted


class QuantMetrics(BaseModel):
    atr14: float = 0.0
    vol_ratio: float = 1.0
    vol_regime: str = "Normal"
    ker10: float = 0.0
    rvol20: float = 1.0
    adr14: float = 0.0
    adr_pct: float = 0.0
    spread_price: float = 0.0
    spread_to_sl_pct: float = 0.0
    hold_hours: float = 0.0
    stale_3h_warning: bool = False
    active_bias: str = "FLAT"
    session_name: str = "OFF"
    pdhl_orderflow: str = "NÖTR"


class RiskConfigUpdate(BaseModel):
    balance: Optional[float] = Field(default=None, gt=100.0)
    xau_risk_pct: Optional[float] = Field(default=None, gt=0.05, le=5.0)
    nq_risk_pct: Optional[float] = Field(default=None, gt=0.05, le=5.0)
    daily_dd_limit_pct: Optional[float] = Field(default=None, gt=0.5, le=20.0)
    max_dd_limit_pct: Optional[float] = Field(default=None, gt=1.0, le=50.0)
    concurrent_ny_risk_cap_pct: Optional[float] = Field(default=None, gt=0.1, le=10.0)


class RiskState(BaseModel):
    balance: float
    equity: float
    xau_risk_pct: float
    nq_risk_pct: float
    daily_dd_pct: float
    daily_dd_limit_pct: float
    total_dd_pct: float
    max_dd_limit_pct: float
    concurrent_ny_risk_cap_pct: float
    concurrent_ny_warning: bool
    concurrent_ny_detail: str = ""
    active_engines: Dict[str, str] = Field(default_factory=dict)


class SnapshotResponse(BaseModel):
    symbol: str
    tf: str
    engine: str
    mode: str
    mt5_available: bool
    mt5_note: str = ""
    cursor: int
    total_bars: int
    bar_seconds: int
    last_price: float
    last_spread: float
    last_time: int
    last_time_ny: str
    candles: List[Candle]
    boxes: List[BoxOverlay]
    lines: List[LineOverlay]
    markers: List[MarkerOverlay]
    trade_plans: List[TradePlanSummary]
    active_plan: Optional[TradePlanSummary] = None
    hud_title: str
    hud_header_right: str
    hud_rows: List[HudRow]
    quant: QuantMetrics
    risk_state: Optional[RiskState] = None
    # V2 Replay / cTrader / Multi-TF fields
    ctrader_available: bool = False
    ctrader_note: str = ""
    m1_cache_available: bool = False
    cursor_ts: int = 0
    replay_min_ts: int = 0
    replay_max_ts: int = 0
    is_partial_bar: bool = False
    last_time_tr: str = ""


class JournalEntry(BaseModel):
    id: Optional[int] = None
    uid: str
    timestamp: int
    time_iso: str
    symbol: str
    tf: str
    engine: str
    tier: str
    direction: str
    entry: float
    sl: float
    be_lock: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    sl_pct: float
    vol_ratio: float
    adr_pct: float
    status: str
    result_r: float
    notes: str = ""


class PaperOrderCreate(BaseModel):
    account: str = "live"  # live | replay
    symbol: str
    tf: str = "M15"
    tier: str = "MANUEL"
    direction: int         # 1 (LONG) | -1 (SHORT)
    order_type: str = "market"  # market | limit
    risk_pct: float = Field(default=0.5, gt=0.05, le=5.0)
    entry: Optional[float] = None
    sl: float
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    cost_profile: Optional[str] = None  # ecn | futures
    signal_uid: str = ""
    notes: str = ""
    current_ts: Optional[int] = None


class PaperManageRequest(BaseModel):
    action: str  # move_be | lock_15r | close_half | close_all | cancel
    current_price: Optional[float] = None
    current_ts: Optional[int] = None


class PaperResetRequest(BaseModel):
    account: str = "live"
    balance: float = Field(default=10000.0, gt=100.0)
    cost_profile: Optional[str] = None
    auto_manage: Optional[bool] = None


class PaperOrderOut(BaseModel):
    id: int
    account_name: str
    symbol: str
    tf: str
    tier: str
    direction: int
    order_type: str
    status: str
    lots: float
    remaining_lots: float
    risk_pct: float
    req_entry: float
    fill_price: Optional[float] = None
    sl: float
    init_sl: float
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    be_done: bool = False
    locked_15r: bool = False
    half_closed: bool = False
    cost_profile: str
    commission_usd: float
    realized_pnl_usd: float
    realized_r: float
    floating_pnl_usd: float = 0.0
    floating_r: float = 0.0
    created_ts: int
    created_iso: str
    filled_ts: Optional[int] = None
    closed_ts: Optional[int] = None
    close_reason: str = ""
    signal_uid: str = ""
    notes: str = ""


class PaperAccountState(BaseModel):
    account: str
    initial_balance: float
    balance: float
    equity: float
    floating_pnl_usd: float
    floating_r: float
    daily_pnl_usd: float
    daily_dd_pct: float
    total_dd_pct: float
    cost_profile: str
    auto_manage: bool
    open_orders: List[PaperOrderOut] = Field(default_factory=list)
    pending_orders: List[PaperOrderOut] = Field(default_factory=list)
    closed_orders: List[PaperOrderOut] = Field(default_factory=list)
