# Tarih / Saat: 2026-12-17 21:58 (+03:00)
"""
Configuration loader for Quant & SMC Terminal Backend.
Resolves CSV data directory (override -> ../../v6_data -> MetaQuotes v6_data),
MT5 broker symbol aliases, and Prop Risk settings.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Dict, List

BACKEND_DIR = Path(__file__).resolve().parent
TERMINAL_DIR = BACKEND_DIR.parent
CONFIG_PATH = BACKEND_DIR / "config.json"
DB_PATH = BACKEND_DIR / "journal.db"

FALLBACK_V6_DATA = Path(
    os.getenv("MT5_DATA_DIR", str(TERMINAL_DIR.parent / "v6_data"))
)

DEFAULT_CONFIG: dict = {
    "csv_data_dir": str(FALLBACK_V6_DATA),
    "mt5_timezone": "Europe/Athens",
    "symbol_map": {
        "XAUUSD": ["XAUUSD", "XAUUSDm", "XAUUSD.a", "XAUUSD.raw", "GOLD"],
        "USTEC": ["USTEC", "NAS100", "US100", "USTEC.cash", "NQ100", "USTECH"],
        "SPX500": ["US500", "SPX500", "SP500", "US500.cash"],
    },
    "prop_risk": {
        "balance": 10000.0,
        "xau_risk_pct": 1.0,
        "nq_risk_pct": 0.5,
        "daily_dd_limit_pct": 4.0,
        "max_dd_limit_pct": 8.0,
        "concurrent_ny_risk_cap_pct": 1.5,
    },
}

_CFG_LOCK = threading.Lock()


def load_config() -> dict:
    with _CFG_LOCK:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        if CONFIG_PATH.exists():
            try:
                user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                for k, v in user_cfg.items():
                    if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k].update(v)
                    else:
                        cfg[k] = v
            except Exception:
                pass
        return cfg


def save_prop_risk_config(prop_risk: dict) -> dict:
    with _CFG_LOCK:
        cfg = {}
        if CONFIG_PATH.exists():
            try:
                cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                cfg = {}
        if not cfg:
            cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        cur_pr = cfg.get("prop_risk", {})
        cur_pr.update(prop_risk)
        cfg["prop_risk"] = cur_pr
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return cfg


def resolve_csv_dir() -> Path:
    cfg = load_config()
    candidates: List[Path] = []
    override = str(cfg.get("csv_data_dir", "")).strip()
    if override:
        candidates.append(Path(override))
    candidates.append(TERMINAL_DIR.parent / "v6_data")
    candidates.append(FALLBACK_V6_DATA)

    for c in candidates:
        if c.exists() and (c / "XAUUSD_M5.csv").exists():
            return c
    return candidates[0]


def get_symbol_aliases(canonical: str) -> List[str]:
    cfg = load_config()
    smap: Dict[str, List[str]] = cfg.get("symbol_map", {})
    key = canonical.upper()
    aliases = smap.get(key, [key])
    return aliases if key in aliases else [key] + list(aliases)
