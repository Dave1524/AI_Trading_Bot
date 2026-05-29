import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { Candle, TradeEvent } from '../../types'
import { TradeHistoryPanel } from './TradeHistoryPanel'

vi.mock('../TradingViewChart', () => ({
  TradingViewChart: () => <div data-testid="chart-stub" />,
}))
vi.mock('../PerformanceByMarketTab', () => ({
  PerformanceByMarketTab: () => <div data-testid="by-market-stub" />,
}))
vi.mock('../SetupPerformanceTab', () => ({
  SetupPerformanceTab: () => <div data-testid="by-setup-stub" />,
}))

const _candles: Candle[] = [
  { time: 1, open: 100, high: 110, low: 95, close: 105, volume: 10 },
  { time: 2, open: 105, high: 120, low: 104, close: 67000, volume: 12 },
]

const _trade: TradeEvent = {
  trade_id: 't1',
  type: 'trade',
  time: '12:00:00',
  outcome: 'win',
  direction: 'YES',
  pnl_pct: 0.042,
  setup_id: 'spring',
  size: 25,
  msg: 'filled',
  market_id: 'market-abcdefghijklmnop',
  exit_reason_code: 'tp',
  timestamp_placed: 1700000000,
  timestamp_fill: 1700000001,
  expected_cost_bps: 5,
  realized_cost_bps: 6,
  gas_usd: 0.1,
  llm_usd: 0.01,
}

function _renderPanel(overrides: Partial<React.ComponentProps<typeof TradeHistoryPanel>> = {}) {
  const props: React.ComponentProps<typeof TradeHistoryPanel> = {
    selectedTimeframe: '1m',
    onSelectTimeframe: vi.fn(),
    btcData: _candles,
    tradeTab: 'log',
    onTradeTab: vi.fn(),
    tradeHistory: [_trade],
    tradesLoading: false,
    onSelectTrade: vi.fn(),
    ...overrides,
  }
  render(<TradeHistoryPanel {...props} />)
  return props
}

describe('TradeHistoryPanel', () => {
  it('fires onSelectTimeframe when a timeframe pill is clicked', () => {
    const onSelectTimeframe = vi.fn()
    _renderPanel({ onSelectTimeframe })
    fireEvent.click(screen.getByRole('button', { name: '5m' }))
    expect(onSelectTimeframe).toHaveBeenCalledWith('5m')
  })

  it('fires onTradeTab when the By Market pill is clicked', () => {
    const onTradeTab = vi.fn()
    _renderPanel({ onTradeTab })
    fireEvent.click(screen.getByRole('button', { name: /by market/i }))
    expect(onTradeTab).toHaveBeenCalledWith('byMarket')
  })

  it('renders the latest close price from btcData', () => {
    _renderPanel()
    expect(screen.getByText('$67,000')).toBeInTheDocument()
  })

  it('renders the loading copy when there are no candles', () => {
    _renderPanel({ btcData: [] })
    expect(screen.getByText('Loading...')).toBeInTheDocument()
  })

  it('renders a trade row and fires onSelectTrade when clicked', () => {
    const onSelectTrade = vi.fn()
    _renderPanel({ onSelectTrade })
    fireEvent.click(screen.getByText('spring'))
    expect(onSelectTrade).toHaveBeenCalledWith(_trade)
  })

  it('shows the today-count badge with the trade history length', () => {
    _renderPanel()
    expect(screen.getByText('1 TRADES TODAY')).toBeInTheDocument()
  })

  it('shows the empty-state row when there are no trades on the log tab', () => {
    _renderPanel({ tradeHistory: [] })
    expect(screen.getByText('No trades yet')).toBeInTheDocument()
  })

  it('shows the loading row when trades are loading on the log tab', () => {
    _renderPanel({ tradeHistory: [], tradesLoading: true })
    expect(screen.getByText('Loading trades...')).toBeInTheDocument()
  })

  it('renders the By Market tab content when tradeTab is byMarket', () => {
    _renderPanel({ tradeTab: 'byMarket' })
    expect(screen.getByTestId('by-market-stub')).toBeInTheDocument()
  })

  it('renders the By Setup tab content when tradeTab is bySetup', () => {
    _renderPanel({ tradeTab: 'bySetup' })
    expect(screen.getByTestId('by-setup-stub')).toBeInTheDocument()
  })
})
