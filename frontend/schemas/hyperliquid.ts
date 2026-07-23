import { z } from 'zod'

import { hlTerminalHintSchema } from './hyperliquid-hints'

export {
  hlTerminalHintFillsSchema,
  hlTerminalHintStaleSignalSchema,
  hlTerminalHintStaleFeaturesSchema,
  hlTerminalHintSchema,
} from './hyperliquid-hints'
export type {
  HLTerminalHintFills,
  HLTerminalHintStaleSignal,
  HLTerminalHintStaleFeatures,
  HLTerminalHint,
} from './hyperliquid-hints'

export const hlTimeframeSchema = z.union([
  z.literal('1m'),
  z.literal('5m'),
  z.literal('15m'),
  z.literal('1h'),
])

export const hlCandleSchema = z.object({
  time: z.number(),
  open: z.number(),
  high: z.number(),
  low: z.number(),
  close: z.number(),
  volume: z.number(),
})

export const hlTopBarStateSchema = z.object({
  symbol: z.string(),
  price: z.number().nullable(),
  oraclePrice: z.number().nullable(),
  change24hPct: z.number().nullable(),
  change24hUsd: z.number().nullable(),
  high24h: z.number().nullable(),
  low24h: z.number().nullable(),
  volume24h: z.number().nullable(),
  openInterest: z.number().nullable(),
  fundingRate: z.number().nullable(),
  mode: z.union([z.literal('paper'), z.literal('live')]),
  automationStatus: z.union([z.literal('active'), z.literal('halted')]),
})

export const hlMarketSnapshotSchema = z.object({
  symbol: z.string(),
  lastPrice: z.number().nullable(),
  spreadBps: z.number().nullable(),
  l2Imbalance: z.number().nullable(),
  vwap1m: z.number().nullable(),
  ema20: z.number().nullable(),
  ema50: z.number().nullable(),
  updatedTs: z.number().nullable(),
})

export const hlOrderBookLevelSchema = z.object({
  price: z.number(),
  size: z.number(),
  total: z.number(),
})

export const hlOrderBookSchema = z.object({
  bids: z.array(hlOrderBookLevelSchema),
  asks: z.array(hlOrderBookLevelSchema),
  spread: z.number().nullable(),
  spreadBps: z.number().nullable(),
  lastUpdated: z.number().nullable(),
})

export const hlRecentTradeSchema = z.object({
  id: z.string(),
  price: z.number(),
  size: z.number(),
  side: z.string(),
  timestamp: z.number(),
})

export const hlSignalMetricsSchema = z.object({
  spreadBps: z.number().nullable(),
  l2Imbalance: z.number().nullable(),
  riskUtilizationPct: z.number().nullable(),
  executionQueue: z.number(),
})

// M2.3-UI: per-condition leaf published on hl:signals when a signal fires.
// Mirrors HLConditionCheck (hl_terminal_models.py) 1:1.
// name/computed/target/met — the operator sees thresholds + computed values at
// entry; on a fired signal every met is true. Optional float fields use nullish
// so a missing value (e.g. boolean gates with no numeric threshold) still parses.
export const hlConditionCheckSchema = z.object({
  name: z.string(),
  computed: z.number().nullish(),
  target: z.number().nullish(),
  met: z.boolean(),
})

// hl-readiness-state-machine: the one honest posture enum. Closed value set is
// enforced here on the wire (the backend model types it as a plain str). The
// precedence that produces it lives in services/hl/readiness.py.
export const hlReadinessStateSchema = z.union([
  z.literal('feed_stale'),
  z.literal('halted'),
  z.literal('paused'),
  z.literal('in_position'),
  z.literal('warming_up'),
  z.literal('armed'),
  z.literal('blocked'),
  z.literal('suppressed'),
  z.literal('watching'),
])

export const hlSignalSummarySchema = z.object({
  setupId: z.string().nullable(),
  side: z.string().nullable(),
  confidence: z.number().nullable(),
  signalAgeSec: z.number().nullable(),
  feedLatencyMs: z.number().nullable(),
  riskState: z.string(),
  executionStatus: z.string(),
  regime: z.string(),
  metrics: hlSignalMetricsSchema,
  lastRejectReason: z.string().nullish(),
  lastRejectConfidence: z.number().nullish(),
  lastRejectTsMs: z.number().nullish(),
  // M2.3-UI: entry condition diagnostics from the latest fired signal.
  // Absent when the stream entry carries no entry_conditions field (back-compat).
  // [] when the backend produced an empty list; populated list when conditions present.
  entryConditions: z.array(hlConditionCheckSchema).nullish(),
  // hl-readiness-state-machine — all optional (.nullish/.optional) so a cached or
  // pre-deploy payload still validates; the card defaults a missing state to
  // 'watching'. The backend always populates these.
  readinessState: hlReadinessStateSchema.optional(),
  activeSetups: z.array(z.string()).optional(),
  regimeConfidence: z.number().nullish(),
  confidenceIsStub: z.boolean().optional(),
})

export const hlPositionStateSchema = z.object({
  symbol: z.string(),
  side: z.union([z.literal('long'), z.literal('short')]),
  size: z.number(),
  entryPrice: z.number(),
  markPrice: z.number(),
  unrealizedPnlUsd: z.number(),
  unrealizedPnlPct: z.number(),
  marginUsedUsd: z.number(),
  leverage: z.number(),
  lastUpdated: z.number(),
  source: z.string(),
  // Slice A managed read path — all nullish so a flat/legacy snapshot still validates.
  stopPx: z.number().nullish(),
  targetPx: z.number().nullish(),
  rDistance: z.number().nullish(),
  lifecycle: z.string().nullish(),
  openedAtMs: z.number().nullish(),
  peakMarkPx: z.number().nullish(),
  tradeId: z.string().nullish(),
  atrAtEntry: z.number().nullish(),
  maeR: z.number().nullish(),
  mfeR: z.number().nullish(),
  regimeAtEntry: z.string().nullish(),
  timeStopSec: z.number().nullish(),
  setupId: z.string().nullish(),
  confidence: z.number().nullish(),
  // Derived display (distances only — never the engine's decisions).
  initialRiskUsd: z.number().nullish(),
  rMultiple: z.number().nullish(),
  stopDistancePct: z.number().nullish(),
  stopDistanceR: z.number().nullish(),
  targetDistancePct: z.number().nullish(),
  targetDistanceR: z.number().nullish(),
  trailActive: z.boolean().nullish(),
  liqPx: z.number().nullish(),
  // TP ladder — all nullish so a flat/legacy snapshot still validates.
  tpTargetsPx: z.array(z.number()).nullish(),
  tpFractions: z.array(z.number()).nullish(),
  tranchesFilled: z.number().nullish(),
  runnerFraction: z.number().nullish(),
})

export const hlOpenOrderSchema = z.object({
  orderId: z.string(),
  symbol: z.string(),
  side: z.union([z.literal('buy'), z.literal('sell')]),
  orderType: z.union([z.literal('market'), z.literal('limit')]),
  size: z.number(),
  leverage: z.number(),
  mode: z.union([z.literal('paper'), z.literal('live')]),
  limitPrice: z.number().nullable(),
  status: z.union([
    z.literal('open'),
    z.literal('pending'),
    z.literal('filled'),
    z.literal('cancelled'),
    z.literal('rejected'),
  ]),
  createdAt: z.number(),
  updatedAt: z.number(),
  executedPrice: z.number().nullable(),
  source: z.string(),
})

export const hlEventLogEntrySchema = z.object({
  id: z.string(),
  timestamp: z.number(),
  symbol: z.string(),
  kind: z.union([
    z.literal('signal'),
    z.literal('entry'),
    z.literal('exit'),
    z.literal('protect'),
    z.literal('reject'),
    z.literal('suppress'),
    z.literal('order'),
    z.literal('system'),
  ]),
  level: z.union([
    z.literal('info'),
    z.literal('warn'),
    z.literal('error'),
    z.literal('success'),
  ]),
  title: z.string(),
  detail: z.string(),
  status: z.string().nullable(),
  reasonCode: z.string().nullable(),
})

export const hlCircuitBreakerSchema = z.object({
  active: z.boolean(),
  reason: z.string().nullable(),
  consecutiveRejects: z.number(),
})

export const hlSystemMetricsSchema = z.object({
  signalsTotal: z.number(),
  fillsTotal: z.number(),
  rejectsTotal: z.number(),
  feedLatencyMs: z.number().nullable(),
})

export const hlSystemStatusSchema = z.object({
  automationStatus: z.union([z.literal('active'), z.literal('halted')]),
  paperMode: z.boolean(),
  liveModeEnabled: z.boolean(),
  stale: z.boolean(),
  polyDataStale: z.boolean().optional(),
  hlFeedStale: z.boolean().optional(),
  halted: z.boolean(),
  paused: z.boolean().optional(),
  warning: z.string().nullable(),
  killSwitchActive: z.boolean(),
  circuitBreaker: hlCircuitBreakerSchema,
  metrics: hlSystemMetricsSchema,
})

export const hlChartMarkerSchema = z.object({
  id: z.string(),
  time: z.number(),
  label: z.string(),
  text: z.string(),
  color: z.string(),
})

export const hlAccountStateSchema = z.object({
  symbol: z.string(),
  paperMode: z.boolean(),
  liveModeEnabled: z.boolean(),
  equityUsd: z.number(),
  availableUsd: z.number(),
  marginUsedUsd: z.number(),
  unrealizedPnlUsd: z.number(),
  realizedPnlUsd: z.number(),
  openPositionCount: z.number(),
  killSwitchActive: z.boolean(),
  automationStatus: z.string(),
})

export const hlSnapshotResponseSchema = z.object({
  symbol: z.string(),
  symbols: z.array(z.string()),
  timeframes: z.array(hlTimeframeSchema),
  topBar: hlTopBarStateSchema,
  market: hlMarketSnapshotSchema,
  orderBook: hlOrderBookSchema,
  recentTrades: z.array(hlRecentTradeSchema),
  signals: hlSignalSummarySchema,
  account: hlAccountStateSchema,
  position: hlPositionStateSchema.nullable(),
  allPositions: z.record(z.string(), hlPositionStateSchema).optional(),
  openOrders: z.array(hlOpenOrderSchema),
  eventLog: z.array(hlEventLogEntrySchema),
  chartMarkers: z.array(hlChartMarkerSchema),
  systemStatus: hlSystemStatusSchema,
  terminalHints: z.array(hlTerminalHintSchema).optional(),
})

export const hlBootstrapResponseSchema = hlSnapshotResponseSchema

export const hlCandleResponseSchema = z.object({
  symbol: z.string(),
  timeframe: hlTimeframeSchema,
  candles: z.array(hlCandleSchema),
  count: z.number(),
  lastUpdated: z.number(),
})

export const hlAccountResponseSchema = z.object({
  account: hlAccountStateSchema,
  position: hlPositionStateSchema.nullable(),
  systemStatus: hlSystemStatusSchema,
})

export const hlOpenOrdersResponseSchema = z.object({
  orders: z.array(hlOpenOrderSchema),
  count: z.number(),
})

export const hlEventLogResponseSchema = z.object({
  events: z.array(hlEventLogEntrySchema),
  count: z.number(),
})

export const hlOrderRequestSchema = z.object({
  symbol: z.string(),
  side: z.union([z.literal('buy'), z.literal('sell')]),
  orderType: z.union([z.literal('market'), z.literal('limit')]),
  size: z.number(),
  leverage: z.number(),
  mode: z.union([z.literal('paper'), z.literal('live')]),
  limitPrice: z.number().optional(),
})

export const hlResetHaltResponseSchema = z.object({
  ok: z.boolean(),
  reason: z.string().nullable().optional(),
})

export const hlAccountingSourceSchema = z.union([
  z.literal('exchange'),
  z.literal('estimated'),
  z.literal('mixed'),
])

export const hlPerformanceLegSchema = z.object({
  kind: z.union([z.literal('entry'), z.literal('tp'), z.literal('exit'), z.literal('funding')]),
  label: z.string(),
  ts: z.number(),
  px: z.number().nullable(),
  size: z.number().nullable(),
  grossPnlUsd: z.number(),
  feeUsd: z.number(),
  fundingUsd: z.number(),
  netPnlUsd: z.number(),
  source: hlAccountingSourceSchema,
})

export const hlPerformanceTradeSchema = z.object({
  tradeId: z.string(),
  symbol: z.string(),
  side: z.union([z.literal('long'), z.literal('short')]),
  // 'incomplete' = the log claims an exit but lacks exit data (orphaned/stale log)
  status: z.union([z.literal('open'), z.literal('closed'), z.literal('incomplete')]),
  entryTs: z.number(),
  entryPx: z.number(),
  size: z.number(),
  setupId: z.string().nullable(),
  exitTs: z.number().nullable(),
  exitPx: z.number().nullable(),
  exitReason: z.string().nullable(),
  grossPnlUsd: z.number(),
  feeUsd: z.number(),
  builderFeeUsd: z.number(),
  fundingUsd: z.number(),
  netPnlUsd: z.number(),
  realizedR: z.number().nullable(),
  source: hlAccountingSourceSchema,
  legs: z.array(hlPerformanceLegSchema),
})

export const hlDailyPerformanceResponseSchema = z.object({
  date: z.string(),
  timezone: z.string(),
  dayStartMs: z.number(),
  dayEndMs: z.number(),
  // Money sums and W/L cover CLOSED trades only; open/incomplete are counts
  // (lockstep with hl_performance_models.HLPerformanceSummary).
  summary: z.object({
    netPnlUsd: z.number(),
    grossPnlUsd: z.number(),
    totalFeesUsd: z.number(),
    builderFeesUsd: z.number(),
    fundingUsd: z.number(),
    trades: z.number(),
    wins: z.number(),
    losses: z.number(),
    grossWins: z.number().default(0),
    grossLosses: z.number().default(0),
    openTrades: z.number().default(0),
    incompleteTrades: z.number().default(0),
    source: hlAccountingSourceSchema,
  }),
  trades: z.array(hlPerformanceTradeSchema),
})

// End-of-day analysis — lockstep with hl_daily_analysis_models.HLDailyAnalysisResponse.
// Money + bySetup/bySymbol are sourced from the daily-performance accounting;
// the R / hold / exit-reason block is sourced from the live trade journal, so
// summary.trades (money, closed) and rMultiple.count (journal, live) may differ.
export const hlGroupPnlSchema = z.object({
  key: z.string(),
  trades: z.number(),
  netPnlUsd: z.number(),
  winRate: z.number(),
})

export const hlRMultipleDistributionSchema = z.object({
  count: z.number(),
  avg: z.number(),
  min: z.number(),
  max: z.number(),
  median: z.number(),
})

export const hlDailyAnalysisResponseSchema = z.object({
  date: z.string(),
  timezone: z.string(),
  dayStartMs: z.number(),
  dayEndMs: z.number(),
  generatedAtMs: z.number(),
  summary: z.object({
    netPnlUsd: z.number(),
    grossPnlUsd: z.number(),
    totalFeesUsd: z.number(),
    fundingUsd: z.number(),
    trades: z.number(),
    wins: z.number(),
    losses: z.number(),
    winRate: z.number(),
    source: hlAccountingSourceSchema,
  }),
  rMultiple: hlRMultipleDistributionSchema,
  sharpe: z.number(),
  // A4 — net-of-fee R block. Nullish so pre-A4 frozen snapshots still validate and
  // a pre-backfill day (no net rows) renders "net n/a" rather than a false 0.0.
  rMultipleNet: hlRMultipleDistributionSchema.nullish(),
  sharpeNet: z.number().nullish(),
  feeDragR: z.number().nullish(),
  avgHoldSec: z.number(),
  exitReasons: z.record(z.string(), z.number()),
  stopBreakdown: z.object({
    entryStop: z.number(),
    timeStop: z.number(),
    trailStop: z.number(),
    target: z.number(),
    reversal: z.number(),
    manual: z.number(),
    other: z.number(),
  }),
  bySetup: z.array(hlGroupPnlSchema),
  bySymbol: z.array(hlGroupPnlSchema),
})

// Manual position intents (Phase 3 Slice C) — lockstep with hl_intent_models.py.
export const hlIntentHandleSchema = z.object({
  intentId: z.string(),
  symbol: z.string(),
  action: z.string(),
  status: z.literal('pending'),
})

export const hlIntentAckSchema = z.object({
  intentId: z.string().nullish(),
  action: z.string().nullish(),
  status: z.union([
    z.literal('pending'),
    z.literal('applied'),
    z.literal('rejected'),
    z.literal('none'),
  ]),
  reason: z.string().nullish(),
  tsMs: z.number().nullish(),
})

export type HLTimeframe = z.infer<typeof hlTimeframeSchema>
export type HLCandle = z.infer<typeof hlCandleSchema>
export type HLTopBarState = z.infer<typeof hlTopBarStateSchema>
export type HLMarketSnapshot = z.infer<typeof hlMarketSnapshotSchema>
export type HLOrderBookLevel = z.infer<typeof hlOrderBookLevelSchema>
export type HLOrderBook = z.infer<typeof hlOrderBookSchema>
export type HLRecentTrade = z.infer<typeof hlRecentTradeSchema>
export type HLSignalMetrics = z.infer<typeof hlSignalMetricsSchema>
// M2.3-UI — per-condition diagnostic leaf (check/x icon, computed vs target)
export type HLConditionCheck = z.infer<typeof hlConditionCheckSchema>
export type HLReadinessState = z.infer<typeof hlReadinessStateSchema>
export type HLSignalSummary = z.infer<typeof hlSignalSummarySchema>
export type HLPositionState = z.infer<typeof hlPositionStateSchema>
export type HLOpenOrder = z.infer<typeof hlOpenOrderSchema>
export type HLEventLogEntry = z.infer<typeof hlEventLogEntrySchema>
export type HLCircuitBreaker = z.infer<typeof hlCircuitBreakerSchema>
export type HLSystemMetrics = z.infer<typeof hlSystemMetricsSchema>
export type HLSystemStatus = z.infer<typeof hlSystemStatusSchema>
export type HLChartMarker = z.infer<typeof hlChartMarkerSchema>
export type HLAccountState = z.infer<typeof hlAccountStateSchema>
export type HLSnapshotResponse = z.infer<typeof hlSnapshotResponseSchema>
export type HLBootstrapResponse = z.infer<typeof hlBootstrapResponseSchema>
export type HLCandleResponse = z.infer<typeof hlCandleResponseSchema>
export type HLAccountResponse = z.infer<typeof hlAccountResponseSchema>
export type HLOpenOrdersResponse = z.infer<typeof hlOpenOrdersResponseSchema>
export type HLEventLogResponse = z.infer<typeof hlEventLogResponseSchema>
export type HLOrderRequest = z.infer<typeof hlOrderRequestSchema>
export type HLResetHaltResponse = z.infer<typeof hlResetHaltResponseSchema>
export type HLAccountingSource = z.infer<typeof hlAccountingSourceSchema>
export type HLPerformanceLeg = z.infer<typeof hlPerformanceLegSchema>
export type HLPerformanceTrade = z.infer<typeof hlPerformanceTradeSchema>
export type HLDailyPerformanceResponse = z.infer<typeof hlDailyPerformanceResponseSchema>
export type HLGroupPnl = z.infer<typeof hlGroupPnlSchema>
export type HLDailyAnalysisResponse = z.infer<typeof hlDailyAnalysisResponseSchema>
export type HLIntentHandle = z.infer<typeof hlIntentHandleSchema>
export type HLIntentAck = z.infer<typeof hlIntentAckSchema>

// ---------------------------------------------------------------------------
// M2.1 Scorecard — mirrors Pydantic ScorecardRow / ScorecardResponse exactly.
// snake_case field names match the SQLite aggregation rows 1:1 (no alias
// config on the server side). ``variant='live'`` = the main paper-execution
// path (NOT real money); only other value is 'shadow_trail'.
// ---------------------------------------------------------------------------

export const hlScorecardRowSchema = z.object({
  setup_id: z.string(),
  regime: z.string(), // 'TRENDING' | 'RANGE' | 'VOLATILE' | 'unknown'
  // pillar 1 — risk per trade
  avg_risk_pct: z.number(),
  avg_risk_usd: z.number(),
  // pillar 2 — win rate
  win_rate: z.number(),
  // pillar 3 — risk:reward
  avg_win_R: z.number(),
  avg_loss_R: z.number(),
  rr_ratio: z.number(),
  avg_mae_R: z.number(),
  avg_mfe_R: z.number(),
  // pillar 4 — sample size
  count: z.number().int(),
  // ComputedMetrics block (off-critical-path, from ordered realized_R series)
  equity_R: z.number(),
  avg_realized_R: z.number(),
  // A4 — net-of-fee AVG; null when the group has no net rows (pre-A2 / shadow).
  // Fee-in-R drag = avg_realized_R − avg_net_realized_R (UI-derived); "n/a" when null.
  avg_net_realized_R: z.number().nullish(),
  sharpe: z.number(),
  sortino: z.number(),
  maxdd: z.number(),
  risk_score: z.number(),
})

export const hlScorecardResponseSchema = z.object({
  rows: z.array(hlScorecardRowSchema),
  total_trades: z.number().int(),
  since_ts: z.number().int().nullable(),
  variant: z.string(),
})

export type HLScorecardRow = z.infer<typeof hlScorecardRowSchema>
export type HLScorecardResponse = z.infer<typeof hlScorecardResponseSchema>

// ---------------------------------------------------------------------------
// M3.3 Risk Contribution — mirrors Pydantic RiskContributionRow / Response.
// VaR is simple-var estimate: open_notional × volatility_R × risk_pct.
// liq_dist_pct = abs(mark - stop) / mark × 100; 0 when no stop set.
// setup_id is per-symbol key (degraded from per-strategy — see service docstring).
// ---------------------------------------------------------------------------

export const hlRiskContributionRowSchema = z.object({
  setup_id: z.string(),
  family: z.string(),
  weight: z.number(),
  volatility_R: z.number(),
  risk_pct: z.number(),
  var_usd: z.number(),
  concentration_pct: z.number(),
  liq_dist_pct: z.number(),
})

export const hlRiskContributionResponseSchema = z.object({
  rows: z.array(hlRiskContributionRowSchema),
  portfolio_var_usd: z.number(),
  total_open_notional_usd: z.number(),
  as_of_ts: z.number().int(),
  variant: z.string(),
})

export type HLRiskContributionRow = z.infer<typeof hlRiskContributionRowSchema>
export type HLRiskContributionResponse = z.infer<typeof hlRiskContributionResponseSchema>
