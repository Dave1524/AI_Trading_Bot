import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { HealthData } from '../types'

/**
 * Hook for agent health data
 * Polls /api/health every 5 seconds
 */
export function useHealth(refreshMs = 5000) {
  const fetcher = useCallback(() => API.health() as Promise<HealthData>, [])
  return useFetch(fetcher, refreshMs)
}
