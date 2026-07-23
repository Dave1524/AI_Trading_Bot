import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { DailyAnalysisCard } from './DailyAnalysisCard'
import type { HLDailyAnalysisResponse } from '../../schemas/hyperliquid'

function _analysis(overrides: Partial<HLDailyAnalysisResponse> = {}): HLDailyAnalysisResponse {
  return {
    date: '2026-06-12',
    timezone: 'Europe/Amsterdam',
    dayStartMs: 1,
    dayEndMs: 2,
    generatedAtMs: 3,
    summary: {
      netPnlUsd: 12.5, grossPnlUsd: 14.5, totalFeesUsd: 2.0, fundingUsd: 0,
      trades: 4, wins: 3, losses: 1, winRate: 0.75, source: 'estimated',
    },
    rMultiple: { count: 4, avg: 0.25, min: -1, max: 2, median: 0.3 },
    sharpe: 0.42,
    rMultipleNet: { count: 4, avg: 0.15, min: -1.1, max: 1.9, median: 0.2 },
    sharpeNet: 0.31,
    feeDragR: 0.1,
    avgHoldSec: 120,
    exitReasons: { target_hit: 3, stop_hit: 1 },
    stopBreakdown: { entryStop: 1, timeStop: 0, trailStop: 0, target: 3, reversal: 0, manual: 0, other: 0 },
    bySetup: [{ key: 'trend', trades: 4, netPnlUsd: 12.5, winRate: 0.75 }],
    bySymbol: [{ key: 'BTC', trades: 3, netPnlUsd: 10, winRate: 0.66 }],
    ...overrides,
  }
}

describe('DailyAnalysisCard', () => {
  it('shows a loading state', () => {
    render(<DailyAnalysisCard data={null} loading error={null} />)
    expect(screen.getByText('Loading…')).toBeInTheDocument()
  })

  it('shows an error state', () => {
    render(<DailyAnalysisCard data={null} loading={false} error="boom" />)
    expect(screen.getByText('boom')).toBeInTheDocument()
  })

  it('shows an empty state when there is no data', () => {
    render(<DailyAnalysisCard data={null} loading={false} error={null} />)
    expect(screen.getByText('No analysis yet.')).toBeInTheDocument()
  })

  it('leads with net: net PnL, net avg R headline + fee total', () => {
    render(<DailyAnalysisCard data={_analysis()} loading={false} error={null} />)
    expect(screen.getByText('+$12.50')).toBeInTheDocument() // net PnL
    expect(screen.getByText('75%')).toBeInTheDocument()
    expect(screen.getByText('Net Avg R')).toBeInTheDocument()
    expect(screen.getByText('+0.150R')).toBeInTheDocument() // net avg R headline
    expect(screen.getByText('$2.00')).toBeInTheDocument() // fee total
    expect(screen.getByText('BTC')).toBeInTheDocument()
  })

  it('shows the gross number explicitly labeled, never unlabeled', () => {
    render(<DailyAnalysisCard data={_analysis()} loading={false} error={null} />)
    expect(screen.getByText(/gross avg R/i)).toBeInTheDocument()
    expect(screen.getByText('+0.250R')).toBeInTheDocument() // gross value, under a "gross" label
    expect(screen.getByText(/fee drag/i)).toBeInTheDocument()
  })

  it('falls back to "net n/a" when a day has no net rows (pre-backfill)', () => {
    const data = _analysis({ rMultipleNet: null, sharpeNet: null, feeDragR: null })
    render(<DailyAnalysisCard data={data} loading={false} error={null} />)
    // Net headline degrades to an explicit marker, never a silent gross-as-net.
    expect(screen.getByText('net n/a')).toBeInTheDocument()
    // Gross remains visible and labeled.
    expect(screen.getByText('+0.250R')).toBeInTheDocument()
  })

  it('dashes the R metrics when no journal trades closed that day', () => {
    const data = _analysis({
      rMultiple: { count: 0, avg: 0, min: 0, max: 0, median: 0 },
      rMultipleNet: { count: 0, avg: 0, min: 0, max: 0, median: 0 },
      sharpeNet: null,
    })
    render(<DailyAnalysisCard data={data} loading={false} error={null} />)
    expect(screen.getByText('net n/a')).toBeInTheDocument() // Net Avg R
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(1) // Net Sharpe / Avg Hold
  })
})
