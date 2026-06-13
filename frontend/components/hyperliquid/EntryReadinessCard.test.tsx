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

// M2.3-UI: signal fixture with entry conditions (all met on a fired signal)
const signalWithConditions: HLSignalSummary = {
  ...readySignal,
  entryConditions: [
    { name: 'is_trend', computed: 1, target: 1, met: true },
    { name: 'l2_imbalance', computed: 0.18, target: 0.1, met: true },
  ],
}

// Signal with a failing condition (met=false) — possible once near-miss follows up
const signalWithFailingCondition: HLSignalSummary = {
  ...readySignal,
  entryConditions: [
    { name: 'is_range', computed: 0, target: 1, met: false },
    { name: 'realized_vol_bps', computed: 45.2, target: 50, met: true },
  ],
}

// Signal with empty entryConditions array — should render no checklist section
const signalWithEmptyConditions: HLSignalSummary = {
  ...readySignal,
  entryConditions: [],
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

  // -------------------------------------------------------------------------
  // M2.3-UI: entryConditions checklist
  // -------------------------------------------------------------------------

  it('M2.3-UI: renders condition rows when entryConditions is present', () => {
    render(<EntryReadinessCard signals={signalWithConditions} />)
    expect(screen.getByText(/is_trend/i)).toBeInTheDocument()
    expect(screen.getByText(/l2_imbalance/i)).toBeInTheDocument()
  })

  it('M2.3-UI: shows computed value for each condition', () => {
    render(<EntryReadinessCard signals={signalWithConditions} />)
    // computed=0.18 should appear formatted
    expect(screen.getByText(/0\.18/)).toBeInTheDocument()
  })

  it('M2.3-UI: shows target threshold for each condition', () => {
    render(<EntryReadinessCard signals={signalWithConditions} />)
    // target=0.1 for l2_imbalance displayed as "/ 0.10" (formatted to 2dp)
    // Use getAllByText since there may be multiple partial matches
    const matches = screen.queryAllByText(/0\.10/)
    expect(matches.length).toBeGreaterThan(0)
  })

  it('M2.3-UI: met=true condition shows a check icon (aria-label or text indicator)', () => {
    render(<EntryReadinessCard signals={signalWithConditions} />)
    // check icon has aria-label "met" or the container has a data-met attribute
    const metIndicators = screen.queryAllByTitle('met')
    const metAria = screen.queryAllByLabelText('met')
    const metData = document.querySelectorAll('[data-met="true"]')
    expect(metIndicators.length + metAria.length + metData.length).toBeGreaterThan(0)
  })

  it('M2.3-UI: met=false condition shows an unmet icon indicator', () => {
    render(<EntryReadinessCard signals={signalWithFailingCondition} />)
    const unmetIndicators = screen.queryAllByTitle('unmet')
    const unmetAria = screen.queryAllByLabelText('unmet')
    const unmetData = document.querySelectorAll('[data-met="false"]')
    expect(unmetIndicators.length + unmetAria.length + unmetData.length).toBeGreaterThan(0)
  })

  it('M2.3-UI: renders the entry conditions section heading', () => {
    render(<EntryReadinessCard signals={signalWithConditions} />)
    expect(screen.getByText(/entry conditions/i)).toBeInTheDocument()
  })

  it('M2.3-UI: empty entryConditions renders no condition section', () => {
    render(<EntryReadinessCard signals={signalWithEmptyConditions} />)
    expect(screen.queryByText(/entry conditions/i)).not.toBeInTheDocument()
  })

  it('M2.3-UI: signal without entryConditions (null/undefined) renders unchanged — no conditions section', () => {
    render(<EntryReadinessCard signals={readySignal} />)
    expect(screen.queryByText(/entry conditions/i)).not.toBeInTheDocument()
  })

  it('M2.3-UI: null signals prop renders without conditions section', () => {
    render(<EntryReadinessCard signals={null} />)
    expect(screen.queryByText(/entry conditions/i)).not.toBeInTheDocument()
  })
})
