import { describe, expect, it } from 'vitest'
import { z } from 'zod'

import {
  hlCandleSchema,
  hlChartMarkerSchema,
  hlCircuitBreakerSchema,
  hlEventLogEntrySchema,
  hlOpenOrderSchema,
  hlOrderBookLevelSchema,
  hlOrderRequestSchema,
  hlPositionStateSchema,
  hlRecentTradeSchema,
  hlSignalMetricsSchema,
  hlSnapshotResponseSchema,
  hlSystemMetricsSchema,
  hlTerminalHintFillsSchema,
  hlTerminalHintSchema,
  hlTerminalHintStaleFeaturesSchema,
  hlTerminalHintStaleSignalSchema,
} from './hyperliquid'

const validBootstrapFixture = {
  symbol: 'BTC',
  symbols: ['BTC', 'ETH'],
  timeframes: ['1m', '5m', '15m', '1h'],
  topBar: {
    symbol: 'BTC',
    price: 65000,
    oraclePrice: 64980,
    change24hPct: 1.2,
    change24hUsd: 780,
    high24h: 65200,
    low24h: 64000,
    volume24h: 1200000,
    openInterest: 2200,
    fundingRate: 0.0001,
    mode: 'paper',
    automationStatus: 'active',
  },
  market: {
    symbol: 'BTC',
    lastPrice: 65000,
    spreadBps: 1.2,
    l2Imbalance: 0.14,
    vwap1m: 64980,
    ema20: 64950,
    ema50: 64900,
    updatedTs: 1710000000000,
  },
  orderBook: {
    bids: [{ price: 64999, size: 1.2, total: 1.2 }],
    asks: [{ price: 65001, size: 1.0, total: 1.0 }],
    spread: 2,
    spreadBps: 0.3,
    lastUpdated: 1710000000000,
  },
  recentTrades: [{ id: 't1', price: 65000, size: 0.1, side: 'buy', timestamp: 1710000000000 }],
  signals: {
    setupId: 'hl_trend_continuation',
    side: 'buy',
    confidence: 0.81,
    signalAgeSec: 2,
    feedLatencyMs: 12,
    riskState: 'ready',
    executionStatus: 'monitoring',
    regime: 'trend',
    metrics: { spreadBps: 1.2, l2Imbalance: 0.14, riskUtilizationPct: 20, executionQueue: 0 },
  },
  account: {
    symbol: 'BTC',
    paperMode: true,
    liveModeEnabled: false,
    equityUsd: 10020,
    availableUsd: 9800,
    marginUsedUsd: 220,
    unrealizedPnlUsd: 20,
    realizedPnlUsd: 0,
    openPositionCount: 1,
    killSwitchActive: false,
    automationStatus: 'active',
  },
  position: {
    symbol: 'BTC',
    side: 'long',
    size: 0.1,
    entryPrice: 64800,
    markPrice: 65000,
    unrealizedPnlUsd: 20,
    unrealizedPnlPct: 0.31,
    marginUsedUsd: 220,
    leverage: 1,
    lastUpdated: 1710000000000,
    source: 'hl_trade_log',
  },
  openOrders: [],
  eventLog: [],
  chartMarkers: [{ id: 'm1', time: 1710000000000, label: 'BUY', text: '0.1 @ 64800', color: '#00c853' }],
  systemStatus: {
    automationStatus: 'active',
    paperMode: true,
    liveModeEnabled: false,
    stale: false,
    halted: false,
    warning: null,
    killSwitchActive: false,
    circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
    metrics: { signalsTotal: 2, fillsTotal: 1, rejectsTotal: 0, feedLatencyMs: 12 },
  },
  terminalHints: [],
} as const

type AtomicCase = {
  name: string
  schema: z.ZodTypeAny
  validFixture: unknown
  invalidFixture: unknown
}

const atomicCases: AtomicCase[] = [
  {
    name: 'hlCandleSchema',
    schema: hlCandleSchema,
    validFixture: { time: 1, open: 1, high: 2, low: 0.5, close: 1.5, volume: 100 },
    invalidFixture: { time: 1, open: 'oops', high: 2, low: 0.5, close: 1.5, volume: 100 },
  },
  {
    name: 'hlOrderBookLevelSchema',
    schema: hlOrderBookLevelSchema,
    validFixture: { price: 1, size: 0.5, total: 0.5 },
    invalidFixture: { price: 1, size: 0.5 },
  },
  {
    name: 'hlRecentTradeSchema',
    schema: hlRecentTradeSchema,
    validFixture: { id: 't1', price: 1, size: 0.1, side: 'buy', timestamp: 1 },
    invalidFixture: { id: 't1', price: 1, size: 0.1, side: 'buy', timestamp: 'now' },
  },
  {
    name: 'hlChartMarkerSchema',
    schema: hlChartMarkerSchema,
    validFixture: { id: 'm1', time: 1, label: 'BUY', text: '0.1', color: '#0f0' },
    invalidFixture: { id: 'm1', time: 1, label: 'BUY', text: '0.1' },
  },
  {
    name: 'hlSignalMetricsSchema',
    schema: hlSignalMetricsSchema,
    validFixture: { spreadBps: null, l2Imbalance: null, riskUtilizationPct: null, executionQueue: 0 },
    invalidFixture: { spreadBps: null, l2Imbalance: null, riskUtilizationPct: null, executionQueue: null },
  },
  {
    name: 'hlCircuitBreakerSchema',
    schema: hlCircuitBreakerSchema,
    validFixture: { active: false, reason: null, consecutiveRejects: 0 },
    invalidFixture: { active: 'false', reason: null, consecutiveRejects: 0 },
  },
  {
    name: 'hlSystemMetricsSchema',
    schema: hlSystemMetricsSchema,
    validFixture: { signalsTotal: 0, fillsTotal: 0, rejectsTotal: 0, feedLatencyMs: null },
    invalidFixture: { signalsTotal: 0, fillsTotal: 0, rejectsTotal: 0 },
  },
  {
    name: 'hlPositionStateSchema',
    schema: hlPositionStateSchema,
    validFixture: {
      symbol: 'BTC',
      side: 'long',
      size: 0.1,
      entryPrice: 1,
      markPrice: 1,
      unrealizedPnlUsd: 0,
      unrealizedPnlPct: 0,
      marginUsedUsd: 0,
      leverage: 1,
      lastUpdated: 1,
      source: 'hl',
    },
    invalidFixture: {
      symbol: 'BTC',
      side: 'buy',
      size: 0.1,
      entryPrice: 1,
      markPrice: 1,
      unrealizedPnlUsd: 0,
      unrealizedPnlPct: 0,
      marginUsedUsd: 0,
      leverage: 1,
      lastUpdated: 1,
      source: 'hl',
    },
  },
  {
    name: 'hlOpenOrderSchema',
    schema: hlOpenOrderSchema,
    validFixture: {
      orderId: 'o1',
      symbol: 'BTC',
      side: 'buy',
      orderType: 'market',
      size: 0.1,
      leverage: 1,
      mode: 'paper',
      limitPrice: null,
      status: 'filled',
      createdAt: 1,
      updatedAt: 1,
      executedPrice: 65000,
      source: 'hl',
    },
    invalidFixture: {
      orderId: 'o1',
      symbol: 'BTC',
      side: 'buy',
      orderType: 'market',
      size: 0.1,
      leverage: 1,
      mode: 'paper',
      limitPrice: null,
      status: 'unknown',
      createdAt: 1,
      updatedAt: 1,
      executedPrice: 65000,
      source: 'hl',
    },
  },
  {
    name: 'hlEventLogEntrySchema',
    schema: hlEventLogEntrySchema,
    validFixture: {
      id: 'e1',
      timestamp: 1,
      symbol: 'BTC',
      kind: 'signal',
      level: 'info',
      title: 'sig',
      detail: 'd',
      status: null,
      reasonCode: null,
    },
    invalidFixture: {
      id: 'e1',
      timestamp: 1,
      symbol: 'BTC',
      kind: 'gibberish',
      level: 'info',
      title: 'sig',
      detail: 'd',
      status: null,
    },
  },
  {
    name: 'hlOrderRequestSchema',
    schema: hlOrderRequestSchema,
    validFixture: { symbol: 'BTC', side: 'buy', orderType: 'market', size: 0.1, leverage: 1, mode: 'paper' },
    invalidFixture: { symbol: 'BTC', side: 'buy', orderType: 'market', size: 0.1, leverage: 1, mode: 'mainnet' },
  },
]

describe.each(atomicCases)('$name', ({ schema, validFixture, invalidFixture }) => {
  it('parses a valid fixture round-trip', () => {
    const parsed = schema.parse(validFixture)
    expect(parsed).toEqual(validFixture)
  })

  it('rejects an invalid fixture via safeParse', () => {
    expect(schema.safeParse(invalidFixture).success).toBe(false)
  })
})

describe('hlSnapshotResponseSchema', () => {
  it('round-trips a fully-populated bootstrap fixture', () => {
    const parsed = hlSnapshotResponseSchema.parse(validBootstrapFixture)
    expect(parsed).toEqual(validBootstrapFixture)
  })

  it('strips unknown top-level keys (Zod default)', () => {
    const withExtra = { ...validBootstrapFixture, unexpectedKey: 'ignored' }
    const parsed = hlSnapshotResponseSchema.parse(withExtra)
    expect(parsed).not.toHaveProperty('unexpectedKey')
    expect(parsed.symbol).toBe('BTC')
  })

  it('rejects when a nested required field has the wrong type', () => {
    const broken = {
      ...validBootstrapFixture,
      topBar: { ...validBootstrapFixture.topBar, price: 'sixty-five-thousand' },
    }
    expect(hlSnapshotResponseSchema.safeParse(broken).success).toBe(false)
  })

  it('rejects a snapshot that drops a required nested object (SSE failure mode)', () => {
    const withoutOrderBook: Record<string, unknown> = { ...validBootstrapFixture }
    delete withoutOrderBook.orderBook
    expect(hlSnapshotResponseSchema.safeParse(withoutOrderBook).success).toBe(false)
  })
})

type HintCase = {
  name: string
  schema: z.ZodTypeAny
  fixture: unknown
}

const hintVariants: HintCase[] = [
  {
    name: 'fills_on_other_symbols',
    schema: hlTerminalHintFillsSchema,
    fixture: {
      kind: 'fills_on_other_symbols',
      symbols: ['ETH'],
      counts: { ETH: 3 },
      message: 'Paper fills on ETH',
    },
  },
  {
    name: 'stale_signal',
    schema: hlTerminalHintStaleSignalSchema,
    fixture: { kind: 'stale_signal', signalAgeSec: 12, message: 'Signal aged out' },
  },
  {
    name: 'stale_features',
    schema: hlTerminalHintStaleFeaturesSchema,
    fixture: { kind: 'stale_features', feedLatencyMs: 4200, message: 'Feature feed lagging' },
  },
]

describe('hlTerminalHintSchema', () => {
  it.each(hintVariants)('parses the $name variant via the discriminated union', ({ fixture }) => {
    expect(hlTerminalHintSchema.parse(fixture)).toEqual(fixture)
  })

  it.each(hintVariants)('parses the $name variant via its own schema', ({ schema, fixture }) => {
    expect(schema.parse(fixture)).toEqual(fixture)
  })

  it('rejects a hint with an unknown kind', () => {
    const unknownKind = { kind: 'mystery', message: 'huh' }
    expect(hlTerminalHintSchema.safeParse(unknownKind).success).toBe(false)
  })
})
