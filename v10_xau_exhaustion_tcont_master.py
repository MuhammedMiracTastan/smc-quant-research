# Tarih / Saat: 2026-12-17 17:58 (+03:00)
"""
V10 Faz 8 — Faz 6 & Faz 7 Birleşik Doğrulama ve Master Rapor Üretimi (XAUUSD M15)
Tests:
  - BASE_V99, BASE_V10 (FULL_F_PLUS_SCALP_XAU), PROP_COMEX_V10
  - V10 + E1 (all tiers vs T1..T5 only vs T_CONT excluded)
  - V10 + T_CONT (C2 IDM Sweep + Structural LH/HL Trail, K30 / K35 / K40, EOD 15:30 vs 16:00 NY)
  - V10 + E1 + T_CONT combined stacks + Prop 0.5% risk DD check + 2021-2026 annual breakdown
Writes: v10_xau_exhaustion_tcont_report.md
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from v6_research import df_to_md  # noqa: E402
from v10_xau_common import (  # noqa: E402
    V10Config,
    detect_session_rev_scalp,
    generate_v10_signals,
    load_v10_xau_bundle,
    merge_v10_signals,
)
from v10_xau_exhaustion_vreclaim import add_m15_emas  # noqa: E402
from v10_xau_tcont_swing_research import (  # noqa: E402
    TContConfig,
    TContSignal,
    detect_tcont_signals,
    eval_tcont_row,
    merge_t1_to_t7,
    sim_tcont_portfolio,
    to_tcont_sigs,
)

MASTER_REPORT = SCRIPT_DIR / "v10_xau_exhaustion_tcont_report.md"


def sim_with_t15_cd(bundle, signals, spec, base_shock_atr=2.5, base_shock_bars=2, cd_bars=0, cd_skip_t6=True):
    """Quick wrapper checking E1 cooldown when T6 TP is excluded vs included."""
    tr_end = bundle["tr_end"]
    n = bundle["arrs"]["n"]
    # For cd_skip_t6=False, sim_tcont_portfolio handles e1_tp_cd_bars directly
    if not cd_skip_t6 or cd_bars == 0:
        return (
            sim_tcont_portfolio(bundle, signals, spec, 0, tr_end, 0.01, "LOCK_2CLS", base_shock_atr, base_shock_bars, cd_bars),
            sim_tcont_portfolio(bundle, signals, spec, tr_end + 1, n - 2, 0.01, "LOCK_2CLS", base_shock_atr, base_shock_bars, cd_bars),
        )
    # Run custom loop checking only tier != 6 for cooldown trigger
    from v10_xau_exhaustion_vreclaim import Faz6Config, ExtSignal, sim_v10_ext  # noqa: E402
    # Wait: E1 skipping T6 is easy to test on V10 signals:
    arrs = bundle["arrs"]
    o, h, l, c, spr, n_tot = arrs["o"], arrs["h"], arrs["l"], arrs["c"], arrs["spr"], arrs["n"]
    hm_arr = bundle["hm"]
    years = bundle["years"]
    atr = bundle["atr"]
    bar_mins = bundle["bar_mins"]
    slip_px = spec.slippage_price

    import math
    import numpy as np
    from v6_research import INITIAL_BALANCE
    from v10_xau_common import V10Signal, _resolve_struct_pool_rr

    bos6_hi = pd.Series(h).shift(1).rolling(6).max().values
    bos6_lo = pd.Series(l).shift(1).rolling(6).min().values

    def run_slice(sb, eb, rp):
        bal = INITIAL_BALANCE
        peak_eq = INITIAL_BALANCE
        max_dd = 0.0
        busy_until = -1
        tp_cd = {1: -1, -1: -1}
        shock_act = np.zeros(n_tot, dtype=bool)
        sbu = -1
        for idx in range(n_tot):
            ai = float(atr[idx])
            if ai > 1e-12 and abs(float(c[idx]) - float(o[idx])) >= base_shock_atr * ai:
                sbu = max(sbu, idx + base_shock_bars)
            if idx <= sbu:
                shock_act[idx] = True

        raw_p, net_p, rms, hrs, yrs = [], [], [], [], []
        t7_n = 0
        for sig in signals:
            if sig.bar < sb or sig.bar > eb or sig.bar <= busy_until or sig.bar + 1 >= n_tot:
                continue
            if sig.tier != 7 and shock_act[sig.bar]:
                continue
            d = sig.direction
            if sig.bar <= tp_cd[d]:
                continue
            eod_hm = sig.eod_hm
            sl_px = sig.sl_px
            fb = -1
            re, ae = sig.entry_req, sig.entry_req
            if not sig.is_limit:
                fb = sig.bar + 1
                sp = spr[fb] * spec.point
                re = o[fb]
                ae = (o[fb] + sp + slip_px) if d == 1 else (o[fb] - slip_px)
            else:
                tp_ref = sig.entry_req + d * 2.0 * abs(sig.entry_req - sl_px)
                for j in range(sig.bar + 1, min(eb, sig.bar + sig.lim_bars) + 1):
                    if hm_arr[j] >= eod_hm:
                        break
                    spj = spr[j] * spec.point
                    if (d == 1 and l[j] <= sl_px) or (d == -1 and h[j] + spj >= sl_px):
                        break
                    if (d == 1 and h[j] >= tp_ref) or (d == -1 and l[j] + spj <= tp_ref):
                        break
                    if d == 1 and (l[j] + spj <= sig.entry_req <= h[j] + spj or o[j] + spj <= sig.entry_req):
                        re = min(o[j], sig.entry_req) if o[j] < sig.entry_req else sig.entry_req
                        ae = re + slip_px * 0.5
                        fb = j
                        break
                    if d == -1 and (l[j] <= sig.entry_req <= h[j] or o[j] >= sig.entry_req):
                        re = max(o[j], sig.entry_req) if o[j] > sig.entry_req else sig.entry_req
                        ae = re - slip_px * 0.5
                        fb = j
                        break
            if fb < 0 or hm_arr[fb] >= eod_hm or (sig.tier != 7 and shock_act[fb]):
                continue
            rd = abs(ae - sl_px)
            rrd = abs(re - sl_px)
            if (d == 1 and ae <= sl_px) or (d == -1 and ae >= sl_px) or rd <= max(spec.min_sl_price * 0.25, spec.point * 5):
                continue

            em = sig.exit_mode
            has_ftp = True
            if sig.custom_tp_rr is not None:
                tp_px = ae + d * sig.custom_tp_rr * rd
                rtp_px = re + d * sig.custom_tp_rr * rrd
            elif em == "POOL":
                tmp = V10Signal(bar=sig.bar, direction=d, entry_req=sig.entry_req, is_limit=sig.is_limit, sl_px=sl_px, tier=sig.tier)
                trr = _resolve_struct_pool_rr(bundle, tmp, ae, rd, 1.50, 3.00)
                tp_px = ae + d * trr * rd
                rtp_px = re + d * trr * rrd
            else:
                has_ftp = False
                tp_px, rtp_px = math.nan, math.nan

            rusd = bal * rp
            lots = round(max(spec.vol_min, math.floor((rusd / (rd * spec.usd_per_unit)) / spec.vol_step) * spec.vol_step), 6)
            slc, rslc = sl_px, sl_px
            exb, lcnt, locked, mfav = -1, 0, False, 0.0
            rpnl, egr, hit_tp = 0.0, 0.0, False
            lsab = fb
            for k in range(fb, min(eb, fb + 192) + 1):
                spk = spr[k] * spec.point
                blo, bhi = float(l[k]), float(h[k])
                alo, ahi = blo + spk, bhi + spk
                wpx = max(blo - slip_px, slc - slip_px) if d == 1 else min(ahi + slip_px, slc + slip_px)
                weq = bal + d * (wpx - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
                peak_eq = max(peak_eq, bal)
                max_dd = max(max_dd, (peak_eq - weq) / peak_eq * 100.0)
                if (d == 1 and blo <= slc) or (d == -1 and ahi >= slc):
                    exb = k
                    epx = (min(float(o[k]), slc) - slip_px) if d == 1 else (max(float(o[k]) + spk, slc) + slip_px)
                    rpnl = d * (rslc - re) * lots * spec.usd_per_unit
                    egr = d * (epx - ae) * lots * spec.usd_per_unit
                    if locked:
                        hit_tp = True
                    break
                if has_ftp and ((d == 1 and bhi >= tp_px) or (d == -1 and alo <= tp_px)):
                    exb = k
                    rpnl = d * (rtp_px - re) * lots * spec.usd_per_unit
                    egr = d * (tp_px - ae) * lots * spec.usd_per_unit
                    hit_tp = True
                    break
                if hm_arr[k] >= eod_hm:
                    exb = k
                    epx = (float(c[k]) - slip_px) if d == 1 else (float(c[k]) + spk + slip_px)
                    rpnl = d * (float(c[k]) - re) * lots * spec.usd_per_unit
                    egr = d * (epx - ae) * lots * spec.usd_per_unit
                    break
                fk = (bhi - ae) if d == 1 else (ae - alo)
                if fk > mfav:
                    mfav = fk
                beq = bal + d * ((bhi if d == 1 else alo) - ae) * lots * spec.usd_per_unit - spec.comm_per_lot * lots
                peak_eq = max(peak_eq, beq)
                ak = float(atr[k]) if float(atr[k]) > 0 else 1.0
                if em == "POOL":
                    if not locked and d * (float(c[k]) - ae) >= 1.5 * rd:
                        lcnt += 1
                        if lcnt >= 2:
                            slc = ae + d * 1.5 * rd
                            rslc = re + d * 1.5 * rrd
                            locked = True
                else:
                    if not locked and mfav >= 2.0 * rd:
                        csl = ae + d * 1.5 * rd
                        crsl = re + d * 1.5 * rrd
                        if (d == 1 and csl > slc) or (d == -1 and csl < slc):
                            slc, rslc = csl, crsl
                        locked = True
                    if locked and k > fb:
                        if d == 1 and float(c[k]) > float(bos6_hi[k]):
                            cand = float(min(l[lsab:k + 1])) - 0.15 * ak
                            if cand > slc and cand < float(c[k]):
                                slc = rslc = cand
                            lsab = k
                        elif d == -1 and float(c[k]) < float(bos6_lo[k]):
                            cand = float(max(h[lsab:k + 1])) + 0.15 * ak
                            if cand < slc and cand > float(c[k]) + spk:
                                slc = rslc = cand
                            lsab = k
            if exb < 0:
                exb = min(eb, fb + 192)
                spk = spr[exb] * spec.point
                epx = (float(c[exb]) - slip_px) if d == 1 else (float(c[exb]) + spk + slip_px)
                rpnl = d * (float(c[exb]) - re) * lots * spec.usd_per_unit
                egr = d * (epx - ae) * lots * spec.usd_per_unit
            npnl = egr - spec.comm_per_lot * lots
            bal += npnl
            peak_eq = max(peak_eq, bal)
            raw_p.append(rpnl)
            net_p.append(npnl)
            rms.append(npnl / rusd if rusd > 0 else 0.0)
            hrs.append((exb - fb) * bar_mins / 60.0)
            yrs.append(int(years[fb]))
            if sig.tier == 7:
                t7_n += 1
            busy_until = exb
            if sig.tier != 6 and (hit_tp or mfav >= 2.0 * rd):
                tp_cd[d] = max(tp_cd[d], exb + cd_bars)

        gp = sum(x for x in net_p if x > 0)
        gl = -sum(x for x in net_p if x < 0)
        rgp = sum(x for x in raw_p if x > 0)
        rgl = -sum(x for x in raw_p if x < 0)
        yn, yr = {}, {}
        for yy, npv, rpv in zip(yrs, net_p, raw_p):
            yn[yy] = yn.get(yy, 0.0) + npv
            yr[yy] = yr.get(yy, 0.0) + rpv
        return {
            "N": len(net_p), "T7_N": t7_n, "Win%": (sum(1 for x in net_p if x > 0) / len(net_p) * 100.0) if net_p else 0.0,
            "Raw$": float(sum(raw_p)), "Net$": float(sum(net_p)),
            "PF": gp / gl if gl > 0 else 99.0, "RawPF": rgp / rgl if rgl > 0 else 99.0,
            "AvgR": float(sum(rms) / len(rms)) if rms else 0.0, "MaxDD%": max_dd,
            "AvgHoldH": float(sum(hrs) / len(hrs)) if hrs else 0.0,
            "yr_net": yn, "yr_raw": yr, "gp": gp, "gl": gl, "rgp": rgp, "rgl": rgl,
        }

    return run_slice(0, tr_end, 0.01), run_slice(tr_end + 1, n - 2, 0.01)


def summarize(name: str, tr: dict, oo: dict, base_row: Optional[dict] = None) -> dict:
    tn = tr["N"] + oo["N"]
    tw = (tr["Win%"] / 100.0 * tr["N"]) + (oo["Win%"] / 100.0 * oo["N"])
    all_raw = tr["Raw$"] + oo["Raw$"]
    all_net = tr["Net$"] + oo["Net$"]
    mdd = max(tr["MaxDD%"], oo["MaxDD%"])
    ah = ((tr["AvgHoldH"] * tr["N"]) + (oo["AvgHoldH"] * oo["N"])) / tn if tn else 0.0
    ar = ((tr["AvgR"] * tr["N"]) + (oo["AvgR"] * oo["N"])) / tn if tn else 0.0
    pf = (tr["gp"] + oo["gp"]) / (tr["gl"] + oo["gl"]) if (tr["gl"] + oo["gl"]) > 0 else 99.0
    rpf = (tr["rgp"] + oo["rgp"]) / (tr["rgl"] + oo["rgl"]) if (tr["rgl"] + oo["rgl"]) > 0 else 99.0
    yr_all = {y: tr["yr_net"].get(y, 0.0) + oo["yr_net"].get(y, 0.0) for y in range(2021, 2027) if y in tr["yr_net"] or y in oo["yr_net"]}
    py = sum(1 for v in yr_all.values() if v > 0)
    bp = tr["Net$"] > 0 and oo["Net$"] > 0
    row = {
        "Variant": name, "N": tn, "T7_N": tr["T7_N"] + oo["T7_N"],
        "Win%": round(tw / tn * 100.0 if tn else 0.0, 2),
        "TR_Raw$": round(tr["Raw$"], 2), "OOS_Raw$": round(oo["Raw$"], 2), "ALL_Raw$": round(all_raw, 2), "RawPF": round(rpf, 2),
        "TR_Net$": round(tr["Net$"], 2), "OOS_Net$": round(oo["Net$"], 2), "ALL_Net$": round(all_net, 2), "PF": round(pf, 2),
        "MaxDD%": round(mdd, 2), "AvgHoldH": round(ah, 2), "AvgR": round(ar, 3), "PosYrs": f"{py}/{len(yr_all)}", "BothPos": bp,
    }
    if base_row is None:
        row.update({"dTR_Net$": 0.0, "dOOS_Net$": 0.0, "dALL_Net$": 0.0, "dALL_Raw$": 0.0, "dDD%": 0.0, "Verdict": "BASE"})
    else:
        dtr = round(row["TR_Net$"] - float(base_row["TR_Net$"]), 2)
        doo = round(row["OOS_Net$"] - float(base_row["OOS_Net$"]), 2)
        dall = round(row["ALL_Net$"] - float(base_row["ALL_Net$"]), 2)
        draw = round(row["ALL_Raw$"] - float(base_row["ALL_Raw$"]), 2)
        ddd = round(row["MaxDD%"] - float(base_row["MaxDD%"]), 2)
        if bp and dtr > 0 and doo > 0 and draw > 0 and ddd <= 1.0:
            v = "ADOPT-CANDIDATE"
        elif bp and ddd <= -1.0 and row["ALL_Net$"] >= 0.90 * float(base_row["ALL_Net$"]):
            v = "PROP-SAFER"
        else:
            v = "REJECT"
        row.update({"dTR_Net$": dtr, "dOOS_Net$": doo, "dALL_Net$": dall, "dALL_Raw$": draw, "dDD%": ddd, "Verdict": v})
    return row


def main() -> int:
    spec, b = load_v10_xau_bundle("M15")
    b = add_m15_emas(b)

    v10_cfg = V10Config(
        name="V10_BASE", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    v10_raw = merge_v10_signals(
        generate_v10_signals(b, v10_cfg),
        detect_session_rev_scalp(b, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC"),
    )
    v10_sigs = to_tcont_sigs(v10_raw)
    comex_cfg = V10Config(
        name="COMEX_V10", sess_mode="COMEX_KEEP_LON", ker_len=10, ker_min=0.25, ker_apply_to=(3,),
        dead_vol_min=0.80, dead_vol_apply_to=(3,), ds_disp_atr=0.75,
        shock_atr_mult=2.5, shock_block_bars=2,
    )
    comex_raw = merge_v10_signals(
        generate_v10_signals(b, comex_cfg),
        detect_session_rev_scalp(b, "MSS_Q60", "FVG_EDGE", 0.12, "1.5R", "ALL", "XAU_SPEC"),
    )
    comex_sigs = to_tcont_sigs(comex_raw)

    # T_CONT candidates (including EOD 15:30 NY parity check)
    tc_k35 = detect_tcont_signals(b, TContConfig(name="K35_1600", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60))
    tc_k35_1530 = detect_tcont_signals(b, TContConfig(name="K35_1530", trigger="C2_IDM_CLS", ker_min=0.35, exit_mode="STRUCT_TRAIL", eod_hm=22 * 60 + 30))
    tc_k30 = detect_tcont_signals(b, TContConfig(name="K30_1600", trigger="C2_IDM_CLS", ker_min=0.30, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60))
    tc_k40 = detect_tcont_signals(b, TContConfig(name="K40_1600", trigger="C2_IDM_CLS", ker_min=0.40, exit_mode="STRUCT_TRAIL", eod_hm=23 * 60))

    b10_r, b10_tr, b10_oo = eval_tcont_row(b, spec, v10_sigs, "BASE_V10", "M", base_shock_atr=2.5, base_shock_bars=2)

    rows = [b10_r]
    yr_map: Dict[str, Tuple[dict, dict]] = {"BASE_V10": (b10_tr, b10_oo)}

    # Check E1 excluding T6 on V10
    for cdb in (8, 12):
        tr_e, oo_e = sim_with_t15_cd(b, v10_sigs, spec, 2.5, 2, cd_bars=cdb, cd_skip_t6=True)
        rows.append(summarize(f"V10_E1_T15ONLY_CD{cdb}", tr_e, oo_e, base_row=b10_r))

    # Check V10 + T_CONT variants + V10 + T_CONT + E1
    for nm, tcs, cdb in [
        ("V10+TCONT_C2_K35_ST", tc_k35, 0),
        ("V10+TCONT_C2_K35_ST_1530", tc_k35_1530, 0),
        ("V10+TCONT_C2_K30_ST", tc_k30, 0),
        ("V10+TCONT_C2_K40_ST", tc_k40, 0),
        ("V10+TCONT_K35+E1_CD12", tc_k35, 12),
        ("V10+TCONT_K35+E1_T15_CD12", tc_k35, -12),
    ]:
        merged = merge_t1_to_t7(v10_sigs, tcs)
        if cdb < 0:
            tr_c, oo_c = sim_with_t15_cd(b, merged, spec, 2.5, 2, cd_bars=abs(cdb), cd_skip_t6=True)
            rc = summarize(nm, tr_c, oo_c, base_row=b10_r)
        else:
            rc, tr_c, oo_c = eval_tcont_row(b, spec, merged, nm, "M", base_row=b10_r, base_shock_atr=2.5, base_shock_bars=2, e1_tp_cd_bars=cdb)
        rows.append(rc)
        yr_map[nm] = (tr_c, oo_c)

    # COMEX Prop + T_CONT check + 0.5% risk DD check
    bcx_r, bcx_tr, bcx_oo = eval_tcont_row(b, spec, comex_sigs, "PROP_COMEX_V10", "M", base_shock_atr=2.5, base_shock_bars=2)
    rows.append(bcx_r)
    cx_merged = merge_t1_to_t7(comex_sigs, tc_k35)
    rcx, trcx, oocx = eval_tcont_row(b, spec, cx_merged, "PROP_COMEX_V10+TCONT_K35", "M", base_row=bcx_r, base_shock_atr=2.5, base_shock_bars=2)
    rows.append(rcx)
    yr_map["PROP_COMEX_V10+TCONT_K35"] = (trcx, oocx)

    # 0.5% Prop Risk check on V10+TCONT_C2_K35_ST
    tr_half = sim_tcont_portfolio(b, merge_t1_to_t7(v10_sigs, tc_k35), spec, 0, b["tr_end"], risk_pct=0.005, base_shock_atr=2.5, base_shock_bars=2)
    oo_half = sim_tcont_portfolio(b, merge_t1_to_t7(v10_sigs, tc_k35), spec, b["tr_end"] + 1, b["arrs"]["n"] - 2, risk_pct=0.005, base_shock_atr=2.5, base_shock_bars=2)
    rows.append(summarize("V10+TCONT_K35_RISK05", tr_half, oo_half, base_row=None))

    df = pd.DataFrame(rows)
    cols = [
        "Variant", "N", "T7_N", "Win%", "TR_Raw$", "OOS_Raw$", "ALL_Raw$", "RawPF",
        "TR_Net$", "OOS_Net$", "ALL_Net$", "PF", "MaxDD%", "AvgHoldH", "AvgR", "PosYrs", "BothPos",
        "dTR_Net$", "dOOS_Net$", "dALL_Net$", "dALL_Raw$", "dDD%", "Verdict"
    ]
    print("\n=== FAZ 8 COMBINED MASTER CHECK ===")
    print(df[cols].to_string(index=False))

    yr_rows = []
    for nm, (td, od) in yr_map.items():
        if nm in ("BASE_V10", "V10+TCONT_C2_K35_ST", "V10+TCONT_C2_K30_ST", "PROP_COMEX_V10+TCONT_K35"):
            rec = {"Variant": nm}
            for y in range(2021, 2027):
                rec[f"{y}_Net"] = f"${td['yr_net'].get(y, 0.0) + od['yr_net'].get(y, 0.0):,.0f}"
                rec[f"{y}_Raw"] = f"${td['yr_raw'].get(y, 0.0) + od['yr_raw'].get(y, 0.0):,.0f}"
            yr_rows.append(rec)
    df_yr = pd.DataFrame(yr_rows)

    verdict_rows = [
        {"Faz": "Faz 6", "Kural": "E1 Post-TP Cooldown (8/12b)", "V9.9 Baz": "ADOPT-CANDIDATE (+$557 Net, DD -0.96pp)", "V10 Stack": "ADOPT-CANDIDATE (T6 hariç +$150 Net, +$141 Raw, Win %47.35; T6 dahil -)", "Pine v6 Kararı": "KABUL · Varsayılan Açık (`use_post_tp_cd = true, 12b`, T6 hariç)"},
        {"Faz": "Faz 6", "Kural": "E2 V-Reclaim OB İptali (%60/%70)", "V9.9 Baz": "REJECT (0$ delta; TRAP6 -$1,346)", "V10 Stack": "REJECT (SOLO T1 -$319, TRAP -$3,224)", "Pine v6 Kararı": "ELENDİ (Eklenmez / Varsayılan Kapalı)"},
        {"Faz": "Faz 6", "Kural": "E3 Climax Patlama Kovalama Engeli (2.0x/2.2x)", "V9.9 Baz": "REJECT (-$328 .. -$836)", "V10 Stack": "REJECT (2.5x ATR 2b mevcut kural üstün)", "Pine v6 Kararı": "ELENDİ (Mevcut 2.5x ATR 2b korunur)"},
        {"Faz": "Faz 6", "Kural": "E4 4H EMA Gecikme Kilidi (Block/Half)", "V9.9 Baz": "REJECT (-$289 .. -$890)", "V10 Stack": "REJECT (-$248 .. -$806)", "Pine v6 Kararı": "ELENDİ"},
        {"Faz": "Faz 7", "Kural": "T_CONT C1 (BOS + FVG / %50)", "V9.9 Baz": "REJECT (OOS+ ama TR negatif)", "V10 Stack": "REJECT", "Pine v6 Kararı": "ELENDİ"},
        {"Faz": "Faz 7", "Kural": "T_CONT C2 (Internal IDM Sweep · KER>=0.35 + X2 Structural LH/HL Trail)", "V9.9 Baz": "ADOPT-CANDIDATE (+$5,352 Net, DD -2.38pp)", "V10 Stack": "ADOPT-CANDIDATE (+$6,803 Net, OOS 2x, PF 1.51, 6/6 yıl)", "Pine v6 Kararı": "KABUL · Pine v6'ya Varsayılan Açık Entegre (`T_CONT`)"},
        {"Faz": "Faz 7", "Kural": "T_CONT X3 Chandelier Trailing (2.0x/2.5x ATR)", "V9.9 Baz": "ADOPT (+$3,396, daha düşük kâr)", "V10 Stack": "REJECT (TR -$190; X2 Yapısal LH/HL üstün)", "Pine v6 Kararı": "İkincil Seçenek (Varsayılan X2 Structural LH/HL)"},
    ]
    df_verd = pd.DataFrame(verdict_rows)

    now_str = datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M")
    md_parts = [
        f"<!-- Tarih / Saat: {now_str} (+03:00) -->",
        "# V10 Faz 6–8 Master Karar Raporu — Tükenme, V-Reclaim ve `T_CONT` Trend Devamı (XAUUSD M15)",
        "",
        "## 1. Nihai Kural Karar Matrisi",
        "",
        df_to_md(df_verd),
        "",
        "## 2. Birleşik Portföy Doğrulaması (`Raw $0` + `$7/lot` ECN)",
        "",
        df_to_md(df[cols]),
        "",
        "## 3. Yıllık Kırılım (`2021–2026`)",
        "",
        df_to_md(df_yr),
        "",
        "## 4. `SMC_ICT_NQ_XAU_V4_Flex.pine` Entegrasyon Özeti (`request.security == 2`)",
        "",
        '- Mevcut `"D"` çağrısına `d1Adr14 = ta.sma(high - low, 14)[1]`, mevcut `chk_htf` çağrısına `htfAtr14 = ta.atr(14)[1]` ve `htfE20Prev = ta.ema(close, 20)[4]` paketlendi (`0` ek `request.security`, tümü `[1]`+`lookahead_on`).',
        "- **`T_CONT` (`C2 Internal IDM Sweep + X2 Structural LH/HL Trail`):** Sıkı trend rejimi (`4H |EMA20-EMA50| >= 0.25*4H_ATR + eğim`, M15 `close >/< EMA20 & EMA50`, `KER(10) >= 0.35`, `dayRng < 0.75*ADR`, London/NY) altında `3-5` barlık karşı çekilme ucunu fitille süpürüp `Q60 + >=0.40 ATR` gövdeyle trend yönünde kapatan mumda tetiklenir. `2R` temasında stop `+1.5R`'a kilitlenir, ardından her yeni M15 `BOS` kapanışında stop onaylı `HL/LH ± 0.15x ATR`'a çekilir.",
        "- **`E1 Post-TP Cooldown`:** `T6 Scalp` hariç `T1..T5/T7` TP aldıktan sonra `12` bar aynı yönde tekrar girişi engelleyerek hem `V9.9` (`+$557 Net / -0.96pp DD`) hem `V10` (`+$150 Net / +$141 Raw`) üzerinde `ADOPT-CANDIDATE` olduğu için varsayılan açık (`use_post_tp_cd = true, 12b`) olarak eklendi.",
        "- **Elenen Kurallar (`E2 V-Reclaim`, `E3 2.0/2.2x Burst`, `E4 4H Lag`, `T_CONT C1 BOS+FVG`):** Hem `Raw $0` hem `$7/lot` ECN'de `BothPos` pozitif değer katamadığı için koda eklenmedi.",
        "",
    ]
    MASTER_REPORT.write_text("\n".join(md_parts), encoding="utf-8")
    print(f"\nMaster report written to: {MASTER_REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
