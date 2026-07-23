import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { StrategyLeaderboardPanel, colorForStrategy } from './StrategyLeaderboardPanel'
import type { HLScorecardResponse } from '../../schemas/hyperliquid'

const _fixture: HLScorecardResponse = {
  rows: [
    {
      setup_id: 'hl_trend_continuation',
      regime: 'TRENDING',
      avg_risk_pct: 0.003,
      avg_risk_usd: 3.0,
      win_rate: 0.6,
      avg_win_R: 1.2,
      avg_loss_R: -0.7,
      rr_ratio: 1.71,
      avg_mae_R: -0.3,
      avg_mfe_R: 1.5,
      count: 10,
      equity_R: 3.5,
      avg_realized_R: 0.35,
      avg_net_realized_R: 0.23, // fee drag = 0.35 − 0.23 = 0.12
      sharpe: 1.4,
      sortino: 1.9,
      maxdd: 1.2,
      risk_score: 74.0,
    },
    {
      setup_id: 'hl_mean_reversion',
      regime: 'RANGE',
      avg_risk_pct: 0.002,
      avg_risk_usd: 2.0,
      win_rate: 0.4,
      avg_win_R: 1.0,
      avg_loss_R: -1.5,
      rr_ratio: 0.67,
      avg_mae_R: -0.8,
      avg_mfe_R: 1.2,
      count: 5,
      equity_R: -2.0,
      avg_realized_R: -0.4,
      sharpe: -0.5,
      sortino: 0.0,
      maxdd: 2.8,
      risk_score: 32.0,
    },
    {
      setup_id: 'hl_trend_continuation',
      regime: 'RANGE',
      avg_risk_pct: 0.003,
      avg_risk_usd: 3.0,
      win_rate: 0.5,
      avg_win_R: 0.9,
      avg_loss_R: -0.9,
      rr_ratio: 1.0,
      avg_mae_R: -0.4,
      avg_mfe_R: 0.8,
      count: 4,
      equity_R: 0.0,
      avg_realized_R: 0.0,
      sharpe: 0.0,
      sortino: 0.0,
      maxdd: 1.0,
      risk_score: 50.0,
    },
  ],
  total_trades: 19,
  since_ts: null,
  variant: 'live',
}

describe('StrategyLeaderboardPanel', () => {
  it('renders the leaderboard heading', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByRole('heading', { name: /strategy leaderboard/i })).toBeInTheDocument()
  })

  it('renders column headers RANK, EQUITY, RETURN%, SHARPE, MAXDD', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByText(/rank/i)).toBeInTheDocument()
    expect(screen.getByText(/equity/i)).toBeInTheDocument()
    expect(screen.getByText(/return%/i)).toBeInTheDocument()
    expect(screen.getByText(/sharpe/i)).toBeInTheDocument()
    expect(screen.getByText(/maxdd/i)).toBeInTheDocument()
  })

  it('renders one row per aggregated strategy', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    // 2 unique setup_ids: hl_trend_continuation + hl_mean_reversion
    expect(screen.getByText(/trend_continuation/i)).toBeInTheDocument()
    expect(screen.getByText(/mean_reversion/i)).toBeInTheDocument()
  })

  it('colorForStrategy is deterministic (same id = same colour)', () => {
    const a = colorForStrategy('hl_trend_continuation')
    const b = colorForStrategy('hl_trend_continuation')
    expect(a).toBe(b)
  })

  it('colorForStrategy returns distinct colours for different ids', () => {
    const a = colorForStrategy('hl_trend_continuation')
    const b = colorForStrategy('hl_mean_reversion')
    expect(a).not.toBe(b)
  })

  it('negative EQUITY row gets danger tone', () => {
    const { container } = render(
      <StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />,
    )
    // hl_mean_reversion has equity_R -2.0; look for the danger class in the cell
    expect(container.innerHTML).toMatch(/color-danger/)
  })

  it('wraps the wide table in a horizontal-scroll container so it never overflows the rail', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    const scroll = screen.getByTestId('leaderboard-scroll')
    expect(scroll).toHaveClass('overflow-x-auto')
    expect(scroll.querySelector('table')).not.toBeNull()
  })

  it('shows an empty state when rows is empty', () => {
    const empty: HLScorecardResponse = { rows: [], total_trades: 0, since_ts: null, variant: 'live' }
    render(<StrategyLeaderboardPanel data={empty} loading={false} error={null} />)
    expect(screen.getByText(/no strategies/i)).toBeInTheDocument()
  })

  it('shows a loading state when loading=true', () => {
    render(<StrategyLeaderboardPanel data={null} loading={true} error={null} />)
    expect(screen.getByText(/loading/i)).toBeInTheDocument()
  })

  it('shows an error message when error is set', () => {
    render(<StrategyLeaderboardPanel data={null} loading={false} error="fetch failed" />)
    expect(screen.getByText(/fetch failed/i)).toBeInTheDocument()
  })

  it('clicking SHARPE header reorders by sharpe (highest first)', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    const sharpeHeader = screen.getByRole('button', { name: /sharpe/i })
    fireEvent.click(sharpeHeader)
    // After sorting by SHARPE desc, trend_continuation (1.4) should appear before mean_reversion (-0.5)
    const rows = screen.getAllByRole('row')
    const rowTexts = rows.map((r) => r.textContent ?? '')
    const trendIdx = rowTexts.findIndex((t) => /trend_continuation/i.test(t))
    const mrIdx = rowTexts.findIndex((t) => /mean_reversion/i.test(t))
    expect(trendIdx).toBeGreaterThan(0)
    expect(trendIdx).toBeLessThan(mrIdx)
  })

  it('clicking EQUITY header reorders by equity (highest first)', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    const equityHeader = screen.getByRole('button', { name: /equity/i })
    fireEvent.click(equityHeader)
    const rows = screen.getAllByRole('row')
    const rowTexts = rows.map((r) => r.textContent ?? '')
    const trendIdx = rowTexts.findIndex((t) => /trend_continuation/i.test(t))
    const mrIdx = rowTexts.findIndex((t) => /mean_reversion/i.test(t))
    expect(trendIdx).toBeGreaterThan(0) // not the header row
    expect(trendIdx).toBeLessThan(mrIdx)
  })

  it('shows the 4-pillar columns (Win%, R:R, Risk%) alongside the Alpha Arena columns', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByText(/win%/i)).toBeInTheDocument()
    expect(screen.getByText(/r:r/i)).toBeInTheDocument()
    expect(screen.getByText(/risk%/i)).toBeInTheDocument()
  })

  it('labels the gross R columns and shows a per-strategy Fee R (net drag) column', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByText(/gross/i)).toBeInTheDocument() // gross columns labeled
    expect(screen.getByText('Fee R')).toBeInTheDocument() // net-of-fee drag column
    // trend_continuation: net only on the TRENDING cell → drag = 0.35 − 0.23 = 0.120R
    expect(screen.getByText('−0.120R')).toBeInTheDocument()
  })

  it('shows "n/a" Fee R for a strategy with no net rows yet (pre-backfill fail-safe)', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    // hl_mean_reversion carries no avg_net_realized_R → drag is n/a, never a false 0.
    expect(screen.getByText('n/a')).toBeInTheDocument()
  })

  it('renders a regime filter with All plus each regime present in the data', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByRole('button', { name: 'All' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'TRENDING' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'RANGE' })).toBeInTheDocument()
  })

  it('filtering by a regime shows only strategies active in that regime (edge by regime)', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByText(/mean_reversion/i)).toBeInTheDocument() // present under All
    fireEvent.click(screen.getByRole('button', { name: 'TRENDING' }))
    // mean_reversion only traded in RANGE -> absent under TRENDING; trend_continuation remains
    expect(screen.queryByText(/mean_reversion/i)).not.toBeInTheDocument()
    expect(screen.getByText(/trend_continuation/i)).toBeInTheDocument()
  })

  it('per-regime view shows that regime sample, not the cross-regime aggregate', () => {
    render(<StrategyLeaderboardPanel data={_fixture} loading={false} error={null} />)
    expect(screen.getByText('n=14')).toBeInTheDocument() // All: 10 TRENDING + 4 RANGE
    fireEvent.click(screen.getByRole('button', { name: 'TRENDING' }))
    expect(screen.getByText('n=10')).toBeInTheDocument() // TRENDING-only sample
    expect(screen.queryByText('n=14')).not.toBeInTheDocument()
  })
})
