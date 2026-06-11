import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { TerminalDock } from './TerminalDock'
import type { HLEventLogEntry, HLPositionState } from '../../schemas/hyperliquid'

const position: HLPositionState = {
  symbol: 'BTC',
  side: 'long',
  size: 0.1,
  entryPrice: 64000,
  markPrice: 65000,
  unrealizedPnlUsd: 100,
  unrealizedPnlPct: 1.56,
  marginUsedUsd: 450,
  leverage: 1,
  lastUpdated: Date.now(),
  source: 'test',
}

const exitEvent: HLEventLogEntry = {
  id: 'e1',
  timestamp: 1700001000000,
  symbol: 'BTC',
  kind: 'exit',
  level: 'success',
  title: 'LONG Take profit',
  detail: '+0.80R',
  status: null,
  reasonCode: 'exit_take_profit',
}

const entryEvent: HLEventLogEntry = {
  id: 'e2',
  timestamp: 1700000000000,
  symbol: 'BTC',
  kind: 'entry',
  level: 'success',
  title: 'LONG Entry',
  detail: '0.1 @ 64000',
  status: null,
  reasonCode: 'entry_signal_fill',
}

describe('TerminalDock', () => {
  it('renders Positions tab by default', () => {
    render(
      <TerminalDock
        positionsBySymbol={{ BTC: position }}
        eventLog={[]}
        selectedSymbol="BTC"
        onSymbolSelect={vi.fn()}
        nowMs={Date.now()}
      />,
    )
    expect(screen.getByRole('button', { name: /positions/i })).toBeInTheDocument()
  })

  it('shows positions table on Positions tab', () => {
    render(
      <TerminalDock
        positionsBySymbol={{ BTC: position }}
        eventLog={[]}
        selectedSymbol="BTC"
        onSymbolSelect={vi.fn()}
        nowMs={Date.now()}
      />,
    )
    expect(screen.getByText('BTC')).toBeInTheDocument()
  })

  it('switches to Events tab', () => {
    render(
      <TerminalDock
        positionsBySymbol={{}}
        eventLog={[entryEvent]}
        selectedSymbol="BTC"
        onSymbolSelect={vi.fn()}
        nowMs={Date.now()}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /events/i }))
    expect(screen.getByText(/LONG Entry/i)).toBeInTheDocument()
  })

  it('switches to Decisions tab showing exit events', () => {
    render(
      <TerminalDock
        positionsBySymbol={{}}
        eventLog={[exitEvent, entryEvent]}
        selectedSymbol="BTC"
        onSymbolSelect={vi.fn()}
        nowMs={Date.now()}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /decisions/i }))
    expect(screen.getByText(/Take profit/i)).toBeInTheDocument()
  })

  it('calls onSymbolSelect when row is clicked in Positions tab', () => {
    const onSelect = vi.fn()
    render(
      <TerminalDock
        positionsBySymbol={{ BTC: position }}
        eventLog={[]}
        selectedSymbol="ETH"
        onSymbolSelect={onSelect}
        nowMs={Date.now()}
      />,
    )
    // First data row (index 1, after header row)
    const rows = screen.getAllByRole('row')
    const dataRow = rows.find((r) => r.getAttribute('aria-selected') !== null)!
    fireEvent.click(dataRow)
    expect(onSelect).toHaveBeenCalledWith('BTC')
  })

  it('shows empty state when Decisions tab has no exit events', () => {
    render(
      <TerminalDock
        positionsBySymbol={{}}
        eventLog={[entryEvent]}
        selectedSymbol="BTC"
        onSymbolSelect={vi.fn()}
        nowMs={Date.now()}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /decisions/i }))
    expect(screen.getByText(/no decisions/i)).toBeInTheDocument()
  })
})
