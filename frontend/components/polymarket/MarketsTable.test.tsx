import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { PolymarketMarket } from '../../schemas/polymarket'
import { MarketsTable } from './MarketsTable'

const _market: PolymarketMarket = {
  id: 'm1',
  market: 'Will BTC close above 70k?',
  yes: 0.62,
  no: 0.38,
  volume: '$12k',
  expiry: '5m',
  trend: 'up',
  change: 0.04,
  slug: 'btc-above-70k',
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('MarketsTable', () => {
  it('renders the loading row when loading is true', () => {
    render(<MarketsTable loading={true} allCount={0} rows={[]} />)
    expect(screen.getByText(/loading markets/i)).toBeInTheDocument()
  })

  it('shows the no-pipeline message when there are zero markets at all', () => {
    render(<MarketsTable loading={false} allCount={0} rows={[]} />)
    expect(screen.getByText(/no markets tracked by pipeline/i)).toBeInTheDocument()
  })

  it('shows the filter message when markets exist but none match', () => {
    render(<MarketsTable loading={false} allCount={5} rows={[]} />)
    expect(screen.getByText(/no markets match filter/i)).toBeInTheDocument()
  })

  it('renders one row per market with cent-formatted YES/NO and signed Δ', () => {
    render(<MarketsTable loading={false} allCount={1} rows={[_market]} />)
    expect(screen.getByText('Will BTC close above 70k?')).toBeInTheDocument()
    expect(screen.getByText('62¢')).toBeInTheDocument()
    expect(screen.getByText('38¢')).toBeInTheDocument()
    expect(screen.getByText('+4¢')).toBeInTheDocument()
  })

  it('opens the Polymarket market URL in a new tab on row click', () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    render(<MarketsTable loading={false} allCount={1} rows={[_market]} />)
    fireEvent.click(screen.getByText('Will BTC close above 70k?'))
    expect(openSpy).toHaveBeenCalledWith(
      'https://polymarket.com/market/btc-above-70k',
      '_blank',
      'noopener,noreferrer',
    )
  })

  it('does not open a window for a market without a slug', () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    render(<MarketsTable loading={false} allCount={1} rows={[{ ..._market, slug: undefined }]} />)
    fireEvent.click(screen.getByText('Will BTC close above 70k?'))
    expect(openSpy).not.toHaveBeenCalled()
  })
})
