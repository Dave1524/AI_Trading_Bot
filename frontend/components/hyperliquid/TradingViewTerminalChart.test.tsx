import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLCandle, HLChartMarker } from '../../schemas/hyperliquid'
import { TradingViewTerminalChart } from './TradingViewTerminalChart'

// Mock lightweight-charts since jsdom has no canvas.
// Expose applyOptions spy via vi.hoisted so tests can assert price-scale resets.
const { mockPriceScaleApplyOptions } = vi.hoisted(() => {
  const mockPriceScaleApplyOptions = vi.fn()
  return { mockPriceScaleApplyOptions }
})

vi.mock('lightweight-charts', () => {
  const mockSeries = {
    setData: vi.fn(),
    priceScale: () => ({ applyOptions: mockPriceScaleApplyOptions }),
  }
  const mockSeriesMarkers = { setMarkers: vi.fn() }
  const mockWatermark = { detach: vi.fn() }
  const mockTimeScale = { fitContent: vi.fn() }
  const mockChart = {
    addSeries: vi.fn(() => mockSeries),
    applyOptions: vi.fn(),
    timeScale: () => mockTimeScale,
    panes: () => [{}],
    remove: vi.fn(),
  }
  return {
    createChart: vi.fn(() => mockChart),
    createSeriesMarkers: vi.fn(() => mockSeriesMarkers),
    createTextWatermark: vi.fn(() => mockWatermark),
    CandlestickSeries: 'CandlestickSeries',
    HistogramSeries: 'HistogramSeries',
    ColorType: { Solid: 'solid' },
    CrosshairMode: { Normal: 0 },
    TickMarkType: { Year: 0, Month: 1, DayOfMonth: 2, Time: 3, TimeWithSeconds: 4 },
  }
})

const sampleCandles: HLCandle[] = [
  { time: 1710000000000, open: 100, high: 105, low: 98, close: 103, volume: 500 },
  { time: 1710000060000, open: 103, high: 108, low: 101, close: 106, volume: 600 },
  { time: 1710000120000, open: 106, high: 110, low: 104, close: 109, volume: 450 },
]

const sampleMarkers: HLChartMarker[] = [
  { id: 'm1', time: 1710000060000, label: 'BUY', text: 'Long entry', color: '#10b981' },
]

describe('TradingViewTerminalChart', () => {
  it('renders chart container with candle data', () => {
    render(
      <TradingViewTerminalChart
        symbol="BTC"
        timeframe="5m"
        candles={sampleCandles}
        markers={[]}
      />,
    )
    expect(screen.getByTestId('chart-container')).toBeInTheDocument()
    expect(screen.getByText('BTC Perp')).toBeInTheDocument()
    expect(screen.getByText(/3 candles/)).toBeInTheDocument()
  })

  it('renders loading state', () => {
    render(
      <TradingViewTerminalChart
        symbol="ETH"
        timeframe="1m"
        candles={[]}
        markers={[]}
        loading={true}
      />,
    )
    expect(screen.getByTestId('chart-loading')).toBeInTheDocument()
    expect(screen.getByText('Loading candles...')).toBeInTheDocument()
  })

  it('renders error state', () => {
    render(
      <TradingViewTerminalChart
        symbol="BTC"
        timeframe="15m"
        candles={[]}
        markers={[]}
        error="Server returned 500"
      />,
    )
    expect(screen.getByTestId('chart-error')).toBeInTheDocument()
    expect(screen.getByText('Failed to load chart')).toBeInTheDocument()
    expect(screen.getByText('Server returned 500')).toBeInTheDocument()
  })

  it('renders empty state when no candles and not loading', () => {
    render(
      <TradingViewTerminalChart
        symbol="BTC"
        timeframe="1h"
        candles={[]}
        markers={[]}
      />,
    )
    expect(screen.getByTestId('chart-empty')).toBeInTheDocument()
    expect(screen.getByText('No candle data available')).toBeInTheDocument()
  })

  it('renders markers in the footer when present', () => {
    render(
      <TradingViewTerminalChart
        symbol="BTC"
        timeframe="5m"
        candles={sampleCandles}
        markers={sampleMarkers}
      />,
    )
    expect(screen.getByText(/BUY: Long entry/)).toBeInTheDocument()
  })

  it('does not reference /tradingview/charting_library/', () => {
    const { container } = render(
      <TradingViewTerminalChart
        symbol="BTC"
        timeframe="5m"
        candles={sampleCandles}
        markers={[]}
      />,
    )
    expect(container.innerHTML).not.toContain('/tradingview/charting_library/')
    expect(container.innerHTML).not.toContain('charting_library.js')
  })

  it('resets price-scale auto-fit when switching symbols so ETH Y axis does not stay at BTC range', () => {
    const { rerender } = render(
      <TradingViewTerminalChart symbol="BTC" timeframe="5m" candles={sampleCandles} markers={[]} />,
    )
    const callsBefore = mockPriceScaleApplyOptions.mock.calls.length

    const ethCandles: HLCandle[] = [
      { time: 1710000000000, open: 3000, high: 3100, low: 2950, close: 3050, volume: 200 },
    ]
    rerender(
      <TradingViewTerminalChart symbol="ETH" timeframe="5m" candles={ethCandles} markers={[]} />,
    )

    const autoScaleCalls = mockPriceScaleApplyOptions.mock.calls
      .slice(callsBefore)
      .filter((args) => args[0]?.autoScale === true)
    expect(autoScaleCalls.length).toBeGreaterThan(0)
  })
})
