import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { SystemLogsResponse } from '../types'

/**
 * Hook for system logs
 * Polls /api/logs every 5 seconds
 */
export function useSystemLogs(limit = 100, level = 'info', refreshMs = 5000) {
  const fetcher = useCallback(
    () => API.systemLogs(limit, level) as Promise<SystemLogsResponse>,
    [limit, level]
  )
  return useFetch(fetcher, refreshMs)
}
