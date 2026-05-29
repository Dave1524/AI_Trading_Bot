import { apiGet, apiPost } from './client'
import {
  hlAccountResponseSchema,
  hlBootstrapResponseSchema,
  hlCandleResponseSchema,
  hlEventLogResponseSchema,
  hlOpenOrdersResponseSchema,
  hlOpenOrderSchema,
  hlResetHaltResponseSchema,
  hlSnapshotResponseSchema,
} from '../schemas/hyperliquid'
import type {
  HLOrderRequest,
  HLSnapshotResponse,
  HLTimeframe,
} from '../schemas/hyperliquid'

const API_BASE = '/api'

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

export const createHLOrder = (payload: HLOrderRequest) =>
  apiPost('/hl/orders', payload, hlOpenOrderSchema)

export const cancelHLOrder = (orderId: string) =>
  apiPost(`/hl/orders/${orderId}/cancel`, undefined, hlOpenOrderSchema)

export const resetHLHalt = () =>
  apiPost('/hl/reset-halt', undefined, hlResetHaltResponseSchema)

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
