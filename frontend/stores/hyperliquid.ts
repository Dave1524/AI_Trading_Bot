import { create } from 'zustand'

import type {
  HLAccountState,
  HLChartMarker,
  HLEventLogEntry,
  HLMarketSnapshot,
  HLOpenOrder,
  HLOrderBook,
  HLPositionState,
  HLRecentTrade,
  HLSignalSummary,
  HLSnapshotResponse,
  HLSystemStatus,
  HLTerminalHint,
  HLTimeframe,
  HLTopBarState,
} from '../schemas/hyperliquid'

export type ConnectionState = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'error'

type SessionStore = {
  selectedSymbol: string
  selectedTimeframe: HLTimeframe
  mobilePanel: 'chart' | 'position' | 'activity'
  connection: ConnectionState
  lastSyncAt: number | null
  symbols: string[]
  setSelectedSymbol: (symbol: string) => void
  setSelectedTimeframe: (timeframe: HLTimeframe) => void
  setMobilePanel: (panel: SessionStore['mobilePanel']) => void
  setConnection: (connection: ConnectionState) => void
  setLastSyncAt: (lastSyncAt: number) => void
  setSymbols: (symbols: string[]) => void
}

type MarketStore = {
  topBar: HLTopBarState | null
  market: HLMarketSnapshot | null
  chartMarkers: HLChartMarker[]
  setMarketState: (payload: Pick<MarketStore, 'topBar' | 'market' | 'chartMarkers'>) => void
}

type OrderBookStore = {
  orderBook: HLOrderBook | null
  setOrderBook: (orderBook: HLOrderBook) => void
}

type TradesStore = {
  recentTrades: HLRecentTrade[]
  openOrders: HLOpenOrder[]
  eventLog: HLEventLogEntry[]
  setTradeState: (payload: Pick<TradesStore, 'recentTrades' | 'openOrders' | 'eventLog'>) => void
}

type AccountStore = {
  account: HLAccountState | null
  position: HLPositionState | null
  positionsBySymbol: Record<string, HLPositionState>
  setAccountState: (payload: Pick<AccountStore, 'account' | 'position'>) => void
  mergePosition: (symbol: string, position: HLPositionState | null) => void
}

type SignalStore = {
  signals: HLSignalSummary | null
  systemStatus: HLSystemStatus | null
  terminalHints: HLTerminalHint[]
  setSignalState: (payload: Pick<SignalStore, 'signals' | 'systemStatus' | 'terminalHints'>) => void
}

export const useSessionStore = create<SessionStore>((set) => ({
  selectedSymbol: 'BTC' as const,
  selectedTimeframe: '5m' as HLTimeframe,
  mobilePanel: 'chart' as const,
  connection: 'idle',
  lastSyncAt: null,
  symbols: [],
  setSelectedSymbol: (selectedSymbol) => set({ selectedSymbol }),
  setSelectedTimeframe: (selectedTimeframe) => set({ selectedTimeframe }),
  setMobilePanel: (mobilePanel) => set({ mobilePanel }),
  setConnection: (connection) => set({ connection }),
  setLastSyncAt: (lastSyncAt) => set({ lastSyncAt }),
  setSymbols: (symbols) => set({ symbols }),
}))

export const useMarketStore = create<MarketStore>((set) => ({
  topBar: null,
  market: null,
  chartMarkers: [],
  setMarketState: (payload) => set(payload),
}))

export const useOrderBookStore = create<OrderBookStore>((set) => ({
  orderBook: null,
  setOrderBook: (orderBook) => set({ orderBook }),
}))

export const useTradesStore = create<TradesStore>((set) => ({
  recentTrades: [],
  openOrders: [],
  eventLog: [],
  setTradeState: (payload) => set(payload),
}))

export const useAccountStore = create<AccountStore>((set) => ({
  account: null,
  position: null,
  positionsBySymbol: {},
  setAccountState: (payload) => set(payload),
  mergePosition: (symbol, position) =>
    set((state) => {
      if (position) {
        return { positionsBySymbol: { ...state.positionsBySymbol, [symbol]: position } }
      }
      const next = { ...state.positionsBySymbol }
      delete next[symbol]
      return { positionsBySymbol: next }
    }),
}))

export const useSignalStore = create<SignalStore>((set) => ({
  signals: null,
  systemStatus: null,
  terminalHints: [],
  setSignalState: (payload) => set(payload),
}))

export function applyHyperliquidSnapshot(snapshot: HLSnapshotResponse) {
  useSessionStore.setState({
    selectedSymbol: snapshot.symbol,
    lastSyncAt: Date.now(),
    ...(snapshot.symbols ? { symbols: snapshot.symbols } : {}),
  })
  useMarketStore.getState().setMarketState({
    topBar: snapshot.topBar,
    market: snapshot.market,
    chartMarkers: snapshot.chartMarkers,
  })
  useOrderBookStore.getState().setOrderBook(snapshot.orderBook)
  useTradesStore.getState().setTradeState({
    recentTrades: snapshot.recentTrades,
    openOrders: snapshot.openOrders,
    eventLog: snapshot.eventLog,
  })
  useAccountStore.getState().setAccountState({
    account: snapshot.account,
    position: snapshot.position,
  })
  if (snapshot.allPositions !== undefined) {
    useAccountStore.setState({ positionsBySymbol: snapshot.allPositions })
  } else {
    useAccountStore.getState().mergePosition(snapshot.symbol, snapshot.position)
  }
  useSignalStore.getState().setSignalState({
    signals: snapshot.signals,
    systemStatus: snapshot.systemStatus,
    terminalHints: snapshot.terminalHints ?? [],
  })
}

export function resetHyperliquidStores() {
  useMarketStore.setState({ topBar: null, market: null, chartMarkers: [] })
  useOrderBookStore.setState({ orderBook: null })
  useTradesStore.setState({ recentTrades: [], openOrders: [], eventLog: [] })
  useAccountStore.setState({ account: null, position: null, positionsBySymbol: {} })
  useSignalStore.setState({ signals: null, systemStatus: null, terminalHints: [] })
  useSessionStore.setState({
    selectedSymbol: 'BTC',
    selectedTimeframe: '5m',
    mobilePanel: 'chart' as const,
    connection: 'idle',
    lastSyncAt: null,
    symbols: [],
  })
}
