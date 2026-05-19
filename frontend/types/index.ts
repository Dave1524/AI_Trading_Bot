// Re-exports schema-derived types so consumers can keep `import type { ... } from '../types'`.
// Single source of truth lives in `frontend/schemas/*`.

export type { HealthData } from '../schemas/health'
export type { MetricsData } from '../schemas/metrics'
export type {
  Trade,
  TradeLogData,
  TradeLogDiagnostics,
  TradeContext,
  MarketSummary,
  SetupSummary,
  ExitReasonRow,
  ExitReasonsResponse,
} from '../schemas/trade'
export type { TradeEvent, TradeEventsResponse } from '../schemas/trade-events'
export type {
  TASignal,
  NarrativeSignalData,
  RiskState,
  LifecycleState,
  RegimeState,
  CurrentSignalResponse,
} from '../schemas/signal'
export type { BotState, BotStatusResponse } from '../schemas/bot'
export type { SystemLog, SystemLogsResponse } from '../schemas/system-logs'
export type { Candle, MarketDataResponse } from '../schemas/market-data'
export type { PolymarketMarket, PolymarketMarketsResponse } from '../schemas/polymarket'
export type { DockerContainer, DockerStatusResponse } from '../schemas/docker'
export type {
  LatencyEvent,
  LatencyStageStats,
  CriticalPathStats,
  LatencySummaryResponse,
  LatencyEventsResponse,
} from '../schemas/latency'
export type {
  RiskEvent,
  RiskEventsResponse,
  WeightSnapshot,
  WeightHistoryResponse,
  ExecutorMetrics,
} from '../schemas/agent-observability'
export type { HLLatencyStage, HLLatencySummaryResponse } from '../schemas/hl-latency'

// UI-only types (not validated against an API payload).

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
