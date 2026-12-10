export type FeedMode = "replay" | "live";

export interface EngineTelemetry {
  ticks: number;
  p50_us: number;
  p95_us: number;
  p99_us: number;
  ticks_per_sec: number;
}

export interface StreamMeta {
  mode: FeedMode;
  status: string;
  session_date: string | null;
  replay_speed: number;
  symbol_count: number;
  scanner_clients: number;
  server_ts: number;
  last_error: string | null;
}

export interface MarketXRayRow {
  symbol: string;
  ltp: number;
  change_pct: number;
  regime: "BULLISH" | "BEARISH" | "CHOPPY";
  score: number;
  signed_score: number;
  vwap: number;
  vwap_dist_atr: number;
  chop: number;
  adx: number;
  atr: number;
  rvol: number;
  oi: number;
  oi_signal: string;
  structure_bias: string;
  active_ob_count: number;
  mtf_confluence: boolean;
  latest_sweep: string | null;
  updated_ts: number;
}

export interface LeaderboardData {
  bullish: MarketXRayRow[];
  bearish: MarketXRayRow[];
  choppy: MarketXRayRow[];
  telemetry: EngineTelemetry;
}

export interface CandleBar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface OrderBlock {
  id: string;
  symbol: string;
  timeframe: string;
  direction: "BULLISH" | "BEARISH";
  status: "FRESH" | "TESTED" | "BREAKER" | "MITIGATED";
  zone_low: number;
  zone_high: number;
  origin_ts: number;
  bos_ts: number;
  has_fvg: boolean;
  impulse_rvol: number;
  touch_count: number;
  confluence_parents: string[];
}

export interface FairValueGap {
  direction: "BULLISH" | "BEARISH";
  low: number;
  high: number;
  timestamp: number;
  mitigated: boolean;
}

export interface LiquidityPool {
  kind: string;
  side: "BUY_SIDE" | "SELL_SIDE";
  price: number;
  timestamp: number;
}

export interface LiquiditySweep {
  pool_kind: string;
  direction: "BULLISH_TRAP" | "BEARISH_TRAP";
  level_price: number;
  wick_extreme: number;
  close_price: number;
  timestamp: number;
  rvol: number;
}

export interface ChartSnapshot {
  symbol: string;
  xray: MarketXRayRow | null;
  candles: CandleBar[];
  order_blocks_5m: OrderBlock[];
  order_blocks_htf: OrderBlock[];
  fvgs_5m: FairValueGap[];
  liquidity_pools: LiquidityPool[];
  liquidity_sweeps: LiquiditySweep[];
}

export interface ChartLayerToggles {
  ob5m: boolean;
  obHtf: boolean;
  fvg: boolean;
  liquidity: boolean;
  vwap: boolean;
}