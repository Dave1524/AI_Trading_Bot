import { API_BASE, apiGet, apiPost } from './client'
import {
  hlAccountResponseSchema,
  hlBootstrapResponseSchema,
  hlCandleResponseSchema,
  hlEventLogResponseSchema,
  hlDailyAnalysisResponseSchema,
  hlDailyPerformanceResponseSchema,
  hlIntentAckSchema,
  hlIntentHandleSchema,
  hlOpenOrdersResponseSchema,
  hlOpenOrderSchema,
  hlResetHaltResponseSchema,
  hlRiskContributionResponseSchema,
  hlScorecardResponseSchema,
  hlSnapshotResponseSchema,
} from '../schemas/hyperliquid'
import type {
  HLOrderRequest,
  HLSnapshotResponse,
  HLTimeframe,
} from '../schemas/hyperliquid'

export const getHLBootstrap = (symbol: string) =>
  apiGet(`/hl/bootstrap?${new URLSearchParams({ symbol })}`, hlBootstrapResponseSchema)

export const getHLCandles = (symbol: string, timeframe: HLTimeframe) =>
  apiGet(`/hl/market/${symbol}/candles?${new URLSearchParams({ timeframe })}`, hlCandleResponseSchema)

export const getHLAccount = (symbol: string) =>
  apiGet(`/hl/account?${new URLSearchParams({ symbol })}`, hlAccountResponseSchema)

export const getHLOpenOrders = (symbol: string) =>
  apiGet(`/hl/open-orders?${new URLSearchParams({ symbol })}`, hlOpenOrdersResponseSchema)

export const getHLEventLog = (symbol: string) =>
  apiGet(`/hl/event-log?${new URLSearchParams({ symbol })}`, hlEventLogResponseSchema)

export const getHLDailyPerformance = (date?: string) => {
  const params = new URLSearchParams()
  if (date) params.set('date', date)
  const query = params.toString()
  return apiGet(`/hl/performance/day${query ? `?${query}` : ''}`, hlDailyPerformanceResponseSchema)
}

export const getHLDailyAnalysis = (date?: string) => {
  const params = new URLSearchParams()
  if (date) params.set('date', date)
  const query = params.toString()
  return apiGet(`/hl/daily-analysis${query ? `?${query}` : ''}`, hlDailyAnalysisResponseSchema)
}

export const createHLOrder = (payload: HLOrderRequest) =>
  apiPost('/hl/orders', payload, hlOpenOrderSchema)

export const cancelHLOrder = (orderId: string) =>
  apiPost(`/hl/orders/${orderId}/cancel`, undefined, hlOpenOrderSchema)

export const resetHLHalt = () =>
  apiPost('/hl/reset-halt', undefined, hlResetHaltResponseSchema)

// Manual position intents (Phase 3 Slice C). Each POST writes one intent the
// executor validates + acks — never the manual_orders fake book.
export const closeHLPosition = (symbol: string) =>
  apiPost(`/hl/positions/${symbol}/close`, undefined, hlIntentHandleSchema)

export const closeHLPositionPartial = (symbol: string, pct: number) =>
  apiPost(`/hl/positions/${symbol}/close-partial`, { pct }, hlIntentHandleSchema)

export const setHLStopBreakeven = (symbol: string) =>
  apiPost(`/hl/positions/${symbol}/stop`, { breakeven: true }, hlIntentHandleSchema)

export const adjustHLStop = (symbol: string, stopPx: number) =>
  apiPost(`/hl/positions/${symbol}/stop`, { stopPx }, hlIntentHandleSchema)

export const adjustHLTarget = (symbol: string, targetPx: number) =>
  apiPost(`/hl/positions/${symbol}/target`, { targetPx }, hlIntentHandleSchema)

export const getHLIntentAck = (symbol: string) =>
  apiGet(`/hl/positions/${symbol}/intent-ack`, hlIntentAckSchema)

/**
 * GET /hl/scorecard — M2.1 strategy scorecard.
 * Returns one ScorecardRow per (setup_id, regime) for ``variant='live'``
 * (main paper-execution path). Pass sinceTs to scope to the current paper
 * session and avoid R-unit cutover distortion (pre-2026-06-12 rows have
 * ~10x understated realized_R).
 */
export const getHLScorecard = (sinceTs?: number) => {
  const params = new URLSearchParams()
  if (sinceTs !== undefined) params.set('since_ts', String(sinceTs))
  const query = params.toString()
  return apiGet(`/hl/scorecard${query ? `?${query}` : ''}`, hlScorecardResponseSchema)
}

/**
 * GET /hl/risk-contribution — M3.3 per-strategy risk-contribution view.
 * Returns weight / vol / risk% / VaR$ (simple-var estimate) / concentration /
 * LIQ DIST for each open position (grouped per-symbol, degraded from per-strategy).
 * Polls every 30s; fail-safe: empty rows on backend error.
 */
export const getHLRiskContribution = (sinceTs?: number) => {
  const params = new URLSearchParams()
  if (sinceTs !== undefined) params.set('since_ts', String(sinceTs))
  const query = params.toString()
  return apiGet(`/hl/risk-contribution${query ? `?${query}` : ''}`, hlRiskContributionResponseSchema)
}

export function createHLStream(
  symbol: string,
  onSnapshot: (snapshot: HLSnapshotResponse) => void,
) {
  const source = new EventSource(`${API_BASE}/hl/stream?${new URLSearchParams({ symbol })}`)
  source.addEventListener('snapshot', (event) => {
    const raw = (event as MessageEvent<string>).data
    try {
      onSnapshot(hlSnapshotResponseSchema.parse(JSON.parse(raw)))
    } catch (error) {
      console.error('HL snapshot schema mismatch — skipping tick', error)
    }
  })
  return source
}
