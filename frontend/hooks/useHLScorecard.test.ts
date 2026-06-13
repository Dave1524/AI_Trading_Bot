import { renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import { useHLScorecard } from './useHLScorecard'
import type { HLScorecardResponse } from '../schemas/hyperliquid'

vi.mock('../api/hyperliquid', () => ({
  getHLScorecard: vi.fn(),
}))

const _fixture: HLScorecardResponse = {
  rows: [
    {
      setup_id: 'hl_trend_continuation',
      regime: 'TRENDING',
      avg_risk_pct: 0.003,
      avg_risk_usd: 3.0,
      win_rate: 0.6,
      avg_win_R: 1.2,
      avg_loss_R: -0.7,
      rr_ratio: 1.71,
      avg_mae_R: -0.3,
      avg_mfe_R: 1.5,
      count: 10,
      equity_R: 5.0,
      avg_realized_R: 0.5,
      sharpe: 1.2,
      sortino: 1.8,
      maxdd: 1.5,
      risk_score: 72.0,
    },
  ],
  total_trades: 10,
  since_ts: null,
  variant: 'live',
}

describe('useHLScorecard', () => {
  beforeEach(() => {
    vi.mocked(api.getHLScorecard).mockReset()
  })

  it('calls getHLScorecard and returns data on success', async () => {
    vi.mocked(api.getHLScorecard).mockResolvedValueOnce(_fixture)
    const { result } = renderHook(() => useHLScorecard())

    expect(result.current.loading).toBe(true)
    await waitFor(() => expect(result.current.loading).toBe(false))

    expect(api.getHLScorecard).toHaveBeenCalledTimes(1)
    expect(result.current.data).toEqual(_fixture)
    expect(result.current.error).toBeNull()
  })

  it('returns error when api rejects', async () => {
    vi.mocked(api.getHLScorecard).mockRejectedValueOnce(new Error('network error'))
    const { result } = renderHook(() => useHLScorecard())

    await waitFor(() => expect(result.current.loading).toBe(false))

    expect(result.current.data).toBeNull()
    expect(result.current.error).toBe('network error')
  })

  it('passes sinceTs to getHLScorecard when provided', async () => {
    vi.mocked(api.getHLScorecard).mockResolvedValueOnce(_fixture)
    renderHook(() => useHLScorecard(1234567890))

    await waitFor(() => expect(api.getHLScorecard).toHaveBeenCalledWith(1234567890))
  })

  it('returns {data, error, loading} shape', async () => {
    vi.mocked(api.getHLScorecard).mockResolvedValueOnce(_fixture)
    const { result } = renderHook(() => useHLScorecard())

    await waitFor(() => expect(result.current.loading).toBe(false))

    expect(result.current).toMatchObject({
      data: expect.any(Object),
      error: null,
      loading: false,
    })
  })
})
