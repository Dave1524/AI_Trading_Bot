import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import * as stores from '../stores/hyperliquid'
import type { HLSnapshotResponse } from '../schemas/hyperliquid'
import { useHLBootstrap } from './useHLBootstrap'

vi.mock('../api/hyperliquid', () => ({
  getHLBootstrap: vi.fn(),
}))

vi.mock('../stores/hyperliquid', () => {
  const setConnection = vi.fn()
  return {
    applyHyperliquidSnapshot: vi.fn(),
    useSessionStore: {
      getState: () => ({ setConnection }),
    },
    __setConnectionMock: setConnection,
  }
})

function _setConnectionMock(): ReturnType<typeof vi.fn> {
  return (stores as unknown as { __setConnectionMock: ReturnType<typeof vi.fn> }).__setConnectionMock
}

const _snapshot = { symbol: 'BTC' } as unknown as HLSnapshotResponse

describe('useHLBootstrap', () => {
  beforeEach(() => {
    vi.mocked(api.getHLBootstrap).mockReset()
    vi.mocked(stores.applyHyperliquidSnapshot).mockReset()
    _setConnectionMock().mockReset()
  })

  it('connects → live on success and applies the snapshot', async () => {
    vi.mocked(api.getHLBootstrap).mockResolvedValueOnce(_snapshot)
    const { result } = renderHook(() => useHLBootstrap('BTC'))

    await waitFor(() => expect(result.current.bootstrapping).toBe(false))

    expect(_setConnectionMock()).toHaveBeenNthCalledWith(1, 'connecting')
    expect(_setConnectionMock()).toHaveBeenNthCalledWith(2, 'live')
    expect(stores.applyHyperliquidSnapshot).toHaveBeenCalledWith(_snapshot)
  })

  it('sets connection=error on rejection and flips bootstrapping false in finally', async () => {
    vi.mocked(api.getHLBootstrap).mockRejectedValueOnce(new Error('boom'))
    const { result } = renderHook(() => useHLBootstrap('BTC'))

    await waitFor(() => expect(result.current.bootstrapping).toBe(false))

    expect(_setConnectionMock()).toHaveBeenNthCalledWith(2, 'error')
    expect(stores.applyHyperliquidSnapshot).not.toHaveBeenCalled()
  })

  it('refreshSnapshot re-invokes the API and re-applies the snapshot', async () => {
    vi.mocked(api.getHLBootstrap).mockResolvedValue(_snapshot)
    const { result } = renderHook(() => useHLBootstrap('BTC'))
    await waitFor(() => expect(result.current.bootstrapping).toBe(false))

    vi.mocked(api.getHLBootstrap).mockClear()
    vi.mocked(stores.applyHyperliquidSnapshot).mockClear()

    await act(async () => {
      await result.current.refreshSnapshot()
    })

    expect(api.getHLBootstrap).toHaveBeenCalledWith('BTC')
    expect(stores.applyHyperliquidSnapshot).toHaveBeenCalledWith(_snapshot)
  })

  it('refetches when selectedSymbol changes', async () => {
    vi.mocked(api.getHLBootstrap).mockResolvedValue(_snapshot)
    const { rerender, result } = renderHook(({ symbol }) => useHLBootstrap(symbol), {
      initialProps: { symbol: 'BTC' },
    })
    await waitFor(() => expect(result.current.bootstrapping).toBe(false))

    rerender({ symbol: 'ETH' })
    await waitFor(() => expect(api.getHLBootstrap).toHaveBeenCalledWith('ETH'))
  })
})
