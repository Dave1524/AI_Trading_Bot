import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { API } from '../api/client'
import type { TradeContext } from '../types'
import { useTradeContext } from './useTradeContext'

vi.mock('../api/client', () => ({
  API: {
    tradeContext: vi.fn(),
  },
}))

const _tradeContext = (overrides: Partial<TradeContext> = {}): TradeContext => ({
  trade_id: 't1',
  hypothesis_ids: ['h1', 'h2'],
  narrative_bias: 0.4,
  learner_weights: { ta: 1.0, narrative: 0 },
  ts_open: 1716800000,
  market_slug: 'btc-up-or-down',
  ...overrides,
})

describe('useTradeContext', () => {
  beforeEach(() => {
    vi.mocked(API.tradeContext).mockReset()
  })

  it('stays idle and does not call the API when tradeId is undefined', () => {
    const { result } = renderHook(() => useTradeContext(undefined))

    expect(API.tradeContext).not.toHaveBeenCalled()
    expect(result.current).toEqual({ data: null, error: null, loading: false })
  })

  it('fetches the context for the given trade and exposes it', async () => {
    const context = _tradeContext()
    vi.mocked(API.tradeContext).mockResolvedValueOnce(context)

    const { result } = renderHook(() => useTradeContext('t1'))

    expect(API.tradeContext).toHaveBeenCalledWith('t1')
    // prevTradeId initializes to the current id, so the initial mount sees no
    // transition; loading only flips true on a subsequent tradeId change.
    expect(result.current.loading).toBe(false)

    await waitFor(() => expect(result.current.data).toEqual(context))
    expect(result.current.error).toBeNull()
    expect(result.current.loading).toBe(false)
  })

  it('captures the error message and clears data on rejection', async () => {
    vi.mocked(API.tradeContext).mockRejectedValueOnce(new Error('not found'))

    const { result } = renderHook(() => useTradeContext('t1'))

    await waitFor(() => expect(result.current.error).toBe('not found'))
    expect(result.current.data).toBeNull()
    expect(result.current.loading).toBe(false)
  })

  it('falls back to a generic message when a non-Error is thrown', async () => {
    vi.mocked(API.tradeContext).mockRejectedValueOnce('boom')

    const { result } = renderHook(() => useTradeContext('t1'))

    await waitFor(() => expect(result.current.error).toBe('Unknown error'))
  })

  it('resets data/error and re-enters loading immediately when tradeId changes', async () => {
    const first = _tradeContext({ trade_id: 't1', market_slug: 'first' })
    vi.mocked(API.tradeContext).mockResolvedValueOnce(first)

    const { result, rerender } = renderHook(({ id }) => useTradeContext(id), {
      initialProps: { id: 't1' as string | undefined },
    })

    await waitFor(() => expect(result.current.data).toEqual(first))

    // Switching id is reset synchronously in the render phase, before the new fetch resolves.
    let pending!: (value: TradeContext) => void
    vi.mocked(API.tradeContext).mockImplementationOnce(
      () => new Promise<TradeContext>((resolve) => { pending = resolve }),
    )
    act(() => rerender({ id: 't2' }))

    expect(result.current.data).toBeNull()
    expect(result.current.error).toBeNull()
    expect(result.current.loading).toBe(true)

    const second = _tradeContext({ trade_id: 't2', market_slug: 'second' })
    await act(async () => { pending(second) })
    expect(result.current.data).toEqual(second)
    expect(API.tradeContext).toHaveBeenLastCalledWith('t2')
  })

  it('resets to a non-loading idle state when tradeId becomes undefined', async () => {
    vi.mocked(API.tradeContext).mockResolvedValueOnce(_tradeContext())

    const { result, rerender } = renderHook(({ id }) => useTradeContext(id), {
      initialProps: { id: 't1' as string | undefined },
    })
    await waitFor(() => expect(result.current.data).not.toBeNull())

    act(() => rerender({ id: undefined }))

    expect(result.current.data).toBeNull()
    expect(result.current.loading).toBe(false)
  })

  it('ignores a resolution that arrives after unmount', async () => {
    let resolveLate!: (value: TradeContext) => void
    vi.mocked(API.tradeContext).mockImplementationOnce(
      () => new Promise<TradeContext>((resolve) => { resolveLate = resolve }),
    )

    const { result, unmount } = renderHook(() => useTradeContext('t1'))
    unmount()

    await act(async () => { resolveLate(_tradeContext()) })

    // No state update after unmount — last observed snapshot stays as initial.
    expect(result.current.data).toBeNull()
  })
})
