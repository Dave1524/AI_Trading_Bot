import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLSignalSummary, HLSystemStatus } from '../../schemas/hyperliquid'
import { SignalsMetricsPanel } from './SignalsMetricsPanel'

const _signals: HLSignalSummary = {
  setupId: 'breakout-1',
  side: 'buy',
  confidence: 0.7234,
  signalAgeSec: 12.4,
  feedLatencyMs: 80,
  riskState: 'ok',
  executionStatus: 'idle',
  regime: 'trend',
  metrics: {
    spreadBps: 5,
    l2Imbalance: 0.1,
    riskUtilizationPct: 23.4,
    executionQueue: 1,
  },
}

const _status: HLSystemStatus = {
  automationStatus: 'active',
  paperMode: true,
  liveModeEnabled: false,
  stale: false,
  halted: false,
  warning: null,
  killSwitchActive: false,
  circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
  metrics: { signalsTotal: 10, fillsTotal: 3, rejectsTotal: 1, feedLatencyMs: null },
}

describe('SignalsMetricsPanel', () => {
  it('renders setup id and percentage-formatted confidence', () => {
    render(<SignalsMetricsPanel signals={_signals} systemStatus={_status} />)
    expect(screen.getByText('breakout-1')).toBeInTheDocument()
    expect(screen.getByText('72.3%')).toBeInTheDocument()
  })

  it('renders "Active" for the circuit breaker when systemStatus says active', () => {
    render(
      <SignalsMetricsPanel
        signals={_signals}
        systemStatus={{
          ..._status,
          circuitBreaker: { active: true, reason: 'rejects', consecutiveRejects: 5 },
        }}
      />,
    )
    expect(screen.getByText('Active')).toBeInTheDocument()
  })

  it('renders "Ready" for the circuit breaker when inactive', () => {
    render(<SignalsMetricsPanel signals={_signals} systemStatus={_status} />)
    expect(screen.getByText('Ready')).toBeInTheDocument()
  })

  it('renders em-dash placeholders when signals is null', () => {
    render(<SignalsMetricsPanel signals={null} systemStatus={_status} />)
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(4)
  })

  it('shows the side badge label when signals has a side', () => {
    render(<SignalsMetricsPanel signals={_signals} systemStatus={_status} />)
    expect(screen.getByText('buy')).toBeInTheDocument()
  })

  it('shows neutral badge when signals.side is null', () => {
    render(
      <SignalsMetricsPanel
        signals={{ ..._signals, side: null }}
        systemStatus={_status}
      />,
    )
    expect(screen.getByText('neutral')).toBeInTheDocument()
  })
})
