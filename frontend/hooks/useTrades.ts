import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { TradeLogData } from '../types'

/**
 * Hook for trade log data
 * Polls /api/trade-log every 5 seconds
 */
export function useTrades(refreshMs = 5000) {
  const fetcher = useCallback(() => API.tradeLog() as Promise<TradeLogData>, [])
  return useFetch(fetcher, refreshMs)
}
