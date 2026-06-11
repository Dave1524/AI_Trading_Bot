import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { EntryReadinessCard } from './EntryReadinessCard'
import type { HLSignalSummary } from '../../schemas/hyperliquid'

const readySignal: HLSignalSummary = {
  setupId: 'hl_trend_continuation',
  side: 'long',
  confidence: 0.77,
  signalAgeSec: 12,
  feedLatencyMs: 80,
  riskState: 'ready',
  executionStatus: 'monitoring',
  regime: 'TRENDING',
  metrics: { spreadBps: 2.5, l2Imbalance: 0.2, riskUtilizationPct: 5, executionQueue: 0 },
  lastRejectReason: null,
  lastRejectConfidence: null,
  lastRejectTsMs: null,
}

const haltedSignal: HLSignalSummary = {
  ...readySignal,
  riskState: 'halted',
}

const rejectSignal: HLSignalSummary = {
  ...readySignal,
  lastRejectReason: 'no_trade_zone',
  lastRejectConfidence: 0.65,
  lastRejectTsMs: Date.now(),
}

describe('EntryReadinessCard', () => {
  it('shows regime', () => {
    render(<EntryReadinessCard signals={readySignal} />)
    expect(screen.getByText(/trending/i)).toBeInTheDocument()
  })

  it('shows last setup id when signal present', () => {
    render(<EntryReadinessCard signals={readySignal} />)
    expect(screen.getByText(/trend_continuation/i)).toBeInTheDocument()
  })

  it('shows ready badge when riskState is ready', () => {
    render(<EntryReadinessCard signals={readySignal} />)
    expect(screen.getByText(/ready/i)).toBeInTheDocument()
  })

  it('shows halted badge when riskState is halted', () => {
    render(<EntryReadinessCard signals={haltedSignal} />)
    expect(screen.getByText(/halted/i)).toBeInTheDocument()
  })

  it('shows last reject reason when present', () => {
    render(<EntryReadinessCard signals={rejectSignal} />)
    expect(screen.getByText(/no_trade_zone/i)).toBeInTheDocument()
  })

  it('renders gracefully with null signals', () => {
    const { container } = render(<EntryReadinessCard signals={null} />)
    expect(container.firstChild).not.toBeNull()
  })
})
