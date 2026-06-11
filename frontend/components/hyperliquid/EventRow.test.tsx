import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { EventRow } from './EventRow'
import type { HLEventLogEntry } from '../../schemas/hyperliquid'

const entryEvent: HLEventLogEntry = {
  id: 'e1',
  timestamp: 1700000000000,
  symbol: 'BTC',
  kind: 'entry',
  level: 'success',
  title: 'LONG Entry',
  detail: '0.1000 @ 65000.00',
  status: 'trend_continuation',
  reasonCode: 'entry_signal_fill',
}

const exitEvent: HLEventLogEntry = {
  id: 'e2',
  timestamp: 1700001000000,
  symbol: 'BTC',
  kind: 'exit',
  level: 'success',
  title: 'LONG Exit',
  detail: '+0.40R · 0.1000 @ 65400.00',
  status: 'TRAILING',
  reasonCode: 'exit_take_profit',
}

describe('EventRow', () => {
  it('renders kind chip', () => {
    render(<EventRow event={entryEvent} />)
    // Badge chip has `title` attribute with the reason code
    expect(screen.getByTitle(/entry_signal_fill/i)).toBeInTheDocument()
  })

  it('renders title', () => {
    render(<EventRow event={entryEvent} />)
    expect(screen.getByText(/LONG Entry/i)).toBeInTheDocument()
  })

  it('renders detail text', () => {
    render(<EventRow event={entryEvent} />)
    expect(screen.getByText(/65000\.00/)).toBeInTheDocument()
  })

  it('renders exit kind chip for exit event', () => {
    render(<EventRow event={exitEvent} />)
    expect(screen.getByTitle(/exit_take_profit/i)).toBeInTheDocument()
  })
})
