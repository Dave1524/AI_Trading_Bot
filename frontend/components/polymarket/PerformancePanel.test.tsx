import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { PerformancePanel, aggregatePerformance, type PerfEntry } from './PerformancePanel'

const _entry: PerfEntry = { key: 'btc-above-70k', trades: 4, wins: 3, pnl: 0.085 }

describe('PerformancePanel', () => {
  it('renders the empty state when there are no entries', () => {
    render(<PerformancePanel entries={[]} paperMode={false} />)
    expect(screen.getByText('No trades yet')).toBeInTheDocument()
    expect(screen.getByText(/live stats available after first trades/i)).toBeInTheDocument()
  })

  it('shows the paper-mode tag in the empty state when paperMode is true', () => {
    render(<PerformancePanel entries={[]} paperMode={true} />)
    expect(screen.getByText('paper mode')).toBeInTheDocument()
  })

  it('omits the paper-mode tag when paperMode is false', () => {
    render(<PerformancePanel entries={[_entry]} paperMode={false} />)
    expect(screen.queryByText('paper mode')).not.toBeInTheDocument()
  })

  it('renders win rate and signed pnl for a populated entry', () => {
    render(<PerformancePanel entries={[_entry]} paperMode={false} />)
    expect(screen.getByText('btc-above-70k')).toBeInTheDocument()
    expect(screen.getByText('4 trades')).toBeInTheDocument()
    expect(screen.getByText('Win: 75%')).toBeInTheDocument()
    expect(screen.getByText('+8.50%')).toBeInTheDocument()
  })
})

describe('aggregatePerformance', () => {
  it('returns an empty array for no trades', () => {
    expect(aggregatePerformance([])).toEqual([])
  })

  it('groups trades by market_slug and counts wins', () => {
    const result = aggregatePerformance([
      { market_slug: 'a', outcome: 'win', pnl_pct: 0.05 },
      { market_slug: 'a', outcome: 'loss', pnl_pct: -0.02 },
      { market_slug: 'b', outcome: 'win', pnl_pct: 0.01 },
    ])
    const a = result.find((r) => r.key === 'a')
    expect(a).toMatchObject({ trades: 2, wins: 1 })
    expect(a?.pnl).toBeCloseTo(0.03)
  })

  it('falls back to market_id then "unknown" when slug is missing', () => {
    const result = aggregatePerformance([{ market_id: 'mid-1', outcome: 'win', pnl_pct: 0.1 }, { outcome: 'loss' }])
    expect(result.map((r) => r.key).sort()).toEqual(['mid-1', 'unknown'])
  })

  it('sorts groups by trade count descending', () => {
    const result = aggregatePerformance([
      { market_slug: 'few', outcome: 'win', pnl_pct: 0 },
      { market_slug: 'many', outcome: 'win', pnl_pct: 0 },
      { market_slug: 'many', outcome: 'loss', pnl_pct: 0 },
    ])
    expect(result[0].key).toBe('many')
  })
})
