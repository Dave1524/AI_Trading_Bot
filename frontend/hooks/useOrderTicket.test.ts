import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import type { HLOpenOrder } from '../schemas/hyperliquid'
import { useOrderTicket } from './useOrderTicket'

vi.mock('../api/hyperliquid', () => ({
  createHLOrder: vi.fn(),
}))

const _filled: HLOpenOrder = {
  orderId: 'o1',
  symbol: 'BTC',
  side: 'buy',
  orderType: 'market',
  size: 0.05,
  leverage: 3,
  mode: 'paper',
  limitPrice: null,
  status: 'filled',
  createdAt: 1,
  updatedAt: 1,
  executedPrice: 65000,
  source: 'dashboard',
}

const _pending: HLOpenOrder = { ..._filled, status: 'pending', executedPrice: null }

function _renderHook(refreshSnapshot = vi.fn(async () => {})) {
  return renderHook(() =>
    useOrderTicket({ selectedSymbol: 'BTC', liveMode: false, refreshSnapshot }),
  )
}

describe('useOrderTicket', () => {
  beforeEach(() => {
    vi.mocked(api.createHLOrder).mockReset()
  })

  it('idle → pending → filled on success and awaits refreshSnapshot', async () => {
    const refresh = vi.fn(async () => {})
    let resolveRefresh!: () => void
    refresh.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveRefresh = resolve
        }),
    )
    vi.mocked(api.createHLOrder).mockResolvedValueOnce(_filled)

    const { result } = _renderHook(refresh)
    expect(result.current.ticketStatus.kind).toBe('idle')

    let submitPromise!: Promise<void>
    act(() => {
      submitPromise = result.current.submitOrder()
    })
    await waitFor(() => expect(result.current.ticketStatus.kind).toBe('pending'))

    // refreshSnapshot blocks final status — still pending until it resolves
    resolveRefresh()
    await act(async () => {
      await submitPromise
    })

    expect(result.current.ticketStatus.kind).toBe('filled')
    expect(result.current.ticketStatus.message).toMatch(/Filled BUY/)
    expect(refresh).toHaveBeenCalled()
  })

  it('captures error message on rejection', async () => {
    vi.mocked(api.createHLOrder).mockRejectedValueOnce(new Error('insufficient margin'))
    const { result } = _renderHook()

    await act(async () => {
      await result.current.submitOrder()
    })

    expect(result.current.ticketStatus.kind).toBe('rejected')
    expect(result.current.ticketStatus.message).toBe('insufficient margin')
  })

  it('closePosition issues a market order with given side+size and reports filled', async () => {
    vi.mocked(api.createHLOrder).mockResolvedValueOnce({ ..._filled, status: 'filled' })
    const { result } = _renderHook()

    await act(async () => {
      await result.current.closePosition('sell', 1.5, 2)
    })

    expect(api.createHLOrder).toHaveBeenCalledWith(
      expect.objectContaining({
        symbol: 'BTC',
        side: 'sell',
        orderType: 'market',
        size: 1.5,
        leverage: 2,
        mode: 'paper',
      }),
    )
    expect(result.current.ticketStatus.kind).toBe('filled')
    expect(result.current.ticketStatus.message).toBe('Position closed.')
  })

  it('closePosition reports pending message when order is not yet filled', async () => {
    vi.mocked(api.createHLOrder).mockResolvedValueOnce(_pending)
    const { result } = _renderHook()

    await act(async () => {
      await result.current.closePosition('sell', 1)
    })

    expect(result.current.ticketStatus.kind).toBe('pending')
    expect(result.current.ticketStatus.message).toBe('Close order accepted.')
  })
})
