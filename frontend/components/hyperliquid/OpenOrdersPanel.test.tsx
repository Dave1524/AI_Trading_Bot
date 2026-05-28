import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLOpenOrder } from '../../schemas/hyperliquid'
import { OpenOrdersPanel } from './OpenOrdersPanel'

const _order: HLOpenOrder = {
  orderId: 'o1',
  symbol: 'BTC',
  side: 'buy',
  orderType: 'limit',
  size: 0.1234,
  leverage: 3,
  mode: 'paper',
  limitPrice: 65250.5,
  status: 'open',
  createdAt: 1,
  updatedAt: 1,
  executedPrice: null,
  source: 'dashboard',
}

describe('OpenOrdersPanel', () => {
  it('renders empty state copy with the given symbol', () => {
    render(
      <OpenOrdersPanel
        openOrders={[]}
        cancellingOrderId={null}
        onCancel={vi.fn()}
        symbol="ETH"
      />,
    )
    expect(screen.getByText(/no open orders for eth/i)).toBeInTheDocument()
  })

  it('renders one row per order', () => {
    render(
      <OpenOrdersPanel
        openOrders={[_order, { ..._order, orderId: 'o2' }]}
        cancellingOrderId={null}
        onCancel={vi.fn()}
        symbol="BTC"
      />,
    )
    expect(screen.getAllByText(/buy limit/i)).toHaveLength(2)
  })

  it('shows "Cancelling…" copy on the matching order when cancellingOrderId is set', () => {
    render(
      <OpenOrdersPanel
        openOrders={[_order]}
        cancellingOrderId="o1"
        onCancel={vi.fn()}
        symbol="BTC"
      />,
    )
    expect(screen.getByRole('button', { name: /cancelling/i })).toBeInTheDocument()
  })

  it('shows the count badge matching openOrders length', () => {
    render(
      <OpenOrdersPanel
        openOrders={[_order, { ..._order, orderId: 'o2' }]}
        cancellingOrderId={null}
        onCancel={vi.fn()}
        symbol="BTC"
      />,
    )
    expect(screen.getByText('2')).toBeInTheDocument()
  })
})
