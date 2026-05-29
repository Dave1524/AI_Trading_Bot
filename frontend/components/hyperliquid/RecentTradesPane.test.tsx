import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLRecentTrade } from '../../schemas/hyperliquid'
import { RecentTradesPane } from './RecentTradesPane'

const sampleTrades: HLRecentTrade[] = [
  { id: 't-1', price: 65250.5, size: 0.25, side: 'buy', timestamp: 1710000000000 },
  { id: 't-2', price: 65240.0, size: 0.1, side: 'sell', timestamp: 1710000005000 },
]

describe('RecentTradesPane', () => {
  it('renders all populated trade rows', () => {
    render(<RecentTradesPane symbol="BTC" trades={sampleTrades} loading={false} />)
    expect(screen.getByText(/\$65,?250\.50/)).toBeInTheDocument()
    expect(screen.getByText(/\$65,?240\.00/)).toBeInTheDocument()
    expect(screen.queryByTestId('recent-trades-empty')).not.toBeInTheDocument()
    expect(screen.queryByTestId('recent-trades-skeleton')).not.toBeInTheDocument()
  })

  it('renders skeleton rows while loading', () => {
    render(<RecentTradesPane symbol="BTC" trades={[]} loading={true} />)
    const skeleton = screen.getByTestId('recent-trades-skeleton')
    expect(skeleton).toBeInTheDocument()
    expect(within(skeleton).getAllByTestId('recent-trades-skeleton-row')).toHaveLength(3)
    expect(screen.queryByTestId('recent-trades-empty')).not.toBeInTheDocument()
  })

  it('renders an empty-state placeholder when trades is empty and not loading', () => {
    render(<RecentTradesPane symbol="ETH" trades={[]} loading={false} />)
    const empty = screen.getByTestId('recent-trades-empty')
    expect(empty).toBeInTheDocument()
    expect(empty).toHaveTextContent('No prints for ETH.')
  })

  it('shows the prints count badge', () => {
    render(<RecentTradesPane symbol="BTC" trades={sampleTrades} loading={false} />)
    expect(screen.getByText(/2 prints/)).toBeInTheDocument()
  })
})
