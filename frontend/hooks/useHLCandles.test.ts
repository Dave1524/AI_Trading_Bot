import { renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import type { HLCandle, HLCandleResponse, HLTimeframe } from '../schemas/hyperliquid'
import { useHLCandles } from './useHLCandles'

vi.mock('../api/hyperliquid', () => ({
  getHLCandles: vi.fn(),
}))

const _candle: HLCandle = { time: 1, open: 1, high: 2, low: 0, close: 1.5, volume: 100 }
const _response: HLCandleResponse = {
  symbol: 'BTC',
  timeframe: '5m',
  candles: [_candle],
  count: 1,
  lastUpdated: 1,
}

describe('useHLCandles', () => {
  beforeEach(() => {
    vi.mocked(api.getHLCandles).mockReset()
  })

  it('starts in loading state and transitions to data on success', async () => {
    vi.mocked(api.getHLCandles).mockResolvedValueOnce(_response)
    const { result } = renderHook(() => useHLCandles('BTC', '5m'))

    expect(result.current.candlesLoading).toBe(true)

    await waitFor(() => expect(result.current.candlesLoading).toBe(false))
    expect(result.current.candles).toEqual([_candle])
    expect(result.current.candlesError).toBeNull()
  })

  it('captures error and clears candles on rejection', async () => {
    vi.mocked(api.getHLCandles).mockRejectedValueOnce(new Error('feed down'))
    const { result } = renderHook(() => useHLCandles('BTC', '5m'))

    await waitFor(() => expect(result.current.candlesLoading).toBe(false))
    expect(result.current.candles).toEqual([])
    expect(result.current.candlesError).toBe('feed down')
  })

  it('refetches when symbol or timeframe changes', async () => {
    vi.mocked(api.getHLCandles).mockResolvedValue(_response)
    const { rerender, result } = renderHook(
      ({ s, t }: { s: string; t: HLTimeframe }) => useHLCandles(s, t),
      { initialProps: { s: 'BTC', t: '5m' } as { s: string; t: HLTimeframe } },
    )
    await waitFor(() => expect(result.current.candlesLoading).toBe(false))

    rerender({ s: 'ETH', t: '5m' })
    await waitFor(() => expect(api.getHLCandles).toHaveBeenCalledWith('ETH', '5m'))

    rerender({ s: 'ETH', t: '1m' })
    await waitFor(() => expect(api.getHLCandles).toHaveBeenCalledWith('ETH', '1m'))
  })
})
