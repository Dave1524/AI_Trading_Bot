import { useState, useEffect, useCallback } from 'react'
import { API } from '../api/client'
import type { HLLatencySummaryResponse, LatencySummaryResponse, LatencyEventsResponse } from '../types'

export function useLatencySummary(pollMs = 10000) {
  const [data, setData] = useState<LatencySummaryResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetch = useCallback(async () => {
    try {
      const result = await API.latencySummary()
      setData(result)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to fetch latency')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetch()
    const interval = setInterval(fetch, pollMs)
    return () => clearInterval(interval)
  }, [fetch, pollMs])

  return { data, error, loading, refetch: fetch }
}

export function useLatencyEvents(agent?: string, pollMs = 10000) {
  const [data, setData] = useState<LatencyEventsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetch = useCallback(async () => {
    try {
      const result = await API.latencyEvents(agent)
      setData(result)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to fetch events')
    } finally {
      setLoading(false)
    }
  }, [agent])

  useEffect(() => {
    fetch()
    const interval = setInterval(fetch, pollMs)
    return () => clearInterval(interval)
  }, [fetch, pollMs])

  return { data, error, loading, refetch: fetch }
}

export function useHLLatencySummary(pollMs = 10000) {
  const [data, setData] = useState<HLLatencySummaryResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetch = useCallback(async () => {
    try {
      const result = await API.hlLatencySummary()
      setData(result)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to fetch HL latency')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetch()
    const interval = setInterval(fetch, pollMs)
    return () => clearInterval(interval)
  }, [fetch, pollMs])

  return { data, error, loading, refetch: fetch }
}
