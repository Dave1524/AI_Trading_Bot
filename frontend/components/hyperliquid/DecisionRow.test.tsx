import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DecisionRow } from './DecisionRow'
import type { HLEventLogEntry } from '../../schemas/hyperliquid'

const exitDecision: HLEventLogEntry = {
  id: 'd1',
  timestamp: 1700001000000,
  symbol: 'ETH',
  kind: 'exit',
  level: 'success',
  title: 'LONG Take profit',
  detail: '+0.80R · 0.1000 @ 65800.00',
  status: 'TRAILING',
  reasonCode: 'exit_take_profit',
}

const manualExit: HLEventLogEntry = {
  id: 'd2',
  timestamp: 1700002000000,
  symbol: 'ETH',
  kind: 'exit',
  level: 'info',
  title: 'LONG Manual close',
  detail: '+0.20R · 0.1000 @ 65200.00',
  status: null,
  reasonCode: 'exit_manual',
}

describe('DecisionRow', () => {
  it('renders reason code chip', () => {
    render(<DecisionRow event={exitDecision} />)
    expect(screen.getByTitle(/exit_take_profit/i)).toBeInTheDocument()
  })

  it('renders title', () => {
    render(<DecisionRow event={exitDecision} />)
    expect(screen.getByText(/Take profit/i)).toBeInTheDocument()
  })

  it('renders R-multiple from detail', () => {
    render(<DecisionRow event={exitDecision} />)
    expect(screen.getByText(/0\.80R/)).toBeInTheDocument()
  })

  it('renders manual exit without reason code gracefully', () => {
    render(<DecisionRow event={manualExit} />)
    expect(screen.getByText(/Manual close/i)).toBeInTheDocument()
  })
})
