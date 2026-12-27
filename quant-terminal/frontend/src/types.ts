// Tarih / Saat: 2026-12-17 23:12 (+03:00)

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  spread: number;
}

export interface BoxOverlay {
  id: string;
  kind: "plan_risk" | "plan_reward" | "plan_swing" | "kz" | "orb" | "fvg" | "ob" | string;
  time1: number;
  time2: number;
  price1: number;
  price2: number;
  fill: string;
  border: string;
  label: string;
  text_color: string;
  extend_right_bars: number;
}

export interface LineOverlay {
  id: string;
  kind: string;
  time1: number;
  time2: number;
  price: number;
  color: string;
  width: number;
  style: "solid" | "dashed" | "dotted" | string;
  label: string;
  label_side: "right" | "left" | string;
  text_color: string;
  extend_right_bars: number;
}

export interface MarkerOverlay {
  time: number;
  position: "belowBar" | "aboveBar" | string;
  shape: "arrowUp" | "arrowDown" | "circle" | "square" | string;
  color: string;
  text: string;
}

export interface TradePlanSummary {
  uid: string;
  timestamp: number;
  symbol: string;
  tf: string;
  engine: string;
  tier: string;
  direction: number;
  entry: number;
  sl: number;
  be_lock: number | null;
  tp1: number | null;
  tp2: number | null;
  sl_pct: number;
  rr_tp1: number | null;
  rr_tp2: number | null;
  risk_pct: number;
  status: string;
  result_r: number;
  session_tag: string;
  entry_kind: string;
  notes: string;
}

export interface HudRow {
  key: string;
  value: string;
  tone: "bull" | "bear" | "warn" | "info" | "accent" | "muted" | string;
}

export interface QuantMetrics {
  atr14: number;
  vol_ratio: number;
  vol_regime: string;
  ker10: number;
  rvol20: number;
  adr14: number;
  adr_pct: number;
  spread_price: number;
  spread_to_sl_pct: number;
  hold_hours: number;
  stale_3h_warning: boolean;
  active_bias: string;
  session_name: string;
  pdhl_orderflow: string;
}

export interface RiskState {
  balance: number;
  equity: number;
  xau_risk_pct: number;
  nq_risk_pct: number;
  daily_dd_pct: number;
  daily_dd_limit_pct: number;
  total_dd_pct: number;
  max_dd_limit_pct: number;
  concurrent_ny_risk_cap_pct: number;
  concurrent_ny_warning: boolean;
  concurrent_ny_detail: string;
  active_engines: Record<string, string>;
}

export interface SnapshotResponse {
  symbol: string;
  tf: string;
  engine: string;
  mode: string;
  mt5_available: boolean;
  mt5_note: string;
  cursor: number;
  total_bars: number;
  bar_seconds: number;
  last_price: number;
  last_spread: number;
  last_time: number;
  last_time_ny: string;
  candles: Candle[];
  boxes: BoxOverlay[];
  lines: LineOverlay[];
  markers: MarkerOverlay[];
  trade_plans: TradePlanSummary[];
  active_plan: TradePlanSummary | null;
  hud_title: string;
  hud_header_right: string;
  hud_rows: HudRow[];
  quant: QuantMetrics;
  risk_state: RiskState;
  // V2 fields
  ctrader_available: boolean;
  ctrader_note: string;
  m1_cache_available: boolean;
  cursor_ts: number;
  replay_min_ts: number;
  replay_max_ts: number;
  is_partial_bar: boolean;
  last_time_tr: string;
}

export interface JournalEntry {
  id?: number;
  uid: string;
  timestamp: number;
  time_iso: string;
  symbol: string;
  tf: string;
  engine: string;
  tier: string;
  direction: string;
  entry: number;
  sl: number;
  be_lock: number | null;
  tp1: number | null;
  tp2: number | null;
  sl_pct: number;
  vol_ratio: number;
  adr_pct: number;
  status: string;
  result_r: number;
  notes: string;
}

export interface PaperOrder {
  id: number;
  account_name: string;
  symbol: string;
  tf: string;
  tier: string;
  direction: number;
  order_type: "market" | "limit" | string;
  status: "PENDING" | "OPEN" | "CLOSED" | "CANCELLED" | string;
  lots: number;
  remaining_lots: number;
  risk_pct: number;
  req_entry: number;
  fill_price: number | null;
  sl: number;
  init_sl: number;
  tp1: number | null;
  tp2: number | null;
  be_done: boolean;
  locked_15r: boolean;
  half_closed: boolean;
  cost_profile: string;
  commission_usd: number;
  realized_pnl_usd: number;
  realized_r: number;
  floating_pnl_usd: number;
  floating_r: number;
  created_ts: number;
  created_iso: string;
  filled_ts: number | null;
  closed_ts: number | null;
  close_reason: string;
  signal_uid: string;
  notes: string;
}

export interface PaperAccountState {
  account: string;
  initial_balance: number;
  balance: number;
  equity: number;
  floating_pnl_usd: number;
  floating_r: number;
  daily_pnl_usd: number;
  daily_dd_pct: number;
  total_dd_pct: number;
  cost_profile: string;
  auto_manage: boolean;
  open_orders: PaperOrder[];
  pending_orders: PaperOrder[];
  closed_orders: PaperOrder[];
}

export interface HealthResponse {
  status: string;
  ctrader_available: boolean;
  ctrader_note: string;
  mt5_available: boolean;
  mt5_note: string;
  m1_cache: Record<string, { exists: boolean; count: number; min_ts: number; max_ts: number; min_iso: string; max_iso: string }>;
  telegram_configured: boolean;
}

export interface LayerVisibility {
  tradePlan: boolean;
  fvgOb: boolean;
  killzones: boolean;
  levels: boolean;
  paper: boolean;
}

export type Timeframe = "M3" | "M5" | "M15" | "M30" | "H1" | "H4";
export type LayoutMode = "split" | "xau" | "nq";
export type DataMode = "ctrader" | "mt5" | "replay";
export type ReplayStepMode = "active_tf" | "1m";
