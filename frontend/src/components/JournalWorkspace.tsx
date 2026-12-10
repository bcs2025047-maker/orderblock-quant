import { useCallback, useEffect, useState } from "react";
import {
  calculatePositionSizeApi,
  closeJournalTradeApi,
  createJournalTradeApi,
  deleteJournalTradeApi,
  fetchJournalAnalytics,
  fetchJournalTrades,
  shortSymbol,
} from "../lib/api";
import type {
  JournalAnalytics,
  JournalDraft,
  JournalEquityPoint,
  JournalTrade,
  PositionSizeResult,
} from "../types/market";

interface JournalWorkspaceProps {
  draft: JournalDraft | null;
  onDraftConsumed: () => void;
}

const AVAILABLE_TAGS = ["OB", "MTF", "FVG", "VWAP", "TRAP", "BREAKER"];

function formatInr(val: number): string {
  return val.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatDate(iso: string | null): string {
  if (!iso) return "--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function JournalWorkspace({
  draft,
  onDraftConsumed,
}: JournalWorkspaceProps) {
  // Position sizer & new-trade form state
  const [symbol, setSymbol] = useState("NSE:RELIANCE-EQ");
  const [direction, setDirection] = useState<"LONG" | "SHORT">("LONG");
  const [capital, setCapital] = useState(100000);
  const [riskPct, setRiskPct] = useState(1.0);
  const [lotSize, setLotSize] = useState(1);
  const [entryPrice, setEntryPrice] = useState(1300);
  const [stopPrice, setStopPrice] = useState(1285);
  const [targetPrice, setTargetPrice] = useState(1330);
  const [manualQty, setManualQty] = useState<number | null>(null);
  const [feesInr, setFeesInr] = useState(40);
  const [regime, setRegime] = useState("BULLISH");
  const [tags, setTags] = useState<string[]>(["OB", "VWAP"]);
  const [notes, setNotes] = useState("");

  const [sizing, setSizing] = useState<PositionSizeResult | null>(null);
  const [sizingErr, setSizingErr] = useState<string | null>(null);

  // Ledger & analytics state
  const [trades, setTrades] = useState<JournalTrade[]>([]);
  const [analytics, setAnalytics] = useState<JournalAnalytics | null>(null);
  const [statusFilter, setStatusFilter] = useState<"ALL" | "OPEN" | "CLOSED">(
    "ALL"
  );
  const [submitting, setSubmitting] = useState(false);
  const [formErr, setFormErr] = useState<string | null>(null);

  // Inline close-trade drawer state
  const [closingId, setClosingId] = useState<number | null>(null);
  const [exitInput, setExitInput] = useState("");
  const [closeFeesInput, setCloseFeesInput] = useState("");

  const refreshData = useCallback(async () => {
    try {
      const [tradeList, stats] = await Promise.all([
        fetchJournalTrades(statusFilter === "ALL" ? undefined : statusFilter),
        fetchJournalAnalytics(),
      ]);
      setTrades(tradeList);
      setAnalytics(stats);
    } catch (err) {
      setFormErr(
        err instanceof Error ? err.message : "Failed to load journal data"
      );
    }
  }, [statusFilter]);

  useEffect(() => {
    refreshData();
  }, [refreshData]);

  // Apply one-click draft sent from the Live Chart InspectorPanel
  useEffect(() => {
    if (!draft) return;
    setSymbol(draft.symbol);
    setDirection(draft.direction);
    setEntryPrice(draft.entry_price);
    setStopPrice(draft.stop_price);
    setTargetPrice(draft.target_price);
    setRegime(draft.regime);
    setTags(draft.setup_tags);
    setNotes(draft.notes);
    setManualQty(null);
    onDraftConsumed();
  }, [draft, onDraftConsumed]);

  // Live Position-Sizing sync via backend API (debounced 200 ms)
  useEffect(() => {
    if (
      capital <= 0 ||
      riskPct <= 0 ||
      entryPrice <= 0 ||
      stopPrice <= 0 ||
      targetPrice <= 0
    ) {
      setSizing(null);
      return;
    }

    const timer = window.setTimeout(async () => {
      try {
        const res = await calculatePositionSizeApi({
          capital,
          risk_pct: riskPct,
          entry_price: entryPrice,
          stop_price: stopPrice,
          target_price: targetPrice,
          direction,
          lot_size: Math.max(1, lotSize),
        });
        setSizing(res);
        setSizingErr(null);
      } catch (err) {
        setSizing(null);
        setSizingErr(
          err instanceof Error ? err.message : "Invalid stop/entry levels"
        );
      }
    }, 200);

    return () => clearTimeout(timer);
  }, [capital, riskPct, entryPrice, stopPrice, targetPrice, direction, lotSize]);

  const toggleTag = (tag: string) => {
    setTags((prev) =>
      prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]
    );
  };

  const effectiveQty = manualQty ?? sizing?.quantity ?? 0;

  const handleLogTrade = async (e: React.FormEvent) => {
    e.preventDefault();
    if (effectiveQty <= 0) {
      setFormErr("Quantity must be greater than 0. Adjust risk or stop distance.");
      return;
    }
    setSubmitting(true);
    setFormErr(null);
    try {
      await createJournalTradeApi({
        symbol: symbol.trim().toUpperCase(),
        direction,
        entry_price: entryPrice,
        stop_price: stopPrice,
        target_price: targetPrice,
        quantity: effectiveQty,
        fees_inr: feesInr,
        regime,
        setup_tags: tags,
        notes: notes.trim(),
      });
      setNotes("");
      setManualQty(null);
      await refreshData();
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Failed to log trade");
    } finally {
      setSubmitting(false);
    }
  };

  const handleStartClose = (trade: JournalTrade) => {
    setClosingId(trade.id);
    setExitInput(String(trade.target_price));
    setCloseFeesInput(String(trade.fees_inr));
  };

  const handleConfirmClose = async (tradeId: number) => {
    const exitVal = Number(exitInput);
    const feeVal = Number(closeFeesInput);
    if (!Number.isFinite(exitVal) || exitVal <= 0) {
      setFormErr("Enter a valid exit price.");
      return;
    }
    setFormErr(null);
    try {
      await closeJournalTradeApi(tradeId, {
        exit_price: exitVal,
        fees_inr: Number.isFinite(feeVal) && feeVal >= 0 ? feeVal : undefined,
      });
      setClosingId(null);
      await refreshData();
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Failed to close trade");
    }
  };

  const handleDelete = async (tradeId: number) => {
    try {
      await deleteJournalTradeApi(tradeId);
      await refreshData();
    } catch (err) {
      setFormErr(err instanceof Error ? err.message : "Failed to delete trade");
    }
  };

  return (
    <div className="flex-1 flex min-h-0 overflow-hidden bg-[#090d16]">
      {/* Left Sidebar: NSE Risk Calculator & Trade Logger */}
      <aside className="w-80 xl:w-96 shrink-0 border-r border-slate-800 bg-[#0b101b] flex flex-col h-full overflow-y-auto p-3.5 space-y-4">
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Risk Manager &amp; Trade Ticket
          </h2>
          <p className="text-[11px] font-mono text-slate-500 mt-0.5">
            Fixed-Fractional NSE Position Sizer
          </p>
        </div>

        <form onSubmit={handleLogTrade} className="space-y-3 font-mono text-xs">
          {/* Symbol & Direction */}
          <div className="grid grid-cols-3 gap-2">
            <div className="col-span-2">
              <label className="block text-[10px] text-slate-500 mb-1">
                SYMBOL
              </label>
              <input
                type="text"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value)}
                required
                className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1.5 text-slate-100 focus:outline-none focus:border-slate-600"
              />
            </div>
            <div>
              <label className="block text-[10px] text-slate-500 mb-1">
                SIDE
              </label>
              <div className="grid grid-cols-2 gap-1 bg-slate-950 p-0.5 rounded border border-slate-800">
                <button
                  type="button"
                  onClick={() => setDirection("LONG")}
                  className={`py-1 text-[10px] rounded ${
                    direction === "LONG"
                      ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                      : "text-slate-400"
                  }`}
                >
                  LONG
                </button>
                <button
                  type="button"
                  onClick={() => setDirection("SHORT")}
                  className={`py-1 text-[10px] rounded ${
                    direction === "SHORT"
                      ? "bg-rose-500/20 text-rose-300 border border-rose-500/40"
                      : "text-slate-400"
                  }`}
                >
                  SHORT
                </button>
              </div>
            </div>
          </div>

          {/* Account Risk Inputs */}
          <div className="grid grid-cols-3 gap-2">
            <NumberField
              label="CAPITAL (INR)"
              value={capital}
              step={5000}
              onChange={(v) => setCapital(v)}
            />
            <NumberField
              label="RISK (%)"
              value={riskPct}
              step={0.25}
              onChange={(v) => setRiskPct(v)}
            />
            <NumberField
              label="LOT SIZE"
              value={lotSize}
              step={1}
              onChange={(v) => setLotSize(Math.max(1, Math.floor(v)))}
            />
          </div>

          {/* Price Levels */}
          <div className="grid grid-cols-3 gap-2">
            <NumberField
              label="ENTRY"
              value={entryPrice}
              step={0.05}
              onChange={(v) => setEntryPrice(v)}
            />
            <NumberField
              label="STOP LOSS"
              value={stopPrice}
              step={0.05}
              onChange={(v) => setStopPrice(v)}
            />
            <NumberField
              label="TARGET"
              value={targetPrice}
              step={0.05}
              onChange={(v) => setTargetPrice(v)}
            />
          </div>

          {/* Live Sizing Output Box */}
          <div className="p-2.5 rounded bg-slate-950 border border-slate-800 space-y-1.5 tabular-nums">
            <div className="flex items-center justify-between text-[10px] uppercase text-slate-500">
              <span>Calculated Sizing</span>
              {sizing && (
                <span className="text-amber-300 font-semibold">
                  Planned {sizing.planned_rr.toFixed(2)}R
                </span>
              )}
            </div>

            {sizingErr ? (
              <div className="text-[11px] text-rose-400">{sizingErr}</div>
            ) : sizing ? (
              <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
                <div className="flex justify-between">
                  <span className="text-slate-500">Qty</span>
                  <strong className="text-slate-100">
                    {sizing.quantity}
                    {lotSize > 1 ? ` (${sizing.lots}L)` : ""}
                  </strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Risk/sh</span>
                  <strong className="text-slate-200">
                    {sizing.risk_per_unit.toFixed(2)}
                  </strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Actual Risk</span>
                  <strong className="text-rose-300">
                    Rs {formatInr(sizing.actual_risk_inr)}
                  </strong>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Leverage</span>
                  <strong className="text-sky-300">
                    {sizing.leverage_used.toFixed(2)}x
                  </strong>
                </div>
              </div>
            ) : (
              <div className="text-[11px] text-slate-500">
                Enter valid price levels...
              </div>
            )}
          </div>

          {/* Quantity Override, Est. Fees & Regime */}
          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block text-[10px] text-slate-500 mb-1">
                QTY OVERRIDE
              </label>
              <input
                type="number"
                min={1}
                placeholder={String(sizing?.quantity ?? 0)}
                value={manualQty ?? ""}
                onChange={(e) =>
                  setManualQty(e.target.value ? Number(e.target.value) : null)
                }
                className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1.5 text-slate-100 focus:outline-none focus:border-slate-600"
              />
            </div>
            <NumberField
              label="EST. FEES"
              value={feesInr}
              step={5}
              onChange={(v) => setFeesInr(Math.max(0, v))}
            />
            <div>
              <label className="block text-[10px] text-slate-500 mb-1">
                REGIME
              </label>
              <select
                value={regime}
                onChange={(e) => setRegime(e.target.value)}
                className="w-full bg-slate-950 border border-slate-800 rounded px-1.5 py-1.5 text-slate-200 focus:outline-none focus:border-slate-600"
              >
                <option value="BULLISH">BULLISH</option>
                <option value="BEARISH">BEARISH</option>
                <option value="TRENDING">TRENDING</option>
                <option value="CHOPPY">CHOPPY</option>
              </select>
            </div>
          </div>

          {/* Setup Tag Selector */}
          <div>
            <label className="block text-[10px] text-slate-500 mb-1.5">
              CONFLUENCE TAGS
            </label>
            <div className="flex flex-wrap gap-1.5">
              {AVAILABLE_TAGS.map((tag) => {
                const active = tags.includes(tag);
                return (
                  <button
                    type="button"
                    key={tag}
                    onClick={() => toggleTag(tag)}
                    className={`px-2 py-0.5 text-[10px] rounded border transition ${
                      active
                        ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
                        : "bg-slate-950 text-slate-500 border-slate-800 hover:text-slate-300"
                    }`}
                  >
                    {tag}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Trade Rationale Notes */}
          <div>
            <label className="block text-[10px] text-slate-500 mb-1">
              EXECUTION NOTES
            </label>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Confluence rationale, HTF level, market context..."
              className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1.5 text-slate-200 placeholder-slate-600 focus:outline-none focus:border-slate-600"
            />
          </div>

          <button
            type="submit"
            disabled={submitting || effectiveQty <= 0}
            className="w-full py-2.5 px-3 rounded bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-xs font-mono font-semibold text-slate-950 tracking-wider transition"
          >
            {submitting
              ? "LOGGING TRADE..."
              : `LOG ${direction} (${effectiveQty} QTY)`}
          </button>

          {formErr && (
            <div className="p-2 rounded bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-300">
              {formErr}
            </div>
          )}
        </form>
      </aside>

      {/* Main Right Workspace: KPIs, R-Curve, Tag Attribution & Ledger */}
      <main className="flex-1 overflow-y-auto p-4 space-y-4">
        {/* KPI Strip */}
        <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2.5 font-mono tabular-nums">
          <KpiBox
            label="Net P&L (INR)"
            value={
              analytics
                ? `${analytics.total_pnl_inr >= 0 ? "+" : ""}Rs ${formatInr(analytics.total_pnl_inr)}`
                : "Rs 0.00"
            }
            positive={analytics ? analytics.total_pnl_inr >= 0 : undefined}
          />
          <KpiBox
            label="Cumulative R"
            value={
              analytics
                ? `${analytics.total_r >= 0 ? "+" : ""}${analytics.total_r.toFixed(2)}R`
                : "0.00R"
            }
            positive={analytics ? analytics.total_r >= 0 : undefined}
          />
          <KpiBox
            label="Win Rate"
            value={`${analytics?.win_rate_pct.toFixed(1) ?? "0.0"}%`}
          />
          <KpiBox
            label="Profit Factor"
            value={analytics?.profit_factor.toFixed(2) ?? "0.00"}
            positive={analytics ? analytics.profit_factor >= 1.0 : undefined}
          />
          <KpiBox
            label="Expectancy"
            value={
              analytics
                ? `${analytics.expectancy_r >= 0 ? "+" : ""}${analytics.expectancy_r.toFixed(3)}R`
                : "0.000R"
            }
            positive={analytics ? analytics.expectancy_r >= 0 : undefined}
          />
          <KpiBox
            label="Open Risk"
            value={`Rs ${formatInr(analytics?.open_risk_inr ?? 0)}`}
          />
          <KpiBox
            label="Max DD (R)"
            value={`${analytics?.max_drawdown_r.toFixed(2) ?? "0.00"}R`}
          />
        </div>

        {/* Analytics Row: Cumulative R Curve + Setup Tag Attribution */}
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="p-3.5 rounded bg-[#0b101b] border border-slate-800 flex flex-col">
            <div className="flex items-center justify-between mb-2">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Realized R-Multiple Equity Curve
                </h3>
                <p className="text-[11px] font-mono text-slate-500">
                  Closed Trades: {analytics?.closed_trades ?? 0} | Avg Win{" "}
                  {analytics?.avg_win_r.toFixed(2) ?? "0.00"}R / Avg Loss{" "}
                  {analytics?.avg_loss_r.toFixed(2) ?? "0.00"}R
                </p>
              </div>
            </div>
            <CumulativeRSvg points={analytics?.equity_curve ?? []} />
          </div>

          <div className="p-3.5 rounded bg-[#0b101b] border border-slate-800 flex flex-col">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Confluence Tag Attribution
              </h3>
              <span className="text-[11px] font-mono text-slate-500">
                Closed Setups Only
              </span>
            </div>
            {!analytics || analytics.tag_attribution.length === 0 ? (
              <div className="flex-1 min-h-[160px] flex items-center justify-center text-xs font-mono text-slate-500">
                Close at least one trade to measure setup expectancy.
              </div>
            ) : (
              <div className="overflow-y-auto max-h-44">
                <table className="w-full text-left border-collapse font-mono text-xs tabular-nums">
                  <thead className="text-[10px] uppercase text-slate-500 border-b border-slate-800">
                    <tr>
                      <th className="py-1.5">Tag</th>
                      <th className="py-1.5 text-right">Trades</th>
                      <th className="py-1.5 text-right">Win Rate</th>
                      <th className="py-1.5 text-right">Exp (R)</th>
                      <th className="py-1.5 text-right">Total R</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {analytics.tag_attribution.map((row) => (
                      <tr key={row.tag}>
                        <td className="py-1.5">
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-amber-300">
                            {row.tag}
                          </span>
                        </td>
                        <td className="py-1.5 text-right text-slate-300">
                          {row.trades}
                        </td>
                        <td className="py-1.5 text-right text-slate-300">
                          {row.win_rate_pct.toFixed(1)}%
                        </td>
                        <td
                          className={`py-1.5 text-right font-semibold ${
                            row.expectancy_r >= 0
                              ? "text-emerald-400"
                              : "text-rose-400"
                          }`}
                        >
                          {row.expectancy_r >= 0 ? "+" : ""}
                          {row.expectancy_r.toFixed(3)}R
                        </td>
                        <td
                          className={`py-1.5 text-right ${
                            row.total_r >= 0
                              ? "text-emerald-400"
                              : "text-rose-400"
                          }`}
                        >
                          {row.total_r >= 0 ? "+" : ""}
                          {row.total_r.toFixed(2)}R
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>

        {/* Trade Ledger Table */}
        <div className="rounded bg-[#0b101b] border border-slate-800 overflow-hidden">
          <div className="px-3.5 py-2.5 border-b border-slate-800 flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Persistent Trade Journal ({trades.length})
            </h3>
            <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800 font-mono text-[11px]">
              {(["ALL", "OPEN", "CLOSED"] as const).map((st) => (
                <button
                  key={st}
                  onClick={() => setStatusFilter(st)}
                  className={`px-2 py-0.5 rounded transition ${
                    statusFilter === st
                      ? "bg-slate-800 text-slate-100"
                      : "text-slate-500 hover:text-slate-300"
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto">
            {trades.length === 0 ? (
              <div className="p-8 text-center text-xs font-mono text-slate-500">
                No trades logged yet. Use the left Risk Manager ticket or click
                LOG SETUP on any live chart.
              </div>
            ) : (
              <table className="w-full text-left border-collapse font-mono text-xs tabular-nums">
                <thead className="bg-slate-950 text-[10px] uppercase text-slate-500">
                  <tr>
                    <th className="py-2 px-3">Opened</th>
                    <th className="py-2 px-3">Symbol</th>
                    <th className="py-2 px-3">Side</th>
                    <th className="py-2 px-3 text-right">Qty</th>
                    <th className="py-2 px-3 text-right">Entry</th>
                    <th className="py-2 px-3 text-right">Stop / Target</th>
                    <th className="py-2 px-3 text-right">Exit</th>
                    <th className="py-2 px-3 text-right">Net P&amp;L / R</th>
                    <th className="py-2 px-3">Tags</th>
                    <th className="py-2 px-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {trades.map((t) => {
                    const isClosing = closingId === t.id;
                    return (
                      <tr key={t.id} className="hover:bg-slate-900/50">
                        <td className="py-2 px-3 text-slate-400 whitespace-nowrap">
                          {formatDate(t.opened_at)}
                        </td>
                        <td className="py-2 px-3">
                          <div className="font-semibold text-slate-200">
                            {shortSymbol(t.symbol)}
                          </div>
                          {t.notes && (
                            <div className="text-[10px] text-slate-500 truncate max-w-[180px]">
                              {t.notes}
                            </div>
                          )}
                        </td>
                        <td className="py-2 px-3">
                          <span
                            className={`font-semibold ${
                              t.direction === "LONG"
                                ? "text-emerald-400"
                                : "text-rose-400"
                            }`}
                          >
                            {t.direction}
                          </span>
                          <div className="text-[10px] text-slate-500">
                            {t.status}
                          </div>
                        </td>
                        <td className="py-2 px-3 text-right text-slate-300">
                          {t.quantity}
                        </td>
                        <td className="py-2 px-3 text-right text-slate-200">
                          {t.entry_price.toFixed(2)}
                        </td>
                        <td className="py-2 px-3 text-right text-slate-400 whitespace-nowrap">
                          {t.stop_price.toFixed(2)} / {t.target_price.toFixed(2)}
                        </td>
                        <td className="py-2 px-3 text-right text-slate-200">
                          {t.exit_price !== null ? t.exit_price.toFixed(2) : "--"}
                        </td>
                        <td className="py-2 px-3 text-right whitespace-nowrap">
                          {t.status === "CLOSED" &&
                          t.realized_pnl !== null &&
                          t.realized_r !== null ? (
                            <div
                              className={
                                t.realized_pnl >= 0
                                  ? "text-emerald-400 font-semibold"
                                  : "text-rose-400 font-semibold"
                              }
                            >
                              {t.realized_pnl >= 0 ? "+" : ""}
                              {formatInr(t.realized_pnl)} (
                              {t.realized_r >= 0 ? "+" : ""}
                              {t.realized_r.toFixed(2)}R)
                            </div>
                          ) : (
                            <span className="text-slate-500">
                              Risk Rs {formatInr(t.risk_amount)}
                            </span>
                          )}
                        </td>
                        <td className="py-2 px-3">
                          <div className="flex flex-wrap gap-1">
                            {t.setup_tags.map((tag) => (
                              <span
                                key={tag}
                                className="text-[9px] px-1 py-0.5 rounded bg-slate-800 text-sky-300"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="py-2 px-3 text-right whitespace-nowrap">
                          {isClosing ? (
                            <div className="flex items-center justify-end gap-1">
                              <input
                                type="number"
                                step="0.05"
                                value={exitInput}
                                onChange={(e) => setExitInput(e.target.value)}
                                placeholder="Exit"
                                className="w-20 bg-slate-950 border border-slate-700 rounded px-1.5 py-0.5 text-[11px] text-slate-100"
                              />
                              <input
                                type="number"
                                step="1"
                                value={closeFeesInput}
                                onChange={(e) =>
                                  setCloseFeesInput(e.target.value)
                                }
                                placeholder="Fees"
                                className="w-14 bg-slate-950 border border-slate-700 rounded px-1.5 py-0.5 text-[11px] text-slate-100"
                              />
                              <button
                                onClick={() => handleConfirmClose(t.id)}
                                className="px-2 py-0.5 rounded bg-emerald-600 hover:bg-emerald-500 text-[10px] text-white"
                              >
                                SAVE
                              </button>
                              <button
                                onClick={() => setClosingId(null)}
                                className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-400"
                              >
                                X
                              </button>
                            </div>
                          ) : (
                            <div className="flex items-center justify-end gap-1.5">
                              {t.status === "OPEN" && (
                                <button
                                  onClick={() => handleStartClose(t)}
                                  className="px-2 py-0.5 rounded bg-sky-500/20 hover:bg-sky-500/30 text-sky-300 border border-sky-500/40 text-[10px]"
                                >
                                  CLOSE
                                </button>
                              )}
                              <button
                                onClick={() => handleDelete(t.id)}
                                className="px-2 py-0.5 rounded bg-slate-900 hover:bg-rose-500/20 text-slate-500 hover:text-rose-300 border border-slate-800 text-[10px]"
                              >
                                DEL
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}

function NumberField({
  label,
  value,
  step,
  onChange,
}: {
  label: string;
  value: number;
  step: number;
  onChange: (val: number) => void;
}) {
  return (
    <div>
      <label className="block text-[10px] text-slate-500 mb-1">{label}</label>
      <input
        type="number"
        step={step}
        value={Number.isFinite(value) ? value : ""}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full bg-slate-950 border border-slate-800 rounded px-2 py-1.5 text-slate-100 tabular-nums focus:outline-none focus:border-slate-600"
      />
    </div>
  );
}

function KpiBox({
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
      ? "text-slate-100"
      : positive
      ? "text-emerald-400"
      : "text-rose-400";
  return (
    <div className="p-2.5 rounded bg-[#0b101b] border border-slate-800">
      <div className="text-[10px] text-slate-500 truncate">{label}</div>
      <div className={`text-sm font-semibold mt-0.5 truncate ${color}`}>
        {value}
      </div>
    </div>
  );
}

function CumulativeRSvg({ points }: { points: JournalEquityPoint[] }) {
  if (points.length === 0) {
    return (
      <div className="h-44 flex items-center justify-center text-xs font-mono text-slate-500 bg-slate-950 rounded border border-slate-800/80">
        No closed trades yet.
      </div>
    );
  }

  const w = 600;
  const h = 176;
  const pad = 18;

  const rVals = [0, ...points.map((p) => p.cum_r)];
  const minR = Math.min(-0.5, ...rVals);
  const maxR = Math.max(0.5, ...rVals);
  const span = Math.max(0.1, maxR - minR);

  const toX = (idx: number) =>
    pad + (idx / Math.max(1, rVals.length - 1)) * (w - pad * 2);
  const toY = (val: number) => h - pad - ((val - minR) / span) * (h - pad * 2);

  const poly = rVals
    .map((val, i) => `${toX(i).toFixed(1)},${toY(val).toFixed(1)}`)
    .join(" ");
  const zeroY = toY(0);
  const finalPos = rVals[rVals.length - 1] >= 0;

  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="w-full h-44 bg-slate-950 rounded border border-slate-800/80"
    >
      <line
        x1={pad}
        y1={zeroY}
        x2={w - pad}
        y2={zeroY}
        stroke="#334155"
        strokeDasharray="4 4"
        strokeWidth="1"
      />
      <polyline
        fill="none"
        stroke={finalPos ? "#10b981" : "#f43f5e"}
        strokeWidth="2"
        points={poly}
      />
    </svg>
  );
}