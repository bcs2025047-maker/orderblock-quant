import type {
  IChartApi,
  ISeriesApi,
  ISeriesPrimitive,
  ISeriesPrimitivePaneRenderer,
  ISeriesPrimitivePaneView,
  SeriesAttachedParameter,
  Time,
  UTCTimestamp,
} from "lightweight-charts";

export interface CanvasZone {
  startTime: UTCTimestamp;
  low: number;
  high: number;
  fillColor: string;
  borderColor: string;
  dashed?: boolean;
  label: string;
  labelColor: string;
}

class ZonePaneRenderer implements ISeriesPrimitivePaneRenderer {
  private _zones: CanvasZone[];
  private _chart: IChartApi | null;
  private _series: ISeriesApi<"Candlestick"> | null;

  constructor(
    zones: CanvasZone[],
    chart: IChartApi | null,
    series: ISeriesApi<"Candlestick"> | null
  ) {
    this._zones = zones;
    this._chart = chart;
    this._series = series;
  }

  draw(target: Parameters<ISeriesPrimitivePaneRenderer["draw"]>[0]): void {
    if (!this._chart || !this._series || this._zones.length === 0) return;

    const timeScale = this._chart.timeScale();
    const visibleRange = timeScale.getVisibleRange();

    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hRatio = scope.horizontalPixelRatio;
      const vRatio = scope.verticalPixelRatio;
      const rightEdgePx = scope.bitmapSize.width;

      ctx.save();
      for (const zone of this._zones) {
        const yHigh = this._series!.priceToCoordinate(zone.high);
        const yLow = this._series!.priceToCoordinate(zone.low);
        if (yHigh === null || yLow === null) continue;

        let xStart = timeScale.timeToCoordinate(zone.startTime);
        if (xStart === null) {
          // If the zone started before the left edge of the visible window, anchor at x = 0
          if (
            visibleRange &&
            Number(zone.startTime) <= Number(visibleRange.from)
          ) {
            xStart = 0 as typeof xStart;
          } else {
            continue;
          }
        }

        const x1 = Math.max(0, Math.round(Number(xStart) * hRatio));
        const y1 = Math.round(Math.min(yHigh, yLow) * vRatio);
        const y2 = Math.round(Math.max(yHigh, yLow) * vRatio);
        const width = Math.max(1, rightEdgePx - x1);
        const height = Math.max(2, y2 - y1);

        ctx.fillStyle = zone.fillColor;
        ctx.fillRect(x1, y1, width, height);

        ctx.strokeStyle = zone.borderColor;
        ctx.lineWidth = Math.max(1, Math.round(hRatio));
        ctx.setLineDash(zone.dashed ? [5 * hRatio, 4 * hRatio] : []);
        ctx.strokeRect(x1 + 0.5, y1 + 0.5, width - 1, height - 1);

        if (zone.label && height >= 11 * vRatio) {
          ctx.setLineDash([]);
          ctx.font = `${Math.round(10 * vRatio)}px JetBrains Mono, Consolas, monospace`;
          ctx.fillStyle = zone.labelColor;
          ctx.textAlign = "right";
          ctx.textBaseline = "middle";
          ctx.fillText(zone.label, rightEdgePx - 8 * hRatio, y1 + height / 2);
        }
      }
      ctx.restore();
    });
  }
}

class ZonePaneView implements ISeriesPrimitivePaneView {
  private _source: ZonePrimitive;

  constructor(source: ZonePrimitive) {
    this._source = source;
  }

  renderer(): ISeriesPrimitivePaneRenderer {
    return new ZonePaneRenderer(
      this._source.zones,
      this._source.chart,
      this._source.series
    );
  }
}

export class ZonePrimitive implements ISeriesPrimitive<Time> {
  public chart: IChartApi | null = null;
  public series: ISeriesApi<"Candlestick"> | null = null;
  public zones: CanvasZone[] = [];

  private _requestUpdate?: () => void;
  private _paneViews: ZonePaneView[];

  constructor() {
    this._paneViews = [new ZonePaneView(this)];
  }

  attached(param: SeriesAttachedParameter<Time>): void {
    this.chart = param.chart;
    this.series = param.series as ISeriesApi<"Candlestick">;
    this._requestUpdate = param.requestUpdate;
  }

  detached(): void {
    this.chart = null;
    this.series = null;
    this._requestUpdate = undefined;
  }

  paneViews(): readonly ISeriesPrimitivePaneView[] {
    return this._paneViews;
  }

  setZones(zones: CanvasZone[]): void {
    this.zones = zones;
    this._requestUpdate?.();
  }
}