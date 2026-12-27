//@lang=wrun-ts
// Tarih / Saat: 2026-12-13 02:50 (+03:00)
// SMC & ICT NQ / USTEC / SPX Cash Open ORB Pro [V1] for OpenMarket (openmarket.xyz)
// Clean TradingView-parity port of SMC_NQ_SPX_ORB_Pro_V1.pine (V9.0 Quantitative Research):
//   - 100% scalar per-bar state (instant scroll-back, zero StaticArray) + Auto US DST (America/New_York)
//   - NOTE: Cross-symbol NQ <-> SPX SMT divergence is TradingView-only (wrun-ts runs on a single symbol stream);
//     the V9.0 ORB15/ORB30 + M1a Q60 + Retest Limit + Causal 4H + 16:00 NY EOD engine is ported 1:1.
//   - Clean visual mode: ORB Box + Trade Plan bands (Entry / SL / 1.5R ECN / 2.0R Fut) + clean PDH/PDL

// --- Streamlined User Parameters (10 essential controls) ---
param("orb_mode", 0, { min: 0, max: 1, description: "ORB Window: 0=ORB15 (09:30-09:45 NY), 1=ORB30 (09:30-10:00 NY)" });
param("entry_mode", 1, { min: 0, max: 1, description: "Entry: 1=Retest Limit (ORB/FVG), 0=Break Close" });
param("use_htf", 1, { min: 0, max: 1, description: "1=Causal 4H No-Counter filter" });
param("use_m1a", 1, { min: 0, max: 1, description: "1=M1a breakout close quality (>=0.60)" });

param("tp1_rr", 1.5, { min: 1.0, max: 4.0, description: "ECN TP1 (R) — V9.0 $7/lot leader" });
param("tp2_rr", 2.0, { min: 1.25, max: 6.0, description: "Futures TP2 (R) — V9.0 5/5yr positive" });
param("be_rr", 0.0, { min: 0.0, max: 2.5, description: "Breakeven Trigger R (0=OFF, 1.0=+1.0R)" });
param("eod_close", 1, { min: 0, max: 1, description: "1=Forced EOD close at 16:00 NY" });

param("show_orb_box", 1, { min: 0, max: 1, description: "1=Show ORB Range Band (09:30-12:00 NY)" });
param("show_pdhl", 1, { min: 0, max: 1, description: "1=Show PDH / PDL" });

// --- Clean Overlay Outputs ---
output("pdh", line, overlay, { color: "#9598a1", width: 1, description: "Previous Day High (PDH)" });
output("pdl", line, overlay, { color: "#9598a1", width: 1, description: "Previous Day Low (PDL)" });

output("orb_hi", line, overlay, { color: "#2962ff", width: 1, description: "Daily ORB High" });
output("orb_lo", line, overlay, { color: "#2962ff", width: 1, description: "Daily ORB Low" });
range("orb_hi", "orb_lo", { color: "rgba(41, 98, 255, 0.12)", edge_width: 0, legend: false, label: "Daily ORB Range", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("trade_entry", line, overlay, { color: "#00bcd4", width: 2, description: "ORB Trade Entry" });
output("trade_sl", line, overlay, { color: "#f23645", width: 2, description: "ORB Stop-Loss" });
output("trade_be", line, overlay, { color: "#ff9800", width: 1, description: "ORB BE Trigger" });
output("trade_tp1", line, overlay, { color: "#2962ff", width: 1, description: "ORB 1.5R ECN TP" });
output("trade_tp2", line, overlay, { color: "#00e676", width: 2, description: "ORB 2.0R Fut TP" });

range("trade_entry", "trade_sl", { color: "rgba(242, 54, 69, 0.15)", edge_width: 0, legend: false, label: "ORB Risk Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });
range("trade_entry", "trade_tp1", { color: "rgba(41, 98, 255, 0.12)", edge_width: 0, legend: false, label: "ORB 1.5R ECN Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });
range("trade_tp1", "trade_tp2", { color: "rgba(0, 230, 118, 0.20)", edge_width: 0, legend: false, label: "ORB 2.0R Fut Zone", show_price_display: false, omit_if_empty: true, behind_candles: true });

output("sig_orb_long", shape, overlay, { color: "#00bcd4", shape_where: "is_orb_long", description: "NQ/SPX ORB Long" });
output("sig_orb_short", shape, overlay, { color: "#ab47bc", shape_where: "is_orb_short", description: "NQ/SPX ORB Short" });

// --- Hidden Cloud Alert & Telemetry Gates ---
output("is_orb_long", none, overlay, { description: "Alert gate: ORB Long confirmed (1/0)" });
output("is_orb_short", none, overlay, { description: "Alert gate: ORB Short confirmed (1/0)" });
output("bias_4h", none, overlay, { description: "Causal 4H EMA20/50 bias (+1/-1/0)" });
output("plan_state", none, overlay, { description: "0=IDLE, 1=WAIT_RETEST, 2=IN_TRADE, 3=BE_ARMED, 4=TP1_HIT" });

// --- Proven Internal Constants (V9.0) ---
const ORB_TRD_END_HM: i32 = 720; // 12:00 NY
const MIN_Q: f64 = 0.60;
const MIN_SL_ATR: f64 = 1.0;
const MIN_SL_PCT: f64 = 0.35;
const MAX_SL_PCT: f64 = 1.50;

// --- Scalar Shift Registers ---
let barCount: i32 = 0;
let prevH1: f64 = NaN;
let prevH2: f64 = NaN;
let prevL1: f64 = NaN;
let prevL2: f64 = NaN;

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

// --- Causal NY Day, PDH / PDL & Daily ORB ---
let curNyDay: i64 = -1;
let accDayHi: f64 = NaN;
let accDayLo: f64 = NaN;
let pdh: f64 = NaN;
let pdl: f64 = NaN;

let orbHi: f64 = NaN;
let orbLo: f64 = NaN;
let orbFiredDay: bool = false;

// --- Active Trade Plan State ---
let planActive: bool = false;
let planDir: i32 = 0;
let planFilled: bool = false;
let planBeHit: bool = false;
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
    planFilled = false;
    planBeHit = false;
    planStartBar = -999;
    planEntry = NaN;
    planSl = NaN;
    planBe = NaN;
    planTp1 = NaN;
    planTp2 = NaN;
    planStateCode = 0;
}

function onStart(): void {
    barCount = 0;
    prevH1 = NaN; prevH2 = NaN;
    prevL1 = NaN; prevL2 = NaN;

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

    orbHi = NaN;
    orbLo = NaN;
    orbFiredDay = false;

    resetPlan();
}

function onBar(): void {
    const h0: f64 = bar.high();
    const l0: f64 = bar.low();
    const c0: f64 = bar.close();
    const tSec: i64 = i64(bar.time());

    const h2: f64 = prevH2;
    const l2: f64 = prevL2;
    prevH2 = prevH1;
    prevH1 = h0;
    prevL2 = prevL1;
    prevL1 = l0;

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

    // 4. NY Time (Auto US DST) & Daily Rollover (PDH/PDL + ORB Reset)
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
        orbHi = NaN;
        orbLo = NaN;
        orbFiredDay = false;
    } else {
        accDayHi = isNaN(accDayHi) ? h0 : maxF64(accDayHi, h0);
        accDayLo = isNaN(accDayLo) ? l0 : minF64(accDayLo, l0);
    }
    curNyDay = nyDay;

    // 5. Manage Active Trade Plan Lifecycle before Evaluating New Trigger
    const eodClose: bool = i32(p_eod_close()) == 1;
    const beRr: f64 = p_be_rr();
    const useBe: bool = beRr > 0.0;
    if (planActive && barIdx > planStartBar) {
        let freezeNow: bool = false;
        if (eodClose && (nyMin >= 960 || isNewNyDay)) {
            freezeNow = true;
        } else if (!planFilled) {
            const touchedE: bool = (planDir == 1 && l0 <= planEntry && h0 >= planEntry) || (planDir == -1 && h0 >= planEntry && l0 <= planEntry);
            const hitSlPre: bool = (planDir == 1 && l0 <= planSl) || (planDir == -1 && h0 >= planSl);
            const hitTpPre: bool = (planDir == 1 && h0 >= planTp1) || (planDir == -1 && l0 <= planTp1);
            if (touchedE) {
                planFilled = true;
                planStateCode = 2;
                if (hitSlPre) freezeNow = true;
            } else if (hitSlPre || hitTpPre || (barIdx - planStartBar) >= 8) {
                freezeNow = true;
            }
        } else {
            const effSl: f64 = (useBe && planBeHit) ? planEntry : planSl;
            if ((planDir == 1 && l0 <= effSl) || (planDir == -1 && h0 >= effSl)) {
                freezeNow = true;
            } else if ((planDir == 1 && h0 >= planTp2) || (planDir == -1 && l0 <= planTp2)) {
                freezeNow = true;
            } else if ((planDir == 1 && h0 >= planTp1) || (planDir == -1 && l0 <= planTp1)) {
                planBeHit = useBe;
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

    // 6. Build Daily ORB Range & Detect Cash Open Breakout
    const orbEndHm: i32 = i32(p_orb_mode()) == 0 ? 585 : 600;
    const inOrbBuild: bool = isWkday && nyMin >= 570 && nyMin < orbEndHm;
    const inTrdWin: bool = isWkday && nyMin >= orbEndHm && nyMin < ORB_TRD_END_HM;

    if (inOrbBuild) {
        orbHi = isNaN(orbHi) ? h0 : maxF64(orbHi, h0);
        orbLo = isNaN(orbLo) ? l0 : minF64(orbLo, l0);
    }

    let outOrbLong: f64 = 0.0;
    let outOrbShort: f64 = 0.0;
    let outOrbLongY: f64 = NaN;
    let outOrbShortY: f64 = NaN;

    if (inTrdWin && !orbFiredDay && !isNaN(orbHi) && !isNaN(orbLo) && barIdx >= 3) {
        const barRng: f64 = maxF64(h0 - l0, 1e-6);
        const useM1a: bool = i32(p_use_m1a()) == 1;
        const bullM1a: bool = !useM1a || ((c0 - l0) / barRng) >= MIN_Q;
        const bearM1a: bool = !useM1a || ((h0 - c0) / barRng) >= MIN_Q;
        const rawDir: i32 = c0 > orbHi ? 1 : c0 < orbLo ? -1 : 0;
        const useHtf: bool = i32(p_use_htf()) == 1;
        const htfOk: bool = !useHtf || (rawDir == 1 ? bias4h != -1 : rawDir == -1 ? bias4h != 1 : false);
        const qualOk: bool = rawDir == 1 ? bullM1a : rawDir == -1 ? bearM1a : false;

        if (rawDir != 0 && htfOk && qualOk) {
            orbFiredDay = true;
            const isRetest: bool = i32(p_entry_mode()) == 1;
            let rawEntry: f64 = c0;
            if (isRetest) {
                if (rawDir == 1) {
                    const hasFvg: bool = !isNaN(h2) && l0 > h2;
                    rawEntry = hasFvg ? minF64(l0, orbHi) : orbHi;
                } else {
                    const hasFvgS: bool = !isNaN(l2) && l2 > h0;
                    rawEntry = hasFvgS ? maxF64(h0, orbLo) : orbLo;
                }
            }
            const rawSl: f64 = rawDir == 1 ? orbLo : orbHi;
            const minDist: f64 = maxF64(MIN_SL_ATR * safeAtr, rawEntry * (MIN_SL_PCT * 0.01));
            const riskDist: f64 = maxF64(Math.abs(rawEntry - rawSl), minDist);
            const finalSl: f64 = rawDir == 1 ? (rawEntry - riskDist) : (rawEntry + riskDist);
            const slPct: f64 = rawEntry > 0.0 ? (riskDist / rawEntry) * 100.0 : 999.0;

            if (slPct <= MAX_SL_PCT) {
                if (rawDir == 1) {
                    outOrbLong = 1.0;
                    outOrbLongY = l0 - 0.30 * safeAtr;
                } else {
                    outOrbShort = 1.0;
                    outOrbShortY = h0 + 0.30 * safeAtr;
                }
                const tp1Rr: f64 = p_tp1_rr();
                const tp2Rr: f64 = p_tp2_rr();
                const immFill: bool = !isRetest || (rawDir == 1 ? l0 <= rawEntry : h0 >= rawEntry);

                planActive = true;
                planDir = rawDir;
                planFilled = immFill;
                planBeHit = false;
                planStartBar = barIdx;
                planEntry = rawEntry;
                planSl = finalSl;
                planBe = useBe ? (rawDir == 1 ? (rawEntry + riskDist * beRr) : (rawEntry - riskDist * beRr)) : NaN;
                planTp1 = rawDir == 1 ? (rawEntry + riskDist * tp1Rr) : (rawEntry - riskDist * tp1Rr);
                planTp2 = rawDir == 1 ? (rawEntry + riskDist * tp2Rr) : (rawEntry - riskDist * tp2Rr);
                planStateCode = immFill ? 2 : 1;
            }
        }
    }

    // 7. Clean Visual Outputs (1-bar NaN break prevents vertical stair-step cliffs)
    const showPdhl: bool = i32(p_show_pdhl()) == 1;
    const showOrb: bool = i32(p_show_orb_box()) == 1 && !isNewNyDay && isWkday && nyMin >= 570 && nyMin < ORB_TRD_END_HM;

    out_pdh((showPdhl && !isNewNyDay) ? pdh : NaN);
    out_pdl((showPdhl && !isNewNyDay) ? pdl : NaN);

    out_orb_hi(showOrb ? orbHi : NaN);
    out_orb_lo(showOrb ? orbLo : NaN);

    out_trade_entry(planActive ? planEntry : NaN);
    out_trade_sl(planActive ? planSl : NaN);
    out_trade_be((planActive && useBe) ? planBe : NaN);
    out_trade_tp1(planActive ? planTp1 : NaN);
    out_trade_tp2(planActive ? planTp2 : NaN);

    out_sig_orb_long(outOrbLongY);
    out_sig_orb_short(outOrbShortY);

    out_is_orb_long(outOrbLong);
    out_is_orb_short(outOrbShort);
    out_bias_4h(f64(bias4h));
    out_plan_state(f64(planStateCode));
}
