import { useCallback, useEffect, useState } from "react";
import { BacktestLab } from "./components/BacktestLab";
import { InspectorPanel } from "./components/InspectorPanel";
import { JournalWorkspace } from "./components/JournalWorkspace";
import { MoneyFlowWorkspace } from "./components/MoneyFlowWorkspace";
import { OrderBlockFunnelWorkspace } from "./components/OrderBlockFunnelWorkspace";
import { QuantChart } from "./components/QuantChart";
import { ScannerPanel } from "./components/ScannerPanel";
import { TopBar } from "./components/TopBar";
import { fetchSessions, switchFeedMode, WS_BASE } from "./lib/api";
import type {
  ChartLayerToggles,
  ChartSnapshot,
  FeedMode,
  JournalDraft,
  LeaderboardData,
  StreamMeta,
  WorkspaceTab,
} from "./types/market";

export default function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("terminal");
  const [journalDraft, setJournalDraft] = useState<JournalDraft | null>(null);
  const [isTabVisible, setIsTabVisible] = useState<boolean>(
    () => typeof document === "undefined" || !document.hidden
  );

  const [meta, setMeta] = useState<StreamMeta | null>(null);
  const [leaderboard, setLeaderboard] = useState<LeaderboardData | null>(null);
  const [selectedSymbol, setSelectedSymbol] = useState<string>("NSE:RELIANCE-EQ");
  const [chartSnapshot, setChartSnapshot] = useState<ChartSnapshot | null>(null);
  const [wsConnected, setWsConnected] = useState<boolean>(false);

  const [sessions, setSessions] = useState<string[]>([]);
  const [selectedSession, setSelectedSession] = useState<string>("");
  const [selectedSpeed, setSelectedSpeed] = useState<number>(30);
  const [switching, setSwitching] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [layers, setLayers] = useState<ChartLayerToggles>({
    ob5m: true,
    obHtf: true,
    fvg: true,
    liquidity: true,
    vwap: true,
  });

  useEffect(() => {
    const onVisibility = () => setIsTabVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  useEffect(() => {
    fetchSessions()
      .then((list) => {
        setSessions(list);
        if (list.length > 0) setSelectedSession(list[0]);
      })
      .catch(() => {});
  }, []);

  const needsScannerStream =
    isTabVisible &&
    (activeTab === "terminal" ||
      activeTab === "funnel" ||
      activeTab === "moneyflow");

  useEffect(() => {
    if (!needsScannerStream) {
      setWsConnected(false);
      return;
    }

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let unmounted = false;
    let retryDelay = 2000;

    const connect = () => {
      ws = new WebSocket(`${WS_BASE}/ws/scanner`);
      ws.onopen = () => {
        retryDelay = 2000;
        setWsConnected(true);
      };
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "leaderboard") {
            setMeta(msg.meta);
            setLeaderboard(msg.data);
          }
        } catch {
          // Ignore malformed frame
        }
      };
      ws.onclose = () => {
        setWsConnected(false);
        if (!unmounted) {
          reconnectTimer = window.setTimeout(connect, retryDelay);
          retryDelay = Math.min(retryDelay * 2, 30000);
        }
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      unmounted = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [needsScannerStream]);

  useEffect(() => {
    if (!isTabVisible || activeTab !== "terminal") return;

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let unmounted = false;
    let retryDelay = 2000;

    const connect = () => {
      const encoded = encodeURIComponent(selectedSymbol);
      ws = new WebSocket(`${WS_BASE}/ws/chart/${encoded}`);
      ws.onopen = () => {
        retryDelay = 2000;
      };
      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "chart_snapshot") {
            setChartSnapshot(msg.data);
          }
        } catch {
          // Ignore malformed frame
        }
      };
      ws.onclose = () => {
        if (!unmounted) {
          reconnectTimer = window.setTimeout(connect, retryDelay);
          retryDelay = Math.min(retryDelay * 2, 30000);
        }
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      unmounted = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [selectedSymbol, activeTab, isTabVisible]);

  const handleSwitchMode = async (mode: FeedMode) => {
    setSwitching(true);
    setErrorMsg(null);
    const result = await switchFeedMode({
      mode,
      session_date: mode === "replay" ? selectedSession || null : null,
      speed: selectedSpeed,
    });
    if (!result.ok) {
      setErrorMsg(result.error ?? "Failed to switch mode");
    }
    setSwitching(false);
  };

  const handleToggleLayer = (key: keyof ChartLayerToggles) => {
    setLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleSelectSymbolAndOpenChart = useCallback((symbol: string) => {
    setSelectedSymbol(symbol);
    setActiveTab("terminal");
  }, []);

  const handleLogSetup = useCallback((draft: JournalDraft) => {
    setJournalDraft(draft);
    setActiveTab("journal");
  }, []);

  const handleDraftConsumed = useCallback(() => {
    setJournalDraft(null);
  }, []);

  return (
    <div className="h-screen w-screen flex flex-col bg-[#090d16] text-slate-200 overflow-hidden">
      <TopBar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        meta={meta}
        telemetry={leaderboard?.telemetry ?? null}
        wsConnected={wsConnected}
        sessions={sessions}
        selectedSession={selectedSession}
        selectedSpeed={selectedSpeed}
        switching={switching}
        errorMsg={errorMsg}
        onSessionChange={setSelectedSession}
        onSpeedChange={setSelectedSpeed}
        onSwitchMode={handleSwitchMode}
      />

      {activeTab === "terminal" ? (
        <main className="flex-1 flex min-h-0 overflow-hidden">
          <ScannerPanel
            leaderboard={leaderboard}
            selectedSymbol={selectedSymbol}
            onSelectSymbol={setSelectedSymbol}
          />
          <QuantChart
            snapshot={chartSnapshot}
            layers={layers}
            onToggleLayer={handleToggleLayer}
          />
          <InspectorPanel
            snapshot={chartSnapshot}
            onLogSetup={handleLogSetup}
          />
        </main>
      ) : activeTab === "funnel" ? (
        <OrderBlockFunnelWorkspace
          onSelectSymbol={handleSelectSymbolAndOpenChart}
        />
      ) : activeTab === "moneyflow" ? (
        <MoneyFlowWorkspace
          onSelectSymbol={handleSelectSymbolAndOpenChart}
        />
      ) : activeTab === "backtest" ? (
        <BacktestLab />
      ) : (
        <JournalWorkspace
          draft={journalDraft}
          onDraftConsumed={handleDraftConsumed}
        />
      )}
    </div>
  );
}