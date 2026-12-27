// Tarih / Saat: 2026-12-17 22:22 (+03:00)
/**
 * Custom Canvas Series Primitive for TradingView Lightweight Charts v4.
 * Renders SMC Trade Plan boxes (Risk/Reward/Trail), Killzones, ORB15,
 * Demand/Supply OB, FVG, PDH/PDL/EQ, 1H Hi/Lo, and Left/Right Price/R pills.
 */

import type {
  IChartApi,
  ISeriesApi,
  ISeriesPrimitive,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from "lightweight-charts";
import type { BoxOverlay, LayerVisibility, LineOverlay } from "../types";

function _boxLayerVisible(kind: string, layers: LayerVisibility): boolean {
  if (kind.startsWith("plan_")) return layers.tradePlan;
  if (kind === "fvg" || kind === "ob") return layers.fvgOb;
  if (kind === "kz" || kind === "orb") return layers.killzones;
  return true;
}

function _lineLayerVisible(kind: string, layers: LayerVisibility): boolean {
  if (kind.startsWith("paper_")) return layers.paper;
  if (
    kind === "entry" ||
    kind === "sl" ||
    kind === "be_lock" ||
    kind === "tp1" ||
    kind === "tp2" ||
    kind.startsWith("p50_")
  ) {
    return layers.tradePlan;
  }
  if (kind === "pdh" || kind === "pdl" || kind === "pd_mid" || kind === "h1_hi" || kind === "h1_lo") {
    return layers.levels;
  }
  return true;
}

class OverlayPaneRenderer implements ISeriesPrimitivePaneRenderer {
  private _chart: IChartApi | null = null;
  private _series: ISeriesApi<SeriesType> | null = null;
  private _boxes: BoxOverlay[] = [];
  private _lines: LineOverlay[] = [];
  private _layers: LayerVisibility = {
    tradePlan: true,
    fvgOb: true,
    killzones: true,
    levels: true,
    paper: true,
  };
  private _barSeconds = 900;
  private _lastTime = 0;

  update(
    chart: IChartApi | null,
    series: ISeriesApi<SeriesType> | null,
    boxes: BoxOverlay[],
    lines: LineOverlay[],
    layers: LayerVisibility,
    barSeconds: number,
    lastTime: number
  ) {
    this._chart = chart;
    this._series = series;
    this._boxes = boxes;
    this._lines = lines;
    this._layers = layers;
    this._barSeconds = barSeconds > 0 ? barSeconds : 900;
    this._lastTime = lastTime;
  }

  private _coordX(t: number, extendBars: number): number | null {
    if (!this._chart) return null;
    const ts = this._chart.timeScale();
    const xBase = ts.timeToCoordinate(t as unknown as Time);
    if (xBase === null) return null;
    if (!extendBars || extendBars <= 0) return xBase;

    // Estimate single-bar pixel width cleanly from timeScale spacing
    const prevT = (this._lastTime > 0 ? this._lastTime : t) - this._barSeconds;
    const nextT = this._lastTime > 0 ? this._lastTime : t;
    const xPrev = ts.timeToCoordinate(prevT as unknown as Time);
    const xNext = ts.timeToCoordinate(nextT as unknown as Time);
    const barPx = xPrev !== null && xNext !== null && xNext > xPrev ? xNext - xPrev : 8;
    return xBase + extendBars * barPx;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer["draw"]>[0]): void {
    if (!this._chart || !this._series) return;
    target.useMediaCoordinateSpace((scope) => {
      const ctx = scope.context;
      const w = scope.mediaSize.width;
      const h = scope.mediaSize.height;
      const series = this._series!;
      const ts = this._chart!.timeScale();

      ctx.save();

      // 1. Render Boxes sorted by priority (kz/orb -> ob/fvg -> plan_*)
      const zOrder = (k: string) =>
        k === "kz" || k === "orb" ? 0 : k === "ob" || k === "fvg" ? 1 : 2;
      const sortedBoxes = [...this._boxes].sort((a, b) => zOrder(a.kind) - zOrder(b.kind));

      for (const b of sortedBoxes) {
        if (!_boxLayerVisible(b.kind, this._layers)) continue;
        const x1Raw = ts.timeToCoordinate(b.time1 as unknown as Time);
        const x2Raw = this._coordX(b.time2, b.extend_right_bars);
        const y1Raw = series.priceToCoordinate(b.price1);
        const y2Raw = series.priceToCoordinate(b.price2);

        if (y1Raw === null || y2Raw === null) continue;
        const x1 = x1Raw !== null ? x1Raw : 0;
        const x2 = x2Raw !== null ? x2Raw : w;
        const left = Math.max(-4, Math.min(x1, x2));
        const right = Math.min(w + 4, Math.max(x1, x2));
        const top = Math.min(y1Raw, y2Raw);
        const bottom = Math.max(y1Raw, y2Raw);

        if (right < 0 || left > w || bottom < 0 || top > h) continue;
        const bw = Math.max(2, right - left);
        const bh = Math.max(2, bottom - top);

        ctx.fillStyle = b.fill;
        ctx.fillRect(left, top, bw, bh);

        if (b.border && b.border !== "transparent") {
          ctx.strokeStyle = b.border;
          ctx.lineWidth = b.kind.startsWith("plan_") ? 1.2 : 1;
          ctx.strokeRect(left, top, bw, bh);
        }

        if (b.label && bw > 26 && bh > 12) {
          ctx.font = "600 10px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
          ctx.fillStyle = b.text_color || "#d1d4dc";
          ctx.textBaseline = "top";
          ctx.textAlign = "left";
          const padX = 5;
          const padY = 3;
          ctx.fillText(b.label, left + padX, top + padY, Math.max(12, bw - padX * 2));
        }
      }

      // 2. Render Horizontal Trade Plan & Pool Lines + Price/R Pills
      for (const ln of this._lines) {
        if (!_lineLayerVisible(ln.kind, this._layers)) continue;
        const y = series.priceToCoordinate(ln.price);
        if (y === null || y < -20 || y > h + 20) continue;

        const x1Raw = ts.timeToCoordinate(ln.time1 as unknown as Time);
        const x2Raw = this._coordX(ln.time2, ln.extend_right_bars);
        const x1 = Math.max(0, x1Raw !== null ? x1Raw : 0);
        const x2 = Math.min(w - 4, x2Raw !== null ? x2Raw : w - 12);
        if (x2 <= x1 + 2) continue;

        ctx.save();
        ctx.strokeStyle = ln.color;
        ctx.lineWidth = Math.max(1, ln.width || 1);
        if (ln.style === "dashed") {
          ctx.setLineDash([5, 4]);
        } else if (ln.style === "dotted") {
          ctx.setLineDash([2, 3]);
        } else {
          ctx.setLineDash([]);
        }
        ctx.beginPath();
        ctx.moveTo(x1, y);
        ctx.lineTo(x2, y);
        ctx.stroke();
        ctx.restore();

        if (ln.label) {
          ctx.font = "700 10px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
          const txtW = ctx.measureText(ln.label).width;
          const pillW = txtW + 10;
          const pillH = 15;
          const isLeft = ln.label_side === "left";
          let pillX = isLeft ? Math.max(4, x1 - pillW - 4) : Math.min(w - pillW - 4, x2 + 4);
          if (!isLeft && pillX < x1) pillX = x2 - pillW;
          const pillY = y - pillH / 2;

          ctx.fillStyle = ln.color;
          ctx.beginPath();
          ctx.roundRect(pillX, pillY, pillW, pillH, 3);
          ctx.fill();

          ctx.fillStyle = ln.text_color || "#ffffff";
          ctx.textBaseline = "middle";
          ctx.textAlign = "left";
          ctx.fillText(ln.label, pillX + 5, y + 0.5);
        }
      }

      ctx.restore();
    });
  }
}

class OverlayPaneView implements ISeriesPrimitivePaneView {
  private _renderer = new OverlayPaneRenderer();

  update(
    chart: IChartApi | null,
    series: ISeriesApi<SeriesType> | null,
    boxes: BoxOverlay[],
    lines: LineOverlay[],
    layers: LayerVisibility,
    barSeconds: number,
    lastTime: number
  ) {
    this._renderer.update(chart, series, boxes, lines, layers, barSeconds, lastTime);
  }

  zOrder(): "top" | "bottom" | "normal" {
    return "normal";
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return this._renderer;
  }
}

export class BoxOverlayPrimitive implements ISeriesPrimitive<Time> {
  private _chart: IChartApi | null = null;
  private _series: ISeriesApi<SeriesType> | null = null;
  private _requestUpdate: (() => void) | null = null;
  private _paneView = new OverlayPaneView();

  private _boxes: BoxOverlay[] = [];
  private _lines: LineOverlay[] = [];
  private _layers: LayerVisibility = {
    tradePlan: true,
    fvgOb: true,
    killzones: true,
    levels: true,
    paper: true,
  };
  private _barSeconds = 900;
  private _lastTime = 0;

  attached(param: SeriesAttachedParameter<Time>): void {
    this._chart = param.chart;
    this._series = param.series;
    this._requestUpdate = param.requestUpdate;
    this._syncView();
  }

  detached(): void {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }

  setData(
    boxes: BoxOverlay[],
    lines: LineOverlay[],
    layers: LayerVisibility,
    barSeconds: number,
    lastTime: number
  ): void {
    this._boxes = boxes;
    this._lines = lines;
    this._layers = layers;
    this._barSeconds = barSeconds;
    this._lastTime = lastTime;
    this._syncView();
    this._requestUpdate?.();
  }

  updateAllViews(): void {
    this._syncView();
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return [this._paneView];
  }

  private _syncView(): void {
    this._paneView.update(
      this._chart,
      this._series,
      this._boxes,
      this._lines,
      this._layers,
      this._barSeconds,
      this._lastTime
    );
  }
}
