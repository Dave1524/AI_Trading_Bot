import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { TicketState, TicketStatus } from '../../hooks/useOrderTicket'
import { OrderTicketPanel } from './OrderTicketPanel'

const _baseTicket: TicketState = {
  side: 'buy',
  orderType: 'market',
  size: '0.05',
  leverage: '3',
  limitPrice: '',
}

const _idleStatus: TicketStatus = { kind: 'idle', message: 'Paper mode is active.' }

function _renderPanel(overrides: Partial<React.ComponentProps<typeof OrderTicketPanel>> = {}) {
  const props: React.ComponentProps<typeof OrderTicketPanel> = {
    ticketState: _baseTicket,
    onTicketChange: vi.fn(),
    ticketStatus: _idleStatus,
    liveMode: false,
    disabled: false,
    onSubmit: vi.fn(),
    ...overrides,
  }
  render(<OrderTicketPanel {...props} />)
  return props
}

describe('OrderTicketPanel', () => {
  it('toggles side via onTicketChange', () => {
    const onTicketChange = vi.fn()
    _renderPanel({ onTicketChange })
    fireEvent.click(screen.getByRole('button', { name: /^sell$/i }))
    expect(onTicketChange).toHaveBeenCalledWith({ ..._baseTicket, side: 'sell' })
  })

  it('toggles order type via onTicketChange', () => {
    const onTicketChange = vi.fn()
    _renderPanel({ onTicketChange })
    fireEvent.click(screen.getByRole('button', { name: /^limit$/i }))
    expect(onTicketChange).toHaveBeenCalledWith({ ..._baseTicket, orderType: 'limit' })
  })

  it('shows the limit-price field only when orderType is limit', () => {
    _renderPanel({ ticketState: { ..._baseTicket, orderType: 'market' } })
    expect(screen.queryByText('Limit Price')).not.toBeInTheDocument()

    _renderPanel({ ticketState: { ..._baseTicket, orderType: 'limit' } })
    expect(screen.getByText('Limit Price')).toBeInTheDocument()
  })

  it('calls onSubmit when the submit button is clicked', () => {
    const onSubmit = vi.fn()
    _renderPanel({ onSubmit })
    fireEvent.click(screen.getByRole('button', { name: /submit paper order/i }))
    expect(onSubmit).toHaveBeenCalled()
  })

  it('disables the submit button when disabled is true', () => {
    _renderPanel({ disabled: true })
    expect(screen.getByRole('button', { name: /submit paper order/i })).toBeDisabled()
  })

  it('renders "Submitting…" copy while status is pending', () => {
    _renderPanel({ ticketStatus: { kind: 'pending', message: 'in flight' } })
    expect(screen.getByRole('button', { name: /submitting/i })).toBeInTheDocument()
  })

  it('renders "Confirm Live Order" copy when liveMode is true', () => {
    _renderPanel({ liveMode: true })
    expect(screen.getByRole('button', { name: /confirm live order/i })).toBeInTheDocument()
  })

  it('shows the Filled status heading when ticketStatus.kind is filled', () => {
    _renderPanel({ ticketStatus: { kind: 'filled', message: 'Filled BUY @ 100' } })
    expect(screen.getByText('Filled')).toBeInTheDocument()
  })
})
