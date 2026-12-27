# Tarih / Saat: 2026-12-17 22:00 (+03:00)
"""
Shared Quantitative Indicators & Prop Risk Pool Manager.
Computes causal ATR14, vol_ratio (ATR14/SMA100), KER(10), RVOL(20), ADR(14) consumption,
spread-to-SL friction, 3h+ stale duration warnings, and concurrent XAU+NQ NY risk cap checks.
"""

from __future__ import annotations

import math
import threading
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from config import load_config
from models import QuantMetrics, RiskState, TradePlanSummary, safe_float


def compute_wilder_atr_np(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    prev_c = np.empty(n, dtype=np.float64)
    prev_c[0] = c[0]
    prev_c[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    out = np.zeros(n, dtype=np.float64)
    out[0] = tr[0]
    alpha = 1.0 / period
    for i in range(1, n):
        out[i] = alpha * tr[i] + (1.0 - alpha) * out[i - 1]
    return out


def compute_ker_np(c: np.ndarray, period: int = 10) -> np.ndarray:
    n = len(c)
    out = np.ones(n, dtype=np.float64)
    if n <= period:
        return out
    diffs = np.abs(np.diff(c, prepend=c[0]))
    csum = np.cumsum(diffs)
    for i in range(period, n):
        net = abs(c[i] - c[i - period])
        den = csum[i] - csum[i - period]
        out[i] = (net / den) if den > 1e-12 else 0.0
    return out


def compute_series_pack(df: pd.DataFrame) -> dict:
    o = df["open"].values.astype(np.float64)
    h = df["high"].values.astype(np.float64)
    l = df["low"].values.astype(np.float64)
    c = df["close"].values.astype(np.float64)
    v = df["tick_volume"].values.astype(np.float64)
    atr14 = np.maximum(compute_wilder_atr_np(h, l, c, 14), 1e-6)
    atr_sma100 = pd.Series(atr14).rolling(100, min_periods=20).mean().values
    vol_ratio = np.where((~np.isnan(atr_sma100)) & (atr_sma100 > 1e-12), atr14 / atr_sma100, 1.0)
    vol_sma20 = pd.Series(v).rolling(20, min_periods=5).mean().values
    rvol20 = np.where((~np.isnan(vol_sma20)) & (vol_sma20 > 1e-12), v / vol_sma20, 1.0)
    ker10 = compute_ker_np(c, 10)
    ema20 = pd.Series(c).ewm(span=20, adjust=False).mean().values.astype(np.float64)
    ema50 = pd.Series(c).ewm(span=50, adjust=False).mean().values.astype(np.float64)
    return {
        "o": o,
        "h": h,
        "l": l,
        "c": c,
        "v": v,
        "atr14": atr14,
        "vol_ratio": vol_ratio,
        "rvol20": rvol20,
        "ker10": ker10,
        "ema20": ema20,
        "ema50": ema50,
    }


def build_quant_metrics(
    atr_val: float,
    vol_ratio_val: float,
    ker10_val: float,
    rvol20_val: float,
    adr14_val: float,
    day_hi: float,
    day_lo: float,
    spread_px: float,
    active_plan: Optional[TradePlanSummary],
    last_time_unix: int,
    active_bias: str,
    session_name: str,
    pdhl_orderflow: str = "NÖTR",
) -> QuantMetrics:
    vr = safe_float(vol_ratio_val, 1.0)
    if vr < 0.80:
        v_reg = "Ölü Vol (<0.8x)"
    elif vr > 1.60:
        v_reg = "Panik Vol (>1.6x)"
    elif vr > 1.30:
        v_reg = "Yüksek Vol (>1.3x)"
    else:
        v_reg = "Normal"

    adr14_f = safe_float(adr14_val, 0.0)
    day_rng = max(0.0, safe_float(day_hi) - safe_float(day_lo)) if (not math.isnan(day_hi) and not math.isnan(day_lo)) else 0.0
    adr_pct = (day_rng / adr14_f * 100.0) if adr14_f > 1e-9 else 0.0

    spread_to_sl = 0.0
    hold_hours = 0.0
    stale = False
    if active_plan is not None:
        sl_dist = abs(active_plan.entry - active_plan.sl)
        if sl_dist > 1e-9:
            spread_to_sl = (safe_float(spread_px) / sl_dist) * 100.0
        if active_plan.status in ("IN TRADE", "BE ARMED", "BE EXIT", "TRAIL"):
            hold_hours = max(0.0, (last_time_unix - active_plan.timestamp) / 3600.0)
            stale = hold_hours >= 3.0

    return QuantMetrics(
        atr14=round(safe_float(atr_val), 4),
        vol_ratio=round(vr, 2),
        vol_regime=v_reg,
        ker10=round(safe_float(ker10_val), 2),
        rvol20=round(safe_float(rvol20_val, 1.0), 2),
        adr14=round(adr14_f, 2),
        adr_pct=round(adr_pct, 1),
        spread_price=round(safe_float(spread_px), 4),
        spread_to_sl_pct=round(spread_to_sl, 2),
        hold_hours=round(hold_hours, 2),
        stale_3h_warning=stale,
        active_bias=active_bias,
        session_name=session_name,
        pdhl_orderflow=pdhl_orderflow,
    )


class PropRiskManager:
    """Thread-safe portfolio risk tracker monitoring shared Prop DD and concurrent XAU+NQ NY exposure."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest_plans: Dict[str, Tuple[Optional[TradePlanSummary], int, int]] = {}
        # key -> (active_plan_or_recent_ny_plan, ny_date, ny_hm)

    def update_engine_state(
        self,
        engine_key: str,
        active_plan: Optional[TradePlanSummary],
        ny_date: int,
        ny_hm: int,
    ) -> None:
        with self._lock:
            self._latest_plans[engine_key] = (active_plan, int(ny_date), int(ny_hm))

    def get_risk_state(self, recent_plans_for_dd: Optional[list] = None) -> RiskState:
        cfg = load_config().get("prop_risk", {})
        bal = float(cfg.get("balance", 10000.0))
        xau_r = float(cfg.get("xau_risk_pct", 1.0))
        nq_r = float(cfg.get("nq_risk_pct", 0.5))
        daily_lim = float(cfg.get("daily_dd_limit_pct", 4.0))
        max_lim = float(cfg.get("max_dd_limit_pct", 8.0))
        cap = float(cfg.get("concurrent_ny_risk_cap_pct", 1.5))

        with self._lock:
            xau_info = self._latest_plans.get("XAUUSD_M15") or self._latest_plans.get("XAUUSD_M5")
            nq_info = self._latest_plans.get("USTEC_M15")

            active_engines: Dict[str, str] = {}
            xau_live = False
            nq_live = False
            in_ny_overlap = False

            for k, (pln, ny_d, ny_h) in self._latest_plans.items():
                if pln is not None:
                    active_engines[k] = f"{pln.tier} · {pln.status}"
                    is_live_st = pln.status not in ("EXPIRED", "INVALID", "MISSED", "IDLE")
                    is_recent_closed = abs(ny_d - int(pln.timestamp > 0)) >= 0
                    if is_live_st and pln.status in ("IN TRADE", "WAIT FILL", "WAIT RETEST", "BE ARMED", "SL→+1.5R"):
                        if k.startswith("XAUUSD"):
                            xau_live = True
                        if k.startswith("USTEC"):
                            nq_live = True
                    # Same NY cash open overlap window (08:30-12:30 NY = 510..750)
                    if (510 <= ny_h <= 750) and pln.status in ("IN TRADE", "WAIT FILL", "WAIT RETEST", "BE ARMED"):
                        in_ny_overlap = True

            concurrent_warn = False
            detail = ""
            if xau_live and nq_live:
                comb = xau_r + nq_r
                if comb >= cap or in_ny_overlap:
                    concurrent_warn = True
                    detail = f"Concurrent NY Risk Cap Uyarısı: XAU (%{xau_r:.2f}) + NQ (%{nq_r:.2f}) = %{comb:.2f} (Tavan %{cap:.2f})"

        # Compute realized DD snapshot from journal / recent closed R if provided
        realized_r = 0.0
        peak_r = 0.0
        max_dd_pct = 0.0
        daily_dd_pct = 0.0
        if recent_plans_for_dd:
            last_day = None
            day_eq = bal
            day_peak = bal
            eq = bal
            pk = bal
            for p in recent_plans_for_dd:
                rp = xau_r if p.symbol == "XAUUSD" else nq_r
                pnl = eq * (rp * 0.01) * float(p.result_r)
                eq += pnl
                pk = max(pk, eq)
                max_dd_pct = max(max_dd_pct, (pk - eq) / pk * 100.0)
                if last_day != p.time_iso[:10]:
                    last_day = p.time_iso[:10]
                    day_peak = eq
                    day_eq = eq
                day_eq += pnl
                day_peak = max(day_peak, day_eq)
                daily_dd_pct = max(0.0, (day_peak - day_eq) / day_peak * 100.0)
                realized_r += float(p.result_r)
                peak_r = max(peak_r, realized_r)

        equity = round(bal * (1.0 + realized_r * 0.005), 2) if recent_plans_for_dd else bal
        return RiskState(
            balance=round(bal, 2),
            equity=round(equity, 2),
            xau_risk_pct=xau_r,
            nq_risk_pct=nq_r,
            daily_dd_pct=round(daily_dd_pct, 2),
            daily_dd_limit_pct=daily_lim,
            total_dd_pct=round(max_dd_pct, 2),
            max_dd_limit_pct=max_lim,
            concurrent_ny_risk_cap_pct=cap,
            concurrent_ny_warning=concurrent_warn,
            concurrent_ny_detail=detail,
            active_engines=active_engines,
        )


PROP_RISK_MANAGER = PropRiskManager()
