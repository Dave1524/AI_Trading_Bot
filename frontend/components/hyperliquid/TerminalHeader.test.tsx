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
})
