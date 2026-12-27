// Tarih / Saat: 2026-12-17 23:12 (+03:00)

import type {
  HealthResponse,
  JournalEntry,
  PaperAccountState,
  RiskState,
  SnapshotResponse,
} from "./types";

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch("/api/health");
  if (!res.ok) throw new Error(`Health HTTP ${res.status}`);
  return res.json();
}

export async function syncM1Cache(source = "auto", days = 30): Promise<{
  ok?: boolean;
  source?: string;
  error?: string;
  symbols?: Record<string, { synced: boolean; bars: number; reason?: string }>;
}> {
  const qs = new URLSearchParams({ source, days: String(days) });
  const res = await fetch(`/api/cache/sync?${qs.toString()}`, { method: "POST" });
  if (!res.ok) throw new Error(`Cache Sync HTTP ${res.status}`);
  return res.json();
}

export async function fetchSnapshot(params: {
  symbol: string;
  tf: string;
  mode: string;
  cursor?: number | null;
  cursor_ts?: number | null;
  bars?: number;
}): Promise<SnapshotResponse> {
  const qs = new URLSearchParams({
    symbol: params.symbol,
    tf: params.tf,
    mode: params.mode,
    bars: String(params.bars ?? 600),
  });
  if (params.cursor != null) {
    qs.set("cursor", String(params.cursor));
  }
  if (params.cursor_ts != null) {
    qs.set("cursor_ts", String(params.cursor_ts));
  }
  const res = await fetch(`/api/snapshot?${qs.toString()}`);
  if (!res.ok) {
    let msg = `Snapshot HTTP ${res.status}`;
    try {
      const js = await res.json();
      if (js?.detail) msg = js.detail;
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function fetchRiskState(): Promise<RiskState> {
  const res = await fetch("/api/risk");
  if (!res.ok) throw new Error(`Risk HTTP ${res.status}`);
  return res.json();
}

export async function updateRiskConfig(payload: {
  balance?: number;
  xau_risk_pct?: number;
  nq_risk_pct?: number;
  daily_dd_limit_pct?: number;
  max_dd_limit_pct?: number;
  concurrent_ny_risk_cap_pct?: number;
}): Promise<RiskState> {
  const res = await fetch("/api/risk-config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Risk Config HTTP ${res.status}`);
  return res.json();
}

export async function fetchJournal(symbol?: string, limit = 150): Promise<JournalEntry[]> {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (symbol) qs.set("symbol", symbol);
  const res = await fetch(`/api/journal?${qs.toString()}`);
  if (!res.ok) throw new Error(`Journal HTTP ${res.status}`);
  return res.json();
}

export async function fetchPaperState(account: "live" | "replay"): Promise<PaperAccountState> {
  const res = await fetch(`/api/paper/state?account=${account}`);
  if (!res.ok) throw new Error(`Paper State HTTP ${res.status}`);
  return res.json();
}

export async function placePaperOrder(payload: {
  account: "live" | "replay";
  symbol: string;
  tf: string;
  tier: string;
  direction: number;
  order_type: "market" | "limit";
  risk_pct: number;
  entry?: number | null;
  sl: number;
  tp1?: number | null;
  tp2?: number | null;
  cost_profile?: string;
  signal_uid?: string;
  notes?: string;
  current_ts?: number | null;
}): Promise<{ state: PaperAccountState }> {
  const res = await fetch("/api/paper/order", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let msg = `Paper Order HTTP ${res.status}`;
    try {
      const js = await res.json();
      if (js?.detail) msg = js.detail;
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function managePaperOrder(
  orderId: number,
  action: "move_be" | "lock_15r" | "close_half" | "close_all" | "cancel",
  current_price?: number | null,
  current_ts?: number | null
): Promise<{ state: PaperAccountState }> {
  const res = await fetch(`/api/paper/manage/${orderId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, current_price, current_ts }),
  });
  if (!res.ok) {
    let msg = `Paper Manage HTTP ${res.status}`;
    try {
      const js = await res.json();
      if (js?.detail) msg = js.detail;
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function resetPaperAccount(
  account: "live" | "replay",
  balance = 10000
): Promise<PaperAccountState> {
  const res = await fetch("/api/paper/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ account, balance }),
  });
  if (!res.ok) throw new Error(`Paper Reset HTTP ${res.status}`);
  return res.json();
}

export async function updatePaperSettings(params: {
  account: "live" | "replay";
  cost_profile?: string;
  auto_manage?: boolean;
}): Promise<PaperAccountState> {
  const qs = new URLSearchParams({ account: params.account });
  if (params.cost_profile) qs.set("cost_profile", params.cost_profile);
  if (params.auto_manage !== undefined) qs.set("auto_manage", String(params.auto_manage));
  const res = await fetch(`/api/paper/settings?${qs.toString()}`, { method: "POST" });
  if (!res.ok) throw new Error(`Paper Settings HTTP ${res.status}`);
  return res.json();
}

export function createStreamWebSocket(
  onSnapshot: (snap: SnapshotResponse) => void,
  onStatus?: (connected: boolean) => void
): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${proto}//${window.location.host}/ws/stream`;
  const ws = new WebSocket(wsUrl);
  ws.onopen = () => onStatus?.(true);
  ws.onclose = () => onStatus?.(false);
  ws.onerror = () => onStatus?.(false);
  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === "snapshot" && msg.payload) {
        onSnapshot(msg.payload as SnapshotResponse);
      }
    } catch {
      // ignore malformed frame
    }
  };
  return ws;
}
