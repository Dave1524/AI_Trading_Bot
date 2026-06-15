import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { RiskContributionPanel } from './RiskContributionPanel'
import type { HLRiskContributionResponse } from '../../schemas/hyperliquid'

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

const _row = (overrides: Partial<HLRiskContributionResponse['rows'][number]> = {}) => ({
  setup_id: 'BTC',
  family: 'unknown',
  weight: 1.0,
  volatility_R: 0.42,
  risk_pct: 0.003,
  var_usd: 12.6,
  concentration_pct: 65.0,
  liq_dist_pct: 3.92,
  ...overrides,
})

const _ethRow = () => ({
  setup_id: 'ETH',
  family: 'mean_reversion',
  weight: 0.8,
  volatility_R: 0.31,
  risk_pct: 0.002,
  var_usd: 6.2,
  concentration_pct: 35.0,
  liq_dist_pct: 12.5,
})

function _response(overrides: Partial<HLRiskContributionResponse> = {}): HLRiskContributionResponse {
  return {
    rows: [_row()],
    portfolio_var_usd: 12.6,
    total_open_notional_usd: 5_100.0,
    as_of_ts: 1_718_000_000_000,
    variant: 'live',
    ...overrides,
  }
}

// ---------------------------------------------------------------------------
// Loading / error / empty states
// ---------------------------------------------------------------------------

describe('RiskContributionPanel', () => {
  it('shows a loading state', () => {
    render(<RiskContributionPanel data={null} loading error={null} />)
    expect(screen.getByText('Loading…')).toBeInTheDocument()
  })

  it('shows an error state', () => {
    render(<RiskContributionPanel data={null} loading={false} error="fetch failed" />)
    expect(screen.getByText('fetch failed')).toBeInTheDocument()
  })

  it('shows empty state when rows is empty', () => {
    render(<RiskContributionPanel data={_response({ rows: [] })} loading={false} error={null} />)
    expect(screen.getByText(/no open positions/i)).toBeInTheDocument()
  })

  it('shows empty state when data is null and not loading', () => {
    render(<RiskContributionPanel data={null} loading={false} error={null} />)
    expect(screen.getByText(/no open positions/i)).toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // Column headers
  // ---------------------------------------------------------------------------

  it('renders column headers: Strategy, Weight, Vol R, Risk%, VaR$, Conc%, LIQ DIST', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.getByText(/strategy/i)).toBeInTheDocument()
    expect(screen.getByText(/weight/i)).toBeInTheDocument()
    expect(screen.getByText(/vol r/i)).toBeInTheDocument()
    expect(screen.getByText(/risk%/i)).toBeInTheDocument()
    expect(screen.getByText(/var\$/i)).toBeInTheDocument()
    expect(screen.getByText(/conc%/i)).toBeInTheDocument()
    expect(screen.getByText(/liq dist/i)).toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // Row rendering
  // ---------------------------------------------------------------------------

  it('renders one row per position', () => {
    const data = _response({ rows: [_row(), _ethRow()], portfolio_var_usd: 18.8, total_open_notional_usd: 8200 })
    render(<RiskContributionPanel data={data} loading={false} error={null} />)
    expect(screen.getByText('BTC')).toBeInTheDocument()
    expect(screen.getByText('ETH')).toBeInTheDocument()
  })

  it('renders setup_id in the strategy column', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.getByText('BTC')).toBeInTheDocument()
  })

  it('shows family tag when family is not "unknown"', () => {
    const data = _response({ rows: [_ethRow()] })
    render(<RiskContributionPanel data={data} loading={false} error={null} />)
    expect(screen.getByText('[mean_reversion]')).toBeInTheDocument()
  })

  it('does not show family tag when family is "unknown"', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.queryByText(/\[unknown\]/)).not.toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // LIQ DIST gauge — reflects proximity via conditional class
  // ---------------------------------------------------------------------------

  it('LIQ DIST gauge shows danger class when liq_dist_pct < 5', () => {
    // liq_dist_pct = 3.92 → danger
    const { container } = render(
      <RiskContributionPanel data={_response()} loading={false} error={null} />,
    )
    // The bar div carries data-liq-dist-pct for test inspection
    const bar = container.querySelector('[data-liq-dist-pct="3.92"]')
    expect(bar).toBeTruthy()
    expect(bar?.className).toMatch(/danger/)
  })

  it('LIQ DIST gauge shows success class when liq_dist_pct >= 15', () => {
    const data = _response({ rows: [_row({ liq_dist_pct: 20.0 })] })
    const { container } = render(
      <RiskContributionPanel data={data} loading={false} error={null} />,
    )
    const bar = container.querySelector('[data-liq-dist-pct="20"]')
    expect(bar).toBeTruthy()
    expect(bar?.className).toMatch(/success/)
  })

  it('LIQ DIST gauge shows dash when liq_dist_pct is 0', () => {
    const data = _response({ rows: [_row({ liq_dist_pct: 0 })] })
    render(<RiskContributionPanel data={data} loading={false} error={null} />)
    // The text label shows an em-dash for zero
    expect(screen.getByLabelText('LIQ DIST —')).toBeInTheDocument()
  })

  it('LIQ DIST gauge shows percentage text when non-zero', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    // liq_dist_pct=3.92 → "3.9%"
    expect(screen.getByLabelText('LIQ DIST 3.9%')).toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // Portfolio summary header
  // ---------------------------------------------------------------------------

  it('renders portfolio VaR estimate in the card header', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.getByText(/var est/i)).toBeInTheDocument()
  })

  it('renders total notional in the card header', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.getByText(/notional/i)).toBeInTheDocument()
  })

  // ---------------------------------------------------------------------------
  // Heading
  // ---------------------------------------------------------------------------

  it('renders the panel heading "Risk Contribution"', () => {
    render(<RiskContributionPanel data={_response()} loading={false} error={null} />)
    expect(screen.getByRole('heading', { name: /risk contribution/i })).toBeInTheDocument()
  })
})
