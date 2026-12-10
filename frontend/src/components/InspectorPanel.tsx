import type { ChartSnapshot, JournalDraft } from "../types/market";

interface InspectorPanelProps {
  snapshot: ChartSnapshot | null;
  onLogSetup?: (draft: JournalDraft) => void;
}

export function InspectorPanel({ snapshot, onLogSetup }: InspectorPanelProps) {
  const xray = snapshot?.xray;

  const handleQuickLog = () => {
    if (!snapshot || !xray || !onLogSetup) return;
    const isShort =
      xray.regime === "BEARISH" ||
      (xray.regime === "CHOPPY" && xray.structure_bias === "BEARISH");
    const direction: "LONG" | "SHORT" = isShort ? "SHORT" : "LONG";
    const entry = Number(xray.ltp.toFixed(2));
    const unitRisk = Math.max(xray.atr > 0 ? xray.atr : entry * 0.005, 0.5);
    const stop = Number(
      (direction === "LONG" ? entry - unitRisk : entry + unitRisk).toFixed(2)
    );
    const target = Number(
      (
        direction === "LONG" ? entry + unitRisk * 2 : entry - unitRisk * 2
      ).toFixed(2)
    );

    const tags: string[] = [];
    if (snapshot.order_blocks_5m.length > 0) tags.push("OB");
    if (xray.mtf_confluence) tags.push("MTF");
    if (snapshot.order_blocks_5m.some((ob) => ob.has_fvg)) tags.push("FVG");
    if (xray.latest_sweep) tags.push("TRAP");
    if (
      (direction === "LONG" && xray.vwap_dist_atr > 0) ||
      (direction === "SHORT" && xray.vwap_dist_atr < 0)
    ) {
      tags.push("VWAP");
    }

    onLogSetup({
      symbol: snapshot.symbol,
      direction,
      entry_price: entry,
      stop_price: stop,
      target_price: target,
      regime: xray.regime,
      setup_tags: tags,
      notes: `Score ${xray.score.toFixed(1)} | CHOP ${xray.chop.toFixed(1)} | ADX ${xray.adx.toFixed(1)} | RVOL ${xray.rvol.toFixed(2)}x`,
    });
  };

  return (
    <aside className="w-80 shrink-0 border-l border-slate-800 bg-[#0b101b] flex flex-col h-full overflow-y-auto">
      {/* Quant Metrics Grid */}
      <div className="p-3 border-b border-slate-800">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Microstructure Telemetry
          </h3>
          {xray && onLogSetup && (
            <button
              onClick={handleQuickLog}
              className="px-2 py-0.5 text-[10px] font-mono font-semibold rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 transition"
            >
              LOG SETUP
            </button>
          )}
        </div>
        {xray ? (
          <div className="grid grid-cols-2 gap-2 font-mono tabular-nums text-xs">
            <MetricCard
              label="VWAP Dist"
              value={`${xray.vwap_dist_atr >= 0 ? "+" : ""}${xray.vwap_dist_atr.toFixed(2)} ATR`}
            />
            <MetricCard
              label="CHOP (14)"
              value={xray.chop.toFixed(1)}
              highlight={xray.chop > 61.8 ? "amber" : undefined}
            />
            <MetricCard
              label="ADX (14)"
              value={xray.adx.toFixed(1)}
              highlight={xray.adx < 18 ? "amber" : undefined}
            />
            <MetricCard label="RVOL (20)" value={`${xray.rvol.toFixed(2)}x`} />
            <MetricCard label="ATR (14)" value={xray.atr.toFixed(2)} />
            <MetricCard label="5m Bias" value={xray.structure_bias} />
          </div>
        ) : (
          <div className="text-xs font-mono text-slate-500">
            Waiting for snapshot...
          </div>
        )}
      </div>

      {/* Active Order Blocks + MTF Confluence */}
      <div className="p-3 border-b border-slate-800">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Active 5m Order Blocks
          </h3>
          <span className="text-[10px] font-mono text-slate-500">
            {snapshot?.order_blocks_5m.length ?? 0} zones
          </span>
        </div>

        <div className="space-y-2">
          {!snapshot || snapshot.order_blocks_5m.length === 0 ? (
            <div className="text-xs font-mono text-slate-500">
              No active 5m OBs.
            </div>
          ) : (
            [...snapshot.order_blocks_5m].reverse().map((ob) => {
              const isBull = ob.direction === "BULLISH";
              const isBreaker = ob.status === "BREAKER";
              return (
                <div
                  key={ob.id}
                  className="p-2 rounded bg-slate-950/80 border border-slate-800 font-mono text-[11px]"
                >
                  <div className="flex items-center justify-between">
                    <span
                      className={
                        isBreaker
                          ? "text-amber-300 font-semibold"
                          : isBull
                          ? "text-emerald-400 font-semibold"
                          : "text-rose-400 font-semibold"
                      }
                    >
                      {ob.direction} | {ob.status}
                    </span>
                    <span className="text-slate-400">
                      RVOL {ob.impulse_rvol}x
                    </span>
                  </div>
                  <div className="text-slate-200 tabular-nums mt-1">
                    {ob.zone_low.toFixed(2)} - {ob.zone_high.toFixed(2)}
                  </div>
                  <div className="flex items-center gap-1.5 mt-1.5 flex-wrap">
                    {ob.has_fvg && (
                      <span className="text-[9px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                        FVG IMBALANCE
                      </span>
                    )}
                    {ob.confluence_parents.length > 0 && (
                      <span className="text-[9px] px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 border border-sky-500/40">
                        MTF ({ob.confluence_parents.length} HTF)
                      </span>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Liquidity Pools & Traps */}
      <div className="p-3">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-2">
          Liquidity Pools &amp; Traps
        </h3>
        <div className="space-y-1.5 font-mono text-xs tabular-nums">
          {snapshot?.liquidity_pools.map((pool, idx) => (
            <div
              key={`${pool.kind}-${idx}`}
              className="flex items-center justify-between px-2 py-1 rounded bg-slate-950/60 border border-slate-800/70"
            >
              <span
                className={
                  pool.side === "BUY_SIDE" ? "text-amber-300" : "text-sky-300"
                }
              >
                {pool.kind} ({pool.side === "BUY_SIDE" ? "BSL" : "SSL"})
              </span>
              <span className="text-slate-200">{pool.price.toFixed(2)}</span>
            </div>
          ))}
        </div>

        {snapshot && snapshot.liquidity_sweeps.length > 0 && (
          <div className="mt-3 space-y-1.5">
            <div className="text-[10px] font-mono uppercase text-slate-500">
              Recent Trap Signals
            </div>
            {[...snapshot.liquidity_sweeps].reverse().map((s, idx) => (
              <div
                key={`${s.timestamp}-${idx}`}
                className="p-2 rounded bg-amber-500/10 border border-amber-500/30 font-mono text-[11px]"
              >
                <div className="text-amber-300 font-semibold">
                  {s.direction} ({s.pool_kind})
                </div>
                <div className="text-slate-300 tabular-nums mt-0.5">
                  Level {s.level_price.toFixed(2)} | Wick{" "}
                  {s.wick_extreme.toFixed(2)} | Close {s.close_price.toFixed(2)}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
}

function MetricCard({
  label,
  value,
  highlight,
}: {
  label: string;
  value: string;
  highlight?: "amber";
}) {
  return (
    <div className="p-2 rounded bg-slate-950 border border-slate-800">
      <div className="text-[10px] text-slate-500">{label}</div>
      <div
        className={`mt-0.5 font-semibold ${
          highlight === "amber" ? "text-amber-300" : "text-slate-200"
        }`}
      >
        {value}
      </div>
    </div>
  );
}