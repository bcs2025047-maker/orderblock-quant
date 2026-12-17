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

export type WorkspaceTab = "terminal" | "moneyflow" | "backtest" | "funnel" | "journal";

export interface BacktestConfig {
  equities_only: boolean;
  train_ratio: number;
  risk_reward: number;
  sl_atr_buffer: number;
  require_mtf: boolean;
  require_fvg: boolean;
  require_vwap: boolean;
  require_sweep: boolean;
  breakeven_at_1r: boolean;
  allow_overnight: boolean;
  min_impulse_rvol: number;
  use_chop_filter: boolean;
  chop_max: number;
  adx_min: number;
  slippage_bps: number;
  risk_per_trade_pct: number;
  initial_capital: number;
  monte_carlo_runs: number;
}

export interface EquityPoint {
  trade_idx: number;
  ts: number;
  equity: number;
  drawdown_pct: number;
}

export interface BacktestMetrics {
  trades: number;
  win_rate_pct: number;
  profit_factor: number;
  expectancy_r: number;
  avg_win_r: number;
  avg_loss_r: number;
  total_return_pct: number;
  final_capital: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  equity_curve: EquityPoint[];
}

export interface MonteCarloPoint {
  step: number;
  p05: number;
  p25: number;
  p50: number;
  p75: number;
  p95: number;
}

export interface MonteCarloResult {
  scope: string;
  runs: number;
  sample_trades: number;
  p05_return_pct: number;
  p50_return_pct: number;
  p95_return_pct: number;
  p50_max_dd_pct: number;
  p95_max_dd_pct: number;
  prob_profitable_pct: number;
  risk_of_ruin_25pct: number;
  fan_chart: MonteCarloPoint[];
}

export interface BacktestTrade {
  symbol: string;
  entry_ts: number;
  exit_ts: number;
  direction: "LONG" | "SHORT";
  entry_price: number;
  exit_price: number;
  stop_price: number;
  target_price: number;
  net_r: number;
  exit_reason: "TARGET" | "STOP" | "EOD" | "BREAKEVEN";
  mtf_confluence: boolean;
  has_fvg: boolean;
  has_sweep: boolean;
}

export interface BacktestResult {
  config: BacktestConfig;
  meta: {
    symbols_tested: number;
    bars_scanned: number;
    split_ts: number;
    runtime_ms: number;
  };
  in_sample: BacktestMetrics;
  out_of_sample: BacktestMetrics;
  combined: BacktestMetrics;
  attribution: {
    mtf_only: { trades: number; win_rate_pct: number; expectancy_r: number };
    non_mtf: { trades: number; win_rate_pct: number; expectancy_r: number };
  };
  monte_carlo: MonteCarloResult;
  recent_trades: BacktestTrade[];
}
export interface PositionSizeResult {
  quantity: number;
  lots: number;
  risk_per_unit: number;
  max_risk_inr: number;
  actual_risk_inr: number;
  planned_rr: number;
  position_value_inr: number;
  leverage_used: number;
}

export interface JournalTrade {
  id: number;
  symbol: string;
  direction: "LONG" | "SHORT";
  status: "OPEN" | "CLOSED";
  entry_price: number;
  stop_price: number;
  target_price: number;
  exit_price: number | null;
  quantity: number;
  risk_amount: number;
  planned_rr: number;
  realized_pnl: number | null;
  realized_r: number | null;
  fees_inr: number;
  regime: string;
  setup_tags: string[];
  notes: string;
  opened_at: string | null;
  closed_at: string | null;
}

export interface CreateTradePayload {
  symbol: string;
  direction: "LONG" | "SHORT";
  entry_price: number;
  stop_price: number;
  target_price: number;
  quantity: number;
  fees_inr: number;
  regime: string;
  setup_tags: string[];
  notes: string;
}

export interface JournalEquityPoint {
  trade_idx: number;
  symbol: string;
  cum_r: number;
  cum_pnl_inr: number;
}

export interface JournalTagStat {
  tag: string;
  trades: number;
  win_rate_pct: number;
  expectancy_r: number;
  total_r: number;
}

export interface JournalAnalytics {
  total_trades: number;
  open_trades: number;
  closed_trades: number;
  open_risk_inr: number;
  total_pnl_inr: number;
  total_r: number;
  win_rate_pct: number;
  profit_factor: number;
  expectancy_r: number;
  avg_win_r: number;
  avg_loss_r: number;
  max_drawdown_r: number;
  equity_curve: JournalEquityPoint[];
  tag_attribution: JournalTagStat[];
}

export interface JournalDraft {
  symbol: string;
  direction: "LONG" | "SHORT";
  entry_price: number;
  stop_price: number;
  target_price: number;
  regime: string;
  setup_tags: string[];
  notes: string;
}

export interface MoneyFlowBreadth {
  total: number;
  advances: number;
  declines: number;
  flat: number;
  bullish_regime: number;
  bearish_regime: number;
  choppy_regime: number;
  net_flow_cr: number;
  total_turnover_cr: number;
  avg_rvol: number;
  sentiment_score: number;
  sentiment_label: string;
}

export interface MoneyFlowSector {
  sector: string;
  net_flow_cr: number;
  flow_delta_cr: number;
  turnover_cr: number;
  avg_strength: number;
  avg_change_pct: number;
  avg_rvol: number;
  advances: number;
  declines: number;
  total: number;
  bull_pct: number;
  top_gainer: string;
  top_loser: string;
  rank: number;
  rank_delta: number;
}

export interface MoneyFlowStock {
  symbol: string;
  short: string;
  sector: string;
  ltp: number;
  change_pct: number;
  net_flow_cr: number;
  turnover_cr: number;
  strength: number;
  score: number;
  signed_score: number;
  rvol: number;
  vwap_dist_atr: number;
  regime: "BULLISH" | "BEARISH" | "CHOPPY";
  oi_signal: string;
  mtf_confluence: boolean;
  latest_sweep: string | null;
  active_ob_count: number;
  rank: number;
  rank_delta: number;
}

export interface MoneyFlowSnapshot {
  breadth: MoneyFlowBreadth;
  sectors: MoneyFlowSector[];
  inflows: MoneyFlowStock[];
  outflows: MoneyFlowStock[];
  all_stocks: MoneyFlowStock[];
  updated_ts: number;
}
export interface FunnelStock {
  symbol: string;
  short: string;
  sector: string;
  direction: "BULLISH" | "BEARISH";
  ltp: number;
  change_pct: number;
  change_abs: number;
  conv: number;
  rvol: number;
  adx: number;
  chop: number;
  vwap: number;
  above_vwap: boolean;
  last_vol: number;
  buildup: string;
  curve: number[];
  closes: number[];
  ob_low: number;
  ob_high: number;
  ob_status: string;
  has_mtf: boolean;
  sl: number;
  t1: number;
  t2: number;
  support_1?: number;
  support_2?: number;
  resistance_1?: number;
  resistance_2?: number;
  rr: number;
  rank: number;
  side_total: number;
  percentile: number;
  rule: string;
}

export interface FunnelSparkline {
  symbol: string;
  short: string;
  direction: "BULLISH" | "BEARISH";
  conv: number;
  change_pct: number;
  curve: number[];
}

export interface FunnelBreadth {
  total: number;
  bullish: number;
  bearish: number;
  filtered: number;
}

export interface FunnelData {
  breadth: FunnelBreadth;
  sparklines: FunnelSparkline[];
  bullish_pyramid: FunnelStock[][];
  bearish_pyramid: FunnelStock[][];
  top_bullish: FunnelStock[];
  top_bearish: FunnelStock[];
}