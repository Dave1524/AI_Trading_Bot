import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { MetricsPanel } from './MetricsPanel'

const _base = {
  botState: 'running' as const,
  winRate: 62.5,
  pnl: 42.1,
  tradesCount: 7,
  tradeSource: 'sqlite' as string | null,
  tradesLoading: false,
  diagnostics: { redis_key_count: 12, sqlite_total: 340, last_response: { count: 8, source: 'sqlite' } },
  diagnosticsLoading: false,
}

describe('MetricsPanel', () => {
  it('renders win rate, signed pnl, trade count and uppercased status', () => {
    render(<MetricsPanel {..._base} />)
    expect(screen.getByText('62.5%')).toBeInTheDocument()
    expect(screen.getByText('+$42.10')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
    expect(screen.getByText('RUNNING')).toBeInTheDocument()
  })

  it('shows the trade-log source line when a source is present', () => {
    render(<MetricsPanel {..._base} />)
    expect(screen.getByText('7 trades from sqlite')).toBeInTheDocument()
  })

  it('shows "No trades yet" when there are zero trades and no source', () => {
    render(<MetricsPanel {..._base} tradesCount={0} tradeSource={null} />)
    expect(screen.getByText('No trades yet')).toBeInTheDocument()
  })

  it('shows the trade-log loading copy while trades are loading', () => {
    render(<MetricsPanel {..._base} tradesLoading={true} />)
    expect(screen.getByText('Loading…')).toBeInTheDocument()
  })

  it('renders the diagnostics rows from the pipeline data', () => {
    render(<MetricsPanel {..._base} />)
    expect(screen.getByText('Redis: 12 keys')).toBeInTheDocument()
    expect(screen.getByText('SQLite: 340 rows')).toBeInTheDocument()
  })

  it('shows the diagnostics checking copy while loading with no data', () => {
    render(<MetricsPanel {..._base} diagnostics={null} diagnosticsLoading={true} />)
    expect(screen.getByText('Checking…')).toBeInTheDocument()
  })
})
