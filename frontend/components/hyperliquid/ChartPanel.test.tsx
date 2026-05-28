import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLMarketSnapshot } from '../../schemas/hyperliquid'
import { ChartPanel } from './ChartPanel'

vi.mock('./TradingViewTerminalChart', () => ({
  TradingViewTerminalChart: () => <div data-testid="chart-stub" />,
}))

const _market: HLMarketSnapshot = {
  symbol: 'BTC',
  lastPrice: 65000,
  spreadBps: 4.2,
  l2Imbalance: 0.123,
  vwap1m: 64900,
  ema20: 65100,
  ema50: 64800,
  updatedTs: 1,
}

function _renderPanel(overrides: Partial<React.ComponentProps<typeof ChartPanel>> = {}) {
  const props: React.ComponentProps<typeof ChartPanel> = {
    selectedSymbol: 'BTC',
    selectedTimeframe: '5m',
    onSelectTimeframe: vi.fn(),
    candles: [],
    candlesLoading: false,
    candlesError: null,
    market: _market,
    chartMarkers: [],
    ...overrides,
  }
  render(<ChartPanel {...props} />)
  return props
}

describe('ChartPanel', () => {
  it('fires onSelectTimeframe when a timeframe button is clicked', () => {
    const onSelectTimeframe = vi.fn()
    _renderPanel({ onSelectTimeframe })
    fireEvent.click(screen.getByRole('button', { name: '15m' }))
    expect(onSelectTimeframe).toHaveBeenCalledWith('15m')
  })

  it('renders the four micro stat tiles with market values', () => {
    _renderPanel()
    expect(screen.getByText('4.20 bps')).toBeInTheDocument()
    expect(screen.getByText('$64,900.00')).toBeInTheDocument()
    expect(screen.getByText('$65,100.00')).toBeInTheDocument()
    expect(screen.getByText('0.123')).toBeInTheDocument()
  })

  it('falls back to em-dash when market values are missing', () => {
    _renderPanel({ market: null })
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(4)
  })
})
