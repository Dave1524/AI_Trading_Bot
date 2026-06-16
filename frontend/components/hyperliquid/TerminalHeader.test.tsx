import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLTopBarState } from '../../schemas/hyperliquid'
import { TerminalHeader } from './TerminalHeader'

const _topBar: HLTopBarState = {
  symbol: 'BTC',
  price: 65000,
  oraclePrice: 65010,
  change24hPct: 1.5,
  change24hUsd: 950,
  high24h: 66000,
  low24h: 64000,
  volume24h: 1_200_000_000,
  openInterest: 3_400_000_000,
  fundingRate: 0.0001,
  mode: 'paper',
  automationStatus: 'active',
}

function _renderHeader(overrides: Partial<React.ComponentProps<typeof TerminalHeader>> = {}) {
  const props: React.ComponentProps<typeof TerminalHeader> = {
    topBar: _topBar,
    selectedSymbol: 'BTC',
    symbols: ['BTC', 'ETH'],
    onSymbolChange: vi.fn(),
    liveMode: false,
    automationStatus: 'active',
    connection: 'live',
    fundingCountdown: '12:34',
    dayPnlUsd: 42.75,
    sessionHealth: { score: 80, band: 'safe' },
    ...overrides,
  }
  render(<TerminalHeader {...props} />)
  return props
}

describe('TerminalHeader', () => {
  it('renders the selected symbol in the select element', () => {
    _renderHeader()
    expect(screen.getByLabelText('Symbol')).toHaveValue('BTC')
  })

  it('fires onSymbolChange with the chosen symbol', () => {
    const onSymbolChange = vi.fn()
    _renderHeader({ onSymbolChange })
    fireEvent.change(screen.getByLabelText('Symbol'), { target: { value: 'ETH' } })
    expect(onSymbolChange).toHaveBeenCalledWith('ETH')
  })

  it('shows the Paper badge when liveMode=false', () => {
    _renderHeader({ liveMode: false })
    expect(screen.getByText('Paper')).toBeInTheDocument()
  })

  it('shows the Live badge when liveMode=true', () => {
    _renderHeader({ liveMode: true })
    expect(screen.getByText('Live')).toBeInTheDocument()
  })

  it('shows Realtime when connection is live', () => {
    _renderHeader({ connection: 'live' })
    expect(screen.getByText('Realtime')).toBeInTheDocument()
  })

  it('shows the raw connection label when not live', () => {
    _renderHeader({ connection: 'reconnecting' })
    expect(screen.getByText('reconnecting')).toBeInTheDocument()
  })

  it('shows the funding countdown in the Funding label', () => {
    _renderHeader({ fundingCountdown: '03:42' })
    expect(screen.getByText('Funding 03:42')).toBeInTheDocument()
  })

  it('renders Day P&L from dayPnlUsd', () => {
    _renderHeader({ dayPnlUsd: 42.75 })
    expect(screen.getByText(/day p.?l/i)).toBeInTheDocument()
    expect(screen.getByText('+$42.75')).toBeInTheDocument()
  })

  it('shows the success tone for a positive Day P&L', () => {
    _renderHeader({ dayPnlUsd: 10 })
    expect(screen.getByText('+$10.00').className).toMatch(/color-success/)
  })

  it('shows the danger tone for a negative Day P&L', () => {
    _renderHeader({ dayPnlUsd: -10 })
    expect(screen.getByText('$-10.00').className).toMatch(/color-danger/)
  })

  it('renders the Session Risk score with its band', () => {
    _renderHeader({ sessionHealth: { score: 80, band: 'safe' } })
    expect(screen.getByText('Session Risk')).toBeInTheDocument()
    expect(screen.getByText('80')).toBeInTheDocument()
    expect(screen.getByText('safe')).toBeInTheDocument()
  })

  it('tones the Session Risk score by band — elevated is danger', () => {
    _renderHeader({ sessionHealth: { score: 20, band: 'elevated' } })
    expect(screen.getByText('20').className).toMatch(/color-danger/)
    expect(screen.getByText('elevated')).toBeInTheDocument()
  })

  it('degrades Day P&L and Session Risk to an em-dash on null input', () => {
    _renderHeader({ dayPnlUsd: null, sessionHealth: null })
    expect(screen.getByText(/day p.?l/i).parentElement).toHaveTextContent('—')
    expect(screen.getByText('Session Risk').parentElement).toHaveTextContent('—')
  })
})
