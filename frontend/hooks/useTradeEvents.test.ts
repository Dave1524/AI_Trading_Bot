import { renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { API } from '../api/client'
import type { TradeEventsResponse } from '../types'
import { useTradeEvents } from './useTradeEvents'

vi.mock('../api/client', () => ({
  API: {
    tradeEvents: vi.fn(),
  },
}))

const _response: TradeEventsResponse = { events: [], count: 0 }

describe('useTradeEvents', () => {
  beforeEach(() => {
    vi.mocked(API.tradeEvents).mockReset().mockResolvedValue(_response)
  })

  it('requests events with the default limit and exposes the payload', async () => {
    const { result } = renderHook(() => useTradeEvents())

    await waitFor(() => expect(result.current.data).toEqual(_response))
    expect(API.tradeEvents).toHaveBeenCalledWith(20)
    expect(result.current.error).toBeNull()
  })

  it('forwards a custom limit to the API', async () => {
    renderHook(() => useTradeEvents(5))

    await waitFor(() => expect(API.tradeEvents).toHaveBeenCalledWith(5))
  })

  it('re-fetches when the limit changes', async () => {
    const { rerender } = renderHook(({ limit }) => useTradeEvents(limit), {
      initialProps: { limit: 20 },
    })
    await waitFor(() => expect(API.tradeEvents).toHaveBeenCalledWith(20))

    rerender({ limit: 50 })
    await waitFor(() => expect(API.tradeEvents).toHaveBeenLastCalledWith(50))
  })

  it('surfaces the error message on rejection', async () => {
    vi.mocked(API.tradeEvents).mockReset().mockRejectedValue(new Error('events down'))

    const { result } = renderHook(() => useTradeEvents())

    await waitFor(() => expect(result.current.error).toBe('events down'))
    expect(result.current.data).toBeNull()
  })
})

describe('useTradeEvents polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(API.tradeEvents).mockReset().mockResolvedValue(_response)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('re-polls on the configured refresh interval', async () => {
    renderHook(() => useTradeEvents(20, 5000))

    await vi.waitFor(() => expect(API.tradeEvents).toHaveBeenCalledTimes(1))

    await vi.advanceTimersByTimeAsync(5000)
    expect(API.tradeEvents).toHaveBeenCalledTimes(2)
  })
})
