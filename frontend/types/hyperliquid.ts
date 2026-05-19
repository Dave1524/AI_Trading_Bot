export type HLTimeframe = '1m' | '5m' | '15m' | '1h'

export type HLCandle = {
  time: number
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export type HLTopBarState = {
  symbol: string
  price: number | null
  oraclePrice: number | null
  change24hPct: number | null
  change24hUsd: number | null
  high24h: number | null
  low24h: number | null
  volume24h: number | null
  openInterest: number | null
  fundingRate: number | null
  mode: 'paper' | 'live'
  automationStatus: 'active' | 'halted'
}

export type HLMarketSnapshot = {
  symbol: string
  lastPrice: number | null
  spreadBps: number | null
  l2Imbalance: number | null
  vwap1m: number | null
  ema20: number | null
  ema50: number | null
  updatedTs: number | null
}

export type HLOrderBookLevel = {
  price: number
  size: number
  total: number
}

export type HLOrderBook = {
  bids: HLOrderBookLevel[]
  asks: HLOrderBookLevel[]
  spread: number | null
  spreadBps: number | null
  lastUpdated: number | null
}

export type HLRecentTrade = {
  id: string
  price: number
  size: number
  side: string
  timestamp: number
}

export type HLSignalSummary = {
  setupId: string | null
  side: string | null
  confidence: number | null
  signalAgeSec: number | null
  feedLatencyMs: number | null
  riskState: string
  executionStatus: string
  regime: string
  metrics: {
    spreadBps: number | null
    l2Imbalance: number | null
    riskUtilizationPct: number | null
    executionQueue: number
  }
}

export type HLPositionState = {
  symbol: string
  side: 'long' | 'short'
  size: number
  entryPrice: number
  markPrice: number
  unrealizedPnlUsd: number
  unrealizedPnlPct: number
  marginUsedUsd: number
  leverage: number
  lastUpdated: number
  source: string
}

export type HLOpenOrder = {
  orderId: string
  symbol: string
  side: 'buy' | 'sell'
  orderType: 'market' | 'limit'
  size: number
  leverage: number
  mode: 'paper' | 'live'
  limitPrice: number | null
  status: 'open' | 'pending' | 'filled' | 'cancelled' | 'rejected'
  createdAt: number
  updatedAt: number
  executedPrice: number | null
  source: string
}

export type HLEventLogEntry = {
  id: string
  timestamp: number
  kind: 'signal' | 'fill' | 'order' | 'system'
  level: 'info' | 'warn' | 'error' | 'success'
  title: string
  detail: string
  status: string | null
}

/** In-app hints from bootstrap (cross-symbol fills, stale signal, etc.) */
export type HLTerminalHint =
  | {
      kind: 'fills_on_other_symbols'
      symbols: string[]
      counts: Record<string, number>
      message: string
    }
  | {
      kind: 'stale_signal'
      signalAgeSec: number
      message: string
    }
  | {
      kind: 'stale_features'
      feedLatencyMs: number
      message: string
    }

export type HLSystemStatus = {
  automationStatus: 'active' | 'halted'
  paperMode: boolean
  liveModeEnabled: boolean
  stale: boolean
  /** True when Polymarket pipeline set system:data_stale (informational for HL terminal) */
  polyDataStale?: boolean
  /** Same as stale; HL feature snapshot age vs poly key */
  hlFeedStale?: boolean
  halted: boolean
  warning: string | null
  killSwitchActive: boolean
  circuitBreaker: {
    active: boolean
    reason: string | null
    consecutiveRejects: number
  }
  metrics: {
    signalsTotal: number
    fillsTotal: number
    rejectsTotal: number
    feedLatencyMs: number | null
  }
}

export type HLChartMarker = {
  id: string
  time: number
  label: string
  text: string
  color: string
}

export type HLAccountState = {
  symbol: string
  paperMode: boolean
  liveModeEnabled: boolean
  equityUsd: number
  availableUsd: number
  marginUsedUsd: number
  unrealizedPnlUsd: number
  realizedPnlUsd: number
  openPositionCount: number
  killSwitchActive: boolean
  automationStatus: string
}

export type HLSnapshotResponse = {
  symbol: string
  symbols: string[]
  timeframes: HLTimeframe[]
  topBar: HLTopBarState
  market: HLMarketSnapshot
  orderBook: HLOrderBook
  recentTrades: HLRecentTrade[]
  signals: HLSignalSummary
  account: HLAccountState
  position: HLPositionState | null
  openOrders: HLOpenOrder[]
  eventLog: HLEventLogEntry[]
  chartMarkers: HLChartMarker[]
  systemStatus: HLSystemStatus
  /** Optional UX hints (e.g. fills on another symbol, stale signal age). */
  terminalHints?: HLTerminalHint[]
}

export type HLBootstrapResponse = HLSnapshotResponse

export type HLCandleResponse = {
  symbol: string
  timeframe: HLTimeframe
  candles: HLCandle[]
  count: number
  lastUpdated: number
}

export type HLAccountResponse = {
  account: HLAccountState
  position: HLPositionState | null
  systemStatus: HLSystemStatus
}

export type HLOpenOrdersResponse = {
  orders: HLOpenOrder[]
  count: number
}

export type HLEventLogResponse = {
  events: HLEventLogEntry[]
  count: number
}

export type HLOrderRequest = {
  symbol: string
  side: 'buy' | 'sell'
  orderType: 'market' | 'limit'
  size: number
  leverage: number
  mode: 'paper' | 'live'
  limitPrice?: number
}
