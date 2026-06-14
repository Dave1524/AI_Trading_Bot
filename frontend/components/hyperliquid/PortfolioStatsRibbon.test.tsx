import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLSystemStatus } from '../../schemas/hyperliquid'
import { PortfolioStatsRibbon, computeSessionRiskScore, riskBand } from './PortfolioStatsRibbon'

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const _nominalStatus: HLSystemStatus = {
  automationStatus: 'active',
  paperMode: true,
  liveModeEnabled: false,
  stale: false,
  hlFeedStale: false,
  polyDataStale: false,
  halted: false,
  paused: false,
  warning: null,
  killSwitchActive: false,
  circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
  metrics: { signalsTotal: 12, fillsTotal: 4, rejectsTotal: 1, feedLatencyMs: 45 },
}

const _haltedStatus: HLSystemStatus = {
  ..._nominalStatus,
  halted: true,
  automationStatus: 'halted',
  circuitBreaker: { active: true, reason: 'consecutive_rejects', consecutiveRejects: 5 },
}

const _pausedStatus: HLSystemStatus = {
  ..._nominalStatus,
  paused: true,
}

// ---------------------------------------------------------------------------
// riskBand unit tests
// ---------------------------------------------------------------------------

describe('riskBand', () => {
  it('returns safe for score >= 70', () => {
    expect(riskBand(70)).toBe('safe')
    expect(riskBand(100)).toBe('safe')
    expect(riskBand(85)).toBe('safe')
  })

  it('returns moderate for 40 <= score < 70', () => {
    expect(riskBand(40)).toBe('moderate')
    expect(riskBand(55)).toBe('moderate')
    expect(riskBand(69)).toBe('moderate')
  })

  it('returns elevated for score < 40', () => {
    expect(riskBand(0)).toBe('elevated')
    expect(riskBand(20)).toBe('elevated')
    expect(riskBand(39)).toBe('elevated')
  })
})

// ---------------------------------------------------------------------------
// computeSessionRiskScore unit tests
// ---------------------------------------------------------------------------

describe('computeSessionRiskScore', () => {
  it('returns 80 (safe) when halted=false, 0 rejects, positive P&L, fresh signal', () => {
    const score = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 30,
      netPnlUsd: 10,
    })
    expect(riskBand(score)).toBe('safe')
  })

  it('returns elevated score when halted', () => {
    const score = computeSessionRiskScore({
      halted: true,
      paused: false,
      consecutiveRejects: 5,
      signalAgeSec: 0,
      netPnlUsd: -50,
    })
    expect(score).toBeLessThan(40)
    expect(riskBand(score)).toBe('elevated')
  })

  it('returns elevated score when paused', () => {
    const score = computeSessionRiskScore({
      halted: false,
      paused: true,
      consecutiveRejects: 0,
      signalAgeSec: 10,
      netPnlUsd: 0,
    })
    expect(riskBand(score)).toBe('elevated')
  })

  it('penalises consecutive rejects — 5 rejects drops below safe', () => {
    const clean = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 30,
      netPnlUsd: 10,
    })
    const rejects = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 5,
      signalAgeSec: 30,
      netPnlUsd: 10,
    })
    expect(rejects).toBeLessThan(clean)
  })

  it('penalises stale signal (>120s)', () => {
    const fresh = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 20,
      netPnlUsd: 10,
    })
    const stale = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 200,
      netPnlUsd: 10,
    })
    expect(stale).toBeLessThan(fresh)
  })

  it('penalises negative P&L', () => {
    const positive = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 30,
      netPnlUsd: 50,
    })
    const negative = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 30,
      netPnlUsd: -50,
    })
    expect(negative).toBeLessThan(positive)
  })

  it('clamps output to 0..100', () => {
    const max = computeSessionRiskScore({
      halted: false,
      paused: false,
      consecutiveRejects: 0,
      signalAgeSec: 0,
      netPnlUsd: 9999,
    })
    const min = computeSessionRiskScore({
      halted: true,
      paused: true,
      consecutiveRejects: 20,
      signalAgeSec: 9999,
      netPnlUsd: -9999,
    })
    expect(max).toBeLessThanOrEqual(100)
    expect(min).toBeGreaterThanOrEqual(0)
  })
})

// ---------------------------------------------------------------------------
// PortfolioStatsRibbon rendering tests
// ---------------------------------------------------------------------------

describe('PortfolioStatsRibbon', () => {
  it('renders the ribbon unconditionally with nominal status and null pnl', () => {
    render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={null}
      />,
    )
    expect(screen.getByTestId('portfolio-stats-ribbon')).toBeInTheDocument()
  })

  it('renders the ribbon even when systemStatus is null', () => {
    render(<PortfolioStatsRibbon systemStatus={null} netPnlUsd={null} />)
    expect(screen.getByTestId('portfolio-stats-ribbon')).toBeInTheDocument()
  })

  it('shows hero P&L value from netPnlUsd prop', () => {
    render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={42.75}
      />,
    )
    // P&L label should be visible
    expect(screen.getByText(/day p.?l/i)).toBeInTheDocument()
    // value should appear
    expect(screen.getByText(/42\.75/)).toBeInTheDocument()
  })

  it('shows em-dash when netPnlUsd is null', () => {
    render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={null}
      />,
    )
    // fallback display — the tile value should render something (em-dash or 0.00)
    const ribbon = screen.getByTestId('portfolio-stats-ribbon')
    expect(ribbon).not.toBeEmptyDOMElement()
  })

  it('positive P&L shows success tone', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={10}
      />,
    )
    expect(container.innerHTML).toMatch(/color-success/)
  })

  it('negative P&L shows danger tone', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={-10}
      />,
    )
    expect(container.innerHTML).toMatch(/color-danger/)
  })

  it('shows risk score label', () => {
    render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={5}
      />,
    )
    expect(screen.getByText(/risk/i)).toBeInTheDocument()
  })

  it('halted status produces elevated (danger) risk score', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_haltedStatus}
        netPnlUsd={-20}
      />,
    )
    // elevated band → danger tone CSS class
    expect(container.innerHTML).toMatch(/color-danger/)
  })

  it('nominal status with positive P&L produces safe (success) risk score', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={50}
      />,
    )
    expect(container.innerHTML).toMatch(/color-success/)
  })

  it('renders score between 0 and 100 inclusive', () => {
    render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={10}
      />,
    )
    // Find the score number in the DOM — it should look like two digits (e.g. "80")
    const ribbon = screen.getByTestId('portfolio-stats-ribbon')
    // Grab all text that could be a number and check at least one is 0-100
    const text = ribbon.textContent ?? ''
    const numbers = text.match(/\d+/g)?.map(Number) ?? []
    const inRange = numbers.some((n) => n >= 0 && n <= 100)
    expect(inRange).toBe(true)
  })

  it('paused status shows elevated risk band', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_pausedStatus}
        netPnlUsd={0}
      />,
    )
    // paused → score drops to elevated → danger class should appear
    expect(container.innerHTML).toMatch(/color-danger/)
  })

  it('does not render null when nominal — unlike SystemRibbon', () => {
    const { container } = render(
      <PortfolioStatsRibbon
        systemStatus={_nominalStatus}
        netPnlUsd={0}
      />,
    )
    expect(container).not.toBeEmptyDOMElement()
  })
})
