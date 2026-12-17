import type {
  BacktestConfig,
  BacktestResult,
  CreateTradePayload,
  FeedMode,
  JournalAnalytics,
  JournalTrade,
  PositionSizeResult,
  MoneyFlowSnapshot
} from "../types/market";
import type { FunnelData } from "../types/market";

export async function fetchFunnel(): Promise<FunnelData> {
  const res = await fetch(`${API_BASE}/api/funnel`);
  if (!res.ok) {
    throw new Error(`Funnel HTTP ${res.status}`);
  }
  const json = await res.json();
  return json.data as FunnelData;
}

export function getFunnelWsUrl(): string {
  return `${WS_BASE}/ws/funnel`;
}

export const API_BASE =
  import.meta.env.VITE_API_BASE || "http://localhost:8000";

export const WS_BASE =
  import.meta.env.VITE_WS_BASE || API_BASE.replace(/^http/, "ws");

export const IST_OFFSET_SEC = 19800; // UTC+5:30 for IST x-axis display

export function shortSymbol(symbol: string): string {
  return symbol
    .replace(/^NSE:/, "")
    .replace(/-EQ$/, "")
    .replace(/-INDEX$/, "");
}

export async function fetchSessions(): Promise<string[]> {
  const res = await fetch(`${API_BASE}/api/sessions`);
  if (!res.ok) return [];
  const json = await res.json();
  return json.sessions ?? [];
}

export async function switchFeedMode(payload: {
  mode: FeedMode;
  session_date?: string | null;
  speed?: number;
}): Promise<{ ok: boolean; error?: string }> {
  const res = await fetch(`${API_BASE}/api/mode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Mode switch failed" }));
    return { ok: false, error: err.detail || "Mode switch failed" };
  }
  return { ok: true };
}

export async function runWalkForwardBacktest(
  config: BacktestConfig
): Promise<BacktestResult> {
  const res = await fetch(`${API_BASE}/api/backtest/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(config),
  });
  if (!res.ok) {
    const err = await res
      .json()
      .catch(() => ({ detail: "Backtest execution failed" }));
    throw new Error(err.detail || "Backtest execution failed");
  }
  const json = await res.json();
  return json.data as BacktestResult;
}

export async function calculatePositionSizeApi(payload: {
  capital: number;
  risk_pct: number;
  entry_price: number;
  stop_price: number;
  target_price: number;
  direction: "LONG" | "SHORT";
  lot_size: number;
}): Promise<PositionSizeResult> {
  const res = await fetch(`${API_BASE}/api/journal/position-size`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res
      .json()
      .catch(() => ({ detail: "Position sizing failed" }));
    throw new Error(err.detail || "Position sizing failed");
  }
  const json = await res.json();
  return json.data as PositionSizeResult;
}

export async function fetchJournalTrades(
  status?: "OPEN" | "CLOSED"
): Promise<JournalTrade[]> {
  const qs = status ? `?status=${status}` : "";
  const res = await fetch(`${API_BASE}/api/journal/trades${qs}`);
  if (!res.ok) throw new Error("Failed to load trades");
  const json = await res.json();
  return (json.data ?? []) as JournalTrade[];
}

export async function createJournalTradeApi(
  payload: CreateTradePayload
): Promise<JournalTrade> {
  const res = await fetch(`${API_BASE}/api/journal/trades`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res
      .json()
      .catch(() => ({ detail: "Failed to create trade" }));
    throw new Error(err.detail || "Failed to create trade");
  }
  const json = await res.json();
  return json.data as JournalTrade;
}

export async function closeJournalTradeApi(
  tradeId: number,
  payload: { exit_price: number; fees_inr?: number; notes?: string }
): Promise<JournalTrade> {
  const res = await fetch(`${API_BASE}/api/journal/trades/${tradeId}/close`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res
      .json()
      .catch(() => ({ detail: "Failed to close trade" }));
    throw new Error(err.detail || "Failed to close trade");
  }
  const json = await res.json();
  return json.data as JournalTrade;
}

export async function deleteJournalTradeApi(tradeId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/journal/trades/${tradeId}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res
      .json()
      .catch(() => ({ detail: "Failed to delete trade" }));
    throw new Error(err.detail || "Failed to delete trade");
  }
}

export async function fetchJournalAnalytics(): Promise<JournalAnalytics> {
  const res = await fetch(`${API_BASE}/api/journal/analytics`);
  if (!res.ok) throw new Error("Failed to load journal analytics");
  const json = await res.json();
  return json.data as JournalAnalytics;
}
export interface AuthStatus {
  valid_today: boolean;
  login_url: string | null;
  market_open: boolean;
  sync: {
    running: boolean;
    completed: number;
    total: number;
    last_synced_at: string | null;
    last_error: string | null;
  };
}

export async function fetchAuthStatus(): Promise<AuthStatus | null> {
  try {
    const res = await fetch(`${API_BASE}/api/auth/status`);
    if (!res.ok) return null;
    return (await res.json()) as AuthStatus;
  } catch {
    return null;
  }
}

export async function triggerIncrementalSync(
  days = 3
): Promise<{ ok: boolean; error?: string }> {
  const res = await fetch(`${API_BASE}/api/data/sync?days=${days}`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Sync failed" }));
    return { ok: false, error: err.detail || "Sync failed" };
  }
  return { ok: true };
}

export async function fetchMoneyFlow(): Promise<MoneyFlowSnapshot | null> {
  try {
    const res = await fetch(`${API_BASE}/api/moneyflow`);
    if (!res.ok) return null;
    const json = await res.json();
    return (json.data ?? null) as MoneyFlowSnapshot | null;
  } catch {
    return null;
  }
}