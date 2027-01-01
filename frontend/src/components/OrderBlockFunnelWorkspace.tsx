import { useEffect, useMemo, useState } from "react";
import { fetchFunnel, getFunnelWsUrl } from "../lib/api";
import type {
  FunnelBreadth,
  FunnelData,
  FunnelSparkline,
  FunnelStock,
} from "../types/market";

interface OrderBlockFunnelWorkspaceProps {
  onSelectSymbol: (symbol: string) => void;
}

type SideFilter = "ALL" | "BULLISH" | "BEARISH";

const TIER_META = [
  { label: "TIER 1", cap: 8, hint: "#13–#20" },
  { label: "TIER 2", cap: 5, hint: "#8–#12" },
  { label: "TIER 3", cap: 4, hint: "#4–#7" },
  { label: "TIER 4", cap: 3, hint: "TOP 3" },
] as const;

function fmtPrice(v: number | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return "—";
  return v.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function fmtSignedPct(v: number): string {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function buildupBadgeClass(buildup: string): string {
  switch (buildup) {
    case "LONG BUILD-UP":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/35";
    case "SHORT COVERING":
      return "bg-cyan-500/15 text-cyan-300 border-cyan-500/35";
    case "SHORT BUILD-UP":
      return "bg-rose-500/15 text-rose-300 border-rose-500/35";
    default:
      return "bg-amber-500/15 text-amber-300 border-amber-500/35";
  }
}

function MiniCurveSvg({
  values,
  isBull,
  obLow,
  obHigh,
  height = 28,
}: {
  values: number[];
  isBull: boolean;
  obLow?: number;
  obHigh?: number;
  height?: number;
}) {
  const w = 120;
  const h = height;
  const stroke = isBull ? "#10b981" : "#f43f5e";
  const fillBand = isBull ? "rgba(16, 185, 129, 0.22)" : "rgba(244, 63, 94, 0.22)";

  if (values.length < 2) {
    return (
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full" style={{ height }}>
        <line
          x1={2}
          y1={h / 2}
          x2={w - 2}
          y2={h / 2}
          stroke={stroke}
          strokeOpacity={0.35}
          strokeDasharray="3 3"
          strokeWidth={1}
        />
      </svg>
    );
  }

  let minV = Math.min(...values);
  let maxV = Math.max(...values);
  const showOb =
    typeof obLow === "number" &&
    typeof obHigh === "number" &&
    obLow > 0 &&
    obHigh > 0 &&
    obLow >= minV * 0.92 &&
    obHigh <= maxV * 1.08;

  if (showOb) {
    minV = Math.min(minV, obLow);
    maxV = Math.max(maxV, obHigh);
  }

  const span = Math.max(maxV - minV, 1e-6);
  const toY = (val: number) => h - 3 - ((val - minV) / span) * (h - 6);
  const pts = values
    .map((val, i) => {
      const x = 2 + (i / (values.length - 1)) * (w - 4);
      return `${x.toFixed(1)},${toY(val).toFixed(1)}`;
    })
    .join(" ");

  const obTop = showOb ? toY(Math.max(obLow, obHigh)) : 0;
  const obBot = showOb ? toY(Math.min(obLow, obHigh)) : 0;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full block" style={{ height }}>
      {showOb && (
        <rect
          x={2}
          y={obTop}
          width={w - 4}
          height={Math.max(2, obBot - obTop)}
          fill={fillBand}
          rx={1}
        />
      )}
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
      />
    </svg>
  );
}

function UniversePulsePanel({
  sparklines,
  breadth,
}: {
  sparklines: FunnelSparkline[];
  breadth: FunnelBreadth;
}) {
  const total = Math.max(breadth.total, 1);
  const bullRatio = breadth.bullish / total;
  const bullH = Math.max(16, Math.min(84, bullRatio * 100));

  const visibleLines = useMemo(() => {
    return [...sparklines]
      .sort((a, b) => b.conv - a.conv)
      .slice(0, 70);
  }, [sparklines]);

  // SVG layout: [0..130] spaghetti curves | [136..150] breadth bar | [150..210] Bezier funnel
  const W = 210;
  const H = 440;
  const splitY = (bullH / 100) * (H - 40) + 20;

  const bullTargets = [48, 96, 144, 192];
  const bearTargets = [248, 296, 344, 392];

  return (
    <aside className="w-[215px] shrink-0 border-r border-slate-800/90 bg-[#080c15] flex flex-col">
      <div className="px-3 py-2.5 border-b border-slate-800/80">
        <div className="text-[10px] font-mono tracking-wider text-slate-400">
          STAGE 1 · UNIVERSE PULSE
        </div>
        <div className="mt-1 flex items-center justify-between font-mono text-[11px] tabular-nums">
          <span className="text-emerald-400">▲ BULL {breadth.bullish}</span>
          <span className="text-rose-400">▼ BEAR {breadth.bearish}</span>
        </div>
      </div>

      <div className="flex-1 p-2 flex flex-col justify-between min-h-0">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="none"
          className="w-full h-full min-h-[360px]"
        >
          {/* Baseline 0% */}
          <line
            x1={4}
            y1={H / 2}
            x2={128}
            y2={H / 2}
            stroke="#1e293b"
            strokeDasharray="3 3"
            strokeWidth={1}
          />

          {/* Overlapping normalized intraday curves */}
          {visibleLines.map((line) => {
            if (line.curve.length < 2) return null;
            const isBull = line.direction === "BULLISH";
            const pts = line.curve
              .map((pct, i) => {
                const clamped = Math.max(-5, Math.min(5, pct));
                const x = 4 + (i / (line.curve.length - 1)) * 124;
                const y = H / 2 - (clamped / 5) * (H * 0.42);
                return `${x.toFixed(1)},${y.toFixed(1)}`;
              })
              .join(" ");

            return (
              <polyline
                key={line.symbol}
                fill="none"
                stroke={isBull ? "#10b981" : "#f43f5e"}
                strokeOpacity={line.conv >= 75 ? 0.55 : 0.18}
                strokeWidth={line.conv >= 75 ? 1.3 : 0.9}
                points={pts}
              />
            );
          })}

          {/* Vertical distribution bar */}
          <rect
            x={136}
            y={20}
            width={10}
            height={Math.max(4, splitY - 22)}
            rx={3}
            fill="#10b981"
            fillOpacity={0.85}
          />
          <rect
            x={136}
            y={splitY + 2}
            width={10}
            height={Math.max(4, H - 20 - (splitY + 2))}
            rx={3}
            fill="#f43f5e"
            fillOpacity={0.85}
          />

          {/* Bezier funnel connectors: Universe -> Top 20 Bull / Top 20 Bear */}
          {bullTargets.map((ty, idx) => {
            const sy = 26 + ((splitY - 32) * idx) / 3;
            return (
              <path
                key={`b-${idx}`}
                d={`M 148 ${sy.toFixed(1)} C 176 ${sy.toFixed(1)}, 178 ${ty}, ${W} ${ty}`}
                fill="none"
                stroke="#10b981"
                strokeOpacity={0.45}
                strokeWidth={1.6}
              />
            );
          })}
          {bearTargets.map((ty, idx) => {
            const sy = splitY + 8 + ((H - 28 - (splitY + 8)) * idx) / 3;
            return (
              <path
                key={`r-${idx}`}
                d={`M 148 ${sy.toFixed(1)} C 176 ${sy.toFixed(1)}, 178 ${ty}, ${W} ${ty}`}
                fill="none"
                stroke="#f43f5e"
                strokeOpacity={0.45}
                strokeWidth={1.6}
              />
            );
          })}
        </svg>

        <div className="mt-2 pt-2 border-t border-slate-800/80 text-[10px] font-mono text-slate-400 flex items-center justify-between">
          <span>FUNNEL GATE</span>
          <span className="text-slate-200 tabular-nums">
            {breadth.total} → {breadth.filtered} → 6
          </span>
        </div>
      </div>
    </aside>
  );
}

function PyramidCard({
  stock,
  tierIndex,
  onClick,
}: {
  stock: FunnelStock;
  tierIndex: number;
  onClick: () => void;
}) {
  const isBull = stock.direction === "BULLISH";
  const isFeatured = tierIndex >= 2;

  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left rounded border transition group ${
        isBull
          ? "bg-[#0c1420] border-emerald-500/25 hover:border-emerald-400/70 hover:bg-emerald-950/25"
          : "bg-[#140d17] border-rose-500/25 hover:border-rose-400/70 hover:bg-rose-950/25"
      } ${tierIndex === 0 ? "px-2 py-1.5" : "px-2.5 py-2"}`}
    >
      <div className="flex items-center justify-between gap-1 font-mono tabular-nums">
        <span className="text-[11px] font-bold text-slate-100 truncate">
          {stock.short}
        </span>
        <span
          className={`text-[10px] font-semibold shrink-0 ${
            isBull ? "text-emerald-400" : "text-rose-400"
          }`}
        >
          {fmtSignedPct(stock.change_pct)}
        </span>
      </div>

      <div className="mt-1">
        <MiniCurveSvg
          values={stock.closes.length >= 2 ? stock.closes : stock.curve}
          isBull={isBull}
          obLow={stock.closes.length >= 2 ? stock.ob_low : undefined}
          obHigh={stock.closes.length >= 2 ? stock.ob_high : undefined}
          height={tierIndex === 0 ? 18 : tierIndex === 1 ? 24 : 30}
        />
      </div>

      <div className="mt-1 flex items-center justify-between gap-1 font-mono text-[9px] tabular-nums">
        <span className="text-slate-400">
          CONV <strong className="text-slate-200">{stock.conv}</strong>
        </span>
        {isFeatured ? (
          <span
            className={`px-1 py-0.2 rounded border truncate ${buildupBadgeClass(
              stock.buildup
            )}`}
          >
            {stock.buildup.replace("BUILD-UP", "BU").replace("COVERING", "COV").replace("UNWINDING", "UNW")}
          </span>
        ) : (
          <span className="text-slate-500">#{stock.rank}</span>
        )}
      </div>

      {tierIndex === 3 && (
        <div className="mt-1.5 pt-1 border-t border-slate-800/80 flex items-center justify-between font-mono text-[9px] text-slate-400 tabular-nums">
          <span>
            OB {stock.ob_low.toFixed(0)}–{stock.ob_high.toFixed(0)}
          </span>
          <span className={isBull ? "text-emerald-300" : "text-rose-300"}>
            1:{stock.rr.toFixed(1)}
          </span>
        </div>
      )}
    </button>
  );
}

function SpotlightCard({
  stock,
  onClick,
}: {
  stock: FunnelStock;
  onClick: () => void;
}) {
  const isBull = stock.direction === "BULLISH";
  const levelA = isBull
    ? { label: "SUP 1", val: stock.support_1 ?? stock.ob_low }
    : { label: "RES 1", val: stock.resistance_1 ?? stock.ob_high };
  const levelB = isBull
    ? { label: "RES 1", val: stock.resistance_1 ?? stock.t1 }
    : { label: "SUP 1", val: stock.support_1 ?? stock.t1 };
  const levelC = isBull
    ? { label: "RES 2", val: stock.resistance_2 ?? stock.t2 }
    : { label: "SUP 2", val: stock.support_2 ?? stock.t2 };

  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left rounded-md border p-2.5 transition ${
        isBull
          ? "bg-gradient-to-br from-emerald-950/35 to-[#0b111d] border-emerald-500/40 hover:border-emerald-400"
          : "bg-gradient-to-br from-rose-950/35 to-[#120c18] border-rose-500/40 hover:border-rose-400"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span
          className={`text-[9px] font-mono px-1.5 py-0.5 rounded border font-semibold ${
            isBull
              ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/40"
              : "bg-rose-500/20 text-rose-300 border-rose-500/40"
          }`}
        >
          {stock.rule}
        </span>
        <span className="text-[10px] font-mono text-slate-300 tabular-nums">
          CONV <strong className="text-white">{stock.conv}</strong> · R:R{" "}
          <strong className={isBull ? "text-emerald-300" : "text-rose-300"}>
            1:{stock.rr.toFixed(1)}
          </strong>
        </span>
      </div>

      <div className="mt-1.5 flex items-baseline justify-between gap-2 font-mono tabular-nums">
        <div className="min-w-0">
          <span className="text-sm font-bold text-white">{stock.short}</span>
          <span className="ml-1.5 text-[10px] text-slate-400">{stock.sector}</span>
        </div>
        <div className="text-right shrink-0">
          <span className="text-xs font-semibold text-slate-100">
            ₹{fmtPrice(stock.ltp)}
          </span>
          <span
            className={`ml-1.5 text-[11px] font-semibold ${
              isBull ? "text-emerald-400" : "text-rose-400"
            }`}
          >
            {fmtSignedPct(stock.change_pct)}
          </span>
        </div>
      </div>

      <div className="mt-1.5 flex items-center justify-between gap-1.5">
        <span
          className={`text-[9px] font-mono px-1.5 py-0.5 rounded border ${buildupBadgeClass(
            stock.buildup
          )}`}
        >
          {stock.buildup}
        </span>
        <span className="text-[9px] font-mono text-slate-400">
          {stock.above_vwap ? "▲ Above VWAP" : "▼ Below VWAP"}
          {stock.has_mtf ? " · MTF" : ""}
        </span>
      </div>

      <div className="mt-2 grid grid-cols-2 gap-1.5 font-mono text-[10px] tabular-nums bg-slate-950/60 rounded p-1.5 border border-slate-800/80">
        <div className="col-span-2 flex items-center justify-between text-slate-300">
          <span className="text-slate-500">OB ZONE ({stock.ob_status})</span>
          <span className="font-semibold">
            {fmtPrice(stock.ob_low)} – {fmtPrice(stock.ob_high)}
          </span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-slate-500">{levelA.label}</span>
          <span className="text-slate-200">{fmtPrice(levelA.val)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-slate-500">{levelB.label}</span>
          <span className="text-slate-200">{fmtPrice(levelB.val)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-slate-500">SL</span>
          <span className="text-rose-300">{fmtPrice(stock.sl)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-slate-500">{levelC.label}</span>
          <span className="text-emerald-300">{fmtPrice(levelC.val)}</span>
        </div>
      </div>
    </button>
  );
}

function DetailedModalChart({ stock }: { stock: FunnelStock }) {
  const w = 520;
  const h = 165;
  const padL = 8;
  const padR = 72;
  const padY = 12;
  const isBull = stock.direction === "BULLISH";

  const prices = stock.closes.length >= 2 ? stock.closes : [stock.ltp, stock.ltp];
  const refPrices = [
    ...prices,
    stock.ob_low,
    stock.ob_high,
    stock.sl,
    stock.t1,
    stock.t2,
    ...(stock.vwap > 0 ? [stock.vwap] : []),
  ].filter((p) => Number.isFinite(p) && p > 0);

  const minP = Math.min(...refPrices);
  const maxP = Math.max(...refPrices);
  const span = Math.max(maxP - minP, 1e-6);

  const toY = (p: number) => padY + ((maxP - p) / span) * (h - padY * 2);
  const plotW = w - padL - padR;

  const polylinePts = prices
    .map((p, i) => {
      const x = padL + (i / Math.max(prices.length - 1, 1)) * plotW;
      return `${x.toFixed(1)},${toY(p).toFixed(1)}`;
    })
    .join(" ");

  const obTop = toY(Math.max(stock.ob_low, stock.ob_high));
  const obBot = toY(Math.min(stock.ob_low, stock.ob_high));

  const levels = [
    { label: "T2", price: stock.t2, color: "#10b981" },
    { label: "T1", price: stock.t1, color: "#38bdf8" },
    ...(stock.vwap > 0 ? [{ label: "VWAP", price: stock.vwap, color: "#94a3b8" }] : []),
    { label: "SL", price: stock.sl, color: "#f43f5e" },
  ];

  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="w-full h-[165px] rounded border border-slate-800 bg-[#070b13]"
    >
      {/* Order Block shaded band */}
      <rect
        x={padL}
        y={obTop}
        width={plotW}
        height={Math.max(4, obBot - obTop)}
        fill={isBull ? "rgba(16, 185, 129, 0.2)" : "rgba(244, 63, 94, 0.2)"}
        stroke={isBull ? "rgba(16, 185, 129, 0.65)" : "rgba(244, 63, 94, 0.65)"}
        strokeWidth={1}
      />

      {/* Horizontal target / VWAP / SL lines */}
      {levels.map((lv) => {
        const y = toY(lv.price);
        return (
          <g key={lv.label}>
            <line
              x1={padL}
              y1={y}
              x2={padL + plotW}
              y2={y}
              stroke={lv.color}
              strokeOpacity={0.65}
              strokeDasharray="4 3"
              strokeWidth={1}
            />
            <text
              x={padL + plotW + 5}
              y={y + 3}
              fill={lv.color}
              fontSize={9}
              fontFamily="JetBrains Mono, Consolas, monospace"
            >
              {lv.label} {lv.price.toFixed(1)}
            </text>
          </g>
        );
      })}

      {/* Intraday close curve */}
      <polyline
        fill="none"
        stroke={isBull ? "#34d399" : "#fb7185"}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        points={polylinePts}
      />

      {/* Live LTP dot */}
      <circle
        cx={padL + plotW}
        cy={toY(prices[prices.length - 1])}
        r={3.5}
        fill={isBull ? "#10b981" : "#f43f5e"}
      />
    </svg>
  );
}

function TradeCardModal({
  stock,
  onClose,
  onOpenTerminal,
}: {
  stock: FunnelStock;
  onClose: () => void;
  onOpenTerminal: (symbol: string) => void;
}) {
  const isBull = stock.direction === "BULLISH";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-xs flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className={`w-full max-w-xl rounded-lg border bg-[#0b101b] shadow-2xl overflow-hidden ${
          isBull ? "border-emerald-500/45" : "border-rose-500/45"
        }`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between gap-3 bg-[#0e1525]">
          <div className="flex items-center gap-2.5 flex-wrap font-mono">
            <span className="text-base font-bold text-white">{stock.short}</span>
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
              {stock.sector}
            </span>
            <span
              className={`text-[10px] px-2 py-0.5 rounded border font-semibold ${
                isBull
                  ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/40"
                  : "bg-rose-500/15 text-rose-300 border-rose-500/40"
              }`}
            >
              {stock.rule}
            </span>
            {stock.has_mtf && (
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/40">
                HTF MTF
              </span>
            )}
          </div>

          <div className="flex items-center gap-3 font-mono tabular-nums">
            <div className="text-right">
              <div className="text-sm font-bold text-white">₹{fmtPrice(stock.ltp)}</div>
              <div
                className={`text-[11px] ${
                  isBull ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {stock.change_abs >= 0 ? "+" : ""}
                {stock.change_abs.toFixed(2)} ({fmtSignedPct(stock.change_pct)})
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="px-2 py-1 text-xs text-slate-400 hover:text-white rounded border border-slate-700 hover:border-slate-500"
            >
              ✕
            </button>
          </div>
        </div>

        {/* Metrics Grid */}
        <div className="p-4 space-y-3">
          <div className="grid grid-cols-3 gap-2 font-mono tabular-nums">
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">RANK / PERCENTILE</div>
              <div className="text-xs font-semibold text-slate-100 mt-0.5">
                p{stock.percentile.toFixed(1)} · #{stock.rank}/{stock.side_total}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">CONVICTION</div>
              <div
                className={`text-xs font-bold mt-0.5 ${
                  isBull ? "text-emerald-300" : "text-rose-300"
                }`}
              >
                {stock.conv} / 100
              </div>
            </div>
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">BUILDUP STATUS</div>
              <div className="mt-0.5">
                <span
                  className={`text-[10px] px-1.5 py-0.5 rounded border ${buildupBadgeClass(
                    stock.buildup
                  )}`}
                >
                  {stock.buildup}
                </span>
              </div>
            </div>
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">VWAP ALIGNMENT</div>
              <div
                className={`text-xs font-semibold mt-0.5 ${
                  stock.above_vwap ? "text-emerald-300" : "text-rose-300"
                }`}
              >
                {stock.above_vwap ? "▲ Above" : "▼ Below"} ({fmtPrice(stock.vwap)})
              </div>
            </div>
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">RVOL / ADX (14)</div>
              <div className="text-xs font-semibold text-slate-100 mt-0.5">
                {stock.rvol.toFixed(2)}x · ADX {stock.adx.toFixed(1)}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-950/70 border border-slate-800">
              <div className="text-[9px] text-slate-500">CHOP (14) / BAR VOL</div>
              <div className="text-xs font-semibold text-slate-100 mt-0.5">
                {stock.chop.toFixed(1)} · {stock.last_vol.toLocaleString("en-IN")}
              </div>
            </div>
          </div>

          {/* Inline Intraday Structure Chart */}
          <DetailedModalChart stock={stock} />

          {/* Execution Levels Strip */}
          <div className="grid grid-cols-5 gap-2 font-mono text-[11px] tabular-nums">
            <div className="p-2 rounded bg-slate-900/80 border border-slate-800">
              <div className="text-[9px] text-slate-500">OB ZONE</div>
              <div className="text-slate-100 font-semibold mt-0.5">
                {stock.ob_low.toFixed(1)}–{stock.ob_high.toFixed(1)}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-900/80 border border-slate-800">
              <div className="text-[9px] text-slate-500">STOP LOSS</div>
              <div className="text-rose-400 font-semibold mt-0.5">
                ₹{fmtPrice(stock.sl)}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-900/80 border border-slate-800">
              <div className="text-[9px] text-slate-500">TARGET 1</div>
              <div className="text-sky-300 font-semibold mt-0.5">
                ₹{fmtPrice(stock.t1)}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-900/80 border border-slate-800">
              <div className="text-[9px] text-slate-500">TARGET 2</div>
              <div className="text-emerald-400 font-semibold mt-0.5">
                ₹{fmtPrice(stock.t2)}
              </div>
            </div>
            <div className="p-2 rounded bg-slate-900/80 border border-slate-800">
              <div className="text-[9px] text-slate-500">RISK : REWARD</div>
              <div className="text-amber-300 font-bold mt-0.5">
                1 : {stock.rr.toFixed(1)}
              </div>
            </div>
          </div>

          {/* Footer Action */}
          <div className="pt-1 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 text-xs font-mono rounded border border-slate-700 text-slate-300 hover:text-white"
            >
              CLOSE
            </button>
            <button
              type="button"
              onClick={() => {
                onOpenTerminal(stock.symbol);
                onClose();
              }}
              className="px-3.5 py-1.5 text-xs font-mono font-semibold rounded bg-emerald-600 hover:bg-emerald-500 text-white transition"
            >
              OPEN 5M ORDERBLOCK CHART →
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

export function OrderBlockFunnelWorkspace({
  onSelectSymbol,
}: OrderBlockFunnelWorkspaceProps) {
  const [data, setData] = useState<FunnelData | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sideFilter, setSideFilter] = useState<SideFilter>("ALL");
  const [search, setSearch] = useState("");
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let retryDelay = 2000;

    fetchFunnel()
      .then((res) => {
        if (alive) {
          setData(res);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (alive) {
          setError(err instanceof Error ? err.message : "Failed to load funnel");
        }
      });

    const connect = () => {
      if (!alive || document.hidden) return;
      try {
        ws = new WebSocket(getFunnelWsUrl());
        ws.onopen = () => {
          if (alive) {
            retryDelay = 2000;
            setConnected(true);
            setError(null);
          }
        };
        ws.onmessage = (evt) => {
          if (!alive) return;
          try {
            const msg = JSON.parse(evt.data);
            if (msg?.type === "funnel" && msg.data) {
              setData(msg.data as FunnelData);
            }
          } catch {
            // ignore malformed frame
          }
        };
        ws.onclose = () => {
          if (!alive) return;
          setConnected(false);
          if (!document.hidden) {
            reconnectTimer = window.setTimeout(connect, retryDelay);
            retryDelay = Math.min(retryDelay * 2, 30000);
          }
        };
        ws.onerror = () => ws?.close();
      } catch {
        reconnectTimer = window.setTimeout(connect, retryDelay);
        retryDelay = Math.min(retryDelay * 2, 30000);
      }
    };

    const onVisibility = () => {
      if (document.hidden) {
        if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
        ws?.close();
      } else {
        retryDelay = 2000;
        connect();
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    connect();

    return () => {
      alive = false;
      document.removeEventListener("visibilitychange", onVisibility);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  const allStocksBySymbol = useMemo(() => {
    const map = new Map<string, FunnelStock>();
    if (!data) return map;
    for (const col of [...data.bullish_pyramid, ...data.bearish_pyramid]) {
      for (const s of col) map.set(s.symbol, s);
    }
    for (const s of [...data.top_bullish, ...data.top_bearish]) {
      map.set(s.symbol, s);
    }
    return map;
  }, [data]);

  const selectedStock = selectedSymbol
    ? allStocksBySymbol.get(selectedSymbol) ?? null
    : null;

  const q = search.trim().toLowerCase();
  const matchesQuery = (s: FunnelStock) =>
    !q ||
    s.short.toLowerCase().includes(q) ||
    s.sector.toLowerCase().includes(q) ||
    s.buildup.toLowerCase().includes(q);

  const breadth: FunnelBreadth = data?.breadth ?? {
    total: 0,
    bullish: 0,
    bearish: 0,
    filtered: 0,
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 bg-[#090d16] text-slate-200 overflow-hidden">
      {/* Workspace Header Bar */}
      <div className="h-11 shrink-0 border-b border-slate-800 px-4 flex items-center justify-between gap-3 bg-[#0b101b]">
        <div className="flex items-center gap-3 font-mono text-xs">
          <span className="font-bold text-slate-100 tracking-wide">
            INSTITUTIONAL CONVICTION FUNNEL
          </span>
          <span className="px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300 tabular-nums">
            {breadth.total} UNIVERSE → {breadth.filtered} PYRAMID → TOP 6
          </span>
          <span
            className={`text-[10px] px-1.5 py-0.5 rounded border ${
              connected
                ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/35"
                : "bg-amber-500/15 text-amber-300 border-amber-500/35"
            }`}
          >
            {connected ? "LIVE 2.5s" : "CONNECTING"}
          </span>
        </div>

        <div className="flex items-center gap-2 font-mono">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter stock / sector..."
            className="w-44 px-2.5 py-1 text-xs rounded bg-slate-950 border border-slate-800 text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-slate-600"
          />
          <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800">
            {(["ALL", "BULLISH", "BEARISH"] as SideFilter[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setSideFilter(mode)}
                className={`px-2 py-0.5 text-[10px] rounded transition ${
                  sideFilter === mode
                    ? mode === "BULLISH"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : mode === "BEARISH"
                      ? "bg-rose-500/20 text-rose-300"
                      : "bg-slate-800 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Main 3-Stage Body */}
      {error && !data ? (
        <div className="flex-1 flex items-center justify-center font-mono text-xs text-rose-400">
          Could not load /api/funnel: {error}
        </div>
      ) : breadth.total === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-2 font-mono text-xs text-slate-400">
          <div>Waiting for live or replay ticks across F&amp;O symbols...</div>
          <div className="text-[11px] text-slate-500">
            Switch to LIVE FYERS during market hours or select a Replay session to populate the funnel.
          </div>
        </div>
      ) : (
        <div className="flex-1 flex min-h-0 overflow-x-auto overflow-y-hidden">
          {/* STAGE 1: Universe Spaghetti & Breadth Gate */}
          <UniversePulsePanel
            sparklines={data?.sparklines ?? []}
            breadth={breadth}
          />

          {/* STAGE 2: 4-Tier Conviction Pyramid (8 -> 5 -> 4 -> 3) */}
          <main className="flex-1 min-w-[680px] overflow-y-auto p-3 space-y-4 border-r border-slate-800/90">
            {sideFilter !== "BEARISH" && (
              <section>
                <div className="mb-2 flex items-center justify-between font-mono text-[11px]">
                  <span className="font-bold text-emerald-400">
                    STAGE 2 · BULLISH CONVICTION PYRAMID (8 → 5 → 4 → 3)
                  </span>
                  <span className="text-slate-500">Click any stock to inspect OB &amp; R:R</span>
                </div>
                <div className="grid grid-cols-4 gap-2 items-center">
                  {(data?.bullish_pyramid ?? [[], [], [], []]).map((col, tierIdx) => {
                    const filtered = col.filter(matchesQuery);
                    return (
                      <div key={`bull-t-${tierIdx}`} className="space-y-1.5">
                        <div className="flex items-center justify-between font-mono text-[9px] text-slate-500 px-0.5">
                          <span>{TIER_META[tierIdx].label}</span>
                          <span>{TIER_META[tierIdx].hint}</span>
                        </div>
                        {filtered.map((stock) => (
                          <PyramidCard
                            key={stock.symbol}
                            stock={stock}
                            tierIndex={tierIdx}
                            onClick={() => setSelectedSymbol(stock.symbol)}
                          />
                        ))}
                      </div>
                    );
                  })}
                </div>
              </section>
            )}

            {sideFilter !== "BULLISH" && (
              <section className={sideFilter === "ALL" ? "pt-3 border-t border-slate-800/80" : ""}>
                <div className="mb-2 flex items-center justify-between font-mono text-[11px]">
                  <span className="font-bold text-rose-400">
                    STAGE 2 · BEARISH CONVICTION PYRAMID (8 → 5 → 4 → 3)
                  </span>
                  <span className="text-slate-500">Ordered left-to-right by conviction</span>
                </div>
                <div className="grid grid-cols-4 gap-2 items-center">
                  {(data?.bearish_pyramid ?? [[], [], [], []]).map((col, tierIdx) => {
                    const filtered = col.filter(matchesQuery);
                    return (
                      <div key={`bear-t-${tierIdx}`} className="space-y-1.5">
                        <div className="flex items-center justify-between font-mono text-[9px] text-slate-500 px-0.5">
                          <span>{TIER_META[tierIdx].label}</span>
                          <span>{TIER_META[tierIdx].hint}</span>
                        </div>
                        {filtered.map((stock) => (
                          <PyramidCard
                            key={stock.symbol}
                            stock={stock}
                            tierIndex={tierIdx}
                            onClick={() => setSelectedSymbol(stock.symbol)}
                          />
                        ))}
                      </div>
                    );
                  })}
                </div>
              </section>
            )}
          </main>

          {/* STAGE 3: Final Spotlight Picks (Top 3 Bullish & Top 3 Bearish) */}
          <aside className="w-[325px] shrink-0 overflow-y-auto p-3 space-y-3 bg-[#080c15]">
            {sideFilter !== "BEARISH" && (
              <div className="space-y-2">
                <div className="font-mono text-[11px] font-bold text-emerald-400">
                  STAGE 3 · PICK-BULLISH (#1–#3)
                </div>
                {(data?.top_bullish ?? []).filter(matchesQuery).map((stock) => (
                  <SpotlightCard
                    key={stock.symbol}
                    stock={stock}
                    onClick={() => setSelectedSymbol(stock.symbol)}
                  />
                ))}
              </div>
            )}

            {sideFilter !== "BULLISH" && (
              <div
                className={`space-y-2 ${
                  sideFilter === "ALL" ? "pt-3 border-t border-slate-800/80" : ""
                }`}
              >
                <div className="font-mono text-[11px] font-bold text-rose-400">
                  STAGE 3 · PICK-BEARISH (#1–#3)
                </div>
                {(data?.top_bearish ?? []).filter(matchesQuery).map((stock) => (
                  <SpotlightCard
                    key={stock.symbol}
                    stock={stock}
                    onClick={() => setSelectedSymbol(stock.symbol)}
                  />
                ))}
              </div>
            )}
          </aside>
        </div>
      )}

      {/* STAGE 4: Click-to-Inspect Trade Card Modal */}
      {selectedStock && (
        <TradeCardModal
          stock={selectedStock}
          onClose={() => setSelectedSymbol(null)}
          onOpenTerminal={onSelectSymbol}
        />
      )}
    </div>
  );
}