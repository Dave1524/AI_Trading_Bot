import type {
  HLAccountResponse,
  HLBootstrapResponse,
  HLCandleResponse,
  HLEventLogResponse,
  HLOpenOrdersResponse,
  HLOrderRequest,
  HLOpenOrder,
  HLSnapshotResponse,
  HLTimeframe,
} from '../types/hyperliquid'

const API_BASE = '/api'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    const detail = await response.text().catch(() => response.statusText)
    throw new Error(detail || `Request failed with ${response.status}`)
  }
  return response.json() as Promise<T>
}

export function getHLBootstrap(symbol: string) {
  const params = new URLSearchParams({ symbol })
  return request<HLBootstrapResponse>(`/hl/bootstrap?${params.toString()}`)
}

export function getHLCandles(symbol: string, timeframe: HLTimeframe) {
  const params = new URLSearchParams({ timeframe })
  return request<HLCandleResponse>(`/hl/market/${symbol}/candles?${params.toString()}`)
}

export function getHLAccount(symbol: string) {
  const params = new URLSearchParams({ symbol })
  return request<HLAccountResponse>(`/hl/account?${params.toString()}`)
}

export function getHLOpenOrders(symbol: string) {
  const params = new URLSearchParams({ symbol })
  return request<HLOpenOrdersResponse>(`/hl/open-orders?${params.toString()}`)
}

export function getHLEventLog(symbol: string) {
  const params = new URLSearchParams({ symbol })
  return request<HLEventLogResponse>(`/hl/event-log?${params.toString()}`)
}

export function createHLOrder(payload: HLOrderRequest) {
  return request<HLOpenOrder>('/hl/orders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function cancelHLOrder(orderId: string) {
  return request<HLOpenOrder>(`/hl/orders/${orderId}/cancel`, { method: 'POST' })
}

export function createHLStream(symbol: string, onSnapshot: (snapshot: HLSnapshotResponse) => void) {
  const params = new URLSearchParams({ symbol })
  const source = new EventSource(`${API_BASE}/hl/stream?${params.toString()}`)
  source.addEventListener('snapshot', (event) => {
    const data = JSON.parse((event as MessageEvent<string>).data) as HLSnapshotResponse
    onSnapshot(data)
  })
  return source
}
