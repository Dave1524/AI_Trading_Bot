import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import { useHaltReset } from './useHaltReset'

vi.mock('../api/hyperliquid', () => ({
  resetHLHalt: vi.fn(),
}))

describe('useHaltReset', () => {
  beforeEach(() => {
    vi.mocked(api.resetHLHalt).mockReset()
  })

  it('idle → pending → ok on success and calls refreshSnapshot', async () => {
    vi.mocked(api.resetHLHalt).mockResolvedValueOnce({ ok: true, reason: null })
    const refresh = vi.fn(async () => undefined)
    const { result } = renderHook(() => useHaltReset(refresh))

    expect(result.current.resetState).toBe('idle')

    await act(async () => {
      await result.current.resetHalt()
    })

    expect(result.current.resetState).toBe('ok')
    expect(refresh).toHaveBeenCalled()
  })

  it('sets state to error when result.ok is false', async () => {
    vi.mocked(api.resetHLHalt).mockResolvedValueOnce({ ok: false, reason: 'still latched' })
    const refresh = vi.fn(async () => undefined)
    const { result } = renderHook(() => useHaltReset(refresh))

    await act(async () => {
      await result.current.resetHalt()
    })

    expect(result.current.resetState).toBe('error')
    expect(refresh).not.toHaveBeenCalled()
  })

  it('sets state to error when API rejects', async () => {
    vi.mocked(api.resetHLHalt).mockRejectedValueOnce(new Error('network'))
    const { result } = renderHook(() => useHaltReset(vi.fn(async () => undefined)))

    await act(async () => {
      await result.current.resetHalt()
    })

    expect(result.current.resetState).toBe('error')
  })
})
