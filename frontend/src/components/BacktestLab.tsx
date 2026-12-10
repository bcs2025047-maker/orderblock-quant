
import { useEffect, useState } from "react";
import { runWalkForwardBacktest, shortSymbol } from "../lib/api";
import type {
  BacktestConfig,
  BacktestMetrics,
  BacktestResult,
  EquityPoint,
  MonteCarloPoint,
} from "../types/market";

const DEFAULT_CONFIG: BacktestConfig = {
 require_sweep: false,
 breakeven_at_1r: true,
 allow_overnight: true,
  equities_only: true,
  train_ratio: 0.7,
  risk_reward: 1.5,
  sl_atr_buffer: 0.75,
  require_mtf: true,
  require_fvg: false,
  require_vwap: true,
  min_impulse_rvol: 1.0,
  use_chop_filter: true,
  chop_max: 61.8,
  adx_min: 18.0,
  slippage_bps: 2.5,
  risk_per_trade_pct: 1.0,
  initial_capital: 100000,
  monte_carlo_runs: 1000,
};

function formatIstDateTime(unixSec: number): string {
  const dt = new Date((unixSec + 19800) * 1000);
  const yyyy = dt.getUTCFullYear();
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  const hh = String(dt.getUTCHours()).padStart(2, "0");
  const min = String(dt.getUTCMinutes()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd} ${hh}:${min}`;
}

export function BacktestLab() {
  const [config, setConfig] = useState<BacktestConfig>(DEFAULT_CONFIG);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [running, setRunning] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const executeRun = async (cfg: BacktestConfig) => {
    setRunning(true);
    setError(null);
    try {
      const data = await runWalkForwardBacktest(cfg);
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setRunning(false);
    }
  };

  useEffect(() => {
    executeRun(DEFAULT_CONFIG);
  }, []);

  const applyPreset = (preset: "institutional" | "balanced" | "baseline") => {
    let next: BacktestConfig;
    if (preset === "institutional") {
      next = {
        ...DEFAULT_CONFIG,
        risk_reward: 1.5,
        require_mtf: true,
        require_vwap: true,
        use_chop_filter: true,
        min_impulse_rvol: 1.0,
      };
    } else if (preset === "balanced") {
      next = {
        ...DEFAULT_CONFIG,
        risk_reward: 1.5,
        require_mtf: false,
        require_vwap: true,
        use_chop_filter: true,
        min_impulse_rvol: 1.0,
      };
    } else {
      next = {
        ...DEFAULT_CONFIG,
        risk_reward: 2.0,
        require_mtf: false,
        require_vwap: false,
        use_chop_filter: false,
        min_impulse_rvol: 0.0,
      };
    }
    setConfig(next);
    executeRun(next);
  };

  return (
    <div className="flex-1 flex min-h-0 overflow-hidden bg-[#090d16]">
      {/* Left Strategy Parameter Sidebar */}
      <aside className="w-80 shrink-0 border-r border-slate-800 bg-[#0b101b] flex flex-col h-full overflow-y-auto p-3 space-y-4">
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Walk-Forward Edge Lab
          </h2>
          <p className="text-[11px] font-mono text-slate-500 mt-0.5">
            Numba-JIT Simulator + Bootstrap MC
          </p>
        </div>

        {/* Quick Strategy Presets */}
        <div className="space-y-1.5">
          <div className="text-[10px] font-mono uppercase text-slate-500">
            Strategy Presets
          </div>
          <div className="grid grid-cols-3 gap-1">
            <button
              disabled={running}
              onClick={() => applyPreset("institutional")}
              className="py-1.5 px-1 text-[10px] font-mono rounded bg-slate-900 hover:bg-slate-800 text-sky-300 border border-slate-800"
            >
              MTF+VWAP
            </button>
            <button
              disabled={running}
              onClick={() => applyPreset("balanced")}
              className="py-1.5 px-1 text-[10px] font-mono rounded bg-slate-900 hover:bg-slate-800 text-emerald-300 border border-slate-800"
            >
              VWAP+CHOP
            </button>
            <button
              disabled={running}
              onClick={() => applyPreset("baseline")}
              className="py-1.5 px-1 text-[10px] font-mono rounded bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800"
            >
              RAW OB
            </button>
          </div>
        </div>

        {/* Confluence Gates */}
        <div className="space-y-2 border-t border-slate-800 pt-3">
          <div className="text-[10px] font-mono uppercase text-slate-500">
            Structural &amp; Regime Filters
          </div>

          <ToggleRow
            label="Require HTF Confluence (1h/1d)"
            checked={config.require_mtf}
            onChange={(v) => setConfig({ ...config, require_mtf: v })}
          />
          <ToggleRow
            label="Require FVG Imbalance"
            checked={config.require_fvg}
            onChange={(v) => setConfig({ ...config, require_fvg: v })}
          />
          <ToggleRow
            label="Session VWAP Alignment"
            checked={config.require_vwap}
            onChange={(v) => setConfig({ ...config, require_vwap: v })}
          />
          <ToggleRow
            label="Choppiness Zero-Gate"
            checked={config.use_chop_filter}
            onChange={(v) => setConfig({ ...config, use_chop_filter: v })}
          />
          <ToggleRow
             label="Require Liquidity Sweep Trap"
             checked={config.require_sweep}
             onChange={(v) => setConfig({ ...config, require_sweep: v })}
           />
          <ToggleRow
             label="Breakeven Stop Trail at +1R"
  checked={config.breakeven_at_1r}
  onChange={(v) => setConfig({ ...config, breakeven_at_1r: v })}
/>
<ToggleRow
  label="Allow Swing Hold (No 15:15 Cut)"
  checked={config.allow_overnight}
  onChange={(v) => setConfig({ ...config, allow_overnight: v })}
/>
        </div>

        {/* Numeric Sliders */}
        <div className="space-y-3 border-t border-slate-800 pt-3 font-mono text-xs tabular-nums">
          <div className="text-[10px] uppercase text-slate-500">
            Execution &amp; Risk Parameters
          </div>

          <SliderRow
            label="Target Risk : Reward"
            value={config.risk_reward}
            min={1.0}
            max={4.0}
            step={0.25}
            suffix="R"
            onChange={(v) => setConfig({ ...config, risk_reward: v })}
          />
          <SliderRow
            label="Stop ATR Buffer"
            value={config.sl_atr_buffer}
            min={0.25}
            max={1.5}
            step={0.25}
            suffix="x"
            onChange={(v) => setConfig({ ...config, sl_atr_buffer: v })}
          />
          <SliderRow
            label="Min Impulse RVOL"
            value={config.min_impulse_rvol}
            min={0.0}
            max={2.5}
            step={0.25}
            suffix="x"
            onChange={(v) => setConfig({ ...config, min_impulse_rvol: v })}
          />
          <SliderRow
            label="Slippage / Side"
            value={config.slippage_bps}
            min={0.0}
            max={15.0}
            step={0.5}
            suffix=" bps"
            onChange={(v) => setConfig({ ...config, slippage_bps: v })}
          />
          <SliderRow
            label="In-Sample Train Split"
            value={Math.round(config.train_ratio * 100)}
            min={50}
            max={85}
            step={5}
            suffix="%"
            onChange={(v) => setConfig({ ...config, train_ratio: v / 100 })}
          />
          <SliderRow
            label="Risk Per Trade"
            value={config.risk_per_trade_pct}
            min={0.25}
            max={3.0}
            step={0.25}
            suffix="%"
            onChange={(v) => setConfig({ ...config, risk_per_trade_pct: v })}
          />
        </div>

        <button
          disabled={running}
          onClick={() => executeRun(config)}
          className="w-full py-2.5 px-3 rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-xs font-mono font-semibold text-white tracking-wider transition"
        >
          {running ? "SIMULATING PARQUET LAKE..." : "RUN WALK-FORWARD BACKTEST"}
        </button>

        {error && (
          <div className="p-2 rounded bg-rose-500/10 border border-rose-500/30 text-[11px] font-mono text-rose-300">
            {error}
          </div>
        )}
      </aside>

      {/* Main Analytics Workspace */}
      <main className="flex-1 overflow-y-auto p-4 space-y-4">
        {!result ? (
          <div className="h-full flex items-center justify-center text-xs font-mono text-slate-500">
            Running initial Numba walk-forward simulation...
          </div>
        ) : (
          <>
            {/* Top Telemetry & Attribution Banner */}
            <div className="flex flex-wrap items-center justify-between gap-3 p-3 rounded bg-[#0b101b] border border-slate-800 font-mono text-xs tabular-nums">
              <div className="flex items-center gap-4 text-slate-300">
                <span>
                  UNIVERSE:{" "}
                  <strong className="text-slate-100">
                    {result.meta.symbols_tested} NSE Stocks
                  </strong>
                </span>
                <span>
                  BARS SCANNED:{" "}
                  <strong className="text-slate-100">
                    {result.meta.bars_scanned.toLocaleString()}
                  </strong>
                </span>
                <span>
                  ENGINE RUNTIME:{" "}
                  <strong className="text-emerald-400">
                    {result.meta.runtime_ms.toFixed(1)} ms
                  </strong>
                </span>
              </div>

              <div className="flex items-center gap-3 text-[11px]">
                <span className="px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                  MTF Setups: {result.attribution.mtf_only.trades} (WR{" "}
                  {result.attribution.mtf_only.win_rate_pct}% | Exp{" "}
                  {result.attribution.mtf_only.expectancy_r >= 0 ? "+" : ""}
                  {result.attribution.mtf_only.expectancy_r.toFixed(3)}R)
                </span>
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                  Non-MTF: {result.attribution.non_mtf.trades} (WR{" "}
                  {result.attribution.non_mtf.win_rate_pct}% | Exp{" "}
                  {result.attribution.non_mtf.expectancy_r >= 0 ? "+" : ""}
                  {result.attribution.non_mtf.expectancy_r.toFixed(3)}R)
                </span>
              </div>
            </div>

            {/* In-Sample vs Out-of-Sample Comparison Cards */}
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              <MetricsCard
                title={`IN-SAMPLE (${Math.round(result.config.train_ratio * 100)}% Train)`}
                accent="sky"
                metrics={result.in_sample}
              />
              <MetricsCard
                title={`OUT-OF-SAMPLE (${Math.round((1 - result.config.train_ratio) * 100)}% Forward Test)`}
                accent="violet"
                metrics={result.out_of_sample}
              />
            </div>

            {/* Walk-Forward Equity Curve + Monte Carlo Fan Chart */}
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              <div className="p-3.5 rounded bg-[#0b101b] border border-slate-800 flex flex-col">
                <div className="flex items-center justify-between mb-2">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                      Combined Walk-Forward Equity Curve
                    </h3>
                    <p className="text-[11px] font-mono text-slate-500">
                      Dashed line marks In-Sample to Out-of-Sample boundary
                    </p>
                  </div>
                  <div className="text-right font-mono text-xs tabular-nums">
                    <div
                      className={
                        result.combined.total_return_pct >= 0
                          ? "text-emerald-400 font-semibold"
                          : "text-rose-400 font-semibold"
                      }
                    >
                      {result.combined.total_return_pct >= 0 ? "+" : ""}
                      {result.combined.total_return_pct.toFixed(2)}%
                    </div>
                    <div className="text-[10px] text-slate-500">
                      MaxDD {result.combined.max_drawdown_pct.toFixed(2)}%
                    </div>
                  </div>
                </div>
                <EquitySvgChart
                  points={result.combined.equity_curve}
                  splitTs={result.meta.split_ts}
                  initialCapital={result.config.initial_capital}
                />
              </div>

              <div className="p-3.5 rounded bg-[#0b101b] border border-slate-800 flex flex-col">
                <div className="flex items-center justify-between mb-2">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                      Monte Carlo Bootstrap ({result.monte_carlo.runs} Runs)
                    </h3>
                    <p className="text-[11px] font-mono text-slate-500">
                      Scope: {result.monte_carlo.scope.toUpperCase()} (n=
                      {result.monte_carlo.sample_trades}) | P(Profit){" "}
                      <span className="text-slate-200">
                        {result.monte_carlo.prob_profitable_pct}%
                      </span>
                    </p>
                  </div>
                  <div className="text-right font-mono text-[11px] tabular-nums">
                    <div className="text-slate-300">
                      p50:{" "}
                      <strong
                        className={
                          result.monte_carlo.p50_return_pct >= 0
                            ? "text-emerald-400"
                            : "text-rose-400"
                        }
                      >
                        {result.monte_carlo.p50_return_pct >= 0 ? "+" : ""}
                        {result.monte_carlo.p50_return_pct.toFixed(2)}%
                      </strong>
                    </div>
                    <div className="text-[10px] text-slate-500">
                      p05 {result.monte_carlo.p05_return_pct.toFixed(1)}% / p95 +
                      {result.monte_carlo.p95_return_pct.toFixed(1)}% | p95 DD{" "}
                      {result.monte_carlo.p95_max_dd_pct.toFixed(1)}%
                    </div>
                  </div>
                </div>
                <MonteCarloSvgChart
                  points={result.monte_carlo.fan_chart}
                  initialCapital={result.config.initial_capital}
                />
              </div>
            </div>

            {/* Simulated Trade Ledger */}
            <div className="rounded bg-[#0b101b] border border-slate-800 overflow-hidden">
              <div className="px-3.5 py-2.5 border-b border-slate-800 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Recent Simulated Executions (Latest 100)
                </h3>
                <span className="text-[11px] font-mono text-slate-500">
                  Total Combined Trades: {result.combined.trades}
                </span>
              </div>

              <div className="overflow-x-auto max-h-72">
                <table className="w-full text-left border-collapse font-mono text-xs tabular-nums">
                  <thead className="bg-slate-950 text-[10px] uppercase text-slate-500 sticky top-0">
                    <tr>
                      <th className="py-2 px-3">Exit Time (IST)</th>
                      <th className="py-2 px-3">Symbol</th>
                      <th className="py-2 px-3">Side</th>
                      <th className="py-2 px-3 text-right">Entry</th>
                      <th className="py-2 px-3 text-right">Exit</th>
                      <th className="py-2 px-3 text-right">Stop</th>
                      <th className="py-2 px-3 text-right">Target</th>
                      <th className="py-2 px-3 text-right">Net R</th>
                      <th className="py-2 px-3">Outcome</th>
                      <th className="py-2 px-3">Tags</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {result.recent_trades.map((t, idx) => (
                      <tr key={`${t.symbol}-${t.exit_ts}-${idx}`} className="hover:bg-slate-900/60">
                        <td className="py-1.5 px-3 text-slate-400">
                          {formatIstDateTime(t.exit_ts)}
                        </td>
                        <td className="py-1.5 px-3 font-semibold text-slate-200">
                          {shortSymbol(t.symbol)}
                        </td>
                        <td
                          className={`py-1.5 px-3 font-semibold ${
                            t.direction === "LONG" ? "text-emerald-400" : "text-rose-400"
                          }`}
                        >
                          {t.direction}
                        </td>
                        <td className="py-1.5 px-3 text-right text-slate-300">
                          {t.entry_price.toFixed(2)}
                        </td>
                        <td className="py-1.5 px-3 text-right text-slate-300">
                          {t.exit_price.toFixed(2)}
                        </td>
                        <td className="py-1.5 px-3 text-right text-slate-500">
                          {t.stop_price.toFixed(2)}
                        </td>
                        <td className="py-1.5 px-3 text-right text-slate-500">
                          {t.target_price.toFixed(2)}
                        </td>
                        <td
                          className={`py-1.5 px-3 text-right font-semibold ${
                            t.net_r >= 0 ? "text-emerald-400" : "text-rose-400"
                          }`}
                        >
                          {t.net_r >= 0 ? "+" : ""}
                          {t.net_r.toFixed(2)}R
                        </td>
                        <td className="py-1.5 px-3">
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded ${
                             t.exit_reason === "TARGET"
  ? "bg-emerald-500/15 text-emerald-300"
  : t.exit_reason === "STOP"
  ? "bg-rose-500/15 text-rose-300"
  : t.exit_reason === "BREAKEVEN"
  ? "bg-sky-500/15 text-sky-300"
  : "bg-slate-800 text-slate-400"
                            }`}
                          >
                            {t.exit_reason}
                          </span>
                        </td>
                        <td className="py-1.5 px-3 space-x-1">
                          {t.mtf_confluence && (
                            <span className="text-[9px] px-1 py-0.5 rounded bg-sky-500/20 text-sky-300">
                              MTF
                            </span>
                          )}
                          {t.has_fvg && (
                            <span className="text-[9px] px-1 py-0.5 rounded bg-amber-500/20 text-amber-300">
                              FVG
                            </span>
                          )}
                          {t.has_sweep && (
                             <span className="text-[9px] px-1 py-0.5 rounded bg-violet-500/20 text-violet-300">
                               TRAP
                             </span>
                            )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}

function ToggleRow({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (val: boolean) => void;
}) {
  return (
    <label className="flex items-center justify-between gap-2 text-xs font-mono text-slate-300 cursor-pointer select-none">
      <span>{label}</span>
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="accent-violet-500 h-3.5 w-3.5"
      />
    </label>
  );
}

function SliderRow({
  label,
  value,
  min,
  max,
  step,
  suffix,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  suffix: string;
  onChange: (val: number) => void;
}) {
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-[11px]">
        <span className="text-slate-400">{label}</span>
        <span className="text-slate-200 font-semibold">
          {value}
          {suffix}
        </span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-violet-500 h-1.5 bg-slate-800 rounded cursor-pointer"
      />
    </div>
  );
}

function MetricsCard({
  title,
  accent,
  metrics,
}: {
  title: string;
  accent: "sky" | "violet";
  metrics: BacktestMetrics;
}) {
  const borderClass =
    accent === "sky" ? "border-sky-500/30" : "border-violet-500/30";
  const badgeClass =
    accent === "sky"
      ? "bg-sky-500/15 text-sky-300"
      : "bg-violet-500/15 text-violet-300";

  return (
    <div className={`p-3.5 rounded bg-[#0b101b] border ${borderClass} space-y-3`}>
      <div className="flex items-center justify-between">
        <span className={`text-[11px] font-mono font-semibold px-2 py-0.5 rounded ${badgeClass}`}>
          {title}
        </span>
        <span className="text-xs font-mono text-slate-400 tabular-nums">
          {metrics.trades} Trades
        </span>
      </div>

      <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 font-mono tabular-nums">
        <StatBox label="Win Rate" value={`${metrics.win_rate_pct.toFixed(1)}%`} />
        <StatBox
          label="Profit Factor"
          value={metrics.profit_factor.toFixed(2)}
          positive={metrics.profit_factor >= 1.0}
        />
        <StatBox
          label="Expectancy"
          value={`${metrics.expectancy_r >= 0 ? "+" : ""}${metrics.expectancy_r.toFixed(3)}R`}
          positive={metrics.expectancy_r >= 0}
        />
        <StatBox
          label="Return"
          value={`${metrics.total_return_pct >= 0 ? "+" : ""}${metrics.total_return_pct.toFixed(1)}%`}
          positive={metrics.total_return_pct >= 0}
        />
        <StatBox label="Max DD" value={`${metrics.max_drawdown_pct.toFixed(1)}%`} />
        <StatBox
          label="Sharpe"
          value={metrics.sharpe_ratio.toFixed(2)}
          positive={metrics.sharpe_ratio >= 0}
        />
      </div>
    </div>
  );
}

function StatBox({
  label,
  value,
  positive,
}: {
  label: string;
  value: string;
  positive?: boolean;
}) {
  const color =
    positive === undefined
      ? "text-slate-200"
      : positive
      ? "text-emerald-400"
      : "text-rose-400";
  return (
    <div className="p-2 rounded bg-slate-950 border border-slate-800/80">
      <div className="text-[10px] text-slate-500 truncate">{label}</div>
      <div className={`text-xs font-semibold mt-0.5 ${color}`}>{value}</div>
    </div>
  );
}

function EquitySvgChart({
  points,
  splitTs,
  initialCapital,
}: {
  points: EquityPoint[];
  splitTs: number;
  initialCapital: number;
}) {
  if (points.length < 2) {
    return (
      <div className="h-48 flex items-center justify-center text-xs font-mono text-slate-500">
        Insufficient trades for equity curve.
      </div>
    );
  }

  const w = 600;
  const h = 190;
  const pad = 16;

  const vals = points.map((p) => p.equity);
  const minV = Math.min(initialCapital, ...vals);
  const maxV = Math.max(initialCapital, ...vals);
  const spanV = Math.max(1, maxV - minV);

  const toX = (idx: number) =>
    pad + (idx / Math.max(1, points.length - 1)) * (w - pad * 2);
  const toY = (val: number) =>
    h - pad - ((val - minV) / spanV) * (h - pad * 2);

  const polyPoints = points
    .map((p, i) => `${toX(i).toFixed(1)},${toY(p.equity).toFixed(1)}`)
    .join(" ");

  const baseY = toY(initialCapital);
  const splitIdx = points.findIndex((p) => p.ts >= splitTs);
  const splitX = splitIdx >= 0 ? toX(splitIdx) : null;
  const finalPos = points[points.length - 1].equity >= initialCapital;

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-48 bg-slate-950 rounded border border-slate-800/80">
      <line
        x1={pad}
        y1={baseY}
        x2={w - pad}
        y2={baseY}
        stroke="#334155"
        strokeDasharray="4 4"
        strokeWidth="1"
      />
      {splitX !== null && (
        <line
          x1={splitX}
          y1={pad}
          x2={splitX}
          y2={h - pad}
          stroke="#a78bfa"
          strokeDasharray="4 4"
          strokeWidth="1.2"
        />
      )}
      <polyline
        fill="none"
        stroke={finalPos ? "#10b981" : "#f43f5e"}
        strokeWidth="2"
        points={polyPoints}
      />
    </svg>
  );
}

function MonteCarloSvgChart({
  points,
  initialCapital,
}: {
  points: MonteCarloPoint[];
  initialCapital: number;
}) {
  if (points.length < 2) {
    return (
      <div className="h-48 flex items-center justify-center text-xs font-mono text-slate-500">
        Insufficient trades for Monte Carlo simulation.
      </div>
    );
  }

  const w = 600;
  const h = 190;
  const pad = 16;

  const minV = Math.min(initialCapital, ...points.map((p) => p.p05));
  const maxV = Math.max(initialCapital, ...points.map((p) => p.p95));
  const spanV = Math.max(1, maxV - minV);

  const toX = (idx: number) =>
    pad + (idx / Math.max(1, points.length - 1)) * (w - pad * 2);
  const toY = (val: number) =>
    h - pad - ((val - minV) / spanV) * (h - pad * 2);

  const outerUpper = points.map((p, i) => `${toX(i).toFixed(1)},${toY(p.p95).toFixed(1)}`);
  const outerLower = [...points]
    .reverse()
    .map((p, idx) => {
      const origIdx = points.length - 1 - idx;
      return `${toX(origIdx).toFixed(1)},${toY(p.p05).toFixed(1)}`;
    });

  const innerUpper = points.map((p, i) => `${toX(i).toFixed(1)},${toY(p.p75).toFixed(1)}`);
  const innerLower = [...points]
    .reverse()
    .map((p, idx) => {
      const origIdx = points.length - 1 - idx;
      return `${toX(origIdx).toFixed(1)},${toY(p.p25).toFixed(1)}`;
    });

  const medianLine = points
    .map((p, i) => `${toX(i).toFixed(1)},${toY(p.p50).toFixed(1)}`)
    .join(" ");

  const baseY = toY(initialCapital);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-48 bg-slate-950 rounded border border-slate-800/80">
      <polygon
        points={[...outerUpper, ...outerLower].join(" ")}
        fill="rgba(139, 92, 246, 0.14)"
      />
      <polygon
        points={[...innerUpper, ...innerLower].join(" ")}
        fill="rgba(139, 92, 246, 0.25)"
      />
      <line
        x1={pad}
        y1={baseY}
        x2={w - pad}
        y2={baseY}
        stroke="#334155"
        strokeDasharray="4 4"
        strokeWidth="1"
      />
      <polyline
        fill="none"
        stroke="#c4b5fd"
        strokeWidth="2"
        points={medianLine}
      />
    </svg>
  );
}