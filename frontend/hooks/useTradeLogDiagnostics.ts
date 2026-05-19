import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useTradeLogDiagnostics(refreshMs = 30_000) {
  const fetcher = useCallback(() => API.tradeLogDiagnostics(), [])
  return useFetch(fetcher, refreshMs)
}
