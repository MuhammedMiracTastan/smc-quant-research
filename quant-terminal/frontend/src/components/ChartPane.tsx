// Tarih / Saat: 2026-12-17 23:20 (+03:00)
import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { BoxOverlayPrimitive } from "../primitives/BoxOverlayPrimitive";
import type {
  LayerVisibility,
  LineOverlay,
  PaperOrder,
  SnapshotResponse,
  Timeframe,
} from "../types";

const TF_OPTIONS: { label: string; value: Timeframe }[] = [
  { label: "3m", value: "M3" },
  { label: "5m", value: "M5" },
  { label: "15m", value: "M15" },
  { label: "30m", value: "M30" },
  { label: "1H", value: "H1" },
  { label: "4H", value: "H4" },
];

interface ChartPaneProps {
  symbolLabel: string;
  timeframe: Timeframe;
  onTimeframeChange: (tf: Timeframe) => void;
  snapshot: SnapshotResponse | null;
  loading: boolean;
  error: string | null;
  focusTimestamp: number | null;
  scissorsMode: boolean;
  onScissorsSelectTs: (ts: number) => void;
  paperOrders: PaperOrder[];
}

export const ChartPane: React.FC<ChartPaneProps> = ({
  symbolLabel,
  timeframe,
  onTimeframeChange,
  snapshot,
  loading,
  error,
  focusTimestamp,
  scissorsMode,
  onScissorsSelectTs,
  paperOrders,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const primitiveRef = useRef<BoxOverlayPrimitive | null>(null);
  const lastViewKeyRef = useRef<string>("");

  const scissorsRef = useRef(scissorsMode);
  scissorsRef.current = scissorsMode;
  const onScissorsRef = useRef(onScissorsSelectTs);
  onScissorsRef.current = onScissorsSelectTs;

  const [renderError, setRenderError] = useState<string | null>(null);
  const [hudCollapsed, setHudCollapsed] = useState(false);
  const [layers, setLayers] = useState<LayerVisibility>({
    tradePlan: true,
    fvgOb: true,
    killzones: true,
    levels: true,
    paper: true,
  });

  // Merge active Paper orders as clean Entry/SL/TP LineOverlays for this symbol
  const mergedLines = useMemo<LineOverlay[]>(() => {
    if (!snapshot) return [];
    const base = snapshot.lines.slice();
    if (!snapshot.candles.length || !paperOrders.length) return base;

    const firstT = snapshot.candles[Math.max(0, snapshot.candles.length - 60)].time;
    const lastT = snapshot.last_time;
    for (const o of paperOrders) {
      if (o.symbol !== snapshot.symbol) continue;
      if (o.status !== "OPEN" && o.status !== "PENDING") continue;
      const entPx = o.fill_price ?? o.req_entry;
      const t1 = Math.max(firstT, Math.min(lastT, o.created_ts || firstT));
      const pnlBadge =
        o.status === "OPEN"
          ? `${o.floating_pnl_usd >= 0 ? "+" : ""}$${o.floating_pnl_usd.toFixed(1)} (${o.floating_r >= 0 ? "+" : ""}${o.floating_r.toFixed(2)}R)`
          : "BEKLIYOR";
      base.push({
        id: `paper_${o.id}_ent`,
        kind: "paper_entry",
        time1: t1,
        time2: lastT,
        price: entPx,
        color: o.direction === 1 ? "#00bcd4" : "#ff7043",
        width: 2,
        style: "dashed",
        label: `PAPER ${o.direction === 1 ? "BUY" : "SELL"} ${o.remaining_lots.toFixed(2)}L [${pnlBadge}]`,
        label_side: "left",
        text_color: "#000000",
        extend_right_bars: 10,
      });
      base.push({
        id: `paper_${o.id}_sl`,
        kind: "paper_sl",
        time1: t1,
        time2: lastT,
        price: o.sl,
        color: "#e91e63",
        width: 1,
        style: "dotted",
        label: `P-SL ${o.sl.toFixed(2)}`,
        label_side: "left",
        text_color: "#ffffff",
        extend_right_bars: 10,
      });
      const tpPx = o.tp2 ?? o.tp1;
      if (tpPx != null) {
        base.push({
          id: `paper_${o.id}_tp`,
          kind: "paper_tp",
          time1: t1,
          time2: lastT,
          price: tpPx,
          color: "#00e676",
          width: 1,
          style: "dotted",
          label: `P-TP ${tpPx.toFixed(2)}`,
          label_side: "left",
          text_color: "#000000",
          extend_right_bars: 10,
        });
      }
    }
    return base;
  }, [snapshot, paperOrders]);

  useEffect(() => {
    const el = hostRef.current;
    if (!el) return;

    const chart = createChart(el, {
      layout: {
        background: { type: ColorType.Solid, color: "#131722" },
        textColor: "#d1d4dc",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(42, 46, 57, 0.55)" },
        horzLines: { color: "rgba(42, 46, 57, 0.55)" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#787b86", labelBackgroundColor: "#2962ff" },
        horzLine: { color: "#787b86", labelBackgroundColor: "#2962ff" },
      },
      rightPriceScale: {
        borderColor: "#363a45",
        scaleMargins: { top: 0.12, bottom: 0.12 },
      },
      timeScale: {
        borderColor: "#363a45",
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 10,
      },
      width: el.clientWidth,
      height: el.clientHeight,
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#089981",
      downColor: "#f23645",
      borderUpColor: "#089981",
      borderDownColor: "#f23645",
      wickUpColor: "#089981",
      wickDownColor: "#f23645",
    });

    const primitive = new BoxOverlayPrimitive();
    candleSeries.attachPrimitive(primitive);

    chart.subscribeClick((param) => {
      if (!scissorsRef.current || param.time === undefined) return;
      const tNum = Number(param.time);
      if (Number.isFinite(tNum) && tNum > 1_000_000_000) {
        onScissorsRef.current(tNum);
      }
    });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    primitiveRef.current = primitive;

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        if (width > 10 && height > 10) {
          chart.applyOptions({ width, height });
        }
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      primitiveRef.current = null;
    };
  }, []);

  useEffect(() => {
    const series = candleSeriesRef.current;
    const chart = chartRef.current;
    const prim = primitiveRef.current;
    if (!series || !chart || !prim || !snapshot) return;

    try {
      const sorted = snapshot.candles.slice().sort((a, b) => a.time - b.time);
      const formatted: { time: Time; open: number; high: number; low: number; close: number }[] = [];
      for (const c of sorted) {
        if (!Number.isFinite(c.time)) continue;
        const t = c.time as unknown as Time;
        if (formatted.length > 0 && Number(formatted[formatted.length - 1].time) === c.time) {
          formatted[formatted.length - 1] = { time: t, open: c.open, high: c.high, low: c.low, close: c.close };
        } else {
          formatted.push({ time: t, open: c.open, high: c.high, low: c.low, close: c.close });
        }
      }
      series.setData(formatted);

      const markers: SeriesMarker<Time>[] = snapshot.markers
        .slice()
        .sort((a, b) => a.time - b.time)
        .map((m) => ({
          time: m.time as unknown as Time,
          position: m.position === "belowBar" ? "belowBar" : "aboveBar",
          shape: m.shape === "arrowUp" ? "arrowUp" : m.shape === "arrowDown" ? "arrowDown" : m.shape === "square" ? "square" : "circle",
          color: m.color,
          text: m.text,
        }));
      series.setMarkers(markers);

      prim.setData(
        snapshot.boxes,
        mergedLines,
        layers,
        snapshot.bar_seconds,
        snapshot.last_time
      );

      const viewKey = `${snapshot.symbol}_${snapshot.tf}`;
      if (lastViewKeyRef.current !== viewKey && formatted.length > 0) {
        const fromIdx = Math.max(0, formatted.length - 140);
        chart.timeScale().setVisibleLogicalRange({ from: fromIdx, to: formatted.length + 8 });
        lastViewKeyRef.current = viewKey;
      }
      setRenderError(null);
    } catch (err) {
      setRenderError(err instanceof Error ? err.message : String(err));
    }
  }, [snapshot, mergedLines, layers]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !snapshot || !focusTimestamp) return;
    const idx = snapshot.candles.findIndex((c) => c.time >= focusTimestamp);
    if (idx >= 0) {
      chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, idx - 35),
        to: Math.min(snapshot.candles.length + 8, idx + 45),
      });
    }
  }, [focusTimestamp, snapshot]);

  const toggleLayer = (key: keyof LayerVisibility) => {
    setLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <section className={`chart-pane ${scissorsMode ? "scissors-cursor" : ""}`}>
      <div className="pane-header">
        <div className="pane-title-wrap">
          <span className="pane-sym">
            {snapshot ? `${snapshot.symbol}` : symbolLabel}
          </span>

          <div className="tf-strip" role="group" aria-label="Zaman Dilimi">
            {TF_OPTIONS.map((t) => (
              <button
                key={t.value}
                className={`tf-btn ${timeframe === t.value ? "active" : ""}`}
                onClick={() => onTimeframeChange(t.value)}
              >
                {t.label}
              </button>
            ))}
          </div>

          {snapshot && <span className="pane-engine">{snapshot.engine}</span>}
          {snapshot && (
            <span className="pane-price">
              {snapshot.last_price.toFixed(2)}
              {snapshot.is_partial_bar && <span className="partial-tag">CANLI MUM</span>}
            </span>
          )}
          {loading && <span style={{ color: "#82b1ff", fontSize: "10px" }}>⟳</span>}
          {(error || renderError) && (
            <span style={{ color: "#ff5252", fontSize: "10px" }}>{error || renderError}</span>
          )}
        </div>

        <div className="layer-toggles">
          <button className={`layer-btn ${layers.tradePlan ? "on" : ""}`} onClick={() => toggleLayer("tradePlan")}>
            Trade Plan
          </button>
          <button className={`layer-btn ${layers.fvgOb ? "on" : ""}`} onClick={() => toggleLayer("fvgOb")}>
            FVG/OB
          </button>
          <button className={`layer-btn ${layers.killzones ? "on" : ""}`} onClick={() => toggleLayer("killzones")}>
            KZ/ORB
          </button>
          <button className={`layer-btn ${layers.levels ? "on" : ""}`} onClick={() => toggleLayer("levels")}>
            PDH/PDL
          </button>
          <button className={`layer-btn ${layers.paper ? "on" : ""}`} onClick={() => toggleLayer("paper")}>
            Paper
          </button>
        </div>
      </div>

      <div className="chart-canvas-host" ref={hostRef}>
        {snapshot && (
          <div className={`pine-hud ${hudCollapsed ? "collapsed" : ""}`}>
            <div className="hud-head" onClick={() => setHudCollapsed((v) => !v)}>
              <span className="hud-title">{snapshot.hud_title}</span>
              <span
                className={`hud-bias ${
                  snapshot.hud_header_right.includes("BULL")
                    ? "tone-bull"
                    : snapshot.hud_header_right.includes("BEAR")
                    ? "tone-bear"
                    : "tone-muted"
                }`}
              >
                {snapshot.hud_header_right} {hudCollapsed ? "▸" : "▾"}
              </span>
            </div>
            <div className="hud-body">
              {snapshot.hud_rows.map((r) => (
                <div className="hud-row" key={r.key}>
                  <span className="hud-k">{r.key}</span>
                  <span className={`hud-v tone-${r.tone}`}>{r.value}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {snapshot && (
        <div className="quant-strip">
          <span>ATR14: <b>{snapshot.quant.atr14.toFixed(2)}</b></span>
          <span>Vol: <b>{snapshot.quant.vol_ratio.toFixed(2)}x</b> ({snapshot.quant.vol_regime})</span>
          <span>KER10: <b>{snapshot.quant.ker10.toFixed(2)}</b></span>
          <span>RVOL20: <b>{snapshot.quant.rvol20.toFixed(2)}x</b></span>
          <span>ADR: <b>{snapshot.quant.adr14.toFixed(2)}</b> (<b>%{snapshot.quant.adr_pct.toFixed(0)}</b>)</span>
          <span>Spread/SL: <b>%{snapshot.quant.spread_to_sl_pct.toFixed(2)}</b></span>
          <span className={snapshot.quant.stale_3h_warning ? "quant-warn" : ""}>
            Süre: <b>{snapshot.quant.hold_hours.toFixed(1)}h</b>
            {snapshot.quant.stale_3h_warning ? " · 3h+ BAYAT!" : ""}
          </span>
        </div>
      )}
    </section>
  );
};
