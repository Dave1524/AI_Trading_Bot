import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLOpenOrder } from '../../schemas/hyperliquid'
import { OrderRow } from './OrderRow'

const sampleOrder: HLOpenOrder = {
  orderId: 'order-1',
  symbol: 'BTC',
  side: 'buy',
  orderType: 'limit',
  size: 0.1234,
  leverage: 3,
  mode: 'paper',
  limitPrice: 65250.5,
  status: 'open',
  createdAt: 1710000000000,
  updatedAt: 1710000005000,
  executedPrice: null,
  source: 'dashboard_manual',
}

describe('OrderRow', () => {
  it('renders side, order type, symbol, size and limit price', () => {
    render(<OrderRow order={sampleOrder} cancelling={false} onCancel={vi.fn()} />)
    expect(screen.getByText(/buy limit/i)).toBeInTheDocument()
    expect(screen.getByText('BTC')).toBeInTheDocument()
    expect(screen.getByText(/0\.1234/)).toBeInTheDocument()
    expect(screen.getByText(/\$65,?250\.50/)).toBeInTheDocument()
  })

  it('calls onCancel with the order id when Cancel is clicked', () => {
    const onCancel = vi.fn()
    render(<OrderRow order={sampleOrder} cancelling={false} onCancel={onCancel} />)
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }))
    expect(onCancel).toHaveBeenCalledWith('order-1')
  })

  it('disables the Cancel button while cancelling', () => {
    render(<OrderRow order={sampleOrder} cancelling={true} onCancel={vi.fn()} />)
    expect(screen.getByRole('button', { name: /cancel/i })).toBeDisabled()
  })

  it('hides the Cancel button when order is no longer open or pending', () => {
    render(
      <OrderRow
        order={{ ...sampleOrder, status: 'filled' }}
        cancelling={false}
        onCancel={vi.fn()}
      />,
    )
    expect(screen.queryByRole('button', { name: /cancel/i })).not.toBeInTheDocument()
  })
})
