/**
 * Centralized API client for dashboard
 */

import type { HLLatencySummaryResponse, LatencySummaryResponse, LatencyEventsResponse } from '../types'

const API_BASE = '/api'

export interface ApiResponse<T> {
  data: T | null
  error: string | null
  loading: boolean
}

/**
 * Generic fetch wrapper with error handling
 */
export async function apiGet<T>(endpoint: string): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`)

  if (!response.ok) {
    const errorText = await response.text().catch(() => 'Unknown error')
    throw new Error(`API error: ${response.status} - ${errorText}`)
  }

  return response.json()
}

/**
 * POST request helper
 */
export async function apiPost<T>(endpoint: string, body?: unknown): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, {
    method: 'POST',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })

  if (!response.ok) {
    const errorText = await response.text().catch(() => 'Unknown error')
    throw new Error(`API error: ${response.status} - ${errorText}`)
  }

  return response.json()
}

/**
 * API endpoints
 */
export const API = {
  health: () => apiGet('/health'),
  metrics: () => apiGet('/metrics'),
  tradeLog: () => apiGet('/trade-log'),
  tradeLogDiagnostics: () => apiGet('/trade-log/diagnostics'),
  positions: () => apiGet('/positions'),
  risk: () => apiGet('/risk'),
  learner: () => apiGet('/learner'),

  // New Phase 2 endpoints
  botStatus: () => apiGet('/bot/status'),
  botStart: () => apiPost('/bot/start'),
  botStop: () => apiPost('/bot/stop'),
  systemLogs: (limit = 100, level = 'info') =>
    apiGet(`/logs?limit=${limit}&level=${level}`),
  marketData: (asset: string, timeframe = '1m') =>
    apiGet(`/market-data/${asset}?timeframe=${timeframe}`),
  polymarketMarkets: () => apiGet('/polymarket/markets'),
  dockerStatus: () => apiGet('/docker/status'),

  // Signal & trade events
  currentSignal: () => apiGet('/signal/current'),
  tradeEvents: (limit = 20) => apiGet(`/trade-log/latest-events?limit=${limit}`),

  // PR J: Trade context + aggregation
  tradeContext: (id: string) => apiGet(`/trade-log/${id}/context`),
  tradeLogMarkets: () => apiGet('/trade-log/markets'),
  tradeLogSetups: () => apiGet('/trade-log/setups'),

  // Latency observability
  latencySummary: () => apiGet<LatencySummaryResponse>('/metrics/latency/summary'),
  latencyEvents: (agent?: string, cycleId?: string) => {
    const params = new URLSearchParams()
    if (agent) params.set('agent', agent)
    if (cycleId) params.set('cycle_id', cycleId)
    const qs = params.toString()
    return apiGet<LatencyEventsResponse>(`/metrics/latency${qs ? `?${qs}` : ''}`)
  },

  // PR K: Agent observability
  riskEvents: (limit = 100, since_ts?: number) =>
    apiGet(`/risk/events?limit=${limit}${since_ts != null ? `&since_ts=${since_ts}` : ''}`),
  narrativeSignal: (marketId: string) =>
    apiGet(`/signal/narrative/${marketId}`),
  learnerWeightsHistory: (limit = 50) =>
    apiGet(`/learner/weights/history?limit=${limit}`),
  executorMetrics: () => apiGet('/executor/metrics'),
  strategistDecisions: (limit = 50) =>
    apiGet(`/strategist/decisions?limit=${limit}`),
  exitReasons: () => apiGet('/trade-log/exit-reasons'),

  // HL-PR-14: HL pipeline latency
  hlLatencySummary: () => apiGet<HLLatencySummaryResponse>('/hl/metrics/latency/summary'),
}
