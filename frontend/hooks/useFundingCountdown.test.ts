import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useFundingCountdown } from './useFundingCountdown'

describe('useFundingCountdown', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-05-28T10:30:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('returns MM:SS string on first render', () => {
    const { result } = renderHook(() => useFundingCountdown())
    expect(result.current).toMatch(/^\d{2}:\d{2}$/)
  })

  it('decrements once per second', () => {
    const { result } = renderHook(() => useFundingCountdown())
    const first = result.current
    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(result.current).not.toBe(first)
  })

  it('clears the interval on unmount', () => {
    const clearIntervalSpy = vi.spyOn(globalThis, 'clearInterval')
    const { unmount } = renderHook(() => useFundingCountdown())
    unmount()
    expect(clearIntervalSpy).toHaveBeenCalled()
  })
})
