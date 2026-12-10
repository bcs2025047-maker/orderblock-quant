import type { FeedMode } from "../types/market";

export const API_BASE =
  import.meta.env.VITE_API_BASE || "http://localhost:8000";

export const WS_BASE =
  import.meta.env.VITE_WS_BASE ||
  API_BASE.replace(/^http/, "ws");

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