import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import type { HLOpenOrder } from '../schemas/hyperliquid'
import { useOrderCancel } from './useOrderCancel'

vi.mock('../api/hyperliquid', () => ({
  cancelHLOrder: vi.fn(),
}))

const _cancelled: HLOpenOrder = {
  orderId: 'o1',
  symbol: 'BTC',
  side: 'buy',
  orderType: 'limit',
  size: 0.05,
  leverage: 3,
  mode: 'paper',
  limitPrice: 100,
  status: 'cancelled',
  createdAt: 1,
  updatedAt: 1,
  executedPrice: null,
  source: 'dashboard',
}

describe('useOrderCancel', () => {
  beforeEach(() => {
    vi.mocked(api.cancelHLOrder).mockReset()
  })

  it('sets id during call, refreshes after, clears on success', async () => {
    const refresh = vi.fn(async () => undefined)
    vi.mocked(api.cancelHLOrder).mockResolvedValueOnce(_cancelled)

    const { result } = renderHook(() => useOrderCancel(refresh))
    await act(async () => {
      await result.current.cancelOrder('o1')
    })

    expect(api.cancelHLOrder).toHaveBeenCalledWith('o1')
    expect(refresh).toHaveBeenCalled()
    expect(result.current.cancellingOrderId).toBeNull()
  })

  it('single-flight: second call while pending is ignored', async () => {
    let resolveCall!: (value: HLOpenOrder) => void
    vi.mocked(api.cancelHLOrder).mockImplementationOnce(
      () =>
        new Promise<HLOpenOrder>((resolve) => {
          resolveCall = resolve
        }),
    )
    const refresh = vi.fn(async () => undefined)
    const { result } = renderHook(() => useOrderCancel(refresh))

    let first!: Promise<void>
    act(() => {
      first = result.current.cancelOrder('o1')
    })
    await waitFor(() => expect(result.current.cancellingOrderId).toBe('o1'))

    await act(async () => {
      await result.current.cancelOrder('o2')
    })
    expect(api.cancelHLOrder).toHaveBeenCalledTimes(1)

    resolveCall(_cancelled)
    await act(async () => {
      await first
    })
    expect(result.current.cancellingOrderId).toBeNull()
  })

  it('clears id in finally when API rejects', async () => {
    vi.mocked(api.cancelHLOrder).mockRejectedValueOnce(new Error('rejected'))
    const { result } = renderHook(() => useOrderCancel(vi.fn(async () => undefined)))

    await act(async () => {
      await expect(result.current.cancelOrder('o1')).rejects.toThrow('rejected')
    })

    expect(result.current.cancellingOrderId).toBeNull()
  })
})
