//@lang=wrun-ts
// Tarih / Saat: 2026-12-13 02:50 (+03:00)
// SMC & ICT XAUUSD Gold Tiered Plan [V4 Flex] for OpenMarket (openmarket.xyz)
// Clean TradingView-parity port of SMC_ICT_NQ_XAU_V4_Flex.pine (V9.2 + V9.1 + V8.8):
//   - 100% scalar per-bar state (instant scroll-back, zero StaticArray) + Auto US DST (America/New_York)
//   - Clean visual mode: Trade Plan bands (Entry / SL / +1.5R BE / 2R Prop / 3R Swing) + PDH/PDL (Killzones & OB off by default)
//   - Proven defaults fixed internally: MSS Q60, SL Tight 6B, FVG Edge + T3 Smart Limit/PD50, T5 Climax (1.8x ATR, 40% wick), G1 Guard

// --- Streamlined User Parameters (13 essential controls) ---
param("sess_mode", 0, { min: 0, max: 2, description: "Session: 0=London+NY, 1=NY Only, 2=Off (24/5)" });

param("show_t1", 1, { min: 0, max: 1, description: "1=T1 A+ (Full + OB)" });
param("show_t2", 1, { min: 0, max: 1, description: "1=T2 Std (No OB)" });
param("show_t3", 1, { min: 0, max: 1, description: "1=T3 Flex (Smart Limit/Close)" });
param("show_t4", 0, { min: 0, max: 1, description: "1=T4 Range (4H Flat + PD50)" });
param("show_t5", 1, { min: 0, max: 1, description: "1=T5 Climax Sweep (V9.1)" });

param("sl_lookback", 6, { min: 3, max: 20, description: "V9.2 Tight SL Lookback (Bars)" });
param("tp1_rr", 2.0, { min: 1.0, max: 5.0, description: "Prop TP1 (R)" });
param("tp2_rr", 3.0, { min: 1.5, max: 8.0, description: "Swing TP2 (R)" });
param("be_rr", 1.5, { min: 0.0, max: 2.5, description: "Breakeven Trigger R (0=OFF, 1.5=+1.5R)" });

param("show_pdhl", 1, { min: 0, max: 1, description: "1=Show PDH / PDL" });
param("show_sessions", 0, { min: 0, max: 1, description: "1=Show Asia & London Bands (logic active)" });
param("show_ds_zones", 0, { min: 0, max: 1, description: "1=Show Active Demand/Supply OB Bands (logic active)" });

// --- Clean Overlay Outputs ---
output("pdh", line, overlay, { color: "#9598a1", width: 1, description: "Previous Day High (PDH)" });
output("pdl", line, overlay, { color: "#9598a1", width: 1, description: "Previous Day Low (PDL)" });

output("asia_hi", line, overlay, { color: "#a855f7", width: 1, description: "Asia High" });
output("asia_lo", line, overlay, { color: "#a855f7", width: 1, description: "Asia Low" });
range("asia_hi", "asia_lo", { color: "rgba(168, 85, 247, 0.08)", edge_width: 0, legend: false, label: "Asia Band", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("lon_hi", line, overlay, { color: "#3b82f6", width: 1, description: "London High" });
output("lon_lo", line, overlay, { color: "#3b82f6", width: 1, description: "London Low" });
range("lon_hi", "lon_lo", { color: "rgba(59, 130, 246, 0.08)", edge_width: 0, legend: false, label: "London Band", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("dem_hi", line, overlay, { color: "#00bcd4", width: 1, description: "Active Demand OB High" });
output("dem_lo", line, overlay, { color: "#00bcd4", width: 1, description: "Active Demand OB Low" });
range("dem_hi", "dem_lo", { color: "rgba(0, 188, 212, 0.12)", edge_width: 0, legend: false, label: "Demand OB", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("sup_hi", line, overlay, { color: "#ab47bc", width: 1, description: "Active Supply OB High" });
output("sup_lo", line, overlay, { color: "#ab47bc", width: 1, description: "Active Supply OB Low" });
range("sup_hi", "sup_lo", { color: "rgba(171, 71, 188, 0.12)", edge_width: 0, legend: false, label: "Supply OB", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("trade_entry", line, overlay, { color: "#00bcd4", width: 2, description: "Trade Entry" });
output("trade_sl", line, overlay, { color: "#f23645", width: 2, description: "Stop-Loss" });
output("trade_be", line, overlay, { color: "#ff9800", width: 1, description: "+1.5R BE" });
output("trade_tp1", line, overlay, { color: "#089981", width: 1, description: "2R Prop TP" });
output("trade_tp2", line, overlay, { color: "#00e676", width: 2, description: "3R Swing TP" });

range("trade_entry", "trade_sl", { color: "rgba(242, 54, 69, 0.15)", edge_width: 0, legend: false, label: "SL Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });
range("trade_entry", "trade_tp1", { color: "rgba(0, 188, 212, 0.12)", edge_width: 0, legend: false, label: "2R Prop Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });
range("trade_tp1", "trade_tp2", { color: "rgba(0, 230, 118, 0.20)", edge_width: 0, legend: false, label: "2R-3R Swing Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("sig_long", shape, overlay, { color: "#00bcd4", shape_where: "is_long", description: "XAU V4 Flex Long (T1-T4)" });
output("sig_short", shape, overlay, { color: "#ab47bc", shape_where: "is_short", description: "XAU V4 Flex Short (T1-T4)" });
output("sig_t5_long", shape, overlay, { color: "#ff4081", shape_where: "is_t5_long", description: "XAU T5 Climax Long" });
output("sig_t5_short", shape, overlay, { color: "#e91e63", shape_where: "is_t5_short", description: "XAU T5 Climax Short" });

// --- Hidden Cloud Alert & Telemetry Gates ---
output("is_long", none, overlay, { description: "Alert gate: T1-T4 Long (1/0)" });
output("is_short", none, overlay, { description: "Alert gate: T1-T4 Short (1/0)" });
output("is_t5_long", none, overlay, { description: "Alert gate: T5 Climax Long (1/0)" });
output("is_t5_short", none, overlay, { description: "Alert gate: T5 Climax Short (1/0)" });
output("active_tier", none, overlay, { description: "Triggered tier (1..5, else 0)" });
output("bias_4h", none, overlay, { description: "Causal 4H EMA20/50 bias (+1/-1/0)" });
output("plan_state", none, overlay, { description: "0=IDLE, 1=WAIT, 2=IN_TRADE, 3=BE_ARMED, 4=IN_2R3R" });

// --- Proven Internal Strategy Constants ---
const VALID_BARS: i32 = 12;
const MSS_LEN: i32 = 6;
const FVG_WAIT_BARS: i32 = 2;
const SL_ATR_BUF: f64 = 0.15;
const MIN_SL_ATR: f64 = 0.60;
const MIN_SL_PCT: f64 = 0.25;
const MAX_SL_PCT: f64 = 1.50;
const IND_GUARD_R: f64 = 1.5;
const MSS_MIN_Q: f64 = 0.60;
const T5_CLIMAX_ATR: f64 = 1.8;
const T5_WICK_MIN: f64 = 0.40;

// --- Scalar Shift Registers (0 = current bar .. 20 = 20 bars ago) ---
let barCount: i32 = 0;
let prevO1: f64 = NaN;
let prevO2: f64 = NaN;
let prevC1: f64 = NaN;
let prevC2: f64 = NaN;

let h00: f64 = NaN; let h01: f64 = NaN; let h02: f64 = NaN; let h03: f64 = NaN; let h04: f64 = NaN;
let h05: f64 = NaN; let h06: f64 = NaN; let h07: f64 = NaN; let h08: f64 = NaN; let h09: f64 = NaN;
let h10: f64 = NaN; let h11: f64 = NaN; let h12: f64 = NaN; let h13: f64 = NaN; let h14: f64 = NaN;
let h15: f64 = NaN; let h16: f64 = NaN; let h17: f64 = NaN; let h18: f64 = NaN; let h19: f64 = NaN;
let h20: f64 = NaN;

let l00: f64 = NaN; let l01: f64 = NaN; let l02: f64 = NaN; let l03: f64 = NaN; let l04: f64 = NaN;
let l05: f64 = NaN; let l06: f64 = NaN; let l07: f64 = NaN; let l08: f64 = NaN; let l09: f64 = NaN;
let l10: f64 = NaN; let l11: f64 = NaN; let l12: f64 = NaN; let l13: f64 = NaN; let l14: f64 = NaN;
let l15: f64 = NaN; let l16: f64 = NaN; let l17: f64 = NaN; let l18: f64 = NaN; let l19: f64 = NaN;
let l20: f64 = NaN;

// --- Causal Wilder ATR(14) ---
let prevClose: f64 = NaN;
let atr14: f64 = NaN;
let atrWarmSum: f64 = 0.0;
let atrWarmCnt: i32 = 0;

// --- Causal 4H EMA20 / EMA50 ---
let curB4: i64 = -1;
let curH4Close: f64 = NaN;
let ema20_4h: f64 = NaN;
let ema50_4h: f64 = NaN;
let bias4h: i32 = 0;

// --- Causal NY Day, PDH / PDL & Intraday Extremes ---
let curNyDay: i64 = -1;
let accDayHi: f64 = NaN;
let accDayLo: f64 = NaN;
let pdh: f64 = NaN;
let pdl: f64 = NaN;

// --- Killzones: Asia, London, NY AM ---
let kzAsiaH: f64 = NaN;
let kzAsiaL: f64 = NaN;
let kzLdnH: f64 = NaN;
let kzLdnL: f64 = NaN;
let kzNyamH: f64 = NaN;
let kzNyamL: f64 = NaN;
let prevAsiaAct: bool = false;
let prevLdnAct: bool = false;
let prevNyamAct: bool = false;

// --- Demand / Supply OB Scalar Slots (up to 3 active per side) ---
let demT0: f64 = NaN; let demB0: f64 = NaN;
let demT1: f64 = NaN; let demB1: f64 = NaN;
let demT2: f64 = NaN; let demB2: f64 = NaN;
let supT0: f64 = NaN; let supB0: f64 = NaN;
let supT1: f64 = NaN; let supB1: f64 = NaN;
let supT2: f64 = NaN; let supB2: f64 = NaN;
let dsBullTapBar: i32 = -999;
let dsBearTapBar: i32 = -999;
let prevOutDemHi: f64 = NaN;
let prevOutDemLo: f64 = NaN;
let prevOutSupHi: f64 = NaN;
let prevOutSupLo: f64 = NaN;

// --- Sequential LQ Sweep + MSS + FVG State ---
let chkBullSwpBar: i32 = -999;
let chkBullShiftBar: i32 = -999;
let chkBullFvgBar: i32 = -999;
let chkBullSwpLo: f64 = NaN;
let chkBullFvgTop: f64 = NaN;
let chkBullPdhlSwp: bool = false;
let chkLastBullAlert: i32 = -999;

let chkBearSwpBar: i32 = -999;
let chkBearShiftBar: i32 = -999;
let chkBearFvgBar: i32 = -999;
let chkBearSwpHi: f64 = NaN;
let chkBearFvgBot: f64 = NaN;
let chkBearPdhlSwp: bool = false;
let chkLastBearAlert: i32 = -999;

// --- T5 Climax Sweep State ---
let clxBullSwpBar: i32 = -999;
let clxBullShiftBar: i32 = -999;
let clxBullFvgBar: i32 = -999;
let clxBullSwpLo: f64 = NaN;
let clxBullFvgTop: f64 = NaN;
let clxBullPdhl: bool = false;
let clxLastBullAlert: i32 = -999;

let clxBearSwpBar: i32 = -999;
let clxBearShiftBar: i32 = -999;
let clxBearFvgBar: i32 = -999;
let clxBearSwpHi: f64 = NaN;
let clxBearFvgBot: f64 = NaN;
let clxBearPdhl: bool = false;
let clxLastBearAlert: i32 = -999;

// --- Temporary Geometry Evaluation Output ---
let tmpEnt: f64 = NaN;
let tmpSl: f64 = NaN;
let tmpRisk: f64 = NaN;
let tmpSlPct: f64 = 999.0;
let tmpHasFg: bool = false;
let tmpIndOk: bool = false;
let tmpT3PdOk: bool = false;
let tmpPd50Ok: bool = false;
let tmpIsLim: bool = false;

// --- Active Trade Plan State ---
let planActive: bool = false;
let planDir: i32 = 0;
let planTier: i32 = 0;
let planFilled: bool = false;
let planBeHit: bool = false;
let planIsLim: bool = false;
let planStartBar: i32 = -999;
let planEntry: f64 = NaN;
let planSl: f64 = NaN;
let planBe: f64 = NaN;
let planTp1: f64 = NaN;
let planTp2: f64 = NaN;
let planStateCode: i32 = 0;

function maxF64(a: f64, b: f64): f64 {
    return a >= b ? a : b;
}

function minF64(a: f64, b: f64): f64 {
    return a <= b ? a : b;
}

function getH(k: i32): f64 {
    switch (k) {
        case 0: return h00;
        case 1: return h01;
        case 2: return h02;
        case 3: return h03;
        case 4: return h04;
        case 5: return h05;
        case 6: return h06;
        case 7: return h07;
        case 8: return h08;
        case 9: return h09;
        case 10: return h10;
        case 11: return h11;
        case 12: return h12;
        case 13: return h13;
        case 14: return h14;
        case 15: return h15;
        case 16: return h16;
        case 17: return h17;
        case 18: return h18;
        case 19: return h19;
        case 20: return h20;
        default: return NaN;
    }
}

function getL(k: i32): f64 {
    switch (k) {
        case 0: return l00;
        case 1: return l01;
        case 2: return l02;
        case 3: return l03;
        case 4: return l04;
        case 5: return l05;
        case 6: return l06;
        case 7: return l07;
        case 8: return l08;
        case 9: return l09;
        case 10: return l10;
        case 11: return l11;
        case 12: return l12;
        case 13: return l13;
        case 14: return l14;
        case 15: return l15;
        case 16: return l16;
        case 17: return l17;
        case 18: return l18;
        case 19: return l19;
        case 20: return l20;
        default: return NaN;
    }
}

function nyOffsetSec(tSec: i64): i64 {
    const days: i64 = tSec >= 0 ? (tSec / 86400) : ((tSec - 86399) / 86400);
    const secOfDay: i32 = i32(tSec - days * 86400);
    const z: i64 = days + 719468;
    const era: i64 = (z >= 0 ? z : z - 146096) / 146097;
    const doe: i64 = z - era * 146097;
    const yoe: i64 = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    const doy: i64 = doe - (365 * yoe + yoe / 4 - yoe / 100);
    const mp: i64 = (5 * doy + 2) / 153;
    const d: i32 = i32(doy - (153 * mp + 2) / 5 + 1);
    const m: i32 = i32(mp + (mp < 10 ? 3 : -9));

    if (m > 3 && m < 11) return -14400;
    if (m < 3 || m > 11) return -18000;

    const dow: i32 = i32(((days + 4) % 7 + 7) % 7);
    const dow1: i32 = ((dow - (d - 1)) % 7 + 7) % 7;
    const sun1: i32 = 1 + ((7 - dow1) % 7);

    if (m == 3) {
        const sun2: i32 = sun1 + 7;
        return (d > sun2 || (d == sun2 && secOfDay >= 25200)) ? -14400 : -18000;
    }
    return (d < sun1 || (d == sun1 && secOfDay < 21600)) ? -14400 : -18000;
}

function resetPlan(): void {
    planActive = false;
    planDir = 0;
    planTier = 0;
    planFilled = false;
    planBeHit = false;
    planIsLim = false;
    planStartBar = -999;
    planEntry = NaN;
    planSl = NaN;
    planBe = NaN;
    planTp1 = NaN;
    planTp2 = NaN;
    planStateCode = 0;
}

function addDemandZone(t: f64, b: f64): void {
    if (isNaN(t) || isNaN(b) || t <= b) return;
    if (isNaN(demT0)) {
        demT0 = t; demB0 = b;
    } else if (isNaN(demT1)) {
        demT1 = t; demB1 = b;
    } else if (isNaN(demT2)) {
        demT2 = t; demB2 = b;
    } else {
        demT0 = demT1; demB0 = demB1;
        demT1 = demT2; demB1 = demB2;
        demT2 = t;     demB2 = b;
    }
}

function addSupplyZone(t: f64, b: f64): void {
    if (isNaN(t) || isNaN(b) || t <= b) return;
    if (isNaN(supT0)) {
        supT0 = t; supB0 = b;
    } else if (isNaN(supT1)) {
        supT1 = t; supB1 = b;
    } else if (isNaN(supT2)) {
        supT2 = t; supB2 = b;
    } else {
        supT0 = supT1; supB0 = supB1;
        supT1 = supT2; supB1 = supB2;
        supT2 = t;     supB2 = b;
    }
}

function evalTradeGeom(
    dirVal: i32,
    hasFvg: bool,
    fvgTop: f64,
    fvgBot: f64,
    swpLim: f64,
    swpLoWin: f64,
    swpHiWin: f64,
    curPdh: f64,
    curPdl: f64,
    curDayHi: f64,
    curDayLo: f64,
    atrVal: f64,
    isPdhlSwp: bool,
    c0: f64
): void {
    const hasFvgPx: bool = hasFvg && (dirVal == 1 ? !isNaN(fvgTop) : !isNaN(fvgBot));
    const fvgEdge: f64 = dirVal == 1 ? (hasFvgPx ? minF64(fvgTop, c0) : c0) : (hasFvgPx ? maxF64(fvgBot, c0) : c0);
    const swpAnchor: f64 = dirVal == 1
        ? (!isNaN(swpLim) ? minF64(swpLim, swpLoWin) : swpLoWin)
        : (!isNaN(swpLim) ? maxF64(swpLim, swpHiWin) : swpHiWin);
    const rawSl: f64 = dirVal == 1 ? (swpAnchor - atrVal * SL_ATR_BUF) : (swpAnchor + atrVal * SL_ATR_BUF);

    let rawEntry: f64 = c0;
    let isLim: bool = false;
    if (hasFvgPx) {
        rawEntry = fvgEdge;
    } else {
        isLim = true;
        const ote50: f64 = 0.5 * (swpAnchor + c0);
        if (isPdhlSwp && dirVal == 1 && !isNaN(curPdl) && curPdl < c0 && curPdl > rawSl) {
            rawEntry = curPdl;
        } else if (isPdhlSwp && dirVal == -1 && !isNaN(curPdh) && curPdh > c0 && curPdh < rawSl) {
            rawEntry = curPdh;
        } else {
            rawEntry = ote50;
        }
    }

    const minDist: f64 = maxF64(atrVal * MIN_SL_ATR, rawEntry * (MIN_SL_PCT * 0.01));
    const rawDist: f64 = dirVal == 1 ? (rawEntry - rawSl) : (rawSl - rawEntry);
    const riskDist: f64 = maxF64(rawDist, minDist);
    const finalSl: f64 = dirVal == 1 ? (rawEntry - riskDist) : (rawEntry + riskDist);
    const slPct: f64 = rawEntry > 0.0 ? (riskDist / rawEntry) * 100.0 : 999.0;

    let indOk: bool = false;
    if (dirVal == 1) {
        indOk = isNaN(curPdl) || (!isNaN(curDayLo) && curDayLo <= curPdl) || finalSl <= curPdl || ((finalSl - curPdl) / riskDist) > IND_GUARD_R;
    } else {
        indOk = isNaN(curPdh) || (!isNaN(curDayHi) && curDayHi >= curPdh) || finalSl >= curPdh || ((curPdh - finalSl) / riskDist) > IND_GUARD_R;
    }

    const mid: f64 = (!isNaN(curPdh) && !isNaN(curPdl)) ? 0.5 * (curPdh + curPdl) : NaN;
    const pd50Ok: bool = isNaN(mid) || (dirVal == 1 ? rawEntry <= mid : rawEntry >= mid);

    tmpEnt = rawEntry;
    tmpSl = finalSl;
    tmpRisk = riskDist;
    tmpSlPct = slPct;
    tmpHasFg = hasFvgPx;
    tmpIndOk = indOk;
    tmpT3PdOk = pd50Ok;
    tmpPd50Ok = pd50Ok;
    tmpIsLim = isLim;
}

function evalT5Geom(
    dirVal: i32,
    hasFvg: bool,
    fvgEdgePx: f64,
    swpLim: f64,
    swpLoWin: f64,
    swpHiWin: f64,
    atrVal: f64,
    c0: f64
): void {
    const hasFvgPx: bool = hasFvg && !isNaN(fvgEdgePx);
    const swpAnchor: f64 = dirVal == 1
        ? (!isNaN(swpLim) ? minF64(swpLim, swpLoWin) : swpLoWin)
        : (!isNaN(swpLim) ? maxF64(swpLim, swpHiWin) : swpHiWin);
    const rawSl: f64 = dirVal == 1 ? (swpAnchor - atrVal * SL_ATR_BUF) : (swpAnchor + atrVal * SL_ATR_BUF);
    const rawEntry: f64 = c0; // V9.1 proven T5 MSS Close
    const minDist: f64 = maxF64(atrVal * MIN_SL_ATR, rawEntry * (MIN_SL_PCT * 0.01));
    const rawDist: f64 = dirVal == 1 ? (rawEntry - rawSl) : (rawSl - rawEntry);
    const riskDist: f64 = maxF64(rawDist, minDist);
    const finalSl: f64 = dirVal == 1 ? (rawEntry - riskDist) : (rawEntry + riskDist);
    const slPct: f64 = rawEntry > 0.0 ? (riskDist / rawEntry) * 100.0 : 999.0;

    tmpEnt = rawEntry;
    tmpSl = finalSl;
    tmpRisk = riskDist;
    tmpSlPct = slPct;
    tmpHasFg = hasFvgPx;
    tmpIndOk = true;
    tmpIsLim = false;
}

function resolveTier(
    htfStrict: bool,
    htfFlat: bool,
    sOk: bool,
    fvgOk: bool,
    indOk: bool,
    obOk: bool,
    t3PdOk: bool,
    pd50Ok: bool,
    barsMss: i32
): i32 {
    if (i32(p_show_t1()) == 1 && htfStrict && sOk && fvgOk && indOk && obOk) return 1;
    if (i32(p_show_t2()) == 1 && htfStrict && sOk && fvgOk && indOk) return 2;
    if (i32(p_show_t3()) == 1 && htfStrict && sOk && indOk && !fvgOk && t3PdOk && barsMss >= FVG_WAIT_BARS) return 3;
    if (i32(p_show_t4()) == 1 && htfFlat && sOk && indOk && pd50Ok && (fvgOk || barsMss >= FVG_WAIT_BARS)) return 4;
    return 0;
}

function onStart(): void {
    barCount = 0;
    prevO1 = NaN; prevO2 = NaN; prevC1 = NaN; prevC2 = NaN;

    h00 = NaN; h01 = NaN; h02 = NaN; h03 = NaN; h04 = NaN;
    h05 = NaN; h06 = NaN; h07 = NaN; h08 = NaN; h09 = NaN;
    h10 = NaN; h11 = NaN; h12 = NaN; h13 = NaN; h14 = NaN;
    h15 = NaN; h16 = NaN; h17 = NaN; h18 = NaN; h19 = NaN;
    h20 = NaN;

    l00 = NaN; l01 = NaN; l02 = NaN; l03 = NaN; l04 = NaN;
    l05 = NaN; l06 = NaN; l07 = NaN; l08 = NaN; l09 = NaN;
    l10 = NaN; l11 = NaN; l12 = NaN; l13 = NaN; l14 = NaN;
    l15 = NaN; l16 = NaN; l17 = NaN; l18 = NaN; l19 = NaN;
    l20 = NaN;

    prevClose = NaN;
    atr14 = NaN;
    atrWarmSum = 0.0;
    atrWarmCnt = 0;

    curB4 = -1;
    curH4Close = NaN;
    ema20_4h = NaN;
    ema50_4h = NaN;
    bias4h = 0;

    curNyDay = -1;
    accDayHi = NaN;
    accDayLo = NaN;
    pdh = NaN;
    pdl = NaN;

    kzAsiaH = NaN; kzAsiaL = NaN;
    kzLdnH = NaN;  kzLdnL = NaN;
    kzNyamH = NaN; kzNyamL = NaN;
    prevAsiaAct = false;
    prevLdnAct = false;
    prevNyamAct = false;

    demT0 = NaN; demB0 = NaN;
    demT1 = NaN; demB1 = NaN;
    demT2 = NaN; demB2 = NaN;
    supT0 = NaN; supB0 = NaN;
    supT1 = NaN; supB1 = NaN;
    supT2 = NaN; supB2 = NaN;
    dsBullTapBar = -999;
    dsBearTapBar = -999;
    prevOutDemHi = NaN; prevOutDemLo = NaN;
    prevOutSupHi = NaN; prevOutSupLo = NaN;

    chkBullSwpBar = -999; chkBullShiftBar = -999; chkBullFvgBar = -999;
    chkBullSwpLo = NaN; chkBullFvgTop = NaN; chkBullPdhlSwp = false; chkLastBullAlert = -999;
    chkBearSwpBar = -999; chkBearShiftBar = -999; chkBearFvgBar = -999;
    chkBearSwpHi = NaN; chkBearFvgBot = NaN; chkBearPdhlSwp = false; chkLastBearAlert = -999;

    clxBullSwpBar = -999; clxBullShiftBar = -999; clxBullFvgBar = -999;
    clxBullSwpLo = NaN; clxBullFvgTop = NaN; clxBullPdhl = false; clxLastBullAlert = -999;
    clxBearSwpBar = -999; clxBearShiftBar = -999; clxBearFvgBar = -999;
    clxBearSwpHi = NaN; clxBearFvgBot = NaN; clxBearPdhl = false; clxLastBearAlert = -999;

    resetPlan();
}

function onBar(): void {
    const o0: f64 = bar.open();
    const h0: f64 = bar.high();
    const l0: f64 = bar.low();
    const c0: f64 = bar.close();
    const tSec: i64 = i64(bar.time());

    const o1: f64 = prevO1;
    const o2: f64 = prevO2;
    const c1: f64 = prevC1;
    const c2: f64 = prevC2;

    // 1. Shift scalar history registers (0=current, 1=[1], 2=[2], ...)
    h20 = h19; h19 = h18; h18 = h17; h17 = h16; h16 = h15;
    h15 = h14; h14 = h13; h13 = h12; h12 = h11; h11 = h10;
    h10 = h09; h09 = h08; h08 = h07; h07 = h06; h06 = h05;
    h05 = h04; h04 = h03; h03 = h02; h02 = h01; h01 = h00;
    h00 = h0;

    l20 = l19; l19 = l18; l18 = l17; l17 = l16; l16 = l15;
    l15 = l14; l14 = l13; l13 = l12; l12 = l11; l11 = l10;
    l10 = l09; l09 = l08; l08 = l07; l07 = l06; l06 = l05;
    l05 = l04; l04 = l03; l03 = l02; l02 = l01; l01 = l00;
    l00 = l0;

    prevO2 = prevO1;
    prevO1 = o0;
    prevC2 = prevC1;
    prevC1 = c0;

    const barIdx: i32 = barCount;
    barCount += 1;

    // 2. Causal Wilder ATR(14)
    let tr: f64 = h0 - l0;
    if (!isNaN(prevClose)) {
        tr = maxF64(tr, maxF64(Math.abs(h0 - prevClose), Math.abs(l0 - prevClose)));
    }
    prevClose = c0;
    if (atrWarmCnt < 14) {
        atrWarmSum += tr;
        atrWarmCnt += 1;
        if (atrWarmCnt == 14) atr14 = atrWarmSum / 14.0;
    } else {
        atr14 = (atr14 * 13.0 + tr) / 14.0;
    }
    const safeAtr: f64 = maxF64(!isNaN(atr14) ? atr14 : (h0 - l0), 1e-6);

    // 3. Causal 4H EMA20 / EMA50
    const b4: i64 = tSec >= 0 ? (tSec / 14400) : ((tSec - 14399) / 14400);
    if (curB4 != -1 && b4 != curB4 && !isNaN(curH4Close)) {
        const a20: f64 = 2.0 / 21.0;
        const a50: f64 = 2.0 / 51.0;
        ema20_4h = isNaN(ema20_4h) ? curH4Close : (a20 * curH4Close + (1.0 - a20) * ema20_4h);
        ema50_4h = isNaN(ema50_4h) ? curH4Close : (a50 * curH4Close + (1.0 - a50) * ema50_4h);
        if (ema20_4h > ema50_4h && curH4Close > ema50_4h) {
            bias4h = 1;
        } else if (ema20_4h < ema50_4h && curH4Close < ema50_4h) {
            bias4h = -1;
        } else {
            bias4h = 0;
        }
    }
    curB4 = b4;
    curH4Close = c0;

    // 4. NY Time (Auto US DST) & Daily PDH / PDL Rollover
    const nyOff: i64 = nyOffsetSec(tSec);
    const nySec: i64 = tSec + nyOff;
    const nyDay: i64 = nySec >= 0 ? (nySec / 86400) : ((nySec - 86399) / 86400);
    const nyMin: i32 = i32((nySec - nyDay * 86400) / 60);
    const nyDow: i32 = i32(((nyDay + 4) % 7 + 7) % 7);
    const isWkday: bool = nyDow != 0 && nyDow != 6;
    const isNewNyDay: bool = curNyDay != -1 && nyDay != curNyDay;

    if (isNewNyDay) {
        pdh = accDayHi;
        pdl = accDayLo;
        accDayHi = h0;
        accDayLo = l0;
    } else {
        accDayHi = isNaN(accDayHi) ? h0 : maxF64(accDayHi, h0);
        accDayLo = isNaN(accDayLo) ? l0 : minF64(accDayLo, l0);
    }
    curNyDay = nyDay;

    // 5. Killzones (always tracked internally for sweep pools)
    const tAsia: bool = nyMin >= 1200;
    const tLdn: bool = nyMin >= 120 && nyMin < 300;
    const tNyam: bool = nyMin >= 510 && nyMin < 690;
    const nyWin: bool = nyMin >= 510 && nyMin < 780;
    const ldnWin: bool = tLdn;

    if (tAsia) {
        if (!prevAsiaAct) { kzAsiaH = h0; kzAsiaL = l0; }
        else { kzAsiaH = isNaN(kzAsiaH) ? h0 : maxF64(kzAsiaH, h0); kzAsiaL = isNaN(kzAsiaL) ? l0 : minF64(kzAsiaL, l0); }
    }
    if (tLdn) {
        if (!prevLdnAct) { kzLdnH = h0; kzLdnL = l0; }
        else { kzLdnH = isNaN(kzLdnH) ? h0 : maxF64(kzLdnH, h0); kzLdnL = isNaN(kzLdnL) ? l0 : minF64(kzLdnL, l0); }
    }
    if (tNyam) {
        if (!prevNyamAct) { kzNyamH = h0; kzNyamL = l0; }
        else { kzNyamH = isNaN(kzNyamH) ? h0 : maxF64(kzNyamH, h0); kzNyamL = isNaN(kzNyamL) ? l0 : minF64(kzNyamL, l0); }
    }
    prevAsiaAct = tAsia;
    prevLdnAct = tLdn;
    prevNyamAct = tNyam;

    // 6. Demand / Supply OB Tracking (always tracked internally for T1 confluence)
    if (barIdx >= 9) {
        let dsSwgHi: f64 = -1e18;
        let dsSwgLo: f64 = 1e18;
        for (let k: i32 = 1; k <= 6; k++) {
            const hk: f64 = getH(k);
            const lk: f64 = getL(k);
            if (!isNaN(hk) && hk > dsSwgHi) dsSwgHi = hk;
            if (!isNaN(lk) && lk < dsSwgLo) dsSwgLo = lk;
        }
        if (c0 > dsSwgHi && (c0 - o0) >= safeAtr * 0.70) {
            if (!isNaN(c1) && c1 < o1) addDemandZone(h01, l01);
            else if (!isNaN(c2) && c2 < o2) addDemandZone(h02, l02);
        }
        if (c0 < dsSwgLo && (o0 - c0) >= safeAtr * 0.70) {
            if (!isNaN(c1) && c1 > o1) addSupplyZone(h01, l01);
            else if (!isNaN(c2) && c2 > o2) addSupplyZone(h02, l02);
        }
    }

    let latDemHi: f64 = NaN;
    let latDemLo: f64 = NaN;
    if (!isNaN(demT0)) {
        if (c0 < demB0) { demT0 = NaN; demB0 = NaN; }
        else { if (l0 <= demT0 && h0 >= demB0) dsBullTapBar = barIdx; latDemHi = demT0; latDemLo = demB0; }
    }
    if (!isNaN(demT1)) {
        if (c0 < demB1) { demT1 = NaN; demB1 = NaN; }
        else { if (l0 <= demT1 && h0 >= demB1) dsBullTapBar = barIdx; latDemHi = demT1; latDemLo = demB1; }
    }
    if (!isNaN(demT2)) {
        if (c0 < demB2) { demT2 = NaN; demB2 = NaN; }
        else { if (l0 <= demT2 && h0 >= demB2) dsBullTapBar = barIdx; latDemHi = demT2; latDemLo = demB2; }
    }

    let latSupHi: f64 = NaN;
    let latSupLo: f64 = NaN;
    if (!isNaN(supT0)) {
        if (c0 > supT0) { supT0 = NaN; supB0 = NaN; }
        else { if (l0 <= supT0 && h0 >= supB0) dsBearTapBar = barIdx; latSupHi = supT0; latSupLo = supB0; }
    }
    if (!isNaN(supT1)) {
        if (c0 > supT1) { supT1 = NaN; supB1 = NaN; }
        else { if (l0 <= supT1 && h0 >= supB1) dsBearTapBar = barIdx; latSupHi = supT1; latSupLo = supB1; }
    }
    if (!isNaN(supT2)) {
        if (c0 > supT2) { supT2 = NaN; supB2 = NaN; }
        else { if (l0 <= supT2 && h0 >= supB2) dsBearTapBar = barIdx; latSupHi = supT2; latSupLo = supB2; }
    }

    // 7. Sequential LQ Sweep + MSS + FVG + T5 Climax State
    const slLookback: i32 = i32(p_sl_lookback());

    let mssHi: f64 = -1e18;
    let mssLo: f64 = 1e18;
    for (let k: i32 = 1; k <= MSS_LEN; k++) {
        const hk: f64 = getH(k);
        const lk: f64 = getL(k);
        if (!isNaN(hk) && hk > mssHi) mssHi = hk;
        if (!isNaN(lk) && lk < mssLo) mssLo = lk;
    }

    let planTightLo: f64 = 1e18;
    let planTightHi: f64 = -1e18;
    for (let k: i32 = 0; k < slLookback; k++) {
        const hk: f64 = getH(k);
        const lk: f64 = getL(k);
        if (!isNaN(hk) && hk > planTightHi) planTightHi = hk;
        if (!isNaN(lk) && lk < planTightLo) planTightLo = lk;
    }

    let planSwpLo: f64 = 1e18;
    let planSwpHi: f64 = -1e18;
    for (let k: i32 = 0; k < VALID_BARS; k++) {
        const hk: f64 = getH(k);
        const lk: f64 = getL(k);
        if (!isNaN(hk) && hk > planSwpHi) planSwpHi = hk;
        if (!isNaN(lk) && lk < planSwpLo) planSwpLo = lk;
    }

    const bullPdhlHit: bool = !isNaN(pdl) && l0 < pdl && c0 > pdl;
    const bearPdhlHit: bool = !isNaN(pdh) && h0 > pdh && c0 < pdh;

    const swpPoolBull: bool =
        (!tAsia && !isNaN(kzAsiaL) && l0 < kzAsiaL && c0 > kzAsiaL) ||
        (!tLdn && !isNaN(kzLdnL) && l0 < kzLdnL && c0 > kzLdnL) ||
        (!tNyam && !isNaN(kzNyamL) && l0 < kzNyamL && c0 > kzNyamL) ||
        bullPdhlHit;
    const swpPoolBear: bool =
        (!tAsia && !isNaN(kzAsiaH) && h0 > kzAsiaH && c0 < kzAsiaH) ||
        (!tLdn && !isNaN(kzLdnH) && h0 > kzLdnH && c0 < kzLdnH) ||
        (!tNyam && !isNaN(kzNyamH) && h0 > kzNyamH && c0 < kzNyamH) ||
        bearPdhlHit;

    if (c0 > o0 && (c0 - o0) >= safeAtr * 0.25 && swpPoolBull) {
        chkBullSwpBar = barIdx;
        chkBullShiftBar = -999;
        chkBullFvgBar = -999;
        chkBullPdhlSwp = bullPdhlHit;
        chkBullSwpLo = l0;
        chkBullFvgTop = NaN;
    }
    if (c0 < o0 && (o0 - c0) >= safeAtr * 0.25 && swpPoolBear) {
        chkBearSwpBar = barIdx;
        chkBearShiftBar = -999;
        chkBearFvgBar = -999;
        chkBearPdhlSwp = bearPdhlHit;
        chkBearSwpHi = h0;
        chkBearFvgBot = NaN;
    }

    const barRng: f64 = maxF64(h0 - l0, 1e-6);
    const bullMssQual: bool = ((c0 - l0) / barRng) >= MSS_MIN_Q;
    const bearMssQual: bool = ((h0 - c0) / barRng) >= MSS_MIN_Q;

    if (barIdx >= MSS_LEN + 2) {
        if ((barIdx - chkBullSwpBar) <= VALID_BARS && chkBullShiftBar < chkBullSwpBar && c0 > o0 && (c0 - o0) >= safeAtr * 0.35 && c0 > mssHi && bullMssQual) {
            chkBullShiftBar = barIdx;
        }
        if ((barIdx - chkBearSwpBar) <= VALID_BARS && chkBearShiftBar < chkBearSwpBar && c0 < o0 && (o0 - c0) >= safeAtr * 0.35 && c0 < mssLo && bearMssQual) {
            chkBearShiftBar = barIdx;
        }
    }

    if (barIdx >= 3) {
        if ((barIdx - chkBullSwpBar) <= VALID_BARS && c0 > o0 && !isNaN(h02) && (l0 - h02) >= safeAtr * 0.30) {
            chkBullFvgBar = barIdx;
            chkBullFvgTop = l0;
        }
        if ((barIdx - chkBearSwpBar) <= VALID_BARS && c0 < o0 && !isNaN(l02) && (l02 - h0) >= safeAtr * 0.30) {
            chkBearFvgBar = barIdx;
            chkBearFvgBot = h0;
        }
    }

    // T5 High-Volume Climax Rejection Sweep
    const bullWickR: f64 = (minF64(o0, c0) - l0) / barRng;
    const bearWickR: f64 = (h0 - maxF64(o0, c0)) / barRng;
    const isClxRng: bool = (h0 - l0) >= safeAtr * T5_CLIMAX_ATR;

    if (isClxRng && swpPoolBull && bullWickR >= T5_WICK_MIN) {
        clxBullSwpBar = barIdx;
        clxBullShiftBar = -999;
        clxBullFvgBar = -999;
        clxBullSwpLo = l0;
        clxBullFvgTop = NaN;
        clxBullPdhl = bullPdhlHit;
    }
    if (isClxRng && swpPoolBear && bearWickR >= T5_WICK_MIN) {
        clxBearSwpBar = barIdx;
        clxBearShiftBar = -999;
        clxBearFvgBar = -999;
        clxBearSwpHi = h0;
        clxBearFvgBot = NaN;
        clxBearPdhl = bearPdhlHit;
    }
    if ((barIdx - clxBullSwpBar) <= VALID_BARS) {
        if (barIdx >= MSS_LEN + 2 && clxBullShiftBar < clxBullSwpBar && c0 > o0 && (c0 - o0) >= safeAtr * 0.35 && c0 > mssHi && bullMssQual) {
            clxBullShiftBar = barIdx;
        }
        if (barIdx >= 3 && c0 > o0 && !isNaN(h02) && (l0 - h02) >= safeAtr * 0.30) {
            clxBullFvgBar = barIdx;
            clxBullFvgTop = l0;
        }
    }
    if ((barIdx - clxBearSwpBar) <= VALID_BARS) {
        if (barIdx >= MSS_LEN + 2 && clxBearShiftBar < clxBearSwpBar && c0 < o0 && (o0 - c0) >= safeAtr * 0.35 && c0 < mssLo && bearMssQual) {
            clxBearShiftBar = barIdx;
        }
        if (barIdx >= 3 && c0 < o0 && !isNaN(l02) && (l02 - h0) >= safeAtr * 0.30) {
            clxBearFvgBar = barIdx;
            clxBearFvgBot = h0;
        }
    }

    // 8. Manage Active Trade Plan Lifecycle before Evaluating New Candidate
    const beRr: f64 = p_be_rr();
    const useBe: bool = beRr > 0.0;
    if (planActive && barIdx > planStartBar) {
        let freezeNow: bool = false;
        if (!planFilled) {
            const touchedE: bool = (planDir == 1 && l0 <= planEntry && h0 >= planEntry) || (planDir == -1 && h0 >= planEntry && l0 <= planEntry);
            const hitSlPre: bool = (planDir == 1 && l0 <= planSl) || (planDir == -1 && h0 >= planSl);
            const hitTpPre: bool = (planDir == 1 && h0 >= planTp1) || (planDir == -1 && l0 <= planTp1);
            if (touchedE) {
                planFilled = true;
                planStateCode = 2;
                if (hitSlPre) freezeNow = true;
            } else if (hitSlPre || hitTpPre || (planIsLim && (barIdx - planStartBar) >= 8)) {
                freezeNow = true;
            }
        } else {
            const effSl: f64 = (useBe && planBeHit) ? planEntry : planSl;
            if ((planDir == 1 && l0 <= effSl) || (planDir == -1 && h0 >= effSl)) {
                freezeNow = true;
            } else if ((planDir == 1 && h0 >= planTp2) || (planDir == -1 && l0 <= planTp2)) {
                freezeNow = true;
            } else if ((planDir == 1 && h0 >= planTp1) || (planDir == -1 && l0 <= planTp1)) {
                planBeHit = true;
                planStateCode = 4;
            } else if (useBe && !planBeHit && ((planDir == 1 && h0 >= planBe) || (planDir == -1 && l0 <= planBe))) {
                planBeHit = true;
                planStateCode = 3;
            }
        }
        if (freezeNow) {
            resetPlan();
        }
    }

    // 9. Priority Candidate Resolution (T1..T4 -> T5)
    const smode: i32 = i32(p_sess_mode());
    const sessOk: bool = smode == 1 ? (isWkday && nyWin) : smode == 0 ? (isWkday && (nyWin || ldnWin)) : isWkday;

    const bullC1: bool = bias4h == 1;
    const bearC1: bool = bias4h == -1;
    const bullC3: bool = (barIdx - chkBullSwpBar) <= VALID_BARS;
    const bearC3: bool = (barIdx - chkBearSwpBar) <= VALID_BARS;
    const bullC5: bool = bullC3 && chkBullShiftBar >= chkBullSwpBar;
    const bearC5: bool = bearC3 && chkBearShiftBar >= chkBearSwpBar;
    const bullC6: bool = bullC3 && chkBullFvgBar >= chkBullSwpBar;
    const bearC6: bool = bearC3 && chkBearFvgBar >= chkBearSwpBar;
    const bullObConfl: bool = (barIdx - dsBullTapBar) <= (VALID_BARS * 2);
    const bearObConfl: bool = (barIdx - dsBearTapBar) <= (VALID_BARS * 2);

    const oppBearClx: bool = (barIdx - clxBearSwpBar) <= 6;
    const oppBullClx: bool = (barIdx - clxBullSwpBar) <= 6;

    let candDir: i32 = 0;
    let candTier: i32 = 0;
    let candEnt: f64 = NaN;
    let candSl: f64 = NaN;
    let candRisk: f64 = NaN;
    let candHasFg: bool = false;
    let candIsLim: bool = false;

    if (!oppBearClx && bullC3 && bullC5 && chkBullSwpBar != chkLastBullAlert && barIdx >= slLookback) {
        const fbBot: f64 = !isNaN(h02) ? h02 : chkBullSwpLo;
        evalTradeGeom(1, bullC6, chkBullFvgTop, fbBot, chkBullSwpLo, planTightLo, planTightHi, pdh, pdl, accDayHi, accDayLo, safeAtr, chkBullPdhlSwp, c0);
        if (tmpSlPct <= MAX_SL_PCT) {
            const tr: i32 = resolveTier(bullC1, bias4h == 0, sessOk, tmpHasFg, tmpIndOk, bullObConfl, tmpT3PdOk, tmpPd50Ok, barIdx - chkBullShiftBar);
            if (tr > 0) {
                candDir = 1; candTier = tr; candEnt = tmpEnt; candSl = tmpSl;
                candRisk = tmpRisk; candHasFg = tmpHasFg; candIsLim = tmpIsLim;
            }
        }
    }

    if (candTier == 0 && !oppBullClx && bearC3 && bearC5 && chkBearSwpBar != chkLastBearAlert && barIdx >= slLookback) {
        const fsTop: f64 = !isNaN(l02) ? l02 : chkBearSwpHi;
        evalTradeGeom(-1, bearC6, fsTop, chkBearFvgBot, chkBearSwpHi, planTightLo, planTightHi, pdh, pdl, accDayHi, accDayLo, safeAtr, chkBearPdhlSwp, c0);
        if (tmpSlPct <= MAX_SL_PCT) {
            const trS: i32 = resolveTier(bearC1, bias4h == 0, sessOk, tmpHasFg, tmpIndOk, bearObConfl, tmpT3PdOk, tmpPd50Ok, barIdx - chkBearShiftBar);
            if (trS > 0) {
                candDir = -1; candTier = trS; candEnt = tmpEnt; candSl = tmpSl;
                candRisk = tmpRisk; candHasFg = tmpHasFg; candIsLim = tmpIsLim;
            }
        }
    }

    const t5Enabled: bool = i32(p_show_t5()) == 1;
    const t5MaxSl: f64 = 2.0;
    const clxBearReady: bool = t5Enabled && sessOk && (barIdx - clxBearSwpBar) <= VALID_BARS && clxBearShiftBar >= clxBearSwpBar && clxBearSwpBar != clxLastBearAlert;
    const clxBullReady: bool = t5Enabled && sessOk && (barIdx - clxBullSwpBar) <= VALID_BARS && clxBullShiftBar >= clxBullSwpBar && clxBullSwpBar != clxLastBullAlert;

    if (candTier == 0 && clxBearReady && barIdx >= VALID_BARS) {
        const cHasFgS: bool = clxBearFvgBar >= clxBearSwpBar && !isNaN(clxBearFvgBot);
        evalT5Geom(-1, cHasFgS, clxBearFvgBot, clxBearSwpHi, planSwpLo, planSwpHi, safeAtr, c0);
        if (tmpSlPct <= t5MaxSl) {
            candDir = -1; candTier = 5; candEnt = tmpEnt; candSl = tmpSl;
            candRisk = tmpRisk; candHasFg = tmpHasFg; candIsLim = tmpIsLim;
        }
    }

    if (candTier == 0 && clxBullReady && barIdx >= VALID_BARS) {
        const cHasFgB: bool = clxBullFvgBar >= clxBullSwpBar && !isNaN(clxBullFvgTop);
        evalT5Geom(1, cHasFgB, clxBullFvgTop, clxBullSwpLo, planSwpLo, planSwpHi, safeAtr, c0);
        if (tmpSlPct <= t5MaxSl) {
            candDir = 1; candTier = 5; candEnt = tmpEnt; candSl = tmpSl;
            candRisk = tmpRisk; candHasFg = tmpHasFg; candIsLim = tmpIsLim;
        }
    }

    let outLongGate: f64 = 0.0;
    let outShortGate: f64 = 0.0;
    let outT5LongGate: f64 = 0.0;
    let outT5ShortGate: f64 = 0.0;
    let outLongShapeY: f64 = NaN;
    let outShortShapeY: f64 = NaN;
    let outT5LongY: f64 = NaN;
    let outT5ShortY: f64 = NaN;

    if (candTier > 0) {
        if (candTier == 5) {
            if (candDir == 1) {
                clxLastBullAlert = clxBullSwpBar;
                outT5LongGate = 1.0;
                outT5LongY = l0 - 0.35 * safeAtr;
            } else {
                clxLastBearAlert = clxBearSwpBar;
                outT5ShortGate = 1.0;
                outT5ShortY = h0 + 0.35 * safeAtr;
            }
        } else {
            if (candDir == 1) {
                chkLastBullAlert = chkBullSwpBar;
                outLongGate = 1.0;
                outLongShapeY = l0 - 0.30 * safeAtr;
            } else {
                chkLastBearAlert = chkBearSwpBar;
                outShortGate = 1.0;
                outShortShapeY = h0 + 0.30 * safeAtr;
            }
        }

        const tp1Rr: f64 = p_tp1_rr();
        const tp2Rr: f64 = p_tp2_rr();
        const immFill: bool = candIsLim ? false : (candTier == 5 || !candHasFg || (candDir == 1 ? l0 <= candEnt : h0 >= candEnt));

        planActive = true;
        planDir = candDir;
        planTier = candTier;
        planFilled = immFill;
        planBeHit = false;
        planIsLim = candIsLim;
        planStartBar = barIdx;
        planEntry = candEnt;
        planSl = candSl;
        planBe = useBe ? (candDir == 1 ? (candEnt + candRisk * beRr) : (candEnt - candRisk * beRr)) : NaN;
        planTp1 = candDir == 1 ? (candEnt + candRisk * tp1Rr) : (candEnt - candRisk * tp1Rr);
        planTp2 = candDir == 1 ? (candEnt + candRisk * tp2Rr) : (candEnt - candRisk * tp2Rr);
        planStateCode = immFill ? 2 : 1;
    }

    // 10. Clean Visual Outputs (1-bar NaN breaks prevent vertical stair-step cliffs)
    const showPdhl: bool = i32(p_show_pdhl()) == 1;
    const showSess: bool = i32(p_show_sessions()) == 1;
    const showDs: bool = i32(p_show_ds_zones()) == 1;

    out_pdh((showPdhl && !isNewNyDay) ? pdh : NaN);
    out_pdl((showPdhl && !isNewNyDay) ? pdl : NaN);

    out_asia_hi((showSess && !isNewNyDay && !tAsia) ? kzAsiaH : NaN);
    out_asia_lo((showSess && !isNewNyDay && !tAsia) ? kzAsiaL : NaN);
    out_lon_hi((showSess && !isNewNyDay && !tLdn) ? kzLdnH : NaN);
    out_lon_lo((showSess && !isNewNyDay && !tLdn) ? kzLdnL : NaN);

    const demChanged: bool = latDemHi != prevOutDemHi || latDemLo != prevOutDemLo;
    const supChanged: bool = latSupHi != prevOutSupHi || latSupLo != prevOutSupLo;
    prevOutDemHi = latDemHi; prevOutDemLo = latDemLo;
    prevOutSupHi = latSupHi; prevOutSupLo = latSupLo;

    out_dem_hi((showDs && !demChanged) ? latDemHi : NaN);
    out_dem_lo((showDs && !demChanged) ? latDemLo : NaN);
    out_sup_hi((showDs && !supChanged) ? latSupHi : NaN);
    out_sup_lo((showDs && !supChanged) ? latSupLo : NaN);

    out_trade_entry(planActive ? planEntry : NaN);
    out_trade_sl(planActive ? planSl : NaN);
    out_trade_be((planActive && useBe) ? planBe : NaN);
    out_trade_tp1(planActive ? planTp1 : NaN);
    out_trade_tp2(planActive ? planTp2 : NaN);

    out_sig_long(outLongShapeY);
    out_sig_short(outShortShapeY);
    out_sig_t5_long(outT5LongY);
    out_sig_t5_short(outT5ShortY);

    out_is_long(outLongGate);
    out_is_short(outShortGate);
    out_is_t5_long(outT5LongGate);
    out_is_t5_short(outT5ShortGate);
    out_active_tier(f64(candTier));
    out_bias_4h(f64(bias4h));
    out_plan_state(f64(planStateCode));
}
