# Tarih / Saat: 2026-12-17 22:02 (+03:00)
"""
XAUUSD 5m Scalp Engine — Exact Parity with SMC_XAU_M5_Scalp_V1.pine.
Features: 4H EMA50/200+Slope, 1H 12-Bar Hi/Lo, PDH/PDL, Asia (20-24) / London (02-05) boxes,
Sweep (12b arm) + 6b CHoCH + FVG Edge (>=0.20x ATR), max 1/session, 6b limit expiry,
SL max(1.2x ATR, $1.50)..4.0x ATR, BE +1R, 1.5R -> 2.0x ATR Trail, Daily EOD 16:30 NY / Fri 15:30 NY.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from data_feed import FeedResult
from engines.quant_risk import build_quant_metrics, compute_series_pack
from models import (
    BoxOverlay,
    Candle,
    HudRow,
    LineOverlay,
    MarkerOverlay,
    TradePlanSummary,
    safe_float,
)


def run_xau_m5_scalp(feed: FeedResult, risk_pct: float = 0.5, daily_eod: bool = True) -> dict:
    df = feed.df
    n = len(df)
    disp_start = feed.display_start_idx
    pack = compute_series_pack(df)
    o, h, l, c = pack["o"], pack["h"], pack["l"], pack["c"]
    atr, vol_ratio, rvol20, ker10 = pack["atr14"], pack["vol_ratio"], pack["rvol20"], pack["ker10"]

    t_unix = df["time_unix"].values.astype(np.int64)
    ny_date = df["ny_date"].values.astype(np.int32)
    ny_hm = df["ny_hm"].values.astype(np.int32)
    ny_dow = df["ny_dow"].values.astype(np.int32)

    pdh = df["pdh"].values.astype(np.float64)
    pdl = df["pdl"].values.astype(np.float64)
    d1_adr14 = df["d1_adr14"].values.astype(np.float64)
    h1_hi12 = df["h1_hi12"].values.astype(np.float64)
    h1_lo12 = df["h1_lo12"].values.astype(np.float64)
    h4_c = df["h4_close"].values.astype(np.float64)
    h4_e50 = df["h4_e50"].values.astype(np.float64)
    h4_e200 = df["h4_e200"].values.astype(np.float64)
    h4_slp = df["h4_e50_slope"].values.astype(np.float64)

    sw_hi6 = pd.Series(h).shift(1).rolling(6).max().values
    sw_lo6 = pd.Series(l).shift(1).rolling(6).min().values
    rec6_lo = pd.Series(l).rolling(6).min().values
    rec6_hi = pd.Series(h).rolling(6).max().values

    cur_date = -1
    day_hi, day_lo = math.nan, math.nan
    ldn_trades, ny_trades = 0, 0
    arm_bull_end, arm_bear_end = -999, -999
    arm_bull_anc, arm_bear_anc = math.nan, math.nan
    last_pool = "NONE"

    asia_hi, asia_lo, asia_ready, prev_asia = math.nan, math.nan, False, False
    ldn_hi, ldn_lo, ldn_ready, prev_ldn = math.nan, math.nan, False, False
    kz_boxes: List[dict] = []
    cur_asia_box: Optional[dict] = None
    cur_ldn_box: Optional[dict] = None

    plans_hist: List[dict] = []
    act: Optional[dict] = None
    markers: List[MarkerOverlay] = []

    last_diag = {"htf_bias": 0, "sess_lbl": "OFF", "day_hi": math.nan, "day_lo": math.nan, "armed": False}

    for i in range(n):
        hi, lo, op, cl = float(h[i]), float(l[i]), float(o[i]), float(c[i])
        a = max(float(atr[i]), 1e-6)
        hm_i = int(ny_hm[i])
        d_i = int(ny_date[i])
        dow_i = int(ny_dow[i])
        wkday = dow_i < 5
        is_fri = dow_i == 4
        ti = int(t_unix[i])

        if d_i != cur_date:
            cur_date = d_i
            day_hi, day_lo = hi, lo
            ldn_trades = ny_trades = 0
            arm_bull_end = arm_bear_end = -999
        else:
            day_hi, day_lo = max(day_hi, hi), min(day_lo, lo)

        t_asia_b = hm_i >= 1200
        t_ldn_b = 120 <= hm_i < 300
        if t_asia_b:
            if not prev_asia:
                asia_hi, asia_lo, asia_ready = hi, lo, False
                cur_asia_box = {"start_bar": i, "end_bar": i, "top": hi, "bot": lo, "fill": "rgba(156, 39, 176, 0.08)", "border": "rgba(156, 39, 176, 0.35)", "lbl": "Asia", "tc": "#ce93d8"}
                kz_boxes.append(cur_asia_box)
            else:
                asia_hi, asia_lo = max(asia_hi, hi), min(asia_lo, lo)
                if cur_asia_box is not None:
                    cur_asia_box["top"], cur_asia_box["bot"], cur_asia_box["end_bar"] = asia_hi, asia_lo, i
        elif not math.isnan(asia_hi):
            asia_ready = True
        prev_asia = t_asia_b

        if t_ldn_b:
            if not prev_ldn:
                ldn_hi, ldn_lo, ldn_ready = hi, lo, False
                cur_ldn_box = {"start_bar": i, "end_bar": i, "top": hi, "bot": lo, "fill": "rgba(41, 98, 255, 0.08)", "border": "rgba(41, 98, 255, 0.35)", "lbl": "London", "tc": "#64b5f6"}
                kz_boxes.append(cur_ldn_box)
            else:
                ldn_hi, ldn_lo = max(ldn_hi, hi), min(ldn_lo, lo)
                if cur_ldn_box is not None:
                    cur_ldn_box["top"], cur_ldn_box["bot"], cur_ldn_box["end_bar"] = ldn_hi, ldn_lo, i
        elif not math.isnan(ldn_hi):
            ldn_ready = True
        prev_ldn = t_ldn_b

        eod_hit = (is_fri and hm_i >= 15 * 60 + 30) or (daily_eod and hm_i >= 16 * 60 + 30)
        eod_cutoff = (is_fri and hm_i >= 14 * 60 + 45) or (daily_eod and hm_i >= 15 * 60 + 45)

        if act is not None and i > act["start_bar"]:
            freeze = False
            if not act["filled"]:
                if (i - act["start_bar"]) > 6:
                    act["status"] = "EXPIRED"
                    freeze = True
                elif (act["dir"] == 1 and lo <= act["sl"]) or (act["dir"] == -1 and hi >= act["sl"]):
                    act["status"] = "INVALID"
                    freeze = True
                elif lo <= act["entry"] <= hi:
                    act["filled"] = True
                    act["fill_time"] = ti
                    act["max_fav"] = act["entry"]
                    act["status"] = "IN TRADE"
                    if act["sess_tag"] == "LDN":
                        ldn_trades += 1
                    else:
                        ny_trades += 1
            else:
                sl_hit = (act["dir"] == 1 and lo <= act["sl"]) or (act["dir"] == -1 and hi >= act["sl"])
                if sl_hit:
                    act["status"] = "TRAIL EXIT ★" if act["trail_on"] else ("BE EXIT" if act["be_done"] else "SL HIT")
                    act["result_r"] = round(act["dir"] * (act["sl"] - act["entry"]) / max(act["init_d"], 1e-6), 2) if (act["trail_on"] or act["be_done"]) else -1.0
                    freeze = True
                elif eod_hit:
                    act["status"] = "DAILY EOD" if daily_eod else "FRI EOD"
                    act["result_r"] = round(act["dir"] * (cl - act["entry"]) / max(act["init_d"], 1e-6), 2)
                    freeze = True
                else:
                    act["max_fav"] = max(act["max_fav"], hi) if act["dir"] == 1 else min(act["max_fav"], lo)
                    fav_r = (act["max_fav"] - act["entry"]) / act["init_d"] if act["dir"] == 1 else (act["entry"] - act["max_fav"]) / act["init_d"]
                    if not act["be_done"] and fav_r >= 1.0:
                        be_px = act["entry"] + act["dir"] * 0.05
                        if (act["dir"] == 1 and be_px > act["sl"]) or (act["dir"] == -1 and be_px < act["sl"]):
                            act["sl"] = be_px
                        act["be_done"] = True
                        act["status"] = "BE ARMED"
                    if fav_r >= 1.5:
                        tr_px = (act["max_fav"] - 2.0 * a) if act["dir"] == 1 else (act["max_fav"] + 2.0 * a)
                        if (act["dir"] == 1 and tr_px > act["sl"]) or (act["dir"] == -1 and tr_px < act["sl"]):
                            act["sl"] = tr_px
                        act["trail_on"] = True
                        act["status"] = f"TRAIL ({fav_r:.1f}R)"
            act["end_bar"] = i
            if freeze:
                act["active"] = False
                act = None

        if i < 20:
            continue

        hc, he50, he200, hslp = float(h4_c[i]), float(h4_e50[i]), float(h4_e200[i]), float(h4_slp[i])
        h4_bull = not (math.isnan(hc) or math.isnan(he50) or math.isnan(he200) or math.isnan(hslp)) and hc > he50 > he200 and hslp > 0.0
        h4_bear = not (math.isnan(hc) or math.isnan(he50) or math.isnan(he200) or math.isnan(hslp)) and hc < he50 < he200 and hslp < 0.0
        htf_bias = 1 if h4_bull else (-1 if h4_bear else 0)

        in_ldn_w = wkday and (150 <= hm_i < 360)
        in_ny_w = wkday and (510 <= hm_i < 720)
        in_sess = in_ldn_w or in_ny_w
        sess_tag = "LDN" if in_ldn_w else ("NY" if in_ny_w else "OFF")

        h1h, h1l = float(h1_hi12[i]), float(h1_lo12[i])
        pdh_i, pdl_i = float(pdh[i]), float(pdl[i])
        swp_lo = (not math.isnan(h1l) and lo < h1l) or (not math.isnan(pdl_i) and lo < pdl_i) or (asia_ready and lo < asia_lo) or (ldn_ready and lo < ldn_lo)
        swp_hi = (not math.isnan(h1h) and hi > h1h) or (not math.isnan(pdh_i) and hi > pdh_i) or (asia_ready and hi > asia_hi) or (ldn_ready and hi > ldn_hi)

        quota_ok = in_sess and (not eod_cutoff) and ((sess_tag == "LDN" and ldn_trades < 1) or (sess_tag == "NY" and ny_trades < 1))
        if quota_ok and act is None:
            if h4_bull and swp_lo:
                arm_bull_anc = lo if i > arm_bull_end else min(arm_bull_anc, lo)
                arm_bull_end = i + 12
                last_pool = "PDL" if (not math.isnan(pdl_i) and lo < pdl_i) else ("1H Lo" if (not math.isnan(h1l) and lo < h1l) else ("Asia Lo" if (asia_ready and lo < asia_lo) else "LDN Lo"))
            if h4_bear and swp_hi:
                arm_bear_anc = hi if i > arm_bear_end else max(arm_bear_anc, hi)
                arm_bear_end = i + 12
                last_pool = "PDH" if (not math.isnan(pdh_i) and hi > pdh_i) else ("1H Hi" if (not math.isnan(h1h) and hi > h1h) else ("Asia Hi" if (asia_ready and hi > asia_hi) else "LDN Hi"))

            bull_fvg = lo > float(h[i - 2]) and (lo - float(h[i - 2])) >= 0.20 * a and float(c[i - 1]) > float(o[i - 1])
            bear_fvg = hi < float(l[i - 2]) and (float(l[i - 2]) - hi) >= 0.20 * a and float(c[i - 1]) < float(o[i - 1])

            new_dir = 0
            new_ent = new_sl = new_d = math.nan
            min_sl = max(1.20 * a, 1.50)
            max_sl = max(4.00 * a, min_sl * 1.30)

            if h4_bull and i <= arm_bull_end and not math.isnan(sw_hi6[i]) and cl > float(sw_hi6[i]) and bull_fvg:
                lim = lo
                anc = min(arm_bull_anc, float(rec6_lo[i])) if not math.isnan(arm_bull_anc) else float(rec6_lo[i])
                d = max(lim - (anc - 0.20 * a), min_sl)
                if 0 < d <= max_sl and (lim - d) < lim:
                    new_dir, new_ent, new_sl, new_d = 1, lim, lim - d, d
                    arm_bull_end = -999
            elif h4_bear and i <= arm_bear_end and not math.isnan(sw_lo6[i]) and cl < float(sw_lo6[i]) and bear_fvg:
                lim = hi
                anc = max(arm_bear_anc, float(rec6_hi[i])) if not math.isnan(arm_bear_anc) else float(rec6_hi[i])
                d = max((anc + 0.20 * a) - lim, min_sl)
                if 0 < d <= max_sl and (lim + d) > lim:
                    new_dir, new_ent, new_sl, new_d = -1, lim, lim + d, d
                    arm_bear_end = -999

            if new_dir != 0:
                be_lvl = new_ent + new_dir * new_d * 1.0
                tp2_ref = new_ent + new_dir * new_d * 2.0
                uid = f"XAU_M5_{ti}_{'L' if new_dir == 1 else 'S'}"
                act = {
                    "uid": uid, "start_bar": i, "end_bar": i, "timestamp": ti, "fill_time": None,
                    "dir": new_dir, "entry": new_ent, "sl": new_sl, "init_sl": new_sl,
                    "be_lvl": be_lvl, "tp2_ref": tp2_ref, "init_d": new_d, "max_fav": new_ent,
                    "filled": False, "be_done": False, "trail_on": False, "active": True,
                    "sess_tag": sess_tag, "pool_tag": last_pool, "status": "WAIT FILL", "result_r": 0.0,
                }
                plans_hist.append(act)
                if i >= disp_start:
                    markers.append(MarkerOverlay(time=ti, position="belowBar" if new_dir == 1 else "aboveBar", shape="arrowUp" if new_dir == 1 else "arrowDown", color="#089981" if new_dir == 1 else "#f23645", text=f"M5 {'▲' if new_dir == 1 else '▼'}"))

        last_diag = {
            "htf_bias": htf_bias, "sess_lbl": sess_tag, "day_hi": day_hi, "day_lo": day_lo,
            "armed": (h4_bull and i <= arm_bull_end) or (h4_bear and i <= arm_bear_end),
        }

    candles = [
        Candle(
            time=int(t_unix[k]), open=round(safe_float(o[k]), 2), high=round(safe_float(h[k]), 2),
            low=round(safe_float(l[k]), 2), close=round(safe_float(c[k]), 2),
            volume=round(safe_float(df["tick_volume"].iloc[k]), 1), spread=round(safe_float(df["spread"].iloc[k]), 1),
        )
        for k in range(disp_start, n)
    ]

    def _bt(idx: int) -> int:
        return int(t_unix[max(disp_start, min(n - 1, idx))])

    last_t = int(t_unix[n - 1])
    boxes: List[BoxOverlay] = []
    lines: List[LineOverlay] = []

    for kidx, kb in enumerate(kz_boxes[-6:]):
        if kb["end_bar"] < disp_start:
            continue
        boxes.append(BoxOverlay(id=f"m5_kz_{kidx}_{kb['start_bar']}", kind="kz", time1=_bt(kb["start_bar"]), time2=_bt(kb["end_bar"]), price1=round(kb["top"], 2), price2=round(kb["bot"], 2), fill=kb["fill"], border=kb["border"], label=kb["lbl"], text_color=kb["tc"]))

    cur_pdh, cur_pdl = safe_float(pdh[-1], math.nan), safe_float(pdl[-1], math.nan)
    cur_h1h, cur_h1l = safe_float(h1_hi12[-1], math.nan), safe_float(h1_lo12[-1], math.nan)
    t_pool_l = _bt(max(disp_start, n - 60))
    if not math.isnan(cur_pdh) and not math.isnan(cur_pdl):
        lines.extend([
            LineOverlay(id="m5_pdh", kind="pdh", time1=t_pool_l, time2=last_t, price=round(cur_pdh, 2), color="#9598a1", width=1, style="dotted", label="PDH", text_color="#9598a1", extend_right_bars=6),
            LineOverlay(id="m5_pdl", kind="pdl", time1=t_pool_l, time2=last_t, price=round(cur_pdl, 2), color="#9598a1", width=1, style="dotted", label="PDL", text_color="#9598a1", extend_right_bars=6),
        ])
    if not math.isnan(cur_h1h) and not math.isnan(cur_h1l):
        lines.extend([
            LineOverlay(id="m5_h1h", kind="h1_hi", time1=t_pool_l, time2=last_t, price=round(cur_h1h, 2), color="#2962ff", width=1, style="dashed", label="1H Hi", text_color="#64b5f6", extend_right_bars=6),
            LineOverlay(id="m5_h1l", kind="h1_lo", time1=t_pool_l, time2=last_t, price=round(cur_h1l, 2), color="#2962ff", width=1, style="dashed", label="1H Lo", text_color="#64b5f6", extend_right_bars=6),
        ])

    visible_plans = [p for p in plans_hist if p["end_bar"] >= disp_start or p["active"]][-10:]
    trade_summaries: List[TradePlanSummary] = []
    for p in visible_plans:
        pad = 8 if p["active"] else 0
        t1_b, t2_b = _bt(p["start_bar"]), _bt(p["end_bar"])
        e_col = "#089981" if p["dir"] == 1 else "#f23645"
        boxes.append(BoxOverlay(id=f"{p['uid']}_rsk", kind="plan_risk", time1=t1_b, time2=t2_b, price1=round(max(p["entry"], p["init_sl"]), 2), price2=round(min(p["entry"], p["init_sl"]), 2), fill="rgba(242, 54, 69, 0.14)", border="rgba(242, 54, 69, 0.45)", extend_right_bars=pad))
        boxes.append(BoxOverlay(id=f"{p['uid']}_rwd", kind="plan_reward", time1=t1_b, time2=t2_b, price1=round(max(p["entry"], p["tp2_ref"]), 2), price2=round(min(p["entry"], p["tp2_ref"]), 2), fill="rgba(8, 153, 129, 0.12)" if p["dir"] == 1 else "rgba(242, 54, 69, 0.10)", border=e_col, label="SCALP TRAIL ★", text_color=e_col, extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_ent", kind="entry", time1=t1_b, time2=t2_b, price=round(p["entry"], 2), color=e_col, width=2, style="solid", label=f"LIMIT {p['entry']:.2f} [{p['sess_tag']} · {p['pool_tag']}]", text_color="#ffffff", extend_right_bars=pad))
        sl_col = "#00e676" if p["trail_on"] else ("#ff9800" if p["be_done"] else "#f23645")
        sl_lbl = f"{'TRAIL' if p['trail_on'] else ('BE' if p['be_done'] else 'SL')} {p['sl']:.2f}"
        lines.append(LineOverlay(id=f"{p['uid']}_sl", kind="sl", time1=t1_b, time2=t2_b, price=round(p["sl"], 2), color=sl_col, width=2, style="solid", label=sl_lbl, text_color="#ffffff", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_be", kind="be_lock", time1=t1_b, time2=t2_b, price=round(p["be_lvl"], 2), color="#ff9800", width=1, style="dashed", label="BE +1.0R", text_color="#000000", extend_right_bars=pad))
        lines.append(LineOverlay(id=f"{p['uid']}_tp2", kind="tp2", time1=t1_b, time2=t2_b, price=round(p["tp2_ref"], 2), color="#00e676", width=1, style="dotted", label="2.0R Ref", text_color="#000000", extend_right_bars=pad))

        sl_pct = (p["init_d"] / p["entry"] * 100.0) if p["entry"] > 0 else 0.0
        trade_summaries.append(
            TradePlanSummary(
                uid=p["uid"], timestamp=p["timestamp"], symbol="XAUUSD", tf="M5", engine="XAU M5 Scalp V1",
                tier="M5 SCALP", direction=p["dir"], entry=round(p["entry"], 2), sl=round(p["sl"], 2),
                be_lock=round(p["be_lvl"], 2), tp1=round(p["be_lvl"], 2), tp2=round(p["tp2_ref"], 2),
                sl_pct=round(sl_pct, 2), rr_tp1=1.0, rr_tp2=2.0, risk_pct=risk_pct, status=p["status"],
                result_r=round(p["result_r"], 2), session_tag=p["sess_tag"], entry_kind=f"FVG Edge · {p['pool_tag']}",
                notes="Daily EOD 16:30 NY" if daily_eod else "Friday L1 EOD",
            )
        )

    active_sum = next((s for s in reversed(trade_summaries) if act is not None and s.uid == act["uid"]), None)
    last_plan_sum = trade_summaries[-1] if trade_summaries else None
    bias_str = "4H BULL" if last_diag["htf_bias"] == 1 else ("4H BEAR" if last_diag["htf_bias"] == -1 else "4H FLAT")
    q = build_quant_metrics(
        atr_val=float(atr[-1]), vol_ratio_val=float(vol_ratio[-1]), ker10_val=float(ker10[-1]),
        rvol20_val=float(rvol20[-1]), adr14_val=float(d1_adr14[-1]), day_hi=float(last_diag["day_hi"]),
        day_lo=float(last_diag["day_lo"]), spread_px=feed.live_spread_px, active_plan=active_sum or last_plan_sum,
        last_time_unix=last_t, active_bias=bias_str, session_name=str(last_diag["sess_lbl"]),
    )
    hud_rows = [
        HudRow(key="1. 4H EMA50/200+Slp", value=bias_str, tone="bull" if last_diag["htf_bias"] == 1 else ("bear" if last_diag["htf_bias"] == -1 else "muted")),
        HudRow(key="2. Session & Quota", value=f"{last_diag['sess_lbl']} (LDN {ldn_trades}/1 · NY {ny_trades}/1)", tone="bull" if last_diag["sess_lbl"] != "OFF" else "muted"),
        HudRow(key="3. Sweep Pool (12b)", value=f"ARMED · {last_pool}" if last_diag["armed"] else "WAIT", tone="bull" if last_diag["armed"] else "muted"),
        HudRow(key="4. Vol / KER / ADR%", value=f"{q.vol_ratio:.2f}x · KER {q.ker10:.2f} · ADR %{q.adr_pct:.0f}", tone="info"),
        HudRow(key="5. Exit Mode", value="Daily EOD 16:30 NY" if daily_eod else "Friday EOD (L1)", tone="accent"),
        HudRow(key="6. TRADE STATUS", value=f"{last_plan_sum.status} (%{risk_pct:.1f} R)" if last_plan_sum else "IDLE", tone="bull" if last_plan_sum and ("TRAIL" in last_plan_sum.status) else "info"),
    ]
    return {
        "candles": candles, "boxes": boxes, "lines": lines, "markers": markers,
        "trade_plans": trade_summaries, "active_plan": active_sum,
        "hud_title": "XAU M5 SCALP", "hud_header_right": bias_str, "hud_rows": hud_rows,
        "quant": q, "ny_date": int(ny_date[-1]), "ny_hm": int(ny_hm[-1]),
    }
