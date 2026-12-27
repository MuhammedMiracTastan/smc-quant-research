//@lang=wrun-ts
// Tarih / Saat: 2026-12-13 02:39 (+03:00)
// SMC & ICT BTCUSDT Indicator for OpenMarket (openmarket.xyz)
// Calibrated on 2021-2026 Binance BTCUSDT Futures (V2 Walk-Forward Research):
//   - Weekdays Only (Mon-Fri) | US Session 15:00-20:00 TR (UTC+3)
//   - Causal 4H Bias (closed 4H EMA20/50) + Asia (03:00-10:00 TR) + London (10:00-15:00 TR) + 1D PDH/PDL
//   - Causal CME Weekend Gap Magnet (>= 0.2%)
//   - Liquidity Sweep -> MSS + Displacement FVG + Min SL % Cap (caps Binance Taker+Slippage fee drag)
//   - Plots Limit Entry, Stop-Loss, +1.5R Breakeven, and Take-Profit (1:2 or 1:2.5 R:R) + Alert Gates

// --- User Parameters (read via p_<name>()) ---
param("kz_start_min", 900, { min: 0, max: 1435, description: "Killzone start in TR (UTC+3) minutes (900 = 15:00)" });
param("kz_end_min", 1200, { min: 5, max: 1440, description: "Killzone end in TR (UTC+3) minutes (1200 = 20:00)" });
param("weekdays_only", 1, { min: 0, max: 1, description: "1 = Mon-Fri only (exclude Sat/Sun), 0 = All 7 days" });
param("min_sl_pct", 0.45, { min: 0.1, max: 3.0, description: "Minimum SL distance % to cap Binance fee tax (0.45 recommended)" });
param("use_discount", 0, { min: 0, max: 1, description: "1 = Require PDH/PDL Premium-Discount filter (5m sniper mode)" });
param("tp_rr", 2.0, { min: 1.0, max: 5.0, description: "Take-Profit R:R target (2.0 or 2.5)" });
param("be_rr", 1.5, { min: 0.5, max: 3.0, description: "Breakeven trigger R:R (1.5 = +1.5R)" });
param("sweep_lb", 8, { min: 3, max: 20, description: "Sweep lookback bars" });
param("mss_lb", 6, { min: 3, max: 20, description: "MSS swing lookback bars" });
param("show_sessions", 1, { min: 0, max: 1, description: "1 = Plot Asia, London, PDH/PDL levels" });
param("show_cme_gap", 1, { min: 0, max: 1, description: "1 = Plot unfilled CME Weekend Gap magnet" });

// --- Visual Outputs (write via out_<name>(val)) ---
output("pdh", line, overlay, { color: "#f59e0b", width: 1, description: "Previous Day High (PDH)" });
output("pdl", line, overlay, { color: "#f59e0b", width: 1, description: "Previous Day Low (PDL)" });
output("pd_mid", line, overlay, { color: "#64748b", width: 1, description: "PDH/PDL Equilibrium (50%)" });

output("asia_hi", line, overlay, { color: "#0ea5e9", width: 1, description: "Asia Range High (03:00-10:00 TR)" });
output("asia_lo", line, overlay, { color: "#0ea5e9", width: 1, description: "Asia Range Low (03:00-10:00 TR)" });
range("asia_hi", "asia_lo", { color: "rgba(14, 165, 233, 0.10)", label: "Asia Session Band", behind_candles: true });

output("lon_hi", line, overlay, { color: "#a855f7", width: 1, description: "London Range High (10:00-15:00 TR)" });
output("lon_lo", line, overlay, { color: "#a855f7", width: 1, description: "London Range Low (10:00-15:00 TR)" });
range("lon_hi", "lon_lo", { color: "rgba(168, 85, 247, 0.10)", label: "London Session Band", behind_candles: true });

output("cme_gap", line, overlay, { color: "#eab308", width: 2, description: "Unfilled CME Weekend Gap" });

output("trade_entry", line, overlay, { color: "#38bdf8", width: 2, description: "Active Setup Limit Entry" });
output("trade_sl", line, overlay, { color: "#ef4444", width: 2, description: "Active Setup Stop-Loss" });
output("trade_be", line, overlay, { color: "#f97316", width: 1, description: "Active +1.5R Breakeven Trigger" });
output("trade_tp", line, overlay, { color: "#22c55e", width: 2, description: "Active Take-Profit Target" });

output("sig_long", shape, overlay, { color: "#10b981", shape_where: "is_long", description: "BTC ICT Long Signal" });
output("sig_short", shape, overlay, { color: "#ef4444", shape_where: "is_short", description: "BTC ICT Short Signal" });

// Hidden data-only outputs for OpenMarket Cloud Alerts
output("is_long", none, overlay, { description: "Alert gate: Long setup (1/0)" });
output("is_short", none, overlay, { description: "Alert gate: Short setup (1/0)" });
output("bias_4h", none, overlay, { description: "Causal 4H EMA bias (+1/-1/0)" });

// --- Ring Buffer Storage (no Pine close[1] indexing in wrun-ts) ---
const BUF_LEN: i32 = 64;
const bufO: StaticArray<f64> = new StaticArray<f64>(BUF_LEN);
const bufH: StaticArray<f64> = new StaticArray<f64>(BUF_LEN);
const bufL: StaticArray<f64> = new StaticArray<f64>(BUF_LEN);
const bufC: StaticArray<f64> = new StaticArray<f64>(BUF_LEN);
let bufHead: i32 = 0;
let barCount: i32 = 0;

// --- Causal ATR(14) ---
let prevBarClose: f64 = NaN;
let atr14: f64 = NaN;
let atrWarmSum: f64 = 0.0;
let atrWarmCnt: i32 = 0;

// --- Causal 4H EMA20 / EMA50 ---
let curB4: i64 = -1;
let curH4Close: f64 = NaN;
let ema20_4h: f64 = NaN;
let ema50_4h: f64 = NaN;
let bias4h: i32 = 0;

// --- Causal 1D PDH / PDL ---
let curDayUtc: i64 = -1;
let accDayHi: f64 = NaN;
let accDayLo: f64 = NaN;
let pdh: f64 = NaN;
let pdl: f64 = NaN;
let pdMid: f64 = NaN;

// --- Causal Asia & London Ranges (TR Time) ---
let curDayTr: i64 = -1;
let accAsiaHi: f64 = NaN;
let accAsiaLo: f64 = NaN;
let accLonHi: f64 = NaN;
let accLonLo: f64 = NaN;

// --- Causal CME Weekend Gap ---
let inCmeWeekend: bool = false;
let friClosePx: f64 = NaN;
let activeCmeGap: f64 = NaN;

// --- Signal & Active Setup Overlay State ---
let lastSigBar: i32 = -100;
let planDir: i32 = 0;
let planEntry: f64 = NaN;
let planSl: f64 = NaN;
let planBe: f64 = NaN;
let planTp: f64 = NaN;
let planBarsLeft: i32 = 0;

function maxF64(a: f64, b: f64): f64 {
    return a >= b ? a : b;
}

function minF64(a: f64, b: f64): f64 {
    return a <= b ? a : b;
}

function ringGet(arr: StaticArray<f64>, back: i32): f64 {
    const idx: i32 = ((bufHead - 1 - back) % BUF_LEN + BUF_LEN) % BUF_LEN;
    return arr[idx];
}

function resetPlan(): void {
    planDir = 0;
    planEntry = NaN;
    planSl = NaN;
    planBe = NaN;
    planTp = NaN;
    planBarsLeft = 0;
}

function onStart(): void {
    for (let i: i32 = 0; i < BUF_LEN; i++) {
        bufO[i] = NaN;
        bufH[i] = NaN;
        bufL[i] = NaN;
        bufC[i] = NaN;
    }
    bufHead = 0;
    barCount = 0;
    prevBarClose = NaN;
    atr14 = NaN;
    atrWarmSum = 0.0;
    atrWarmCnt = 0;

    curB4 = -1;
    curH4Close = NaN;
    ema20_4h = NaN;
    ema50_4h = NaN;
    bias4h = 0;

    curDayUtc = -1;
    accDayHi = NaN;
    accDayLo = NaN;
    pdh = NaN;
    pdl = NaN;
    pdMid = NaN;

    curDayTr = -1;
    accAsiaHi = NaN;
    accAsiaLo = NaN;
    accLonHi = NaN;
    accLonLo = NaN;

    inCmeWeekend = false;
    friClosePx = NaN;
    activeCmeGap = NaN;

    lastSigBar = -100;
    resetPlan();
}

function checkSweptLow(loLv: f64, sweepLb: i32, c0: f64): bool {
    if (isNaN(loLv)) return false;
    let minWick: f64 = 1e18;
    for (let k: i32 = 1; k <= sweepLb; k++) {
        const lk: f64 = ringGet(bufL, k);
        if (!isNaN(lk) && lk < minWick) minWick = lk;
    }
    return minWick < loLv && c0 > loLv;
}

function checkSweptHigh(hiLv: f64, sweepLb: i32, c0: f64): bool {
    if (isNaN(hiLv)) return false;
    let maxWick: f64 = -1e18;
    for (let k: i32 = 1; k <= sweepLb; k++) {
        const hk: f64 = ringGet(bufH, k);
        if (!isNaN(hk) && hk > maxWick) maxWick = hk;
    }
    return maxWick > hiLv && c0 < hiLv;
}

function onBar(): void {
    const o0: f64 = bar.open();
    const h0: f64 = bar.high();
    const l0: f64 = bar.low();
    const c0: f64 = bar.close();
    const tSec: i64 = i64(bar.time());

    // 1. Push into ring buffer
    bufO[bufHead] = o0;
    bufH[bufHead] = h0;
    bufL[bufHead] = l0;
    bufC[bufHead] = c0;
    bufHead = (bufHead + 1) % BUF_LEN;
    barCount += 1;

    // 2. Causal Wilder ATR(14)
    let tr: f64 = h0 - l0;
    if (!isNaN(prevBarClose)) {
        const d1: f64 = Math.abs(h0 - prevBarClose);
        const d2: f64 = Math.abs(l0 - prevBarClose);
        tr = maxF64(tr, maxF64(d1, d2));
    }
    prevBarClose = c0;
    if (atrWarmCnt < 14) {
        atrWarmSum += tr;
        atrWarmCnt += 1;
        if (atrWarmCnt == 14) {
            atr14 = atrWarmSum / 14.0;
        }
    } else {
        atr14 = (atr14 * 13.0 + tr) / 14.0;
    }

    // 3. Causal 4H EMA20/50 (updated strictly on 4H boundary close)
    const b4: i64 = tSec / 14400;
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

    // 4. Causal 1D PDH / PDL
    const dUtc: i64 = tSec / 86400;
    if (curDayUtc != -1 && dUtc != curDayUtc) {
        pdh = accDayHi;
        pdl = accDayLo;
        pdMid = (!isNaN(pdh) && !isNaN(pdl)) ? 0.5 * (pdh + pdl) : NaN;
        accDayHi = h0;
        accDayLo = l0;
    } else {
        accDayHi = isNaN(accDayHi) ? h0 : maxF64(accDayHi, h0);
        accDayLo = isNaN(accDayLo) ? l0 : minF64(accDayLo, l0);
    }
    curDayUtc = dUtc;

    // 5. TR Time (UTC+3 = +10800s) & Causal Asia/London Ranges
    const trSec: i64 = tSec + 10800;
    const dTr: i64 = trSec / 86400;
    const trWd: i32 = i32((dTr + 3) % 7); // 0=Mon..4=Fri, 5=Sat, 6=Sun
    const trMin: i32 = i32((trSec % 86400) / 60);

    if (dTr != curDayTr) {
        curDayTr = dTr;
        accAsiaHi = NaN;
        accAsiaLo = NaN;
        accLonHi = NaN;
        accLonLo = NaN;
    }

    // Frozen session levels visible strictly after session end (zero lookahead)
    const asiaHiOut: f64 = (trMin >= 600) ? accAsiaHi : NaN;
    const asiaLoOut: f64 = (trMin >= 600) ? accAsiaLo : NaN;
    const lonHiOut: f64 = (trMin >= 900) ? accLonHi : NaN;
    const lonLoOut: f64 = (trMin >= 900) ? accLonLo : NaN;

    // Accumulate Asia (03:00-10:00 TR -> 180..599) and London (10:00-15:00 TR -> 600..899)
    if (trMin >= 180 && trMin < 600) {
        accAsiaHi = isNaN(accAsiaHi) ? h0 : maxF64(accAsiaHi, h0);
        accAsiaLo = isNaN(accAsiaLo) ? l0 : minF64(accAsiaLo, l0);
    } else if (trMin >= 600 && trMin < 900) {
        accLonHi = isNaN(accLonHi) ? h0 : maxF64(accLonHi, h0);
        accLonLo = isNaN(accLonLo) ? l0 : minF64(accLonLo, l0);
    }

    // 6. Causal CME Weekend Gap (Fri 21:00 UTC close -> Sun 22:00 UTC reopen)
    const utcWd: i32 = i32((dUtc + 3) % 7);
    const utcMin: i32 = i32((tSec % 86400) / 60);
    const isWkndNow: bool = (utcWd == 4 && utcMin >= 1260) || (utcWd == 5) || (utcWd == 6 && utcMin < 1320);
    if (!inCmeWeekend && isWkndNow) {
        inCmeWeekend = true;
        friClosePx = prevBarClose;
        activeCmeGap = NaN;
    } else if (inCmeWeekend && !isWkndNow) {
        inCmeWeekend = false;
        if (!isNaN(friClosePx) && friClosePx > 0.0) {
            const gapRatio: f64 = Math.abs(o0 - friClosePx) / friClosePx;
            if (gapRatio >= 0.002) {
                activeCmeGap = friClosePx;
            }
        }
    }
    const cmeGapPlot: f64 = activeCmeGap;
    if (!isNaN(activeCmeGap) && l0 <= activeCmeGap && activeCmeGap <= h0) {
        activeCmeGap = NaN;
    }

    // 7. Manage existing overlay plan lifecycle
    if (planDir != 0) {
        planBarsLeft -= 1;
        if (planBarsLeft <= 0) {
            resetPlan();
        } else if (planDir == 1 && (l0 <= planSl || h0 >= planTp)) {
            resetPlan();
        } else if (planDir == -1 && (h0 >= planSl || l0 <= planTp)) {
            resetPlan();
        }
    }

    // 8. Signal Detection (Sweep -> MSS + Displacement FVG + Min SL % Cap)
    const kzStart: i32 = i32(p_kz_start_min());
    const kzEnd: i32 = i32(p_kz_end_min());
    const wkOnly: bool = i32(p_weekdays_only()) == 1;
    const minSlFrac: f64 = p_min_sl_pct() / 100.0;
    const useDisc: bool = i32(p_use_discount()) == 1;
    const tpRr: f64 = p_tp_rr();
    const beRr: f64 = p_be_rr();
    const sweepLb: i32 = i32(p_sweep_lb());
    const mssLb: i32 = i32(p_mss_lb());
    const needBars: i32 = sweepLb + mssLb + 4;

    let longTrig: f64 = 0.0;
    let shortTrig: f64 = 0.0;
    let longShapeY: f64 = NaN;
    let shortShapeY: f64 = NaN;

    const inKillzone: bool = (trMin >= kzStart && trMin < kzEnd) && (!wkOnly || trWd < 5);

    if (inKillzone && barCount >= needBars && !isNaN(atr14) && atr14 > 0.0 && (barCount - lastSigBar >= 6)) {
        const h2: f64 = ringGet(bufH, 2);
        const l2: f64 = ringGet(bufL, 2);
        const body: f64 = Math.abs(c0 - o0);

        const bullFvg: bool = !isNaN(h2) && (l0 > h2) && (c0 > o0) && (body >= 0.35 * atr14);
        const bearFvg: bool = !isNaN(l2) && (h0 < l2) && (c0 < o0) && (body >= 0.35 * atr14);

        // Long Check
        if (bullFvg && bias4h == 1 && (!useDisc || isNaN(pdMid) || c0 <= pdMid)) {
            let swingHi: f64 = -1e18;
            for (let k: i32 = 1; k <= mssLb; k++) {
                const hk: f64 = ringGet(bufH, k);
                if (!isNaN(hk) && hk > swingHi) swingHi = hk;
            }
            if (c0 > swingHi) {
                const swept: bool = checkSweptLow(asiaLoOut, sweepLb, c0) ||
                    checkSweptLow(lonLoOut, sweepLb, c0) ||
                    checkSweptLow(pdl, sweepLb, c0);
                if (swept) {
                    let sweepExt: f64 = 1e18;
                    for (let k: i32 = 1; k <= sweepLb; k++) {
                        const lk: f64 = ringGet(bufL, k);
                        if (!isNaN(lk) && lk < sweepExt) sweepExt = lk;
                    }
                    const epx: f64 = l0;
                    const slPx: f64 = sweepExt - 0.1 * atr14;
                    const risk: f64 = epx - slPx;
                    const slFrac: f64 = epx > 0.0 ? (risk / epx) : 0.0;
                    if (slFrac >= minSlFrac && slFrac <= 0.04 && risk > 0.0) {
                        longTrig = 1.0;
                        longShapeY = l0 - 0.35 * atr14;
                        lastSigBar = barCount;
                        planDir = 1;
                        planEntry = epx;
                        planSl = slPx;
                        planBe = epx + beRr * risk;
                        planTp = epx + tpRr * risk;
                        planBarsLeft = 48;
                    }
                }
            }
        }

        // Short Check
        if (longTrig == 0.0 && bearFvg && bias4h == -1 && (!useDisc || isNaN(pdMid) || c0 >= pdMid)) {
            let swingLo: f64 = 1e18;
            for (let k: i32 = 1; k <= mssLb; k++) {
                const lk: f64 = ringGet(bufL, k);
                if (!isNaN(lk) && lk < swingLo) swingLo = lk;
            }
            if (c0 < swingLo) {
                const swept: bool = checkSweptHigh(asiaHiOut, sweepLb, c0) ||
                    checkSweptHigh(lonHiOut, sweepLb, c0) ||
                    checkSweptHigh(pdh, sweepLb, c0);
                if (swept) {
                    let sweepExt: f64 = -1e18;
                    for (let k: i32 = 1; k <= sweepLb; k++) {
                        const hk: f64 = ringGet(bufH, k);
                        if (!isNaN(hk) && hk > sweepExt) sweepExt = hk;
                    }
                    const epx: f64 = h0;
                    const slPx: f64 = sweepExt + 0.1 * atr14;
                    const risk: f64 = slPx - epx;
                    const slFrac: f64 = epx > 0.0 ? (risk / epx) : 0.0;
                    if (slFrac >= minSlFrac && slFrac <= 0.04 && risk > 0.0) {
                        shortTrig = 1.0;
                        shortShapeY = h0 + 0.35 * atr14;
                        lastSigBar = barCount;
                        planDir = -1;
                        planEntry = epx;
                        planSl = slPx;
                        planBe = epx - beRr * risk;
                        planTp = epx - tpRr * risk;
                        planBarsLeft = 48;
                    }
                }
            }
        }
    }

    // 9. Write Outputs
    const showSess: bool = i32(p_show_sessions()) == 1;
    out_pdh(showSess ? pdh : NaN);
    out_pdl(showSess ? pdl : NaN);
    out_pd_mid(showSess ? pdMid : NaN);
    out_asia_hi(showSess ? asiaHiOut : NaN);
    out_asia_lo(showSess ? asiaLoOut : NaN);
    out_lon_hi(showSess ? lonHiOut : NaN);
    out_lon_lo(showSess ? lonLoOut : NaN);

    out_cme_gap(i32(p_show_cme_gap()) == 1 ? cmeGapPlot : NaN);

    out_trade_entry(planEntry);
    out_trade_sl(planSl);
    out_trade_be(planBe);
    out_trade_tp(planTp);

    out_sig_long(longShapeY);
    out_sig_short(shortShapeY);
    out_is_long(longTrig);
    out_is_short(shortTrig);
    out_bias_4h(f64(bias4h));
}
