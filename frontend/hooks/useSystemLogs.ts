import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useSystemLogs(limit = 100, level = 'info', refreshMs = 5000) {
  const fetcher = useCallback(() => API.systemLogs(limit, level), [limit, level])
  return useFetch(fetcher, refreshMs)
}
