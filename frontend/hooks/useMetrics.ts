import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { MetricsData } from '../types'

/**
 * Hook for metrics data
 * Polls /api/metrics every 5 seconds
 */
export function useMetrics(refreshMs = 5000) {
  const fetcher = useCallback(() => API.metrics() as Promise<MetricsData>, [])
  return useFetch(fetcher, refreshMs)
}
