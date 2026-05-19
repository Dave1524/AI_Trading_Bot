import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useMetrics(refreshMs = 5000) {
  const fetcher = useCallback(() => API.metrics(), [])
  return useFetch(fetcher, refreshMs)
}
