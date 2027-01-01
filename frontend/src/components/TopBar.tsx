import { useEffect, useState } from "react";
import {
  fetchAuthStatus,
  triggerIncrementalSync,
  type AuthStatus,
} from "../lib/api";
import type {
  EngineTelemetry,
  FeedMode,
  StreamMeta,
  WorkspaceTab,
} from "../types/market";

interface TopBarProps {
  activeTab: WorkspaceTab;
  onTabChange: (tab: WorkspaceTab) => void;
  meta: StreamMeta | null;
  telemetry: EngineTelemetry | null;
  wsConnected: boolean;
  sessions: string[];
  selectedSession: string;
  selectedSpeed: number;
  switching: boolean;
  errorMsg: string | null;
  onSessionChange: (date: string) => void;
  onSpeedChange: (speed: number) => void;
  onSwitchMode: (mode: FeedMode) => void;
}

export function TopBar({
  activeTab,
  onTabChange,
  meta,
  telemetry,
  wsConnected,
  sessions,
  selectedSession,
  selectedSpeed,
  switching,
  errorMsg,
  onSessionChange,
  onSpeedChange,
  onSwitchMode,
}: TopBarProps) {
  const mode = meta?.mode ?? "replay";
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [syncing, setSyncing] = useState(false);

  const isBackendSyncing = Boolean(auth?.sync?.running);

  useEffect(() => {
    let active = true;
    const poll = () => {
      if (document.hidden) return;
      fetchAuthStatus()
        .then((res) => {
          if (active) setAuth(res);
        })
        .catch(() => {});
    };

    poll();
    const id = window.setInterval(poll, isBackendSyncing ? 10000 : 60000);
    const onVisibility = () => {
      if (!document.hidden) poll();
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      active = false;
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [isBackendSyncing]);
  const handleConnectFyers = () => {
    if (auth?.login_url) {
      window.location.href = auth.login_url;
    }
  };

  const handleSyncToday = async () => {
    if (syncing || auth?.sync?.running) return;
    setSyncing(true);
    try {
      const res = await triggerIncrementalSync(3);
      if (!res.ok && res.error) alert(res.error);
    } catch (err) {
      console.error("Sync request timed out:", err);
    } finally {
      const updated = await fetchAuthStatus().catch(() => null);
      if (updated) setAuth(updated);
      setSyncing(false);
    }
  };

  const isSyncRunning = syncing || Boolean(auth?.sync?.running);
  const showFeedControls =
    activeTab === "terminal" ||
    activeTab === "funnel" ||
    activeTab === "moneyflow";

  return (
    <header className="h-12 shrink-0 border-b border-slate-800 bg-[#0d1320] px-4 flex items-center justify-between gap-4">
      {/* Left: Brand, Workspace Tabs & Feed Controls */}
      <div className="flex items-center gap-3 min-w-0">
        <div className="flex items-center gap-2 shrink-0">
          <div className="w-2.5 h-2.5 rounded-sm bg-emerald-400" />
          <span className="text-sm font-semibold tracking-wider text-slate-100">
            ORDERBLOCK QUANT
          </span>
        </div>

        {/* Workspace Switcher */}
        <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800 shrink-0">
          <button
            onClick={() => onTabChange("terminal")}
            className={`px-2.5 py-1 text-xs font-mono rounded transition ${
              activeTab === "terminal"
                ? "bg-slate-800 text-slate-100 border border-slate-600"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            LIVE TERMINAL
          </button>
          <button
            onClick={() => onTabChange("funnel")}
            className={`px-2.5 py-1 text-xs font-mono rounded transition ${
              activeTab === "funnel"
                ? "bg-sky-500/20 text-sky-300 border border-sky-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            TOP PICKS
          </button>
          <button
            onClick={() => onTabChange("moneyflow")}
            className={`px-2.5 py-1 text-xs font-mono rounded transition ${
              activeTab === "moneyflow"
                ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            MONEY FLOW
          </button>
          <button
            onClick={() => onTabChange("backtest")}
            className={`px-2.5 py-1 text-xs font-mono rounded transition ${
              activeTab === "backtest"
                ? "bg-violet-500/20 text-violet-300 border border-violet-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            BACKTEST LAB
          </button>
          <button
            onClick={() => onTabChange("journal")}
            className={`px-2.5 py-1 text-xs font-mono rounded transition ${
              activeTab === "journal"
                ? "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            JOURNAL
          </button>
        </div>

        {showFeedControls && (
          <>
            <div className="h-5 w-px bg-slate-800 hidden sm:block" />

            {/* Live vs Replay Switcher */}
            <div className="flex items-center gap-1 bg-slate-950 p-0.5 rounded border border-slate-800">
              <button
                disabled={switching}
                onClick={() => onSwitchMode("live")}
                className={`px-2.5 py-1 text-xs font-mono rounded transition ${
                  mode === "live"
                    ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                LIVE FYERS
              </button>
              <button
                disabled={switching}
                onClick={() => onSwitchMode("replay")}
                className={`px-2.5 py-1 text-xs font-mono rounded transition ${
                  mode === "replay"
                    ? "bg-sky-500/20 text-sky-300 border border-sky-500/40"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                REPLAY
              </button>
            </div>

            {/* Replay Session & Speed Controls */}
            <div className="hidden xl:flex items-center gap-2">
              <select
                value={selectedSession}
                onChange={(e) => onSessionChange(e.target.value)}
                className="bg-slate-950 border border-slate-800 text-xs font-mono text-slate-300 rounded px-2 py-1 focus:outline-none focus:border-slate-600"
              >
                {sessions.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>

              <select
                value={selectedSpeed}
                onChange={(e) => onSpeedChange(Number(e.target.value))}
                className="bg-slate-950 border border-slate-800 text-xs font-mono text-slate-300 rounded px-2 py-1 focus:outline-none focus:border-slate-600"
              >
                <option value={1}>1x</option>
                <option value={10}>10x</option>
                <option value={30}>30x</option>
                <option value={100}>100x</option>
                <option value={0}>MAX</option>
              </select>

              <button
                disabled={switching}
                onClick={() => onSwitchMode("replay")}
                className="px-2.5 py-1 text-xs font-mono rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
              >
                {switching ? "LOADING..." : "RESTART"}
              </button>
            </div>
          </>
        )}

        {errorMsg && (
          <span className="text-xs font-mono text-rose-400 truncate max-w-xs">
            {errorMsg}
          </span>
        )}
      </div>

      {/* Right: Live Quant Engine Telemetry */}
      <div className="flex items-center gap-4 text-xs font-mono tabular-nums shrink-0">
        <div className="hidden md:flex items-center gap-3 text-slate-400">
          <span>
            TICKS{" "}
            <strong className="text-slate-200">
              {telemetry ? telemetry.ticks.toLocaleString() : "0"}
            </strong>
          </span>
          <span>
            p50{" "}
            <strong className="text-emerald-400">
              {telemetry ? `${telemetry.p50_us.toFixed(1)} us` : "--"}
            </strong>
          </span>
          <span>
            p99{" "}
            <strong className="text-sky-400">
              {telemetry ? `${(telemetry.p99_us / 1000).toFixed(2)} ms` : "--"}
            </strong>
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          {auth && !auth.valid_today && auth.login_url ? (
            <button
              onClick={handleConnectFyers}
              className="px-2 py-1 text-[11px] font-mono font-semibold rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 transition"
            >
              CONNECT FYERS
            </button>
          ) : (
            <button
              disabled={isSyncRunning || !auth?.valid_today}
              onClick={handleSyncToday}
              title={
                auth?.sync?.last_error ??
                "Merge latest 3 days of NSE candles into Parquet"
              }
              className="px-2 py-1 text-[11px] font-mono rounded bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-sky-300 border border-slate-700 transition"
            >
              {isSyncRunning
                ? `SYNC ${auth?.sync?.completed ?? 0}/${auth?.sync?.total ?? 0}`
                : "SYNC 3D"}
            </button>
          )}
        </div>

        <div className="flex items-center gap-1.5 px-2 py-1 rounded bg-slate-950 border border-slate-800">
          <span
            className={`w-2 h-2 rounded-full ${
              wsConnected ? "bg-emerald-400" : "bg-rose-500"
            }`}
          />
          <span className="text-[11px] text-slate-300">
            {wsConnected ? "STREAMING" : "OFFLINE"}
          </span>
        </div>
      </div>
    </header>
  );
}