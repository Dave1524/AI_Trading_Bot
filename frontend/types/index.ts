// ═══════════════════════════════════════════════════════════════
// TypeScript Types for PolyScalper Dashboard API
// ═══════════════════════════════════════════════════════════════

// ── Existing API Types ──────────────────────────────────────────

export type HealthData = {
  redis: string
  timestamp: number
  agents: Record<string, { connected: boolean; last_seen: string | null }>
}

export type MetricsData = {
  timestamp: number
  metrics: {
    win_rate?: { win_rate_pct?: number }
    profitability?: { net_pnl_usd?: number }
    cost_per_trade?: { rolling_7d_avg_usd?: number }
  }
}

export type Trade = {
  trade_id?: string
  market_id?: string
  market_slug?: string | null
  direction?: string
  outcome?: string
  pnl_pct?: number
  timestamp_placed?: number
  timestamp_fill?: number | null
  size?: number
  expected_cost_bps?: number
  realized_cost_bps?: number
  setup_id?: string
  exit_reason_code?: string
  gas_usd?: number
  llm_usd?: number
  order_intent?: string
  filled?: boolean
}

export type TradeLogData = {
  trades: Trade[]
  count: number
  /** Set by API when monitoring is enabled; shows where data came from */
  _meta?: { source: 'sqlite' | 'redis'; count: number }
}

export type TradeLogDiagnostics = {
  redis_key_count: number | null
  sqlite_total: number | null
  last_response: { source: string | null; count: number; ts: number }
  redis_error?: string
  sqlite_error?: string
}

// ── New API Types (Phase 2) ─────────────────────────────────────

export type BotState = 'stopped' | 'starting' | 'running' | 'stopping'

export type BotStatusResponse = {
  state: BotState
  docker_status: string
  paper_mode: boolean
  timestamp: number
}

export type SystemLog = {
  time: string
  level: 'info' | 'warn' | 'error' | 'debug'
  msg: string
}

export type SystemLogsResponse = {
  logs: SystemLog[]
  count: number
}

export type Candle = {
  time: number
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export type MarketDataResponse = {
  asset: string
  timeframe: string
  candles: Candle[]
  last_updated: number
}

export type PolymarketMarket = {
  id: string
  market: string
  yes: number
  no: number
  volume: string
  expiry: string
  trend: 'up' | 'down' | 'flat'
  change: number
  asset?: string
  slug?: string
}

export type PolymarketMarketsResponse = {
  markets: PolymarketMarket[]
  count: number
  timestamp: number
}

export type DockerContainer = {
  name: string
  status: string
  health?: string
}

export type DockerStatusResponse = {
  containers: DockerContainer[]
  timestamp: number
}

// ── UI Component Types ──────────────────────────────────────────

export type AgentStatus = {
  name: string
  status: 'active' | 'idle' | 'error'
  latency: string
  icon: string
}

export type RiskLimit = {
  label: string
  current: number
  limit: number
  unit: string
}

export type ViewType = 'command' | 'polymarket' | 'charts' | 'latency' | 'agents'

// ── Latency Observability Types ─────────────────────────────────

export type LatencyEvent = {
  cycle_id: string
  agent_name: string
  stage_name: string
  start_ms: number
  end_ms: number
  duration_ms: number
  status: 'success' | 'failure' | 'timeout'
  error_msg: string | null
  metadata: Record<string, unknown>
}

export type LatencyStageStats = {
  agent_name: string
  stage_name: string
  p50: number
  p95: number
  p99: number
  min: number
  max: number
  count: number
  sla_breach_pct: number
}

export type CriticalPathStats = {
  p50: number
  p95: number
  p99: number
  min: number
  max: number
  count: number
  sla_ms: number
}

export type LatencySummaryResponse = {
  stages: LatencyStageStats[]
  critical_path: CriticalPathStats
  total_events: number
}

export type LatencyEventsResponse = {
  events: LatencyEvent[]
  count: number
}

// ── Trade Context & Aggregation Types (PR J) ────────────────────

export type TradeContext = {
  trade_id: string
  hypothesis_ids: string[]
  narrative_bias: number | null
  learner_weights: Record<string, number> | null
  ts_open: number
  market_slug: string
}

export type MarketSummary = {
  market_slug: string
  trade_count: number
  win_rate: number
  total_pnl_usdc: number
  avg_pnl_usdc: number
}

export type SetupSummary = {
  setup_id: string
  trade_count: number
  win_rate: number
  total_pnl_usdc: number
  avg_pnl_usdc: number
}

// ── Signal & Trade Event Types ──────────────────────────────────

export type TASignal = {
  direction: string | null
  confidence: number | null
  probability: number | null
  ev_after_costs_bps: number | null
  setup_id: string | null
  expected_edge_bps: number | null
  expected_cost_bps: number | null
}

export type NarrativeSignalData = {
  bias: string | null
  confidence: number | null
  summary: string
  source: string | null
}

export type RiskState = {
  status: 'approved' | 'veto' | null
  max_size_pct: number | null
  reason: string | null
}

export type LifecycleState = {
  state: string
  market_id?: string
  next_market_id?: string
  resolution_time?: number
}

export type RegimeState = {
  regime: string
  volatility_bucket: string
  confidence?: number
  atr_pct?: number
  timestamp?: number
}

export type CurrentSignalResponse = {
  market_id: string | null
  market_ids: string[]
  ta_signal: TASignal | null
  narrative_signal: NarrativeSignalData | null
  risk_state: RiskState | null
  lifecycle: LifecycleState | null
  regime: RegimeState | null
  timestamp: number
}

export type TradeEvent = {
  trade_id: string
  type: 'trade'
  time: string
  outcome: string
  direction: string
  pnl_pct: number
  setup_id: string
  size: number
  msg: string
  market_id: string
  exit_reason_code: string
  timestamp_placed: number
  timestamp_fill: number | null
  expected_cost_bps: number
  realized_cost_bps: number
  gas_usd: number
  llm_usd: number
}

export type TradeEventsResponse = {
  events: TradeEvent[]
  count: number
}

// ── Agent Observability Types (PR K) ────────────────────────────────────────

export type RiskEvent = {
  ts: number
  market_id: string
  reason: string
  portfolio_exposure_pct: number
}

export type RiskEventsResponse = { events: RiskEvent[]; count: number }

export type WeightSnapshot = {
  ts: number
  weights: Record<string, number>
  trigger: string
}

export type WeightHistoryResponse = { history: WeightSnapshot[]; count: number }

export type ExecutorMetrics = {
  fill_count: number
  reject_count: number
  fill_rate: number
  slippage_avg_bps: number
  retry_count: number
  last_updated_ts: number | null
}

export type ExitReasonRow = {
  exit_reason_code: string
  count: number
  win_rate: number
  avg_pnl_pct: number
}

export type ExitReasonsResponse = { exit_reasons: ExitReasonRow[] }

// ── HL Latency Types (HL-PR-14) ──────────────────────────────────────────────

export type HLLatencyStage = {
  stage_name: string; p50_ms: number; p95_ms: number; p99_ms: number
  max_ms: number; count: number; budget_ms: number; breached: boolean
}

export type HLLatencySummaryResponse = {
  stages: HLLatencyStage[]; breached_stages: string[]
}
