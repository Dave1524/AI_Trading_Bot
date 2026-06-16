import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { HyperliquidTerminalView } from './HyperliquidTerminalView'
import { resetHyperliquidStores } from '../stores/hyperliquid'

vi.mock('../hooks/useHLBootstrap', () => ({
  useHLBootstrap: vi.fn(() => ({ bootstrapping: false, refreshSnapshot: vi.fn() })),
}))
vi.mock('../hooks/useHLDailyPerformance', () => ({
  useHLDailyPerformance: vi.fn(() => ({
    data: null,
    loading: false,
    error: null,
    refresh: vi.fn(),
  })),
}))
vi.mock('../hooks/useHLDailyAnalysis', () => ({
  useHLDailyAnalysis: vi.fn(() => ({
    data: null,
    loading: false,
    error: null,
    refresh: vi.fn(),
  })),
}))
vi.mock('../hooks/useHLCandles', () => ({
  useHLCandles: vi.fn(() => ({ candles: [], candlesLoading: false, candlesError: null })),
}))
vi.mock('../hooks/useHLStream', () => ({ useHLStream: vi.fn() }))
vi.mock('../hooks/useFundingCountdown', () => ({ useFundingCountdown: () => '00:00' }))
vi.mock('../hooks/useOrderTicket', () => ({
  useOrderTicket: vi.fn(() => ({
    ticketState: { side: 'buy', orderType: 'market', size: '0.05', leverage: '3', limitPrice: '' },
    setTicketState: vi.fn(),
    ticketStatus: { kind: 'idle', message: 'Paper mode is active.' },
    submitOrder: vi.fn(),
  })),
}))
vi.mock('../hooks/useManualIntents', () => ({
  useManualIntents: vi.fn(() => ({
    handlers: {
      close: vi.fn(),
      closePartial: vi.fn(),
      stopBreakeven: vi.fn(),
      adjustStop: vi.fn(),
      adjustTarget: vi.fn(),
    },
    toast: null,
    pending: false,
    dismissToast: vi.fn(),
  })),
}))
vi.mock('../hooks/useHaltReset', () => ({
  useHaltReset: vi.fn(() => ({ resetState: 'idle', resetHalt: vi.fn() })),
}))
vi.mock('../hooks/useHLScorecard', () => ({
  useHLScorecard: vi.fn(() => ({ data: null, loading: false, error: null })),
}))
vi.mock('../hooks/useHLRiskContribution', () => ({
  useHLRiskContribution: vi.fn(() => ({ data: null, loading: false, error: null })),
}))
vi.mock('../hooks/useOrderCancel', () => ({
  useOrderCancel: vi.fn(() => ({ cancellingOrderId: null, cancelOrder: vi.fn() })),
}))
vi.mock('../components/hyperliquid/TradingViewTerminalChart', () => ({
  TradingViewTerminalChart: () => <div data-testid="chart-stub" />,
}))

describe('HyperliquidTerminalView', () => {
  beforeEach(() => {
    resetHyperliquidStores()
  })

  it('renders the headline section, panels and the chart stub', () => {
    render(<HyperliquidTerminalView />)
    expect(screen.getByRole('heading', { level: 1, name: /hyperliquid terminal/i })).toBeInTheDocument()
    // Core panels present in the new shell
    expect(screen.getByRole('heading', { name: 'Chart Context' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Entry Readiness' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Order Ticket' })).toBeInTheDocument()
    // M2.2 — strategy leaderboard present in the flat branch (no position)
    expect(screen.getByRole('heading', { name: /strategy leaderboard/i })).toBeInTheDocument()
    // Dock tabs
    expect(screen.getByRole('button', { name: /positions/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /events/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /decisions/i })).toBeInTheDocument()
    expect(screen.getByTestId('chart-stub')).toBeInTheDocument()
  })

  it('folds session stats into the header — the standalone ribbon row is gone', () => {
    render(<HyperliquidTerminalView />)
    // The wasteful Day-P&L / Session-Risk row was removed (overflow + dead-space fix)
    expect(screen.queryByTestId('portfolio-stats-ribbon')).not.toBeInTheDocument()
    // Session Risk now lives inline in the header (unique to it)
    expect(screen.getByText('Session Risk')).toBeInTheDocument()
  })

  it('M2.4 — SystemRibbon is absent when nominal (null-on-nominal contract preserved)', () => {
    render(<HyperliquidTerminalView />)
    // Stores are reset in beforeEach; systemStatus is null → SystemRibbon returns null
    expect(screen.queryByTestId('system-ribbon')).not.toBeInTheDocument()
  })

  it('does not perform any API calls (hooks are mocked)', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    render(<HyperliquidTerminalView />)
    expect(fetchSpy).not.toHaveBeenCalled()
  })
})
