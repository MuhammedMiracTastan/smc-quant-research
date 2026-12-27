# Tarih / Saat: 2026-12-17 21:58 (+03:00)
"""
Optional Telegram Bot notifier for live MT5 signal events.
Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from .env / environment.
Silent no-op if credentials are absent.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from models import QuantMetrics, TradePlanSummary

_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH)


def is_telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and os.getenv("TELEGRAM_CHAT_ID", "").strip())


def _calc_recommended_lots(plan: TradePlanSummary, balance: float) -> float:
    sym = plan.symbol.upper()
    usd_per_unit = 100.0 if sym.startswith("XAU") else 1.0
    dist = max(abs(plan.entry - plan.sl), 1e-6)
    risk_usd = max(1.0, balance) * (max(0.05, plan.risk_pct) / 100.0)
    return round(max(0.01, risk_usd / (dist * usd_per_unit)), 2)


def format_smc_signal(plan: TradePlanSummary, quant: QuantMetrics, balance: float = 10000.0) -> str:
    dir_txt = "LONG" if plan.direction == 1 else "SHORT"
    rec_lots = _calc_recommended_lots(plan, balance)
    lines = [
        "[SMC_SIGNAL]",
        f"{plan.symbol} ({plan.tf}) · {plan.tier} {dir_txt}",
        f"Engine: {plan.engine}",
        f"Giris ({plan.entry_kind}): {plan.entry:.2f}",
        f"Stop Loss: {plan.sl:.2f} (-%{plan.sl_pct:.2f})",
    ]
    if plan.be_lock is not None:
        lines.append(f"BE / Kilit: {plan.be_lock:.2f}")
    if plan.tp1 is not None:
        lines.append(f"TP1: {plan.tp1:.2f}")
    if plan.tp2 is not None:
        lines.append(f"TP2: {plan.tp2:.2f}")
    lines.append(
        f"Onerilen Lot (${balance:,.0f} @ %{plan.risk_pct:.2f}): {rec_lots:.2f} lot"
    )
    lines.append(
        f"Vol: {quant.vol_ratio:.2f}x ({quant.vol_regime}) | ADR: %{quant.adr_pct:.1f}"
    )
    if quant.pdhl_orderflow != "NÖTR":
        lines.append(f"Orderflow Bias: {quant.pdhl_orderflow}")
    if plan.notes:
        lines.append(f"Not: {plan.notes}")
    lines.append("[/SMC_SIGNAL]")
    return "\n".join(lines)


def send_telegram_signal(plan: TradePlanSummary, quant: QuantMetrics, balance: float = 10000.0) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False
    msg = format_smc_signal(plan, quant, balance=balance)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": msg}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False
