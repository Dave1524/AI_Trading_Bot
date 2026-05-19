import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useLatencySummary(pollMs = 10000) {
  const fetcher = useCallback(() => API.latencySummary(), [])
  return useFetch(fetcher, pollMs)
}

export function useLatencyEvents(agent?: string, pollMs = 10000) {
  const fetcher = useCallback(() => API.latencyEvents(agent), [agent])
  return useFetch(fetcher, pollMs)
}

export function useHLLatencySummary(pollMs = 10000) {
  const fetcher = useCallback(() => API.hlLatencySummary(), [])
  return useFetch(fetcher, pollMs)
}
