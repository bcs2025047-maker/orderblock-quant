import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { IST_OFFSET_SEC, shortSymbol } from "../lib/api";
import { ZonePrimitive, type CanvasZone } from "../lib/ZonePrimitive";
import type {
  CandleBar,
  ChartLayerToggles,
  ChartSnapshot,
} from "../types/market";

interface QuantChartProps {
  snapshot: ChartSnapshot | null;
  layers: ChartLayerToggles;
  onToggleLayer: (key: keyof ChartLayerToggles) => void;
}

function sanitizeCandles(candles: CandleBar[] | null | undefined): CandleBar[] {
  if (!Array.isArray(candles) || candles.length === 0) return [];

  const byTime = new Map<number, CandleBar>();
  for (const c of candles) {
    if (
      !c ||
      typeof c.time !== "number" ||
      !Number.isFinite(c.time) ||
      typeof c.open !== "number" ||
      !Number.isFinite(c.open) ||
      typeof c.high !== "number" ||
      !Number.isFinite(c.high) ||
      typeof c.low !== "number" ||
      !Number.isFinite(c.low) ||
      typeof c.close !== "number" ||
      !Number.isFinite(c.close) ||
      c.open <= 0 ||
      c.high <= 0 ||
      c.low <= 0 ||
      c.close <= 0
    ) {
      continue;
    }

    const t = Math.floor(c.time);
    const high = Math.max(c.open, c.high, c.low, c.close);
    const low = Math.min(c.open, c.high, c.low, c.close);
    const volume =
      typeof c.volume === "number" && Number.isFinite(c.volume) && c.volume >= 0
        ? c.volume
        : 0;

    byTime.set(t, {
      time: t,
      open: c.open,
      high,
      low,
      close: c.close,
      volume,
    });
  }

  return Array.from(byTime.values()).sort((a, b) => a.time - b.time);
}

export function QuantChart({
  snapshot,
  layers,
  onToggleLayer,
}: QuantChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const zonePrimitiveRef = useRef<ZonePrimitive | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const lastFittedSymbolRef = useRef<string | null>(null);

  // Initialize Lightweight Charts instance once
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      layout: {
        background: { type: ColorType.Solid, color: "#090d16" },
        textColor: "#94a3b8",
        fontFamily: "JetBrains Mono, Consolas, monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#131c2e" },
        horzLines: { color: "#131c2e" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#334155", labelBackgroundColor: "#1e293b" },
        horzLine: { color: "#334155", labelBackgroundColor: "#1e293b" },
      },
      rightPriceScale: {
        borderColor: "#1e293b",
      },
      timeScale: {
        borderColor: "#1e293b",
        timeVisible: true,
        secondsVisible: false,
      },
      width: el.clientWidth,
      height: el.clientHeight,
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#f43f5e",
      borderUpColor: "#10b981",
      borderDownColor: "#f43f5e",
      wickUpColor: "#10b981",
      wickDownColor: "#f43f5e",
    });

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    const zonePrimitive = new ZonePrimitive();
    candleSeries.attachPrimitive(zonePrimitive);

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;
    zonePrimitiveRef.current = zonePrimitive;

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        chart.applyOptions({
          width: Math.floor(width),
          height: Math.floor(height),
        });
      }
    });
    resizeObserver.observe(el);

    return () => {
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      zonePrimitiveRef.current = null;
      priceLinesRef.current = [];
      lastFittedSymbolRef.current = null;
    };
  }, []);

  // Push incoming snapshot + zones + liquidity lines onto the canvas
  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    const volumeSeries = volumeSeriesRef.current;
    const zonePrimitive = zonePrimitiveRef.current;
    const chart = chartRef.current;

    if (!snapshot || !candleSeries || !volumeSeries || !zonePrimitive || !chart) {
      return;
    }

    const cleanCandles = sanitizeCandles(snapshot.candles);

    const candles = cleanCandles.map((c) => ({
      time: (c.time + IST_OFFSET_SEC) as UTCTimestamp,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }));

    const volumes = cleanCandles.map((c) => ({
      time: (c.time + IST_OFFSET_SEC) as UTCTimestamp,
      value: c.volume,
      color:
        c.close >= c.open
          ? "rgba(16, 185, 129, 0.25)"
          : "rgba(244, 63, 94, 0.25)",
    }));

    try {
      candleSeries.setData(candles);
      volumeSeries.setData(volumes);
    } catch (err) {
      console.error("Chart series setData failed:", err);
      return;
    }

    // Fit content automatically only after valid candles arrive for this symbol
    if (
      cleanCandles.length > 0 &&
      lastFittedSymbolRef.current !== snapshot.symbol
    ) {
      lastFittedSymbolRef.current = snapshot.symbol;
      chart.timeScale().fitContent();
    }

    // Build Order Block + HTF + FVG canvas boxes (deduplicated & validated)
    const zones: CanvasZone[] = [];
    const seenZoneKeys = new Set<string>();

    if (layers.obHtf) {
      for (const ob of snapshot.order_blocks_htf ?? []) {
        if (
          ob.status === "MITIGATED" ||
          !Number.isFinite(ob.origin_ts) ||
          !Number.isFinite(ob.zone_low) ||
          !Number.isFinite(ob.zone_high)
        ) {
          continue;
        }
        const key = `htf:${ob.timeframe}:${ob.direction}:${ob.origin_ts}:${ob.zone_low}:${ob.zone_high}`;
        if (seenZoneKeys.has(key)) continue;
        seenZoneKeys.add(key);

        const isBull = ob.direction === "BULLISH";
        zones.push({
          startTime: (Math.floor(ob.origin_ts) + IST_OFFSET_SEC) as UTCTimestamp,
          low: Math.min(ob.zone_low, ob.zone_high),
          high: Math.max(ob.zone_low, ob.zone_high),
          fillColor: isBull
            ? "rgba(56, 189, 248, 0.08)"
            : "rgba(192, 132, 252, 0.08)",
          borderColor: isBull
            ? "rgba(56, 189, 248, 0.45)"
            : "rgba(192, 132, 252, 0.45)",
          dashed: true,
          label: `${ob.timeframe.toUpperCase()} ${ob.direction} HTF`,
          labelColor: isBull ? "#7dd3fc" : "#d8b4fe",
        });
      }
    }

    if (layers.fvg) {
      for (const fvg of snapshot.fvgs_5m ?? []) {
        if (
          fvg.mitigated ||
          !Number.isFinite(fvg.timestamp) ||
          !Number.isFinite(fvg.low) ||
          !Number.isFinite(fvg.high)
        ) {
          continue;
        }
        const key = `fvg:${fvg.direction}:${fvg.timestamp}:${fvg.low}:${fvg.high}`;
        if (seenZoneKeys.has(key)) continue;
        seenZoneKeys.add(key);

        const isBull = fvg.direction === "BULLISH";
        zones.push({
          startTime: (Math.floor(fvg.timestamp) + IST_OFFSET_SEC) as UTCTimestamp,
          low: Math.min(fvg.low, fvg.high),
          high: Math.max(fvg.low, fvg.high),
          fillColor: isBull
            ? "rgba(16, 185, 129, 0.09)"
            : "rgba(244, 63, 94, 0.09)",
          borderColor: isBull
            ? "rgba(16, 185, 129, 0.28)"
            : "rgba(244, 63, 94, 0.28)",
          dashed: true,
          label: "FVG",
          labelColor: isBull ? "#6ee7b7" : "#fda4af",
        });
      }
    }

    if (layers.ob5m) {
      for (const ob of snapshot.order_blocks_5m ?? []) {
        if (
          ob.status === "MITIGATED" ||
          !Number.isFinite(ob.origin_ts) ||
          !Number.isFinite(ob.zone_low) ||
          !Number.isFinite(ob.zone_high)
        ) {
          continue;
        }
        const key = `5m:${ob.direction}:${ob.origin_ts}:${ob.zone_low}:${ob.zone_high}`;
        if (seenZoneKeys.has(key)) continue;
        seenZoneKeys.add(key);

        const isBreaker = ob.status === "BREAKER";
        const isBull = ob.direction === "BULLISH";
        const hasMtf = (ob.confluence_parents?.length ?? 0) > 0;

        zones.push({
          startTime: (Math.floor(ob.origin_ts) + IST_OFFSET_SEC) as UTCTimestamp,
          low: Math.min(ob.zone_low, ob.zone_high),
          high: Math.max(ob.zone_low, ob.zone_high),
          fillColor: isBreaker
            ? "rgba(245, 158, 11, 0.16)"
            : isBull
            ? "rgba(16, 185, 129, 0.18)"
            : "rgba(244, 63, 94, 0.18)",
          borderColor: isBreaker
            ? "rgba(245, 158, 11, 0.8)"
            : isBull
            ? "rgba(16, 185, 129, 0.75)"
            : "rgba(244, 63, 94, 0.75)",
          dashed: isBreaker,
          label: `${isBull ? "BULL" : "BEAR"} OB | ${ob.status}${
            hasMtf ? " | MTF" : ""
          }`,
          labelColor: isBreaker ? "#fcd34d" : isBull ? "#6ee7b7" : "#fda4af",
        });
      }
    }

    zonePrimitive.setZones(zones);

    // Clear old price lines and re-draw Liquidity Pools + VWAP
    for (const line of priceLinesRef.current) {
      candleSeries.removePriceLine(line);
    }
    priceLinesRef.current = [];

    if (layers.liquidity) {
      for (const pool of snapshot.liquidity_pools ?? []) {
        if (!Number.isFinite(pool.price) || pool.price <= 0) continue;
        const isBuySide = pool.side === "BUY_SIDE";
        const line = candleSeries.createPriceLine({
          price: pool.price,
          color: isBuySide ? "#f59e0b" : "#38bdf8",
          lineWidth: 1,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: pool.kind,
        });
        priceLinesRef.current.push(line);
      }
    }

    if (
      layers.vwap &&
      snapshot.xray &&
      Number.isFinite(snapshot.xray.vwap) &&
      snapshot.xray.vwap > 0
    ) {
      const vwapLine = candleSeries.createPriceLine({
        price: snapshot.xray.vwap,
        color: "#e2e8f0",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: "VWAP",
      });
      priceLinesRef.current.push(vwapLine);
    }
  }, [snapshot, layers]);

  const xray = snapshot?.xray;
  const toggleItems: { key: keyof ChartLayerToggles; label: string }[] = [
    { key: "ob5m", label: "5m OBs" },
    { key: "obHtf", label: "HTF Zones" },
    { key: "fvg", label: "FVGs" },
    { key: "liquidity", label: "Liquidity" },
    { key: "vwap", label: "VWAP" },
  ];

  return (
    <section className="flex-1 flex flex-col min-w-0 h-full bg-[#090d16]">
      {/* Chart Toolbar */}
      <div className="h-11 shrink-0 border-b border-slate-800 px-4 flex items-center justify-between gap-3 bg-[#0b101b]">
        <div className="flex items-center gap-3 font-mono tabular-nums min-w-0">
          <span className="text-sm font-bold text-slate-100">
            {snapshot ? shortSymbol(snapshot.symbol) : "Loading..."}
          </span>
          <span className="text-[11px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
            5m IST
          </span>
          {xray && (
            <>
              <span className="text-sm font-semibold text-slate-100">
                {xray.ltp.toFixed(2)}
              </span>
              <span
                className={`text-xs ${
                  xray.change_pct >= 0 ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {xray.change_pct >= 0 ? "+" : ""}
                {xray.change_pct.toFixed(2)}%
              </span>
              <span
                className={`text-[10px] px-2 py-0.5 rounded border ${
                  xray.regime === "BULLISH"
                    ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
                    : xray.regime === "BEARISH"
                    ? "bg-rose-500/15 text-rose-300 border-rose-500/40"
                    : "bg-amber-500/15 text-amber-300 border-amber-500/40"
                }`}
              >
                {xray.regime} {xray.score.toFixed(1)}
              </span>
            </>
          )}
        </div>

        {/* Layer Toggles */}
        <div className="flex items-center gap-1.5">
          {toggleItems.map((item) => {
            const active = layers[item.key];
            return (
              <button
                key={item.key}
                onClick={() => onToggleLayer(item.key)}
                className={`px-2 py-1 text-[11px] font-mono rounded border transition ${
                  active
                    ? "bg-slate-800 text-slate-100 border-slate-600"
                    : "bg-transparent text-slate-500 border-slate-800 hover:text-slate-300"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Canvas Container */}
      <div ref={containerRef} className="flex-1 w-full min-h-0" />
    </section>
  );
}