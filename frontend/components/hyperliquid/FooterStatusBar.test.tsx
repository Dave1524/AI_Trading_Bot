import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { FooterStatusBar } from './FooterStatusBar'
import type { HLAccountState, HLPositionState, HLMarketSnapshot } from '../../schemas/hyperliquid'

const account: HLAccountState = {
  symbol: 'BTC',
  paperMode: true,
  liveModeEnabled: false,
  equityUsd: 10_250,
  availableUsd: 9_800,
  marginUsedUsd: 450,
  unrealizedPnlUsd: 150,
  realizedPnlUsd: 100,
  openPositionCount: 1,
  killSwitchActive: false,
  automationStatus: 'active',
}

const market: HLMarketSnapshot = {
  symbol: 'BTC',
  lastPrice: 65000,
  spreadBps: 3.5,
  l2Imbalance: 0.2,
  vwap1m: 64900,
  ema20: 64800,
  ema50: 64500,
  updatedTs: Date.now(),
}

const position: HLPositionState = {
  symbol: 'BTC',
  side: 'long',
  size: 0.1,
  entryPrice: 64000,
  markPrice: 65000,
  unrealizedPnlUsd: 150,
  unrealizedPnlPct: 1.56,
  marginUsedUsd: 450,
  leverage: 1,
  lastUpdated: Date.now(),
  source: 'test',
  rMultiple: 0.4,
  rDistance: 250,
}

describe('FooterStatusBar', () => {
  it('shows equity from account', () => {
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{ BTC: position }}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    expect(screen.getByText(/10,250/)).toBeInTheDocument()
  })

  it('shows spread chip from market', () => {
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{}}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    expect(screen.getByText(/3\.5/)).toBeInTheDocument()
  })

  it('shows a PositionPill for each open position', () => {
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{ BTC: position }}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: /switch to BTC/i })).toBeInTheDocument()
  })

  it('calls onSymbolSelect when a pill is clicked', () => {
    const onSelect = vi.fn()
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{ BTC: position }}
        selectedSymbol="ETH"
        connection="live"
        onSymbolSelect={onSelect}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /switch to BTC/i }))
    expect(onSelect).toHaveBeenCalledWith('BTC')
  })

  it('shows day realized pnl', () => {
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{}}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    expect(screen.getByText('DAY PNL')).toBeInTheDocument()
    expect(screen.getByText('+$100')).toBeInTheDocument()
  })

  it('opens daily performance when day pnl is clicked', () => {
    const onDayPnlClick = vi.fn()
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{}}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={onDayPnlClick}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /open daily performance/i }))
    expect(onDayPnlClick).toHaveBeenCalled()
  })

  it('shows portfolio heat derived from positions', () => {
    render(
      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={{ BTC: position }}
        selectedSymbol="BTC"
        connection="live"
        onSymbolSelect={vi.fn()}
        dayPnlUsd={100}
        onDayPnlClick={vi.fn()}
      />,
    )
    expect(screen.getByText(/heat/i)).toBeInTheDocument()
  })
})
