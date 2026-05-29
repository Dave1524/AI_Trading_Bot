import { renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { API } from '../api/client'
import type { HLLatencySummaryResponse, LatencyEventsResponse, LatencySummaryResponse } from '../types'
import { useHLLatencySummary, useLatencyEvents, useLatencySummary } from './useLatency'

vi.mock('../api/client', () => ({
  API: {
    latencySummary: vi.fn(),
    latencyEvents: vi.fn(),
    hlLatencySummary: vi.fn(),
  },
}))

const _summary: LatencySummaryResponse = {
  stages: [],
  critical_path: { p50: 120, p95: 300, p99: 450, min: 50, max: 600, count: 10, sla_ms: 500 },
  total_events: 10,
}

const _events: LatencyEventsResponse = { events: [], count: 0 }

const _hlSummary: HLLatencySummaryResponse = { stages: [], breached_stages: [] }

describe('useLatencySummary', () => {
  beforeEach(() => {
    vi.mocked(API.latencySummary).mockReset()
  })

  it('fetches the latency summary and exposes the payload', async () => {
    vi.mocked(API.latencySummary).mockResolvedValue(_summary)

    const { result } = renderHook(() => useLatencySummary())

    await waitFor(() => expect(result.current.data).toEqual(_summary))
    expect(API.latencySummary).toHaveBeenCalled()
    expect(result.current.error).toBeNull()
  })

  it('surfaces the error message on rejection', async () => {
    vi.mocked(API.latencySummary).mockRejectedValue(new Error('summary down'))

    const { result } = renderHook(() => useLatencySummary())

    await waitFor(() => expect(result.current.error).toBe('summary down'))
    expect(result.current.data).toBeNull()
  })
})

describe('useLatencyEvents', () => {
  beforeEach(() => {
    vi.mocked(API.latencyEvents).mockReset()
  })

  it('passes the agent filter through to the API', async () => {
    vi.mocked(API.latencyEvents).mockResolvedValue(_events)

    const { result } = renderHook(() => useLatencyEvents('risk_agent'))

    await waitFor(() => expect(result.current.data).toEqual(_events))
    expect(API.latencyEvents).toHaveBeenCalledWith('risk_agent')
  })

  it('requests unfiltered events when no agent is given', async () => {
    vi.mocked(API.latencyEvents).mockResolvedValue(_events)

    renderHook(() => useLatencyEvents())

    await waitFor(() => expect(API.latencyEvents).toHaveBeenCalledWith(undefined))
  })

  it('re-fetches with the new agent when the filter changes', async () => {
    vi.mocked(API.latencyEvents).mockResolvedValue(_events)

    const { rerender } = renderHook(({ agent }) => useLatencyEvents(agent), {
      initialProps: { agent: undefined as string | undefined },
    })
    await waitFor(() => expect(API.latencyEvents).toHaveBeenCalledWith(undefined))

    rerender({ agent: 'ta_agent' })
    await waitFor(() => expect(API.latencyEvents).toHaveBeenLastCalledWith('ta_agent'))
  })
})

describe('useHLLatencySummary', () => {
  beforeEach(() => {
    vi.mocked(API.hlLatencySummary).mockReset()
  })

  it('fetches the HL latency summary', async () => {
    vi.mocked(API.hlLatencySummary).mockResolvedValue(_hlSummary)

    const { result } = renderHook(() => useHLLatencySummary())

    await waitFor(() => expect(result.current.data).toEqual(_hlSummary))
    expect(API.hlLatencySummary).toHaveBeenCalled()
  })
})

describe('useLatency polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.mocked(API.latencySummary).mockReset().mockResolvedValue(_summary)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('re-polls on the configured interval', async () => {
    renderHook(() => useLatencySummary(10000))

    await vi.waitFor(() => expect(API.latencySummary).toHaveBeenCalledTimes(1))

    await vi.advanceTimersByTimeAsync(10000)
    expect(API.latencySummary).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(10000)
    expect(API.latencySummary).toHaveBeenCalledTimes(3)
  })
})
