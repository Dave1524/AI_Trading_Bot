import type { ZodType } from 'zod'

import { useAuthStore } from '../stores/authStore'
import { healthSchema } from '../schemas/health'
import { metricsSchema } from '../schemas/metrics'
import {
  tradeLogDataSchema,
  tradeLogDiagnosticsSchema,
  tradeContextSchema,
  marketSummarySchema,
  setupSummarySchema,
  exitReasonsResponseSchema,
} from '../schemas/trade'
import { tradeEventsResponseSchema } from '../schemas/trade-events'
import { currentSignalResponseSchema, narrativeSignalDataSchema } from '../schemas/signal'
import { botStatusResponseSchema } from '../schemas/bot'
import { systemLogsResponseSchema } from '../schemas/system-logs'
import { marketDataResponseSchema } from '../schemas/market-data'
import { polymarketMarketsResponseSchema } from '../schemas/polymarket'
import { dockerStatusResponseSchema } from '../schemas/docker'
import { latencySummaryResponseSchema, latencyEventsResponseSchema } from '../schemas/latency'
import {
  riskEventsResponseSchema,
  weightHistoryResponseSchema,
  executorMetricsSchema,
} from '../schemas/agent-observability'
import { hlLatencySummaryResponseSchema } from '../schemas/hl-latency'

export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

export interface ApiResponse<T> {
  data: T | null
  error: string | null
  loading: boolean
}

function parseOrThrow<T>(endpoint: string, schema: ZodType<T> | undefined, payload: unknown): T {
  if (!schema) return payload as T
  const result = schema.safeParse(payload)
  if (!result.success) {
    throw new Error(`API response shape mismatch at ${endpoint}: ${result.error.message}`)
  }
  return result.data
}

function _authHeader(): Record<string, string> {
  const token = useAuthStore.getState().token
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function _handleUnauthorized() {
  useAuthStore.getState().clearToken()
  window.location.href = '/login'
}

export async function apiGet<T>(endpoint: string, schema?: ZodType<T>): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, { headers: _authHeader() })
  if (response.status === 401) {
    _handleUnauthorized()
    throw new Error('Unauthorized')
  }
  if (!response.ok) {
    const errorText = await response.text().catch(() => 'Unknown error')
    throw new Error(`API error: ${response.status} - ${errorText}`)
  }
  return parseOrThrow(endpoint, schema, await response.json())
}

export async function apiPost<T>(
  endpoint: string,
  body?: unknown,
  schema?: ZodType<T>,
): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, {
    method: 'POST',
    headers: { ..._authHeader(), ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (response.status === 401) {
    _handleUnauthorized()
    throw new Error('Unauthorized')
  }
  if (!response.ok) {
    const errorText = await response.text().catch(() => 'Unknown error')
    throw new Error(`API error: ${response.status} - ${errorText}`)
  }
  return parseOrThrow(endpoint, schema, await response.json())
}

function withQuery(path: string, params: Record<string, string | number | undefined>): string {
  const qs = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) qs.set(key, String(value))
  }
  const search = qs.toString()
  return search ? `${path}?${search}` : path
}

export const API = {
  health: () => apiGet('/health', healthSchema),
  metrics: () => apiGet('/metrics', metricsSchema),
  tradeLog: () => apiGet('/trade-log', tradeLogDataSchema),
  tradeLogDiagnostics: () => apiGet('/trade-log/diagnostics', tradeLogDiagnosticsSchema),
  positions: () => apiGet('/positions'),
  risk: () => apiGet('/risk'),
  learner: () => apiGet('/learner'),

  botStatus: () => apiGet('/bot/status', botStatusResponseSchema),
  botStart: () => apiPost('/bot/start', undefined, botStatusResponseSchema),
  botStop: () => apiPost('/bot/stop', undefined, botStatusResponseSchema),
  systemLogs: (limit = 100, level = 'info') =>
    apiGet(withQuery('/logs', { limit, level }), systemLogsResponseSchema),
  marketData: (asset: string, timeframe = '1m') =>
    apiGet(withQuery(`/market-data/${asset}`, { timeframe }), marketDataResponseSchema),
  polymarketMarkets: () => apiGet('/polymarket/markets', polymarketMarketsResponseSchema),
  dockerStatus: () => apiGet('/docker/status', dockerStatusResponseSchema),

  currentSignal: () => apiGet('/signal/current', currentSignalResponseSchema),
  tradeEvents: (limit = 20) =>
    apiGet(withQuery('/trade-log/latest-events', { limit }), tradeEventsResponseSchema),

  tradeContext: (id: string) => apiGet(`/trade-log/${id}/context`, tradeContextSchema),
  tradeLogMarkets: () =>
    apiGet('/trade-log/markets', marketSummarySchema.array()),
  tradeLogSetups: () =>
    apiGet('/trade-log/setups', setupSummarySchema.array()),

  latencySummary: () => apiGet('/metrics/latency/summary', latencySummaryResponseSchema),
  latencyEvents: (agent?: string, cycleId?: string) =>
    apiGet(
      withQuery('/metrics/latency', { agent, cycle_id: cycleId }),
      latencyEventsResponseSchema,
    ),

  riskEvents: (limit = 100, since_ts?: number) =>
    apiGet(withQuery('/risk/events', { limit, since_ts }), riskEventsResponseSchema),
  narrativeSignal: (marketId: string) =>
    apiGet(`/signal/narrative/${marketId}`, narrativeSignalDataSchema),
  learnerWeightsHistory: (limit = 50) =>
    apiGet(withQuery('/learner/weights/history', { limit }), weightHistoryResponseSchema),
  executorMetrics: () => apiGet('/executor/metrics', executorMetricsSchema),
  strategistDecisions: (limit = 50) =>
    apiGet(withQuery('/strategist/decisions', { limit })),
  exitReasons: () => apiGet('/trade-log/exit-reasons', exitReasonsResponseSchema),

  hlLatencySummary: () => apiGet('/hl/metrics/latency/summary', hlLatencySummaryResponseSchema),
}
