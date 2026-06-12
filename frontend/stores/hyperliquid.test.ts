import { afterEach, describe, expect, it } from 'vitest'

import { applyHyperliquidSnapshot, resetHyperliquidStores, useAccountStore, useMarketStore, useSessionStore, useSignalStore, useTradesStore } from './hyperliquid'
import type { HLSnapshotResponse } from '../schemas/hyperliquid'

const snapshot: HLSnapshotResponse = {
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
}

const ethPosition: HLSnapshotResponse['position'] = {
  symbol: 'ETH',
  side: 'long',
  size: 1.0,
  entryPrice: 3500,
  markPrice: 3520,
  unrealizedPnlUsd: 20,
  unrealizedPnlPct: 0.57,
  marginUsedUsd: 3520,
  leverage: 1,
  lastUpdated: 1710000000001,
  source: 'hl_executor_positions',
}

describe('hyperliquid stores', () => {
  afterEach(() => {
    resetHyperliquidStores()
  })

  it('hydrates all slices from a snapshot', () => {
    applyHyperliquidSnapshot(snapshot)

    expect(useSessionStore.getState().selectedSymbol).toBe('BTC')
    expect(useMarketStore.getState().topBar?.price).toBe(65000)
    expect(useTradesStore.getState().recentTrades).toHaveLength(1)
    expect(useAccountStore.getState().position?.side).toBe('long')
    expect(useSignalStore.getState().systemStatus?.automationStatus).toBe('active')
    expect(useSignalStore.getState().terminalHints).toEqual([])
  })

  it('hydrates terminal hints when present', () => {
    applyHyperliquidSnapshot({
      ...snapshot,
      terminalHints: [
        {
          kind: 'fills_on_other_symbols',
          symbols: ['ETH'],
          counts: { ETH: 12 },
          message: 'Paper fills are logged for ETH — switch symbol above.',
        },
      ],
    })
    expect(useSignalStore.getState().terminalHints).toHaveLength(1)
    expect(useSignalStore.getState().terminalHints[0]?.kind).toBe('fills_on_other_symbols')
  })

  it('fix: applyHyperliquidSnapshot with allPositions replaces positionsBySymbol entirely', () => {
    applyHyperliquidSnapshot({
      ...snapshot,
      allPositions: { BTC: snapshot.position!, ETH: ethPosition! },
    })

    const { positionsBySymbol } = useAccountStore.getState()
    expect(Object.keys(positionsBySymbol)).toEqual(expect.arrayContaining(['BTC', 'ETH']))
    expect(positionsBySymbol['ETH']?.symbol).toBe('ETH')
  })

  it('fix: applyHyperliquidSnapshot with allPositions evicts stale closed position', () => {
    useAccountStore.setState({
      positionsBySymbol: { ETH: ethPosition! },
    })

    applyHyperliquidSnapshot({
      ...snapshot,
      allPositions: { BTC: snapshot.position! },
    })

    const { positionsBySymbol } = useAccountStore.getState()
    expect('ETH' in positionsBySymbol).toBe(false)
    expect('BTC' in positionsBySymbol).toBe(true)
  })

  it('fix: applyHyperliquidSnapshot without allPositions falls back to mergePosition', () => {
    useAccountStore.setState({
      positionsBySymbol: { ETH: ethPosition! },
    })

    applyHyperliquidSnapshot(snapshot)

    const { positionsBySymbol } = useAccountStore.getState()
    expect('ETH' in positionsBySymbol).toBe(true)
    expect('BTC' in positionsBySymbol).toBe(true)
  })
})
