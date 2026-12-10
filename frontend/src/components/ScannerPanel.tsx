import { useMemo, useState } from "react";
import { shortSymbol } from "../lib/api";
import type { LeaderboardData, MarketXRayRow } from "../types/market";

interface ScannerPanelProps {
  leaderboard: LeaderboardData | null;
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
}

type RegimeTab = "bullish" | "bearish" | "choppy";

export function ScannerPanel({
  leaderboard,
  selectedSymbol,
  onSelectSymbol,
}: ScannerPanelProps) {
  const [tab, setTab] = useState<RegimeTab>("bullish");
  const [query, setQuery] = useState("");

  const bullCount = leaderboard?.bullish.length ?? 0;
  const bearCount = leaderboard?.bearish.length ?? 0;
  const chopCount = leaderboard?.choppy.length ?? 0;

  const rows: MarketXRayRow[] = useMemo(() => {
    if (!leaderboard) return [];
    const list = leaderboard[tab];
    const q = query.trim().toUpperCase();
    if (!q) return list;
    return list.filter((r) => r.symbol.toUpperCase().includes(q));
  }, [leaderboard, tab, query]);

  return (
    <aside className="w-80 xl:w-96 shrink-0 border-r border-slate-800 bg-[#0b101b] flex flex-col h-full">
      {/* Header & Search */}
      <div className="p-3 border-b border-slate-800 space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Market X-Ray Scanner
          </h2>
          <span className="text-[11px] font-mono text-slate-500">
            {bullCount + bearCount + chopCount} symbols
          </span>
        </div>

        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter symbol (e.g. RELIANCE)..."
          className="w-full bg-slate-950 border border-slate-800 rounded px-2.5 py-1.5 text-xs font-mono text-slate-200 placeholder-slate-500 focus:outline-none focus:border-slate-600"
        />

        {/* Regime Tabs */}
        <div className="grid grid-cols-3 gap-1 bg-slate-950 p-1 rounded border border-slate-800">
          <button
            onClick={() => setTab("bullish")}
            className={`py-1 text-[11px] font-mono rounded transition ${
              tab === "bullish"
                ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            BULL ({bullCount})
          </button>
          <button
            onClick={() => setTab("bearish")}
            className={`py-1 text-[11px] font-mono rounded transition ${
              tab === "bearish"
                ? "bg-rose-500/20 text-rose-300 border border-rose-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            BEAR ({bearCount})
          </button>
          <button
            onClick={() => setTab("choppy")}
            className={`py-1 text-[11px] font-mono rounded transition ${
              tab === "choppy"
                ? "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            CHOP ({chopCount})
          </button>
        </div>
      </div>

      {/* Column Headers */}
      <div className="grid grid-cols-12 px-3 py-1.5 text-[10px] font-mono uppercase text-slate-500 border-b border-slate-800/80">
        <div className="col-span-5">Symbol</div>
        <div className="col-span-4 text-right">LTP / Chg</div>
        <div className="col-span-3 text-right">Score</div>
      </div>

      {/* Rows */}
      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/50">
        {rows.length === 0 ? (
          <div className="p-6 text-center text-xs font-mono text-slate-500">
            No symbols in this regime.
          </div>
        ) : (
          rows.map((row) => {
            const isSelected = row.symbol === selectedSymbol;
            const isPos = row.change_pct >= 0;
            const barColor =
              row.regime === "BULLISH"
                ? "bg-emerald-500"
                : row.regime === "BEARISH"
                ? "bg-rose-500"
                : "bg-slate-600";

            return (
              <button
                key={row.symbol}
                onClick={() => onSelectSymbol(row.symbol)}
                className={`w-full text-left px-3 py-2.5 transition grid grid-cols-12 items-center gap-1 ${
                  isSelected
                    ? "bg-slate-800/80 border-l-2 border-sky-400"
                    : "hover:bg-slate-900/70 border-l-2 border-transparent"
                }`}
              >
                <div className="col-span-5 min-w-0">
                  <div className="text-xs font-semibold font-mono text-slate-100 truncate">
                    {shortSymbol(row.symbol)}
                  </div>
                  <div className="flex items-center gap-1 mt-1 flex-wrap">
                    {row.mtf_confluence && (
                      <span className="text-[9px] font-mono px-1 py-0.2 rounded bg-sky-500/20 text-sky-300 border border-sky-500/40">
                        MTF
                      </span>
                    )}
                    {row.latest_sweep && (
                      <span className="text-[9px] font-mono px-1 py-0.2 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40">
                        TRAP
                      </span>
                    )}
                    <span className="text-[9px] font-mono text-slate-500">
                      OB:{row.active_ob_count}
                    </span>
                  </div>
                </div>

                <div className="col-span-4 text-right font-mono tabular-nums">
                  <div className="text-xs text-slate-200">
                    {row.ltp.toFixed(2)}
                  </div>
                  <div
                    className={`text-[10px] ${
                      isPos ? "text-emerald-400" : "text-rose-400"
                    }`}
                  >
                    {isPos ? "+" : ""}
                    {row.change_pct.toFixed(2)}%
                  </div>
                </div>

                <div className="col-span-3 text-right font-mono tabular-nums">
                  <div
                    className={`text-xs font-semibold ${
                      row.regime === "BULLISH"
                        ? "text-emerald-400"
                        : row.regime === "BEARISH"
                        ? "text-rose-400"
                        : "text-slate-500"
                    }`}
                  >
                    {row.score.toFixed(1)}
                  </div>
                  <div className="w-full h-1 bg-slate-800 rounded overflow-hidden mt-1">
                    <div
                      className={`h-full ${barColor}`}
                      style={{ width: `${Math.min(100, row.score)}%` }}
                    />
                  </div>
                  <div className="text-[9px] text-slate-500 mt-0.5">
                    C:{row.chop.toFixed(0)} A:{row.adx.toFixed(0)}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}