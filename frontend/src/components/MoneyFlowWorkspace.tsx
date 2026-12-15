import { useEffect, useMemo, useState } from "react";
import { fetchMoneyFlow, WS_BASE } from "../lib/api";
import type {
  MoneyFlowSector,
  MoneyFlowSnapshot,
  MoneyFlowStock,
} from "../types/market";

interface MoneyFlowWorkspaceProps {
  onSelectSymbol: (symbol: string) => void;
}

type MetricKey = "net_flow_cr" | "strength" | "change_pct";
type SectorView = "bars" | "heatmap";
type StockView = "split" | "all";

function formatCr(val: number): string {
  const sign = val > 0 ? "+" : "";
  if (Math.abs(val) >= 1000) return `${sign}₹${(val / 1000).toFixed(2)}k Cr`;
  return `${sign}₹${val.toFixed(1)} Cr`;
}

function RankDeltaBadge({ delta }: { delta: number }) {
  if (delta > 0) {
    return (
      <span className="text-[9px] font-mono text-emerald-400">▲{delta}</span>
    );
  }
  if (delta < 0) {
    return (
      <span className="text-[9px] font-mono text-rose-400">
        ▼{Math.abs(delta)}
      </span>
    );
  }
  return <span className="text-[9px] font-mono text-slate-600">•</span>;
}

export function MoneyFlowWorkspace({
  onSelectSymbol,
}: MoneyFlowWorkspaceProps) {
  const [snapshot, setSnapshot] = useState<MoneyFlowSnapshot | null>(null);
  const [selectedSector, setSelectedSector] = useState<string | null>(null);
  const [metric, setMetric] = useState<MetricKey>("net_flow_cr");
  const [sectorView, setSectorView] = useState<SectorView>("bars");
  const [stockView, setStockView] = useState<StockView>("split");
  const [query, setQuery] = useState("");
  const [hoveredDot, setHoveredDot] = useState<MoneyFlowStock | null>(null);

  useEffect(() => {
    fetchMoneyFlow().then((data) => {
      if (data) setSnapshot(data);
    });

    let ws: WebSocket | null = null;
    let timer: number | null = null;
    let unmounted = false;

    const connect = () => {
      ws = new WebSocket(`${WS_BASE}/ws/moneyflow`);
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "moneyflow" && msg.data) {
            setSnapshot(msg.data as MoneyFlowSnapshot);
          }
        } catch {
          // Ignore malformed frames
        }
      };
      ws.onclose = () => {
        if (!unmounted) timer = window.setTimeout(connect, 2000);
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      unmounted = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, []);

  const sectors: MoneyFlowSector[] = useMemo(() => {
    if (!snapshot) return [];
    const list = [...snapshot.sectors];
    if (metric === "strength") {
      list.sort((a, b) => b.avg_strength - a.avg_strength);
    } else if (metric === "change_pct") {
      list.sort((a, b) => b.avg_change_pct - a.avg_change_pct);
    } else {
      list.sort((a, b) => b.net_flow_cr - a.net_flow_cr);
    }
    return list;
  }, [snapshot, metric]);

  const maxSectorAbs = useMemo(() => {
    if (sectors.length === 0) return 1;
    return Math.max(
      1,
      ...sectors.map((s) =>
        Math.abs(
          metric === "net_flow_cr"
            ? s.net_flow_cr
            : metric === "strength"
            ? s.avg_strength
            : s.avg_change_pct
        )
      )
    );
  }, [sectors, metric]);

  const filterStock = (s: MoneyFlowStock): boolean => {
    if (selectedSector && s.sector !== selectedSector) return false;
    const q = query.trim().toUpperCase();
    if (!q) return true;
    return (
      s.short.includes(q) ||
      s.symbol.toUpperCase().includes(q) ||
      s.sector.includes(q)
    );
  };

  const filteredStocks = useMemo(() => {
    if (!snapshot) return [];
    return snapshot.all_stocks.filter(filterStock);
  }, [snapshot, selectedSector, query]);

  const inflows = useMemo(() => {
    return [...filteredStocks]
      .filter((s) =>
        metric === "net_flow_cr"
          ? s.net_flow_cr >= 0
          : metric === "strength"
          ? s.strength >= 0
          : s.change_pct >= 0
      )
      .sort((a, b) => b[metric] - a[metric]);
  }, [filteredStocks, metric]);

  const outflows = useMemo(() => {
    return [...filteredStocks]
      .filter((s) =>
        metric === "net_flow_cr"
          ? s.net_flow_cr < 0
          : metric === "strength"
          ? s.strength < 0
          : s.change_pct < 0
      )
      .sort((a, b) => a[metric] - b[metric]);
  }, [filteredStocks, metric]);

  const maxStockAbs = useMemo(() => {
    if (filteredStocks.length === 0) return 1;
    return Math.max(1, ...filteredStocks.map((s) => Math.abs(s[metric])));
  }, [filteredStocks, metric]);

  // Whole-market dot strip sorted by sector then strength
  const stripDots = useMemo(() => {
    if (!snapshot) return [];
    const base = selectedSector
      ? snapshot.all_stocks.filter((s) => s.sector === selectedSector)
      : snapshot.all_stocks;
    return [...base].sort((a, b) =>
      a.sector === b.sector
        ? b.change_pct - a.change_pct
        : a.sector.localeCompare(b.sector)
    );
  }, [snapshot, selectedSector]);

  const breadth = snapshot?.breadth;
  const advPct =
    breadth && breadth.total > 0 ? (breadth.advances / breadth.total) * 100 : 50;
  const decPct =
    breadth && breadth.total > 0 ? (breadth.declines / breadth.total) * 100 : 50;

  const sentimentStyle = !breadth
    ? "bg-slate-800 text-slate-400 border-slate-700"
    : breadth.sentiment_score >= 12
    ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
    : breadth.sentiment_score <= -12
    ? "bg-rose-500/15 text-rose-300 border-rose-500/40"
    : "bg-amber-500/15 text-amber-300 border-amber-500/40";

  return (
    <div className="flex-1 flex flex-col min-h-0 overflow-hidden bg-[#090d16]">
      {/* Top Breadth & Controls Bar */}
      <div className="shrink-0 border-b border-slate-800 bg-[#0b101b] px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-4 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Live Money Flow
            </span>
            <span
              className={`px-2 py-0.5 text-[10px] font-mono font-semibold rounded border ${sentimentStyle}`}
            >
              {breadth?.sentiment_label ?? "WAITING FOR FEED"}
            </span>
          </div>

          {/* Market Breadth Bar */}
          <div className="flex items-center gap-2 text-xs font-mono tabular-nums">
            <span className="text-emerald-400">
              ADV {breadth?.advances ?? 0}
            </span>
            <div className="w-28 h-2 bg-slate-900 rounded-full overflow-hidden flex border border-slate-800">
              <div
                className="h-full bg-emerald-500 transition-all duration-300"
                style={{ width: `${advPct}%` }}
              />
              <div
                className="h-full bg-rose-500 transition-all duration-300 ml-auto"
                style={{ width: `${decPct}%` }}
              />
            </div>
            <span className="text-rose-400">DEC {breadth?.declines ?? 0}</span>
          </div>

          {/* Net Capital Flow & RVOL */}
          <div className="hidden lg:flex items-center gap-4 text-xs font-mono tabular-nums text-slate-400">
            <span>
              NET FLOW{" "}
              <strong
                className={
                  (breadth?.net_flow_cr ?? 0) >= 0
                    ? "text-emerald-400"
                    : "text-rose-400"
                }
              >
                {formatCr(breadth?.net_flow_cr ?? 0)}
              </strong>
            </span>
            <span>
              AVG RVOL{" "}
              <strong className="text-sky-300">
                {(breadth?.avg_rvol ?? 0).toFixed(2)}x
              </strong>
            </span>
            <span>
              ACTIVE{" "}
              <strong className="text-slate-200">{breadth?.total ?? 0}</strong>
            </span>
          </div>
        </div>

        {/* Right Controls */}
        <div className="flex items-center gap-2 flex-wrap">
          {selectedSector && (
            <button
              onClick={() => setSelectedSector(null)}
              className="px-2 py-1 text-[11px] font-mono rounded bg-sky-500/20 text-sky-300 border border-sky-500/40 hover:bg-sky-500/30 transition"
            >
              {selectedSector} ×
            </button>
          )}

          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter stock or sector..."
            className="w-44 bg-slate-950 border border-slate-800 rounded px-2.5 py-1 text-xs font-mono text-slate-200 placeholder-slate-500 focus:outline-none focus:border-slate-600"
          />

          <div className="flex items-center gap-0.5 bg-slate-950 p-0.5 rounded border border-slate-800">
            {(
              [
                ["net_flow_cr", "FLOW ₹Cr"],
                ["strength", "STRENGTH"],
                ["change_pct", "CHG %"],
              ] as [MetricKey, string][]
            ).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setMetric(k)}
                className={`px-2 py-1 text-[10px] font-mono rounded transition ${
                  metric === k
                    ? "bg-slate-800 text-slate-100 border border-slate-600"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Whole-Market Breadth Dot Strip (OrderBlock signature view) */}
      <div className="shrink-0 border-b border-slate-800 bg-[#0a0f1a] px-4 py-2">
        <div className="flex items-center justify-between mb-1">
          <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">
            Whole-Market Pulse Strip{" "}
            {selectedSector ? `(${selectedSector})` : "(NSE F&O Universe)"}
          </span>
          <span className="text-[10px] font-mono text-slate-400 h-4">
            {hoveredDot ? (
              <span>
                <strong className="text-slate-100">{hoveredDot.short}</strong>{" "}
                <span className="text-slate-500">[{hoveredDot.sector}]</span>{" "}
                <span
                  className={
                    hoveredDot.change_pct >= 0
                      ? "text-emerald-400"
                      : "text-rose-400"
                  }
                >
                  {hoveredDot.change_pct >= 0 ? "+" : ""}
                  {hoveredDot.change_pct.toFixed(2)}%
                </span>{" "}
                •{" "}
                <span
                  className={
                    hoveredDot.net_flow_cr >= 0
                      ? "text-emerald-300"
                      : "text-rose-300"
                  }
                >
                  {formatCr(hoveredDot.net_flow_cr)}
                </span>{" "}
                • RVOL {hoveredDot.rvol.toFixed(1)}x
              </span>
            ) : (
              "Hover any dot for telemetry • Click to open 5m Order Block chart"
            )}
          </span>
        </div>

        <div className="relative h-14 w-full bg-slate-950/70 rounded border border-slate-800/80 overflow-hidden">
          <div className="absolute left-0 right-0 top-1/2 h-px bg-slate-700/80" />
          <span className="absolute left-1.5 top-1 text-[9px] font-mono text-emerald-500/70">
            +4%
          </span>
          <span className="absolute left-1.5 bottom-1 text-[9px] font-mono text-rose-500/70">
            -4%
          </span>

          {stripDots.length === 0 ? (
            <div className="h-full flex items-center justify-center text-[11px] font-mono text-slate-500">
              Waiting for live or replay symbols to warm up...
            </div>
          ) : (
            <svg
              viewBox="0 0 1000 60"
              preserveAspectRatio="none"
              className="w-full h-full"
            >
              {stripDots.map((dot, i) => {
                const x =
                  stripDots.length === 1
                    ? 500
                    : 20 + (i / (stripDots.length - 1)) * 960;
                const clamped = Math.max(-4.5, Math.min(4.5, dot.change_pct));
                const y = 30 - (clamped / 4.5) * 24;
                const r = Math.min(5.2, 2.2 + Math.min(dot.rvol, 3) * 0.85);
                const fill =
                  dot.change_pct > 0.2
                    ? "#10b981"
                    : dot.change_pct < -0.2
                    ? "#f43f5e"
                    : "#64748b";
                return (
                  <circle
                    key={dot.symbol}
                    cx={x}
                    cy={y}
                    r={hoveredDot?.symbol === dot.symbol ? r + 2 : r}
                    fill={fill}
                    fillOpacity={hoveredDot?.symbol === dot.symbol ? 1 : 0.82}
                    stroke={
                      hoveredDot?.symbol === dot.symbol ? "#e2e8f0" : "none"
                    }
                    strokeWidth={1.2}
                    className="cursor-pointer transition-all"
                    onMouseEnter={() => setHoveredDot(dot)}
                    onMouseLeave={() => setHoveredDot(null)}
                    onClick={() => onSelectSymbol(dot.symbol)}
                  />
                );
              })}
            </svg>
          )}
        </div>
      </div>

      {/* Main Split Workspace */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* LEFT: Sectoral Money Flow */}
        <section className="w-[42%] min-w-[360px] border-r border-slate-800 bg-[#0b101b] flex flex-col min-h-0">
          <div className="px-3.5 py-2 border-b border-slate-800 flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Sectoral Capital Flow
              </h3>
              <span className="text-[10px] font-mono text-slate-500">
                ({sectors.length} sectors)
              </span>
            </div>
            <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800">
              <button
                onClick={() => setSectorView("bars")}
                className={`px-2 py-0.5 text-[10px] font-mono rounded ${
                  sectorView === "bars"
                    ? "bg-slate-800 text-slate-100"
                    : "text-slate-400"
                }`}
              >
                BARS
              </button>
              <button
                onClick={() => setSectorView("heatmap")}
                className={`px-2 py-0.5 text-[10px] font-mono rounded ${
                  sectorView === "heatmap"
                    ? "bg-slate-800 text-slate-100"
                    : "text-slate-400"
                }`}
              >
                HEATMAP
              </button>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-3">
            {sectors.length === 0 ? (
              <div className="p-8 text-center text-xs font-mono text-slate-500">
                No sectoral flow data yet. Start Replay or connect FYERS during
                market hours.
              </div>
            ) : sectorView === "bars" ? (
              <div className="space-y-1.5">
                {sectors.map((sec) => {
                  const val =
                    metric === "net_flow_cr"
                      ? sec.net_flow_cr
                      : metric === "strength"
                      ? sec.avg_strength
                      : sec.avg_change_pct;
                  const pctWidth = Math.min(
                    100,
                    (Math.abs(val) / maxSectorAbs) * 100
                  );
                  const isPos = val >= 0;
                  const isSelected = selectedSector === sec.sector;

                  return (
                    <button
                      key={sec.sector}
                      onClick={() =>
                        setSelectedSector(isSelected ? null : sec.sector)
                      }
                      className={`w-full text-left px-2.5 py-2 rounded border transition ${
                        isSelected
                          ? "bg-slate-800/80 border-sky-500/60"
                          : "bg-slate-950/60 border-slate-800/80 hover:border-slate-700"
                      }`}
                    >
                      <div className="flex items-center justify-between text-[11px] font-mono mb-1.5">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-[10px] text-slate-500 w-4">
                            #{sec.rank}
                          </span>
                          <RankDeltaBadge delta={sec.rank_delta} />
                          <span className="font-semibold text-slate-100 truncate">
                            {sec.sector}
                          </span>
                          <span className="text-[10px] text-slate-500">
                            {sec.advances}/{sec.total}
                          </span>
                        </div>
                        <div className="flex items-center gap-2.5 tabular-nums shrink-0">
                          <span
                            className={`text-[10px] ${
                              sec.avg_change_pct >= 0
                                ? "text-emerald-400/90"
                                : "text-rose-400/90"
                            }`}
                          >
                            {sec.avg_change_pct >= 0 ? "+" : ""}
                            {sec.avg_change_pct.toFixed(2)}%
                          </span>
                          <span
                            className={`font-semibold w-20 text-right ${
                              isPos ? "text-emerald-400" : "text-rose-400"
                            }`}
                          >
                            {metric === "net_flow_cr"
                              ? formatCr(sec.net_flow_cr)
                              : metric === "strength"
                              ? `${val >= 0 ? "+" : ""}${val.toFixed(2)}`
                              : `${val >= 0 ? "+" : ""}${val.toFixed(2)}%`}
                          </span>
                        </div>
                      </div>

                      {/* Diverging Center-Axis Bar */}
                      <div className="grid grid-cols-2 items-center h-2 bg-slate-900 rounded overflow-hidden relative">
                        <div className="flex justify-end h-full border-r border-slate-700">
                          {!isPos && (
                            <div
                              className="h-full bg-gradient-to-l from-rose-500 to-rose-400 rounded-l transition-all duration-300"
                              style={{ width: `${pctWidth}%` }}
                            />
                          )}
                        </div>
                        <div className="flex justify-start h-full">
                          {isPos && (
                            <div
                              className="h-full bg-gradient-to-r from-emerald-500 to-emerald-400 rounded-r transition-all duration-300"
                              style={{ width: `${pctWidth}%` }}
                            />
                          )}
                        </div>
                      </div>

                      <div className="flex items-center justify-between text-[9px] font-mono text-slate-500 mt-1">
                        <span>
                          LEAD:{" "}
                          <strong className="text-emerald-400/80">
                            {sec.top_gainer}
                          </strong>
                        </span>
                        <span>RVOL {sec.avg_rvol.toFixed(1)}x</span>
                        <span>
                          LAG:{" "}
                          <strong className="text-rose-400/80">
                            {sec.top_loser}
                          </strong>
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            ) : (
              /* Sector Heatmap Tile View */
              <div className="grid grid-cols-2 xl:grid-cols-3 gap-2">
                {sectors.map((sec) => {
                  const val =
                    metric === "net_flow_cr"
                      ? sec.net_flow_cr
                      : metric === "strength"
                      ? sec.avg_strength
                      : sec.avg_change_pct;
                  const intensity = Math.min(1, Math.abs(val) / maxSectorAbs);
                  const isPos = val >= 0;
                  const isSelected = selectedSector === sec.sector;
                  const bg = isPos
                    ? `rgba(16, 185, 129, ${0.12 + intensity * 0.35})`
                    : `rgba(244, 63, 94, ${0.12 + intensity * 0.35})`;

                  return (
                    <button
                      key={sec.sector}
                      onClick={() =>
                        setSelectedSector(isSelected ? null : sec.sector)
                      }
                      style={{ backgroundColor: bg }}
                      className={`p-2.5 rounded border text-left transition ${
                        isSelected
                          ? "border-sky-400 ring-1 ring-sky-400/50"
                          : isPos
                          ? "border-emerald-500/30 hover:border-emerald-400/60"
                          : "border-rose-500/30 hover:border-rose-400/60"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-mono font-semibold text-slate-100 truncate">
                          {sec.sector}
                        </span>
                        <RankDeltaBadge delta={sec.rank_delta} />
                      </div>
                      <div
                        className={`text-sm font-mono font-bold mt-1 tabular-nums ${
                          isPos ? "text-emerald-300" : "text-rose-300"
                        }`}
                      >
                        {metric === "net_flow_cr"
                          ? formatCr(sec.net_flow_cr)
                          : `${val >= 0 ? "+" : ""}${val.toFixed(2)}${
                              metric === "change_pct" ? "%" : ""
                            }`}
                      </div>
                      <div className="flex items-center justify-between text-[10px] font-mono text-slate-300/80 mt-1">
                        <span>
                          {sec.advances}↑ {sec.declines}↓
                        </span>
                        <span>
                          {sec.avg_change_pct >= 0 ? "+" : ""}
                          {sec.avg_change_pct.toFixed(2)}%
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        {/* RIGHT: Stock-Level Institutional Money Flow Boards */}
        <section className="flex-1 flex flex-col min-w-0 min-h-0 bg-[#090d16]">
          <div className="px-3.5 py-2 border-b border-slate-800 bg-[#0b101b] flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Institutional Stock Flow
              </h3>
              <span className="text-[10px] font-mono text-slate-500">
                {selectedSector ? `Filtered: ${selectedSector}` : "All F&O"} (
                {filteredStocks.length})
              </span>
            </div>
            <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800">
              <button
                onClick={() => setStockView("split")}
                className={`px-2 py-0.5 text-[10px] font-mono rounded ${
                  stockView === "split"
                    ? "bg-slate-800 text-slate-100"
                    : "text-slate-400"
                }`}
              >
                INFLOW / OUTFLOW
              </button>
              <button
                onClick={() => setStockView("all")}
                className={`px-2 py-0.5 text-[10px] font-mono rounded ${
                  stockView === "all"
                    ? "bg-slate-800 text-slate-100"
                    : "text-slate-400"
                }`}
              >
                ALL RANKED
              </button>
            </div>
          </div>

          {stockView === "split" ? (
            <div className="flex-1 grid grid-cols-1 lg:grid-cols-2 min-h-0 divide-y lg:divide-y-0 lg:divide-x divide-slate-800 overflow-hidden">
              <StockFlowBoard
                title={`TOP INFLOWS — ACCUMULATION (${inflows.length})`}
                tone="bull"
                rows={inflows}
                metric={metric}
                maxAbs={maxStockAbs}
                onSelectSymbol={onSelectSymbol}
              />
              <StockFlowBoard
                title={`TOP OUTFLOWS — DISTRIBUTION (${outflows.length})`}
                tone="bear"
                rows={outflows}
                metric={metric}
                maxAbs={maxStockAbs}
                onSelectSymbol={onSelectSymbol}
              />
            </div>
          ) : (
            <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
              <StockFlowBoard
                title={`ALL F&O RANKED BY ${metric.toUpperCase()} (${filteredStocks.length})`}
                tone="neutral"
                rows={[...filteredStocks].sort((a, b) => b[metric] - a[metric])}
                metric={metric}
                maxAbs={maxStockAbs}
                onSelectSymbol={onSelectSymbol}
              />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

interface StockFlowBoardProps {
  title: string;
  tone: "bull" | "bear" | "neutral";
  rows: MoneyFlowStock[];
  metric: MetricKey;
  maxAbs: number;
  onSelectSymbol: (symbol: string) => void;
}

function StockFlowBoard({
  title,
  tone,
  rows,
  metric,
  maxAbs,
  onSelectSymbol,
}: StockFlowBoardProps) {
  const headerTone =
    tone === "bull"
      ? "text-emerald-400 bg-emerald-500/5"
      : tone === "bear"
      ? "text-rose-400 bg-rose-500/5"
      : "text-sky-300 bg-slate-900/60";

  return (
    <div className="flex flex-col min-h-0 overflow-hidden">
      <div
        className={`px-3 py-1.5 text-[10px] font-mono font-semibold uppercase tracking-wider border-b border-slate-800 shrink-0 ${headerTone}`}
      >
        {title}
      </div>

      <div className="grid grid-cols-12 px-3 py-1 text-[10px] font-mono uppercase text-slate-500 border-b border-slate-800/70 shrink-0">
        <div className="col-span-5">Symbol / Sector</div>
        <div className="col-span-3 text-right">LTP / Chg</div>
        <div className="col-span-4 text-right">Flow / RVOL</div>
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/50">
        {rows.length === 0 ? (
          <div className="p-6 text-center text-xs font-mono text-slate-500">
            No stocks match this filter.
          </div>
        ) : (
          rows.map((row) => {
            const val = row[metric];
            const isPos = val >= 0;
            const barPct = Math.min(100, (Math.abs(val) / maxAbs) * 100);

            return (
              <button
                key={row.symbol}
                onClick={() => onSelectSymbol(row.symbol)}
                className="w-full text-left px-3 py-2 hover:bg-slate-900/80 transition grid grid-cols-12 items-center gap-1"
              >
                <div className="col-span-5 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] font-mono text-slate-500">
                      #{row.rank}
                    </span>
                    <RankDeltaBadge delta={row.rank_delta} />
                    <span className="text-xs font-semibold font-mono text-slate-100 truncate">
                      {row.short}
                    </span>
                  </div>
                  <div className="flex items-center gap-1 mt-0.5 flex-wrap">
                    <span className="text-[9px] font-mono text-slate-500 truncate">
                      {row.sector}
                    </span>
                    {row.mtf_confluence && (
                      <span className="text-[9px] font-mono px-1 rounded bg-sky-500/20 text-sky-300 border border-sky-500/30">
                        MTF
                      </span>
                    )}
                    {row.latest_sweep && (
                      <span className="text-[9px] font-mono px-1 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">
                        TRAP
                      </span>
                    )}
                  </div>
                </div>

                <div className="col-span-3 text-right font-mono tabular-nums">
                  <div className="text-xs text-slate-200">
                    {row.ltp.toFixed(2)}
                  </div>
                  <div
                    className={`text-[10px] ${
                      row.change_pct >= 0 ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    {row.change_pct >= 0 ? "+" : ""}
                    {row.change_pct.toFixed(2)}%
                  </div>
                </div>

                <div className="col-span-4 text-right font-mono tabular-nums">
                  <div
                    className={`text-xs font-semibold ${
                      isPos ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    {metric === "net_flow_cr"
                      ? formatCr(row.net_flow_cr)
                      : metric === "strength"
                      ? `${row.strength >= 0 ? "+" : ""}${row.strength.toFixed(2)}`
                      : `${row.change_pct >= 0 ? "+" : ""}${row.change_pct.toFixed(2)}%`}
                  </div>
                  <div className="w-full h-1 bg-slate-800 rounded overflow-hidden mt-1">
                    <div
                      className={`h-full ${
                        isPos ? "bg-emerald-500" : "bg-rose-500"
                      }`}
                      style={{ width: `${barPct}%` }}
                    />
                  </div>
                  <div className="text-[9px] text-slate-500 mt-0.5">
                    RVOL {row.rvol.toFixed(1)}x • OB:{row.active_ob_count}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}