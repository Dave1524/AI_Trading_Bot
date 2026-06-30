import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { EntryReadinessCard } from './EntryReadinessCard'
import type { HLReadinessState, HLSignalSummary } from '../../schemas/hyperliquid'

function signal(overrides: Partial<HLSignalSummary> = {}): HLSignalSummary {
  return {
    setupId: 'hl_ewmac',
    side: 'long',
    confidence: 0.65,
    signalAgeSec: 12,
    feedLatencyMs: 80,
    riskState: 'ready',
    executionStatus: 'monitoring',
    regime: 'TRENDING',
    metrics: { spreadBps: 2.5, l2Imbalance: 0.2, riskUtilizationPct: 5, executionQueue: 0 },
    lastRejectReason: null,
    lastRejectConfidence: null,
    lastRejectTsMs: null,
    entryConditions: [{ name: 'is_trend', computed: 1, target: 1, met: true }],
    readinessState: 'armed',
    activeSetups: ['hl_ewmac', 'hl_v_reversal'],
    regimeConfidence: 1.0,
    confidenceIsStub: true,
    ...overrides,
  }
}

const STATE_LABEL: Record<HLReadinessState, string> = {
  feed_stale: 'Feed stale',
  halted: 'Halted',
  paused: 'Paused',
  in_position: 'In position',
  warming_up: 'Warming up',
  armed: 'Armed',
  blocked: 'Blocked',
  suppressed: 'Suppressed',
  watching: 'Watching',
}

describe('EntryReadinessCard — per-state badge', () => {
  it.each(Object.entries(STATE_LABEL))(
    'renders the %s badge label',
    (state, label) => {
      render(<EntryReadinessCard signals={signal({ readinessState: state as HLReadinessState })} />)
      expect(screen.getByText(label)).toBeInTheDocument()
    },
  )

  it('defaults to Watching when signals is null', () => {
    render(<EntryReadinessCard signals={null} />)
    expect(screen.getByText('Watching')).toBeInTheDocument()
  })

  it('renders gracefully with null signals', () => {
    const { container } = render(<EntryReadinessCard signals={null} />)
    expect(container.firstChild).not.toBeNull()
  })
})

describe('EntryReadinessCard — never shows success over a stale/suppressed signal', () => {
  it('suppressed does NOT render the success Armed label', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'suppressed' })} />)
    expect(screen.queryByText('Armed')).not.toBeInTheDocument()
    expect(screen.getByText('Suppressed')).toBeInTheDocument()
  })

  it('feed_stale does NOT render the success Armed label', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'feed_stale' })} />)
    expect(screen.queryByText('Armed')).not.toBeInTheDocument()
    expect(screen.getByText('Feed stale')).toBeInTheDocument()
  })
})

describe('EntryReadinessCard — flat-branch rows', () => {
  it.each<HLReadinessState>(['warming_up', 'armed', 'blocked', 'suppressed', 'watching'])(
    'shows Regime and Active now in the %s state',
    (state) => {
      render(<EntryReadinessCard signals={signal({ readinessState: state })} />)
      expect(screen.getByText('Regime')).toBeInTheDocument()
      expect(screen.getByText('Active now')).toBeInTheDocument()
      expect(screen.getByText('TRENDING')).toBeInTheDocument()
      expect(screen.getByText('hl_ewmac, hl_v_reversal')).toBeInTheDocument()
    },
  )

  it('armed shows setup, side, signal age and the conditions checklist', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'armed' })} />)
    expect(screen.getByText('Setup')).toBeInTheDocument()
    expect(screen.getByText('Side')).toBeInTheDocument()
    expect(screen.getByText('Signal age')).toBeInTheDocument()
    expect(screen.getByText(/entry conditions/i)).toBeInTheDocument()
    expect(screen.getByText('is_trend')).toBeInTheDocument()
  })

  it('suppressed shows last-fired age and the held-not-retraded note', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'suppressed' })} />)
    expect(screen.getByText('Last fired')).toBeInTheDocument()
    expect(screen.getByText(/held, not retraded/i)).toBeInTheDocument()
  })

  it('blocked surfaces the last reject reason', () => {
    render(
      <EntryReadinessCard
        signals={signal({ readinessState: 'blocked', lastRejectReason: 'no_trade_zone' })}
      />,
    )
    expect(screen.getByText(/no_trade_zone/i)).toBeInTheDocument()
  })

  it('in_position defers to the position panel and shows no signal headline', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'in_position' })} />)
    expect(screen.getByText(/position panel/i)).toBeInTheDocument()
    expect(screen.queryByText('Setup')).not.toBeInTheDocument()
  })
})

describe('EntryReadinessCard — confidence stub marker', () => {
  it('marks the stub confidence with (stub)', () => {
    render(<EntryReadinessCard signals={signal({ readinessState: 'armed', confidenceIsStub: true })} />)
    expect(screen.getByText(/\(stub\)/)).toBeInTheDocument()
  })

  it('renders a real confidence without the (stub) marker', () => {
    render(
      <EntryReadinessCard
        signals={signal({ readinessState: 'armed', confidence: 0.77, confidenceIsStub: false })}
      />,
    )
    expect(screen.getByText('77%')).toBeInTheDocument()
    expect(screen.queryByText(/\(stub\)/)).not.toBeInTheDocument()
  })
})
